"""The workspace's lockfile, `qccd.lock.json`: which workspace this folder is, and the evaluator and
the schemas it was made with.  A lockfile of version 1 also pins one task release."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Mapping

from ..jsonsafe import strict_loads
from ..releases import ReleaseError, TaskRelease

__all__ = ["LOCK_NAME", "read_lock", "write_lock"]

LOCK_NAME = "qccd.lock.json"


def write_lock(root: Path, release: TaskRelease | None, workspace_id: str, *,
               evaluator: Mapping, schemas: Mapping, mode: str = "task") -> Path:
    """Version 2 (a general workspace, no board) unless a release is named: then version 1, the
    old pinned form (kept for tools that still make one)."""
    if release is None:
        lock = {"kind": "qccd.lock", "version": 2, "workspace_id": workspace_id,
                "evaluator": dict(evaluator), "schemas": dict(schemas)}
        p = Path(root) / LOCK_NAME
        p.write_text(json.dumps(lock, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return p
    lock = {
        "kind": "qccd.lock", "version": 1,
        "workspace_id": workspace_id,
        "mode": mode,                       # task | exploratory
        "task": {"id": release.id, "digest": release.digest,
                 "circuit_digest": release.manifest["circuit"]["digest"],
                 "physics_digest": release.manifest["physics"]["digest"]},
        "evaluator": dict(evaluator),
        "schemas": dict(schemas),
        "numerical_policy": release.manifest.get("numerical_policy"),
    }
    p = Path(root) / LOCK_NAME
    p.write_text(json.dumps(lock, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return p


def read_lock(root: Path) -> dict:
    p = Path(root) / LOCK_NAME
    lock = strict_loads(p.read_bytes())
    if lock.get("kind") != "qccd.lock" or lock.get("version") not in (1, 2):
        raise ReleaseError(f"{p}: not a qccd.lock (v1 or v2)")
    return lock
