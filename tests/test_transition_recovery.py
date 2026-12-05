"""Regressions for skipped observations at automation transitions."""

import unittest

from muvluv_assistant.maze import Kind, MazeRun, Observation, Scene
from muvluv_assistant.progress import ProgressRun, ProgressScreen
from muvluv_assistant.training import TrainingRun, TrainingScreen
from muvluv_assistant.shop import ShopPage, ShopProfile, ShopSweep, Slot, Tab


class TransitionRecoveryTests(unittest.TestCase):
    def test_progress_skips_prepare_after_victory_and_counts_next_win_once(self):
        run = ProgressRun(0)
        for t, name in enumerate(("prepare", "victory", "battle", "victory")):
            run.observe(ProgressScreen(name, (100, 100)), t * 5 + 1)
            action = run.observe(ProgressScreen(name, (101, 100)), t * 5 + 2)
            self.assertEqual(action[0], "click")
        self.assertEqual(run.victories, 2)
        run.observe(ProgressScreen("victory", (102, 100)), 19)
        self.assertEqual(run.victories, 2)

    def test_training_accepts_battle_after_skipped_prepare(self):
        run = TrainingRun(("all",), 0)
        run.phase = "next-stage"
        run.victories = 1
        battle = TrainingScreen("battle", (100, 100))
        run.observe(battle, 1)
        self.assertEqual(run.observe(battle, 2).detail, "skip battle")
        victory = TrainingScreen("victory", (110, 110))
        run.observe(victory, 3)
        self.assertIn("victory", run.observe(victory, 4).detail)
        self.assertEqual(run.victories, 2)

    def test_training_defeat_can_skip_home_observation(self):
        run = TrainingRun(("smart",), 0)
        run.phase = "defeat-home"
        run.pending_result = "defeat"
        quest = TrainingScreen("quest", (100, 100))
        run.observe(quest, 1)
        self.assertEqual(run.observe(quest, 2).detail, "open Battle Simulate")
        self.assertEqual(run.pending_result, "defeat")

    def test_maze_recovers_only_along_configured_encounter_paths(self):
        route = Scene("route", Kind.STEP, (), "confirm", ("battle",))
        battle = Scene("battle", Kind.STEP, (), "skip", ("win",))
        win = Scene("win", Kind.STEP, (), "next", ("route",))
        entry = Scene("entry", Kind.ENTRY, (), "enter", ("route",))
        run = MazeRun(2, scenes=(route, battle, win, entry))
        run.phase = Kind.STEP
        obs = Observation(route, (100, 100))
        run.observe(obs, 1)
        self.assertEqual(run.observe(obs, 2).action, "click")
        victory = Observation(win, (110, 110))
        run.observe(victory, 3)
        self.assertEqual(run.observe(victory, 4).detail, "win")
        self.assertEqual(run.completed, 0)
        # Returning to an entry page cannot be inferred across encounter edges.
        unexpected = Observation(entry, (120, 120))
        run.observe(unexpected, 5)
        self.assertEqual(run.observe(unexpected, 6).action, "stop")

    def test_shop_tab_becoming_locked_while_waiting_advances_without_purchase(self):
        disk = ShopPage("disk", (Tab("on", "off", "locked"),), (Slot(("buy",), ("grey",)),))
        unit = ShopPage("unit", (Tab("unit_on", "unit_off"),), (Slot(("buy",), ("grey",)),))
        run = ShopSweep(ShopProfile((disk, unit), "zero", "done"))
        matches = dict.fromkeys(("on", "off", "locked", "buy", "grey", "unit_on", "unit_off", "zero", "done"))
        matches.update(off=(100, 100), unit_off=(200, 100))
        run.observe(matches, 1)
        self.assertEqual(run.observe(matches, 2).kind, "tab")
        matches.update(off=None, locked=(100, 100))
        for t in (3, 4, 5):
            action = run.observe(matches, t)
        self.assertEqual((action.kind, action.name), ("tab", "open unit"))
