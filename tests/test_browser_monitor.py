from contextlib import nullcontext
from pathlib import Path
import os
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from muvluv_assistant.browser import GAME_URL
from muvluv_assistant.gui_worker import monitor_browser


class BrowserMonitorTests(unittest.TestCase):
    def test_manual_refresh_wakes_existing_monitor_without_reconnecting(self):
        from threading import Event
        refresh = Event()
        refresh.set()
        browser = SimpleNamespace(
            contexts=[SimpleNamespace(pages=[SimpleNamespace(url=GAME_URL)])],
            new_browser_cdp_session=Mock(), close=Mock(),
        )
        events = []

        def cancel():
            if len(events) >= 2:
                raise KeyboardInterrupt

        with (patch("playwright.sync_api.sync_playwright"),
              patch("muvluv_assistant.browser.connect_assistant_browser", return_value=browser) as connect,
              patch("muvluv_assistant.browser.find_ready_game", return_value=object())):
            with self.assertRaises(KeyboardInterrupt):
                monitor_browser(["profile"], lambda *a, **k: events.append(k), cancel, refresh=refresh)
        connect.assert_called_once()
        self.assertEqual(len(events), 2)
        self.assertFalse(refresh.is_set())

    def test_repeated_checks_reuse_one_connection_and_cleanup_when_cancelled(self):
        heartbeat = Mock()
        browser = SimpleNamespace(
            contexts=[SimpleNamespace(pages=[SimpleNamespace(url=GAME_URL)])],
            new_browser_cdp_session=Mock(return_value=heartbeat), close=Mock(),
        )
        events = []

        def cancel():
            if len(events) >= 4:
                raise KeyboardInterrupt

        with (patch("playwright.sync_api.sync_playwright"),
              patch("muvluv_assistant.browser.connect_assistant_browser", return_value=browser) as connect,
              patch("muvluv_assistant.browser.find_ready_game", return_value=object()) as ready):
            with self.assertRaises(KeyboardInterrupt):
                monitor_browser(["profile"], lambda kind, **values: events.append((kind, values)), cancel, interval=0)
        connect.assert_called_once()
        self.assertEqual(ready.call_count, 4)
        self.assertEqual(events, [("browser_status", {"ready": True})] * 4)
        heartbeat.detach.assert_called_once()
        browser.close.assert_called_once()

    def test_missing_browser_exits_so_gui_can_retry(self):
        with (patch("playwright.sync_api.sync_playwright"),
              patch("muvluv_assistant.browser.connect_assistant_browser", return_value=None)):
            self.assertEqual(monitor_browser(["profile"], Mock(), Mock()), 1)

    def test_crashed_page_keeps_monitor_connection_and_reports_unready(self):
        from playwright.sync_api import Error
        browser = SimpleNamespace(
            contexts=[SimpleNamespace(pages=[SimpleNamespace(url=GAME_URL)])],
            new_browser_cdp_session=Mock(), close=Mock(),
        )
        events = []

        def cancel():
            if len(events) >= 2:
                raise KeyboardInterrupt

        with (patch("playwright.sync_api.sync_playwright"),
              patch("muvluv_assistant.browser.connect_assistant_browser", return_value=browser) as connect,
              patch("muvluv_assistant.browser.find_ready_game", side_effect=Error("page crashed"))):
            with self.assertRaises(KeyboardInterrupt):
                monitor_browser(["profile"], lambda kind, **values: events.append((kind, values)), cancel, interval=0)
        connect.assert_called_once()
        self.assertEqual(events, [("browser_status", {"ready": False})] * 2)

    def test_closed_browser_disconnects_client(self):
        from playwright.sync_api import Error
        heartbeat = Mock()
        heartbeat.send.side_effect = Error("browser closed")
        browser = SimpleNamespace(new_browser_cdp_session=lambda: heartbeat, close=Mock())
        with (patch("playwright.sync_api.sync_playwright"),
              patch("muvluv_assistant.browser.connect_assistant_browser", return_value=browser)):
            self.assertEqual(monitor_browser(["profile"], Mock(), Mock()), 1)
        browser.close.assert_called_once()


@unittest.skipUnless(os.environ.get("MUVLUV_TEST_BROWSER"), "set MUVLUV_TEST_BROWSER=1 to launch Chrome")
class LiveMonitorTests(unittest.TestCase):
    def test_thirty_polls_do_not_create_thirty_isolated_worlds(self):
        from playwright.sync_api import sync_playwright
        with TemporaryDirectory() as directory, sync_playwright() as p:
            context = p.chromium.launch_persistent_context(
                directory, channel="chrome", headless=True, args=["--remote-debugging-port=0"],
            )
            try:
                page = context.pages[0]
                page.set_content('<canvas></canvas><iframe srcdoc="<canvas></canvas>"></iframe>')
                page.frame_locator("iframe").locator("canvas").count()
                observer = context.new_cdp_session(page)
                worlds = set()
                observer.on("Runtime.executionContextCreated", lambda e: worlds.add(e["context"]["id"])
                            if "__playwright_utility_world" in e["context"]["name"] else None)
                observer.send("Runtime.enable")
                page.wait_for_timeout(100)
                initial = len(worlds)
                events = []

                def ready(pages):
                    for frame in pages[0].frames:
                        frame.locator("canvas").count()
                    return object()

                def cancel():
                    if len(events) >= 30:
                        raise KeyboardInterrupt

                with (patch("playwright.sync_api.sync_playwright", return_value=nullcontext(p)),
                      patch("muvluv_assistant.__main__._matches_game_url", return_value=True),
                      patch("muvluv_assistant.browser.find_ready_game", side_effect=ready)):
                    with self.assertRaises(KeyboardInterrupt):
                        monitor_browser([directory], lambda *args, **kwargs: events.append(kwargs), cancel, interval=0)
                page.wait_for_timeout(100)
                self.assertEqual(len(events), 30)
                self.assertEqual(initial, 2)
                self.assertEqual(len(worlds), initial + 2)
            finally:
                context.close()
