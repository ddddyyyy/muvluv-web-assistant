"""Portable executable entry point, including isolated internal worker roles."""
import json
import os
from pathlib import Path
import sys

from muvluv_assistant.runtime import FROZEN, WORKSPACE


def main():
    if FROZEN:
        os.chdir(WORKSPACE)
    args = sys.argv[1:]
    if args[:1] == ['--worker']:
        # Frozen Python ignores PYTHONIOENCODING; the GUI protocol is UTF-8.
        for stream in (sys.stdin, sys.stdout, sys.stderr):
            stream.reconfigure(encoding='utf-8', errors='replace')
        print(json.dumps({'type': 'worker_started', 'pid': os.getpid()}), flush=True)
        if sys.stdin.readline().strip() != 'start':
            return 130
        from muvluv_assistant.gui_worker import serve
        return serve(args[1:])
    if args[:1] == ['--browser-host']:
        from muvluv_assistant.browser_host import run
        return run(Path(args[1]), args[2])
    if args[:1] == ['--smoke-test']:
        from muvluv_assistant import __version__
        from muvluv_assistant.runtime import RESOURCES
        from muvluv_assistant.vision import Vision
        from muvluv_assistant.training import TrainingVision
        from muvluv_assistant.notices import NoticeVision
        from PySide6.QtWidgets import QApplication
        from muvluv_assistant.gui import AssistantApp
        from unittest.mock import patch
        from tempfile import TemporaryDirectory
        assets = RESOURCES / 'muvluv_assistant/assets/defaults'
        Vision.load(assets / 'maze/manifest.toml')
        TrainingVision.load(assets / 'training/manifest.toml')
        assert NoticeVision(assets / 'notices').templates
        assert (RESOURCES / 'extension/manifest.json').is_file()
        from muvluv_assistant.floors import FloorReader
        import cv2
        import numpy as np
        reference = cv2.imdecode(np.frombuffer((RESOURCES / 'muvluv_assistant/assets/floors/reference_040.png').read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        frame = np.full((720, 1280, 3), 255, np.uint8)
        frame[215:304,885:1172] = reference
        assert FloorReader().read(frame) == 40
        app = QApplication([])
        with TemporaryDirectory() as temp, patch('muvluv_assistant.gui.CONFIG', Path(temp) / 'gui.json'):
            window = AssistantApp(auto_inspect=False)
            window.closing = True
            window.timer.stop()
            window.close()
        print(json.dumps({'version': __version__, 'resources': 'ok', 'gui': 'ok'}))
        return 0
    if not args or args == ['--gui']:
        from muvluv_assistant.gui import main as gui
        return gui()
    from muvluv_assistant.__main__ import main as cli
    return cli(args)


if __name__ == '__main__':
    raise SystemExit(main())
