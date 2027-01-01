"""What a design page shows of the stim circuit its logical error rate was sampled from.

The circuit is written from the hardware program, instruction by instruction, by the noise model's
text (`extract`).  `view` puts that circuit beside the estimate and the error budget, as the data
`qccd.viz.render.render_html(stim=...)` draws: one block per instruction, with what its noise was
priced from.  The page is the one place a reader can check the number against its circuit.
"""
from __future__ import annotations

import re
from typing import Any, Mapping

from ..compile.decode import insert_decodes
from ..ir.tsir import TSIR
from .extract import Extraction
from .noise import describe
from .reproduce import decoder_label

__all__ = ["budget_rows", "view"]

#: the parts of the circuit that no instruction of the program stands behind
_GRADERS_OWN = {"prepare": "prepare", "readout": "final data readout (appended by the grader)",
                "detectors": "detectors and the logical observable"}
#: what writes a line that is not noise (`Extraction.origin`)
_NOT_NOISE = ("translation", "detectors")
_WHAT = {"simd": "transport", "gate": "gate", "cool": "cooling", "measure": "measure", "reset": "reset", "init": "load"}
_UNIT = {"simd": "ion(s) move", "gate": "operand(s)", "measure": "ion(s)", "reset": "ion(s)"}


def _heading(ins) -> str:
    """An instruction in a few words: what it is, its gate, and how many ions it works on."""
    gate = getattr(ins, "gate", None) or getattr(ins, "cls", None) or ""
    n = next((len(v) for v in (getattr(ins, k, None) for k in ("participants", "pairs", "ions")) if v), 0)
    unit = _UNIT.get(ins.type)
    return _WHAT.get(ins.type, ins.type) + (f" {gate}" if gate else "") + (f" · {n} {unit}" if n and unit else "")


def budget_rows(noise_id: str) -> dict[str, dict[str, list[str]]]:
    """Each line of the error budget, as the noise model's text names it: the titles of the clauses
    that book it, the stim operations they write, and the clauses themselves."""
    out: dict[str, dict[str, list[str]]] = {}
    for c in describe(noise_id)["clauses"]:
        op = re.search(r":\s*([A-Z][A-Z0-9_]*)\(", c["clause"])
        for line in c["budget"]:
            row = out.setdefault(line, {"titles": [], "ops": [], "clauses": []})
            title = c["title"] + (f" ({line})" if len(c["budget"]) > 1 else "")
            if title not in row["titles"]:
                row["titles"].append(title)
            if op and op.group(1) not in row["ops"]:
                row["ops"].append(op.group(1))
            row["clauses"].append(c["clause"] + (f"  [{c['source']}]" if c.get("source") else ""))
    return out


def view(circuit: Extraction, program: TSIR, *, name: str, noise: str, estimate: Mapping[str, Any],
         sampling: Mapping[str, Any] | None = None, links: Mapping[str, str] | None = None) -> dict:
    """The data of the page's stim view.  `program` is the one `circuit` was extracted from, before
    the decoder's calls are put in; `sampling` is the board's sampling budget, which its decoder's
    label reads; `links` say where the page finds the noise model and the Evaluation page."""
    by_id = {ins.id: ins for ins in program.instructions}
    step = {ins.id: i for i, ins in enumerate(insert_decodes(program).instructions)}   # the page shows this one
    blocks = []
    for t in circuit.trace:
        ins = by_id.get(t["id"]) if t["id"] is not None else None
        blocks.append({"step": step.get(t["id"]) if ins is not None else None,
                       "head": _heading(ins) if ins is not None else _GRADERS_OWN.get(t["type"], t["type"]),
                       "why": t["why"], "stim": circuit.lines[t["a"]:t["b"]],
                       "noise": [i - t["a"] for i in range(t["a"], t["b"]) if circuit.origin[i] not in _NOT_NOISE]})
    named = budget_rows(noise)
    return {
        "v": 1, "name": name, "noise": noise, "decoder": decoder_label(estimate, sampling),
        "ler": {k: estimate[k] for k in ("per_round", "per_round_lo", "per_round_hi", "errors", "shots", "rounds", "seed")},
        "stats": {k: circuit.stats.get(k) for k in ("detectors", "ions", "nbar_max", "chain_max")},
        "budget": [{"line": k, "errors": v, **named.get(k, {"titles": [], "ops": [], "clauses": []})}
                   for k, v in circuit.budget.items()],
        "total": sum(circuit.budget.values()), "links": dict(links or {}), "blocks": blocks,
    }
