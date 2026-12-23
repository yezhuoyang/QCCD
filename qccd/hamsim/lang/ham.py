r"""The Hamiltonian language: a Hamiltonian written as it is written on paper, read as a program.

    % Heisenberg XXX ring, N = 6
    \lattice{ring}{6}
    J = 1, \quad \Delta = 1
    H = J \sum_{\langle i,j \rangle} \bigl(
            X_i X_j
          + Y_i Y_j
          + \Delta\, Z_i Z_j \bigr)
    \evolve{t = 1, \delta t = 0.01, order = 1}

A file is statements, each starting a line (an `H = ...` runs on over the following lines):

    \lattice{kind}{size...}   the sites and their bonds: ring{N}, chain{N}, torus{Lx}{Ly},
                              grid{Lx}{Ly}, graph{n}{(0,1),(1,2),...}; or \qubits{n} for none
    name = value              a coupling: a letter or a Greek command, with a subscript if wanted
    H = expression            the Hamiltonian: a real combination of Pauli products
    \evolve{t = .., \delta t = .., order = ..}     what to simulate, and the product formula

An expression is LaTeX math restricted to what a Pauli sum needs: numbers, couplings, `\frac{a}{b}`,
the operators `X_i`, `Y_i`, `Z_i` (or `\sigma^x_i`), products by juxtaposition, `+`, `-`,
brackets, and sums `\sum_{\langle i,j \rangle}` (the lattice's bonds), `\sum_{i}` (its sites),
`\sum_{i=a}^{b}` and `\sum_{i<j}` (every pair).  A sum takes the product that follows it; put
several summands in brackets.  A site may be an expression (`X_{i+1}`); on a periodic lattice
it wraps, on an open one a site outside the lattice is an error at that token.  A torus or
grid site may be written `Z_{x,y}`.

`parse` returns a `HamProgram`: the terms (coefficient, Pauli letters, the line each was written
on), the evolution, and `layers()`, the product formula's parallel layers.  A layer holds terms
on disjoint sites with the same letters; the layers of a lattice Hamiltonian follow the
lattice's own bond colouring (even and odd bonds of a ring; four groups on a torus), and any
other Hamiltonian's are coloured greedily in the order written.

A Hamiltonian may be written in parts, `H_1 = ...`, `H_2 = ...`: it is their sum, and the parts
are the groups of the product formula in the order written.  The terms of a part must commute
(they are done together), and a term is written in one part.

Everything refused is refused with its line and column (`HamError`).
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from . import pauli as pl
from .lex import LangError

__all__ = ["HamError", "HamProgram", "Term", "Layer", "Lattice", "parse", "lattice", "to_html"]

GREEK = ("alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi pi rho sigma tau "
         "upsilon phi chi psi omega Gamma Delta Theta Lambda Xi Pi Sigma Phi Psi Omega").split()
#: commands that only space or size the math
SPACING = {"\\,", "\\;", "\\!", "\\:", "\\quad", "\\qquad", "\\left", "\\right", "\\bigl", "\\bigr", "\\Bigl",
           "\\Bigr", "\\big", "\\Big", "\\biggl", "\\biggr", "\\\\", "\\displaystyle", "\\limits", "&"}
DIRECTIVES = ("\\lattice", "\\qubits", "\\evolve")


class HamError(LangError):
    """A Hamiltonian text that does not read: the line, the column, the reason."""


# --------------------------------------------------------------------------- lattices

@dataclass
class Lattice:
    kind: str
    dims: tuple[int, ...]
    n: int
    bonds: list[tuple[int, int]]
    groups: list[list[tuple[int, int]]]         # a proper colouring of the bonds, in order
    periodic: bool

    def site(self, idx: tuple[int, ...]) -> int | None:
        """The site an index names, or None when it lies outside an open lattice."""
        if len(idx) == 1 and len(self.dims) != 1:
            return idx[0] % self.n if self.periodic else (idx[0] if 0 <= idx[0] < self.n else None)
        if len(idx) != len(self.dims):
            raise ValueError(f"a site of a {self.kind} takes {len(self.dims)} index(es), not {len(idx)}")
        if self.periodic:
            idx = tuple(i % d for i, d in zip(idx, self.dims))
        elif any(not 0 <= i < d for i, d in zip(idx, self.dims)):
            return None
        s = 0
        for i, d in zip(idx, self.dims):
            s = s * d + i
        return s

    def group_of(self) -> dict[frozenset, int]:
        return {frozenset(b): g for g, bs in enumerate(self.groups) for b in bs}


def _greedy(bonds) -> list[list[tuple[int, int]]]:
    groups: list[list[tuple[int, int]]] = []
    used: list[set] = []
    for b in bonds:
        for g, u in enumerate(used):
            if not (u & set(b)):
                groups[g].append(b)
                u |= set(b)
                break
        else:
            groups.append([b])
            used.append(set(b))
    return groups


def lattice(kind: str, *dims: int, edges=None) -> Lattice:
    """A named lattice.  Site numbering and bond groups agree with `qccd.hamsim.hamiltonian`:
    a torus site (x, y) is x*Ly + y, its groups are the vertical bonds from even rows, from odd
    rows, and the horizontal bonds from even columns, from odd columns."""
    if kind in ("ring", "chain"):
        (N,) = dims
        if N < 2:
            raise ValueError(f"a {kind} needs at least 2 sites")
        last = N if kind == "ring" and N > 2 else N - 1
        bonds = [(i, (i + 1) % N) for i in range(last)]
        even = [b for b in bonds if b[0] % 2 == 0]
        odd = [b for b in bonds if b[0] % 2 == 1]
        groups = [even, odd] if (kind == "chain" or N % 2 == 0) else _greedy(bonds)
        return Lattice(kind, (N,), N, even + odd if groups == [even, odd] else bonds,
                       [g for g in groups if g], kind == "ring")
    if kind in ("torus", "grid"):
        Lx, Ly = dims
        per = kind == "torus"
        s = lambda x, y: (x % Lx) * Ly + (y % Ly)
        ys = range(Ly if per and Ly > 2 else Ly - 1)
        xs = range(Lx if per and Lx > 2 else Lx - 1)
        v0 = [(s(x, y), s(x, y + 1)) for x in range(Lx) for y in ys if y % 2 == 0]
        v1 = [(s(x, y), s(x, y + 1)) for x in range(Lx) for y in ys if y % 2 == 1]
        h0 = [(s(x, y), s(x + 1, y)) for x in xs if x % 2 == 0 for y in range(Ly)]
        h1 = [(s(x, y), s(x + 1, y)) for x in xs if x % 2 == 1 for y in range(Ly)]
        bonds = v0 + v1 + h0 + h1
        proper = not per or (Lx % 2 == 0 and Ly % 2 == 0)
        groups = [g for g in (v0, v1, h0, h1) if g] if proper else _greedy(bonds)
        return Lattice(kind, (Lx, Ly), Lx * Ly, bonds, groups, per)
    if kind == "graph":
        (n,) = dims
        bonds = [tuple(e) for e in (edges or [])]
        for a, b in bonds:
            if not (0 <= a < n and 0 <= b < n) or a == b:
                raise ValueError(f"({a},{b}) is not a bond between two of the {n} sites")
        return Lattice(kind, (n,), n, bonds, _greedy(bonds), False)
    if kind == "none":
        (n,) = dims
        return Lattice(kind, (n,), n, [], [], False)
    raise ValueError(f"no lattice named {kind!r}: ring, chain, torus, grid or graph")


# --------------------------------------------------------------------------- the lexer

@dataclass(frozen=True)
class Tok:
    kind: str           # cmd | id | num | sym | end
    text: str
    line: int
    col: int


_TOKEN = re.compile(r"\s+|(?P<cmd>\\[A-Za-z]+|\\[,;!:{}\\])|(?P<num>\d+\.\d*(?:[eE][-+]?\d+)?|\.\d+(?:[eE][-+]?\d+)?|\d+(?:[eE][-+]?\d+)?)"
                    r"|(?P<id>[A-Za-z])|(?P<sym>[-+*/=_^{}()\[\],<>|&])")


def _lex(text: str, line: int, col0: int = 1) -> list[Tok]:
    """Tokens of one stretch of source that starts at (line, col0); newlines advance the line."""
    out, i, col = [], 0, col0
    while i < len(text):
        if text[i] == "\n":
            line, col, i = line + 1, 1, i + 1
            continue
        m = _TOKEN.match(text, i)
        if not m or m.end() == i:
            raise HamError(line, col, f"unexpected character {text[i]!r}")
        chunk = m.group(0)
        if m.lastgroup:
            if not (m.lastgroup == "cmd" and chunk in SPACING) and chunk != "&":
                out.append(Tok(m.lastgroup, chunk, line, col))
        nl = chunk.count("\n")
        if nl:
            line += nl
            col = len(chunk) - chunk.rfind("\n")
        else:
            col += len(chunk)
        i = m.end()
    out.append(Tok("end", "", line, col))
    return out


def _strip_comment(s: str) -> str:
    out, i = [], 0
    while i < len(s):
        if s[i] == "\\" and i + 1 < len(s):
            out.append(s[i:i + 2])
            i += 2
            continue
        if s[i] == "%":
            break
        out.append(s[i])
        i += 1
    return "".join(out)


# --------------------------------------------------------------------------- the program

@dataclass(frozen=True)
class Term:
    """coef * a Pauli product; `paulis` is ((site, letter), ...) by site; `line` where written."""
    coef: float
    paulis: tuple[tuple[int, str], ...]
    line: int
    part: int = 0                       # 1, 2, ... when H is written in parts (`H_1 = ...`); else 0

    @property
    def sites(self) -> tuple[int, ...]:
        return tuple(q for q, _ in self.paulis)

    @property
    def letters(self) -> str:
        return "".join(p for _, p in self.paulis)

    def dense(self, n: int) -> str:
        s = ["I"] * n
        for q, p in self.paulis:
            s[q] = p
        return "".join(s)


@dataclass
class Layer:
    """Terms on disjoint sites with the same letters: one parallel layer of rotations."""
    group: int
    letters: str
    terms: list[int] = field(default_factory=list)     # indices into HamProgram.terms


@dataclass
class HamProgram:
    text: str
    lattice: Lattice
    params: dict[str, float]
    terms: list[Term]
    offset: float                       # the coefficient of the identity, which only shifts energy
    evolve: dict                        # {"t", "dt", "order"}; empty when the file has no \evolve
    lines: dict                         # {"lattice": line, "H": line, "evolve": line, "params": {name: line}}

    @property
    def n(self) -> int:
        return self.lattice.n

    @property
    def steps(self) -> int | None:
        if not self.evolve:
            return None
        return round(self.evolve["t"] / self.evolve["dt"])

    def layers(self) -> list[Layer]:
        """The product formula's layers, in order.  Supports are coloured into groups (the
        lattice's bond colouring when every two-site support is a bond; else greedily, in the
        order written); a group's terms split by their letters, in the order written.

        A Hamiltonian written in parts (`H_1 = ...`, `H_2 = ...`) is simulated part by part, in
        the order written: the supports of each part are coloured on their own, greedily, and its
        one-site terms come last in it."""
        if self.parts:
            return self._final(self._by_letters(self._part_colours()))
        supports: list[frozenset] = []
        for t in self.terms:
            s = frozenset(t.sites)
            if s not in supports:
                supports.append(s)
        bond_group = self.lattice.group_of()
        multi = [s for s in supports if len(s) > 1]
        colour: dict[frozenset, int] = {}
        if multi and all(s in bond_group for s in multi):
            colour = {s: bond_group[s] for s in multi}
            ngroups = len(self.lattice.groups)
        else:
            colour, ngroups = self._greedy_colours(multi)
        for s in supports:
            if len(s) == 1:
                colour[s] = ngroups                 # every one-site term: one more group, all sites at once
        return self._final(self._by_letters([colour[frozenset(t.sites)] for t in self.terms]))

    @property
    def parts(self) -> int:
        """How many parts the Hamiltonian is written in; 0 when it is written whole."""
        return max((t.part for t in self.terms), default=0)

    @staticmethod
    def _greedy_colours(multi: list[frozenset]) -> tuple[dict[frozenset, int], int]:
        colour: dict[frozenset, int] = {}
        used: list[set] = []
        for s in multi:
            for g, u in enumerate(used):
                if not (u & s):
                    colour[s] = g
                    u |= s
                    break
            else:
                colour[s] = len(used)
                used.append(set(s))
        return colour, len(used)

    def _part_colours(self) -> list[int]:
        """The group of every term, the parts one after another."""
        out = [0] * len(self.terms)
        base = 0
        for part in range(1, self.parts + 1):
            mine = [k for k, t in enumerate(self.terms) if t.part == part]
            multi: list[frozenset] = []
            for k in mine:
                s = frozenset(self.terms[k].sites)
                if len(s) > 1 and s not in multi:
                    multi.append(s)
            colour, n = self._greedy_colours(multi)
            for k in mine:
                s = frozenset(self.terms[k].sites)
                out[k] = base + (colour[s] if len(s) > 1 else n)
            base += n + 1
        return out

    def _by_letters(self, group: list[int]) -> list[Layer]:
        out: list[Layer] = []
        index: dict[tuple[int, str], Layer] = {}
        for g in sorted(set(group)):
            for k, t in enumerate(self.terms):
                if group[k] != g:
                    continue
                key = (g, t.letters)
                if key not in index:
                    index[key] = Layer(g, t.letters)
                    out.append(index[key])
                index[key].terms.append(k)
        return out

    def _final(self, out: list[Layer]) -> list[Layer]:
        # letters alone do not make a layer parallel when one site carries two terms of it
        final: list[Layer] = []
        for L in out:
            seen: set = set()
            cur = Layer(L.group, L.letters)
            for k in L.terms:
                s = set(self.terms[k].sites)
                if seen & s:
                    final.append(cur)
                    cur, seen = Layer(L.group, L.letters), set()
                cur.terms.append(k)
                seen |= s
            final.append(cur)
        return final

    def trotter_error(self) -> float | None:
        """|| exp(-iHt) - (product formula)^r ||, spectral norm, exact; None past 12 sites or
        without an \\evolve."""
        if not self.evolve or self.n > 12:
            return None
        import numpy as np
        from scipy.linalg import expm
        from ..hamiltonian import matrix
        n, t, r, order = self.n, self.evolve["t"], self.steps, self.evolve["order"]
        dt = t / r
        mats = [matrix([(self.terms[k].coef, self.terms[k].dense(n)) for k in L.terms]) for L in self.layers()]
        step = np.eye(2 ** n, dtype=complex)
        if order == 1:
            for G in mats:
                step = expm(-1j * dt * G) @ step
        else:
            half = [expm(-0.5j * dt * G) for G in mats]
            for U in half:
                step = U @ step
            for U in reversed(half):
                step = U @ step
        exact = expm(-1j * t * matrix([(x.coef, x.dense(n)) for x in self.terms]))
        return float(np.linalg.norm(exact - np.linalg.matrix_power(step, r), 2))


# --------------------------------------------------------------------------- the parser

class _Poly(dict):
    """{(x, z): [complex coefficient, line]}: an operator as a sum of Pauli products."""

    @staticmethod
    def scalar(c: complex) -> "_Poly":
        p = _Poly()
        if c:
            p[(0, 0)] = [complex(c), 0]
        return p

    def add(self, o: "_Poly", sign: int = 1) -> "_Poly":
        out = _Poly({k: list(v) for k, v in self.items()})
        for k, (c, ln) in o.items():
            if k in out:
                out[k][0] += sign * c
            else:
                out[k] = [sign * c, ln]
        return out

    def mul(self, o: "_Poly") -> "_Poly":
        out = _Poly()
        for (x1, z1), (c1, l1) in self.items():
            for (x2, z2), (c2, l2) in o.items():
                p = pl.Pauli(x1, z1, 0) * pl.Pauli(x2, z2, 0)
                c = c1 * c2 * (1j) ** p.ph
                k = (p.x, p.z)
                if k in out:
                    out[k][0] += c
                else:
                    out[k] = [c, l1 or l2]
        return out

    def is_scalar(self) -> bool:
        return all(k == (0, 0) for k in self)

    def value(self) -> complex:
        return self.get((0, 0), [0, 0])[0]


class _Parser:
    def __init__(self, toks: list[Tok], lat: Lattice, params: dict[str, float]):
        self.t, self.i, self.lat, self.params = toks, 0, lat, params
        self.env: dict[str, int] = {}

    # -- token plumbing
    @property
    def cur(self) -> Tok:
        return self.t[self.i]

    def at(self, text: str) -> bool:
        return self.cur.text == text and self.cur.kind != "end"

    def take(self, text: str | None = None) -> Tok:
        tok = self.cur
        if text is not None and tok.text != text:
            self.fail(tok, f"expected {text!r} here, not {tok.text or 'the end'!r}")
        self.i += 1
        return tok

    def fail(self, tok: Tok, reason: str):
        raise HamError(tok.line, tok.col, reason)

    # -- names
    def name(self) -> tuple[str, Tok] | None:
        """A coupling's name at the cursor: a letter or Greek command, with a literal subscript
        (`J_z`, `h_{x}`); None when the cursor holds something else.  The cursor moves."""
        tok = self.cur
        if tok.kind == "id" and tok.text not in "XYZI":
            base = tok.text
        elif tok.kind == "cmd" and tok.text[1:] in GREEK and tok.text != "\\sigma":
            base = tok.text
        else:
            return None
        save = self.i
        self.i += 1
        if self.at("_"):
            j = self.i + 1
            sub = ""
            if self.t[j].text == "{":
                j += 1
                while self.t[j].kind in ("id", "num"):
                    sub += self.t[j].text
                    j += 1
                if self.t[j].text != "}" or not sub:
                    self.i = save + 1
                    return base, tok
                j += 1
            elif self.t[j].kind in ("id", "num"):
                sub = self.t[j].text
                j += 1
            if sub and f"{base}_{sub}" in self.params:
                self.i = j
                return f"{base}_{sub}", tok
        return base, tok

    # -- index expressions (integers)
    def index(self) -> int:
        v = self.index_term()
        while self.at("+") or self.at("-"):
            op = self.take().text
            w = self.index_term()
            v = v + w if op == "+" else v - w
        return v

    def index_term(self) -> int:
        v = self.index_atom()
        while self.at("*") or self.at("\\cdot") or self.at("\\times") or \
                (self.cur.kind in ("id", "num") or self.at("(")):
            if self.cur.kind == "sym" and self.cur.text == "*" or self.cur.kind == "cmd":
                self.take()
            v *= self.index_atom()
        return v

    def index_atom(self) -> int:
        tok = self.take()
        if tok.text == "-":
            return -self.index_atom()
        if tok.kind == "num":
            if not re.fullmatch(r"\d+", tok.text):
                self.fail(tok, f"a site index is a whole number, not {tok.text}")
            return int(tok.text)
        if tok.text == "(":
            v = self.index()
            self.take(")")
            return v
        if tok.kind == "id":
            name = tok.text
            if self.at("_") and name == "L":
                self.take()
                sub = self.take().text
                name = f"L_{sub}"
            if name in self.env:
                return self.env[name]
            sizes = {"N": self.lat.n}
            if len(self.lat.dims) == 2:
                sizes.update({"L_x": self.lat.dims[0], "L_y": self.lat.dims[1]})
            if name in sizes:
                return sizes[name]
            self.fail(tok, f"{name} is not a summation index here" + (f" (bound: {', '.join(self.env)})" if self.env else ""))
        self.fail(tok, f"expected a site index, not {tok.text or 'the end'!r}")

    def subscript(self) -> tuple[tuple[int, ...], Tok]:
        """`_i`, `_{i+1}` or `_{x,y}`: the indices a subscript names."""
        tok = self.take("_")
        if self.at("{"):
            self.take()
            idx = [self.index()]
            while self.at(","):
                self.take()
                idx.append(self.index())
            self.take("}")
            return tuple(idx), tok
        t = self.take()
        if t.kind == "num" and re.fullmatch(r"\d+", t.text):
            return (int(t.text),), tok
        if t.kind == "id" and t.text in self.env:
            return (self.env[t.text],), tok
        self.fail(t, f"{t.text or 'the end'!r} is not a site: a number, or a summation index"
                     + (f" ({', '.join(self.env)})" if self.env else ""))

    # -- operator expressions
    def expr(self) -> _Poly:
        sign = 1
        if self.at("+") or self.at("-"):
            sign = -1 if self.take().text == "-" else 1
        out = _Poly().add(self.term(), sign)
        while self.at("+") or self.at("-"):
            sign = -1 if self.take().text == "-" else 1
            out = out.add(self.term(), sign)
        return out

    def starts_factor(self) -> bool:
        tok = self.cur
        if tok.kind in ("num", "id"):
            return True
        if tok.kind == "cmd":
            return tok.text in ("\\frac", "\\sum", "\\sigma", "\\{") or tok.text[1:] in GREEK
        return tok.text in ("(", "[")

    def term(self) -> _Poly:
        if not self.starts_factor():
            self.fail(self.cur, f"expected a number, a coupling, an operator or a bracket, not {self.cur.text or 'the end'!r}")
        out = self.factor()
        while True:
            if self.at("*") or self.at("\\cdot") or self.at("\\times"):
                self.take()
                out = out.mul(self.factor())
            elif self.at("/"):
                tok = self.take()
                d = self.factor()
                if not d.is_scalar() or not d.value():
                    self.fail(tok, "only a non-zero number divides")
                out = out.mul(_Poly.scalar(1 / d.value()))
            elif self.starts_factor():
                out = out.mul(self.factor())
            else:
                return out

    def factor(self) -> _Poly:
        base = self.atom()
        if self.at("^"):
            tok = self.take()
            if self.at("{"):
                self.take()
                e = self.expr()
                self.take("}")
            else:
                e = self.atom()
            if not base.is_scalar() or not e.is_scalar():
                self.fail(tok, "a power is of a number, by a number")
            return _Poly.scalar(base.value() ** e.value())
        return base

    def atom(self) -> _Poly:
        tok = self.cur
        if tok.kind == "num":
            self.take()
            return _Poly.scalar(float(tok.text))
        if tok.text in ("(", "[", "\\{"):
            close = {"(": ")", "[": "]", "\\{": "\\}"}[tok.text]
            self.take()
            v = self.expr()
            self.take(close)
            return v
        if tok.text == "\\frac":
            self.take()
            self.take("{")
            a = self.expr()
            self.take("}")
            self.take("{")
            b = self.expr()
            self.take("}")
            if not b.is_scalar() or not b.value():
                self.fail(tok, "the denominator of a fraction is a non-zero number")
            return a.mul(_Poly.scalar(1 / b.value()))
        if tok.text == "\\sum":
            return self.sum()
        if tok.text == "\\sigma":
            return self.sigma()
        if tok.kind == "id" and tok.text in "XYZ":
            self.take()
            if not self.at("_"):
                self.fail(tok, f"the operator {tok.text} needs a site: {tok.text}_i")
            return self.op(tok.text, tok)
        if tok.kind == "id" and tok.text == "I":
            self.take()
            return _Poly.scalar(1)
        if tok.kind == "id" and tok.text in self.env:
            self.take()
            return _Poly.scalar(self.env[tok.text])
        if tok.kind == "id" and tok.text == "i" :
            self.fail(tok, "i here would be the imaginary unit: a Hamiltonian's coefficients are real")
        got = self.name()
        if got:
            name, at = got
            if name in self.params:
                return _Poly.scalar(self.params[name])
            if name == "N":
                return _Poly.scalar(self.lat.n)
            if name == "\\pi":
                return _Poly.scalar(math.pi)
            self.fail(at, f"{name} has no value: write `{name} = ...` on a line above the Hamiltonian")
        self.fail(tok, f"expected a number, a coupling, an operator or a bracket, not {tok.text or 'the end'!r}")

    def op(self, p: str, tok: Tok) -> _Poly:
        return self._op_at(p, self.subscript(), tok)

    def sigma(self) -> _Poly:
        tok = self.take("\\sigma")
        which, got = None, None
        for _ in range(2):
            if self.at("^") and which is None:
                self.take()
                brace = self.at("{")
                if brace:
                    self.take()
                w = self.take()
                if w.text.upper() not in ("X", "Y", "Z"):
                    self.fail(w, f"\\sigma^{w.text} is not a Pauli: x, y or z")
                which = w.text.upper()
                if brace:
                    self.take("}")
            elif self.at("_") and got is None:
                got = self.subscript()
        if which is None or got is None:
            self.fail(tok, "write \\sigma^x_i: which Pauli, and on which site")
        return self._op_at(which, got, tok)

    def _op_at(self, p: str, got, tok: Tok) -> _Poly:
        idx, at = got
        try:
            s = self.lat.site(idx)
        except ValueError as e:
            self.fail(at, str(e))
        if s is None or not 0 <= s < self.lat.n:
            shown = ",".join(map(str, idx))
            self.fail(at, f"site {shown} is outside the {self.lat.kind} (its sites are 0..{self.lat.n - 1}"
                          + (f", {self.lat.dims[0]} x {self.lat.dims[1]}" if len(self.lat.dims) == 2 else "")
                          + "): sum over the bonds, \\sum_{\\langle i,j \\rangle}, or bound the sum")
        one = pl.letter(p, s)
        out = _Poly()
        out[(one.x, one.z)] = [(1j) ** one.ph, tok.line]      # Y = i X Z: the key is X^x Z^z
        return out

    def sum(self) -> _Poly:
        tok = self.take("\\sum")
        self.take("_")
        binds: list[dict[str, int]] = []
        names: list[str] = []
        if self.at("{"):
            self.take()
            if self.at("\\langle"):
                self.take()
                a = self.take()
                self.take(",")
                b = self.take()
                self.take("\\rangle")
                self.take("}")
                if a.kind != "id" or b.kind != "id":
                    self.fail(a, "a sum over bonds names its two sites: \\sum_{\\langle i,j \\rangle}")
                if not self.lat.bonds:
                    self.fail(tok, f"the {self.lat.kind} has no bonds to sum over: declare a \\lattice")
                names = [a.text, b.text]
                binds = [{a.text: u, b.text: v} for u, v in self.lat.bonds]
            else:
                a = self.take()
                if a.kind != "id":
                    self.fail(a, "a sum names its index: \\sum_{i}, \\sum_{i=0}^{N-1}, \\sum_{i<j} or \\sum_{\\langle i,j \\rangle}")
                names = [a.text]
                if self.at("<"):
                    self.take()
                    b = self.take()
                    self.take("}")
                    names.append(b.text)
                    binds = [{a.text: u, b.text: v} for u in range(self.lat.n) for v in range(u + 1, self.lat.n)]
                elif self.at("="):
                    self.take()
                    lo = self.index()
                    self.take("}")
                    self.take("^")
                    if self.at("{"):
                        self.take()
                        hi = self.index()
                        self.take("}")
                    else:
                        hi = self.index_atom()
                    binds = [{a.text: v} for v in range(lo, hi + 1)]
                else:
                    self.take("}")
                    binds = [{a.text: v} for v in range(self.lat.n)]
        else:
            a = self.take()
            if a.kind != "id":
                self.fail(a, "a sum names its index: \\sum_i or \\sum_{i=0}^{N-1}")
            names = [a.text]
            binds = [{a.text: v} for v in range(self.lat.n)]
        for nm in names:
            if nm in "XYZ" or nm in self.params:
                self.fail(tok, f"{nm} cannot be a summation index: it is already an operator or a coupling")
        start = self.i
        out = _Poly()
        end = start
        outer = dict(self.env)
        for b in binds:
            self.i = start
            self.env = {**outer, **b}
            out = out.add(self.term())
            end = self.i
        self.env = outer
        if not binds:
            # read the body once for its syntax, with every index at site 0
            self.env = {**outer, **{nm: 0 for nm in names}}
            self.term()
            end = self.i
            self.env = outer
        self.i = end
        return out


def _statements(text: str) -> list[tuple[int, str]]:
    """(first line, source) of each statement: a line that opens with a directive or `name =`
    starts one; any other line continues the statement above it."""
    out: list[list] = []
    opener = re.compile(r"\s*(?:\\(?:lattice|qubits|evolve)\b|(?:\\[A-Za-z]+|[A-Za-z])(?:_\{?\w+\}?)?\s*=)")
    for k, raw in enumerate(text.split("\n"), 1):
        line = _strip_comment(raw.rstrip("\r"))
        if not line.strip():
            if out:
                out[-1][1] += "\n"
            continue
        if opener.match(line) or not out:
            out.append([k, line])
        else:
            out[-1][1] += "\n" + line
    return [(k, s) for k, s in out]


def _braces(src: str, line: int, pos: int) -> tuple[str, int]:
    """The raw text of the `{...}` group opening at src[pos]; and the position after it."""
    if pos >= len(src) or src[pos] != "{":
        raise HamError(line, pos + 1, "expected {")
    depth, j = 0, pos
    while j < len(src):
        if src[j] == "{":
            depth += 1
        elif src[j] == "}":
            depth -= 1
            if not depth:
                return src[pos + 1:j], j + 1
        j += 1
    raise HamError(line, pos + 1, "this { is never closed")


def parse(text: str) -> HamProgram:
    lat: Lattice | None = None
    params: dict[str, float] = {}
    lines: dict = {"params": {}}
    evolve: dict = {}
    poly: _Poly | None = None
    polys: list[tuple[int, _Poly]] = []         # (first line, terms) of H_1, H_2, ...
    for first, src in _statements(text):
        head = src.lstrip()
        col = len(src) - len(head) + 1
        if head.startswith("\\lattice") or head.startswith("\\qubits"):
            if lat is not None:
                raise HamError(first, col, "the lattice is declared once")
            pos = src.index("\\") + (8 if head.startswith("\\lattice") else 7)
            args = []
            while pos < len(src) and src[pos:].lstrip().startswith("{"):
                pos += len(src[pos:]) - len(src[pos:].lstrip())
                a, pos = _braces(src, first, pos)
                args.append(a.strip())
            try:
                if head.startswith("\\qubits"):
                    lat = lattice("none", int(args[0]))
                elif args and args[0] == "graph":
                    edges = [tuple(map(int, m)) for m in re.findall(r"\(\s*(\d+)\s*,\s*(\d+)\s*\)", args[2] if len(args) > 2 else "")]
                    lat = lattice("graph", int(args[1]), edges=edges)
                else:
                    lat = lattice(args[0], *[int(a) for a in args[1:]])
            except (ValueError, IndexError, TypeError) as e:
                raise HamError(first, col, str(e) if isinstance(e, ValueError) and "invalid literal" not in str(e)
                               else "write \\lattice{ring}{6}, \\lattice{torus}{6}{6} or \\qubits{4}") from None
            lines["lattice"] = first
        elif head.startswith("\\evolve"):
            body, _ = _braces(src, first, src.index("{"))
            ev = {}
            for part in body.split(","):
                if "=" not in part:
                    raise HamError(first, col, f"\\evolve takes name = value pairs, not {part.strip()!r}")
                k, v = (s.strip() for s in part.split("=", 1))
                k = {"\\delta t": "dt", "\\Delta t": "dt", "dt": "dt", "t": "t", "order": "order", "T": "t"}.get(re.sub(r"\s+", " ", k))
                if k is None:
                    raise HamError(first, col, "\\evolve knows t, \\delta t and order")
                try:
                    ev[k] = _number(v, params)
                except ValueError as e:
                    raise HamError(first, col, str(e)) from None
            if "t" not in ev or "dt" not in ev:
                raise HamError(first, col, "\\evolve needs the time t and the step \\delta t")
            ev["order"] = int(ev.get("order", 1))
            if ev["order"] not in (1, 2):
                raise HamError(first, col, "the product formula is of order 1 or 2")
            r = ev["t"] / ev["dt"] if ev["dt"] > 0 else 0.0
            if abs(r - round(r)) > 1e-9 or round(r) < 1:
                raise HamError(first, col, "t must be a whole number of steps \\delta t")
            evolve = ev
            lines["evolve"] = first
        elif (mp := re.match(r"\s*H(?:_\{?(\d+)\}?)?\s*=", src)):
            if lat is None:
                raise HamError(first, col, "declare the sites first: \\lattice{ring}{6} or \\qubits{4}")
            part = mp.group(1)
            if part is None and poly is not None:
                raise HamError(first, col, "H is defined once")
            if (part is None and polys) or (part is not None and poly is not None):
                raise HamError(first, col, "write H whole (H = ...) or in parts (H_1 = ..., H_2 = ...), not both")
            if part is not None and int(part) != len(polys) + 1:
                raise HamError(first, col, f"the parts of H are numbered in order: this one is H_{len(polys) + 1}")
            eq = src.index("=")
            toks = _lex(src[eq + 1:], first, eq + 2)
            p = _Parser(toks, lat, params)
            got = p.expr()
            if p.cur.kind != "end":
                p.fail(p.cur, f"unexpected {p.cur.text!r}")
            if part is None:
                poly = got
            else:
                polys.append((first, got))
            lines.setdefault("H", first)
        else:
            # couplings: `J = 1, \Delta = 1`
            for part in _split_top(src):
                seg, seg_col = part
                if not seg.strip():
                    continue
                m = re.match(r"\s*((?:\\[A-Za-z]+|[A-Za-z])(?:_\{?\w+\}?)?)\s*=\s*(.+)$", seg, re.S)
                if not m:
                    raise HamError(first, seg_col, f"expected `name = value`, not {seg.strip()!r}")
                name = m.group(1).replace("{", "").replace("}", "")
                if name[0] in "XYZ" and len(name.split("_")[0]) == 1:
                    raise HamError(first, seg_col, f"{name[0]} is a Pauli operator; a coupling needs another name")
                try:
                    params[name] = _number(m.group(2), params)
                except ValueError as e:
                    raise HamError(first, seg_col, str(e)) from None
                lines["params"][name] = first
    if lat is None:
        raise HamError(1, 1, "no sites: declare \\lattice{ring}{6} (or chain, torus, grid, graph) or \\qubits{n}")
    if poly is None and not polys:
        raise HamError(lines.get("lattice", 1), 1, "no Hamiltonian: write H = ...")
    terms, offset = [], 0.0
    seen: dict[tuple[int, int], int] = {}
    for part, (at, one) in enumerate(polys or [(lines["H"], poly)], 1 if polys else 0):
        mine: list[tuple[int, int, int]] = []
        for (x, z), (c, ln) in one.items():
            p = pl.Pauli(x, z, 0)
            # the product of single letters left (i^k X^x Z^z) with k = #Y still inside the coefficient
            ny = bin(x & z).count("1")
            c = c * (1j) ** (-ny) if ny else c          # X^x Z^z = (-i)^#Y * (letters)
            if abs(c.imag) > 1e-12 * max(1.0, abs(c)):
                raise HamError(ln or at, 1, "the Hamiltonian is not Hermitian: the product of Paulis on one site "
                                            "left an imaginary coefficient")
            if abs(c.real) < 1e-15:
                continue
            if not (x | z):
                offset += c.real
                continue
            if (x, z) in seen:
                raise HamError(ln or at, 1, f"this term is also in H_{seen[(x, z)]}: a term is written in one part")
            seen[(x, z)] = part
            if part:
                # a part is done as one: its terms must commute, so their order inside it is no choice
                for x2, z2, ln2 in mine:
                    if (bin(x & z2).count("1") + bin(z & x2).count("1")) % 2:
                        raise HamError(ln or at, 1, f"two terms of H_{part} do not commute (this one and one on line {ln2}): "
                                                    "the terms of a part are done together, so put one of them in another part")
                mine.append((x, z, ln or at))
            letters = p.letters()
            terms.append(Term(c.real, tuple(sorted(letters.items())), ln or at, part))
    if not terms:
        raise HamError(lines["H"], 1, "the Hamiltonian has no term")
    return HamProgram(text, lat, params, terms, offset, evolve, lines)


def _split_top(src: str) -> list[tuple[str, int]]:
    """A coupling line at its top-level commas (and \\quad): (piece, column)."""
    src2 = re.sub(r"\\q?quad|\\[,;]", lambda m: " " * len(m.group(0)), src)
    out, depth, start = [], 0, 0
    for i, ch in enumerate(src2):
        if ch in "{(":
            depth += 1
        elif ch in "})":
            depth -= 1
        elif ch == "," and not depth:
            out.append((src2[start:i], start + 1))
            start = i + 1
    out.append((src2[start:], start + 1))
    return out


def _number(src: str, params: dict[str, float]) -> float:
    """A real number written as math: digits, couplings already set, \\pi, \\frac, + - * / ^."""
    toks = _lex(src, 1)
    p = _Parser(toks, Lattice("none", (1,), 1, [], [], False), params)
    try:
        v = p.expr()
    except HamError as e:
        raise ValueError(e.reason) from None
    if p.cur.kind != "end" or not v.is_scalar():
        raise ValueError(f"{src.strip()!r} is not a number")
    c = v.value()
    return float(c.real)


# --------------------------------------------------------------------------- display

_GREEK_HTML = {g: f"&{g};" for g in GREEK}


def to_html(src: str) -> str:
    """The math of one statement as HTML (subscripts, superscripts, Greek, the sum sign), for a
    page that shows the Hamiltonian as it is written; not a general LaTeX renderer."""
    import html as _h
    s = _strip_comment(src)
    s = re.sub(r"\\(?:left|right|bigl|bigr|Bigl|Bigr|big|Big|displaystyle|limits)\b", "", s)
    s = re.sub(r"\\(?:q?quad)\b", "&emsp;", s)
    s = re.sub(r"\\[,;:]", "&thinsp;", s).replace("\\!", "").replace("\\\\", " ")

    def group(m_text: str) -> str:
        return m_text[1:-1] if m_text.startswith("{") else m_text

    def scripts(t: str) -> str:
        # sub/superscripts, innermost first
        pat = re.compile(r"([_^])(\{[^{}]*\}|\\[A-Za-z]+|[A-Za-z0-9])")
        prev = None
        while prev != t:
            prev = t
            t = pat.sub(lambda m: ("<sub>" if m.group(1) == "_" else "<sup>") + group(m.group(2))
                        + ("</sub>" if m.group(1) == "_" else "</sup>"), t, count=1)
        return t

    s = re.sub(r"\\frac\{([^{}]*)\}\{([^{}]*)\}", r"(\1)/(\2)", s)
    s = scripts(s)
    s = s.replace("\\langle", "&#10216;").replace("\\rangle", "&#10217;").replace("\\sum", "&Sigma;")
    s = s.replace("\\cdot", "&middot;").replace("\\times", "&times;").replace("\\{", "{").replace("\\}", "}")
    s = re.sub(r"\\([A-Za-z]+)", lambda m: _GREEK_HTML.get(m.group(1), _h.escape(m.group(0))), s)
    s = re.sub(r"(?<![&#\w])([A-Za-z])(?![\w;])", r"<i>\1</i>", s)
    s = re.sub(r"<i>([XYZ])</i>", r"\1", s)
    return re.sub(r"\s+", " ", s).strip()
