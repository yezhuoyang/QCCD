"""The paper's estimator of a memory's logical error rate (arXiv:2606.06455, Eq. 1).

A memory of k logical qubits is run for n = 1, 2, ... cycles; with p_log(n) the share of shots in which any
logical qubit is wrong after n cycles, the paper fits

    1 - p_log(n) = A ((1 + exp(-n / tau)) / 2)^k ,        p_L = (1 - exp(-1 / tau)) / 2 ,

and reports p_L, the logical error rate per cycle and per logical qubit.  A takes up what does not grow with
the cycles (preparation and readout).  Both A and tau are free here, as in the reproduction's runs.

It is not the estimator of the study's eight codes, which take one circuit of a fixed number of rounds and
1 - (1 - p)^(1 / rounds).  `per_round_of` gives what that estimator would read off the fitted curve.

Needs numpy and scipy; nothing of the repository.
"""

from __future__ import annotations

import math

__all__ = ["fit", "estimate", "per_round_of"]


def fit(cycles, shots, errors, k: int, starts=(1.0, 3.0, 5.0, 8.0)):
    """(A, tau, p_L) of the least-squares fit of Eq. (1) to the points (cycles[i], errors[i] / shots[i]), each
    weighted by its binomial standard error."""
    import numpy as np
    from scipy.optimize import least_squares

    ns = np.asarray(cycles, float)
    shots = np.asarray(shots, float)
    errors = np.asarray(errors, float)
    y = 1 - errors / shots
    sig = np.sqrt(np.maximum(errors, 1.0) * (1 - errors / shots)) / shots
    sig = np.maximum(sig, 1.0 / shots)

    def model(x):
        A, lt = x
        return A * ((1 + np.exp(-ns / math.exp(min(lt, 40.0)))) / 2) ** k

    best = None
    for lt0 in starts:                               # the logarithm of tau, from several starts
        r = least_squares(lambda x: (model(x) - y) / sig, [1.0, lt0], method="lm")
        if best is None or r.cost < best.cost:
            best = r
    A, lt = best.x
    tau = math.exp(min(lt, 40.0))
    return float(A), tau, 0.5 * (1 - math.exp(-1 / tau))


def estimate(cycles, shots, errors, k: int, boots: int = 1000, seed: int = 7) -> dict:
    """The fit, with a 95% interval of p_L by a parametric bootstrap: every point's error count drawn again
    from a binomial at its observed rate, `boots` times, and the fit repeated."""
    import numpy as np

    A, tau, pL = fit(cycles, shots, errors, k)
    rng = np.random.default_rng(seed)
    shots = np.asarray(shots)
    errors = np.asarray(errors)
    draws = []
    for _ in range(boots):
        e = rng.binomial(shots, errors / shots)
        draws.append(fit(cycles, shots, e, k, starts=(math.log(tau),))[2])
    lo, hi = (float(v) for v in np.percentile(draws, [2.5, 97.5]))
    return {"A": A, "tau": tau, "p_L": pL, "lo": lo, "hi": hi}


def per_round_of(p_L: float, cycles: int) -> float:
    """What 1 - (1 - p)^(1 / cycles), the estimator of the study's eight codes, reads for one logical qubit off
    the curve Eq. (1) fits, after `cycles` cycles and with A = 1."""
    survive = (1 + (1 - 2 * p_L) ** cycles) / 2
    return 1 - survive ** (1 / cycles)
