"""The boards' rows as the website shows them: which are ranked, which are set apart, what a row is called."""

from __future__ import annotations

import json
import re
from pathlib import Path

from ..repo_paths import REPO

TASKS = REPO / "tasks"

#: The ranking pages' family colours (bb_studio.py's FAMHEX); everything else is grey.
FAMHEX = {"ring + docks": "#2a78d6", "lattice": "#eb6834", "torus": "#1baf7a", "random graph": "#4a3aa7"}
GREY = "#8a8985"

#: An absolute path, as a board's record writes it on whichever machine built it: a drive
#: letter, a POSIX home, or a UNC share.
_ABS_PATH = re.compile(r"^(?:[A-Za-z]:[\\/]|/(?:home|Users|root|tmp|c)/|\\\\)")


def round_ms(r: dict):
    return (r.get("numbers") or {}).get("T_jones")


def fam_color(f: str) -> str:
    return FAMHEX.get(f, GREY)


def short_name(r: dict) -> str:
    """The design's name: the row's short name, else its key without the rank prefix."""
    return r.get("short") or re.sub(r"^\d+_", "", r["key"])


def tasks() -> list[dict]:
    out = []
    for p in sorted(TASKS.glob("*/task.json")):
        t = json.loads(p.read_text(encoding="utf-8"))
        t["dir"] = p.parent
        seed = REPO / t["seed"]
        rows = (json.loads((seed / "manifest.json").read_text(encoding="utf-8"))
                if (seed / "manifest.json").exists() else [])
        # a design that fails any rule is disqualified: not ranked and not searchable; its
        # task page lists it apart, with the rules it breaks (the user's decision of
        # 2026-10-20 -- before, it was not published at all)
        # a device over the task's hardware budget is disqualified the same way: the board
        # scripts record the official grader's own verdict (DEVICE.OVER_BUDGET, #15)
        # an entry marked `restricted` is unpublished work: it is on no page a visitor can
        # fetch.  The board with it is built under the area its permission guards (below).
        t["restricted"] = sorted({r["restricted"] for r in rows if r.get("restricted")})
        t["all_rows"] = rows
        rows = [r for r in rows if not r.get("restricted")]
        t["disqualified"] = [r for r in rows if r.get("rules_failed") or r.get("over_budget")]
        t["rows"] = [r for r in rows if not (r.get("rules_failed") or r.get("over_budget"))]
        t["seed_dir"] = seed
        out.append(t)
    out.sort(key=lambda t: t.get("order", 99))
    return out


def public_paths(obj, _key: str | None = None):
    """A board's record as it is published: every absolute path in it, every value of a path
    key (`arch`, `prefix`, `qasm`, `cooled` -- repo-relative in the records since
    `qccd.repo_paths`), and a `Path` that `default=str` would spell out, becomes the file's
    own name.  The name says which artifact a row came from; the path would say whose disk
    it was on, or where in a tree the reader does not have."""
    from ..repo_paths import PATH_KEYS
    if isinstance(obj, dict):
        return {k: public_paths(v, k) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [public_paths(v, _key) for v in obj]
    if isinstance(obj, Path):
        return obj.name
    if isinstance(obj, str) and (_ABS_PATH.match(obj) or (_key in PATH_KEYS and re.search(r"[\\/]", obj))):
        return re.split(r"[\\/]+", obj.rstrip("\\/"))[-1]
    return obj


def entry_ok(r: dict) -> bool:
    return r.get("status") == "ok" and not r.get("rules_failed")


def proved(r: dict) -> bool:
    return bool((r.get("numbers") or {}).get("r10") or r.get("r10"))
