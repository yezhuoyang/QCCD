"""The QEC protocol language: a code, and how each logical instruction is performed on it.

    QEC 1.0;
    code bc42 as BicycleChain { l = 3; m = 7; a = 1 + y^3 + x*y^2 + x*y^4; params = (42, 6, 6); }
    basis bc42 : rows;

    protocol cx(A, B) : transversal
        implements cx A[r], B[r]
    {
        for q in data { cx A.q, B.q; }
    }

A file declares one code (LogicQ's `code ... as ... { ... }` form), the logical basis its
instructions are stated in, and one `protocol` per logical instruction.  A protocol names the
code blocks it acts on, then after `;` its numbers; says what **kind** it is; says what it
**implements** on the logical qubits (`r` is every logical qubit of a block); and gives the
physical steps:

    for q in data { ... }            every data qubit; also `sites` (b, i, j), `cells` (i, j),
                                     `rows` (b, i), and a range `0..3` (0, 1, 2)
    cx a, b;  h a;  s a;  sdg a;     Clifford gates on physical qubits
    zrot(phi) a, b, c;               exp(-i phi/2 Z Z Z): a small rotation of a Z product
    reset a;  reset_x a;             prepare |0> or |+>
    measure a -> m[q];  measure_x a -> s[i, j];
    move a -> b;                     transport: what stood at a stands at b (no gate)
    ancilla X[l, m];  block R;       this protocol's own ancillas; a resource block of the code
    let phi = ...;                   arithmetic (sin cos tan atan sqrt root, pi)
    syndrome(R);  cx(A, R);          another protocol, performed here (its operation: the
                                     round that ends it is the caller's to end with)
    postselect sx, sz;               keep the run only when these outcomes are all 0
    retry rz(A; 2 * theta) on odd rows of m;      repeat until success, on the rows that failed

A physical qubit is `A.q` (data qubit q of block A), `A.(b, i, j)` (a bicycle code's half b,
row i, column j, taken cyclically) or `X[i, j]` (an ancilla).

**A logical instruction ends with error correction.**  The last steps of a protocol that is not
itself an `extraction` perform an extraction protocol on every block it acts on:

    protocol cx(A, B) : transversal
        implements cx A[r], B[r]
    {
        for q in data { cx A.q, B.q; }      // the operation
        syndrome(A);  syndrome(B);          // its error correction
    }

So a logical circuit never writes a syndrome round: every instruction it writes carries one
(`correction` reads those last steps; the steps before them are the operation, which is what
the checks below are about).

`check` decides, for every protocol, that its steps do what it says (nothing is taken on trust):

    transversal    the gates map every check to a product of checks with sign +, and act on the
                   logical operators exactly as the `implements` gate does, signs included
    automorphism   the moves are a permutation of one block that keeps the code; the logical
                   permutation it induces is computed (the logical circuit reads it)
    extraction     every ancilla is prepared, each measurement reads exactly one check of the
                   code and all are read, no logical operator or check is disturbed, and no
                   qubit is in two gates of one step
    star           the small rotations multiply to the logical Z of each row; only whole rows
                   pass the post-selection; the physical angle gives the logical one; the
                   teleport and its repeat-until-success repair are the stated ones

`QecProgram.expand(name, blocks, numbers)` gives a protocol's physical operations, each with the
line that wrote it and the calls it came through: the gates one logical instruction lowers to.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from functools import cached_property

from ...gadget import codes
from .. import bicycle
from . import pauli as pl
from .lex import Cursor, LangError, Tok, evaluate, expr, lex

__all__ = ["QecProgram", "Protocol", "Op", "Step", "Finding", "parse", "KINDS", "WRITTEN"]

KINDS = ("transversal", "automorphism", "extraction", "star")
CLIFFORD = ("cx", "h", "s", "sdg", "x", "z")
INVERSE = {"h": "h", "cx": "cx", "s": "sdg", "sdg": "s", "x": "x", "z": "z"}
SETS = {"data": 1, "sites": 3, "cells": 2, "rows": 2}


@dataclass
class Protocol:
    name: str
    blocks: list[str]
    params: list[str]
    kind: str
    implements: tuple            # ("gate", name, [block, ...], angle expr | None) | ("permute", block) | ("checks", block)
    body: list
    line: int
    end: int
    impl_line: int


@dataclass(frozen=True)
class Op:
    kind: str                    # a gate, zrot, reset, reset_x, measure, measure_x, move, postselect, retry
    qubits: tuple                # ("d", block, q) | ("a", block, ancilla, index)
    arg: object                  # zrot: the angle; measure: (name, index); postselect: names; retry: (...)
    line: int                    # the line that wrote it
    stack: tuple                 # ((protocol, line of the call), ...) outermost first; () at the top
    top: int                     # which top-level statement of its own protocol it belongs to


#: what a step of a protocol's outline can be, besides a protocol's kind (`KINDS`): a step the
#: protocol writes out itself
WRITTEN = ("prepare", "rotate", "measure", "physical", "postselect", "retry")


@dataclass(frozen=True)
class Step:
    """One operation on the code (`QecProgram.outline`)."""
    kind: str                    # a protocol's kind (`KINDS`), or one of `WRITTEN`
    name: str                    # the protocol performed; of a written step, the physical operation
    numbers: tuple
    blocks: tuple                # the block instances it acts on
    tops: tuple                  # the top-level statements of its protocol it stands for (`Op.top`)
    lines: tuple                 # where the protocol writes it; of a protocol performed inside, then that protocol's line
    arg: object = None           # prepare: "+" | "0"; rotate: how many; measure: (basis, bits); postselect: bits;
    #                              retry: the bits read; physical: ((operation, how many), ...)
    body: tuple = ()             # the steps of a protocol that is not one piece


@dataclass
class Finding:
    protocol: str
    claim: str
    ok: bool
    how: str
    line: int


class _Span:
    """Vectors over GF(2) as bitsets, and which of them add up to a given one."""

    def __init__(self, vectors):
        self.rows: list[tuple[int, int]] = []            # (reduced vector, combination), by pivot
        for i, v in enumerate(vectors):
            v, c = self._reduce(v, 1 << i)
            if v:
                self.rows.append((v, c))

    def _reduce(self, v: int, c: int) -> tuple[int, int]:
        for rv, rc in self.rows:
            if v & (rv & -rv):
                v ^= rv
                c ^= rc
        return v, c

    def solve(self, v: int) -> int | None:
        v, c = self._reduce(v, 0)
        return None if v else c


# --------------------------------------------------------------------------- parsing

class _P(Cursor):
    def qref(self):
        tok = self.name("a qubit")
        if self.at("."):
            self.take()
            if self.at("("):
                self.take()
                idx = [expr(self)]
                while self.at(","):
                    self.take()
                    idx.append(expr(self))
                self.take(")")
            else:
                t = self.cur
                if t.kind == "id":
                    self.take()
                    idx = [("var", t.text, t)]
                elif t.kind == "num":
                    self.take()
                    idx = [("num", int(t.text))]
                else:
                    self.fail(t, "after the dot: a data qubit's number, or (b, i, j)")
            return ("data", tok.text, idx, tok)
        if self.at("["):
            self.take()
            idx = [expr(self)]
            while self.at(","):
                self.take()
                idx.append(expr(self))
            self.take("]")
            return ("anc", tok.text, idx, tok)
        self.fail(tok, f"{tok.text} is not a physical qubit: write {tok.text}.q (data) or {tok.text}[i] (ancilla)")

    def call_args(self):
        """`(A, B; 2 * theta)` after a protocol's name: blocks, then numbers."""
        self.take("(")
        blocks, nums = [], []
        if not self.at(")", ";"):
            blocks.append(self.name("a block"))
            while self.at(","):
                self.take()
                blocks.append(self.name("a block"))
        if self.at(";"):
            self.take()
            nums.append(expr(self))
            while self.at(","):
                self.take()
                nums.append(expr(self))
        self.take(")")
        return blocks, nums

    def body(self) -> list:
        self.take("{")
        out = []
        while not self.at("}"):
            if self.cur.kind == "end":
                self.fail(self.cur, "this protocol's { is never closed")
            out.append(self.stmt())
        self.take("}")
        return out

    def stmt(self):
        tok = self.cur
        if tok.kind != "id":
            self.fail(tok, f"expected a step here, not {tok.text!r}")
        w = tok.text
        if w == "for":
            self.take()
            if self.at("("):
                self.take()
                names = [self.name("an index").text]
                while self.at(","):
                    self.take()
                    names.append(self.name("an index").text)
                self.take(")")
            else:
                names = [self.name("an index").text]
            self.take("in")
            if self.cur.kind == "id" and self.cur.text in SETS and self.t[self.i + 1].text == "{":
                over = ("set", self.take().text)
                if SETS[over[1]] != len(names):
                    self.fail(tok, f"`{over[1]}` gives {SETS[over[1]]} index(es) each time, not {len(names)}")
            else:
                lo = expr(self)
                self.take("..")
                hi = expr(self)
                over = ("range", lo, hi)
                if len(names) != 1:
                    self.fail(tok, "a range gives one index")
            return ("for", names, over, self.body(), tok.line)
        if w in ("reset", "reset_x"):
            self.take()
            q = self.qref()
            self.take(";")
            return (w, q, tok.line)
        if w in ("measure", "measure_x"):
            self.take()
            q = self.qref()
            self.take("->")
            name = self.name("a name for the outcome")
            idx = []
            if self.at("["):
                self.take()
                idx.append(expr(self))
                while self.at(","):
                    self.take()
                    idx.append(expr(self))
                self.take("]")
            self.take(";")
            return (w, q, (name.text, idx), tok.line)
        if w == "move":
            self.take()
            a = self.qref()
            self.take("->")
            b = self.qref()
            self.take(";")
            return ("move", a, b, tok.line)
        if w == "ancilla":
            self.take()
            decls = []
            while True:
                name = self.name("an ancilla register's name")
                self.take("[")
                dims = [expr(self)]
                while self.at(","):
                    self.take()
                    dims.append(expr(self))
                self.take("]")
                decls.append((name.text, dims, name))
                if not self.at(","):
                    break
                self.take()
            self.take(";")
            return ("ancilla", decls, tok.line)
        if w == "block":
            self.take()
            name = self.name("the resource block's name")
            self.take(";")
            return ("block", name.text, tok.line)
        if w == "let":
            self.take()
            name = self.name()
            self.take("=")
            e = expr(self)
            self.take(";")
            return ("let", name.text, e, tok.line)
        if w == "postselect":
            self.take()
            names = [self.name("an outcome's name").text]
            while self.at(","):
                self.take()
                names.append(self.name("an outcome's name").text)
            self.take(";")
            return ("postselect", names, tok.line)
        if w == "retry":
            self.take()
            name = self.name("a protocol")
            blocks, nums = self.call_args()
            for word in ("on", "odd", "rows", "of"):
                self.take(word)
            m = self.name("the outcomes' name")
            self.take(";")
            return ("retry", name.text, [b.text for b in blocks], nums, m.text, tok.line)
        if w == "zrot":
            self.take()
            self.take("(")
            angle = expr(self)
            self.take(")")
            qs = [self.qref()]
            while self.at(","):
                self.take()
                qs.append(self.qref())
            self.take(";")
            return ("gate", "zrot", angle, qs, tok.line)
        if w in CLIFFORD and self.t[self.i + 1].text != "(":
            self.take()
            qs = [self.qref()]
            while self.at(","):
                self.take()
                qs.append(self.qref())
            want = 2 if w == "cx" else 1
            if len(qs) != want:
                self.fail(tok, f"{w} takes {want} qubit(s), not {len(qs)}")
            self.take(";")
            return ("gate", w, None, qs, tok.line)
        if self.t[self.i + 1].text == "(":
            self.take()
            blocks, nums = self.call_args()
            self.take(";")
            return ("call", w, [b.text for b in blocks], nums, tok)
        self.fail(tok, f"{w!r} is not a step: a gate (cx h s sdg x z zrot), reset, measure, move, for, let, "
                       "ancilla, block, postselect, retry, or another protocol's name with (...)")


def parse(text: str) -> "QecProgram":
    c = _P(lex(text))
    if c.at("QEC"):
        c.take()
        c.take()
        c.take(";")
    code = basis = None
    protocols: dict[str, Protocol] = {}
    lines: dict = {}
    while c.cur.kind != "end":
        tok = c.cur
        if c.at("code"):
            if code is not None:
                c.fail(tok, "a protocol file declares one code")
            c.take()
            name = c.name("the code's name")
            c.take("as")
            fam = c.name("a code family")
            c.take("{")
            fields: dict[str, list[Tok]] = {}
            while not c.at("}"):
                key = c.name("a field")
                c.take("=")
                val = []
                while not c.at(";"):
                    if c.cur.kind == "end":
                        c.fail(key, f"the field {key.text} is never closed with ;")
                    val.append(c.take())
                c.take(";")
                fields[key.text] = val
            c.take("}")
            code = _code(name, fam, fields, c)
            lines["code"] = tok.line
        elif c.at("basis"):
            c.take()
            name = c.name("the code's name")
            c.take(":")
            kind = c.name("a basis")
            c.take(";")
            if code is None or name.text != code[0]:
                c.fail(name, f"no code named {name.text} is declared above")
            if kind.text != "rows":
                c.fail(kind, "the basis of a bicycle chain code is `rows`: logical qubit r is row r")
            basis = kind.text
            lines["basis"] = tok.line
        elif c.at("protocol"):
            c.take()
            name = c.name("the protocol's name")
            c.take("(")
            blocks, params = [c.name("a block").text], []
            while c.at(","):
                c.take()
                blocks.append(c.name("a block").text)
            if c.at(";"):
                c.take()
                params.append(c.name("a number's name").text)
                while c.at(","):
                    c.take()
                    params.append(c.name("a number's name").text)
            c.take(")")
            c.take(":")
            kind = c.name("the protocol's kind")
            if kind.text not in KINDS:
                c.fail(kind, f"a protocol is one of: {', '.join(KINDS)}")
            imp = c.take("implements")
            impl = _implements(c, blocks)
            body = c.body()
            if name.text in protocols:
                c.fail(name, f"protocol {name.text} is defined twice")
            protocols[name.text] = Protocol(name.text, blocks, params, kind.text, impl, body, tok.line,
                                            c.t[c.i - 1].line, imp.line)
        else:
            c.fail(tok, f"expected `code`, `basis` or `protocol` here, not {tok.text!r}")
    if code is None:
        raise LangError(1, 1, "no code: declare `code NAME as BicycleChain { ... }`")
    if basis is None:
        raise LangError(lines["code"], 1, f"say which logical basis the instructions are stated in: basis {code[0]} : rows;")
    return QecProgram(text, code[0], code[1], code[2], protocols, lines)


def _code(name: Tok, fam: Tok, fields: dict, c: _P):
    if fam.text != "BicycleChain":
        c.fail(fam, f"{fam.text}: this version reads the family BicycleChain (a self-dual bivariate bicycle code)")
    try:
        l = int(fields["l"][0].text)
        m = int(fields["m"][0].text)
        poly = "".join(t.text for t in fields["a"])
    except (KeyError, IndexError, ValueError):
        c.fail(name, "a BicycleChain gives l, m and the polynomial a, e.g. { l = 3; m = 7; a = 1 + y^3 + x*y^2 + x*y^4; }")
    try:
        a = codes.parse_poly(poly, l, m)
    except codes.PolyError as e:
        c.fail(fields["a"][0], f"the polynomial a: {e}")
    code = bicycle.BicycleChain(l, m, tuple(a))
    declared = None
    if "params" in fields:
        nums = [int(t.text) for t in fields["params"] if t.kind == "num"]
        if len(nums) != 3:
            c.fail(fields["params"][0], "params = (n, k, d)")
        declared = tuple(nums)
    return name.text, code, declared


def _implements(c: _P, blocks: list[str]):
    tok = c.cur
    if c.at("permute"):
        c.take()
        return ("permute", c.name("a block").text)
    if c.at("measure"):
        c.take()
        c.take("checks")
        return ("checks", c.name("a block").text)
    g = c.name("a logical gate")
    angle = None
    if c.at("("):
        c.take()
        angle = expr(c)
        c.take(")")
    args = []
    while True:
        b = c.name("a block")
        c.take("[")
        c.take("r")
        c.take("]")
        if b.text not in blocks:
            c.fail(b, f"{b.text} is not one of this protocol's blocks ({', '.join(blocks)})")
        args.append(b.text)
        if not c.at(","):
            break
        c.take()
    if g.text not in CLIFFORD + ("rz",):
        c.fail(tok, f"`implements` names a logical gate (cx h s sdg x z rz), `permute A` or `measure checks A`, not {g.text}")
    return ("gate", g.text, args, angle)


# --------------------------------------------------------------------------- the program

@dataclass
class QecProgram:
    text: str
    code_name: str
    code: bicycle.BicycleChain
    declared: tuple[int, int, int] | None
    protocols: dict[str, Protocol]
    lines: dict
    _cache: dict = field(default_factory=dict, repr=False)

    # -- expansion ------------------------------------------------------------------------
    def correction(self, name: str) -> list[tuple[str, str, int]]:
        """The error correction that ends a logical instruction's protocol: its last steps, as
        far back as they perform an extraction protocol on one block -- [(extraction protocol,
        block, line)].  The steps before them are the operation itself."""
        p = self.protocols[name]
        out: list[tuple[str, str, int]] = []
        if p.kind == "extraction":
            return out
        for s in reversed(p.body):
            callee = self.protocols.get(s[1]) if s[0] == "call" else None
            if callee is None or callee.kind != "extraction" or len(s[2]) != 1:
                break
            out.append((s[1], s[2][0], s[4].line))
        return out[::-1]

    def expand(self, name: str, blocks: list[str], numbers: list[float] = (), *, correct: bool = True,
               _stack=(), _depth=0) -> list[Op]:
        """The physical operations of `name` on the named block instances.  `correct=False`
        gives the operation alone, without the error correction that ends it; a protocol
        performed inside another gives its operation alone too (the round is the caller's)."""
        if name not in self.protocols:
            raise KeyError(name)
        p = self.protocols[name]
        if len(blocks) != len(p.blocks) or len(numbers) != len(p.params):
            raise ValueError(f"{name} takes {len(p.blocks)} block(s) and {len(p.params)} number(s)")
        if _depth > 8:
            raise LangError(p.line, 1, f"protocol {name} calls itself")
        code = self.code
        env = {"l": code.l, "m": code.m, "n": code.n, "k": code.k, **dict(zip(p.params, numbers))}
        bl = dict(zip(p.blocks, blocks))
        anc: dict[str, tuple[str, list[int]]] = {}
        ops: list[Op] = []
        owner = blocks[0]

        def qubit(ref, env):
            kind, nm, idx, tok = ref
            vals = [evaluate(e, env) for e in idx]
            if any(int(v) != v for v in vals):
                raise LangError(tok.line, tok.col, "a qubit's index is a whole number")
            vals = [int(v) for v in vals]
            if kind == "data":
                if nm not in bl:
                    raise LangError(tok.line, tok.col, f"{nm} is not a block of this protocol ({', '.join(bl)})")
                if len(vals) == 3:
                    if vals[0] not in (0, 1):
                        raise LangError(tok.line, tok.col, f"half {vals[0]}: a bicycle code has halves 0 and 1")
                    return ("d", bl[nm], code.index(*vals))
                if len(vals) == 1 and 0 <= vals[0] < code.n:
                    return ("d", bl[nm], vals[0])
                raise LangError(tok.line, tok.col, f"{nm}.{vals}: a data qubit is one number 0..{code.n - 1}, or (b, i, j)")
            if nm not in anc:
                raise LangError(tok.line, tok.col, f"no ancilla register {nm}: declare `ancilla {nm}[...];` first")
            own, dims = anc[nm]
            if len(vals) != len(dims):
                raise LangError(tok.line, tok.col, f"{nm} has {len(dims)} index(es)")
            flat = 0
            for v, d in zip(vals, dims):
                flat = flat * d + (v % d)
            return ("a", own, nm, flat)

        def run(stmts, env, top):
            for k, s in enumerate(stmts):
                t = k if top is None else top
                tag = s[0]
                if tag == "for":
                    _, names, over, body, line = s
                    if over[0] == "set":
                        if over[1] == "data":
                            items = [(q,) for q in range(code.n)]
                        elif over[1] == "sites":
                            items = [code.name(q) for q in range(code.n)]
                        elif over[1] == "cells":
                            items = [(i, j) for i in range(code.l) for j in range(code.m)]
                        else:
                            items = code.row_logicals()
                    else:
                        lo, hi = evaluate(over[1], env), evaluate(over[2], env)
                        items = [(v,) for v in range(int(lo), int(hi))]
                    for it in items:
                        run(body, {**env, **dict(zip(names, it))}, t)
                elif tag == "gate":
                    _, g, angle, qs, line = s
                    q = tuple(qubit(r, env) for r in qs)
                    if len(set(q)) != len(q):
                        raise LangError(line, qs[0][3].col, f"{g} names one qubit twice")
                    ops.append(Op(g, q, evaluate(angle, env) if angle is not None else None, line, _stack, t))
                elif tag in ("reset", "reset_x"):
                    ops.append(Op(tag, (qubit(s[1], env),), None, s[2], _stack, t))
                elif tag in ("measure", "measure_x"):
                    name_, idx = s[2]
                    ops.append(Op(tag, (qubit(s[1], env),), (name_, tuple(int(evaluate(e, env)) for e in idx)),
                                  s[3], _stack, t))
                elif tag == "move":
                    ops.append(Op("move", (qubit(s[1], env), qubit(s[2], env)), None, s[3], _stack, t))
                elif tag == "ancilla":
                    for nm, dims, tok in s[1]:
                        anc[nm] = (owner, [int(evaluate(e, env)) for e in dims])
                elif tag == "block":
                    bl[s[1]] = f"{owner}_{s[1]}"
                elif tag == "let":
                    env[s[1]] = evaluate(s[2], env)
                elif tag == "postselect":
                    ops.append(Op("postselect", (), tuple(s[1]), s[2], _stack, t))
                elif tag == "retry":
                    _, nm, bs, nums, m_, line = s
                    ops.append(Op("retry", (), (nm, tuple(bl.get(b, b) for b in bs),
                                                tuple(evaluate(e, env) for e in nums), m_), line, _stack, t))
                elif tag == "call":
                    _, nm, bs, nums, tok = s
                    if nm not in self.protocols:
                        raise LangError(tok.line, tok.col, f"no protocol named {nm} ({', '.join(self.protocols)})")
                    for b in bs:
                        if b not in bl:
                            raise LangError(tok.line, tok.col, f"{b} is not a block here ({', '.join(bl)})")
                    try:
                        sub = self.expand(nm, [bl[b] for b in bs], [evaluate(e, env) for e in nums], correct=False,
                                          _stack=_stack + ((name, tok.line),), _depth=_depth + 1)
                    except ValueError as e:
                        if isinstance(e, LangError):
                            raise
                        raise LangError(tok.line, tok.col, str(e)) from None
                    ops.extend(Op(o.kind, o.qubits, o.arg, o.line, o.stack, t) for o in sub)

        run(p.body if correct else p.body[:len(p.body) - len(self.correction(name))], env, None)
        return ops

    def outline(self, name: str, blocks: list[str], numbers: list[float] = ()) -> list[Step]:
        """`name` on the named blocks as operations on the code, in order: the operation itself,
        then each round of error correction that ends it.  A protocol of one piece (a transversal
        gate, an automorphism, an extraction) is one step.  Any other protocol is a step that
        holds its own (`body`), one for each top-level statement that does something: a protocol
        it performs, a preparation, the small rotations, a readout, a post-selection, a retry.
        Every physical operation of `expand` belongs to exactly one step, by its `top`."""
        p = self.protocols[name]
        ops = self.expand(name, list(blocks), list(numbers))
        fix = self.correction(name)
        mine = len(p.body) - len(fix)
        code = self.code
        env = {"l": code.l, "m": code.m, "n": code.n, "k": code.k, **dict(zip(p.params, numbers))}
        bl = dict(zip(p.blocks, blocks))
        written: dict[int, list[Op]] = {}
        for o in ops:
            written.setdefault(o.top, []).append(o)
        inner: list[Step] = []
        for t, s in enumerate(p.body[:mine]):
            tag = s[0]
            if tag == "block":
                bl[s[1]] = f"{blocks[0]}_{s[1]}"
            elif tag == "let":
                env[s[1]] = evaluate(s[2], env)
            elif tag == "call":
                c = self.protocols[s[1]]
                inner.append(Step(c.kind, s[1], tuple(evaluate(e, env) for e in s[3]), tuple(bl[b] for b in s[2]),
                                  (t,), (s[4].line, c.line)))
            elif tag == "postselect":
                inner.append(Step("postselect", "", (), (), (t,), (s[2],), tuple(s[1])))
            elif tag == "retry":
                inner.append(Step("retry", s[1], tuple(evaluate(e, env) for e in s[3]), tuple(bl.get(b, b) for b in s[2]),
                                  (t,), (s[5],), s[4]))
            elif written.get(t):
                own = written[t]
                kinds = {o.kind for o in own}
                on = tuple(dict.fromkeys(q[1] for o in own for q in o.qubits))
                lines = tuple(sorted({o.line for o in own} | ({s[4]} if tag == "for" else set())))
                if kinds <= {"reset", "reset_x"} and len(kinds) == 1:
                    inner.append(Step("prepare", own[0].kind, (), on, (t,), lines, "+" if "reset_x" in kinds else "0"))
                elif kinds == {"zrot"}:
                    angles = {round(float(o.arg), 12) for o in own}
                    inner.append(Step("rotate", "zrot", tuple(angles) if len(angles) == 1 else (), on, (t,), lines, len(own)))
                elif kinds <= {"measure", "measure_x"} and len(kinds) == 1:
                    inner.append(Step("measure", own[0].kind, (), on, (t,), lines,
                                      ("X" if "measure_x" in kinds else "Z", own[0].arg[0])))
                else:
                    count: dict[str, int] = {}
                    for o in own:
                        count[o.kind] = count.get(o.kind, 0) + 1
                    inner.append(Step("physical", "", (), on, (t,), lines, tuple(count.items())))
        whole = tuple(range(mine))
        if p.kind in ("transversal", "automorphism", "extraction"):
            out = [Step(p.kind, name, tuple(numbers), tuple(blocks), whole, (p.line,))]
        else:
            out = [Step(p.kind, name, tuple(numbers), tuple(blocks), whole, (p.line,), None, tuple(inner))]
        for k, (c, b, line) in enumerate(fix):
            out.append(Step("extraction", c, (), (bl[b],), (mine + k,), (line, self.protocols[c].line)))
        return out

    # -- the code, as Paulis ----------------------------------------------------------------
    @cached_property
    def _basis(self):
        return self.code.row_basis                     # (X supports, Z supports), one per logical

    def _algebra(self, nblocks: int):
        """Checks and logical operators of `nblocks` blocks side by side, block b at bit b*n."""
        key = ("alg", nblocks)
        if key not in self._cache:
            n, code = self.code.n, self.code
            lx, lz = self._basis
            hx, hz = code.css.hx, code.css.hz
            LX = [v << (b * n) for b in range(nblocks) for v in lx]
            LZ = [v << (b * n) for b in range(nblocks) for v in lz]
            HX = [v << (b * n) for b in range(nblocks) for v in hx]
            HZ = [v << (b * n) for b in range(nblocks) for v in hz]
            self._cache[key] = (LX, LZ, HX, HZ, _Span(LX + HX), _Span(LZ + HZ))
        return self._cache[key]

    def _logical(self, p: pl.Pauli, nblocks: int) -> pl.Pauli | None:
        """The logical Pauli a physical one is, up to checks; None when it leaves the code."""
        LX, LZ, HX, HZ, sx, sz = self._algebra(nblocks)
        K = len(LX)
        cx, cz = sx.solve(p.x), sz.solve(p.z)
        if cx is None or cz is None:
            return None
        return pl.Pauli(cx & ((1 << K) - 1), cz & ((1 << K) - 1), p.ph)

    # -- checking ---------------------------------------------------------------------------
    def check(self) -> list[Finding]:
        if "check" in self._cache:
            return self._cache["check"]
        out: list[Finding] = []
        code = self.code
        ln = self.lines["code"]
        out.append(Finding("", f"{self.code_name}: the X and Z checks commute", code.commutes(), "H_X H_Z^T = 0 over GF(2)", ln))
        if self.declared:
            n, k, d = self.declared
            got_d = code.distance(d) if d <= 6 else None
            out.append(Finding("", f"{self.code_name} is [[{n},{k},{d}]]: n and k by rank, d by search to weight {min(d, 6)}",
                               (code.n, code.k) == (n, k) and (got_d == d if d <= 6 else True),
                               f"n = {code.n}, k = {code.k}" + (f", least logical weight {got_d}" if d <= 6 else ", d not searched past 6"), ln))
        lx, lz = self._basis
        sym = all((bin(lx[a] & lz[b]).count("1") % 2 == 1) == (a == b) for a in range(code.k) for b in range(code.k))
        out.append(Finding("", "the row basis is a logical basis: X and Z of one row anticommute, of two rows commute, "
                               "and every row commutes with every check",
                           sym and all(code.is_logical(v) for v in lx), "overlaps mod 2; BicycleChain.is_logical", self.lines["basis"]))
        for p in self.protocols.values():
            try:
                out += getattr(self, f"_check_{p.kind}")(p)
                if p.kind != "extraction":
                    out.append(self._check_corrected(p))
            except LangError as e:
                out.append(Finding(p.name, f"protocol {p.name} can be performed", False, e.reason, e.line))
        self._cache["check"] = out
        return out

    def _sample(self, p: Protocol) -> list[float]:
        return [0.02] * len(p.params)

    def _check_corrected(self, p: Protocol) -> Finding:
        """A logical instruction ends with a round of error correction on every block it acts on."""
        ec = self.correction(p.name)
        missing = [b for b in p.blocks if b not in [b_ for _, b_, _ in ec]]
        rounds = [q.name for q in self.protocols.values() if q.kind == "extraction"]
        how = ", ".join(f"{n}({b})" for n, b, _ in ec) + ": the last steps of the protocol"
        if missing:
            how = (f"no round on {', '.join(missing)}: end the protocol with "
                   + "  ".join(f"{rounds[0]}({b});" for b in missing) if rounds
                   else "this file has no `extraction` protocol to end it with")
        return Finding(p.name, "it ends with a round of error correction on every block it acts on", not missing, how,
                       ec[0][2] if ec else p.end)

    def _only(self, p: Protocol, ops: list[Op], allowed) -> Finding | None:
        bad = next((o for o in ops if o.kind not in allowed), None)
        if bad:
            return Finding(p.name, f"a {p.kind} protocol uses only {', '.join(allowed)}", False,
                           f"`{bad.kind}` is not one of them", bad.line)
        return None

    def _check_transversal(self, p: Protocol) -> list[Finding]:
        blocks = list(p.blocks)
        ops = self.expand(p.name, blocks, self._sample(p), correct=False)
        bad = self._only(p, ops, CLIFFORD)
        if bad:
            return [bad]
        n, off = self.code.n, {b: i * self.code.n for i, b in enumerate(blocks)}
        bit = lambda q: off[q[1]] + q[2]
        if any(q[0] != "d" for o in ops for q in o.qubits):
            return [Finding(p.name, "a transversal protocol touches data qubits only", False, "an ancilla is used", p.line)]
        LX, LZ, HX, HZ, _, _ = self._algebra(len(blocks))

        def through(v: pl.Pauli) -> pl.Pauli:
            for o in ops:
                v = pl.push(o.kind, tuple(bit(q) for q in o.qubits), v)
            return v

        keeps = True
        for v in [pl.x_on(h) for h in HX] + [pl.z_on(h) for h in HZ]:
            img = self._logical(through(v), len(blocks))
            keeps &= img is not None and img == pl.I
        out = [Finding(p.name, "every check is mapped to a product of checks, with sign +", keeps,
                       f"{len(HX) + len(HZ)} checks followed through {len(ops)} gates", p.line)]
        # one gate per qubit: no fault spreads inside a block
        per: dict = {}
        for o in ops:
            for q in o.qubits:
                per[q] = per.get(q, 0) + 1
        out.append(Finding(p.name, "every data qubit is in at most one gate, so a fault does not spread inside a block",
                           all(c == 1 for c in per.values()), f"{len(ops)} gates on {len(per)} qubits", p.line))
        _, gate, args, _ = p.implements
        k = self.code.k
        K = k * len(blocks)
        want_ok, detail = keeps, ""
        if keeps:
            for r in range(K):
                for which, phys in (("X", pl.x_on(LX[r])), ("Z", pl.z_on(LZ[r]))):
                    got = self._logical(through(phys), len(blocks))
                    exp = pl.letter(which, r)
                    for rr in range(k):
                        exp = pl.push(gate, tuple(blocks.index(b) * k + rr for b in args), exp)
                    if got != exp:
                        want_ok = False
                        detail = detail or f"logical {which} of {blocks[r // k]}[{r % k}] does not go where `{gate}` sends it"
        out.append(Finding(p.name, f"it is the logical gate {gate} on every logical qubit: " +
                           ", ".join(f"{b}[r]" for b in args), want_ok,
                           detail or f"the images of all {2 * K} logical X and Z operators agree, signs included", p.impl_line))
        return out

    def action(self, name: str, numbers: tuple = ()) -> dict[int, int]:
        """The logical permutation an automorphism protocol induces at these numbers: logical
        qubit r goes to action[r].  A LangError when the moves do not keep the code."""
        key = ("act", name, tuple(numbers))
        if key in self._cache:
            return self._cache[key]
        p = self.protocols[name]
        ops = self.expand(name, [p.blocks[0]], list(numbers), correct=False)
        bad = self._only(p, ops, ("move",))
        if bad:
            raise LangError(bad.line, 1, bad.how)
        n = self.code.n
        perm = {}
        for o in ops:
            (a, b) = o.qubits
            if a[0] != "d" or b[0] != "d":
                raise LangError(o.line, 1, "a move takes a data qubit to a data qubit's place")
            if a[2] in perm:
                raise LangError(o.line, 1, f"data qubit {a[2]} is moved twice")
            perm[a[2]] = b[2]
        full = [perm.get(q, q) for q in range(n)]
        if sorted(full) != list(range(n)):
            raise LangError(p.line, 1, "the moves are not a permutation: two qubits end in one place")
        if not self.code.preserves_code(full):
            raise LangError(p.line, 1, f"moving the qubits this way ({', '.join(map(str, numbers))}) does not keep the code: "
                                       "a check lands outside the checks")
        LX, LZ, *_ = self._algebra(1)
        act = {}
        for r in range(self.code.k):
            gx = self._logical(pl.permute(pl.x_on(LX[r]), perm), 1)
            gz = self._logical(pl.permute(pl.z_on(LZ[r]), perm), 1)
            if gx is None or gz is None or gx.z or gz.x or gx.ph or gz.ph or bin(gx.x).count("1") != 1 or gx.x != gz.z:
                raise LangError(p.line, 1, "the moves mix the logical qubits instead of permuting them")
            act[r] = gx.x.bit_length() - 1
        self._cache[key] = act
        return act

    def _check_automorphism(self, p: Protocol) -> list[Finding]:
        out = []
        samples = [tuple([1] + [0] * (len(p.params) - 1))] if p.params else [()]
        if len(p.params) == 2:
            samples.append((0, 1))
        for nums in samples:
            try:
                act = self.action(p.name, nums)
            except LangError as e:
                return [Finding(p.name, "the moves keep the code", False, e.reason, e.line)]
            shown = ", ".join(f"{a}→{b}" for a, b in act.items() if a != b) or "every logical qubit stays"
            out.append(Finding(p.name, f"{p.name}({', '.join(map(str, nums))}) moves every check onto a check and "
                                       f"permutes the logical qubits: {shown}", True,
                               "CSSCode.permutation_preserves; each logical X and Z followed", p.impl_line))
        return out

    def _check_extraction(self, p: Protocol) -> list[Finding]:
        A = p.blocks[0]
        ops = self.expand(p.name, [A], self._sample(p))
        bad = self._only(p, ops, CLIFFORD + ("reset", "reset_x", "measure", "measure_x"))
        if bad:
            return [bad]
        n = self.code.n
        ancs = sorted({q for o in ops for q in o.qubits if q[0] == "a"})
        index = {q: n + i for i, q in enumerate(ancs)}
        bit = lambda q: q[2] if q[0] == "d" else index[q]
        out = []
        # every ancilla prepared before it is used
        prepared, state, early = {}, {}, None
        for o in ops:
            for q in o.qubits:
                if q[0] != "a":
                    continue
                if o.kind in ("reset", "reset_x"):
                    prepared[q] = "Z" if o.kind == "reset" else "X"
                elif q not in prepared and early is None:
                    early = o
        out.append(Finding(p.name, "every ancilla is prepared before it is used", early is None and len(prepared) == len(ancs),
                           f"{len(ancs)} ancillas" if early is None else "an ancilla meets a gate before its reset",
                           early.line if early else p.line))
        gates = [o for o in ops if o.kind in CLIFFORD]
        # each measurement, carried back to the start, is one check on the data
        hx = {h: i for i, h in enumerate(self.code.css.hx)}
        hz = {h: i for i, h in enumerate(self.code.css.hz)}
        seen_x, seen_z, wrong = set(), set(), None
        for k, o in enumerate(ops):
            if o.kind not in ("measure", "measure_x"):
                continue
            (q,) = o.qubits
            v = pl.x_on(1 << bit(q)) if o.kind == "measure_x" else pl.z_on(1 << bit(q))
            for g in reversed([x for x in ops[:k] if x.kind in CLIFFORD]):
                v = pl.push(INVERSE[g.kind], tuple(bit(t) for t in g.qubits), v)
            data_mask = (1 << n) - 1
            ax, az = v.x >> n, v.z >> n
            fine = v.ph == 0
            for a in ancs:
                b = 1 << (index[a] - n)
                letter = ("X" if ax & b else "") + ("Z" if az & b else "")
                if letter and letter != prepared.get(a):
                    fine = False
            dx, dz = v.x & data_mask, v.z & data_mask
            if fine and dx and not dz and dx in hx:
                seen_x.add(hx[dx])
            elif fine and dz and not dx and dz in hz:
                seen_z.add(hz[dz])
            elif wrong is None:
                wrong = o
        nx, nz = len(self.code.css.hx), len(self.code.css.hz)
        out.append(Finding(p.name, f"each measurement reads exactly one check of the code, and all {nx} X and {nz} Z checks are read",
                           wrong is None and len(seen_x) == nx and len(seen_z) == nz,
                           f"{len(seen_x)} X and {len(seen_z)} Z checks, each measurement carried back through the gates"
                           if wrong is None else "a measurement reads something that is not a check",
                           wrong.line if wrong else p.impl_line))
        # the code is left as it was
        LX, LZ, HX, HZ, _, _ = self._algebra(1)
        kept = True
        for v in [pl.x_on(h) for h in HX + LX] + [pl.z_on(h) for h in HZ + LZ]:
            w = v
            for g in gates:
                w = pl.push(g.kind, tuple(bit(t) for t in g.qubits), w)
            kept &= w == v
        out.append(Finding(p.name, "no check and no logical operator is changed by the gates", kept,
                           f"{2 * len(HX) + 2 * len(LX)} operators followed through {len(gates)} gates", p.line))
        # one step = one top-level statement: no qubit in two of its gates
        clash = None
        steps: dict[int, set] = {}
        for o in gates:
            used = steps.setdefault(o.top, set())
            if any(q in used for q in o.qubits) and clash is None:
                clash = o
            used |= set(o.qubits)
        out.append(Finding(p.name, f"no qubit is in two gates of one step ({len(steps)} gate steps)", clash is None,
                           "each top-level statement is a step" if clash is None else "a qubit meets two gates in this step",
                           clash.line if clash else p.line))
        return out

    def _check_star(self, p: Protocol) -> list[Finding]:
        A = p.blocks[0]
        if len(p.params) != 1:
            return [Finding(p.name, "a star protocol takes one number, the logical angle", False, "", p.line)]
        out = []
        theta0 = 0.02
        ops = self.expand(p.name, [A], [theta0], correct=False)
        rot = [o for o in ops if o.kind == "zrot"]
        res = sorted({q[1] for o in rot for q in o.qubits})
        if not rot or len(res) != 1 or res[0] == A or any(q[0] != "d" for o in rot for q in o.qubits):
            return [Finding(p.name, "the small rotations act on one resource block, not on the data", False,
                            "declare `block R;` and rotate its qubits with zrot", p.line)]
        R = res[0]
        code = self.code
        groups = [sum(1 << q[2] for q in o.qubits) for o in rot]
        phis = {round(o.arg, 15) for o in rot}
        lx, lz = self._basis
        # which products of the rotations pass every check
        from ...gadget import gf2
        HG = [sum(gf2.dot(c, g) << gi for gi, g in enumerate(groups)) for c in code.checks]
        kernel = gf2.kernel_basis(HG, len(groups))
        rows = []
        M = None
        partition = True
        for r in range(code.k):
            mine = [gi for gi, g in enumerate(groups) if g & lz[r]]
            cover = 0
            for gi in mine:
                partition &= not (cover & groups[gi]) and not (groups[gi] & ~lz[r])
                cover |= groups[gi]
            partition &= cover == lz[r]
            M = len(mine) if M is None else M
            partition &= len(mine) == M
            rows.append(sum(1 << gi for gi in mine))
        out.append(Finding(p.name, f"the rotations of each row are {M} disjoint groups that multiply to the row's logical Z",
                           bool(partition), f"{len(groups)} rotations on {code.k} rows", rot[0].line))
        only_rows = partition and gf2.rank(rows) == len(rows) == len(kernel) and all(gf2.in_span(rows, v) for v in kernel)
        out.append(Finding(p.name, f"of all {2 ** min(len(groups), 60):,} products of rotations, only whole rows pass every check: "
                                   f"post-selection leaves exactly the {code.k} logical rotations", bool(only_rows),
                           f"kernel of (checks × rotation groups) over GF(2) has dimension {len(kernel)}", rot[0].line))
        # the angle
        ok_angle = len(phis) == 1 and M is not None and M % 2 == 1
        detail = "" if ok_angle else ("an even number of groups per row gives no rotation" if M and M % 2 == 0
                                      else "every group must turn by the same angle")
        if ok_angle:
            for th in (0.02, 0.3, -0.1):
                o2 = [o for o in self.expand(p.name, [A], [th], correct=False) if o.kind == "zrot"]
                phi = o2[0].arg
                c, s = math.cos(phi / 2), math.sin(phi / 2)
                # prod (c - i s P_g) -> c^M + (-i s)^M Zbar = cos(t/2) - i sin(t/2) Zbar, up to a norm
                got = 2 * math.atan2(s ** M * (1 if M % 4 == 1 else -1), c ** M)
                if abs(got - th) > 1e-9:
                    ok_angle = False
                    detail = f"theta = {th}: the rotations give the logical angle {got:.6g}"
                    break
        out.append(Finding(p.name, f"the physical angle gives the logical one: tan(theta/2) = tan(|phi|/2)^{M}", ok_angle,
                           detail or "evaluated at theta = 0.02, 0.3 and -0.1", rot[0].line))
        # prepared in |+>, checked after the rotations, post-selected
        first_rot = ops.index(rot[0])
        last_rot = ops.index(rot[-1])
        prep = {q[2] for o in ops[:first_rot] if o.kind == "reset_x" for q in o.qubits if q[0] == "d" and q[1] == R}
        post = next((k for k, o in enumerate(ops) if o.kind == "postselect" and k > last_rot), None)
        synd = [o for o in ops[last_rot:post or len(ops)] if o.kind in ("measure", "measure_x") and o.qubits[0][0] == "a"]
        out.append(Finding(p.name, "the resource block starts in |+> on every qubit, and its checks are measured and "
                                   "post-selected after the rotations", len(prep) == code.n and post is not None and bool(synd),
                           f"{len(prep)} of {code.n} qubits reset in X; {len(synd)} check outcomes before `postselect`", p.line))
        # the teleport: logical cx data -> resource, the resource read in Z, a retry at twice the angle
        tele = next((o for o in ops[(post or 0):] if o.kind == "cx" and o.stack), None)
        call = tele.stack[-1][0] if tele else None
        cxs = [o for o in ops[(post or 0):] if o.kind == "cx" and o.qubits[0][1] == A and o.qubits[1][1] == R]
        cx_ok = len(cxs) == code.n and all(o.qubits[0][2] == o.qubits[1][2] for o in cxs)
        read = {q[2] for o in ops[(post or 0):] if o.kind == "measure" for q in o.qubits if q[0] == "d" and q[1] == R}
        retry = next((o for o in ops if o.kind == "retry"), None)
        retry_ok = bool(retry) and retry.arg[0] == p.name and abs(retry.arg[2][0] - 2 * theta0) < 1e-12 and retry.arg[1] == (A,)
        # R_Z(theta)|+> under cx(data -> resource) and a Z readout m: the data gets R_Z((-1)^m theta)
        psi = (0.6, 0.8j)
        res = (complex(math.cos(theta0 / 2), -math.sin(theta0 / 2)), complex(math.cos(theta0 / 2), math.sin(theta0 / 2)))
        ident = True
        for m_ in (0, 1):
            got = (psi[0] * res[m_], psi[1] * res[m_ ^ 1])          # amplitude of |d>|m> after cx: psi[d] res[m xor d]
            th = theta0 if m_ == 0 else -theta0
            want = (psi[0] * complex(math.cos(th / 2), -math.sin(th / 2)), psi[1] * complex(math.cos(th / 2), math.sin(th / 2)))
            ident &= abs(got[0] * want[1] - got[1] * want[0]) < 1e-12 and abs(abs(got[0]) - abs(want[0])) < 1e-12
        out.append(Finding(p.name, "the rotation is teleported onto the data: a transversal cx from the data to the resource, "
                                   "the resource read in Z; an odd row got -theta and is retried at 2 theta",
                           cx_ok and len(read) == code.n and retry_ok and ident,
                           f"cx on {len(cxs)} qubit pairs; {len(read)} resource qubits read; "
                           + (f"retry {retry.arg[0]}({retry.arg[2][0] / theta0:g} theta)" if retry else "no retry"),
                           retry.line if retry else p.line))
        self._cache[("star", p.name)] = {"M": M, "groups": len(groups)}
        return out

    # -- what the logical circuit may say ---------------------------------------------------
    def instructions(self) -> dict[str, dict]:
        """{name: {blocks, params, kind, gate, correct}}: the protocols of this file.  The logical
        instruction set is those that are not an `extraction`; `correct` names the extraction
        protocols that end an instruction."""
        out = {}
        for p in self.protocols.values():
            gate = p.implements[1] if p.implements[0] == "gate" else None
            order = p.implements[2] if p.implements[0] == "gate" else list(p.blocks)
            out[p.name] = {"blocks": len(p.blocks), "params": list(p.params), "kind": p.kind, "gate": gate,
                           "order": [p.blocks.index(b) for b in order], "line": p.line,
                           "correct": sorted({n for n, _, _ in self.correction(p.name)})}
        return out
