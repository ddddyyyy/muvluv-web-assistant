from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from playwright.sync_api import Error

from muvluv_assistant.browser import CanvasLayoutChanged, CanvasUnavailable, GameBrowser


class BrowserResourceTests(unittest.TestCase):
    def test_repeated_failed_screenshots_detach_each_session_before_retry(self):
        sessions = [Mock() for _ in range(10)]
        for session in sessions:
            session.send.side_effect = Error("capture failed")
        page = SimpleNamespace(
            context=SimpleNamespace(new_cdp_session=Mock(side_effect=sessions)),
            screenshot=Mock(return_value=b"fallback"),
        )
        game = GameBrowser(page)
        for _ in sessions:
            self.assertEqual(game._screenshot_bytes(), b"fallback")
            self.assertIsNone(game._cdp)
        for session in sessions:
            session.detach.assert_called_once()
        self.assertEqual(page.screenshot.call_count, 10)

    def test_detach_failure_does_not_break_screenshot_fallback(self):
        session = Mock()
        session.send.side_effect = Error("target crashed")
        session.detach.side_effect = Error("already detached")
        game = GameBrowser(SimpleNamespace(
            context=SimpleNamespace(new_cdp_session=lambda _: session),
            screenshot=lambda **_: b"fallback",
        ))
        self.assertEqual(game._screenshot_bytes(), b"fallback")
        self.assertIsNone(game._cdp)

    def test_successful_screenshots_keep_reusing_one_session(self):
        session = Mock()
        session.send.return_value = {"data": "b2s="}
        context = SimpleNamespace(new_cdp_session=Mock(return_value=session))
        game = GameBrowser(SimpleNamespace(context=context))
        self.assertEqual(game._screenshot_bytes(), b"ok")
        self.assertEqual(game._screenshot_bytes(), b"ok")
        context.new_cdp_session.assert_called_once()
        session.detach.assert_not_called()

    def test_iframe_handles_are_released_on_each_geometry_failure(self):
        for failure in ("offset", "viewport", "clipped", "hit"):
            with self.subTest(failure=failure):
                handle = Mock()
                handle.evaluate.side_effect = [Error("offset failed")] if failure == "offset" else [[0, 0, 1, 1], False]
                root = SimpleNamespace(parent_frame=None, evaluate=Mock(return_value=[100, 100]))
                if failure == "viewport":
                    root.evaluate.side_effect = Error("viewport failed")
                elif failure == "clipped":
                    root.evaluate.return_value = [40, 40]
                owner = SimpleNamespace(parent_frame=root, evaluate=lambda _: [100, 100], frame_element=lambda: handle)
                canvas = SimpleNamespace(evaluate=Mock(side_effect=[{"x": 0, "y": 0, "width": 50, "height": 50}, True]))
                expected = CanvasLayoutChanged if failure == "clipped" else CanvasUnavailable if failure == "hit" else Error
                with self.assertRaises(expected):
                    GameBrowser._box(canvas, owner, (0.5, 0.5) if failure == "hit" else None)
                handle.dispose.assert_called_once()

    def test_cleanup_failure_preserves_original_geometry_error(self):
        handle = Mock()
        handle.evaluate.side_effect = Error("original geometry failure")
        handle.dispose.side_effect = Error("frame already gone")
        root = SimpleNamespace(parent_frame=None)
        owner = SimpleNamespace(parent_frame=root, evaluate=lambda _: [100, 100], frame_element=lambda: handle)
        canvas = SimpleNamespace(evaluate=lambda *_, **__: {"x": 0, "y": 0, "width": 50, "height": 50})
        with self.assertRaisesRegex(Error, "original geometry failure"):
            GameBrowser._box(canvas, owner)

    def test_successful_geometry_releases_handle_once(self):
        handle = Mock()
        handle.evaluate.return_value = [10, 20, 1, 1]
        root = SimpleNamespace(parent_frame=None, evaluate=lambda _: [200, 200])
        owner = SimpleNamespace(parent_frame=root, evaluate=lambda _: [100, 100], frame_element=lambda: handle)
        canvas = SimpleNamespace(evaluate=lambda *_, **__: {"x": 0, "y": 0, "width": 50, "height": 50})
        self.assertEqual(GameBrowser._box(canvas, owner), (10, 20, 50, 50))
        handle.dispose.assert_called_once()
