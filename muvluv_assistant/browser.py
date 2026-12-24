"""Capture and operate the game canvas through Playwright."""

import base64
from contextlib import contextmanager
from dataclasses import dataclass
import math
import os
from pathlib import Path
import sys
import subprocess
from time import monotonic, sleep
from urllib.parse import urlsplit

import cv2
import numpy as np
from playwright.sync_api import (
    BrowserType, CDPSession, Error as PlaywrightError, Frame as BrowserFrame, Locator, Page,
)

from .vision import HEIGHT, WIDTH
from .runtime import FROZEN, WORKSPACE, executable_command

GAME_URL = "https://play.games.dmm.co.jp/game/muvluv_ggx_538269"
CANVAS_HOST = "api-game.muvluv-girls-garden.com"
VIEWPORT = {"width": 1600, "height": 1000}
DEFAULT_PROFILE = Path(".local/browser-profile")
VOICE_EXTENSION = Path(__file__).resolve().parents[1] / "extension"
Box = tuple[float, float, float, float]


class CanvasUnavailable(RuntimeError):
    pass


class CanvasNotReady(CanvasUnavailable):
    pass


class CanvasLayoutChanged(CanvasUnavailable):
    """Canvas geometry is temporarily unusable or no longer matches the capture."""


def _dedicated_profile(profile: Path) -> Path:
    profile = profile.expanduser().resolve()
    home = Path.home()
    if sys.platform == "win32":
        local = Path(os.environ.get("LOCALAPPDATA") or home / "AppData/Local")
        everyday_profiles = (local / "Google/Chrome/User Data", local / "Chromium/User Data")
    elif sys.platform == "darwin":
        support = home / "Library/Application Support"
        everyday_profiles = (support / "Google/Chrome", support / "Chromium")
    else:
        config = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")
        chrome_config = Path(os.environ.get("CHROME_CONFIG_HOME") or config)
        everyday_profiles = (chrome_config / "google-chrome", config / "chromium")
    if os.environ.get("CHROME_USER_DATA_DIR"):
        everyday_profiles += (Path(os.environ["CHROME_USER_DATA_DIR"]),)
    for everyday in everyday_profiles:
        everyday = everyday.expanduser().resolve()
        if profile.is_relative_to(everyday) or everyday.is_relative_to(profile):
            raise ValueError("use a dedicated --profile outside your regular Chrome or Chromium data directory")
    return profile


@contextmanager
def open_assistant_browser(chromium: BrowserType, profile: Path, browser: str):
    """Attach a client to a persistent, independently hosted Chrome."""
    profile = _dedicated_profile(profile)
    attached = connect_assistant_browser(chromium, profile)
    if attached is None:
        profile.mkdir(parents=True, exist_ok=True)
        executable = Path(sys.executable)
        if os.name == "nt":
            windowless = executable.with_name("pythonw.exe")
            if windowless.is_file():
                executable = windowless
        with (profile / "assistant-browser.log").open("ab") as log:
            process = subprocess.Popen(
                executable_command("--browser-host", profile, browser) if FROZEN else
                [str(executable), "-m", "muvluv_assistant.browser_host", str(profile), browser],
                cwd=WORKSPACE, stdin=subprocess.DEVNULL,
                stdout=log, stderr=log, close_fds=True,
                creationflags=(subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
                               | (subprocess.CREATE_BREAKAWAY_FROM_JOB if os.environ.get("MUVLUV_GUI_WORKER") else 0))
                              if os.name == "nt" else 0,
                start_new_session=os.name != "nt",
            )
        deadline = monotonic() + 30
        while attached is None:
            attached = connect_assistant_browser(chromium, profile)
            if attached is not None:
                break
            if monotonic() >= deadline or process.poll() not in (None, 0):
                raise ValueError(f"assistant browser could not start; see {profile / 'assistant-browser.log'}")
            sleep(.2)
    try:
        if len(attached.contexts) != 1:
            raise ValueError("expected one assistant browser context")
        yield attached.contexts[0]
    finally:
        attached.close()


def connect_assistant_browser(chromium: BrowserType, profile: Path):
    """Discover only the selected dedicated profile, including older launchers."""
    profile = _dedicated_profile(profile)
    endpoints = []
    endpoint_file = profile / "assistant-endpoint"
    if endpoint_file.is_file():
        endpoint = endpoint_file.read_text(encoding="utf-8").strip()
        if not endpoint.startswith("ws://127.0.0.1:"):
            raise ValueError(f"invalid assistant endpoint in {endpoint_file}")
        endpoints.append(endpoint)
    port_file = profile / "DevToolsActivePort"
    if port_file.is_file():
        lines = port_file.read_text(encoding="utf-8").splitlines()
        if len(lines) >= 2 and lines[0].isdigit() and lines[1].startswith("/devtools/browser/"):
            endpoints.append(f"ws://127.0.0.1:{lines[0]}{lines[1]}")
    for endpoint in dict.fromkeys(endpoints):
        try:
            return chromium.connect_over_cdp(endpoint, timeout=3000)
        except PlaywrightError:
            continue
    return None


@contextmanager
def _launch_assistant_browser(chromium: BrowserType, profile: Path, browser: str):
    profile = _dedicated_profile(profile)
    endpoint_file = profile / "assistant-endpoint"
    if not (VOICE_EXTENSION / "manifest.json").is_file():
        raise ValueError("voice extension is missing; run git submodule update --init --recursive")
    try:
        context = chromium.launch_persistent_context(
            profile, channel=browser, headless=False, no_viewport=True,
            args=["--enable-unsafe-extension-debugging", "--remote-debugging-port=0",
                  "--remote-debugging-address=127.0.0.1"],
            ignore_default_args=["--disable-extensions"],
        )
    except PlaywrightError as exc:
        raise ValueError(f"could not open {browser} with assistant profile {profile}: {exc}") from exc
    try:
        assert context.browser is not None
        session = context.browser.new_browser_cdp_session()
        try:
            session.send("Extensions.loadUnpacked", {"path": str(VOICE_EXTENSION)})
        except PlaywrightError as exc:
            raise ValueError(
                f"could not load the bundled voice extension in {browser}; use an up-to-date browser: {exc}"
            ) from exc
        finally:
            session.detach()
        port, path = (profile / "DevToolsActivePort").read_text(encoding="utf-8").splitlines()[:2]
        endpoint_file.write_text(f"ws://127.0.0.1:{port}{path}", encoding="utf-8")
        yield context
    finally:
        try:
            context.close()
        finally:
            endpoint_file.unlink(missing_ok=True)


@dataclass(frozen=True)
class Frame:
    image: np.ndarray
    canvas: Locator
    box: Box
    document: float


class GameBrowser:
    def __init__(self, page: Page, game_url: str = GAME_URL, canvas_host: str = CANVAS_HOST):
        self.page = page
        self.game_url = game_url
        self.canvas_host = canvas_host
        self._cdp: CDPSession | None = None

    def _detach_screenshot_session(self) -> None:
        session, self._cdp = self._cdp, None
        if session is not None:
            try:
                session.detach()
            except PlaywrightError:
                # A crashed target may already have detached the session.
                pass

    def _screenshot_bytes(self) -> bytes:
        # Capture the whole surface so clipping and browser zoom are handled
        # consistently before mapping the screenshot back to CSS pixels.
        if self._cdp is None:
            try:
                self._cdp = self.page.context.new_cdp_session(self.page)
            except PlaywrightError:
                self._cdp = None
        if self._cdp is not None:
            try:
                result = self._cdp.send("Page.captureScreenshot", {"format": "png", "fromSurface": True})
                return base64.b64decode(result["data"])
            except PlaywrightError:
                self._detach_screenshot_session()
        return self.page.screenshot(timeout=15000)

    @staticmethod
    def _scroll_into_view(owner: BrowserFrame) -> None:
        frame: BrowserFrame | None = owner
        while frame is not None:
            parent = frame.parent_frame
            if parent is None:
                break
            element = frame.frame_element()
            try:
                element.scroll_into_view_if_needed()
            finally:
                element.dispose()
            frame = parent

    def _canvas(self) -> tuple[Locator, BrowserFrame]:
        current, target = urlsplit(self.page.url), urlsplit(self.game_url)
        if (current.scheme, current.netloc, current.path.rstrip("/")) != (
            target.scheme, target.netloc, target.path.rstrip("/")
        ):
            raise CanvasUnavailable("game page is not open")
        candidates = []
        owner_found = False
        for frame in self.page.frames:
            url = urlsplit(frame.url)
            if url.netloc != self.canvas_host or url.path.rstrip("/").casefold() != "/content/atom":
                continue
            owner_found = True
            canvas = frame.locator("canvas#unity-canvas:visible")
            try:
                count = canvas.count()
            except PlaywrightError:
                if frame.is_detached():
                    continue
                raise
            if count > 1:
                raise CanvasUnavailable("several visible game canvases matched in one frame")
            if count == 1:
                candidates.append((canvas, frame))
        if not candidates:
            if not owner_found:
                raise CanvasNotReady("the game iframe has not loaded")
            raise CanvasNotReady("the game iframe has no visible Unity canvas")
        if len(candidates) > 1:
            raise CanvasUnavailable("several visible game canvases matched in the game tab")
        return candidates[0]

    @staticmethod
    def _box(
        canvas: Locator, owner: BrowserFrame, target: tuple[float, float] | None = None,
    ) -> Box:
        # Accumulate DOM content origins explicitly. Chromium can omit iframe
        # borders from Playwright's bounding_box() for out-of-process frames.
        area = canvas.evaluate("element => element.getBoundingClientRect().toJSON()", timeout=1500)
        x, y, width, height = area["x"], area["y"], area["width"], area["height"]
        element = canvas
        try:
            while True:
                viewport = owner.evaluate("() => [innerWidth, innerHeight]")
                if x < 0 or y < 0 or x + width > viewport[0] or y + height > viewport[1]:
                    raise CanvasLayoutChanged("game canvas is clipped; fit the whole game in the viewport")
                hits = target is None or element.evaluate(
                    "(element, point) => element.ownerDocument.elementFromPoint(...point) === element",
                    [x + target[0] * width, y + target[1] * height],
                )
                if element is not canvas:
                    previous, element = element, canvas
                    try:
                        previous.dispose()
                    except PlaywrightError:
                        pass
                if not hits:
                    raise CanvasUnavailable("game canvas did not pass the click hit test")
                parent = owner.parent_frame
                if parent is None:
                    break
                element = owner.frame_element()
                offsets = element.evaluate("""element => {
                    const rect = element.getBoundingClientRect();
                    const style = getComputedStyle(element);
                    const sx = rect.width / element.offsetWidth;
                    const sy = rect.height / element.offsetHeight;
                    return [rect.left + (element.clientLeft + parseFloat(style.paddingLeft)) * sx,
                            rect.top + (element.clientTop + parseFloat(style.paddingTop)) * sy, sx, sy];
                }""")
                dx, dy, sx, sy = offsets
                x, y, width, height = dx + x * sx, dy + y * sy, width * sx, height * sy
                owner = parent
        finally:
            if element is not canvas:
                try:
                    element.dispose()
                except PlaywrightError:
                    pass
        if not all(map(math.isfinite, (x, y, width, height))) or width <= 0 or height <= 0:
            raise CanvasUnavailable("game canvas has no usable bounds")
        return x, y, width, height

    def _viewport(self) -> dict[str, int]:
        return self.page.viewport_size or self.page.evaluate(
            "() => ({width: innerWidth, height: innerHeight})"
        )

    def capture(self) -> Frame:
        canvas, owner = self._canvas()
        document = owner.evaluate("() => performance.timeOrigin")
        try:
            box = self._box(canvas, owner)
        except CanvasLayoutChanged:
            self._scroll_into_view(owner)
            canvas, owner = self._canvas()
            document = owner.evaluate("() => performance.timeOrigin")
            box = self._box(canvas, owner)
        x, y, width, height = box
        viewport = self._viewport()
        if x < 0 or y < 0 or x + width > viewport["width"] or y + height > viewport["height"]:
            raise CanvasLayoutChanged("game canvas is clipped; fit the whole game in the viewport")
        if abs(width / height - WIDTH / HEIGHT) > 0.04:
            raise CanvasUnavailable("game canvas is not close to 16:9")
        raw = self._screenshot_bytes()
        if document != owner.evaluate("() => performance.timeOrigin"):
            raise CanvasUnavailable("canvas reloaded during capture")
        if box != self._box(canvas, owner) or viewport != self._viewport():
            raise CanvasLayoutChanged("canvas or viewport moved during capture")
        pixels = cv2.imdecode(np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_COLOR)
        if pixels is None or pixels.shape[0] < 1 or pixels.shape[1] < 1:
            raise CanvasUnavailable("unexpected screenshot dimensions")
        rh, rw = pixels.shape[:2]
        sx, sy = rw / viewport["width"], rh / viewport["height"]
        px_left, px_top = round(x * sx), round(y * sy)
        px_right, px_bottom = round((x + width) * sx), round((y + height) * sy)
        if not (0 <= px_left < px_right <= rw and 0 <= px_top < px_bottom <= rh):
            raise CanvasUnavailable("unexpected screenshot dimensions")
        left, top = math.ceil(x), math.ceil(y)
        right, bottom = math.floor(x + width), math.floor(y + height)
        if right - left < 32 or bottom - top < 18 or px_right - px_left < 32 or px_bottom - px_top < 18:
            raise CanvasUnavailable("game canvas is too small")
        crop = pixels[px_top:px_bottom, px_left:px_right]
        crop_box = (left, top, right - left, bottom - top)
        image = cv2.resize(crop, (WIDTH, HEIGHT), interpolation=cv2.INTER_AREA)
        return Frame(image, canvas, crop_box, document)

    def clear_hover(self, frame: Frame) -> None:
        # Move the browser's virtual pointer to the canvas margin.
        left, top, _, height = frame.box
        self.page.mouse.move(left + 3, top + height / 2)

    def click(self, frame: Frame, point: tuple[float, float], *, hold_ms: int = 0) -> None:
        x, y = self._verified_pointer(frame, point)
        self.page.mouse.click(x, y, delay=hold_ms)

    def scroll(self, frame: Frame, point: tuple[float, float], delta: int) -> None:
        x, y = self._verified_pointer(frame, point)
        self.page.mouse.move(x, y)
        self.page.mouse.wheel(0, delta)

    def _verified_pointer(self, frame: Frame, point: tuple[float, float]) -> tuple[float, float]:
        canvas, owner = self._canvas()
        if frame.document != owner.evaluate("() => performance.timeOrigin"):
            raise CanvasUnavailable("game canvas reloaded after capture")
        px, py = map(float, point)
        if not 0 <= px < WIDTH or not 0 <= py < HEIGHT:
            raise CanvasUnavailable("click point is outside the crop")
        left, top, width, height = frame.box
        x, y = left + px * width / WIDTH, top + py * height / HEIGHT
        before = self._box(canvas, owner)
        bx, by, bw, bh = before
        if (math.ceil(bx), math.ceil(by), math.floor(bx + bw), math.floor(by + bh)) != (
            left, top, left + width, top + height
        ):
            raise CanvasLayoutChanged("canvas moved after capture")
        if before != self._box(canvas, owner, ((x - bx) / bw, (y - by) / bh)):
            raise CanvasLayoutChanged("canvas moved during click verification")
        if frame.document != owner.evaluate("() => performance.timeOrigin"):
            raise CanvasUnavailable("canvas reloaded during click verification")
        return x, y


def find_ready_game(pages: list[Page], game_url: str = GAME_URL) -> GameBrowser | None:
    """Select a loaded game canvas from the already matched game tabs."""
    ready = []
    for page in pages:
        game = GameBrowser(page, game_url=game_url)
        try:
            game._canvas()
        except CanvasNotReady:
            continue
        except PlaywrightError:
            if page.is_closed():
                continue
            raise
        ready.append(game)

    if len(ready) <= 1:
        return next(iter(ready), None)

    focused = [game for game in ready if game.page.evaluate("() => document.hasFocus()")]
    if len(focused) == 1:
        return focused[0]
    visible = [game for game in ready if game.page.evaluate("() => document.visibilityState") == "visible"]
    if len(visible) == 1:
        return visible[0]
    raise CanvasUnavailable("several game tabs have loaded canvases; keep the intended game tab active or close duplicates")
