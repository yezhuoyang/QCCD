"""Syndrome extraction for a bicycle chain code: the schedule, its checks, the memory circuit.

A self-dual bicycle chain has one X check and one Z check per cell (i, j) of the l x m lattice,
both with the support of row (i, j) of [A | A^T].  One ancilla measures each check.  A round is
eight CNOT layers: in each, every X ancilla meets the data qubit one monomial of [A | A^T] away
from its cell, and every Z ancilla the data qubit one (other) monomial away.  A monomial is
(block, r, s): block 0 is A's half (H data), block 1 is A^T's (V data), shifted by x^r y^s.

`SCHEDULE_B2` is the eight-layer extraction of Ismail et al. 2026 (App. B.2) for the [[42,6,6]]
code, written as those monomials.  `check_schedule` decides what makes a schedule a syndrome
round: every ancilla meets each data qubit of its check exactly once, no data qubit meets two
ancillas in one layer, and the X and Z lanes never reach one data qubit in the same layer.

`memory_circuit` writes the memory experiment as a stim circuit (noiseless, with detectors and
the row logicals as observables): the form `qccd.qec.stim_import.from_stim` reads, so the
platform's compilers and pages take it as they take any code's.  Data are qubits 0..n-1 (the
code's own order), X ancillas n.. n+lm-1, Z ancillas after them.
"""
from __future__ import annotations

from .bicycle import BicycleChain

#: (X lane monomial, Z lane monomial) per CNOT layer, for [[42,6,6]]: (block, x power, y power)
SCHEDULE_B2 = (
    ((0, 1, 4), (1, 0, 0)),
    ((1, 2, 3), (0, 0, 0)),
    ((0, 1, 2), (1, 0, 4)),
    ((1, 2, 5), (0, 1, 2)),
    ((1, 0, 4), (0, 0, 3)),
    ((0, 0, 3), (1, 2, 5)),
    ((1, 0, 0), (0, 1, 4)),
    ((0, 0, 0), (1, 2, 3)),
)


def target(code: BicycleChain, check: int, mono) -> int:
    """The data qubit monomial `mono` reaches from check `check` (indexed like a cell)."""
    b, r, s = mono
    i, j = divmod(check, code.m)
    return code.index(b, i + r, j + s)


def layer(code: BicycleChain, schedule, k: int) -> tuple[dict, dict]:
    """({X check: data qubit}, {Z check: data qubit}) of CNOT layer k."""
    mx, mz = schedule[k]
    L = code.l * code.m
    return ({c: target(code, c, mx) for c in range(L)}, {c: target(code, c, mz) for c in range(L)})


def check_schedule(code: BicycleChain, schedule) -> dict:
    """What makes `schedule` one syndrome round of `code`; every value must be True."""
    L = code.l * code.m
    seen_x = {c: [] for c in range(L)}
    seen_z = {c: [] for c in range(L)}
    collision_free = disjoint = True
    for k in range(len(schedule)):
        X, Z = layer(code, schedule, k)
        collision_free &= len(set(X.values())) == L and len(set(Z.values())) == L
        disjoint &= not (set(X.values()) & set(Z.values()))
        for c in range(L):
            seen_x[c].append(X[c])
            seen_z[c].append(Z[c])
    exact = all(sorted(seen_x[c]) == code.check_support(c) and sorted(seen_z[c]) == code.check_support(c)
                for c in range(L))
    return {"supports_exact": exact, "collision_free": collision_free, "x_and_z_disjoint_each_layer": disjoint,
            "one_monomial_per_lane_per_layer": all(len(m) == 2 for m in schedule)}


def memory_circuit(code: BicycleChain, schedule=SCHEDULE_B2, rounds: int = 1, basis: str = "Z"):
    """The memory experiment: data prepared in the `basis` eigenstate, `rounds` syndrome rounds,
    the data read out in `basis`; noiseless (a noise model is applied by whoever samples it)."""
    import stim

    if basis not in ("Z", "X"):
        raise ValueError(f"basis is Z or X, not {basis!r}")
    n, L = code.n, code.l * code.m
    xa = [n + c for c in range(L)]
    za = [n + L + c for c in range(L)]
    c = stim.Circuit()
    c.append("R" if basis == "Z" else "RX", list(range(n)))
    meas = []                                   # (kind, check, round), in measurement order
    c.append("RX", xa)
    c.append("R", za)
    for r in range(rounds):
        c.append("TICK")
        for k in range(len(schedule)):
            X, Z = layer(code, schedule, k)
            pairs = []
            for ch in range(L):
                pairs += [xa[ch], X[ch], Z[ch], za[ch]]     # X ancilla controls; Z ancilla is the target
            c.append("CX", pairs)
            c.append("TICK")
        c.append("MRX", xa)                    # measure and reset: the next round starts here, and the
        c.append("MR", za)                     # final readout is told from the ancillas' (stim_import)
        meas += [("X", ch, r) for ch in range(L)] + [("Z", ch, r) for ch in range(L)]
    c.append("M" if basis == "Z" else "MX", list(range(n)))
    total = len(meas) + n
    rec = lambda idx: stim.target_rec(idx - total)
    where = {m: k for k, m in enumerate(meas)}
    for r in range(rounds):
        for kind in ("X", "Z"):
            for ch in range(L):
                if r == 0 and kind != basis:
                    continue                    # the first round of the other kind is random
                t = [rec(where[(kind, ch, r)])]
                if r:
                    t.append(rec(where[(kind, ch, r - 1)]))
                c.append("DETECTOR", t)
    for ch in range(L):
        c.append("DETECTOR", [rec(len(meas) + q) for q in code.check_support(ch)]
                 + [rec(where[(basis, ch, rounds - 1)])])
    for k, (b, i) in enumerate(code.row_logicals()):
        c.append("OBSERVABLE_INCLUDE", [rec(len(meas) + q) for q in code.row_support(b, i)], k)
    return c


def memory_experiment(code: BicycleChain, schedule=SCHEDULE_B2, rounds: int = 1, basis: str = "Z",
                      name: str | None = None):
    """`memory_circuit` as the platform's `MemoryExperiment` (QASM, detectors, observables)."""
    from ..qec.stim_import import from_stim
    d = code.distance(6) or 0
    tag = name or f"bc{code.n}_mem_{basis.lower()}{rounds}"
    return from_stim(memory_circuit(code, schedule, rounds, basis), name=tag, code=f"bc{code.n}",
                     distance=d, rounds=rounds, basis=basis)
