"""Where the project lives: its public addresses, written once.

Every page, kit and record that names the repository takes the name from here, so a move
(the last one: 2026-12-31, from a personal account to the QCCDStudio organisation) is a change
of this file.  `tests/test_project_address.py` fails when another file writes the address itself.
"""

from __future__ import annotations

__all__ = ["REPOSITORY", "BRANCH", "FOLDER", "CLONE", "source"]

#: the repository on GitHub
REPOSITORY = "https://github.com/QCCDStudio/qccdstudio"
#: the branch every change is merged into, and the one a clone starts on
BRANCH = "main"
#: the folder `git clone` makes
FOLDER = REPOSITORY.rsplit("/", 1)[1]
#: the two commands a set-up starts with
CLONE = f"git clone {REPOSITORY}\ncd {FOLDER}"


def source(path: str) -> str:
    """The address of a file of the repository, as GitHub shows it: `source("docs/workspace.md")`."""
    return f"{REPOSITORY}/blob/{BRANCH}/{path}"
