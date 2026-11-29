"""Maze decisions independent of browser and image processing."""

from dataclasses import dataclass
from enum import Enum
from typing import Literal

from .shop import Matches, Point, ShopProfile, ShopSweep


class Kind(Enum):
    READY = "ready"
    STEP = "step"
    WAIT = "wait"
    VICTORY = "victory"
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


@dataclass(frozen=True)
class Observation:
    scene: Scene | None
    point: Point | None = None
    detail: str = ""
    shop_matches: Matches | None = None


@dataclass(frozen=True)
class Decision:
    action: Literal["wait", "click", "stop", "done"]
    detail: str = ""
    point: Point | None = None


class MazeRun:
    def __init__(
        self, rounds: int, round_timeout: float = 1800, finish_shop: bool = False,
        shop_profile: ShopProfile | None = None,
    ):
        if rounds < 1:
            raise ValueError("rounds must be positive")
        self.rounds = rounds
        self.round_timeout = round_timeout
        self.finish_shop = finish_shop
        self.shop_profile = shop_profile
        self.shop: ShopSweep | None = None
        self.completed = 0
        self.floor: str | None = None
        self.phase = Kind.READY
        self.pending: Scene | None = None
        self.deadline: float | None = None
        self.round_deadline: float | None = None
        self.retried = False
        self.previous: Scene | None = None
        self.settlement: Scene | None = None
        self.finished: Decision | None = None

    def observe(self, observation: Observation, now: float) -> Decision:
        if self.finished:
            return self.finished
        decision = self._observe(observation, now)
        if decision.action in ("stop", "done"):
            self.finished = decision
        return decision

    def _observe(self, observation: Observation, now: float) -> Decision:
        scene = observation.scene
        stable = scene is not None and self.previous == scene
        self.previous = scene
        if scene and scene.kind is Kind.STOP:
            return Decision("stop", scene.name)
        if self.round_deadline is None:
            self.round_deadline = now + self.round_timeout
        if now >= self.round_deadline:
            return Decision("stop", "round timed out")

        if self.pending:
            decision = self._transition(observation, stable, now)
            if decision is not None:
                return decision
        if self.deadline is None:
            self.deadline = now + 30
        if now >= self.deadline:
            return Decision("stop", f"no actionable scene: {observation.detail or scene}")
        if not stable or scene is None or scene.kind is Kind.WAIT:
            return Decision("wait")

        if scene.kind is Kind.SHOP:
            return self._shop_step(scene, observation, now)

        if scene.floor is not None and self.floor is not None and scene.floor != self.floor:
            return Decision("stop", f"floor changed: expected {self.floor}, found {scene.floor}")
        if (
            self.finish_shop and self.completed == self.rounds and self.phase is Kind.RETURN
            and (scene.kind is Kind.READY or (scene.kind is Kind.RETURN and scene.floor is not None))
        ):
            return Decision("done", "round limit reached and shop closed")
        if scene.kind is Kind.VICTORY:
            if self.phase is Kind.STEP:
                self.completed += 1
                if self.completed == self.rounds and not self.finish_shop:
                    return Decision("done", "round limit reached")
                self.phase = Kind.RETURN
                self.settlement = scene
                self.round_deadline = now + self.round_timeout
                self.deadline = now + scene.timeout
            elif self.phase is not Kind.RETURN or scene != self.settlement:
                return Decision("stop", f"unexpected victory during {self.phase.value}")
        elif scene.kind is Kind.READY and self.phase in (Kind.READY, Kind.RETURN):
            if scene.floor is None:
                return Decision("stop", "floor could not be identified")
            if observation.point is None:
                return Decision("wait")
            self.floor = scene.floor
            self.phase = Kind.STEP
            self.settlement = None
            self.shop = None
            self.round_deadline = now + self.round_timeout
        elif scene.kind is not self.phase:
            return Decision("stop", f"unexpected {scene.name} during {self.phase.value}")

        if not scene.click:
            return Decision("stop", f"no verified action for {scene.name}")
        if observation.point is None:
            return Decision("wait")
        return self._click(scene, now)

    def _shop_step(self, scene: Scene, observation: Observation, now: float) -> Decision:
        if self.phase is not Kind.RETURN or self.shop_profile is None or observation.shop_matches is None:
            return Decision("stop", "settlement shop was not expected")
        if self.shop is None:
            self.shop = ShopSweep(self.shop_profile)
        action = self.shop.observe(observation.shop_matches, now)
        if action.kind == "finish":
            click = self._click(scene, now)
            return Decision(click.action, action.name, action.point)
        if action.kind in ("tab", "buy"):
            self.deadline = now + scene.timeout
            return Decision("click", action.name, action.point)
        if action.kind == "stop":
            return Decision("stop", action.name)
        return Decision("wait", action.name)

    def _transition(self, observation: Observation, stable: bool, now: float) -> Decision | None:
        pending = self.pending
        assert pending is not None and self.deadline is not None
        scene = observation.scene
        if stable and scene and scene.name in pending.following:
            self.pending = None
            self.deadline = None
            self.retried = False
            return None
        if stable and scene and scene != pending and scene.kind is not Kind.WAIT:
            return Decision("stop", f"unexpected transition: {pending.name} -> {scene.name}")
        if now < self.deadline:
            return Decision("wait")
        if stable and scene == pending and pending.retry and not self.retried and observation.point is not None:
            self.retried = True
            return self._click(pending, now)
        return Decision("stop", f"no confirmation after {pending.name}")

    def _click(self, scene: Scene, now: float) -> Decision:
        self.pending = scene
        self.deadline = now + scene.timeout
        self.previous = None
        return Decision("click", scene.name)
