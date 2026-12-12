"""The Break Crypto page's drawings.  Machines, traps and ions are drawn with the course diagrams'
own marks (`qccd.site.progress`: pink rails, capsule traps with a ring per slot, gold-edged square
junctions, white-outlined ions), so a picture here reads like the studio.

    steps(cat)        the co-design stack of one attack, key to ions: six cards, each a small diagram
    chart(points)     every row that has both a time and a qubit count, time against qubits
    scheme_art(id)    the scheme's hard problem, drawn
"""
from __future__ import annotations

import html
import math

from ..site import progress as pd
from . import catalogue as cg

INK, MUTED, LINE = "#182230", "#667085", "#d0d5dd"
BLUE, ORANGE, AQUA, GREY = "#257de0", "#f47230", "#00b894", "#8a8985"
#: a scheme's colour wherever its rows are plotted: fixed to the scheme, never to a rank
SCHEME_HEX = {"rsa": BLUE, "bitcoin": ORANGE, "ecc": AQUA}
MERGE, PREP, READ, MAGIC = "#2e6fd8", "#12a150", "#e08a00", "#c2185b"

e = html.escape


def _svg(body: str, w=120, h=80, cls="bc-pic", label="") -> str:
    return (f'<svg class="{cls}" viewBox="0 0 {w} {h}" role="img" aria-label="{e(label, quote=True)}" '
            f'xmlns="http://www.w3.org/2000/svg">{body}</svg>')


def _t(x, y, s, size=7.5, c=MUTED, anchor="middle", weight=600, mono=False) -> str:
    return pd.text(x, y, s, size, c, anchor, weight, mono)


# --------------------------------------------------------------------------- the six pictograms

def pic_key() -> str:
    """N = p × q: one long public number, two secret halves."""
    ticks = "".join(f'<path d="M{x} 10v16" stroke="#fff" stroke-width="1" opacity=".5"/>' for x in range(14, 112, 7))
    return _svg(
        f'<rect x="6" y="10" width="108" height="16" rx="4" fill="{pd.NAVY}"/>{ticks}'
        + f'<path d="M32 30v12m-4-4.5l4 5 4-5M88 30v12m-4-4.5l4 5 4-5" stroke="{MUTED}" stroke-width="1.6" fill="none" stroke-linecap="round" stroke-linejoin="round"/>'
        + f'<rect x="6" y="48" width="50" height="20" rx="5" fill="#fff" stroke="{BLUE}" stroke-width="2" stroke-dasharray="4 2.6"/>'
        + f'<rect x="64" y="48" width="50" height="20" rx="5" fill="#fff" stroke="{ORANGE}" stroke-width="2" stroke-dasharray="4 2.6"/>'
        + _t(31, 62.4, "p = ?", 11.5, BLUE, weight=800) + _t(89, 62.4, "q = ?", 11.5, ORANGE, weight=800),
        label="the public modulus N is the product of two secret primes p and q")


def pic_algorithm() -> str:
    """Period finding, on the example every textbook uses: 7^x mod 15 = 1, 7, 4, 13, 1, 7, 4, 13 ..."""
    vals = [1, 7, 4, 13] * 3
    bars = "".join(f'<rect x="{9 + 8.7 * i:.1f}" y="{54 - v * 3.5:.1f}" width="5.6" height="{v * 3.5:.1f}" rx="1.4" '
                   f'fill="{BLUE if i < 4 else "#a9c8f0"}"/>' for i, v in enumerate(vals))
    return _svg(
        bars + f'<path d="M6 55.5H114" stroke="{LINE}" stroke-width="1.2"/>'
        + f'<path d="M9 60v4h31.7v-4" stroke="{pd.ARROW}" stroke-width="1.8" fill="none" stroke-linejoin="round"/>'
        + _t(24.8, 76, "period", 10.5, pd.ARROW, weight=800),
        label="Shor's algorithm finds the period of a modular exponential")


def pic_program() -> str:
    """The logical program: wires, lattice-surgery merges across them, magic states, readouts."""
    ys = (12, 30, 48, 66)
    wires = "".join(f'<path d="M4 {y}H116" stroke="{INK}" stroke-width="1.3"/>' for y in ys)

    def box(x, y0, y1, c):
        return f'<rect x="{x}" y="{y0 - 7}" width="15" height="{y1 - y0 + 14}" rx="3" fill="{c}"/>'
    return _svg(
        wires + box(10, 12, 30, MERGE) + box(32, 30, 66, MERGE) + box(54, 12, 12, MAGIC)
        + box(54, 48, 66, MERGE) + box(76, 12, 48, MERGE) + box(98, 66, 66, READ) + box(98, 30, 30, PREP),
        label="the logical program: merges, magic states and readouts on logical wires")


def pic_code() -> str:
    """A surface-code patch: data ions on a grid, X and Z checks alternating between them."""
    n, s, x0, y0 = 5, 15, 30, 10
    faces = "".join(
        f'<rect x="{x0 + i * s}" y="{y0 + j * s}" width="{s}" height="{s}" fill="{pd.CHK if (i + j) % 2 else pd.BAD}" opacity=".24"/>'
        for i in range(n - 1) for j in range(n - 1))
    dots = "".join(f'<circle cx="{x0 + i * s}" cy="{y0 + j * s}" r="3" fill="{pd.DATA}" stroke="#fff" stroke-width="1"/>'
                   for i in range(n) for j in range(n))
    return _svg(faces + f'<path d="M{x0 - 9} {y0 + 2 * s}H{x0 + 4 * s + 9}" stroke="{pd.BAD}" stroke-width="2.2" opacity=".8" stroke-linecap="round"/>'
                + dots, label="a surface-code patch holds one logical qubit")


def pic_machine() -> str:
    """The machine: tiles on a grid of rails, a junction where rails meet."""
    xs, ys = (10, 43, 77, 110), (8, 40, 72)
    rails = ("".join(pd.rail(xs[0], y, xs[-1], y) for y in ys) + "".join(pd.rail(x, ys[0], x, ys[-1]) for x in xs))
    junctions = "".join(f'<rect x="{x - 4}" y="{y - 4}" width="8" height="8" rx="1.2" fill="#fff" stroke="#e8b84b" stroke-width="1.8"/>'
                        for x in xs for y in ys)
    tiles = "".join(
        f'<rect x="{xs[i] + 8}" y="{ys[j] + 8}" width="{xs[i + 1] - xs[i] - 16}" height="16" rx="4" fill="{f}" stroke="{s}" stroke-width="1.4"/>'
        for (i, j), (f, s) in {(0, 0): ("#dbe7fb", MERGE), (1, 0): ("#dbe7fb", MERGE), (2, 0): ("#fbe3ee", MAGIC),
                               (0, 1): ("#eef2f6", "#98a2b3"), (1, 1): ("#dbe7fb", MERGE), (2, 1): ("#fbe3ee", MAGIC)}.items())
    return _svg(rails + junctions + tiles, label="the machine: tiles of traps joined by rails and junctions")


def pic_ions() -> str:
    """Ions: two at rest in a trap under a laser, one carried along the rail to the next trap."""
    g = (pd.rail(6, 34, 90, 34) + pd.site(22, 34, "trap", 2) + pd.site(76, 34, "trap", 2)
         + pd.ion(17.5, 34, pd.D0) + pd.ion(26.5, 34, pd.D1) + pd.ion(80.5, 34, pd.D2)
         + f'<ellipse cx="49" cy="34" rx="8.5" ry="6" fill="{pd.ARROW}" opacity=".18"/>' + pd.ion(49, 34, "#0e7c7b")
         + f'<path d="M40 22h17m-4.5-3.6l4.5 3.6-4.5 3.6" stroke="{pd.ARROW}" stroke-width="1.8" fill="none" stroke-linecap="round" stroke-linejoin="round"/>'
         + pd.beam(22, 8, 26))
    return _svg(f'<g transform="translate(-4 -8) scale(1.3)">{g}</g>', label="ions shuttled between traps and addressed by laser")


def steps(cat: dict) -> str:
    """One attack through every layer, with its own numbers: the compiled RSA-2048 row with the
    fewest ions.  Each card opens the page of its layer."""
    r = cg.summary(cat)["fewest"]
    rec = cg.record(r.id)
    toff, t, ions = r.number("toffoli"), r.number("t_run"), r.number("ions")
    cards = [
        ("#rsa-2048", "key", "RSA-2048", "2,048-bit modulus", pic_key(), "attack it"),
        ("__ROOT__" + r.page, "algorithm", "Gidney 2025", f"{toff.shown} Toffoli gates a run", pic_algorithm(), "write it"),
        ("__ROOT__architecture/#layers", "program", f"{rec['primes']:,} primes", f"{cg.fmt_count(rec['gadgets'])} gadgets each", pic_program(), "protect it"),
        ("__ROOT__" + r.page, "code", f"surface code, d = {rec['d']}", f"{rec['logical_qubits']:,} logical qubits", pic_code(), "lay it out"),
        ("__ROOT__gadgets/places/", "machine", f"{rec['factories']} factory slots", rec["machine"].split(", ")[-1], pic_machine(), "run it"),
        ("__ROOT__" + r.page, "ions", f"{ions.value:,} ions", f"{t.shown} a run", pic_ions(), ""),
    ]
    out = []
    for i, (href, layer, title, fig, pic, verb) in enumerate(cards):
        out.append(f'<a class="bc-step" href="{href}">{pic}<small>{i + 1} · {e(layer)}</small><b>{e(title)}</b>'
                   f'<span>{e(fig)}</span></a>')
        if verb:
            out.append(f'<span class="bc-arrow" aria-hidden="true"><i>{e(verb)}</i></span>')
    return ('<div class="bc-steps" role="group" aria-label="one attack, layer by layer">' + "".join(out) + "</div>")


# --------------------------------------------------------------------------- time against qubits

#: where each label sits beside its mark (dx, dy, anchor), so no two collide
_LABEL = {"rsa2048-gidney": (-11, 17, "end"), "rsa2048-tiles": (10, -12, "end"),
          "rsa2048-gidney25": (-11, 4, "end"), "rsa2048-ge21": (0, 20, "middle"),
          "secp256k1-fast-tiles": (-11, 6, "end"), "secp256k1-narrow-tiles": None,
          "secp256k1-google26": (-11, 4, "end"), "hamsim": (12, 4, "start")}
_GUIDES = ((60, "1 minute"), (3600, "1 hour"), (86400, "1 day"), (cg.YEAR_S, "1 year"), (100 * cg.YEAR_S, "100 years"))


def _mark(kind: str, x: float, y: float, c: str) -> str:
    if kind == "compiled":
        return f'<circle cx="{x:.1f}" cy="{y:.1f}" r="6.5" fill="{c}" stroke="#fff" stroke-width="2"/>'
    if kind == "projected":
        return f'<circle cx="{x:.1f}" cy="{y:.1f}" r="5.5" fill="#fff" stroke="{c}" stroke-width="2.6"/>'
    if kind == "published":
        return (f'<rect x="{x - 5.2:.1f}" y="{y - 5.2:.1f}" width="10.4" height="10.4" fill="{c}" stroke="#fff" stroke-width="2" '
                f'transform="rotate(45 {x:.1f} {y:.1f})"/>')
    return f'<rect x="{x - 5:.1f}" y="{y - 5:.1f}" width="10" height="10" rx="1.5" fill="{c}" stroke="#fff" stroke-width="2"/>'


def points(cat: dict, scale: dict | None = None) -> list[dict]:
    """Every row with a time and a qubit count, and the point the page compares their scale with."""
    keys = {k.id: k for k in cat["keys"]}
    out = []
    for r in cat["rows"]:
        t, q = r.number("t_break"), r.number("ions")
        if t is None or q is None or t.value is None or q.value is None:
            continue
        k = keys[r.key]
        out.append({"id": r.id, "kind": r.kind, "scheme": k.scheme, "key": k.title, "title": r.title, "x": q.value, "y": t.value,
                    "shown": f"{t.shown} · {q.shown}", "href": f"#row-{r.id}"})
    if scale:
        out.append({"id": "hamsim", "kind": "scale", "scheme": "", "key": "Hamiltonian simulation", "title": scale["title"],
                    "x": scale["ions"], "y": scale["s"], "shown": f"{cg.fmt_time(scale['s'])} · {scale['ions']:,} ions",
                    "href": scale["href"]})
    return out


def chart(pts: list[dict]) -> str:
    """Time to break one key against physical qubits, both logarithmic.  Colour is the scheme; the
    mark's shape is how the row was made."""
    W, H, L, R, T, B = 960, 430, 96, 26, 16, 48
    x0, x1, y0, y1 = 2.0, 8.0, 0.0, math.log10(300 * cg.YEAR_S)
    X = lambda v: L + (math.log10(v) - x0) / (x1 - x0) * (W - L - R)
    Y = lambda v: H - B - (math.log10(v) - y0) / (y1 - y0) * (H - T - B)
    g = [f'<rect x="{L}" y="{T}" width="{W - L - R}" height="{H - T - B}" fill="#fff"/>']
    for p in range(2, 9):
        x = X(10 ** p)
        g.append(f'<path d="M{x:.1f} {T}V{H - B}" stroke="#eeede9" stroke-width="1"/>')
        lab = {2: "100", 3: "1,000", 4: "10,000", 5: "100,000", 6: "1 million", 7: "10 million", 8: "100 million"}[p]
        g.append(f'<text x="{x:.1f}" y="{H - B + 17}" class="bc-tick" text-anchor="{"start" if p == 2 else "end" if p == 8 else "middle"}">{lab}</text>')
    for v, lab in _GUIDES:
        y = Y(v)
        g.append(f'<path d="M{L} {y:.1f}H{W - R}" stroke="#eeede9" stroke-width="1"/>')
        g.append(f'<text x="{L - 8}" y="{y + 4:.1f}" class="bc-tick" text-anchor="end">{lab}</text>')
    yb = Y(cg.BLOCK_S)
    g.append(f'<path d="M{L} {yb:.1f}H{W - R}" stroke="{ORANGE}" stroke-width="1.2"/>')
    g.append(f'<text x="{W - R - 6}" y="{yb + 15:.1f}" class="bc-lab" text-anchor="end">10 minutes: one Bitcoin block</text>')
    g.append(f'<text x="{(L + W - R) / 2:.1f}" y="{H - 8}" class="bc-axis" text-anchor="middle">physical qubits (ions, on a QCCD machine)</text>')
    g.append(f'<text x="16" y="{(T + H - B) / 2:.1f}" class="bc-axis" text-anchor="middle" transform="rotate(-90 16 {(T + H - B) / 2:.1f})">'
             f'time to break one key</text>')
    for p in sorted(pts, key=lambda p: p["kind"] == "compiled"):
        x, y = X(p["x"]), Y(p["y"])
        c = SCHEME_HEX.get(p["scheme"], GREY)
        tip = e(f"{p['key']} — {p['title']}: {p['shown']}", quote=True)
        lab = _LABEL.get(p["id"], (11, 4, "start"))
        text = ""
        if lab:
            dx, dy, anchor = lab
            name = {"rsa2048-gidney": "RSA-2048 on QCCD, Gidney's compilation", "rsa2048-tiles": "RSA-2048 on QCCD, our compilation",
                    "rsa2048-gidney25": "RSA-2048, superconducting (Gidney 2025)", "rsa2048-ge21": "RSA-2048, superconducting (2021)",
                    "secp256k1-fast-tiles": "Bitcoin key on QCCD, projected", "secp256k1-google26": "Bitcoin key, superconducting (2026)",
                    "hamsim": "Hamiltonian simulation: one Trotter step"}.get(p["id"], p["title"])
            text = f'<text x="{x + dx:.1f}" y="{y + dy:.1f}" class="bc-lab" text-anchor="{anchor}">{e(name)}</text>'
        g.append(f'<a href="{e(p["href"], quote=True)}" class="bc-pt" data-tip="{tip}"><circle cx="{x:.1f}" cy="{y:.1f}" r="13" fill="transparent"/>'
                 f'{_mark(p["kind"], x, y, c)}<title>{tip}</title></a>{text}')
    return (f'<svg class="bc-chart" viewBox="0 0 {W} {H}" role="img" aria-label="time to break one key against physical qubits" '
            f'xmlns="http://www.w3.org/2000/svg">{"".join(g)}</svg>')


def legend(pts: list[dict]) -> str:
    kinds = {p["kind"] for p in pts}
    schemes = [s for s in ("rsa", "bitcoin", "ecc") if any(p["scheme"] == s for p in pts)]
    name = {"rsa": "RSA-2048", "bitcoin": "a Bitcoin key", "ecc": "an elliptic-curve key"}
    sw = lambda kind, c: f'<svg viewBox="0 0 18 18" width="15" height="15" aria-hidden="true">{_mark(kind, 9, 9, c)}</svg>'
    items = [f'<span>{sw("compiled", SCHEME_HEX[s])}{name[s]}</span>' for s in schemes]
    items.append('<span class="bc-sep"></span>')
    for kind, word in (("compiled", "compiled and checked here"), ("projected", "projected: a published count at a compiled machine's rate"),
                       ("published", "published estimate, other hardware"), ("scale", "for scale")):
        if kind in kinds:
            items.append(f'<span>{sw(kind, "#52514e" if kind != "scale" else GREY)}{word}</span>')
    return '<div class="bc-legend">' + "".join(items) + "</div>"


# --------------------------------------------------------------------------- the schemes

def _art(body: str, label: str) -> str:
    return _svg(body, 240, 112, "bc-art", label)


def art_rsa() -> str:
    ticks = "".join(f'<path d="M{x} 20v14" stroke="#fff" stroke-width=".9" opacity=".5"/>' for x in range(28, 220, 8))
    return _art(
        f'<rect x="20" y="20" width="200" height="14" rx="4" fill="{pd.NAVY}"/>{ticks}'
        + _t(120, 14, "public key N", 9, INK, weight=700)
        + f'<path d="M70 38v14M170 38v14" stroke="{MUTED}" stroke-width="1.3"/>'
        + f'<path d="M66 48l4 5 4-5M166 48l4 5 4-5" stroke="{MUTED}" stroke-width="1.3" fill="none"/>'
        + f'<rect x="20" y="58" width="92" height="14" rx="4" fill="{BLUE}"/><rect x="128" y="58" width="92" height="14" rx="4" fill="{ORANGE}"/>'
        + _t(66, 68.4, "p", 9.5, "#fff", weight=800) + _t(174, 68.4, "q", 9.5, "#fff", weight=800) + _t(120, 69, "×", 12, INK, weight=700)
        + _t(120, 90, "multiplying is easy; factoring is the secret", 8.5)
        + _t(120, 103, "Shor: the period of aˣ mod N gives p and q", 8.5, BLUE, weight=700),
        "RSA: the public key N is the product of two secret primes p and q")


def art_ecc() -> str:
    # y^2 = x^3 - 3x + 3, drawn for x in [-2.1, 2.2]: one branch, enough to show a chord and its third point
    def curve(sign):
        pts = []
        for i in range(0, 87):
            x = -2.1 + i * 0.05
            v = x ** 3 - 3 * x + 3
            if v < 0:
                continue
            pts.append((60 + (x + 2.1) * 30, 56 - sign * math.sqrt(v) * 13))
        return "M" + "L".join(f"{a:.1f} {b:.1f}" for a, b in pts)
    f = lambda x: math.sqrt(x ** 3 - 3 * x + 3)
    P, G = (-1.6, f(-1.6)), (0.2, f(0.2))
    px = lambda x, y: (60 + (x + 2.1) * 30, 56 - y * 13)
    (ax, ay), (bx, by) = px(*P), px(*G)
    m = (G[1] - P[1]) / (G[0] - P[0])
    x3 = m * m - P[0] - G[0]
    y3 = m * (x3 - P[0]) + P[1]
    (cx, cy), (dx, dy) = px(x3, y3), px(x3, -y3)
    return _art(
        f'<path d="M52 56H196" stroke="{LINE}" stroke-width="1"/>'
        f'<path d="{curve(1)}" stroke="{AQUA}" stroke-width="2" fill="none"/><path d="{curve(-1)}" stroke="{AQUA}" stroke-width="2" fill="none"/>'
        f'<path d="M{ax - 12:.1f} {ay + 12 * m * 13 / 30:.1f}L{cx + 8:.1f} {cy - 8 * m * 13 / 30:.1f}" stroke="{MUTED}" stroke-width="1.1" stroke-dasharray="3 2.4"/>'
        f'<path d="M{cx:.1f} {cy:.1f}V{dy:.1f}" stroke="{MUTED}" stroke-width="1.1" stroke-dasharray="3 2.4"/>'
        + "".join(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4" fill="{c}" stroke="#fff" stroke-width="1.5"/>'
                  for x, y, c in ((ax, ay, INK), (bx, by, INK), (dx, dy, pd.ARROW)))
        + _t(ax - 2, ay - 8, "G", 9, INK, weight=800) + _t(bx + 2, by - 8, "2G", 9, INK, weight=800)
        + _t(dx + 9, dy + 3, "3G", 9, pd.ARROW, "start", 800)
        + _t(8, 20, "Q = k·G", 10, INK, "start", 800) + _t(8, 34, "public", 8, anchor="start")
        + _t(8, 84, "k = ?", 10, AQUA, "start", 800) + _t(8, 98, "the private key", 8, anchor="start"),
        "an elliptic curve: the public key is the point G added to itself k times")


def art_bitcoin() -> str:
    return _art(
        _t(8, 14, "at rest", 9, INK, "start", 800) + _t(8, 26, "public key already on the chain", 7.5, anchor="start")
        + f'<rect x="8" y="32" width="224" height="9" rx="4.5" fill="{ORANGE}" opacity=".85"/>'
        + f'<path d="M222 32l10 4.5-10 4.5z" fill="{ORANGE}"/>'
        + _t(120, 39, "no deadline: as long as the coins sit", 7, "#fff", weight=700)
        + _t(8, 62, "on spend", 9, INK, "start", 800) + _t(8, 74, "public key shown with the transaction", 7.5, anchor="start")
        + f'<rect x="8" y="80" width="34" height="9" rx="4.5" fill="{ORANGE}"/>'
        + f'<rect x="46" y="77" width="15" height="15" rx="3" fill="#fff" stroke="{INK}" stroke-width="1.4"/>'
        + f'<path d="M50 85l2.6 2.8 4.6-5.4" stroke="{pd.GOOD}" stroke-width="1.8" fill="none" stroke-linecap="round" stroke-linejoin="round"/>'
        + _t(68, 88, "about 10 minutes, then a block confirms it", 7.5, anchor="start")
        + _t(8, 106, "a slow machine can only attack keys at rest", 8, ORANGE, "start", 700),
        "two attacks on a Bitcoin key: at rest with no deadline, or on spend within one block")


def art_lwe() -> str:
    b1, b2, o = (22, -5), (9, -17), (62, 86)
    dots = "".join(f'<circle cx="{o[0] + i * b1[0] + j * b2[0]}" cy="{o[1] + i * b1[1] + j * b2[1]}" r="2.6" fill="{pd.DATA}" opacity=".8"/>'
                   for i in range(-2, 7) for j in range(-1, 6)
                   if 6 < o[0] + i * b1[0] + j * b2[0] < 234 and 8 < o[1] + i * b1[1] + j * b2[1] < 104
                   and not (o[0] + i * b1[0] + j * b2[0] < 104 and o[1] + i * b1[1] + j * b2[1] < 46))
    tx, ty = o[0] + 3 * b1[0] + 2 * b2[0] + 7, o[1] + 3 * b1[1] + 2 * b2[1] - 6
    return _art(
        dots + f'<circle cx="{tx}" cy="{ty}" r="10" fill="{pd.BAD}" opacity=".13"/>'
        f'<circle cx="{tx}" cy="{ty}" r="3.4" fill="{pd.BAD}" stroke="#fff" stroke-width="1.3"/>'
        f'<path d="M{tx} {ty}L{tx - 7} {ty + 6}" stroke="{pd.BAD}" stroke-width="1.6"/>'
        + f'<rect x="6" y="6" width="92" height="34" rx="5" fill="#fff" stroke="{LINE}"/>'
        + _t(52, 20, "b = A·s + e", 10, INK, weight=800, mono=True) + _t(52, 33, "find s through the noise e", 7.2),
        "learning with errors: a lattice point hidden by a small error")


ART = {"rsa": art_rsa, "ecc": art_ecc, "bitcoin": art_bitcoin, "lwe": art_lwe}


def scheme_art(sid: str) -> str:
    return ART[sid]()
