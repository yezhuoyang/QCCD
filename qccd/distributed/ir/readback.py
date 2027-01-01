"""Read a finished hardware program back, without asking the compiler what it meant.

`run`       decodes the pulses, readouts and deliveries of the whole machine's program into the
            statements that every unit and link did, with their times.  The pulses of a step are
            multiplied out and compared with the gate they are said to do; a step whose matrix is
            wrong, or whose pulses mix with another step's on one ion, is an error.
`simulate`  applies the same program to a random state, factories' pairs, readouts and resets
            included, and compares the data with the source circuit's result.

`proof.judge` then lets Lean check that this run follows the unit programs, and what it proves about
every other run of them.
"""
from __future__ import annotations

import cmath
import math
from dataclasses import dataclass

import numpy as np

from ..factory import branches
from . import matrices
from .check import Source, _event
from .program import Dqc, Event, Net, Op

__all__ = ["Mismatch", "Hardware", "Done", "run", "events", "simulate"]


class Mismatch(ValueError):
    """The hardware program does not do what its unit's program says."""


def matrix(label: str) -> np.ndarray:
    return np.array(matrices.matrix(label), dtype=complex)


def _pulse(ins) -> list[tuple[list[str], np.ndarray]]:
    """An R or MS instruction as (ions, matrix) of each of its pulses."""
    out = []
    if ins.gate == "R":
        for ion, (theta, phi) in zip(ins.ions, ins.params, strict=True):
            c, s = math.cos(theta / 2), -1j * math.sin(theta / 2)
            out.append(([ion], np.array([[c, s * cmath.exp(-1j * phi)], [s * cmath.exp(1j * phi), c]])))
    elif ins.gate == "MS":
        for pair, (theta,) in zip(ins.pairs, ins.params, strict=True):
            out.append((list(pair), math.cos(theta / 2) * np.eye(4) - 1j * math.sin(theta / 2) * np.eye(4)[::-1]))
    else:
        raise Mismatch(f"instruction {ins.id}: no matrix for a {ins.gate} pulse")
    return out


def _apply(state: np.ndarray, m: np.ndarray, axes: list[int]) -> np.ndarray:
    k = len(axes)
    state = np.tensordot(m.reshape((2,) * (2 * k)), state, axes=(range(k, 2 * k), axes))
    return np.moveaxis(state, range(k), axes)


# ---------------------------------------------------------------- the program with its names

@dataclass
class Hardware:
    """The whole machine's program, and which step of which unit each instruction is said to do."""
    prog: object                                    # TSIR, with t0 and t1 on every instruction
    step: dict[int, tuple[int, int]]                # instruction -> (unit, position in its program)
    ports: dict[int, tuple[int, int]]               # pair -> loading ports
    pair_of: dict[int, int]                         # the factories' job number -> pair
    bits: dict[tuple[int, str], int]
    flight: int                                     # ns a message between two units takes

    def names(self, p: Dqc) -> dict[tuple, str]:
        """("q", qubit) and ("e", pair, unit) -> the ion's name in the whole machine's program."""
        out, seen, count = {}, {}, [0] * len(p.units)
        for q, u in enumerate(p.homes):
            out["q", q] = f"M{u}.q{count[u]}"
            count[u] += 1
        for ins in self.prog.instructions:
            if ins.meta.get("decision") == "accept":
                ion = ins.participants[0].ion
                u = int(ion.split(".")[0][1:])
                key = ("e", self.pair_of[ins.meta["job"]], u)
                if key in out:
                    raise Mismatch(f"pair e{key[1]} reaches M{u} twice")
                out[key] = ion
        return out


def _check(ok, why):
    if not ok:
        raise Mismatch(why)


@dataclass(frozen=True)
class Done:
    """One statement of a process as the hardware did it, or one failed attempt of a `try`."""
    proc: tuple                                     # ("unit", u) or ("link", a, b), as in `Net`
    op: Op                                          # the statement; a `try` stands for its `deliver` too
    start: int                                      # ns on the machine's clock
    stop: int
    event: Event | None = None                      # what it did to the ions
    ins: int | None = None                          # the first instruction that did it
    ok: bool = True                                 # False: a failed attempt


def run(hw: Hardware, p: Dqc, net: Net) -> list[Done]:
    """What every unit and every link did, in an order in which each statement comes after all it had
    to wait for: by the time it ended."""
    shares, names = p.shares, hw.names(p)
    rows = []                                       # (stop, 0 for a link's, position in its process, Done)
    did: dict[tuple[int, int], list] = {}
    order: dict[str, list] = {}                     # ion -> the steps that touch it, in order
    delivered, tried = {}, {}
    trying = {o.pair: ("link", *k) for k, ops in net.links.items() for o in ops if o.kind == "try"}
    make = {o.pair: o for ops in net.links.values() for o in ops if o.kind == "try"}
    for ins in hw.prog.instructions:
        meta = ins.meta
        if meta.get("factory") and "job" in meta:
            key = hw.pair_of[meta["job"]], meta["attempt"]
            began, count = tried.get(key, (ins.t0, 0))
            decided = bool(meta.get("decision"))
            tried[key] = min(began, ins.t0), count + decided
            if decided and count == 1:              # both ends of the attempt have moved on
                e, s, won = key[0], shares[key[0]], meta["decision"] == "accept"
                if won:
                    delivered[e] = ins.t1
                rows.append((ins.t1, 0, len(rows), Done(trying[e], make[e], tried[key][0], ins.t1, Event(
                    "pair" if won else "fail", s.src, e, other=s.dst), ins.id, won)))
            continue
        if ins.type in ("init", "simd", "cool", "swap"):          # these move or cool ions: no gate
            continue
        if ins.type == "barrier" and not meta.get("skipped"):
            continue
        key = hw.step.get(ins.id)
        _check(key is not None, f"instruction {ins.id} ({ins.type}) belongs to no step")
        did.setdefault(key, []).append(ins)
        for ion in [*ins.ions, *(q for pr in ins.pairs for q in pr)]:
            at = order.setdefault(ion, [])
            if not at or at[-1] != key:
                _check(key not in at, f"{ion}: the pulses of two steps are mixed")
                at.append(key)

    read = {o.bit: max(i.t1 for i in did[u, k]) for u, ops in net.units.items() for k, o in enumerate(ops)
            if o.kind == "measure" and (u, k) in did}
    for u, ops in net.units.items():
        now = 0
        ion_of = lambda a: names["q", int(a[1:])] if a[0] == "q" else names["e", int(a[1:]), u]  # noqa: E731, B023
        for k, o in enumerate(ops):
            here, event = did.pop((u, k), []), None
            start = min((i.t0 for i in here), default=now)
            now = max((i.t1 for i in here), default=now)
            what = f"M{u}, `{o.label or o.kind}` ({o.args or o.pair})"
            if o.kind == "receive":
                start = now = max(now, delivered[o.pair])
            elif o.kind == "await":
                start = now = max(now, read[o.bit] + hw.flight)
            elif o.kind == "reset" and not here:
                # a run may end before the last reset: then nothing touches that ion again
                _check(all(at[1] < k for at in order.get(ion_of(f"e{o.pair}"), ())),
                       f"{what}: the ion is used again without its reset")
            elif o.kind in ("measure", "reset"):
                _check([(i.type, *i.ions) for i in here] == [(o.kind, ion_of(f"e{o.pair}"))],
                       f"{what}: not one {o.kind} of that ion")
                if o.kind == "measure":
                    event = _event(o, u, shares)
            elif o.kind == "gate":
                off = o.cond is not None and not hw.bits[o.cond]
                ions = [ion_of(a) for a in o.args]
                if off:
                    _check(all(i.type == "barrier" for i in here), f"{what}: pulses although its bit is 0")
                else:
                    _check(all(i.type == "gate" for i in here), f"{what}: something else than pulses")
                    got = np.eye(1 << len(ions), dtype=complex).reshape((2,) * (2 * len(ions)))
                    for ins in here:
                        for on, m in _pulse(ins):
                            _check(set(on) <= set(ions), f"{what}: a pulse on {on}")
                            got = _apply(got, m, [ions.index(x) for x in on])
                    want = matrix(o.label)
                    overlap = abs(np.vdot(want, got.reshape(want.shape))) / len(want)
                    _check(abs(overlap - 1) < 1e-9, f"{what}: its pulses do something else (overlap {overlap:.6f})")
                event = _event(o, u, shares)
            rows.append((now, 1, k, Done(("unit", u), o, start, now, event, here[0].id if here else None)))
    _check(not did, f"pulses that no step asks for: {sorted(did)}")
    return [r[3] for r in sorted(rows, key=lambda r: r[:3])]


def events(hw: Hardware, p: Dqc, net: Net) -> list[Event]:
    """What the hardware did to the ions, in the order of its clock."""
    return [d.event for d in run(hw, p, net) if d.event]


# ---------------------------------------------------------------- simulation

def simulate(hw: Hardware, p: Dqc, net: Net, source: list[Source], attempts, seed: int = 0) -> dict:
    """The program on a random state of the data.  Returns the fidelity with the source circuit's
    result, the number of readouts and the largest deviation of a readout's odds from one half."""
    names = hw.names(p)
    n = len(p.homes)
    rng = np.random.default_rng(seed)
    start = rng.normal(size=(2,) * n) + 1j * rng.normal(size=(2,) * n)
    start /= np.linalg.norm(start)
    want = start
    for g in source:
        want = _apply(want, matrix(g.name + (f"({g.params})" if g.params else "")), list(g.args))

    axis = {names["q", q]: q for q in range(n)}
    state, known, off, reads = start, {}, 0.0, 0
    pending: dict[int, int] = {}
    steps = []
    for ins in hw.prog.instructions:
        first = ins.meta.get("decision") == "accept"
        steps.append((ins.t1 if first or ins.type in ("measure", "reset") else ins.t0 or 0, not first, ins.id, ins))
    for *_, ins in sorted(steps, key=lambda s: s[:3]):
        if ins.meta.get("decision") == "accept":
            e = hw.pair_of[ins.meta["job"]]
            pending[e] = pending.get(e, 0) + 1
            if pending[e] == 2:
                s = p.shares[e]
                _, pair = branches(tuple(attempts[e][-1]["signs"]))
                a, b = names["e", e, s.src], names["e", e, s.dst]
                state = np.multiply.outer(state, np.array(pair).reshape(2, 2).T)     # bit 0 is the first half
                axis[a], axis[b] = state.ndim - 2, state.ndim - 1
        elif ins.type == "gate":
            for on, m in _pulse(ins):
                state = _apply(state, m, [axis[x] for x in on])
        elif ins.type == "measure":
            ion, = ins.ions
            u, k = hw.step[ins.id]
            bit = hw.bits[net.units[u][k].bit]
            state = np.take(state, bit, axis=axis[ion])
            odds = float(np.linalg.norm(state) ** 2)
            off, reads = max(off, abs(odds - 0.5)), reads + 1
            state = state / math.sqrt(odds)
            gone = axis.pop(ion)
            axis = {x: i - (i > gone) for x, i in axis.items()}
    _check(len(axis) == n, f"ions still entangled at the end: {sorted(set(axis) - {names['q', q] for q in range(n)})}")
    state = np.moveaxis(state, [axis[names["q", q]] for q in range(n)], range(n))
    return dict(fidelity=float(abs(np.vdot(want, state)) ** 2), readouts=reads, oddsOff=off)
