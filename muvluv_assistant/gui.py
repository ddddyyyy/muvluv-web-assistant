"""Qt desktop launcher, using the existing CLI through a structured worker."""

import json
import os
from pathlib import Path
from queue import Empty, Queue
import subprocess
import sys
import tomllib
from threading import Thread, Timer
from time import monotonic, sleep
from weakref import WeakSet

from . import __version__
from .runtime_log import timestamp_lines
from .process_owner import ProcessOwner
from .maze import maze_manifests
from .shop import SHOP_TYPES
from .routes import DEFAULT_ROUTE_PRIORITY
from .workspace_art import SceneArt, SceneHeader
from .runtime import FROZEN, WORKSPACE, RESOURCES, executable_command
from .editions import EDITION_LABELS

from PySide6.QtCore import Qt, QEvent, QTimer, QRect, Signal, QSize
from PySide6.QtGui import QPixmap, QPainter, QPen, QIcon, QColor, QBrush, QPalette
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QFrame, QLabel, QPushButton, QLineEdit,
    QComboBox, QVBoxLayout, QHBoxLayout, QGridLayout, QScrollArea,
    QListWidget, QListWidgetItem, QListView, QAbstractItemView, QPlainTextEdit, QFileDialog, QSizePolicy,
    QMessageBox, QInputDialog, QTabWidget, QTabBar, QDialog, QToolButton,
    QStyledItemDelegate, QStyleOptionViewItem, QStyleOptionTabWidgetFrame, QStyle,
)

ROOT = WORKSPACE
CONFIG = ROOT / ".local/gui.json"
CANCEL_GRACE_SECONDS = 3
TASKS = ("迷宫周回", "模拟训练", "通用推图", "诊断工具", "设置")
PAGES = ("方案信息", *TASKS[:3], "运行", *TASKS[3:])
GLOBAL_FIELDS = {"profile", "browser", "game_version", "failure_enabled", "failure_dir"}
MATERIALS = ("aggressive", "smart", "shy", "cute", "comical", "clever")
TYPES = ("all", "aggressive", "smart", "shy", "cute")
LABELS = {"all": "全属性", "aggressive": "Aggressive", "smart": "Smart", "shy": "Shy",
          "cute": "Cute", "comical": "Comical", "clever": "Clever", "physical": "物理", "energy": "能量", "agile": "敏捷",
          "event": "事件", "rest": "休息", "battle": "普通战斗", "risky": "高危战斗"}

STYLES = """
QWidget { font-family: "Microsoft YaHei UI"; font-size: 14px; color: #202b3c; background: white; }
QMainWindow { background: white; }
QFrame#header, QWidget#sidebar, QWidget#workspace { background: #eef2f6; border: 0; }
QWidget#presetPanel, QWidget#windowControls, QTabBar#schemes { background: transparent; }
QToolButton[caption="true"] { border: 0; background: transparent; font-family: "Segoe MDL2 Assets"; font-size: 10px; }
QFrame#actionBar { background: white; border-top: 1px solid #d5dde5; }
QToolButton[caption="true"]:hover { background: #e3eef7; }
QToolButton[caption="true"]:pressed { background: #cbddea; }
QToolButton#closeWindow:hover { background: #f7c8d1; }
QWidget#sheet { background: white; border-top: 2px solid #c9ddeb; }
QLabel#sceneEnglish { font: italic bold 32px Arial; color: #9bb8d5; }
QLabel { background: transparent; }
QLabel#brand { font-size: 16px; font-weight: 700; color: #202b3c; }
QLabel#appVersion { font-size: 12px; color: #586b80; }
QLabel#title { font-size: 23px; font-weight: 700; }
QLabel#section { font-size: 15px; font-weight: 600; }
QLabel#muted, QLabel#saveStatus { color: #5a6c85; }
QLabel#connection { color: #4e6380; font-size: 13px; }
QPushButton, QToolButton[disclosure="true"] {
    min-height: 36px; padding: 0 13px; color: #36475e;
    border: 1px solid #adb9d2; border-bottom: 2px solid #d39abd; border-radius: 7px;
    background: qlineargradient(x1:0,y1:0,x2:0.25,y2:1,stop:0 white,stop:1 #f5f8ff);
}
QPushButton:hover, QToolButton[disclosure="true"]:hover { background: #e9f6ff; border-color: #77bced; }
QPushButton:pressed, QToolButton[disclosure="true"]:pressed { background: #cee9fa; border-color: #7599b6; }
QPushButton:focus, QToolButton[disclosure="true"]:focus { border-color: #07518b; }
QPushButton:disabled { color: #8996a8; border-color: #d6deea; background: #f2f4f8; }
QPushButton[primary="true"] { color: white; font-weight: 600; border-color: #0863a0; border-bottom-color: #e98fb9;
    background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #087dbf,stop:1 #05578f); }
QPushButton[primary="true"]:hover { background: #007cca; }
QPushButton[primary="true"]:pressed { background: #084d7d; }
QPushButton[primary="true"]:focus { border-color: #112f4a; }
QPushButton[primary="true"]:disabled { color: #64748a; background: #e1e8f0; border-color: #ccd6e0; }
QPushButton[nav="true"] { text-align: left; border: 1px solid transparent;
                         background: transparent; color: #36475e; padding: 0 12px; }
QPushButton[nav="true"]:hover { background: #eef8ff; border-color: #c6e1f2; }
QPushButton[nav="true"]:checked { background: #dff2ff; border-color: #77bced; border-left: 4px solid #007cca; color: #07518b; font-weight: 600; padding-left: 9px; }
QPushButton[nav="true"]:pressed { background: #cce8fa; }
QPushButton[nav="true"]:focus { border-color: #07518b; }
QPushButton[quiet="true"] { border: 0; color: #5c6780; padding: 0 8px; }
QLineEdit, QComboBox { min-height: 36px; border: 1px solid #d4ddec;
                       border-radius: 6px; padding: 0 10px; background: white; selection-background-color: #e1edf6; }
QLineEdit:focus, QComboBox:focus { border-color: #1468a0; }
QComboBox:hover:enabled { border-color: #77bced; }
QComboBox::drop-down { border: 0; width: 24px; }
QComboBox::down-arrow { image: url("$CHEVRON"); width: 10px; height: 6px; }
QComboBox QAbstractItemView { background: white; selection-background-color: #e1edf6; selection-color: #125e91; }
QListWidget, QPlainTextEdit { border: 1px solid #e0e6f0; border-radius: 6px;
                            background: white; padding: 6px; selection-background-color: #e1edf6; }
QListWidget::item { min-height: 26px; padding: 0 6px; border-radius: 3px; }
QListWidget::item:selected { background: #e1edf6; color: #125e91; }
QToolButton[disclosure="true"]:checked { color: #07518b; background: #e9f6ff; }
QFrame#runtime { border-top: 1px solid #d6dfec; }
QScrollArea { border: 0; }
QScrollBar:vertical { background: #f3f5fa; width: 8px; margin: 0; }
QScrollBar::handle:vertical { background: #cdd5e3; border-radius: 4px; min-height: 24px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QTabWidget::pane { border: 0; border-top: 1px solid #dce3ef; }
QTabBar::tab { margin: 2px 3px 3px 0; padding: 6px 12px; color: #485975; background: #f6f8fc;
               border: 1px solid #c1cbe0; border-bottom: 2px solid #b5c2d6; border-radius: 7px; }
QTabBar::tab:hover { color: #07518b; background: #e9f6ff; border-color: #77bced; }
QTabBar::tab:selected { color: #07518b; background: #e0f3ff; border-color: #77bced; border-bottom-color: #007cca; }
QTabBar#schemes::tab { background: transparent; border: 0; border-radius: 5px;
                       margin: 3px 2px; padding: 6px 12px; }
QTabBar#schemes::tab:hover { background: #e2e9f0; }
QTabBar#schemes::tab:selected { color: #155886; font-weight: 600; background: white; }
QTabBar#schemes::tab:disabled { color: #758394; }
QTabBar::tab:disabled { background: #f2f4f8; color: #8996a8; border-color: #d6deea; }
QTabBar::close-button { image: url("$CLOSE"); width: 16px; height: 16px; border-radius: 4px; }
QTabBar::close-button:hover { background: #f9d9e9; }
""".replace("$CHEVRON", (RESOURCES / "muvluv_assistant/assets/gui/chevron.svg").as_posix()).replace(
    "$CLOSE", (RESOURCES / "muvluv_assistant/assets/gui/close.svg").as_posix())


class Worker:
    instances = WeakSet()

    def __init__(self, args, queue, role):
        self.role = role
        self.operation = args[0]
        self.queue = queue
        self.worker_pid = None
        self.stopping = False
        self.forced = False
        self.owner = ProcessOwner()
        interpreter = Path(sys.executable)
        if interpreter.name.casefold() == "pythonw.exe":
            interpreter = interpreter.with_name("python.exe")
        try:
            self.process = subprocess.Popen(
                executable_command("--worker", *args) if FROZEN else [str(interpreter), "-u", "-c",
                 "import json,os,runpy,sys; "
                 "print(json.dumps({'type':'worker_started','pid':os.getpid()}),flush=True); "
                 "gate=sys.stdin.readline(); "
                 "gate.strip() == 'start' or sys.exit(130); "
                 "runpy.run_module('muvluv_assistant.gui_worker',run_name='__main__')", *args],
                cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                encoding="utf-8", errors="replace", bufsize=1,
                env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1", "MUVLUV_GUI_WORKER": "1"},
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                start_new_session=os.name != "nt",
            )
        except OSError:
            self.owner.close()
            raise
        try:
            self.owner.attach(self.process)
        except OSError:
            self.process.stdin.close()  # The startup gate exits on EOF.
            self.process.kill()
            self.owner.close()
            self.process.wait(timeout=1)
            self.process.stdout.close()
            raise
        self.instances.add(self)
        self.reader = Thread(target=self.read, args=(queue,), daemon=True)
        self.reader.start()
        Thread(target=self.reap, daemon=True).start()

    def reap(self):
        self.process.wait()
        # Kill any driver that outlived Python and still holds an output pipe.
        try:
            self.owner.terminate()
        finally:
            self.owner.close()

    def read(self, queue):
        finished = False
        for line in self.process.stdout:
            try:
                event = json.loads(line)
                if not isinstance(event, dict):
                    raise ValueError("unstructured output")
            except ValueError:
                event = {"type": "log", "text": line.rstrip()}
            if event.get("type") == "worker_started":
                self.worker_pid = event["pid"]
                try:
                    self.owner.attach_pid(self.worker_pid)
                    self.process.stdin.write("start\n")
                    self.process.stdin.flush()
                except (OSError, ValueError) as exc:
                    self.stopping = True
                    queue.put((self, {"type": "log", "text": f"无法托管执行进程，已取消启动：{exc}"}))
                    self.process.stdin.close()
                    self.force_stop()
                continue
            if event.get("type") == "finished":
                finished = True
            queue.put((self, event))
        code = self.process.wait()
        if self.stopping and (not finished or self.forced):
            if self.forced:
                queue.put((self, {"type": "log", "text": "任务未响应取消，已结束执行进程。游戏浏览器保留。"}))
            queue.put((self, {"type": "finished", "code": 130, "cancelled": True}))
        self.process.stdin.close()
        self.process.stdout.close()
        queue.put((self, {"type": "exited", "code": code}))

    def send(self, kind, **values):
        if kind == "cancel":
            if self.stopping:
                return
            self.stopping = True
            timer = Timer(CANCEL_GRACE_SECONDS, self.force_stop)
            timer.daemon = True
            timer.start()
        if self.process.poll() is None:
            try:
                self.process.stdin.write(json.dumps({"type": kind, **values}) + "\n")
                self.process.stdin.flush()
            except (BrokenPipeError, OSError, ValueError):
                pass

    def force_stop(self):
        if not self.stopping:
            return
        try:
            self.forced = True
            self.owner.terminate()
        except OSError as exc:
            self.queue.put((self, {"type": "log", "text": f"结束任务进程失败：{exc}"}))

    @classmethod
    def shutdown_all(cls):
        workers = list(cls.instances)
        for worker in workers:
            worker.send("cancel")
        deadline = monotonic() + CANCEL_GRACE_SECONDS
        while any(w.process.poll() is None for w in workers) and monotonic() < deadline:
            sleep(.05)
        for worker in workers:
            worker.force_stop()
        for worker in workers:
            try:
                worker.process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                worker.force_stop()
            worker.owner.close()


class GuiExitGuard:
    """A final deadline independent of Qt's event queue and shutdown callbacks."""

    def __init__(self, timeout=8):
        self.timeout = timeout
        self.timer = None

    def arm(self):
        if self.timer is None:
            self.timer = Timer(self.timeout, self.expire)
            self.timer.daemon = True
            self.timer.start()

    @staticmethod
    def expire():
        try:
            if os.name != "nt":
                for worker in list(Worker.instances):
                    worker.stopping = True
                    worker.force_stop()
        finally:
            # The user already confirmed closing and configuration was saved.
            # Windows also closes the GUI's job handles here and reaps members.
            os._exit(0)


def column(parent=None, margins=0, spacing=16):
    layout = QVBoxLayout(parent)
    layout.setContentsMargins(margins, margins, margins, margins)
    layout.setSpacing(spacing)
    layout.setAlignment(Qt.AlignmentFlag.AlignTop)
    return layout


def label(text, name=""):
    widget = QLabel(text)
    widget.setObjectName(name)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setWordWrap(True)
    widget.setContentsMargins(0, 2, 0, 2)
    policy = widget.sizePolicy()
    policy.setHorizontalPolicy(QSizePolicy.Policy.Expanding if name == "muted" else QSizePolicy.Policy.Preferred)
    policy.setVerticalPolicy(QSizePolicy.Policy.Preferred)
    widget.setSizePolicy(policy)
    return widget


def button(text, callback, primary=False, quiet=False):
    widget = QPushButton(text)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    widget.setProperty("primary", primary)
    widget.setProperty("quiet", quiet)
    widget.ensurePolished()
    widget.setMinimumHeight(max(40, widget.fontMetrics().lineSpacing() + 16))
    widget.clicked.connect(lambda checked=False: callback())
    return widget


class AreaChoice(QComboBox):
    """Refresh installed area IDs on opening, preserving custom or older IDs."""

    def __init__(self, template_path):
        super().__init__()
        self.template_path = template_path
        self.setEditable(True)
        self.lineEdit().setPlaceholderText("沿用游戏当前区域")

    def showPopup(self):
        areas = [""]
        path = self.template_path()
        for manifest in maze_manifests(Path(path) if path else None):
            try:
                with manifest.open("rb") as stream:
                    scenes = tomllib.load(stream).get("scenes", [])
                areas.extend(scene["floor"] for scene in scenes if isinstance(scene, dict)
                             and scene.get("kind") == "ready" and isinstance(scene.get("floor"), str))
            except (OSError, ValueError, TypeError):
                continue
        value = self.currentText()
        self.blockSignals(True)
        self.clear()
        self.addItems(list(dict.fromkeys([*areas, value])))
        self.setCurrentText(value)
        self.blockSignals(False)
        super().showPopup()


class ContentTabs(QTabWidget):
    """Let inactive pages keep their content without reserving its height."""

    def __init__(self):
        super().__init__()
        self.currentChanged.connect(lambda _: self.updateGeometry())

    def _page_size(self, minimum):
        page = self.currentWidget()
        if page is None:
            return super().minimumSizeHint() if minimum else super().sizeHint()
        size = page.minimumSizeHint() if minimum else page.sizeHint()
        size = size.expandedTo(page.minimumSize())
        bar = self.tabBar().minimumSizeHint() if minimum else self.tabBar().sizeHint()
        size = QSize(max(size.width(), bar.width()), size.height() + bar.height())
        option = QStyleOptionTabWidgetFrame()
        self.initStyleOption(option)
        return self.style().sizeFromContents(QStyle.ContentsType.CT_TabWidget, option, size, self)

    def sizeHint(self):
        return self._page_size(False)

    def minimumSizeHint(self):
        return self._page_size(True)

    def hasHeightForWidth(self):
        page = self.currentWidget()
        return bool(page and page.hasHeightForWidth())

    def heightForWidth(self, width):
        page = self.currentWidget()
        if page is None:
            return -1
        option = QStyleOptionTabWidgetFrame()
        self.initStyleOption(option)
        chrome = self.style().sizeFromContents(QStyle.ContentsType.CT_TabWidget, option,
                                               QSize(0, self.tabBar().sizeHint().height()), self)
        height = page.heightForWidth(max(0, width - chrome.width())) if page.hasHeightForWidth() else -1
        if height < 0:
            height = page.sizeHint().height()
        return max(height, page.minimumSizeHint().height()) + chrome.height()


class PriorityDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        focused = bool(option.state & QStyle.StateFlag.State_HasFocus)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = option.rect.adjusted(3, 3, -3, -3)
        painter.setBrush(QColor("#eaf5ff" if selected else "#f7fbff" if hovered else "#ffffff"))
        painter.setPen(QPen(QColor("#2276b5" if focused else "#42a9e8" if selected else "#c8ddef"),
                            2 if focused else 1.5 if selected else 1))
        painter.drawRoundedRect(rect, 9, 9)
        painter.restore()
        content = QStyleOptionViewItem(option)
        content.state &= ~(QStyle.StateFlag.State_Selected | QStyle.StateFlag.State_HasFocus |
                           QStyle.StateFlag.State_MouseOver)
        content.backgroundBrush = QBrush(Qt.BrushStyle.NoBrush)
        content.palette.setColor(QPalette.ColorRole.Text, QColor("#12639b" if selected else "#45576d"))
        super().paint(painter, content, index)

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        size.setHeight(max(size.height(), option.decorationSize.height() + 18, 56))
        return size


class PriorityList(QListWidget):
    """Expand the short option list so only the page needs to scroll."""

    def __init__(self):
        super().__init__()
        self.fit_timer = QTimer(self)
        self.fit_timer.setSingleShot(True)
        self.fit_timer.timeout.connect(self.fit_height)
        self.model().rowsInserted.connect(lambda *_: self.fit_timer.start(0))
        self.model().rowsRemoved.connect(lambda *_: self.fit_timer.start(0))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_timer.start(0)

    def showEvent(self, event):
        super().showEvent(event)
        self.fit_timer.start(0)

    def fit_height(self):
        if not self.isVisible():
            return
        self.doItemsLayout()
        rects = [self.visualItemRect(self.item(i)) for i in range(self.count())]
        height = max((rect.bottom() + 1 for rect in rects), default=0)
        if self.viewMode() == QListView.ViewMode.IconMode:
            height = max(height, max((rect.top() + self.gridSize().height()
                                     for rect in rects), default=0))
        height += self.frameWidth() * 2 + self.spacing() + 4
        if self.minimumHeight() != height or self.maximumHeight() != height:
            self.setFixedHeight(height)
            self.updateGeometry()


class OrderedOptions(QWidget):
    def __init__(self, values, selected, icon_group="badges", *, order_only=False):
        super().__init__()
        self.values = tuple(values)
        self.order_only = order_only
        self.icon_dir = RESOURCES / "muvluv_assistant/assets/gui/attributes" / icon_group
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.listbox = PriorityList()
        self.listbox.setItemDelegate(PriorityDelegate(self.listbox))
        self.listbox.setMouseTracking(True)
        self.listbox.setStyleSheet("QListWidget { border: 0; background: transparent; }"
                                   "QListWidget::item { padding: 5px 10px; border: 0; background: transparent; }")
        self.listbox.setIconSize(QSize(40, 40))
        self.listbox.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        if icon_group == "routes":
            self.listbox.setIconSize(QSize(80, 48))
        elif icon_group == "types":
            self.listbox.setViewMode(QListView.ViewMode.IconMode)
            self.listbox.setResizeMode(QListView.ResizeMode.Adjust)
            self.listbox.setMovement(QListView.Movement.Static)
            self.listbox.setIconSize(QSize(120, 40))
            self.listbox.setGridSize(QSize(140, 94))
            self.listbox.setSpacing(6)
        layout.addWidget(self.listbox, 1, Qt.AlignmentFlag.AlignTop)
        actions = QVBoxLayout()
        actions.setSpacing(8)
        actions.setAlignment(Qt.AlignmentFlag.AlignTop)
        actions.addWidget(button("上移", lambda: self.move(-1)))
        actions.addWidget(button("下移", lambda: self.move(1)))
        if not order_only:
            actions.addWidget(button("全选", self.listbox.selectAll))
            actions.addWidget(button("清空", self.listbox.clearSelection))
        layout.addLayout(actions)
        self.listbox.itemSelectionChanged.connect(self.update_ranks)
        self.restore({"order": values, "selected": selected})

    def snapshot(self):
        items = [self.listbox.item(index) for index in range(self.listbox.count())]
        return {"order": [item.data(Qt.ItemDataRole.UserRole) for item in items],
                "selected": [item.data(Qt.ItemDataRole.UserRole) for item in items if item.isSelected()]}

    def restore(self, state):
        order = list(dict.fromkeys([item for item in state.get("order", []) if item in self.values] + list(self.values)))
        self.listbox.clear()
        for value in order:
            item = QListWidgetItem(LABELS[value], self.listbox)
            asset = self.icon_dir / f"{value}.png"
            if not asset.is_file():
                asset = self.icon_dir / f"{value}.svg"
            path = str(asset)
            icon = QIcon(path)
            icon.addFile(path, mode=QIcon.Mode.Selected)
            item.setIcon(icon)
            item.setToolTip(LABELS[value])
            item.setData(Qt.ItemDataRole.UserRole, value)
            item.setSelected(value in state.get("selected", []))
        self.update_ranks()

    def update_ranks(self):
        rank = 0
        for index in range(self.listbox.count()):
            item = self.listbox.item(index)
            name = LABELS[item.data(Qt.ItemDataRole.UserRole)]
            if self.order_only:
                name = f"{index + 1}  {name}"
            elif item.isSelected():
                rank += 1
                name = f"{rank} · {name}"
            item.setText(name)

    def move(self, direction):
        state = self.snapshot()
        order = state["order"]
        selected = set(state["selected"])
        indices = [index for index, value in enumerate(order) if value in selected]
        for index in sorted(indices, reverse=direction > 0):
            target = index + direction
            if 0 <= target < len(order) and order[target] not in selected:
                order[index], order[target] = order[target], order[index]
        self.restore({"order": order, "selected": state["selected"]})


class CropPreview(QLabel):
    selected = Signal(str)

    def __init__(self, pixmap):
        super().__init__()
        self.setPixmap(pixmap.scaled(640, 360, Qt.AspectRatioMode.IgnoreAspectRatio,
                                     Qt.TransformationMode.SmoothTransformation))
        self.setFixedSize(640, 360)
        self.start = None
        self.rectangle = QRect()

    def mousePressEvent(self, event):
        self.start = event.position().toPoint()

    def mouseMoveEvent(self, event):
        if self.start is not None:
            point = event.position().toPoint()
            point.setX(max(0, min(640, point.x())))
            point.setY(max(0, min(360, point.y())))
            self.rectangle = QRect(self.start, point).normalized().intersected(self.rect())
            self.update()

    def mouseReleaseEvent(self, event):
        self.mouseMoveEvent(event)
        rect = self.rectangle
        if rect.width() and rect.height():
            self.selected.emit(f"{rect.x()*2} {rect.y()*2} {rect.width()*2} {rect.height()*2}")
        self.start = None

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setPen(QPen(Qt.GlobalColor.magenta, 2))
        painter.drawRect(self.rectangle)


class AssistantApp(QMainWindow):
    def __init__(self, auto_inspect=True):
        super().__init__()
        self.setWindowTitle("Muv-Luv 网页助手")
        self.resize(1040, 860)
        self.setMinimumSize(700, 700)
        self.queue = Queue()
        self.fields = {}
        self.orders = {}
        self.purchase_feedback = {}
        self.presets = {}
        self.scheme_drafts = {}
        self.scheme_name = "默认方案"
        self.restoring = True
        self.task = self.host = None
        self.host_ready = False
        self.host_profile = None
        self.pending = None
        self.prompt_worker = None
        self.monitor = None
        self.monitor_profile = None
        self.closing = False
        self.exit_guard = None
        self.art = SceneArt(self)
        self.build()
        self.default_scheme = self.scheme_snapshot()
        self.load()
        self.restoring = False
        self.connect_changes()
        self.refresh_presets()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(100)
        self.monitor_timer = QTimer(self)
        self.monitor_timer.setInterval(3000)
        self.monitor_timer.timeout.connect(self.inspect_background)
        if auto_inspect:
            self.monitor_timer.start()
            QTimer.singleShot(0, self.inspect_background)

    def build(self):
        shell = QWidget()
        self.setCentralWidget(shell)
        outer = column(shell, spacing=0)
        header = self.title_bar = QFrame()
        header.setObjectName("header")
        self.title_grid = QGridLayout(header)
        self.title_grid.setContentsMargins(12, 0, 0, 0)
        self.title_grid.setSpacing(6)
        self.title_grid.setColumnStretch(1, 1)
        self.title_avatar = QLabel()
        meru = QIcon(str(RESOURCES / "muvluv_assistant/assets/gui/meru.ico"))
        self.title_avatar.setPixmap(meru.pixmap(QSize(28, 28)))
        self.title_avatar.setAccessibleName("少女庭园助手")
        self.title_grid.addWidget(self.title_avatar, 0, 0)
        self.build_presets()
        self.title_grid.addWidget(self.preset_panel, 0, 1, Qt.AlignmentFlag.AlignLeft)
        if sys.platform == "win32":
            controls = QWidget()
            controls.setObjectName("windowControls")
            buttons = QHBoxLayout(controls)
            buttons.setContentsMargins(0, 0, 0, 0)
            buttons.setSpacing(0)
            for title, icon, action in (
                ("最小化", "\ue921", self.showMinimized),
                ("最大化", "\ue922", self.toggle_maximized),
                ("关闭", "\ue8bb", self.close),
            ):
                control = QToolButton()
                control.setProperty("caption", True)
                control.setAccessibleName(title)
                control.setToolTip(title)
                control.setFixedSize(40, 36)
                control.setText(icon)
                control.clicked.connect(action)
                buttons.addWidget(control)
                if title == "最大化":
                    self.maximize_button = control
                elif title == "关闭":
                    control.setObjectName("closeWindow")
            self.title_grid.addWidget(controls, 0, 2)
        outer.addWidget(header)
        body = QHBoxLayout()
        body.setSpacing(0)
        outer.addLayout(body, 1)
        sidebar = QWidget()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(184)
        nav = column(sidebar, 12, 4)
        identity = QHBoxLayout()
        identity.setSpacing(8)
        portrait = QLabel()
        portrait.setPixmap(meru.pixmap(QSize(56, 56), self.devicePixelRatioF()))
        portrait.setAccessibleName("桃園める")
        identity.addWidget(portrait)
        details = column(spacing=2)
        details.addStretch()
        details.addWidget(label("少女庭园助手", "brand"))
        details.addWidget(label(f"版本 v{__version__}", "appVersion"))
        details.addStretch()
        identity.addLayout(details, 1)
        nav.addLayout(identity)
        nav.addSpacing(12)
        self.nav_buttons = {}
        for name in PAGES:
            item = button(name, lambda checked=False, key=name: self.show_page(key))
            item.setProperty("nav", True)
            item.setCheckable(True)
            nav.addWidget(item)
            self.nav_buttons[name] = item
        nav.addStretch(1)
        self.manage_button = button("方案管理", self.manage_schemes)
        nav.addWidget(self.manage_button)
        nav.addWidget(button("打开游戏", self.open_game))
        nav.addWidget(button("检查连接", self.inspect))
        body.addWidget(sidebar)
        right = QWidget()
        right_layout = column(right, spacing=0)
        body.addWidget(right, 1)
        scroll = self.scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        form = QWidget()
        form.setObjectName("workspace")
        self.form_layout = column(form, 24, 16)
        self.banner = SceneHeader(self.art)
        self.heading = self.banner.title
        self.subtitle = label("层数留空使用当前区域，填写后自动切换；沿用当前阵容", "muted")
        self.form_layout.addWidget(self.banner)
        self.form_layout.addWidget(self.subtitle)
        self.stack = QWidget()
        self.stack.setObjectName("sheet")
        self.stack_layout = column(self.stack, 14, spacing=0)
        self.form_layout.addWidget(self.stack)
        self.pages = {}
        self.page_layouts = {}
        for name in PAGES:
            page = QWidget()
            self.pages[name] = page
            self.page_layouts[name] = column(page)
            self.stack_layout.addWidget(page)
            page.hide()
        self.build_tasks()
        self.build_diagnostics()
        self.build_settings()
        self.page_layouts["方案信息"].addWidget(self.field("scheme_title", "方案名称", "默认方案"))
        self.page_layouts["方案信息"].addWidget(self.field("scheme_note", "备注"))
        self.form_layout.addStretch()
        scroll.setWidget(form)
        right_layout.addWidget(scroll, 1)
        self.action_bar = QFrame()
        self.action_bar.setObjectName("actionBar")
        actions_layout = QHBoxLayout(self.action_bar)
        actions_layout.setContentsMargins(16, 8, 16, 8)
        actions_layout.setSpacing(8)
        self.connection_dot = QLabel()
        self.connection_dot.setFixedSize(8, 8)
        actions_layout.addWidget(self.connection_dot)
        self.browser_state = label("", "connection")
        self.set_connection_status("浏览器未检查")
        self.browser_state.setWordWrap(True)
        actions_layout.addWidget(self.browser_state)
        actions_layout.addStretch()
        self.save_state = label("已保存", "saveStatus")
        self.save_state.setWordWrap(True)
        self.save_state.setToolTip("当前方案与共享设置的保存状态")
        actions_layout.addWidget(self.save_state)
        self.save_button = button("保存修改", self.save)
        actions_layout.addWidget(self.save_button)
        self.primary_button = button("运行迷宫周回", self.toggle_run, True)
        actions_layout.addWidget(self.primary_button)
        right_layout.addWidget(self.action_bar)
        self.build_runtime(self.page_layouts["运行"])
        logs = self.page_layouts["运行"]
        actions = QHBoxLayout()
        actions.addWidget(label("运行日志", "section"))
        actions.addStretch()
        actions.addWidget(button("复制日志", self.copy_log))
        actions.addWidget(button("清空日志", self.log.clear))
        logs.addLayout(actions)
        logs.addWidget(self.log, 1)
        self.active_function = TASKS[0]
        self.current = TASKS[0]
        self.show_page(self.current)

    def toggle_maximized(self):
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def showEvent(self, event):
        super().showEvent(event)
        if sys.platform == "win32" and QApplication.platformName() == "windows":
            from .window_frame import refresh_frame
            refresh_frame(self)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.WindowStateChange and hasattr(self, "maximize_button"):
            title = "还原" if self.isMaximized() else "最大化"
            icon = "\ue923" if self.isMaximized() else "\ue922"
            self.maximize_button.setText(icon)
            self.maximize_button.setAccessibleName(title)
            self.maximize_button.setToolTip(title)

    def nativeEvent(self, event_type, message):
        if sys.platform == "win32" and event_type == b"windows_generic_MSG":
            from .window_frame import caption_event
            result = caption_event(self, message)
            if result is not None:
                return result
        return super().nativeEvent(event_type, message)

    def build_presets(self):
        self.preset_panel = QWidget()
        self.preset_panel.setObjectName("presetPanel")
        row = QHBoxLayout(self.preset_panel)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self.scheme_tabs = QTabBar()
        self.scheme_tabs.setObjectName("schemes")
        self.scheme_tabs.setDrawBase(False)
        self.scheme_tabs.setExpanding(False)
        self.scheme_tabs.setTabsClosable(True)
        self.scheme_tabs.setUsesScrollButtons(True)
        self.scheme_tabs.currentChanged.connect(self.switch_scheme)
        self.scheme_tabs.tabCloseRequested.connect(self.close_scheme)
        row.addWidget(self.scheme_tabs, 1)

    def field(self, name, text, default="", choices=None, browse=None):
        box = QWidget()
        layout = column(box, spacing=8)
        layout.addWidget(label(text))
        row = QHBoxLayout()
        row.setSpacing(8)
        if name == "floor":
            entry = AreaChoice(lambda: self.get("maze_templates"))
        elif choices:
            entry = QComboBox()
            entry.addItems(choices)
            entry.setCurrentText(default)
        else:
            entry = QLineEdit(default)
        self.fields[name] = entry
        entry.ensurePolished()
        entry.setMinimumHeight(max(40, entry.fontMetrics().lineSpacing() + 16))
        row.addWidget(entry, 1)
        if browse:
            row.addWidget(button("选择", lambda: self.browse(name, browse)))
        layout.addLayout(row)
        return box

    def advanced(self, layout, title):
        separator = QFrame()
        separator.setFixedHeight(1)
        separator.setStyleSheet("background: #d6dfec; border: 0;")
        layout.addWidget(separator)
        toggle = QToolButton()
        toggle.setProperty("disclosure", True)
        toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        toggle.setText(title)
        toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        toggle.setArrowType(Qt.ArrowType.RightArrow)
        toggle.setCheckable(True)
        content = QWidget()
        content.setVisible(False)
        def expand(checked):
            content.setVisible(checked)
            toggle.setArrowType(Qt.ArrowType.DownArrow if checked else Qt.ArrowType.RightArrow)
        toggle.toggled.connect(expand)
        layout.addWidget(toggle)
        layout.addWidget(content)
        return column(content)

    def build_tasks(self):
        maze = self.page_layouts["迷宫周回"]
        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(self.field("rounds", "周回次数", "2"), 1)
        row.addWidget(self.field("mode", "启动方式", "自动进入", ("自动进入", "手动准备")), 1)
        row.addWidget(self.field("floor", "迷宫层数（可选）"), 1)
        self.fields["floor"].lineEdit().setPlaceholderText("留空使用当前层")
        maze.addLayout(row)
        self.resume_maze_button = button("继续迷宫探索", self.resume_maze)
        self.relic_task_button = button("完成遗物解锁任务（35层）", lambda: self.start("maze", unlock_relics=True))
        self.relic_task_button.setToolTip("优先 UNKNOWN / 事件，直到战斗同步与能量链接均解锁。Daily 买满后当天跳过购物；矿石不足仅跳过本轮。")
        actions = QHBoxLayout()
        actions.addWidget(self.resume_maze_button)
        actions.addWidget(self.relic_task_button)
        maze.addLayout(actions)
        maze.addWidget(label("先在助手浏览器打开进行中的迷宫，再点击继续。当前这一轮计入周回次数。", "muted"))
        tabs = ContentTabs()
        maze.addWidget(tabs)
        route = QWidget()
        route_layout = column(route, 20)
        tabs.addTab(route, "路线优先级")
        route_layout.addWidget(label("从上到下依次优先。选中类型后点上移或下移，排序保存到当前方案。", "muted"))
        self.orders["route_priority"] = OrderedOptions(DEFAULT_ROUTE_PRIORITY, (), icon_group="routes", order_only=True)
        route_layout.addWidget(self.orders["route_priority"])
        shop = QWidget()
        advanced = column(shop, 20)
        tabs.addTab(shop, "结算采购")
        advanced.addWidget(label("报告 II 先采购，再采购报告 I。按优先级购买到不可用后检查下一类。", "muted"))
        reports = ContentTabs()
        advanced.addWidget(reports)
        for report in ("ii", "i"):
            report_page = QWidget()
            report_layout = column(report_page, 12)
            reports.addTab(report_page, f"技能报告 {report.upper()}")
            picker = OrderedOptions(MATERIALS, MATERIALS, icon_group=report)
            picker.listbox.setIconSize(QSize(64, 64))
            picker.listbox.setViewMode(QListView.ViewMode.IconMode)
            picker.listbox.setResizeMode(QListView.ResizeMode.Adjust)
            picker.listbox.setMovement(QListView.Movement.Static)
            picker.listbox.setGridSize(QSize(140, 112))
            picker.listbox.setSpacing(6)
            self.orders[f"daily_{report}"] = picker
            feedback = label("", "muted")
            self.purchase_feedback[report] = feedback
            report_layout.addWidget(feedback)
            report_layout.addWidget(picker)
            picker.listbox.itemSelectionChanged.connect(lambda key=report: self.update_purchase(key))
            self.update_purchase(report)
        for category, title in (("equipment", "装备"), ("artifact", "圣遗物")):
            page = QWidget()
            layout = column(page, 20)
            reports.addTab(page, title)
            layout.addWidget(label("选择优先页签并调整顺序，未选页签随后按原顺序处理。", "muted"))
            picker = OrderedOptions(SHOP_TYPES, SHOP_TYPES, icon_group="types")
            self.orders[f"{category}_priority"] = picker
            layout.addWidget(picker)
        options = QWidget()
        tabs.addTab(options, "高级设置")
        advanced = column(options, 20)
        advanced.addWidget(self.field("maze_templates", "画面识别模板清单（留空自动发现）", browse="file"))
        training = self.page_layouts["模拟训练"]
        training.addWidget(label("选择属性并调整执行顺序。按 Ctrl 可多选或取消选择。", "muted"))
        self.orders["training"] = OrderedOptions(TYPES, TYPES)
        training.addWidget(self.orders["training"])
        options = self.advanced(training, "模板设置")
        options.addWidget(self.field("training_templates", "训练模板（留空使用默认模板）", browse="file"))
        progress = self.page_layouts["通用推图"]
        progress.addWidget(label("先在游戏中选好主线或活动节点。战斗会自动跳过，遇到剧情入口或战败时停止。", "muted"))
        options = self.advanced(progress, "模板设置")
        options.addWidget(self.field("progress_templates", "模板清单（空为内置模板）", browse="file"))

    def build_diagnostics(self):
        tabs = ContentTabs()
        self.page_layouts["诊断工具"].addWidget(tabs)
        for title in ("画布截图", "裁剪模板", "识别检查"):
            page = QWidget()
            layout = column(page, 8)
            tabs.addTab(page, title)
            if title == "画布截图":
                layout.addWidget(self.field("capture_out", "保存目录", "artifacts/gui-captures", browse="directory"))
                layout.addWidget(label("开始采集后，在运行栏点击「拍摄一帧」可连续保存截图。", "muted"))
                layout.addWidget(button("开始截图采集", lambda: self.start("capture"), True), 0, Qt.AlignmentFlag.AlignLeft)
                layout.addWidget(button("打开截图目录", lambda: self.open_path(self.get("capture_out"))), 0, Qt.AlignmentFlag.AlignLeft)
            elif title == "裁剪模板":
                layout.addWidget(self.field("crop_source", "1280×720 原图", browse="file"))
                layout.addWidget(self.field("crop_output", "输出 PNG", browse="save"))
                layout.addWidget(self.field("crop_rect", "X Y 宽 高", "0 0 100 100"))
                row = QHBoxLayout()
                row.addWidget(button("预览并框选", self.preview_crop))
                row.addWidget(button("保存裁剪模板", lambda: self.start("crop"), True))
                row.addStretch()
                layout.addLayout(row)
            else:
                layout.addWidget(self.field("check_templates", "迷宫模板清单", browse="file"))
                layout.addWidget(self.field("check_floor", "核对区域（可选）"))
                layout.addWidget(label("待检查图片（每行一个路径）"))
                self.check_images = QPlainTextEdit()
                self.check_images.setMaximumHeight(100)
                layout.addWidget(self.check_images)
                row = QHBoxLayout()
                row.addWidget(button("选择图片", self.choose_images))
                row.addWidget(button("开始识别检查", lambda: self.start("check"), True))
                row.addStretch()
                layout.addLayout(row)

    def build_settings(self):
        layout = self.page_layouts["设置"]
        layout.addWidget(self.field("game_version", "游戏版本", "FANZA（R18）", tuple(EDITION_LABELS)))
        layout.addWidget(label("切换后点击「打开游戏」进入对应版本。已有标签页会保留，任务只操作所选版本。", "muted"))
        layout.addWidget(self.field("profile", "专用浏览器数据目录", ".local/browser-profile", browse="directory"))
        layout.addWidget(self.field("browser", "浏览器", "chrome", ("chrome", "chromium")))
        layout.addWidget(self.field("failure_enabled", "暂停时保存截图", "开启", ("开启", "关闭")))
        layout.addWidget(self.field("failure_dir", "暂停截图目录", "artifacts/gui-paused", browse="directory"))
        layout.addWidget(label("语音续播与标签页静音", "section"))
        layout.addWidget(label("打开游戏时自动加载扩展，在游戏右下角或扩展弹窗控制。首次在专用窗口登录，以后复用登录状态。", "muted"))
        row = QHBoxLayout()
        row.addWidget(button("扩展说明", lambda: self.open_path(str(RESOURCES / "extension/README.md"))))
        row.addWidget(button("关闭助手浏览器", self.stop_browser))
        row.addStretch()
        layout.addLayout(row)
        layout.addWidget(button("保存当前配置", self.save), 0, Qt.AlignmentFlag.AlignLeft)

    def build_runtime(self, parent):
        panel = QFrame()
        panel.setObjectName("runtime")
        layout = column(panel, 24, 12)
        heading = QHBoxLayout()
        heading.addWidget(label("本次运行", "section"))
        heading.addStretch()
        layout.addLayout(heading)
        self.state = label("待开始")
        self.detail = label("选择任务并开始", "muted")
        self.run_summary = label("", "muted")
        self.run_summary.hide()
        layout.addWidget(self.state)
        layout.addWidget(self.detail)
        layout.addWidget(self.run_summary)
        self.prompt_panel = QWidget()
        prompts = column(self.prompt_panel, spacing=8)
        self.prompt_label = label("", "muted")
        prompts.addWidget(self.prompt_label)
        actions = QHBoxLayout()
        self.continue_button = button("已准备，继续", self.answer, True)
        self.end_capture = button("结束截图采集", lambda: self.answer("q"))
        actions.addWidget(self.continue_button)
        actions.addWidget(self.end_capture)
        actions.addStretch()
        prompts.addLayout(actions)
        layout.addWidget(self.prompt_panel)
        self.prompt_panel.hide()
        self.stop_button = button("停止任务", self.stop)
        self.stop_button.setEnabled(False)
        self.stop_button.hide()

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(1500)
        self.log.setMinimumHeight(320)
        self.log.setPlainText("等待启动")
        self.log.setStyleSheet("QPlainTextEdit { color: #5a6c85; font-size: 13px; }")
        parent.addWidget(panel)

    def show_page(self, name):
        if name == "日志":
            name = "运行"
        self.current = name
        artwork = {"迷宫周回": ("MAZE", "maze"), "模拟训练": ("TRAINING", "training"),
                   "通用推图": ("QUEST", "training"), "诊断工具": ("DIAGNOSTICS", "campus"),
                   "设置": ("SETTINGS", "campus"), "方案信息": ("PROFILE", "campus"),
                   "运行": ("OPERATION", "training")}
        self.banner.set_page(name, *artwork[name])
        self.banner.set_context(self.scheme_name if name not in ("运行", "设置") else name)
        descriptions = {"迷宫周回": "层数留空使用当前区域，填写后自动切换；沿用当前阵容", "模拟训练": "按选定顺序挑战各属性项目",
                        "通用推图": "推进当前主线或活动", "诊断工具": "采集画布、裁剪模板与检查识别",
                        "设置": "浏览器、诊断与扩展", "方案信息": "每个方案保存各功能的详细设置",
                        "运行": "任务状态、操作提示与实时日志"}
        self.subtitle.setText(descriptions[name])
        for key, page in self.pages.items():
            page.setVisible(key == name)
        for key, item in self.nav_buttons.items():
            item.setChecked(key == name)
        if name in TASKS[:3]:
            self.active_function = name
        busy = self.task or self.pending or (self.host and getattr(self.host, "stopping", False))
        self.primary_button.setText("停止任务" if busy else f"运行{self.active_function}")
        self.primary_button.setEnabled(True)
        self.scroll.verticalScrollBar().setValue(0)

    def get(self, name):
        widget = self.fields[name]
        return (widget.currentText() if isinstance(widget, QComboBox) else widget.text()).strip()

    def set_field(self, name, value):
        widget = self.fields[name]
        if isinstance(widget, QComboBox):
            widget.setCurrentText(value)
        else:
            widget.setText(value)

    def snapshot(self):
        return {"fields": {name: self.get(name) for name in self.fields},
                "orders": {name: picker.snapshot() for name, picker in self.orders.items()},
                "images": self.check_images.toPlainText(), "page": self.current}

    def restore(self, data):
        for name, value in data.get("fields", {}).items():
            if name in self.fields and isinstance(value, str):
                self.set_field(name, value)
        for name, value in data.get("orders", {}).items():
            if name in self.orders and isinstance(value, dict):
                self.orders[name].restore(value)
        self.check_images.setPlainText(data.get("images", ""))
        # Migrate the old named purchasing choices into direct report selections.
        for report in ("i", "ii"):
            old_plan = data.get("fields", {}).get(f"daily_{report}_mode")
            if old_plan in {"Smart 优先", "Cute 优先", "按游戏页面顺序"}:
                first = {"Smart 优先": "smart", "Cute 优先": "cute"}.get(old_plan)
                order = ([first] if first else []) + [value for value in MATERIALS if value != first]
                self.orders[f"daily_{report}"].restore({"order": order, "selected": order})
        for report in ("i", "ii"):
            self.update_purchase(report)
        page = "运行" if data.get("page") == "日志" else data.get("page")
        self.show_page(page if page in self.pages else TASKS[0])

    def load(self):
        try:
            if CONFIG.is_file():
                data = json.loads(CONFIG.read_text(encoding="utf-8"))
                if data.get("version") != 1 or not isinstance(data.get("presets", {}), dict):
                    raise ValueError("配置版本或预设格式无效")
                self.presets = data.get("presets", {})
                self.scheme_drafts = data.get("drafts", {})
                self.restoring = True
                self.scheme_name = data.get("active_scheme", "默认方案")
                self.restore(data.get("current", {}))
                self.set_field("scheme_title", self.scheme_name)
                opened = data.get("open_schemes")
                if isinstance(opened, list):
                    self.replace_tabs([n for n in opened if isinstance(n, str) and n in self.presets],
                                      self.scheme_name)
                self.refresh_presets()
                self.restoring = False
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            self.append_log(f"配置读取失败，使用默认值：{exc}")

    def save(self):
        try:
            name = self.get("scheme_title") or self.scheme_name
            if name != self.scheme_name and name in self.presets:
                raise OSError("方案名称已存在")
            presets = {k: v for k, v in self.presets.items() if k != self.scheme_name}
            presets[name] = self.scheme_snapshot()
            drafts = {k: v for k, v in self.scheme_drafts.items() if k != self.scheme_name}
            CONFIG.parent.mkdir(parents=True, exist_ok=True)
            temporary = CONFIG.with_suffix(".tmp")
            temporary.write_text(json.dumps({"version": 1, "current": self.snapshot(), "presets": presets,
                                            "active_scheme": name, "drafts": drafts,
                                            "open_schemes": [name if n == self.scheme_name else n
                                                             for n in self.open_schemes()]},
                                            ensure_ascii=False, indent=2), encoding="utf-8")
            temporary.replace(CONFIG)
            self.presets, self.scheme_drafts, self.scheme_name = presets, drafts, name
            index = self.scheme_tabs.currentIndex()
            if index >= 0:
                self.scheme_tabs.setTabText(index, name)
                self.scheme_tabs.setTabData(index, name)
            self.save_state.setText("已保存")
            if self.current not in ("运行", "设置"):
                self.banner.set_context(name)
            for report in ("i", "ii"):
                self.update_purchase(report, saved=True)
            return True
        except OSError as exc:
            self.error("保存配置失败", exc)
            return False

    def connect_changes(self):
        for widget in self.fields.values():
            signal = widget.currentTextChanged if isinstance(widget, QComboBox) else widget.textChanged
            signal.connect(self.mark_changed)
        self.fields["profile"].textChanged.connect(self.browser_settings_changed)
        self.fields["browser"].currentTextChanged.connect(self.browser_settings_changed)
        self.fields["game_version"].currentTextChanged.connect(self.browser_settings_changed)
        for picker in self.orders.values():
            picker.listbox.itemSelectionChanged.connect(self.mark_changed)
            picker.listbox.model().rowsInserted.connect(self.mark_changed)
        self.check_images.textChanged.connect(self.mark_changed)

    def update_purchase(self, report, saved=False):
        selected = self.orders[f"daily_{report}"].snapshot()["selected"]
        status = "已保存" if saved else "当前选择"
        if selected:
            text = f"{status}：优先采购 " + " → ".join(LABELS[value] for value in selected)
            text += "。其他类型随后按游戏页面顺序检查。"
        else:
            text = "请至少选择一种优先采购的技能报告。"
        text += "\n点击图标选择，Ctrl 点击可多选或取消；上移、下移调整顺序。"
        self.purchase_feedback[report].setText(text)

    def mark_changed(self, *args):
        if self.restoring:
            return
        self.save_state.setText("有未保存的修改")
        index = self.scheme_tabs.currentIndex()
        if index >= 0:
            self.scheme_tabs.setTabText(index, self.scheme_name + " ●")

    def scheme_snapshot(self):
        data = self.snapshot()
        data["fields"] = {k: v for k, v in data["fields"].items() if k not in GLOBAL_FIELDS}
        return data

    def refresh_presets(self):
        if self.scheme_name not in self.presets:
            self.presets[self.scheme_name] = self.scheme_snapshot()
        self.scheme_tabs.blockSignals(True)
        if self.scheme_tabs.count() == 0:
            for name in self.presets:
                self.scheme_tabs.addTab(name)
                self.scheme_tabs.setTabData(self.scheme_tabs.count() - 1, name)
        for index in range(self.scheme_tabs.count()):
            name = self.scheme_tabs.tabData(index)
            draft = self.scheme_drafts.get(name)
            changed = draft is not None and self.scheme_modified(name, draft)
            self.scheme_tabs.setTabText(index, name + (" ●" if changed else ""))
            if name == self.scheme_name:
                self.scheme_tabs.setCurrentIndex(index)
        self.scheme_tabs.blockSignals(False)

    def scheme_modified(self, name, data):
        saved = self.presets[name]
        return any(data.get(key) != saved.get(key) for key in ("fields", "orders", "images"))

    def open_schemes(self):
        return [self.scheme_tabs.tabData(i) for i in range(self.scheme_tabs.count())]

    def replace_tabs(self, names, active):
        self.scheme_tabs.blockSignals(True)
        while self.scheme_tabs.count():
            self.scheme_tabs.removeTab(0)
        for name in dict.fromkeys([*names, active]):
            index = self.scheme_tabs.addTab(name)
            self.scheme_tabs.setTabData(index, name)
            if name == active:
                self.scheme_tabs.setCurrentIndex(index)
        self.scheme_tabs.blockSignals(False)

    def switch_scheme(self, index):
        if index < 0 or self.restoring:
            return
        name = self.scheme_tabs.tabData(index)
        if name == self.scheme_name:
            return
        self.scheme_drafts[self.scheme_name] = self.scheme_snapshot()
        self.scheme_name = name
        self.restoring = True
        data = self.scheme_drafts.get(name, self.presets[name])
        fields = {**self.default_scheme["fields"], **data.get("fields", {})}
        fields = {k: v for k, v in fields.items() if k not in GLOBAL_FIELDS}
        orders = {**self.default_scheme["orders"], **data.get("orders", {})}
        self.restore({**self.default_scheme, **data, "fields": fields, "orders": orders})
        if "scheme_title" not in data.get("fields", {}):
            self.set_field("scheme_title", name)
        self.restoring = False
        self.save_state.setText("有未保存的修改" if self.scheme_modified(name, data) else "已保存")

    def new_scheme(self):
        name, accepted = QInputDialog.getText(self, "新建方案", "方案名称")
        name = name.strip()
        if not accepted or not name:
            return
        if name in self.presets:
            self.error("名称已存在", "请使用其他名称，或在方案管理中打开已有方案。")
            return
        data = self.scheme_snapshot()
        data["fields"]["scheme_title"] = name
        data["fields"]["scheme_note"] = ""
        data["page"] = "方案信息"
        drafts = {**self.scheme_drafts, self.scheme_name: self.scheme_snapshot()}
        current = {**data, "fields": {**self.snapshot()["fields"], **data["fields"]}}
        return self.apply_scheme_management({**self.presets, name: data}, drafts, name, current)

    def open_scheme(self, name):
        for index in range(self.scheme_tabs.count()):
            if self.scheme_tabs.tabData(index) == name:
                self.scheme_tabs.setCurrentIndex(index)
                return
        self.scheme_tabs.blockSignals(True)
        index = self.scheme_tabs.addTab(name)
        self.scheme_tabs.setTabData(index, name)
        self.scheme_tabs.blockSignals(False)
        self.scheme_tabs.setCurrentIndex(index)
        self.switch_scheme(index)

    def manage_schemes(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("方案管理")
        dialog.resize(620, 500)
        layout = column(dialog, 24)
        banner = SceneHeader(self.art)
        banner.set_page("方案管理", "PROFILES", "campus")
        banner.set_context("全部方案")
        layout.addWidget(banner)
        layout.addWidget(label("每套方案分别保存迷宫、模拟训练和通用推图的配置。", "muted"))
        listing = QListWidget()
        listing.setWordWrap(True)
        listing.setSpacing(4)
        layout.addWidget(listing, 1)
        def refresh():
            listing.clear()
            for name in self.presets:
                title = name + (" · 当前" if name == self.scheme_name else "")
                item = QListWidgetItem(title + "\n" + self.scheme_summary(name), listing)
                item.setToolTip(item.text())
                item.setData(Qt.ItemDataRole.UserRole, name)
                if name == self.scheme_name:
                    listing.setCurrentItem(item)
        def selected():
            return listing.currentItem().data(Qt.ItemDataRole.UserRole) if listing.currentItem() else None
        def open_selected():
            if selected():
                self.open_scheme(selected())
                dialog.accept()
        def rename_selected():
            name = selected()
            if name:
                value, accepted = QInputDialog.getText(dialog, "重命名方案", "新名称", text=name)
                if accepted and self.rename_scheme(name, value.strip()):
                    refresh()
        def delete_selected():
            if selected() and self.delete_scheme(selected()):
                refresh()
        row = QHBoxLayout()
        def create():
            if self.new_scheme():
                dialog.accept()
        row.addWidget(button("基于当前方案新建", create))
        row.addWidget(button("重命名", rename_selected))
        row.addWidget(button("删除方案", delete_selected))
        row.addStretch()
        layout.addLayout(row)
        footer = QHBoxLayout()
        footer.addStretch()
        footer.addWidget(button("关闭", dialog.reject))
        footer.addWidget(button("打开所选方案", open_selected, True))
        layout.addLayout(footer)
        listing.itemDoubleClicked.connect(lambda _: open_selected())
        refresh()
        dialog.exec()

    def scheme_summary(self, name):
        data = (self.scheme_snapshot() if name == self.scheme_name
                else self.scheme_drafts.get(name, self.presets[name]))
        fields = {**self.default_scheme["fields"], **data.get("fields", {})}
        training = data.get("orders", {}).get("training", {})
        selected = training.get("selected", TYPES)
        order = dict.fromkeys([*training.get("order", []), *TYPES])
        types = " → ".join(LABELS[t] for t in order if t in TYPES and t in selected)
        return f"迷宫 {fields['rounds']} 轮 · {fields['mode']}　｜　训练 {types or '未选择'}"

    def apply_scheme_management(self, presets, drafts, active, current, renamed=None):
        """Persist first so a failed rename/delete cannot discard an in-memory scheme."""
        names = [(renamed or {}).get(name, name) for name in self.open_schemes()]
        opened = list(dict.fromkeys([*(name for name in names if name in presets), active]))
        try:
            CONFIG.parent.mkdir(parents=True, exist_ok=True)
            temporary = CONFIG.with_suffix(".tmp")
            temporary.write_text(json.dumps({"version": 1, "current": current, "presets": presets,
                                            "active_scheme": active, "drafts": drafts, "open_schemes": opened},
                                            ensure_ascii=False, indent=2), encoding="utf-8")
            temporary.replace(CONFIG)
        except OSError as exc:
            self.error("方案管理保存失败", exc)
            return False
        self.restoring = True
        self.presets, self.scheme_drafts, self.scheme_name = presets, drafts, active
        self.restore(current)
        self.replace_tabs(opened, active)
        self.refresh_presets()
        self.restoring = False
        self.save_state.setText("有未保存的修改" if self.scheme_modified(active, self.scheme_snapshot()) else "已保存")
        return True

    def rename_scheme(self, name, new_name):
        if self.task or self.pending:
            return False
        if not new_name or (new_name != name and new_name in self.presets):
            self.error("无法重命名", "名称不能为空，也不能与已有方案重复。")
            return False
        if name not in self.presets:
            return False
        presets = json.loads(json.dumps(self.presets))
        drafts = json.loads(json.dumps(self.scheme_drafts))
        current = self.snapshot()
        drafts[self.scheme_name] = self.scheme_snapshot()
        presets[new_name] = presets.pop(name)
        presets[new_name].setdefault("fields", {})["scheme_title"] = new_name
        if name in drafts:
            drafts[new_name] = drafts.pop(name)
            drafts[new_name].setdefault("fields", {})["scheme_title"] = new_name
        active = new_name if self.scheme_name == name else self.scheme_name
        if active == new_name:
            current["fields"]["scheme_title"] = new_name
        return self.apply_scheme_management(presets, drafts, active, current, {name: new_name})

    def delete_scheme(self, name):
        if self.task or self.pending or name not in self.presets:
            return False
        if len(self.presets) == 1:
            self.error("无法删除", "请至少保留一个方案。可以先新建方案，再删除此方案。")
            return False
        if not self.confirm("删除方案", f"删除「{name}」及其未保存的草稿？此操作不能撤销。"):
            return False
        presets = {k: v for k, v in self.presets.items() if k != name}
        drafts = dict(self.scheme_drafts)
        drafts[self.scheme_name] = self.scheme_snapshot()
        drafts.pop(name, None)
        active = next(iter(presets)) if self.scheme_name == name else self.scheme_name
        current = self.snapshot()
        if self.scheme_name == name:
            data = drafts.get(active, presets[active])
            global_fields = {k: v for k, v in current["fields"].items() if k in GLOBAL_FIELDS}
            current = {**self.default_scheme, **data,
                       "fields": {**self.default_scheme["fields"], **data.get("fields", {}), **global_fields}}
            current["fields"]["scheme_title"] = active
        return self.apply_scheme_management(presets, drafts, active, current)

    def close_scheme(self, index):
        if self.task or self.pending:
            return
        if self.scheme_tabs.count() == 1:
            self.save_state.setText("至少保留一个标签，可从方案管理切换")
            return
        self.scheme_drafts[self.scheme_name] = self.scheme_snapshot()
        self.scheme_tabs.removeTab(index)

    def toggle_run(self):
        if self.task or self.pending or (self.host and getattr(self.host, "stopping", False)):
            self.stop()
        else:
            self.start_current()

    def browse(self, name, kind):
        if kind == "directory":
            path = QFileDialog.getExistingDirectory(self, "选择目录")
        elif kind == "save":
            path, _ = QFileDialog.getSaveFileName(self, "保存 PNG", "", "PNG (*.png)")
        else:
            path, _ = QFileDialog.getOpenFileName(self, "选择文件")
        if path:
            self.set_field(name, path)

    def choose_images(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "选择截图", "", "PNG (*.png)")
        if paths:
            self.check_images.setPlainText("\n".join(paths))

    def error(self, title, text):
        QMessageBox.critical(self, title, str(text))

    def confirm(self, title, text):
        return QMessageBox.question(self, title, text) == QMessageBox.StandardButton.Yes

    def open_path(self, path):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        target = Path(path).resolve()
        if not target.exists() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(target))):
            self.error("无法打开", "文件或目录不存在，或系统无法打开它")

    def preview_crop(self):
        pixmap = QPixmap(self.get("crop_source"))
        if pixmap.isNull() or (pixmap.width(), pixmap.height()) != (1280, 720):
            self.error("无法预览", "请选择助手采集的 1280×720 PNG 图片")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("拖动框选裁剪区域")
        layout = column(dialog, 16)
        canvas = CropPreview(pixmap)
        canvas.selected.connect(lambda value: self.set_field("crop_rect", value))
        layout.addWidget(canvas)
        layout.addWidget(button("确认区域", dialog.accept, True), 0, Qt.AlignmentFlag.AlignRight)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.show()

    def common_args(self):
        if not self.get("profile"):
            raise ValueError("请选择专用浏览器数据目录")
        current_profile = str(Path(self.get("profile")).resolve()), self.get("browser"), self.get("game_version")
        if self.host_ready and self.host_profile != current_profile:
            self.host_ready = False
            self.host_profile = None
        return ["--profile", self.get("profile"), "--browser", self.get("browser"),
                "--game-version", EDITION_LABELS[self.get("game_version")]]

    def command(self, task, *, resume_maze=False, unlock_relics=False):
        args = [task]
        if task in {"maze", "training", "progress", "capture"}:
            args += self.common_args()
        if task == "maze":
            number = 1 if unlock_relics else int(self.get("rounds"))
            if number < 1:
                raise ValueError("周回次数必须大于零")
            args += ["--rounds", str(number)]
            args += ["--route-priority", *self.orders["route_priority"].snapshot()["order"]]
            mode = "自动进入" if unlock_relics else ("接管当前探索" if resume_maze else self.get("mode"))
            if mode != "手动准备":
                args += ["--auto-enter" if mode == "自动进入" else "--resume"]
            if unlock_relics:
                args += ["--unlock-relics", "--floor", "35"]
            elif self.get("floor"):
                from .floors import floor_number
                args += ["--floor", str(floor_number(self.get("floor")))]
            for report in ("i", "ii"):
                values = self.orders[f"daily_{report}"].snapshot()["selected"]
                if not values:
                    raise ValueError("请至少选择一种优先采购的技能报告")
                args += [f"--daily-{report}-priority", *values]
            for category in ("equipment", "artifact"):
                values = self.orders[f"{category}_priority"].snapshot()["selected"]
                if values:
                    args += [f"--{category}-priority", *values]
        if task == "training":
            values = self.orders["training"].snapshot()["selected"]
            if not values:
                raise ValueError("请至少选择一种训练属性")
            args += ["--types", *values]
        if task in {"maze", "training", "progress"}:
            if self.get(f"{task}_templates"):
                args += ["--templates", self.get(f"{task}_templates")]
            if self.get("failure_enabled") == "开启":
                from uuid import uuid4
                args += ["--failure-image", str(Path(self.get("failure_dir")) / f"{task}-{uuid4().hex[:12]}.png")]
        if task == "capture":
            if not self.get("capture_out"):
                raise ValueError("请选择截图目录")
            args += ["--out", self.get("capture_out")]
        if task == "crop":
            rectangle = [int(value) for value in self.get("crop_rect").split()]
            if len(rectangle) != 4:
                raise ValueError("裁剪区域须为 X Y 宽 高")
            if not self.get("crop_source") or not self.get("crop_output"):
                raise ValueError("请选择原图和输出文件")
            args += [self.get("crop_source"), self.get("crop_output"), *map(str, rectangle)]
        if task == "check":
            images = self.check_images.toPlainText().strip().splitlines()
            if not self.get("check_templates") or not images:
                raise ValueError("请选择模板清单和图片")
            args += ["--templates", self.get("check_templates")]
            if self.get("check_floor"):
                args += ["--floor", self.get("check_floor")]
            args += images
        return args

    def open_game(self):
        if self.host:
            return
        try:
            common = self.common_args()
            if not self.save():
                self.pending = None
                return
            self.host = Worker(["browser", *common], self.queue, "browser")
            self.host_profile = str(Path(self.get("profile")).resolve()), self.get("browser"), self.get("game_version")
            self.host_ready = False
            self.set_connection_status("浏览器启动中")
        except (ValueError, OSError) as exc:
            self.pending = None
            self.state.setText("启动失败")
            self.set_busy(False)
            self.error("打开游戏失败", exc)

    def inspect(self):
        if self.task or self.pending:
            self.error("任务运行中", "请先停止当前任务，再检查连接。")
            return
        try:
            self.common_args()
            self.set_connection_status("正在检查连接")
            self.inspect_background()
            if self.monitor and not getattr(self.monitor, "stopping", False):
                self.monitor.send("refresh")
        except (ValueError, OSError) as exc:
            self.error("检查失败", exc)

    def browser_settings_changed(self):
        self.host_ready = False
        self.host_profile = None
        self.set_connection_status("浏览器待检查" if self.get("profile") else "未选择浏览器目录")
        if self.monitor and not getattr(self.monitor, "stopping", False):
            self.monitor.send("cancel")
            self.monitor.stopping = True

    def inspect_background(self):
        if self.closing or not self.get("profile"):
            return
        current = str(Path(self.get("profile")).resolve()), self.get("browser"), self.get("game_version")
        if self.monitor:
            if self.monitor_profile != current and not getattr(self.monitor, "stopping", False):
                self.monitor.send("cancel")
                self.monitor.stopping = True
            return
        try:
            self.monitor_profile = current
            self.monitor = Worker(["monitor", self.get("profile"), EDITION_LABELS[self.get("game_version")]], self.queue, "monitor")
        except OSError:
            self.set_connection_status("状态检查暂不可用")

    def set_connection_status(self, text, state="pending"):
        colors = {"pending": "#758398", "connected": "#16804a", "disconnected": "#bf3945"}
        self.connection_dot.setStyleSheet(f"background-color: {colors[state]}; border-radius: 4px;")
        self.browser_state.setText(text)

    def update_browser_status(self, ready):
        self.host_ready = True
        self.host_profile = str(Path(self.get("profile")).resolve()), self.get("browser"), self.get("game_version")
        self.set_connection_status("游戏已连接" if ready else "浏览器已连接 · 等待游戏",
                                   "connected" if ready else "disconnected")

    def resume_maze(self):
        if self.task or self.pending or (self.host and getattr(self.host, "stopping", False)):
            return
        self.start("maze", resume_maze=True)

    def start_current(self):
        name = {"迷宫周回": "maze", "模拟训练": "training", "通用推图": "progress"}.get(self.active_function)
        if name:
            self.start(name)

    def start(self, task, *, resume_maze=False, unlock_relics=False):
        if self.task or self.pending or (self.host and getattr(self.host, "stopping", False)):
            self.error("任务运行中", "请先停止当前任务。")
            return
        try:
            args = self.command(task, resume_maze=resume_maze, unlock_relics=unlock_relics)
            if not self.save():
                return
            description = self.scheme_name
            if task == "maze":
                mode = "继续迷宫探索" if resume_maze else self.get("mode")
                description += (" · 第35区域 · 完成两项遗物解锁任务" if unlock_relics else f" · {self.get('rounds')} 轮 · {mode}")
                for tier in ("ii", "i"):
                    keys = self.orders[f"daily_{tier}"].snapshot()["selected"]
                    description += f"\n报告 {tier.upper()}　" + " → ".join(LABELS[k] for k in keys)
            elif task == "training":
                keys = self.orders["training"].snapshot()["selected"]
                description += " · " + " → ".join(LABELS[k] for k in keys)
            self.run_summary.setText(description)
            self.run_summary.show()
            if task in {"maze", "training", "progress", "capture"} and not self.host_ready:
                self.pending = args
                self.state.setText("等待助手浏览器")
                self.set_busy(True)
                self.open_game()
            else:
                self.start_worker(args)
        except (ValueError, OSError) as exc:
            self.error("无法开始", exc)

    def start_worker(self, args):
        try:
            self.task = Worker(args, self.queue, "task")
            self.state.setText("运行中")
            self.detail.setText({"maze": "迷宫周回", "training": "模拟训练", "progress": "通用推图",
                                 "crop": "保存裁剪模板", "check": "识别检查", "capture": "画布截图"}.get(args[0], args[0]))
            self.set_busy(True)
            self.append_log(f"开始 {args[0]}")
            self.show_page("运行")
        except OSError as exc:
            self.state.setText("启动失败")
            self.set_busy(False)
            self.error("启动失败", exc)

    def set_busy(self, busy):
        self.resume_maze_button.setEnabled(not busy)
        self.relic_task_button.setEnabled(not busy)
        self.primary_button.setText("停止任务" if busy else f"运行{self.active_function}")
        self.scheme_tabs.setEnabled(not busy)
        self.preset_panel.setEnabled(not busy)
        self.manage_button.setEnabled(not busy)
        self.stop_button.setEnabled(busy)

    def stop(self):
        had_pending = self.pending is not None
        self.pending = None
        worker = self.task or (self.host if had_pending or getattr(self.host, "stopping", False) else None)
        self.prompt_worker = None
        self.prompt_panel.hide()
        if worker:
            self.state.setText("正在停止")
            self.detail.setText("正在取消任务，未响应时将在 3 秒后结束执行进程")
            worker.send("cancel")
        else:
            self.state.setText("已取消")
            self.set_busy(False)

    def stop_browser(self):
        if self.task or self.pending:
            self.error("任务运行中", "请先停止当前任务。")
            return
        try:
            self.task = Worker(["close-browser", self.get("profile")], self.queue, "task")
            self.set_busy(True)
            self.set_connection_status("正在关闭浏览器")
        except OSError as exc:
            self.error("关闭失败", exc)

    def answer(self, value=""):
        if self.prompt_worker:
            self.prompt_worker.send("answer", value=value)
            self.prompt_worker = None
            self.prompt_panel.hide()
            self.state.setText("运行中")

    def append_log(self, text):
        self.log.appendPlainText(timestamp_lines(text))
        scrollbar = self.log.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())

    def copy_log(self):
        QApplication.clipboard().setText(self.log.toPlainText())

    def show_prompt(self, worker, text):
        self.prompt_worker = worker
        capture = "capture>" in text
        if capture:
            description = "点击「拍摄一帧」保存当前游戏画布，或结束采集。"
        elif "active maze run" in text:
            description = "请在助手窗口打开进行中的迷宫，再点继续。本轮计入目标周回次数。"
        elif "maze entrance" in text:
            description = "请在助手窗口进入迷宫入口或出战准备页，再点继续。"
        else:
            description = "请在助手窗口完成登录并等待游戏画面出现，再点继续。"
        self.prompt_label.setText(description)
        self.continue_button.setText("拍摄一帧" if capture else "已准备，继续")
        self.end_capture.setVisible(capture)
        self.show_page("运行")
        self.prompt_panel.show()
        self.state.setText("等待操作")
        self.detail.setText("完成准备后继续")

    def poll(self):
        try:
            while True:
                worker, event = self.queue.get_nowait()
                kind = event.get("type")
                if getattr(worker, "stopping", False) and kind in {"prompt", "task_status", "browser_status", "browser_ready"}:
                    continue
                if worker.role == "monitor":
                    if worker is not self.monitor:
                        continue
                    current = str(Path(self.get("profile")).resolve()), self.get("browser"), self.get("game_version")
                    if self.monitor_profile == current:
                        if kind == "browser_status":
                            self.update_browser_status(event["ready"])
                        elif kind == "exited" and event["code"] != 0 and not self.closing:
                            self.host_ready = False
                            self.host_profile = None
                            self.set_connection_status("浏览器未连接", "disconnected")
                    if kind == "exited":
                        self.monitor = None
                    continue
                if kind == "log":
                    self.append_log(event["text"])
                elif kind == "task_status" and worker is self.task and not getattr(worker, "stopping", False):
                    self.detail.setText(event["text"])
                elif kind == "browser_status":
                    self.update_browser_status(event["ready"])
                    if worker is self.task:
                        self.detail.setText("游戏已连接" if event["ready"] else "等待游戏加载")
                elif kind == "browser_ready":
                    if not self.host_ready:
                        self.set_connection_status("浏览器已连接 · 等待游戏")
                    self.host_ready = True
                    if self.pending and not self.closing:
                        args, self.pending = self.pending, None
                        self.start_worker(args)
                elif kind == "prompt":
                    self.show_prompt(worker, event["text"])
                elif kind == "finished":
                    worker.result = event
                    self.append_log("结束 · " + ("已停止" if event["cancelled"] else "成功" if event["code"] == 0 else "需处理"))
                elif kind == "exited":
                    if worker is self.host:
                        self.host = None
                        if getattr(worker, "stopping", False) and not self.task:
                            self.state.setText("已取消")
                            self.detail.setText("启动等待已取消。游戏浏览器保留。")
                            self.set_busy(False)
                        if event["code"] != 0:
                            self.host_ready = False
                            self.host_profile = None
                            if getattr(worker, "stopping", False):
                                self.set_connection_status("启动等待已取消")
                            else:
                                self.set_connection_status("浏览器启动失败", "disconnected")
                        if self.pending and event["code"] != 0:
                            self.pending = None
                            self.state.setText("浏览器启动失败")
                            self.set_busy(False)
                    if worker is self.task:
                        self.task = None
                        result = getattr(worker, "result", {})
                        self.state.setText("已停止" if result.get("cancelled") else "已完成" if event["code"] == 0 else "需处理")
                        if result.get("cancelled"):
                            self.detail.setText("任务已停止，可以重新启动。游戏浏览器保留。")
                        if getattr(worker, "forced", False):
                            self.host_ready = False
                            self.host_profile = None
                            self.set_connection_status("任务已停止 · 待检查浏览器")
                            if self.monitor:
                                self.monitor.send("cancel")
                        self.set_busy(False)
                        if worker.operation == "inspect" and event["code"] != 0:
                            self.host_ready = False
                            self.set_connection_status("连接检查失败", "disconnected")
                        if worker.operation == "close-browser" and event["code"] == 0:
                            self.host_ready = False
                            self.host_profile = None
                            self.set_connection_status("浏览器已关闭", "disconnected")
                    if worker is self.prompt_worker:
                        self.prompt_worker = None
                        self.prompt_panel.hide()
        except Empty:
            pass
        if self.closing and not self.task and not self.host and not self.monitor:
            self.close()

    def closeEvent(self, event):
        if self.closing:
            if self.task or self.host or self.monitor:
                event.ignore()
            else:
                self.timer.stop()
                event.accept()
            return
        if self.task or self.host or self.pending:
            if not self.confirm("退出助手", "停止当前任务并退出界面？游戏浏览器将保留。"):
                event.ignore()
                return
        if not self.save():
            event.ignore()
            return
        self.closing = True
        if self.exit_guard is not None:
            self.exit_guard.arm()
        self.monitor_timer.stop()
        self.stop()
        if self.host:
            self.host.send("cancel")
        if self.monitor:
            self.monitor.send("cancel")
        if self.task or self.host or self.monitor:
            self.state.setText("正在退出")
            QTimer.singleShot((CANCEL_GRACE_SECONDS + 1) * 1000, self.force_close)
            event.ignore()
        else:
            self.timer.stop()
            event.accept()

    def force_close(self):
        if not self.closing:
            return
        for name in ("task", "host", "monitor"):
            worker = getattr(self, name)
            if worker:
                worker.send("cancel")
                worker.force_stop()
                if worker.process.poll() is not None:
                    setattr(self, name, None)
        if self.task or self.host or self.monitor:
            QTimer.singleShot(100, self.force_close)
        else:
            self.close()


def main():
    os.chdir(ROOT)
    if sys.platform == "win32":
        from ctypes import windll
        windll.shell32.SetCurrentProcessExplicitAppUserModelID("MuvLuv.GirlsGarden.WebAssistant")
    application = QApplication(sys.argv)
    application.setWindowIcon(QIcon(str(RESOURCES / "muvluv_assistant/assets/gui/meru.ico")))
    application.setStyle("Fusion")
    application.setStyleSheet(STYLES)
    window = AssistantApp()
    window.art.load()
    window.exit_guard = GuiExitGuard()
    window.show()
    application.aboutToQuit.connect(window.exit_guard.arm)
    application.aboutToQuit.connect(Worker.shutdown_all)
    try:
        return application.exec()
    finally:
        Worker.shutdown_all()


if __name__ == "__main__":
    raise SystemExit(main())
