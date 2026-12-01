from dataclasses import replace
import unittest

from muvluv_assistant.maze import Kind, MazeRun, Observation, Scene


READY = Scene("ready", Kind.READY, ("floor",), "start", ("route",), floor="A")
ROUTE = Scene("route", Kind.STEP, ("route",), "confirm", ("result",), timeout=3, retry=True)
WIN = Scene("result", Kind.VICTORY, ("result",), "leave", ("list",))
LIST = Scene("list", Kind.RETURN, ("list",), "original", ("ready",), floor="A")
LOSS = Scene("battle failed", Kind.STOP, ("defeat",))
DEFEAT = Scene("defeat", Kind.DEFEAT, ("defeat",), "next", ("defeat-summary",))
DEFEAT_SUMMARY = Scene("defeat-summary", Kind.RETURN, ("summary",), "next", ("list",))
LOAD = Scene("loading", Kind.WAIT, ("loading",))


class MazeTests(unittest.TestCase):
    def test_stuck_popup_has_bounded_clicks_and_own_deadline(self):
        run = MazeRun(1)
        popup = Scene("notice", Kind.POPUP, ("popup",), "close", timeout=12)
        observation = Observation(popup, (25, 40))
        run.observe(observation, 0)
        clicks = 0
        for now in range(1, 13):
            clicks += run.observe(observation, now).action == "click"
        self.assertEqual(clicks, 3)
        self.assertEqual(run.observe(observation, 13).action, "stop")

    def setUp(self):
        self.run = MazeRun(2)
        self.now = 100.0

    def observe(self, scene, point=(25, 40)):
        self.now += 0.4
        return self.run.observe(Observation(scene, point), self.now)

    def stable(self, scene, point=(25, 40)):
        self.observe(scene, point)
        return self.observe(scene, point)

    def finish_round(self):
        self.assertEqual(self.stable(READY).action, "click")
        self.assertEqual(self.observe(LOAD).action, "wait")
        self.assertEqual(self.stable(ROUTE).action, "click")
        return self.stable(WIN)

    def test_two_rounds_count_one_victory_each_and_stop_before_reopen(self):
        self.assertEqual(self.finish_round().action, "click")
        self.assertEqual(self.stable(WIN).action, "wait")
        self.assertEqual(self.run.completed, 1)
        self.assertEqual(self.stable(LIST).action, "click")
        self.assertEqual(self.finish_round().action, "done")
        self.assertEqual(self.run.completed, 2)
        self.assertEqual(self.stable(READY).action, "done")

    def test_ready_floor_change_stops_before_start(self):
        self.assertEqual(self.finish_round().action, "click")
        self.assertEqual(self.stable(LIST).action, "click")
        changed = replace(READY, floor="B")
        result = self.stable(changed)
        self.assertEqual(result.action, "stop")
        self.assertIn("floor changed", result.detail)

    def test_battle_failure_preempts_expected_transition(self):
        self.assertEqual(self.stable(READY).action, "click")
        result = self.observe(LOSS)
        self.assertEqual(result.detail, "battle failed")
        self.assertEqual(self.run.completed, 0)

    def test_defeat_settles_once_and_the_final_attempt_returns_without_reopening(self):
        for attempt in (1, 2):
            self.assertEqual(self.stable(READY).action, "click")
            self.assertEqual(self.stable(ROUTE).action, "click")
            self.assertEqual(self.stable(DEFEAT).detail, "defeat")
            self.assertEqual(self.stable(DEFEAT).action, "wait")
            self.assertEqual((self.run.completed, self.run.defeats), (attempt, attempt))
            self.assertEqual(self.stable(DEFEAT_SUMMARY).detail, "defeat-summary")
            expected = "click" if attempt == 1 else "done"
            self.assertEqual(self.stable(LIST).action, expected)
        self.assertEqual(self.stable(READY).action, "done")

    def test_floorless_results_do_not_count_a_defeat_twice(self):
        self.run = MazeRun(2, finish_shop=True)
        ready = replace(READY, floor=None)
        entry = replace(LIST, kind=Kind.ENTRY, floor=None)
        results = replace(WIN, kind=Kind.RESULTS)
        defeat = replace(DEFEAT, following=(results.name,))
        for outcome in (defeat, results):
            self.assertEqual(self.stable(ready).action, "click")
            self.assertEqual(self.stable(ROUTE).action, "click")
            if outcome is defeat:
                self.assertEqual(self.stable(defeat).action, "click")
            self.assertEqual(self.stable(results).action, "click")
            self.assertEqual(self.run.defeats, 1)
            self.assertIsNone(self.run.floor)
            self.assertEqual(self.stable(entry).action, "click" if outcome is defeat else "done")
        self.assertEqual(self.run.completed, 2)

    def test_start_confirmation_timeout_never_clicks_again(self):
        self.assertEqual(self.stable(READY).action, "click")
        self.now += 31
        self.assertEqual(self.stable(READY).action, "stop")

    def test_safe_action_retries_once(self):
        self.assertEqual(self.stable(READY).action, "click")
        self.assertEqual(self.stable(ROUTE).action, "click")
        self.observe(ROUTE)
        self.now += 4
        self.assertEqual(self.observe(ROUTE).action, "click")
        self.observe(ROUTE)
        self.now += 4
        self.assertEqual(self.observe(ROUTE).action, "stop")

    def test_single_round_needs_no_settlement_click(self):
        self.run = MazeRun(1)
        self.assertEqual(self.stable(READY).action, "click")
        self.assertEqual(self.stable(ROUTE).action, "click")
        self.assertEqual(self.stable(WIN, None).action, "done")

    def test_final_round_can_finish_shop_without_reopening_floor(self):
        self.run = MazeRun(1, finish_shop=True)
        self.assertEqual(self.finish_round().action, "click")
        self.assertEqual(self.stable(LIST).action, "done")
        self.assertEqual(self.run.completed, 1)

    def test_final_round_still_stops_at_unspent_ore(self):
        self.run = MazeRun(1, finish_shop=True)
        self.assertEqual(self.finish_round().action, "click")
        ore = Scene("unspent ore", Kind.STOP, ("positive balance",))
        self.assertEqual(self.observe(ore).detail, "unspent ore")

    def test_victory_counts_before_delayed_continue_is_visible(self):
        self.assertEqual(self.stable(READY).action, "click")
        self.assertEqual(self.stable(ROUTE).action, "click")
        self.assertEqual(self.stable(WIN, None).action, "wait")
        self.assertEqual(self.run.completed, 1)
        self.assertEqual(self.observe(WIN).action, "click")
        self.assertEqual(self.run.completed, 1)

    def test_cannot_start_from_stale_settlement(self):
        self.assertEqual(self.stable(WIN).action, "stop")
        self.assertEqual(self.run.completed, 0)

    def test_unmatched_scene_expires_without_clicking(self):
        self.assertEqual(self.observe(None).action, "wait")
        self.now += 31
        self.assertEqual(self.observe(None).action, "stop")

    def test_unmatched_scene_expires_during_a_navigation_retry(self):
        route = replace(ROUTE, retry_delay=1, timeout=3)
        self.assertEqual(self.stable(READY).action, "click")
        self.assertEqual(self.stable(route).action, "click")
        self.now += 1
        self.assertEqual(self.observe(None).action, "wait")
        self.now += 2
        self.assertEqual(self.observe(None).detail, "no confirmation after route")

    def test_late_expected_scene_is_confirmed_after_browser_resumes(self):
        self.assertEqual(self.stable(READY).action, "click")
        self.assertEqual(self.stable(ROUTE).action, "click")
        self.now += 10
        self.assertEqual(self.observe(WIN).action, "wait")
        self.assertEqual(self.observe(WIN).action, "click")
        self.assertEqual(self.run.completed, 1)

    def test_retry_delay_and_max_retries(self):
        skip = Scene(
            "battle-skip", Kind.STEP, ("skip",), "skip", ("win",),
            timeout=60, retry=True, retry_delay=2.0, max_retries=2,
        )
        ready = Scene("ready", Kind.READY, ("floor",), "start", ("battle-skip",), floor="A")
        win = Scene("win", Kind.VICTORY, ("done",), "continue", ("list",))
        self.assertEqual(self.stable(ready).action, "click")
        self.assertEqual(self.stable(skip).action, "click")
        self.observe(skip)
        self.now += 2.1
        self.assertEqual(self.observe(skip).action, "click")
        self.observe(skip)
        self.now += 2.1
        self.assertEqual(self.observe(skip).action, "click")
        self.observe(skip)
        self.now += 2.1
        self.assertEqual(self.observe(skip).action, "wait")
        self.assertEqual(self.stable(win, None).action, "wait")
        self.assertEqual(self.run.completed, 1)

    def test_popup_dismisses_and_preserves_pending_transition(self):
        popup = Scene("daily-popup", Kind.POPUP, ("popup",), "close")
        self.assertEqual(self.finish_round().action, "click")
        self.assertEqual(self.stable(LIST).action, "click")
        self.assertEqual(self.stable(popup).action, "click")
        self.assertEqual(self.stable(READY).action, "click")
        self.assertEqual(self.run.completed, 1)

    def test_retry_when_button_obscured_by_animation(self):
        """When the click target is hidden by an animation, _transition should
        reset the retry timer (no click, no retry count consumed) and resume
        clicking once the button reappears."""
        skip = Scene(
            "battle-skip", Kind.STEP, ("skip",), "skip", ("win",),
            timeout=60, retry=True, retry_delay=2.0, max_retries=2,
        )
        ready = Scene("ready", Kind.READY, ("floor",), "start", ("battle-skip",), floor="A")
        win = Scene("win", Kind.VICTORY, ("done",), "continue", ("list",))
        self.assertEqual(self.stable(ready).action, "click")
        self.assertEqual(self.stable(skip).action, "click")

        # First retry window opens. Button is hidden (scene is None).
        self.observe(skip)
        self.now += 2.1
        result = self.observe(None)  # scene is None — button obscured
        self.assertEqual(result.action, "wait")  # waits, does NOT consume a retry
        self.assertEqual(self.run.retries, 0)

        # Still hidden after another delay step — still no retry consumed.
        self.now += 2.1
        result = self.observe(None)
        self.assertEqual(result.action, "wait")
        self.assertEqual(self.run.retries, 0)

        # Button reappears (scene == skip). Now the retry fires.
        self.now += 2.1
        result = self.observe(skip)
        self.assertEqual(result.action, "click")
        self.assertEqual(self.run.retries, 1)

        # Second retry window opens and fires normally.
        self.observe(skip)
        self.now += 2.1
        result = self.observe(skip)
        self.assertEqual(result.action, "click")
        self.assertEqual(self.run.retries, 2)

        # max_retries exhausted; next window just waits.
        self.observe(skip)
        self.now += 2.1
        result = self.observe(skip)
        self.assertEqual(result.action, "wait")

        # Eventually win arrives — round completes.
        self.assertEqual(self.stable(win, None).action, "wait")
        self.assertEqual(self.run.completed, 1)

    def test_retry_obscured_then_success_on_first_visible(self):
        """When the button is obscured right after the first click and then
        becomes visible again, the retry fires exactly once then proceeds."""
        skip = Scene(
            "battle-skip", Kind.STEP, ("skip",), "skip", ("win",),
            timeout=60, retry=True, retry_delay=1.5, max_retries=1,
        )
        ready = Scene("ready", Kind.READY, ("floor",), "start", ("battle-skip",), floor="A")
        win = Scene("win", Kind.VICTORY, ("done",), "continue", ("list",))
        self.assertEqual(self.stable(ready).action, "click")
        self.assertEqual(self.stable(skip).action, "click")

        self.observe(skip)
        self.now += 1.6
        # Button hidden — no retry, counter stays 0.
        self.assertEqual(self.observe(None).action, "wait")
        self.assertEqual(self.run.retries, 0)

        # Button visible again — retry fires (retries becomes 1).
        self.now += 1.6
        self.assertEqual(self.observe(skip).action, "click")
        self.assertEqual(self.run.retries, 1)

        # max_retries=1 reached; win arrives, round completes.
        self.assertEqual(self.stable(win, None).action, "wait")
        self.assertEqual(self.run.completed, 1)


if __name__ == "__main__":
    unittest.main()
