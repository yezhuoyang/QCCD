"""Goal 3 on the Leaderboard: one code at a time, every architecture (board/goal3/).

For each fixed code (goals/goal3/README.md) two charts: time per round and logical error rate
per round, one column per architecture family.  Each family's best point by that measure is in
colour and named; every other size is grey.  The points are the reference sweep's
(goals/goal3/results: every family at every size the transport deck allows, compiled by the
family's own compiler and judged by its own rule set, minus the Lean step) and the official entries on the code's release,
fetched live from /official/v1/goals/goal3 and drawn as diamonds that open their entry page.
Under them, a table of every rule any point was judged by, family by family and entry by entry
(goals/goal3/rules.json: what each point's rules stage checked), as the Reproduce pages have.

The page is made of the site's own parts: the Leaderboard's "Try your own design" button for
the selected code (leaderboard.board_block), and the user's rule for Leaderboard pages: one
line per section, details in fold-outs.
"""

from __future__ import annotations

import html
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GOAL = ROOT / "goals" / "goal3"

_e = html.escape


def _families():
    """goals/goal3/families.py: the family order and each family's caveat."""
    sys.path.insert(0, str(GOAL))
    try:
        import families
        return list(families.FAMILIES), dict(families.CAVEATS)
    finally:
        sys.path.remove(str(GOAL))


def _size(r: dict) -> float:
    """How large a point's machine is, in its family's own terms: cells, gate zones or traps."""
    p = r.get("params") or {}
    gen = r.get("generator")
    if gen == "grid":
        return p["a"] * p["b"]
    if gen == "wise":
        return p["h"] * p["cx"] * p["cy"]
    if gen == "cyclone":
        return p["x"]
    if gen == "ring":
        # a loop's slots (a junction-corner loop has none in its four corners) and its docks
        return 2 * p.get("width", 0) - (4 if p.get("corners") == "junction" else 0) + p.get("verticals", 0)
    if gen == "helios":
        return 8                           # the fixed floorplan's eight operation zones
    if gen == "lattice":
        return p["a"] * p["b"]
    if gen == "conveyor":
        return p["traps"] * (1 + p["loops"])       # its data traps and its loops' slots
    return 0


#: one colour a family in the speed charts, in the families' fixed order: a categorical palette
#: checked for colour-vision separation on this page's surface (the charts above use one accent
#: and grey; here six lines must be told apart)
SERIES = ("#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300")


def _speed(code: str, fams: list[str]) -> dict | None:
    """goals/goal3/results/speed/<code>.jsonl (goals/goal3/speed.py): each family's best point at
    each shuttling speed, or None where no such run exists."""
    f = GOAL / "results" / "speed" / f"{code}.jsonl"
    if not f.exists():
        return None
    rows: dict = {}
    for ln in f.read_text(encoding="utf-8").splitlines():
        if ln.strip():
            r = json.loads(ln)
            if r.get("status") == "ok" and r.get("speed_m_s") is not None:
                rows[(r["family"], float(r["speed_m_s"]))] = r
    speeds = sorted({v for _, v in rows})
    out = {}
    for fam in fams:
        mine = {v: r for (ff, v), r in rows.items() if ff == fam}
        if mine:
            col = lambda k: [mine[v]["ler"][k] if v in mine else None for v in speeds]      # noqa: E731
            out[fam] = {"n": next(iter(mine.values()))["point"],
                        "gs": next(iter(mine.values())).get("gate_set", "ms"),
                        "t": [round(mine[v]["T_round_ms"], 4) if v in mine else None for v in speeds],
                        "l": col("per_round"), "lo": col("per_round_lo"), "hi": col("per_round_hi")}
    return {"v": [int(v) if float(v).is_integer() else v for v in speeds], "fams": out} if out else None


def data() -> dict | None:
    """Every Goal 3 release with its reference points, or None when this build has none."""
    try:
        from ..workspace.tasks import list_boards
    except Exception:                       # the workspace package is optional for a site build
        return None
    rels = sorted((b for b in list_boards() if b.manifest.get("goal") == "goal3"),
                  key=lambda b: b.manifest.get("order", 0))
    if not rels:
        return None
    fams, caveats = _families()
    # every point's own studio page (goals/goal3/pages.py), served under board/goal3/p/
    pf = GOAL / "pages.json"
    pages = json.loads(pf.read_text(encoding="utf-8")) if pf.exists() else {}
    # every point's "Download and reproduce" zip (goals/goal3/bundles.py), served under board/goal3/z/
    zf = GOAL / "bundles.json"
    zips = json.loads(zf.read_text(encoding="utf-8")) if zf.exists() else {}
    from ..qec.reproduce import decoder_label
    from . import goal3_ladder
    judged = _judged()
    # the same shots decoded a second way (goals/goal3/results/decoders.json), where it was tried
    tf = GOAL / "results" / "decoders.json"
    tried = json.loads(tf.read_text(encoding="utf-8")) if tf.exists() else {}
    codes = []
    for b in rels:
        task = b.manifest["task"]
        code = task.removeprefix("goal3_").removesuffix("_mem")
        spec = b.detectors() or {}
        rows: dict = {}
        f = GOAL / "results" / f"{code}.jsonl"
        for ln in f.read_text(encoding="utf-8").splitlines() if f.exists() else []:
            if ln.strip():
                r = json.loads(ln)
                rows[(r["family"], r["point"])] = r        # the last line of a point wins
        counts = {fam: {"tried": 0, "failed": 0} for fam in fams}
        pts, failed = [], []
        mine = pages.get(code, {})
        for (fam, name), r in sorted(rows.items(), key=lambda kv: _size(kv[1])):
            c = counts.setdefault(fam, {"tried": 0, "failed": 0})
            c["tried"] += 1
            u = {"u": "p/" + mine[name]["page"]} if name in mine else {}
            zz = zips.get(code, {}).get(name)
            if zz:
                u = {**u, "z": "z/" + zz["zip"], "zn": zz["name"]}
            if r.get("status") != "ok":
                c["failed"] += 1
                why = ("breaks " + ", ".join(r["rules_failed"]) + ": " if r.get("rules_failed") else "") + (r.get("why") or "")
                failed.append({"f": fam, "n": name, "why": why[:240], **u, "gs": r.get("gate_set", "ms")})
                continue
            ler = r["ler"]
            pts.append({"f": fam, "n": name, "s": _size(r), "t": round(r["T_round_ms"], 4),
                        "l": ler["per_round"], "lo": ler["per_round_lo"], "hi": ler["per_round_hi"],
                        "e": ler["errors"], "sh": ler["shots"], **u,
                        # the native gate set: the default, MS, unless the row names another
                        "gs": r.get("gate_set", "ms")})
        name, short = b.title.removeprefix("Goal 3: "), _short(b.title)
        # a release is never rewritten, and its text names the board's model; the reference sweep's is the deck's
        about = b.manifest.get("description", "").replace(
            "under qccd-noise@2, with Helios-class physics in which every number is cited",
            "under the team's Helios nominal noise model (qccd-noise@3)")
        codes.append({"task": task, "id": b.id, "code": code, "title": name, "short": short, "about": about,
                      # every point's size, for a campaign's cases (which name their point, not its parameters)
                      "sizes": {n: _size(r) for (_, n), r in rows.items()},
                      # every compiled point's own page (pages.py), so a campaign's case opens its animation
                      "pages": {n: "p/" + m["page"] for n, m in sorted(mine.items()) if m.get("page")},
                      "ions": (b.manifest.get("qec") or {}).get("n_ions"), "rounds": spec.get("rounds"),
                      # the decoder of every rate of this code, with its parameters (the release's budget)
                      "decoder": decoder_label(None, (b.manifest.get("qec") or {}).get("ler")),
                      "counts": counts, "points": pts, "failed": failed,
                      # the gate sets the reference points are compiled to (MS unless a row says another)
                      "gate_sets": sorted({r.get("gate_set", "ms") for r in rows.values()}) or ["ms"],
                      **({"speed": sp} if (sp := _speed(code, fams)) else {}),
                      # the noise ladder: the uniform model to the full one, factor by factor (goal3_ladder.py)
                      **({"ladder": lad} if (lad := goal3_ladder.data(code, fams)) else {}),
                      **({"tried": {**tried["codes"][code], "gs": (rows.get((tried["codes"][code].get("family"),
                                                                         tried["codes"][code].get("point"))) or {})
                                    .get("gate_set", "ms")}} if code in tried.get("codes", {}) else {}),
                      **({"rules": _code_rules(code, b.manifest.get("rules") or "standard", judged)}
                         if judged and code in judged["codes"] else {})})
    out = {"families": fams, "caveats": caveats, "codes": codes, "tried_about": tried.get("about", ""),
           "series": {f: SERIES[i % len(SERIES)] for i, f in enumerate(fams)}}
    if judged:
        out["rules"] = _rules_key(judged, {c["rules"]["board"] for c in codes if c.get("rules")})
    return out


#: what the page says for a rule that does not apply to a program, where the rule language's
#: own reason is written for the rule's author
_WHY = {"R7b": "no machine declares a per-zone duty-cycle budget yet, so there is nothing to check",
        "R9": "a program's own figures are not checked; every number shown is the replay's",
        "R10": "the reference sweep skips the certificate and Lean step; an entry's grade runs it",
        "R29": "a paper's clock is checked on the paper's own timed schedules; a program's durations are "
               "the replay's own"}


def _judged() -> dict | None:
    """goals/goal3/rules.json (goals/goal3/rules.py): each point judged by its family's own set."""
    f = GOAL / "rules.json"
    d = json.loads(f.read_text(encoding="utf-8")) if f.exists() else None
    return d if d and "sets" in d else None


def _why(judged: dict, rid: str) -> str:
    return _WHY.get(rid) or judged["reasons"].get(rid, "not checked").split(": ", 1)[-1]


def _code_rules(code: str, board: str, judged: dict) -> dict:
    """One code's table of rules: each family, a submission of the reference sweep, with its own
    rule set, and what its sizes made of each rule of that set.  A cell is "ok", ["bad", sizes],
    ["part", why] or ["skip", why]; a rule missing from a family is not one of its rules."""
    from ..ruleset import rule_order
    fams, ids = {}, set()
    for fam, d in judged["codes"][code].items():
        own = judged["sets"][d["set"]]["ids"]
        pts = d["points"]
        ids |= set(own)
        cells: dict = {}
        for rid in own:
            bad = sorted((p for p, v in pts.items() if rid in v.get("fails", {})),
                         key=lambda p: [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", p)])
            skip = sum(1 for v in pts.values() if rid in v.get("skip", ()))
            if bad:
                cells[rid] = ["bad", bad]
            elif skip == len(pts):
                cells[rid] = ["skip", _why(judged, rid)]
            elif skip:
                cells[rid] = ["part", f"checked on {len(pts) - skip} of {len(pts)} sizes; on the others "
                                      + _why(judged, rid)]
            else:
                cells[rid] = "ok"
        fams[fam] = {"set": d["set"], "n": len(pts), "cells": cells}
    # a set's order changes from run to run; the page must not
    return {"board": board, "ids": sorted(ids, key=rule_order), "fams": fams}


def _rules_key(judged: dict, boards: set) -> dict:
    """What the page needs to place a submitted entry's rules beside the families': every rule's
    title and order, each set's title and rules (the board's too: an entry that declares no set is
    judged by it), and the rules no program can be judged by, with why."""
    from ..ruleset import catalogue, load, rule_order
    cat = sorted(catalogue().rules, key=lambda r: rule_order(r.id))
    sets = {n: {"title": s["title"], "ids": s["ids"]} for n, s in judged["sets"].items()}
    for n in sorted(boards - set(sets)):
        rs = load(n)
        sets[n] = {"title": rs.title, "ids": rs.ids}
    # a rule that applies to none of the reference sweep's programs applies to no entry's either,
    # except R10, which an entry's certificate and Lean stages decide
    seen = [(sets[d["set"]]["ids"], v) for c in judged["codes"].values() for d in c.values()
            for v in d["points"].values()]
    never = sorted({r for _, v in seen for r in v.get("skip", ())
                    if all(r in w.get("skip", ()) for own, w in seen if r in own)} - {"R10"}, key=rule_order)
    return {"titles": {r.id: r.title for r in cat}, "order": [r.id for r in cat],
            "sets": dict(sorted(sets.items())), "never": {r: _why(judged, r) for r in never}}


def _short(title: str) -> str:
    t = title.removeprefix("Goal 3: ")
    d = t.rsplit("distance ", 1)[-1]
    kind = {"surface": "Surface", "colour": "Colour", "bicycle": "BB", "hypergraph": "HGP"}
    return next((v for k, v in kind.items() if k in t), t.split(",")[0]) + f" d={d}"


CSS = """
.g3-tabs{display:flex;flex-wrap:wrap;gap:6px;margin:14px 0 10px;padding:0;list-style:none}
.g3-tabs button{font:600 13.5px/1 var(--sans);padding:8px 12px;border:1px solid var(--line);border-radius:999px;
 background:var(--paper);color:var(--ink2);cursor:pointer}
.g3-tabs button[aria-selected=true]{background:var(--accent);border-color:var(--accent);color:#fff}
.g3-tabs button:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.g3-code{margin:0 0 6px;color:var(--ink2);font:14px/1.5 var(--sans)}
.g3-panels{display:grid;grid-template-columns:1fr;gap:14px}
.g3-panel{background:var(--paper);border:1px solid var(--line);border-radius:10px;padding:10px 10px 4px;position:relative}
.g3-panel h3{font:600 13.5px/1.3 var(--sans);color:var(--head);margin:2px 4px 4px}
.g3-panel svg{display:block;width:100%;height:auto;overflow:visible}
.g3-panel .ax{stroke:#c3c2b7;stroke-width:1}
.g3-panel .gr{stroke:var(--grid);stroke-width:1}
.g3-panel text{font:11px var(--sans);fill:var(--ink2)}
.g3-panel text.lab{fill:var(--ink);font-size:11px;paint-order:stroke;stroke:#fff;stroke-width:3px;stroke-linejoin:round}
.g3-panel text.fam{fill:var(--ink);font-weight:600;font-size:11.5px}
.g3-panel .pt{cursor:default}
.g3-panel .pt.go{cursor:pointer}
.g3-panel .pt.go:focus{outline:none}
.g3-panel .pt.go:focus .hit{stroke:var(--accent);stroke-width:2}
.g3-panel .hit{fill:transparent}
.g3-key{display:flex;flex-wrap:wrap;gap:6px 18px;margin:8px 2px 0;font:12.5px/1.4 var(--sans);color:var(--ink2)}
.g3-key svg{vertical-align:-2px;margin-right:5px}
.g3-panel .ln{fill:none;stroke-width:2;stroke-linejoin:round;stroke-linecap:round}
.g3-panel .mk{stroke:var(--paper);stroke-width:2}
.g3-panel .xh{stroke:#8f8e88;stroke-width:1;display:none}
.g3-tip .row{display:flex;align-items:center;gap:6px;white-space:nowrap}
.g3-tip .row i{display:inline-block;width:10px;height:10px;border-radius:50%;flex:none}
.g3-tip .row b{display:inline;font-size:12.5px;margin-left:auto;padding-left:10px}
.g3-tip{position:fixed;z-index:50;pointer-events:none;background:var(--paper);border:1px solid var(--line);
 border-radius:8px;box-shadow:0 6px 18px rgba(20,20,30,.12);padding:8px 10px;font:12.5px/1.45 var(--sans);
 color:var(--ink);max-width:300px;display:none}
.g3-tip b{display:block;font-size:13px}
.g3-tip .m{color:var(--ink2)}
.g3 details{margin:12px 0 0;font:14px/1.55 var(--sans);color:var(--ink2)}
.g3 details summary{cursor:pointer;color:var(--accent);font-weight:600}
.g3 table{width:100%;border-collapse:collapse;margin:8px 0;font:13px/1.4 var(--sans)}
.g3 th{text-align:left;font-size:11px;letter-spacing:.06em;text-transform:uppercase;color:var(--ink2);padding:4px 8px;
 border-bottom:1px solid var(--line)}
.g3 td{padding:5px 8px;border-bottom:1px solid var(--grid);color:var(--ink)}
.g3 td.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.g3 .tw{overflow-x:auto}
.g3 .lbx{margin-top:14px}
.g3 table.g3r th.c,.g3 table.g3r td.c{text-align:center;white-space:nowrap}
.g3 table.g3r th.c{text-transform:none;letter-spacing:0;font-size:12.5px;color:var(--ink)}
.g3 table.g3r th small{display:block;text-transform:none;letter-spacing:0;font-weight:400}
.g3 table.g3r th.c small{white-space:normal;min-width:64px;max-width:110px;margin:0 auto}
.g3 table.g3r td:first-child{min-width:190px}
.g3 table.g3r td small{display:block;color:var(--ink2)}
.g3 table.g3r td a{text-decoration:none}
.g3 table.g3r span[title]{cursor:help}
.g3 table.g3-costs td{vertical-align:top}
.g3 table.g3-costs td:first-child{white-space:nowrap;font-weight:600}
.g3 table.g3-costs td b{font-weight:600}
.g3r-ok{color:#1b7f3b;font-weight:600}.g3r-bad{color:#b42318;font-weight:600}.g3r-part{color:#8a5300;font-weight:600}
.g3r-skip,.g3r-no{color:#8a8985}.g3r-skip{font-size:20px;font-weight:700;line-height:1}
.g3 p.g3r-why{margin:4px 0;font-size:13px}
.g3 a.g3-dl{display:inline-flex;align-items:center;gap:6px;font:600 12.5px/1 var(--sans);padding:7px 11px;
 border-radius:999px;background:var(--accent);color:#fff;text-decoration:none;white-space:nowrap}
.g3 a.g3-dl:hover{filter:brightness(1.1)}
.g3 a.g3-dl:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.g3 a.g3-dl svg{flex:none}
.g3 td.dl{white-space:nowrap}
.g3 td{vertical-align:top}
.g3 .g3-dlnote{margin:2px 0 8px;font:13px/1.5 var(--sans);color:var(--ink2)}
.g3-tasks{font:15px/1.5 var(--sans);color:var(--ink2);margin:0 0 14px}
.g3-tasks a{font-weight:600}
.g3 .g3-camp{margin:0 0 8px;font:13.5px/1.5 var(--sans);color:var(--ink)}
.g3 .g3-camp label{white-space:nowrap;color:var(--ink2);cursor:pointer;margin-left:6px}
.g3 .g3-camp label[hidden]{display:none}
.g3 .g3-camp select{font:13px var(--sans);padding:3px 6px;border:1px solid var(--line);border-radius:8px;max-width:300px}
.g3 .g3-st{display:inline-block;font:600 12px/1 var(--sans);padding:4px 8px;border-radius:999px;white-space:nowrap;border:1px solid}
.g3 .g3-st.finished{background:#e9f6ee;color:#17693a;border-color:#bfe0cb}
.g3 .g3-st.unfinished{background:#eef1f6;color:#3a465c;border-color:#d3dae6}
.g3 .g3-st.disputed{background:#fff3e0;color:#8a4b00;border-color:#f0cf9c}
.g3 td.st small{display:block;color:var(--ink2);font-size:12px;margin-top:4px}
.g3 td small.iv{display:block;color:var(--ink2);font-size:12px;white-space:normal}
.g3 a.g3-dl.g3-dl2{white-space:normal;max-width:128px;line-height:1.25}
.g3 td small.g3-warn{display:block;color:#8a5300;font-size:11.5px;margin-top:4px;white-space:normal;max-width:180px}
.g3-key>span[hidden]{display:none}
.g3-key>span>span{margin-right:14px}
.g3-pdot{display:inline-block;width:9px;height:9px;border-radius:50%;margin:0 0 1px 4px;vertical-align:middle}
.g3-plegend{display:flex;flex-wrap:wrap;gap:4px 16px;margin:2px 0 8px;font:13px/1.5 var(--sans);color:var(--ink2)}
.g3-plegend[hidden]{display:none}
.g3-plegend .g3-pdot{margin:0 6px 1px 0}
"""

SCRIPT = r"""
(function(){
  var D = __DATA__, API = '/official/v1';
  var ACC = '#1f5bb5', GREY = '#8f8e88';
  var root = document.getElementById('g3'), tabs = document.getElementById('g3-tabs');
  var tip = document.createElement('div'); tip.className = 'g3-tip'; document.body.appendChild(tip);
  var live = {}, cur = 0;
  // the newest Goal 3 campaign (docs/goal3-tasks.md), when the server has one: its pooled rates
  // replace the reference sweep's, which stays as the archive (ARCH)
  var C = window.QCCD_G3C, CAMP = null, ARCH = false, RED = '#b42318';
  var WORD = {finished: 'Finished', unfinished: 'Unfinished', disputed: 'Disputed'};
  function camp(){ return !!CAMP && !ARCH; }
  // which variant the charts draw (docs/goal3-tasks.md, Variants): 'ref', each case's reference
  // (MS with the case's own decoder), or one variant's vid (the same on every case)
  var VSEL = 'ref';
  function gsOf(k, g){ if (k.gate_sets) return k.gate_sets[g] || null; return g === 'ms' ? {stim_sha256: k.stim_sha256, kit: k.kit} : null; }
  function variantOf(k){ var vs = C.variants(k);
    return VSEL === 'ref' ? vs[0] : vs.filter(function(v){ return v.key === VSEL; })[0] || null; }
  function campPts(c){
    var out = [];
    (CAMP.by[c.code] || []).forEach(function(k){
      var v = variantOf(k); if (!v) return;                        // a case nobody ran in this variant
      var s = v.st, sz = (c.sizes || {})[k.point], g = gsOf(k, v.gate_set) || gsOf(k, 'ms');
      out.push({f: k.family || 'Other', n: k.point || k.id, s: sz != null ? sz : (k.ions || 0), t: k.T_round_ms,
                // a click opens the point's animation (the user, 2026-12-02); the case's task is its Submit link
                l: s.pr, lo: s.lo, hi: s.hi, e: s.shots ? s.errors : null, sh: s.shots,
                u: (c.pages || {})[k.point] || 'tasks/#' + k.id, tk: 'tasks/#' + k.id,
                z: v.zip ? C.served(API, v.zip) : g.kit.url,
                zn: '', ref: true, cs: s, gs: v.gate_set, dec: C.decLabel(v.decoder, false), custom: !C.shipped(v.decoder.name),
                decset: v.decoder.config && Object.keys(v.decoder.config).length ? C.canon(v.decoder.config) : '',
                vref: v.reference});
    });
    return out;
  }
  // a point's gate set, and for a campaign's point its decoder: what the number is of
  function gsDec(p){ return gsLabel(p.gs) + (p.dec ? ' · ' + p.dec : ''); }
  // the variants present on this code, for the Show selector
  function variantChoices(c){
    var seen = {}, out = [], refs = {};
    (CAMP.by[c.code] || []).forEach(function(k){
      C.variants(k).forEach(function(v){
        if (v.reference) { refs[C.decName(v.decoder)] = 1; return; }
        if (!seen[v.key]) { seen[v.key] = 1; out.push([v.key, GATE_SETS[v.gate_set] ? GATE_SETS[v.gate_set].name + ' · ' + C.decLabel(v.decoder) : v.key]); }
      });
    });
    var rn = Object.keys(refs);
    return [['ref', 'MS · ' + (rn.length === 1 ? rn[0] : 'each case’s own decoder') + ' (reference)']].concat(out);
  }
  // every point's native gate set, in qccd.ir.gate_sets.labels()' words: "MS (R, VZ, MS)"
  var GATE_SETS = __GATE_SETS__;
  function gsLabel(g){ var x = GATE_SETS[g || 'ms']; return x ? x.label : String(g); }
  function gsSet(sets){ return (sets || ['ms']).map(function(g){ var x = GATE_SETS[g] || {name: g, pulses: ''};
    return 'the ' + x.name + ' gate set (' + x.pulses + ')'; }).join(' and '); }
  function E(tag, attrs, text){ var e = document.createElementNS('http://www.w3.org/2000/svg', tag);
    for (var k in attrs) e.setAttribute(k, attrs[k]); if (text != null) e.textContent = text; return e; }
  function H(tag, cls, text){ var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  function sci(v){ if (!(v > 0)) return '0'; var e = Math.floor(Math.log10(v)), m = v / Math.pow(10, e);
    return m.toFixed(2) + '×10' + sup(e); }
  function sup(n){ var s = '⁰¹²³⁴⁵⁶⁷⁸⁹'; return String(n).replace('-', '⁻').replace(/\d/g, function(d){ return s[+d]; }); }
  function ms(v){ return v >= 100 ? v.toFixed(0) : v >= 10 ? v.toFixed(1) : v.toFixed(2); }
  function pts(c){ return (camp() ? campPts(c) : c.points.map(function(p){ return {f: p.f, n: p.n, s: p.s, t: p.t, l: p.l, lo: p.lo, hi: p.hi,
      e: p.e, sh: p.sh, u: p.u, z: p.z, zn: p.zn, ref: true}; })).concat(live[c.id] || []); }
  // a point's own page: a reference size's studio page here, an entry's on the official server
  function href(p){ return p.sid ? API + '/submissions/' + encodeURIComponent(p.sid) + '/page' : (p.u || null); }
  function famsOf(c, ps){ var have = {}; ps.forEach(function(p){ have[p.f] = 1; });
    // a campaign's columns are its own families; the archive's, every family the sweep tried
    return D.families.filter(function(f){ return (!camp() && c.counts[f] && c.counts[f].tried) || have[f]; })
      .concat(Object.keys(have).filter(function(f){ return D.families.indexOf(f) < 0; })); }
  // a campaign point's status, not by colour alone: a word, and its mark's shape
  function statusChip(p){ var s = H('span', 'g3-st ' + p.cs.state, (p.cs.state === 'finished' ? '✓ ' : p.cs.state === 'disputed' ? '! ' : '◔ ') + WORD[p.cs.state]);
    return s; }
  // one cell: the status, and under it the people whose results it pools
  function statusCell(p){ var td = H('td', 'st');
    if (p && p.cs) { td.appendChild(statusChip(p)); td.appendChild(C.whoEl(p.cs.who, null, 'small')); }
    else if (p && p.by) td.appendChild(H('small', null, 'submitted by ' + p.by));
    return td; }

  function panel(host, c, key, title){
    var ps = pts(c), fams = famsOf(c, ps), W = 560, Hh = 330, L = 58, R = 12, T = 12, B = 64;
    var vals = [];
    ps.forEach(function(p){ vals.push(p[key]); if (key === 'l') { vals.push(p.lo > 0 ? p.lo : p.l); vals.push(p.hi); } });
    vals = vals.filter(function(v){ return v > 0; });
    var box = H('div', 'g3-panel'); box.appendChild(H('h3', null, title)); host.appendChild(box);
    var svg = E('svg', {viewBox: '0 0 ' + W + ' ' + Hh, role: 'img', 'aria-label': title + ', ' + c.title});
    box.appendChild(svg);
    if (!vals.length) { svg.appendChild(E('text', {x: W / 2, y: Hh / 2, 'text-anchor': 'middle'}, 'No design ran yet.')); return; }
    var lo = Math.log10(Math.min.apply(null, vals)), hi = Math.log10(Math.max.apply(null, vals));
    var pad = Math.max(0.08, (hi - lo) * 0.08); lo -= pad; hi += pad;
    function y(v){ return T + (Hh - T - B) * (1 - (Math.log10(v) - lo) / (hi - lo)); }
    var colW = (W - L - R) / fams.length, labels = [], boxes = [];
    function xc(i){ return L + colW * (i + 0.5); }
    // grid + y ticks: decades, and 2 and 5 between them for time or a range under two decades
    var subs = (key === 't' || hi - lo < 2) ? [1, 2, 5] : [1];
    for (var d = Math.floor(lo); d <= Math.ceil(hi); d++) {
      subs.forEach(function(m){
        var v = m * Math.pow(10, d), lv = Math.log10(v); if (lv < lo || lv > hi) return;
        svg.appendChild(E('line', {x1: L, x2: W - R, y1: y(v), y2: y(v), 'class': 'gr'}));
        svg.appendChild(E('text', {x: L - 6, y: y(v) + 3.5, 'text-anchor': 'end'},
          key === 't' ? String(+v.toPrecision(3)) : (m === 1 ? '' : m + '×') + '10' + sup(d)));
      });
    }
    svg.appendChild(E('line', {x1: L, x2: L, y1: T, y2: Hh - B, 'class': 'ax'}));
    svg.appendChild(E('line', {x1: L, x2: W - R, y1: Hh - B, y2: Hh - B, 'class': 'ax'}));
    svg.appendChild(E('text', {x: 14, y: T + (Hh - T - B) / 2, transform: 'rotate(-90 14 ' + (T + (Hh - T - B) / 2) + ')',
      'text-anchor': 'middle'}, key === 't' ? 'ms per round' : 'logical error rate per round'));
    fams.forEach(function(f, i){
      var all = ps.filter(function(p){ return p.f === f; }).sort(function(a, b){ return (a.s || 0) - (b.s || 0); });
      // a campaign case not sampled yet has a time and no rate
      var mine = all.filter(function(p){ return p[key] > 0; });
      var cnt = c.counts[f] || {tried: 0, failed: 0}, ok = cnt.tried - cnt.failed, sub = all.filter(function(p){ return !p.ref; }).length;
      svg.appendChild(E('text', {x: xc(i), y: Hh - B + 17, 'text-anchor': 'middle', 'class': 'fam'}, f + (D.caveats[f] ? '*' : '')));
      if (camp()) {
        var cps = all.filter(function(p){ return p.cs; }), st = function(w){ return cps.filter(function(p){ return p.cs.state === w; }).length; },
            wait = cps.filter(function(p){ return !(p[key] > 0); }).length;
        svg.appendChild(E('text', {x: xc(i), y: Hh - B + 31, 'text-anchor': 'middle'}, cps.length ? st('finished') + ' of ' + cps.length + ' finished' : ''));
        svg.appendChild(E('text', {x: xc(i), y: Hh - B + 45, 'text-anchor': 'middle'},
          [st('disputed') ? st('disputed') + ' disputed' : '', wait ? wait + ' not sampled' : '', sub ? sub + ' submitted' : '']
            .filter(function(x){ return x; }).join(', ')));
      } else {
        svg.appendChild(E('text', {x: xc(i), y: Hh - B + 31, 'text-anchor': 'middle'}, cnt.tried ? ok + ' of ' + cnt.tried + ' sizes' : ''));
        svg.appendChild(E('text', {x: xc(i), y: Hh - B + 45, 'text-anchor': 'middle'},
          (cnt.failed ? cnt.failed + ' failed' : '') + (sub ? (cnt.failed ? ', ' : '') + sub + ' submitted' : '')));
      }
      if (!mine.length) return;
      var best = mine.reduce(function(a, b){ return b[key] < a[key] ? b : a; });
      var n = mine.length, span = Math.min(colW * 0.62, 18 * n);
      mine.forEach(function(p, j){
        // a point whose results are all a marked person's (PEOPLE) takes their colour; one pooled with others', a ring of it
        var pm = p.cs ? C.markOf(p.cs.who) : null;
        var x = xc(i) + (n > 1 ? -span / 2 + span * j / (n - 1) : 0), yy = y(p[key]), on = p === best,
            col = pm && pm.all ? pm.colour : on ? ACC : GREY;
        var to = href(p), g = E('g', {'class': 'pt' + (to ? ' go' : ''), tabindex: to ? 0 : -1});
        if (to) { g.setAttribute('role', 'link'); g.setAttribute('aria-label', p.n + ', ' + p.f + (pm ? (pm.all ? ', results by ' : ', with results by ') + pm.who : '') +
          (p.cs ? ', ' + WORD[p.cs.state] + ': submit or see its submissions on the Tasks page' : ': open its page')); }
        if (key === 'l' && p.hi > 0) g.appendChild(E('line', {x1: x, x2: x, y1: y(p.lo > 0 ? p.lo : p.l), y2: y(p.hi),
          stroke: col, 'stroke-width': on ? 2 : 1.5, 'stroke-linecap': 'round', opacity: on ? 1 : .7}));
        var r = on ? 6 : 4.5, open_ = p.cs && p.cs.state !== 'finished';
        // a campaign case: solid when finished, hollow while it is not, a dashed ring when disputed
        if (open_) r -= 0.75;
        g.appendChild(p.ref ? E('circle', {cx: x, cy: yy, r: r, fill: open_ ? '#fff' : col, stroke: open_ ? col : '#fff', 'stroke-width': open_ ? 2.25 : 2})
          : E('path', {d: 'M' + x + ' ' + (yy - r - 1.5) + 'l' + (r + 1.5) + ' ' + (r + 1.5) + 'l' + (-r - 1.5) + ' ' + (r + 1.5) + 'l' + (-r - 1.5) + ' ' + (-r - 1.5) + 'z',
                       fill: col, stroke: '#fff', 'stroke-width': 2}));
        if (pm && !pm.all) g.appendChild(E('circle', {cx: x, cy: yy, r: r + 3, fill: 'none', stroke: pm.colour, 'stroke-width': 1.75, 'class': 'pm'}));
        if (p.cs && p.cs.state === 'disputed') g.appendChild(E('circle', {cx: x, cy: yy, r: r + (pm && !pm.all ? 6 : 4), fill: 'none', stroke: RED,
          'stroke-width': 1.5, 'stroke-dasharray': '2.5 2', 'class': 'dsp'}));
        g.appendChild(E('circle', {cx: x, cy: yy, r: 11, 'class': 'hit'}));
        g.addEventListener('mouseenter', function(ev){ show(ev, p, c); });
        g.addEventListener('mousemove', move);
        g.addEventListener('mouseleave', hide);
        g.addEventListener('focus', function(){ var b = g.getBoundingClientRect(); show({clientX: b.right, clientY: b.top}, p, c); });
        g.addEventListener('blur', hide);
        if (to) {
          var open = function(){ window.open(to, '_blank', 'noopener'); };
          g.addEventListener('click', open);
          g.addEventListener('keydown', function(ev){ if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); open(); } });
        }
        svg.appendChild(g);
        // the best point's name, to its right unless that runs off the panel
        if (on) { var room = x + 9 + 6.2 * p.n.length <= W - 2, wd = 6.2 * p.n.length,
              bx = room ? x + 9 : x - 9 - wd, by = yy + 3.5;
          // a name that would print over one already placed moves up a line (or down, at the top)
          var hits = function(v){ return boxes.some(function(b){ return bx < b[0] + b[2] + 4 && b[0] < bx + wd + 4 && Math.abs(b[1] - v) < 12; }); };
          if (hits(by)) { var free = [13, -13, 26, -26].filter(function(o){ return by + o > T + 8 && by + o < Hh - B - 2 && !hits(by + o); });
            if (free.length) by += free[0]; }
          boxes.push([bx, by, wd]);
          labels.push(E('text', {x: room ? x + 9 : x - 9, y: by, 'class': 'lab', 'text-anchor': room ? 'start' : 'end'}, p.n)); }
      });
    });
    labels.forEach(function(t){ svg.appendChild(t); });
  }
  function show(ev, p, c){
    tip.textContent = '';
    tip.appendChild(H('b', null, p.n));
    tip.appendChild(H('div', 'm', p.f + (p.cs ? ' · ' + WORD[p.cs.state] + ', campaign ' + CAMP.id
      : p.ref ? ' · reference compile' : ' · submitted' + (p.by ? ' by ' + p.by : ''))));
    tip.appendChild(H('div', null, ms(p.t) + ' ms per round'));
    tip.appendChild(H('div', null, p.l > 0 ? sci(p.l) + ' per round' + (p.hi ? '  (' + sci(p.lo) + ' to ' + sci(p.hi) + ')' : '') : 'No result yet'));
    if (p.e != null) tip.appendChild(H('div', 'm', p.e + ' logical errors in ' + Number(p.sh).toLocaleString() + ' shots' + (p.cs ? ', everyone’s accepted results pooled' : '')));
    if (p.cs) {
      var T = p.cs.target;
      tip.appendChild(H('div', 'm', 'Progress: ' + p.cs.errors + (T.errors ? ' of ' + T.errors : '') + ' errors, ' + Number(p.cs.shots).toLocaleString() +
        (T.max_shots ? ' of ' + Number(T.max_shots).toLocaleString() : '') + ' shots'));
      var cl = H('div', 'm', 'Contributors: '); cl.appendChild(C.whoEl(p.cs.who));
      cl.appendChild(document.createTextNode(' (' + p.cs.who.length + ' of ' + T.min_contributors + ' needed)')); tip.appendChild(cl);
      var pm = C.markOf(p.cs.who); if (pm) tip.appendChild(H('div', 'm', pm.who + ': ' + C.person(pm.who).note));
      if (p.cs.state === 'disputed') tip.appendChild(H('div', 'm', 'Disputed: a result disagrees with the rest; the operator looks, nothing is deleted.'));
    }
    if (p.e != null && c.decoder) tip.appendChild(H('div', 'm', 'Decoded by ' + c.decoder));
    tip.appendChild(H('div', 'm', 'Gate set ' + gsLabel(p.gs) + (p.dec ? ' · decoder ' + p.dec + (p.vref ? ' (the reference)' : '') : '')));
    if (p.decset) tip.appendChild(H('div', 'm', 'Decoder settings ' + p.decset));
    if (p.cs) tip.appendChild(H('div', 'm', 'Click to open it on the Tasks page: submit a result for it, see its submissions, or claim a shard.'));
    else if (href(p)) tip.appendChild(H('div', 'm', 'Click to open its page: the ions moving, the program against the circuit, the rules and the noise.' +
      (p.z ? ' Its page, and the table below the charts, have its Download and reproduce button.' : '')));
    tip.style.display = 'block'; move(ev);
  }
  function move(ev){ var w = tip.offsetWidth, h = tip.offsetHeight, x = ev.clientX + 14, yy = ev.clientY + 14;
    if (x + w > innerWidth - 8) x = ev.clientX - w - 14; if (yy + h > innerHeight - 8) yy = ev.clientY - h - 14;
    tip.style.left = x + 'px'; tip.style.top = yy + 'px'; }
  function hide(){ tip.style.display = 'none'; }

  function table(host, c){
    var ps = pts(c), fams = famsOf(c, ps), tw = H('div', 'tw'), t = H('table');
    var hd = H('tr'), cm = camp();
    ['family', 'gate set', 'fastest', 'ms / round', 'lowest LER', 'LER / round (95%)'].concat(cm ? ['status, contributors'] : [])
      .forEach(function(s){ hd.appendChild(H('th', null, s)); });
    t.appendChild(hd);
    fams.forEach(function(f){
      var mine = ps.filter(function(p){ return p.f === f; }), rated = mine.filter(function(p){ return p.l > 0; }), tr = H('tr');
      tr.appendChild(H('td', null, f));
      if (!mine.length) { ['', 'none ran', '', '', ''].concat(cm ? [''] : []).forEach(function(s){ tr.appendChild(H('td', null, s)); }); t.appendChild(tr); return; }
      var ft = mine.reduce(function(a, b){ return b.t < a.t ? b : a; }),
          fl = rated.length ? rated.reduce(function(a, b){ return b.l < a.l ? b : a; }) : null;
      tr.appendChild(H('td', null, ft.dec ? gsDec(fl || ft) : gsLabel(ft.gs) + (fl && fl.gs !== ft.gs ? ' · ' + gsLabel(fl.gs) : '')));
      tr.appendChild(namedDl(ft)); tr.appendChild(H('td', 'n', ms(ft.t)));
      if (fl) { tr.appendChild(namedDl(fl)); tr.appendChild(rateCell(fl)); }
      else { tr.appendChild(H('td', null, 'not sampled yet')); tr.appendChild(H('td')); }
      // the status and the people behind the lowest rate (the fastest, where nothing is sampled yet)
      if (cm) tr.appendChild(statusCell(fl || ft));
      t.appendChild(tr);
    });
    tw.appendChild(t); host.appendChild(tw);
    if (c.decoder) host.appendChild(H('p', 'g3r-why', 'Every rate of this code is decoded by ' + c.decoder + '.'));
  }
  // every point with its numbers and its "Download and reproduce" zip: the circuit, the machine, the
  // hardware program, the noisy stim circuit and the scripts that sample and decode it again
  function zipLink(p){
    var a = H('a', 'g3-dl'); a.href = p.z; a.setAttribute('download', p.zn || '');
    a.title = (p.cs ? 'The campaign’s kit of ' : 'A zip of ') + p.n + ': the circuit (QASM), the machine, the hardware program, the noisy stim circuit and the Python scripts that run it';
    var ic = E('svg', {width: 12, height: 12, viewBox: '0 0 12 12', 'aria-hidden': 'true'});
    ic.appendChild(E('path', {d: 'M6 1v7M2.5 5L6 8.5 9.5 5M1.5 11h9', fill: 'none', stroke: '#fff', 'stroke-width': 1.6,
      'stroke-linecap': 'round', 'stroke-linejoin': 'round'}));
    // a campaign variant's own zip (its kit, its decoder, every contributor's seeds) reproduces it; a
    // reference with no variant zip yet has its gate set's kit
    var vz = p.cs && /\/variants\//.test(p.z);
    // a campaign's tables carry one more column: its button may take two lines
    if (p.cs) a.className = 'g3-dl g3-dl2';
    if (vz) a.title = 'This variant of ' + p.n + ' (' + gsDec(p) + '): its kit, ' + (p.custom ? 'its decoder’s source, ' : '') +
      'and REPRODUCE.md with every contributor’s seeds and the command for each';
    a.appendChild(ic); a.appendChild(document.createTextNode(p.cs && !vz ? 'Download kit' : 'Download and reproduce')); return a; }
  // a rate and its interval: on one line for the archive, on two for a campaign (whose tables carry
  // one more column and must still fit the sheet)
  function rateCell(p){ var td = H('td', 'n');
    if (!p.cs) { td.textContent = sci(p.l) + '  (' + sci(p.lo) + ' to ' + sci(p.hi) + ')'; return td; }
    td.appendChild(document.createTextNode(sci(p.l))); td.appendChild(H('small', 'iv', sci(p.lo) + ' to ' + sci(p.hi))); return td; }
  // a point's name with its button under it
  function namedDl(p){ var td = named(p); if (p.z) { td.appendChild(H('br')); var a = zipLink(p); a.style.marginTop = '5px'; td.appendChild(a); } return td; }
  function zips(host, c){
    var ps = pts(c).filter(function(p){ return p.ref; }), fams = famsOf(c, ps), tw = H('div', 'tw'), t = H('table'), hd = H('tr'), cm = camp();
    ['family', 'size', 'gate set', 'ms / round', 'LER / round (95%)', 'sample'].concat(cm ? ['status, contributors'] : []).concat([''])
      .forEach(function(s){ hd.appendChild(H('th', null, s)); });
    t.appendChild(hd);
    var have = 0, all = 0;
    function line(f, p, bad){
      var tr = H('tr'), td = H('td'); all++;
      tr.appendChild(H('td', null, f)); tr.appendChild(named(p)); tr.appendChild(H('td', null, gsDec(p)));
      tr.appendChild(H('td', 'n', bad ? '' : ms(p.t)));
      tr.appendChild(bad ? H('td', 'n', 'broke a rule') : p.l > 0 ? rateCell(p) : H('td', 'n', 'not sampled yet'));
      var smp = H('td', 'n', bad || p.e == null ? '' : (p.cs ? p.e + ' errors' : p.e + ' in ' + Number(p.sh).toLocaleString()));
      if (p.cs && p.e != null) smp.appendChild(H('small', 'iv', 'in ' + Number(p.sh).toLocaleString() + ' shots'));
      tr.appendChild(smp);
      if (cm) tr.appendChild(statusCell(p));
      if (p.z) { td.appendChild(zipLink(p)); have++;
        if (p.custom) td.appendChild(H('small', 'g3-warn', 'contains code written by ' + (p.cs.who.join(', ') || 'its submitter') + '; read it before running')); }
      else td.textContent = 'not built yet';
      td.className = 'dl'; tr.appendChild(td); t.appendChild(tr);
    }
    fams.forEach(function(f){
      ps.filter(function(p){ return p.f === f; }).sort(function(a, b){ return (a.s || 0) - (b.s || 0); }).forEach(function(p){ line(f, p, false); });
      // the archive's sizes that broke a rule; a campaign holds only programs that keep every rule
      if (!cm) (c.failed || []).filter(function(p){ return p.f === f && p.u; }).forEach(function(p){ line(f, p, true); });
    });
    tw.appendChild(t); host.appendChild(tw);
    host.appendChild(H('p', 'g3r-why', have + ' of ' + all + ' points of this code have their files here.'));
  }
  function named(p){ var td = H('td'), to = href(p);
    if (!to) { td.textContent = p.n; return td; }
    var a = H('a', null, p.n); a.href = to; a.target = '_blank'; a.rel = 'noopener'; td.appendChild(a);
    // a campaign's case: its animation above, and beside it the way to submit a result for it
    if (p.tk && p.tk !== to) { var sb = H('a', 'g3-submit', 'Submit'); sb.href = p.tk;
      sb.title = 'run this case and submit your result (the task page)'; td.appendChild(document.createTextNode(' · ')); td.appendChild(sb); }
    return td; }
  // the sizes that failed, each with its reason; one whose program broke a rule opens its page
  function failures(host, c){
    var fs = c.failed || [];
    host.parentNode.hidden = !fs.length;
    if (!fs.length) return;
    var tw = H('div', 'tw'), t = H('table'), hd = H('tr');
    ['family', 'size', 'gate set', 'why'].forEach(function(s){ hd.appendChild(H('th', null, s)); }); t.appendChild(hd);
    fs.forEach(function(p){ var tr = H('tr'); tr.appendChild(H('td', null, p.f)); tr.appendChild(named(p));
      tr.appendChild(H('td', null, gsLabel(p.gs)));
      tr.appendChild(H('td', null, p.why)); t.appendChild(tr); });
    tw.appendChild(t); host.appendChild(tw);
  }
  // each submission with its own rule set, every rule of any of them a row: one column per family
  // (a submission of the reference sweep, its sizes together, judged by the family's set) and one
  // per submitted entry, judged by the set it declared, or by the board's when it declared none
  var GLYPH = {ok: '✓', bad: '✗', part: '◐', skip: '·'};
  function entryCells(R, p){
    var K = D.rules, rr = (p.cf || {}).rules || {}, cells = {};
    function has(a, id){ return (a || []).indexOf(id) >= 0; }
    var own = ((K.sets[R.board] || {}).ids || []).filter(function(id){ return !has(rr.drops, id); });
    (rr.adds || []).forEach(function(id){ if (own.indexOf(id) < 0) own.push(id); });
    own.forEach(function(id){
      if (has(rr.replaces, id)) cells[id] = ['ok', 'its own version of this rule; it holds'];
      else if (has(rr.breaks, id)) cells[id] = ['bad', 'breaks it'];
      else if (id === 'R10') cells[id] = ['ok', 'decided by the certificate and Lean stages'];
      else if (K.never[id]) cells[id] = ['skip', K.never[id]];
      else cells[id] = ['ok', has(rr.adds, id) ? 'a rule of its own; it holds' : 'holds'];
    });
    return cells;
  }
  function setLink(n){
    var s = D.rules.sets[n], el;
    if (!s) return H('small', null, n);
    el = H('small'); var a = H('a', null, s.title); a.href = '../../rules/#set-' + n; el.appendChild(a); return el;
  }
  function rules(host, c){
    var R = c.rules;
    host.parentNode.hidden = !R;
    if (!R) return;
    var cols = D.families.concat(Object.keys(R.fams).filter(function(f){ return D.families.indexOf(f) < 0; }))
      .filter(function(f){ return R.fams[f]; }).map(function(f){
        var F = R.fams[f], gs = {};
        c.points.concat(c.failed || []).forEach(function(p){ if (p.f === f) gs[p.gs || 'ms'] = 1; });
        var gl = Object.keys(gs).length ? Object.keys(gs) : ['ms'];
        return {head: f, set: F.set, sub: F.n + (F.n === 1 ? ' size' : ' sizes') + ', gate set ' + gl.map(gsLabel).join(' · '),
                n: F.n, cells: F.cells}; });
    (live[c.id] || []).forEach(function(p){
      var rr = (p.cf || {}).rules || {};
      cols.push({head: p.n, set: rr.set || R.board, sub: 'submitted' + (p.by ? ' by ' + p.by : '')
                 + ', gate set ' + gsLabel(p.gs), to: href(p),
                 cells: entryCells(R, p)}); });
    var order = D.rules.order, ids = [], why = {}, bad = [], drawn = {};
    c.points.forEach(function(p){ drawn[p.f + '|' + p.n] = 1; });
    function at(id){ var i = order.indexOf(id); return i < 0 ? order.length : i; }
    cols.forEach(function(col){ Object.keys(col.cells).forEach(function(id){ if (ids.indexOf(id) < 0) ids.push(id); }); });
    ids.sort(function(a, b){ return at(a) - at(b) || (a < b ? -1 : 1); });
    var tw = H('div', 'tw'), t = H('table', 'g3r'), hd = H('tr');
    hd.appendChild(H('th', null, 'rule'));
    cols.forEach(function(col){
      var th = H('th', 'c');
      if (col.to) { var a = H('a', null, col.head); a.href = col.to; a.target = '_blank'; a.rel = 'noopener'; th.appendChild(a); }
      else th.appendChild(document.createTextNode(col.head));
      th.appendChild(setLink(col.set)); th.appendChild(H('small', null, col.sub)); hd.appendChild(th);
    });
    t.appendChild(hd);
    ids.forEach(function(id){
      var tr = H('tr'), td = H('td'), title = D.rules.titles[id];
      if (title) { var a = H('a'); a.href = '../../rules/#' + id; a.appendChild(H('b', null, id)); td.appendChild(a); td.appendChild(H('small', null, title)); }
      else { td.appendChild(H('b', null, id)); td.appendChild(H('small', null, 'a rule of an entry’s own')); }
      tr.appendChild(td);
      cols.forEach(function(col){
        var v = col.cells[id], cell = H('td', 'c'), s;
        if (!v) { s = H('span', 'g3r-no', '–'); s.title = 'not one of its rules'; }
        else if (v === 'ok') { s = H('span', 'g3r-ok', '✓'); s.title = 'holds on ' + (col.n === 1 ? 'its one size' : 'all ' + col.n + ' sizes'); }
        else if (v[0] === 'bad' && typeof v[1] !== 'string') {
          s = H('span', 'g3r-bad', '✗ ' + v[1].length); s.title = 'fails on ' + v[1].length + ' of ' + col.n + ' sizes: ' + v[1].join(', ');
          bad.push([id, col.head, v[1].length === col.n ? (col.n === 1 ? 'its one size' : 'all ' + col.n + ' sizes')
                                                       : v[1].length + ' of ' + col.n + ' sizes (' + v[1].join(', ') + ')',
                    v[1].filter(function(n){ return drawn[col.head + '|' + n]; }), v[1].length]); }
        else {
          s = H('span', 'g3r-' + v[0], GLYPH[v[0]]); s.title = (v[0] === 'skip' ? 'not checked: ' : '') + v[1];
          if (v[0] === 'skip' || v[0] === 'part') { var w = (v[0] === 'skip' ? 'not checked: ' : 'checked in part: ') + v[1];
            if (!why[w]) why[w] = [];
            if (why[w].indexOf(id) < 0) why[w].push(id); }
        }
        cell.appendChild(s); tr.appendChild(cell);
      });
      t.appendChild(tr);
    });
    tw.appendChild(t); host.appendChild(tw);
    bad.forEach(function(b){
      var p = H('p', 'g3r-why'), d = b[3];
      p.appendChild(H('b', null, b[0]));
      p.appendChild(document.createTextNode(' fails for ' + b[1] + ' on ' + b[2] + ', a rule of its own set.'
        + (d.length ? ' The figures above still draw ' + (d.length === b[4] ? (d.length === 1 ? 'it' : 'them') : d.join(', '))
          + ': what is drawn was decided by the sweep’s grade, which did not catch this.' : '')));
      host.appendChild(p);
    });
    Object.keys(why).forEach(function(w){
      var p = H('p', 'g3r-why'); p.appendChild(H('b', null, why[w].join(', '))); p.appendChild(document.createTextNode(' ' + w + '.'));
      host.appendChild(p);
    });
  }

  // each family's best point against the shuttling speed: one line a family, time and error apart
  function speedChart(host, c, key, title){
    var S = c.speed, fams = D.families.filter(function(f){ return S.fams[f]; });
    var W = 560, Hh = 300, L = 58, R = 14, T = 12, B = 44, vals = [];
    fams.forEach(function(f){ S.fams[f][key].forEach(function(v){ if (v > 0) vals.push(v); }); });
    var box = H('div', 'g3-panel'); box.appendChild(H('h3', null, title)); host.appendChild(box);
    var svg = E('svg', {viewBox: '0 0 ' + W + ' ' + Hh, role: 'img', 'aria-label': title + ', ' + c.title});
    box.appendChild(svg);
    if (!vals.length) { svg.appendChild(E('text', {x: W / 2, y: Hh / 2, 'text-anchor': 'middle'}, 'No run yet.')); return; }
    var lo = Math.log10(Math.min.apply(null, vals)), hi = Math.log10(Math.max.apply(null, vals));
    var pad = Math.max(0.08, (hi - lo) * 0.1); lo -= pad; hi += pad;
    var xs = S.v, xlo = Math.log10(xs[0]), xhi = Math.log10(xs[xs.length - 1]);
    function x(v){ return L + (W - L - R) * (xhi > xlo ? (Math.log10(v) - xlo) / (xhi - xlo) : 0.5); }
    function y(v){ return T + (Hh - T - B) * (1 - (Math.log10(v) - lo) / (hi - lo)); }
    var subs = (key === 't' || hi - lo < 2) ? [1, 2, 5] : [1];
    for (var d = Math.floor(lo); d <= Math.ceil(hi); d++) {
      subs.forEach(function(m){
        var v = m * Math.pow(10, d), lv = Math.log10(v); if (lv < lo || lv > hi) return;
        svg.appendChild(E('line', {x1: L, x2: W - R, y1: y(v), y2: y(v), 'class': 'gr'}));
        svg.appendChild(E('text', {x: L - 6, y: y(v) + 3.5, 'text-anchor': 'end'},
          key === 't' ? String(+v.toPrecision(3)) : (m === 1 ? '' : m + '\u00d7') + '10' + sup(d)));
      });
    }
    svg.appendChild(E('line', {x1: L, x2: L, y1: T, y2: Hh - B, 'class': 'ax'}));
    svg.appendChild(E('line', {x1: L, x2: W - R, y1: Hh - B, y2: Hh - B, 'class': 'ax'}));
    svg.appendChild(E('text', {x: 14, y: T + (Hh - T - B) / 2, transform: 'rotate(-90 14 ' + (T + (Hh - T - B) / 2) + ')',
      'text-anchor': 'middle'}, key === 't' ? 'ms per round' : 'logical error rate per round'));
    xs.forEach(function(v){ svg.appendChild(E('text', {x: x(v), y: Hh - B + 15, 'text-anchor': 'middle'}, String(v))); });
    svg.appendChild(E('text', {x: L + (W - L - R) / 2, y: Hh - B + 33, 'text-anchor': 'middle'}, 'shuttling speed along a rail, m/s'));
    var hair = E('line', {x1: 0, x2: 0, y1: T, y2: Hh - B, 'class': 'xh'}); svg.appendChild(hair);
    fams.forEach(function(f){
      var col = D.series[f], ps = [];
      xs.forEach(function(v, j){ var val = S.fams[f][key][j]; if (val > 0) ps.push([x(v), y(val)]); });
      if (ps.length > 1) svg.appendChild(E('path', {d: 'M' + ps.map(function(p){ return p[0].toFixed(1) + ' ' + p[1].toFixed(1); }).join('L'),
        'class': 'ln', stroke: col}));
      ps.forEach(function(p){ svg.appendChild(E('circle', {cx: p[0], cy: p[1], r: 4.5, fill: col, 'class': 'mk'})); });
    });
    // one readout for every family at the speed under the pointer
    var hit = E('rect', {x: L, y: T, width: W - L - R, height: Hh - T - B, fill: 'transparent'});
    svg.appendChild(hit);
    function at(ev){
      var b = svg.getBoundingClientRect(), px = (ev.clientX - b.left) * W / b.width, j = 0;
      xs.forEach(function(v, k){ if (Math.abs(x(v) - px) < Math.abs(x(xs[j]) - px)) j = k; });
      hair.setAttribute('x1', x(xs[j])); hair.setAttribute('x2', x(xs[j])); hair.style.display = 'block';
      tip.textContent = '';
      tip.appendChild(H('b', null, xs[j] + ' m/s'));
      fams.forEach(function(f){
        var F = S.fams[f], row = H('div', 'row'), sw = H('i'); sw.style.background = D.series[f];
        row.appendChild(sw); row.appendChild(document.createTextNode(f));
        row.appendChild(H('b', null, F[key][j] > 0 ? (key === 't' ? ms(F.t[j]) + ' ms' : sci(F.l[j])) : 'no run'));
        tip.appendChild(row);
      });
      var gss = {}; fams.forEach(function(f){ gss[S.fams[f].gs || 'ms'] = 1; });
      tip.appendChild(H('div', 'm', (key === 't' ? 'time per round' : 'logical error rate per round') + '; gate set ' +
        Object.keys(gss).map(gsLabel).join(' · ')));
      tip.style.display = 'block'; move(ev);
    }
    hit.addEventListener('pointermove', at);
    hit.addEventListener('pointerleave', function(){ hair.style.display = 'none'; hide(); });
  }
  function speed(c){
    var boxEl = document.getElementById('g3-speedbox'), S = c.speed;
    boxEl.hidden = !S;
    var host = document.getElementById('g3-speed'), key = document.getElementById('g3-speed-key'),
        tb = document.getElementById('g3-speed-table');
    host.textContent = ''; key.textContent = ''; tb.textContent = '';
    if (!S) return;
    speedChart(host, c, 't', 'Time per syndrome round, against the shuttling speed');
    speedChart(host, c, 'l', 'Logical error rate per round, against the shuttling speed');
    var fams = D.families.filter(function(f){ return S.fams[f]; });
    fams.forEach(function(f){
      var s = H('span'), sw = E('svg', {width: 12, height: 12});
      sw.appendChild(E('circle', {cx: 6, cy: 6, r: 5, fill: D.series[f]}));
      s.appendChild(sw); s.appendChild(document.createTextNode(f + ': ' + S.fams[f].n)); key.appendChild(s);
    });
    var tw = H('div', 'tw'), t = H('table'), hd = H('tr');
    hd.appendChild(H('th', null, 'family, size, gate set'));
    S.v.forEach(function(v){ hd.appendChild(H('th', null, v + ' m/s')); });
    t.appendChild(hd);
    fams.forEach(function(f){
      var F = S.fams[f], tr = H('tr'); tr.appendChild(H('td', null, f + ', ' + F.n + ', ' + gsLabel(F.gs)));
      S.v.forEach(function(v, j){ tr.appendChild(H('td', 'n', F.l[j] > 0 ? ms(F.t[j]) + ' ms \u00b7 ' + sci(F.l[j]) : '\u2013')); });
      t.appendChild(tr);
    });
    tw.appendChild(t); tb.appendChild(tw);
  }

__LADDER_JS__
  // the same shots of one point, decoded a second way: the ranking decoder's row first
  function secondDecoder(c){
    var boxEl = document.getElementById('g3-decbox'), host = document.getElementById('g3-dec'), X = c.tried;
    boxEl.hidden = !X; host.textContent = '';
    if (!X) return;
    host.appendChild(H('p', null, X.says));
    var tw = H('div', 'tw'), t = H('table'), hd = H('tr');
    ['decoder', 'logical errors / shots', 'LER / round (95%)', 'decode, ms a shot'].forEach(function(h){ hd.appendChild(H('th', null, h)); });
    t.appendChild(hd);
    X.rows.forEach(function(r){
      var tr = H('tr');
      tr.appendChild(H('td', null, r.label + (r.ranks ? ' (the charts rank by this)' : '')));
      tr.appendChild(H('td', 'n', r.errors + ' / ' + Number(r.shots).toLocaleString()));
      tr.appendChild(H('td', 'n', sci(r.per_round) + '  (' + sci(r.lo) + ' to ' + sci(r.hi) + ')'));
      tr.appendChild(H('td', 'n', String(r.ms)));
      t.appendChild(tr);
    });
    tw.appendChild(t); host.appendChild(tw);
    host.appendChild(H('p', 'g3r-why', X.family + ', ' + X.point + ', gate set ' + gsLabel(X.gs) + '. ' + D.tried_about));
  }

  // the key's mark for a marked person: their colour filled, or a ring of it round a point of anyone's
  function swatch(col, filled){ var s = E('svg', {width: 16, height: 16});
    if (filled) s.appendChild(E('circle', {cx: 8, cy: 8, r: 4.5, fill: col}));
    else { s.appendChild(E('circle', {cx: 8, cy: 8, r: 3.5, fill: GREY}));
      s.appendChild(E('circle', {cx: 8, cy: 8, r: 6.5, fill: 'none', stroke: col, 'stroke-width': 1.75})); }
    return s; }
  // what the charts show: the campaign's pooled rates, or the archive; and the key's campaign marks
  function campLine(c){
    var el = document.getElementById('g3-camp'), txt = document.getElementById('g3-camp-text');
    document.getElementById('g3-key-camp').hidden = !camp();
    el.hidden = !CAMP; if (!CAMP) return;
    var ch = variantChoices(c), sel = document.getElementById('g3-variant');
    if (!ch.some(function(x){ return x[0] === VSEL; })) VSEL = 'ref';
    sel.textContent = ''; ch.forEach(function(x){ var o = H('option', null, x[1]); o.value = x[0]; sel.appendChild(o); });
    sel.value = VSEL; sel.disabled = ARCH;
    document.getElementById('g3-variant-l').hidden = ch.length < 2;
    var mine = campPts(c), k = {finished: 0, unfinished: 0, disputed: 0}, who = {};
    mine.forEach(function(x){ var s = x.cs; k[s.state]++; s.who.forEach(function(w){ who[w] = 1; }); });
    var np = Object.keys(who).length;
    // the people drawn in a colour of their own, when they contribute to this code's points
    var kp = document.getElementById('g3-key-people'), marked = Object.keys(who).filter(C.person);
    kp.textContent = ''; kp.hidden = ARCH || !marked.length;
    marked.forEach(function(nm){ var col = C.person(nm).colour, a = H('span'), b = H('span');
      a.appendChild(swatch(col, true)); a.appendChild(document.createTextNode(nm + '’s results only (' + C.person(nm).note + ')'));
      b.appendChild(swatch(col, false)); b.appendChild(document.createTextNode(nm + '’s pooled with others’'));
      kp.appendChild(a); kp.appendChild(document.createTextNode(' ')); kp.appendChild(b); });
    txt.textContent = ARCH
      ? 'Showing the archive: the reference sweep, every point sampled once on one computer in 2026-11, before the campaign ' + CAMP.id + '.'
      : 'Every rate is pooled from everyone’s results in the campaign ' + (CAMP.title || CAMP.id) + ', ' +
        (VSEL === 'ref' ? 'each case’s reference variant' : 'the variant ' + sel.options[sel.selectedIndex].text) + ': ' + mine.length + ' cases of this code, ' +
        k.finished + ' finished, ' + k.unfinished + ' unfinished, ' + k.disputed + ' disputed; ' + np + (np === 1 ? ' person' : ' people') + ' contributing.';
  }
  function draw(i){
    cur = i; var c = D.codes[i];
    [].forEach.call(tabs.querySelectorAll('button'), function(b, j){ b.setAttribute('aria-selected', j === i ? 'true' : 'false'); });
    [].forEach.call(document.querySelectorAll('.g3-try'), function(el){ el.hidden = el.getAttribute('data-task') !== c.task; });
    document.getElementById('g3-code').textContent = c.ions + ' ions: ' + c.rounds + ' rounds of a Z memory, then ' +
      c.rounds + ' of an X memory on the same ions. Compiled to ' + gsSet(c.gate_sets) +
      (c.decoder ? '; decoded by ' + c.decoder : '') + '.';
    document.getElementById('g3-about').textContent = c.about;
    campLine(c);
    var pan = document.getElementById('g3-panels'); pan.textContent = '';
    panel(pan, c, 't', 'Time per syndrome round');
    panel(pan, c, 'l', 'Logical error rate per round (Z and X memories)');
    speed(c);
    ladder(c);
    secondDecoder(c);
    var tb = document.getElementById('g3-table'); tb.textContent = ''; table(tb, c);
    var zl = document.getElementById('g3-zips'); zl.textContent = ''; zips(zl, c);
    var fl = document.getElementById('g3-failed'); fl.textContent = ''; failures(fl, c);
    var rl = document.getElementById('g3-rules'); rl.textContent = ''; rules(rl, c);
    if (location.hash !== '#' + c.task) history.replaceState(null, '', '#' + c.task);
  }
  D.codes.forEach(function(c, i){
    var b = H('button', null, c.short); b.type = 'button'; b.setAttribute('role', 'tab');
    b.setAttribute('data-hint', 'goal3:code'); b.onclick = function(){ draw(i); }; tabs.appendChild(b);
  });
  var start = Math.max(0, D.codes.findIndex(function(c){ return '#' + c.task === location.hash; }));
  draw(start);
  // the official entries on each code's release, as diamonds; the page stands without them
  if (typeof fetch === 'function') fetch(API + '/goals/goal3', {headers: {'Accept': 'application/json'}}).then(function(r){
    if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); }).then(function(g){
    (g.releases || []).forEach(function(rel){
      live[rel.id] = (rel.entries || []).filter(function(e){ return e.T_round_ms > 0 && e.ler_per_round > 0; }).map(function(e){
        var l = e.ler || {};
        return {f: e.family, n: e.device || e.display_name || e.id, by: e.by, s: 0, t: e.T_round_ms, l: e.ler_per_round,
                lo: l.per_round_lo || e.ler_per_round, hi: l.per_round_hi || e.ler_per_round, e: l.errors, sh: l.shots, sid: e.id,
                cf: e.conformance, gs: e.gate_set || 'ms'};
      });
    });
    draw(cur);
  }, function(){});
  // the newest campaign, when there is one; with none (or no answer) the page stays the archive's
  var arch = document.getElementById('g3-archive');
  arch.onchange = function(){ ARCH = arch.checked; draw(cur); };
  var vsel = document.getElementById('g3-variant');
  vsel.onchange = function(){ VSEL = vsel.value; draw(cur); };
  // A result anyone submits shows on every open page: the campaign is read again every minute while the
  // page is in view, and at once when it comes back into view.  The page is drawn again only when a
  // number changed, and not while a reader holds a point (its card open, or keyboard focus on it).
  var SIG = null, REFRESH_MS = 60000;
  function take(m){
    // a closed campaign's numbers are not drawn: the page keeps the archive until one is open
    if (!m || !(m.cases || []).length || m.closed) return;
    var sig = m.id + '|' + JSON.stringify(m.cases.map(function(k){ return [k.id, k.pool]; }));
    if (sig === SIG) return;
    var held = tip.style.display === 'block' || document.getElementById('g3-panels').contains(document.activeElement);
    if (CAMP && held) return;                      // the next read draws it
    SIG = sig;
    m.by = {};
    m.cases.forEach(function(k){ var code = k.code || String(k.id).split('/')[0]; (m.by[code] = m.by[code] || []).push(k); });
    CAMP = m;
    document.getElementById('g3-tasks').hidden = false;
    draw(cur);
  }
  function reread(){ if (!document.hidden) C.load(API, null).then(take, function(){}); }
  if (typeof fetch === 'function' && C) {
    C.load(API, null).then(take, function(){});
    setInterval(reread, REFRESH_MS);
    document.addEventListener('visibilitychange', reread);
  }
})();
"""


def _gs_words(d: dict) -> str:
    """The gate sets the reference points are compiled to, in qccd.ir.gate_sets' words."""
    from ..ir import gate_sets
    sets = sorted({g for c in d["codes"] for g in c.get("gate_sets") or ["ms"]})
    return " and ".join(f"{gate_sets.ENTANGLER[g]} gate set ({', '.join(gate_sets.NATIVE[g])})" for g in sets)


def _decoders(d: dict) -> str:
    """Which decoder decodes which codes, in one sentence: "the surface codes by PyMatching 2 (...)"."""
    by: dict = {}
    for c in d["codes"]:
        by.setdefault(c.get("decoder") or "", []).append(c["short"])
    return "; ".join(f"{_e(', '.join(codes))} by {_e(label)}" for label, codes in by.items() if label)


def page(PAGE: str, STYLE: str) -> str | None:
    """board/goal3/index.html, or None when this build has no Goal 3 release."""
    d = data()
    if d is None:
        return None
    from . import goal3_costs, goal3_ladder, leaderboard
    cav = "".join(f"<li><b>{_e(f)}*</b> {_e(t)}.</li>" for f, t in d["caveats"].items())
    # each family's own set, as the table's heads name them (a family keeps one set on every code)
    sets_of: dict = {}
    for c in d["codes"]:
        for f, F in ((c.get("rules") or {}).get("fams") or {}).items():
            sets_of.setdefault(f, F["set"])
    known = (d.get("rules") or {}).get("sets", {})

    def set_link(n: str) -> str:
        return f'<a href="../../rules/#set-{_e(n)}">{_e(known[n]["title"] if n in known else n)}</a>'
    own = "; ".join(f"{_e(f)} by {set_link(sets_of[f])}" for f in d["families"] if f in sets_of)
    boards = sorted({c["rules"]["board"] for c in d["codes"] if c.get("rules")})
    tries = "".join(f'<div class="g3-try" data-task="{_e(c["task"])}" hidden>'
                    + leaderboard.board_block(c["task"], c["title"], live=False, root="../../").replace(
                        "Coloured dots are submitted designs", "Diamonds are submitted designs") + "</div>"
                    for c in d["codes"])
    fams = ("<tr><td>Grid</td><td>the default QCCD machine: a &times; b X-junctions with a trap on every rail "
            "between them, every ion shuttled by itself through the junctions, under this website&rsquo;s standard "
            "rules</td><td>a, b</td></tr>"
            "<tr><td>C2LR</td><td>Cx &times; Cy cells, an X-junction and two legs each, one crystal per leg; "
            "crystals move only by swap-or-stay steps, one direction bit a leg (Yb-Ba, the demonstrated diagonals)</td>"
            "<td>Cx, Cy</td></tr>"
            "<tr><td>WISE</td><td>Cx &times; Cy cells, a junction zone and h gate zones each; parallel switched swaps, "
            "each pair exchanging its two ions in one step, in the space between its two zones, one parity and one "
            "kind of operation across the chip in a "
            "step, and every layer pays for its shims</td><td>h, Cx, Cy</td></tr>"
            "<tr><td>Cyclone</td><td>one ring of x traps of up to n ions, L-shaped junctions at its corners; the data "
            "stands still and the ancillas rotate in lockstep, an ancilla swapping its way to its trap&rsquo;s edge "
            "before it leaves; every trap holds the same number of ions, spare ions filling a trap that would be "
            "short</td><td>x, n &le; 30</td></tr>"
            "<tr><td>Helios</td><td>Quantinuum Helios&rsquo;s published floorplan: an 82-site storage ring that "
            "turns, one X junction, two caches and eight two-ion operation zones</td><td>fixed</td></tr>"
            "<tr><td>Conveyor</td><td>data traps that stand still beside one or two conveyor loops that carry the "
            "ancillas; a loop turns as one, every ion on it carried the same way, and the ancillas hop into the traps "
            "they face to gate</td><td>data traps, loops</td></tr>")
    body = (
        "<h1>Goal 3: one code at a time, every architecture</h1>"
        '<p class="sub">For each fixed QEC code, every architecture family at every size its rules allow. '
        "Each family&rsquo;s best point is in colour; every other size is grey.</p>"
        # shown once the official server lists a campaign (docs/goal3-tasks.md)
        '<p class="g3-tasks" id="g3-tasks" hidden><a href="tasks/">Tasks: help finish Goal 3 &rarr;</a> '
        "Take a case, sample it on your own computer, and submit what it found.</p>"
        '<details class="about"><summary>About this goal</summary>'
        "<p>Goal 1 ranks every code and every machine together, which leaves too many dimensions free to be one "
        "question. Goal 3 fixes the code and sweeps one axis, the architecture: which family runs the code&rsquo;s "
        "memory fastest, and which with the lowest logical error rate. A memory is the code&rsquo;s Z memory and then "
        "its X memory on the same ions, d rounds each, so a round fails when either memory does.</p>"
        "<p>Every point runs under the team&rsquo;s Helios nominal noise model (qccd-noise@3, on qccd-physics@3), and "
        "where that model has no number for an architecture, under the architecture&rsquo;s own time and heat from "
        "the team&rsquo;s transport deck and its feedback. Every family heats, and cools by the same rule and time. "
        "A laser step reaches one chain position, in every family. The circles are the reference sweep: each family "
        "at every size the deck allows, compiled by its own baseline compiler, which keeps the circuit&rsquo;s gate "
        "order, and judged by its own rule set, without the Lean certificate step. The diamonds are entries "
        "submitted to the official "
        "server, which ran every check on the board&rsquo;s own physics. "
        "Click any point to open its page: the ions moving on the machine, the program against the circuit, the "
        "rules, and the noise model&rsquo;s stim program block by block.</p>"
        f"<p>Every reference point is compiled to the {_e(_gs_words(d))}, unless its row names another set, "
        "and every entry names its own. "
        f"Every rate is sampled with a fixed seed and decoded: {_decoders(d)}. "
        "Every point has a <b>Download and reproduce</b> button, in the tables under the charts and on its own "
        "page: one zip with its circuit, machine, hardware program, noisy stim circuit and the scripts that run "
        "it again.</p>"
        f"<div class=\"tw\"><table><tr><th>family</th><th>the machine</th><th>swept</th></tr>{fams}</table></div></details>"
        '<div class="g3" id="g3">'
        '<div class="g3-tabs" id="g3-tabs" role="tablist" aria-label="Code"></div>'
        '<p class="g3-code" id="g3-code"></p>'
        '<p class="g3-camp" id="g3-camp" hidden><span id="g3-camp-text"></span> '
        '<label id="g3-variant-l" hidden>Show: <select id="g3-variant" data-hint="goal3:variant"></select></label> '
        '<label><input type="checkbox" id="g3-archive" data-hint="goal3:archive"> '
        "Show the archive (one computer, 2026-11)</label></p>"
        '<details><summary>About this code</summary><p id="g3-about"></p></details>'
        '<div class="g3-panels" id="g3-panels"></div>'
        '<div class="g3-key">'
        '<span><svg width="12" height="12"><circle cx="6" cy="6" r="5" fill="#1f5bb5"/></svg>best in its family</span>'
        '<span><svg width="12" height="12"><circle cx="6" cy="6" r="4" fill="#8f8e88"/></svg>every other size</span>'
        '<span><svg width="12" height="12"><path d="M6 0.5l5.5 5.5-5.5 5.5-5.5-5.5z" fill="#8f8e88"/></svg>'
        "submitted entry</span>"
        '<span id="g3-key-camp" hidden>'
        '<span><svg width="12" height="12"><circle cx="6" cy="6" r="4.5" fill="#1f5bb5"/></svg>finished</span> '
        '<span><svg width="12" height="12"><circle cx="6" cy="6" r="4" fill="#fff" stroke="#1f5bb5" stroke-width="2"/></svg>'
        "unfinished: hover for its progress</span> "
        '<span><svg width="16" height="16"><circle cx="8" cy="8" r="3.5" fill="#fff" stroke="#8f8e88" stroke-width="2"/>'
        '<circle cx="8" cy="8" r="7" fill="none" stroke="#b42318" stroke-width="1.5" stroke-dasharray="2.5 2"/></svg>'
        "disputed</span></span>"
        '<span id="g3-key-people" hidden></span>'
        "<span>Bars: 95% interval</span><span>Click any point to open its page</span></div>"
        '<details id="g3-best" open><summary>Each family&rsquo;s best, with its files: download and reproduce</summary>'
        '<p class="g3-dlnote">Each <b>Download and reproduce</b> button downloads one zip: the circuit (QASM), the '
        'machine, the hardware program, the stim circuit with its noise, and the Python script that samples and '
        'decodes it again. Every other size is in the full list below.</p>'
        '<div id="g3-table"></div></details>'
        '<details id="g3-decbox" hidden><summary>A second decoder, tried on the same shots: beam search</summary>'
        '<div id="g3-dec"></div></details>'
        + goal3_ladder.SECTION +
        '<details id="g3-speedbox" open hidden><summary>Against the shuttling speed</summary>'
        "<p>Each family&rsquo;s lowest-error size, with every ion carried at one speed in metres per second over "
        "its machine&rsquo;s real distances: slower costs idle time, faster costs heat.</p>"
        '<div class="g3-panels" id="g3-speed"></div><div class="g3-key" id="g3-speed-key"></div>'
        '<details><summary>The same numbers as a table</summary><div id="g3-speed-table"></div></details>'
        "<details><summary>How the speed is counted</summary>"
        "<p>In the charts at the top, a rail costs each family&rsquo;s own fixed time whatever its length: 5 "
        "&micro;s in the Helios nominal noise model, 10 &micro;s for a Cyclone move, half of WISE&rsquo;s 100 "
        "&micro;s, 400 &micro;s for a C2LR swap. Here every ion is carried at the same speed instead, over the "
        "real size of its machine (the team&rsquo;s table of sizes): 187.5 &micro;m from a C2LR or Grid trap to "
        "its junction (a 375 &micro;m cell); 150 &micro;m between two WISE gate zones and 200 &micro;m to a 250 "
        "&micro;m junction zone; 250, 350 or 450 &micro;m between Cyclone traps of up to 5, 15 or 30 ions; 250 "
        "&micro;m between Conveyor loop slots; 106 &micro;m a step round Helios&rsquo;s 2.8 mm ring and 750 "
        "&micro;m between its operation zones. A rail takes its length divided by the speed; a C2LR swap is 750 "
        "&micro;m of travel, and a WISE pair&rsquo;s merge half and split half each travel its path (150 "
        "&micro;m to a neighbour, 400 &micro;m across a junction zone, 650 &micro;m between rows), with a "
        "physical swap between them. Each shuttle leaves "
        "0.36 &times; (speed / 35 m/s)&sup2; quanta of motion behind. That is the fastest shuttle measured with "
        'less than a quantum of excitation (<a href="https://arxiv.org/abs/2201.07358">Sterk and colleagues</a>: '
        "35 m/s, at most 0.36 quanta), scaled as the square of the speed; at 4 m/s it gives 0.005 quanta a rail, "
        "which is what Quantinuum measures there for a barium&ndash;ytterbium crystal once the background heating "
        'is taken off (<a href="https://arxiv.org/abs/2206.11888">Burton and colleagues</a>: at most 0.03 quanta '
        "for a round trip of four 375 &micro;m legs). The time an ion waits inside a junction, splits and merges, "
        "and a C2LR reorder keep their own sources&rsquo; times: they are not a carry along a rail. A C2LR swap "
        "keeps its paper&rsquo;s heat, measured at 3.0 to 3.3 m/s.</p>"
        "<p>No error is charged for a shuttle itself; the noise model has none. Speed reaches the logical error "
        "rate two ways: a slower rail is more idle time on every ion that waits through it (dephasing, idle "
        "leakage and background heating all grow with time), and a faster rail is more heat for the next two-ion "
        "gate to meet, or one more cooling before it. It is a simulation assumption, not a measurement of one "
        "machine.</p>"
        "<p>The final run (the campaign of shared tasks) does not use this law: it takes the paper&rsquo;s "
        "Helios-based table instead (qccd-physics@5, qccd-noise@5). Every family is carried at 4 m/s over its "
        "rails&rsquo; real lengths, and every ion heats at the background&rsquo;s 29 quanta a second, at rest "
        "or moving, so a shuttle&rsquo;s heat is &kappa;<sub>lin</sub>d = &Gamma;<sub>bg</sub>d/v, 7.25 quanta a "
        "metre; a junction crossing adds 1 &micro;s and 4 &times; 10<sup>&minus;3</sup> quanta; a split and a "
        "merge take 80 &micro;s and leave 1 quantum each; an in-chain swap is a physical swap, 200 &micro;s "
        "and 2 quanta, with no gate error. Each architecture&rsquo;s own steps (C2LR&rsquo;s swap-or-stay, "
        "WISE&rsquo;s swap, Cyclone&rsquo;s hop) are built from these rows, and the grader prices a submitted "
        "design the same way, from its geometry.</p></details></details>"
        '<details id="g3-reproduce" open><summary>Every point: download and reproduce</summary>'
        "<p>One zip file per point: the code&rsquo;s circuit, the point&rsquo;s machine, its hardware program, the "
        "noisy stim circuit the rate was sampled from, and two Python scripts. The first samples and decodes the "
        "stim circuit again with the point&rsquo;s seed, budget and decoder, and needs only stim, numpy and the "
        "decoder; the second replays the program and rebuilds the stim circuit. The time and the stim circuit come "
        "out exactly; the rate comes out exactly with the same versions on the same kind of computer, and "
        "otherwise within its 95% interval.</p>"
        '<div id="g3-zips"></div></details>'
        + goal3_costs.section() +
        '<details><summary>The sizes that failed, and why</summary><div id="g3-failed"></div></details>'
        "<details hidden><summary>The rules each submission is judged by</summary>"
        "<p>Every submission is judged by its own rule set, as each paper is on the "
        '<a href="../../reproduce/">Reproduce</a> page. Each family of the reference sweep is one submission, '
        "its sizes together, and its machine&rsquo;s paper gives its set: "
        f"{own}. A submitted entry is "
        "judged by the set it declares, or by the board&rsquo;s ("
        + ", ".join(set_link(n) for n in boards)
        + ") when it declares none. Every rule of any of these sets is a row.</p>"
        '<div id="g3-rules"></div>'
        "<p><small>✓ the rule holds on every size; ✗ it fails, on that many sizes; ◐ it holds on some sizes "
        "and does not apply to the others; · one of its rules that does not apply to a program (why is "
        "below the table); – not one of its rules. Each rule and each set is written out on the "
        '<a href="../../rules/">Rules</a> page.</small></p></details>'
        f'<details><summary>What the starred families cannot show yet</summary><ul>{cav}</ul>'
        "<p>A size counts as failed when its compiler refused it or its program broke a rule.</p></details>"
        f"{tries}</div>"
    )
    from ..ir import gate_sets
    from .goal3_tasks import SHARED_JS
    js = SHARED_JS + SCRIPT.replace("__LADDER_JS__", goal3_ladder.JS).replace("__GATE_SETS__", json.dumps(gate_sets.labels())).replace("__DATA__", json.dumps(d, separators=(",", ":")).replace("</", "<\\/"))
    hints = "<script>window.QCCD_HINTS = Object.assign(window.QCCD_HINTS || {}, " + json.dumps(HINTS) + ");</script>"
    out = PAGE.format(title="Goal 3: one code at a time, every architecture - QCCD studio", style=STYLE,
                      extra_css=CSS + goal3_ladder.CSS + leaderboard.CSS, body=body)
    return out.replace("</body>", hints + f"<script>{js}</script>" + leaderboard.script() + "</body>", 1)


#: what each control on the page does, for the hover card and the agent (data-hint)
HINTS = {"goal3:code": {"t": "Code", "d": "Show the two charts of this fixed QEC code: every architecture family at "
                                          "every size it was run at, and the submitted entries."},
         "goal3:variant": {"t": "Show", "d": "Draw one variant of the campaign's cases: each case's reference (the MS gate "
                                            "set with its own decoder), or one gate set and decoder that people ran; a case "
                                            "nobody ran in it is left out."},
         "goal3:archive": {"t": "Show the archive (one computer, 2026-11)",
                           "d": "Draw the reference sweep's rates, each point sampled once on one computer, instead of "
                                "the campaign's rates pooled from everyone's results."}}
