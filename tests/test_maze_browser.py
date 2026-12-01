import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

from muvluv_assistant.__main__ import run_maze
from muvluv_assistant.browser import (
    CANVAS_HOST, GAME_URL, VIEWPORT, CanvasUnavailable, GameBrowser, open_assistant_browser,
    _launch_assistant_browser,
)
from muvluv_assistant.maze import Kind, Observation, Scene
from muvluv_assistant.vision import HEIGHT, WIDTH


CANVAS_URL = f"https://{CANVAS_HOST}/Content/Atom"
FRAME_URL = "https://example.test/frame"
CANVAS = """
<canvas id="unity-canvas" width="1280" height="720"
        style="width:640px;height:360px"></canvas>
<script>
const canvas = document.querySelector("canvas");
const ctx = canvas.getContext("2d");
ctx.fillStyle = "#234567";
ctx.fillRect(0, 0, 1280, 720);
canvas.addEventListener("click", (event) => {
    canvas.dataset.clicked = [event.offsetX, event.offsetY].join(",");
});
</script>
"""


@unittest.skipUnless(os.environ.get("MUVLUV_TEST_BROWSER"), "set MUVLUV_TEST_BROWSER=1 to launch Chrome")
class BrowserTests(unittest.TestCase):
    def setUp(self):
        playwright = self.enterContext(sync_playwright())
        chrome = playwright.chromium.launch(channel="chrome")
        self.addCleanup(chrome.close)
        self.page = chrome.new_page(viewport=VIEWPORT, device_scale_factor=1.5)
        self.page.route(GAME_URL, lambda route: route.fulfill(
            content_type="text/html", body=f'<iframe src="{FRAME_URL}" style="width:900px;height:600px"></iframe>'
        ))
        self.page.route(FRAME_URL, lambda route: route.fulfill(
            content_type="text/html", body=f'<iframe src="{CANVAS_URL}" style="width:800px;height:500px"></iframe>'
        ))
        self.page.route(CANVAS_URL, lambda route: route.fulfill(content_type="text/html", body=CANVAS))
        self.page.goto(GAME_URL, wait_until="load")
        self.browser = GameBrowser(self.page)

    def test_css_pixel_click_with_nested_iframes_and_device_scaling(self):
        frame = self.browser.capture()
        self.assertEqual(frame.image.shape[:2], (HEIGHT, WIDTH))
        self.assertEqual(frame.image[15, 15].tolist(), [0x67, 0x45, 0x23])
        self.browser.click(frame, (640, 360))
        self.assertEqual(frame.canvas.get_attribute("data-clicked"), "320,180")

    def test_moved_canvas_invalidates_prior_capture(self):
        frame = self.browser.capture()
        self.page.locator("iframe").evaluate("element => { element.style.marginLeft = '50px'; }")
        with self.assertRaisesRegex(CanvasUnavailable, "moved"):
            self.browser.click(frame, (640, 360))
        self.assertIsNone(frame.canvas.get_attribute("data-clicked"))

    def test_maze_resumes_after_resize_invalidates_a_step_click(self):
        ready = Scene("ready", Kind.READY, (), "start", ("step",))
        step = Scene("step", Kind.STEP, (), "route", ("victory",))
        victory = Scene("victory", Kind.VICTORY, ())
        canvas = self.browser.capture().canvas
        canvas.evaluate("""canvas => {
            const ctx = canvas.getContext('2d');
            canvas.dataset.steps = '0';
            canvas.addEventListener('click', () => {
                const steps = Number(canvas.dataset.steps) + 1;
                canvas.dataset.steps = String(steps);
                ctx.fillStyle = steps === 1 ? '#ff0000' : '#00ff00';
                ctx.fillRect(0, 0, 1280, 720);
            });
        }""")

        def observe(image, floor=None):
            color = tuple(image[100, 100])
            scene = {(0x67, 0x45, 0x23): ready, (0, 0, 255): step, (0, 255, 0): victory}[color]
            return Observation(scene, (640, 360))

        vision = SimpleNamespace(scenes=[ready], finish_shop=False, shop_profile=None, observe=observe)
        click = self.browser.click
        resized = False
        restored = False

        def resize_before_click(frame, point, *, hold_ms=0):
            nonlocal resized
            if not resized and canvas.get_attribute("data-steps") == "1":
                resized = True
                self.page.set_viewport_size({"width": 580, "height": 330})
            click(frame, point, hold_ms=hold_ms)

        def restore_while_waiting(_):
            nonlocal restored
            restored = True
            self.assertEqual(canvas.get_attribute("data-steps"), "1")
            self.page.set_viewport_size({"width": 1200, "height": 800})
            self.page.locator("iframe").evaluate("element => { element.style.marginLeft = '50px'; }")

        with (
            patch.object(self.browser, "click", side_effect=resize_before_click),
            patch.object(self.page, "wait_for_timeout", side_effect=restore_while_waiting),
        ):
            self.assertEqual(run_maze(self.browser, vision, 1, None), 0)

        self.assertTrue(resized and restored)
        self.assertEqual(canvas.get_attribute("data-steps"), "2")

    def test_overlay_blocks_click(self):
        frame = self.browser.capture()
        self.page.evaluate("""() => {
            const overlay = document.createElement('div');
            overlay.style = 'position:fixed;inset:0;background:white';
            document.body.append(overlay);
        }""")
        with self.assertRaisesRegex(CanvasUnavailable, "hit test"):
            self.browser.click(frame, (640, 360))
        self.assertIsNone(frame.canvas.get_attribute("data-clicked"))


@unittest.skipUnless(os.environ.get("MUVLUV_TEST_BROWSER"), "set MUVLUV_TEST_BROWSER=1 to launch Chrome")
class AssistantBrowserTests(unittest.TestCase):
    def test_dedicated_chrome_loads_voice_controls_and_retains_profile_on_restart(self):
        with TemporaryDirectory() as directory, sync_playwright() as playwright:
            profile = Path(directory) / "game profile"
            for repeat in (False, True):
                with _launch_assistant_browser(playwright.chromium, profile, "chrome") as context:
                    page = context.pages[0]
                    self.assertIsNone(page.viewport_size)
                    page.route(GAME_URL, lambda route: route.fulfill(
                        content_type="text/html", body="<p>Test game</p>"
                    ))
                    page.goto(GAME_URL)
                    expect(page.locator("muvluv-audio-controls")).to_be_visible()
                    worker = next(iter(context.service_workers), None)
                    if worker is None:
                        worker = context.wait_for_event("serviceworker", timeout=5000)
                    if not repeat:
                        page.evaluate("localStorage.setItem('game-ready', 'yes')")
                        worker.evaluate("chrome.storage.local.set({continueVoice: false})")
                    else:
                        self.assertEqual(page.evaluate("localStorage.getItem('game-ready')"), "yes")
                        self.assertEqual(worker.evaluate("chrome.storage.local.get('continueVoice')"), {"continueVoice": False})
                    page.goto("chrome://version/")
                    command_line = page.locator("#command_line").inner_text()
                    self.assertIn("--remote-debugging-pipe", command_line)
                    self.assertIn("--remote-debugging-port=0", command_line)
                    self.assertEqual(Path(page.locator("#profile_path").inner_text()).parent, profile.resolve())
                    page.goto(GAME_URL)
                    page.evaluate("window.takeoverProbe = 42")
                    with open_assistant_browser(playwright.chromium, profile, "chrome") as reused:
                        game = next(tab for tab in reused.pages if tab.url == GAME_URL)
                        self.assertEqual(game.evaluate("window.takeoverProbe"), 42)
                    self.assertFalse(page.is_closed())
                    self.assertEqual(page.evaluate("window.takeoverProbe"), 42)
