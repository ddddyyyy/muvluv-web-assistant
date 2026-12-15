import json
import os
from pathlib import Path
from queue import Queue
import subprocess
import sys
from threading import Thread
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest.mock import Mock, patch

from muvluv_assistant.gui_worker import task_lock


class WorkerTests(unittest.TestCase):
    def test_parent_pipe_eof_stops_worker_blocked_in_task(self):
        script = """
import time
from muvluv_assistant import __main__ as cli
from muvluv_assistant.gui_worker import serve
def block(args):
    print('blocked task',flush=True)
    time.sleep(60)
cli.main=block
raise SystemExit(serve(['capture']))
"""
        worker = subprocess.Popen([sys.executable, '-u', '-c', script],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            self.assertIn(b'blocked task', worker.stdout.readline())
            worker.communicate(timeout=7)  # Closes stdin as an exited GUI would.
            self.assertEqual(worker.returncode, 130)
        finally:
            if worker.poll() is None:
                worker.kill()
                worker.communicate()

    def test_connection_inspection_waits_for_late_iframe_events(self):
        from types import SimpleNamespace
        from muvluv_assistant.browser import GAME_URL
        from muvluv_assistant.gui_worker import inspect_browser
        page = SimpleNamespace(url=GAME_URL, wait_for_timeout=Mock())
        browser = SimpleNamespace(contexts=[SimpleNamespace(pages=[page])], close=Mock())
        events = []
        with (
            patch("playwright.sync_api.sync_playwright"),
            patch("muvluv_assistant.browser.connect_assistant_browser", return_value=browser),
            patch("muvluv_assistant.browser.find_ready_game", side_effect=[None, object()]),
        ):
            self.assertEqual(inspect_browser(["profile"], lambda kind, **values: events.append((kind, values))), 0)
        page.wait_for_timeout.assert_called_once_with(200)
        self.assertIn(("browser_status", {"ready": True}), events)
        browser.close.assert_called_once()

    def test_worker_initializes_native_libraries_with_input_pipe_open(self):
        with TemporaryDirectory() as directory:
            worker = subprocess.Popen(
                [sys.executable, "-u", "-m", "muvluv_assistant.gui_worker", "inspect", directory],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                encoding="utf-8", errors="replace",
            )
            events = Queue()
            def read():
                for line in worker.stdout:
                    events.put(json.loads(line))
            Thread(target=read, daemon=True).start()
            try:
                self.assertEqual(events.get(timeout=10)["type"], "log")
                self.assertEqual(events.get(timeout=5)["type"], "finished")
                self.assertEqual(worker.wait(timeout=5), 1)
            finally:
                if worker.poll() is None:
                    worker.kill()
                    worker.communicate()
                worker.stdin.close()
                worker.stdout.close()
                worker.stderr.close()

    def test_cancel_while_waiting_for_confirmation(self):
        script = """
from muvluv_assistant import __main__ as cli
from muvluv_assistant.gui_worker import serve
def fake_main(args):
    input("prepare game")
    print("unexpected action")
    return 0
cli.main = fake_main
raise SystemExit(serve(["capture"]))
"""
        worker = subprocess.Popen(
            [sys.executable, "-u", "-c", script], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, encoding="utf-8",
        )
        try:
            self.assertEqual(json.loads(worker.stdout.readline())["type"], "prompt")
            stdout, stderr = worker.communicate('{"type":"cancel"}\n', timeout=10)
            events = [json.loads(line) for line in stdout.splitlines()]
            self.assertEqual(events[-1], {"type": "finished", "code": 130, "cancelled": True})
            self.assertNotIn("unexpected action", stdout)
            self.assertEqual(worker.returncode, 130)
        finally:
            if worker.poll() is None:
                worker.kill()
                worker.communicate()

    def test_same_profile_rejects_second_automation_and_releases_after_exit(self):
        with TemporaryDirectory() as directory:
            args = ["maze", "--profile", str(Path(directory) / "profile")]
            with task_lock(args):
                with self.assertRaises(ValueError):
                    with task_lock(args):
                        pass
            with task_lock(args):
                pass


@unittest.skipUnless(os.environ.get("MUVLUV_TEST_GUI"), "set MUVLUV_TEST_GUI=1 to test desktop widgets")
class GuiTests(unittest.TestCase):
    def setUp(self):
        from PySide6.QtWidgets import QApplication
        from muvluv_assistant import gui
        self.application = QApplication.instance() or QApplication([])
        self.application.setStyle("Fusion")
        self.application.setStyleSheet(gui.STYLES)
        self.directory = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(gui, "CONFIG", Path(self.directory) / "gui.json"))
        self.app = gui.AssistantApp(auto_inspect=False)
        self.app.show()
        self.application.processEvents()
        def destroy():
            self.app.closing = True
            self.app.timer.stop()
            self.app.close()
            self.app.deleteLater()
            self.application.processEvents()
        self.addCleanup(destroy)

    def test_resume_maze_button_starts_takeover_with_configured_rounds(self):
        self.app.show_page("迷宫周回")
        self.app.set_field("mode", "自动进入")
        self.app.set_field("rounds", "3")
        self.app.host_ready = True
        self.app.host_profile = (
            str(Path(self.app.get("profile")).resolve()), self.app.get("browser"), self.app.get("game_version"),
        )
        with patch.object(self.app, "start_worker") as launch:
            self.app.resume_maze_button.click()
        args = launch.call_args.args[0]
        self.assertEqual(args[0], "maze")
        self.assertIn("--resume", args)
        summary = self.app.run_summary.text()
        self.assertIn("3 轮 · 继续迷宫探索", summary)
        self.app.set_field("rounds", "4")
        self.assertEqual(self.app.run_summary.text(), summary)
        self.assertNotIn("--auto-enter", args)
        self.assertEqual(args[args.index("--rounds") + 1], "3")
        self.assertEqual(self.app.get("mode"), "自动进入")
        self.assertEqual(self.app.fields["mode"].findText("接管当前探索"), -1)
        self.app.load()
        self.assertEqual(self.app.get("mode"), "自动进入")
        ordinary = self.app.command("maze")
        self.assertIn("--auto-enter", ordinary)
        self.assertNotIn("--resume", ordinary)
        self.app.set_busy(True)
        self.assertFalse(self.app.resume_maze_button.isEnabled())
        self.app.set_busy(False)
        self.assertTrue(self.app.resume_maze_button.isEnabled())

    def test_relic_task_button_overrides_only_this_run(self):
        self.app.show_page("迷宫周回")
        self.app.set_field("rounds", "7")
        self.app.set_field("floor", "42")
        self.app.set_field("mode", "手动准备")
        self.app.host_ready = True
        self.app.host_profile = (
            str(Path(self.app.get("profile")).resolve()), self.app.get("browser"), self.app.get("game_version"),
        )
        with patch.object(self.app, "start_worker") as launch:
            self.app.relic_task_button.click()
        args = launch.call_args.args[0]
        self.assertIn("--unlock-relics", args)
        self.assertIn("--auto-enter", args)
        self.assertEqual(args[args.index("--floor")+1], "35")
        self.assertEqual(self.app.get("floor"), "42")
        self.assertEqual(self.app.get("rounds"), "7")
        self.assertEqual(self.app.get("mode"), "手动准备")
        self.assertIn("两项遗物解锁任务", self.app.run_summary.text())
        self.app.set_busy(True)
        self.assertFalse(self.app.relic_task_button.isEnabled())
        self.app.set_busy(False)
        self.assertTrue(self.app.relic_task_button.isEnabled())

    def test_progress_help_uses_page_width_and_fits_after_switching(self):
        from PySide6.QtWidgets import QLabel, QToolButton
        page = self.app.pages["通用推图"]
        help_text = next(widget for widget in page.findChildren(QLabel)
                         if widget.text().startswith("先在游戏中选好"))
        toggle = page.findChild(QToolButton)
        for width in (1040, 700, 1040):
            self.app.resize(width, 860)
            self.app.show_page("迷宫周回")
            self.app.show_page("通用推图")
            toggle.click()
            # Let queued width-dependent list measurements and page layouts settle.
            for _ in range(10):
                self.application.processEvents()
            self.assertEqual(help_text.width(), page.layout().contentsRect().width())
            self.assertGreaterEqual(help_text.height(), help_text.heightForWidth(help_text.width()))
            self.assertEqual(self.app.scroll.horizontalScrollBar().maximum(), 0)

    def test_maze_scroll_tracks_current_tab_after_resize(self):
        from PySide6.QtWidgets import QTabWidget
        self.app.show_page("迷宫周回")
        tabs, reports = self.app.pages["迷宫周回"].findChildren(QTabWidget)
        tabs.setCurrentIndex(1)
        for width, height, report in ((1084, 1000, 3), (700, 760, 0), (1084, 1000, 2), (1084, 1000, 3)):
            self.app.resize(width, height)
            reports.setCurrentIndex(report)
            for _ in range(15):
                self.application.processEvents()
            self.assertEqual(self.app.scroll.horizontalScrollBar().maximum(), 0)
            key = ("daily_ii", "daily_i", "equipment_priority", "artifact_priority")[report]
            listing = self.app.orders[key].listbox
            self.assertEqual(listing.verticalScrollBar().maximum(), 0)
            self.assertLessEqual(listing.visualItemRect(listing.item(listing.count() - 1)).bottom(),
                                 listing.viewport().height())
            if width == 1084:
                self.assertEqual(self.app.scroll.verticalScrollBar().maximum(), 0)
            else:
                self.assertGreater(self.app.scroll.verticalScrollBar().maximum(), 0)

    def test_game_version_is_global_and_invalidates_browser_readiness(self):
        self.app.host_ready = True
        self.app.set_field("game_version", "普通版（全年龄）")
        self.assertFalse(self.app.host_ready)
        self.assertNotIn("game_version", self.app.scheme_snapshot()["fields"])
        for task in ("maze", "training", "progress", "capture"):
            if task == "capture":
                self.app.set_field("capture_out", "artifacts")
            args = self.app.command(task)
            self.assertEqual(args[args.index("--game-version") + 1], "general")
        self.assertTrue(self.app.save())
        self.app.set_field("game_version", "FANZA（R18）")
        self.app.load()
        self.assertEqual(self.app.get("game_version"), "普通版（全年龄）")
        self.app.set_field("game_version", "FANZA（R18）")
        args = self.app.command("maze")
        self.assertEqual(args[args.index("--game-version") + 1], "fanza")

    def test_shop_type_priorities_persist_and_generate_independent_arguments(self):
        self.app.orders["equipment_priority"].restore({
            "order": ["agile", "physical", "energy"], "selected": ["agile"],
        })
        self.app.orders["artifact_priority"].restore({
            "order": ["energy", "physical", "agile"], "selected": ["energy", "physical"],
        })
        self.assertTrue(self.app.save())
        self.app.orders["equipment_priority"].restore({
            "order": ["physical", "energy", "agile"], "selected": ["physical"],
        })
        self.app.load()
        args = self.app.command("maze")
        self.assertEqual(args[args.index("--equipment-priority") + 1], "agile")
        start = args.index("--artifact-priority") + 1
        self.assertEqual(args[start:start + 2], ["energy", "physical"])

    def test_route_priority_saves_full_order_independent_of_selection(self):
        order = ["event", "battle", "rest", "risky"]
        picker = self.app.orders["route_priority"]
        picker.restore({"order": order, "selected": ["rest"]})
        self.assertTrue(self.app.save())
        picker.restore({"order": ["rest", "event", "battle", "risky"], "selected": []})
        self.app.load()
        self.assertEqual(picker.snapshot()["order"], order)
        args = self.app.command("maze")
        start = args.index("--route-priority") + 1
        self.assertEqual(args[start:start + 4], order)

    def test_maze_priority_icons_survive_restore(self):
        from PySide6.QtCore import QSize
        from PySide6.QtGui import QIcon
        for key in ("route_priority", "equipment_priority", "artifact_priority", "daily_i", "daily_ii"):
            picker = self.app.orders[key]
            state = picker.snapshot()
            picker.restore(state)
            self.assertEqual(picker.snapshot(), state)
            for index in range(picker.listbox.count()):
                for mode in (QIcon.Mode.Normal, QIcon.Mode.Selected):
                    with self.subTest(key=key, index=index, mode=mode):
                        self.assertFalse(picker.listbox.item(index).icon().pixmap(QSize(64, 48), mode).isNull())

    def test_configuration_roundtrip_and_training_order(self):
        picker = self.app.orders["training"]
        picker.restore({"order": ["smart", "all", "cute"], "selected": ["smart", "cute"]})
        self.app.set_field("rounds", "7")
        args = self.app.command("training")
        self.assertEqual(args[args.index("--types") + 1:args.index("--types") + 3], ["smart", "cute"])
        self.assertTrue(self.app.save())
        self.app.set_field("rounds", "2")
        self.app.load()
        self.assertEqual(self.app.get("rounds"), "7")
        self.assertEqual(self.app.orders["training"].snapshot()["selected"], ["smart", "cute"])

    def test_empty_training_and_invalid_rounds_are_rejected(self):
        self.app.orders["training"].restore({"selected": []})
        with self.assertRaises(ValueError):
            self.app.command("training")
        self.app.set_field("rounds", "0")
        with self.assertRaises(ValueError):
            self.app.command("maze")

    def test_scheme_switch_preserves_all_functions_and_global_browser(self):
        from muvluv_assistant import gui
        self.app.set_field("rounds", "7")
        self.app.show_page("模拟训练")
        self.app.orders["training"].restore({"selected": ["smart"]})
        with patch.object(gui.QInputDialog, "getText", return_value=("活动方案", True)):
            self.app.new_scheme()
        self.app.set_field("rounds", "3")
        self.app.set_field("profile", "shared-browser")
        self.app.open_scheme("默认方案")
        self.assertEqual(self.app.get("rounds"), "7")
        self.assertEqual(self.app.orders["training"].snapshot()["selected"], ["smart"])
        self.assertEqual(self.app.get("profile"), "shared-browser")
        self.app.open_scheme("活动方案")
        self.assertEqual(self.app.get("rounds"), "3")
        self.assertTrue(self.app.save())
        self.app.close_scheme(self.app.scheme_tabs.currentIndex())
        self.assertIn("活动方案", self.app.presets)
        self.app.open_scheme("活动方案")
        self.assertEqual(self.app.get("rounds"), "3")
        self.app.load()
        self.assertEqual(self.app.scheme_name, "活动方案")
        self.assertEqual(self.app.get("rounds"), "3")

    def test_failed_save_keeps_unsaved_scheme_identity(self):
        self.app.set_field("scheme_title", "改名")
        with patch.object(Path, "replace", side_effect=OSError("disk unavailable")), patch.object(self.app, "error"):
            self.assertFalse(self.app.save())
        self.assertEqual(self.app.scheme_name, "默认方案")
        self.assertNotIn("改名", self.app.presets)

    def test_library_uses_drafts_and_preserves_closed_tabs_after_reload(self):
        from muvluv_assistant import gui
        for name in ("活动", "训练"):
            with patch.object(gui.QInputDialog, "getText", return_value=(name, True)):
                self.assertTrue(self.app.new_scheme())
        self.app.close_scheme(0)
        self.app.set_field("rounds", "7")
        self.app.open_scheme("活动")
        self.assertIn("迷宫 7 轮", self.app.scheme_summary("训练"))
        self.assertTrue(self.app.rename_scheme("活动", "本周活动"))
        self.assertEqual(self.app.open_schemes(), ["本周活动", "训练"])
        self.app.load()
        self.assertEqual(self.app.open_schemes(), ["本周活动", "训练"])
        self.assertIn("默认方案", self.app.presets)
        self.assertEqual(self.app.banner.context.text(), "本周活动")
        with (patch.object(gui.QInputDialog, "getText", return_value=("失败方案", True)),
              patch.object(Path, "replace", side_effect=OSError("unwritable")),
              patch.object(self.app, "error")):
            self.assertFalse(self.app.new_scheme())
        self.assertEqual(self.app.scheme_name, "本周活动")
        self.assertNotIn("失败方案", self.app.presets)

    def test_area_choices_follow_manifest_and_manual_mode(self):
        manifest = Path(self.directory) / "maze.toml"
        manifest.write_text('[[scenes]]\nkind="ready"\nfloor="42"\n', encoding="utf-8")
        self.app.set_field("maze_templates", str(manifest))
        area = self.app.fields["floor"]
        self.app.set_field("floor", "old")
        area.showPopup()
        area.hidePopup()
        self.assertEqual([area.itemText(i) for i in range(area.count())], ["", "42", "old"])
        self.assertEqual(self.app.get("floor"), "old")
        self.app.set_field("floor", "42")
        self.app.set_field("mode", "手动准备")
        self.assertTrue(area.isEnabled())
        self.assertIn("--floor", self.app.command("maze"))
        args = self.app.command("maze", resume_maze=True)
        self.assertEqual(args[args.index("--floor") + 1], "42")
        self.app.set_field("floor", "")
        self.assertNotIn("--floor", self.app.command("maze"))
        self.app.set_field("floor", "-2")
        with self.assertRaises(ValueError):
            self.app.command("maze")

    def test_direct_report_selection_feedback_and_save(self):
        self.assertNotIn("daily_ii_mode", self.app.fields)
        picker = self.app.orders["daily_ii"]
        picker.restore({"order": ["shy", "smart"], "selected": ["shy", "smart"]})
        self.app.update_purchase("ii")
        self.assertIn("Shy → Smart", self.app.purchase_feedback["ii"].text())
        args = self.app.command("maze")
        start = args.index("--daily-ii-priority") + 1
        self.assertEqual(args[start:start + 2], ["shy", "smart"])
        self.assertFalse(picker.listbox.item(0).icon().isNull())
        self.assertTrue(self.app.save())
        self.assertIn("已保存", self.app.purchase_feedback["ii"].text())
        self.app.load()
        self.assertEqual(picker.snapshot()["selected"], ["shy", "smart"])
        picker.restore({"selected": []})
        with self.assertRaises(ValueError):
            self.app.command("maze")

    def test_legacy_purchase_choice_migrates_to_direct_selection(self):
        data = self.app.snapshot()
        data["fields"]["daily_ii_mode"] = "Smart 优先"
        data["fields"]["daily_i_mode"] = "Cute 优先"
        self.app.restore(data)
        self.assertEqual(self.app.orders["daily_ii"].snapshot()["selected"][0], "smart")
        self.assertEqual(self.app.orders["daily_i"].snapshot()["selected"][0], "cute")
        self.assertNotIn("daily_ii_mode", self.app.snapshot()["fields"])

    def test_ranked_icons_follow_each_scheme_and_command(self):
        from muvluv_assistant import gui
        first = {"daily_ii": ["smart", "shy"], "daily_i": ["cute"], "training": ["all", "smart"]}
        second = {"daily_ii": ["clever"], "daily_i": ["comical", "cute"], "training": ["shy", "cute"]}

        def configure(choices):
            for key, selected in choices.items():
                self.app.orders[key].restore({"order": selected, "selected": selected})
            self.assertTrue(self.app.save())

        def verify(choices):
            for key, selected in choices.items():
                picker = self.app.orders[key]
                self.assertEqual(picker.snapshot()["selected"], selected)
                for index in range(picker.listbox.count()):
                    item = picker.listbox.item(index)
                    value = item.data(gui.Qt.ItemDataRole.UserRole)
                    prefix = f"{selected.index(value) + 1} · " if value in selected else ""
                    self.assertEqual(item.text(), prefix + gui.LABELS[value])
                    self.assertFalse(item.icon().pixmap(40, 40).isNull())
                task = "training" if key == "training" else "maze"
                flag = "--types" if key == "training" else "--" + key.replace("_", "-") + "-priority"
                args = self.app.command(task)
                start = args.index(flag) + 1
                end = next((i for i in range(start, len(args)) if args[i].startswith("--")), len(args))
                self.assertEqual(args[start:end], selected)

        configure(first)
        with patch.object(gui.QInputDialog, "getText", return_value=("活动", True)):
            self.app.new_scheme()
        configure(second)
        self.app.load()
        verify(second)
        self.app.open_scheme("默认方案")
        verify(first)
        self.app.open_scheme("活动")
        verify(second)

    def test_scheme_management_rename_and_delete_survive_reload(self):
        from muvluv_assistant import gui
        with patch.object(gui.QInputDialog, "getText", return_value=("活动", True)):
            self.app.new_scheme()
        self.app.set_field("rounds", "8")
        self.assertTrue(self.app.rename_scheme("活动", "新活动"))
        self.assertEqual(self.app.scheme_name, "新活动")
        self.assertEqual(self.app.get("rounds"), "8")
        with patch.object(self.app, "confirm", return_value=True):
            self.assertTrue(self.app.delete_scheme("新活动"))
        self.assertEqual(self.app.scheme_name, "默认方案")
        self.app.load()
        self.assertNotIn("新活动", self.app.presets)
        self.assertNotIn("新活动", self.app.scheme_drafts)
        self.assertEqual(self.app.scheme_tabs.count(), 1)

    def test_delete_cancel_and_disk_failure_preserve_scheme(self):
        from muvluv_assistant import gui
        with patch.object(gui.QInputDialog, "getText", return_value=("活动", True)):
            self.app.new_scheme()
        with patch.object(self.app, "confirm", return_value=False):
            self.assertFalse(self.app.delete_scheme("活动"))
        with (patch.object(self.app, "confirm", return_value=True),
              patch.object(Path, "replace", side_effect=OSError("disk unavailable")),
              patch.object(self.app, "error")):
            self.assertFalse(self.app.delete_scheme("活动"))
        self.assertEqual(self.app.scheme_name, "活动")
        self.assertIn("活动", self.app.presets)

    def test_all_pages_and_diagnostic_commands(self):
        from muvluv_assistant.gui import TASKS
        for name in TASKS:
            self.app.show_page(name)
            self.application.processEvents()
            self.assertEqual(self.app.heading.text(), name)
        self.app.set_field("crop_source", "source file.png")
        self.app.set_field("crop_output", "cropped file.png")
        self.app.set_field("crop_rect", "5 10 40 60")
        self.assertEqual(self.app.command("crop"), ["crop", "source file.png", "cropped file.png", "5", "10", "40", "60"])
        self.app.set_field("check_templates", "templates.toml")
        self.app.check_images.setPlainText("first file.png\nsecond.png")
        self.assertEqual(self.app.command("check"), ["check", "--templates", "templates.toml", "first file.png", "second.png"])

    def test_primary_action_visible_at_reference_size(self):
        from PySide6.QtCore import QPoint
        self.app.resize(700, 760)
        self.app.show_page("迷宫周回")
        self.application.processEvents()
        button = self.app.primary_button
        self.assertTrue(button.isVisible())
        bottom = button.mapTo(self.app, QPoint(0, 0)).y() + button.height()
        self.assertLess(bottom, self.app.height())

    def test_browser_launcher_exit_keeps_connection_available(self):
        from types import SimpleNamespace
        from muvluv_assistant import gui
        worker = SimpleNamespace(role="browser", operation="browser")
        self.app.host = worker
        self.app.queue.put((worker, {"type": "browser_ready"}))
        self.app.queue.put((worker, {"type": "exited", "code": 0}))
        self.app.poll()
        self.assertIsNone(self.app.host)
        self.assertTrue(self.app.host_ready)
        with patch.object(gui, "Worker") as launch:
            self.app.close()
            launch.assert_not_called()

    def test_long_log_text_stays_in_log_and_preserves_status_caption(self):
        from types import SimpleNamespace
        worker = SimpleNamespace(role="task")
        previous = self.app.detail.text()
        message = "Last frame saved to " + "very-long-directory/" * 30 + "screenshot.png"
        self.app.queue.put((worker, {"type": "log", "text": message}))
        self.app.poll()
        self.assertEqual(self.app.detail.text(), previous)
        self.assertIn(message, self.app.log.toPlainText())

    def test_progress_status_updates_current_task_summary(self):
        from types import SimpleNamespace
        worker = SimpleNamespace(role="task")
        self.app.task = worker
        self.app.queue.put((worker, {"type": "task_status", "text": "已识别关卡开始按钮，准备进入战斗"}))
        self.app.poll()
        self.assertIn("已识别关卡开始按钮", self.app.detail.text())
        self.app.task = None

    def test_cancel_pending_browser_start_ignores_late_prompt_and_blocks_restart(self):
        from types import SimpleNamespace
        host = SimpleNamespace(role="browser", operation="browser", stopping=False)
        host.send = Mock(side_effect=lambda *_args: setattr(host, "stopping", True))
        self.app.host = host
        self.app.pending = ["training"]
        self.app.set_busy(True)
        self.app.stop()
        host.send.assert_called_once_with("cancel")
        self.assertIsNone(self.app.pending)
        self.app.queue.put((host, {"type": "prompt", "text": "late login"}))
        self.app.poll()
        self.assertFalse(self.app.prompt_panel.isVisible())
        with patch.object(self.app, "error") as error:
            self.app.start("training")
            error.assert_called_once()
        self.app.queue.put((host, {"type": "exited", "code": 130}))
        self.app.poll()
        self.assertIsNone(self.app.host)
        self.assertEqual(self.app.state.text(), "已取消")
        self.assertTrue(self.app.preset_panel.isEnabled())

    def test_stop_blocked_worker_releases_lock_and_restores_gui(self):
        from muvluv_assistant import gui
        original_popen = subprocess.Popen
        def launch(command, **options):
            command = list(command)
            command[3] = command[3].replace(
                "runpy.run_module",
                "import time; from muvluv_assistant import __main__ as cli; "
                "cli.main=lambda args: (print('blocked in browser call',flush=True),time.sleep(60),0)[-1]; "
                "runpy.run_module")
            return original_popen(command, **options)
        args = ["progress", "--profile", str(Path(self.directory) / "blocked-profile")]
        with patch.object(gui.subprocess, "Popen", side_effect=launch):
            worker = gui.Worker(args, self.app.queue, "task")
        self.app.task = worker
        self.app.set_busy(True)
        self.app.host_ready = True
        try:
            deadline = monotonic() + 8
            while "blocked in browser call" not in self.app.log.toPlainText():
                self.application.processEvents()
                self.assertLess(monotonic(), deadline, "worker did not enter blocking call")
                sleep(.02)
            with self.assertRaises(ValueError):
                with task_lock(args):
                    pass
            self.app.stop()
            self.app.stop()
            self.app.queue.put((worker, {"type": "prompt", "text": "late prompt"}))
            self.app.queue.put((worker, {"type": "task_status", "text": "late status"}))
            deadline = monotonic() + 8
            while self.app.task is not None:
                self.application.processEvents()
                self.assertLess(monotonic(), deadline, "cancel did not stop blocked worker")
                sleep(.02)
            self.assertTrue(worker.forced)
            self.assertIsNotNone(worker.worker_pid)
            self.assertEqual(self.app.state.text(), "已停止")
            self.assertFalse(self.app.host_ready)
            self.assertFalse(self.app.prompt_panel.isVisible())
            self.assertTrue(self.app.preset_panel.isEnabled())
            self.assertEqual(self.app.primary_button.text(), "运行迷宫周回")
            with task_lock(args):
                pass
        finally:
            if worker.process.poll() is None:
                worker.stopping = True
                worker.force_stop()
                worker.process.wait(timeout=5)
            worker.process.stdin.close()
            worker.process.stdout.close()
            self.app.task = None

    def test_background_status_refresh_preserves_task_and_log(self):
        from types import SimpleNamespace
        from pathlib import Path
        worker = SimpleNamespace(role="monitor")
        active = SimpleNamespace(role="task")
        self.app.monitor = worker
        self.app.monitor_profile = str(Path(self.app.get("profile")).resolve()), self.app.get("browser"), self.app.get("game_version")
        self.app.task = active
        before = self.app.log.toPlainText()
        self.app.queue.put((worker, {"type": "log", "text": "background check"}))
        self.app.queue.put((worker, {"type": "browser_status", "ready": True}))
        self.app.queue.put((worker, {"type": "finished", "code": 0, "cancelled": False}))
        self.app.queue.put((worker, {"type": "exited", "code": 0}))
        self.app.poll()
        self.assertEqual(self.app.browser_state.text(), "游戏已连接")
        self.assertIs(self.app.task, active)
        self.assertEqual(self.app.log.toPlainText(), before)
        self.assertIsNone(self.app.monitor)
        self.app.task = None

    def test_header_tracks_game_connection_next_to_save_controls(self):
        from types import SimpleNamespace
        worker = SimpleNamespace(role="monitor", send=Mock())
        self.app.monitor = worker
        self.app.monitor_profile = str(Path(self.app.get("profile")).resolve()), self.app.get("browser"), self.app.get("game_version")
        for ready, expected in [(False, "浏览器已连接 · 等待游戏"), (True, "游戏已连接")]:
            self.app.queue.put((worker, {"type": "browser_status", "ready": ready}))
            self.app.poll()
            self.assertEqual(self.app.browser_state.text(), expected)
            self.assertIn("#16804a" if ready else "#bf3945", self.app.connection_dot.styleSheet())
        self.app.queue.put((worker, {"type": "exited", "code": 1}))
        self.app.poll()
        self.assertEqual(self.app.browser_state.text(), "浏览器未连接")
        self.assertIn("#bf3945", self.app.connection_dot.styleSheet())
        self.app.monitor = worker
        self.app.queue.put((worker, {"type": "browser_status", "ready": True}))
        self.app.poll()
        self.assertIn("#16804a", self.app.connection_dot.styleSheet())
        for width in (1040, 700):
            self.app.resize(width, 860)
            self.application.processEvents()
            gap = self.app.save_button.x() - self.app.save_state.geometry().right() - 1
            self.assertEqual(gap, self.app.save_button.parentWidget().layout().spacing())
            self.assertLessEqual(self.app.save_state.width(), self.app.save_state.sizeHint().width())
        self.app.set_field("profile", "")
        self.app.queue.put((worker, {"type": "browser_status", "ready": True}))
        self.app.queue.put((worker, {"type": "exited", "code": 130}))
        self.app.poll()
        self.assertFalse(self.app.host_ready)
        self.assertIn("未选择浏览器目录", self.app.browser_state.text())

    def test_actions_stay_below_scroll_area_at_both_window_sizes(self):
        from PySide6.QtCore import QPoint
        for width in (1040, 700, 1040):
            self.app.resize(width, 760)
            self.application.processEvents()
            tabs = self.app.scheme_tabs
            actions = self.app.action_bar
            tab_origin = tabs.mapTo(self.app, QPoint(0, 0))
            action_origin = actions.mapTo(self.app, QPoint(0, 0))
            self.assertGreater(tabs.tabRect(0).width(), 0)
            scroll_bottom = self.app.scroll.mapTo(self.app, QPoint(0, self.app.scroll.height()))
            self.assertGreaterEqual(action_origin.y(), scroll_bottom.y())
            self.assertGreater(action_origin.y(), tab_origin.y() + tabs.height())
            self.assertLessEqual(action_origin.x() + actions.width(), width)
        self.app.set_busy(True)
        self.assertFalse(self.app.preset_panel.isEnabled())
        self.assertFalse(self.app.manage_button.isEnabled())
        self.assertTrue(self.app.primary_button.isEnabled())
        if sys.platform == "win32":
            self.assertTrue(self.app.maximize_button.isEnabled())
        self.app.set_busy(False)

    def test_background_monitor_reuses_worker_and_switches_profile_once(self):
        from types import SimpleNamespace
        from muvluv_assistant import gui
        worker = SimpleNamespace(send=Mock(), stopping=False)
        try:
            with patch.object(gui, "Worker", return_value=worker) as launch:
                self.app.inspect_background()
                self.app.inspect_background()
                launch.assert_called_once()
                self.assertEqual(launch.call_args.args[0][0], "monitor")
                self.app.set_field("profile", str(Path(self.directory) / "other-profile"))
                self.app.inspect_background()
                self.app.inspect_background()
                worker.send.assert_called_once_with("cancel")
        finally:
            self.app.monitor = None

    def test_manual_connection_check_reuses_background_monitor(self):
        from types import SimpleNamespace
        from muvluv_assistant import gui
        worker = SimpleNamespace(send=Mock(), stopping=False)
        try:
            with patch.object(gui, "Worker", return_value=worker) as launch:
                self.app.inspect()
                self.app.inspect()
                launch.assert_called_once()
                self.assertEqual(launch.call_args.args[0][0], "monitor")
                self.assertIsNone(self.app.task)
                self.assertEqual(worker.send.call_count, 2)
                worker.send.assert_called_with("refresh")
        finally:
            self.app.monitor = None
