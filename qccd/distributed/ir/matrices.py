"""The gates as matrices, and their angles, in plain Python: a design page reads angles in the browser."""
from __future__ import annotations

import ast
import cmath
import math
import operator

__all__ = ["angle", "matrix"]

_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.USub: operator.neg, ast.UAdd: operator.pos}


def angle(text: str) -> float:
    def value(n):
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.Name) and n.id == "pi":
            return math.pi
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](value(n.left), value(n.right))
        if isinstance(n, ast.UnaryOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](value(n.operand))
        raise ValueError(f"`{text}` is not an angle")
    try:
        return float(value(ast.parse(text, mode="eval").body))
    except (SyntaxError, ZeroDivisionError):
        raise ValueError(f"`{text}` is not an angle") from None


def _u(theta, phi, lam):
    c, s = math.cos(theta / 2), math.sin(theta / 2)
    return [[c, -cmath.exp(1j * lam) * s], [cmath.exp(1j * phi) * s, cmath.exp(1j * (phi + lam)) * c]]


_FIXED = {"id": _u(0, 0, 0), "x": _u(math.pi, 0, math.pi), "y": _u(math.pi, math.pi / 2, math.pi / 2),
          "h": _u(math.pi / 2, 0, math.pi), "z": _u(0, 0, math.pi), "s": _u(0, 0, math.pi / 2),
          "sdg": _u(0, 0, -math.pi / 2), "t": _u(0, 0, math.pi / 4), "tdg": _u(0, 0, -math.pi / 4),
          "sx": _u(math.pi / 2, -math.pi / 2, math.pi / 2), "sxdg": _u(math.pi / 2, math.pi / 2, -math.pi / 2)}


def _one(name, a):
    if name in _FIXED:
        return _FIXED[name]
    if name == "rz":
        return [[cmath.exp(-0.5j * a[0]), 0], [0, cmath.exp(0.5j * a[0])]]
    return {"rx": lambda: _u(a[0], -math.pi / 2, math.pi / 2), "ry": lambda: _u(a[0], 0, 0),
            "p": lambda: _u(0, 0, a[0]), "u1": lambda: _u(0, 0, a[0]), "u2": lambda: _u(math.pi / 2, *a),
            "u3": lambda: _u(*a), "u": lambda: _u(*a)}[name]()


def matrix(label: str) -> list[list[complex]]:
    """The gate on its operands, the first one the most significant bit."""
    name, _, params = label.partition("(")
    a = [angle(x) for x in params[:-1].split(",")] if params else []
    if name == "rzz":
        p, m = cmath.exp(-0.5j * a[0]), cmath.exp(0.5j * a[0])
        return [[x if i == j else 0 for j in range(4)] for i, x in enumerate((p, m, m, p))]
    controls, inner = {"cu1": (1, "p"), "ccx": (2, "x")}.get(name, (1, name[1:]) if name[0] == "c" else (0, name))
    u, n = _one(inner, a), 2 << controls
    return [[u[i - n + 2][j - n + 2] if i >= n - 2 and j >= n - 2 else complex(i == j) for j in range(n)]
            for i in range(n)]
