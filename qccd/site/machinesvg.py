"""A machine as a small picture for the text of a page: its rails, its zones by colour, its ions."""

from __future__ import annotations

import html

#: The zone colours the diagrams use; anything else is grey.
ZONE_HEX = {"trap": "#2a78d6", "data": "#e8b940", "load": "#1baf7a", "big": "#4a3aa7"}
_SVG_SEQ = [0]


def poster(m, init: dict | None, fit: tuple[int, int] = (640, 280)) -> str:
    """The still a runbox shows before it is pressed: the machine, with its ions where the
    programme starts, drawn into one box so every poster of a page is one size."""
    ions: dict[str, list[str]] = {}
    for ion, site in sorted((init or {}).items()):
        ions.setdefault(site, []).append(ion)
    return device_svg(m, labels=True, ions=ions or None, fit=fit)


def _rails_in_the_way(nodes, segs) -> dict[str, str]:
    """The segments whose straight chord would run THROUGH a node they do not touch, each with
    the nearest such node: the studio's rule (`qccd/viz/layout.py::_bows`), a node that
    projects onto the chord's interior within 0.55 of the nearest-neighbour pitch."""
    import math
    pts = sorted((n.pos[0], n.pos[1]) for n in nodes.values())
    g = math.inf
    for i, (px, py) in enumerate(pts):          # nearest neighbour, swept along x
        for qx, qy in pts[i + 1:]:
            if qx - px >= g:
                break
            d = math.hypot(qx - px, qy - py)
            if 1e-9 < d < g:
                g = d
    if not math.isfinite(g):
        return {}
    lim = 0.55 * g
    out = {}
    for sid, s in segs.items():
        (ax, ay), (bx, by) = nodes[s.ends[0]].pos[:2], nodes[s.ends[1]].pos[:2]
        dx, dy = bx - ax, by - ay
        l2 = dx * dx + dy * dy
        if l2 < 1e-18:
            continue
        worst = None
        for nid, n in nodes.items():
            px, py = n.pos[0], n.pos[1]
            if (nid in s.ends or not min(ax, bx) - lim < px < max(ax, bx) + lim
                    or not min(ay, by) - lim < py < max(ay, by) + lim):
                continue
            u = ((px - ax) * dx + (py - ay) * dy) / l2
            if u <= 1e-6 or u >= 1.0 - 1e-6:
                continue
            d = math.hypot(px - (ax + u * dx), py - (ay + u * dy))
            if d < lim and (worst is None or d < worst[0]):
                worst = (d, nid)
        if worst is not None:
            out[sid] = worst[1]
    return out


def _quad_span(p0: float, p1: float, p2: float) -> tuple[float, float]:
    """The extent, on one axis, of the quadratic Bezier p0-p1-p2."""
    vals = [p0, p2]
    d = p0 - 2 * p1 + p2
    if abs(d) > 1e-9 and 0 < (t := (p0 - p1) / d) < 1:
        vals.append((1 - t) ** 2 * p0 + 2 * (1 - t) * t * p1 + t * t * p2)
    return min(vals), max(vals)


def device_svg(m, labels: bool | None = None, ions: dict[str, list[str]] | None = None,
               paths: list[dict] | None = None, marks: dict[str, tuple[str, str]] | None = None,
               hi: set[str] | None = None, crossed: set[str] | None = None,
               hi_ions: set[str] | None = None, fit: tuple[float, float] | None = None) -> str:
    """The machine as the system holds it: every node of the expanded graph at its position,
    every segment as a line.  Sites are discs coloured by zone, lattice junctions small dark
    squares, and a site where three or more axes meet gets a dark ring.  Drawn straight from
    `m.arch.device`, so the picture cannot disagree with what the verifier walks.  `ions`
    (site -> labels) draws the ions standing in a site as a dark pill above it; `hi_ions`
    names the pills to draw in green.  `paths` ({nodes, color, label, dashed}) draws arrows
    through node positions, `marks` (site -> (text, colour)) writes a note under a site,
    `hi` rings a site in green and `crossed` strikes it out in red.  `fit` (width, height)
    draws the machine as large as it fits, centred, in a box of exactly that size, so the
    figures of a row come out the same height with their labels the same size."""
    dev = m.arch.device
    nodes, segs = dev.nodes, dev.segments
    if not nodes:
        return ""
    deg = {n: 0 for n in nodes}
    for s in segs.values():
        for e in s.ends:
            deg[e] = deg.get(e, 0) + 1
    xs = [n.pos[0] for n in nodes.values()]
    ys = [n.pos[1] for n in nodes.values()]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    w, h = max(x1 - x0, 0.5), max(y1 - y0, 0.2)
    if labels is None:
        labels = len(nodes) <= 40
    pad = 34 if labels else 18
    lab = 14 if labels else 0
    # A rail is bowed only where drawn straight it would run THROUGH a node it does not touch,
    # by the studio's rule.  It was every segment longer than 1.5, which bowed dual3's outer
    # loop, whose sides pass no node, out of the drawing's box (reader comment, 2026-10-29).
    way = _rails_in_the_way(nodes, segs)

    def bows(X, Y, scale):
        """segment id -> (ax, ay, qx, qy, bx, by): each bowed rail's quadratic, on the screen."""
        cx0, cy0 = X((x0 + x1) / 2), Y((y0 + y1) / 2)
        got = {}
        for sid, nid in way.items():
            a, b = nodes[segs[sid].ends[0]], nodes[segs[sid].ends[1]]
            ax, ay, bx, by = X(a.pos[0]), Y(a.pos[1]), X(b.pos[0]), Y(b.pos[1])
            length = ((a.pos[0] - b.pos[0]) ** 2 + (a.pos[1] - b.pos[1]) ** 2) ** 0.5
            mx, my = (ax + bx) / 2, (ay + by) / 2
            nx, ny = -(by - ay), (bx - ax)
            nl = (nx * nx + ny * ny) ** 0.5 or 1.0
            nx, ny = nx / nl, ny / nl
            # away from the node in the way; one exactly on the chord: away from the centre
            side = (X(nodes[nid].pos[0]) - ax) * nx + (Y(nodes[nid].pos[1]) - ay) * ny
            if side > 1e-6 or (abs(side) <= 1e-6 and (mx - cx0) * nx + (my - cy0) * ny < 0):
                nx, ny = -nx, -ny
            bow = min(0.45 * length * scale, 90.0)
            got[sid] = (ax, ay, mx + nx * bow, my + ny * bow, bx, by)
        return got

    def beyond(scale):
        """How far the bowed rails' ink reaches past the nodes' box: left, right, top, bottom."""
        X0 = lambda x: (x - x0) * scale
        Y0 = lambda y: (y1 - y) * scale
        half = max(2.0, max(3.5, min(11.0, scale * 0.13)) * 0.55) / 2 + 1
        el = er = et = eb = 0.0
        for ax, ay, qx, qy, bx, by in bows(X0, Y0, scale).values():
            lo, hi_ = _quad_span(ax, qx, bx)
            el, er = max(el, half - lo), max(er, hi_ + half - (x1 - x0) * scale)
            lo, hi_ = _quad_span(ay, qy, by)
            et, eb = max(et, half - lo), max(eb, hi_ + half - (y1 - y0) * scale)
        return el, er, et, eb

    if fit:
        # as large as the box allows, the bowed rails included, centred in it
        W, H = float(fit[0]), float(fit[1])
        scale = min(150.0, (W - 2 * pad) / w, (H - 2 * pad - lab) / h)
        for _ in range(8):
            el, er, et, eb = beyond(scale)
            bw = (x1 - x0) * scale + max(pad, el) + max(pad, er)
            bh = (y1 - y0) * scale + max(pad, et) + max(pad + lab, eb)
            k = min(W / bw, H / bh)
            if k >= 1.0:
                break
            scale *= 0.995 * k
        ox, oy = (W - bw) / 2 + max(pad, el), (H - bh) / 2 + max(pad, et)
    else:
        scale = min(150.0, 820.0 / w, 420.0 / h)
        W, H = w * scale + 2 * pad, h * scale + 2 * pad + lab
        # a bowed rail never leaves the box: the margin grows on the side it bows to
        el, er, et, eb = beyond(scale)
        ml, mr = max(0.0, el - pad), max(0.0, er - (W - pad - (x1 - x0) * scale))
        mt, mb = max(0.0, et - pad), max(0.0, eb - (H - pad - (y1 - y0) * scale))
        W, H = W + ml + mr, H + mt + mb
        ox, oy = pad + ml, pad + mt
    r = max(3.5, min(11.0, scale * 0.13))
    X = lambda x: ox + (x - x0) * scale
    Y = lambda y: oy + (y1 - y) * scale        # y up on the device, down on the screen
    # a small device is drawn at its natural size, centred; a big one fills the column
    out = [f'<svg viewBox="0 0 {W:.0f} {H:.0f}" style="max-width:{W:.0f}px;margin:0 auto" xmlns="http://www.w3.org/2000/svg" '
           f'font-family="ui-sans-serif,system-ui,sans-serif" role="img" aria-label="the machine {html.escape(m.name)}">']
    sw = max(2.0, r * 0.55)
    bowed = bows(X, Y, scale)
    for sid, s in segs.items():
        a, b = nodes[s.ends[0]], nodes[s.ends[1]]
        ax, ay, bx, by = X(a.pos[0]), Y(a.pos[1]), X(b.pos[0]), Y(b.pos[1])
        if sid in bowed:
            _, _, qx, qy, _, _ = bowed[sid]
            out.append(f'<path d="M{ax:.1f} {ay:.1f}Q{qx:.1f} {qy:.1f} {bx:.1f} {by:.1f}" fill="none" '
                       f'stroke="#cfceca" stroke-width="{sw:.1f}" stroke-linecap="round"/>')
        else:
            out.append(f'<line x1="{ax:.1f}" y1="{ay:.1f}" x2="{bx:.1f}" y2="{by:.1f}" stroke="#cfceca" stroke-width="{sw:.1f}" stroke-linecap="round"/>')
    for nid, n in nodes.items():
        cx, cy = X(n.pos[0]), Y(n.pos[1])
        if n.kind == "junction":
            s2 = r * 0.9
            out.append(f'<rect x="{cx - s2:.1f}" y="{cy - s2:.1f}" width="{2 * s2:.1f}" height="{2 * s2:.1f}" rx="2" fill="#1c2a4a"/>')
        else:
            fill = ZONE_HEX.get(n.zone_type or "", "#8a8985")
            ring = f' stroke="#1c2a4a" stroke-width="{max(1.5, r * 0.28):.1f}"' if deg.get(nid, 0) >= 3 else ' stroke="#fff" stroke-width="1.5"'
            out.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="{fill}"{ring}/>')
        if labels:
            out.append(f'<text x="{cx:.1f}" y="{cy + r + 12:.1f}" font-size="10.5" text-anchor="middle" fill="#52514e">{html.escape(nid)}</text>')
        if hi and nid in hi:
            out.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r + 5:.1f}" fill="none" stroke="#0b7a4b" stroke-width="2.5"/>')
        if crossed and nid in crossed:
            k = r + 3
            out.append(f'<path d="M{cx - k:.1f} {cy - k:.1f}L{cx + k:.1f} {cy + k:.1f}M{cx + k:.1f} {cy - k:.1f}L{cx - k:.1f} {cy + k:.1f}" stroke="#c62828" stroke-width="2.5" fill="none"/>')
        if marks and nid in marks:
            text, col = marks[nid]
            out.append(f'<text x="{cx:.1f}" y="{cy + r + 24:.1f}" font-size="9.5" font-weight="600" text-anchor="middle" fill="{col}">{html.escape(text)}</text>')
        if ions and nid in ions:
            text = " ".join(ions[nid])
            pw = 8 + 7 * len(text)
            fill = "#0b7a4b" if hi_ions and any(i in hi_ions for i in ions[nid]) else "#1c2a4a"
            out.append(f'<rect x="{cx - pw / 2:.1f}" y="{cy - r - 19:.1f}" width="{pw:.1f}" height="15" rx="7.5" fill="{fill}"/>'
                       f'<text x="{cx:.1f}" y="{cy - r - 8:.1f}" font-size="10.5" font-weight="700" text-anchor="middle" fill="#fff">{html.escape(text)}</text>')
    for p in paths or []:
        _SVG_SEQ[0] += 1
        mid = f"ah{_SVG_SEQ[0]}"
        col = p.get("color", "#1c2a4a")
        pts = [(X(nodes[n].pos[0]), Y(nodes[n].pos[1])) for n in p["nodes"] if n in nodes]
        if len(pts) < 2:
            continue
        # stop short of the last node so the arrowhead sits on its rim
        (ax, ay), (bx, by) = pts[-2], pts[-1]
        L = ((bx - ax) ** 2 + (by - ay) ** 2) ** 0.5 or 1.0
        pts[-1] = (bx - (bx - ax) / L * (r + 3), by - (by - ay) / L * (r + 3))
        d = "M" + "L".join(f"{x:.1f} {y:.1f}" for x, y in pts)
        dash = ' stroke-dasharray="5 4"' if p.get("dashed") else ""
        out.append(f'<defs><marker id="{mid}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
                   f'<path d="M0 0L10 5L0 10z" fill="{col}"/></marker></defs>'
                   f'<path d="{d}" fill="none" stroke="{col}" stroke-width="{p.get("width", 2.6)}" stroke-linejoin="round"{dash} marker-end="url(#{mid})"/>')
        if p.get("label"):
            mx = sum(x for x, _ in pts) / len(pts)
            my = sum(y for _, y in pts) / len(pts)
            lab = html.escape(p["label"])
            out.append(f'<rect x="{mx - 3.5 * len(lab) - 3:.1f}" y="{my - 16:.1f}" width="{7 * len(lab) + 6:.1f}" height="14" rx="4" fill="#fff" opacity="0.9"/>'
                       f'<text x="{mx:.1f}" y="{my - 5:.1f}" font-size="10" font-weight="700" text-anchor="middle" fill="{col}">{lab}</text>')
    out.append("</svg>")
    return "".join(out)


def zone_legend(m) -> str:
    zones = sorted({n.zone_type for n in m.arch.device.nodes.values() if n.zone_type})
    items = "".join(f'<span><i style="background:{ZONE_HEX.get(z, "#8a8985")}"></i>{html.escape(z)}</span>' for z in zones)
    dev = m.arch.device
    bare = [nid for nid, n in dev.nodes.items() if n.kind == "junction"]
    if bare:
        what = "corner junction" if all(dev.is_bend(nid) for nid in bare) else "lattice junction"
        items += f'<span><i style="background:#1c2a4a"></i>{what}</span>'
    return f'<div class="legend zones">{items}<span><i style="background:#fff;border:2px solid #1c2a4a;width:8px;height:8px"></i>a site where three or more axes meet</span></div>'
