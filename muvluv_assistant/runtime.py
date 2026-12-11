"""Separate packaged resources from the writable portable workspace."""

from pathlib import Path
import sys

FROZEN = bool(getattr(sys, "frozen", False))
RESOURCES = Path(__file__).resolve().parents[1]
WORKSPACE = Path(sys.executable).resolve().parent if FROZEN else RESOURCES


def executable_command(mode, *args):
    executable = WORKSPACE / ("muvluv-assistant.exe" if sys.platform == "win32" else "muvluv-assistant")
    return [str(executable), mode, *map(str, args)]
