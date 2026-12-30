"""Maze decisions independent of browser and image processing."""

from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Literal

from .shop import Matches, Point, ShopProfile, ShopSweep


MAZE_TEMPLATES = Path(".local/maze-templates")


def maze_manifests(explicit: Path | None, directory: Path = MAZE_TEMPLATES) -> list[Path]:
    if explicit is not None:
        return [explicit]
    default = directory / "manifest.toml"
    manifests = [default] if default.is_file() else sorted(directory.glob("area-*.toml"))
    if not manifests and directory == MAZE_TEMPLATES:
        manifests = [Path(__file__).with_name("assets") / "defaults/maze/manifest.toml"]
    return manifests


class Kind(Enum):
    NAVIGATE = "navigate"
    ENTRY = "entry"
    READY = "ready"
    STEP = "step"
    WAIT = "wait"
    POPUP = "popup"
    VICTORY = "victory"
    RESULTS = "results"
    DEFEAT = "defeat"
    RETREAT = "retreat"
    RETURN = "return"
    SHOP = "shop"
    STOP = "stop"


@dataclass(frozen=True)
class Scene:
    name: str
    kind: Kind
    require: tuple[str, ...]
    click: str | None = None
    following: tuple[str, ...] = ()
    floor: str | None = None
    timeout: float = 30
    retry: bool = False
    click_offset: tuple[int, int] = (0, 0)
    exclude: tuple[str, ...] = ()
    max_retries: int | None = None
    retry_delay: float | None = None


@dataclass(frozen=True)
class Observation:
    scene: Scene | None
    point: Point | None = None
    detail: str = ""
    shop_matches: Matches | None = None
    craft_exit_ok: Point | None = None


@dataclass(frozen=True)
class Decision:
    action: Literal["wait", "click", "scroll-up", "scroll-down", "stop", "done"]
    detail: str = ""
    point: Point | None = None


class MazeRun:
    def __init__(
        self, rounds: int, round_timeout: float = 1800, finish_shop: bool = False,
        shop_profile: ShopProfile | None = None, scenes: tuple[Scene, ...] = (),
        skip_shop: bool = False,
    ):
        if rounds < 1:
            raise ValueError("rounds must be positive")
        self.rounds = rounds
        self.skip_shop = skip_shop
        self.overflow_detected = False
        self.round_timeout = round_timeout
        self.finish_shop = finish_shop
        self.shop_profile = shop_profile
        self.scenes = {scene.name: scene for scene in scenes}
        self.shop: ShopSweep | None = None
        self.shop_wait = ""
        self.completed = 0
        self.defeats = 0
        self.retreats = 0
        self.floor: str | None = None
        self.phase = Kind.READY
        self.pending: Scene | None = None
        self.waiting_for_battle = False
        self.deadline: float | None = None
        self.round_deadline: float | None = None
        self.retries = 0
        self.retry_at: float | None = None
        self.previous: Scene | None = None
        self.settlement: Scene | None = None
        self.finished: Decision | None = None
        self.popup_name = None
        self.popup_attempts = 0
        self.popup_retry_at = 0.0
        self.popup_deadline = 0.0

    def observe(self, observation: Observation, now: float) -> Decision:
        if self.finished:
            return self.finished
        decision = self._observe(observation, now)
        if decision.action in ("stop", "done"):
            self.finished = decision
        return decision

    def _observe(self, observation: Observation, now: float) -> Decision:
        if (self.pending and self.pending.name == "craft-skip" and observation.craft_exit_ok
                and observation.scene and observation.scene.name == "common-notice"):
            observation = Observation(Scene("craft-exit-confirm", Kind.POPUP, ()), observation.craft_exit_ok)
        scene = observation.scene
        stable = scene is not None and self.previous == scene
        self.previous = scene
        if scene and scene.kind is Kind.STOP:
            return Decision("stop", scene.name)
        if self.round_deadline is None:
            self.round_deadline = now + self.round_timeout
        if now >= self.round_deadline:
            return Decision("stop", "round timed out")

        if scene and scene.kind is Kind.POPUP:
            if not stable or observation.point is None:
                return Decision("wait")
            if self.popup_name != scene.name:
                self.popup_name = scene.name
                self.popup_attempts = 0
                self.popup_deadline = now + scene.timeout
            if now >= self.popup_deadline:
                return Decision("stop", f"popup did not close: {scene.name}")
            if self.popup_attempts >= 3 or now < self.popup_retry_at:
                return Decision("wait")
            self.popup_attempts += 1
            self.popup_retry_at = now + 3
            if self.deadline is not None:
                self.deadline = max(self.deadline, now + scene.timeout)
            if self.retry_at is not None:
                self.retry_at = max(self.retry_at, now + (scene.retry_delay or scene.timeout))
            self.previous = None
            return Decision("click", scene.name, observation.point)

        if scene and scene.kind is not Kind.WAIT:
            self.popup_name = None
            self.popup_retry_at = 0.0

        if self.pending:
            decision = self._transition(observation, stable, now)
            if decision is not None:
                return decision
        if self.deadline is None:
            self.deadline = now + 30
        if now >= self.deadline:
            if scene and scene.kind is Kind.SHOP and self.shop_wait:
                return Decision("stop", f"shop timed out: {self.shop_wait}")
            return Decision("stop", f"no actionable scene: {observation.detail or scene}")
        if not stable or scene is None or scene.kind is Kind.WAIT:
            return Decision("wait")

        if scene.kind is Kind.SHOP:
            return self._shop_step(scene, observation, now)

        if scene.floor is not None and self.floor is not None and scene.floor != self.floor:
            return Decision("stop", f"floor changed: expected {self.floor}, found {scene.floor}")
        if (
            self.completed == self.rounds and self.phase is Kind.RETURN
            and (scene.kind in (Kind.ENTRY, Kind.READY) or (scene.kind is Kind.RETURN and scene.floor is not None))
        ):
            return Decision("done", "round limit reached and shop closed")
        if scene.kind in (Kind.VICTORY, Kind.DEFEAT, Kind.RESULTS, Kind.RETREAT):
            if self.phase is Kind.STEP:
                self.completed += 1
                if scene.kind is Kind.DEFEAT:
                    self.defeats += 1
                elif scene.kind is Kind.RETREAT:
                    self.retreats += 1
                elif self.completed == self.rounds and not self.finish_shop:
                    return Decision("done", "round limit reached")
                self.phase = Kind.RETURN
                self.settlement = scene
                self.round_deadline = now + self.round_timeout
                self.deadline = now + scene.timeout
            elif self.phase is not Kind.RETURN or (
                scene != self.settlement
                and not (scene.kind is Kind.RESULTS and self.settlement and self.settlement.kind in (Kind.DEFEAT, Kind.RETREAT))
                and not (scene.kind is Kind.RETREAT and self.settlement
                         and self.settlement.kind is Kind.RETREAT and scene.name in self.settlement.following)
            ):
                return Decision("stop", f"unexpected {scene.kind.value} during {self.phase.value}")
        elif scene.kind is Kind.READY and self.phase in (Kind.READY, Kind.RETURN):
            if observation.point is None:
                return Decision("wait")
            self.floor = scene.floor
            self.phase = Kind.STEP
            self.settlement = None
            self.shop = None
            self.shop_wait = ""
            self.round_deadline = now + self.round_timeout
        elif scene.kind is not self.phase and not (scene.kind is Kind.ENTRY and self.phase is Kind.RETURN):
            return Decision("stop", f"unexpected {scene.name} during {self.phase.value}")

        if not scene.click:
            return Decision("stop", f"no verified action for {scene.name}")
        if observation.point is None:
            return Decision("wait")
        return self._click(scene, now)

    def _shop_step(self, scene: Scene, observation: Observation, now: float) -> Decision:
        if self.phase is not Kind.RETURN or self.shop_profile is None or observation.shop_matches is None:
            return Decision("stop", "settlement shop was not expected")
        if self.skip_shop:
            point = observation.shop_matches.get(self.shop_profile.done)
            if point is None:
                return Decision("wait", "waiting for shop exit button")
            self._click(scene, now)
            return Decision("click", "skip settlement shopping (daily overflow)", point)
        if self.shop is None:
            self.shop = ShopSweep(self.shop_profile)
        action = self.shop.observe(observation.shop_matches, now)
        if action.kind == "finish":
            if self.shop_profile.daily_only and action.name == "daily fully purchased":
                self.overflow_detected = self.skip_shop = True
            click = self._click(scene, now)
            return Decision(click.action, action.name, action.point)
        if action.kind in ("tab", "buy", "multiplier", "scroll-up", "scroll-down"):
            self.deadline = now + scene.timeout
            self.shop_wait = ""
            return Decision(action.kind if action.kind in ("scroll-up", "scroll-down") else "click", action.name, action.point)
        if action.kind == "stop":
            return Decision("stop", action.name)
        self.shop_wait = action.name
        return Decision("wait", action.name)

    def _reachable_after_pending(self, target: Scene) -> bool:
        # Only within an active encounter. Round boundaries and shopping actions
        # require their own confirmation and must never be skipped.
        if self.phase is not Kind.STEP or self.pending is None:
            return False
        if target.kind not in (Kind.STEP, Kind.VICTORY, Kind.RESULTS, Kind.DEFEAT, Kind.RETREAT, Kind.SHOP):
            return False
        remaining = list(self.pending.following)
        visited = {self.pending.name}
        while remaining:
            name = remaining.pop()
            if name in visited:
                continue
            visited.add(name)
            if name == target.name:
                return True
            intermediate = self.scenes.get(name)
            if intermediate and intermediate.kind in (Kind.STEP, Kind.WAIT):
                remaining.extend(intermediate.following)
        return False

    def _transition(self, observation: Observation, stable: bool, now: float) -> Decision | None:
        pending = self.pending
        assert pending is not None and self.deadline is not None
        scene = observation.scene
        if scene and (
            scene.name in pending.following or self._reachable_after_pending(scene)
            or (scene.kind in (Kind.DEFEAT, Kind.RETREAT) and self.phase is Kind.STEP)
        ):
            if not stable:
                # A resumed browser can deliver the expected frame after the old deadline.
                # Confirm it on the next observation before allowing another click.
                return Decision("wait")
            self.pending = None
            self.deadline = None
            self.retries = 0
            self.retry_at = None
            return None
        if (stable and scene and scene.kind is Kind.WAIT and scene.name == "battle"
                and not self.waiting_for_battle):
            skip = self.scenes.get("battle-skip")
            if skip and self._reachable_after_pending(skip):
                self.deadline = max(self.deadline, now + skip.timeout)
                self.waiting_for_battle = True
        # An unexpected non-wait scene means something went wrong (not a transient animation).
        if stable and scene and scene != pending and scene.kind is not Kind.WAIT:
            return Decision("stop", f"unexpected transition: {pending.name} -> {scene.name}")
        max_retries = pending.max_retries if pending.max_retries is not None else 1
        if pending.retry and self.retry_at is not None and now >= self.retry_at and self.retries < max_retries:
            if scene is None and now < self.deadline:
                # Button obscured by animation (no scene recognised). Reset the retry window
                # without consuming a retry attempt; keep waiting for the button to reappear.
                self.retry_at = now + (pending.retry_delay if pending.retry_delay is not None else pending.timeout)
                return Decision("wait")
            if scene == pending and observation.point is not None:
                # Button visible (stable or just reappeared after animation). Fire the retry.
                # Note: we do not require `stable` here so that the first frame after an
                # animation gap (previous==None) can still trigger the click.
                self.retries += 1
                return self._click(pending, now)
        if now < self.deadline:
            return Decision("wait")
        return Decision("stop", f"no confirmation after {pending.name}")

    def _click(self, scene: Scene, now: float) -> Decision:
        self.pending = scene
        self.waiting_for_battle = False
        self.deadline = now + scene.timeout
        if scene.retry:
            delay = scene.retry_delay if scene.retry_delay is not None else scene.timeout
            self.retry_at = now + delay
        else:
            self.retry_at = None
        self.previous = None
        return Decision("click", scene.name)
