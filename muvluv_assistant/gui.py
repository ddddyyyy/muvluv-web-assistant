"""Qt desktop launcher, using the existing CLI through a structured worker."""

import json
import os
from pathlib import Path
from queue import Empty, Queue
import subprocess
import sys
from threading import Thread

from PySide6.QtCore import Qt, QTimer, QRect, Signal
from PySide6.QtGui import QPixmap, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QFrame, QLabel, QPushButton, QLineEdit,
    QComboBox, QVBoxLayout, QHBoxLayout, QScrollArea,
    QListWidget, QListWidgetItem, QAbstractItemView, QPlainTextEdit, QFileDialog, QSizePolicy,
    QMessageBox, QInputDialog, QTabWidget, QDialog, QToolButton,
)

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / ".local/gui.json"
TASKS = ("迷宫周回", "模拟训练", "通用推图", "诊断工具", "设置")
MATERIALS = ("aggressive", "smart", "shy", "cute", "comical", "clever")
TYPES = ("all", "aggressive", "smart", "shy", "cute")
LABELS = {"all": "全属性", "aggressive": "Aggressive", "smart": "Smart", "shy": "Shy",
          "cute": "Cute", "comical": "Comical", "clever": "Clever"}

STYLES = """
QWidget { font-family: "Microsoft YaHei UI"; font-size: 14px; color: #202b3c; background: white; }
QMainWindow { background: white; }
QFrame#header { border-bottom: 1px solid #d7dfec; }
QWidget#sidebar { background: #edf2f8; border-right: 1px solid #e5eaf2; }
QLabel { background: transparent; }
QLabel#brand { font-size: 14px; font-weight: 600; }
QLabel#title { font-size: 23px; font-weight: 700; }
QLabel#section { font-size: 15px; font-weight: 600; }
QLabel#muted { color: #5a6c85; }
QLabel#connection { color: #4e6380; font-size: 13px; }
QPushButton { min-height: 36px; padding: 0 14px; border: 1px solid #d8dfeb;
              border-radius: 6px; background: white; }
QPushButton:hover { background: #f3f2fc; border-color: #bcb4ed; }
QPushButton:pressed { background: #e9e5fb; }
QPushButton:focus { border-color: #7663d4; }
QPushButton:disabled { color: #97a1b0; border-color: #e4e9f1; background: #fafbfe; }
QPushButton[primary="true"] { background: #5040aa; border-color: #5040aa; color: white; font-weight: 500; }
QPushButton[primary="true"]:hover { background: #443594; }
QPushButton[primary="true"]:disabled { background: #c8c2e5; border-color: #c8c2e5; }
QPushButton[nav="true"] { text-align: left; border: 0; border-radius: 6px;
                         background: transparent; color: #20314b; padding: 0 12px; }
QPushButton[nav="true"]:hover { background: #e5e9f5; }
QPushButton[nav="true"]:checked { background: #ded8ff; color: #3a287f; }
QPushButton[quiet="true"] { border: 0; color: #5c6780; padding: 0 8px; }
QLineEdit, QComboBox { min-height: 36px; border: 1px solid #d4ddec;
                       border-radius: 6px; padding: 0 10px; background: white; selection-background-color: #ded8ff; }
QLineEdit:focus, QComboBox:focus { border-color: #8170ca; }
QComboBox::drop-down { border: 0; width: 24px; }
QComboBox::down-arrow { image: url("$CHEVRON"); width: 10px; height: 6px; }
QComboBox QAbstractItemView { background: white; selection-background-color: #ded8ff; selection-color: #302456; }
QListWidget, QPlainTextEdit { border: 1px solid #e0e6f0; border-radius: 6px;
                            background: white; padding: 6px; selection-background-color: #ded8ff; }
QListWidget::item { min-height: 26px; padding: 0 6px; border-radius: 3px; }
QListWidget::item:selected { background: #e5dfff; color: #382779; }
QToolButton { border: 0; min-height: 28px; text-align: left; }
QFrame#runtime { border-top: 1px solid #d6dfec; }
QScrollArea { border: 0; }
QScrollBar:vertical { background: #f3f5fa; width: 8px; margin: 0; }
QScrollBar::handle:vertical { background: #cdd5e3; border-radius: 4px; min-height: 24px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QTabWidget::pane { border: 0; border-top: 1px solid #dce3ef; }
QTabBar::tab { padding: 8px 14px; color: #5a6c85; border-bottom: 2px solid transparent; }
QTabBar::tab:selected { color: #5040aa; border-bottom: 2px solid #6550bb; }
""".replace("$CHEVRON", (Path(__file__).parent / "assets/gui/chevron.svg").as_posix())


class Worker:
    def __init__(self, args, queue, role):
        self.role = role
        self.operation = args[0]
        interpreter = Path(sys.executable)
        if interpreter.name.casefold() == "pythonw.exe":
            interpreter = interpreter.with_name("python.exe")
        self.process = subprocess.Popen(
            [str(interpreter), "-u", "-m", "muvluv_assistant.gui_worker", *args],
            cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            encoding="utf-8", errors="replace", bufsize=1,
            env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"},
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        Thread(target=self.read, args=(queue,), daemon=True).start()

    def read(self, queue):
        for line in self.process.stdout:
            try:
                event = json.loads(line)
                if not isinstance(event, dict):
                    raise ValueError("unstructured output")
            except ValueError:
                event = {"type": "log", "text": line.rstrip()}
            queue.put((self, event))
        queue.put((self, {"type": "exited", "code": self.process.wait()}))

    def send(self, kind, **values):
        if self.process.poll() is None:
            try:
                self.process.stdin.write(json.dumps({"type": kind, **values}) + "\n")
                self.process.stdin.flush()
            except (BrokenPipeError, OSError):
                pass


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
    widget.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
    return widget


def button(text, callback, primary=False, quiet=False):
    widget = QPushButton(text)
    widget.setProperty("primary", primary)
    widget.setProperty("quiet", quiet)
    widget.ensurePolished()
    widget.setMinimumHeight(max(40, widget.fontMetrics().lineSpacing() + 16))
    widget.clicked.connect(lambda checked=False: callback())
    return widget


class OrderedOptions(QWidget):
    def __init__(self, values, selected):
        super().__init__()
        self.values = tuple(values)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.listbox = QListWidget()
        self.listbox.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.listbox.setMinimumHeight(160)
        self.listbox.setMaximumHeight(180)
        layout.addWidget(self.listbox, 1)
        actions = QVBoxLayout()
        actions.setSpacing(8)
        actions.addWidget(button("上移", lambda: self.move(-1)))
        actions.addWidget(button("下移", lambda: self.move(1)))
        actions.addWidget(button("全选", self.listbox.selectAll))
        actions.addWidget(button("清空", self.listbox.clearSelection))
        layout.addLayout(actions)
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
            item.setData(Qt.ItemDataRole.UserRole, value)
            item.setSelected(value in state.get("selected", []))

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
        self.presets = {}
        self.task = self.host = None
        self.host_ready = False
        self.host_profile = None
        self.pending = None
        self.prompt_worker = None
        self.monitor = None
        self.monitor_profile = None
        self.closing = False
        self.build()
        self.load()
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
        header = QFrame()
        header.setObjectName("header")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(20, 12, 20, 12)
        header_layout.setSpacing(12)
        header_layout.addWidget(label("Muv-Luv 网页助手", "brand"))
        header_layout.addStretch()
        self.browser_state = label("●  浏览器未检查", "connection")
        header_layout.addWidget(self.browser_state)
        outer.addWidget(header)
        body = QHBoxLayout()
        body.setSpacing(0)
        outer.addLayout(body, 1)
        sidebar = QWidget()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(144)
        nav = column(sidebar, 12, 4)
        self.nav_buttons = {}
        for name in TASKS:
            item = button(name, lambda checked=False, key=name: self.show_page(key))
            item.setProperty("nav", True)
            item.setCheckable(True)
            nav.addWidget(item)
            self.nav_buttons[name] = item
        nav.addStretch()
        nav.addWidget(button("打开游戏", self.open_game))
        nav.addWidget(button("检查连接", self.inspect))
        body.addWidget(sidebar)
        right = QWidget()
        right_layout = column(right, spacing=0)
        body.addWidget(right, 1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        form = QWidget()
        self.form_layout = column(form, 24, 16)
        self.heading = label("迷宫周回", "title")
        self.subtitle = label("使用游戏当前区域和阵容", "muted")
        self.form_layout.addWidget(self.heading)
        self.form_layout.addWidget(self.subtitle)
        self.build_presets()
        self.stack = QWidget()
        self.stack_layout = column(self.stack, spacing=0)
        self.form_layout.addWidget(self.stack)
        self.pages = {}
        self.page_layouts = {}
        for name in TASKS:
            page = QWidget()
            self.pages[name] = page
            self.page_layouts[name] = column(page)
            self.stack_layout.addWidget(page)
            page.hide()
        self.build_tasks()
        self.build_diagnostics()
        self.build_settings()
        self.primary_button = button("开始迷宫周回", self.start_current, True)
        self.form_layout.addWidget(self.primary_button, 0, Qt.AlignmentFlag.AlignLeft)
        self.form_layout.addStretch()
        scroll.setWidget(form)
        right_layout.addWidget(scroll, 1)
        self.build_runtime(right_layout)
        self.current = TASKS[0]
        self.show_page(self.current)

    def build_presets(self):
        self.preset_panel = QWidget()
        layout = column(self.preset_panel, spacing=8)
        layout.addWidget(label("配置预设"))
        row = QHBoxLayout()
        row.setSpacing(8)
        self.preset_box = QComboBox()
        self.preset_box.addItem("当前配置")
        self.preset_box.currentTextChanged.connect(self.load_preset)
        row.addWidget(self.preset_box, 1)
        row.addWidget(button("保存预设", self.save_preset))
        row.addWidget(button("删除", self.delete_preset, quiet=True))
        layout.addLayout(row)
        self.form_layout.addWidget(self.preset_panel)

    def field(self, name, text, default="", choices=None, browse=None):
        box = QWidget()
        layout = column(box, spacing=8)
        layout.addWidget(label(text))
        row = QHBoxLayout()
        row.setSpacing(8)
        if choices:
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
        row.addWidget(self.field("mode", "启动方式", "自动进入", ("自动进入", "手动准备", "接管当前探索")), 1)
        maze.addLayout(row)
        advanced = self.advanced(maze, "Daily 采购与高级设置")
        advanced.addWidget(self.field("floor", "核对区域（可选）"))
        advanced.addWidget(self.field("maze_templates", "模板清单（空为自动发现）", browse="file"))
        for report in ("i", "ii"):
            advanced.addWidget(self.field(f"daily_{report}_mode", f"技能报告 {report.upper()} 优先级",
                                          "使用模板设置", ("使用模板设置", "自定义")))
            picker = OrderedOptions(MATERIALS, MATERIALS)
            self.orders[f"daily_{report}"] = picker
            advanced.addWidget(picker)
        training = self.page_layouts["模拟训练"]
        training.addWidget(label("选择属性并调整执行顺序。按 Ctrl 可多选或取消选择。", "muted"))
        self.orders["training"] = OrderedOptions(TYPES, TYPES)
        training.addWidget(self.orders["training"])
        options = self.advanced(training, "模板设置")
        options.addWidget(self.field("training_templates", "训练模板", ".local/training-templates/manifest.toml", browse="file"))
        progress = self.page_layouts["通用推图"]
        progress.addWidget(label("先在游戏中选好主线或活动节点。战斗会自动跳过，遇到剧情入口或战败时停止。", "muted"))
        options = self.advanced(progress, "模板设置")
        options.addWidget(self.field("progress_templates", "模板清单（空为内置模板）", browse="file"))

    def build_diagnostics(self):
        tabs = QTabWidget()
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
        layout.addWidget(self.field("profile", "专用浏览器数据目录", ".local/browser-profile", browse="directory"))
        layout.addWidget(self.field("browser", "浏览器", "chrome", ("chrome", "chromium")))
        layout.addWidget(self.field("failure_enabled", "暂停时保存截图", "开启", ("开启", "关闭")))
        layout.addWidget(self.field("failure_dir", "暂停截图目录", "artifacts/gui-paused", browse="directory"))
        layout.addWidget(label("语音续播与标签页静音", "section"))
        layout.addWidget(label("打开游戏时自动加载扩展，在游戏右下角或扩展弹窗控制。首次在专用窗口登录，以后复用登录状态。", "muted"))
        row = QHBoxLayout()
        row.addWidget(button("扩展说明", lambda: self.open_path(str(ROOT / "extension/README.md"))))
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
        heading.addWidget(button("复制日志", self.copy_log, quiet=True))
        layout.addLayout(heading)
        self.state = label("待开始")
        self.detail = label("选择任务并开始", "muted")
        layout.addWidget(self.state)
        layout.addWidget(self.detail)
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
        layout.addWidget(self.stop_button)
        layout.addWidget(label("最近事件", "section"))
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(1500)
        self.log.setFixedHeight(90)
        self.log.setPlainText("等待启动")
        self.log.setStyleSheet("QPlainTextEdit { color: #5a6c85; font-size: 13px; }")
        layout.addWidget(self.log)
        parent.addWidget(panel)

    def show_page(self, name):
        self.current = name
        self.heading.setText(name)
        descriptions = {"迷宫周回": "使用游戏当前区域和阵容", "模拟训练": "按选定顺序挑战各属性项目",
                        "通用推图": "推进当前主线或活动", "诊断工具": "采集画布、裁剪模板与检查识别",
                        "设置": "浏览器、诊断与扩展"}
        self.subtitle.setText(descriptions[name])
        for key, page in self.pages.items():
            page.setVisible(key == name)
        for key, item in self.nav_buttons.items():
            item.setChecked(key == name)
        self.preset_panel.setVisible(name in TASKS[:3])
        self.primary_button.setVisible(name in TASKS[:3])
        self.primary_button.setText(f"开始{name}")
        self.primary_button.setEnabled(not (self.task or self.pending))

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
        self.show_page(data.get("page") if data.get("page") in self.pages else TASKS[0])

    def load(self):
        try:
            if CONFIG.is_file():
                data = json.loads(CONFIG.read_text(encoding="utf-8"))
                if data.get("version") != 1 or not isinstance(data.get("presets", {}), dict):
                    raise ValueError("配置版本或预设格式无效")
                self.presets = data.get("presets", {})
                self.restore(data.get("current", {}))
                self.refresh_presets()
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            self.append_log(f"配置读取失败，使用默认值：{exc}")

    def save(self):
        try:
            CONFIG.parent.mkdir(parents=True, exist_ok=True)
            temporary = CONFIG.with_suffix(".tmp")
            temporary.write_text(json.dumps({"version": 1, "current": self.snapshot(), "presets": self.presets},
                                            ensure_ascii=False, indent=2), encoding="utf-8")
            temporary.replace(CONFIG)
            return True
        except OSError as exc:
            self.error("保存配置失败", exc)
            return False

    def refresh_presets(self):
        self.preset_box.blockSignals(True)
        self.preset_box.clear()
        self.preset_box.addItems(["当前配置", *self.presets])
        self.preset_box.blockSignals(False)

    def save_preset(self):
        name, accepted = QInputDialog.getText(self, "保存预设", "预设名称")
        if accepted and name.strip():
            name = name.strip()
            if name == "当前配置":
                self.error("无法保存", "请使用其他预设名称")
                return
            if name in self.presets and not self.confirm("覆盖预设", f"覆盖「{name}」？"):
                return
            self.presets[name] = self.snapshot()
            self.refresh_presets()
            self.preset_box.blockSignals(True)
            self.preset_box.setCurrentText(name)
            self.preset_box.blockSignals(False)
            self.save()

    def load_preset(self, name):
        if name in self.presets:
            self.restore(self.presets[name])
            self.save()

    def delete_preset(self):
        name = self.preset_box.currentText()
        if name in self.presets and self.confirm("删除预设", f"删除「{name}」？"):
            del self.presets[name]
            self.refresh_presets()
            self.save()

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
        current_profile = str(Path(self.get("profile")).resolve()), self.get("browser")
        if self.host_ready and self.host_profile != current_profile:
            self.host_ready = False
            self.host_profile = None
        return ["--profile", self.get("profile"), "--browser", self.get("browser")]

    def command(self, task):
        args = [task]
        if task in {"maze", "training", "progress", "capture"}:
            args += self.common_args()
        if task == "maze":
            number = int(self.get("rounds"))
            if number < 1:
                raise ValueError("周回次数必须大于零")
            args += ["--rounds", str(number)]
            mode = self.get("mode")
            if mode != "手动准备":
                args += ["--auto-enter" if mode == "自动进入" else "--resume"]
            if self.get("floor"):
                if mode == "手动准备":
                    raise ValueError("核对区域用于自动进入或接管模式")
                args += ["--floor", self.get("floor")]
            for report in ("i", "ii"):
                if self.get(f"daily_{report}_mode") == "自定义":
                    values = self.orders[f"daily_{report}"].snapshot()["selected"]
                    if not values:
                        raise ValueError("自定义采购优先级至少选择一种类型")
                    args += [f"--daily-{report}-priority", *values]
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
            self.host_profile = str(Path(self.get("profile")).resolve()), self.get("browser")
            self.host_ready = False
            self.browser_state.setText("●  浏览器启动中")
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
            self.task = Worker(["inspect", self.get("profile")], self.queue, "task")
            self.state.setText("正在检查连接")
            self.set_busy(True)
        except (ValueError, OSError) as exc:
            self.error("检查失败", exc)

    def inspect_background(self):
        if self.closing or self.monitor or not self.get("profile"):
            return
        try:
            self.monitor_profile = str(Path(self.get("profile")).resolve()), self.get("browser")
            self.monitor = Worker(["inspect", self.get("profile")], self.queue, "monitor")
        except OSError:
            self.browser_state.setText("●  状态检查暂不可用")

    def update_browser_status(self, ready):
        self.host_ready = True
        self.host_profile = str(Path(self.get("profile")).resolve()), self.get("browser")
        self.browser_state.setText("●  游戏画布已就绪" if ready else "●  Chrome 已连接 · 等待游戏")

    def start_current(self):
        name = {"迷宫周回": "maze", "模拟训练": "training", "通用推图": "progress"}.get(self.current)
        if name:
            self.start(name)

    def start(self, task):
        if self.task or self.pending:
            self.error("任务运行中", "请先停止当前任务。")
            return
        try:
            args = self.command(task)
            if not self.save():
                return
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
        except OSError as exc:
            self.state.setText("启动失败")
            self.set_busy(False)
            self.error("启动失败", exc)

    def set_busy(self, busy):
        self.primary_button.setEnabled(not busy)
        self.stop_button.setEnabled(busy)

    def stop(self):
        self.pending = None
        if self.task:
            self.task.send("cancel")
            self.state.setText("正在停止")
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
            self.browser_state.setText("●  正在关闭浏览器")
        except OSError as exc:
            self.error("关闭失败", exc)

    def answer(self, value=""):
        if self.prompt_worker:
            self.prompt_worker.send("answer", value=value)
            self.prompt_worker = None
            self.prompt_panel.hide()
            self.state.setText("运行中")

    def append_log(self, text):
        self.log.appendPlainText(text)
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
        self.prompt_panel.show()
        self.state.setText("等待操作")
        self.detail.setText("完成准备后继续")

    def poll(self):
        try:
            while True:
                worker, event = self.queue.get_nowait()
                kind = event.get("type")
                if worker.role == "monitor":
                    current = str(Path(self.get("profile")).resolve()), self.get("browser")
                    if self.monitor_profile == current:
                        if kind == "browser_status":
                            self.update_browser_status(event["ready"])
                        elif kind == "exited" and event["code"] != 0 and not self.closing:
                            self.host_ready = False
                            self.browser_state.setText("●  浏览器未连接")
                    if kind == "exited":
                        self.monitor = None
                    continue
                if kind == "log":
                    self.append_log(event["text"])
                elif kind == "browser_status":
                    self.update_browser_status(event["ready"])
                    if worker is self.task:
                        self.detail.setText("游戏画布已就绪" if event["ready"] else "等待游戏画布加载")
                elif kind == "browser_ready":
                    self.host_ready = True
                    self.browser_state.setText("●  Chrome 已连接")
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
                        if event["code"] != 0:
                            self.host_ready = False
                            self.host_profile = None
                            self.browser_state.setText("●  浏览器启动失败")
                        if self.pending and event["code"] != 0:
                            self.pending = None
                            self.state.setText("浏览器启动失败")
                            self.set_busy(False)
                    if worker is self.task:
                        self.task = None
                        result = getattr(worker, "result", {})
                        self.state.setText("已停止" if result.get("cancelled") else "已完成" if event["code"] == 0 else "需处理")
                        self.set_busy(False)
                        if worker.operation == "inspect" and event["code"] != 0:
                            self.host_ready = False
                            self.browser_state.setText("●  连接检查失败")
                        if worker.operation == "close-browser" and event["code"] == 0:
                            self.host_ready = False
                            self.host_profile = None
                            self.browser_state.setText("●  浏览器已关闭")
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
        self.monitor_timer.stop()
        self.stop()
        if self.host:
            self.host.send("cancel")
        if self.monitor:
            self.monitor.send("cancel")
        if self.task or self.host or self.monitor:
            self.state.setText("正在退出")
            QTimer.singleShot(8000, self.force_close)
            event.ignore()
        else:
            self.timer.stop()
            event.accept()

    def force_close(self):
        workers = [worker for worker in (self.task, self.host, self.monitor) if worker and worker.process.poll() is None]
        if workers and self.confirm("进程仍在退出", "是否结束剩余的助手执行进程？"):
            for worker in workers:
                worker.process.kill()
        elif workers:
            self.closing = False
            self.monitor_timer.start()


def main():
    os.chdir(ROOT)
    application = QApplication(sys.argv)
    application.setStyle("Fusion")
    application.setStyleSheet(STYLES)
    window = AssistantApp()
    window.show()
    return application.exec()


if __name__ == "__main__":
    raise SystemExit(main())
