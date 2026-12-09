"""STAR: small-angle logical rotations prepared by physical analog rotations and post-selection.

STAR is Space-Time Efficient Analog Rotation.  This module follows the parallel, high-rate form of
Ismail et al. (2026, Appendix C) on a bicycle chain code.  Each logical row's Z-bar = Z_1...Z_m is
split into M disjoint groups P_1...P_M (3 + 2 + 2 for m = 7, contiguous).  Each group is rotated
physically, exp(i phi/2 P_g), which costs only small gates.  Expanding the product, only the
identity and the full product P_1...P_M = Z-bar commute with every check.  Every other term flips
a check, so keeping only the trivial syndrome leaves

    Pi U Pi = (c^M I + (i s)^M Z-bar) Pi;  for M = 3:  (c^3 I - i s^3 Z-bar) Pi,    c, s = cos, sin(phi/2)

Applied to |+>_L, this is the resource state R_Z(theta)|+>_L with tan(theta/2) = tan(phi/2)^M.
The state is teleported onto the data by one transversal CNOT.  Half the time the rotation comes
out as R_Z(-theta), and the repair is another attempt at 2 theta (repeat until success).

What is computed here is exact (angles, ideal acceptance, which expansion terms survive, the
expected number of parallel rounds).  The error fits are the paper's, quoted, not derived.
"""
from __future__ import annotations

import math

from ..gadget import gf2
from .bicycle import BicycleChain

#: Ismail et al. 2026, distance-6 eight-logical-qubit bicycle chain instance, circuit-level
#: depolarizing noise: infidelity of one resource state, and error of one whole RUS rotation.
#: Quoted fits (the slide rounds the second to "3 p theta"); valid for small theta only.
FIT_STATE = (0.68, 4 / 3)       # eps_state ~ 0.68 p |theta|^(4/3)
FIT_GATE = (3.1, 1.0)           # eps_gate  ~ 3.1  p |theta|


def physical_angle(theta: float, groups: int = 3) -> float:
    """The physical angle phi with tan(theta/2) = tan(phi/2)^groups (same sign as theta)."""
    t = math.tan(abs(theta) / 2) ** (1 / groups)
    return math.copysign(2 * math.atan(t), theta)


def logical_angle(phi: float, groups: int = 3) -> float:
    """The logical angle a physical rotation phi on each of `groups` groups produces."""
    return math.copysign(2 * math.atan(math.tan(abs(phi) / 2) ** groups), phi)


def acceptance(theta: float, groups: int = 3) -> float:
    """Ideal probability that one logical row passes post-selection: c^(2M) + s^(2M)."""
    phi = physical_angle(theta, groups)
    c, s = math.cos(phi / 2), math.sin(phi / 2)
    return c ** (2 * groups) + s ** (2 * groups)


def contiguous_partition(m: int, sizes=(3, 2, 2), offset: int = 0) -> list[list[int]]:
    """Column groups of one row: consecutive runs of the given sizes, starting at `offset`."""
    if sum(sizes) != m:
        raise ValueError(f"group sizes {sizes} do not cover {m} columns")
    out, j = [], offset
    for size in sizes:
        out.append([(j + d) % m for d in range(size)])
        j += size
    return out


def rotation_groups(code: BicycleChain, sizes=(3, 2, 2), offset: int = 0) -> list[int]:
    """One bitset per physical rotation group, over every row of both blocks, row by row."""
    return [sum(1 << code.index(b, i, j) for j in group)
            for b, i in code.row_logicals()
            for group in contiguous_partition(code.m, sizes, offset)]


def surviving_terms(code: BicycleChain, sizes=(3, 2, 2), offset: int = 0) -> dict:
    """Which terms of the expansion of every row's rotations pass post-selection.

    A term is a subset v of the rotation groups (a vector in GF(2)^(#groups)); its Z-type Pauli
    has syndrome H G v, so it survives exactly when H G v = 0.  The intended survivors are the
    products of whole rows (one kernel vector per row); parallel injection is exactly k
    independent logical rotations when those span the kernel."""
    G = rotation_groups(code, sizes, offset)
    # H G as rows over the groups: bit g of row c says group g flips check c
    HG = [sum(gf2.dot(c, g) << gi for gi, g in enumerate(G)) for c in code.checks]
    kernel = gf2.kernel_basis(HG, len(G))
    per = len(sizes)
    rows = [((1 << per) - 1) << (r * per) for r in range(len(code.row_logicals()))]
    rows_span_kernel = (gf2.rank(rows) == len(rows) == len(kernel)
                        and all(gf2.in_span(rows, x) for x in kernel))
    return {"groups": len(G), "rank": gf2.rank(HG), "kernel_dim": len(kernel),
            "rows_span_kernel": rows_span_kernel}


def expected_rus_rounds(k: int, tail: float = 1e-15) -> float:
    """Expected parallel teleportation rounds until all k rotations succeed, each round a fair
    coin per unfinished row: E[max of k geometric(1/2)] = sum_r [1 - (1 - 2^-r)^k]."""
    total, r = 0.0, 0
    while True:
        term = 1.0 - (1.0 - 2.0 ** -r) ** k
        total += term
        if term < tail:
            return total
        r += 1


def fit_error(p: float, theta: float, fit=FIT_GATE) -> float:
    """A quoted error fit at physical error rate p and logical angle theta."""
    coef, power = fit
    return coef * p * abs(theta) ** power
