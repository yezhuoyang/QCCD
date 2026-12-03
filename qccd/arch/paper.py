"""The paper's timing and noise table, applied to a machine's real geometry: how every Goal 3
machine is priced, by the sweep that compiles the campaign and by the grader that judges a design.

The paper (Sec. "Error model", Table "Timing and noise parameters for the Helios-based
simulations", as of 2026-12-01) prices transport by rows that hold for every architecture:

=====================  ===========================  =======================================
row                    time                         heat (quanta added to the moving ion)
=====================  ===========================  =======================================
linear shuttle, d      d / 4 m/s                    kappa_lin d, kappa_lin = Gamma_bg / v
junction crossing      at most 1 us                 4e-3 (background-subtracted)
split / merge          80 us each                   1 each
in-chain swap          200 us                       2
global cooling         3 ms                         to the cooled state
=====================  ===========================  =======================================

with the gates, readout, reset and the idle channels in `qccd-noise@6`.  The numbers live in
`qccd/workspace/physics/qccd-physics@6.json`; this module only composes them.  (qccd-physics@5 and
qccd-noise@5, which release 2 pins, are composed as they were: see `primitives`' `composition`.)

**Background heating is the shuttle's heat.**  kappa_lin = Gamma_bg / v says a shuttle heats an
ion at the background rate over its time, so the machine heats every ion at Gamma_bg = 29
quanta/s (Burton 2023, Fig. 3), at rest or moving (the user's choice, 2026-12-01), and a rail adds
no heat of its own: at 4 m/s a 250 um rail takes 62.5 us and so 1.8e-3 quanta.

**Each rail its real length.**  `machine` writes every segment's length in micrometres, from the
sizes of the elements it joins (`qccd.arch.sizes`, the team's slide of 2026-11-30), and declares
`shuttle_speed` = 4 m/s at 1 um a unit, so `CorrectedModel.move` (and the page's twin of it)
times each rail as its length over the speed.  A length a design writes itself is not used: the
geometry is measured, not declared.  A machine of no known family is measured at the default
technology's trap pitch (464 um a drawing unit).

**Each architecture's own steps are composed from the rows** (the user's choice, 2026-12-01),
none from the architecture deck's own numbers:

* C2LR swap-or-stay: the slide's 750 um of travel at 4 m/s (187.5 us); a swapped ion crosses
  the junction once (4e-3), a staying one does not (0).
* C2LR reorder-or-not: a crystal reversed in its well is an in-chain swap, 200 us and 2 quanta;
  one left alone pays nothing but the step's time.
* WISE swap step: the pair merges, swaps in its well and splits (80 + 200 + 80 us), its ions
  travel their path at 4 m/s, and each junction zone crossed adds 1 us.  The split's and merge's
  heat is charged on the routes, as every move's is; the in-chain swap's 2 quanta are not
  charged, since the split and merge already put every swapped ion over the gate's budget of 1
  quantum (rule R7), so it is cooled before its next gate whatever it carries and no number can
  change.  Its gates, readout and resets take the table's times: qccd-physics@6 has no 384 us
  shim charge before a layer and no residual drive (qccd-physics@5 had both).
* Cyclone: an ancilla leaving its trap first reaches the trap's end by in-chain swaps, each a
  `swap` instruction of the programme's own at the table's 200 us and 2 quanta (rule R42; until
  2026-12-03 one swap was folded into every split, 80 + 200 us); its split is the table's 80 us and 1
  quantum, and its gate the table's 70 us however long the chain (qccd-physics@5 kept deck T4's
  chain-length law).  A ring corner is a bend (R18), priced by its length.
* Every family: an ion leaves a chain only from its end (R42), so a programme on any machine that
  needs a reorder writes swaps, each priced by the in-chain swap row.
* Helios, Conveyor, Grid: their rails, junctions, splits and merges, as above.
"""

from __future__ import annotations

import copy
import json
import math
from pathlib import Path
from typing import Mapping

__all__ = ["PHYSICS_ID", "PRICING", "SPEED_M_S", "physics", "family_of", "params_of", "lengths_um", "primitives",
           "machine", "SOURCE"]

PHYSICS_ID = "qccd-physics@6"
#: what a release's physics says to be priced this way (`qccd.workspace.tasks.scored_device`)
PRICING = "paper"
SPEED_M_S = 4.0
SOURCE = "the paper's Helios-based timing and noise table (tab:error_model, as of 2026-12-01)"
_FILE = Path(__file__).resolve().parents[1] / "workspace" / "physics" / f"{PHYSICS_ID}.json"


def physics() -> dict:
    """The table as a machine's physics blocks (primitives, heating, species, budget)."""
    return json.loads(_FILE.read_text(encoding="utf-8"))


def family_of(doc: Mapping) -> str | None:
    """Which of the six Goal 3 architectures a machine document is, from what it declares, or None."""
    ctl = doc.get("control") or {}
    geo = doc.get("geometry") or {}
    fam = str((geo.get("params") or {}).get("family") or "").lower()
    if str(ctl.get("model", "")) == "c2lr":
        return "C2LR"
    if fam in ("wise", "cyclone", "helios"):
        return {"wise": "WISE", "cyclone": "Cyclone", "helios": "Helios"}[fam]
    extra = (ctl.get("classes") or {}).get("extra") or []
    if any(isinstance(c, Mapping) and c.get("id") == "conveyor" for c in extra):
        return "Conveyor"
    if (geo.get("kind") or geo.get("generator")) == "grid":
        return "Grid"
    return None


def params_of(doc: Mapping, family: str) -> dict:
    """The parameters `qccd.arch.sizes` needs for `family`: Cyclone's ions per trap (its traps'
    capacity), WISE's zones per cell."""
    geo = doc.get("geometry") or {}
    p = dict(geo.get("params") or {})
    if family == "Cyclone" and not p.get("n"):
        p["n"] = int(p.get("ions_per_trap") or max(int(n.get("capacity") or 0) for n in geo.get("nodes") or ()
                                                   if n.get("kind") != "junction"))
    return p


def lengths_um(doc: Mapping, family: str | None = None, params: Mapping | None = None) -> dict[str, float]:
    """Every segment's real length in um: from its family's element sizes, or, for a machine of no
    known family, its drawn length at the default technology's trap pitch."""
    from . import sizes as S
    from .speed import pitch_um
    if family is not None:
        return S.segment_um(doc, family, params_of(doc, family) if params is None else params)
    pitch = pitch_um()
    return {sg["id"]: float(sg.get("length", 1.0)) * pitch for sg in (doc.get("geometry") or {}).get("segments") or ()}


def _point(prims: Mapping, key: str) -> dict:
    return prims[key]["curve"][0]


def primitives(base: Mapping, family: str | None, params: Mapping | None = None,
               composition: Mapping | None = None) -> dict:
    """`base` (a physics document's primitives) with `family`'s own steps composed from the table.

    `composition` is the physics document's block of that name.  qccd-physics@6 sets
    `wise_layer_shim` and `cyclone_chain_law` false: every operation takes the table's duration
    on every architecture, as the paper says (the user, 2026-12-01).  Absent (qccd-physics@5, which
    release 2 pins), both stay on: WISE's 384 us shim before every layer and its residual drive,
    Cyclone's chain-length gate law."""
    comp = {"wise_layer_shim": True, "cyclone_chain_law": True, **dict(composition or {})}
    table_ops = {k: copy.deepcopy(dict(base[k])) for k in ("1q_gate", "ms_gate", "measure", "reset")}
    from . import sizes as S
    out = copy.deepcopy(dict(base))
    v = float(out["shuttle_speed"]["speed_m_s"])
    split, merge, swap = (_point(out, k) for k in ("split", "merge", "ion_swap"))
    junction = out["junction_cross"]["curve_by_degree"]["3"][0]
    if family is not None:
        # the rail a reader of the `shuttle_segment` point sees: the family's most common one (every
        # rail is timed by its own length through `shuttle_speed`)
        from .speed import _typical_rail_um
        um = _typical_rail_um(family, params)
        rail = _point(out, "shuttle_segment")
        rail["us"] = um / v
        rail["label"] = (f"a linear shuttle at {v:g} m/s: {um:g} um, {family}'s most common rail, {um / v:.4g} us; every "
                         "rail its own length (shuttle_speed); no heat of its own, the background's over its time")
    rail_point = copy.deepcopy(out["shuttle_segment"])
    if family in ("C2LR", "Grid"):
        travel = S.C2LR_SWAP_UM / v
        out["swap_or_stay"] = {
            "us": travel, "quanta_swap": float(junction["quanta"]), "quanta_stay": 0.0,
            "note": f"{S.C2LR_SWAP_UM:g} um of travel at {v:g} m/s ({travel:g} us); a swapped ion crosses the junction "
                    "once, a staying one does not; heat beyond that is the background over the step's time",
            "source": f"{SOURCE}: linear shuttle and junction crossing; {S.SLIDE} (750 um, Delaney 2024)"}
        out["reorder_or_not"] = {
            "us": float(swap["us"]), "quanta": 0.0, "quanta_reverse": float(swap["quanta"]), "quanta_stay": 0.0,
            "note": "a crystal reversed in its well is an in-chain swap; one left alone pays only the step's time",
            "source": f"{SOURCE}: in-chain swap"}
    if family == "WISE":
        from . import wise as W
        out = W.primitives(out)
        if not comp["wise_layer_shim"]:
            # the table's durations, and no residual drive: the paper charges neither
            for key, op in table_ops.items():
                out[key] = {**op, "note": f"{op.get('note', '')}. On WISE as on every architecture: the "
                                          "table's duration, with no per-layer shim charge".strip(". ")}
            out["1q_gate"]["residual_inactive"] = 0
            # what W11 reads: the shim charge a layer carries on this machine (none, in the table)
            out["wise_layer"] = {
                "us": 0.0,
                "note": "the shim charge a gate, readout or reset layer carries on WISE: none, as the paper's "
                        "table times every operation the same on every architecture (WISE's 128 shims at 3 us "
                        "are not charged); W11 holds every layer to this",
                "source": f"{SOURCE}; the user, 2026-12-01 (the paper's error model)"}
        for key in ("split", "merge"):           # the table's, not folded into the step's time
            out[key] = copy.deepcopy(base[key])
        out["junction_cross"] = copy.deepcopy(base["junction_cross"])
        out["shuttle_segment"] = rail_point
        paths = S.wise_paths_um()
        crossings = {"h": 0, "x": 1, "v": 2}
        fixed = float(merge["us"]) + float(swap["us"]) + float(split["us"])
        by = {k: fixed + um / v + crossings[k] * float(junction["us"]) for k, um in paths.items()}
        out["wise_swap"] = {
            "us_by_kind": by,
            "note": "a swap step: the pair merges, swaps in its well and splits (80 + 200 + 80 us), its ions travel "
                    f"their path at {v:g} m/s (" + ", ".join(f"{k} {um:g} um" for k, um in paths.items()) +
                    "), and each junction zone crossed adds 1 us. The split's and merge's heat is the routes'; the "
                    "in-chain swap's 2 quanta are not charged, as the split and merge already put every swapped ion "
                    "over the gate's budget, so it is cooled before its next gate whatever it carries",
            "source": f"{SOURCE}: split / merge, in-chain swap, linear shuttle, junction crossing; {S.SLIDE}"}
    if family == "Cyclone":
        from . import cyclone as C
        n = int((params or {}).get("n") or 0)
        out = C.primitives(out, n)               # split 80 us; the chain-length gate law; swaps are instructions
        if not comp["cyclone_chain_law"]:
            out["ms_gate"] = table_ops["ms_gate"]  # the table's 70 us, whatever the chain
        out["shuttle_segment"] = rail_point
        out["junction_cross"] = copy.deepcopy(base["junction_cross"])
    return out


def machine(doc: Mapping, family: str | None = None, params: Mapping | None = None, *,
            physics_doc: Mapping | None = None) -> dict:
    """`doc` priced by the table: its segments their real lengths in um, the speed declared, the
    family's steps composed, and the table's heating, species and budget.

    `family` defaults to `family_of(doc)`; `physics_doc` to qccd-physics@6."""
    ph = copy.deepcopy(dict(physics_doc or physics()))
    fam = family if family is not None else family_of(doc)
    p = params_of(doc, fam) if (fam is not None and params is None) else dict(params or {})
    out = copy.deepcopy(dict(doc))
    um = lengths_um(out, fam, p)
    for sg in (out.get("geometry") or {}).get("segments") or ():
        sg["length"] = round(um[sg["id"]], 6)
    prims = primitives(ph["primitives"], fam, p, ph.get("composition"))
    species = ph["species"]
    if fam in ("C2LR", "Grid"):
        from . import c2lr
        pair = str((out.get("species") or {}).get("pair") or "Yb-Ba")
        if pair in c2lr.C2LR_DECK:
            species = {**species, "pair": pair, "pair_source": "arXiv:2403.00756 v2"}
    out.update(primitives=prims, heating=ph["heating"], species=species, budget=ph["budget"])
    return out


def rail_check(doc: Mapping) -> list[str]:
    """Problems with a priced machine's rails: a segment with no positive length."""
    return [f"segment {sg['id']} has length {sg.get('length')!r}" for sg in (doc.get("geometry") or {}).get("segments") or ()
            if not (isinstance(sg.get("length"), (int, float)) and math.isfinite(sg["length"]) and sg["length"] > 0)]
