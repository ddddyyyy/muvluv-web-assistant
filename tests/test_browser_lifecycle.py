import os
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest


@unittest.skipUnless(os.environ.get("MUVLUV_TEST_BROWSER"), "set MUVLUV_TEST_BROWSER=1 to launch Chrome")
class BrowserLifecycleTests(unittest.TestCase):
    def test_browser_survives_client_exit_and_legacy_endpoint_discovery(self):
        with TemporaryDirectory() as directory:
            profile = Path(directory) / "persistent game"
            first = """
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright
from muvluv_assistant.browser import open_assistant_browser
import muvluv_assistant.browser as browser_module
original_popen = browser_module.subprocess.Popen
def observe_host(args, *positional, **options):
    if args[1:3] == ["-m", "muvluv_assistant.browser_host"]:
        probe = (
            "import ctypes,json,os,sys; from pathlib import Path; "
            "profile=Path(sys.argv[1]); "
            "data={'has_console': bool(ctypes.windll.kernel32.GetConsoleWindow()) if os.name=='nt' else False, 'executable':sys.executable}; "
            "(profile/'host-console.json').write_text(json.dumps(data)); "
            "from muvluv_assistant.browser_host import run; run(profile,sys.argv[2])"
        )
        args = [args[0], "-c", probe, *args[3:]]
    return original_popen(args, *positional, **options)
browser_module.subprocess.Popen = observe_host
with sync_playwright() as p, open_assistant_browser(p.chromium, Path(sys.argv[1]), "chrome") as context:
    context.pages[0].goto("data:text/html,<title>Persistent test</title>")
    context.pages[0].evaluate("window.sessionProbe = 73")
"""
            second = """
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright
from muvluv_assistant.browser import open_assistant_browser
with sync_playwright() as p, open_assistant_browser(p.chromium, Path(sys.argv[1]), "chrome") as context:
    assert context.pages[0].evaluate("window.sessionProbe") == 73
"""
            try:
                subprocess.run([sys.executable, "-c", first, str(profile)], check=True, timeout=45)
                if os.name == "nt":
                    console = json.loads((profile / "host-console.json").read_text())
                    self.assertFalse(console["has_console"])
                    if Path(sys.executable).with_name("pythonw.exe").is_file():
                        self.assertEqual(Path(console["executable"]).name.casefold(), "pythonw.exe")
                # Older launchers may have only Chrome's DevToolsActivePort file.
                (profile / "assistant-endpoint").unlink()
                subprocess.run([sys.executable, "-c", second, str(profile)], check=True, timeout=15)
                subprocess.run([sys.executable, "-c", second, str(profile)], check=True, timeout=15)
            finally:
                from muvluv_assistant.gui_worker import close_browser
                close_browser([str(profile)], lambda *args, **kwargs: None)
                deadline = monotonic() + 15
                while True:
                    try:
                        with (profile / "browser-host.lock").open("r+b") as file:
                            if os.name == "nt":
                                import msvcrt
                                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
                                msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)
                            else:
                                import fcntl
                                fcntl.flock(file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                                fcntl.flock(file.fileno(), fcntl.LOCK_UN)
                        # Native browser/driver handles may close after the host
                        # releases its lock during interpreter shutdown.
                        source = profile / "assistant-browser.log"
                        if source.exists():
                            source.rename(profile / "closed-browser.log")
                        break
                    except OSError:
                        if monotonic() > deadline:
                            raise
                        sleep(.1)
