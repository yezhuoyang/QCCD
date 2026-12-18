"""The total-error leaderboards of the Fault-tolerant Hamiltonian Simulation section.

A **class** of Hamiltonians is a section of the page; a **Hamiltonian** in it has one leaderboard.  A row is a
co-design: a code on a machine, with the protocol that simulates the Hamiltonian.  Rows are ranked by one number,
the total error of the whole simulation,

    total = compilation + logical rotations + memory while the data wait + gates between blocks,

and every row shows the share of each of the four.  The total is *composed*: a proved bound whose inputs (the error
of one round and of one resource state) are simulated, never a simulation of the whole system.

The numbers are data, not code: a JSON file written by the study that made them (`load`).  Today's are unpublished,
so the file lives in the private folder and only the members' index shows these boards.

    {"goal": 0.01, "max_ions": 6000,
     "classes": [{"id", "title", "about", "hamiltonians": [{"id", "title", "formula", "params", "rows": [
        {"code", "machine", "page", "tag", "spins", "sites", "copies", "block": {"code", "ancilla", "cooling", "k"},
         "blocks": [[data, star], [data, star]], "seconds": [one, half], "steps": [one, half],
         "p_L": [{"v", "how", "mark"}, ...], "parts": [[comp, rot, wait, gates], ...]}]}]}]}

Lists of two are the two noise levels (`RATES`).  The ions and the logical qubits are never written down: they follow
from the blocks (`use`), so every row can be checked by hand.  A *data* block holds the spins; a *Star* block prepares
the resource states that inject the rotations.  `max_ions` limits every ion of the machine, the cooling ions included.  `answers`, a list of {"q", "a"}, stands under the table of the ions.
"""
from __future__ import annotations

import html
import json
import math
from pathlib import Path

#: the two noise levels: the CSS class that shows a cell, its name, what it means
RATES = (("one", "Reported rates", "the error rates reported for today's trapped-ion machines"),
         ("half", "Halved rates", "every error probability divided by two: a projection, not a machine that exists"))
#: the four sources of error: id, name, colour, ink on that colour, how the number is made, the name in a column
SOURCES = (("comp", "Compilation", "#009E73", "#fff", "the product formula's error, a proved commutator bound", "Compilation"),
           ("rot", "Logical rotations", "#D55E00", "#fff",
            "the infidelity of every resource state used, simulated for one attempt, times its influence on the measured sites", "Rotations"),
           ("wait", "Memory, data waiting", "#0072B2", "#fff",
            "logical errors of the rounds in which the data wait for an accepted resource state", "Waiting"),
           ("gates", "Gates between blocks", "#56B4E9", "#0b0b0b",
            "logical errors of the transversal gates between blocks and of the rounds that follow them, in the Clifford layers and "
            "in the teleportations of the rotations; the error of one gate is simulated", "Gates"))
TOP = 8             # rows a board shows before the reader asks for all

HINTS = {
    "hamsim:rates": {"t": "Error rates", "d": "Switch every leaderboard between the error rates reported for today's "
                     "machines and the same rates halved. The order of the rows follows."},
    "hamsim:rank-total": {"t": "Rank by", "d": "Choose the number the co-designs are ranked by. The total error of the "
                          "whole simulation is the default; lower is better for all of them."},
    "hamsim:all-rows": {"t": "Show all", "d": "Show every co-design of this Hamiltonian, or only the best ones."},
}

CSS = """
.hs .hs-seg{display:inline-flex;border:1px solid #d9d8d3;border-radius:6px;overflow:hidden;vertical-align:middle}
.hs .hs-seg button{font:13px/1.3 system-ui,-apple-system,"Segoe UI",sans-serif;border:0;background:#fff;color:#52514e;padding:4px 10px;cursor:pointer}
.hs .hs-seg button+button{border-left:1px solid #d9d8d3}
.hs .hs-seg button[aria-pressed=true]{background:#0b0b0b;color:#fff}
.hs .hs-seg button:focus-visible,.hs .hs-more:focus-visible{outline:2px solid #2a78d6;outline-offset:1px}
.hs:not(.half) .r-half,.hs.half .r-one{display:none!important}
.hs .hs-eq{font:15px/1.5 ui-serif,Georgia,serif;margin:4px 0 10px;max-width:980px}
.hs .hs-key{display:flex;gap:6px 18px;flex-wrap:wrap;font:13px/1.4 system-ui,-apple-system,"Segoe UI",sans-serif;color:#52514e;margin:0 0 10px}
.hs .hs-key i,.hs .hs-pct i{display:inline-block;width:9px;height:9px;border-radius:2px;margin-right:5px;vertical-align:0}
.hs .hs-ctl{display:flex;gap:10px 16px;flex-wrap:wrap;align-items:center;font:13px/1.3 system-ui,-apple-system,"Segoe UI",sans-serif;color:#52514e}
.hs .hs-ctl select{font:inherit;padding:3px 6px}
.hs table.hs-lb td.hs-tot{font-size:15px;font-weight:650;color:#0b0b0b}
.hs table.hs-lb td.hs-tot .big{color:#8a8985;font-weight:500}
.hs .hs-met{font-size:11px;color:#1a6b34;border:1px solid #a9d3b5;border-radius:4px;padding:0 4px;margin-left:6px;font-weight:500;font-style:normal;white-space:nowrap}
.hs .hs-res .hs-met{display:table;margin:2px 0 0 auto}
.hs table.hs-lb th.hs-src,.hs table.hs-lb td.hs-src{text-align:left;min-width:330px;width:40%}
.hs .hs-res table.hs-lb th,.hs .hs-res table.hs-lb td{padding:6px 5px;min-width:0}
.hs .hs-res table.hs-lb td.hs-name,.hs .hs-res table.hs-lb th.hs-name{min-width:150px;width:20%}
.hs .hs-bar{display:flex;gap:2px;height:12px;width:100%}
.hs .hs-bar span{min-width:1px}
.hs .hs-bar span:first-child{border-radius:3px 0 0 3px}.hs .hs-bar span:last-child{border-radius:0 3px 3px 0}
.hs .hs-pct{display:grid;grid-template-columns:1fr 1fr 1.15fr 1fr;gap:0 4px;white-space:nowrap;font:11.5px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif;color:#52514e;margin-top:3px}
.hs .hs-more{font:13px/1.3 system-ui,-apple-system,"Segoe UI",sans-serif;margin-top:10px;border:1px solid #d9d8d3;background:#fff;border-radius:6px;padding:5px 12px;cursor:pointer;color:#0b0b0b}
.hs .hs-pct b{color:#0b0b0b;font-weight:600}
.hs .hs-src .hs-pct.names{color:#52514e;font-weight:400}
.hs .hs-res,.hs #best,.hs #ions,.hs h2{scroll-margin-top:64px}
.hs .hs-res:not(.all) tr.extra{display:none}
.hs table.hs-sum td:first-child,.hs table.hs-sum th:first-child,.hs table.hs-sum .l{text-align:left;white-space:normal}
.hs table.hs-lb small{display:block;font-size:11px;color:#6b6a66;font-weight:400;white-space:nowrap}
.hs table.hs-led th,.hs table.hs-led td{min-width:0!important;padding:6px 7px}
.hs table.hs-led td:first-child{min-width:190px!important}
.hs table.hs-led .hs-b{border-left:1px solid #e6e5e0}
.hs .hs-ans{font:14px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif;color:#3a3936;margin:8px 0 0;max-width:980px}
.hs .hs-old{font:13px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif;color:#52514e;margin:20px 0 -6px}
"""

JS = r"""
(function(){
  var root = document.querySelector('.hs'); if (!root) return;
  var boxes = [].slice.call(root.querySelectorAll('.hs-res'));
  if (!boxes.length) return;
  var TOP = __TOP__;
  function rate(){ return root.classList.contains('half') ? 'half' : 'one'; }
  function rank(box){
    var key = box.querySelector('select').value, body = box.querySelector('tbody');
    var get = function(r){ var v = r.getAttribute('data-' + key + '-' + rate()); if (v === null) v = r.getAttribute('data-' + key); return v === null ? Infinity : +v; };
    [].slice.call(body.rows).sort(function(a, b){ return get(a) - get(b); }).forEach(function(r, i){
      body.appendChild(r); r.cells[0].textContent = i + 1; r.classList.toggle('extra', i >= TOP);
    });
  }
  function setRate(half){
    root.classList.toggle('half', half);
    root.querySelectorAll('.hs-seg button').forEach(function(b){ b.setAttribute('aria-pressed', String((b.dataset.rate === 'half') === half)); });
    boxes.forEach(rank);
  }
  root.addEventListener('click', function(e){
    var b = e.target.closest('.hs-seg button');
    if (b) {                                  /* the rows above may change height: keep the board in place */
      var box = b.closest('.hs-res'), y = box ? box.getBoundingClientRect().top : 0;
      setRate(b.dataset.rate === 'half');
      if (box) window.scrollBy(0, box.getBoundingClientRect().top - y);
      return;
    }
    var m = e.target.closest('.hs-more');
    if (m) { var all = m.closest('.hs-res').classList.toggle('all'); m.textContent = all ? 'Show the best ' + TOP : m.dataset.all; m.setAttribute('aria-expanded', String(all)); }
  });
  boxes.forEach(function(box){ box.querySelector('select').addEventListener('change', function(){ rank(box); }); });
  setRate(false);
})();
""".replace("__TOP__", str(TOP))


# --------------------------------------------------------------------------- the data

def load(path: Path) -> dict | None:
    """The boards' data, checked: every total is the sum of its parts, every row opens a page."""
    if not path.exists():
        return None
    d = json.loads(path.read_text(encoding="utf-8"))
    ids = set()
    for h in hamiltonians(d):
        if h["id"] in ids:
            raise ValueError(f"two leaderboards are called {h['id']}")
        ids.add(h["id"])
        if not h["rows"]:
            raise ValueError(f"{h['id']}: a leaderboard with no co-design")
        for r in h["rows"]:
            if not r.get("page"):
                raise ValueError(f"{h['id']}: {r['code']} on {r['machine']} has no design page")
            if len(r["parts"]) != len(RATES) or any(p is not None and (len(p) != len(SOURCES) or min(p) < 0) for p in r["parts"]):
                raise ValueError(f"{h['id']}: {r['code']} on {r['machine']}: the sources of error are {[s[0] for s in SOURCES]}")
            for i in range(len(RATES)):
                if r["parts"][i] is None:
                    continue
                u = use(r, i)
                if u["ions"] > d["max_ions"]:
                    raise ValueError(f"{h['id']}: {r['code']} on {r['machine']} needs {u['ions']} ions")
                if u["lq_data"] != r["spins"] * r["copies"]:
                    raise ValueError(f"{h['id']}: {r['code']} on {r['machine']}: {u['lq_data']} logical qubits hold {r['copies']} copies of {r['spins']} spins")
    return d


def hamiltonians(d: dict) -> list[dict]:
    return [h for c in d["classes"] for h in c["hamiltonians"]]


def use(r: dict, i: int) -> dict:
    """What the blocks of a row are for: logical qubits and ions, of the data blocks and of the Star blocks."""
    (data, star), b = r["blocks"][i], r["block"]
    size = b["code"] + b["ancilla"] + b["cooling"]
    return {"data": data, "star": star, "lq_data": data * b["k"], "lq_star": star * b["k"], "lq": (data + star) * b["k"],
            "ions_data": data * size, "ions_star": star * size, "ions": (data + star) * size,
            "data_code": data * b["code"], "data_anc": data * b["ancilla"], "star_code": star * b["code"], "star_anc": star * b["ancilla"],
            "cooling": (data + star) * b["cooling"]}


def total(r: dict, i: int) -> float | None:
    return None if r["parts"][i] is None else sum(r["parts"][i])


def percents(parts: list[float]) -> list[int]:
    """Whole percentages that add to 100 (largest remainders)."""
    s = sum(parts)
    raw = [100 * x / s for x in parts]
    out = [int(x) for x in raw]
    for i in sorted(range(len(raw)), key=lambda i: out[i] - raw[i])[: 100 - sum(out)]:
        out[i] += 1
    return out


# --------------------------------------------------------------------------- formatting

def two(x: float) -> str:
    """Two significant digits, the precision the simulated inputs support."""
    if x == 0:
        return "0"
    e = math.floor(math.log10(abs(float(f"{x:.1e}"))))
    if e >= 2:
        return f"{round(x, 1 - e):,.0f}"
    return f"{x:.{max(0, 1 - e)}f}"


def sci(x: float) -> str:
    m, e = f"{x:.1e}".split("e")
    return f"{m}×10<sup>{int(e)}</sup>"


def clock(s: float) -> str:
    return f"{s:.0f} s" if s < 120 else f"{s / 60:.0f} min" if s < 7200 else f"{s / 3600:.1f} h"


def esc(s) -> str:
    return html.escape(str(s), quote=True)


def _both(make, cls: str = "", tag: str = "div") -> str:
    """One cell's content at each noise level; the page shows one of them."""
    return "".join(f'<{tag} class="r-{rid}{" " + cls if cls else ""}">{make(i)}</{tag}>' for i, (rid, *_) in enumerate(RATES))


def _total_cell(r: dict, goal: float):
    def make(i):
        t = total(r, i)
        if t is None:
            return "—"
        tip = "composed: " + " + ".join(f"{two(p)} {s[1].lower()}" for p, s in zip(r["parts"][i], SOURCES))
        if t >= 1:
            return f'<span class="big" title="{esc(tip + ". A bound above 1 says nothing about the result")}">{two(t)}</span>'
        return f'<span title="{esc(tip)}">{two(t)}</span>' + ('<span class="hs-met" title="total error at most '
                                                              f'{goal:g}">meets the goal</span>' if t <= goal else "")
    return _both(make)


def _shares(r: dict):
    def make(i):
        parts = r["parts"][i]
        if parts is None:
            return "—"
        pct = percents(parts)
        bar = "".join(f'<span style="flex:{max(p, 0.2):g} 1 0;background:{s[2]};color:{s[3]}" title="{esc(f"{s[1]}: {q}%, {two(p_)}")}">'
                      f'</span>' for p, q, p_, s in zip([100 * x / sum(parts) for x in parts], pct, parts, SOURCES))
        txt = "".join(f'<span title="{esc(s[1])}"><i style="background:{s[2]}"></i><b>{q}%</b> {two(p_)}</span>' for q, p_, s in zip(pct, parts, SOURCES))
        return f'<div class="hs-bar" role="img" aria-label="{esc(", ".join(f"{s[1]} {q} percent" for q, s in zip(pct, SOURCES)))}">{bar}</div><div class="hs-pct">{txt}</div>'
    return _both(make)


# --------------------------------------------------------------------------- the page

RANKS = (("total", "Total error"), ("comp", "Compilation error"), ("rot", "Rotation error"), ("mem", "Memory error"),
         ("ions", "Ions"), ("seconds", "Time per shot"))


def _seg() -> str:
    return ('<span class="hs-seg" role="group" aria-label="error rates" data-hint="hamsim:rates">'
            + "".join(f'<button type="button" data-rate="{rid}" aria-pressed="{"true" if not i else "false"}" title="{esc(about)}">{esc(name)}</button>'
                      for i, (rid, name, about) in enumerate(RATES)) + "</span>")


def _row(r: dict, goal: float, place: int) -> str:
    data = {}
    for i, (rid, *_) in enumerate(RATES):
        if r["parts"][i] is None:
            continue
        c, o, w, k = r["parts"][i]
        data |= {f"total-{rid}": c + o + w + k, f"comp-{rid}": c, f"rot-{rid}": o, f"mem-{rid}": w + k, f"seconds-{rid}": r["seconds"][i],
                 f"ions-{rid}": use(r, i)["ions"]}
    attrs = " ".join(f'data-{k}="{v!r}"' for k, v in data.items())
    size = f'{r["sites"]} ({r["spins"]})' if r["sites"] != r["spins"] else str(r["spins"])
    pl = _both(lambda i: "—" if r["p_L"][i] is None else f'<span title="{esc(r["p_L"][i]["how"])}">{"&lt;" if r["p_L"][i]["mark"] == "<" else ""}'
               f'{sci(r["p_L"][i]["v"])}{"*" if r["p_L"][i]["mark"] == "*" else ""}</span>')
    time = _both(lambda i: "—" if r["parts"][i] is None else f'<span title="composed: {r["steps"][i]} Trotter steps, the expected wait for every resource state included">{clock(r["seconds"][i])}</span>')
    def qubits(i):
        if r["parts"][i] is None:
            return "—"
        u, k = use(r, i), r["block"]["k"]
        tip = f'{u["data"]} data blocks x {k} = {u["lq_data"]} logical qubits hold {r["copies"]} x {r["spins"]} spins; {u["star"]} Star blocks x {k} = {u["lq_star"]} inject the rotations'
        return f'<span title="{esc(tip)}">{u["lq"]}<small>{u["lq_data"]} + {u["lq_star"]}</small></span>'

    def ions(i):
        if r["parts"][i] is None:
            return "—"
        u, b = use(r, i), r["block"]
        tip = f'{u["data"]} data blocks + {u["star"]} Star blocks, each of {b["code"]} code ions + {b["ancilla"]} ancillas + {b["cooling"]} cooling ions'
        return f'<span title="{esc(tip)}">{u["ions"]:,}<small>{u["ions_data"]:,} + {u["ions_star"]:,}</small></span>'
    tag = f'<span class="hs-tag" title="{esc(r["about"])}">{esc(r["tag"])}</span>' if r.get("tag") else ""
    return (f'<tr {attrs}{" class=extra" if place > TOP else ""}><td>{place}</td><td class="hs-name"><a href="{esc(r["page"])}" '
            f'title="open the design: one round of error correction of this code, animated on this machine">{esc(r["code"])} on {esc(r["machine"])}</a>{tag}</td>'
            f'<td class="hs-tot k-composed">{_total_cell(r, goal)}</td><td class="hs-src">{_shares(r)}</td>'
            f'<td>{size}</td><td class="hs-use">{_both(qubits)}</td><td class="hs-use">{_both(ions)}</td><td class="k-composed">{pl}</td><td class="k-composed">{time}</td></tr>')


def board(h: dict, d: dict) -> str:
    rows = sorted(h["rows"], key=lambda r: (total(r, 0) is None, total(r, 0)))
    sites = any(r["sites"] != r["spins"] for r in rows)
    opts = "".join(f'<option value="{k}">{esc(t)} ↓ lower is better</option>' for k, t in RANKS)
    chips = "".join(f"<span>{c}</span>" for c in h["params"])
    names = '<div class="hs-pct names">' + "".join(f'<span title="{esc(s[1] + ": " + s[4])}"><i style="background:{s[2]}"></i>{esc(s[5])}</span>' for s in SOURCES) + "</div>"
    more = (f'<button type="button" class="hs-more" data-hint="hamsim:all-rows" aria-expanded="false" data-all="Show all {len(rows)}">Show all {len(rows)}</button>'
            if len(rows) > TOP else "")
    return (f'<div class="hs-inst hs-res" id="{esc(h["id"])}"><div class="hs-top"><div><h3>{esc(h["title"])}</h3><div class="hs-formula">{h["formula"]}</div>'
            f'<div class="hs-chips">{chips}</div></div><div class="hs-ctl">{_seg()}<label>Rank by <select data-hint="hamsim:rank-total" aria-label="rank by">{opts}</select></label></div></div>'
            f'<div class="tw"><table class="hs-lb"><thead><tr><th>#</th><th class="hs-name">Co-design</th>'
            f'<th title="composed: the sum of the four sources">Total error</th><th class="hs-src">Where the error comes from{names}</th>'
            f'<th{" title=" + chr(34) + "lattice sites, and in parentheses the spins after the encoding" + chr(34) if sites else ""}>{"Sites (spins)" if sites else "Spins"}</th>'
            f'<th class="hs-use" title="of all blocks; below: those that hold the spins + those of the Star blocks, which inject the rotations">Logical qubits<small>data + Star</small></th>'
            f'<th class="hs-use" title="every ion of the machine: code ions, ancillas and cooling ions of all blocks; below: data blocks + Star blocks">Ions<small>data + Star</small></th>'
            f'<th title="logical error of one logical qubit in one round of error correction">Logical error rate</th><th>Time per shot</th></tr></thead>'
            f'<tbody>{"".join(_row(r, d["goal"], i + 1) for i, r in enumerate(rows))}</tbody></table></div>{more}</div>')


def intro(d: dict) -> str:
    """The metric, the key of the four colours, and the best co-design of every Hamiltonian."""
    hs = hamiltonians(d)
    codes = {r["code"] for h in hs for r in h["rows"]}
    machines = {r["machine"] for h in hs for r in h["rows"]}
    key = "".join(f'<span title="{esc(s[4])}"><i style="background:{s[2]}"></i>{esc(s[1])}</span>' for s in SOURCES)
    rows = []
    for h in hs:
        cells = []
        for i in range(len(RATES)):
            r = min((r for r in h["rows"] if total(r, i) is not None), key=lambda r: total(r, i))
            t = total(r, i)
            big = SOURCES[max(range(len(SOURCES)), key=lambda k: r["parts"][i][k])]
            share = percents(r["parts"][i])[SOURCES.index(big)]
            cells.append((t, r, big, share))
        (a, ra, ba, sa), (b, rb, bb, sb) = cells
        num = lambda t: f'<span class="big" title="a bound above 1 says nothing">{two(t)}</span>' if t >= 1 else two(t) + (f'<span class="hs-met">meets the goal</span>' if t <= d["goal"] else "")
        src = lambda s, p: f'<i style="display:inline-block;width:9px;height:9px;border-radius:2px;margin-right:5px;background:{s[2]}"></i>{esc(s[1])}, {p}%'
        who = lambda r: f'<span style="white-space:nowrap">{esc(r["code"])}</span> on {esc(r["machine"])}'
        best = who(ra) if who(ra) == who(rb) else f"{who(ra)}; halved: {who(rb)}"
        rows.append(f'<tr><td><a href="#{esc(h["id"])}">{esc(h["title"])}</a></td><td class="l" style="white-space:nowrap">{best}</td><td class="hs-tot k-composed">{num(a)}</td><td class="l">{src(ba, sa)}</td>'
                    f'<td class="hs-tot k-composed">{num(b)}</td><td class="l">{src(bb, sb)}</td></tr>')
    caution = f'<p class="hs-ans">{esc(d["caution"])}</p>' if d.get("caution") else ""
    word = lambda n, w: f"<span><b>{n}</b> {w}{'' if n == 1 else 's'}</span>"
    return (f'<p class="hs-eq"><b>Total error</b> = compilation + logical rotations + logical memory. It bounds how far the result of the whole simulation, '
            f'measured on two neighboring sites, can be from the exact one. The goal is at most {d["goal"]:g} at time <i>t</i> = 1/<i>J</i>, on a machine of at most {d["max_ions"]:,} ions, cooling ions included.</p>'
            f'<div class="hs-chips">{word(len(d["classes"]), "class").replace("classs", "classes")}{word(len(hs), "Hamiltonian")}{word(len(codes), "code")}{word(len(machines), "machine")}'
            f'<span title="these results are not published yet">members only</span></div>'
            f'<div class="hs-inst" id="best"><h3>The best co-design for each Hamiltonian</h3><div class="tw"><table class="hs-lb hs-sum"><thead><tr><th>Hamiltonian</th><th class="l">Best co-design</th>'
            f'<th title="{esc(RATES[0][2])}">Total error, reported rates</th><th class="l">Largest source</th><th title="{esc(RATES[1][2])}">Total error, halved rates</th><th class="l">Largest source</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div>{caution}</div><div class="hs-key">{key}</div>')


def studied(h: dict) -> dict:
    """The co-design of a Hamiltonian that was analyzed in full (the tagged row); without one, the best at the reported rates."""
    rows = [r for r in h["rows"] if total(r, 0) is not None]
    return min([r for r in rows if r.get("tag")] or rows, key=lambda r: total(r, 0))


def ledger(d: dict) -> str:
    """Every ion and every logical qubit of the co-design of each Hamiltonian that was analyzed in full, by purpose, and how to check a row."""
    rows = []
    for h in hamiltonians(d):
        r = studied(h)
        u = use(r, 0)
        n = f'{r["sites"]} ({r["spins"]})' if r["sites"] != r["spins"] else str(r["spins"])
        rows.append(f'<tr><td><a href="#{esc(h["id"])}">{esc(h["title"])}</a></td><td>{n}</td><td>{r["copies"]}</td><td class="hs-b">{u["data"]}</td><td>{u["star"]}</td>'
                    f'<td class="hs-b">{u["lq_data"]}</td><td>{u["lq_star"]}</td>'
                    + "".join(f'<td{" class=hs-b" if k.endswith("code") else ""}>{u[k]:,}</td>' for k in ("data_code", "data_anc", "star_code", "star_anc"))
                    + f'<td class="hs-b">{u["cooling"]:,}</td><td class="hs-b"><b>{u["ions"]:,}</b></td></tr>')
    r = studied(hamiltonians(d)[0])
    which = ", ".join(sorted({f'{x["code"]} on {x["machine"]}' for x in map(studied, hamiltonians(d))}))
    u, b = use(r, 0), r["block"]
    check = (f'Check the first row: {r["copies"]} copies × {r["spins"]} spins = {u["lq_data"]} logical qubits = {u["data"]} data blocks × {b["k"]}; '
             f'({u["data"]} + {u["star"]}) blocks × ({b["code"]} code ions + {b["ancilla"]} ancillas + {b["cooling"]} cooling ions) = {u["ions"]:,} ions.')
    answers = "".join(f'<p class="hs-ans"><b>{esc(x["q"])}</b> {esc(x["a"])}</p>' for x in d.get("answers", []))
    return ('<div class="hs-inst" id="ions"><h3>How the ions are used</h3>'
            f'<p class="hs-ans">One co-design for each Hamiltonian, the one we analyzed in full: {esc(which)}. <b>Data blocks</b> hold the spins. <b>Star blocks</b> prepare the resource states that inject the rotations.</p>'
            '<div class="tw"><table class="hs-lb hs-sum hs-led"><thead><tr><th rowspan="2">Hamiltonian</th><th rowspan="2" title="lattice sites; in parentheses the spins after the encoding">Sites (spins)</th>'
            '<th rowspan="2" title="independent copies of the system that run at once">Copies</th><th colspan="2" class="hs-b">Blocks</th><th colspan="2" class="hs-b">Logical qubits</th>'
            '<th colspan="2" class="hs-b">Ions, data blocks</th><th colspan="2" class="hs-b">Ions, Star blocks</th><th rowspan="2" class="hs-b" title="the ions that cool the others, of all blocks">Cooling ions</th><th rowspan="2" class="hs-b">All ions</th></tr>'
            '<tr><th class="hs-b">data</th><th>Star</th><th class="hs-b">spins</th><th>Star</th><th class="hs-b">code</th><th>ancilla</th><th class="hs-b">code</th><th>ancilla</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div><p class="hs-ans">{check}</p>{answers}</div>')


def legend(d: dict) -> str:
    return ('<p class="hs-legend"><b>Total error.</b> A composed bound: one code block, one round and one resource state are simulated, and a theorem adds them up. The whole system is never simulated. '
            'A gray value above 1 says nothing about the result. <b>Logical error rate.</b> Per logical qubit and round; * extrapolated from a higher noise level, &lt; an upper limit because no failure was seen. '
            + " ".join(esc(x) for x in d.get("notes", [])) + "</p>")
