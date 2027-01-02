"""Printing to a terminal that lacks some of our characters.

A piped Windows console is cp1252, and a rule, a state or an agent's words carry "≤", "⟩" or "→".  Python
stops at the first character it cannot write; a command that calls `plain()` first prints a "?" there.
"""

from __future__ import annotations

import sys


def plain() -> None:
    """Print what can be printed rather than stop in the middle of the output."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):       # a stream a test or a notebook put there
            pass
