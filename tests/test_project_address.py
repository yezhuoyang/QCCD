"""The project's public address is written once, in `qccd/project.py`.

It stood in about fifteen files when the repository moved to the QCCDStudio organisation
(2026-12-31), so a move meant finding each of them, and the set-up instructions of different
pages could name different branches.  A file that needs the address takes it from `qccd.project`.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from qccd import project

ROOT = Path(__file__).resolve().parents[1]
#: text a person reads outside the website, which cannot import: it may write the present address
DOCUMENTS = ("README.md", "CLAUDE.md", "CONTRIBUTING.md", "SECURITY.md", "CODE_OF_CONDUCT.md", "CHANGELOG.md",
             "docs/", "book/chapters/", "Codesign/", ".github/")
#: records of what was built, and from where: they keep the address of their day
RECORDS = ("qccd/workspace/toolchain.json", "qccd/workspace/releases/", "qccd/history/",
           "goals/goal3/results/", "tests/fixtures/")
HERE = "qccd/project.py"
ADDRESS = re.compile(r"github\.com/(?:yezhuoyang/QCCD|QCCDStudio/)", re.I)


def _files() -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z", "*.py", "*.js", "*.mjs", "*.html", "*.md", "*.lean", "*.toml", "*.yml"],
                         cwd=ROOT, capture_output=True, text=True, check=True).stdout
    built = ("BBResults/", "MemoryBoard/", "SmallCode/", "Reproduce/", "qccd/site/compiled/")
    return [f for f in out.split("\0") if f and not f.startswith(built) and (ROOT / f).is_file()]


def test_the_scan_sees_an_address():
    assert ADDRESS.search("git clone https://github.com/yezhuoyang/QCCD.git") and ADDRESS.search(project.REPOSITORY)
    assert HERE in _files()


def test_code_takes_the_address_from_one_place():
    wrong = [f for f in _files() if f not in (HERE, "tests/test_project_address.py")
             and not f.startswith(DOCUMENTS + RECORDS)
             and ADDRESS.search((ROOT / f).read_text(encoding="utf-8", errors="replace"))]
    assert not wrong, f"write `qccd.project.REPOSITORY` or `project.source(path)` instead of the address in: {wrong}"


def test_documents_name_the_present_address_and_the_folder_a_clone_makes():
    for f in _files():
        if f.startswith(("README.md", "docs/", "book/chapters/")):
            text = (ROOT / f).read_text(encoding="utf-8")
            assert "github.com/yezhuoyang/QCCD" not in text, f
            for m in re.finditer(r"git clone [^\n]*github\.com/QCCDStudio/\S+[^\n]*\n?([^\n]*)", text):
                assert f"cd {project.FOLDER}" in m.group(0), f"{f}: a clone is followed by `cd {project.FOLDER}`"
                assert " -b " not in m.group(0), f"{f}: a clone starts on `{project.BRANCH}`"


def test_every_page_s_set_up_starts_with_the_same_two_commands():
    from qccd.site import agentic, cowork
    from qccd.site.build import nav_html

    bar = nav_html(1, None, "[]")
    for page in (agentic._try_it(), cowork.studio_block("../")):
        assert project.REPOSITORY in page
    assert project.CLONE in agentic._try_it()
    assert project.CLONE.replace("\n", "\\n") in bar and project.source("docs/workspace.md") in bar
    for page in (bar, agentic._try_it(), cowork.studio_block("../")):
        assert not re.search(r"__(CLONE|WORKSPACE_DOC|COMPILER_README|REPOSITORY)__|cd QCCD\b", page)
