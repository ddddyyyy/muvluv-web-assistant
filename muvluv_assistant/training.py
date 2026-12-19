"""Visual recognition and navigation for Battle Simulate."""

from dataclasses import dataclass, field
from pathlib import Path
import tomllib

import cv2
import numpy as np

from .notices import NoticeVision
from .vision import HEIGHT, WIDTH, Template, load_templates


TRAINING_TYPES = ("all", "aggressive", "smart", "shy", "cute")
DEFAULT_TEMPLATES = Path(".local/training-templates/manifest.toml")
if not DEFAULT_TEMPLATES.is_file():
    DEFAULT_TEMPLATES = Path(__file__).with_name("assets") / "defaults/training/manifest.toml"
Point = tuple[float, float]

# A page is actionable only when its anchors agree with the current phase.
SCREENS = {
    "level-up": ("level_up", "mining_rank"),
    "victory": ("victory", "next"),
    "defeat": ("defeat", "defeat_home"),
    "battle": ("turn", "pause"),
    "menu": ("title", "rank"),
    "stage": ("title", "now", "back"),
    "prepare": ("prepare", "back", "simulation_prepare"),
    "quest": ("quest", "simulation_tile"),
    "home": ("home", "home_quest"),
}


@dataclass(frozen=True)
class TrainingScreen:
    name: str
    button: Point | None = None
    back: Point | None = None
    locked: bool = False
    cards: dict[str, tuple[Point, bool]] = field(default_factory=dict)
    exhausted: bool = False


class TrainingVision:
    def __init__(self, templates: dict[str, Template]):
        required = {name for anchors in SCREENS.values() for name in anchors}
        required.update(("skip", "stage_prepare", "launch", *(f"card_{name}" for name in TRAINING_TYPES)))
        if missing := required - templates.keys():
            raise ValueError(f"training templates missing: {', '.join(sorted(missing))}")
        self.templates = templates
        self.notices = NoticeVision()

    @classmethod
    def load(cls, manifest: Path) -> "TrainingVision":
        with manifest.open("rb") as file:
            templates = load_templates(manifest.parent, tomllib.load(file)["templates"])
        templates.update(load_templates(Path(__file__).with_name("assets") / "defaults/training", {
            "victory_wide": {"file": "victory_wide.png", "region": [840,0,310,65], "threshold": .9, "min_light": 125},
            "victory_rank": {"file": "victory_rank.png", "region": [425,315,200,65], "threshold": .9, "min_light": 125},
        }))
        return cls(templates)

    def observe(self, frame: np.ndarray) -> TrainingScreen:
        if frame.shape[:2] != (HEIGHT, WIDTH):
            raise ValueError("frame must be normalized to 1280x720")
        if point := self.notices.observe(frame):
            return TrainingScreen("notice", point)
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        matches = {name: template.match(gray) for name, template in self.templates.items()}
        if (matches.get("victory") is None and matches.get("victory_wide") is not None
                and matches.get("victory_rank") is not None):
            matches["victory"] = matches["victory_wide"]
        kinds = [kind for kind, anchors in SCREENS.items() if all(matches[name] for name in anchors)]
        if len(kinds) != 1:
            return TrainingScreen("unknown")
        kind = kinds[0]
        if kind == "level-up":
            # The overlay closes on any click, including the underlying Next position.
            return TrainingScreen(kind, (1156.0, 670.0))
        if kind == "menu":
            cards = {}
            for name in TRAINING_TYPES:
                point = matches[f"card_{name}"]
                if point is None:
                    continue
                x, y = map(round, point)
                # The white strip immediately above each arrow dims on closed days.
                brightness = gray[y - 32:y - 21, x - 9:x + 9].mean()
                if brightness <= 208 or brightness >= 220:
                    # The right-edge arrow is a visual anchor. Unity can ignore
                    # clicks there, so click well inside the card's hit area.
                    cards[name] = ((point[0] - 180, point[1] + 30), bool(brightness <= 208))
            return TrainingScreen(kind, cards=cards)
        if kind in ("stage", "prepare"):
            button = matches["stage_prepare" if kind == "stage" else "launch"]
            if button is None:
                return TrainingScreen(kind, back=matches["back"], exhausted=matches.get("quota_zero") is not None)
            x, y = map(round, button)
            patch = frame[y - 6:y + 6, x - 65:x - 46].astype(np.int16)
            blue, green, red = patch.mean(axis=(0, 1))
            # A disabled pink button retains its hue, but is much darker.
            active = red >= 165 and red - green >= 45 and red - blue >= 20
            if not active and matches.get("quota_zero") is not None:
                return TrainingScreen(kind, back=matches["back"], exhausted=True)
            locked = red <= 140 or max(blue, green, red) - min(blue, green, red) <= 22
            # The sampled color is inside the button, clear of the label template.
            action = (button[0] - 55, button[1]) if kind == "stage" else button
            return TrainingScreen(kind, action if active else None, matches["back"], bool(locked))
        button_name = {
            "victory": "next", "defeat": "defeat_home", "battle": "skip",
            "home": "home_quest", "quest": "simulation_tile",
        }[kind]
        button = matches[button_name]
        if kind == "battle" and button:
            x, y = map(round, button)
            blue, green, red = frame[y - 6:y + 6, x - 47:x - 32].mean(axis=(0, 1))
            if blue - red < 30 or green - red < 25:
                button = None
        return TrainingScreen(kind, button)


@dataclass(frozen=True)
class TrainingClick:
    point: Point
    detail: str
    hold_ms: int = 80


# Each navigation action waits for its expected screen.
NAVIGATION = {
    ("menu", "home"): "quest",
    ("defeat-home", "home"): "quest",
    ("menu", "quest"): "open-menu",
    ("quest", "quest"): "open-menu",
    ("open-menu", "menu"): "menu",
    ("prepare", "prepare"): "battle",
    ("next-stage", "prepare"): "battle",
}


class TrainingRun:
    def __init__(self, types: tuple[str, ...], now: float):
        self.types = types
        self.results: dict[str, str] = {}
        self.victories = 0
        self.phase = "menu"
        self.deadline = now + 45
        self.previous: TrainingScreen | None = None
        self.pending_result = ""
        self.prepare_attempts = 0
        self.prepare_retry_at = 0.0
        self.skip_at = 0.0
        self.skip_attempts = 0
        self.continue_screen: str | None = None
        self.continue_attempts = 0
        self.continue_at = 0.0
        self.navigation_source = None
        self.navigation_click = None
        self.navigation_attempts = 0
        self.navigation_retry_at = 0.0
        self.notice_attempts = 0
        self.notice_retry_at = 0.0

    @property
    def current(self) -> str | None:
        position = len(self.results)
        return self.types[position] if position < len(self.types) else None

    def _move(self, phase: str, now: float) -> None:
        self.navigation_source = None
        self.phase = phase
        self.previous = None
        self.deadline = now + (240 if phase == "battle" else 30)

    def _click(self, phase: str, now: float, point: Point, detail: str) -> TrainingClick:
        source = self.previous
        self._move(phase, now)
        click = TrainingClick(point, detail)
        if phase != "next-stage":
            self.navigation_source = source
            self.navigation_click = click
            self.navigation_attempts = 1
            self.navigation_retry_at = now + 3
        return click

    def observe(self, screen: TrainingScreen, now: float) -> TrainingClick | None:
        current = self.current
        if current is None:
            return None
        if now >= self.deadline:
            raise TimeoutError(f"{current}: waiting for {self.phase}, last screen: {screen.name}")
        stable = self.previous == screen
        self.previous = screen
        if not stable:
            return None

        if screen.name == "notice" and screen.button:
            if self.notice_attempts >= 3 or now < self.notice_retry_at:
                return None
            self.notice_attempts += 1
            self.notice_retry_at = now + 3
            return TrainingClick(screen.button, "close notice")
        if screen.name != "unknown":
            self.notice_attempts = 0
        if self.navigation_source is not None:
            if screen == self.navigation_source:
                if self.navigation_attempts < 3 and now >= self.navigation_retry_at:
                    self.navigation_attempts += 1
                    self.navigation_retry_at = now + 3
                    click = self.navigation_click
                    return TrainingClick(click.point, "retry " + click.detail, click.hold_ms)
                return None
            if screen.name != "unknown":
                self.navigation_source = None

        if self.phase in ("menu", "open-menu", "return", "defeat-home") and screen.name == "menu":
            if self.pending_result:
                self.results[current] = self.pending_result
                self.pending_result = ""
                self._move("menu", now)
                return None
            if card := screen.cards.get(current):
                point, locked = card
                if locked:
                    self.results[current] = "locked"
                    self._move("menu", now)
                    return None
                return self._click("stage", now, point, "open training")
            return None

        if self.phase == "menu" and screen.name in ("stage", "prepare") and screen.back:
            phase = "exit-prepare" if screen.name == "prepare" else "open-menu"
            return self._click(phase, now, screen.back, "return to training list before starting")

        if self.phase in ("stage", "prepare", "next-stage") and screen.name in ("stage", "prepare"):
            if (screen.exhausted or screen.locked) and screen.back:
                self.pending_result = "exhausted" if screen.exhausted else "locked"
                reason = "daily attempts exhausted" if screen.exhausted else "leave locked training"
                phase = "exit-prepare" if screen.name == "prepare" else "return"
                return self._click(phase, now, screen.back, reason)

        if self.phase in ("stage", "prepare", "next-stage") and screen.name == "stage" and screen.button:
            if self.phase != "prepare":
                self._move("prepare", now)
                self.prepare_attempts = 0
                self.prepare_retry_at = now
            if self.prepare_attempts < 3 and now >= self.prepare_retry_at:
                detail = "open sortie preparation" if self.prepare_attempts == 0 else "retry sortie preparation"
                self.prepare_attempts += 1
                self.prepare_retry_at = now + 3
                return TrainingClick(screen.button, detail, hold_ms=100)

        if self.phase == "next-stage" and screen.name == "battle":
            self._move("battle", now)
            self.skip_at = now
            self.skip_attempts = 0
            self.continue_screen = None

        if self.phase == "defeat-home" and screen.name == "quest" and screen.button:
            return self._click("open-menu", now, screen.button, "open Battle Simulate")

        if self.phase in ("battle", "next-stage") and screen.name in ("level-up", "victory") and screen.button:
            if self.continue_screen != screen.name:
                self.continue_screen = screen.name
                self.continue_attempts = 0
                self.continue_at = now
            if self.continue_attempts >= 3 or now < self.continue_at:
                return None
            self.continue_attempts += 1
            self.continue_at = now + 2
            if self.phase == "battle" and screen.name == "victory":
                self.victories += 1
                return self._click("next-stage", now, screen.button, "victory, continue to next stage")
            return TrainingClick(screen.button, "continue result")

        if self.phase == "battle":
            if screen.name == "battle" and screen.button and self.skip_attempts < 3 and now >= self.skip_at:
                self.skip_attempts += 1
                self.skip_at = now + 3
                return TrainingClick(screen.button, "skip battle")
            if screen.name == "defeat" and screen.button:
                self.pending_result = "defeat"
                return self._click("defeat-home", now, screen.button, "defeat")
            return None

        if self.phase in ("return", "exit-prepare") and screen.name == "stage" and screen.back:
            return self._click("open-menu", now, screen.back, "return to training list")
        phase = NAVIGATION.get((self.phase, screen.name))
        if phase and screen.button:
            if phase == "battle":
                self.skip_at = now
                self.skip_attempts = 0
                self.continue_screen = None
            return self._click(phase, now, screen.button, {
                "quest": "open quests", "open-menu": "open Battle Simulate",
                "battle": "start battle",
            }[phase])
        return None
