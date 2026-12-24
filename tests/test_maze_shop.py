import unittest
from dataclasses import replace

from muvluv_assistant.maze import Kind, MazeRun, Observation, Scene
from muvluv_assistant.shop import ShopPage, ShopProfile, ShopSweep, Slot, Tab


def page(name, locked=None, parent=None):
    tabs = (Tab(f"{name}-on", f"{name}-off", locked),)
    return ShopPage(name, (parent, *tabs) if parent else tabs, (
        Slot((f"{name}-pink",), (f"{name}-grey",)),
    ))


DAILY = Tab("daily-on", "daily-off")
PROFILE = ShopProfile((
    page("reports-i", parent=DAILY), page("reports-ii", parent=DAILY),
    page("disk", "disk-locked", DAILY), page("mining"), page("other"),
), "zero", "done")
MARKERS = {
    marker for p in PROFILE.pages for t in p.tabs
    for marker in (t.selected, t.available, t.locked) if marker
} | {
    marker for p in PROFILE.pages for s in p.slots for marker in (*s.enabled, *s.disabled)
} | {"zero", "done"}


def matches(*found):
    return {marker: ((10, 20) if marker in found else None) for marker in MARKERS}


class ShopTests(unittest.TestCase):
    def test_multiplier_max_blocks_purchase_until_confirmed_and_never_wraps(self):
        sweep = ShopSweep(replace(PROFILE, maximize_multiplier=True))
        frame = matches("daily-on", "reports-i-on", "reports-i-pink")
        frame["shop_multiplier_toggle"] = (1240, 126)
        self.assertEqual(sweep.observe(frame, 0).kind, "wait")
        self.assertEqual(sweep.observe(frame, 1).kind, "multiplier")
        self.assertEqual(sweep.observe(frame, 2).kind, "wait")
        frame["shop_multiplier_max"] = (1180, 126)
        self.assertEqual(sweep.observe(frame, 3).kind, "wait")
        self.assertEqual(sweep.observe(frame, 4).kind, "wait")
        self.assertEqual(sweep.observe(frame, 5).kind, "buy")
        self.assertEqual(sweep.multiplier_clicks, 0)
        # A later tab resets the multiplier; purchases must be blocked again.
        frame["shop_multiplier_max"] = None
        self.assertEqual(sweep.observe(frame, 7).kind, "wait")
        self.assertEqual(sweep.observe(frame, 8).kind, "multiplier")

    def test_multiplier_missing_or_unresponsive_never_buys(self):
        sweep = ShopSweep(replace(PROFILE, maximize_multiplier=True))
        frame = matches("daily-on", "reports-i-on", "reports-i-pink")
        for now in range(4):
            self.assertEqual(sweep.observe(frame, now).kind, "wait")
        frame["shop_multiplier_toggle"] = (1240, 126)
        actions = [sweep.observe(frame, now).kind for now in range(4, 25)]
        self.assertEqual(actions.count("multiplier"), 8)
        self.assertNotIn("buy", actions)
        self.assertIn("stop", actions)

    def test_equipment_and_artifact_page_priority_preserves_other_categories(self):
        pages = tuple(page(name) for name in (
            "daily", "mining", "equipment_physical", "equipment_energy", "equipment_agile",
            "artifact_physical", "artifact_energy", "artifact_agile",
        ))
        original = ShopProfile(pages, "zero", "done")
        ordered = original.with_page_priorities({"equipment": ["agile"], "artifact": ["energy", "physical"]})
        self.assertEqual([p.name for p in ordered.pages], [
            "daily", "mining", "equipment_agile", "equipment_physical", "equipment_energy",
            "artifact_energy", "artifact_physical", "artifact_agile",
        ])
        self.assertEqual(original.pages, pages)
        for order in (["agile", "agile"], ["unknown"]):
            with self.assertRaises(ValueError):
                original.with_page_priorities({"equipment": order})

    def test_legacy_daily_disk_and_unit_use_only_their_single_product(self):
        from muvluv_assistant.vision import Vision
        templates = dict.fromkeys(("zero", "done", "daily_on", "daily_off",
                                   "disk_on", "disk_off", "unit_on", "unit_off",
                                   "disk_locked", "unit_locked", "buy", "grey"))
        pages = [
            {"name": name,
             "tabs": [{"selected": "daily_on", "available": "daily_off"},
                      {"selected": f"{name}_on", "locked": f"{name}_locked"}],
             "slots": [{"enabled": ["buy"], "disabled": ["grey"]}] * 6}
            for name in ("disk", "unit")
        ]
        profile = Vision._load_shop({"zero": "zero", "done": "done", "pages": pages}, templates)
        for page in profile.pages:
            self.assertEqual(len(page.slots), 1)
            self.assertEqual(page.tabs[-1].available, f"{page.name}_off")
        sweep = ShopSweep(profile)
        found = {name: None for name in templates}
        found.update(daily_on=(1, 1), disk_on=(2, 2), unit_off=(3, 3), grey=(4, 4))
        sweep.observe(found, 0)
        sweep.observe(found, 1)
        action = sweep.observe(found, 2)
        self.assertEqual((action.kind, action.point), ("tab", (3, 3)))

    def test_missed_tab_retries_without_extending_deadline_or_buying(self):
        sweep = ShopSweep(PROFILE)
        frame = matches("daily-off")
        sweep.observe(frame, 0)
        self.assertEqual(sweep.observe(frame, .5).kind, "tab")
        deadline = sweep.tab_deadline
        self.assertEqual(sweep.observe(frame, 3.5).kind, "wait")
        self.assertEqual(sweep.observe(frame, 4).kind, "tab")
        self.assertEqual(sweep.observe(frame, 7).kind, "wait")
        self.assertEqual(sweep.observe(frame, 7.5).kind, "tab")
        self.assertEqual(sweep.tab_deadline, deadline)
        self.assertEqual(sweep.observe(frame, deadline).kind, "stop")
        self.assertEqual(sweep.index, 0)

    def setUp(self):
        self.sweep = ShopSweep(PROFILE)
        self.now = 100

    def observe(self, *found):
        self.now += 1
        return self.sweep.observe(matches(*found), self.now)

    def action(self, *found):
        self.observe(*found)
        return self.observe(*found)

    def test_repeats_without_reading_a_balance_delta_until_grey(self):
        frame = ("daily-on", "reports-i-on", "reports-i-pink", "done")
        self.assertEqual(self.action(*frame).kind, "buy")
        self.assertEqual(self.action(*frame).kind, "buy")
        next_tab = ("daily-on", "reports-i-on", "reports-i-grey", "reports-ii-off")
        self.assertEqual(self.action(*next_tab).kind, "wait")
        self.assertEqual(self.observe(*next_tab).name, "open reports-ii")
        self.assertEqual(self.action("daily-on", "reports-ii-on", "reports-ii-pink").kind, "buy")

    def test_locked_daily_tab_is_skipped_before_mining_and_other(self):
        self.sweep.index = 2
        prior = ("daily-on", "disk-locked", "mining-off")
        self.assertEqual(self.action(*prior).kind, "wait")
        self.assertEqual(self.observe(*prior).name, "open mining")
        self.assertEqual(self.action("mining-on", "mining-pink").kind, "buy")
        later = ("mining-on", "mining-grey", "other-off")
        self.assertEqual(self.action(*later).kind, "wait")
        self.assertEqual(self.observe(*later).name, "open other")
        self.assertEqual(self.action("other-on", "other-pink").kind, "buy")

    def test_finishes_only_when_zero_is_visible(self):
        self.sweep.index = 4
        self.assertEqual(self.action("other-on", "other-grey", "done").kind, "stop")
        action = self.action("zero", "done")
        self.assertEqual((action.kind, action.point), ("finish", (10, 20)))

    def test_missing_or_ambiguous_button_does_not_advance(self):
        self.assertEqual(self.action("daily-on", "reports-i-on").kind, "wait")
        ambiguous = ("daily-on", "reports-i-on", "reports-i-pink", "reports-i-grey")
        self.assertEqual(self.action(*ambiguous).kind, "wait")
        self.assertEqual(self.sweep.index, 0)

    def test_upgrade_scan_moves_on_after_no_buy_button_but_keeps_buying_when_one_appears(self):
        mining, other = PROFILE.pages[-2:]
        self.sweep = ShopSweep(replace(PROFILE, pages=(replace(mining, allow_unmarked_slots=True), other)))
        unmarked = ("mining-on", "other-off", "done")
        self.assertIn("unrecognized button state in mining", self.action(*unmarked).name)
        self.assertEqual(self.action("mining-on", "mining-pink").kind, "buy")
        for _ in range(4):
            self.assertEqual(self.observe(*unmarked).kind, "wait")
            self.assertEqual(self.sweep.index, 0)
        self.assertEqual(self.observe(*unmarked).name, "open other")
        self.assertEqual(self.observe(*unmarked).kind, "tab")
        self.assertEqual(self.action("other-on", "other-pink", "done").kind, "buy")
        self.assertEqual(self.action("other-on", "other-grey", "done").kind, "stop")

    def test_upgrade_scan_waits_when_enabled_and_disabled_markers_conflict(self):
        mining = replace(PROFILE.pages[-2], allow_unmarked_slots=True)
        self.sweep = ShopSweep(replace(PROFILE, pages=(mining,)))
        found = ("mining-on", "mining-pink", "mining-grey", "done")
        self.observe(*found)
        self.now += 10
        self.assertIn("conflicting button markers in mining", self.observe(*found).name)
        self.assertEqual(self.sweep.index, 0)

    def test_tab_must_be_visibly_selected_to_buy(self):
        self.assertEqual(self.action("daily-off").kind, "tab")
        self.assertEqual(self.action("reports-i-on", "reports-i-pink").kind, "wait")
        self.now += 8
        self.assertEqual(self.observe("reports-i-on", "reports-i-pink").kind, "stop")

    def test_daily_report_priorities_are_independent_and_wait_for_confirmed_disabled_state(self):
        slots = (Slot(("red",), ("red-off",), "aggressive"), Slot(("blue",), ("blue-off",), "smart"))
        report_i = ShopPage("skill_i", (Tab("i-on"),), slots)
        report_ii = ShopPage("skill_ii", (Tab("ii-on"),), slots)
        profile = ShopProfile((report_ii, report_i), "zero", "done").with_daily_priorities({
            "skill_i": ["smart"], "skill_ii": ["aggressive"],
        })
        for index, (active, prioritized, point) in enumerate((
            ("ii-on", "red", (10, 20)), ("i-on", "blue", (30, 20)),
        )):
            sweep = ShopSweep(profile)
            sweep.index = index
            frame = {"zero": None, active: (0, 0), "red": (10, 20), "blue": (30, 20),
                     "red-off": None, "blue-off": None}
            available = frame[prioritized]
            frame[prioritized] = None
            self.assertEqual(sweep.observe(frame, 0).kind, "wait")
            frame[prioritized] = available
            self.assertEqual(sweep.observe(frame, 1).kind, "wait")
            self.assertEqual(sweep.observe(frame, 2).point, point)
            frame[prioritized], frame[f"{prioritized}-off"] = None, point
            sweep.observe(frame, 3)
            fallback = (30, 20) if prioritized == "red" else (10, 20)
            self.assertEqual(sweep.observe(frame, 4).point, fallback)

    def test_tab_confirmation_tolerates_jitter_but_requires_consecutive_matching_frames(self):
        self.sweep.index = 3
        found = matches("mining-off")
        self.assertEqual(self.sweep.observe(found, 1).kind, "wait")
        missing = self.sweep.observe(matches(), 2)
        self.assertEqual(missing.name, "unrecognized tab button for mining")
        found["mining-off"] = (11, 20)
        self.assertEqual(self.sweep.observe(found, 3).kind, "wait")
        found["mining-off"] = (16, 20)
        self.assertEqual(self.sweep.observe(found, 4).kind, "wait")
        found["mining-off"] = (15, 21)
        action = self.sweep.observe(found, 5)
        self.assertEqual((action.kind, action.point), ("tab", (15, 21)))

    def test_maze_finishes_last_shop_then_stops_at_original_entry(self):
        run = MazeRun(1, finish_shop=True, shop_profile=PROFILE)
        ready = Scene("ready", Kind.READY, ("r",), "go", ("win",), "41")
        win = Scene("win", Kind.VICTORY, ("w",), "next", ("shop",))
        shop = Scene("shop", Kind.SHOP, ("s",), following=("entry",))
        entry = Scene("entry", Kind.RETURN, ("e",), "prepare", ("ready",), "41")
        for time, scene in [(0, ready), (2, win)]:
            observation = Observation(scene, (10, 20))
            run.observe(observation, time)
            self.assertEqual(run.observe(observation, time + 1).action, "click")
        observation = Observation(shop, shop_matches=matches("zero", "done"))
        run.observe(observation, 4)
        self.assertEqual(run.observe(observation, 5).action, "wait")
        self.assertEqual(run.observe(observation, 6).point, (10, 20))
        run.observe(Observation(entry, (10, 20)), 7)
        self.assertEqual(run.observe(Observation(entry, (10, 20)), 8).action, "done")


class ScrollableArtifactTests(unittest.TestCase):
    def test_visible_sixth_slot_then_scan_to_bottom(self):
        import cv2
        import numpy as np
        from pathlib import Path
        from muvluv_assistant.vision import Vision

        fixture = Path(__file__).parent / "fixtures/shop-artifact-scroll.png"
        frame = cv2.imdecode(np.frombuffer(fixture.read_bytes(), np.uint8), 1)
        vision = Vision.load(Path("muvluv_assistant/assets/defaults/maze/manifest.toml"))
        page = next(page for page in vision.shop_profile.pages if page.name == "artifact_energy")
        sweep = ShopSweep(ShopProfile((page,), "ore_zero", "shop_done"))
        matches = {"artifact_on": (1, 1), "energy_on": (1, 1), "ore_zero": None, "shop_done": (1100, 650)}
        vision._scrollable_artifact(frame, cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), matches)
        self.assertEqual(sweep.observe(matches, 0).kind, "wait")
        action = sweep.observe(matches, 1)
        self.assertEqual(action.kind, "buy")
        self.assertAlmostEqual(action.point[0], 1116.5, delta=2)
        self.assertAlmostEqual(action.point[1], 483.5, delta=2)
        matches.pop("artifact_visible_purchase")
        self.assertEqual(sweep.observe(matches, 2).kind, "wait")
        self.assertEqual(sweep.observe(matches, 3).kind, "scroll-down")
        self.assertEqual(sweep.observe(matches, 3.5).kind, "wait")
        matches["artifact_scroll_thumb"] = (223., 603.)
        self.assertEqual(sweep.observe(matches, 4).kind, "wait")
        self.assertEqual(sweep.observe(matches, 5).kind, "wait")
        self.assertEqual(sweep.observe(matches, 6).kind, "stop")
