"""QCCD workspaces: local-first, agent-native co-design around the studio.

Layers, from the inside out:

    design, operations    the studio's record model, replayed by the toolchain's whitelists
    core, collab, results the application layer: revisions and change sets, prompts and
                          delivery, jobs and immutable local submissions (`app.Workspace`)
    evaluator, bundle     grade(task_release, bundle, profile) -> report, transport-free
    service               the local HTTP + server-sent-events API Studio and adapters use
    mcp_server            a thin stdio MCP adapter onto the service
    agents/               session adapters (Codex app-server, Claude Code, Cursor, channel, pull)
    official/             the independent submission service and its workers

Nothing below `service` imports FastAPI, the MCP SDK or any agent client, so the design
and grading layers run under the plain standard-library toolchain.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

__all__ = ["evaluator_identity", "schema_versions", "EVALUATOR_NAME", "EVALUATOR_VERSION",
           "open_workspace", "init_workspace"]

EVALUATOR_NAME = "qccd-reference-evaluator"
EVALUATOR_VERSION = "1.0.0"

_PKG = Path(__file__).resolve().parent.parent


#: What a verdict depends on: the code and data that judge a submission (`evaluator`) and a
#: compiler (`bench`), whoever calls them.  `tests/test_evaluator_digest.py` follows the
#: evaluator's imports and fails when one of them is not here.
_JUDGES = ("arch", "author", "bench", "codes", "compile", "cost", "evalset", "ir", "phys", "qec", "ruleset",
           "sim", "verify", "api.py", "jsonsafe.py", "procs.py", "releases.py", "repo_paths.py", "toolchain.py",
           "workspace/bundle.py", "workspace/evaluator.py", "workspace/metrics.py")


def _source_files() -> list[Path]:
    """The files of `_JUDGES`: the modules, and the rule sets, metrics and tables they read."""
    found: list[Path] = []
    for name in _JUDGES:
        p = _PKG / name
        found += [p] if p.is_file() else sorted(f for f in p.rglob("*") if f.is_file() and "__pycache__" not in f.parts)
    return found


def _source_digest() -> str:
    """Digest of the files a report's numbers come from: change one and it is a different evaluator."""
    h = hashlib.sha256()
    for f in _source_files():
        h.update(f.relative_to(_PKG).as_posix().encode())
        h.update(f.read_bytes().replace(b"\r\n", b"\n"))
    return "sha256:" + h.hexdigest()


def evaluator_identity() -> dict:
    return {"name": EVALUATOR_NAME, "version": EVALUATOR_VERSION, "source_digest": _source_digest()}


def schema_versions() -> dict:
    from ..arch.schema import SCHEMA_VERSION as ARCH
    from .core import CONTRACT_VERSION
    return {"arch": ARCH, "studio": "1", "contract": CONTRACT_VERSION, "bundle": "1", "report": "1"}


def open_workspace(root):
    from .app import Workspace
    return Workspace(root)


def init_workspace(root, release_ref: str, **kw):
    from .app import Workspace
    return Workspace.init(root, release_ref, **kw)
