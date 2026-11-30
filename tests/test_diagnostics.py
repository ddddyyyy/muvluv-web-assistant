from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import sleep
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from muvluv_assistant.diagnostics import TaskDiagnostics, task_diagnostics


class Emitter:
    def __init__(self):
        self.callbacks = {}

    def on(self, event, callback):
        self.callbacks.setdefault(event, []).append(callback)

    def remove_listener(self, event, callback):
        self.callbacks[event].remove(callback)

    def emit(self, event, *args):
        for callback in list(self.callbacks.get(event, [])):
            callback(*args)


class Session:
    def send(self, method):
        if method == "Browser.getVersion":
            return {"product": "Chrome/test"}
        return {"processInfo": [{"type": "browser", "id": os.getpid()}]}

    def detach(self):
        pass


class DiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.directory = self.enterContext(TemporaryDirectory())
        self.context = Emitter()
        self.page = Emitter()
        self.context.pages = [self.page]
        self.context.browser = Emitter()
        self.context.browser.new_browser_cdp_session = Session
        self.args = SimpleNamespace(command="maze", browser="chrome", rounds=3)
        self.collector = TaskDiagnostics(self.context, self.args, Path(self.directory), interval=.03)

    def records(self):
        return [json.loads(line) for line in (self.collector.directory / "events.jsonl").read_text(encoding="utf-8").splitlines()]

    def test_memory_keeps_sampling_without_game_actions_and_stops_on_close(self):
        self.collector.start()
        try:
            sleep(.12)
        finally:
            self.collector.close()
        memory = [r for r in self.records() if r["event"] == "memory"]
        self.assertGreaterEqual(len(memory), 2)
        self.assertGreater(memory[0]["system"]["physical_total"], 0)
        self.assertTrue(any(p["pid"] == os.getpid() for p in memory[0]["processes"]))
        self.assertFalse(self.collector.thread.is_alive())
        before = len(self.records())
        sleep(.06)
        self.assertEqual(len(self.records()), before)

    def test_cancel_preserves_task_log_summary_and_removes_listeners(self):
        output = StringIO()
        with redirect_stdout(output), patch("muvluv_assistant.diagnostics.TaskDiagnostics", return_value=self.collector):
            with self.assertRaises(KeyboardInterrupt):
                with task_diagnostics(self.context, self.args):
                    print("2/3 victories=2")
                    self.page.emit("crash")
                    self.page.emit("pageerror", "failed https://game.test/?token=secret")
                    raise KeyboardInterrupt
        summary = json.loads((self.collector.directory / "summary.json").read_text())
        self.assertEqual(summary["exception"], "KeyboardInterrupt")
        self.assertEqual(summary["page_crashes"], 1)
        self.assertFalse(any(self.page.callbacks.values()))
        self.assertIn("2/3 victories=2", output.getvalue())
        text = (self.collector.directory / "events.jsonl").read_text(encoding="utf-8")
        self.assertIn("2/3 victories=2", text)
        self.assertNotIn("token=secret", text)

    def test_action_metrics_do_not_change_result_and_page_probe_failure_is_nonfatal(self):
        self.collector.start()
        canvas = SimpleNamespace(evaluate=lambda *args, **kwargs: {"visibility": "visible", "js_heap": None})
        result = SimpleNamespace(canvas=canvas, image=SimpleNamespace(shape=(720, 1280, 3)))
        game = SimpleNamespace(capture=lambda: result, click=lambda *_: "clicked", _screenshot_bytes=lambda: b"png")
        original_capture = game.capture
        try:
            self.collector.bind(game)
            self.assertIs(game.capture(), result)
            self.assertEqual(game.click(1), "clicked")
            self.assertEqual(game._screenshot_bytes(), b"png")
            canvas.evaluate = lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("page unavailable"))
            self.collector.next_page_sample = 0
            self.assertIs(game.capture(), result)
            self.assertEqual(self.collector.captures, 2)
            self.assertEqual(self.collector.clicks, 1)
            self.assertEqual(self.collector.screenshot_bytes, 3)
        finally:
            self.collector.close()
        self.assertIs(game.capture, original_capture)
        self.assertTrue(any(r["event"] == "page_metrics_unavailable" for r in self.records()))

    def test_disk_failure_is_nonfatal_and_does_not_recurse_through_stderr(self):
        self.collector.start()
        try:
            with patch.object(self.collector.handler, "shouldRollover", side_effect=OSError("disk full")):
                self.collector.record("probe")
            self.assertGreaterEqual(self.collector.handler.failures, 1)
        finally:
            self.collector.close()

    def test_rotation_and_console_error_rate_are_bounded(self):
        self.collector.start()
        try:
            self.collector.handler.maxBytes = 1000
            for _ in range(50):
                self.collector.record("probe", text="x" * 300)
            self.collector.interval = 1000
            self.collector.error_window = (0, 0)
            for _ in range(100):
                self.collector.page_error("console_error", "error")
            self.assertEqual(self.collector.dropped_errors, 80)
        finally:
            self.collector.close()
        logs = list(self.collector.directory.glob("events.jsonl*"))
        self.assertLessEqual(len(logs), 3)
        self.assertTrue((self.collector.directory / "metadata.json").exists())

    def test_unavailable_diagnostics_does_not_block_task(self):
        with patch("muvluv_assistant.diagnostics.TaskDiagnostics.start", side_effect=ImportError("psutil missing")):
            with task_diagnostics(self.context, self.args) as collector:
                self.assertIsNone(collector)


@unittest.skipUnless(os.environ.get("MUVLUV_TEST_BROWSER"), "set MUVLUV_TEST_BROWSER=1 to launch Chrome")
class LiveDiagnosticsTests(unittest.TestCase):
    def test_real_chrome_memory_and_task_capture(self):
        from playwright.sync_api import sync_playwright
        from muvluv_assistant.browser import GameBrowser, Frame
        import numpy as np
        with TemporaryDirectory() as directory, sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome")
            try:
                page = browser.new_page()
                page.set_content('<canvas id="unity-canvas"></canvas>')
                args = SimpleNamespace(command="training", browser="chrome", types=["smart"])
                collector = TaskDiagnostics(page.context, args, Path(directory), interval=.1)
                collector.start()
                try:
                    game = GameBrowser(page)
                    game.capture = lambda: Frame(np.zeros((720, 1280, 3), dtype=np.uint8), page.locator("canvas"), (0, 0, 1280, 720), 0)
                    collector.bind(game)
                    game.capture()
                    # Pump Playwright so browser events arrive on its own thread.
                    page.evaluate("console.error('diagnostic fixture')")
                    page.wait_for_timeout(250)
                    from playwright.sync_api import Error
                    try:
                        page.goto("chrome://crash", timeout=1500)
                    except Error:
                        pass
                    if not collector.crashes:
                        page.wait_for_event("crash", timeout=3000)
                    sleep(.25)
                    collector.result = 0
                finally:
                    collector.close()
                metadata = json.loads((collector.directory / "metadata.json").read_text())
                records = [json.loads(line) for line in (collector.directory / "events.jsonl").read_text(encoding="utf-8").splitlines()]
                self.assertIsInstance(metadata["browser_pid"], int)
                self.assertTrue(any(r["event"] == "memory" and any(p["role"] == "renderer" for p in r["processes"]) for r in records))
                self.assertTrue(any(r["event"] == "game_page" and r["js_heap"]["used"] > 0 for r in records))
                self.assertTrue(any(r["event"] == "console_error" for r in records))
                crash_index = next(i for i, r in enumerate(records) if r["event"] == "page_crash")
                self.assertTrue(any(r["event"] == "memory" for r in records[crash_index + 1:]))
            finally:
                browser.close()
