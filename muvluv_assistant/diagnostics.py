"""Bounded, best-effort task diagnostics; Playwright stays on the task thread."""

from .runtime_log import log as print

from contextlib import contextmanager, redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from functools import wraps
import json
from importlib.metadata import version
from logging.handlers import RotatingFileHandler
import logging
import os
from pathlib import Path
import re
import sys
from threading import Event, Lock, Thread
from time import monotonic
from uuid import uuid4


INTERVAL = 5
MAX_BYTES = 8 * 1024 * 1024
PAGE_METRICS = """() => ({
    visibility: document.visibilityState, focused: document.hasFocus(),
    document_age_ms: Math.round(performance.now()),
    viewport: {width: innerWidth, height: innerHeight, device_pixel_ratio: devicePixelRatio},
    js_heap: performance.memory ? {
        used: performance.memory.usedJSHeapSize,
        total: performance.memory.totalJSHeapSize,
        limit: performance.memory.jsHeapSizeLimit
    } : null,
    wasm_bytes: globalThis.Module?.HEAPU8?.byteLength ?? null
})"""


class DiagnosticHandler(RotatingFileHandler):
    failures = 0

    def handleError(self, record):
        # Logging's default handler prints to stderr, which is itself being logged.
        self.failures += 1


def safe_text(value):
    # Never persist URL query strings, fragments, or unbounded console output.
    return re.sub(r"https?://[^\s]+", "<url>", str(value))[:2000]


def process_role(command):
    for arg in command:
        if arg.startswith("--type="):
            return arg.split("=", 1)[1]
    return "browser"


def windows_commit():
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    class MemoryStatus(ctypes.Structure):
        _fields_ = [("length", wintypes.DWORD), ("load", wintypes.DWORD)] + [
            (name, ctypes.c_ulonglong) for name in (
                "total_physical", "available_physical", "commit_limit", "commit_available",
                "total_virtual", "available_virtual", "available_extended_virtual",
            )
        ]
    status = MemoryStatus()
    status.length = ctypes.sizeof(status)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        raise OSError("GlobalMemoryStatusEx failed")
    return {"limit": status.commit_limit, "available": status.commit_available,
            "used": status.commit_limit - status.commit_available}


class MemorySampler:
    def __init__(self, psutil, root_pid, process_types=None):
        self.psutil = psutil
        self.process_types = process_types or {}
        self.root = psutil.Process(root_pid) if root_pid else None
        self.worker = psutil.Process()
        self.hosts = []
        if self.root:
            try:
                driver = self.root.parent()
                if driver and driver.name().lower().startswith("node"):
                    self.hosts.append((driver, "browser_host_driver"))
                    host = driver.parent()
                    if host and host.name().lower().startswith("python"):
                        self.hosts.append((host, "browser_host"))
            except psutil.Error:
                pass

    def sample(self):
        psutil = self.psutil
        processes, unavailable = [], []
        browser_alive = None
        candidates = [(self.worker, "task_worker"), *self.hosts]
        if self.root:
            try:
                browser_alive = self.root.is_running()
                if browser_alive:
                    candidates += [(self.root, "browser")]
                    candidates += [(p, "chrome") for p in self.root.children(recursive=True)]
            except psutil.Error:
                unavailable.append(self.root.pid)
        try:
            candidates += [(p, "task_driver") for p in self.worker.children(recursive=True)]
        except psutil.Error:
            pass
        seen = set()
        for process, role in candidates:
            if process.pid in seen:
                continue
            seen.add(process.pid)
            try:
                with process.oneshot():
                    memory = process.memory_info()
                    cpu = process.cpu_times()
                    if role == "chrome":
                        try:
                            role = process_role(process.cmdline())
                        except psutil.Error:
                            role = self.process_types.get(process.pid, "chrome_unknown")
                    processes.append({
                        "pid": process.pid, "created": process.create_time(), "role": role,
                        "rss": memory.rss, "private": getattr(memory, "private", None),
                        "vms": memory.vms, "cpu_seconds": cpu.user + cpu.system,
                    })
            except (psutil.Error, OSError):
                unavailable.append(process.pid)
        physical = psutil.virtual_memory()
        try:
            commit = windows_commit()
        except OSError:
            commit = None
        return {"processes": processes, "unavailable_pids": unavailable, "browser_alive": browser_alive,
                "system": {"physical_total": physical.total, "physical_available": physical.available,
                           "commit": commit}}


class LogTee:
    def __init__(self, stream, collector, name):
        self.stream, self.collector, self.name = stream, collector, name
        self.pending = ""

    def write(self, value):
        result = self.stream.write(value)
        self.pending += value
        while "\n" in self.pending or len(self.pending) >= 2000:
            if "\n" in self.pending and self.pending.index("\n") < 2000:
                line, self.pending = self.pending.split("\n", 1)
            else:
                line, self.pending = self.pending[:2000], self.pending[2000:]
            if line:
                self.collector.record("task_log", stream=self.name, text=safe_text(line))
        return result

    def flush(self):
        if self.pending:
            self.collector.record("task_log", stream=self.name, text=safe_text(self.pending))
            self.pending = ""
        self.stream.flush()

    def __getattr__(self, name):
        return getattr(self.stream, name)


class TaskDiagnostics:
    def __init__(self, context, args, directory=Path("artifacts/diagnostics"), interval=INTERVAL):
        self.context, self.args, self.interval = context, args, interval
        self.directory = directory / (datetime.now().strftime("%Y%m%d-%H%M%S-") + args.command + "-" + uuid4().hex[:8])
        self.stop = Event()
        self.lock = Lock()
        self.started = monotonic()
        self.captures = self.clicks = self.page_errors = self.crashes = self.dropped_errors = 0
        self.peak_rss = self.peak_private = 0
        self.capture_seconds = self.max_capture_seconds = 0
        self.screenshot_bytes = self.max_screenshot_bytes = 0
        self.result = None
        self.next_page_sample = 0
        self.error_window = (0, 0)
        self.listeners = []
        self.restores = []
        self.thread = None
        self.handler = None

    def record(self, event, **values):
        try:
            with self.lock:
                record = {"time": datetime.now(timezone.utc).isoformat(),
                          "elapsed_s": round(monotonic() - self.started, 3), "event": event, **values}
                payload = json.dumps(record, ensure_ascii=False)
                self.handler.emit(logging.LogRecord("diagnostics", logging.INFO, "", 0, payload, (), None))
        except Exception:
            # Diagnostics must never abort a game action, including on full disks.
            pass

    def start(self):
        import psutil
        self.directory.mkdir(parents=True, exist_ok=False)
        self.handler = DiagnosticHandler(self.directory / "events.jsonl", maxBytes=MAX_BYTES,
                                          backupCount=2, encoding="utf-8")
        self.handler.setFormatter(logging.Formatter("%(message)s"))
        metadata = {"schema": 1, "task": self.args.command, "interval_s": self.interval,
                    "python": sys.version.split()[0], "platform": sys.platform,
                    "playwright": version("playwright"),
                    "pid": os.getpid(), "browser": self.args.browser,
                    "task_settings": {key: getattr(self.args, key) for key in (
                        "rounds", "floor", "auto_enter", "resume", "types") if hasattr(self.args, key)}}
        manifest = Path(__file__).resolve().parents[1] / "extension" / "manifest.json"
        try:
            metadata["bundled_extension_version"] = json.loads(manifest.read_text(encoding="utf-8"))["version"]
        except (OSError, ValueError, KeyError):
            metadata["bundled_extension_version"] = None
        root_pid = None
        process_types = {}
        session = None
        try:
            session = self.context.browser.new_browser_cdp_session()
            metadata["version"] = session.send("Browser.getVersion").get("product")
            for process in session.send("SystemInfo.getProcessInfo").get("processInfo", []):
                process_types[int(process["id"])] = process["type"].lower()
                if process["type"] == "browser":
                    root_pid = int(process["id"])
        except Exception as exc:
            metadata["browser_probe_error"] = safe_text(exc)
        finally:
            if session:
                try:
                    session.detach()
                except Exception:
                    pass
        metadata["browser_pid"] = root_pid
        metadata["browser_memory_available"] = root_pid is not None
        if root_pid:
            try:
                # Record switch names only; exclude profile paths, URLs and credentials.
                metadata["browser_switches"] = [arg.split("=", 1)[0] for arg in psutil.Process(root_pid).cmdline()
                                                if arg.startswith("--")]
            except psutil.Error:
                metadata["browser_switches_unavailable"] = True
        (self.directory / "metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
        self.sampler = MemorySampler(psutil, root_pid, process_types)
        for page in self.context.pages:
            self.watch_page(page)
        self.listen(self.context, "page", self.watch_page)
        self.listen(self.context.browser, "disconnected", lambda *_: self.record("browser_disconnected"))
        self.record("started", browser_pid=root_pid)
        self.sample()
        self.thread = Thread(target=self.monitor, name="task-memory-diagnostics", daemon=True)
        self.thread.start()

    def listen(self, emitter, event, callback):
        emitter.on(event, callback)
        self.listeners.append((emitter, event, callback))

    def watch_page(self, page):
        self.listen(page, "crash", lambda *_: self.page_crashed())
        self.listen(page, "close", lambda *_: self.record("page_closed"))
        self.listen(page, "pageerror", lambda error: self.page_error("page_error", error))
        self.listen(page, "console", lambda message: self.page_error("console_error", message.text)
                    if message.type == "error" else None)

    def page_crashed(self):
        self.crashes += 1
        self.record("page_crash")

    def page_error(self, event, error):
        self.page_errors += 1
        now = monotonic()
        start, count = self.error_window
        if now - start >= self.interval:
            start, count = now, 0
        if count < 20:
            self.record(event, text=safe_text(error))
        else:
            self.dropped_errors += 1
        self.error_window = start, count + 1

    def sample(self):
        try:
            sample = self.sampler.sample()
            self.peak_rss = max(self.peak_rss, sum(p["rss"] for p in sample["processes"]))
            self.peak_private = max(self.peak_private, sum(p["private"] or 0 for p in sample["processes"]))
            self.record("memory", **sample, captures=self.captures, clicks=self.clicks,
                        capture_seconds=self.capture_seconds, max_capture_seconds=self.max_capture_seconds,
                        screenshot_bytes=self.screenshot_bytes, max_screenshot_bytes=self.max_screenshot_bytes)
        except Exception as exc:
            self.record("sampling_error", text=safe_text(exc))

    def monitor(self):
        while not self.stop.wait(self.interval):
            self.sample()

    def bind(self, game):
        names = ["capture", "click"]
        if hasattr(game, "_screenshot_bytes"):
            names.append("_screenshot_bytes")
        for name in names:
            original = getattr(game, name)
            previous = game.__dict__.get(name)
            had_override = name in game.__dict__

            def wrap(original, name):
                @wraps(original)
                def action(*args, **kwargs):
                    started = monotonic()
                    try:
                        result = original(*args, **kwargs)
                    except Exception as exc:
                        self.page_error("action_error", f"{name}: {exc}")
                        raise
                    if name == "click":
                        self.clicks += 1
                    elif name == "_screenshot_bytes":
                        self.screenshot_bytes += len(result)
                        self.max_screenshot_bytes = max(self.max_screenshot_bytes, len(result))
                    else:
                        self.captures += 1
                        duration = monotonic() - started
                        self.capture_seconds += duration
                        self.max_capture_seconds = max(self.max_capture_seconds, duration)
                        if monotonic() >= self.next_page_sample:
                            self.next_page_sample = monotonic() + self.interval
                            try:
                                metrics = result.canvas.evaluate(PAGE_METRICS, timeout=1000)
                                self.record("game_page", **metrics, normalized_width=result.image.shape[1],
                                            normalized_height=result.image.shape[0])
                            except Exception as exc:
                                self.record("page_metrics_unavailable", text=safe_text(exc))
                    return result
                return action
            setattr(game, name, wrap(original, name))
            self.restores.append((game, name, had_override, previous))

    def close(self, exception=None):
        self.stop.set()
        if self.thread:
            self.thread.join(timeout=2)
        for game, name, had_override, previous in self.restores:
            if had_override:
                setattr(game, name, previous)
            else:
                delattr(game, name)
        for emitter, event, callback in self.listeners:
            try:
                emitter.remove_listener(event, callback)
            except Exception:
                pass
        if self.handler:
            if hasattr(self, "sampler") and not (self.thread and self.thread.is_alive()):
                self.sample()
            summary = {"result": self.result, "exception": type(exception).__name__ if exception else None,
                       "exception_message": safe_text(exception) if exception else None,
                       "elapsed_s": round(monotonic() - self.started, 3), "captures": self.captures,
                       "clicks": self.clicks, "page_crashes": self.crashes, "page_errors": self.page_errors,
                       "dropped_errors": self.dropped_errors, "peak_process_rss_sum": self.peak_rss,
                       "peak_process_private_sum": self.peak_private,
                       "capture_seconds": self.capture_seconds, "max_capture_seconds": self.max_capture_seconds,
                       "screenshot_bytes": self.screenshot_bytes, "max_screenshot_bytes": self.max_screenshot_bytes,
                       "log_write_failures": self.handler.failures}
            self.record("finished", **summary)
            try:
                (self.directory / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
            finally:
                with self.lock:
                    self.handler.close()
                    self.handler = None


@contextmanager
def task_diagnostics(context, args):
    if args.command not in {"maze", "training", "progress"}:
        yield None
        return
    collector = TaskDiagnostics(context, args)
    try:
        collector.start()
    except Exception as exc:
        try:
            collector.close(exc)
        except Exception:
            pass
        print(f"诊断日志未启用：{safe_text(exc)}", file=sys.stderr)
        yield None
        return
    print(f"诊断日志：{collector.directory.resolve()}", flush=True)
    stdout, stderr = LogTee(sys.stdout, collector, "stdout"), LogTee(sys.stderr, collector, "stderr")
    exception = None
    try:
        with redirect_stdout(stdout), redirect_stderr(stderr):
            yield collector
    except BaseException as exc:
        exception = exc
        raise
    finally:
        try:
            stdout.flush()
            stderr.flush()
            collector.close(exception)
        except Exception:
            pass
