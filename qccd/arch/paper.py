"""The paper's timing and noise table, applied to a machine's real geometry: how every Goal 3
machine is priced, by the sweep that compiles the campaign and by the grader that judges a design.

The paper (Sec. "Error model", Table "Timing and noise parameters for the Helios-based
simulations", as of 2026-12-01) prices transport by rows that hold for every architecture:

=====================  ===========================  =======================================
row                    time                         heat (quanta added to the moving ion)
=====================  ===========================  =======================================
linear shuttle, d      d / 4 m/s                    kappa_lin d, kappa_lin = Gamma_bg / v
junction crossing      1 us, added to the rails'    4e-3 (background-subtracted)
split / merge          80 us each                   1 each
in-chain swap          200 us                       2
global cooling         3 ms                         to the cooled state
=====================  ===========================  =======================================

with the gates, readout, reset and the idle channels in `qccd-noise@9`.  The numbers live in
`qccd/workspace/physics/qccd-physics@8.json` (qccd-physics@7, which is qccd-physics@6 with a readout
of 120 us for 150 and a reset of 10 us for 20, 2026-12-15, plus three of the draft's rules,
2026-12-17: no background over a transport step's own time, a crossing's 1 us on top of its rails',
a C2LR stay priced as a swap); this module only composes them.  (qccd-physics@5 and
qccd-noise@5, which release 2 pins, are composed as they were: see `primitives`' `composition`.)

**Background heating is the shuttle's heat.**  kappa_lin = Gamma_bg / v says a shuttle heats an
ion at the background rate over its time, so the machine heats every ion at Gamma_bg = 29
quanta/s (Burton 2023, Fig. 3), at rest or moving (the user's choice, 2026-12-01), and a rail adds
no heat of its own: at 4 m/s a 250 um rail takes 62.5 us and so 1.8e-3 quanta.  A split, merge,
swap or junction crossing carries its table heat and no more (qccd-physics@8, `_net_of_background`).

**Each rail its real length.**  `machine` writes every segment's length in micrometres, from the
sizes of the elements it joins (`qccd.arch.sizes`, the team's slide of 2026-11-30), and declares
`shuttle_speed` = 4 m/s at 1 um a unit, so `CorrectedModel.move` (and the page's twin of it)
times each rail as its length over the speed.  A length a design writes itself is not used: the
geometry is measured, not declared.  A machine of no known family is measured at the default
technology's trap pitch (464 um a drawing unit).

**Each architecture's own steps are composed from the rows** (the user's choice, 2026-12-01),
none from the architecture deck's own numbers:

* C2LR swap-or-stay: the slide's 750 um of travel at 4 m/s (187.5 us) and one junction crossing
  (1 us, 4e-3), whether the crystal changes leg or stays (qccd-physics@8, `c2lr_stay_as_swap`: "both
  outcomes incur the same duration and heating"; before, a staying crystal paid 0).  Two crystals trade legs by
  an enter, a `swap` instruction in the leg they share (merge 80 us, swap 200 us and 2 quanta,
  split 80 us, as a gate there merges and splits) and an exit (the project lead, 2026-12-03).
* C2LR reorder-or-not: a crystal reversed in its well is an in-chain swap, 200 us and 2 quanta;
  one left alone pays nothing but the step's time.
* WISE: two qubits trade zones by a merge half (one ion travels its path at 4 m/s into its
  partner's zone and merges, 80 us and 1 quantum), a `swap` instruction (the in-chain swap, 200 us
  and 2 quanta on each ion) and a split half (the other ion splits off, 80 us and 1 quantum, and
  travels back), each junction zone crossed adding 1 us; every part is an instruction of the
  programme (the project lead, 2026-12-03; until then one swap step held all three, its swap
  neither written nor heated).  Its gates, readout and resets take the table's times:
  qccd-physics@6 has no 384 us shim charge before a layer and no residual drive (qccd-physics@5
  had both).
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

PHYSICS_ID = "qccd-physics@8"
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
               composition: Mapping | None = None, heating: Mapping | None = None) -> dict:
    """`base` (a physics document's primitives) with `family`'s own steps composed from the table.

    `composition` is the physics document's block of that name.  qccd-physics@6 sets
    `wise_layer_shim` and `cyclone_chain_law` false: every operation takes the table's duration
    on every architecture, as the paper says (the user, 2026-12-01).  Absent (qccd-physics@5, which
    release 2 pins), both stay on: WISE's 384 us shim before every layer and its residual drive,
    Cyclone's chain-length gate law."""
    comp = {"wise_layer_shim": True, "cyclone_chain_law": True, "transport_heat_net_of_background": False,
            "c2lr_stay_as_swap": False, **dict(composition or {})}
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
        if comp["c2lr_stay_as_swap"]:
            # the draft (Sec. Architectures, C2LR): "Both outcomes incur the same duration and heating" -- the
            # travel and one junction crossing, its time added to the travel's, for a crystal that swaps and
            # one that stays alike (qccd-physics@8)
            jus = float(junction["us"]) if (out.get("shuttle_speed") or {}).get("junction_adds_time") else 0.0
            # net of the background over the crossing's own time, as every transport row is below
            jq = float(junction["quanta"]) - (_rate_per_us(heating) * jus
                                             if comp["transport_heat_net_of_background"] else 0.0)
            out["swap_or_stay"].update({
                "us": travel + jus, "quanta_swap": jq, "quanta_stay": jq,
                "note": f"{S.C2LR_SWAP_UM:g} um of travel at {v:g} m/s ({travel:g} us) and one junction crossing "
                        f"({jus:g} us, {float(junction['quanta']):g} quanta), the same whether the crystal swaps or "
                        "stays (the paper: 'Both outcomes incur the same duration and heating'); the background "
                        "over the travel is kappa_lin d"})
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
    if family == "Cyclone":
        from . import cyclone as C
        n = int((params or {}).get("n") or 0)
        out = C.primitives(out, n)               # split 80 us; the chain-length gate law; swaps are instructions
        if not comp["cyclone_chain_law"]:
            out["ms_gate"] = table_ops["ms_gate"]  # the table's 70 us, whatever the chain
        out["shuttle_segment"] = rail_point
        out["junction_cross"] = copy.deepcopy(base["junction_cross"])
    if comp["transport_heat_net_of_background"]:
        _net_of_background(out, heating)
    return out


#: the transport rows whose heat the draft counts as the whole of an ion's heat over the step (App. B), and
#: the fields that hold it
_NET_ROWS = {"split": ("curve", "quanta"), "merge": ("curve", "quanta"), "ion_swap": ("curve", "quanta"),
             "junction_cross": ("curve_by_degree", "quanta")}


def _net_of_background(prims: dict, heating: Mapping | None) -> None:
    """The draft's rule (App. B, 2026-12-17): "background heating is applied only while an ion is not being
    transported", so a transport step's ions carry exactly the table's heat.  The replay accrues the background
    on every ion over every step (R17), so each such row is priced at the table's heat less the background over
    its own time: a split or merge 1 - Gamma_bg 80 us, a swap 2 - Gamma_bg 200 us, a crossing (whose time adds
    to its rails', `junction_adds_time`) 4e-3 - Gamma_bg 1 us.  A linear shuttle adds no heat of its own: its
    heat IS the background over its time, kappa_lin d.  The ions the step does not move keep the background."""
    rate = _rate_per_us(heating)
    if not rate:
        return

    def net(pt: dict) -> None:
        bg = rate * float(pt["us"])
        if float(pt["quanta"]) < bg:
            raise ValueError(f"a transport row of {pt['quanta']} quanta over {pt['us']} us is below the background")
        pt["quanta"] = float(pt["quanta"]) - bg
        pt["label"] = f"{pt.get('label', '')}; priced net of the background over its {float(pt['us']):g} us ({bg:.3g} quanta)"

    for key, (kind, _) in _NET_ROWS.items():
        row = prims.get(key)
        if not isinstance(row, dict):
            continue
        pts = row["curve"] if kind == "curve" and "curve" in row else [
            p for ps in (row.get("curve_by_degree") or {}).values() for p in ps]
        for pt in pts:
            net(pt)
    # C2LR's own steps: a swap-or-stay is netted where it is composed (`c2lr_stay_as_swap`); a crystal
    # reversed in its well is an in-chain swap
    ron = prims.get("reorder_or_not")
    if isinstance(ron, dict) and float(ron.get("quanta_reverse", 0)) > 0:
        ron["quanta_reverse"] = float(ron["quanta_reverse"]) - rate * float(ron["us"])


def _rate_per_us(heating: Mapping | None) -> float:
    """The background heating rate, in quanta per microsecond."""
    return float((heating or {}).get("anomalous_rate_quanta_per_ms") or 0.0) / 1000.0


def machine(doc: Mapping, family: str | None = None, params: Mapping | None = None, *,
            physics_doc: Mapping | None = None) -> dict:
    """`doc` priced by the table: its segments their real lengths in um, the speed declared, the
    family's steps composed, and the table's heating, species and budget.

    `family` defaults to `family_of(doc)`; `physics_doc` to today's table (PHYSICS_ID)."""
    ph = copy.deepcopy(dict(physics_doc or physics()))
    fam = family if family is not None else family_of(doc)
    p = params_of(doc, fam) if (fam is not None and params is None) else dict(params or {})
    out = copy.deepcopy(dict(doc))
    um = lengths_um(out, fam, p)
    for sg in (out.get("geometry") or {}).get("segments") or ():
        sg["length"] = round(um[sg["id"]], 6)
    prims = primitives(ph["primitives"], fam, p, ph.get("composition"), ph.get("heating"))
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
