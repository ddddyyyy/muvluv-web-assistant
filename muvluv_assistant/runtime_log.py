"""Timestamp human-readable runtime output at its display boundary."""

import builtins
from datetime import datetime
import sys


def timestamp_lines(text: str) -> str:
    stamp = datetime.now().astimezone().strftime("[%Y-%m-%d %H:%M:%S]")
    return "\n".join(f"{stamp} {line}" if line else line for line in text.split("\n"))


def log(*values, sep=" ", end="\n", file=None, flush=False):
    stream = sys.stdout if file is None else file
    text = sep.join(str(value) for value in values)
    # GUI workers parse raw lines into status events. The GUI timestamps the
    # resulting display text, leaving that transport and its parser intact.
    if not getattr(stream, "structured_logs", False):
        text = timestamp_lines(text)
    builtins.print(text, end=end, file=stream, flush=flush)
