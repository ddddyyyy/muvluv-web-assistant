import unittest
from itertools import count
from types import SimpleNamespace
from unittest.mock import Mock, patch

from muvluv_assistant.__main__ import parse_args
from muvluv_assistant.training import TRAINING_TYPES, TrainingRun, TrainingScreen


class TrainingRunTest(unittest.TestCase):
    def test_layout_change_before_dispatch_resamples_instead_of_losing_action(self):
        from muvluv_assistant.__main__ import run_training
        from muvluv_assistant.browser import CanvasLayoutChanged, CanvasUnavailable
        browser = Mock()
        browser.capture.return_value = SimpleNamespace(image=None)
        browser.click.side_effect = [CanvasLayoutChanged("moved before dispatch"), CanvasUnavailable("end probe")]
        vision = Mock()
        vision.observe.return_value = TrainingScreen("menu", cards={"smart": ((40, 40), False)})
        with patch("muvluv_assistant.__main__.sleep"), patch("muvluv_assistant.__main__.monotonic", side_effect=count()):
            self.assertEqual(run_training(browser, vision, ("smart",), None), 1)
        self.assertEqual(browser.click.call_count, 2)
        self.assertGreaterEqual(browser.capture.call_count, 6)

    def test_missed_navigation_and_sortie_retry_with_fixed_deadline(self):
        run = TrainingRun(("smart",), 0)
        menu = TrainingScreen("menu", cards={"smart": ((40, 40), False)})
        run.observe(menu, 1)
        self.assertEqual(run.observe(menu, 2).detail, "open training")
        deadline = run.deadline
        self.assertIsNone(run.observe(menu, 3))
        self.assertIn("retry", run.observe(menu, 5).detail)
        self.assertIn("retry", run.observe(menu, 8).detail)
        self.assertIsNone(run.observe(menu, 11))
        self.assertEqual(run.deadline, deadline)
        prepare = TrainingScreen("prepare", button=(90, 90))
        run.phase = "prepare"
        run.observe(prepare, 12)
        self.assertEqual(run.observe(prepare, 13).detail, "start battle")
        deadline = run.deadline
        self.assertIsNone(run.observe(prepare, 14))
        self.assertIn("retry", run.observe(prepare, 16).detail)
        self.assertIn("retry", run.observe(prepare, 19).detail)
        self.assertIsNone(run.observe(prepare, 22))
        self.assertEqual(run.deadline, deadline)

    def test_notice_cannot_extend_training_forever(self):
        run = TrainingRun(("smart",), 0)
        notice = TrainingScreen("notice", button=(90, 90))
        run.observe(notice, 1)
        deadline = run.deadline
        for now in (2, 5, 8):
            self.assertEqual(run.observe(notice, now).detail, "close notice")
        self.assertIsNone(run.observe(notice, 11))
        self.assertEqual(run.deadline, deadline)
        with self.assertRaises(TimeoutError):
            run.observe(notice, deadline)

    def test_cli_default_and_selected_order(self):
        self.assertEqual(parse_args(["training"]).types, TRAINING_TYPES)
        self.assertEqual(parse_args(["training", "--types", "cute", "smart"]).types, ["cute", "smart"])

    def test_start_on_simulation_prepare_returns_to_list_before_selecting(self):
        run = TrainingRun(("smart",), 0)
        prepare = TrainingScreen("prepare", button=(90, 90), back=(10, 10))
        stage = TrainingScreen("stage", button=(90, 90), back=(10, 10))
        menu = TrainingScreen("menu", cards={"smart": ((20, 20), False)})

        self.assertIsNone(run.observe(prepare, 1))
        self.assertEqual(run.observe(prepare, 2).point, prepare.back)
        self.assertIsNone(run.observe(stage, 3))
        self.assertEqual(run.observe(stage, 4).point, stage.back)
        self.assertIsNone(run.observe(menu, 5))
        self.assertEqual(run.observe(menu, 6).point, (20, 20))

    def test_preparation_click_retries_only_while_still_on_stage(self):
        run = TrainingRun(("all",), 0)
        run.phase = "stage"
        stage = TrainingScreen("stage", button=(90, 90))
        prepare = TrainingScreen("prepare", button=(100, 100))

        self.assertIsNone(run.observe(stage, 1))
        first = run.observe(stage, 2)
        self.assertEqual(first.detail, "open sortie preparation")
        self.assertEqual(first.hold_ms, 100)
        self.assertIsNone(run.observe(stage, 4))
        self.assertEqual(run.observe(stage, 5).detail, "retry sortie preparation")
        self.assertEqual(run.observe(stage, 8).point, stage.button)
        self.assertIsNone(run.observe(stage, 11))

        self.assertIsNone(run.observe(prepare, 12))
        self.assertEqual(run.observe(prepare, 13).detail, "start battle")
        self.assertIsNone(run.observe(prepare, 14))
        self.assertIsNone(run.observe(prepare, 15))

    def test_result_continues_with_bounded_retries_until_quota_is_exhausted(self):
        run = TrainingRun(("all", "smart"), 0)
        run.phase = "battle"
        popup = TrainingScreen("level-up", button=(90, 90))
        victory = TrainingScreen("victory", button=(80, 80))

        self.assertIsNone(run.observe(popup, 1))
        self.assertEqual(run.observe(popup, 2).point, popup.button)
        self.assertIsNone(run.observe(popup, 3))
        self.assertEqual(run.observe(popup, 4).point, popup.button)
        self.assertEqual(run.observe(popup, 6).point, popup.button)
        self.assertIsNone(run.observe(popup, 8))
        self.assertIsNone(run.observe(victory, 9))
        self.assertEqual(run.observe(victory, 10).point, victory.button)
        self.assertEqual(run.victories, 1)
        self.assertIsNone(run.observe(victory, 11))
        self.assertEqual(run.observe(victory, 12).point, victory.button)
        stage = TrainingScreen("stage", button=(20, 20), back=(10, 10))
        self.assertIsNone(run.observe(stage, 13))
        self.assertEqual(run.observe(stage, 14).point, stage.button)
        self.assertEqual(run.current, "all")
        self.assertEqual(run.victories, 1)

        prepare = TrainingScreen("prepare", button=(21, 21))
        self.assertIsNone(run.observe(prepare, 15))
        self.assertEqual(run.observe(prepare, 16).detail, "start battle")
        self.assertIsNone(run.observe(victory, 17))
        self.assertEqual(run.observe(victory, 18).point, victory.button)
        self.assertEqual(run.victories, 2)

        exhausted_stage = TrainingScreen("stage", back=(10, 10), exhausted=True)
        self.assertIsNone(run.observe(exhausted_stage, 19))
        leave = run.observe(exhausted_stage, 20)
        self.assertEqual(leave.point, exhausted_stage.back)
        self.assertEqual(leave.detail, "daily attempts exhausted")
        menu = TrainingScreen("menu", cards={"smart": ((30, 30), False)})
        self.assertIsNone(run.observe(menu, 21))
        self.assertIsNone(run.observe(menu, 22))
        self.assertEqual(run.results, {"all": "exhausted"})
        self.assertEqual(run.victories, 2)
        self.assertIsNone(run.observe(menu, 23))
        self.assertEqual(run.observe(menu, 24).point, (30, 30))

    def test_lock_then_defeat_returns_to_list_and_continues(self):
        run = TrainingRun(("cute", "smart", "shy"), 0)
        now = 0
        point = (10, 10)
        menu = TrainingScreen("menu", cards={
            "cute": (point, True), "smart": (point, False), "shy": ((20, 20), False),
        })

        def stable(screen):
            nonlocal now
            now += 1
            self.assertIsNone(run.observe(screen, now))
            now += 1
            return run.observe(screen, now)

        self.assertIsNone(stable(menu))
        self.assertEqual(run.results, {"cute": "locked"})
        self.assertEqual(stable(menu).detail, "open training")
        self.assertEqual(stable(TrainingScreen("stage", point)).detail, "open sortie preparation")
        self.assertEqual(stable(TrainingScreen("prepare", point)).detail, "start battle")
        self.assertEqual(stable(TrainingScreen("battle", point)).detail, "skip battle")
        self.assertIsNone(run.observe(TrainingScreen("battle", point), now + 1))
        self.assertEqual(stable(TrainingScreen("defeat", point)).detail, "defeat")
        self.assertEqual(stable(TrainingScreen("home", point)).detail, "open quests")
        self.assertEqual(stable(TrainingScreen("quest", point)).detail, "open Battle Simulate")
        self.assertIsNone(stable(menu))
        self.assertEqual(run.results, {"cute": "locked", "smart": "defeat"})
        self.assertEqual(stable(menu).point, (20, 20))

class WideVictoryTests(unittest.TestCase):
    def test_notification_then_wide_victory_continues_once(self):
        from pathlib import Path
        import cv2
        import numpy as np
        from muvluv_assistant.training import TrainingVision
        vision=TrainingVision.load(Path('muvluv_assistant/assets/defaults/training/manifest.toml'))
        image=cv2.imdecode(np.frombuffer((Path(__file__).parent/'fixtures/training-wide-victory.png').read_bytes(),np.uint8),1)
        screen=vision.observe(image)
        self.assertEqual(screen.name,'victory')
        run=TrainingRun(('cute',),0)
        run.phase='battle'
        run.deadline=240
        notice=TrainingScreen('notice',(950,60))
        run.observe(notice,1)
        run.observe(notice,2)
        run.observe(screen,3)
        click=run.observe(screen,4)
        self.assertEqual(click.detail,'victory, continue to next stage')
        self.assertEqual(run.victories,1)
        run.observe(screen,5)
        self.assertEqual(run.victories,1)
        image[330:359,443:601]=0
        self.assertEqual(vision.observe(image).name,'unknown')
