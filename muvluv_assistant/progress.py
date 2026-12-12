"""Advance the selected quest until story, defeat or a recognized end screen."""

from .runtime_log import log as print

from dataclasses import dataclass, replace
from copy import deepcopy
from pathlib import Path
from time import monotonic
import tomllib
import math

import cv2

from .vision import HEIGHT, WIDTH, load_templates
from .notices import NoticeVision


DEFAULT_PROGRESS_TEMPLATES = Path(__file__).with_name("assets") / "progress" / "manifest.toml"


@dataclass(frozen=True)
class ProgressScreen:
    name: str
    point: tuple[float, float] | None = None


class ProgressVision:
    def __init__(self, manifest: Path):
        with manifest.open("rb") as file:
            config = tomllib.load(file)
        self.templates = load_templates(manifest.parent, config["templates"])
        self.notices = NoticeVision()
        self.blur = {}
        for name, spec in config["templates"].items():
            sigma = float(spec.get("blur_sigma", 0))
            if not math.isfinite(sigma) or not 0 <= sigma <= 2:
                raise ValueError(f"{name}: blur_sigma must be between 0 and 2")
            if sigma:
                self.blur[name] = sigma
                template = self.templates[name]
                self.templates[name] = replace(template, image=cv2.GaussianBlur(template.image, (0, 0), sigma))
        self.rules = config["screens"]
        for rule in self.rules:
            if rule["name"] not in {
                "quest", "prepare", "battle", "victory", "story", "complete", "defeat",
                "support_open", "support_choose", "support_confirm", "support_wait",
            }:
                raise ValueError("unsupported progress screen")
            for key in (*rule["require"], *rule.get("exclude", [])):
                if key not in self.templates:
                    raise ValueError(f"missing progress template: {key}")
            if rule.get("click") and rule["click"] not in self.templates:
                raise ValueError("missing progress click template")

    def observe(self, image):
        if image.shape[:2] != (HEIGHT, WIDTH):
            raise ValueError("expected a normalized 1280x720 game frame")
        notice = self.notices.observe(image)
        if notice is not None:
            return ProgressScreen("notice", notice)
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        frames = {sigma: cv2.GaussianBlur(gray, (0, 0), sigma) for sigma in set(self.blur.values())}
        matches = {name: template.match(frames[self.blur[name]] if name in self.blur else gray)
                   for name, template in self.templates.items()}
        rules = [
            rule for rule in self.rules
            if all(matches[key] is not None for key in rule["require"])
            and not any(matches[key] is not None for key in rule.get("exclude", []))
        ]
        # Stop screens take precedence over controls underneath an overlay.
        stops = [rule for rule in rules if rule["name"] in {"story", "complete", "defeat"}]
        candidates = stops or rules
        if len(candidates) != 1:
            return ProgressScreen("unknown")
        rule = candidates[0]
        return ProgressScreen(rule["name"], matches.get(rule.get("click")))


class ProgressRun:
    def __init__(self, now: float):
        self.previous = None
        self.pending = None
        self.phase = "quest"
        self.victories = 0
        self.deadline = now + 60
        self.finished = None
        self.retry_at = 0
        self.retries = 0
        self.notice_retries = 0
        self.notice_at = 0

    def observe(self, screen: ProgressScreen, now: float) -> tuple[str, str]:
        if self.finished:
            return self.finished
        stable = (self.previous is not None and self.previous.name == screen.name
                  and bool(self.previous.point) == bool(screen.point))
        self.previous = screen
        if stable and screen.name in {"story", "complete", "defeat"}:
            self.finished = ("done", screen.name)
            return self.finished
        if now >= self.deadline:
            detail = f"waiting for {self.phase}, last screen {screen.name}"
            if self.pending in {"support_open", "support_choose", "support_confirm"}:
                detail = "助战选择未完成，未点击出击"
            elif self.pending == screen.name and screen.name in {"quest", "prepare"}:
                name = "关卡开始" if screen.name == "quest" else "出战"
                detail = f"{name}按钮点击后页面未切换，已尝试 {self.retries + 1} 次，停止等待"
            self.finished = ("stop", detail)
            return self.finished
        if not stable or screen.name == "unknown":
            return "wait", ""
        if screen.name == "notice":
            if screen.point is not None and now >= self.notice_at and self.notice_retries < 3:
                self.notice_retries += 1
                self.notice_at = now + 3
                return "click", "dismiss notice"
            return "wait", ""
        self.notice_retries = 0
        allowed = {
            "quest": {"quest", "prepare", "support_open", "battle", "victory"},
            "prepare": {"prepare", "battle", "victory"},
            "battle": {"battle", "victory"},
            "victory": {"quest", "prepare", "support_open", "battle", "victory"},
            "support_open": {"support_open", "support_choose", "support_confirm", "support_wait"},
            "support_choose": {"support_choose", "support_confirm", "support_wait"},
            "support_confirm": {"support_confirm", "prepare"},
        }
        if screen.name not in allowed[self.phase]:
            return "wait", ""
        if screen.name == "battle" and self.phase != "battle":
            self.phase = "battle"
            self.pending = None
            self.deadline = now + 240
        if self.pending == screen.name:
            if screen.point is not None and now >= self.retry_at and self.retries < 2:
                self.retries += 1
                self.retry_at = now + 3
                return "click", f"retry {screen.name}"
            return "wait", ""
        if screen.point is None:
            return "wait", ""
        if screen.name == "victory" and self.phase in {"quest", "prepare", "battle"}:
            self.victories += 1
        self.phase = screen.name
        self.pending = screen.name
        self.retry_at = now + 3
        self.retries = 0
        self.deadline = now + (240 if screen.name in {"prepare", "battle"} else 60)
        return "click", screen.name


def run_progress(browser, vision: ProgressVision, failure_image: Path | None) -> int:
    from .browser import CanvasNotReady, CanvasLayoutChanged, CanvasUnavailable
    from .__main__ import write_png
    from playwright.sync_api import Error

    run = ProgressRun(monotonic())
    frame = None
    last_screen = None
    descriptions = {
        "support_open": "发现可用助战位置，准备打开编成",
        "support_choose": "已识别第一位助战，准备选入",
        "support_confirm": "确认助战已选入，准备保存编成",
        "support_wait": "等待可识别的第一位助战",
        "unknown": "等待页面加载或识别当前画面",
        "quest": "已识别关卡开始按钮，准备进入战斗",
        "prepare": "已识别出战准备页面",
        "battle": "战斗中，等待可用的跳过按钮或战斗结果",
        "victory": "战斗胜利，准备进入下一关",
        "story": "已到剧情入口，停止推进",
        "defeat": "战斗失败，停止推进",
        "complete": "关卡已完成，停止推进",
        "notice": "已识别升级或通知弹窗，关闭后继续推进",
    }
    try:
        while True:
            before = None
            try:
                frame = browser.capture()
                screen = vision.observe(frame.image)
                if screen.name != last_screen:
                    print("推图状态：" + descriptions[screen.name], flush=True)
                    last_screen = screen.name
                before = deepcopy(run)
                action, detail = run.observe(screen, monotonic())
                if action == "click":
                    browser.click(frame, screen.point, hold_ms=80)
                    if screen.name == "battle":
                        status = "再次点击跳过战斗，等待结果" if detail.startswith("retry ") else "已点击跳过战斗，等待结果"
                        print("推图状态：" + status, flush=True)
                    print(f"Progress victories={run.victories}: {detail}", flush=True)
                elif action in {"done", "stop"}:
                    print(f"Progress victories={run.victories}: {detail}", flush=True)
                    if action == "done":
                        return 0 if detail != "defeat" else 1
                    break
            except (CanvasNotReady, CanvasLayoutChanged):
                if before is not None:
                    run = before
                run.previous = None
                if monotonic() >= run.deadline:
                    raise TimeoutError("game canvas remained unavailable")
            browser.page.wait_for_timeout(400)
    except (CanvasUnavailable, Error, TimeoutError) as exc:
        print(f"Progress paused: {exc}", flush=True)
    if frame is not None and failure_image is not None:
        write_png(failure_image, frame.image)
        print(f"Last frame saved to {failure_image}", flush=True)
    return 1
