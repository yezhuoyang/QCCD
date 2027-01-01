"""Uses the installed package the way a person who ran `pip install` does.

Run it from a folder that is not the repository, with the Python the wheel was installed into and
nothing else.  Today the package imports and its two commands answer; making a machine still needs
the repository's `arch/` folder (issue 64), so that part joins this check when it is repaired.
"""

from __future__ import annotations

import subprocess
import sys
from importlib.metadata import version
from pathlib import Path

import qccd
from qccd import Machine


def main() -> None:
    where = Path(qccd.__file__).resolve().parent
    if "site-packages" not in where.parts:
        raise SystemExit(f"this is the source tree, not the installed package: {where}")
    command = Path(sys.executable).with_name("qccd" + (".exe" if sys.platform == "win32" else ""))
    for words in ([str(command)], [sys.executable, "-m", "qccd"]):
        out = subprocess.run([*words, "--help"], capture_output=True, text=True, timeout=120)
        if out.returncode or "usage: qccd" not in out.stdout:
            raise SystemExit(f"{' '.join(words)} --help failed:\n{out.stderr}")
    print(f"qccd {version('qccd')} works from {where}: {Machine.__name__} and both commands")


if __name__ == "__main__":
    main()
