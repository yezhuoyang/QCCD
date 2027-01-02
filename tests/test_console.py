"""A command's output may hold a character the terminal lacks: the command prints on."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
#: the sections that write data, not messages, set the encoding themselves
DATA = {"crypto", "hamsim", "distributed"}


def _run(*args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0", "PYTHONPATH": str(ROOT)}
    return subprocess.run([sys.executable, "-m", *args], capture_output=True, env=env, cwd=ROOT, timeout=120)


def test_a_command_prints_on_past_a_character_the_terminal_lacks():
    done = _run("qccd.gadget", "places")              # its states are written |+⟩
    assert done.returncode == 0, done.stderr.decode("cp1252")[-800:]
    assert b"|+? exactly" in done.stdout


@pytest.mark.parametrize("file", sorted(p for p in (ROOT / "qccd").glob("*/__main__.py")), ids=lambda p: p.parent.name)
def test_every_program_of_the_package_starts_that_way(file):
    text = file.read_text(encoding="utf-8")
    if file.parent.name in DATA or "def main" not in text:
        pytest.skip("writes data, or hands over to the command line")
    assert re.search(r"def main\(argv=None\) -> int:\n(?:    \"\"\".*\"\"\"\n)?    console\.plain\(\)\n", text)
