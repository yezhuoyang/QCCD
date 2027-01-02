"""What a study says about an entry, in the words its design page shows (`render_html(notes=...)`)."""
from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Mapping

from .render import _PAYLOAD_PATH

__all__ = ["DEMUX_ALT", "ENGINE_WORDS", "publishable", "study_notes"]

#: the words for qccdc's engines, as `<prefix>.stages.json` names them
ENGINE_WORDS = {"rotate": "rigid rotation (qccdc rotate)",
                "general": "the general router (qccdc compile)",
                "general-split": "the general router with split rounds (qccdc compile's fallback: "
                                 "an unroutable round runs in halves, the rest deferred)",
                "general-pieces": "the general router in pieces (qccdc compile's last fallback: a layer "
                                  "no single plan carries runs as several, one after another)",
                "racetrack": "the race track (qccdc compile's fallback)",
                "conveyor": "the conveyor router (the data stand still; the ancillas of a loop "
                            "turn and hop together)"}
#: the second order of the shim demultiplexer a study quotes its charging time at
DEMUX_ALT = 16


def study_notes(entry: Mapping, marks: list[dict], numbers: Mapping, index_href: str) -> dict:
    """The facts an entry was judged by, its claim, a link back to the index, and the marked steps."""
    facts = []
    if numbers.get("T_jones") is not None:
        facts.append(f"{numbers['T_jones']:.1f} ms (jones) / {numbers['T_transport']:.1f} ms (transport)")
    if numbers.get("batches"):
        facts.append(f"{numbers['batches']} batches, {numbers['hops']} hops")
    if numbers.get("ions_per_instruction"):
        facts.append(f"{numbers['ions_per_instruction']:.1f} ions per transport instruction")
    if "buildable" in numbers:
        facts.append("buildable" if numbers["buildable"] else
                     ("DRC clean, no wells" if numbers.get("drc_clean") else "not buildable"))
    if numbers.get("waveforms_max") is not None and numbers.get("shim_charge_ms") is not None:
        # what the programme asks of the control hardware
        bits = numbers.get("select_bits_per_cycle") or 0
        facts.append(f"up to {numbers['waveforms_max']} waveforms a cycle, "
                     + (f"{bits} select bits a cycle" if bits else "no select bits")
                     + f", shims {numbers['shim_charge_ms']:.1f} ms at 1:{numbers.get('demux_order')} "
                       f"/ {numbers.get('shim_charge_m16_ms', 0):.1f} ms at 1:{numbers.get('demux_alt', DEMUX_ALT)}")
    if numbers.get("recompiled"):
        facts.append(numbers["recompiled"])
    if numbers.get("compiled"):
        facts.append(numbers["compiled"])
    if numbers.get("engine"):
        facts.append("engine: " + ENGINE_WORDS.get(numbers["engine"], numbers["engine"]))
    if numbers.get("order_violations") == 0:
        facts.append("gate order kept: no operation starts before an earlier one on its qubit")
    elif numbers.get("order_violations"):
        facts.append(f"GATE ORDER BROKEN: {numbers['order_violations']} operations start before an "
                     "earlier one on their qubit")
    if numbers.get("r10"):
        facts.append("R10: Lean checker + tableau")
    elif numbers.get("r10") is False:
        facts.append((numbers.get("r10_verdict") or "R10 FAILED: the checker rejects the certificate")
                     .lstrip("-> ").strip())
    return {"title": entry["key"], "index": index_href, "facts": facts,
            "claim": entry.get("claim") or entry.get("refusal") or "", "marks": marks}


def publishable(arch):
    """The device as a page may carry it.  `render_html` refuses a page whose data names a file by its
    path in this repository (a reader cannot open it), and a derived device's provenance does
    (`derived_from: .../grid13x13.arch.json`).  Such a value keeps only the file's name; every other
    field, and the file on disk, are untouched."""
    prov = dict(arch.provenance or {})
    bare = {k: Path(v).name for k, v in prov.items() if isinstance(v, str) and _PAYLOAD_PATH.search(json.dumps(v))}
    return dataclasses.replace(arch, provenance={**prov, **bare}) if bare else arch
