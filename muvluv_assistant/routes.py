"""Rank available cards within the currently selectable maze route column."""

from pathlib import Path

import cv2
import numpy as np


ROUTE_TYPES = ("event", "rest", "battle", "risky")
DEFAULT_ROUTE_PRIORITY = ("rest", "event", "battle", "risky")


class RestRoute:
    def __init__(self, priorities=("rest",)):
        self.set_priorities(priorities)
        folder = Path(__file__).with_name("assets") / "routes"
        self.templates = {
            name: cv2.imdecode(np.frombuffer((folder / f"{name}.png").read_bytes(), np.uint8), 0)
            for name in (*ROUTE_TYPES, "column", "selected")
        }

    def choose(self, frame: np.ndarray) -> tuple[float, float] | None:
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        template = self.templates["column"]
        _, score, _, (cx, _) = cv2.minMaxLoc(
            cv2.matchTemplate(gray[50:100, :900], template, cv2.TM_CCOEFF_NORMED)
        )
        if score < 0.88:
            return None
        center = cx + template.shape[1] / 2
        # REST labels on the future or previously visited columns are excluded.
        left, right = max(0, round(center - 120)), min(900, round(center + 110))
        for kind in self.priorities:
            point, selected = self._candidate(frame, gray, left, right, kind)
            if selected:
                return None
            if point:
                return point
        return None

    def set_priorities(self, priorities):
        values = tuple(priorities)
        if not values or len(set(values)) != len(values) or any(v not in ROUTE_TYPES for v in values):
            raise ValueError("route priority requires unique event, rest, battle or risky types")
        self.priorities = values

    def _candidate(self, frame, gray, left, right, kind):
        scores = cv2.matchTemplate(gray[80:570, left:right], self.templates[kind], cv2.TM_CCOEFF_NORMED)
        risky_positions = None
        if kind == "battle":
            risky_scores = cv2.matchTemplate(gray[80:570, left:right], self.templates["risky"], cv2.TM_CCOEFF_NORMED)
            risky_positions = np.where(risky_scores >= .9)
        while True:
            _, score, _, (x, y) = cv2.minMaxLoc(scores)
            if score < 0.9:
                return None, False
            scores[max(0, y-15):y+16, max(0, x-30):x+31] = -1
            if risky_positions is not None:
                ry, rx = risky_positions
                if np.any((np.abs(ry-y) <= 3) & (rx <= x) & (x < rx+self.templates["risky"].shape[1])):
                    continue
            x, y = x + left, y + 80
            # Labels must start at the left edge. This also prevents matching
            # BATTLE inside RISKY_BATTLE and excludes future grey cards.
            border = frame[y+20:y+125, max(0,x-8):x+2].astype(np.int16)
            blue, green, red = border[:, :, 0], border[:, :, 1], border[:, :, 2]
            if np.mean((blue > 170) & (green > 90) & (blue - red > 80)) < 0.25:
                continue
            badge = cv2.matchTemplate(
                gray[y+25:y+110, x+25:x+190], self.templates["selected"], cv2.TM_CCOEFF_NORMED,
            )
            if badge.max() >= 0.88:
                return None, True
            return (x + 100.0, y + 75.0), False
