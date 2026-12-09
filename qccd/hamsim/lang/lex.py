"""What the logical-circuit and QEC-protocol languages share: tokens, and arithmetic.

Both are written like OpenQASM: `//` comments, statements ending in `;`, blocks in braces.  A
`LangError` carries the line and column of what it refuses, so a page can mark the place.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass

__all__ = ["LangError", "Tok", "lex", "Cursor", "expr", "evaluate", "show"]


class LangError(ValueError):
    def __init__(self, line: int, col: int, reason: str):
        super().__init__(f"line {line}, column {col}: {reason}")
        self.line, self.col, self.reason = line, col, reason


@dataclass(frozen=True)
class Tok:
    kind: str           # id | num | str | sym | end
    text: str
    line: int
    col: int


_TOKEN = re.compile(r"[ \t\r]+|//[^\n]*|(?P<num>\d+\.\d*(?:[eE][-+]?\d+)?|\.\d+(?:[eE][-+]?\d+)?|\d+(?:[eE][-+]?\d+)?)"
                    r"|(?P<id>[A-Za-z_][A-Za-z_0-9]*)|(?P<str>\"[^\"\n]*\")|(?P<sym>->|\.\.|[-+*/^%=;:,.(){}\[\]<>])")


def lex(text: str) -> list[Tok]:
    out, line, start, i = [], 1, 0, 0
    while i < len(text):
        if text[i] == "\n":
            line, i = line + 1, i + 1
            start = i
            continue
        m = _TOKEN.match(text, i)
        if not m:
            raise LangError(line, i - start + 1, f"unexpected character {text[i]!r}")
        if m.lastgroup:
            # a number followed by `..` is an integer and a range, not a float with a trailing dot
            t = m.group(0)
            if m.lastgroup == "num" and t.endswith(".") and text[m.end():m.end() + 1] == ".":
                t = t[:-1]
                out.append(Tok("num", t, line, i - start + 1))
                i += len(t)
                continue
            out.append(Tok(m.lastgroup, t, line, i - start + 1))
        i = m.end()
    out.append(Tok("end", "", line, i - start + 1))
    return out


class Cursor:
    """A reading position in a token list, with the errors a recursive-descent parser needs."""

    def __init__(self, toks: list[Tok]):
        self.t, self.i = toks, 0

    @property
    def cur(self) -> Tok:
        return self.t[self.i]

    def at(self, *texts: str) -> bool:
        return self.cur.kind not in ("end", "str") and self.cur.text in texts

    def take(self, text: str | None = None) -> Tok:
        tok = self.cur
        if text is not None and (tok.text != text or tok.kind in ("end", "str")):
            self.fail(tok, f"expected {text!r} here, not {tok.text or 'the end of the file'!r}")
        if tok.kind != "end":
            self.i += 1
        return tok

    def name(self, what: str = "a name") -> Tok:
        tok = self.cur
        if tok.kind != "id":
            self.fail(tok, f"expected {what} here, not {tok.text or 'the end of the file'!r}")
        self.i += 1
        return tok

    def fail(self, tok: Tok, reason: str):
        raise LangError(tok.line, tok.col, reason)


# --------------------------------------------------------------------------- arithmetic
#
# An expression is a nested tuple: ("num", v) | ("var", name, tok) | ("neg", e) |
# (op, a, b) for + - * / ^ % | ("call", name, [args], tok).  `evaluate` takes an environment.

def _root(x: float, k: float) -> float:
    """The real k-th root, keeping the sign for an odd k."""
    if x < 0:
        if int(k) != k or int(k) % 2 == 0:
            raise ValueError("an even root of a negative number")
        return -((-x) ** (1.0 / k))
    return x ** (1.0 / k)


FUNCS = {"sin": math.sin, "cos": math.cos, "tan": math.tan, "atan": math.atan, "sqrt": math.sqrt,
         "abs": abs, "root": _root}
CONSTS = {"pi": math.pi}


def expr(c: Cursor):
    left = _term(c)
    while c.at("+", "-"):
        op = c.take().text
        left = (op, left, _term(c))
    return left


def _term(c: Cursor):
    left = _unary(c)
    while c.at("*", "/", "%"):
        op = c.take().text
        left = (op, left, _unary(c))
    return left


def _unary(c: Cursor):
    if c.at("-"):
        c.take()
        return ("neg", _unary(c))
    if c.at("+"):
        c.take()
        return _unary(c)
    return _power(c)


def _power(c: Cursor):
    base = _atom(c)
    if c.at("^"):
        c.take()
        return ("^", base, _unary(c))
    return base


def _atom(c: Cursor):
    tok = c.cur
    if tok.kind == "num":
        c.take()
        return ("num", float(tok.text) if re.search(r"[.eE]", tok.text) else int(tok.text))
    if c.at("("):
        c.take()
        e = expr(c)
        c.take(")")
        return e
    if tok.kind == "id":
        c.take()
        if c.at("(") and tok.text in FUNCS:
            c.take()
            args = [expr(c)]
            while c.at(","):
                c.take()
                args.append(expr(c))
            c.take(")")
            return ("call", tok.text, args, tok)
        return ("var", tok.text, tok)
    c.fail(tok, f"expected a number or a name here, not {tok.text or 'the end of the file'!r}")


def evaluate(e, env: dict):
    k = e[0]
    if k == "num":
        return e[1]
    if k == "var":
        if e[1] in env:
            return env[e[1]]
        if e[1] in CONSTS:
            return CONSTS[e[1]]
        raise LangError(e[2].line, e[2].col, f"{e[1]} has no value here"
                        + (f" (known: {', '.join(sorted(k for k in env if isinstance(env[k], (int, float))))})" if env else ""))
    if k == "neg":
        return -evaluate(e[1], env)
    if k == "call":
        try:
            return FUNCS[e[1]](*[evaluate(a, env) for a in e[2]])
        except (ValueError, TypeError, ZeroDivisionError) as err:
            raise LangError(e[3].line, e[3].col, f"{e[1]}: {err}") from None
    a, b = evaluate(e[1], env), evaluate(e[2], env)
    try:
        if k == "+":
            return a + b
        if k == "-":
            return a - b
        if k == "*":
            return a * b
        if k == "/":
            return a / b
        if k == "%":
            return a % b
        if k == "^":
            return a ** b
    except ZeroDivisionError:
        raise ValueError("division by zero") from None
    raise ValueError(f"unknown operator {k}")


def show(v) -> str:
    """A number as a program writes it: whole numbers without a point, others to 12 digits."""
    if isinstance(v, int) or (isinstance(v, float) and v.is_integer() and abs(v) < 1e15):
        return str(int(v))
    return f"{v:.12g}"
