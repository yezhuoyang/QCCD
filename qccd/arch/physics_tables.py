"""The published physics tables, `qccd-physics@N`: what each operation takes, heats and costs.

A machine document carries the blocks of one of them, and a release names the one its entries are priced by.
A published table is never edited: a change is the next number."""

from __future__ import annotations

import json
from pathlib import Path

FOLDER = Path(__file__).resolve().parents[1] / "workspace" / "physics"


def physics_table(physics_id: str) -> dict:
    """The table of that name, such as `qccd-physics@8`, read afresh: the caller may change its copy."""
    return json.loads((FOLDER / f"{physics_id}.json").read_text(encoding="utf-8"))


def physics_ids() -> list[str]:
    """The numbered tables, newest first."""
    return sorted((f.stem for f in FOLDER.glob("qccd-physics@*.json")), key=lambda i: -int(i.split("@")[1]))
