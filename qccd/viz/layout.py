"""Where every mark goes -- computed in Python so it can be tested, not guessed in JS.

The old page fitted every machine into a fixed `1000x460` box with one isotropic scale and
then sized every mark from the *node count* (`300/sqrt(n+1)`, clamped to 13). Those two
numbers are unrelated, so a 71:1 racetrack was drawn as a 912x13 px hairline with 21 px
ions on a 12.8 px pitch -- ions overlapping their neighbours by 66%, rails wider than the
gap between them, and a 1-D chain collapsing to *one pixel per trap* because a degenerate
axis contributed the literal `1` to a `Math.min` over pixels-per-unit.

This module replaces both with three measured quantities and one rule:

* **the lattice** -- `ux`, `uy`, the minimum positive gap between distinct x (resp. y)
  coordinates, and `gd`, the true minimum nearest-neighbour distance in data units;
* **the fit** -- a per-axis scale, because 10 of the 12 shipped machines carry 12-72
  distinct x coordinates against 1-4 distinct y coordinates, and an isotropic fit hands
  the entire vertical budget to a one-unit-tall band. Anisotropy is safe here and only
  here: every segment in every shipped machine is axis-aligned, so nothing is skewed. The
  moment a diagonal segment appears, or the bounding box is squarer than 2:1, the fit
  locks back to isotropic;
* **`g`, the minimum nearest-neighbour distance in *drawn pixels*** -- measured after the
  map, so it is exact under anisotropy too.

Then: **every drawn dimension is a fixed fraction of `g`.** `2*r_ion = 0.68*g < g` is a
strict inequality in units of `g`, so it holds at any scale -- which is what makes overlap
structurally impossible rather than accidentally absent. A count-derived radius can never
promise that.

`compute_layout` returns ~40 scalars (under 1 KB of JSON against a 420 KB page). The page
reads them and does no layout arithmetic of its own.
"""

from __future__ import annotations

import math
from typing import Iterable, Mapping, Sequence

from .theme import GEOMETRY as _G

__all__ = [
    "compute_layout",
    "COORD_MAX",
    "min_nearest_neighbour",
    "panel_offsets",
    "pad_tiling",
    "site_length",
    "W_MAX",
    "W_MIN",
    "H_MAX",
    "H_MIN",
    "PITCH_CAP",
    "K_ANISO",
    "ISO_ASPECT",
]

# ---- the canvas ---------------------------------------------------------------
W_MAX = 1600.0     # viewBox width ceiling, user units
W_MIN = 280.0
H_MAX = 900.0      # viewBox height ceiling
H_MIN = 132.0
PAD_A, PAD_B = 2.2, 10.0    # margin = PAD_A*r_ion + PAD_B, a real reserved margin

# ---- the fit ------------------------------------------------------------------
PITCH_CAP = 72.0   # px per lattice step: never zoom in past this, so a 2-node device
#                    does not become a full-screen pair of blobs
K_ANISO = 12.0     # hard ceiling on sy/sx (and sx/sy)
ISO_ASPECT = 2.0   # a bbox within [1/2, 2] is square enough that stretching it lies

# ---- marks, all as fractions of g ---------------------------------------------
# The shape ratios come from `theme.GEOMETRY`, measured off the deck's vector slides, so
# there is ONE home for them.  They used to be re-guessed here, which is how the ions
# ended up half again the size the deck draws them at.
#
# Ion radius is the one place we knowingly exceed the deck: its own figures put a plain
# ion at 0.13 of the pitch in DIAMETER, which is a 1.4 px dot on the shipped ring.  We
# take the deck's ratio as a radius instead -- the same proportion between resting and
# active ions, roughly 1.8x the deck's absolute size, still comfortably clear of the
# 0.5*g that overlap would require.
K_ION = _G["ION_D_FRAC_ACTIVE"] + 0.065   # 0.240 -- in flight, or in the current gate
K_REST = _G["ION_D_FRAC"]                 # 0.130 -- a resting spectator, a bead on the rail
R_ION_MAX = 26.0
R_ION_MIN = 3.0

_EPS = 1e-9

# --------------------------------------------------------------- portable arithmetic
#
# This module is MIRRORED IN JAVASCRIPT (`qccd/viz/engine.js`) so the page can re-lay-out
# a dragged device without a server, and `tests/test_engine_parity.py` asserts the two
# agree BIT FOR BIT -- tolerance zero, not 1e-9.  That bar is only reachable because the
# three idioms below replaced three that CPython and V8 disagree about.  Each was
# measured, not guessed; each broke a real device.  Do not put `math.hypot`, the builtin
# `sum()` over floats, or `round()` back into this file: `test_engine_parity.py` walks
# this module's AST looking for exactly those three calls, with the reason in the
# assertion message, so the mistake fails at the point it is made rather than three
# commits later when someone happens to run the fuzz.

_P10 = tuple(10.0 ** i for i in range(13))


def _hyp(dx: float, dy: float) -> float:
    """`sqrt(dx*dx + dy*dy)`, deliberately NOT `math.hypot`.

    `*`, `+` and `sqrt` are correctly rounded and identically specified by IEEE-754 in
    CPython and in V8, so this form is bit-reproducible in the browser.  `math.hypot` is
    not: CPython's and V8's implementations are both under 1 ulp but miss in opposite
    directions, and that ulp flows through `min_nearest_neighbour`'s `d < best` into `g`
    -- from which every mark on the page is a fraction.  Measured: mirroring `math.hypot`
    with `Math.hypot` was a WORSE mirror than this (6,579 divergent scalars against
    3,569) on a 2,644-device corpus.

    The sqrt form overflows above ~1e154 where `hypot` would not; `compute_layout`
    rejects coordinates above 1e6 on ingest, which is nine orders clear.
    """
    return math.sqrt(dx * dx + dy * dy)


def _fsum(vals) -> float:
    """Left-to-right accumulation, deliberately NOT the builtin `sum()`.

    CPython >= 3.12 gives `sum()` Neumaier compensation and no JS `for` loop reproduces
    it.  On a 160-node ring the `_bows` centroid came out `sum(xs) = 128000.0` against a
    naive loop's `127999.99999999999`; the collinear tie-break `((mx-cx)*nx + (my-cy)*ny)
    >= 0` then saw `-0.0` in Python and `-1.14e-13` in JS and bowed segment V28 the wrong
    way, +13.241 against -13.241.  A sign flip, not an ulp -- the spur bowed INTO the loop
    it exists to route around.
    """
    a = 0.0
    for v in vals:
        a += v
    return a


def _q(v: float, nd: int | None = None) -> float:
    """`floor(v * 10**nd + 0.5) / 10**nd` -- the quantizer `pad_tiling` already used.

    Python's `round()` is half-to-EVEN on the exact binary value and JS has no equivalent
    (`Number(v.toFixed(nd))` is half-away-from-zero, `Math.round` is half-up and differs
    from `round()` on negatives too).  Ties are reachable and did occur unprompted:
    `round(24.28125, 4)` is 24.2812 but `(24.28125).toFixed(4)` is "24.2813", on `sx`,
    `sy` and `g`.  This form is expressible identically in both languages.
    """
    if nd is None:
        return math.floor(v + 0.5)
    s = _P10[nd]
    return math.floor(v * s + 0.5) / s


#: Coordinates outside this are refused on ingest.  `_hyp` is exact for everything a
#: device can legitimately contain and overflows only above ~1e154; a drag editor,
#: however, accepts whatever a text field contains.  Refusing loudly at the boundary is
#: better than returning `inf` from a layout.
COORD_MAX = 1e6


def _coord(v, what: str) -> float:
    """Ingest one coordinate: finite, and inside the range `_hyp` is exact over."""
    f = float(v)
    if not math.isfinite(f):
        raise ValueError(f"{what} is not a finite number: {v!r}")
    if abs(f) > COORD_MAX:
        raise ValueError(
            f"{what} = {f!r} is outside +/-{COORD_MAX:g}; the layout measures distances "
            f"as sqrt(dx*dx+dy*dy) so it can be reproduced exactly in the browser, and "
            f"that form is only exact well inside this range"
        )
    return f




# --------------------------------------------------------------- measurement


def min_nearest_neighbour(pts: Sequence[tuple[float, float]]) -> float:
    """Exact minimum nearest-neighbour distance over `pts`; 0.0 if fewer than two.

    Sweep by x with the standard early break: once `pts[j].x - pts[i].x` exceeds the best
    distance found so far, no later `j` can beat it. Coincident points are skipped rather
    than returning 0 -- two nodes at one position are a device-authoring question, not a
    layout one, and returning 0 would make every derived size collapse.
    """
    n = len(pts)
    if n < 2:
        return 0.0
    order = sorted(pts)
    best = math.inf
    for a in range(n):
        xi, yi = order[a]
        for b in range(a + 1, n):
            dx = order[b][0] - xi
            if dx >= best:
                break
            d = _hyp(dx, order[b][1] - yi)
            if _EPS < d < best:
                best = d
    return 0.0 if math.isinf(best) else best


def _lattice_step(vals: Iterable[float]) -> float:
    """Minimum positive gap between distinct coordinates: the lattice pitch on one axis."""
    uniq = sorted({_q(v, 9) for v in vals})
    if len(uniq) < 2:
        return 0.0
    return min(uniq[i + 1] - uniq[i] for i in range(len(uniq) - 1))


def _sample(pts: Sequence[tuple[float, float]], cap: int = 6000):
    """Subsample deterministically for the nearest-neighbour scan on huge machines."""
    if len(pts) <= cap:
        return pts
    stride = len(pts) / cap
    return [pts[int(i * stride)] for i in range(cap)]


# --------------------------------------------------------------- panels
#
# A machine built in layers is drawn on the flat stage as ONE PANEL A LAYER.  Every layer
# keeps its own (x, y); the panels are set apart by a whole number of pitches along one
# axis, so that no layer is drawn over another and a node keeps its place within its panel.
# `compute_layout` then lays the shifted nodes out like any planar machine -- it never
# learns that there are layers, which is why its 39 scalars and their parity are untouched.
#
# The 3-D stage slides the panels back over one another (`js/stage3d.js`), so the offsets
# here are the whole difference between the two pictures.

#: The stage a page is fitted into is about this wide for its height (`W_MAX : H_MAX`).
PANEL_ASPECT = 16.0 / 9.0
#: The gap between two panels: at least this many lattice steps ...
PANEL_GAP_STEPS = 2.0
#: ... and at least this fraction of the machine's extent along the way the panels run.
PANEL_GAP_FRAC = 0.15


def panel_offsets(xs: Sequence[float], ys: Sequence[float], n_layers: int) -> list:
    """`[[dx, dy], ...]`, one a layer, in lattice units: where each layer's panel stands.

    `xs`, `ys` are the true coordinates of every node of the machine, all layers together:
    the panels share ONE frame, so two nodes joined by a riser stand at the same place in
    their two panels.  Layer 0 is not moved.

    The panels run down the page or across it, whichever leaves the whole picture nearer
    the stage's own shape (`PANEL_ASPECT`).  Mirrored in `engine.js::panelOffsets` with the
    same operations in the same order; the parity suite compares the two exactly.
    """
    n = int(n_layers)
    if n < 2:
        return [[0.0, 0.0]]
    if not xs:
        return [[0.0, 0.0] for _ in range(n)]
    w = max(xs) - min(xs)
    h = max(ys) - min(ys)
    ux = _lattice_step(xs)
    uy = _lattice_step(ys)
    step = ux if ux > _EPS else (uy if uy > _EPS else 1.0)
    gap_x = max(PANEL_GAP_STEPS * (ux if ux > _EPS else step), PANEL_GAP_FRAC * w)
    gap_y = max(PANEL_GAP_STEPS * (uy if uy > _EPS else step), PANEL_GAP_FRAC * h)
    # the whole picture, panels across the page and panels down it
    across_w = n * w + (n - 1) * gap_x
    across_h = h if h > _EPS else step
    down_w = w if w > _EPS else step
    down_h = n * h + (n - 1) * gap_y
    ra = across_w / across_h
    rd = down_w / down_h
    # how far each is from the stage's shape, as a ratio that is 1 for a perfect fit
    fa = ra / PANEL_ASPECT if ra > PANEL_ASPECT else PANEL_ASPECT / ra
    fd = rd / PANEL_ASPECT if rd > PANEL_ASPECT else PANEL_ASPECT / rd
    if fa <= fd:
        pitch = w + gap_x
        return [[k * pitch, 0.0] for k in range(n)]
    pitch = h + gap_y
    return [[0.0, k * pitch] for k in range(n)]


# --------------------------------------------------------------- the fit


def _fit(dx: float, dy: float, ux: float, uy: float, pad: float,
         iso: bool, ts: tuple[float, float] | None = None) -> tuple[float, float]:
    """px per data unit on each axis, given a margin.

    `ts` is `(nm_per_unit_x, nm_per_unit_y)` and turns on TRUE SCALE: `sx:sy` is forced to
    that ratio, so one screen pixel is the same number of nanometres on both axes and an
    angle measured off the drawing is the angle the metal actually makes.  Without it the
    fit is free to stretch one axis by up to `K_ANISO`, which is legible but lies about
    every angle -- a 72:1 machine is drawn 12:1 and its 90 degree corners are not 90
    degrees on screen.  Nothing else changes: the true-scale pair is the largest pair in
    the required ratio that still fits inside the budget both axes already passed, so the
    pitch cap and the viewport ceiling still bind.
    """
    avail_w = max(W_MAX - 2 * pad, 80.0)
    avail_h = max(H_MAX - 2 * pad, 80.0)
    sx = avail_w / dx if dx > _EPS else math.inf
    sy = avail_h / dy if dy > _EPS else math.inf
    # never zoom in past one lattice step = PITCH_CAP pixels
    if ux > _EPS:
        sx = min(sx, PITCH_CAP / ux)
    if uy > _EPS:
        sy = min(sy, PITCH_CAP / uy)
    if not math.isfinite(sx) and not math.isfinite(sy):
        sx = sy = PITCH_CAP           # a single node: any scale will do
    elif not math.isfinite(sx):
        sx = sy                       # degenerate x: never contribute a constant
    elif not math.isfinite(sy):
        sy = sx                       # degenerate y: ditto (this is the chain(n) bug)
    if ts is not None:
        # the largest (sx, sy) in the ratio nx:ny that fits inside the pair above
        k = min(sx / ts[0], sy / ts[1])
        return k * ts[0], k * ts[1]
    if iso:
        sx = sy = min(sx, sy)
    else:
        sy = min(sy, K_ANISO * sx)
        sx = min(sx, K_ANISO * sy)
    return sx, sy


def site_length(cap: int, g: float) -> float:
    """Length of a trapping site's bar along the trap axis, from its ion capacity.

    A high-capacity trap is drawn as a visibly *longer* well -- that is the encoding a
    reader gets for free, before counting anything. Capped at 0.88*g so two adjacent
    sites never touch.
    """
    m = max(1, min(int(cap or 0), 6))
    return min(0.88 * g, (0.30 + 0.15 * m) * g)


def pad_tiling(length: float, g: float) -> tuple[int, float, float]:
    """`(k, pitch, pad_len)` for the DC electrode tiling along one segment.

    Pad count comes from the segment's *drawn length*, never from the node count: the old
    page put three pads on a one-pixel segment and one pad on a 46-pixel one. The pitch is
    re-derived as `length/k` so the tiling closes exactly on both nodes, and the pad fills
    72% of it, leaving the 28% gap that is what actually reads as discrete.
    """
    if length <= _EPS or g <= _EPS:
        return 0, 0.0, 0.0
    # floor(x + 0.5), not Python's round(): the page uses Math.round, which
    # rounds a tie up where Python rounds it to even
    k = max(1, min(12, int(math.floor(length / (0.50 * g) + 0.5))))
    pitch = length / k
    return k, pitch, 0.72 * pitch



def _point_segment(p, a, b):
    """`(distance, signed offset along the segment normal)` from `p` to segment `a-b`."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    l2 = dx * dx + dy * dy
    if l2 < 1e-18:
        return _hyp(p[0] - a[0], p[1] - a[1]), 0.0
    u = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / l2
    t = max(0.0, min(1.0, u))
    qx, qy = a[0] + t * dx, a[1] + t * dy
    h = math.sqrt(l2)
    nx, ny = -dy / h, dx / h
    return _hyp(p[0] - qx, p[1] - qy), (p[0] - a[0]) * nx + (p[1] - a[1]) * ny, u


def _bows(nodes, segments, pos, g, pad, clearance=0.0, need=0.0):
    """Segments that would otherwise be drawn straight *through* a node they do not touch.

    The shipped ring's two corner docks sit exactly on the end caps (`A0` on `E143`,
    `A72` on `E71`) and the dual-loop Cyclone's A-loop end caps are declared length 1 but
    are three units long, so drawn as chords they pass through four D-loop nodes. Drawing
    that literally says the loops intersect, which they do not. Those segments are bowed
    outward into the margin as a quadratic instead -- which also makes the deck's "a
    corner segment costs three hops" visible as a visibly longer path.

    Returns `{segment id: signed midpoint offset in px}`, empty for every machine that does
    not need it (seven of the nine shipped ones).
    """
    if g <= _EPS or not pos:
        return {}
    cx = _fsum(p[0] for p in pos.values()) / len(pos)
    cy = _fsum(p[1] for p in pos.values()) / len(pos)
    # Reserve room for what rides the bowed curve -- the ion and the DC pads -- or the
    # apex pushes them outside the viewBox.  Measured before this: an ion drawn 17 px
    # off the edge of `verify/05`, and four pad rectangles past the right margin.
    # at least what it takes to clear an ion sitting at the apex, never more than the
    # margin can hold -- the fixed point above sizes the margin so both can be true
    amount = min(0.9 * g, max(need, pad - clearance))
    # Only a node within 0.55 g of a rail can bend it, so a rail looks at the nodes drawn in the
    # cells of a grid its box (that much wider, and a hair more) touches -- in declaration order,
    # because the first strict minimum wins.  Every rail against every node is the square of the
    # machine: 4 * 10^8 tests on one of twenty thousand rails.  `engine.js::_bows` does the same.
    clear = 0.55 * g
    reach = clear * 1.001 + 1e-9
    cells: dict[tuple, list[int]] = {}
    for k, n in enumerate(nodes):
        p = pos.get(n["id"])
        if p is not None:
            cells.setdefault((math.floor(p[0] / g), math.floor(p[1] / g)), []).append(k)
    out: dict[str, float] = {}
    for s in segments:
        sid = s.get("id")
        a, b = pos.get(s["a"]), pos.get(s["b"])
        if sid is None or a is None or b is None:
            continue
        if _hyp(b[0] - a[0], b[1] - a[1]) <= _EPS:
            continue
        c0, c1 = math.floor((min(a[0], b[0]) - reach) / g), math.floor((max(a[0], b[0]) + reach) / g)
        r0, r1 = math.floor((min(a[1], b[1]) - reach) / g), math.floor((max(a[1], b[1]) + reach) / g)
        if (c1 - c0 + 1) * (r1 - r0 + 1) > len(nodes):
            near = nodes                         # a rail across the whole drawing: read them all
        else:
            near = [nodes[k] for k in sorted(k for c in range(c0, c1 + 1) for r in range(r0, r1 + 1)
                                             for k in cells.get((c, r), ()))]
        worst = None
        for n in near:
            if n["id"] == s["a"] or n["id"] == s["b"]:
                continue
            d, side, u = _point_segment(pos[n["id"]], a, b)
            # only a node the rail would run THROUGH bends it: one that projects onto the
            # rail's interior.  A node beside an end -- every trap next to a junction on
            # a lattice -- is not in the way, and bending the rail there made the ion
            # detour around the junction instead of walking through it (2026-09-15)
            if u <= 1e-6 or u >= 1.0 - 1e-6:
                continue
            if d < clear and (worst is None or d < worst[0]):
                worst = (d, side)
        if worst is None:
            continue
        if abs(worst[1]) > 1e-6:
            sign = -1.0 if worst[1] > 0 else 1.0     # bow away from the node in the way
        else:                                        # exactly collinear: bow outward
            h = _hyp(b[0] - a[0], b[1] - a[1])
            nx, ny = -(b[1] - a[1]) / h, (b[0] - a[0]) / h
            mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
            sign = 1.0 if ((mx - cx) * nx + (my - cy) * ny) >= 0 else -1.0
        out[str(sid)] = _q(sign * amount, 3)
    return out


# --------------------------------------------------------------- the engine


# At true scale a mark is never wider than one lattice unit: every mark is a fraction of
# `g`, the nearest-neighbour distance on screen, so two sites placed far apart were drawn
# several pitches long beside electrodes drawn at their real size (reported on the studio,
# 2026-10-03).  `engine.js::_trueCap` is the twin.
TRUE_G_UNITS = 1.0


def _true_cap(g: float, sx: float, sy: float, ts) -> float:
    if not ts:
        return g
    unit = min(sx, sy) * TRUE_G_UNITS
    return unit if (unit > _EPS and g > unit) else g


def _marks(g: float, R) -> dict:
    """Every mark of the stage, from `g`, the distance between two neighbouring sites as drawn."""
    r_ion = min(R_ION_MAX, max(min(R_ION_MIN, 0.45 * g), K_ION * g))
    r_rest = min(r_ion, max(min(1.6, 0.30 * g), K_REST * g))
    site_t = _G["RAIL_W_FRAC"] * 2.4 * g          # deck rail thickness, scaled to a bar
    return {
        "r_ion": R(r_ion, 3),          # in flight / in the current gate
        "r_rest": R(r_rest, 3),        # a resting spectator ion
        # How far an ion detours sideways to get PAST a trap-mate. Sized to clear a
        # resting neighbour outright, so the two circles never touch. It is deliberately
        # a visible detour: two ions exchanging order inside one trap is a swap, and a
        # swap is not free -- drawing it as a straight line would misreport the physics.
        "swap_bow": R(min(0.62 * g, 1.9 * (r_ion + r_rest)), 3),
        "r_junc": R(0.30 * g, 3),      # half-side of the junction square
        "r_active": R(0.46 * g, 3),    # 'site in play' highlight
        "site_t": R(site_t, 3),        # trapping-site bar thickness
        "site_max": R(0.88 * g, 3),
        "slot_r": R(0.085 * g, 3),   # one ring per ion the site holds
        # the deck's own rail and rung widths, rather than a guess: with the ions now at
        # the deck's proportions too, a 0.15*g rail read as a slab the ions sat *in*
        # rather than a wire they are beaded onto (invariant I5)
        "sw_rail": R(max(1.2, _G["RAIL_W_FRAC"] * g), 3),
        "sw_thin": R(max(1.0, _G["RUNG_W_FRAC"] * g), 3),
        "sw_halo": R(max(0.7, 0.055 * g), 3),
        "sw_node": R(max(1.0, 0.05 * g), 3),
        "sw_loop": R(max(3.0, 0.44 * g), 3),
        "well_rx": R(0.44 * g, 3),
        "well_ry": R(0.30 * g, 3),
        # 0.34 rather than 0.50 so a ONE-lattice-step segment carries three pads per
        # side instead of two -- a travelling ramp needs a pad ahead, one under and one
        # behind to read as travelling at all.
        "pad_pitch": R(0.34 * g, 3),   # DC electrode tiling pitch
        "pad_t": R(0.20 * g, 3),       # pad thickness across the axis
        "pad_off": R(0.30 * g, 3),     # pad offset normal to the trap axis
        "labels": bool(r_ion >= 11.0),     # fallback; the page re-decides on css size
    }


#: A DRAWING IS MADE AT THE STUDIO'S SIZE.  Strokes and writing have least widths in the drawing's
#: own units (a rail 1.2, a frame 1, a layer's name 10), which are right while a site is tens of
#: units from the next.  A machine of thousands of sites fitted into `W_MAX` by `H_MAX` has them a
#: unit or two apart, and there the least widths were wider than the traps: rails like walls, a
#: letter over ten sites.  Below `G_THIN`, where a rail's least width is several times its own, the
#: whole drawing is made larger until its sites are `G_FULL` apart, so every mark has the
#: proportions it has on a small machine; the view shows more of it, and zooming in finds the same
#: trap, rail and junction as anywhere else.  `engine.js::_fullSize` is the twin.
G_THIN = 5.0
G_FULL = 40.0


def full_size(lay: dict, *, raw: bool = False) -> dict:
    """`lay`, or the same drawing made larger when its sites are drawn less than `G_THIN` apart.

    Reads nothing but the layout, so a page built before this rule gets it from its own data
    (`render.retemplate`), and a drawing that is large enough comes back as it is."""
    g = lay["g"]
    if not 0.0 < g < G_THIN:
        return lay
    R = (lambda v, nd=None: v) if raw else _q
    k = G_FULL / g
    out = dict(lay)
    for name in ("sx", "sy", "ox", "oy"):
        out[name] = R(lay[name] * k, 4)
    for name in ("W", "H", "pad"):
        out[name] = int(lay[name] * k)
    out["g"] = G_FULL
    out.update(_marks(G_FULL, R))
    out["bows"] = {i: R(v * k, 3) for i, v in lay["bows"].items()}
    return out


def compute_layout(nodes: Sequence[Mapping], segments: Sequence[Mapping] = (),
                   *, raw: bool = False, true_scale: bool = False,
                   unit_nm: "Sequence[float] | None" = None,
                   hold: "Sequence[float] | None" = None) -> dict:
    """Everything the page needs to place a mark, as ~40 plain scalars.

    `raw=True` skips the OUTPUT quantizer only -- the internal ones (`_lattice_step`'s
    nd=9, `_bows`'s nd=3) stay, because they are load-bearing rather than cosmetic: `ux`
    feeds `PITCH_CAP / ux` and therefore `sx`, and every mark is a fraction of the `g` that
    comes out of it.  It exists for `tests/test_engine_parity.py`, which diffs the
    unquantized intermediates as well as the shipped scalars: rounding to 3-4 decimals is a
    very effective mask, so a round-only harness would shrug at drift that is one edit away
    from being visible.  `qccd/viz/engine.js` takes the same flag and means the same thing
    by it -- a `raw` that differed between the two would make the harness compare two
    different questions.
    """
    R = (lambda v, nd=None: v) if raw else _q
    # TRUE SCALE, or not.  `unit_nm` is the technology's `(nm_per_unit_x, nm_per_unit_y)`;
    # with `true_scale` on, `_fit` forces `sx:sy` to that ratio so a pixel means the same
    # length on both axes.  Refused silently only when it cannot mean anything -- a
    # non-positive or non-finite scale -- because a page that fell back to a stretched fit
    # while still SAYING true scale would be worse than one that never offered it.
    # A HELD VIEW: `hold` is `(sx, sy, ox, oy)` the caller insists on, and the fit is not
    # recomputed.  An EDIT must not move what is already on the screen -- every placement
    # re-fitted the whole drawing, so the picture shifted under the pointer and the next
    # click landed somewhere else (reported 2026-09-17: four sites meant for one row came
    # out as a staircase).  Only the fit is held: `g` and every mark size are still derived
    # from it, so two ions still cannot be drawn on top of each other, and `W`/`H` still
    # grow with the device so `Fit` has something to fit to.  Refused, like `true_scale`,
    # when it cannot mean anything rather than half-applied.
    hd = None
    if hold is not None:
        try:
            _h = [float(hold[0]), float(hold[1]), float(hold[2]), float(hold[3])]
        except (TypeError, ValueError, IndexError, KeyError):
            _h = None
        if _h is not None and all(math.isfinite(v) for v in _h) and _h[0] > 0.0 and _h[1] > 0.0:
            hd = (_h[0], _h[1], _h[2], _h[3])
    ts = None
    if true_scale and unit_nm is not None:
        _nx = float(unit_nm[0])
        _ny = float(unit_nm[1])
        if math.isfinite(_nx) and math.isfinite(_ny) and _nx > 0.0 and _ny > 0.0:
            ts = (_nx, _ny)
    pts = [(_coord(n["x"], f"node {n.get('id', '?')} x"),
            _coord(n["y"], f"node {n.get('id', '?')} y")) for n in nodes]
    if not pts:
        pts = [(0.0, 0.0)]
    x0 = min(p[0] for p in pts)
    x1 = max(p[0] for p in pts)
    y0 = min(p[1] for p in pts)
    y1 = max(p[1] for p in pts)
    dx, dy = x1 - x0, y1 - y0
    ux = _lattice_step(p[0] for p in pts)
    uy = _lattice_step(p[1] for p in pts)
    sample = _sample(pts)
    gd = min_nearest_neighbour(sample)
    if gd <= _EPS:
        gd = max(dx, dy) or 1.0

    # anisotropy is only ever applied to an axis-aligned device: nothing to skew
    axis_aligned = True
    by_id = {n["id"]: (float(n["x"]), float(n["y"])) for n in nodes}  # validated above
    for s in segments:
        a, b = by_id.get(s["a"]), by_id.get(s["b"])
        if a is None or b is None:
            continue
        if abs(a[0] - b[0]) > _EPS and abs(a[1] - b[1]) > _EPS:
            axis_aligned = False
            break
    iso = (not axis_aligned) or dy <= _EPS or dx <= _EPS or \
        (1.0 / ISO_ASPECT) <= (dx / dy) <= ISO_ASPECT

    # ---- fixed point: the margin depends on the ion radius, which depends on the
    # scale, which depends on the margin. The loop gain is well under 1 (it is
    # 2*PAD_A*K_ION*ux/dx <= 0.1 for every shipped device, and exactly 0 whenever the
    # pitch cap binds), so this settles in two passes; four are free.
    pad = 24.0
    sx = sy = g = 0.0
    for _ in range(5):
        sx, sy = (hd[0], hd[1]) if hd else _fit(dx, dy, ux, uy, pad, iso, ts)
        g = min_nearest_neighbour([(p[0] * sx, p[1] * sy) for p in sample])
        if g <= _EPS:
            g = gd * max(sx, sy)
        g = _true_cap(g, sx, sy, ts)
        r = min(R_ION_MAX, max(min(R_ION_MIN, 0.45 * g), K_ION * g))
        rr = min(r, max(min(1.6, 0.30 * g), K_REST * g))
        # A bow exists to route a segment AROUND a node it does not touch -- the shipped
        # ring's end caps pass straight over its two corner docks. To be worth drawing it
        # has to clear the ion resting at that node, so the margin has to hold the bow,
        # the flying ion and the DC pads that ride the curve. Sizing the margin from the
        # ion alone left the bow clamped to 18 px where it needed 30, and the two circles
        # went through each other at the apex.
        bow_need = r + rr + 3.0
        pad_need = max(0.30 * g + 0.10 * g, r) + bow_need
        pad = math.ceil(max(PAD_A * r + PAD_B, pad_need))
    sx, sy = (hd[0], hd[1]) if hd else _fit(dx, dy, ux, uy, pad, iso, ts)
    g = min_nearest_neighbour([(p[0] * sx, p[1] * sy) for p in sample])
    if g <= _EPS:
        g = gd * max(sx, sy)
    g = _true_cap(g, sx, sy, ts)

    # a held view may be of a drawing made larger (`full_size`): its box is the drawing's own
    w, h = _q(dx * sx + 2 * pad), _q(dy * sy + 2 * pad)
    W = max(W_MIN, w) if hd and w > 2 * W_MAX else min(W_MAX, max(W_MIN, w))
    H = max(H_MIN, h) if hd and h > 2 * H_MAX else min(H_MAX, max(H_MIN, h))
    # centre the REAL extent, not the padded span -- unless the view is held, when the
    # origin is the caller's and nothing on the screen moves
    if hd:
        ox, oy = hd[2], hd[3]
    else:
        ox = (W - dx * sx) / 2.0 - x0 * sx
        oy = (H - dy * sy) / 2.0 - y0 * sy

    # The legibility floor must never beat the no-overlap guarantee: on a dense device
    # (chain(288) gives g = 5.5 px) an unconditional 3 px floor put 2*r_ion above g and
    # reinstated exactly the overlap this module exists to make impossible.  Clamp the
    # floor against the measured gap; the page offers zoom when it bites.
    r_ion = min(R_ION_MAX, max(min(R_ION_MIN, 0.45 * g), K_ION * g))
    r_rest = min(r_ion, max(min(1.6, 0.30 * g), K_REST * g))
    pos = {n["id"]: (ox + float(n["x"]) * sx, oy + float(n["y"]) * sy) for n in nodes}

    lay = {
        # -- the map -------------------------------------------------------
        "sx": R(sx, 4), "sy": R(sy, 4),
        "ox": R(ox, 4), "oy": R(oy, 4),
        "x0": x0, "y0": y0, "x1": x1, "y1": y1,
        "W": int(W), "H": int(H), "pad": int(pad),
        "wide": bool(H > 0 and W / H >= 3.0),
        # -- what was measured ---------------------------------------------
        "g": R(g, 4), "gd": R(gd, 6),
        "ux": R(ux, 6), "uy": R(uy, 6),
        "iso": bool(iso), "axis_aligned": bool(axis_aligned),
        # WHETHER THE DRAWING IS MEASURABLE.  True means sx:sy is the technology's
        # nm-per-unit ratio, so an angle read off the screen is the physical angle and a
        # ruler reading in x means the same as one in y.  `iso` above is a different
        # claim (the FIT chose one scale for both axes) and is still reported, because
        # true scale bypasses it rather than implying it.
        "true_scale": bool(ts is not None),
        "n": len(nodes),
        # -- every mark, as a fraction of g --------------------------------
        **_marks(g, R),
        # the apex must reserve room for whatever rides the curve -- the ion and the
        # DC pads -- or it pushes them outside the viewBox (measured: an ion drawn 17 px
        # off the edge of verify/05, and four pad rects past the right margin)
        "bows": _bows(nodes, segments, pos, g, pad,
                      clearance=max(r_ion, 0.30 * g + 0.10 * g) + 2.0,
                      need=r_ion + r_rest + 3.0),
    }
    return lay if hd else full_size(lay, raw=raw)      # an edit never moves what is on the screen
