"""A hand-built schedule of the chain (schedule.py) as a noisy stim circuit, under the study's channel forms.

The channels are the clauses of the study's noise models (qccd/evalset/library/qccd-noise@9.eval), applied by hand
to the schedule's events, since no compiled programme stands behind it for the evaluator to read:

    prepare, reset      X_ERROR(p_reset) on the ions
    idle dephasing      Z_ERROR(0.5 (1 - exp(-t / t_lin - (t / t_g)^2))) on an ion, before each physical operation
                        on it, t its idle time since its last one
    readout             X_ERROR(p_readout) before a measurement
    two-ion gate        DEPOLARIZE2(5/4 r_2q + slope x n) after the gate, n the heat of the chain: the background
                        rate times the time since the chain was last cooled (its preparation, or the end of the
                        last mid-circuit measurement round, which cools it)
    one-ion pulse       DEPOLARIZE1(3/2 r_1q): one pulse an ion a gate (the lowering of CX and CZ to the two-ion
                        gate and pulses, adjacent pulses merged), one more for an ancilla's closing H
    crosstalk           DEPOLARIZE1(3/2 r_crosstalk_near) on every data ion after a mid-circuit measurement round:
                        all share the trap with a measured ion, so none is "far"
    leakage             every leakage clause (idle, gates, pulses, and `leak_mcm` per unmeasured ion per
                        measurement round) only adds to the probability that a shot is REJECTED: the experiment
                        discards a shot in which it detects leakage, so an accepted shot carries none and the
                        circuit holds no leakage at all

`settings(model, task)` reads a model's numbers from the published model itself (`qccd.qec.noise.describe`): the
chain's own model, or the study's graded model with nothing changed.
"""

from __future__ import annotations

import functools
import json
import math
import sys
from decimal import Decimal
from pathlib import Path

import stim

__all__ = ["settings", "price"]


ROOT = Path(__file__).resolve().parents[3]
#: the physics table whose background heating the study's models heat the chain by
PHYSICS = ROOT / "qccd" / "workspace" / "physics" / "qccd-physics@8.json"


@functools.lru_cache(maxsize=None)
def _published(model: str) -> dict:
    for p in (str(ROOT), str(ROOT / "goals" / "goal3")):
        if p not in sys.path:
            sys.path.insert(0, p)
    from qccd.qec import noise

    return noise.describe(model)["settings"]


def settings(model: str, task: str | None = None) -> dict:
    """The numbers of the published noise model `model`, as `price` takes them.  Under the chain's own model a
    task's two-ion gate error is its code's (`repro.chain_r_2q`); the study's models heat the chain at the
    background rate of their physics table."""
    s = _published(model)
    import repro

    P = {k: s.get(k, 0.0) for k in ("r_1q", "r_2q", "leak_1q", "leak_2q", "p_reset", "p_readout", "r_crosstalk_near",
                                    "r_crosstalk_far", "t_g", "leak_idle_per_s", "slope", "leak_mcm")}
    P["t_lin"] = s.get("t_lin", math.inf)           # a model without the exponential term names no such time
    P["heating"] = bool(s.get("heating", False))
    P["gamma_bg_per_s"] = 0.0
    if model == repro.CHAIN_NOISE:
        if task is not None:
            P["r_2q"] = repro.chain_r_2q(task)
    elif P["heating"]:
        physics = json.loads(PHYSICS.read_text(encoding="utf-8"))
        # quanta per millisecond in the table: per second, exactly
        P["gamma_bg_per_s"] = float(Decimal(repr(physics["heating"]["anomalous_rate_quanta_per_ms"])) * 1000)
    return P


class _Records:
    """The measurement record: which measurement holds which check, and the detectors and observables."""

    def __init__(self, circuit, sched):
        self.c, self.s = circuit, sched
        self.n = 0
        self.rec = {}

    def ancilla(self, r, kind, row):
        """Right after the measurement of the ancilla that holds check (cycle r, kind, row)."""
        self.rec[(r, kind, row)] = self.n
        self.n += 1
        targets = [stim.target_rec(self.rec[(r, kind, row)] - self.n)]
        if r > 0:
            targets.append(stim.target_rec(self.rec[(r - 1, kind, row)] - self.n))
        if r > 0 or kind == self.s.basis:
            self.c.append("DETECTOR", targets, [r, 0 if kind == "X" else 1, row])

    def data(self):
        """Right after the measurement of every data ion."""
        code, basis, n = self.s.code, self.s.basis, self.s.code.n
        base = self.n
        self.n += n
        H = code.HX if basis == "X" else code.HZ
        L = code.LX if basis == "X" else code.LZ
        for row in range(H.shape[0]):
            targets = [stim.target_rec(base + j - self.n) for j in range(n) if H[row, j]]
            targets.append(stim.target_rec(self.rec[(self.s.cycles - 1, basis, row)] - self.n))
            self.c.append("DETECTOR", targets, [self.s.cycles, 0 if basis == "X" else 1, row])
        for i, lrow in enumerate(L):
            self.c.append("OBSERVABLE_INCLUDE", [stim.target_rec(base + j - self.n) for j in range(n) if lrow[j]], i)


def price(sched, P: dict):
    """(stim circuit, probability that a shot is rejected for leakage, a few numbers of the schedule) of `sched`
    under the settings `P`.  A detector's coordinates are (cycle, 0 for an X check and 1 for a Z check, row)."""
    code = sched.code
    n, na = code.n, code.ancillas
    heat = P["heating"]
    c = stim.Circuit()
    R = _Records(c, sched)
    last = [0.0] * (n + na)             # when each ion's last physical operation ended
    cooled_at = 0.0
    keep = 1.0                          # the probability that nothing has leaked so far
    stats = {"nbar_max": 0.0, "nbar_sum": 0.0, "gates": 0, "window_max": 0.0}
    p1 = min(0.75, 1.5 * P["r_1q"])
    pxt = min(0.75, 1.5 * P["r_crosstalk_near"])

    def idle(q, t0):
        nonlocal keep
        w = t0 - last[q]
        if w <= 0:
            return
        x = (w / P["t_lin"] if math.isfinite(P["t_lin"]) else 0.0) + (w / P["t_g"]) ** 2
        pz = min(0.5, 0.5 * (1.0 - math.exp(-x)))
        if pz > 0:
            c.append("Z_ERROR", [q], pz)
        if q < n:
            stats["window_max"] = max(stats["window_max"], w)
        keep *= 1.0 - min(1.0, P["leak_idle_per_s"] * w)

    def pulse(q):
        nonlocal keep
        if p1 > 0:
            c.append("DEPOLARIZE1", [q], p1)
        keep *= 1.0 - P["leak_1q"]

    batch = 0
    for kind, ions, t0, t1 in sched.events:
        if kind == "prepare":
            c.append("R", ions)
            if P["p_reset"]:
                c.append("X_ERROR", ions, P["p_reset"])
        elif kind == "pulse":                       # H on a data ion: the X memory's preparation and readout
            q = ions[0]
            idle(q, t0)
            c.append("H", [q])
            pulse(q)
            last[q] = t1
        elif kind == "h_in":                        # an ancilla's opening H merges into its first gate's pulse
            q = ions[0]
            idle(q, t0)
            c.append("H", [q])
            last[q] = t1
        elif kind == "h_out":
            q = ions[0]
            c.append("H", [q])
            pulse(q)
            last[q] = t1
        elif kind in ("cx", "cz"):
            for q in ions:
                idle(q, t0)
            c.append("CX" if kind == "cx" else "CZ", list(ions))
            nbar = P["gamma_bg_per_s"] * (t0 - cooled_at) if heat else 0.0
            c.append("DEPOLARIZE2", list(ions), min(15 / 16, 1.25 * P["r_2q"] + (P["slope"] * nbar if heat else 0.0)))
            keep *= (1.0 - P["leak_2q"] / 2) ** 2
            for q in ions:
                pulse(q)
                last[q] = t1
            stats["nbar_max"] = max(stats["nbar_max"], nbar)
            stats["nbar_sum"] += nbar
            stats["gates"] += 1
        elif kind in ("mcm", "final_ancilla"):
            used = sched.batches[batch]
            batch += 1
            for r, k2, row, a in used:
                idle(a, t0)
                if P["p_readout"]:
                    c.append("X_ERROR", [a], P["p_readout"])
                c.append("M", [a])
                R.ancilla(r, k2, row)
            if kind == "mcm":
                anc = [a for *_, a in used]
                c.append("R", anc)
                if P["p_reset"]:
                    c.append("X_ERROR", anc, P["p_reset"])
                for a in anc:
                    last[a] = t1
                if pxt > 0:
                    c.append("DEPOLARIZE1", list(range(n)), pxt)
                keep *= (1.0 - P["leak_mcm"]) ** n
                cooled_at = t1                      # the measurement round cools the chain
            c.append("TICK")
        elif kind == "final_data":
            for q in ions:
                idle(q, t0)
            if P["p_readout"]:
                c.append("X_ERROR", list(ions), P["p_readout"])
            c.append("M", list(ions))
            R.data()
    return c, 1.0 - keep, stats
