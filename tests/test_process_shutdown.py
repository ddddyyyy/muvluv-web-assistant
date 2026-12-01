"""Real process tests: normal Qt close, parent death, and browser isolation."""

import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest

import psutil


FIXTURE = """
import subprocess, sys, os, json, time
from pathlib import Path
managed = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])
escaped = subprocess.Popen([getattr(sys,'_base_executable',sys.executable), '-c', 'import time; time.sleep(60)'],
    creationflags=subprocess.CREATE_BREAKAWAY_FROM_JOB if os.name=='nt' else 0,
    start_new_session=os.name!='nt', stdin=subprocess.DEVNULL,
    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
Path(REPORT).write_text(json.dumps({'worker':os.getpid(), 'managed':managed.pid, 'escaped':escaped.pid}))
time.sleep(60)
"""

CONTROLLER = """
import json, os, sys, time
from pathlib import Path
from queue import Queue
from unittest.mock import patch
from muvluv_assistant import gui
report, mode = sys.argv[1:]
Path(report+'.parent').write_text(str(os.getpid()))
fixture = FIXTURE.replace('REPORT', repr(report))
original = gui.subprocess.Popen
def launch(command, **options):
    command=list(command)
    command[3]=command[3].replace("runpy.run_module('muvluv_assistant.gui_worker',run_name='__main__')", 'exec('+repr(fixture)+')')
    return original(command, **options)
if mode == 'parent-death':
    with patch.object(gui.subprocess, 'Popen', side_effect=launch):
        worker=gui.Worker(['progress'],Queue(),'task')
    while not Path(report).exists(): time.sleep(.02)
    time.sleep(60)
else:
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    gui.CONFIG=Path(report+'.config')
    app=QApplication([])
    window=gui.AssistantApp(auto_inspect=False)
    window.exit_guard=gui.GuiExitGuard(timeout=1.5 if mode=='qt-hang' else 8)
    confirmations=[]
    window.confirm=lambda *_: (confirmations.append(True),True)[1]
    with patch.object(gui.subprocess, 'Popen', side_effect=launch):
        worker=gui.Worker(['progress'],window.queue,'task')
    window.task=worker
    window.set_busy(True)
    window.show()
    def close_when_ready():
        if Path(report).exists() and (mode!='qt-hang' or window.task is None): window.close()
        else: QTimer.singleShot(20,close_when_ready)
    QTimer.singleShot(20,close_when_ready)
    app.aboutToQuit.connect(window.exit_guard.arm)
    app.aboutToQuit.connect(gui.Worker.shutdown_all)
    if mode=='qt-hang':
        def stuck_quit():
            Path(report+'.quit').write_text('entered')
            time.sleep(60)
        app.aboutToQuit.connect(stuck_quit)
    try: result=app.exec()
    finally: gui.Worker.shutdown_all()
    Path(report+'.exit').write_text(json.dumps({'confirmations':len(confirmations)}))
    raise SystemExit(result)
"""


def is_alive(pid):
    try:
        return psutil.Process(pid).status() not in {psutil.STATUS_ZOMBIE, psutil.STATUS_DEAD}
    except psutil.NoSuchProcess:
        return False


class ProcessShutdownTests(unittest.TestCase):
    def run_controller(self, mode, fixture=FIXTURE):
        directory = self.enterContext(TemporaryDirectory())
        report = Path(directory) / 'pids.json'
        script = 'FIXTURE=' + repr(fixture) + '\n' + CONTROLLER
        process = subprocess.Popen(
            [sys.executable, '-u', '-c', script, str(report), mode],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env={**os.environ, 'QT_QPA_PLATFORM': 'offscreen'},
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
        )
        self.addCleanup(self.cleanup, process, report)
        deadline = monotonic() + 15
        while not report.exists() or not report.stat().st_size:
            if process.poll() is not None:
                self.fail(process.stderr.read().decode(errors='replace'))
            self.assertLess(monotonic(), deadline, 'worker startup timeout')
            sleep(.02)
        data = json.loads(report.read_text())
        return process, report, data

    @staticmethod
    def cleanup(process, report):
        parent_file = Path(str(report) + '.parent')
        if parent_file.exists():
            pid = int(parent_file.read_text())
            if is_alive(pid):
                psutil.Process(pid).kill()
        if report.exists():
            try:
                data = json.loads(report.read_text())
                for key in ('worker', 'managed', 'escaped'):
                    if data.get(key) and is_alive(data[key]):
                        psutil.Process(data[key]).kill()
            except (ValueError, psutil.Error):
                pass
        if process.poll() is None:
            process.kill()
        process.wait(timeout=5)
        process.stdout.close()
        process.stderr.close()

    def wait_gone(self, pid):
        deadline = monotonic() + 5
        while is_alive(pid) and monotonic() < deadline:
            sleep(.02)
        self.assertFalse(is_alive(pid), f'owned process {pid} survived GUI exit')

    def test_qt_close_stops_blocked_worker_and_managed_child_but_preserves_detached_host(self):
        process, report, data = self.run_controller('qt-close')
        self.assertEqual(process.wait(timeout=10), 0, process.stderr.read().decode(errors='replace'))
        self.wait_gone(data['worker'])
        self.wait_gone(data['managed'])
        self.assertTrue(is_alive(data['escaped']))
        self.assertEqual(json.loads(Path(str(report)+'.exit').read_text())['confirmations'], 1)

    def test_normal_worker_exit_reaps_child_that_keeps_output_pipe_open(self):
        fixture = FIXTURE.rsplit('time.sleep(60)', 1)[0] + 'pass\n'
        process, _, data = self.run_controller('qt-close', fixture)
        self.assertEqual(process.wait(timeout=8), 0, process.stderr.read().decode(errors='replace'))
        self.wait_gone(data['worker'])
        self.wait_gone(data['managed'])
        self.assertTrue(is_alive(data['escaped']))

    def test_final_deadline_exits_even_if_qt_shutdown_callback_blocks(self):
        fixture = FIXTURE.rsplit('time.sleep(60)', 1)[0] + 'pass\n'
        process, report, data = self.run_controller('qt-hang', fixture)
        self.assertEqual(process.wait(timeout=8), 0, process.stderr.read().decode(errors='replace'))
        self.assertTrue(Path(str(report)+'.quit').exists())
        self.wait_gone(data['worker'])
        self.wait_gone(data['managed'])
        self.assertTrue(is_alive(data['escaped']))

    @unittest.skipUnless(os.name == 'nt', 'Windows job handles close on parent death')
    def test_gui_parent_death_reaps_workers_without_touching_detached_host(self):
        process, report, data = self.run_controller('parent-death')
        parent_file = Path(str(report) + '.parent')
        deadline = monotonic() + 3
        while not parent_file.exists():
            self.assertLess(monotonic(), deadline)
            sleep(.02)
        # Terminate this test's actual controller, including venv redirector cases.
        psutil.Process(int(parent_file.read_text())).kill()
        process.wait(timeout=5)
        self.wait_gone(data['worker'])
        self.wait_gone(data['managed'])
        self.assertTrue(is_alive(data['escaped']))

    @unittest.skipUnless(os.environ.get('MUVLUV_TEST_BROWSER'), 'set MUVLUV_TEST_BROWSER=1 to launch Chrome')
    def test_qt_close_preserves_independent_real_chrome(self):
        fixture = """
import os, json, time, psutil
from pathlib import Path
from playwright.sync_api import sync_playwright
from muvluv_assistant.browser import open_assistant_browser
profile=Path(REPORT+'.profile')
with sync_playwright() as p, open_assistant_browser(p.chromium,profile,'chrome') as context:
    page=context.pages[0]
    page.goto('data:text/html,<title>Exit isolation fixture</title>')
    page.evaluate('window.exitFixture=42')
    session=context.browser.new_browser_cdp_session()
    browser_pid=next(x['id'] for x in session.send('SystemInfo.getProcessInfo')['processInfo'] if x['type']=='browser')
    session.detach()
    drivers=[p.pid for p in psutil.Process().children() if p.name().lower().startswith('node')]
    Path(REPORT).write_text(json.dumps({'worker':os.getpid(),'browser':browser_pid,'drivers':drivers}))
    time.sleep(60)
"""
        process, report, data = self.run_controller('qt-close', fixture)
        from playwright.sync_api import sync_playwright
        from muvluv_assistant.browser import connect_assistant_browser
        try:
            self.assertEqual(process.wait(timeout=12), 0, process.stderr.read().decode(errors='replace'))
            self.wait_gone(data['worker'])
            self.assertTrue(data['drivers'])
            for pid in data['drivers']:
                self.wait_gone(pid)
            self.assertTrue(is_alive(data['browser']))
            with sync_playwright() as p:
                browser = connect_assistant_browser(p.chromium, Path(str(report) + '.profile'))
                self.assertIsNotNone(browser)
                try:
                    page = browser.contexts[0].pages[0]
                    self.assertEqual(page.evaluate('window.exitFixture'), 42)
                finally:
                    browser.new_browser_cdp_session().send('Browser.close')
                    browser.close()
            # The browser host releases its log asynchronously after Chrome exits.
            logfile = Path(str(report) + '.profile') / 'assistant-browser.log'
            deadline = monotonic() + 5
            while logfile.exists():
                try:
                    logfile.rename(logfile.with_name('closed-browser.log'))
                    break
                except OSError:
                    self.assertLess(monotonic(), deadline, 'browser host did not release its log')
                    sleep(.05)
        finally:
            if is_alive(data['browser']):
                psutil.Process(data['browser']).kill()
