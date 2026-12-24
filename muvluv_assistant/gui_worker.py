"""Structured desktop transport for the existing CLI."""

import builtins
from contextlib import contextmanager
import json
import os
from pathlib import Path
from queue import Empty, Queue
import sys
from threading import Event, Lock, Thread, Timer


@contextmanager
def task_lock(arguments):
    if arguments[0] not in {"maze", "training", "progress"}:
        yield
        return
    from .browser import DEFAULT_PROFILE, _dedicated_profile
    profile = DEFAULT_PROFILE
    if "--profile" in arguments:
        profile = Path(arguments[arguments.index("--profile") + 1])
    profile = _dedicated_profile(profile)
    profile.mkdir(parents=True, exist_ok=True)
    with (profile / "gui-task.lock").open("a+b") as file:
        file.seek(0, 2)
        if file.tell() == 0:
            file.write(b"0")
            file.flush()
        file.seek(0)
        try:
            if sys.platform == "win32":
                import msvcrt
                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError("同一专用目录已有 GUI 任务运行，请先停止它。") from exc
        try:
            yield
        finally:
            file.seek(0)
            if sys.platform == "win32":
                msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(file.fileno(), fcntl.LOCK_UN)


def serve(arguments: list[str]) -> int:
    # Initialize native libraries before a background thread blocks on stdin.
    # Windows CRT initialization may acquire stdio locks while loading DLLs.
    from playwright.sync_api import Page
    from .browser import GameBrowser
    from .__main__ import main

    output = sys.stdout
    lock = Lock()
    cancelled = Event()
    refresh_requested = Event()
    answers = Queue()

    def emit(kind, **values):
        with lock:
            output.write(json.dumps({"type": kind, **values}, ensure_ascii=False) + "\n")
            output.flush()

    def receive():
        for line in sys.stdin:
            try:
                message = json.loads(line)
                if message["type"] == "cancel":
                    cancelled.set()
                elif message["type"] == "answer":
                    answers.put(message.get("value", ""))
                elif message["type"] == "refresh":
                    refresh_requested.set()
            except (ValueError, KeyError):
                continue
        cancelled.set()
        # The GUI has disappeared or closed its pipe. A blocked browser call may
        # never observe cancellation, so do not leave the worker running forever.
        def parent_gone():
            if os.name != "nt" and os.environ.get("MUVLUV_GUI_WORKER"):
                import signal
                os.killpg(os.getpgrp(), signal.SIGKILL)
            else:
                os._exit(130)
        watchdog = Timer(3, parent_gone)
        watchdog.daemon = True
        watchdog.start()

    def check_cancel():
        if cancelled.is_set():
            raise KeyboardInterrupt

    class LogStream:
        structured_logs = True

        def __init__(self):
            self.pending = ""

        def write(self, value):
            self.pending += value
            while "\n" in self.pending:
                line, self.pending = self.pending.split("\n", 1)
                if line:
                    emit("log", text=line)
                    if line.startswith("推图状态："):
                        emit("task_status", text=line.removeprefix("推图状态："))
                    if line.startswith("Game window ready."):
                        emit("browser_ready")

        def flush(self):
            if self.pending:
                emit("log", text=self.pending)
                self.pending = ""

        def isatty(self):
            return False

    def ask(prompt=""):
        check_cancel()
        emit("prompt", text=prompt)
        while True:
            check_cancel()
            try:
                return answers.get(timeout=.1)
            except Empty:
                pass

    Thread(target=receive, daemon=True).start()
    sys.stdout = sys.stderr = LogStream()
    builtins.input = ask

    # All gameplay inputs share this entry point. Cancellation is checked again
    # immediately before delegating to its geometry and hit-test validation.
    original_click = GameBrowser.click
    original_scroll = GameBrowser.scroll
    original_capture = GameBrowser.capture
    original_wait = Page.wait_for_timeout

    def click(self, *args, **kwargs):
        check_cancel()
        return original_click(self, *args, **kwargs)

    def scroll(self, *args, **kwargs):
        check_cancel()
        return original_scroll(self, *args, **kwargs)

    def capture(self, *args, **kwargs):
        check_cancel()
        return original_capture(self, *args, **kwargs)

    def wait(self, milliseconds):
        remaining = milliseconds
        while remaining > 0:
            check_cancel()
            interval = min(remaining, 100)
            original_wait(self, interval)
            remaining -= interval
        check_cancel()

    GameBrowser.click = click
    GameBrowser.scroll = scroll
    GameBrowser.capture = capture
    Page.wait_for_timeout = wait
    try:
        if arguments[0] == "inspect":
            result = inspect_browser(arguments[1:], emit)
        elif arguments[0] == "monitor":
            result = monitor_browser(arguments[1:], emit, check_cancel, refresh=refresh_requested)
        elif arguments[0] == "close-browser":
            result = close_browser(arguments[1:], emit)
        else:
            with task_lock(arguments):
                result = main(arguments)
    except KeyboardInterrupt:
        result = 130
    except Exception as exc:
        emit("log", text=str(exc))
        result = 1
    finally:
        sys.stdout.flush()
    emit("finished", code=result, cancelled=cancelled.is_set() or result == 130)
    return result


def inspect_browser(arguments, emit):
    from time import monotonic
    from playwright.sync_api import sync_playwright
    from .browser import connect_assistant_browser
    from .__main__ import _matches_game_url
    from .editions import game_url
    selected_url = game_url(arguments[1] if len(arguments) > 1 else "fanza")
    from .browser import find_ready_game

    with sync_playwright() as playwright:
        browser = connect_assistant_browser(playwright.chromium, Path(arguments[0]))
        if browser is None:
            emit("log", text="未发现此专用目录的运行中浏览器，请点击「打开游戏」。")
            return 1
        try:
            deadline = monotonic() + 2
            while True:
                pages = [page for ctx in browser.contexts for page in ctx.pages if _matches_game_url(page.url, selected_url)]
                game = find_ready_game(pages, game_url=selected_url)
                if game is not None or not pages or monotonic() >= deadline:
                    break
                # CDP iframe attachment events arrive after connect_over_cdp
                # returns. Pump Playwright's event loop before declaring loading.
                pages[0].wait_for_timeout(200)
            emit("log", text="游戏画布已就绪。" if game else "浏览器已连接，请登录或等待游戏画布加载。")
            emit("browser_status", ready=game is not None)
        finally:
            browser.close()
    return 0


def monitor_browser(arguments, emit, check_cancel, interval=3, refresh=None):
    """Reuse one CDP client; reconnecting each tick leaves isolated worlds behind."""
    from time import monotonic, sleep
    from playwright.sync_api import sync_playwright, Error
    from .browser import connect_assistant_browser, find_ready_game, CanvasUnavailable
    from .__main__ import _matches_game_url
    from .editions import game_url
    selected_url = game_url(arguments[1] if len(arguments) > 1 else "fanza")

    with sync_playwright() as playwright:
        browser = connect_assistant_browser(playwright.chromium, Path(arguments[0]))
        if browser is None:
            return 1
        heartbeat = None
        try:
            heartbeat = browser.new_browser_cdp_session()
            while True:
                check_cancel()
                # Pump connection events even when the game page has crashed.
                try:
                    heartbeat.send("Target.getTargets")
                except Error:
                    return 1
                pages = [page for context in browser.contexts for page in context.pages
                         if _matches_game_url(page.url, selected_url)]
                try:
                    ready = find_ready_game(pages, game_url=selected_url) is not None
                except (CanvasUnavailable, Error):
                    ready = False
                emit("browser_status", ready=ready)
                deadline = monotonic() + interval
                while monotonic() < deadline:
                    check_cancel()
                    delay = min(.1, max(0, deadline - monotonic()))
                    if refresh is None:
                        sleep(delay)
                    elif refresh.wait(delay):
                        refresh.clear()
                        break
        finally:
            if heartbeat is not None:
                try:
                    heartbeat.detach()
                except Error:
                    pass
            browser.close()


def close_browser(arguments, emit):
    from playwright.sync_api import sync_playwright, Error
    from .browser import connect_assistant_browser
    with sync_playwright() as playwright:
        browser = connect_assistant_browser(playwright.chromium, Path(arguments[0]))
        if browser is not None:
            try:
                browser.new_browser_cdp_session().send("Browser.close")
            finally:
                try:
                    browser.close()
                except Error:
                    pass
    emit("log", text="助手浏览器已关闭。")
    return 0


if __name__ == "__main__":
    raise SystemExit(serve(sys.argv[1:]))
