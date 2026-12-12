"""Read and adjust the selected maze area without starting an expedition."""
from pathlib import Path
import re
import cv2
from .maze import Kind
from .vision import load_templates


def floor_number(value):
    text = str(value).strip()
    if not re.fullmatch(r'[0-9]{1,4}', text) or int(text) < 1:
        raise ValueError('迷宫层数必须是 1 至 9999 的整数，或留空使用当前层')
    return int(text)


class FloorReader:
    def __init__(self):
        self.engine = None

    def read(self, frame):
        if self.engine is None:
            try:
                from rapidocr import RapidOCR
            except ImportError as exc:
                raise ValueError("指定迷宫层数需要更新依赖，请运行安装脚本或 pip install -r requirements.txt") from exc
            self.engine = RapidOCR(params={'Global.log_level': 'error',
                'EngineConfig.onnxruntime.intra_op_num_threads': 1,
                'EngineConfig.onnxruntime.inter_op_num_threads': 1})
        result = self.engine(frame[215:304, 885:1172], use_det=False, use_cls=False)
        texts, scores = result.txts, result.scores
        if not texts or len(texts) != 1 or scores[0] < .95:
            return None
        text = texts[0].strip()
        return int(text) if re.fullmatch(r'[0-9]{1,4}', text) and int(text) > 0 else None


class FloorSelection:
    def __init__(self, target, reader=None):
        self.target = floor_number(target)
        self.reader = reader or FloorReader()
        self.previous = None
        self.clicked_from = None
        self.attempts = 0
        self.next_click = 0
        self.templates = load_templates(Path(__file__).with_name('assets') / 'floors', {
            'left': {'file': 'left.png', 'region': [632,210,65,95], 'threshold': .88},
            'right': {'file': 'right.png', 'region': [1220,210,60,95], 'threshold': .88},
            'back': {'file': 'back.png', 'region': [0,0,110,76], 'threshold': .88},
        })

    def observe(self, frame, scene, now):
        if scene is None or scene.kind in (Kind.WAIT, Kind.POPUP):
            self.previous = None
            return 'wait', None, None
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        if scene.kind is Kind.READY:
            current = 'prepare'
            button = 'back'
        elif scene.kind is Kind.ENTRY:
            current = self.reader.read(frame)
            if current is None:
                self.previous = None
                return 'wait', None, None
            button = 'right' if current < self.target else 'left'
        else:
            raise ValueError('只能在迷宫入口或出战准备页切换层数，进行中的探索请使用继续按钮')
        stable = current == self.previous
        self.previous = current
        if not stable:
            return 'wait', None, current
        if current == self.target:
            return 'done', None, current
        if now < self.next_click:
            return 'wait', None, current
        point = self.templates[button].match(gray)
        if point is None:
            return 'wait', None, current
        if self.clicked_from != current:
            self.clicked_from, self.attempts = current, 0
        if self.attempts >= 3:
            raise ValueError(f'迷宫层数未能切换：当前 {current}，目标 {self.target}，可能尚未解锁')
        self.attempts += 1
        self.next_click = now + 2
        return 'click', point, current
