"""The website's Fault-tolerant Hamiltonian Simulation section (docs/hamsim.md, L7).

    hamsim/index.html          the goal, the five layers, and a leaderboard for each Hamiltonian
    hamsim/index.public.html   the same without unpublished entries: what a visitor is served
    hamsim/e/<entry>.html      a published entry: its programs, layer beside layer, and its checks
    hamsim/m/<entry>.html      an unpublished entry's, under a path only members are served
    hamsim/e/<entry>.studio.html   its Studio page: the machine programme under the same layers

A co-design is four programs: a Hamiltonian (.ham), a logical circuit (.lq), the code's protocols
(.qec) and the circuit a machine was compiled from (docs/hamsim-languages.md).  The pages show
the texts themselves; a layer's checks stand on the lines they are about.  Each leaderboard ranks
by the metric its reader picks.  Every number says whether it is concrete, composed or quoted, and
how it was made.  The web server picks the index form (qccd/site/deploy/nginx-access.conf);
`qccd/site/access.py` lists the guarded path.
"""
from __future__ import annotations

import html
import json
import math

from . import catalogue as cg
from .lang import ham as hamlang
from .lang import stack as lstack

TITLE = "Fault-tolerant Hamiltonian Simulation"
PUBLIC_DIR, MEMBER_DIR = "e", "m"
GOAL = ("For any Hamiltonian: compile it, find the best QEC code and the best QCCD machine, verify every "
        "layer, and evaluate the result.")

HINTS = {
    "hamsim:rank": {"t": "Rank by",
                    "d": "Choose the number this Hamiltonian's co-designs are ranked by; the arrow says "
                         "whether lower or higher is better. Rows without that number go last."},
}

CSS = """
.hs .sub{color:#52514e;max-width:860px}
.hs .hs-goal{font-size:19px;line-height:1.45;max-width:880px;margin:6px 0 12px;color:#0b0b0b}
.hs .hs-goal b{font-size:11px;letter-spacing:.09em;text-transform:uppercase;color:#a8611a;margin-right:8px;vertical-align:2px}
.hs .hs-chips{display:flex;gap:8px;flex-wrap:wrap;margin:0 0 8px;font:13px/1.3 system-ui,-apple-system,"Segoe UI",sans-serif}
.hs .hs-chips span{border:1px solid #e6e5e1;border-radius:12px;padding:2px 10px;color:#52514e;background:#fff}
.hs .hs-chips b{color:#0b0b0b}
.hs .k-composed{font-style:italic}
.hs .k-quoted::after{content:"q";font-size:9px;vertical-align:super;color:#a8611a;margin-left:1px}
.hs h2{margin-top:34px}
/* the five layers, each a card with its own text */
.hs .hs-pipe{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:10px;margin:18px 0 6px}
.hs .hs-card{border:1px solid #e6e5e1;border-radius:8px;background:#fff;display:flex;flex-direction:column;min-width:0;
  position:relative;text-decoration:none;color:inherit}
.hs a.hs-card:hover{border-color:#9db9e3;box-shadow:0 1px 6px rgba(42,120,214,.15)}
.hs .hs-card:not(:last-child)::after{content:"\\2192";position:absolute;right:-11px;top:9px;color:#8a8985;font-size:13px;z-index:1}
.hs .hs-card h4{margin:0;padding:8px 10px 0;font:600 11px/1.2 system-ui,-apple-system,"Segoe UI",sans-serif;letter-spacing:.07em;
  text-transform:uppercase;color:#1d2b4a}
.hs .hs-card .hs-lang{padding:2px 10px 6px;font:12px/1.3 system-ui,-apple-system,"Segoe UI",sans-serif;color:#8a8985}
.hs .hs-card pre{margin:0;padding:7px 10px;border-top:1px solid #eeede9;border-bottom:1px solid #eeede9;background:#fbfaf8;
  font:11px/1.5 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;white-space:pre;overflow:hidden;flex:1;color:#1b1b19}
.hs .hs-card .hs-foot{padding:5px 10px 7px;font:12px/1.3 system-ui,-apple-system,"Segoe UI",sans-serif;color:#1f7a3a}
.hs .hs-eg{font:12.5px/1.4 system-ui,-apple-system,"Segoe UI",sans-serif;color:#8a8985;margin:2px 0 0}
@media (max-width:1000px){.hs .hs-pipe{grid-template-columns:repeat(2,minmax(0,1fr))}.hs .hs-card::after{display:none}}
@media (max-width:560px){.hs .hs-pipe{grid-template-columns:minmax(0,1fr)}}
/* a Hamiltonian and its leaderboard */
.hs .hs-formula{font-family:ui-serif,Georgia,serif;font-size:17px;margin:2px 0 8px}
.hs .hs-inst{border:1px solid #e6e5e1;border-radius:8px;padding:12px 16px 14px;margin:14px 0 22px;background:#fff}
.hs .hs-inst h3{margin:2px 0 4px}
.hs .hs-top{display:flex;gap:10px 24px;flex-wrap:wrap;align-items:flex-end;justify-content:space-between;margin-bottom:8px}
.hs .hs-rankby{font:13px/1.3 system-ui,-apple-system,"Segoe UI",sans-serif;color:#52514e}
.hs .hs-rankby select{font:inherit;padding:3px 6px}
.hs table.hs-lb{border-collapse:collapse;font-size:13px;width:100%}
.hs table.hs-lb th,.hs table.hs-lb td{padding:6px 8px;border-bottom:1px solid #eeede9;text-align:right;white-space:nowrap}
.hs table.hs-lb th{font-weight:600;color:#52514e;vertical-align:bottom;white-space:normal;min-width:64px}
.hs table.hs-lb td.hs-name,.hs table.hs-lb th.hs-name{text-align:left;white-space:normal;min-width:220px;width:38%}
.hs table.hs-lb th.hs-rank{color:#0b0b0b;box-shadow:inset 0 -2px 0 #2a78d6}
.hs table.hs-lb td.hs-rankv{color:#0b0b0b;font-weight:600}
.hs .hs-tag{font-size:11px;color:#a8611a;border:1px solid #e9c9a6;border-radius:4px;padding:0 4px;margin-left:6px}
.hs .hs-by{color:#8a8985;font-size:12px}
.hs .hs-open{display:flex;gap:6px;flex-wrap:wrap;margin-top:5px}
.hs a.hs-play{display:inline-block;font:12px/1.3 system-ui,-apple-system,"Segoe UI",sans-serif;color:#1f5bb5;text-decoration:none;
  border:1px solid #d5e2f5;border-radius:6px;padding:2px 8px;background:#f6f9fe}
.hs a.hs-play:hover{border-color:#9db9e3}
.hs a.hs-play.big{font-size:14px;font-weight:600;padding:6px 12px;border-color:#bcd4f2;background:#eef3fb}
.hs .hs-legend{font:12.5px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif;color:#8a8985;margin-top:18px}
.hs .hs-legend b{color:#52514e;font-weight:600}
/* an entry: its numbers as tiles, its layers side by side, the rest folded */
.hs .hs-tiles{display:flex;gap:8px;flex-wrap:wrap;margin:12px 0 14px}
.hs .hs-tile{border:1px solid #e6e5e1;border-radius:8px;background:#fff;padding:6px 12px 7px;min-width:96px}
.hs .hs-tile small{display:block;font:11px/1.3 system-ui,-apple-system,"Segoe UI",sans-serif;color:#8a8985}
.hs .hs-tile span{font:600 17px/1.3 system-ui,-apple-system,"Segoe UI",sans-serif;color:#0b0b0b}
.hs .hs-layers{height:min(80vh,860px);min-height:420px;display:flex;margin:8px 0 14px;
  width:min(1560px,calc(100vw - 40px));position:relative;left:50%;transform:translateX(-50%)}
.hs .hs-how{color:#8a8985;font-size:12px}
.hs details.hs-fold{border-top:1px solid #eeede9;padding:8px 0}
.hs details.hs-fold>summary{cursor:pointer;font:600 14px/1.4 system-ui,-apple-system,"Segoe UI",sans-serif;color:#1d2b4a}
.hs table.hs-stack{border-collapse:collapse;font-size:13.5px;width:100%;margin:8px 0 12px}
.hs table.hs-stack td,.hs table.hs-stack th{padding:6px 9px;border-bottom:1px solid #eeede9;text-align:left;vertical-align:top}
.hs .hs-ok{color:#1f7a3a;font-weight:600}.hs .hs-no{color:#b3261e;font-weight:600}
"""

RANK_JS = r"""
(function(){
  document.querySelectorAll('.hs .hs-inst').forEach(function(box){
    var sel = box.querySelector('select'), body = box.querySelector('tbody');
    var head = box.querySelector('th.hs-rank');
    if (!sel || !body || !head) return;
    function rank(){
      var o = sel.options[sel.selectedIndex], key = o.value, low = o.dataset.better === 'low';
      var rows = Array.prototype.slice.call(body.rows);
      rows.sort(function(a, b){
        var x = a.dataset[key], y = b.dataset[key];
        var nx = (x === undefined || x === ''), ny = (y === undefined || y === '');
        if (nx || ny) return nx - ny;
        return low ? x - y : y - x;
      });
      box.querySelectorAll('[data-k]').forEach(function(c){ c.style.display = c.dataset.k === key ? 'none' : ''; });
      head.textContent = o.dataset.title;
      head.title = o.title;
      rows.forEach(function(r, i){
        body.appendChild(r);
        r.cells[0].textContent = i + 1;
        var shown = JSON.parse(r.dataset.shown || '{}'), cell = r.cells[r.cells.length - 1];
        cell.innerHTML = shown[key] || '—';
      });
    }
    sel.addEventListener('change', rank);
    rank();
  });
})();
"""

#: an entry page mounts the layers widget (qccd/viz/js/layers.js, the one a design page inlines)
#: and gives it a way to check edited texts: the section's own checker, run in a worker
#: (web/worker.js, with the languages' sources beside it)
MOUNT_JS = r"""
(function(){
  var el = document.getElementById('hs-layers'), data = document.getElementById('hs-layers-data');
  if (!el || !data || !window.QCCDLayers) return;
  var S = JSON.parse(data.textContent), w = window.innerWidth;
  var files = {};
  S.layers.forEach(function(l){ files[l.id] = l.file; });
  function text(k){
    var L = S.layers.filter(function(l){ return l.id === k; })[0];
    return L ? L.lines.map(function(sp){ return sp.map(function(x){ return x[1]; }).join(''); }).join('\n') : null;
  }
  var base = {files: files, gates: text('gates'), gates_file: files.gates, machine: S.machine};
  var worker = null, seq = 0, waiting = {}, say = null;
  function fail(why){
    for (var id in waiting) waiting[id].no(new Error(why));
    waiting = {}; worker = null;
  }
  function run(req, tell){
    say = tell;
    if (!worker) {
      try { worker = new Worker(new URL('../check/worker.js', location.href), {type: 'module'}); }
      catch (e) { return Promise.reject(new Error('this browser cannot start the checker here')); }
      worker.onmessage = function(e){
        var m = e.data || {};
        if (m.progress) { if (say) say(m.progress); return; }
        if (m.fatal) { fail(m.fatal); return; }
        var p = waiting[m.id];
        if (!p) return;
        delete waiting[m.id];
        if (m.ok) p.yes(JSON.parse(m.out)); else p.no(new Error(m.error));
      };
      worker.onerror = function(){ fail('the checker did not load'); };
    }
    return new Promise(function(yes, no){
      var id = ++seq;
      waiting[id] = {yes: yes, no: no};
      worker.postMessage({id: id, fn: 'check', arg: JSON.stringify(Object.assign({}, base, req))});
    });
  }
  QCCDLayers.mount(el, S, {store: 'qccd.hamsim.ly.', width: 300,
    cols: w < 760 ? ['lq'] : w < 1100 ? ['lq', 'qec'] : w < 1400 ? ['ham', 'lq', 'qec'] : null,
    edit: {layers: ['ham', 'lq', 'qec'], run: run}});
})();
"""


# --------------------------------------------------------------------------- formatting

def fmt(v) -> str:
    if v is None:
        return "—"
    if isinstance(v, str):
        return html.escape(v)
    if isinstance(v, int) or (isinstance(v, float) and v.is_integer() and abs(v) < 1e6):
        return f"{int(v):,}"
    if v == 0:
        return "0"
    e = math.floor(math.log10(abs(v)))
    if -3 <= e < 4:
        return f"{v:.{max(0, 2 - e)}f}"
    m, x = f"{v:.2e}".split("e")
    return f"{m}×10<sup>{int(x)}</sup>"


def _tip(n: cg.Number) -> str:
    return html.escape(f"{n.kind}: {n.how}" if n.how else n.kind, quote=True)


def _num_cell(n: cg.Number | None, key: str = "") -> str:
    k = f' data-k="{key}"' if key else ""
    if n is None:
        return f"<td{k}>—</td>"
    return f'<td{k} class="k-{n.kind}" title="{_tip(n)}">{fmt(n.value)}{(" " + n.unit) if n.unit and n.value is not None else ""}</td>'


def _href(j: cg.Judged, depth_from_hamsim: int = 0) -> str:
    d = MEMBER_DIR if j.entry.restricted else PUBLIC_DIR
    return f"{'../' * depth_from_hamsim}{d}/{j.entry.id}.html"


def _studio(j: cg.Judged) -> str:
    """The entry's Studio page (its machine programme, animated), beside its own page."""
    return f"{j.entry.id}.studio.html"


def _machine_name(j: cg.Judged) -> str:
    fam, name = j.entry.machine
    return f"{html.escape(fam)} {html.escape(name)}"


def _painted(lang: str, lines: list[str], ins=()) -> str:
    """Lines of a program, coloured as the layers widget colours them (its stylesheet is on the page)."""
    out = []
    for ln in lines:
        out.append("".join(f'<span class="ly-t-{cls}">{html.escape(t)}</span>' if cls else html.escape(t)
                           for cls, t in lstack.paint(lang, ln, ins)))
    return "\n".join(out)


def _statement(prog, key: str) -> str:
    """A statement of a Hamiltonian program as it is written, across its continuation lines."""
    lines = prog.text.split("\n")
    start = prog.lines[key]
    ends = sorted(v for v in prog.lines.values() if isinstance(v, int) and v > start)
    return " ".join(lines[start - 1:(ends[0] - 1 if ends else len(lines))])


# --------------------------------------------------------------------------- the five layers

def _first(lines: list[str], starts: str) -> str | None:
    return next((ln for ln in lines if ln.strip().startswith(starts)), None)


def _samples(j: cg.Judged, st) -> list[dict]:
    """The five layers of one co-design, a few of its own lines each."""
    e = j.entry
    ins = tuple(st.qec.instructions())
    ham_lines = [ln for ln in st.texts["ham"].split("\n") if ln.strip() and not ln.strip().startswith("%")]
    lq_all = st.texts["lq"].split("\n")
    lq_lines = [x for x in (_first(lq_all, "block"), _first(lq_all, "repeat")) if x]
    seen = set()
    for ln in lq_all[lq_all.index(lq_lines[-1]):] if lq_lines else lq_all:
        word = ln.strip().split("(")[0].split(" ")[0]
        if word in ins and word not in seen and word not in ("h", "s", "sdg"):
            seen.add(word)
            lq_lines.append(ln)
    lq_lines.append("    …")
    qec_all = st.texts["qec"].split("\n")
    qec_lines = []
    for name, whole in (("cx", True), ("rz", False)):
        p = st.qec.protocols.get(name)
        if p:
            qec_lines += qec_all[p.line - 1:p.end] if whole else qec_all[p.line - 1:p.impl_line] + ["{ … }"]
    from . import syndrome
    qasm = syndrome.memory_experiment(e.code, rounds=1, basis="Z").qasm.split("\n")
    gate_lines = [x for x in (_first(qasm, "qreg"), _first(qasm, "h "), _first(qasm, "cx "),
                              next((ln for ln in qasm[::-1] if ln.startswith("cx ")), None), _first(qasm, "measure")) if x] + ["…"]

    def passed(*layers: str) -> str:
        cs = [c for c in j.checks if c.layer in layers]
        return f"✓ {len(cs)} check{'s' if len(cs) != 1 else ''}" if cs and all(c.ok for c in cs) else ""

    t, n_instr, ions = j.number("t_round"), j.number("instructions"), j.number("block_ions")
    machine = [_machine_name(j)] + [f"{fmt(n.value)} {what}" for n, what in
                                    ((ions, "ions a block"), (n_instr, "instructions"), (t, "ms a syndrome round")) if n]
    return [
        {"title": "Hamiltonian", "lang": "LaTeX-style", "code": _painted("ham", ham_lines), "foot": passed("L0 Hamiltonian", "L1 algorithm")},
        {"title": "Logical circuit", "lang": "QASM-style, whole blocks only", "code": _painted("lq", lq_lines, ins),
         "foot": passed("L2 logical program")},
        {"title": "QEC protocols", "lang": "how each instruction is lowered", "code": _painted("qec", qec_lines, ins),
         "foot": passed("L3 code")},
        {"title": "Gates", "lang": "OpenQASM", "code": _painted("qasm", gate_lines), "foot": passed("L4 syndrome circuit")},
        {"title": "Hardware", "lang": "machine instructions", "code": "\n".join(machine), "foot": passed("L5 machine"),
         "href": f"{MEMBER_DIR if e.restricted else PUBLIC_DIR}/{_studio(j)}"},
    ]


def _pipeline(cat: dict) -> str:
    """The five layers as cards, with the texts of the first co-design that has written its programs."""
    for j in cat["entries"]:
        st = cg.stack_of(j.entry, j.instance)
        if st is None or not st.ok or j.entry.restricted:
            continue
        cards = "".join(
            f'<a class="hs-card" href="{c.get("href") or _href(j) + "#layers"}"><h4>{c["title"]}</h4>'
            f'<div class="hs-lang">{c["lang"]}</div><pre>{c["code"]}</pre><div class="hs-foot">{c["foot"] or "&nbsp;"}</div></a>'
            for c in _samples(j, st))
        return (f'<div class="hs-pipe">{cards}</div><p class="hs-eg">The texts of <a href="{_href(j)}">'
                f'{html.escape(j.entry.title)}</a>. Open a layer to read, edit and check all five side by side.</p>')
    return ""


# --------------------------------------------------------------------------- the index

#: the columns every board shows, when some entry has them; every other number is on the entry's
#: page, and any of them can be the board's last column, the one it is ranked by
SHOWN = ("ions", "data_ions", "layers_step", "trotter_err", "eps_run")


def _numbers(entries: list[cg.Judged]) -> list[cg.Number]:
    """Every number some entry states, that is a number (not a name), in the order stated."""
    seen, out = set(), []
    for j in entries:
        for n in j.numbers:
            if n.id not in seen and not isinstance(n.value, str):
                seen.add(n.id)
                out.append(n)
    return out


def _shown(n: cg.Number | None) -> str:
    if n is None or n.value is None:
        return "—"
    return fmt(n.value) + (f" {n.unit}" if n.unit else "")


def _instance_head(inst: cg.Instance, formula: str) -> str:
    """The Hamiltonian as its program writes it, and its facts as chips."""
    h = inst.h
    chips = [f"<b>{h.n}</b> spins", f"<b>{len(h.bonds)}</b> bonds", f"<b>{len(h.groups)}</b> Trotter groups",
             f"J = {h.J:g}, Δ = {h.delta:g}"]
    prog = inst.program
    if prog is not None:
        formula = hamlang.to_html(_statement(prog, "H"))
        ev = prog.evolve
        if ev:
            chips.append(f"t = {ev['t']:g}, δt = {ev['dt']:g}, order {ev['order']}")
    return (f'<div><h3>{html.escape(inst.title)}</h3><div class="hs-formula">{formula}</div>'
            f'<div class="hs-chips" title="{html.escape(inst.about, quote=True)}">'
            + "".join(f"<span>{c}</span>" for c in chips) + "</div></div>")


def _board(inst: cg.Instance, entries: list[cg.Judged], formula: str = "") -> str:
    nums = _numbers(entries)
    rankable = [c for c in nums if c.better]
    cols = sorted((c for c in nums if c.id in SHOWN), key=lambda c: SHOWN.index(c.id))
    default = next((c.id for c in rankable if c.id == "eps_run"), rankable[0].id if rankable else "")
    opts = "".join(
        f'<option value="{c.id}" data-better="{c.better}" data-title="{html.escape(c.title, quote=True)}" '
        f'title="{html.escape(c.kind + ": " + c.how, quote=True)}"{" selected" if c.id == default else ""}>'
        f'{html.escape(c.title)} {"↓ lower is better" if c.better == "low" else "↑ higher is better"}</option>'
        for c in rankable)
    head = "".join(f'<th data-k="{c.id}" title="{html.escape(c.kind + ": " + c.how, quote=True)}" '
                   f'class="k-{c.kind}">{html.escape(c.title)}</th>' for c in cols)
    rows = []
    for j in entries:
        data = " ".join(f'data-{n.id}="{n.value!r}"' for n in j.numbers
                        if isinstance(n.value, (int, float)) and not isinstance(n.value, bool))
        shown = html.escape(json.dumps({c.id: _shown(j.number(c.id)) for c in rankable}), quote=True)
        tag = '<span class="hs-tag">members</span>' if j.entry.restricted else ""
        code = j.number("code")
        d = MEMBER_DIR if j.entry.restricted else PUBLIC_DIR
        t = j.number("t_round")
        # an entry that has written its programs opens on them; one that has not, on its checks
        first = (f'<a class="hs-play" href="{_href(j)}#layers">Layers</a>'
                 if cg.stack_of(j.entry, j.instance) is not None
                 else f'<a class="hs-play" href="{_href(j)}">Checks</a>')
        rows.append(f'<tr {data} data-shown="{shown}"><td>·</td><td class="hs-name"><a href="{_href(j)}">'
                    f'{html.escape(j.entry.title)}</a>{tag}<div class="hs-by">{html.escape(code.value if code else "")} · '
                    f'{html.escape(j.entry.by)}</div><div class="hs-open">{first}'
                    f'<a class="hs-play" href="{d}/{_studio(j)}" title="one syndrome round of the code on {_machine_name(j)}'
                    f'{", " + fmt(t.value) + " ms" if t else ""}">▶ On the machine</a></div></td>'
                    + "".join(_num_cell(j.number(c.id), c.id) for c in cols) + "<td class=\"hs-rankv\"></td></tr>")
    return (f'<div class="hs-inst" id="{inst.id}"><div class="hs-top">{_instance_head(inst, formula)}'
            f'<div class="hs-rankby">Rank by <select data-hint="hamsim:rank" aria-label="rank by">{opts}</select></div></div>'
            f'<div class="tw"><table class="hs-lb"><thead><tr><th>#</th><th class="hs-name">Co-design</th>{head}'
            f'<th class="hs-rank"></th></tr></thead><tbody>{"".join(rows)}</tbody></table></div></div>')


def index_body(cat: dict) -> str:
    entries, insts = cat["entries"], cat["instances"]
    codes = {j.number("code").value for j in entries if j.number("code")}
    machines = {j.entry.machine for j in entries if j.entry.machine}
    checks = sum(len(j.checks) for j in entries)
    plural = lambda n, word: f"<b>{n}</b> {word}{'' if n == 1 else 's'}"
    b = [f"<h1>{TITLE}</h1>",
         f'<p class="hs-goal"><b>Goal</b>{GOAL}</p>',
         '<div class="hs-chips" title="what is listed today; a co-design is listed only when every check of every layer passes">'
         f'<span>{plural(len(insts), "Hamiltonian")}</span><span>{plural(len(entries), "co-design")}</span>'
         f'<span>{plural(len(codes), "code")}</span><span>{plural(len(machines), "machine")}</span>'
         f'<span><b>{checks}</b> checks, all pass</span></div>',
         _pipeline(cat)]
    for f in cat["forms"]:
        b.append(f'<h2 id="{f.id}" title="{html.escape(f.about, quote=True)}">{html.escape(f.title)}</h2>')
        for inst in (i for i in insts if i.form == f.id):
            b.append(_board(inst, [j for j in entries if j.instance.id == inst.id], f.formula))
    b.append('<p class="hs-legend"><b>Numbers.</b> <span title="computed from the entry\'s own texts">Upright: concrete.</span> '
             '<span class="k-composed" title="computed from concrete numbers by a stated formula">Italic: composed.</span> '
             '<span title="a published figure, with its source"><span class="k-quoted">Marked</span>: quoted.</span> '
             'Hover a number for how it was made.</p>')
    return '<div class="hs">' + "\n".join(x for x in b if x) + "</div>"


# --------------------------------------------------------------------------- an entry

LAYERS = ["L0 Hamiltonian", "L1 algorithm", "L2 logical program", "L3 code", "L4 syndrome circuit",
          "L5 machine"]
#: the numbers an entry's page leads with; every number is in the table under them
TILES = ("code", "blocks", "ions", "instr_step", "cx_step", "trotter_err", "eps_run", "t_round")


def layers_payload(j: cg.Judged) -> dict | None:
    """What the entry's page shows side by side: its three programs and the circuit its machine
    was compiled from, linked line to line.  None for an entry that has not written its programs."""
    st = cg.stack_of(j.entry, j.instance)
    if st is None:
        return None
    from . import machine as mc
    from . import syndrome
    rec = mc.record(j.entry.machine[1], bool(j.entry.restricted)) if j.entry.machine else None
    qasm = syndrome.memory_experiment(j.entry.code, rounds=rec["rounds"] if rec else 1, basis=rec["basis"] if rec else "Z").qasm
    return lstack.payload(st, gates=qasm, machine=" ".join(j.entry.machine) if j.entry.machine else "",
                          gates_file="syndrome.qasm")


def entry_body(j: cg.Judged) -> str:
    e, inst = j.entry, j.instance
    tiles = "".join(f'<div class="hs-tile" title="{_tip(n)}"><small>{html.escape(n.title)}</small>'
                    f'<span class="k-{n.kind}">{_shown(n)}</span></div>'
                    for n in (j.number(k) for k in TILES) if n is not None and n.value is not None)
    b = [f'<p class="hs-by"><a href="../">{TITLE}</a> · <a href="../#{inst.id}">{html.escape(inst.title)}</a></p>',
         f"<h1>{html.escape(e.title)}</h1>",
         f'<p class="hs-by">{html.escape(e.by)} · {e.source}'
         + (' · <b>Unpublished: for members only.</b>' if e.restricted else "") + "</p>",
         f'<div class="hs-tiles">{tiles}</div>',
         f'<p><a class="hs-play big" href="{_studio(j)}">▶ Watch it run: one syndrome round of the code on '
         f'{_machine_name(j)}</a></p>']
    S = layers_payload(j)
    if S is not None:
        blob = json.dumps(S, separators=(",", ":")).replace("</", "<\\/")
        b += ['<h2 id="layers">The layers</h2>',
              '<p class="hs-by">Click a line: what it comes from and what it becomes light up in the other layers. '
              'A ✓ is a check on that line; hover a coloured word for what it means. <b>Edit</b> turns the texts into '
              'text boxes and checks what you write, here in the page.</p>',
              f'<div class="hs-layers" id="hs-layers"></div><script type="application/json" id="hs-layers-data">{blob}</script>']
    passed = sum(c.ok for c in j.checks)
    b.append(f'<details class="hs-fold"{"" if S is not None else " open"}><summary>The checks, layer by layer '
             f'({passed} of {len(j.checks)} pass)</summary>'
             '<table class="hs-stack"><thead><tr><th>layer</th><th>this design</th><th>checks</th></tr></thead><tbody>')
    for layer in LAYERS:
        cs = [c for c in j.checks if c.layer == layer]
        what = e.layers.get(layer, "")
        if layer == "L5 machine" and not e.machine and not cs:
            what = what or "not compiled yet"
        if not cs and not what:
            continue
        checks = "<br>".join(f'<span class="{"hs-ok" if c.ok else "hs-no"}">{"✓" if c.ok else "✗"}</span> '
                             f'{html.escape(c.claim)} <span class="hs-how">{html.escape(c.how)}</span>' for c in cs)
        b.append(f"<tr><td>{layer}</td><td>{what}</td><td>{checks or '—'}</td></tr>")
    b.append(f'</tbody></table></details><details class="hs-fold"><summary>The numbers and how each was made ({len(j.numbers)})</summary>'
             '<table class="hs-stack"><thead><tr><th>number</th><th>value</th><th>kind</th><th>how</th></tr></thead><tbody>')
    for n in j.numbers:
        val = fmt(n.value) + (f" {n.unit}" if n.unit and n.value is not None else "")
        b.append(f'<tr><td>{html.escape(n.title)}</td><td class="k-{n.kind}">{val}</td><td>{n.kind}</td>'
                 f'<td class="hs-how">{html.escape(n.how)}</td></tr>')
    b.append("</tbody></table></details>")
    return '<div class="hs">' + "\n".join(b) + "</div>"


# --------------------------------------------------------------------------- the build

def _page(PAGE: str, STYLE: str, title: str, body: str) -> str:
    from ..viz.render import layers_assets
    widget = layers_assets()
    hints = ("<script>window.QCCD_HINTS = Object.assign(window.QCCD_HINTS || {}, "
             + json.dumps(HINTS) + ");</script>")
    scripts = "<script>" + RANK_JS + "</script>"
    if 'id="hs-layers"' in body:
        scripts += "<script>" + widget["js"] + "</script><script>" + MOUNT_JS + "</script>"
    return PAGE.replace("<main>", '<main class="wide">', 1).format(
        title=f"{title} - QCCD studio", style=STYLE, extra_css=CSS + widget["css"], body=body + hints + scripts)


def build_section(out, put) -> dict:
    """Write the section with the site's `put`.  Returns what was written, for the build log."""
    from ..site.build import PAGE, STYLE
    full = cg.catalogue(private=True)
    public = cg.catalogue(private=False)
    # what an entry's page checks edited texts with: the worker and the languages' own sources
    from pathlib import Path
    from .lang import web
    check = Path(out) / "hamsim" / "check"
    check.mkdir(parents=True, exist_ok=True)
    (check / "worker.js").write_text((Path(__file__).parent / "web" / "worker.js").read_text(encoding="utf-8"),
                                     encoding="utf-8", newline="\n")
    (check / "lang.json").write_text(json.dumps(web.bundle(), ensure_ascii=False, separators=(",", ":")),
                                     encoding="utf-8", newline="\n")
    put("hamsim/index.html", _page(PAGE, STYLE, TITLE, index_body(full)), 1, "hamsim")
    put("hamsim/index.public.html", _page(PAGE, STYLE, TITLE, index_body(public)), 1, "hamsim")
    for j in full["entries"]:
        d = MEMBER_DIR if j.entry.restricted else PUBLIC_DIR
        put(f"hamsim/{d}/{j.entry.id}.html", _page(PAGE, STYLE, j.entry.title, entry_body(j)), 2, "hamsim")
        put(f"hamsim/{d}/{_studio(j)}", studio_page(j, out), 2, "hamsim", app=True)
    return {"entries": len(full["entries"]), "public": len(public["entries"]),
            "refused": [j.entry.id for j in full["refused"]]}


def studio_page(j: cg.Judged, out) -> str:
    """The entry's Studio page: its code's syndrome round on its machine, by `render_html`, from
    the point's compile, under the entry's own programs as the layers above the circuit.  A point
    whose work is gone is compiled again (seconds), and must agree with its committed record, as
    a Goal 3 page must replay to its row."""
    from pathlib import Path
    from . import machine as mc
    fam, name = j.entry.machine
    private = bool(j.entry.restricted)
    work = mc.work_dir(name, private)
    rec = mc.record(name, private)
    if not (work / "result.json").exists():
        mc.compile_point(j.entry.code, fam, name, work, private=private, rounds=rec["rounds"], basis=rec["basis"])
        rec = mc.record(name, private)
    got = json.loads((work / "result.json").read_text(encoding="utf-8"))
    if abs(got["T_ms"] - rec["T_ms"]) > 1e-6 * max(1.0, rec["T_ms"]) or got["rules_failed"] != rec["rules_failed"]:
        raise ValueError(f"{name}: the compile in {work} disagrees with its record")
    tmp = Path(out) / ".hamsim-render" / f"{j.entry.id}.html"
    mc.render(work, tmp, title=j.entry.title, entry_href=f"{j.entry.id}.html", stack=cg.stack_of(j.entry, j.instance))
    text = tmp.read_text(encoding="utf-8")
    tmp.unlink()
    try:
        tmp.parent.rmdir()
    except OSError:
        pass
    return text


def index_entries() -> list[dict]:
    """The site search's entries: the section and its published co-designs only."""
    cat = cg.catalogue(private=False)
    out = [{"t": TITLE, "d": "any Hamiltonian, compiled through five layers; a co-design leaderboard for each",
            "u": "hamsim/", "k": "page"}]
    out += [{"t": i.title, "d": f"{TITLE} · leaderboard", "u": f"hamsim/#{i.id}", "k": "task"}
            for i in cat["instances"]]
    out += [{"t": j.entry.title, "d": f"{TITLE} · {j.instance.title}", "u": f"hamsim/{PUBLIC_DIR}/{j.entry.id}.html",
             "k": "entry"} for j in cat["entries"]]
    return out
