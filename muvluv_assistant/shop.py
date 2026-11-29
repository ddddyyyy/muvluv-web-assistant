"""Sweep verified settlement shop pages in priority order."""

from dataclasses import dataclass


Point = tuple[float, float]
Matches = dict[str, Point | None]


@dataclass(frozen=True)
class Tab:
    selected: str
    available: str | None = None
    locked: str | None = None


@dataclass(frozen=True)
class Slot:
    enabled: tuple[str, ...]
    disabled: tuple[str, ...]


@dataclass(frozen=True)
class ShopPage:
    name: str
    tabs: tuple[Tab, ...]
    slots: tuple[Slot, ...]


@dataclass(frozen=True)
class ShopAction:
    kind: str
    name: str
    point: Point | None = None


@dataclass(frozen=True)
class ShopProfile:
    pages: tuple[ShopPage, ...]
    zero: str
    done: str


class ShopSweep:
    def __init__(self, profile: ShopProfile):
        self.profile = profile
        self.index = 0
        self.last_action: ShopAction | None = None
        self.selected_by: Tab | None = None
        self.tab_deadline = 0.0
        self.next_click = 0.0

    def observe(self, matches: Matches, now: float) -> ShopAction:
        if matches[self.profile.zero] is not None:
            return self._confirm(ShopAction("finish", "ore cleared", matches[self.profile.done]), now)
        if self.selected_by is not None:
            if matches[self.selected_by.selected] is None:
                if now >= self.tab_deadline:
                    return ShopAction("stop", "shop tab did not open")
                return ShopAction("wait", "waiting for selected shop tab")
            self.selected_by = None

        while self.index < len(self.profile.pages):
            page = self.profile.pages[self.index]
            for tab in page.tabs:
                if matches[tab.selected] is not None:
                    continue
                if tab.locked and matches[tab.locked] is not None:
                    break
                point = matches[tab.available] if tab.available else None
                action = self._confirm(ShopAction("tab", f"open {page.name}", point), now)
                if action.kind == "tab":
                    self.selected_by = tab
                    self.tab_deadline = now + 8
                return action
            else:
                action = self._purchase(page, matches)
                if action is not None:
                    return self._confirm(action, now)
            # Require two matching frames before leaving a locked or exhausted page.
            action = self._confirm(ShopAction("next", f"{page.name} exhausted"), now)
            if action.kind == "wait":
                return action
            self.index += 1
        return ShopAction("stop", "shop exhausted but ore is not zero")

    @staticmethod
    def _purchase(page: ShopPage, matches: Matches) -> ShopAction | None:
        unknown = False
        for slot in page.slots:
            enabled = [matches[name] for name in slot.enabled if matches[name] is not None]
            disabled = any(matches[name] is not None for name in slot.disabled)
            if len(enabled) == 1 and not disabled:
                return ShopAction("buy", f"buy or upgrade in {page.name}", enabled[0])
            if not disabled or enabled:
                unknown = True
        if unknown:
            return ShopAction("wait", f"unrecognized button state in {page.name}")
        return None

    def _confirm(self, action: ShopAction, now: float) -> ShopAction:
        stable = self.last_action == action
        self.last_action = action
        if action.kind != "next" and action.point is None:
            return ShopAction("wait", action.name)
        if not stable or now < self.next_click:
            return ShopAction("wait", action.name)
        self.last_action = None
        if action.kind != "next":
            self.next_click = now + 0.8
        return action
