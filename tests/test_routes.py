from pathlib import Path
import unittest

import cv2
import numpy as np

from muvluv_assistant.routes import RestRoute


class RestRouteTests(unittest.TestCase):
    def frame(self, name):
        path = Path(__file__).parent / "fixtures/routes" / f"{name}.png"
        crop = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), 1)
        image = np.zeros((720, 1280, 3), np.uint8)
        image[50:570, :900] = crop
        return image

    def test_single_selected_risky_is_not_a_normal_battle_or_future_rest(self):
        frame = self.frame("risky-only-selected")
        self.assertIsNone(RestRoute(("event", "rest", "battle", "risky")).choose(frame))
        self.assertIsNone(RestRoute(("battle", "risky", "event", "rest")).choose(frame))

    def test_available_rest_is_selected_then_left_for_confirmation(self):
        route = RestRoute()
        frame = self.frame("rest-available")
        self.assertEqual(route.choose(frame), (459, 322))
        badge = frame[152:176, 415:512].copy()
        frame[313:337, 415:512] = badge
        self.assertIsNone(route.choose(frame))

    def test_order_distinguishes_normal_and_risky_battles(self):
        frame = self.frame("rest-available")
        self.assertEqual(RestRoute(("battle", "rest", "risky", "event")).choose(frame), (459, 483))
        self.assertIsNone(RestRoute(("risky", "battle", "rest", "event")).choose(frame))
        with self.assertRaises(ValueError):
            RestRoute(("battle", "battle"))

    def test_event_priority_and_selected_card_confirmation(self):
        frame = self.frame("rest-future")
        # A real EVENT label from the adjacent selectable card.
        self.assertEqual(RestRoute(("event", "battle", "risky", "rest")).choose(frame), (450, 322))
        self.assertIsNone(RestRoute(("risky", "event", "battle", "rest")).choose(frame))

    def test_future_rest_does_not_override_default_route(self):
        self.assertIsNone(RestRoute().choose(self.frame("rest-future")))
