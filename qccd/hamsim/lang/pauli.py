"""Pauli strings with their phase, and how Clifford gates move them.

A Pauli is  i^ph * X^x * Z^z  with `x` and `z` bitsets over the qubits (bit q = qubit q) and
`ph` in Z_4: every X stands left of every Z.  Y on one qubit is (x, z, ph) = (1, 1, 1).  The
product rule is the only arithmetic there is:

    (i^a X^x1 Z^z1) (i^b X^x2 Z^z2) = i^(a + b + 2|z1 & x2|) X^(x1^x2) Z^(z1^z2)

Two uses, both exact:

* `Frame` follows a circuit in the Heisenberg picture, C† P C for every generator P: a rotation
  written after the Cliffords C acts as the rotation about C† Z C.  The logical-circuit checker
  reads each `rz` as the Pauli rotation it really is this way (`qccd.hamsim.lang.logical`).
* `push` moves one Pauli forward through a gate, g P g†: the QEC-protocol checker follows a
  code's checks and logical operators through a protocol's physical gates
  (`qccd.hamsim.lang.qec`).
"""
from __future__ import annotations

from dataclasses import dataclass


def _pop(v: int) -> int:
    return bin(v).count("1")


@dataclass(frozen=True)
class Pauli:
    x: int = 0
    z: int = 0
    ph: int = 0

    def __mul__(self, o: "Pauli") -> "Pauli":
        return Pauli(self.x ^ o.x, self.z ^ o.z, (self.ph + o.ph + 2 * _pop(self.z & o.x)) % 4)

    def commutes(self, o: "Pauli") -> bool:
        return (_pop(self.x & o.z) + _pop(self.z & o.x)) % 2 == 0

    @property
    def support(self) -> int:
        return self.x | self.z

    @property
    def sign(self) -> int:
        """+1 or -1 for a Hermitian Pauli (a product of X, Y, Z letters with a sign); a
        ValueError for one that carries a stray factor of i."""
        k = (self.ph - _pop(self.x & self.z)) % 4
        if k % 2:
            raise ValueError("not a Hermitian Pauli")
        return 1 if k == 0 else -1

    def letters(self) -> dict[int, str]:
        """{qubit: 'X' | 'Y' | 'Z'} of the support."""
        out, v = {}, self.support
        while v:
            q = (v & -v).bit_length() - 1
            out[q] = "XZY"[((self.x >> q) & 1) + 2 * ((self.z >> q) & 1) - 1]
            v &= v - 1
        return out

    def key(self) -> tuple[int, int]:
        return (self.x, self.z)


I = Pauli()


def letter(p: str, q: int) -> Pauli:
    """One letter on one qubit."""
    b = 1 << q
    if p == "X":
        return Pauli(b, 0, 0)
    if p == "Z":
        return Pauli(0, b, 0)
    if p == "Y":
        return Pauli(b, b, 1)
    if p == "I":
        return I
    raise ValueError(f"{p!r} is not a Pauli letter")


def string(letters: dict[int, str]) -> Pauli:
    out = I
    for q in sorted(letters):
        out = out * letter(letters[q], q)
    return out


def x_on(bits: int) -> Pauli:
    return Pauli(bits, 0, 0)


def z_on(bits: int) -> Pauli:
    return Pauli(0, bits, 0)


# --------------------------------------------------------------------------- forward: g P g†

def push(gate: str, qs: tuple[int, ...], p: Pauli) -> Pauli:
    """g P g† for a Clifford gate g on the qubits `qs`."""
    x, z, ph = p.x, p.z, p.ph
    if gate == "h":
        (q,) = qs
        a, b = (x >> q) & 1, (z >> q) & 1
        if a != b:
            x ^= 1 << q
            z ^= 1 << q
        return Pauli(x, z, (ph + 2 * (a & b)) % 4)
    if gate in ("s", "sdg"):
        (q,) = qs
        a = (x >> q) & 1
        if a:
            z ^= 1 << q
            ph += 1 if gate == "s" else 3
        return Pauli(x, z, ph % 4)
    if gate == "cx":
        c, t = qs
        if (x >> c) & 1:
            x ^= 1 << t
        if (z >> t) & 1:
            z ^= 1 << c
        return Pauli(x, z, ph)
    if gate == "x":
        (q,) = qs
        return Pauli(x, z, (ph + 2 * ((z >> q) & 1)) % 4)
    if gate == "z":
        (q,) = qs
        return Pauli(x, z, (ph + 2 * ((x >> q) & 1)) % 4)
    raise ValueError(f"{gate!r} is not a Clifford gate this follows")


def permute(p: Pauli, perm: dict[int, int]) -> Pauli:
    """The Pauli after its qubits move: what stood on q stands on perm[q] (others stay)."""
    x = z = 0
    for src, bits in (("x", p.x), ("z", p.z)):
        v = bits
        while v:
            q = (v & -v).bit_length() - 1
            b = 1 << perm.get(q, q)
            if src == "x":
                x |= b
            else:
                z |= b
            v &= v - 1
    return Pauli(x, z, p.ph)


# --------------------------------------------------------------------------- Heisenberg: C† P C

class Frame:
    """C† X_q C and C† Z_q C for every qubit, C the Cliffords applied so far (first gate first).

    A gate g applied next turns C into g C, so C† P C becomes C† (g† P g) C: the new image of a
    generator is the old image of g† P g."""

    def __init__(self, n: int):
        self.n = n
        self.X = [Pauli(1 << q, 0, 0) for q in range(n)]
        self.Z = [Pauli(0, 1 << q, 0) for q in range(n)]

    def copy(self) -> "Frame":
        f = Frame.__new__(Frame)
        f.n, f.X, f.Z = self.n, list(self.X), list(self.Z)
        return f

    def is_identity(self) -> bool:
        return all(self.X[q] == Pauli(1 << q, 0, 0) and self.Z[q] == Pauli(0, 1 << q, 0) for q in range(self.n))

    def apply(self, gate: str, qs: tuple[int, ...]) -> None:
        X, Z = self.X, self.Z
        if gate == "h":                 # H† X H = Z, H† Z H = X
            (q,) = qs
            X[q], Z[q] = Z[q], X[q]
        elif gate == "s":               # S† X S = -Y = -i X Z
            (q,) = qs
            y = X[q] * Z[q]
            X[q] = Pauli(y.x, y.z, (y.ph + 3) % 4)
        elif gate == "sdg":             # S X S† = Y = i X Z
            (q,) = qs
            y = X[q] * Z[q]
            X[q] = Pauli(y.x, y.z, (y.ph + 1) % 4)
        elif gate == "cx":              # X_c -> X_c X_t, Z_t -> Z_c Z_t
            c, t = qs
            X[c] = X[c] * X[t]
            Z[t] = Z[c] * Z[t]
        elif gate == "x":
            (q,) = qs
            Z[q] = Pauli(Z[q].x, Z[q].z, (Z[q].ph + 2) % 4)
        elif gate == "z":
            (q,) = qs
            X[q] = Pauli(X[q].x, X[q].z, (X[q].ph + 2) % 4)
        else:
            raise ValueError(f"{gate!r} is not a Clifford gate this follows")

    def move(self, perm: dict[int, int]) -> None:
        """The qubits move: what stood on q stands on perm[q].  Π† P_perm[q] Π = P_q."""
        X, Z = list(self.X), list(self.Z)
        for q, to in perm.items():
            X[to], Z[to] = self.X[q], self.Z[q]
        self.X, self.Z = X, Z
