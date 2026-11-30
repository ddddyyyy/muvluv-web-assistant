"""Keep the dedicated Chrome alive independently of CLI and GUI clients."""

import os
from pathlib import Path
import sys


def run(profile: Path, browser: str):
    from playwright.sync_api import sync_playwright, Error
    from .browser import _dedicated_profile, _launch_assistant_browser

    profile = _dedicated_profile(profile)
    profile.mkdir(parents=True, exist_ok=True)
    with (profile / "browser-host.lock").open("a+b") as lock:
        lock.seek(0, 2)
        if lock.tell() == 0:
            lock.write(b"0")
            lock.flush()
        lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return
        with sync_playwright() as playwright, _launch_assistant_browser(playwright.chromium, profile, browser) as context:
            while context.pages:
                page = context.pages[0]
                try:
                    page.wait_for_timeout(500)
                except Error:
                    if not page.is_closed():
                        raise


if __name__ == "__main__":
    run(Path(sys.argv[1]), sys.argv[2])
