"""Prefer an available REST card in the currently selectable route column."""

from pathlib import Path

import cv2
import numpy as np


class RestRoute:
    def __init__(self):
        folder = Path(__file__).with_name("assets") / "routes"
        self.templates = {
            name: cv2.imdecode(np.frombuffer((folder / f"{name}.png").read_bytes(), np.uint8), 0)
            for name in ("rest", "column", "selected")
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
        scores = cv2.matchTemplate(gray[80:570, left:right], self.templates["rest"], cv2.TM_CCOEFF_NORMED)
        while True:
            _, score, _, (x, y) = cv2.minMaxLoc(scores)
            if score < 0.9:
                return None
            scores[max(0, y-15):y+16, max(0, x-30):x+31] = -1
            x, y = x + left, y + 80
            # Available cards have a bright cyan vertical border.
            border = frame[y+20:y+125, max(0,x-8):x+2].astype(np.int16)
            blue, green, red = border[:, :, 0], border[:, :, 1], border[:, :, 2]
            if np.mean((blue > 170) & (green > 90) & (blue - red > 80)) < 0.25:
                continue
            badge = cv2.matchTemplate(
                gray[y+25:y+110, x+25:x+190], self.templates["selected"], cv2.TM_CCOEFF_NORMED,
            )
            if badge.max() >= 0.88:
                return None
            return x + 100.0, y + 75.0
