"""Command-line capture, template verification and game runs."""

from .runtime_log import log as print
from .editions import GAME_URLS, game_url
from . import __version__

import argparse
from copy import deepcopy
from dataclasses import replace
from datetime import datetime
from pathlib import Path
import sys
from time import monotonic, sleep
from urllib.parse import urlsplit
from uuid import uuid4

import cv2
import numpy as np
from playwright.sync_api import BrowserContext, Error, sync_playwright

from .browser import (
    DEFAULT_PROFILE, GAME_URL, CanvasLayoutChanged, CanvasNotReady, CanvasUnavailable, Frame, GameBrowser,
    find_ready_game, open_assistant_browser,
)
from .maze import Kind, MazeRun, MAZE_TEMPLATES, maze_manifests
from .shop import DAILY_MATERIALS, SHOP_TYPES
from .routes import ROUTE_TYPES, DEFAULT_ROUTE_PRIORITY
from .training import DEFAULT_TEMPLATES, TRAINING_TYPES, TrainingRun, TrainingVision
from .vision import HEIGHT, WIDTH, Vision
from .progress import DEFAULT_PROGRESS_TEMPLATES, ProgressVision, run_progress
from .diagnostics import task_diagnostics
from .floors import FloorSelection, FloorReader, floor_number


def positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return number


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="MuvLuv web assistant")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)
    browser = commands.add_parser("browser", help="open the game for manual play and later task takeover")
    capture = commands.add_parser("capture", help="collect game frames without clicking")
    capture.add_argument("--out", type=Path, default=Path("artifacts/maze"))
    maze = commands.add_parser("maze", help="repeat the floor selected by the player")
    maze.add_argument("--templates", type=Path, help="override automatic discovery of local maze templates")
    maze.add_argument("--unlock-relics", action="store_true", help="repeat area 35 until Battle Sync and Energy Link unlock notices are confirmed")
    maze.add_argument("--rounds", type=positive_int, default=1)
    maze.add_argument("--failure-image", type=Path, help="save the last frame if paused")
    start_mode = maze.add_mutually_exclusive_group()
    start_mode.add_argument("--auto-enter", action="store_true", help="open the maze through the in-game menus")
    start_mode.add_argument("--resume", action="store_true", help="continue the active maze attempt without restarting it")
    maze.add_argument("--floor", help="select this maze area before starting; omit to keep the current area")
    maze.add_argument("--daily-i-priority", nargs="+", choices=DAILY_MATERIALS, help="Report I purchase order")
    maze.add_argument("--daily-ii-priority", nargs="+", choices=DAILY_MATERIALS, help="Report II purchase order")
    maze.add_argument("--route-priority", nargs="+", choices=ROUTE_TYPES, default=DEFAULT_ROUTE_PRIORITY,
                      help="maze route order, unspecified types follow in default order")
    maze.add_argument("--equipment-priority", nargs="+", choices=SHOP_TYPES, help="equipment tab priority")
    maze.add_argument("--artifact-priority", nargs="+", choices=SHOP_TYPES, help="artifact tab priority")
    training = commands.add_parser("training", help="advance each selected Battle Simulate category until defeated or unavailable")
    training.add_argument("--types", nargs="+", choices=TRAINING_TYPES, default=TRAINING_TYPES)
    training.add_argument("--templates", type=Path, default=DEFAULT_TEMPLATES)
    training.add_argument("--failure-image", type=Path, help="save the last frame if paused")
    progress = commands.add_parser("progress", help="advance selected main or event quests until story, defeat or end")
    progress.add_argument("--templates", type=Path, default=DEFAULT_PROGRESS_TEMPLATES)
    progress.add_argument("--failure-image", type=Path)
    for command in (browser, capture, maze, training, progress):
        command.add_argument("--profile", type=Path, default=DEFAULT_PROFILE, help="assistant-only browser data directory")
        command.add_argument("--browser", choices=("chrome", "chromium"), default="chrome")
        command.add_argument("--game-version", choices=GAME_URLS, default="fanza")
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


def capture_frames(context: BrowserContext, out: Path, game_url: str = GAME_URL) -> None:
    print("In the assistant browser, log in and open the game. Press Enter to capture, or type q to close.")
    while input("capture> ").strip().lower() != "q":
        if not context.pages:
            raise CanvasUnavailable("the assistant browser was closed")
        try:
            frame = _wait_for_open_game(context, timeout=5, game_url=game_url).capture()
        except (CanvasUnavailable, Error) as exc:
            print(f"Capture unavailable: {exc}", file=sys.stderr)
            continue
        name = datetime.now().strftime("%Y%m%d-%H%M%S")
        path = out / f"{name}-{uuid4().hex[:8]}.png"
        write_png(path, frame.image)
        print(path)


def load_maze_profiles(explicit: Path | None, directory: Path = MAZE_TEMPLATES) -> list[Vision]:
    manifests = maze_manifests(explicit, directory)
    if not manifests:
        raise ValueError(f"no maze templates installed in {directory}")
    return [Vision.load(path) for path in manifests]


def start_profiles(profiles: list[Vision], floor: str | None) -> list[tuple[Vision, str | None]]:
    choices = [
        (profile, area)
        for profile in profiles
        for area in dict.fromkeys(scene.floor for scene in profile.scenes if scene.kind is Kind.READY)
        if floor is None or area is None or area == floor or (area.isdecimal() and floor.isdecimal() and int(area) == int(floor))
    ]
    if not choices:
        raise ValueError("no installed maze configuration matches the requested area")
    return choices


def _capture_maze_frame(browser: GameBrowser, *, in_progress: bool = False) -> tuple[Frame, float]:
    paused_at = None
    while True:
        try:
            frame = browser.capture()
        except (CanvasLayoutChanged, CanvasNotReady) as exc:
            if isinstance(exc, CanvasNotReady) and paused_at is None and not in_progress:
                raise
            now = monotonic()
            if paused_at is None:
                paused_at = now
                print(f"Maze waiting for a stable canvas: {exc}", flush=True)
            elif now - paused_at >= 60:
                raise CanvasLayoutChanged(f"{exc} (still unavailable after 60 seconds)") from exc
            browser.page.wait_for_timeout(400)
        else:
            if paused_at is None:
                return frame, 0.0
            print("Maze canvas restored, checking the current scene", flush=True)
            return frame, monotonic() - paused_at


def _click_maze_frame(browser: GameBrowser, frame: Frame, point: tuple[float, float]) -> bool:
    try:
        browser.click(frame, point, hold_ms=80)
    except (CanvasLayoutChanged, CanvasNotReady):
        # Geometry and visibility checks run before the click is dispatched.
        return False
    return True


def select_maze_floor(browser, vision, target, reader=None):
    selector = FloorSelection(target, reader)
    deadline = monotonic() + 45
    budget_set = False
    last = None
    progress_deadline = monotonic() + 15
    while monotonic() < deadline:
        frame, paused = _capture_maze_frame(browser)
        deadline += paused
        observation = vision.observe(frame.image)
        if observation.scene and observation.scene.kind is Kind.POPUP and observation.point:
            _click_maze_frame(browser, frame, observation.point)
            continue
        action, point, current = selector.observe(frame.image, observation.scene, monotonic())
        if isinstance(current, int) and not budget_set:
            deadline = monotonic() + 30 + abs(current - selector.target) * 6
            budget_set = True
        if current is not None and current != last:
            progress_deadline = monotonic() + 15
        elif monotonic() >= progress_deadline:
            raise CanvasUnavailable(f'maze area selection made no progress; target {target}, last area {last}')
        last = current
        if action == 'done':
            print(f'Maze area confirmed: {current}', flush=True)
            return
        if action == 'click':
            if _click_maze_frame(browser, frame, point):
                print(f'Select maze area: {current} -> {selector.target}', flush=True)
            selector.previous = None
        browser.page.wait_for_timeout(400)
    raise CanvasUnavailable(f'could not select maze area {target}; last verified area: {last}')


def run_maze(
    browser: GameBrowser, vision: Vision | list[Vision], rounds: int, failure_image: Path | None,
    *, auto_enter: bool = False, resume: bool = False, floor: str | None = None,
    unlock_relics: bool = False, task_state=None,
) -> int:
    """Run the maze for *rounds* rounds using recognised scene actions."""
    from .maze_tasks import MazeText, RelicTaskRoute, overflow_observation, task_event_point
    text = MazeText() if unlock_relics else None
    if unlock_relics:
        if task_state is None:
            raise ValueError("relic task requires persistent task state")
        if task_state.done:
            print("两项遗物解锁任务均已完成")
            return 0
        rounds, floor, auto_enter, resume = 2**31-1, "35", True, False
        print("任务周回：第35区域，UNKNOWN → 事件 → 休息 → 普通 → 高危，直到两项解锁")
    round_label = "任务" if unlock_relics else str(rounds)
    profiles = vision if isinstance(vision, list) else [vision]
    if unlock_relics:
        for profile in profiles:
            profile.rest_route = RelicTaskRoute(text)
    def check_notice(observation, image):
        if (text is not None and observation.scene
                and observation.scene.name in {"common-notice", "achievement-unlock"}):
            for name in task_state.record_notice(text.notice(image)):
                print(f"解锁任务完成：{name}（{len(task_state.completed)}/2）")

    if floor is not None:
        floor_number(floor)
    floor_reader = FloorReader() if floor is not None else None
    choices = start_profiles(profiles, floor)
    if resume and len(choices) != 1:
        raise ValueError("mid-run takeover needs --floor when several areas are installed")
    selected, area = choices[0]
    run = None
    last_frame = None
    resuming_active = False
    try:
        startup_deadline = monotonic() + (120 if resume else 45)
        previous = None
        pending = None
        expected = set()
        detail = ""
        floor_checked = floor is None
        while monotonic() < startup_deadline:
            try:
                last_frame, pause_duration = _capture_maze_frame(browser)
                if pause_duration:
                    startup_deadline += pause_duration
                    previous = None
            except CanvasNotReady as exc:
                previous = None
                detail = str(exc)
                browser.page.wait_for_timeout(400)
                continue
            seen = [(profile, area, overflow_observation(profile, profile.observe(last_frame.image, floor=area),
                        last_frame.image, task_state, allow_discard=unlock_relics)) for profile, area in choices]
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
            check_notice(observation, last_frame.image)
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
                if scene.kind is Kind.SHOP and selected.shop_profile is not None:
                    # Reopening the maze may restore an unfinished settlement.
                    # Drain it before counting any newly requested attempts.
                    print("Resume unfinished settlement shop before maze rounds", flush=True)
                    break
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
                if (resume or unlock_relics) and scene.kind in (Kind.STEP, Kind.VICTORY, Kind.DEFEAT, Kind.RESULTS, Kind.RETREAT):
                    resuming_active = True
                    break
                if not resume and not floor_checked and scene.kind in (Kind.ENTRY, Kind.READY):
                    select_maze_floor(browser, selected, floor, floor_reader)
                    floor_checked = True
                    pending, previous = None, None
                    startup_deadline = monotonic() + 45
                    continue
                if not resume and scene.kind is Kind.READY:
                    break
                if scene.kind is Kind.POPUP and observation.point is not None:
                    _click_maze_frame(browser, last_frame, observation.point)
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
                        if _click_maze_frame(browser, last_frame, observation.point):
                            expected = {name for obs in peers for name in obs.scene.following}
                            print(f"Navigate: {scene.name}", flush=True)
                            pending = key
                        previous = None
                elif scene.kind is not Kind.WAIT:
                    raise CanvasUnavailable(f"cannot {'resume' if resume else 'enter'} from {scene.name}")
            sleep(0.4)
        else:
            raise CanvasUnavailable(f"maze start timed out: {detail or 'waiting for the next supported screen'}")
        shop_profile = selected.shop_profile
        if unlock_relics and shop_profile is not None:
            pages = tuple(page for page in shop_profile.pages if any(tab.selected == "daily_on" for tab in page.tabs))
            if not pages:
                raise ValueError("任务模式需要 Daily 采购页配置")
            shop_profile = replace(shop_profile, pages=pages, daily_only=True)
        run = MazeRun(rounds, finish_shop=selected.finish_shop, shop_profile=shop_profile,
                      scenes=tuple(selected.scenes),
                      skip_shop=task_state.overflow if unlock_relics else False)
        run.floor = area
        if scene.kind is Kind.SHOP:
            run.phase = Kind.RETURN
        elif resume or resuming_active:
            run.phase = Kind.STEP
        paused_duration = 0.0
        while True:
            last_frame, pause_duration = _capture_maze_frame(browser, in_progress=True)
            if pause_duration:
                paused_duration += pause_duration
                run.previous = None
            observation = overflow_observation(selected, selected.observe(last_frame.image, floor=run.floor),
                                               last_frame.image, task_state, allow_discard=unlock_relics)
            check_notice(observation, last_frame.image)
            if (unlock_relics and task_state.done and observation.scene
                    and observation.scene.kind in (Kind.ENTRY, Kind.READY)):
                if run.previous == observation.scene:
                    print("两项遗物解锁任务均已完成，本轮已退出")
                    return 0
                run.previous = observation.scene
                sleep(0.4)
                continue
            if unlock_relics and task_state.done:
                run.rounds = run.completed if run.phase is Kind.RETURN else run.completed + 1
            if (floor is not None and not floor_checked and observation.scene
                    and observation.scene.kind in (Kind.ENTRY, Kind.READY)):
                select_maze_floor(browser, selected, floor, floor_reader)
                floor_checked = True
                run.pending = run.previous = run.deadline = run.retry_at = None
                continue
            # Refresh the daily decision when the system's local calendar day changes.
            if task_state is not None:
                if run.skip_shop and not task_state.overflow:
                    run.shop = None
                run.skip_shop = task_state.overflow
            if (unlock_relics and observation.scene and observation.scene.name == "event-first"
                    and run.previous == observation.scene and observation.point is not None):
                try:
                    point = task_event_point(text, last_frame.image)
                except ValueError as exc:
                    # An option can fade while its title remains readable.
                    # Let the normal confirmation deadline handle the transition.
                    observation = replace(observation, scene=None, point=None, detail=str(exc))
                    point = None
                if point is not None:
                    observation = replace(observation, point=point)
            if (unlock_relics and observation.scene and observation.scene.kind is Kind.SHOP
                    and not task_state.overflow):
                matches = dict(observation.shop_matches or {})
                matches["task_insufficient_ore"] = (0.,0.) if text.insufficient_ore(last_frame.image) else None
                matches["task_daily_quota_empty"] = (0., 0.) if text.quota_empty(last_frame.image) is True else None
                observation = replace(observation, shop_matches=matches)
            # A rejected click must not advance an encounter or shop purchase.
            next_run = deepcopy(run)
            decision = next_run.observe(observation, monotonic() - paused_duration)
            area_label = f" floor={next_run.floor}" if next_run.floor is not None else ""
            if decision.action == "click":
                point = decision.point or observation.point
                assert point is not None
                if not _click_maze_frame(browser, last_frame, point):
                    run.previous = None
                    continue
                print(f"{next_run.completed}/{round_label}{area_label} click {decision.detail}", flush=True)
            elif decision.action in ("scroll-up", "scroll-down"):
                assert decision.point is not None
                try:
                    browser.scroll(last_frame, decision.point, 220 if decision.action == "scroll-down" else -220)
                except (CanvasLayoutChanged, CanvasNotReady):
                    run.previous = None
                    continue
                print(f"{next_run.completed}/{round_label}{area_label} {decision.action} {decision.detail}", flush=True)
            if next_run.completed > run.completed:
                floor_checked = False
            run = next_run
            if task_state is not None and run.overflow_detected:
                if not task_state.overflow:
                    task_state.mark_overflow()
                    print("Daily 当天购买次数已用完，任务模式后续周回跳过购物")
                run.overflow_detected = False
            if decision.action in ("done", "stop"):
                print(
                    f"{run.completed}/{round_label}{area_label} "
                    f"victories={run.completed - run.defeats - run.retreats} defeats={run.defeats}{f" retreats={run.retreats}" if run.retreats else ""}: {decision.detail}",
                    flush=True,
                )
                if decision.action == "done":
                    if unlock_relics:
                        print("两项遗物解锁任务均已完成，本轮已退出")
                    return 0
                break
            sleep(0.4)
    except (CanvasUnavailable, Error) as exc:
        print(f"{run.completed if run else 0}/{round_label} paused: {exc}", file=sys.stderr)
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
            except (CanvasNotReady, CanvasLayoutChanged):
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
            before = deepcopy(run)
            click = run.observe(screen, monotonic())
            if click:
                try:
                    browser.click(last_frame, click.point, hold_ms=click.hold_ms)
                except (CanvasNotReady, CanvasLayoutChanged):
                    run = before
                    run.previous = None
                    hover_cleared_on = None
                    browser.page.wait_for_timeout(400)
                    continue
                print(f"{category}: {click.detail}", flush=True)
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


def _matches_game_url(page_url: str, game_url: str = GAME_URL) -> bool:
    current, target = urlsplit(page_url), urlsplit(game_url)
    return (current.scheme, current.netloc, current.path.rstrip("/")) == (
        target.scheme, target.netloc, target.path.rstrip("/")
    )


def _find_or_open_game_page(pages, new_page, game_url=GAME_URL):
    page = next((tab for tab in pages if _matches_game_url(tab.url, game_url)), None)
    if page is None:
        page = pages[0] if pages and pages[0].url == "about:blank" else new_page()
        page.goto(game_url, wait_until="domcontentloaded")
    return page


def _wait_for_open_game(context: BrowserContext, *, timeout: float = 45, game_url: str = GAME_URL) -> GameBrowser:
    deadline = monotonic() + timeout
    while True:
        open_pages = context.pages
        if not open_pages:
            raise CanvasUnavailable("the assistant browser was closed")
        game_pages = [page for page in open_pages if _matches_game_url(page.url, game_url)]
        if game := find_ready_game(game_pages, game_url=game_url):
            return game
        if monotonic() >= deadline:
            raise CanvasNotReady("the game canvas is still loading or the game page is not open")
        # The sync Playwright API only dispatches pending frame events while
        # running its own event loop. Reading page.frames does not drive it.
        page = open_pages[0]
        try:
            page.wait_for_timeout(400)
        except Error:
            if not page.is_closed():
                raise


def open_browser(
    args: argparse.Namespace, vision: list[Vision] | TrainingVision | None = None,
) -> int:
    with (
        sync_playwright() as playwright,
        open_assistant_browser(playwright.chromium, args.profile, args.browser) as context,
        task_diagnostics(context, args) as diagnostics,
    ):
        selected_url = game_url(args.game_version)
        _find_or_open_game_page(context.pages, context.new_page, selected_url)
        if args.command == "browser":
            print("Game window ready. The browser remains open after this command exits.")
            print("Run maze, training or capture using the same --profile to take over this window.")
            return 0
        if args.command == "capture":
            capture_frames(context, args.out, selected_url)
            return 0
        if args.command == "maze" and not args.unlock_relics and (args.resume or not args.auto_enter):
            screen = "the active maze run" if args.resume else "the maze entrance or preparation screen"
            answer = input(
                f"Log in if needed and open {screen} in the assistant browser. Press Enter to start or q to quit: "
            )
            if answer.strip().lower() == "q":
                return 0
            game = _wait_for_open_game(context, game_url=selected_url)
        else:
            try:
                game = _wait_for_open_game(context, game_url=selected_url)
            except CanvasNotReady as exc:
                print(exc, file=sys.stderr)
                answer = input(
                    "Log in if prompted. Press Enter when the game is visible, or q to quit: "
                )
                if answer.strip().lower() == "q":
                    return 0
                game = _wait_for_open_game(context, game_url=selected_url)
        if diagnostics is not None:
            diagnostics.bind(game)
        if args.command == "progress":
            result = run_progress(game, vision, args.failure_image)
        elif args.command == "training":
            assert isinstance(vision, TrainingVision)
            result = run_training(game, vision, tuple(dict.fromkeys(args.types)), args.failure_image)
        else:
            assert isinstance(vision, list)
            from .maze_tasks import MazeTaskState
            state = MazeTaskState(args.profile / f"maze-tasks-{args.game_version}.json") if args.unlock_relics else None
            result = run_maze(
                game, vision, args.rounds, args.failure_image,
                auto_enter=args.auto_enter, resume=args.resume, floor=args.floor,
                unlock_relics=args.unlock_relics, task_state=state,
            )
        if diagnostics is not None:
            diagnostics.result = result
        return result


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        if args.command == "crop":
            x, y, w, h = args.rect
            if min(x, y) < 0 or min(w, h) < 1 or x + w > WIDTH or y + h > HEIGHT:
                raise ValueError("crop lies outside the normalized frame")
            write_png(args.output, read_image(args.source)[y:y + h, x:x + w])
            return 0
        if args.command in ("browser", "capture"):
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
        if args.command == "progress":
            return open_browser(args, ProgressVision(args.templates))
        if args.floor:
            floor_number(args.floor)
        profiles = load_maze_profiles(args.templates)
        if len(set(args.route_priority)) != len(args.route_priority):
            raise ValueError("route priority types must be unique")
        route_order = tuple(args.route_priority) + tuple(
            kind for kind in DEFAULT_ROUTE_PRIORITY if kind not in args.route_priority
        )
        for profile in profiles:
            profile.rest_route.set_priorities(route_order)
        priorities = {
            key: order for key, order in (("skill_i", args.daily_i_priority), ("skill_ii", args.daily_ii_priority))
            if order is not None
        }
        if priorities:
            for profile in profiles:
                if profile.shop_profile is None:
                    raise ValueError("Daily priorities need a settlement shop in the selected templates")
                profile.shop_profile = profile.shop_profile.with_daily_priorities(priorities)
        page_priorities = {
            key: order for key, order in (
                ("equipment", args.equipment_priority), ("artifact", args.artifact_priority),
            ) if order is not None
        }
        if page_priorities:
            for profile in profiles:
                if profile.shop_profile is None:
                    raise ValueError("tab priorities require a settlement shop")
                profile.shop_profile = profile.shop_profile.with_page_priorities(page_priorities)
        if args.resume and len(start_profiles(profiles, args.floor)) != 1:
            raise ValueError("mid-run takeover needs --floor when several areas are installed")
        return open_browser(args, profiles)
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError, KeyError, TypeError, EOFError, CanvasUnavailable, Error) as exc:
        print(exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
