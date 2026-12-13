"""The noise ladder: from the uniform model of a resource estimate to the paper's full error model, one
factor at a time, on one fixed program.

A resource estimate typically simulates its code's logical circuit under ONE probability p (1e-3 or
1e-4) on every gate, readout, reset and idle location, and reads the logical error rate off that.  A
trapped-ion QCCD machine runs a different program -- native gates, transport, cooling -- and every
row of the paper's timing and noise table (qccd-physics@6, qccd-noise@6) adds error on top.  The
ladder says how much each row adds, case by case:

Track A, the logical circuit alone (`uniform_circuit`):

    uniform_1e-3, uniform_1e-4   every location p: the resource estimate's model, as reference lines
    uniform_helios               every location p = p_2Q,0 = 6.74e-4, the Helios two-qubit gate's
    circuit_helios               each operation its own table probability (1Q, 2Q, readout, reset), no idle

Track B, the case's compiled program on its machine, the SAME program at every step (`steps`): the
noise channels are switched on qccd-noise-ladder@1 (qccd-noise@6 with a switch a channel), and what
the channels cannot switch -- how long a step takes and how much heat it leaves -- is switched on the
priced machine (`machine_variant`).  The steps are cumulative, in `FACTORS`' order; the last one is
qccd-noise@6 exactly, the published model, byte for byte (`tests/test_noise_ladder.py`).

Shuttling comes last, so the steps before it are the machine with free, cold transport, and every
step after it is one piece of what shuttling costs: its time (rails and junctions at 4 m/s, split /
merge, in-chain swaps, the cooling it makes necessary), each idling every other ion, and its heat
(junction crossings, split / merge, swaps), which the two-ion gate pays through Eq. 2.  A linear
shuttle has no heat row of its own: kappa_lin d = Gamma_bg d / v is the background's heat over the
shuttle's time, so it arrives with "shuttle time" once background heating is on.

Cumulative steps depend on their order.  `leave_one_out` gives the order-free view: the full model
less one factor at a time.

The steps above are 25 of the 4,096 sets of factors a program can be charged with (gates and SPAM
always on, each of the other twelve on or off).  A set's rate cannot be read off other sets' rates: the
factors do not add (time is charged through dephasing, leakage and heat together; heat through the gate),
so every set is its own circuit and needs its own sampled run.  `set_key` names a set exactly
(`set:11110111100111`, one digit a factor in `FACTORS`' order), `all_sets` lists them, and
goals/goal3/ladder.py `sets` samples every one of a case.

Leakage is folded into depolarizing channels, as qccd-noise@6 folds it (App. B's leakage
approximation): the table's LEAKAGE channels with repump, skipped gates and random readout need a
leakage simulator, which this ladder does not have (the project lead, 2026-12-04: folded for now).
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass
from typing import Iterable, Mapping, Sequence

__all__ = ["Factor", "FACTORS", "Step", "steps", "leave_one_out", "recompiles", "machine_variant", "noise_model",
           "uniform_circuit", "table_probabilities", "UNIFORM_P", "LADDER_NOISE", "TRANSPORT",
           "ALWAYS_ON", "FREE", "set_key", "set_of", "set_index", "set_at", "all_sets", "set_label"]

LADDER_NOISE = "qccd-noise-ladder@1"

#: the uniform probabilities a resource estimate takes, drawn as reference lines
UNIFORM_P = (1e-3, 1e-4)

#: a speed at which every rail takes no measurable time (m/s)
_FAST = 1e12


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


#: Every factor of the paper's error model, in the ladder's order.  Off, a "noise" factor's channels
#: write nothing; off, a "machine" factor's steps take no time or leave no heat.
FACTORS: tuple[Factor, ...] = (
    Factor("gates", "Gate errors", "noise", ("on_gates",),
           "one-ion pulse DEPOLARIZE1 2.07e-5; cooled two-ion gate DEPOLARIZE2 6.74e-4 (Table II)"),
    Factor("spam", "Preparation, reset and readout", "noise", ("on_spam",),
           "reset X_ERROR 5e-5, readout flip 4.3e-4 (Table II, SPAM)"),
    Factor("gate_leakage", "Gate leakage", "noise", ("on_gate_leakage",),
           "1Q 1.12e-5 and 2Q 1.2e-4 per target, folded to DEPOLARIZE1 3L/4 (Table II, App. B)"),
    Factor("crosstalk", "Readout and reset crosstalk", "noise", ("on_crosstalk", "on_reset_crosstalk"),
           "DEPOLARIZE1 7.2e-5 per measured ion on every spectator, 3.5e-6 per standalone reset (Table II, App. B)"),
    Factor("idle_dephasing", "Idle dephasing", "noise", ("on_idle_dephasing",),
           "Z_ERROR p_Z(t) over each idle window, Eq. 1 (T_lin 183 s, T_g 3.79 s)"),
    Factor("idle_leakage", "Idle leakage", "noise", ("on_idle_leakage",),
           "4.0e-4 per 55 ms of idling, folded (Table II)"),
    Factor("background_heat", "Background heating", "machine", (),
           "every ion gains 29 quanta/s, at rest or moving; the two-ion gate pays 9.5e-4 a quantum (Eq. 2)"),
    Factor("shuttle_time", "Shuttle time", "machine", (),
           "rails at 4 m/s over their real lengths, junction crossings 1 us: the other ions idle meanwhile, "
           "and the moving ion heats at Gamma_bg (kappa_lin d)", transport=True),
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


#: the factors every set has on: a program with no gate or readout error is not an experiment
ALWAYS_ON = ("gates", "spam")
#: the factors a set switches, in the ladder's order: bit i of a set's index is FREE[i]
FREE = tuple(f.key for f in FACTORS if f.key not in ALWAYS_ON)


def _ordered(on: Iterable[str]) -> tuple[str, ...]:
    on = set(on)
    unknown = on - set(_BY_KEY)
    if unknown:
        raise KeyError(f"no factor(s) {sorted(unknown)}")
    missing = set(ALWAYS_ON) - on
    if missing:
        raise ValueError(f"a set of factors has {', '.join(ALWAYS_ON)} on; this one leaves out {sorted(missing)}")
    return tuple(f.key for f in FACTORS if f.key in on)


def set_key(on: Iterable[str]) -> str:
    """The exact name of a set of factors: `set:` and one digit a factor, in `FACTORS`' order (1 on)."""
    on = set(_ordered(on))
    return "set:" + "".join("1" if f.key in on else "0" for f in FACTORS)


def set_of(key: str) -> tuple[str, ...]:
    """The factors a `set_key` has on, in the ladder's order."""
    bits = key.removeprefix("set:")
    if not key.startswith("set:") or len(bits) != len(FACTORS) or set(bits) - {"0", "1"}:
        raise ValueError(f"not a set of factors: {key!r} (set: and {len(FACTORS)} digits, 0 or 1)")
    return _ordered(f.key for f, b in zip(FACTORS, bits) if b == "1")


def set_index(on: Iterable[str]) -> int:
    """A set's place among `all_sets`: bit i is `FREE[i]`."""
    on = set(_ordered(on))
    return sum(1 << i for i, k in enumerate(FREE) if k in on)


def set_at(index: int) -> tuple[str, ...]:
    """The set at a place of `all_sets`."""
    if not 0 <= index < 1 << len(FREE):
        raise IndexError(index)
    return _ordered(ALWAYS_ON + tuple(k for i, k in enumerate(FREE) if index >> i & 1))


def all_sets() -> list[tuple[str, ...]]:
    """Every set of factors, `ALWAYS_ON` on in each: 2 ** len(FREE) of them, the last one the full model."""
    return [set_at(i) for i in range(1 << len(FREE))]


def set_label(on: Iterable[str]) -> str:
    """A set in words: by what it leaves out when that is shorter."""
    on = _ordered(on)
    off = [f.label.lower() for f in FACTORS if f.key not in on]
    if not off:
        return "The full model: every factor"
    extra = [f.label.lower() for f in FACTORS if f.key in on and f.key not in ALWAYS_ON]
    if len(off) <= len(extra):
        return "Full model without " + ", ".join(off)
    return "Gates, preparation and readout" + (" with " + ", ".join(extra) if extra else " only")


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
    #: drawn as a reference line, not a step of the ladder
    reference: bool = False
    #: "ladder" (cumulative), "loo" (the full model less one factor) or "recompile" (the case compiled
    #: again on a machine with `off` switched off, then judged by the full model on that machine)
    kind: str = "ladder"
    off: tuple[str, ...] = ()


def table_probabilities() -> dict:
    """The table's own probability per operation, as qccd-noise@6 computes them: 1Q 3r/2, 2Q 5r/4,
    readout, reset."""
    from ..evalset import load
    ev = load("qccd-noise@6")
    v = {k: _num(ev.param_text[k]) for k in ("r_1q", "r_2q", "p_readout", "p_reset")}
    return {"p1": 1.5 * v["r_1q"], "p2": 1.25 * v["r_2q"], "pm": v["p_readout"], "pr": v["p_reset"], "pidle": None}


def _num(text: str) -> float:
    """A parameter's value: a number, or numbers joined by + - * / (the texts write `5.5e-4 - 1.1e-5`)."""
    if not re.fullmatch(r"[0-9eE.+\-*/ ()]+", text.split("#")[0].strip()):
        raise ValueError(f"not arithmetic on numbers: {text!r}")
    return float(eval(text.split("#")[0], {"__builtins__": {}}, {}))  # noqa: S307 -- checked above


def steps() -> list[Step]:
    """The whole ladder: track A's references and steps, then track B's cumulative steps."""
    tp = table_probabilities()
    p2 = tp["p2"]
    out = [Step(f"uniform_{p:g}", f"Uniform p = {p:g}", "uniform", p={"p1": p, "p2": p, "pm": p, "pr": p, "pidle": p},
                reference=True) for p in UNIFORM_P]
    out.append(Step("uniform_helios", f"Uniform p = {p2:.3g} (the Helios 2Q gate's, everywhere)", "uniform",
                    p={"p1": p2, "p2": p2, "pm": p2, "pr": p2, "pidle": p2}))
    out.append(Step("circuit_helios", "Each operation its own table probability, on the logical circuit", "uniform",
                    p=tp))
    on: list[str] = []
    for f in FACTORS:
        on.append(f.key)
        if f.key == "gates":
            continue                     # gates and SPAM come on together: the first program step
        out.append(Step(f"+{f.key}" if f.key != "spam" else "program", "Native program on its machine: gates, "
                        "preparation and readout, transport free and cold" if f.key == "spam" else f"+ {f.label}",
                        "program", on=tuple(on)))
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
    coolings; compiling again on a machine whose transport leaves no heat drops them."""
    every = tuple(f.key for f in FACTORS)
    heat = ("junction_heat", "split_merge_heat", "swap_heat")
    return [Step("cold_transport", "Transport leaves no heat, compiled again (fewer coolings)", "program", on=every,
                 kind="recompile", off=heat),
            Step("no_heat", "No heat at all, compiled again (no background or transport heat, no cooling needed)",
                 "program", on=every, kind="recompile", off=heat + ("background_heat",))]


def noise_model(on: Iterable[str]):
    """qccd-noise-ladder@1 with the noise factors not in `on` switched off."""
    from .noise import NoiseLadder
    on = set(on)
    unknown = on - set(_BY_KEY)
    if unknown:
        raise KeyError(f"no factor(s) {sorted(unknown)}")
    off = [(p, False) for f in FACTORS if f.kind == "noise" and f.key not in on for p in f.params]
    return NoiseLadder(switches=tuple(sorted(off)))


def _curve(prims: dict, key: str) -> list[dict]:
    v = prims.get(key)
    if not isinstance(v, dict):
        return []
    if "curve" in v:
        return list(v["curve"])
    if "curve_by_degree" in v:
        return [pt for pts in v["curve_by_degree"].values() for pt in pts]
    return []


def machine_variant(doc: Mapping, on: Iterable[str]) -> dict:
    """A priced machine (`qccd.arch.paper.machine`'s) with the machine factors not in `on` switched off:
    their steps take no time, or leave no heat.  Every family's steps are priced by the same keys
    (`shuttle_segment` with `shuttle_speed`, `junction_cross`, `split`, `merge`, `ion_swap`, `cool`,
    and C2LR's / Grid's `swap_or_stay` and `reorder_or_not`), so one rule serves all six."""
    on = set(on)
    out = copy.deepcopy(dict(doc))
    pr = out["primitives"]

    def zero(keys: Sequence[str], field: str) -> None:
        for k in keys:
            for pt in _curve(pr, k):
                pt[field] = 0.0

    if "shuttle_time" not in on:
        if isinstance(pr.get("shuttle_speed"), dict):
            pr["shuttle_speed"]["speed_m_s"] = _FAST
        zero(("shuttle_segment", "junction_cross"), "us")
        if "swap_or_stay" in pr:
            pr["swap_or_stay"]["us"] = 0.0
    if "split_merge_time" not in on:
        zero(("split", "merge"), "us")
    if "swap_time" not in on:
        zero(("ion_swap",), "us")
        if "reorder_or_not" in pr:
            pr["reorder_or_not"]["us"] = 0.0
    if "cool_time" not in on:
        pr["cool"]["us"] = 0.0
    if "junction_heat" not in on:
        zero(("junction_cross",), "quanta")
        if "swap_or_stay" in pr:
            pr["swap_or_stay"]["quanta_swap"] = 0.0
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
