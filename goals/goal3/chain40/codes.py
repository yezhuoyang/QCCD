"""The eight codes of arXiv:2606.06455 (its Appendix B), built from the paper's own definitions.

Six are quasi-cyclic: with Q_l the l x l identity shifted cyclically by one column, x = Q_l (x) I_m and
y = I_l (x) Q_m, a code is two polynomials A and B in x and y, H_X = [A | B] and H_Z = [B^T | A^T]
(the paper's Eq. 3); its stabilizers are the first independent rows of each, scanning from the top.  The
rotated toric code is printed as two matrices, and the last is the [[4,2,2]] code concatenated with itself.

`ancillas` is how many ancilla ions the paper reads together in one mid-circuit measurement round, and
`cycle_ms` the cycle time its Table 6 prints: the schedule (schedule.py) is checked against it.
"""

from __future__ import annotations

import itertools

import numpy as np

__all__ = ["SPEC", "Code", "rank2", "min_distance"]


def _reduce(M):
    """`M` row-reduced over GF(2), and its pivot columns."""
    M = (np.array(M, dtype=np.uint8) % 2).copy()
    rows, cols = M.shape
    pivots, r = [], 0
    for c in range(cols):
        piv = next((i for i in range(r, rows) if M[i, c]), None)
        if piv is None:
            continue
        M[[r, piv]] = M[[piv, r]]
        for i in range(rows):
            if i != r and M[i, c]:
                M[i] ^= M[r]
        pivots.append(c)
        r += 1
        if r == rows:
            break
    return M, pivots


def rank2(M) -> int:
    return len(_reduce(M)[1])


def _first_independent_rows(H):
    """The paper's rule: the first independent rows, scanning from the top."""
    keep, r = [], 0
    for i in range(H.shape[0]):
        if rank2(H[keep + [i]]) > r:
            keep.append(i)
            r += 1
    return H[keep].copy()


def _nullspace(M):
    """A basis of {v : M v = 0 (mod 2)}, one vector a free column, in the columns' order."""
    R, pivots = _reduce(M)
    cols = R.shape[1]
    basis = []
    for f in (c for c in range(cols) if c not in pivots):
        v = np.zeros(cols, dtype=np.uint8)
        v[f] = 1
        for i, pc in enumerate(pivots):
            if R[i, f]:
                v[pc] = 1
        basis.append(v)
    return np.array(basis, dtype=np.uint8).reshape(len(basis), cols)


def _logicals(same, other):
    """Logical operators of the type of the checks `same`: vectors that commute with the checks `other` and
    are independent of `same`'s rows and of each other, in the null space's order."""
    out, base, r = [], same.copy(), rank2(same)
    for v in _nullspace(other):
        cand = np.vstack([base, v[None, :]])
        if rank2(cand) > r:
            out.append(v)
            base, r = cand, r + 1
    return np.array(out, dtype=np.uint8)


def min_distance(same, other, wmax: int = 6):
    """The smallest weight of an operator that commutes with the checks `other` and is no product of the checks
    `same`, by exhaustive search up to weight `wmax` (None when there is none that light)."""
    n, r = same.shape[1], rank2(same)
    for w in range(1, wmax + 1):
        for supp in itertools.combinations(range(n), w):
            if (other[:, supp].sum(axis=1) % 2).any():
                continue
            v = np.zeros(n, dtype=np.uint8)
            v[list(supp)] = 1
            if rank2(np.vstack([same, v[None, :]])) > r:
                return w
    return None


def _shift(l):
    Q = np.zeros((l, l), dtype=np.uint8)
    for j in range(l):
        Q[(j + 1) % l, j] = 1
    return Q


def _quasi_cyclic(l, m, A_terms, B_terms):
    """`A_terms`, `B_terms`: lists of (a, b) for x^a y^b."""
    x = np.kron(_shift(l), np.eye(m, dtype=np.uint8))
    y = np.kron(np.eye(l, dtype=np.uint8), _shift(m))

    def poly(terms):
        M = np.zeros((l * m, l * m), dtype=np.uint8)
        for a, b in terms:
            M ^= (np.linalg.matrix_power(x, a) @ np.linalg.matrix_power(y, b) % 2).astype(np.uint8)
        return M

    A, B = poly(A_terms), poly(B_terms)
    return np.hstack([A, B]), np.hstack([B.T, A.T])


#: the rotated toric code [[16,2,4]], as the paper prints its checks
_TORIC_HX = """
1 1 0 0 1 1 0 0 0 0 0 0 0 0 0 0
0 0 0 0 0 1 1 0 0 1 1 0 0 0 0 0
0 0 0 0 0 0 0 0 1 1 0 0 1 1 0 0
0 1 1 0 0 0 0 0 0 0 0 0 0 1 1 0
0 0 1 1 0 0 1 1 0 0 0 0 0 0 0 0
0 0 0 0 1 0 0 1 1 0 0 1 0 0 0 0
0 0 0 0 0 0 0 0 0 0 1 1 0 0 1 1
"""
_TORIC_HZ = """
0 1 1 0 0 1 1 0 0 0 0 0 0 0 0 0
0 0 0 0 1 1 0 0 1 1 0 0 0 0 0 0
0 0 0 0 0 0 0 0 0 1 1 0 0 1 1 0
1 1 0 0 0 0 0 0 0 0 0 0 1 1 0 0
1 0 0 1 1 0 0 1 0 0 0 0 0 0 0 0
0 0 0 0 0 0 1 1 0 0 1 1 0 0 0 0
0 0 0 0 0 0 0 0 1 0 0 1 1 0 0 1
"""


def _matrix(text):
    return np.array([[int(c) for c in line.split()] for line in text.strip().splitlines()], dtype=np.uint8)


def _concatenated_422():
    """[[4,2,2]] concatenated with itself (the paper's Eqs. 19 and 20): four outer blocks on qubits 4c .. 4c+3,
    each with XXXX and ZZZZ, and two inner copies on the outer blocks' logical qubits.  The paper names no
    logical operators of a block; these are a choice: X_L1 = X0 X1, Z_L1 = Z0 Z2, X_L2 = X0 X2, Z_L2 = Z0 Z1."""
    n = 16
    X, Z = [], []
    for c in range(4):
        v = np.zeros(n, dtype=np.uint8)
        v[4 * c:4 * c + 4] = 1
        X.append(v.copy())
        Z.append(v.copy())

    def over(offsets):
        v = np.zeros(n, dtype=np.uint8)
        for c in range(4):
            for o in offsets:
                v[4 * c + o] = 1
        return v

    X += [over((0, 1)), over((0, 2))]       # the weight-8 X checks: the products of X_L1, and of X_L2
    Z += [over((0, 2)), over((0, 1))]       # the weight-8 Z checks: the products of Z_L1, and of Z_L2
    return np.array(X), np.array(Z)


#: the paper's name of a code -> how it is built, the ancillas of one measurement round, Table 6's cycle time
SPEC = {
    "BB[[18,4,3]]": {"qc": (3, 3, [(0, 0), (1, 0)], [(0, 0), (0, 1), (1, 2)]), "ancillas": 14, "cycle_ms": 42.18},
    "BB[[24,4,4]]": {"qc": (4, 3, [(0, 0), (1, 0)], [(0, 0), (0, 1), (1, 2)]), "ancillas": 10, "cycle_ms": 65.27},
    "BB[[30,4,5]]": {"qc": (5, 3, [(0, 0), (1, 0)], [(0, 0), (0, 1), (2, 2)]), "ancillas": 10, "cycle_ms": 85.71},
    "GB[[16,2,4]]": {"qc": (1, 8, [(0, 0), (0, 1)], [(0, 0), (0, 5)]), "ancillas": 14, "cycle_ms": 35.09},
    "GB[[26,2,5]]": {"qc": (1, 13, [(0, 10), (0, 0)], [(0, 9), (0, 11)]), "ancillas": 12, "cycle_ms": 63.41},
    "Tor[[18,2,3]]": {"qc": (3, 3, [(0, 0), (1, 0)], [(0, 0), (0, 1)]), "ancillas": 16, "cycle_ms": 39.18},
    "Tor[[16,2,4]]": {"printed": True, "ancillas": 14, "cycle_ms": 35.06},
    "Con[[16,4,4]]": {"concatenated": True, "ancillas": 12, "cycle_ms": 38.75},
}


class Code:
    """One of the paper's codes: its checks `HX` and `HZ`, its logical operators `LX` and `LZ` (k rows each), and
    the order in which one cycle measures its checks."""

    def __init__(self, name: str):
        s = SPEC[name]
        self.name = name
        if "qc" in s:
            HX, HZ = _quasi_cyclic(*s["qc"])
            self.HX, self.HZ = _first_independent_rows(HX), _first_independent_rows(HZ)
        elif s.get("printed"):
            self.HX, self.HZ = _matrix(_TORIC_HX), _matrix(_TORIC_HZ)
        else:
            self.HX, self.HZ = _concatenated_422()
        if ((self.HX @ self.HZ.T) % 2).any():
            raise ValueError(f"{name}: an X check and a Z check do not commute")
        self.n = self.HX.shape[1]
        self.k = self.n - rank2(self.HX) - rank2(self.HZ)
        self.ancillas = s["ancillas"]
        self.cycle_ms = s["cycle_ms"]
        self.LX = _logicals(self.HX, self.HZ)
        self.LZ = _logicals(self.HZ, self.HX)
        if not len(self.LX) == len(self.LZ) == self.k:
            raise ValueError(f"{name}: {len(self.LX)} X and {len(self.LZ)} Z logical operators for k = {self.k}")

    def check_order(self) -> list:
        """One cycle: ("X" | "Z", row), in the paper's order (Appendix C): X and Z checks interleaved.  The
        concatenated code measures each block's two checks, then its four weight-8 checks; the paper does not
        give the order of those four, taken here as X(1), Z(1), X(2), Z(2)."""
        if "concatenated" in SPEC[self.name]:
            out = [(kind, c) for c in range(4) for kind in ("X", "Z")]
            return out + [("X", 4), ("Z", 4), ("X", 5), ("Z", 5)]
        return [(kind, i) for i in range(self.HX.shape[0]) for kind in ("X", "Z")]
