"""Command-line capture, template verification and game runs."""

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
from playwright.sync_api import Browser, Error, sync_playwright

from .browser import (
    GAME_URL, VIEWPORT, CanvasNotReady, CanvasUnavailable, GameBrowser, find_ready_game,
)
from .maze import Kind, MazeRun
from .shop import DAILY_MATERIALS
from .training import DEFAULT_TEMPLATES, TRAINING_TYPES, TrainingRun, TrainingVision
from .vision import HEIGHT, WIDTH, Vision


MAZE_TEMPLATES = Path(".local/maze-templates")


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
    maze.add_argument("--templates", type=Path, help="override automatic discovery of local maze templates")
    maze.add_argument("--rounds", type=positive_int, default=1)
    maze.add_argument("--failure-image", type=Path, help="save the last frame if paused")
    start_mode = maze.add_mutually_exclusive_group()
    start_mode.add_argument("--auto-enter", action="store_true", help="open the maze through the in-game menus")
    start_mode.add_argument("--resume", action="store_true", help="continue the active maze attempt without restarting it")
    maze.add_argument("--floor", help="expected starting area for automatic entry or takeover")
    maze.add_argument("--daily-i-priority", nargs="+", choices=DAILY_MATERIALS, help="Report I purchase order")
    maze.add_argument("--daily-ii-priority", nargs="+", choices=DAILY_MATERIALS, help="Report II purchase order")
    training = commands.add_parser("training", help="advance each selected Battle Simulate category until defeated or unavailable")
    training.add_argument("--types", nargs="+", choices=TRAINING_TYPES, default=TRAINING_TYPES)
    training.add_argument("--templates", type=Path, default=DEFAULT_TEMPLATES)
    training.add_argument("--failure-image", type=Path, help="save the last frame if paused")
    training.add_argument("--cdp-url", help="connect to an existing local Chrome CDP endpoint")
    training.set_defaults(browser="chrome")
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


def load_maze_profiles(explicit: Path | None, directory: Path = MAZE_TEMPLATES) -> list[Vision]:
    if explicit is not None:
        return [Vision.load(explicit)]
    default = directory / "manifest.toml"
    manifests = [default] if default.is_file() else sorted(directory.glob("area-*.toml"))
    if not manifests:
        raise ValueError(f"no maze templates installed in {directory}")
    return [Vision.load(path) for path in manifests]


def start_profiles(profiles: list[Vision], floor: str | None) -> list[tuple[Vision, str | None]]:
    choices = [
        (profile, area)
        for profile in profiles
        for area in dict.fromkeys(scene.floor for scene in profile.scenes if scene.kind is Kind.READY)
        if floor is None or area == floor
    ]
    if not choices:
        raise ValueError("no installed maze configuration matches the requested area")
    return choices


def run_maze(
    browser: GameBrowser, vision: Vision | list[Vision], rounds: int, failure_image: Path | None,
    *, auto_enter: bool = False, resume: bool = False, floor: str | None = None,
) -> int:
    """Run the maze for *rounds* rounds using recognised scene actions."""
    profiles = vision if isinstance(vision, list) else [vision]
    choices = start_profiles(profiles, floor)
    if resume and len(choices) != 1:
        raise ValueError("mid-run takeover needs --floor when several areas are installed")
    selected, area = choices[0]
    run = None
    last_frame = None
    try:
        startup_deadline = monotonic() + (120 if resume else 45)
        previous = None
        pending = None
        expected = set()
        detail = ""
        while monotonic() < startup_deadline:
            try:
                last_frame = browser.capture()
            except CanvasNotReady as exc:
                previous = None
                detail = str(exc)
                browser.page.wait_for_timeout(400)
                continue
            seen = [(profile, area, profile.observe(last_frame.image, floor=area)) for profile, area in choices]
            exact = [
                item for item in seen
                if item[2].scene and item[2].scene.kind in (Kind.ENTRY, Kind.READY, Kind.RETURN)
                and item[2].scene.floor == item[1]
            ]
            if len(exact) > 1:
                raise CanvasUnavailable("multiple areas matched the current screen; specify --floor")
            actionable = [item for item in seen if item[2].scene and item[2].scene.kind is not Kind.NAVIGATE]
            matched = [item for item in seen if item[2].scene]
            selected, area, observation = (exact or actionable or matched or seen)[0]
            scene = observation.scene
            key = (scene.name, scene.kind, scene.floor) if scene else None
            stable = key is not None and key == previous
            previous = key
            detail = observation.detail
            blocked = next((obs.scene for _, _, obs in seen if obs.scene and obs.scene.kind is Kind.STOP), None)
            if blocked:
                raise CanvasUnavailable(blocked.name)
            if stable and scene:
                if scene.floor is not None and scene.floor != area:
                    raise CanvasUnavailable(f"expected area {area}, found {scene.floor}")
                if (
                    pending is not None and key != pending and scene.kind not in (Kind.POPUP, Kind.WAIT)
                    and scene.name not in expected
                ):
                    detail = f"waiting after {pending[0]}; last seen {scene.name}"
                    if scene.kind is Kind.NAVIGATE:
                        # Closing a menu can expose its parent while the next page loads.
                        # Do not click through the old menu again.
                        sleep(0.4)
                        continue
                    raise CanvasUnavailable(f"unexpected navigation: {pending[0]} -> {scene.name}")
                if resume and scene.kind in (Kind.STEP, Kind.VICTORY, Kind.DEFEAT):
                    break
                if not resume and scene.kind is Kind.READY:
                    break
                if scene.kind is Kind.POPUP and observation.point is not None:
                    browser.click(last_frame, observation.point)
                    previous = None
                elif not resume and (
                    scene.kind is Kind.ENTRY
                    or (scene.kind is Kind.RETURN and scene.floor is not None and scene.floor == area)
                    or (auto_enter and scene.kind is Kind.NAVIGATE)
                ):
                    if key != pending and observation.point is not None:
                        peers = [
                            obs for _, _, obs in matched
                            if obs.scene.name == scene.name and obs.scene.kind is scene.kind
                        ]
                        if any(obs.point != observation.point for obs in peers):
                            raise CanvasUnavailable(f"conflicting navigation targets for {scene.name}")
                        expected = {name for obs in peers for name in obs.scene.following}
                        browser.click(last_frame, observation.point)
                        print(f"Navigate: {scene.name}", flush=True)
                        pending = key
                        previous = None
                elif scene.kind is not Kind.WAIT:
                    raise CanvasUnavailable(f"cannot {'resume' if resume else 'enter'} from {scene.name}")
            sleep(0.4)
        else:
            raise CanvasUnavailable(f"maze start timed out: {detail or 'waiting for the next supported screen'}")
        run = MazeRun(rounds, finish_shop=selected.finish_shop, shop_profile=selected.shop_profile)
        run.floor = area
        if resume:
            run.phase = Kind.STEP
        while True:
            last_frame = browser.capture()
            observation = selected.observe(last_frame.image, floor=run.floor)
            now = monotonic()
            decision = run.observe(observation, now)
            area_label = f" floor={run.floor}" if run.floor is not None else ""
            if decision.action == "click":
                point = decision.point or observation.point
                assert point is not None
                print(f"{run.completed}/{rounds}{area_label} click {decision.detail}", flush=True)
                browser.click(last_frame, point)
            elif decision.action in ("done", "stop"):
                print(
                    f"{run.completed}/{rounds}{area_label} "
                    f"victories={run.completed - run.defeats} defeats={run.defeats}: {decision.detail}",
                    flush=True,
                )
                if decision.action == "done":
                    return 0
                break
            sleep(0.4)
    except (CanvasUnavailable, Error) as exc:
        print(f"{run.completed if run else 0}/{rounds} paused: {exc}", file=sys.stderr)
    if failure_image is not None and last_frame is not None:
        write_png(failure_image, last_frame.image)
        print(f"Last frame saved to {failure_image}")
    return 1


def run_training(
    browser: GameBrowser, vision: TrainingVision, types: tuple[str, ...], failure_image: Path | None,
) -> int:
    run = TrainingRun(types, monotonic())
    last_frame = None
    hover_cleared_on = None
    try:
        while (category := run.current) is not None:
            try:
                last_frame = browser.capture()
            except CanvasNotReady:
                if monotonic() >= run.deadline:
                    raise
                run.previous = None
                browser.page.wait_for_timeout(400)
                continue
            screen = vision.observe(last_frame.image)
            if screen.name not in ("menu", "prepare"):
                hover_cleared_on = None
            elif hover_cleared_on != screen.name:
                # Remove hover only after the new scene is visible. Moving
                # sooner can interrupt the game's processing of the click.
                browser.clear_hover(last_frame)
                hover_cleared_on = screen.name
                run.previous = None
                sleep(0.4)
                continue
            click = run.observe(screen, monotonic())
            if click:
                print(f"{category}: {click.detail}", flush=True)
                browser.click(last_frame, click.point, hold_ms=click.hold_ms)
            if category in run.results:
                print(f"{category}: {run.results[category]}", flush=True)
            sleep(0.4)
    except (CanvasUnavailable, Error, TimeoutError) as exc:
        print(f"Training paused: {exc}", file=sys.stderr)
        if failure_image is not None and last_frame is not None:
            write_png(failure_image, last_frame.image)
            print(f"Last frame saved to {failure_image}")
        return 1

    defeats = sum(result == "defeat" for result in run.results.values())
    locked = sum(result == "locked" for result in run.results.values())
    exhausted = sum(result == "exhausted" for result in run.results.values())
    print(f"Training complete: victories={run.victories} defeats={defeats} locked={locked} exhausted={exhausted}")
    return 0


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


def _wait_for_open_game(browser: Browser) -> GameBrowser:
    deadline = monotonic() + 45
    while True:
        pages = [tab for ctx in browser.contexts for tab in ctx.pages if _matches_game_url(tab.url)]
        if not pages:
            raise CanvasUnavailable("open the FANZA game in the connected Chrome")
        if game := find_ready_game(pages):
            return game
        if monotonic() >= deadline:
            raise CanvasUnavailable(
                f"no visible Unity canvas in {len(pages)} matching game tab(s) after 45 seconds. "
                "Open the game through its launcher and wait until the game screen is visible."
            )
        # The sync Playwright API only dispatches pending frame events while
        # running its own event loop. Reading page.frames does not drive it.
        pages[0].wait_for_timeout(400)


def open_browser(
    args: argparse.Namespace, vision: list[Vision] | TrainingVision | None = None,
) -> int:
    training = args.command == "training"
    automated_start = getattr(args, "auto_enter", False) or getattr(args, "resume", False)
    cdp_url = getattr(args, "cdp_url", None) or (discover_cdp_url() if args.browser == "chrome" else None)
    if training and not cdp_url:
        raise ValueError("training needs an existing local Chrome debugging connection")
    if automated_start and not cdp_url:
        raise ValueError("automatic entry and takeover need an existing local Chrome debugging connection")
    with sync_playwright() as playwright:
        attached = False
        browser = None
        if cdp_url:
            try:
                browser = playwright.chromium.connect_over_cdp(cdp_url, timeout=60000)
                attached = True
            except Error as exc:
                if training or automated_start or getattr(args, "cdp_url", None):
                    raise
                print(f"Could not attach to local Chrome ({exc}); falling back to profile.", file=sys.stderr)
        if training:
            assert browser is not None and isinstance(vision, TrainingVision)
            try:
                game = _wait_for_open_game(browser)
            except CanvasUnavailable as exc:
                print(f"Training paused: {exc}", file=sys.stderr)
                return 1
            return run_training(game, vision, tuple(dict.fromkeys(args.types)), args.failure_image)
        game = None
        if attached and browser is not None:
            context = browser.contexts[0] if browser.contexts else browser.new_context()
            pages = [tab for ctx in browser.contexts for tab in ctx.pages]
            if getattr(args, "resume", False) and not any(_matches_game_url(tab.url) for tab in pages):
                raise ValueError("takeover needs the game already open in Chrome")
            if args.command == "maze" and any(_matches_game_url(tab.url) for tab in pages):
                try:
                    game = _wait_for_open_game(browser)
                except CanvasUnavailable as exc:
                    print(f"0/{args.rounds} paused: {exc}", file=sys.stderr)
                    return 1
                page = game.page
            else:
                page = _find_or_open_game_page(pages, context.new_page)
        else:
            context = playwright.chromium.launch_persistent_context(
                str(args.profile.resolve()), channel="chrome" if args.browser == "chrome" else None,
                headless=False, viewport=VIEWPORT,
            )
            page = _find_or_open_game_page(context.pages, context.new_page)
        try:
            game = game or GameBrowser(page)
            if args.command == "capture":
                capture_frames(game, args.out)
                return 0
            assert isinstance(vision, list)
            if not automated_start:
                start = input("Open the maze entrance or preparation screen, then press Enter. Type q to cancel: ")
                if start.strip().lower() == "q":
                    return 0
            try:
                result = run_maze(
                    game, vision, args.rounds, args.failure_image,
                    auto_enter=args.auto_enter, resume=args.resume, floor=args.floor,
                )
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
        if args.command == "check":
            vision = Vision.load(args.templates)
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
        if args.command == "training":
            return open_browser(args, TrainingVision.load(args.templates))
        if args.floor and not (args.auto_enter or args.resume):
            raise ValueError("--floor is used with --auto-enter or --resume")
        profiles = load_maze_profiles(args.templates)
        priorities = {
            key: order for key, order in (("skill_i", args.daily_i_priority), ("skill_ii", args.daily_ii_priority))
            if order is not None
        }
        if priorities:
            for profile in profiles:
                if profile.shop_profile is None:
                    raise ValueError("Daily priorities need a settlement shop in the selected templates")
                profile.shop_profile = profile.shop_profile.with_daily_priorities(priorities)
        if args.resume and len(start_profiles(profiles, args.floor)) != 1:
            raise ValueError("mid-run takeover needs --floor when several areas are installed")
        return open_browser(args, profiles)
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError, KeyError, TypeError, EOFError, Error) as exc:
        print(exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
