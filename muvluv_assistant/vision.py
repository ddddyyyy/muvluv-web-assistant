"""Load local game templates and recognize complete maze scenes."""

from dataclasses import dataclass, replace
from pathlib import Path
import math
import tomllib

import cv2
import numpy as np

from .maze import Kind, Observation, Scene
from .notices import NoticeVision
from .routes import RestRoute, DEFAULT_ROUTE_PRIORITY
from .shop import DAILY_MATERIALS, ShopPage, ShopProfile, Slot, Tab

WIDTH, HEIGHT = 1280, 720


@dataclass(frozen=True)
class Template:
    image: np.ndarray
    region: tuple[int, int, int, int]
    threshold: float
    min_light: float = 0
    max_light: float = 255
    topmost: bool = False

    def match(self, frame: np.ndarray) -> tuple[float, float] | None:
        x, y, width, height = self.region
        scores = cv2.matchTemplate(
            frame[y:y + height, x:x + width], self.image, cv2.TM_CCOEFF_NORMED
        )
        h, w = self.image.shape
        if self.topmost:
            rows = np.flatnonzero(np.any(scores >= self.threshold, axis=1))
            if not rows.size:
                return None
            start = int(rows[0])
            _, score, _, (left, top) = cv2.minMaxLoc(scores[start:start + h // 2 + 1])
            top += start
        else:
            _, score, _, (left, top) = cv2.minMaxLoc(scores)
        if not math.isfinite(score) or score < self.threshold:
            return None
        level = frame[y + top:y + top + h, x + left:x + left + w].mean()
        if not self.min_light <= level <= self.max_light:
            return None
        if self.topmost:
            return x + left + w / 2, y + top + h / 2
        # Adjacent fits to the same image are not independent candidates.
        scores[max(0, top - h // 2):top + h // 2 + 1,
               max(0, left - w // 2):left + w // 2 + 1] = -1
        if float(scores.max()) >= max(self.threshold, score - 0.04):
            return None
        return x + left + w / 2, y + top + h / 2


def load_templates(directory: Path, specs: dict) -> dict[str, Template]:
    templates = {}
    for name, spec in specs.items():
        region = tuple(spec["region"])
        x, y, w, h = region
        threshold = float(spec.get("threshold", 0.9))
        if any(type(v) is not int for v in region) or min(x, y) < 0 or min(w, h) < 1:
            raise ValueError(f"{name}: invalid region")
        if x + w > WIDTH or y + h > HEIGHT or not 0 < threshold <= 1:
            raise ValueError(f"{name}: region or threshold out of bounds")
        path = directory / spec["file"]
        image = cv2.imdecode(np.frombuffer(path.read_bytes(), dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
        if image is None or image.shape[0] > h or image.shape[1] > w or image.std() < 1:
            raise ValueError(f"{name}: invalid or featureless template")
        min_light, max_light = float(spec.get("min_light", 0)), float(spec.get("max_light", 255))
        if not 0 <= min_light <= max_light <= 255:
            raise ValueError(f"{name}: invalid template brightness range")
        topmost = spec.get("topmost", False)
        if type(topmost) is not bool:
            raise ValueError(f"{name}: topmost must be a boolean")
        templates[name] = Template(image, region, threshold, min_light, max_light, topmost)
    return templates


class Vision:
    def __init__(
        self, templates: dict[str, Template], scenes: list[Scene], finish_shop: bool = False,
        shop_profile: ShopProfile | None = None,
    ):
        self.templates = templates
        self.notices = NoticeVision()
        self.craft_ok = load_templates(Path(__file__).with_name("assets") / "maze_tasks", {
            "ok": {"file": "exit_ok.png", "region": [655, 455, 205, 150],
                   "threshold": .90, "min_light": 120},
        })["ok"]
        self.rest_route = RestRoute(DEFAULT_ROUTE_PRIORITY)
        self.scenes = scenes
        self.finish_shop = finish_shop
        self.shop_profile = shop_profile

    @classmethod
    def load(cls, manifest: Path) -> "Vision":
        with manifest.open("rb") as file:
            data = tomllib.load(file)
        templates = load_templates(manifest.parent, data["templates"])
        # MAX shifts 購入 rightward inside the same button.
        for index in range(6):
            name = f"buy_{index}"
            if data["templates"].get(name, {}).get("file") == "daily_buy_mark.png":
                templates[name] = replace(templates[name],
                    region=(494 if index % 2 == 0 else 1017, (197,329,461)[index//2], 203,57))
        if data["templates"].get("event_option", {}).get("file") == "event_option.png":
            templates["event_option"] = replace(templates["event_option"],
                min_light=max(60,templates["event_option"].min_light))
        if "battle_skip" in templates:
            templates.update(load_templates(Path(__file__).with_name("assets") / "defaults/training", {
                "battle_pause": {"file": "pause.png", "region": [1078,41,47,49],
                                 "threshold": .85, "min_light": 60}}))
            templates.update(load_templates(Path(__file__).with_name("assets") / "maze_tasks", {
                "boss_skip_locked": {"file": "boss_skip_locked.png", "region": [1155,46,96,41],
                                     "threshold": .90},
                "boss_skip": {"file": "boss_skip.png", "region": [1155,46,96,41],
                              "threshold": .92, "min_light": 115}}))
        if "event_panel" in templates and "event_option" in templates:
            templates.update(load_templates(Path(__file__).with_name("assets") / "maze_tasks", {
                "forced_exit_message": {"file": "forced_exit_message.png",
                    "region": [630,280,580,110], "threshold": .9, "min_light": 35}}))
        # Older local profiles only observed these Daily tabs while locked.
        # Supply the unlocked state so existing installations can open them.
        for name, x in (("disk", 478), ("unit", 632)):
            available = f"{name}_off"
            if f"{name}_on" in templates and available not in templates:
                templates.update(load_templates(Path(__file__).with_name("assets") / "shop", {
                    available: {
                        "file": f"{name}_available.png", "region": [x, 100, 153, 48],
                        "threshold": 0.9, "min_light": 190,
                    },
                }))
        for name, x in (("disk", 478), ("unit", 632)):
            selected = f"{name}_on"
            if data["templates"].get(selected, {}).get("file") == "active_tab_edge.png":
                templates.update(load_templates(Path(__file__).with_name("assets") / "shop", {
                    selected: {
                        "file": f"{name}_selected.png", "region": [x, 100, 153, 48],
                        "threshold": 0.9, "min_light": 90, "max_light": 190,
                    },
                }))
        if data["templates"].get("physical_off", {}).get("file") == "active_tab_edge.png":
            templates.update(load_templates(Path(__file__).with_name("assets") / "shop", {
                "physical_off": {
                    "file": "physical_available.png", "region": [171, 100, 153, 48],
                    "threshold": 0.9, "min_light": 190,
                },
            }))
        if "shop" in data and data["shop"]["zero"] == "ore_zero":
            templates.update(load_templates(Path(__file__).with_name("assets") / "shop", {
                "ore_zero_alternate": {
                    "file": "ore_zero_alternate.png", "region": [1191, 40, 65, 33],
                    "threshold": 0.98,
                },
            }))
        if data["templates"].get("ordinary_next", {}).get("file") == "ordinary_next.png":
            templates.update(load_templates(Path(__file__).with_name("assets") / "maze", {
                "ordinary_next_alternate": {
                    "file": "ordinary_next_alternate.png", "region": [1105, 636, 98, 61],
                    "threshold": 0.9,
                },
            }))
        if "shop" in data:
            templates.update(load_templates(Path(__file__).with_name("assets") / "shop", {
                "shop_multiplier_max": {"file": "multiplier_max.png", "region": [1138, 104, 88, 53], "threshold": .88, "min_light": 115},
                "shop_multiplier_toggle": {"file": "multiplier_toggle.png", "region": [1218, 102, 57, 57], "threshold": .88, "min_light": 120},
                "shop_multiplier_toggle_alternate": {"file": "multiplier_toggle_alternate.png", "region": [1218, 102, 57, 57], "threshold": .88, "min_light": 120},
            }))
        if data["templates"].get("support_title", {}).get("file") == "support_heading.png":
            templates.update(load_templates(Path(__file__).with_name("assets") / "maze", {
                "support_title_light": {"file": "support_heading_light.png",
                                        "region": [475, 155, 292, 75], "threshold": .89},
            }))
        scenes = []
        for spec in data["scenes"]:
            continuation = (
                (spec["id"] == "support-skip" and spec.get("click") == "support_leave")
                or (spec["id"] == "battle-defeat" and spec["kind"] == "defeat")
                or (spec["kind"] == "step" and spec.get("click") in ("event_next", "ordinary_next"))
            )
            retry = spec.get("retry", continuation)
            scenes.append(Scene(
                name=spec["id"], kind=Kind(spec["kind"]), require=tuple(spec["require"]),
                click=spec.get("click"), following=tuple(spec.get("next", [])),
                floor=spec.get("floor"), timeout=float(spec.get("timeout", 30)),
                retry=retry,
                click_offset=tuple(spec.get("click_offset", [0, 0])),
                exclude=tuple(spec.get("exclude", [])),
                max_retries=spec.get("max_retries", 3 if continuation and retry else None),
                retry_delay=(float(spec["retry_delay"]) if "retry_delay" in spec
                             else 2.5 if continuation and retry else None),
            ))
        route = next((scene for scene in scenes if scene.name == "route-confirm-default"), None)
        if route is not None and not any(scene.name == "craft-skip" for scene in scenes):
            templates.update(load_templates(Path(__file__).with_name("assets") / "maze_tasks", {
                "craft_title": {"file": "craft_title.png", "region": [540,16,199,66], "threshold": .92},
                "craft_exit": {"file": "craft_exit.png", "region": [878,620,174,55],
                               "threshold": .92, "min_light": 150},
            }))
            scenes[scenes.index(route)] = replace(route, following=(*route.following, "craft-skip"))
            scenes.append(Scene("craft-skip", Kind.STEP, ("craft_title", "craft_exit"), "craft_exit",
                                (route.name, *route.following), retry=True, max_retries=2, retry_delay=3))
        names = {scene.name for scene in scenes}
        if len(names) != len(scenes):
            raise ValueError("scene IDs must be unique")
        for scene in scenes:
            cls._validate(scene, names, templates)
        kinds = {scene.kind for scene in scenes}
        if not {Kind.READY, Kind.STOP} <= kinds or not kinds & {Kind.VICTORY, Kind.RESULTS}:
            raise ValueError("templates must include ready, stop and a round results scene")
        finish_shop = data.get("finish_shop", False)
        if type(finish_shop) is not bool:
            raise ValueError("finish_shop must be a boolean")
        shop_profile = cls._load_shop(data["shop"], templates) if "shop" in data else None
        if "forced_exit_message" in templates:
            scenes = [replace(scene, exclude=(*scene.exclude, "forced_exit_message"))
                      if scene.name == "event-first" or (scene.name == "event-result" and "event_next" in templates)
                      else scene for scene in scenes]
            retreat_following = ("final-shop", "maze-results", "maze-entry")
            has_exit_result = "event_next" in templates
            scenes.append(Scene("forced-escape", Kind.RETREAT,
                ("event_panel", "event_option", "forced_exit_message"), "event_option",
                (("forced-escape-result",) if has_exit_result else ()) + retreat_following,
                retry=True, click_offset=(100, 0),
                exclude=("event_next",) if has_exit_result else (), max_retries=2, retry_delay=3))
            if has_exit_result:
                scenes.append(Scene("forced-escape-result", Kind.RETREAT,
                    ("event_panel", "event_next", "forced_exit_message"), "event_next",
                    retreat_following, retry=True, max_retries=2, retry_delay=3))
        if any(scene.kind is Kind.SHOP for scene in scenes) and not shop_profile:
            raise ValueError("shop scene requires a shop profile")
        return cls(templates, scenes, finish_shop or shop_profile is not None, shop_profile)

    @staticmethod
    def _load_shop(spec: dict, templates: dict[str, Template]) -> ShopProfile:
        pages = []
        markers = {spec["zero"], spec["done"]}
        for page in spec["pages"]:
            tabs = []
            for tab in page["tabs"]:
                tab = dict(tab)
                if "available" not in tab and tab["selected"] in ("disk_on", "unit_on"):
                    available = tab["selected"].replace("_on", "_off")
                    if available in templates:
                        tab["available"] = available
                tabs.append(Tab(**tab))
            tabs = tuple(tabs)
            slots = tuple(
                Slot(tuple(slot["enabled"]), tuple(slot["disabled"]), slot.get("material"))
                for slot in page["slots"]
            )
            if (page["name"] in ("disk", "unit")
                    and any(tab.selected == f"{page['name']}_on" for tab in tabs)
                    and len(slots) == 6):
                # Legacy Daily profiles copied the six report slots into these
                # pages. Upgrade disks and units each have only the first slot.
                slots = slots[:1]
            if not tabs or not slots or any(not slot.enabled or not slot.disabled for slot in slots):
                raise ValueError(f"{page['name']}: expected tabs and enabled/disabled button markers")
            if any(slot.material is not None and slot.material not in DAILY_MATERIALS for slot in slots):
                raise ValueError(f"{page['name']}: unknown Daily material type")
            for tab in tabs:
                markers.update(name for name in (tab.selected, tab.available, tab.locked) if name)
            for slot in slots:
                markers.update((*slot.enabled, *slot.disabled))
            allow_unmarked_slots = page.get("allow_unmarked_slots", False)
            if type(allow_unmarked_slots) is not bool:
                raise ValueError(f"{page['name']}: allow_unmarked_slots must be a boolean")
            pages.append(ShopPage(page["name"], tabs, slots, allow_unmarked_slots))
        if not pages or not markers <= templates.keys():
            raise ValueError("shop profile references missing pages or templates")
        priorities = spec.get("daily_priority", {})
        if not isinstance(priorities, dict):
            raise ValueError("shop.daily_priority must be a table")
        page_priorities = spec.get("page_priority", {})
        if not isinstance(page_priorities, dict):
            raise ValueError("shop.page_priority must be a table")
        return (ShopProfile(tuple(pages), spec["zero"], spec["done"], maximize_multiplier="shop_multiplier_max" in templates)
                .with_daily_priorities(priorities).with_page_priorities(page_priorities))

    @staticmethod
    def _validate(scene: Scene, names: set[str], templates: dict[str, Template]) -> None:
        if not scene.require or not set(scene.require) <= templates.keys():
            raise ValueError(f"{scene.name}: missing or unknown scene markers")
        if not set(scene.exclude) <= templates.keys() or set(scene.require) & set(scene.exclude):
            raise ValueError(f"{scene.name}: invalid excluded scene markers")
        if scene.click and (scene.click not in templates or (scene.kind is not Kind.POPUP and not scene.following)):
            raise ValueError(f"{scene.name}: click requires a template and next scenes")
        if len(scene.click_offset) != 2 or any(type(value) is not int for value in scene.click_offset):
            raise ValueError(f"{scene.name}: click_offset must contain two integers")
        if not set(scene.following) <= names - {scene.name}:
            raise ValueError(f"{scene.name}: invalid next scene")
        if scene.kind in (
            Kind.NAVIGATE, Kind.ENTRY, Kind.READY, Kind.STEP, Kind.RETURN, Kind.POPUP, Kind.DEFEAT, Kind.RESULTS,
        ) and not scene.click:
            raise ValueError(f"{scene.name}: a click is required")
        if scene.floor is not None and (not isinstance(scene.floor, str) or not scene.floor.strip()):
            raise ValueError(f"{scene.name}: floor must be a nonempty string")
        if scene.kind in (Kind.WAIT, Kind.STOP) and scene.click:
            raise ValueError(f"{scene.name}: blocking scenes cannot click")
        if scene.kind is Kind.SHOP and (scene.click or not scene.following):
            raise ValueError(f"{scene.name}: shop scene needs an exit transition and no fixed click")
        if not math.isfinite(scene.timeout) or scene.timeout <= 0:
            raise ValueError(f"{scene.name}: timeout must be positive")
        if type(scene.retry) is not bool or (scene.retry and scene.kind not in (Kind.ENTRY, Kind.STEP, Kind.DEFEAT, Kind.RETURN)):
            raise ValueError(f"{scene.name}: retry is only allowed on navigation and defeat continuation")
        if scene.max_retries is not None and (type(scene.max_retries) is not int or scene.max_retries < 0):
            raise ValueError(f"{scene.name}: max_retries must be a non-negative integer")
        if scene.retry_delay is not None and (not math.isfinite(scene.retry_delay) or scene.retry_delay <= 0):
            raise ValueError(f"{scene.name}: retry_delay must be positive")

    @staticmethod
    def _event_panel(frame: np.ndarray) -> tuple[float, float] | None:
        """Find the shared event title bar independently of its text and height.

        Event text length moves this bar vertically. In particular, the escape
        outcome lies below the old template's search area. Only the full-width
        right-hand blue bar qualifies; route/shop headers and option outlines
        are narrower or lack its filled interior. Callers also require a known
        event option or continuation button before accepting this layout.
        """
        hsv = cv2.cvtColor(frame[30:460, 540:1275], cv2.COLOR_BGR2HSV)
        mask = cv2.inRange(hsv, (85, 100, 100), (115, 255, 255))
        _, _, components, _ = cv2.connectedComponentsWithStats(mask)
        candidates = []
        for x, y, width, height, area in components[1:]:
            x, y = int(x) + 540, int(y) + 30
            if (550 <= x <= 650 and 1240 <= x + width <= 1275
                    and 600 <= width <= 710 and 30 <= height <= 75
                    and area >= width * height * .65):
                candidates.append((x + width / 2, y + height / 2))
        return candidates[0] if len(candidates) == 1 else None

    def _scrollable_artifact(self, frame, gray, matches):
        # The scrollbar thumb is a narrow, continuous cyan strip at the list edge.
        blue, green, red = frame[157:607, 1246:1251].transpose(2, 0, 1)
        rows = np.flatnonzero(((blue > 200) & (green > 105) & (green < 205) & (red < 65)).sum(axis=1) >= 3)
        if rows.size < 30 or rows[-1] - rows[0] + 1 != rows.size:
            return
        matches["artifact_scroll_thumb"] = (float(rows[0] + 157), float(rows[-1] + 157))
        candidates = []
        for marker in ("upgrade_0", "invest_0"):
            if marker not in self.templates:
                continue
            template = self.templates[marker]
            for left in (490, 1011):
                area = gray[159:604, left:left + 209]
                height, width = template.image.shape
                if height > area.shape[0] or width > area.shape[1]:
                    continue
                scores = cv2.matchTemplate(area, template.image, cv2.TM_CCOEFF_NORMED)
                integral = cv2.integral(area)
                light = (integral[height:, width:] - integral[:-height, width:]
                         - integral[height:, :-width] + integral[:-height, :-width]) / (height * width)
                visible = (scores >= template.threshold) & (light >= template.min_light) & (light <= template.max_light)
                candidate_rows = np.flatnonzero(visible.any(axis=1))
                if candidate_rows.size:
                    top = int(candidate_rows[0])
                    # Choose the strongest fit near the topmost visible button.
                    end = top + height // 2 + 1
                    _, _, _, (x, y) = cv2.minMaxLoc(np.where(visible[top:end], scores[top:end], -1))
                    candidates.append((left + x + width / 2, 159 + top + y + height / 2))
        if candidates:
            matches["artifact_visible_purchase"] = min(candidates, key=lambda point: (point[1], point[0]))

    def _craft_exit_ok(self, frame: np.ndarray, close: tuple[float, float]):
        # The modal dims both craft controls. Keep their shape checks, including
        # the exit label below the dialog, but allow the darker background.
        title = self.templates.get("craft_title")
        exit_button = self.templates.get("craft_exit")
        confirmation = self.notices.templates.get("confirmation")
        x, y = map(round, close)
        if not (title and exit_button and confirmation is not None and 930 <= x <= 970 and 105 <= y <= 220):
            return None
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        if title.match(gray) is None or replace(exit_button, min_light=0).match(gray) is None:
            return None
        heading = gray[y-26:y+26, 540:740]
        if cv2.matchTemplate(heading, confirmation, cv2.TM_CCOEFF_NORMED).max() < .88:
            return None
        return self.craft_ok.match(gray)

    def observe(self, frame: np.ndarray, floor: str | None = None) -> Observation:
        if frame.shape[:2] != (HEIGHT, WIDTH):
            raise ValueError("frame must be normalized to 1280x720")
        if point := self.notices.observe(frame):
            return Observation(Scene("common-notice", Kind.POPUP, ()), point,
                               craft_exit_ok=self._craft_exit_ok(frame, point))
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        matches = {name: template.match(gray) for name, template in self.templates.items()}
        if matches.get("support_leave") and not matches.get("support_title") and matches.get("support_title_light"):
            matches["support_title"] = matches["support_title_light"]
        if matches.get("boss_skip_locked"):
            # The padlock confirms combat alongside pause, but never permits a click.
            matches["battle_skip"] = matches["boss_skip"] = None
            if matches.get("battle_pause"):
                matches["battle_display"] = matches["battle_pause"]
        elif not matches.get("battle_display") and matches.get("battle_pause") and matches.get("boss_skip"):
            # Two separate combat controls confirm the HUD when the translucent
            # TURN title blends into the arena background.
            matches["battle_display"] = matches["battle_pause"]
        if matches.get("battle_display") and not matches.get("battle_skip") and matches.get("boss_skip"):
            x, y = map(round, matches["boss_skip"])
            blue, green, red = frame[y-6:y+6, x-45:x-32].mean(axis=(0, 1))
            if blue - red >= 30 and green - red >= 25:
                matches["battle_skip"] = matches["boss_skip"]
        if "shop_multiplier_toggle" in matches and matches["shop_multiplier_toggle"] is None:
            matches["shop_multiplier_toggle"] = matches.get("shop_multiplier_toggle_alternate")
        if "shop_multiplier_max" in matches and matches["shop_multiplier_max"] is None:
            marker = self.templates["shop_multiplier_max"]
            for scale in (.85, 1.15, 1.3, 1.45):
                scaled = replace(marker, image=cv2.resize(marker.image, None, fx=scale, fy=scale))
                if point := scaled.match(gray):
                    matches["shop_multiplier_max"] = point
                    break
        if ("event_panel" in matches and matches["event_panel"] is None
                and (matches.get("event_next") is not None or matches.get("event_option") is not None)):
            matches["event_panel"] = self._event_panel(frame)
        if "ordinary_next_alternate" in matches and matches.get("ordinary_next") is None:
            matches["ordinary_next"] = matches["ordinary_next_alternate"]
        if "ore_zero_alternate" in matches and matches.get("ore_zero") is None:
            matches["ore_zero"] = matches["ore_zero_alternate"]
        scenes = [
            scene for scene in self.scenes
            if all(matches[name] is not None for name in scene.require)
            and all(matches[name] is None for name in scene.exclude)
            and not (scene.kind is Kind.RETURN and scene.floor is not None and scene.floor != floor)
        ]
        scenes = [scene for scene in scenes if scene.kind is not Kind.NAVIGATE] or scenes
        stops = [scene for scene in scenes if scene.kind is Kind.STOP]
        if stops:
            return Observation(stops[0])
        defeats = [scene for scene in scenes if scene.kind is Kind.DEFEAT]
        if defeats:
            scenes = defeats
        waits = [scene for scene in scenes if scene.kind is Kind.WAIT]
        popups = [scene for scene in scenes if scene.kind is Kind.POPUP]
        if waits:
            return Observation(waits[0])
        if popups:
            scene = popups[0]
        elif len(scenes) != 1:
            detail = ", ".join(scene.name for scene in scenes) or "no scene matched"
            return Observation(None, detail=detail)
        else:
            scene = scenes[0]
        if scene.name == "route-confirm-default":
            if point := self.rest_route.choose(frame):
                return Observation(Scene("route-priority-choice", Kind.POPUP, ()), point)
        if scene.kind is Kind.SHOP:
            if matches.get("artifact_on") is not None:
                self._scrollable_artifact(frame, gray, matches)
            return Observation(scene, shop_matches=matches)
        point = matches.get(scene.click) if scene.click else None
        if point is not None:
            x, y = (coordinate + offset for coordinate, offset in zip(point, scene.click_offset))
            point = (x, y) if 0 <= x < WIDTH and 0 <= y < HEIGHT else None
        return Observation(scene, point)
