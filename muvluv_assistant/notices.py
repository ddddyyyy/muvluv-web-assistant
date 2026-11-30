"""Recognize dismissible game notices across gameplay screens."""

from pathlib import Path

import cv2
import numpy as np


class NoticeVision:
    def __init__(self, directory: Path = Path(".local/common-popups")):
        self.templates = {}
        for name in ("confirmation", "achievement", "close"):
            path = directory / f"{name}.png"
            if path.is_file():
                image = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_GRAYSCALE)
                if image is None or image.std() < 1:
                    raise ValueError(f"invalid notice template: {path}")
                self.templates[name] = image

    def observe(self, frame: np.ndarray) -> tuple[float, float] | None:
        if "close" not in self.templates:
            return None
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        close = self.templates["close"]
        scores = cv2.matchTemplate(gray[10:260, 912:988], close, cv2.TM_CCOEFF_NORMED)
        _, score, _, (x, y) = cv2.minMaxLoc(scores)
        if score < 0.9:
            return None
        x, y = x + 912, y + 10
        h, w = close.shape
        if gray[y:y+h, x:x+w].mean() < 155:
            return None
        # Confirm a recognized heading at the same height and an opaque body.
        heading = gray[max(0,y-8):y+h+8, 540:740]
        titles = [image for name, image in self.templates.items() if name != "close"]
        if not any(float(cv2.matchTemplate(heading, title, cv2.TM_CCOEFF_NORMED).max()) >= 0.88 for title in titles):
            return None
        if gray[y+h+25:y+h+55, 500:780].mean() < 190:
            return None
        return x + w / 2, y + h / 2
