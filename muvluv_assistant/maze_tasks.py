"""Persistent relic unlock objectives and daily settlement overflow memory."""
from datetime import date
import json
from pathlib import Path
import unicodedata
import re

TARGETS = ("バトルシンク", "エナジーリンク")


class MazeTaskState:
    def __init__(self, path: Path):
        self.path = path
        self.data = {}
        if path.is_file():
            self.data = json.loads(path.read_text("utf8"))
        self.completed = set(self.data.get("completed", [])) & set(TARGETS)

    @property
    def done(self):
        return self.completed == set(TARGETS)

    @property
    def overflow(self):
        return self.data.get("daily_sold_out_date") == date.today().isoformat()

    def save(self):
        self.data["completed"] = sorted(self.completed)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf8")
        temporary.replace(self.path)

    def mark_overflow(self):
        self.data["daily_sold_out_date"] = date.today().isoformat()
        self.save()

    def record_notice(self, lines):
        # Only called on a recognised dismissible popup. Descriptions saying a
        # relic may appear are not proof that its unlock objective completed.
        text = re.sub(r"[\s【】\[\]]", "", unicodedata.normalize("NFKC", "".join(t for t, score in lines if score >= .9)))
        if not ("実績解除" in text and "以下が解放されました" in text):
            return set()
        found = {name for name in TARGETS if "新レリック解放" + name in text} - self.completed
        if found:
            self.completed.update(found)
            self.save()
        return found


class MazeText:
    def __init__(self):
        self.engine = None
        self.cache = {}

    def read(self, image):
        from hashlib import sha256
        key = (image.shape, sha256(image.tobytes()).digest())
        if key in self.cache:
            return self.cache[key]
        if self.engine is None:
            from rapidocr import RapidOCR
            self.engine = RapidOCR(params={"Global.log_level": "error",
                "EngineConfig.onnxruntime.intra_op_num_threads": 1,
                "EngineConfig.onnxruntime.inter_op_num_threads": 1})
        result = self.engine(image)
        if len(self.cache) >= 16:
            self.cache.clear()
        self.cache[key] = result
        return result

    def notice(self, image):
        result = self.read(image[15:690,300:985])
        return list(zip(result.txts or [], result.scores or []))


    def insufficient_ore(self, image):
        result = self.read(image[300:440,300:1000])
        text = unicodedata.normalize("NFKC", "".join(t for t,s in zip(result.txts or [],result.scores or []) if s>=.9))
        return "タツミヤ鉱が不足しています" in re.sub(r"\s", "", text)

    def quota_empty(self, image):
        result = self.read(image[570:625,150:450])
        text = "".join(t for t,s in zip(result.txts or [], result.scores or []) if s>=.95)
        text = unicodedata.normalize("NFKC", text).replace(" ", "")
        if "購入回数" not in text:
            return None
        counts = re.findall(r"([0-9]+)/([0-9]+)", text)
        if len(counts) != 1:
            return None
        remaining, total = map(int, counts[0])
        if not 0 <= remaining <= total <= 9999 or not total:
            return None
        return remaining == 0


def overflow_observation(vision, observation, image, state, *, allow_discard=False):
    from .maze import Kind, Observation, Scene
    from .vision import load_templates
    if state is None or not (state.overflow or allow_discard) or "ore_warning" not in vision.templates:
        return observation
    import cv2
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    if vision.templates["ore_warning"].match(gray) is None:
        return observation
    templates = load_templates(Path(__file__).with_name("assets") / "maze_tasks", {
        "ok": {"file": "exit_ok.png", "region": [640,500,230,90], "threshold": .9, "min_light": 120}})
    point = templates["ok"].match(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY))
    if point is None:
        return observation
    return Observation(Scene("discard-overflow-ore", Kind.POPUP, (), timeout=30), point)


class RelicTaskRoute:
    """Prefer UNKNOWN before EVENT, using only the current selectable column."""
    def __init__(self, text):
        from .routes import RestRoute
        self.fallback = RestRoute(("event", "rest", "battle", "risky"))
        self.text = text

    def choose(self, frame):
        import cv2
        import numpy as np
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        template = self.fallback.templates["column"]
        _, score, _, (cx, _) = cv2.minMaxLoc(cv2.matchTemplate(gray[50:100,:900], template, cv2.TM_CCOEFF_NORMED))
        if score < .88:
            return None
        center = cx + template.shape[1] / 2
        left, right = max(0, round(center-120)), min(900, round(center+110))
        result = self.text.read(frame[80:570, left:right])
        for word, confidence, box in zip(result.txts or [], result.scores or [], result.boxes if result.boxes is not None else []):
            if word.strip().upper() != "UNKNOWN" or confidence < .9:
                continue
            x, y = int(min(p[0] for p in box))+left, int(min(p[1] for p in box))+80
            border = frame[y+20:y+125, max(0,x-8):x+2].astype(np.int16)
            if not border.size:
                continue
            b,g,r = border[:,:,0],border[:,:,1],border[:,:,2]
            if np.mean((b>170)&(g>90)&(b-r>80)) < .25:
                continue
            badge = cv2.matchTemplate(gray[y+25:y+110,x+25:x+190],self.fallback.templates["selected"],cv2.TM_CCOEFF_NORMED)
            if badge.max() >= .88:
                return None
            return x+100., y+75.
        return self.fallback.choose(frame)


def task_event_point(text, image):
    """Keep the first option except for explicitly verified event choices."""
    result = text.read(image[40:635, 585:1280])
    lines = list(zip(result.txts or [], result.scores or [], result.boxes if result.boxes is not None else []))
    from .vision import Vision
    bar = Vision._event_panel(image)
    def is_heading(box):
        if bar is not None:
            return abs(sum(p[1] for p in box)/4 + 40 - bar[1]) < 30
        return max(p[1] for p in box) < 160
    heading = "".join(t for t,s,b in lines if s>=.9 and is_heading(b))
    if "怪しい竪穴" in heading:
        return None  # Its correct choice is the already verified first button.
    elif "脱出" in heading:
        wanted = ("探索を続ける",)
    else:
        return None  # Use the existing, verified first-option control.
    for choice in wanted:
        options = [b for t,s,b in lines if s>=.9 and choice==t.strip() and min(p[1] for p in b)>250]
        if len(options)==1:
            box=options[0]
            return float(585+sum(p[0] for p in box)/4), float(40+sum(p[1] for p in box)/4)
    raise ValueError("任务事件已识别，但未确认正确选项，暂停以避免选择离开探索")
