"""Exercise the real packaged executable without opening a game browser."""
from pathlib import Path
import json
import os
from queue import Queue
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread

root = Path(__file__).resolve().parents[1]
exe = root / 'dist/muvluv-assistant' / ('muvluv-assistant.exe' if sys.platform == 'win32' else 'muvluv-assistant')
env = {**os.environ, 'QT_QPA_PLATFORM': 'offscreen', 'PYTHONIOENCODING': 'utf-8', 'MUVLUV_GUI_WORKER': '1'}
subprocess.run([str(exe), '--smoke-test'], env=env, check=True, timeout=45)
with TemporaryDirectory() as temp:
    process = subprocess.Popen([str(exe), '--worker', 'inspect', str(Path(temp) / 'empty-profile'), 'general'],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding='utf-8', env=env)
    output = Queue()
    def read():
        try:
            for line in process.stdout:
                output.put(json.loads(line))
        except Exception as error:
            output.put(error)
        finally:
            output.put(None)
    Thread(target=read, daemon=True).start()
    try:
        first = output.get(timeout=30)
        assert isinstance(first, dict) and first['type'] == 'worker_started', first
        process.stdin.write('start\n')
        process.stdin.flush()
        while True:
            event = output.get(timeout=30)
            assert isinstance(event, dict), event
            if event['type'] == 'finished':
                assert event['code'] == 1, event  # No running browser is expected.
                break
        process.stdin.close()
        assert process.wait(timeout=10) == 1
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=10)
        process.stdout.close()
        if not process.stdin.closed:
            process.stdin.close()
print('Packaged resources, GUI, worker UTF-8 protocol and Playwright driver passed.')
