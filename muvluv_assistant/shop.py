"""Sweep verified settlement shop pages in priority order."""

from dataclasses import dataclass, replace
from math import dist


Point = tuple[float, float]
Matches = dict[str, Point | None]
UNMARKED_SLOT_GRACE = 3.0
TAB_CONFIRM_RADIUS = 3.0
DAILY_MATERIALS = ("aggressive", "smart", "shy", "cute", "comical", "clever")
DAILY_REPORT_PAGES = ("skill_i", "skill_ii")
SHOP_TYPES = ("physical", "energy", "agile")


@dataclass(frozen=True)
class Tab:
    selected: str
    available: str | None = None
    locked: str | None = None


@dataclass(frozen=True)
class Slot:
    enabled: tuple[str, ...]
    disabled: tuple[str, ...]
    material: str | None = None


@dataclass(frozen=True)
class ShopPage:
    name: str
    tabs: tuple[Tab, ...]
    slots: tuple[Slot, ...]
    allow_unmarked_slots: bool = False
    priority: tuple[str, ...] = ()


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
    maximize_multiplier: bool = False
    daily_only: bool = False

    def with_page_priorities(self, priorities: dict[str, list[str]]) -> "ShopProfile":
        pages = list(self.pages)
        for category, order in priorities.items():
            if category not in ("equipment", "artifact"):
                raise ValueError(f"unknown shop category: {category}")
            if not isinstance(order, list) or any(key not in SHOP_TYPES for key in order):
                raise ValueError(f"{category}: expected physical, energy or agile")
            if len(set(order)) != len(order):
                raise ValueError(f"{category}: priority types must be unique")
            indices = [i for i, page in enumerate(pages) if page.name.startswith(category + "_")]
            group = [pages[i] for i in indices]
            names = [page.name for page in group]
            if any(names.count(f"{category}_{key}") != 1 for key in order):
                raise ValueError(f"{category}: each priority must match one configured page")
            ranks = {f"{category}_{key}": rank for rank, key in enumerate(order)}
            group.sort(key=lambda page: ranks.get(page.name, len(ranks)))
            for index, page in zip(indices, group):
                pages[index] = page
        return replace(self, pages=tuple(pages))

    def with_daily_priorities(self, priorities: dict[str, list[str]]) -> "ShopProfile":
        pages = list(self.pages)
        for name, materials in priorities.items():
            if name not in DAILY_REPORT_PAGES:
                raise ValueError(f"unknown Daily priority page: {name}")
            if not isinstance(materials, list) or any(
                not isinstance(material, str) or material not in DAILY_MATERIALS for material in materials
            ):
                raise ValueError(f"{name}: expected a list of Daily material types")
            if len(set(materials)) != len(materials):
                raise ValueError(f"{name}: Daily priority types must be unique")
            matches = [i for i, page in enumerate(pages) if page.name == name]
            if len(matches) != 1:
                raise ValueError(f"{name}: expected one Daily report page in the shop configuration")
            index = matches[0]
            slot_materials = [slot.material for slot in pages[index].slots]
            if any(slot_materials.count(material) != 1 for material in materials):
                raise ValueError(f"{name}: priority types must each match one configured shop slot")
            pages[index] = replace(pages[index], priority=tuple(materials))
        return replace(self, pages=tuple(pages))


class ShopSweep:
    def __init__(self, profile: ShopProfile):
        self.profile = profile
        self.index = 0
        self.last_action: ShopAction | None = None
        self.selected_by: Tab | None = None
        self.tab_deadline = 0.0
        self.tab_retry_at = 0.0
        self.tab_retries = 0
        self.next_click = 0.0
        self.unmarked_since: float | None = None
        self.multiplier_clicks = 0
        self.multiplier_max_seen = False
        self.full_pages = set()
        self.quota_page = None
        self.insufficient_pages = set()
        self.last_buy_page = None
        self.artifact_scanning = False
        self.scroll_from = None
        self.scroll_attempts = 0

    def observe(self, matches: Matches, now: float) -> ShopAction:
        if matches[self.profile.zero] is not None:
            return self._confirm(ShopAction("finish", "ore cleared", matches[self.profile.done]), now)
        if self.profile.maximize_multiplier:
            if matches.get("shop_multiplier_max") is not None:
                if not self.multiplier_max_seen:
                    self.multiplier_max_seen = True
                    self.last_action = None
                    return ShopAction("wait", "confirm shop multiplier MAX")
                self.multiplier_clicks = 0
            else:
                self.multiplier_max_seen = False
                if self.multiplier_clicks >= 8:
                    if now < self.next_click:
                        return ShopAction("wait", "waiting for shop multiplier MAX")
                    return ShopAction("stop", "shop multiplier did not reach MAX")
                point = matches.get("shop_multiplier_toggle")
                action = self._confirm(ShopAction("multiplier", "set shop multiplier MAX", point), now)
                if action.kind == "multiplier":
                    self.multiplier_clicks += 1
                    self.next_click = now + 1.5
                return action
        if self.selected_by is not None:
            tab = self.selected_by
            if tab.locked and matches[tab.locked] is not None:
                self.selected_by = None
                self.last_action = None
            elif matches[tab.selected] is not None:
                self.selected_by = None
            else:
                if now >= self.tab_deadline:
                    return ShopAction("stop", "shop tab did not open")
                tab = self.selected_by
                point = matches[tab.available] if tab.available else None
                if (point is not None and self.tab_retries < 2 and now >= self.tab_retry_at
                        and not (tab.locked and matches[tab.locked] is not None)):
                    action = self._confirm(ShopAction("tab", "retry shop tab", point), now)
                    if action.kind == "tab":
                        self.tab_retries += 1
                        self.tab_retry_at = now + 3
                    return action
                self.last_action = None
                return ShopAction("wait", "waiting for selected shop tab")

        while self.index < len(self.profile.pages):
            page = self.profile.pages[self.index]
            for tab in page.tabs:
                if matches[tab.selected] is not None:
                    continue
                self.unmarked_since = None
                if tab.locked and matches[tab.locked] is not None:
                    self.full_pages.add(page.name)
                    break
                point = matches[tab.available] if tab.available else None
                if point is None:
                    self.last_action = None
                    return ShopAction("wait", f"unrecognized tab button for {page.name}")
                action = self._confirm(ShopAction("tab", f"open {page.name}", point), now)
                if action.kind == "tab":
                    self.selected_by = tab
                    self.tab_deadline = now + 8
                    self.tab_retry_at = now + 3
                    self.tab_retries = 0
                return action
            else:
                if page.name.startswith("artifact_") and (
                    self.artifact_scanning or self.scroll_from is not None or matches.get("artifact_scroll_thumb")
                ):
                    action = self._scan_artifact(page, matches, now)
                else:
                    action = self._purchase(page, matches, now)
                if action is not None:
                    confirmed = self._confirm(action, now)
                    if confirmed.kind == "buy":
                        self.last_buy_page = page.name
                    elif confirmed.kind in ("scroll-up", "scroll-down"):
                        self.scroll_from = matches["artifact_scroll_thumb"][0]
                        self.scroll_attempts += 1
                    return confirmed
            # Require two matching frames before leaving a locked or exhausted page.
            action = self._confirm(ShopAction("next", f"{page.name} exhausted"), now)
            if action.kind == "wait":
                return action
            self.index += 1
            self.unmarked_since = None
            self.artifact_scanning = False
            self.scroll_from = None
            self.scroll_attempts = 0
        if self.profile.daily_only:
            full = all(page.name in self.full_pages for page in self.profile.pages)
            return self._confirm(ShopAction("finish", "daily fully purchased" if full else
                "daily unavailable; retry next round", matches.get(self.profile.done)), now)
        return ShopAction("stop", "shop exhausted but ore is not zero")

    def _scan_artifact(self, page, matches, now):
        thumb = matches.get("artifact_scroll_thumb")
        if thumb is None:
            return ShopAction("wait", f"waiting for scrollbar in {page.name}")
        if self.scroll_from is not None:
            if abs(thumb[0] - self.scroll_from) >= 2:
                self.scroll_from = None
                self.scroll_attempts = 0
                self.last_action = None
                return ShopAction("wait", f"confirm scrolled list in {page.name}")
            if now < self.next_click:
                return ShopAction("wait", f"waiting for list to scroll in {page.name}")
            if self.scroll_attempts >= 3:
                return ShopAction("stop", f"artifact list did not scroll in {page.name}")
        if not self.artifact_scanning and thumb[0] <= 163:
            self.artifact_scanning = True
        point = matches.get("artifact_visible_purchase")
        if self.artifact_scanning and self.scroll_from is None and point is not None:
            return ShopAction("buy", f"buy or upgrade in {page.name}", point)
        if self.artifact_scanning and self.scroll_from is None and thumb[1] >= 599:
            return None
        return ShopAction("scroll-down" if self.artifact_scanning else "scroll-up",
                          f"scan more items in {page.name}", (850., 380.))

    def _purchase(self, page: ShopPage, matches: Matches, now: float) -> ShopAction | None:
        if self.profile.daily_only:
            if matches.get("task_insufficient_ore") is not None and self.last_buy_page == page.name:
                self.insufficient_pages.add(page.name)
                self.last_buy_page = None
            if page.name in self.insufficient_pages:
                return None
            if matches.get("task_daily_quota_empty") is not None:
                if self.quota_page != page.name:
                    self.quota_page = page.name
                    return ShopAction("wait", "confirm Daily purchase limit")
                self.full_pages.add(page.name)
                return None
            self.quota_page = None
            self.full_pages.discard(page.name)
        unmarked = []
        ambiguous = []
        ranks = {material: index for index, material in enumerate(page.priority)}
        slots = sorted(enumerate(page.slots, 1), key=lambda item: ranks.get(item[1].material, len(ranks)))
        for index, slot in slots:
            enabled = [matches[name] for name in slot.enabled if matches[name] is not None]
            disabled = any(matches[name] is not None for name in slot.disabled)
            if len(enabled) == 1 and not disabled:
                self.unmarked_since = None
                return ShopAction("buy", f"buy or upgrade in {page.name}", enabled[0])
            if slot.material in ranks and (enabled or not disabled):
                return ShopAction("wait", f"unconfirmed priority button in {page.name}: {slot.material}")
            if enabled:
                ambiguous.append(index)
            elif not disabled:
                unmarked.append(index)
        if ambiguous:
            self.unmarked_since = None
            return ShopAction("wait", f"conflicting button markers in {page.name} slots {ambiguous}")
        if not unmarked:
            self.unmarked_since = None
            return None
        if self.unmarked_since is None:
            self.unmarked_since = now
        if not page.allow_unmarked_slots or now - self.unmarked_since < UNMARKED_SLOT_GRACE:
            return ShopAction("wait", f"unrecognized button state in {page.name} slots {unmarked}")
        return None

    def _confirm(self, action: ShopAction, now: float) -> ShopAction:
        if action.kind == "wait":
            self.last_action = None
            return action
        stable = self.last_action == action
        previous = self.last_action
        if action.kind in ("tab", "multiplier") and previous and previous.kind == action.kind and previous.name == action.name:
            # Screenshot normalization can move the same button center by a pixel.
            stable = (
                previous.point is not None and action.point is not None
                and dist(previous.point, action.point) <= TAB_CONFIRM_RADIUS
            )
        self.last_action = action
        if action.kind != "next" and action.point is None:
            return ShopAction("wait", action.name)
        if not stable or now < self.next_click:
            return ShopAction("wait", action.name)
        self.last_action = None
        if action.kind != "next":
            self.next_click = now + 0.8
        return action
