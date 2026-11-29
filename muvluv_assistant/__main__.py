"""Command-line capture, template verification and maze runs."""

import argparse
from datetime import datetime
import os
from pathlib import Path
import sys
from time import monotonic, sleep
from urllib.parse import urlsplit
from uuid import uuid4

import cv2
import numpy as np
from playwright.sync_api import Error, sync_playwright

from .browser import GAME_URL, VIEWPORT, CanvasUnavailable, GameBrowser
from .maze import MazeRun
from .vision import HEIGHT, WIDTH, Vision


def positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return number


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="MuvLuv web assistant")
    commands = parser.add_subparsers(dest="command", required=True)
    capture = commands.add_parser("capture", help="collect game frames without clicking")
    capture.add_argument("--out", type=Path, default=Path("artifacts/maze"))
    maze = commands.add_parser("maze", help="repeat the floor selected by the player")
    maze.add_argument("--templates", type=Path, default=Path(".local/maze-templates/manifest.toml"))
    maze.add_argument("--rounds", type=positive_int, default=1)
    maze.add_argument("--failure-image", type=Path, help="save the last frame if paused")
    for command in (capture, maze):
        command.add_argument("--profile", type=Path, default=Path(".local/browser-profile"))
        command.add_argument("--browser", choices=("chrome", "chromium"), default="chrome")
        command.add_argument("--cdp-url", help="connect to an existing local Chrome CDP endpoint")
    crop = commands.add_parser("crop", help="extract a template from a normalized frame")
    crop.add_argument("source", type=Path)
    crop.add_argument("output", type=Path)
    crop.add_argument("rect", type=int, nargs=4, metavar=("X", "Y", "WIDTH", "HEIGHT"))
    check = commands.add_parser("check", help="identify scenes in saved frames without playing")
    check.add_argument("--templates", required=True, type=Path)
    check.add_argument("--floor", help="original floor when checking a floor-list scene")
    check.add_argument("images", type=Path, nargs="+")
    return parser.parse_args(argv)


def read_image(path: Path) -> np.ndarray:
    image = cv2.imdecode(np.frombuffer(path.read_bytes(), dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None or image.shape[:2] != (HEIGHT, WIDTH):
        raise ValueError(f"{path}: expected a 1280x720 frame")
    return image


def write_png(path: Path, image: np.ndarray) -> None:
    success, data = cv2.imencode(".png", image)
    if not success:
        raise ValueError("could not encode PNG")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as file:
        file.write(data.tobytes())


def capture_frames(browser: GameBrowser, out: Path) -> None:
    print("Log in manually. Press Enter to capture the current canvas, or type q to close.")
    while not input("capture> ").strip().lower() == "q":
        try:
            frame = browser.capture()
        except (CanvasUnavailable, Error) as exc:
            print(f"Capture unavailable: {exc}", file=sys.stderr)
            continue
        name = datetime.now().strftime("%Y%m%d-%H%M%S")
        path = out / f"{name}-{uuid4().hex[:8]}.png"
        write_png(path, frame.image)
        print(path)


def run_maze(
    browser: GameBrowser, vision: Vision, rounds: int, failure_image: Path | None,
    dismiss_delay: float = 3.0, dismiss_point: tuple[float, float] = (640.0, 360.0),
) -> int:
    """Run the maze for *rounds* rounds.

    When no scene is recognised for *dismiss_delay* seconds, one click is sent
    to *dismiss_point* (canvas coordinates, default centre) to try to close any
    unexpected popup that is blocking recognition.  The attempt is logged but
    does not consume a MazeRun retry.
    """
    run = MazeRun(rounds, finish_shop=vision.finish_shop, shop_profile=vision.shop_profile)
    last_frame = None
    unmatched_since: float | None = None
    try:
        while True:
            last_frame = browser.capture()
            observation = vision.observe(last_frame.image, floor=run.floor)
            now = monotonic()
            decision = run.observe(observation, now)
            if decision.action == "click":
                point = decision.point or observation.point
                assert point is not None
                print(f"{run.completed}/{rounds} floor={run.floor} click {decision.detail}", flush=True)
                browser.click(last_frame, point)
                unmatched_since = None
            elif decision.action in ("done", "stop"):
                print(f"{run.completed}/{rounds} floor={run.floor}: {decision.detail}", flush=True)
                if decision.action == "done":
                    return 0
                break
            else:
                # Accumulate time spent with no recognised scene and try a
                # dismiss click if the threshold is exceeded.
                if observation.scene is None:
                    if unmatched_since is None:
                        unmatched_since = now
                    elif now - unmatched_since >= dismiss_delay:
                        print(
                            f"{run.completed}/{rounds} floor={run.floor} dismiss popup at "
                            f"({dismiss_point[0]:.0f},{dismiss_point[1]:.0f})",
                            flush=True,
                        )
                        browser.click(last_frame, dismiss_point)
                        unmatched_since = now  # reset; wait another dismiss_delay before trying again
                else:
                    unmatched_since = None
            sleep(0.4)
    except (CanvasUnavailable, Error) as exc:
        print(f"{run.completed}/{rounds} paused: {exc}", file=sys.stderr)
    if failure_image is not None and last_frame is not None:
        write_png(failure_image, last_frame.image)
        print(f"Last frame saved to {failure_image}")
    return 1


def default_chrome_user_data_dirs() -> list[Path]:
    home = Path.home()
    dirs: list[Path] = []
    if sys.platform == "win32":
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            dirs.append(Path(local_app_data) / "Google/Chrome/User Data")
        dirs.append(home / "AppData/Local/Google/Chrome/User Data")
    elif sys.platform == "darwin":
        dirs.append(home / "Library/Application Support/Google/Chrome")
    else:
        dirs.append(home / ".config/google-chrome")
        dirs.append(home / ".config/chromium")
    return dirs


def discover_cdp_url() -> str | None:
    for directory in default_chrome_user_data_dirs():
        port_file = directory / "DevToolsActivePort"
        if not port_file.is_file():
            continue
        lines = [line.strip() for line in port_file.read_text(encoding="utf-8").splitlines() if line.strip()]
        if len(lines) >= 2 and lines[0].isdigit():
            return f"ws://127.0.0.1:{lines[0]}{lines[1]}"
    return None


def _matches_game_url(page_url: str, game_url: str = GAME_URL) -> bool:
    current, target = urlsplit(page_url), urlsplit(game_url)
    return (current.scheme, current.netloc, current.path.rstrip("/")) == (
        target.scheme, target.netloc, target.path.rstrip("/")
    )


def _find_or_open_game_page(pages, new_page):
    page = next((tab for tab in pages if _matches_game_url(tab.url)), None)
    if page is None:
        page = pages[0] if pages and pages[0].url == "about:blank" else new_page()
        page.goto(GAME_URL, wait_until="domcontentloaded")
    return page


def open_browser(args: argparse.Namespace, vision: Vision | None = None) -> int:
    cdp_url = getattr(args, "cdp_url", None) or (discover_cdp_url() if args.browser == "chrome" else None)
    with sync_playwright() as playwright:
        attached = False
        browser = None
        if cdp_url:
            try:
                browser = playwright.chromium.connect_over_cdp(cdp_url, timeout=60000)
                attached = True
            except Error as exc:
                if getattr(args, "cdp_url", None):
                    raise
                print(f"Could not attach to local Chrome ({exc}); falling back to profile.", file=sys.stderr)
        if attached and browser is not None:
            context = browser.contexts[0] if browser.contexts else browser.new_context()
            pages = [tab for ctx in browser.contexts for tab in ctx.pages]
            page = _find_or_open_game_page(pages, context.new_page)
        else:
            context = playwright.chromium.launch_persistent_context(
                str(args.profile.resolve()), channel="chrome" if args.browser == "chrome" else None,
                headless=False, viewport=VIEWPORT,
            )
            page = _find_or_open_game_page(context.pages, context.new_page)
        try:
            game = GameBrowser(page)
            if args.command == "capture":
                capture_frames(game, args.out)
                return 0
            assert vision is not None
            start = input("Log in, select a floor and squad, then press Enter on the ready screen. Type q to cancel: ")
            if start.strip().lower() == "q":
                return 0
            try:
                result = run_maze(game, vision, args.rounds, args.failure_image)
            except KeyboardInterrupt:
                print("\nMaze run cancelled.")
                result = 130
            if not attached:
                input("Inspect the current game screen, then press Enter to close the assistant browser. ")
            return result
        finally:
            if not attached:
                context.close()


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        if args.command == "crop":
            x, y, w, h = args.rect
            if min(x, y) < 0 or min(w, h) < 1 or x + w > WIDTH or y + h > HEIGHT:
                raise ValueError("crop lies outside the normalized frame")
            write_png(args.output, read_image(args.source)[y:y + h, x:x + w])
            return 0
        if args.command == "capture":
            return open_browser(args)
        vision = Vision.load(args.templates)
        if args.command == "check":
            missing = False
            for path in args.images:
                observation = vision.observe(read_image(path), floor=args.floor)
                if observation.scene:
                    missing_button = observation.scene.click and observation.point is None
                    detail = "button missing" if missing_button else observation.point or ""
                    print(f"{path}: {observation.scene.name} {detail}")
                    missing |= bool(missing_button)
                else:
                    print(f"{path}: {observation.detail}")
                    missing = True
            return int(missing)
        return open_browser(args, vision)
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError, KeyError, TypeError, EOFError, Error) as exc:
        print(exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
