"""No control character hides in a source file.

A shell or a tool can turn the two characters `\\b` into one backspace.  An editor shows nothing wrong, and a
pattern that holds it matches nothing: a test written that way passed for months without testing anything.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEXT = ("*.py", "*.js", "*.mjs", "*.ts", "*.css", "*.html", "*.md", "*.toml", "*.yml", "*.sh", "*.ml", "*.lean")
#: every control character except tab, line feed and carriage return
CONTROL = re.compile(rb"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def test_no_source_file_holds_a_control_character():
    files = subprocess.run(["git", "ls-files", "-z", "--", *TEXT], cwd=ROOT, capture_output=True, check=True).stdout
    found = []
    for name in files.decode("utf-8").split("\0"):
        path = ROOT / name
        if name and path.is_file():
            found += [f"{name}:{n}" for n, line in enumerate(path.read_bytes().split(b"\n"), 1) if CONTROL.search(line)]
    assert not found, "write the character as an escape: " + ", ".join(found[:20])
