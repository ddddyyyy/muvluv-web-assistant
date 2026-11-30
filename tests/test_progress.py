import unittest
from pathlib import Path

import cv2
import numpy as np

from muvluv_assistant.progress import DEFAULT_PROGRESS_TEMPLATES, ProgressRun, ProgressScreen, ProgressVision


class ProgressTests(unittest.TestCase):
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
        self.assertEqual(self.stable(run, "quest", 5)[0], "wait")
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
