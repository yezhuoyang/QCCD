"""The website's Fault-tolerant Hamiltonian Simulation section (docs/hamsim.md, L7).

    hamsim/index.html          forms -> concrete Hamiltonians -> a leaderboard each, every entry
    hamsim/index.public.html   the same without unpublished entries: what a visitor is served
    hamsim/e/<entry>.html      a published entry's stack: every layer, its checks, its numbers
    hamsim/m/<entry>.html      an unpublished entry's, under a path only members are served

Each leaderboard ranks by the metric its reader picks.  Every number says whether it is
concrete, composed or quoted, and how it was made.  The web server picks the index form
(qccd/site/deploy/nginx-access.conf); `qccd/site/access.py` lists the guarded path.
"""
from __future__ import annotations

import html
import json
import math

from . import catalogue as cg

TITLE = "Fault-tolerant Hamiltonian Simulation"
PUBLIC_DIR, MEMBER_DIR = "e", "m"

HINTS = {
    "hamsim:rank": {"t": "Rank by",
                    "d": "Choose the number this Hamiltonian's co-designs are ranked by; the arrow says "
                         "whether lower or higher is better. Rows without that number go last."},
}

CSS = """
.hs .sub{color:#52514e;max-width:860px}
.hs .hs-kinds{display:flex;gap:18px;flex-wrap:wrap;margin:14px 0 22px;font-size:13px;color:#52514e}
.hs .hs-kinds b{color:#0b0b0b;margin-right:4px}
.hs .k-composed{font-style:italic}
.hs .k-quoted::after{content:"q";font-size:9px;vertical-align:super;color:#a8611a;margin-left:1px}
.hs h2{margin-top:34px}
.hs .hs-formula{font-family:ui-serif,Georgia,serif;font-size:16px;margin:4px 0 6px}
.hs .hs-inst{border:1px solid #e6e5e1;border-radius:8px;padding:12px 16px 14px;margin:14px 0 22px;background:#fff}
.hs .hs-inst h3{margin:2px 0 4px}
.hs .hs-facts{color:#52514e;font-size:13px;margin:0 0 10px}
.hs .hs-rankby{font-size:13px;margin:6px 0 8px}
.hs .hs-rankby select{font:inherit;padding:3px 6px}
.hs table.hs-lb{border-collapse:collapse;font-size:13px;width:100%}
.hs table.hs-lb th,.hs table.hs-lb td{padding:6px 8px;border-bottom:1px solid #eeede9;text-align:right;white-space:nowrap}
.hs table.hs-lb th{font-weight:600;color:#52514e;vertical-align:bottom;white-space:normal;min-width:64px}
.hs table.hs-lb td.hs-name,.hs table.hs-lb th.hs-name{text-align:left;white-space:normal;min-width:220px}
.hs table.hs-lb th.hs-rank{color:#0b0b0b;box-shadow:inset 0 -2px 0 #2a78d6}
.hs table.hs-lb td.hs-rankv{color:#0b0b0b;font-weight:600}
.hs .hs-tag{font-size:11px;color:#a8611a;border:1px solid #e9c9a6;border-radius:4px;padding:0 4px;margin-left:6px}
.hs .hs-by{color:#8a8985;font-size:12px}
.hs table.hs-stack{border-collapse:collapse;font-size:13.5px;width:100%;margin:8px 0 18px}
.hs table.hs-stack td,.hs table.hs-stack th{padding:7px 9px;border-bottom:1px solid #eeede9;text-align:left;vertical-align:top}
.hs .hs-ok{color:#1f7a3a;font-weight:600}.hs .hs-no{color:#b3261e;font-weight:600}
.hs .hs-how{color:#8a8985;font-size:12px}
.hs a.hs-play{display:inline-block;font-size:12px;margin-top:4px;color:#1f5bb5;text-decoration:none}
.hs a.hs-play:hover{text-decoration:underline}
.hs a.hs-play.big{font-size:14px;font-weight:600;padding:6px 12px;border:1px solid #bcd4f2;border-radius:6px;
 background:#eef3fb}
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


def _num_cell(n: cg.Number | None, key: str = "") -> str:
    k = f' data-k="{key}"' if key else ""
    if n is None:
        return f"<td{k}>—</td>"
    tip = html.escape(f"{n.kind}: {n.how}" if n.how else n.kind, quote=True)
    return f'<td{k} class="k-{n.kind}" title="{tip}">{fmt(n.value)}{(" " + n.unit) if n.unit and n.value is not None else ""}</td>'


def _href(j: cg.Judged, depth_from_hamsim: int = 0) -> str:
    d = MEMBER_DIR if j.entry.restricted else PUBLIC_DIR
    return f"{'../' * depth_from_hamsim}{d}/{j.entry.id}.html"


def _studio(j: cg.Judged) -> str:
    """The entry's Studio page (its machine programme, animated), beside its own page."""
    return f"{j.entry.id}.studio.html"


def _machine_line(j: cg.Judged) -> str:
    fam, name = j.entry.machine
    t = j.number("t_round")
    return (f"{html.escape(fam)} {html.escape(name)}" + (f", {fmt(t.value)} ms a syndrome round" if t else ""))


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
        return "\u2014"
    return fmt(n.value) + (f" {n.unit}" if n.unit else "")


def _board(inst: cg.Instance, entries: list[cg.Judged]) -> str:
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
        rows.append(f'<tr {data} data-shown="{shown}"><td>·</td><td class="hs-name"><a href="{_href(j)}">'
                    f'{html.escape(j.entry.title)}</a>{tag}<div class="hs-by">{html.escape(code.value if code else "")} · '
                    f'{html.escape(j.entry.by)}</div><a class="hs-play" href="{d}/{_studio(j)}">▶ Watch it run on '
                    f'{_machine_line(j)}</a></td>'
                    + "".join(_num_cell(j.number(c.id), c.id) for c in cols) + "<td class=\"hs-rankv\"></td></tr>")
    h = inst.h
    facts = (f"{h.n} spins · {len(h.bonds)} bonds · {len(h.groups)} Trotter groups of "
             f"{', '.join(str(len(g)) for g in h.groups)} bonds · J = {h.J:g}, Δ = {h.delta:g}")
    return (f'<div class="hs-inst" id="{inst.id}"><h3>{html.escape(inst.title)}</h3>'
            f'<p class="hs-facts">{facts}. {html.escape(inst.about)}</p>'
            f'<div class="hs-rankby">Rank by <select data-hint="hamsim:rank" aria-label="rank by">{opts}</select></div>'
            f'<div class="tw"><table class="hs-lb"><thead><tr><th>#</th><th class="hs-name">Co-design</th>{head}'
            f'<th class="hs-rank"></th></tr></thead><tbody>{"".join(rows)}</tbody></table></div></div>')


def index_body(cat: dict) -> str:
    b = [f"<h1>{TITLE}</h1>",
         '<p class="sub">A <b>co-design</b> simulates one concrete Hamiltonian with an algorithm, a quantum '
         'error-correcting code, the logical operations the code performs the algorithm with, and a QCCD '
         'machine that runs them. Each one is judged layer by layer: the Hamiltonian and its Trotter groups, '
         'the algorithm and its error, the logical program, the code and its operations, the syndrome circuit, '
         'the compiled machine programme. An entry is listed only when every check passes. Pick the number '
         'each board ranks by.</p>',
         '<div class="hs-kinds"><span><b>concrete</b>computed from the entry\'s own texts</span>'
         '<span class="k-composed"><b>composed</b>computed from concrete numbers by a stated formula</span>'
         '<span><b class="k-quoted">quoted</b>a published figure, with its source</span>'
         '<span>Hover a number for how it was made.</span></div>']
    insts = cat["instances"]
    for f in cat["forms"]:
        b.append(f'<h2 id="{f.id}">{html.escape(f.title)}</h2><div class="hs-formula">{f.formula}</div>'
                 f'<p class="sub">{html.escape(f.about)}</p>')
        for inst in (i for i in insts if i.form == f.id):
            b.append(_board(inst, [j for j in cat["entries"] if j.instance.id == inst.id]))
    b.append('<p class="sub">A new code, logical operation, Hamiltonian or machine joins as data and is '
             'judged by the same checks. Submissions will open here.</p>')
    return '<div class="hs">' + "\n".join(b) + "</div>"


# --------------------------------------------------------------------------- an entry

LAYERS = ["L0 Hamiltonian", "L1 algorithm", "L2 logical program", "L3 code", "L4 syndrome circuit",
          "L5 machine"]


def entry_body(j: cg.Judged) -> str:
    e, inst = j.entry, j.instance
    b = [f'<p class="hs-by"><a href="../">{TITLE}</a> · {html.escape(inst.title)}</p>',
         f"<h1>{html.escape(e.title)}</h1>",
         f'<p class="sub">{html.escape(e.by)}. Source: {e.source}.'
         + (' <b>Unpublished: for members only.</b>' if e.restricted else "") + "</p>",
         f'<p><a class="hs-play big" href="{_studio(j)}">▶ Watch it run: one syndrome round of the code on '
         f'{_machine_line(j)}</a></p>',
         f'<p class="sub">Algorithm: order-{e.order} product formula, dt = {e.dt:g}/J to t = {e.t:g}/J. '
         f'{e.copies} copies of the Hamiltonian share {e.blocks} code blocks.</p>',
         "<h2>The stack</h2>",
         '<table class="hs-stack"><thead><tr><th>layer</th><th>this design</th><th>checks</th></tr></thead><tbody>']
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
    b.append("</tbody></table><h2>The numbers</h2>"
             '<table class="hs-stack"><thead><tr><th>number</th><th>value</th><th>kind</th><th>how</th></tr></thead><tbody>')
    for n in j.numbers:
        val = fmt(n.value) + (f" {n.unit}" if n.unit and n.value is not None else "")
        b.append(f'<tr><td>{html.escape(n.title)}</td><td class="k-{n.kind}">{val}</td><td>{n.kind}</td>'
                 f'<td class="hs-how">{html.escape(n.how)}</td></tr>')
    b.append("</tbody></table>")
    return '<div class="hs">' + "\n".join(b) + "</div>"


# --------------------------------------------------------------------------- the build

def _page(PAGE: str, STYLE: str, title: str, body: str) -> str:
    hints = ("<script>window.QCCD_HINTS = Object.assign(window.QCCD_HINTS || {}, "
             + json.dumps(HINTS) + ");</script>")
    return PAGE.format(title=f"{title} - QCCD studio", style=STYLE, extra_css=CSS,
                       body=body + hints + "<script>" + RANK_JS + "</script>")


def build_section(out, put) -> dict:
    """Write the section with the site's `put`.  Returns what was written, for the build log."""
    from ..site.build import PAGE, STYLE
    full = cg.catalogue(private=True)
    public = cg.catalogue(private=False)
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
    the point's compile.  A point whose work is gone is compiled again (seconds), and must agree
    with its committed record, as a Goal 3 page must replay to its row."""
    from pathlib import Path
    from . import machine as mc
    fam, name = j.entry.machine
    private = bool(j.entry.restricted)
    work = mc.work_dir(name, private)
    rec = mc.record(name, private)
    if not (work / "result.json").exists():
        mc.compile_point(j.entry.code, fam, name, work, private=private, rounds=rec["rounds"], basis=rec["basis"])
        rec = mc.record(name, private)
    got = __import__("json").loads((work / "result.json").read_text(encoding="utf-8"))
    if abs(got["T_ms"] - rec["T_ms"]) > 1e-6 * max(1.0, rec["T_ms"]) or got["rules_failed"] != rec["rules_failed"]:
        raise ValueError(f"{name}: the compile in {work} disagrees with its record")
    tmp = Path(out) / ".hamsim-render" / f"{j.entry.id}.html"
    mc.render(work, tmp, title=j.entry.title, entry_href=f"{j.entry.id}.html")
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
    out = [{"t": TITLE, "d": "forms of Hamiltonian, concrete Hamiltonians, and a co-design leaderboard for each",
            "u": "hamsim/", "k": "page"}]
    out += [{"t": i.title, "d": f"{TITLE} · leaderboard", "u": f"hamsim/#{i.id}", "k": "task"}
            for i in cat["instances"]]
    out += [{"t": j.entry.title, "d": f"{TITLE} · {j.instance.title}", "u": f"hamsim/{PUBLIC_DIR}/{j.entry.id}.html",
             "k": "entry"} for j in cat["entries"]]
    return out
