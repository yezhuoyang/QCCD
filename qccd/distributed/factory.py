"""Single-channel reference model (Knollmann et al., Eqs. 2–5 and Fig. 9).

An attempt here means one bilateral distillation of two heralded raw pairs.
Each raw pair is a classical mixture of a signed Psi state and |11>.
The model assumes common optical phase, symmetric links and ideal local gates.
"""
from __future__ import annotations

import cmath
import itertools
import math
import random
from fractions import Fraction
from functools import lru_cache

from ..gadget.logic.statevec import SparseState

EXCITATION = 0.198
HERALD_PROBABILITY = 2 * EXCITATION * 0.94 * 0.005 * 0.98
CYCLE_NS = 75 + 2 / math.pi * 75 * math.asin(math.sqrt(EXCITATION)) + 12 * 6.63 + 60
SERIAL_FIXED_US = 100 + 325 + 300


def factory_certificate(saved=None):
    """Certify the simulator's two raw mixture weights against the bilateral projection."""
    import hashlib

    from .admission import FACTORY_PROJECTION, certify, checker_hash, run_bytes

    good = 1 - Fraction(str(EXCITATION))
    model = {"goodFractions": [[good.numerator, good.denominator]] * 2}
    result = certify(model, checker=FACTORY_PROJECTION) if saved is None else saved
    expected = good**2 / 2
    if (result["run_sha256"] != hashlib.sha256(run_bytes(model)).hexdigest() or
            result["checker_sha256"] != checker_hash(FACTORY_PROJECTION) or
            result["densityTheorem"] != "QCCD.Distributed.FactoryProjection.factory_density" or
            result["rateTheorem"] != "QCCD.Distributed.FactoryProjection.rate_correct" or
            result["probability"] != [expected.numerator, expected.denominator]):
        raise ValueError("factory certificate disagrees with the raw-pair model")
    return result


@lru_cache(maxsize=16)
def branches(signs: tuple[int, int], phases: tuple[float, float] = (0.0, 0.0),
             good_fractions: tuple[float, float] | None = None):
    """Map each target readout to (probability, normalized survivor amplitudes).

    Only the accepted (1,1) outcome has a pure, reusable survivor in this
    model. Compute its amplitudes by projecting the actual four-ion state.
    Bit order is control A, control B, target A, target B (least bit first).
    """
    if good_fractions is not None and (len(good_fractions) != 2 or
                                      not all(0 <= g <= 1 for g in good_fractions)):
        raise ValueError("expected two raw-pair fractions in [0,1]")
    probabilities = dict.fromkeys(itertools.product(range(2), repeat=2), 0.0)
    survivor = None
    for bad1, bad2 in itertools.product((False, True), repeat=2):
        state = SparseState(4)
        weight = 1.0
        for offset, bad in ((0, bad1), (2, bad2)):
            good = 1 - EXCITATION if good_fractions is None else good_fractions[offset // 2]
            if bad:
                weight *= EXCITATION if good_fractions is None else 1 - good
                state.x(offset)
                state.x(offset + 1)
            else:
                weight *= good
                state.h(offset)
                state.cx(offset, offset + 1)
                state.x(offset + 1)
                pair = offset // 2
                state.phase(offset, signs[pair] * cmath.exp(1j * phases[pair]))
        if weight == 0:
            continue
        state.cx(0, 2)
        state.cx(1, 3)
        for basis, amplitude in state.amp.items():
            outcome = ((basis >> 2) & 1, (basis >> 3) & 1)
            probabilities[outcome] += weight * abs(amplitude) ** 2
        if state.postselect(2, 1) and state.postselect(3, 1):
            if survivor is not None:
                raise ValueError("accepted output has multiple mixture components")
            survivor = tuple(state.amp.get(12 + i, 0j) for i in range(4))
    return tuple(probabilities.items()), survivor


def raw_cycles(rng: random.Random) -> int:
    return 1 + math.floor(math.log1p(-rng.random()) / math.log1p(-HERALD_PROBABILITY))


def sample_attempt(rng: random.Random, *, good_fractions: tuple[float, float] | None = None) -> dict:
    signs = tuple(rng.choice((-1, 1)) for _ in range(2))
    outcomes, _ = branches(signs, good_fractions=good_fractions)
    readouts, weights = zip(*outcomes)
    return {"cycles": [raw_cycles(rng), raw_cycles(rng)], "signs": list(signs),
            "targets": list(rng.choices(readouts, weights=weights)[0])}


def study(trials: int, seed: int) -> dict:
    """Serial control from Eq. 4 with the three block durations added.

    Eq. 4 includes shuttle handoffs and neglects the recoil-correction duration.
    No independent ticks, contention or output queue are modeled here.
    """
    if trials < 1:
        raise ValueError("trials must be positive")
    rng = random.Random(seed)
    cycles = kept = 0
    for _ in range(trials):
        attempt = sample_attempt(rng)
        cycles += sum(attempt["cycles"])
        kept += attempt["targets"] == [1, 1]
    raw_time_us = cycles * CYCLE_NS / 1000
    seconds = (raw_time_us + trials * SERIAL_FIXED_US) / 1e6
    return {"model": "serial-reference", "seed": seed, "distillations": trials,
            "accepted": kept, "acceptance": kept / trials,
            "analytic_acceptance": (1 - EXCITATION) ** 2 / 2,
            "mean_raw_herald_us": raw_time_us / (2 * trials),
            "serial_pairs_per_second": kept / seconds}
