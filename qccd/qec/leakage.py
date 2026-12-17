"""Leakage, sampled with Clifft: the noisy circuit as Clifft reads it, and as Stim's decoder prior.

A noise model that leaks (qccd-noise@8) writes one text, in Clifft's dialect of Stim's language
(`clifft.noncomp`, https://github.com/unitaryfoundation/clifft): Stim's operations and Pauli
channels, plus

    LEAKAGE(p) q ...                          the ion leaks out of the qubit with probability p
    LEAKAGE_INTERACTION(px, py, pz, 0) a b b a  a two-ion gate met a leaked ion: X, Y or Z on the
                                              other, computational one (the gate itself is skipped)
    LEVEL_TRANSITION[name] q ...              a repump: a leaked ion returns to |0> or |1>, or stays

A leaked ion takes no gate and no noise until a reset or a repump brings it back, and reads out
50/50 in any basis.  Clifft samples the text shot by shot (online execution).  Stim cannot read it,
so the decoder's prior is the text folded (`fold`): LEAKAGE(p) becomes DEPOLARIZE1(3p/4) -- the
paper's App. B leakage approximation, the channel every earlier model wrote -- and the partner
and repump lines, which act only on a leak that the fold has already priced, are dropped.

This is the only module that imports clifft (an `agent` extra, Python 3.12 or later), and it
imports it only when a leaking circuit is compiled.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Iterable, Mapping

__all__ = ["LeakageCircuit", "fold", "noiseless", "has_leakage", "repump_matrix", "version", "cores",
           "NOISE"]

#: every operation that is noise, in the texts emit_circuit writes: the stim names of the noise-operation
#: table (`qccd.evalset.syntax.NOISE_OPS`), and the Clifft lines its partner and repump entries write
NOISE = frozenset({"X_ERROR", "Y_ERROR", "Z_ERROR", "DEPOLARIZE1", "DEPOLARIZE2",
                   "PAULI_CHANNEL_1", "PAULI_CHANNEL_2",
                   "LEAKAGE", "LEAKAGE_INTERACTION", "LEVEL_TRANSITION"})

# Clifft's levels, in its order (`noncomp.Level`): g, e, leak_g, leak_e, lost
_G, _E, _LEAK_G, _LEAK_E, _LOST = range(5)


def _op(line: str) -> str:
    s = line.lstrip()
    end = len(s)
    for ch in "([ ":
        k = s.find(ch)
        if k != -1:
            end = min(end, k)
    return s[:end]


def _arg(line: str) -> float:
    return float(line[line.index("(") + 1:line.index(")")])


def _lines(text: str | Iterable[str]) -> list[str]:
    return text.splitlines() if isinstance(text, str) else list(text)


def has_leakage(text: str | Iterable[str]) -> bool:
    """Whether some line leaks an ion: only then is there anything for Clifft to sample."""
    return any(_op(ln) == "LEAKAGE" and _arg(ln) > 0 for ln in _lines(text))


def fold(text: str | Iterable[str]) -> str:
    """The Stim text: LEAKAGE(p) as DEPOLARIZE1(min(3/4, 3p/4)), partner and repump lines dropped,
    every other line as it is."""
    out = []
    for ln in _lines(text):
        op = _op(ln)
        if op == "LEAKAGE":
            targets = ln[ln.index(")") + 1:]
            out.append(f"DEPOLARIZE1({min(0.75, 0.75 * _arg(ln))!r}){targets}")
        elif op not in ("LEAKAGE_INTERACTION", "LEVEL_TRANSITION"):
            out.append(ln)
    return "\n".join(out)


def noiseless(text: str | Iterable[str]) -> str:
    """The text with every noise line taken out."""
    return "\n".join(ln for ln in _lines(text) if _op(ln) not in NOISE)


def repump_matrix(p0: float, p1: float) -> tuple[tuple[float, ...], ...]:
    """Clifft's T[to][from] for a repump: a leaked ion returns to |0> with probability p0, to |1>
    with p1, and stays leaked otherwise; a computational or lost ion is untouched.

    Staying is the column's deficit below 1, never a diagonal entry: Clifft reads T[g][g] = 1 as a
    jump to |0>, which measures a computational ion."""
    m = [[0.0] * 5 for _ in range(5)]
    for s in (_LEAK_G, _LEAK_E):
        m[_G][s], m[_E][s] = p0, p1
    return tuple(tuple(r) for r in m)


@dataclass(frozen=True)
class LeakageCircuit:
    """A noisy circuit with leakage: Clifft's text and the repump matrices its LEVEL_TRANSITION
    lines name."""

    text: str
    transitions: Mapping[str, tuple[tuple[float, ...], ...]]

    def model(self):
        from clifft import noncomp

        # a leaked ion reads 0 or 1 at random, in any basis, with no herald
        return noncomp.Model(transitions={k: [list(r) for r in m] for k, m in self.transitions.items()},
                             classifier=noncomp.Classifier([[1, 0, .5, .5, .5], [0, 1, .5, .5, .5]]))

    def program(self, text: str | None = None):
        from clifft import noncomp

        return noncomp.compile(self.text if text is None else text, self.model(), execution="online")

    def reference(self, shots: int = 4):
        """The noiseless detector and observable parities.  Clifft reports raw parities, where
        Stim's detector sampler reports each against this row."""
        import numpy as np

        r = self.program(noiseless(self.text)).sample(shots, seed=0)
        det, obs = np.asarray(r.detectors, dtype=bool), np.asarray(r.observables, dtype=bool)
        if (det != det[:1]).any() or (obs != obs[:1]).any():
            raise ValueError("the noiseless circuit's detectors or observables are not deterministic")
        return det[0], obs[0]

    def sampler(self, seed: int | None = None, threads: int = 1) -> Callable:
        """`draw(k) -> (detectors, observables)`, boolean arrays of k shots, each against the
        noiseless reference as Stim's sampler reports them.  Each draw takes its own seed from
        `seed`, so a run of draws is reproducible from it."""
        import numpy as np

        if isinstance(threads, bool) or not isinstance(threads, int) or threads < 1:
            raise ValueError(f"threads must be a positive integer, not {threads!r}")
        prog = self.program()
        ref_det, ref_obs = self.reference()
        seeds = np.random.default_rng(seed)

        def draw(k: int):
            s = int(seeds.integers(2 ** 63)) if seed is not None else None
            r = prog.sample(k, seed=s, threads=threads)
            return (np.asarray(r.detectors, dtype=bool) ^ ref_det,
                    np.asarray(r.observables, dtype=bool) ^ ref_obs)

        return draw


def cores() -> int:
    """The cores this process may run on: its affinity (a container's or a job's share) where the
    system reports one, else the machine's count."""
    import os

    n = os.process_cpu_count() if hasattr(os, "process_cpu_count") else None
    if n is None and hasattr(os, "sched_getaffinity"):
        n = len(os.sched_getaffinity(0))
    return max(1, n or os.cpu_count() or 1)


def version() -> str | None:
    from importlib import metadata

    try:
        return metadata.version("clifft")
    except metadata.PackageNotFoundError:
        return None
