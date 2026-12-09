"""Self-dual bivariate bicycle codes: the "bicycle chain" family, laid out for simulation.

Xu et al., arXiv:2510.06159 (2025), constructed them; Ismail et al. (2026) adopted and generalised
them for Hamiltonian simulation with parallel STAR injection.  The code lives on two periodic l x m
lattices of data qubits, the H block and the V block (the horizontal and vertical edges of one
torus).  With x the cyclic shift down one row and y the cyclic shift along one column,

    A = a(x, y)          (a sum of monomials x^r y^s)
    H_X = H_Z = [A | A^T]

so the X and Z checks have the same support: the code is self-dual, and every check is the same
weight-2|a| pattern, translated.  Each row of each block carries one logical qubit: X (or Z) on
the row's m qubits.  The worked example is [[42,6,6]]: l = 3, m = 7, a = 1 + y^3 + x y^2 + x y^4.

The code itself is `qccd.gadget.codes.CSSCode` (built by `codes.bicycle_chain`), the object the
gadget layer and LogicQ agree on; this module adds only the names a simulation needs: data qubit
(block, i, j) with block 0 = H, 1 = V, i in Z_l the row and j in Z_m the column, indexed
block*l*m + i*m + j (the same order as the code's columns), and the row logicals.  Vectors are
bitsets (bit q = data qubit q), as in `qccd.gadget.gf2`.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property
from itertools import combinations

from ..gadget import codes, gf2
from ..gadget.codes import CSSCode

#: the worked example of the family: a(x, y) = 1 + y^3 + x y^2 + x y^4, as (power of x, power of y)
A_42_6_6 = ((0, 0), (0, 3), (1, 2), (1, 4))


@dataclass(frozen=True)
class BicycleChain:
    """One self-dual bicycle code: l rows, m columns, the monomials of a(x, y)."""
    l: int
    m: int
    a: tuple[tuple[int, int], ...]

    @cached_property
    def css(self) -> CSSCode:
        """The code, as the gadget layer holds it."""
        return codes.bicycle_chain(None, self.l, self.m, self.a)

    # -- layout -------------------------------------------------------------------------
    @property
    def n(self) -> int:
        return 2 * self.l * self.m

    def index(self, block: int, i: int, j: int) -> int:
        """The data qubit (block, i, j), rows and columns taken cyclically."""
        return block * self.l * self.m + (i % self.l) * self.m + (j % self.m)

    def name(self, q: int) -> tuple[int, int, int]:
        """(block, i, j) of data qubit q."""
        block, rest = divmod(q, self.l * self.m)
        return (block, *divmod(rest, self.m))

    # -- checks (X and Z alike) ---------------------------------------------------------
    @property
    def checks(self) -> tuple[int, ...]:
        """The check rows, one per cell (i, j) of the l x m lattice: H_X = H_Z."""
        return self.css.hx

    def check_support(self, c: int) -> list[int]:
        """The data qubits check c touches."""
        return gf2.support(self.checks[c])

    @cached_property
    def rank(self) -> int:
        return gf2.rank(self.checks)

    @property
    def k(self) -> int:
        return self.css.k

    def commutes(self) -> bool:
        """The CSS condition H_X H_Z^T = 0: here A A^T + A^T A = 0, circulants commuting."""
        return self.css.valid()

    # -- logical qubits -----------------------------------------------------------------
    def row_logicals(self) -> list[tuple[int, int]]:
        """(block, i) of every row, H rows first: the order of `codes.row_logical_basis`."""
        return [(b, i) for b in (0, 1) for i in range(self.l)]

    @cached_property
    def row_basis(self) -> tuple[tuple[int, ...], tuple[int, ...]]:
        return codes.row_logical_basis(self.css)

    def row(self, block: int, i: int) -> int:
        """Row i of a block as a bitset: the support of that row's logical X and Z."""
        return self.row_basis[0][self.row_logicals().index((block, i % self.l))]

    def row_support(self, block: int, i: int) -> list[int]:
        return gf2.support(self.row(block, i))

    def is_logical(self, v: int) -> bool:
        """Does a Pauli of support v (X or Z alike, the code being self-dual) commute with every
        check while not being a product of checks?"""
        return not any(gf2.dot(v, c) for c in self.checks) and not gf2.in_span(self.checks, v)

    def distance(self, up_to: int) -> int | None:
        """The least weight of a logical operator, if it is at most `up_to`; else None.

        Brute force, with the code's translation symmetry: every logical can be translated so
        that its support holds cell (0, 0) of the H block or (failing that) of the V block, so
        only those supports are enumerated.  A support's syndrome is the XOR of its columns."""
        col = [sum(((c >> q) & 1) << r for r, c in enumerate(self.checks)) for q in range(self.n)]
        starts = [self.index(0, 0, 0), self.index(1, 0, 0)]
        for w in range(1, up_to + 1):
            for s in starts:
                rest = [q for q in range(self.n) if q != s]
                for others in combinations(rest, w - 1):
                    syn = col[s]
                    for q in others:
                        syn ^= col[q]
                    if syn:
                        continue
                    v = (1 << s) | sum(1 << q for q in others)
                    if not gf2.in_span(self.checks, v):
                        return w
        return None

    # -- automorphisms ------------------------------------------------------------------
    def shift(self, dr: int, ds: int, blocks=(0, 1)) -> list[int]:
        """The permutation (qubit q goes to perm[q]) translating the named blocks by dr rows and
        ds columns."""
        return codes.bb_translation(self.css, dr, ds, blocks)

    def preserves_code(self, perm: list[int]) -> bool:
        return self.css.permutation_preserves(perm)

    def logical_action(self, perm: list[int]) -> dict[tuple[int, int], tuple[int, int]]:
        """Where a code-preserving permutation sends each row logical, when it permutes them
        (`CSSCode.logical_action` in the row basis); a ValueError when it mixes them."""
        mx, mz = self.css.logical_action(perm, basis=self.row_basis)
        if mx != mz or any(gf2.weight(r) != 1 for r in mx):
            raise ValueError("the permutation does not permute the row logicals")
        names = self.row_logicals()
        return {names[i]: names[gf2.first_one(r)] for i, r in enumerate(mx)}


def code_42_6_6() -> BicycleChain:
    """The [[42,6,6]] example: l = 3, m = 7, a = 1 + y^3 + x y^2 + x y^4."""
    return BicycleChain(3, 7, A_42_6_6)
