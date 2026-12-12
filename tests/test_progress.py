import unittest
from pathlib import Path

import cv2
import numpy as np

from muvluv_assistant.progress import DEFAULT_PROGRESS_TEMPLATES, ProgressRun, ProgressScreen, ProgressVision


class ProgressTests(unittest.TestCase):
    def test_victory_after_unconfirmed_battle_advances_and_counts_once(self):
        run = ProgressRun(0)
        self.assertEqual(self.stable(run, "prepare", 1)[0], "click")
        run.observe(ProgressScreen("battle", None), 4)
        run.observe(ProgressScreen("unknown"), 5)
        self.assertEqual(self.stable(run, "victory", 8), ("click", "victory"))
        self.assertEqual(run.victories, 1)
        self.assertEqual(run.observe(ProgressScreen("victory", (1150, 670)), 12), ("click", "retry victory"))
        self.assertEqual(run.observe(ProgressScreen("victory", (1150, 670)), 12.5), ("wait", ""))
        self.assertEqual(run.victories, 1)
        self.assertEqual(self.stable(run, "quest", 16), ("click", "quest"))

    def test_main_7_18_button_recognized_without_matching_adjacent_background(self):
        path = Path(__file__).parent / "fixtures/progress/quest-7-18.png"
        patch = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        frame[630:715, 980:1270] = patch
        screen = ProgressVision(DEFAULT_PROGRESS_TEMPLATES).observe(frame)
        self.assertEqual(screen.name, "quest")
        self.assertTrue(1047 < screen.point[0] < 1250)
        self.assertTrue(645 < screen.point[1] < 695)
        run = ProgressRun(0)
        run.observe(screen, 0)
        self.assertEqual(run.observe(screen, .5), ("click", "quest"))

    def test_next_quest_after_victory_accepts_real_1_10_button(self):
        path = Path(__file__).parent / "fixtures/progress/quest-1-10.png"
        patch = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        frame[630:715, 980:1270] = patch
        screen = ProgressVision(DEFAULT_PROGRESS_TEMPLATES).observe(frame)
        self.assertEqual(screen.name, "quest")
        run = ProgressRun(0)
        self.stable(run, "quest", 1)
        self.stable(run, "prepare", 4)
        self.stable(run, "battle", 7)
        self.stable(run, "victory", 10)
        self.assertEqual(run.victories, 1)
        run.observe(ProgressScreen("unknown"), 12)
        self.assertEqual(run.observe(screen, 13)[0], "wait")
        self.assertEqual(run.observe(screen, 13.5), ("click", "quest"))
        self.assertEqual(run.phase, "quest")

    def stable(self, run, name, now, point=(1150, 670)):
        screen = ProgressScreen(name, point)
        run.observe(screen, now)
        return run.observe(screen, now + .5)

    def test_two_battles_count_once_then_stop_before_story(self):
        run = ProgressRun(0)
        for number in range(2):
            base = number * 20
            for offset, name in enumerate(("quest", "prepare", "battle", "victory")):
                self.assertEqual(self.stable(run, name, base + offset * 3)[0], "click")
                self.assertEqual(run.observe(ProgressScreen(name, (1150, 670)), base + offset * 3 + 1)[0], "wait")
        self.assertEqual(run.victories, 2)
        self.assertEqual(self.stable(run, "story", 50, None), ("done", "story"))
        self.assertEqual(self.stable(run, "quest", 52), ("done", "story"))

    def test_battle_without_available_skip_can_finish(self):
        run = ProgressRun(0)
        self.stable(run, "prepare", 1)
        self.assertEqual(self.stable(run, "battle", 4, None)[0], "wait")
        self.assertEqual(self.stable(run, "victory", 8)[0], "click")
        self.assertEqual(run.victories, 1)

    def test_defeat_and_final_end_stop_without_click(self):
        for name in ("defeat", "complete"):
            run = ProgressRun(0)
            self.assertEqual(self.stable(run, name, 2), ("done", name))

    def test_unrecognized_or_unconfirmed_action_times_out(self):
        run = ProgressRun(0)
        self.stable(run, "quest", 1)
        self.assertEqual(self.stable(run, "quest", 2)[0], "wait")
        self.assertEqual(self.stable(run, "unknown", 62, None)[0], "stop")

    def test_skip_retries_are_bounded_and_do_not_extend_deadline(self):
        run = ProgressRun(0)
        self.stable(run, "prepare", 1)
        self.assertEqual(self.stable(run, "battle", 4)[0], "click")
        deadline = run.deadline
        for now in (8, 12):
            self.assertEqual(run.observe(ProgressScreen("battle", (1150, 670)), now)[0], "click")
        self.assertEqual(self.stable(run, "battle", 16)[0], "wait")
        self.assertEqual(run.deadline, deadline)

    def test_level_up_notice_preserves_battle_result_and_has_bounded_retries(self):
        run = ProgressRun(0)
        self.stable(run, "battle", 1)
        deadline = run.deadline
        self.assertEqual(self.stable(run, "notice", 4)[0], "click")
        self.assertEqual(run.observe(ProgressScreen("notice", (1150, 670)), 8)[0], "click")
        self.assertEqual(run.observe(ProgressScreen("notice", (1150, 670)), 12)[0], "click")
        self.assertEqual(run.observe(ProgressScreen("notice", (1150, 670)), 16)[0], "wait")
        self.assertEqual(run.deadline, deadline)
        self.assertEqual(run.phase, "battle")
        self.assertEqual(self.stable(run, "victory", 20), ("click", "victory"))
        self.assertEqual(run.victories, 1)

    def test_resume_at_result_with_notice_continues_to_quest(self):
        run = ProgressRun(0)
        self.assertEqual(self.stable(run, "notice", 1)[0], "click")
        self.assertEqual(self.stable(run, "victory", 4), ("click", "victory"))
        self.assertEqual(self.stable(run, "quest", 7), ("click", "quest"))

    def test_missed_quest_and_prepare_clicks_retry_without_extending_timeout(self):
        for name in ("quest", "prepare"):
            with self.subTest(screen=name):
                run = ProgressRun(0)
                self.assertEqual(self.stable(run, name, 1), ("click", name))
                deadline = run.deadline
                screen = ProgressScreen(name, (1150, 670))
                self.assertEqual(run.observe(screen, 3)[0], "wait")
                for now in (5, 9):
                    self.assertEqual(run.observe(screen, now), ("click", f"retry {name}"))
                self.assertEqual(run.observe(screen, 13)[0], "wait")
                self.assertEqual(run.deadline, deadline)
                self.assertEqual(run.observe(screen, deadline)[0], "stop")

    def test_missed_entry_click_recovers_then_stops_retrying_old_screen(self):
        run = ProgressRun(0)
        self.stable(run, "quest", 1)
        self.assertEqual(run.observe(ProgressScreen("quest", (1150, 670)), 5)[0], "click")
        self.assertEqual(self.stable(run, "prepare", 6), ("click", "prepare"))
        # A stale entry frame cannot trigger another quest click after advancing.
        self.assertEqual(self.stable(run, "quest", 10)[0], "wait")
        self.assertEqual(self.stable(run, "battle", 12), ("click", "battle"))


    def test_support_precedes_launch_and_resets_on_the_next_quest(self):
        run = ProgressRun(0)
        for base in (0, 30):
            self.assertEqual(self.stable(run, "quest", base + 1), ("click", "quest"))
            self.assertEqual(self.stable(run, "support_open", base + 4), ("click", "support_open"))
            self.assertEqual(self.stable(run, "prepare", base + 5), ("wait", ""))
            self.assertEqual(self.stable(run, "support_choose", base + 6), ("click", "support_choose"))
            self.assertEqual(self.stable(run, "prepare", base + 7), ("wait", ""))
            self.assertEqual(self.stable(run, "support_confirm", base + 8), ("click", "support_confirm"))
            self.assertEqual(self.stable(run, "support_open", base + 9), ("wait", ""))
            self.assertEqual(self.stable(run, "prepare", base + 10), ("click", "prepare"))
            self.assertEqual(self.stable(run, "battle", base + 13), ("click", "battle"))
            self.assertEqual(self.stable(run, "victory", base + 16), ("click", "victory"))
        self.assertEqual(run.victories, 2)

    def test_opened_support_can_be_confirmed_without_observing_card_click(self):
        run = ProgressRun(0)
        self.assertEqual(self.stable(run, "support_open", 1), ("click", "support_open"))
        self.assertEqual(self.stable(run, "support_wait", 4, None), ("wait", ""))
        self.assertEqual(self.stable(run, "support_confirm", 40), ("click", "support_confirm"))
        self.assertEqual(self.stable(run, "prepare", 43), ("click", "prepare"))

    def test_no_candidate_or_unowned_formation_does_not_confirm_or_launch(self):
        run = ProgressRun(0)
        self.assertEqual(self.stable(run, "support_confirm", 1), ("wait", ""))
        self.assertEqual(self.stable(run, "support_open", 3), ("click", "support_open"))
        self.assertEqual(self.stable(run, "support_wait", 5, None), ("wait", ""))
        self.assertEqual(self.stable(run, "support_wait", 7, None), ("wait", ""))
        self.assertEqual(self.stable(run, "prepare", 9), ("wait", ""))
        self.assertEqual(run.observe(ProgressScreen("support_wait"), run.deadline)[0], "stop")

    def test_support_assets_gate_prepare_and_first_card_only(self):
        vision = ProgressVision(DEFAULT_PROGRESS_TEMPLATES)
        frame = np.zeros((720, 1280, 3), dtype=np.uint8)

        def paste(name, x, y, target=frame):
            patch = vision.templates[name].image
            h, w = patch.shape
            target[y:y+h, x:x+w] = cv2.cvtColor(patch, cv2.COLOR_GRAY2BGR)

        paste("prepare", 110, 20)
        paste("launch", 1130, 660)
        self.assertEqual(vision.observe(frame).name, "prepare")
        paste("assist_available", 502, 488)
        self.assertEqual(vision.observe(frame), ProgressScreen("support_open", (567, 498.5)))

        formation = np.zeros_like(frame)
        paste("assist_formation", 109, 22, formation)
        paste("assist_decide", 1132, 666, formation)
        self.assertEqual(vision.observe(formation).name, "unknown")  # still loading the team
        paste("assist_team", 37, 344, formation)
        self.assertEqual(vision.observe(formation).name, "support_confirm")
        paste("assist_empty", 474, 487, formation)
        paste("assist_first", 790, 219, formation)  # later card must not stand in for the first
        self.assertEqual(vision.observe(formation), ProgressScreen("support_wait"))
        paste("assist_first", 690, 219, formation)
        self.assertEqual(vision.observe(formation), ProgressScreen("support_choose", (712, 242)))
