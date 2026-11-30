"""Recognize dismissible game notices across gameplay screens."""

from pathlib import Path

import cv2
import numpy as np


class NoticeVision:
    def __init__(self, directory: Path = Path(".local/common-popups")):
        self.templates = {}
        for name in ("confirmation", "achievement", "close", "level_up", "rank_label"):
            path = directory / f"{name}.png"
            if path.is_file():
                image = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_GRAYSCALE)
                if image is None or image.std() < 1:
                    raise ValueError(f"invalid notice template: {path}")
                self.templates[name] = image

    def observe(self, frame: np.ndarray) -> tuple[float, float] | None:
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        # The fixed LEVEL UP heading and RANK label exclude changing numbers,
        # reward contents and the gameplay screen behind the overlay.
        if "level_up" in self.templates and "rank_label" in self.templates:
            heading = self.templates["level_up"]
            rank = self.templates["rank_label"]
            heading_score = cv2.matchTemplate(gray[115:210, 420:860], heading, cv2.TM_CCOEFF_NORMED).max()
            rank_score = cv2.matchTemplate(gray[240:300, 400:525], rank, cv2.TM_CCOEFF_NORMED).max()
            if heading_score >= 0.88 and rank_score >= 0.88 and gray[265:285, 500:820].mean() >= 180:
                return 1230.0, 580.0
        if "close" not in self.templates:
            return None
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
        titles = [self.templates[name] for name in ("confirmation", "achievement") if name in self.templates]
        if not any(float(cv2.matchTemplate(heading, title, cv2.TM_CCOEFF_NORMED).max()) >= 0.88 for title in titles):
            return None
        if gray[y+h+25:y+h+55, 500:780].mean() < 190:
            return None
        return x + w / 2, y + h / 2
