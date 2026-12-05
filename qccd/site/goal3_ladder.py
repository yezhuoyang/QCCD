"""Goal 3's noise ladder on board/goal3/: the gap between the logical error rate a uniform noise model
predicts and the one the paper's full error model gives, factor by factor (goals/goal3/ladder.py,
`qccd.qec.noise_ladder`).

For the selected code, three views of `goals/goal3/results/ladder/<code>.jsonl`:

* the ladder: each family's case from the uniform model of a resource estimate to the full model, one
  factor switched on a step, the shuttling factors last and shaded, with uniform p = 1e-3 and 1e-4 as
  reference lines;
* leave one out: how much each factor multiplies the full model's rate, order-free;
* the shuttling speed (`results/ladder/speed/<code>.jsonl`): each case compiled again at each speed,
  under the full model and with free, cold transport, and its time per round.

The section is part of the Goal 3 page's script (`SCRIPT` in goal3.py inlines `JS` and calls
`ladder(c)` when a code is drawn), so it uses the page's own chart helpers and tooltip.
"""

from __future__ import annotations

import json
from pathlib import Path

__all__ = ["data", "SECTION", "JS", "CSS"]

GOAL = Path(__file__).resolve().parents[2] / "goals" / "goal3"
RESULTS = GOAL / "results" / "ladder"


def _rows(f: Path) -> list[dict]:
    if not f.exists():
        return []
    out = []
    for ln in f.read_text(encoding="utf-8").splitlines():
        if ln.strip():
            out.append(json.loads(ln))
    return out


def _rate(r: dict) -> list:
    """[per round, 95% low, 95% high, failing shots, shots, ms per round, coolings, mean n-bar a two-ion
    gate meets] (None where a step has no such number: the logical circuit's)."""
    ler = r.get("ler") or {}
    t = r.get("T_round_ms")
    nb = r.get("nbar_mean_at_ms")
    return [ler.get("per_round"), ler.get("per_round_lo"), ler.get("per_round_hi"), ler.get("errors"),
            ler.get("shots"), round(t, 4) if isinstance(t, (int, float)) else None,
            r.get("cools", r.get("n_cool")), round(nb, 6) if isinstance(nb, (int, float)) else None]


def data(code: str, fams: list[str]) -> dict | None:
    """The code's ladder for the page, or None when it has not been run."""
    from ..qec import noise_ladder as L
    every = _rows(RESULTS / f"{code}.jsonl")
    rows = [r for r in every if r.get("status") == "ok"]
    if not rows:
        return None
    # a step that could not be compiled (a recompiled counterfactual that breaks its family's rules): why
    failed = {(r["family"], r["point"], r["gate_set"], r["step"]): r.get("why", "") for r in every
              if r.get("status") == "compile_failed"}
    steps = L.steps() + L.leave_one_out() + L.recompiles()
    by: dict = {}
    for r in rows:                                     # the last row of a (case, step) wins
        by.setdefault(r["family"], {}).setdefault((r["point"], r["gate_set"]), {})[r["step"]] = r
    out_f: dict = {}
    for fam in fams:
        cases = by.get(fam)
        if not cases:
            continue
        # one case a family: the one with the most steps sampled (a family run at several sizes shows its first)
        (point, gs), mine = max(cases.items(), key=lambda kv: len(kv[1]))
        any_row = next(iter(mine.values()))
        out_f[fam] = {"n": point, "gs": gs, "T": any_row.get("T_round_ms_final"),
                      "r": {k: _rate(r) for k, r in mine.items()},
                      "x": {k[3]: w.split(": ", 1)[-1] for k, w in failed.items() if k[:3] == (fam, point, gs)}}
    if not out_f:
        return None
    out = {"steps": [{"k": s.key, "lab": s.label, "tr": s.track, "ref": s.reference, "kind": s.kind,
                      "on": list(s.on)} for s in steps],
           "factors": [{"k": f.key, "lab": f.label, "about": f.about, "tr": f.transport} for f in L.FACTORS],
           "fams": out_f, "rounds": next(iter(rows))["rounds"],
           "decoder": (next(iter(rows)).get("ladder_budget") or {}).get("decoder", "")}
    sp = _speed(code, fams)
    if sp:
        out["speed"] = sp
    return out


def _speed(code: str, fams: list[str]) -> dict | None:
    rows = [r for r in _rows(RESULTS / "speed" / f"{code}.jsonl") if r.get("status") == "ok"]
    if not rows:
        return None
    vs = sorted({float(r["speed_m_s"]) for r in rows})
    by: dict = {}
    for r in rows:
        by.setdefault(r["family"], {}).setdefault(r["point"], {})[(float(r["speed_m_s"]), r["step"])] = r
    out = {}
    for fam in fams:
        if fam not in by:
            continue
        point, mine = max(by[fam].items(), key=lambda kv: len(kv[1]))
        out[fam] = {"n": point,
                    "full": [_rate(mine[(v, "full")]) if (v, "full") in mine else None for v in vs],
                    "free": [_rate(mine[(v, "-transport")]) if (v, "-transport") in mine else None for v in vs]}
    return {"v": [int(v) if v.is_integer() else v for v in vs], "fams": out} if out else None


CSS = """
.g3 .g3l-head{font:15px/1.55 var(--sans);color:var(--ink);margin:6px 0 8px}
.g3 .g3l-head b{font-weight:600}
.g3-panel .band{fill:#f3efe4}
.g3-panel text.band-l{fill:#7a6a3d;font-weight:600;font-size:11px}
.g3-panel .refl{stroke:#8f8e88;stroke-width:1.5;stroke-dasharray:5 4}
.g3-panel text.refl-l{fill:var(--ink2);font-size:11px}
.g3-panel .one{stroke:#8f8e88;stroke-width:1}
.g3-panel .dash{stroke-dasharray:6 4}
.g3 td.g3l-step{min-width:220px}
.g3 td.g3l-tr{background:#faf7ef}
.g3 tr.g3l-sec td{font-weight:600;color:var(--head);background:var(--paper);border-bottom:1px solid var(--line)}
.g3 .g3l-x{color:var(--ink2);font-size:12px}
"""


SECTION = (
    '<details id="g3-ladbox" open hidden><summary>The gap a uniform noise model leaves: factor by factor</summary>'
    '<p class="g3l-head" id="g3-lad-head"></p>'
    "<p>Resource estimates usually simulate a code&rsquo;s circuit with one probability p, 10<sup>&minus;3</sup> or "
    "10<sup>&minus;4</sup>, on every gate, readout, reset and idle step. Here each family&rsquo;s fastest machine "
    "is taken from that uniform model to the paper&rsquo;s full error model, the one Goal 3 is graded by, one "
    "factor at a time. Every step after the first two runs the same compiled program. The shaded steps are what "
    "shuttling costs: its time, which every other ion spends idling, and its heat, which the next two-ion gate "
    "pays for.</p>"
    '<div class="g3-panels" id="g3-lad"></div><div class="g3-key" id="g3-lad-key"></div>'
    '<details><summary>Every step as a table</summary><div id="g3-lad-table"></div></details>'
    '<div id="g3-lad-speedbox" hidden><div class="g3-panels" id="g3-lad-speed"></div>'
    '<div class="g3-key" id="g3-lad-speed-key"></div></div>'
    "<details><summary>How the ladder is built</summary>"
    "<p><b>The logical circuit (the first steps).</b> The code&rsquo;s own CNOT circuit, each operation scheduled "
    "as soon as its qubits are free. Under the uniform model every gate, readout, reset and idle qubit in a layer "
    "takes probability p: DEPOLARIZE1 or DEPOLARIZE2 after a gate, a flip on a readout or after a reset, and "
    "DEPOLARIZE1 on every idle qubit. The steps are the uniform model at p = 10<sup>&minus;3</sup> and "
    "10<sup>&minus;4</sup> (the dashed lines), at the Helios two-qubit gate&rsquo;s p = 6.74 &times; "
    "10<sup>&minus;4</sup>, and then each operation at its own probability from the paper&rsquo;s table, with no "
    "idle noise.</p>"
    "<p><b>The compiled program (every later step).</b> The program each case compiled to in the final run, on "
    "its machine. Its circuit at the last step is the campaign&rsquo;s circuit, byte for byte. The first program "
    "step charges only the native gates, preparation and readout, with transport that takes no time and leaves "
    "no heat. Each later step switches one factor on. The noise channels (gate leakage, crosstalk, idle "
    "dephasing and idle leakage) are switched in the noise text. Time and heat are switched on the priced "
    "machine: rails at 4 m/s, split and merge, in-chain swap, cooling, junction heat, and the background&rsquo;s "
    "29 quanta a second. A linear shuttle has no heat row of its own: in the paper&rsquo;s table its "
    "&kappa;<sub>lin</sub>d = &Gamma;<sub>bg</sub>d/v is background heating over the shuttle&rsquo;s time. So it "
    "comes with &ldquo;shuttle time&rdquo; once background heating is on.</p>"
    "<p><b>Why the heat steps change nothing.</b> The compiler cools before any two-ion gate whose ions exceed "
    "n&#772; = 1, the paper&rsquo;s policy (its Fig. 3). A split and a merge alone leave 2 quanta, so nearly every "
    "gate after a transport is cooled first, and the heat a gate meets is about 10<sup>&minus;3</sup> quanta. "
    "On the fixed program, heat therefore costs nothing at the gate. Its whole cost is the coolings, 3 ms each, "
    "shown as the &ldquo;cooling time&rdquo; step.</p>"
    "<p><b>Compiled again.</b> Two more cases are compiled again: one on a machine whose transport leaves no "
    "heat, one with no heat at all. The cooling pass then drops the coolings it no longer needs. Each is judged "
    "by the full model on its own machine. Cold transport need not help. With the background&rsquo;s heat still "
    "on, the compiler cools only when a gate&rsquo;s ions near n&#772; = 1. Such a gate pays up to 9.5 &times; "
    "10<sup>&minus;4</sup> more (Eq. 2), more than the cooled gate&rsquo;s own error. The frequent coolings that "
    "transport heat forces keep the gates cold. Helios cools after every move by its own rule (HS7, a pair "
    "cooled since it last moved), whatever the heat, so its programs compiled this way break that rule and are "
    "not sampled.</p>"
    "<p><b>Order.</b> A factor&rsquo;s step depends on what is already on. The leave-one-out chart is the view "
    "that does not depend on order: the full model&rsquo;s rate divided by its rate without one factor.</p>"
    "<p><b>What is held fixed.</b> The program is fixed, including the coolings it compiled with. The speed "
    "charts are the exception: there each case is compiled again at each speed, because the cooling pass reads "
    "the heat. Leakage is folded into depolarizing noise, as the graded model folds it (App. B). The "
    "table&rsquo;s leakage with repump, skipped gates and random readout would need a leakage simulator, and "
    "is not in this ladder.</p>"
    "<p><b>Sampling.</b> Each step is sampled with the release&rsquo;s decoder and seed, until 200 shots fail "
    "or the shot budget runs out. A step with no failing shot is drawn hollow, at its 95% upper bound.</p>"
    "</details></details>"
)


JS = r"""
  // ---- the noise ladder (qccd/site/goal3_ladder.py): uniform model -> the paper's full model
  var LAD_TR = '#f3efe4';
  function ladRate(r){ return r ? (r[3] > 0 ? r[0] : r[2]) : null; }          // no failing shot: the 95% upper bound
  function ladTxt(r){ if (!r) return 'not run'; return (r[3] > 0 ? '' : '< ') + sci(r[3] > 0 ? r[0] : r[2]); }
  function ladX(a, b){ var x = ladRate(a), y = ladRate(b); if (!(x > 0) || !(y > 0)) return '';
    var v = x / y; return v >= 1 ? '×' + (v >= 10 ? v.toFixed(0) : v.toFixed(2)) : '÷' + (1 / v >= 10 ? (1 / v).toFixed(0) : (1 / v).toFixed(2)); }
  // a log-y chart over categories or a log x; series: {name, col, vals: [rate rows or numbers], dash, raw}
  function ladChart(host, o){
    var W = o.W || 760, Hh = o.H || 330, L = 62, R = o.R || 120, T = 14, B = o.B || 44;
    var box = H('div', 'g3-panel'); box.appendChild(H('h3', null, o.title)); host.appendChild(box);
    var svg = E('svg', {viewBox: '0 0 ' + W + ' ' + Hh, role: 'img', 'aria-label': o.title}); box.appendChild(svg);
    var val = function(v){ return o.raw ? v : ladRate(v); };
    var vals = []; o.series.forEach(function(s){ s.vals.forEach(function(v){ var u = val(v); if (u > 0) vals.push(u); }); });
    (o.refs || []).forEach(function(r){ vals.push(r.v); });
    if (!vals.length) { svg.appendChild(E('text', {x: W / 2, y: Hh / 2, 'text-anchor': 'middle'}, 'No run yet.')); return; }
    var lo = Math.log10(Math.min.apply(null, vals)), hi = Math.log10(Math.max.apply(null, vals));
    var pad = Math.max(0.1, (hi - lo) * 0.08); lo -= pad; hi += pad;
    var n = o.xs.length, xlog = !!o.xlog, xlo = xlog ? Math.log10(o.xs[0]) : 0, xhi = xlog ? Math.log10(o.xs[n - 1]) : n - 1;
    function x(j){ var u = xlog ? Math.log10(o.xs[j]) : j; return L + (W - L - R) * (xhi > xlo ? (u - xlo) / (xhi - xlo) : 0.5); }
    function y(v){ return T + (Hh - T - B) * (1 - (Math.log10(v) - lo) / (hi - lo)); }
    if (o.band) {                                        // the shuttling steps
      var x0 = x(o.band[0]) - (x(1) - x(0)) / 2, x1 = Math.min(W - R, x(o.band[1]) + (x(1) - x(0)) / 2);
      svg.appendChild(E('rect', {x: x0, y: T, width: x1 - x0, height: Hh - T - B, 'class': 'band'}));
      svg.appendChild(E('text', {x: (x0 + x1) / 2, y: Hh - B - 6, 'text-anchor': 'middle', 'class': 'band-l'}, o.bandLabel));
    }
    var subs = hi - lo < 2.2 ? [1, 2, 5] : [1];
    for (var d = Math.floor(lo); d <= Math.ceil(hi); d++) subs.forEach(function(m){
      var v = m * Math.pow(10, d), lv = Math.log10(v); if (lv < lo || lv > hi) return;
      svg.appendChild(E('line', {x1: L, x2: W - R, y1: y(v), y2: y(v), 'class': 'gr'}));
      svg.appendChild(E('text', {x: L - 6, y: y(v) + 3.5, 'text-anchor': 'end'},
        o.fmt ? o.fmt(v) : (m === 1 ? '' : m + '×') + '10' + sup(d)));
    });
    svg.appendChild(E('line', {x1: L, x2: L, y1: T, y2: Hh - B, 'class': 'ax'}));
    svg.appendChild(E('line', {x1: L, x2: W - R, y1: Hh - B, y2: Hh - B, 'class': 'ax'}));
    svg.appendChild(E('text', {x: 14, y: T + (Hh - T - B) / 2, transform: 'rotate(-90 14 ' + (T + (Hh - T - B) / 2) + ')',
      'text-anchor': 'middle'}, o.ylab));
    o.xs.forEach(function(v, j){
      if (o.xrot) svg.appendChild(E('text', {x: x(j), y: Hh - B + 12, 'text-anchor': 'end',
        transform: 'rotate(-38 ' + x(j) + ' ' + (Hh - B + 12) + ')'}, o.xlab[j]));
      else svg.appendChild(E('text', {x: x(j), y: Hh - B + 15, 'text-anchor': 'middle'}, String(o.xlab ? o.xlab[j] : v)));
    });
    if (o.xtitle) svg.appendChild(E('text', {x: L + (W - L - R) / 2, y: Hh - B + 33, 'text-anchor': 'middle'}, o.xtitle));
    (o.refs || []).forEach(function(r){
      svg.appendChild(E('line', {x1: L, x2: W - R, y1: y(r.v), y2: y(r.v), 'class': 'refl'}));
      svg.appendChild(E('text', {x: L + 6, y: y(r.v) - 4, 'class': 'refl-l'}, r.label));
    });
    var hair = E('line', {x1: 0, x2: 0, y1: T, y2: Hh - B, 'class': 'xh'}); svg.appendChild(hair);
    var ends = [], named = o.series.filter(function(s){ return s.name; }).length;
    o.series.forEach(function(s, si){
      var ps = [], dx = o.dots ? (si - (o.series.length - 1) / 2) * Math.min(7, (x(1) - x(0)) * 0.7 / o.series.length) : 0;
      s.vals.forEach(function(v, j){ var u = val(v); if (u > 0) ps.push([x(j) + dx, y(u), o.raw || v[3] > 0]); });
      if (ps.length > 1 && !o.dots) svg.appendChild(E('path', {d: 'M' + ps.map(function(p){ return p[0].toFixed(1) + ' ' + p[1].toFixed(1); }).join('L'),
        'class': 'ln' + (s.dash ? ' dash' : ''), stroke: s.col}));
      ps.forEach(function(p){ svg.appendChild(p[2]
        ? E('circle', {cx: p[0], cy: p[1], r: 4.5, fill: s.col, 'class': 'mk'})
        : E('circle', {cx: p[0], cy: p[1], r: 4, fill: '#fff', stroke: s.col, 'stroke-width': 2})); });
      if (o.endLabels && s.name && ps.length) ends.push({x: ps[ps.length - 1][0] + 9, y: ps[ps.length - 1][1] + 4, t: s.name});
    });
    // the series' names at their ends, pushed apart so none overlaps another
    ends.sort(function(a, b){ return a.y - b.y; });
    for (var k = 1; k < ends.length; k++) if (ends[k].y - ends[k - 1].y < 13) ends[k].y = ends[k - 1].y + 13;
    var over = ends.length ? ends[ends.length - 1].y - (Hh - B + 4) : 0;
    if (over > 0) ends.forEach(function(e){ e.y -= over; });
    ends.forEach(function(e){ svg.appendChild(E('text', {x: e.x, y: e.y, 'class': 'fam'}, e.t)); });
    var hit = E('rect', {x: L, y: T, width: W - L - R, height: Hh - T - B, fill: 'transparent'}); svg.appendChild(hit);
    hit.addEventListener('pointermove', function(ev){
      var b = svg.getBoundingClientRect(), px = (ev.clientX - b.left) * W / b.width, j = 0;
      for (var k = 0; k < n; k++) if (Math.abs(x(k) - px) < Math.abs(x(j) - px)) j = k;
      hair.setAttribute('x1', x(j)); hair.setAttribute('x2', x(j)); hair.style.display = 'block';
      tip.textContent = ''; o.tip(j); tip.style.display = 'block'; move(ev);
    });
    hit.addEventListener('pointerleave', function(){ hair.style.display = 'none'; hide(); });
  }
  function ladRow(name, col, txt){ var row = H('div', 'row'), sw = H('i'); sw.style.background = col;
    row.appendChild(sw); row.appendChild(document.createTextNode(name)); row.appendChild(H('b', null, txt)); return row; }
  function ladder(c){
    var boxEl = document.getElementById('g3-ladbox'), Lr = c.ladder;
    boxEl.hidden = !Lr;
    var host = document.getElementById('g3-lad'), key = document.getElementById('g3-lad-key'),
        tb = document.getElementById('g3-lad-table'), head = document.getElementById('g3-lad-head'),
        sbox = document.getElementById('g3-lad-speedbox'), shost = document.getElementById('g3-lad-speed'),
        skey = document.getElementById('g3-lad-speed-key');
    [host, key, tb, head, shost, skey].forEach(function(el){ el.textContent = ''; });
    sbox.hidden = true;
    if (!Lr) return;
    var fams = D.families.filter(function(f){ return Lr.fams[f]; });
    var refs = Lr.steps.filter(function(s){ return s.ref; }), lad = Lr.steps.filter(function(s){ return !s.ref && s.kind === 'ladder'; }),
        loo = Lr.steps.filter(function(s){ return s.kind === 'loo'; }),
        rec = Lr.steps.filter(function(s){ return s.kind === 'recompile'; });
    var recLab = {cold_transport: 'transport heat (compiled again)', no_heat: 'all heat (compiled again)'};
    function looLab(s){ return s.k === '-transport' ? 'all of shuttling' : recLab[s.k] || fac[s.k.slice(1)].lab; }
    function looTr(s){ return s.k === '-transport' || !!recLab[s.k] || fac[s.k.slice(1)].tr; }
    var fac = {}; Lr.factors.forEach(function(f){ fac[f.k] = f; });
    var full = lad[lad.length - 1].k, free = '-transport';
    var trIdx = lad.map(function(s, j){ return s.tr === 'program' && s.on.length && fac[s.on[s.on.length - 1]].tr ? j : -1; })
                   .filter(function(j){ return j >= 0; });
    var short = function(s){ if (s.k === 'uniform_helios') return 'Uniform, Helios 2Q p';
      if (s.k === 'circuit_helios') return 'Per-operation p (circuit)';
      if (s.k === 'program') return 'Native program'; return '+ ' + fac[s.on[s.on.length - 1]].lab.toLowerCase(); };
    // the uniform references are the logical circuit's: the same for every family
    var f0 = Lr.fams[fams[0]], refLines = refs.map(function(s){ var r = f0.r[s.k];
      return r && ladRate(r) > 0 ? {v: ladRate(r), label: s.lab.replace('Uniform ', 'uniform ')} : null; }).filter(Boolean);
    // the headline: how far the full model is from the uniform estimates, and how much of it is shuttling
    function firm(r){ return r && r[3] >= 20 ? r[0] : r ? r[2] : null; }     // under 20 failing shots: the 95% upper bound
    var few = ['uniform_0.001', 'uniform_0.0001'].filter(function(k){ var r = f0.r[k]; return r && r[3] < 20; });
    var gaps = fams.map(function(f){ var r = Lr.fams[f].r; return [f, ladRate(r[full]), ladRate(r[free]), firm(r['uniform_0.001']), firm(r['uniform_0.0001'])]; })
                   .filter(function(g){ return g[1] > 0; });
    if (gaps.length) {
      var rng = function(a){ a = a.filter(function(v){ return v > 0 && isFinite(v); }); if (!a.length) return '';
        var mn = Math.min.apply(null, a), mx = Math.max.apply(null, a),
            fx = function(v){ return v >= 100 ? Number(v.toPrecision(2)).toLocaleString('en-US') : v >= 10 ? v.toFixed(0) : v.toFixed(1); };
        if (mx < 1) { var t = mn; mn = 1 / mx; mx = 1 / t; return (mn.toFixed(1) === mx.toFixed(1) ? fx(mn) : fx(mn) + '–' + fx(mx)) + '× below'; }
        return (mn.toFixed(1) === mx.toFixed(1) ? fx(mn) : fx(mn) + '–' + fx(mx)) + '×'; };
      var u3 = gaps.map(function(g){ return g[1] / g[3]; }), u4 = gaps.map(function(g){ return g[1] / g[4]; }),
          sh = gaps.map(function(g){ return g[2] > 0 ? g[1] / g[2] : NaN; });
      var atl = function(k){ return few.indexOf(k) >= 0 ? 'at least ' : ''; };
      head.appendChild(H('b', null, 'Under the full model, the logical error rate per round on each family’s fastest machine is '
        + atl('uniform_0.0001') + rng(u4) + ' the uniform p = 10⁻⁴ estimate, and ' + atl('uniform_0.001') + rng(u3) + ' the p = 10⁻³ one. '));
      if (few.length) head.appendChild(document.createTextNode('(The uniform p = ' + few.map(function(k){ return k.slice(8); }).join(' and ')
        + ' rate has fewer than 20 failing shots, so it enters by its 95% upper bound.) '));
      head.appendChild(document.createTextNode('Shuttling alone (the shaded steps) multiplies it by ' + rng(sh) +
        ' over the same program with free, cold transport.'));
      head.appendChild(document.createTextNode(' Transport heat almost never reaches a gate, because the compiler cools first; '
        + 'its cost is the coolings, 3 ms each, which every ion idles through.'));
    }
    // 1. the ladder
    ladChart(host, {title: 'Logical error rate per round, one factor switched on at a time', ylab: 'logical error rate per round',
      xs: lad.map(function(_, j){ return j; }), xlab: lad.map(short), xrot: true, B: 150, refs: refLines, endLabels: true,
      band: trIdx.length ? [trIdx[0], trIdx[trIdx.length - 1]] : null, bandLabel: 'shuttling',
      series: fams.map(function(f){ return {name: f, col: D.series[f], vals: lad.map(function(s){ return Lr.fams[f].r[s.k]; })}; }),
      tip: function(j){ var s = lad[j], f1 = s.on.length ? fac[s.on[s.on.length - 1]] : null;
        tip.appendChild(H('b', null, s.lab));
        if (f1 && s.k !== 'program') tip.appendChild(H('div', 'm', f1.about));
        fams.forEach(function(f){ var r = Lr.fams[f].r, prev = j ? r[lad[j - 1].k] : null;
          tip.appendChild(ladRow(f, D.series[f], ladTxt(r[s.k]) + (prev ? '  ' + ladX(r[s.k], prev) : ''))); });
        tip.appendChild(H('div', 'm', 'logical error rate per round; × is the change from the step before')); }});
    // 2. leave one out: what each factor multiplies the full model's rate by
    var rows = loo.concat(rec);
    ladChart(host, {title: 'What each factor multiplies the full model’s rate by (the full model, divided by it without the factor)',
      ylab: '× the logical error rate', raw: true, xs: rows.map(function(_, j){ return j; }), B: 150, R: 120,
      xlab: rows.map(looLab), xrot: true, dots: true,
      fmt: function(v){ return '×' + (+v.toPrecision(2)); },
      band: (function(){ var t = rows.map(function(s, j){ return looTr(s) ? j : -1; }).filter(function(j){ return j >= 0; });
        return t.length ? [t[0], t[t.length - 1]] : null; })(), bandLabel: 'shuttling',
      refs: [{v: 1, label: '×1: no effect'}],
      series: fams.map(function(f){ var r = Lr.fams[f].r;
        return {name: f, col: D.series[f], vals: rows.map(function(s){ var a = ladRate(r[full]), b = ladRate(r[s.k]); return a > 0 && b > 0 ? a / b : null; })}; }),
      tip: function(j){ var s = rows[j]; tip.appendChild(H('b', null, s.lab));
        fams.forEach(function(f){ var r = Lr.fams[f].r; tip.appendChild(ladRow(f, D.series[f], ladX(r[full], r[s.k]) + '  (' + ladTxt(r[s.k]) + ')')); });
        tip.appendChild(H('div', 'm', 'the full model’s rate over the rate without it; in brackets, the rate without it')); }});
    fams.forEach(function(f){
      var s = H('span'), sw = E('svg', {width: 12, height: 12}); sw.appendChild(E('circle', {cx: 6, cy: 6, r: 5, fill: D.series[f]}));
      s.appendChild(sw); s.appendChild(document.createTextNode(f + ': ' + Lr.fams[f].n + (Lr.fams[f].T ? ', ' + ms(Lr.fams[f].T) + ' ms a round' : '')));
      key.appendChild(s);
    });
    var hol = H('span'), hs = E('svg', {width: 12, height: 12}); hs.appendChild(E('circle', {cx: 6, cy: 6, r: 4, fill: '#fff', stroke: GREY, 'stroke-width': 2}));
    hol.appendChild(hs); hol.appendChild(document.createTextNode('no failing shot: its 95% upper bound')); key.appendChild(hol);
    // 3. the table
    var tw = H('div', 'tw'), t = H('table'), hd = H('tr');
    hd.appendChild(H('th', null, 'step'));
    fams.forEach(function(f){ hd.appendChild(H('th', null, f + ', ' + Lr.fams[f].n)); });
    t.appendChild(hd);
    function sec(txt){ var tr = H('tr', 'g3l-sec'), td = H('td', null, txt); td.colSpan = fams.length + 1; tr.appendChild(td); t.appendChild(tr); }
    function line(s, prevKey, cmp){
      var tr = H('tr'), td = H('td', 'g3l-step', s.lab);
      if (s.on.length && fac[s.on[s.on.length - 1]] && fac[s.on[s.on.length - 1]].tr && s.kind === 'ladder') td.className += ' g3l-tr';
      tr.appendChild(td);
      fams.forEach(function(f){ var r = Lr.fams[f].r, v = r[s.k], cell = H('td', 'n'), why = (Lr.fams[f].x || {})[s.k];
        cell.appendChild(document.createTextNode(why ? 'not compiled' : ladTxt(v)));
        if (why) cell.appendChild(H('small', 'iv', 'breaks ' + why));
        if (v && v[3] > 0) cell.appendChild(H('small', 'iv', sci(v[1]) + ' to ' + sci(v[2]) + ' · ' + v[3] + '/' + Number(v[4]).toLocaleString()));
        var x = cmp ? cmp(r, s) : (prevKey ? ladX(v, r[prevKey]) : '');
        if (x) cell.appendChild(H('small', 'g3l-x', x));
        if (v && v[5] != null) cell.appendChild(H('small', 'iv', ms(v[5]) + ' ms a round' +
          (v[6] != null ? ' · ' + v[6] + ' coolings' : '') + (v[7] != null ? ' · gate n̄ ' + (+v[7].toPrecision(2)) : '')));
        tr.appendChild(cell); });
      t.appendChild(tr);
    }
    sec('Uniform references (the logical circuit)');
    refs.forEach(function(s){ line(s, null); });
    sec('The ladder: each step adds one factor (× against the step before)');
    lad.forEach(function(s, j){ line(s, j ? lad[j - 1].k : null); });
    sec('Leave one out: the full model without one factor (×: the full model against it)');
    loo.forEach(function(s){ line(s, null, function(r){ return ladX(r[full], r[s.k]); }); });
    if (rec.length) { sec('Compiled again: the cooling pass sees the change, so the coolings it no longer needs are gone (×: the full model against it)');
      rec.forEach(function(s){ line(s, null, function(r){ return ladX(r[full], r[s.k]); }); }); }
    tw.appendChild(t); tb.appendChild(tw);
    tb.appendChild(H('p', 'g3r-why', 'Every rate is per round over ' + Lr.rounds + ' rounds, decoded by ' + (Lr.decoder || 'the release’s decoder') +
      '; under each rate, its 95% interval and failing shots, the change, and the time per round of the program as that step prices it.'));
    // 4. the shuttling speed
    var S = Lr.speed; if (!S) return;
    sbox.hidden = false;
    var sf = fams.filter(function(f){ return S.fams[f]; });
    var vlab = S.v.map(String);
    ladChart(shost, {title: 'Logical error rate per round against the shuttling speed: full model (solid), free and cold transport (dashed)',
      ylab: 'logical error rate per round', xs: S.v, xlog: true, xlab: vlab, xtitle: 'shuttling speed along a rail, m/s', R: 90, endLabels: true,
      series: [].concat.apply([], sf.map(function(f){ return [{name: f, col: D.series[f], vals: S.fams[f].full},
                                                             {name: '', col: D.series[f], vals: S.fams[f].free, dash: true}]; })),
      tip: function(j){ tip.appendChild(H('b', null, S.v[j] + ' m/s'));
        sf.forEach(function(f){ var a = S.fams[f].full[j], b = S.fams[f].free[j];
          tip.appendChild(ladRow(f, D.series[f], ladTxt(a) + (a && b ? '  shuttling ' + ladX(a, b) : ''))); });
        tip.appendChild(H('div', 'm', 'full model; “shuttling ×” is the full model over free, cold transport at this speed')); }});
    ladChart(shost, {title: 'Time per syndrome round against the shuttling speed', ylab: 'ms per round', raw: true, H: 260,
      xs: S.v, xlog: true, xlab: vlab, xtitle: 'shuttling speed along a rail, m/s', R: 90, endLabels: true,
      fmt: function(v){ return String(+v.toPrecision(3)); },
      series: sf.map(function(f){ return {name: f, col: D.series[f], vals: S.fams[f].full.map(function(r){ return r && r[5]; })}; }),
      tip: function(j){ tip.appendChild(H('b', null, S.v[j] + ' m/s'));
        sf.forEach(function(f){ var r = S.fams[f].full[j]; tip.appendChild(ladRow(f, D.series[f], r && r[5] ? ms(r[5]) + ' ms' : 'not run')); }); }});
    sf.forEach(function(f){ var s = H('span'), sw = E('svg', {width: 12, height: 12}); sw.appendChild(E('circle', {cx: 6, cy: 6, r: 5, fill: D.series[f]}));
      s.appendChild(sw); s.appendChild(document.createTextNode(f + ': ' + S.fams[f].n)); skey.appendChild(s); });
    skey.appendChild(H('span', null, 'Each speed is a new compile: the cooling pass reads the heat, so the program changes with the speed. '
      + 'In the paper’s table a shuttle’s heat is the background’s over its time (κ_lin = Γ_bg / v), so a faster shuttle is never '
      + 'hotter here; measured shuttles heat more at high speed (0.36 quanta at 35 m/s, Sterk et al.), which the table does not model.'));
  }
"""
