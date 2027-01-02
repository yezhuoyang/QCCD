"""What a machine is made of besides its geometry, taken from a reference machine.

A generator (`qccd.arch.generators`) draws traps, rails and junctions.  The zone types, the curves of
the primitives and the control block come from a template: a machine under `arch/`, or a document.

    template_doc(template)                      those blocks, as a document of one's own
    generated(generator, params, name=...)      the machine: a template's blocks on a generated geometry
"""
from __future__ import annotations

import copy
import json
from functools import lru_cache
from pathlib import Path
from typing import Mapping

from ..repo_paths import REPO
from .device import Architecture

__all__ = ["DEFAULT_TEMPLATE", "generated", "template_doc"]

#: the template of a machine that names none, so that it starts from sourced numbers.  The one
#: definition: `render.py` puts it in a page's data, where the browser reads it
DEFAULT_TEMPLATE = "ring144_24v"


def template_doc(template: str | Mapping | None = None) -> dict:
    """The zone types, primitive curves and control block to build a machine on: those of the machine
    named (under `arch/`, or a path), of a document given whole, or of `DEFAULT_TEMPLATE`."""
    if isinstance(template, Mapping):
        return dict(template)
    # a copy, nested blocks too: a shallow one let one machine's edit reach the next
    return copy.deepcopy(_read(str(template or DEFAULT_TEMPLATE)))


@lru_cache(maxsize=None)
def _read(name: str) -> dict:
    path = Path(name) if Path(name).exists() else REPO / "arch" / f"{name}.arch.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    return {k: v for k, v in doc.items() if k not in ("geometry", "name", "description", "provenance")}


def generated(generator: str, params: Mapping, *, name: str, template: str | Mapping | None = None) -> Architecture:
    return Architecture.from_json({**template_doc(template), "name": name,
                                   "geometry": {"generator": generator, "params": dict(params)}})
