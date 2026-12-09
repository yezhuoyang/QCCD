"""Concrete Hamiltonians as Pauli sums, their Trotter groupings, and exact Trotter error.

A Hamiltonian is a list of terms (coefficient, Pauli string over n spins).  The spin models here
are sums of two-spin bond terms XX + YY + Delta ZZ.  A Trotter step is a product over groups:
each group's bonds share no spin, so the group's rotations run in parallel on the machine.

Two groupings are exact facts about the lattice, which the page states for each Hamiltonian:
  - a periodic chain of even length N: even bonds (2i, 2i+1) and odd bonds (2i+1, 2i+2);
  - a periodic Lx x Ly torus with Lx, Ly even: vertical bonds from even rows, from odd rows,
    and horizontal bonds from even columns, from odd columns (four groups).
Within one bond XX, YY and ZZ commute, so splitting a bond into its three rotations is exact;
the Trotter error comes only from bonds in different groups that share a spin.

`trotter_error` is the exact spectral-norm distance for small systems (dense matrices, up to
about 12 spins), the number a leaderboard entry's algorithmic error is checked against.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy.linalg import expm

_P = {"I": np.eye(2, dtype=complex), "X": np.array([[0, 1], [1, 0]], dtype=complex),
      "Y": np.array([[0, -1j], [1j, 0]], dtype=complex), "Z": np.diag([1, -1]).astype(complex)}


@dataclass
class Hamiltonian:
    """sum of coef * Pauli string; `groups` lists the bonds of each parallel Trotter group."""
    name: str
    n: int
    terms: list[tuple[float, str]]
    bonds: list[tuple[int, int]] = field(default_factory=list)
    groups: list[list[tuple[int, int]]] = field(default_factory=list)
    delta: float = 1.0
    J: float = 1.0

    def bond_terms(self, bond: tuple[int, int]) -> list[tuple[float, str]]:
        i, j = bond
        out = []
        for p, c in (("X", self.J), ("Y", self.J), ("Z", self.J * self.delta)):
            s = ["I"] * self.n
            s[i] = s[j] = p
            out.append((c, "".join(s)))
        return out

    def group_terms(self, g: int) -> list[tuple[float, str]]:
        return [t for b in self.groups[g] for t in self.bond_terms(b)]


def _bond_model(name, n, bonds, groups, J, delta) -> Hamiltonian:
    h = Hamiltonian(name, n, [], bonds, groups, delta, J)
    h.terms = [t for b in bonds for t in h.bond_terms(b)]
    return h


def heisenberg_ring(N: int, J: float = 1.0, delta: float = 1.0) -> Hamiltonian:
    """J sum_i (X_i X_i+1 + Y_i Y_i+1 + Delta Z_i Z_i+1), periodic; Delta = 1 is XXX."""
    if N % 2 or N < 4:
        raise ValueError("an even/odd grouping needs an even ring of at least 4 spins")
    even = [(i, i + 1) for i in range(0, N, 2)]
    odd = [(i, (i + 1) % N) for i in range(1, N, 2)]
    kind = "Heisenberg XXX" if delta == 1 else f"XXZ (Delta = {delta:g})"
    return _bond_model(f"{kind} ring, N = {N}", N, even + odd, [even, odd], J, delta)


def xxz_torus(Lx: int, Ly: int, J: float = 1.0, delta: float = 1.0) -> Hamiltonian:
    """The XXZ model on a periodic Lx x Ly lattice; spin (x, y) is x*Ly + y."""
    if Lx % 2 or Ly % 2:
        raise ValueError("the four-group plaquette grouping needs even side lengths")
    s = lambda x, y: (x % Lx) * Ly + (y % Ly)
    v0 = [(s(x, y), s(x, y + 1)) for x in range(Lx) for y in range(0, Ly, 2)]
    v1 = [(s(x, y), s(x, y + 1)) for x in range(Lx) for y in range(1, Ly, 2)]
    h0 = [(s(x, y), s(x + 1, y)) for x in range(0, Lx, 2) for y in range(Ly)]
    h1 = [(s(x, y), s(x + 1, y)) for x in range(1, Lx, 2) for y in range(Ly)]
    kind = "Heisenberg XXX" if delta == 1 else f"XXZ (Delta = {delta:g})"
    return _bond_model(f"{kind} torus, {Lx} x {Ly}", Lx * Ly, v0 + v1 + h0 + h1, [v0, v1, h0, h1], J, delta)


def is_matching(bonds) -> bool:
    """No spin in two bonds: the group's rotations can all run at once."""
    seen = [q for b in bonds for q in b]
    return len(seen) == len(set(seen))


# -- dense matrices, for small systems only -----------------------------------------------
def pauli_matrix(s: str) -> np.ndarray:
    m = np.array([[1]], dtype=complex)
    for ch in s:
        m = np.kron(m, _P[ch])
    return m


def matrix(terms) -> np.ndarray:
    return sum(c * pauli_matrix(p) for c, p in terms)


def trotter_unitary(h: Hamiltonian, t: float, steps: int, order: int = 1) -> np.ndarray:
    """First-order: (prod_g exp(-i dt H_g))^steps.  Second-order: the symmetric product."""
    dt = t / steps
    gs = [matrix(h.group_terms(g)) for g in range(len(h.groups))]
    if order == 1:
        step = np.eye(2 ** h.n, dtype=complex)
        for G in gs:
            step = expm(-1j * dt * G) @ step
    elif order == 2:
        half = [expm(-0.5j * dt * G) for G in gs]
        step = np.eye(2 ** h.n, dtype=complex)
        for U in half:
            step = U @ step
        for U in reversed(half):
            step = U @ step
    else:
        raise ValueError("order 1 or 2")
    return np.linalg.matrix_power(step, steps)


def trotter_error(h: Hamiltonian, t: float, steps: int, order: int = 1) -> float:
    """|| exp(-i t H) - Trotter product ||, spectral norm, exact."""
    exact = expm(-1j * t * matrix(h.terms))
    return float(np.linalg.norm(exact - trotter_unitary(h, t, steps, order), 2))


def rotations_per_step(h: Hamiltonian) -> int:
    """Two-spin Pauli rotations in one first-order step: three per bond."""
    return 3 * len(h.bonds)


def rotation_layers_per_step(h: Hamiltonian) -> int:
    """Parallel layers in one first-order step: XX, YY, ZZ for each group."""
    return 3 * len(h.groups)
