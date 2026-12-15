import base64
from types import SimpleNamespace
import unittest
from unittest.mock import ANY, Mock, call, patch

import cv2
import numpy as np

from muvluv_assistant.__main__ import _find_or_open_game_page, _wait_for_open_game, open_browser, parse_args, run_maze
from muvluv_assistant.browser import (
    DEFAULT_PROFILE, GAME_URL, CanvasNotReady, CanvasUnavailable, GameBrowser, find_ready_game,
)
from muvluv_assistant.maze import Kind, Observation, Scene
from muvluv_assistant.vision import HEIGHT, WIDTH


class FakeFrameElement:
    def __init__(self, on_scroll):
        self._on_scroll = on_scroll
        self.disposed = False

    def scroll_into_view_if_needed(self):
        self._on_scroll()

    def dispose(self):
        self.disposed = True


class FakeCanvas:
    def count(self):
        return 1

    def is_visible(self):
        return True


class FakeFrame:
    def __init__(self, url: str, parent_frame=None, on_scroll=None):
        self.url = url
        self.parent_frame = parent_frame
        self._on_scroll = on_scroll

    def evaluate(self, _expr):
        return 1234.5

    def frame_element(self):
        return FakeFrameElement(self._on_scroll)


class FakeCDP:
    def __init__(self, png_bytes: bytes):
        self._png_bytes = png_bytes

    def send(self, method: str, _params: dict):
        assert method == "Page.captureScreenshot"
        return {"data": base64.b64encode(self._png_bytes).decode("ascii")}


class FakeContext:
    def __init__(self, png_bytes: bytes):
        self._png_bytes = png_bytes

    def new_cdp_session(self, _page):
        return FakeCDP(self._png_bytes)


class FakePage:
    def __init__(self, url: str, frames: list, png_bytes: bytes, inner_size=(1600, 900)):
        self.url = url
        self.frames = frames
        self.viewport_size = None
        self.context = FakeContext(png_bytes)
        self._inner_size = inner_size
        self.goto_calls: list[str] = []

    def evaluate(self, _expr):
        return {"width": self._inner_size[0], "height": self._inner_size[1]}

    def goto(self, url: str, wait_until: str = "domcontentloaded"):
        self.url = url
        self.goto_calls.append(url)


class BrowserCdpTests(unittest.TestCase):
    def test_maze_start_waits_for_iframe_and_ignores_menu_reexposed_after_selecting_normal_area(self):
        menu = Scene("quest-menu", Kind.NAVIGATE, ("menu",), "menu", ("normal-area",))
        normal = Scene("normal-area", Kind.NAVIGATE, ("normal",), "normal", ("entry",))
        entry = Scene("entry", Kind.ENTRY, ("entry",), "entry", ("ready",))
        ready = Scene("ready", Kind.READY, ("ready",), "ready", ("end",))
        frames = iter([None, menu, menu, normal, normal, menu, menu, entry, entry, ready, ready])
        targets = {menu: (1, 1), normal: (2, 2), entry: (3, 3)}
        clicks = []
        waits = []

        def capture():
            try:
                scene = next(frames)
            except StopIteration as exc:
                raise CanvasUnavailable("end of startup replay") from exc
            if scene is None:
                raise CanvasNotReady("iframe not loaded")
            return SimpleNamespace(image=scene)

        game = SimpleNamespace(
            page=SimpleNamespace(wait_for_timeout=waits.append),
            capture=capture, click=lambda frame, point, **options: clicks.append(point),
        )
        vision = SimpleNamespace(
            scenes=[ready], finish_shop=False, shop_profile=None,
            observe=lambda scene, floor: Observation(scene, targets.get(scene)),
        )
        with patch("muvluv_assistant.__main__.sleep"):
            self.assertEqual(run_maze(game, vision, 1, None, auto_enter=True), 1)
        self.assertEqual(clicks, list(targets.values()))
        self.assertEqual(waits, [400])

    def test_canvas_discovery_distinguishes_loading_from_multiple_visible_targets(self):
        count = 0
        selector = "canvas#unity-canvas:visible"

        def locator(actual_selector):
            self.assertEqual(actual_selector, selector)
            return SimpleNamespace(count=lambda: count)

        owner = SimpleNamespace(
            url="https://api-game.muvluv-girls-garden.com/Content/Atom/?adult=True",
            locator=locator,
        )
        game = GameBrowser(SimpleNamespace(url=GAME_URL, frames=[owner]))
        with self.assertRaises(CanvasNotReady):
            game._canvas()
        count = 1
        self.assertIs(game._canvas()[1], owner)
        count = 2
        with self.assertRaisesRegex(CanvasUnavailable, "several visible"):
            game._canvas()

    def test_training_uses_loaded_tab_even_if_an_earlier_match_has_no_canvas(self):
        unloaded = SimpleNamespace(url=GAME_URL, frames=[])
        owner = SimpleNamespace(
            url="https://api-game.muvluv-girls-garden.com/Content/Atom",
            locator=lambda _: FakeCanvas(),
        )
        loaded = SimpleNamespace(url=GAME_URL, frames=[owner])
        self.assertIs(find_ready_game([unloaded, loaded]).page, loaded)

    def test_browser_checks_for_a_new_game_tab_after_login(self):
        login = SimpleNamespace(url="https://example.com/login")
        context = SimpleNamespace(pages=[login])
        owner = SimpleNamespace(
            url="https://api-game.muvluv-girls-garden.com/Content/Atom",
            locator=lambda _: FakeCanvas(),
        )

        def wait_for_timeout(milliseconds):
            self.assertEqual(milliseconds, 400)
            context.pages.append(page)

        page = SimpleNamespace(url=GAME_URL, frames=[owner])
        login.wait_for_timeout = wait_for_timeout
        self.assertIs(_wait_for_open_game(context).page, page)

    def test_capture_supports_none_viewport_and_dpi_scaled_cdp_screenshot(self):
        # 1.5x device-pixel screenshot for a 1600x900 CSS viewport -> 2400x1350
        img = np.zeros((1350, 2400, 3), dtype=np.uint8)
        # Paint canvas region (CSS x=160, y=90, w=1280, h=720 -> px x=240..2160, y=135..1215)
        img[135:1215, 240:2160] = [0x67, 0x45, 0x23]
        ok, buf = cv2.imencode(".png", img)
        self.assertTrue(ok)

        owner = FakeFrame("https://api-game.muvluv-girls-garden.com/Content/Atom")
        page = FakePage(GAME_URL, [owner], buf.tobytes(), inner_size=(1600, 900))
        gb = GameBrowser(page)
        canvas = FakeCanvas()

        with (
            patch.object(gb, "_canvas", return_value=(canvas, owner)),
            patch.object(gb, "_box", return_value=(160.0, 90.0, 1280.0, 720.0)),
        ):
            frame = gb.capture()

        self.assertEqual(frame.image.shape[:2], (HEIGHT, WIDTH))
        self.assertEqual(frame.image[10, 10].tolist(), [0x67, 0x45, 0x23])
        self.assertEqual(frame.box, (160, 90, 1280, 720))

    def test_capture_scrolls_clipped_canvas_into_view(self):
        img = np.full((1000, 1600, 3), 0x42, dtype=np.uint8)
        ok, buf = cv2.imencode(".png", img)
        self.assertTrue(ok)

        scrolled = []
        root = FakeFrame(GAME_URL)
        owner = FakeFrame("https://api-game.muvluv-girls-garden.com/Content/Atom", parent_frame=root, on_scroll=lambda: scrolled.append(True))
        page = FakePage(GAME_URL, [root, owner], buf.tobytes(), inner_size=(1600, 1000))
        gb = GameBrowser(page)
        canvas = FakeCanvas()

        from muvluv_assistant.browser import CanvasLayoutChanged
        calls = 0

        def fake_box(*_args):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise CanvasLayoutChanged("clipped")
            return (100.0, 50.0, 1280.0, 720.0)

        with (
            patch.object(gb, "_canvas", return_value=(canvas, owner)),
            patch.object(gb, "_box", side_effect=fake_box),
        ):
            frame = gb.capture()

        self.assertEqual(scrolled, [True])
        self.assertEqual(frame.box, (100, 50, 1280, 720))

    def test_find_or_open_game_page_reuses_existing_tab(self):
        existing = FakePage(f"{GAME_URL}/?foo=bar", [], b"")
        other = FakePage("https://example.com", [], b"")
        opened = []
        result = _find_or_open_game_page([other, existing], lambda: opened.append(True) or other)
        self.assertIs(result, existing)
        self.assertEqual(opened, [])

    def test_find_or_open_game_page_opens_new_tab_when_missing(self):
        other = FakePage("https://example.com", [], b"")
        new_tab = FakePage("about:blank", [], b"")
        result = _find_or_open_game_page([other], lambda: new_tab)
        self.assertIs(result, new_tab)
        self.assertEqual(new_tab.goto_calls, [GAME_URL])

    def test_browser_commands_default_to_the_same_dedicated_chrome_profile(self):
        for command in ("capture", "maze", "training"):
            with self.subTest(command=command):
                args = parse_args([command])
                self.assertEqual(args.browser, "chrome")
                self.assertEqual(args.profile, DEFAULT_PROFILE)
                self.assertFalse(hasattr(args, "cdp_url"))

    def test_automatic_maze_waits_for_login_in_the_dedicated_window(self):
        args = parse_args(["maze", "--auto-enter"])
        profiles = []
        module = "muvluv_assistant.__main__"
        with (
            patch(f"{module}.sync_playwright") as playwright,
            patch(f"{module}.open_assistant_browser") as launch,
            patch(f"{module}._find_or_open_game_page"),
            patch(f"{module}._wait_for_open_game") as wait,
            patch(f"{module}.run_maze", return_value=0) as run,
            patch(f"{module}.sys.stdin") as stdin,
            patch("builtins.input", return_value="") as prompt,
        ):
            stdin.isatty.return_value = False
            context = launch.return_value.__enter__.return_value
            page = SimpleNamespace()
            wait.side_effect = [CanvasNotReady("login needed"), page]

            self.assertEqual(open_browser(args, profiles), 0)

            launch.assert_called_once_with(playwright.return_value.__enter__.return_value.chromium, DEFAULT_PROFILE, "chrome")
            self.assertEqual(wait.call_args_list, [call(context, game_url=GAME_URL), call(context, game_url=GAME_URL)])
            prompt.assert_called_once()
            run.assert_called_once_with(page, profiles, 1, None, auto_enter=True, resume=False, floor=None, unlock_relics=False, task_state=ANY)
            launch.return_value.__exit__.assert_called_once()


class NativeClickCoordinateTests(unittest.TestCase):
    def test_numpy_coordinates_are_native_floats_at_browser_boundary(self):
        from muvluv_assistant.browser import Frame
        try:
            from playwright._impl._js_handle import serialize_argument
        except ImportError:
            from playwright._impl.js_handle import serialize_argument
        page=SimpleNamespace(mouse=Mock())
        game=GameBrowser(page)
        owner=Mock()
        owner.evaluate.return_value=1.
        canvas=object()
        frame=Frame(np.zeros((720,1280,3),np.uint8),canvas,(10,20,1280,720),1.)
        targets=[]
        def box(canvas,owner,target=None):
            if target is not None:
                serialize_argument(target)
                self.assertTrue(all(type(value) is float for value in target))
                targets.append(target)
            return (10,20,1280,720)
        with patch.object(game,"_canvas",return_value=(canvas,owner)),patch.object(game,"_box",side_effect=box):
            game.click(frame,(np.float32(919.26385),np.float64(527.5)))
        self.assertEqual(len(targets),1)
        self.assertTrue(all(type(value) is float for value in page.mouse.click.call_args.args))
