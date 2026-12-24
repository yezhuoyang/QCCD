"""The layer above the circuit, for a quantum simulation: a Hamiltonian and how long to evolve it.

    % eight spins that all interact
    \\qubits{8}
    J = 0.5, \\quad h = 1
    H = J \\sum_{i<j} Z_i Z_j + h \\sum_{i} X_i
    \\evolve{t = 0.4, \\delta t = 0.2, order = 1}

The language is the website's (`qccd.hamsim.lang.ham`).  `circuit` writes the product formula as an
OpenQASM circuit, one rotation a term.  `check_circuit` does not trust it: it follows the circuit's
Clifford gates, reads every other gate as the rotation about a Pauli product that it is there, and
compares these rotations with the product formula's.  That is exact, and as quick for a hundred spins
as for four.  `check` also says how far the formula is from exp(-iHt).
"""
from __future__ import annotations

import math
from functools import lru_cache

from .check import Source
from .matrices import angle
from .program import ProgramError

__all__ = ["circuit", "check", "check_circuit", "links"]

WHOLE = 10               # up to so many spins the distance to exp(-iHt) is computed from whole matrices
_TO_Z = {"X": ("h q[{q}];", "h q[{q}];"), "Y": ("rx(pi/2) q[{q}];", "rx(-pi/2) q[{q}];"), "Z": ("", "")}


@lru_cache(maxsize=32)
def _read(text: str):
    from ...hamsim.lang.ham import parse

    h = parse(text)
    if not h.evolve:
        raise ProgramError(1, "say how long to evolve: \\evolve{t = .., \\delta t = .., order = ..}")
    for t in h.terms:
        if len(t.sites) > 2:
            raise ProgramError(t.line, "a term on more than two spins: this compiler has one-spin and two-spin rotations")
    return h


def _formula(h):
    """The product formula's rotations in order: (step, term, angle of exp(-i angle/2 P))."""
    dt, order = h.evolve["dt"], h.evolve["order"]
    layers = h.layers()
    if order not in (1, 2):
        raise ProgramError(h.lines["evolve"], f"a product formula of order {order}: this compiler writes orders 1 and 2")
    if order == 2:                               # the middle layer once, not in two halves
        parts = [(x, dt) for x in layers[:-1]] + [(layers[-1], 2 * dt)] + [(x, dt) for x in layers[-2::-1]]
    else:
        parts = [(x, 2 * dt) for x in layers]
    return [(step, k, h.terms[k].coef * a) for step in range(h.steps) for x, a in parts for k in x.terms]


@lru_cache(maxsize=32)
def _write(text: str) -> tuple[str, dict[int, tuple[int, ...]]]:
    h = _read(text)
    lines = ["OPENQASM 2.0;", 'include "qelib1.inc";', f"qreg q[{h.n}];"]
    links: dict[int, list[int]] = {}
    at = None
    for step, k, angle in _formula(h):
        if step != at and h.steps > 1:
            lines.append(f"// step {step + 1} of {h.steps}")
        at, term = step, h.terms[k]
        pre = [_TO_Z[p][0].format(q=q) for q, p in term.paulis]
        post = [_TO_Z[p][1].format(q=q) for q, p in term.paulis]
        if len(term.paulis) == 1:
            (q, p), = term.paulis
            new = [f"r{p.lower()}({angle:.15g}) q[{q}];"]
        else:
            a, b = term.sites
            new = [*filter(None, pre), f"rzz({angle:.15g}) q[{a}],q[{b}];", *filter(None, post)]
        links.setdefault(term.line, []).extend(range(len(lines) + 1, len(lines) + len(new) + 1))
        lines += new
    return "\n".join(lines) + "\n", {k: tuple(v) for k, v in links.items()}


def circuit(text: str) -> str:
    return _write(text)[0]


def links(text: str) -> dict[int, tuple[int, ...]]:
    """Line of the Hamiltonian -> lines of its circuit."""
    return _write(text)[1]


def _row(ok, claim, how, line=None) -> dict:
    return dict(ok=bool(ok), claim=claim, how=how, line=line)


# ---------------------------------------------------------------- the circuit is the formula

#: gates as Clifford gates and rotations about Z, first one first; a phase of the whole state is left out
_QUARTER = {1: ("s",), 2: ("z",), 3: ("sdg",), 0: ()}
_PARTS = {"id": (), "h": ("h",), "x": ("x",), "z": ("z",), "y": ("z", "x"), "s": ("s",), "sdg": ("sdg",),
          "t": (math.pi / 4,), "tdg": (-math.pi / 4,), "rx": ("h", 0, "h"), "ry": ("sdg", "h", 0, "h", "s"),
          "rz": (0,), "p": (0,), "u1": (0,), "cx": ("cx",), "cz": ("ht", "cx", "ht"), "rzz": ("cx", 0, "cx")}


def _rotations(source: list[Source], n: int):
    """The circuit as rotations exp(-i angle/2 P) about Pauli products P, in order, followed by a
    Clifford gate: [((x, z), angle, line)] and whether that last gate is the identity."""
    from ...hamsim.lang.pauli import Frame

    frame, out = Frame(n), []
    for g in source:
        if g.name not in _PARTS:
            raise ProgramError(g.line, f"no Pauli rotation is known for `{g.name}`")
        target = g.args[-1]
        for part in _PARTS[g.name]:
            if isinstance(part, str):
                frame.apply(part.rstrip("t") if part == "ht" else part, g.args if part == "cx" else (target,))
                continue
            a = part or angle(g.params)
            quarter = a / (math.pi / 2)
            if abs(quarter - round(quarter)) < 1e-12:
                for c in _QUARTER[round(quarter) % 4]:
                    frame.apply(c, (target,))
            else:
                about = frame.Z[target]
                out.append(((about.x, about.z), about.sign * a, g.line))
    return out, frame.is_identity()


def _bits(term) -> tuple[int, int]:
    return (sum(1 << q for q, p in term.paulis if p != "Z"), sum(1 << q for q, p in term.paulis if p != "X"))


def _commute(a, b) -> bool:
    return ((a[0] & b[1]).bit_count() + (a[1] & b[0]).bit_count()) % 2 == 0


def check_circuit(text: str, source: list[Source], width: int) -> list[dict]:
    """The circuit does the product formula's rotations, in an order that differs from the formula's
    only by exchanges of rotations that commute, and nothing else."""
    h = _read(text)
    evolve = h.lines.get("evolve")
    size = _row(True, f"{h.n} spins, {len(h.terms)} terms", "every coefficient is real", h.lines.get("H"))
    claim = f"The circuit is the product formula: {h.steps} step{'s' * (h.steps != 1)}, order {h.evolve['order']}"
    if h.n != width:
        return [size, _row(False, claim, f"it has {width} qubits and the Hamiltonian {h.n} spins", evolve)]
    have, clean = _rotations(source, h.n)
    want = [(_bits(h.terms[k]), a) for _, k, a in _formula(h) if a]
    for done, (about, a) in enumerate(want):
        for i, (b, got, line) in enumerate(have):
            if b == about:
                break
            if not _commute(b, about):
                return [size, _row(False, claim, f"line {line} of the circuit turns about another Pauli product than the "
                                   f"formula's rotation {done + 1}", evolve)]
        else:
            return [size, _row(False, claim, f"rotation {done + 1} of the formula's {len(want)} is missing", evolve)]
        if abs(math.remainder(got - a, 4 * math.pi)) > 1e-9:
            return [size, _row(False, claim, f"line {line} of the circuit turns by {got:.6g} and the formula by {a:.6g}", evolve)]
        del have[i]
    if have or not clean:
        return [size, _row(False, claim, f"line {have[0][2]} of the circuit is a rotation too many" if have else
                           "its Clifford gates do not cancel", evolve)]
    return [size, _row(True, claim, f"its gates are the formula's {len(want)} rotations about Pauli products, in an order "
                       "that differs only by exchanges of rotations that commute", evolve)]


# ---------------------------------------------------------------- how good the formula is

def _bracket(a: dict, b: dict) -> dict:
    """[A, B] of two real sums of Pauli products, over 2i, up to signs: {(x, z): coefficient}.  The
    signs are kept, so that what cancels cancels."""
    from ...hamsim.lang.pauli import Pauli

    out: dict = {}
    for (x1, z1), c1 in a.items():
        for (x2, z2), c2 in b.items():
            if not _commute((x1, z1), (x2, z2)):
                got = Pauli(x1, z1, (x1 & z1).bit_count()) * Pauli(x2, z2, (x2 & z2).bit_count())
                sign = 1 if (got.ph - (got.x & got.z).bit_count()) % 4 == 1 else -1      # the product is +-i P
                out[got.x, got.z] = out.get((got.x, got.z), 0.0) + sign * c1 * c2
    return out


def bound(text: str) -> float:
    """At most so far is the product formula from exp(-iHt), in the spectral norm: the bounds of Childs, Su,
    Tran, Wiebe and Zhu, Phys. Rev. X 11, 011020 (2021), with every norm of a sum replaced by the sum of
    its coefficients' sizes."""
    h = _read(text)
    dt, order, layers = h.evolve["dt"], h.evolve["order"], []
    for x in h.layers():
        layers.append({})
        for k in x.terms:
            layers[-1][_bits(h.terms[k])] = layers[-1].get(_bits(h.terms[k]), 0.0) + h.terms[k].coef
    size = lambda a: sum(map(abs, a.values()))  # noqa: E731
    total = 0.0
    for k, first in enumerate(layers):
        rest: dict = {}
        for x in layers[k + 1:]:
            for about, c in x.items():
                rest[about] = rest.get(about, 0.0) + c
        inner = _bracket(rest, first)
        if order == 1:
            total += dt**2 / 2 * 2 * size(inner)
        else:
            total += dt**3 * (4 * size(_bracket(rest, inner)) / 12 + 4 * size(_bracket(first, inner)) / 24)
    return h.steps * total


def _distance(text: str, whole: int = WHOLE) -> tuple[float, str]:
    h = _read(text)
    if h.n > whole:
        return bound(text), "a bound from the commutators of its terms (Childs et al., Phys. Rev. X 11, 011020)"
    import numpy as np
    from scipy.linalg import expm

    from ...hamsim.hamiltonian import matrix as pauli_sum

    dt, order = h.evolve["dt"], h.evolve["order"]
    parts = [pauli_sum([(h.terms[k].coef, h.terms[k].dense(h.n)) for k in x.terms]) for x in h.layers()]
    step = np.eye(1 << h.n, dtype=complex)
    for g in parts if order == 1 else [*parts, *parts[::-1]]:
        step = expm(-1j * dt / (1 if order == 1 else 2) * g) @ step
    exact = expm(-1j * h.evolve["t"] * pauli_sum([(x.coef, x.dense(h.n)) for x in h.terms]))
    return (np.linalg.norm(np.linalg.matrix_power(step, h.steps) - exact, 2),
            "the largest error over all states, computed from the whole matrices")


def check(text: str, source: list[Source], width: int, whole: int = WHOLE) -> list[dict]:
    """`check_circuit`, and how far the formula is from exp(-iHt): from whole matrices up to `whole`
    spins, and as a bound beyond."""
    out = check_circuit(text, source, width)
    if out[-1]["ok"]:
        far, how = _distance(text, whole)
        line = _read(text).lines.get("evolve")
        # no two evolutions are further than 2 apart, so a larger bound says nothing
        out.append(_row(True, f"The formula is within {far:.2g} of exp(-iHt)", how, line) if far < 2 else
                   _row(True, "How far the formula is from exp(-iHt) is not known",
                        f"the commutator bound gives {far:.2g}, and nothing is further than 2: take shorter steps", line))
    return out
