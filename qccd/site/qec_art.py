"""The QEC page's drawings: each code as the studies run it, and the pictograms of its pages.

A code's picture is computed, not sketched: the checks drawn are the checks of the circuit the
studies compile (`goals/goal3/codes/<code>_z/source.stim`, read here as text), or of the
repository's own constructor for the bivariate-bicycle code (`qccd.qec.experiments.bb_code`).  A
drawing that no longer matches its code does not get drawn: every reader below raises instead.

    stored(key)            one stored circuit: its data qubits, its checks and their supports
    art_surface(d)         the rotated surface code: faces are checks, the two logical strings
    art_colour(d)          the 6.6.6 colour code: three face colours, a face is an X and a Z check
    art_bb(name)           a bivariate-bicycle code: one X and one Z check with their six qubits
    art_hgp()              the hypergraph product code: the product layout, one check of each kind
    art_repetition(n)      the repetition code
    pic_*()                the small pictures of the layer strip and of the Research page's cards

Ions, traps, rails and junctions are drawn with the course diagrams' own marks
(`qccd.site.progress`), as the Break Crypto page's are.
"""
from __future__ import annotations

import html
import json
import math
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from ..gadget import gf2
from . import progress as pd

CODES = Path(__file__).resolve().parents[2] / "goals" / "goal3" / "codes"

INK, MUTED, LINE = "#182230", "#667085", "#d0d5dd"
#: a check's colour by its type, in every drawing
XC, ZC = "#2a78d6", "#e8890c"
#: the colour code's three face colours (the builder's r, g, b)
FACE = {"r": "#e5484d", "g": "#2f9e5b", "b": "#3b7ddd"}

e = html.escape


def _svg(body: str, w: int, h: int, cls: str, label: str) -> str:
    return (f'<svg class="{cls}" viewBox="0 0 {w} {h}" role="img" aria-label="{e(label, quote=True)}" '
            f'xmlns="http://www.w3.org/2000/svg">{body}</svg>')


def _t(x, y, s, size=8.5, c=MUTED, anchor="middle", weight=600, mono=False) -> str:
    return pd.text(x, y, s, size, c, anchor, weight, mono)


def _dot(x: float, y: float, r: float = 4.2, c: str = pd.DATA, ring: bool = False) -> str:
    """A data qubit: an ion, as the studio draws one."""
    if ring:
        return f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r:.1f}" fill="#fff" stroke="{c}" stroke-width="1.3"/>'
    return f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r:.1f}" fill="{c}" stroke="#fff" stroke-width="1.2"/>'


# --------------------------------------------------------------------------- a stored circuit

@dataclass(frozen=True)
class Stored:
    """One of the studies' circuits, as far as a drawing needs it."""
    key: str
    nkd: tuple[int, int, int]
    ions: int
    rounds: int
    gates2: int
    data: tuple[int, ...]                              # the data qubits' ids
    coords: dict                                       # id -> (x, y), where the circuit gives them
    checks: tuple[tuple[str, int, frozenset], ...]     # (X or Z, its ancilla, the data it acts on)

    def of(self, kind: str) -> list[tuple[int, frozenset]]:
        return [(a, s) for k, a, s in self.checks if k == kind]

    def mask(self, qubits) -> int:
        at = {q: i for i, q in enumerate(self.data)}
        return sum(1 << at[q] for q in qubits)

    def logical(self, qubits, kind: str) -> bool:
        """Whether a Pauli of type `kind` on `qubits` is a logical operator: it commutes with
        every check of the other type, and is no product of checks of its own."""
        other = "Z" if kind == "X" else "X"
        v = self.mask(qubits)
        if any(gf2.dot(v, self.mask(s)) for _, s in self.of(other)):
            return False
        return not gf2.in_span([self.mask(s) for _, s in self.of(kind)], v)


_MEASURE = {"M", "MX", "MY", "MZ", "MR", "MRX", "MRY", "MRZ"}
_LINE = re.compile(r"^\s*([A-Z_0-9]+)(?:\(([^)]*)\))?\s*(.*)$")


@lru_cache(maxsize=None)
def stored(key: str) -> Stored:
    """The Z-memory circuit of a study code, read as text.  The data qubits are the ones measured
    once (at the end); an ancilla's check is X where it is the control of its CNOTs and Z where it
    is their target or the gate is a CZ."""
    folder = CODES / f"{key}_z"
    meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    coords, measured, cx, cz = {}, {}, [], []
    for line in (folder / "source.stim").read_text(encoding="utf-8").splitlines():
        m = _LINE.match(line)
        if not m or not m.group(1):
            continue
        name, args, rest = m.group(1), m.group(2), m.group(3)
        if name == "QUBIT_COORDS":
            coords[int(rest)] = tuple(float(x) for x in args.split(","))
            continue
        if name in _MEASURE or name in ("CX", "CNOT", "CZ"):
            q = [int(x) for x in rest.split()]
            if name in _MEASURE:
                for x in q:
                    measured[x] = measured.get(x, 0) + 1
            else:
                (cz if name == "CZ" else cx).extend(zip(q[0::2], q[1::2]))
    data = tuple(sorted(q for q, n in measured.items() if n == 1))
    ancilla = {q for q, n in measured.items() if n > 1}
    if len(data) != meta["n_data"] or len(ancilla) != meta["n_ancilla"]:
        raise ValueError(f"{key}: {len(data)} data and {len(ancilla)} ancilla qubits read, not "
                         f"{meta['n_data']} and {meta['n_ancilla']}")
    xs, zs = {}, {}
    for c, t in cx:
        if c in ancilla and t not in ancilla:
            xs.setdefault(c, set()).add(t)
        elif t in ancilla and c not in ancilla:
            zs.setdefault(t, set()).add(c)
        else:
            raise ValueError(f"{key}: a CNOT between {c} and {t} is not a check's")
    for a, b in cz:
        a, b = (a, b) if a in ancilla else (b, a)
        if a not in ancilla or b in ancilla:
            raise ValueError(f"{key}: a CZ between {a} and {b} is not a check's")
        zs.setdefault(a, set()).add(b)
    checks = tuple([("X", a, frozenset(s)) for a, s in sorted(xs.items())]
                   + [("Z", a, frozenset(s)) for a, s in sorted(zs.items())])
    st = Stored(key=key, nkd=tuple(meta["nkd"]), ions=meta["ions"], rounds=meta["rounds"],
                gates2=meta["two_qubit_gates"], data=data, coords=coords, checks=checks)
    for _, sx in st.of("X"):                       # a CSS code: every X check meets every Z check evenly
        for _, sz in st.of("Z"):
            if len(sx & sz) % 2:
                raise ValueError(f"{key}: an X and a Z check read from the circuit do not commute")
    n, k, _ = st.nkd
    rank = gf2.rank(st.mask(s) for _, s in st.of("X")) + gf2.rank(st.mask(s) for _, s in st.of("Z"))
    if n != len(data) or n - rank != k:
        raise ValueError(f"{key}: the checks read give [[{len(data)},{len(data) - rank}]], not [[{n},{k}]]")
    return st


def facts(key: str) -> dict:
    """What a page says about a stored code, from its own record."""
    st = stored(key)
    n, k, d = st.nkd
    return {"key": key, "n": n, "k": k, "d": d, "nkd": f"[[{n},{k},{d}]]", "ions": st.ions, "rounds": st.rounds,
            "gates2": st.gates2, "x": len(st.of("X")), "z": len(st.of("Z")),
            "weight": max(len(s) for _, _, s in st.checks)}


# --------------------------------------------------------------------------- shapes

def _around(points, centre=None) -> list:
    """Points in order around their centre, for a polygon."""
    cx, cy = centre or (sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points))
    return sorted(points, key=lambda p: math.atan2(p[1] - cy, p[0] - cx))


def _poly(points, fill, opacity=.3, stroke="#fff", sw=1.2, centre=None) -> str:
    d = "M" + "L".join(f"{x:.1f} {y:.1f}" for x, y in _around(points, centre)) + "Z"
    return f'<path d="{d}" fill="{fill}" fill-opacity="{opacity}" stroke="{stroke}" stroke-width="{sw}" stroke-linejoin="round"/>'


def _bump(p, q, away, fill, opacity=.3) -> str:
    """A weight-two check on a boundary: a half disc over its two qubits, on the side away from
    the point `away`."""
    mx, my = (p[0] + q[0]) / 2, (p[1] + q[1]) / 2
    nx, ny = mx - away[0], my - away[1]
    dx, dy = q[0] - p[0], q[1] - p[1]
    r = math.hypot(dx, dy) / 2
    sweep = 1 if dx * ny - dy * nx < 0 else 0
    return (f'<path d="M{p[0]:.1f} {p[1]:.1f}A{r:.1f} {r:.1f} 0 0 {sweep} {q[0]:.1f} {q[1]:.1f}Z" fill="{fill}" '
            f'fill-opacity="{opacity}" stroke="#fff" stroke-width="1.2"/>')


def _swatch(x, y, c, label, opacity=.3) -> str:
    return (f'<rect x="{x}" y="{y - 8}" width="11" height="11" rx="2" fill="{c}" fill-opacity="{opacity}" stroke="{c}" '
            f'stroke-width="1"/>' + _t(x + 16, y + 1, label, 8.5, INK, "start", 600))


def _string(points, c, label="", at=(0, 0), anchor="start", w=9.0) -> str:
    """A logical operator: a band under the qubits it acts on, and its name where one is given."""
    d = "M" + "L".join(f"{x:.1f} {y:.1f}" for x, y in points)
    return (f'<path d="{d}" stroke="{c}" stroke-width="{w}" stroke-opacity=".45" fill="none" stroke-linecap="round" '
            f'stroke-linejoin="round"/>' + (_t(at[0], at[1], label, 8.5, c, anchor, 800) if label else ""))


# --------------------------------------------------------------------------- the surface code

def _surface(d: int, x0: float, y0: float, s: float, r: float = 4.2, strings: bool = True) -> tuple[str, Stored]:
    """The rotated surface code of distance `d`, its data at pitch `s` from (x0, y0)."""
    st = stored(f"surface{d}")
    if st.data != tuple(range(d * d)):
        raise ValueError(f"surface{d}: the data qubits are not numbered row by row")
    at = {q: (x0 + (q % d) * s, y0 + (q // d) * s) for q in st.data}
    mid = (x0 + (d - 1) * s / 2, y0 + (d - 1) * s / 2)
    g = []
    for kind, _, sup in st.checks:
        pts = [at[q] for q in sorted(sup)]
        c = XC if kind == "X" else ZC
        if len(pts) == 4:
            g.append(_poly(pts, c))
        elif len(pts) == 2:
            g.append(_bump(pts[0], pts[1], mid, c))
        else:
            raise ValueError(f"surface{d}: a check of weight {len(pts)}")
    if strings:
        inward = sorted(range(d), key=lambda i: abs(i - (d - 1) / 2))      # the middle line first
        rows = [[i * d + c_ for c_ in range(d)] for i in inward]
        cols = [[r_ * d + i for r_ in range(d)] for i in inward]
        zline = next((ln for ln in rows + cols if st.logical(ln, "Z")), None)
        xline = next((ln for ln in cols + rows if st.logical(ln, "X")), None)
        if zline is None or xline is None:
            raise ValueError(f"surface{d}: no row or column is a logical operator")
        g += [_string([at[q] for q in ln], c, w=min(9.0, s * .3)) for ln, c in ((zline, ZC), (xline, XC))]
    g += [_dot(x, y, r) for x, y in at.values()]
    return "".join(g), st


def art_surface(d: int = 5) -> str:
    s = 150 / (d - 1)
    m = s / 2 + 8                                    # room for the boundary checks' half discs
    body, st = _surface(d, m, m, s)
    n, k, _ = st.nkd
    lx, band = 150 + 2 * m + 12, lambda y, c: f'<path d="M{lx} {y}h11" stroke="{c}" stroke-width="7" stroke-opacity=".45" stroke-linecap="round"/>'
    legend = (_swatch(lx, 40, XC, "X check") + _swatch(lx, 58, ZC, "Z check")
              + _dot(lx + 5.5, 72.5, 4) + _t(lx + 16, 76, "data qubit", 8.5, INK, "start", 600)
              + band(90, ZC) + _t(lx + 16, 93, "logical Z", 8.5, INK, "start", 600)
              + band(107, XC) + _t(lx + 16, 110, "logical X", 8.5, INK, "start", 600)
              + _t(lx, 138, f"[[{n},{k},{d}]]", 10, INK, "start", 800, mono=True)
              + _t(lx, 151, f"{len(st.checks)} checks, each on", 8, anchor="start")
              + _t(lx, 161, "2 or 4 neighbours", 8, anchor="start"))
    return _svg(body + legend, round(lx + 100), round(150 + 2 * m), "qe-art",
                f"the rotated surface code of distance {d}: data qubits on a grid, X and Z checks on its faces")


# --------------------------------------------------------------------------- the colour code

def _colour(d: int, x0: float, y0: float, ux: float, r: float = 3.8, string: bool = True) -> tuple[str, Stored]:
    """The 6.6.6 colour code of distance `d` on its triangle; `ux` is the circuit's x unit in pixels."""
    st = stored(f"color{d}")
    uy = 2 * math.sqrt(3) * ux                      # a row of the circuit's lattice: a hexagon's half height
    top = max(y for _, y in st.coords.values())
    at = {q: (x0 + x * ux, y0 + (top - y) * uy) for q, (x, y) in st.coords.items()}
    zs, xs = dict(st.of("Z")), dict(st.of("X"))
    if zs != xs:
        raise ValueError(f"color{d}: a face's X check and Z check differ")
    colour = {a: "gbr"[int(st.coords[a][1]) % 3] for a in zs}
    for a, sa in zs.items():                        # faces that share an edge never share a colour
        for b, sb in zs.items():
            if a < b and len(sa & sb) >= 2 and colour[a] == colour[b]:
                raise ValueError(f"color{d}: two neighbouring faces are both {colour[a]}")
    g = [_poly([at[q] for q in sup], FACE[colour[a]], .34, centre=at[a]) for a, sup in zs.items()]
    if string:
        base = sorted((q for q in st.data if st.coords[q][1] == 0), key=lambda q: st.coords[q][0])
        if not (st.logical(base, "Z") and st.logical(base, "X")):
            raise ValueError(f"color{d}: the bottom side is not a logical operator")
        pts = [at[q] for q in base]
        g.append(_string(pts, INK, "logical X and logical Z", ((pts[0][0] + pts[-1][0]) / 2, pts[0][1] + 17), "middle"))
    g += [_dot(*at[q], r) for q in st.data]
    return "".join(g), st


def art_colour(d: int = 5) -> str:
    st = stored(f"color{d}")
    span = max(x for x, _ in st.coords.values())
    ux = 176 / span
    body, st = _colour(d, 18, 16, ux)
    n, k, _ = st.nkd
    faces = len(st.of("Z"))
    legend = ("".join(f'<rect x="{232 + 15 * i}" y="32" width="11" height="11" rx="2" fill="{c}" fill-opacity=".34" stroke="{c}"/>'
                      for i, c in enumerate(FACE.values()))
              + _t(232, 57, "a face is one X check", 8.5, INK, "start", 600)
              + _t(232, 68, "and one Z check", 8.5, INK, "start", 600)
              + _dot(237.5, 82.5, 4) + _t(248, 86, "data qubit", 8.5, INK, "start", 600)
              + _t(232, 114, f"[[{n},{k},{d}]]", 10, INK, "start", 800, mono=True)
              + _t(232, 127, f"{faces} faces, each on", 8, anchor="start")
              + _t(232, 137, "4 or 6 qubits", 8, anchor="start"))
    return _svg(body + legend, 330, 196, "qe-art",
                f"the 6.6.6 colour code of distance {d}: data qubits on the corners of three-coloured hexagons")


# --------------------------------------------------------------------------- bivariate bicycle

def art_bb(name: str = "bb72") -> str:
    """One X check and one Z check of a bivariate-bicycle code, each with the six data qubits it
    acts on.  A cell of the l x m torus holds an X check, a Z check and one data qubit of each block."""
    from ..gadget.codes import TUTORIAL_BB
    from ..qec.experiments import bb_code
    code = bb_code(name)
    l, m, a_text, b_text, (n, k, d) = TUTORIAL_BB[name]
    half = l * m
    if not code.valid() or code.n != n or code.k != k:
        raise ValueError(f"{name}: the constructor gives [[{code.n},{code.k}]], not [[{n},{k}]]")
    cs = min(168 / m, 168 / l)
    x0, y0 = 28, 22
    cell = lambda i: (x0 + (i % m) * cs, y0 + (i // m) * cs)          # noqa: E731
    X = lambda i: cell(i)                                            # noqa: E731
    L = lambda i: (cell(i)[0] + cs / 2, cell(i)[1])                   # noqa: E731
    R = lambda i: (cell(i)[0], cell(i)[1] + cs / 2)                   # noqa: E731
    Z = lambda i: (cell(i)[0] + cs / 2, cell(i)[1] + cs / 2)          # noqa: E731
    data = lambda q: L(q) if q < half else R(q - half)                # noqa: E731

    def reach(row_of, pos):
        """The check whose six qubits lie closest together on the page (no edge crosses the seam
        where the torus is cut), and its qubits."""
        best = None
        for i in range(half):
            sup = gf2.support(row_of[i])
            far = max(math.dist(pos(i), data(q)) for q in sup)
            if best is None or far < best[0]:
                best = (far, i, sup)
        return best[1], best[2]

    xi, xsup = reach(code.hx, X)
    zi, zsup = reach(code.hz, Z)
    for sup in (xsup, zsup):
        if len(sup) != 6 or sum(q < half for q in sup) != 3:
            raise ValueError(f"{name}: a check does not act on three qubits of each block")
    g = [f'<rect x="{x0 - cs * .3:.1f}" y="{y0 - cs * .3:.1f}" width="{m * cs + cs * .1:.1f}" height="{l * cs + cs * .1:.1f}" rx="6" '
         f'fill="#fbfaf7" stroke="{LINE}" stroke-dasharray="4 3"/>']
    lit = set(xsup) | set(zsup)
    for i in range(half):
        for pos, c in ((X(i), XC), (Z(i), ZC)):
            g.append(f'<rect x="{pos[0] - 2.6:.1f}" y="{pos[1] - 2.6:.1f}" width="5.2" height="5.2" rx="1" fill="{c}" opacity=".3"/>')
        for q in (i, i + half):
            if q not in lit:
                x, y = data(q)
                g.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="2.3" fill="{"#b6bcc8" if q < half else "#fff"}" stroke="#b6bcc8" stroke-width="1"/>')
    for i, sup, pos, c in ((xi, xsup, X, XC), (zi, zsup, Z, ZC)):
        px, py = pos(i)
        g += [f'<path d="M{px:.1f} {py:.1f}L{data(q)[0]:.1f} {data(q)[1]:.1f}" stroke="{c}" stroke-width="1.7" stroke-linecap="round"/>'
              for q in sup]
    for q in sorted(lit):
        g.append(_dot(*data(q), 4, ring=q >= half))
    for i, pos, c, word in ((xi, X, XC, "X"), (zi, Z, ZC, "Z")):
        px, py = pos(i)
        g.append(f'<rect x="{px - 6:.1f}" y="{py - 6:.1f}" width="12" height="12" rx="2.2" fill="{c}" stroke="#fff" stroke-width="1.3"/>'
                 + _t(px, py + 3, word, 8, "#fff", weight=800))
    lx = x0 + m * cs + 16
    legend = (f'<rect x="{lx}" y="32" width="11" height="11" rx="2" fill="{XC}"/>' + _t(lx + 16, 41, "X check", 8.5, INK, "start", 600)
              + f'<rect x="{lx}" y="50" width="11" height="11" rx="2" fill="{ZC}"/>' + _t(lx + 16, 59, "Z check", 8.5, INK, "start", 600)
              + _dot(lx + 5.5, 73.5, 4) + _t(lx + 16, 77, "data, block L", 8.5, INK, "start", 600)
              + _dot(lx + 5.5, 90.5, 4, ring=True) + _t(lx + 16, 94, "data, block R", 8.5, INK, "start", 600)
              + _t(lx, 122, f"[[{n},{k},{d}]]", 10, INK, "start", 800, mono=True)
              + _t(lx, 135, f"{l} × {m} cells on a torus", 8, anchor="start")
              + _t(lx, 145, f"{2 * half} checks, each on", 8, anchor="start")
              + _t(lx, 155, "3 + 3 qubits", 8, anchor="start"))
    return _svg("".join(g) + legend, 330, 208, "qe-art",
                f"the bivariate-bicycle code {name}: one X check and one Z check, each joined to its six data qubits")


# --------------------------------------------------------------------------- hypergraph product

def _hgp_layout(st: Stored) -> dict:
    """Where the product structure puts every qubit and check of the stored hypergraph-product
    code.  The data are an n x n block (bit x bit) and an r x r block (check x check); a check of
    one type acts on part of one column of the first and one row of the second, a check of the
    other type on part of one row of the first and one column of the second."""
    total = len(st.data)
    n = next((n for n in range(2, 40) if 0 < total - n * n < n * n and math.isqrt(total - n * n) ** 2 == total - n * n
              and len(st.checks) == 2 * n * math.isqrt(total - n * n)), None)
    if n is None or st.data != tuple(range(total)):
        raise ValueError(f"{st.key}: not a square hypergraph product")
    r = math.isqrt(total - n * n)
    first = lambda q: divmod(q, n)                    # noqa: E731  (row, column) in the big block
    second = lambda q: divmod(q - n * n, r)           # noqa: E731

    def place(sup, by_col: bool):
        big = [first(q) for q in sup if q < n * n]
        small = [second(q) for q in sup if q >= n * n]
        line = {(c if by_col else rr) for rr, c in big}
        cross = {(rr if by_col else c) for rr, c in small}
        if len(line) != 1 or len(cross) != 1:
            return None
        return cross.pop(), line.pop()                # (its index among the r, its index among the n)

    out = None
    for x_by_col in (True, False):
        xs = {a: place(s, x_by_col) for a, s in st.of("X")}
        zs = {a: place(s, not x_by_col) for a, s in st.of("Z")}
        if None not in xs.values() and None not in zs.values() and len(set(xs.values())) == len(xs) == n * r \
                and len(set(zs.values())) == len(zs):
            out = {"n": n, "r": r, "below": "X" if x_by_col else "Z", "X": xs, "Z": zs}
            break
    if out is None:
        raise ValueError(f"{st.key}: its checks are not those of a hypergraph product in the stored numbering")
    return out


def art_hgp(key: str = "hgp58") -> str:
    st = stored(key)
    lay = _hgp_layout(st)
    n, r = lay["n"], lay["r"]
    c = 18.0
    x0, y0, gap = 24, 22, 12
    bx, by = x0 + n * c + gap, y0 + n * c + gap        # the small block's corner
    big = lambda q: (x0 + (q % n) * c + c / 2, y0 + (q // n) * c + c / 2)                          # noqa: E731
    small = lambda q: (bx + ((q - n * n) % r) * c + c / 2, by + ((q - n * n) // r) * c + c / 2)    # noqa: E731
    data = lambda q: big(q) if q < n * n else small(q)                                             # noqa: E731

    def check(kind: str, a: int) -> tuple[float, float]:
        k, j = lay[kind][a]
        if kind == lay["below"]:                       # under the big block: row k of the r, column j of the n
            return x0 + j * c + c / 2, by + k * c + c / 2
        return bx + k * c + c / 2, y0 + j * c + c / 2  # beside it: row j of the n, column k of the r

    g = []
    for x, y, w, h, fill in ((x0, y0, n * c, n * c, "#f3f4f7"), (bx, by, r * c, r * c, "#f3f4f7")):
        g.append(f'<rect x="{x - 3}" y="{y - 3}" width="{w + 6}" height="{h + 6}" rx="6" fill="{fill}"/>')
    pick = {}
    for kind in ("X", "Z"):                            # the check of each kind nearest the middle of its strip
        sups = dict(st.of(kind))
        pick[kind] = min(sups, key=lambda a: (abs(lay[kind][a][1] - (n - 1) / 2) + abs(lay[kind][a][0] - (r - 1) / 2), a))
    lit = set().union(*(dict(st.of(k))[pick[k]] for k in ("X", "Z")))
    for kind, colour in (("X", XC), ("Z", ZC)):
        for a, _ in st.of(kind):
            x, y = check(kind, a)
            on = a == pick[kind]
            if not on:
                g.append(f'<rect x="{x - 3.4:.1f}" y="{y - 3.4:.1f}" width="6.8" height="6.8" rx="1.3" fill="{colour}" opacity=".3"/>')
    for q in st.data:
        if q not in lit:
            x, y = data(q)
            g.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="2.4" fill="#b6bcc8"/>')
    for kind, colour in (("X", XC), ("Z", ZC)):
        x, y = check(kind, pick[kind])
        for q in sorted(dict(st.of(kind))[pick[kind]]):
            qx, qy = data(q)
            g.append(f'<path d="M{x:.1f} {y:.1f}L{qx:.1f} {qy:.1f}" stroke="{colour}" stroke-width="1.5" stroke-opacity=".75" stroke-linecap="round"/>')
    g += [_dot(*data(q), 3.8) for q in sorted(lit)]
    for kind, colour in (("X", XC), ("Z", ZC)):
        x, y = check(kind, pick[kind])
        g.append(f'<rect x="{x - 6:.1f}" y="{y - 6:.1f}" width="12" height="12" rx="2.2" fill="{colour}" stroke="#fff" stroke-width="1.3"/>'
                 + _t(x, y + 3, kind, 8, "#fff", weight=800))
    below, beside = lay["below"], ("Z" if lay["below"] == "X" else "X")
    g += [_t(x0 + n * c / 2, y0 - 8, f"{n} × {n} data qubits", 8, INK, weight=700),
          _t(bx + r * c / 2, by + r * c + 13, f"{r} × {r} data", 8, INK, weight=700),
          _t(x0 + n * c / 2, by + r * c + 13, f"{n * r} {below} checks", 8, XC if below == "X" else ZC, weight=700),
          _t(bx + r * c / 2, y0 - 8, f"{n * r} {beside} checks", 8, XC if beside == "X" else ZC, weight=700)]
    nn, k, d = st.nkd
    lx = bx + r * c + 18
    weights = sorted({len(s) for _, _, s in st.checks})
    legend = (_t(lx, 44, f"[[{nn},{k},{d}]]", 10, INK, "start", 800, mono=True)
              + _t(lx, 58, "the product of the", 8, anchor="start") + _t(lx, 68, f"[{n},{n - r},3] Hamming", 8, anchor="start")
              + _t(lx, 78, "code with itself", 8, anchor="start")
              + _t(lx, 98, f"a check acts on {weights[0]} to", 8, anchor="start")
              + _t(lx, 108, f"{weights[-1]} qubits: part of a", 8, anchor="start")
              + _t(lx, 118, "line of one block and", 8, anchor="start") + _t(lx, 128, "of a line of the other", 8, anchor="start"))
    return _svg("".join(g) + legend, 330, 232, "qe-art",
                "the hypergraph product code: two blocks of data qubits, and one X check and one Z check with the qubits each acts on")


# --------------------------------------------------------------------------- the repetition code

def art_repetition(n: int = 5) -> str:
    """The repetition code of `n` qubits: a line of data, a ZZ check between each pair."""
    from ..qec.experiments import repetition_code
    code = repetition_code(n)
    sups = [gf2.support(row) for row in code.hz]
    if code.n != n or code.hx or any(len(s) != 2 or s[1] - s[0] != 1 for s in sups):
        raise ValueError(f"the repetition code of {n} qubits is not a line of neighbouring ZZ checks")
    s, x0, y = 180 / (n - 1), 28, 44
    g = [f'<path d="M{x0} {y}H{x0 + (n - 1) * s:.1f}" stroke="{LINE}" stroke-width="2"/>']
    for a, b in sups:
        mx = x0 + (a + b) * s / 2
        g.append(f'<rect x="{mx - 7:.1f}" y="{y - 7}" width="14" height="14" rx="2.5" fill="{ZC}" fill-opacity=".3" stroke="{ZC}"/>'
                 + _t(mx, y + 3, "ZZ", 6.5, "#8a5200", weight=800))
    g += [_dot(x0 + i * s, y, 5) for i in range(n)]
    g += [_t(232, 36, f"{n} qubits", 10, INK, "start", 800, mono=True),
          _t(232, 49, f"{len(sups)} checks, each on", 8, anchor="start"), _t(232, 59, "2 neighbours", 8, anchor="start")]
    return _svg("".join(g), 330, 74, "qe-art", f"the repetition code of {n} qubits: a line of data qubits with a ZZ check between neighbours")


# --------------------------------------------------------------------------- pictograms

def _pic(body: str, label: str, w=120, h=80) -> str:
    return _svg(body, w, h, "qe-pic", label)


def pic_code(d: int = 3) -> str:
    body, _ = _surface(d, 36, 16, 48 / (d - 1), r=3.4, strings=False)
    return _pic(body, f"the rotated surface code of distance {d}")


def pic_circuit() -> str:
    """One check of a syndrome round: an ancilla, four CNOTs, a readout."""
    ys, g = (10, 24, 40, 56, 70), []
    for i, y in enumerate(ys):
        g.append(f'<path d="M6 {y}H114" stroke="{pd.CHK if i == 2 else INK}" stroke-width="{1.6 if i == 2 else 1.2}"/>')
    for x, y in ((26, 10), (44, 24), (62, 56), (80, 70)):
        g.append(f'<path d="M{x} {min(y, 40)}V{max(y, 40)}" stroke="{INK}" stroke-width="1.3"/>'
                 f'<circle cx="{x}" cy="40" r="2.6" fill="{INK}"/>'
                 f'<circle cx="{x}" cy="{y}" r="5" fill="#fff" stroke="{INK}" stroke-width="1.3"/>'
                 f'<path d="M{x - 5} {y}h10M{x} {y - 5}v10" stroke="{INK}" stroke-width="1.3"/>')
    g.append(f'<rect x="93" y="32" width="17" height="16" rx="3" fill="{pd.MEAS}"/>'
             f'<path d="M96.5 44a5 5 0 0 1 10 0M101.5 44l3.6-6" stroke="#fff" stroke-width="1.3" fill="none" stroke-linecap="round"/>')
    return _pic("".join(g), "one check of a syndrome round: four CNOTs onto an ancilla, then a readout")


def pic_machine() -> str:
    """A QCCD machine: a loop of rail, traps along it, junctions where a spur leaves."""
    g = (pd.curve("M24 22H96A18 18 0 0 1 96 58H24A18 18 0 0 1 24 22Z")
         + pd.rail(60, 22, 60, 6) + pd.rail(60, 58, 60, 74)
         + pd.junction(60, 22) + pd.junction(60, 58)
         + pd.site(34, 22, "trap", 2) + pd.site(88, 22, "trap", 2) + pd.site(34, 58, "trap", 2) + pd.site(88, 58, "trap", 2)
         + pd.site(60, 6, "load", 1) + pd.site(60, 74, "load", 1)
         + pd.ion(29.5, 22, pd.D0) + pd.ion(38.5, 22, pd.D1) + pd.ion(83.5, 58, pd.D2) + pd.ion(92.5, 58, pd.CHK))
    return _pic(g, "a QCCD machine: traps on a loop of rail, junctions where rails meet")


def pic_program() -> str:
    """The compiled program: an ion carried between traps, two gated under a beam."""
    g = (pd.rail(8, 46, 112, 46) + pd.site(28, 46, "trap", 2) + pd.site(92, 46, "trap", 2)
         + pd.beam(28, 12, 38) + pd.ion(23.5, 46, pd.D0) + pd.ion(32.5, 46, pd.CHK) + pd.ion(96.5, 46, pd.D2)
         + f'<ellipse cx="60" cy="46" rx="9" ry="6.5" fill="{pd.ARROW}" opacity=".18"/>' + pd.ion(60, 46, pd.D1)
         + f'<path d="M50 30h20m-5-4l5 4-5 4" stroke="{pd.ARROW}" stroke-width="1.9" fill="none" stroke-linecap="round" stroke-linejoin="round"/>'
         + _t(60, 70, "split · move · merge · gate", 7.5))
    return _pic(g, "the compiled program: ions shuttled between traps and gated under a laser")


def pic_noise() -> str:
    """What the error model charges: a gate, an idle ion losing phase, an ion heated by transport."""
    wave = "M52 40" + "".join(f"q3 {(-7 if i % 2 == 0 else 7)} 6 0" for i in range(4))
    g = (pd.rail(8, 40, 112, 40)
         + pd.beam(24, 10, 32) + pd.ion(19.5, 40, pd.D0) + pd.ion(28.5, 40, pd.D1)
         + f'<path d="{wave}" stroke="{pd.CHK}" stroke-width="1.6" fill="none" stroke-linecap="round"/>' + pd.ion(64, 40, pd.D2)
         + pd.ion(98, 40, pd.DATA, hot=True)
         + _t(24, 62, "gate", 8, INK, weight=700) + _t(64, 62, "idle", 8, INK, weight=700) + _t(98, 62, "heat", 8, INK, weight=700)
         + _t(60, 75, "every operation its own error", 7.5))
    return _pic(g, "the error model: gate errors, idle dephasing, and heating from transport")


def pic_ler(values=(0.6, 0.38, 0.5, 0.2, 0.3)) -> str:
    """The result: a logical error rate for each machine, with its interval."""
    g = [f'<path d="M14 8V66H112" stroke="{LINE}" stroke-width="1.3" fill="none"/>']
    best = min(range(len(values)), key=lambda i: values[i])
    for i, v in enumerate(values):
        x, y = 30 + i * 18, 62 - v * 80
        c = pd.GOOD if i == best else "#98a2b3"
        g.append(f'<path d="M{x} {y - 7:.1f}V{y + 7:.1f}" stroke="{c}" stroke-width="1.4"/>'
                 f'<circle cx="{x}" cy="{y:.1f}" r="{4.2 if i == best else 3.2}" fill="{c}" stroke="#fff" stroke-width="1.1"/>')
    g.append(_t(63, 77, "one point a machine", 7.5))
    return _pic("".join(g), "the logical error rate per round of each machine, with its interval")


def pic_memory() -> str:
    """A memory: the same patch, round after round."""
    g = []
    for i in range(3):
        body, _ = _surface(3, 13 + i * 37, 22, 10, r=2.2, strings=False)
        g.append(body)
        if i:
            x = 13 + i * 37 - 13
            g.append(f'<path d="M{x - 5} 32h8m-3-3l3 3-3 3" stroke="{pd.ARROW}" stroke-width="1.6" fill="none" stroke-linecap="round" stroke-linejoin="round"/>')
    g.append(_t(60, 68, "round after round", 7.5))
    return _pic("".join(g), "a quantum memory: the same code block, one syndrome round after another")


def pic_logic() -> str:
    """A logical operation between two blocks: lattice surgery merges two patches along a seam."""
    a, _ = _surface(3, 12, 22, 17, r=2.9, strings=False)
    b, _ = _surface(3, 74, 22, 17, r=2.9, strings=False)
    seam = (f'<rect x="52" y="18" width="16" height="42" rx="3" fill="{pd.GATE}" fill-opacity=".16" stroke="{pd.GATE}" stroke-dasharray="3 2"/>'
            + "".join(pd.ion(60, 22 + i * 17, pd.GATE) for i in range(3))
            + _t(60, 73, "merge", 7.5, pd.GATE, weight=800))
    return _pic(a + b + seam, "a logical operation: two code blocks merged along a seam by lattice surgery")


def pic_hamsim() -> str:
    """Hamiltonian simulation: spins on a ring, coupled to their neighbours, and the circuit of one step."""
    cx, cy, rad, k = 30, 40, 20, 6
    pts = [(cx + rad * math.cos(2 * math.pi * i / k - math.pi / 2), cy + rad * math.sin(2 * math.pi * i / k - math.pi / 2)) for i in range(k)]
    ring = "".join(f'<path d="M{pts[i][0]:.1f} {pts[i][1]:.1f}L{pts[(i + 1) % k][0]:.1f} {pts[(i + 1) % k][1]:.1f}" stroke="{pd.GATE}" stroke-width="2"/>'
                   for i in range(k))
    spins = "".join(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4.4" fill="{pd.NAVY}" stroke="#fff" stroke-width="1.2"/>' for x, y in pts)
    ys = (22, 34, 46, 58)
    wires = "".join(f'<path d="M62 {y}H116" stroke="{INK}" stroke-width="1.1"/>' for y in ys)
    boxes = "".join(f'<rect x="{x}" y="{y0 - 5}" width="11" height="{y1 - y0 + 10}" rx="2.5" fill="{c}"/>'
                    for x, y0, y1, c in ((66, 22, 34, pd.GATE), (66, 46, 58, pd.GATE), (81, 34, 46, pd.GATE),
                                         (96, 22, 34, "#98a2b3"), (96, 46, 58, "#98a2b3")))
    return _pic(ring + spins + wires + boxes + _t(89, 74, "one Trotter step", 7.5),
                "a ring of coupled spins and the circuit of one Trotter step")


def pic_distributed() -> str:
    """Two QCCD machines joined by an optical link that makes a Bell pair between them."""
    g = (pd.rail(6, 30, 44, 30) + pd.rail(76, 30, 114, 30)
         + pd.site(26, 30, "trap", 2) + pd.site(94, 30, "trap", 2)
         + pd.ion(21.5, 30, pd.D0) + pd.ion(30.5, 30, pd.CHK) + pd.ion(89.5, 30, pd.CHK) + pd.ion(98.5, 30, pd.D2)
         + f'<path d="M30.5 36Q60 66 89.5 36" stroke="{pd.CHK}" stroke-width="1.8" fill="none" stroke-dasharray="4 3" stroke-linecap="round"/>'
         + _t(60, 66, "Bell pair", 8, pd.CHK, weight=800)
         + f'<rect x="4" y="12" width="44" height="34" rx="7" fill="none" stroke="{LINE}" stroke-dasharray="3 3"/>'
         + f'<rect x="72" y="12" width="44" height="34" rx="7" fill="none" stroke="{LINE}" stroke-dasharray="3 3"/>'
         + _t(26, 9, "machine A", 7) + _t(94, 9, "machine B", 7))
    return _pic(g, "two QCCD machines sharing a Bell pair over an optical link")


def pic_architecture() -> str:
    """A floorplan: places joined by roads through junctions, over a control floor."""
    def place(x, y, c):
        return (f'<rect x="{x - 15}" y="{y - 9}" width="30" height="18" rx="5" fill="{c}" fill-opacity=".16" stroke="{c}" stroke-width="1.4"/>'
                + pd.ion(x - 5, y, c) + pd.ion(x + 5, y, c))
    g = (pd.rail(8, 40, 112, 40) + pd.rail(25, 22, 25, 40) + pd.rail(60, 22, 60, 40) + pd.rail(95, 22, 95, 40)
         + "".join(f'<path d="M{x} 44V60" stroke="{pd.NAVY}" stroke-width="1.2" stroke-dasharray="2.5 2.5" opacity=".7"/>' for x in (25, 60, 95))
         + pd.junction(25, 40) + pd.junction(60, 40) + pd.junction(95, 40)
         + place(25, 14, pd.D0) + place(60, 14, pd.D1) + place(95, 14, pd.D2)
         + f'<rect x="8" y="60" width="104" height="13" rx="4" fill="{pd.NAVY}" fill-opacity=".1" stroke="{pd.NAVY}" stroke-width="1.2"/>'
         + _t(60, 69.4, "control floor", 7, pd.NAVY, weight=700))
    return _pic(g, "a floorplan: places joined by roads through junctions, over a control floor")


def pic_crypto() -> str:
    """A public key: one long number, two secret factors."""
    ticks = "".join(f'<path d="M{x} 14v16" stroke="#fff" stroke-width="1" opacity=".5"/>' for x in range(14, 112, 7))
    return _pic(
        f'<rect x="6" y="14" width="108" height="16" rx="4" fill="{pd.NAVY}"/>{ticks}'
        f'<path d="M32 34v10m-4-4l4 5 4-5M88 34v10m-4-4l4 5 4-5" stroke="{MUTED}" stroke-width="1.6" fill="none" stroke-linecap="round" stroke-linejoin="round"/>'
        f'<rect x="6" y="50" width="50" height="20" rx="5" fill="#fff" stroke="{pd.D0}" stroke-width="2" stroke-dasharray="4 2.6"/>'
        f'<rect x="64" y="50" width="50" height="20" rx="5" fill="#fff" stroke="{pd.ARROW}" stroke-width="2" stroke-dasharray="4 2.6"/>'
        + _t(31, 64.4, "p = ?", 11.5, pd.D0, weight=800) + _t(89, 64.4, "q = ?", 11.5, pd.ARROW, weight=800),
        "a public key is the product of two secret primes")
