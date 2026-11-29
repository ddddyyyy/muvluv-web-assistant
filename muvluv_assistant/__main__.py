"""Command-line capture, template verification and maze runs."""

import argparse
from datetime import datetime
from pathlib import Path
import sys
from time import monotonic, sleep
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
) -> int:
    run = MazeRun(rounds, finish_shop=vision.finish_shop, shop_profile=vision.shop_profile)
    last_frame = None
    try:
        while True:
            last_frame = browser.capture()
            observation = vision.observe(last_frame.image, floor=run.floor)
            decision = run.observe(observation, monotonic())
            if decision.action == "click":
                point = decision.point or observation.point
                assert point is not None
                print(f"{run.completed}/{rounds} floor={run.floor} click {decision.detail}", flush=True)
                browser.click(last_frame, point)
            elif decision.action in ("done", "stop"):
                print(f"{run.completed}/{rounds} floor={run.floor}: {decision.detail}", flush=True)
                if decision.action == "done":
                    return 0
                break
            sleep(0.4)
    except (CanvasUnavailable, Error) as exc:
        print(f"{run.completed}/{rounds} paused: {exc}", file=sys.stderr)
    if failure_image is not None and last_frame is not None:
        write_png(failure_image, last_frame.image)
        print(f"Last frame saved to {failure_image}")
    return 1


def open_browser(args: argparse.Namespace, vision: Vision | None = None) -> int:
    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            str(args.profile.resolve()), channel="chrome" if args.browser == "chrome" else None,
            headless=False, viewport=VIEWPORT,
        )
        try:
            page = next((tab for tab in context.pages if tab.url == GAME_URL), None)
            if page is None:
                page = context.pages[0] if context.pages and context.pages[0].url == "about:blank" else context.new_page()
                page.goto(GAME_URL, wait_until="domcontentloaded")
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
            input("Inspect the current game screen, then press Enter to close the assistant browser. ")
            return result
        finally:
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
