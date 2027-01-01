"""The 40-ion stationary chain as a machine with one trap and no transport, and a memory experiment on it as a
timed schedule.

HAND-BUILT.  `schedule(code, basis, cycles)` follows the paper's Appendix C by hand: bare ancillas, one gate at a
time, each check's opening H first, X and Z checks interleaved, a check's data ions in ascending index, as many
ancillas as the paper reads together in one mid-circuit measurement (MCM) round, then reset and used again, and
the last batch read with the data.  It is NOT the output of the study's compiler and no rule set has checked it:
the compiler holds at most 15 ions in a trap, and the study's rule sets price machines whose ions move.

Durations.  An MCM round takes the fit the paper prints on its Fig. 14, (1 + 0.0218 n_a) x 6.84 ms for n_a
ancillas.  A controlled-Pauli (one two-ion gate with its one-ion pulses) takes `T_CP`, the one fitted duration:
least squares of the paper's eight cycle times (Table 6) gives 0.4968 ms, and with it every cycle time comes
out within 0.8% of the printed one (`cycle_ms`, tests/test_goal3_chain40.py).
"""

from __future__ import annotations

from dataclasses import dataclass, field

__all__ = ["T_CP", "mcm_s", "Schedule", "schedule", "cycle_ms", "fit_t_cp"]

#: a controlled-Pauli's duration in seconds: `fit_t_cp()`, as the reproduction recorded it (2026-12-25)
T_CP = 0.4968e-3


def mcm_s(ancillas: int) -> float:
    """A mid-circuit measurement round of `ancillas` ions, in seconds (the paper's Fig. 14, as printed)."""
    return (1.0 + 0.0218 * ancillas) * 6.84e-3


@dataclass
class Schedule:
    code: object
    basis: str
    cycles: int
    #: (kind, ions, start, end), in the order they run; times in seconds
    events: list = field(default_factory=list)
    gates: int = 0                                  # controlled-Paulis
    mcm_rounds: int = 0                             # the final readout is not one
    #: per batch of ancillas: [(cycle, "X" | "Z", row, ancilla ion)]
    batches: list = field(default_factory=list)
    #: first gate to last gate or MCM round: the paper's "circuit duration"
    duration: float = 0.0


def schedule(code, basis: str, cycles: int, t_cp: float = T_CP) -> Schedule:
    """The memory experiment of `code` in `basis` ("X" or "Z") over `cycles` rounds of syndrome extraction."""
    n, na = code.n, code.ancillas
    s = Schedule(code, basis, cycles)
    ev, t = s.events, 0.0
    ev.append(("prepare", tuple(range(n + na)), t, t))
    if basis == "X":
        ev.extend(("pulse", (q,), t, t) for q in range(n))
    checks = [(r, kind, row) for r in range(cycles) for kind, row in code.check_order()]
    for b0 in range(0, len(checks), na):
        used = []
        for i, (r, kind, row) in enumerate(checks[b0:b0 + na]):
            a = n + i
            used.append((r, kind, row, a))
            H = code.HX if kind == "X" else code.HZ
            ev.append(("h_in", (a,), t, t))
            for j in range(n):
                if H[row, j]:
                    ev.append(("cx" if kind == "X" else "cz", (a, j), t, t + t_cp))
                    t += t_cp
                    s.gates += 1
            ev.append(("h_out", (a,), t, t))
        s.batches.append(used)
        ancillas = tuple(a for *_, a in used)
        if b0 + na < len(checks):
            d = mcm_s(na)
            ev.append(("mcm", ancillas, t, t + d))
            t += d
            s.mcm_rounds += 1
        else:
            ev.append(("final_ancilla", ancillas, t, t))
    s.duration = t
    if basis == "X":
        ev.extend(("pulse", (q,), t, t) for q in range(n))
    ev.append(("final_data", tuple(range(n)), t, t))
    return s


def cycle_ms(code, t_cp: float = T_CP) -> float:
    """The schedule's time per cycle in milliseconds, as the paper's Table 6 counts it: a sixth of six cycles."""
    return schedule(code, "Z", 6, t_cp).duration * 1e3 / 6


def fit_t_cp(codes) -> float:
    """The controlled-Pauli duration that best gives the cycle times the paper prints, by least squares."""
    num = den = 0.0
    for c in codes:
        s = schedule(c, "Z", 6, t_cp=1.0)           # with a unit gate time the duration is gates + MCM time
        rest = c.cycle_ms * 6e-3 - s.mcm_rounds * mcm_s(c.ancillas)
        num += s.gates * rest
        den += s.gates * s.gates
    return num / den
