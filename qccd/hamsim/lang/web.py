"""The checker as a page calls it: JSON text in, JSON text out.

A co-design's design page lets its reader edit the three programs and check them again where
they are read (the Layers view, qccd/viz/js/layers.js).  The page runs this module in the browser
(Pyodide, the runtime the Debug page serves):
`bundle()` is every source file it needs -- the languages, the code family and the GF(2)
arithmetic under them, nothing else of the repository -- and `check` is the one call.

    request   {"texts": {"ham", "lq", "qec"}, "files": {"ham", "lq", "qec"},
               "lower": bool,            write the logical circuit again from the Hamiltonian first
               "circuit": [[name, [qubit, ...]], ...] | null,   the circuit the page's machine
               "op_ids": [int, ...] | null,                     programme was compiled from
               "compiled", "machine", "note", "step"}           (`stack.payload`'s own words)
    answer    the page's layers (`stack.payload`), with "texts" (as checked), "ok" and, when the
              programs pass, "counts": the physical operations of one step

A text that does not parse, an instruction the code cannot perform, a layer the code cannot do:
each comes back as a failed check on its layer, with its line.  Nothing raises.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

__all__ = ["check", "bundle", "FILES"]

#: what the page's Python needs: package markers are written empty (the real ones import the
#: whole compiler), every other file as it is
FILES = ("qccd/__init__.py", "qccd/gadget/__init__.py", "qccd/gadget/gf2.py", "qccd/gadget/codes.py",
         "qccd/hamsim/__init__.py", "qccd/hamsim/bicycle.py",
         "qccd/hamsim/lang/__init__.py", "qccd/hamsim/lang/pauli.py", "qccd/hamsim/lang/lex.py",
         "qccd/hamsim/lang/ham.py", "qccd/hamsim/lang/qec.py", "qccd/hamsim/lang/logical.py",
         "qccd/hamsim/lang/compile.py", "qccd/hamsim/lang/stack.py", "qccd/hamsim/lang/web.py")
_EMPTY = ("qccd/__init__.py", "qccd/gadget/__init__.py", "qccd/hamsim/__init__.py")


def bundle() -> dict[str, str]:
    """{path: source} of `FILES`, as the page's worker writes them before importing this module."""
    root = Path(__file__).resolve().parents[3]
    return {rel: "" if rel in _EMPTY else (root / rel).read_text(encoding="utf-8").replace("\r\n", "\n")
            for rel in FILES}


def check(request: str) -> str:
    from . import compile as comp, ham as hamlang, qec as qeclang, stack
    from .lex import LangError
    t0 = time.time()
    req = json.loads(request)
    texts = {k: str(req["texts"].get(k, "")).replace("\r\n", "\n") for k in ("ham", "lq", "qec")}
    files = {"ham": "edited.ham", "lq": "edited.lq", "qec": "edited.qec", **(req.get("files") or {})}
    refused = None
    if req.get("lower"):
        # the logical circuit, written again from the Hamiltonian for the same design: its head
        # (the protocol file, the blocks, where each spin starts) is kept, its body replaced
        try:
            texts["lq"] = comp.lower(hamlang.parse(texts["ham"]), qeclang.parse(texts["qec"]), comp.head_of(texts["lq"]))
        except comp.CompileError as e:
            refused = {"ok": False, "claim": "the code can perform this Hamiltonian's product formula", "how": e.reason,
                       "line": e.line}
        except LangError:
            pass                                   # a text that does not parse: `load` says where
    st = stack.load(files["ham"], files["lq"], files["qec"], texts=texts)
    circuit = req.get("circuit")
    out = stack.payload(st, [(str(c[0]), tuple(int(x) for x in c[1]), *c[2:3]) for c in circuit] if circuit else None,
                        op_ids=req.get("op_ids") or None, compiled=req.get("compiled") or "syndrome",
                        machine=req.get("machine") or "", note=req.get("note") or "", step=req.get("step") or None)
    if refused:
        out["layers"][0]["checks"].append(refused)
    out["texts"] = texts
    out["ok"] = st.ok and not refused
    if out["ok"]:
        try:
            out["counts"] = st.gate_counts()
        except LangError:
            pass
    out["seconds"] = round(time.time() - t0, 2)
    return json.dumps(out, separators=(",", ":"))
