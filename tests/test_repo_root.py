"""One module knows where the repository's root is: `qccd.repo_paths`.

Fifty files used to count the folders up from themselves (`Path(__file__).resolve().parents[2]`),
so moving one file, or the whole package into `src/`, broke every one of them without a word:
the folder they then named existed, and was the wrong one.
"""

from __future__ import annotations

import re
from pathlib import Path

from qccd.repo_paths import PACKAGE, REPO

#: files that reach the folder above the package for another reason than the repository's files
OTHERWISE = {
    # the folder Python imports `qccd` from, handed to a child process
    "bench/contract.py", "procs.py", "repro/opt_cyclone.py", "review/engine.py",
    "workspace/installers.py", "workspace/runtime.py",
    # the same folder, to name the browser's modules by their import path
    "distributed/ir/web.py", "hamsim/lang/web.py",
    # run as a script by the commit hook and CI, before anything is installed
    "history/log.py",
}

#: `Path(__file__)` or `HERE` (the file's folder), then any steps up
STEPS = re.compile(r"(Path\(__file__\)(?:\.resolve\(\))?|\bHERE\b)((?:\.parents\[\d+\]|\.parent\b)+)")


def _reached(file: Path, start: str, steps: str) -> Path:
    at = file.parent if start == "HERE" else file
    for k in re.findall(r"\.parents\[(\d+)\]|\.parent\b", steps):
        at = at.parents[int(k or 0)]
    return at


def _counting(file: Path) -> bool:
    return any(_reached(file, *m.groups()) == PACKAGE.parent
               for m in STEPS.finditer(file.read_text(encoding="utf-8")))


def test_only_repo_paths_counts_the_folders_up_to_the_root():
    found = {p.relative_to(PACKAGE).as_posix() for p in PACKAGE.rglob("*.py")
             if "releases" not in p.parts and "__pycache__" not in p.parts and _counting(p)}
    assert found - OTHERWISE == set(), "import REPO (or PACKAGE, for the package's own files) from qccd.repo_paths"
    assert OTHERWISE - found == set(), "no longer needed in the list above"


def test_package_files_are_not_reached_through_the_root():
    through = re.compile(r'\b(?:REPO|ROOT|_REPO)\s*/\s*f?"qccd[/"]')
    found = {p.relative_to(PACKAGE).as_posix() for p in PACKAGE.rglob("*.py")
             if "releases" not in p.parts and through.search(p.read_text(encoding="utf-8"))}
    assert found == set(), "use qccd.repo_paths.PACKAGE"


def test_the_root_is_the_checkout():
    assert (REPO / "pyproject.toml").is_file() and (REPO / "arch").is_dir()
