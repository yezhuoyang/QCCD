"""The noise ladder: the uniform model of a resource estimate, the paper's full error model, and the
full model with one factor switched off at a time, on one fixed program.

A resource estimate typically simulates its code's logical circuit under ONE probability p (1e-3 or
1e-4) on every gate, readout, reset and idle location, and reads the logical error rate off that.  A
trapped-ion QCCD machine runs a different program -- native gates, transport, cooling -- and every
row of the paper's timing and noise table (qccd-physics@8, qccd-noise@9 since 2026-12-17; qccd-physics@6 and
qccd-noise@6 before) adds error on top.  The
ladder says how far apart the two are, and what each row costs, case by case:

Track A, the logical circuit alone (`uniform_circuit`):

    uniform_1e-3, uniform_1e-4   every location p: the resource estimate's model, as reference lines
    uniform_helios               every location p = p_2Q,0 = 6.74e-4, the Helios two-qubit gate's
    circuit_helios               each operation its own table probability (1Q, 2Q, readout, reset), no idle

Track B, the case's compiled program on its machine, the SAME program in every run: the noise
channels are switched on qccd-noise-ladder@2 (qccd-noise@9 with a switch a channel), and what the
channels cannot switch -- how long a step takes and how much heat it leaves -- is switched on the
priced machine (`machine_variant`).

    full            every factor on (`steps`): qccd-noise@9 exactly, the published model, byte for byte
                    (`tests/test_noise_ladder.py`)
    -<factor>       the full model with that one factor off (`leave_one_out`), a run a factor
    -transport      the full model with every shuttling factor off: free, cold transport

One factor at a time, and no order (the project lead, 2026-12-12: "we only allow one feature at a
time, instead of accumulating features ... no accumulated order now").  A factor is switched OFF the
full model, never on alone: time and heat are no error channels (time costs through idle dephasing,
idle leakage and background heating; heat at the two-ion gate), so over gate and readout errors only,
a shuttling factor alone gives the circuit without it, byte for byte.  An earlier design switched the
factors on in a fixed order, one more a step; it is gone (git history has it and its runs).

What shuttling costs is its time (rails at 4 m/s, a junction crossing's 1 us on top, split / merge, in-chain
swaps, the cooling it makes necessary), each idling every other ion, and its heat (junction crossings, split /
merge, swaps), which the two-ion gate pays through Eq. 2, the mean of its two ions'.  A linear shuttle has no
heat row of its own: kappa_lin d = Gamma_bg d / v is the background's heat over the shuttle's time, so it goes
with "shuttle time".  Over a split, merge, swap or junction crossing the moving ion carries the table's heat
and no background besides (qccd-physics@8): with the background off, those rows carry the table's heat whole.

The shuttling speed (`speeds`; the project lead, 2026-12-13: the sweep through shuttling speeds, for every
code and architecture, "should also be part of joint contribution and progress bar"): the full model on the
case compiled again with its rails run at 1, 2, 8 or 16 m/s instead of the study's 4 m/s (`full`), each
rail its real length over the speed and its heat the background's over its time.  The program changes with
the speed (the cooling pass reads the heat), so these are new compiles, like `recompiles`.

Leakage is SAMPLED, as qccd-noise@9 samples it (2026-12-17, the maintainer: "sampled by Clifft"): a step's
circuit is written twice, `circuit.stim` (the decoder's prior, every leak folded into depolarization) and
`circuit.clifft` (what Clifft samples, with its leaks, the partner of a skipped gate and the repump).
qccd-noise-ladder@1 (over qccd-noise@6, 2026-12-04 to 2026-12-17) folded every leak.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass
from typing import Iterable, Mapping, Sequence

__all__ = ["Factor", "FACTORS", "Step", "steps", "leave_one_out", "recompiles", "speeds", "machine_variant",
           "noise_model", "uniform_circuit", "table_probabilities", "UNIFORM_P", "SPEEDS", "STUDY_SPEED",
           "LADDER_NOISE", "FULL_NOISE", "TRANSPORT"]

LADDER_NOISE = "qccd-noise-ladder@2"
#: the published model the ladder's full step is, byte for byte, and whose campaign it is compared with:
#: Goal 3's current releases' (releases 7, BB72: 8; 2026-12-17).  qccd-noise-ladder@1 took qccd-noise@6 apart
FULL_NOISE = "qccd-noise@9"

#: the uniform probabilities a resource estimate takes, drawn as reference lines
UNIFORM_P = (1e-3, 1e-4)

#: a speed at which every rail takes no measurable time (m/s)
_FAST = 1e12

#: the study's shuttling speed (m/s): the full model's, every case's own compile (goal3_costs.SPEED_M_S)
STUDY_SPEED = 4.0
#: the other shuttling speeds every case is compiled again at (m/s), slower and faster than the study's
SPEEDS = (1.0, 2.0, 8.0, 16.0)


@dataclass(frozen=True)
class Factor:
    key: str
    label: str
    #: "noise": switched on the noise text; "machine": on the priced machine
    kind: str
    #: the noise text's switches (kind "noise")
    params: tuple[str, ...] = ()
    #: one line on what it is, and its row of the paper's table
    about: str = ""
    #: part of what shuttling costs
    transport: bool = False


#: Every factor of the paper's error model, shuttling's last.  Off, a "noise" factor's channels
#: write nothing; off, a "machine" factor's steps take no time or leave no heat.
FACTORS: tuple[Factor, ...] = (
    Factor("gates", "Gate errors", "noise", ("on_gates",),
           "one-ion pulse DEPOLARIZE1 2.07e-5; cooled two-ion gate DEPOLARIZE2 6.74e-4, on the partner of a "
           "leaked ion 4/15 of it per Pauli (Table I)"),
    Factor("spam", "Preparation, reset and readout", "noise", ("on_spam",),
           "reset X_ERROR 5e-5, readout flip 4.3e-4 (Table I, SPAM)"),
    Factor("gate_leakage", "Gate leakage", "noise", ("on_gate_leakage",),
           "1Q 1.12e-5 and 2Q 1.2e-4 per ion, sampled by Clifft (Table I)"),
    Factor("crosstalk", "Measurement crosstalk", "noise", ("on_crosstalk",),
           "once per measurement step: DEPOLARIZE1 3.15e-4 on an unmeasured ion in a measured ion's trap, "
           "6.45e-5 on every other (Table I)"),
    Factor("idle_dephasing", "Idle dephasing", "noise", ("on_idle_dephasing",),
           "Z_ERROR p_Z(t) over each idle window, Eq. 1 (T_lin 183 s, T_g 3.79 s)"),
    Factor("idle_leakage", "Idle leakage", "noise", ("on_idle_leakage",),
           "4.0e-4 per 55 ms of idling, sampled by Clifft; the cooling before a gate repumps (Table I)"),
    Factor("background_heat", "Background heating", "machine", (),
           "every ion gains 29 quanta/s, but over a split, merge, swap or junction crossing, whose heat is the "
           "whole; the two-ion gate pays 9.5e-4 a quantum of its two ions' mean (Eq. 2)"),
    Factor("shuttle_time", "Shuttle time", "machine", (),
           "rails at 4 m/s over their real lengths, a junction crossing 1 us on top: the other ions idle "
           "meanwhile, and the moving ion heats at Gamma_bg (kappa_lin d)", transport=True),
    Factor("split_merge_time", "Split / merge time", "machine", (), "80 us each", transport=True),
    Factor("swap_time", "In-chain swap time", "machine", (), "200 us each", transport=True),
    Factor("cool_time", "Cooling time", "machine", (),
           "3 ms per global cooling the transport heat makes necessary", transport=True),
    Factor("junction_heat", "Junction heating", "machine", (), "4e-3 quanta per crossing", transport=True),
    Factor("split_merge_heat", "Split / merge heating", "machine", (), "1 quantum each", transport=True),
    Factor("swap_heat", "In-chain swap heating", "machine", (), "2 quanta each", transport=True),
)

_BY_KEY = {f.key: f for f in FACTORS}
TRANSPORT = tuple(f.key for f in FACTORS if f.transport)


@dataclass(frozen=True)
class Step:
    key: str
    label: str
    #: "uniform" (track A, the logical circuit) or "program" (track B, the compiled program)
    track: str
    #: track B: the factors on
    on: tuple[str, ...] = ()
    #: track A: the probabilities (see `uniform_circuit`)
    p: Mapping | None = None
    #: drawn as a reference line
    reference: bool = False
    #: "uniform" (the logical circuit's models), "full" (the full model), "loo" (the full model less one
    #: factor), "recompile" (the case compiled again on a machine with `off` switched off, then judged
    #: by the full model on that machine) or "speed" (the case compiled again with its rails at
    #: `speed_m_s`, judged by the full model)
    kind: str = "uniform"
    off: tuple[str, ...] = ()
    #: kind "speed": the shuttling speed the case is compiled at (m/s)
    speed_m_s: float | None = None


def table_probabilities() -> dict:
    """The table's own probability per operation, as the full model (`FULL_NOISE`) computes them: 1Q 3r/2,
    2Q 5r/4, readout, reset."""
    from ..evalset import load
    ev = load(FULL_NOISE)
    v = {k: _num(ev.param_text[k]) for k in ("r_1q", "r_2q", "p_readout", "p_reset")}
    return {"p1": 1.5 * v["r_1q"], "p2": 1.25 * v["r_2q"], "pm": v["p_readout"], "pr": v["p_reset"], "pidle": None}


def _num(text: str) -> float:
    """A parameter's value: a number, or numbers joined by + - * / (the texts write `5.5e-4 - 1.1e-5`)."""
    if not re.fullmatch(r"[0-9eE.+\-*/ ()]+", text.split("#")[0].strip()):
        raise ValueError(f"not arithmetic on numbers: {text!r}")
    return float(eval(text.split("#")[0], {"__builtins__": {}}, {}))  # noqa: S307 -- checked above


def steps() -> list[Step]:
    """Track A's models, then the full model on the compiled program (`full`: every factor on)."""
    tp = table_probabilities()
    p2 = tp["p2"]
    out = [Step(f"uniform_{p:g}", f"Uniform p = {p:g}", "uniform", p={"p1": p, "p2": p, "pm": p, "pr": p, "pidle": p},
                reference=True) for p in UNIFORM_P]
    out.append(Step("uniform_helios", f"Uniform p = {p2:.3g} (the Helios 2Q gate's, everywhere)", "uniform",
                    p={"p1": p2, "p2": p2, "pm": p2, "pr": p2, "pidle": p2}))
    out.append(Step("circuit_helios", "Each operation its own table probability, on the logical circuit", "uniform",
                    p=tp))
    out.append(Step("full", f"The full model: every factor ({FULL_NOISE})", "program",
                    on=tuple(f.key for f in FACTORS), kind="full"))
    return out


def leave_one_out() -> list[Step]:
    """The full model less one factor at a time (gates and SPAM stay on), and less every transport
    factor at once."""
    keys = [f.key for f in FACTORS]
    out = [Step(f"-{f.key}", f"Full model without {f.label.lower()}", "program",
                on=tuple(k for k in keys if k != f.key), kind="loo")
           for f in FACTORS if f.key not in ("gates", "spam")]
    out.append(Step("-transport", "Full model with free, cold transport", "program",
                    on=tuple(k for k in keys if k not in TRANSPORT), kind="loo"))
    return out


def recompiles() -> list[Step]:
    """The counterfactuals the fixed program cannot show.  The compiler cools before a gate whose ions
    exceed the gate's budget (n-bar 1, the paper's Fig. 3), and a split and a merge alone leave 2 quanta,
    so in the compiled program transport heat reaches almost no gate: its cost is the coolings it forced,
    3 ms each, which every ion idles through.  Switching the heat off on the fixed program keeps those
    coolings; compiling again on a machine whose transport leaves no heat drops them.

    Neither is the cost of heat alone.  A cooling also repumps a leaked ion (qccd-noise@8 on), so a program
    with fewer coolings keeps its leaks longer: with almost none (`no_heat`) most cases do worse than under
    the full model, by leakage and not by heat (2026-12-24; folding the leaks away takes the rise away)."""
    every = tuple(f.key for f in FACTORS)
    heat = ("junction_heat", "split_merge_heat", "swap_heat")
    return [Step("cold_transport", "Transport leaves no heat, compiled again (fewer coolings)", "program", on=every,
                 kind="recompile", off=heat),
            Step("no_heat", "No heat at all, so almost no cooling, compiled again (a leaked ion stays leaked)",
                 "program", on=every, kind="recompile", off=heat + ("background_heat",))]


def speeds() -> list[Step]:
    """The full model on the case compiled again at each other shuttling speed (`SPEEDS`); at the study's
    own speed (`STUDY_SPEED`) it is `full`."""
    every = tuple(f.key for f in FACTORS)
    return [Step(f"speed_{v:g}", f"The full model, shuttling at {v:g} m/s (compiled again)", "program", on=every,
                 kind="speed", speed_m_s=float(v)) for v in SPEEDS]


def noise_model(on: Iterable[str]):
    """The ladder's text (`LADDER_NOISE`) with the noise factors not in `on` switched off."""
    from .noise import NoiseLadder
    on = set(on)
    unknown = on - set(_BY_KEY)
    if unknown:
        raise KeyError(f"no factor(s) {sorted(unknown)}")
    off = [(p, False) for f in FACTORS if f.kind == "noise" and f.key not in on for p in f.params]
    return NoiseLadder(id=LADDER_NOISE, switches=tuple(sorted(off)))


def _curve(prims: dict, key: str) -> list[dict]:
    v = prims.get(key)
    if not isinstance(v, dict):
        return []
    if "curve" in v:
        return list(v["curve"])
    if "curve_by_degree" in v:
        return [pt for pts in v["curve_by_degree"].values() for pt in pts]
    return []


def machine_variant(doc: Mapping, on: Iterable[str], physics: Mapping | None = None) -> dict:
    """A priced machine (`qccd.arch.paper.machine`'s) with the machine factors not in `on` switched off:
    their steps take no time, or leave no heat.  Every family's steps are priced by the same keys
    (`shuttle_segment` with `shuttle_speed`, `junction_cross`, `split`, `merge`, `ion_swap`, `cool`,
    and C2LR's / Grid's `swap_or_stay` and `reorder_or_not`), so one rule serves all six.

    A Helios machine with the dedicated scheduler's steps declared (`qccd.arch.helios.shift_machine`) prices
    two more: how long after the ion before it a following ion sets off (`train_follow`, a rail's and a
    junction's time: shuttle time) and the short cooling after a shift (`recool`: cooling time).

    `physics` is the physics document the machine was priced by.  When it prices the transport rows net of
    the background (`composition.transport_heat_net_of_background`, qccd-physics@8: the replay accrues the
    background on every ion, so a split, merge, swap or crossing carries the table's heat less the background
    over its time), switching the background off gives those rows back the background they were netted of:
    the moving ion then carries the table's heat whole, and nothing else."""
    on = set(on)
    out = copy.deepcopy(dict(doc))
    pr = out["primitives"]

    def zero(keys: Sequence[str], field: str) -> None:
        for k in keys:
            for pt in _curve(pr, k):
                pt[field] = 0.0

    netted = bool(((physics or {}).get("composition") or {}).get("transport_heat_net_of_background"))
    if netted and "background_heat" not in on:
        rate = float((out.get("heating") or {}).get("anomalous_rate_quanta_per_ms") or 0.0) / 1000.0
        for k in ("split", "merge", "ion_swap", "junction_cross"):
            for pt in _curve(pr, k):
                pt["quanta"] = float(pt["quanta"]) + rate * float(pt["us"])
        if "swap_or_stay" in pr:
            # its heat is one junction crossing's, netted over the crossing's time (`paper.primitives`)
            jus = (float(_curve(pr, "junction_cross")[0]["us"])
                   if (pr.get("shuttle_speed") or {}).get("junction_adds_time") and _curve(pr, "junction_cross")
                   else 0.0)
            for f in ("quanta_swap", "quanta_stay"):
                if float(pr["swap_or_stay"].get(f, 0.0)) > 0:
                    pr["swap_or_stay"][f] = float(pr["swap_or_stay"][f]) + rate * jus
        if "reorder_or_not" in pr and float(pr["reorder_or_not"].get("quanta_reverse", 0.0)) > 0:
            pr["reorder_or_not"]["quanta_reverse"] = (float(pr["reorder_or_not"]["quanta_reverse"])
                                                      + rate * float(pr["reorder_or_not"]["us"]))

    if "shuttle_time" not in on:
        if isinstance(pr.get("shuttle_speed"), dict):
            pr["shuttle_speed"]["speed_m_s"] = _FAST
        zero(("shuttle_segment", "junction_cross"), "us")
        if "swap_or_stay" in pr:
            pr["swap_or_stay"]["us"] = 0.0
        if "train_follow" in pr:
            pr["train_follow"]["us"] = 0.0
    if "split_merge_time" not in on:
        zero(("split", "merge"), "us")
    if "swap_time" not in on:
        zero(("ion_swap",), "us")
        if "reorder_or_not" in pr:
            pr["reorder_or_not"]["us"] = 0.0
    if "cool_time" not in on:
        pr["cool"]["us"] = 0.0
        if "recool" in pr:
            pr["recool"]["us"] = 0.0
    if "junction_heat" not in on:
        zero(("junction_cross",), "quanta")
        if "swap_or_stay" in pr:
            pr["swap_or_stay"]["quanta_swap"] = 0.0
            pr["swap_or_stay"]["quanta_stay"] = 0.0         # qccd-physics@8: a crystal that stays pays it too
    if "split_merge_heat" not in on:
        zero(("split", "merge"), "quanta")
    if "swap_heat" not in on:
        zero(("ion_swap",), "quanta")
        if "reorder_or_not" in pr:
            pr["reorder_or_not"]["quanta_reverse"] = 0.0
    zero(("shuttle_segment",), "quanta")    # the table's: a rail's heat is the background's over its time
    if "background_heat" not in on:
        out["heating"] = {**out["heating"], "anomalous_rate_quanta_per_ms": 0.0}
    return out


def uniform_circuit(qasm: str, detectors: Mapping, p: Mapping) -> str:
    """The experiment's logical circuit as stim text, under circuit-level noise of the kind a resource
    estimate takes: the circuit's operations scheduled as soon as their qubits are free (one layer a
    TICK), then

        DEPOLARIZE1(p1) after every one-qubit gate, DEPOLARIZE2(p2) after every two-qubit gate,
        a flip pm on every readout, X_ERROR(pr) after every reset and after the first preparation,
        DEPOLARIZE1(pidle) on every qubit a layer leaves idle (pidle None: no idle noise).

    `uniform` is p1 = p2 = pm = pr = pidle.  The experiment's appended readout is the last layer, in
    each data qubit's basis, and its detectors and observables are declared on the bits as the
    release declares them."""
    from .experiments import MemoryExperiment
    from .qasm import parse_qasm
    from .stimtext import StimText, declare

    exp = MemoryExperiment.from_spec(detectors, qasm)
    src = parse_qasm(qasm)
    n = src.n_qubits
    layers: list[list] = []
    free = [0] * n
    for op in src.ops:
        if op.name in ("I", "BARRIER"):
            continue
        at = max(free[q] for q in op.qubits)
        while len(layers) <= at:
            layers.append([])
        layers[at].append(op)
        for q in op.qubits:
            free[q] = at + 1
    p1, p2, pm, pr, pidle = (p.get(k) for k in ("p1", "p2", "pm", "pr", "pidle"))
    c = StimText()
    allq = list(range(n))
    c.append("R", allq)
    if pr:
        c.append("X_ERROR", allq, pr)
    meas_of_bit: dict[int, int] = {}
    n_meas = 0

    def idle(busy: set) -> None:
        rest = [q for q in allq if q not in busy]
        if pidle and rest:
            c.append("DEPOLARIZE1", rest, pidle)

    for layer in layers:
        c.line("TICK")
        busy = {q for op in layer for q in op.qubits}
        for op in layer:
            if op.name == "M":
                if pm:
                    c.append("X_ERROR", op.qubits, pm)
                c.append("M", op.qubits)
                meas_of_bit[int(op.bit)] = n_meas
                n_meas += 1
            elif op.name == "R":
                c.append("R", op.qubits)
                if pr:
                    c.append("X_ERROR", op.qubits, pr)
            elif len(op.qubits) == 2:
                c.append(op.name, op.qubits)
                if p2:
                    c.append("DEPOLARIZE2", op.qubits, p2)
            else:
                c.append(op.name, op.qubits)
                if p1:
                    c.append("DEPOLARIZE1", op.qubits, p1)
        idle(busy)
    if exp.readout == "appended":
        c.line("TICK")
        plan = exp.readout_plan()
        for q, bit, basis in plan:
            if pm:
                c.append("Z_ERROR" if basis == "X" else "X_ERROR", [q], pm)
            c.append("MX" if basis == "X" else "M", [q])
            meas_of_bit[int(bit)] = n_meas
            n_meas += 1
        idle({q for q, _, _ in plan})
    declare(c, exp.detectors, exp.observables, meas_of_bit, n_meas)
    return "\n".join(c.lines) + "\n"
