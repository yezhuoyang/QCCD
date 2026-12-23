"""The layer above the circuit, for a quantum simulation: a Hamiltonian and how long to evolve it.

    % eight spins that all interact
    \\qubits{8}
    J = 0.5, \\quad h = 1
    H = J \\sum_{i<j} Z_i Z_j + h \\sum_{i} X_i
    \\evolve{t = 0.4, \\delta t = 0.2, order = 1}

The language is the website's (`qccd.hamsim.lang.ham`).  `circuit` writes the product formula as an
OpenQASM circuit, one rotation a term; `check` does not trust it: it multiplies the circuit's gates
out and compares the matrix with the product formula's, and the formula's with exp(-iHt).
"""
from __future__ import annotations

import math
import random
from functools import lru_cache

from . import matrices
from .check import Source
from .program import ProgramError

__all__ = ["circuit", "check", "check_on_state", "links", "MAX_SPINS"]

MAX_SPINS = 10           # the check multiplies whole matrices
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


def _run(source: list[Source], n: int):
    """The circuit's matrix; qubit 0 is the first factor, as in the Hamiltonian's."""
    import numpy as np

    from .readback import matrix

    u = np.eye(1 << n, dtype=complex).reshape((2,) * n + (-1,))
    for g in source:
        k = len(g.args)
        m = matrix(g.name + (f"({g.params})" if g.params else "")).reshape((2,) * (2 * k))
        u = np.moveaxis(np.tensordot(m, u, axes=(range(k, 2 * k), g.args)), range(k), g.args)
    return u.reshape(1 << n, -1)


def _row(ok, claim, how, line=None) -> dict:
    return dict(ok=bool(ok), claim=claim, how=how, line=line)


def _sizes(h, width: int) -> list[dict]:
    """The size of the problem, and what is wrong with the circuit's when they differ."""
    out = [_row(True, f"{h.n} spins, {len(h.terms)} terms", "every coefficient is real", h.lines.get("H"))]
    if h.n != width or h.n > MAX_SPINS:
        out.append(_row(False, "The circuit is the product formula", f"it has {width} qubits and the Hamiltonian {h.n} "
                        f"spins; the check goes to {MAX_SPINS}", h.lines.get("evolve")))
    return out


def _formula_claim(h) -> str:
    return f"The circuit is the product formula: {h.steps} step{'s' * (h.steps != 1)}, order {h.evolve['order']}"


def check_on_state(text: str, source: list[Source], width: int, seed: int = 1) -> list[dict]:
    """`check` for a browser: the circuit and the formula on one random state, in plain Python.  Two
    different circuits agree on a random state with probability zero."""
    h = _read(text)
    n, out = h.n, _sizes(h, width)
    if not out[-1]["ok"]:
        return out
    rng = random.Random(seed)
    start = [complex(rng.gauss(0, 1), rng.gauss(0, 1)) for _ in range(1 << n)]
    size = math.sqrt(sum(abs(x) ** 2 for x in start))
    start = [x / size for x in start]
    ours = matrices.run([(g.name + (f"({g.params})" if g.params else ""), g.args) for g in source], start, n)
    want = start
    for _, k, a in _formula(h):                    # exp(-i a/2 P) = cos(a/2) - i sin(a/2) P
        moved = matrices.run([(p.lower(), (q,)) for q, p in h.terms[k].paulis], want, n)
        c, s = math.cos(a / 2), -1j * math.sin(a / 2)
        want = [c * x + s * y for x, y in zip(want, moved, strict=True)]
    off = math.sqrt(max(0.0, 2 - 2 * abs(sum(x.conjugate() * y for x, y in zip(want, ours, strict=True)))))
    return [*out, _row(off < 1e-6, _formula_claim(h), f"on a random state the two results differ by {off:.1e}",
                       h.lines.get("evolve"))]


def check(text: str, source: list[Source], width: int) -> list[dict]:
    import numpy as np
    from scipy.linalg import expm

    from ...hamsim.hamiltonian import matrix as pauli_sum

    h = _read(text)
    n, out = h.n, _sizes(h, width)
    if not out[-1]["ok"]:
        return out
    dim, dt, order = 1 << n, h.evolve["dt"], h.evolve["order"]
    parts = [pauli_sum([(h.terms[k].coef, h.terms[k].dense(n)) for k in x.terms]) for x in h.layers()]
    step = np.eye(dim, dtype=complex)
    for g in parts if order == 1 else [*parts, *parts[::-1]]:
        step = expm(-1j * dt / (1 if order == 1 else 2) * g) @ step
    formula = np.linalg.matrix_power(step, h.steps)
    ours = _run(source, n)
    phase = np.vdot(formula, ours)
    off = np.linalg.norm(ours - formula * phase / abs(phase), 2) if abs(phase) > 1e-9 else 2.0
    out.append(_row(off < 1e-9, _formula_claim(h),
                    f"the circuit's matrix and the formula's differ by {off:.1e} (largest over all states)",
                    h.lines.get("evolve")))
    exact = expm(-1j * h.evolve["t"] * pauli_sum([(x.coef, x.dense(n)) for x in h.terms]))
    out.append(_row(True, f"The formula is within {np.linalg.norm(formula - exact, 2):.2g} of exp(-iHt)",
                    "the largest error over all states, computed from the whole matrices", h.lines.get("evolve")))
    return out
