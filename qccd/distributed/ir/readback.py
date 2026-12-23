"""Read a finished hardware program back, without asking the compiler what it meant.

`events`    decodes the pulses, readouts and deliveries of the whole machine's program into the
            events of the lowered circuit, in clock order.  The pulses of a step are multiplied
            out and compared with the gate they are said to do; a step whose matrix is wrong, or
            whose pulses mix with another step's on one ion, is an error.
`simulate`  applies the same program to a random state, factories' pairs, readouts and resets
            included, and compares the data with the source circuit's result.

`proof.judge` then lets Lean compare the events with the distributed circuit and the source.
"""
from __future__ import annotations

import cmath
import math
from dataclasses import dataclass

import numpy as np

from ..factory import branches
from . import matrices
from .check import Source, _event
from .program import Dqc, Event, Net

__all__ = ["Mismatch", "Hardware", "events", "simulate"]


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


def events(hw: Hardware, p: Dqc, net: Net) -> tuple[list[Event], list[tuple[int, int | None]]]:
    """The events the program performs, in clock order, each with (end time, first instruction)."""
    shares, names = p.shares, hw.names(p)
    rows = []                                       # (time, tie, event, instruction)
    did: dict[tuple[int, int], list] = {}
    order: dict[str, list] = {}                     # ion -> the steps that touch it, in order
    delivered, tried = {}, {}
    for ins in hw.prog.instructions:
        meta = ins.meta
        if ins.type in ("init", "simd", "cool", "swap"):          # these move or cool ions: no gate
            if meta.get("decision"):
                e, t = hw.pair_of[meta["job"]], ins.t1
                count = tried.get((e, meta["attempt"]), 0)
                tried[e, meta["attempt"]] = count + 1
                if count == 1:                      # both ends of the attempt have moved on
                    s = shares[e]
                    won = meta["decision"] == "accept"
                    rows.append((t, 0, Event("pair" if won else "fail", s.src, e, other=s.dst), ins.id))
                    if won:
                        delivered[e] = t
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
            here = did.pop((u, k), [])
            if here:
                now = max(i.t1 for i in here)
            what = f"M{u}, `{o.label or o.kind}` ({o.args or o.pair})"
            if o.kind == "receive":
                now = max(now, delivered[o.pair])
            elif o.kind == "await":
                now = max(now, read.get(o.bit, 0))
            elif o.kind == "reset" and not here:
                # a run may end before the last reset: then nothing touches that ion again
                _check(all(at[1] < k for at in order.get(ion_of(f"e{o.pair}"), ())),
                       f"{what}: the ion is used again without its reset")
            elif o.kind in ("measure", "reset"):
                _check([(i.type, *i.ions) for i in here] == [(o.kind, ion_of(f"e{o.pair}"))],
                       f"{what}: not one {o.kind} of that ion")
                if o.kind == "measure":
                    rows.append((now, 1, _event(o, u, shares), here[0].id))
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
                # a correction that was not needed left no pulse: it is known right after what it waited for
                rows.append((now, 1 if here else 2, _event(o, u, shares), here[0].id if here else None))
    _check(not did, f"pulses that no step asks for: {sorted(did)}")
    rows.sort(key=lambda r: (r[0], r[1]))
    return [r[2] for r in rows], [(r[0], r[3]) for r in rows]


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
