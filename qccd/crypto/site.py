"""The website's Break Crypto section: one page, and the pages it opens.

    crypto/index.html    the headline, one attack drawn layer by layer, every row on one chart, a
                         leaderboard for each key of each scheme, and the layers under every attack

A row of a leaderboard opens the page that plays it on the machine (a compiled row), the machine it
borrows (a projected one) or its paper (a published one).  Those pages, and the leaderboards of the
layers below (the full stack, the logical gadgets, the QEC rounds and memories, the compiler), are
the sections that were the site's Gadgets and Leaderboard: they keep their addresses, under
`gadgets/` and `board/`, and belong to this section in the bar.

The leaderboards are drawn and ranked as the Hamiltonian Simulation page's are (its table, its
ranking script, its number kinds): `qccd.hamsim.site` is the one place those are written.
"""
from __future__ import annotations

import html
import json
from pathlib import Path

from ..hamsim import site as hs
from . import catalogue as cg, diagram as dg, records

TITLE = "Break Crypto"
HEADLINE = "Accurately assess the power and limitation of QCCD to break public-key encryption schemes"
GOAL = ("For every public-key scheme: compile the attack onto a QCCD machine, verify every layer, and "
        "evaluate how long it takes and how many ions it needs.")
SECTION = "crypto"

HINTS = {
    "crypto:rank": {"t": "Rank by",
                    "d": "Choose the number this key's rows are ranked by; the arrow says whether lower or "
                         "higher is better. Rows without that number go last."},
}

CSS = hs.CSS + """
.bc .bc-head{font:600 27px/1.25 var(--sans);letter-spacing:-.01em;color:var(--head);max-width:900px;margin:4px 0 14px}
.bc h1{font-size:15px;letter-spacing:.14em;text-transform:uppercase;color:#a8611a;margin:0 0 6px;font-family:var(--sans)}
.bc .bc-cap{font:12.5px/1.5 var(--sans);color:#8a8985;margin:6px 0 0;max-width:900px}
.bc .bc-cap b{color:#52514e;font-weight:600}
/* one attack, layer by layer */
.bc-steps{display:grid;grid-template-columns:repeat(5,minmax(0,1fr) 46px) minmax(0,1fr);align-items:stretch;margin:20px 0 6px;row-gap:14px}
@media (max-width:1100px){.bc-steps{grid-template-columns:repeat(2,minmax(0,1fr) 46px) minmax(0,1fr)}
 .bc-steps .bc-arrow:nth-of-type(3){display:none}}
@media (max-width:640px){.bc-steps{grid-template-columns:minmax(0,1fr) 46px minmax(0,1fr)}
 .bc-steps .bc-arrow:nth-of-type(3){display:flex} .bc-steps .bc-arrow:nth-of-type(2),.bc-steps .bc-arrow:nth-of-type(4){display:none}}
.bc-step{display:flex;flex-direction:column;gap:1px;padding:8px 10px 10px;
 border:1px solid #e6e5e1;border-radius:10px;background:#fff;text-decoration:none;color:inherit;font-family:var(--sans);
 transition:border-color .12s,box-shadow .12s}
.bc-step:hover{border-color:#2a78d6;box-shadow:0 2px 10px rgba(42,120,214,.14)}
.bc-step .bc-pic{width:100%;height:auto;display:block;background:#f7f8fb;border-radius:7px;margin-bottom:6px;padding:5px;box-sizing:border-box}
.bc-step small{font-size:10.5px;letter-spacing:.08em;text-transform:uppercase;color:#a8611a;font-weight:600}
.bc-step b{font-size:14.5px;line-height:1.25;color:#0b0b0b}
.bc-step span{font-size:12.5px;line-height:1.3;color:#52514e}
/* the verdict on each scheme, in a line */
.bc-verdicts{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px;margin:16px 0 4px}
.bc-verdict{display:flex;flex-direction:column;gap:2px;padding:11px 13px 12px;border:1px solid #e6e5e1;border-left:4px solid var(--c);
 border-radius:8px;background:#fff;text-decoration:none;color:inherit;font-family:var(--sans)}
.bc-verdict:hover{box-shadow:0 2px 10px rgba(18,16,28,.1)}
.bc-verdict small{font-size:11px;letter-spacing:.08em;text-transform:uppercase;color:#667085;font-weight:600}
.bc-verdict b{font-size:21px;line-height:1.2;color:#0b0b0b;letter-spacing:-.01em}
.bc-verdict span{font-size:12.5px;line-height:1.4;color:#52514e}
.bc-verdict em{font-style:normal;font-size:11px;color:#8a8985}
.bc-arrow{display:flex;flex-direction:column;align-items:center;justify-content:center;font-family:var(--sans)}
.bc-arrow::before{content:"";width:8px;height:8px;border:solid #b8b7b2;border-width:0 1.8px 1.8px 0;transform:rotate(-45deg);margin-left:-4px}
.bc-arrow i{font-style:normal;font-size:10px;color:#8a8985;margin-top:5px;white-space:nowrap;letter-spacing:.02em}
/* time against qubits */
.bc-plot{position:relative;border:1px solid #e6e5e1;border-radius:10px;background:#fbfaf7;padding:10px 10px 4px;margin:10px 0 4px}
.bc-chart{width:100%;height:auto;display:block;background:transparent}
.bc-chart .bc-tick{font:11px var(--sans);fill:#8a8985}
.bc-chart .bc-axis{font:600 11.5px var(--sans);fill:#52514e}
.bc-chart .bc-lab{font:11.5px var(--sans);fill:#52514e}
.bc-chart a.bc-pt{cursor:pointer}
.bc-chart a.bc-pt:hover circle:not([fill="transparent"]),.bc-chart a.bc-pt:hover rect{stroke:#0b0b0b}
.bc-legend{display:flex;gap:6px 16px;flex-wrap:wrap;align-items:center;font:12.5px/1.3 var(--sans);color:#52514e;padding:2px 6px 8px}
.bc-legend span{display:inline-flex;align-items:center;gap:5px}
.bc-legend svg{background:transparent}
.bc-legend .bc-sep{width:1px;height:14px;background:#d9d8d3}
.bc-tip{position:absolute;pointer-events:none;background:#15141a;color:#fff;font:12px/1.4 var(--sans);padding:6px 9px;border-radius:6px;
 max-width:340px;z-index:3;opacity:0;transition:opacity .08s}
.bc-tip[data-on="1"]{opacity:1}
/* a scheme */
.bc-scheme{display:flex;gap:18px 28px;align-items:center;flex-wrap:wrap;margin:6px 0 4px}
.bc-scheme p{flex:1 1 380px;margin:0;max-width:640px;color:#3b3a40}
.bc-scheme .bc-art{flex:0 1 340px;width:340px;max-width:100%;height:auto;background:transparent}
.bc-scheme .bc-how{display:block;font:12.5px/1.4 var(--sans);color:#8a8985;margin-top:6px}
.bc-scheme .bc-how b{color:#52514e;font-weight:600}
.bc .hs-inst.bc-future{border-style:dashed;background:#fbfaf7}
.bc .bc-open{font:13px/1.5 var(--sans);color:#8a5a1c;background:#fdf6ea;border:1px solid #f0dfc0;border-radius:6px;padding:6px 10px;margin:8px 0 2px}
.bc .hs-tag.bc-projected{border-style:dashed}
.bc .hs-tag.bc-published{color:#667085;border-color:#d0d5dd}
.bc .hs-tag.bc-compiled{color:#0f7a3c;border-color:#b5dfc5}
.bc tr.bc-row-published td.hs-name a{color:#3b3a40}
.bc .bc-checks{color:#0f7a3c;font-size:12px}
.bc table.hs-lb td.hs-name{width:42%}
.bc table.bc-layers td{padding:7px 8px;border-bottom:1px solid #eeede9;vertical-align:top;font-size:13.5px}
.bc table.bc-layers td:first-child{white-space:nowrap;font-weight:600;width:1%}
.bc table.bc-layers .muted{color:#667085}
"""

TIP_JS = r"""
(function(){
  var plot = document.querySelector('.bc-plot'); if (!plot) return;
  var tip = document.createElement('div'); tip.className = 'bc-tip'; plot.appendChild(tip);
  plot.querySelectorAll('a.bc-pt').forEach(function(a){
    var t = a.querySelector('title'), text = a.getAttribute('data-tip'); if (t) t.remove();
    function show(ev){
      var r = plot.getBoundingClientRect(), m = a.getBoundingClientRect();
      tip.textContent = text; tip.dataset.on = '1';
      var x = m.left + m.width / 2 - r.left, y = m.top - r.top;
      tip.style.left = Math.max(4, Math.min(r.width - tip.offsetWidth - 4, x - tip.offsetWidth / 2)) + 'px';
      tip.style.top = Math.max(4, y - tip.offsetHeight - 6) + 'px';
    }
    function hide(){ tip.dataset.on = '0'; }
    a.addEventListener('mouseenter', show); a.addEventListener('focus', show);
    a.addEventListener('mouseleave', hide); a.addEventListener('blur', hide);
  });
})();
"""

#: the columns a board shows, when some row has them; any ranking number can be the last column
SHOWN = ("ions", "lq", "toffoli", "instructions", "linked", "t_part", "t_run", "t_break")
ROOT_MARK = "__ROOT__"


# --------------------------------------------------------------------------- a leaderboard

def _tip(n: cg.Number) -> str:
    return html.escape(f"{n.kind}: {n.how}" if n.how else n.kind, quote=True)


def _shown(n: cg.Number | None) -> str:
    if n is None or n.value is None:
        return "—"
    return html.escape(n.shown) if n.shown else hs.fmt(n.value)


def _cell(n: cg.Number | None, key: str) -> str:
    if n is None or n.value is None:
        return f'<td data-k="{key}">—</td>'
    return f'<td data-k="{key}" class="k-{n.kind}" title="{_tip(n)}">{_shown(n)}</td>'


def _numbers(rows: list[cg.Row]) -> list[cg.Number]:
    seen, out = set(), []
    for r in rows:
        for n in r.numbers:
            if n.id not in seen and n.value is not None and not isinstance(n.value, str):
                seen.add(n.id)
                out.append(n)
    return out


def _link(r: cg.Row) -> str:
    return r.page if r.kind == "published" else ROOT_MARK + r.page


_TAG = {"compiled": ("compiled", "compiled onto a QCCD machine here, and checked"),
        "projected": ("projected", "no program compiled yet: a published gate count at the rate a machine compiled here consumes magic states"),
        "published": ("published", "a published estimate, quoted with its source")}
_OPENS = {"compiled": "open the page that plays this attack on its machine",
          "projected": "open the machine this projection borrows",
          "published": "open the paper"}


def _board(key: cg.Key, rows: list[cg.Row]) -> str:
    nums = _numbers(rows)
    rankable = [c for c in nums if c.better]
    cols = sorted((c for c in nums if c.id in SHOWN), key=lambda c: SHOWN.index(c.id))
    default = "t_break" if any(c.id == "t_break" for c in rankable) else (rankable[0].id if rankable else "")
    head_card = (f'<div><h3>{html.escape(key.title)}</h3><div class="hs-formula">{key.statement}</div>'
                 f'<div class="hs-chips" title="{html.escape(key.about, quote=True)}">'
                 + "".join(f"<span>{c}</span>" for c in key.facts) + "</div></div>")
    if not rankable:
        return f'<div class="hs-inst" id="{key.id}"><div class="hs-top">{head_card}</div></div>'
    opts = "".join(
        f'<option value="{c.id}" data-better="{c.better}" data-title="{html.escape(c.title, quote=True)}" '
        f'title="{html.escape(c.how, quote=True)}"{" selected" if c.id == default else ""}>'
        f'{html.escape(c.title)} {"↓ lower is better" if c.better == "low" else "↑ higher is better"}</option>'
        for c in rankable)
    head = "".join(f'<th data-k="{c.id}">{html.escape(c.title)}</th>' for c in cols)
    body = []
    for r in rows:
        data = " ".join(f'data-{n.id}="{n.value!r}"' for n in r.numbers
                        if isinstance(n.value, (int, float)) and not isinstance(n.value, bool))
        shown = html.escape(json.dumps({c.id: _shown(r.number(c.id)) for c in rankable}, ensure_ascii=False), quote=True)
        word, why = _TAG[r.kind]
        tag = f'<span class="hs-tag bc-{r.kind}" title="{html.escape(why, quote=True)}">{word}</span>'
        ext = ' rel="noopener"' if r.kind == "published" else ""
        checks = f'<div class="hs-by bc-checks">✓ {html.escape(r.checks)}</div>' if r.checks else ""
        body.append(f'<tr id="row-{r.id}" class="bc-row-{r.kind}" {data} data-shown="{shown}"><td>·</td><td class="hs-name">'
                    f'<a href="{html.escape(_link(r), quote=True)}" title="{_OPENS[r.kind]}"{ext}>{html.escape(r.title)}</a>{tag}'
                    f'<div class="hs-by">{html.escape(r.by)}</div>{checks}</td>'
                    + "".join(_cell(r.number(c.id), c.id) for c in cols) + '<td class="hs-rankv"></td></tr>')
    note = f'<p class="bc-open">{html.escape(key.open)}</p>' if key.open else ""
    return (f'<div class="hs-inst" id="{key.id}"><div class="hs-top">{head_card}'
            f'<div class="hs-rankby">Rank by <select data-hint="crypto:rank" aria-label="rank by">{opts}</select></div></div>'
            f'{note}<div class="tw"><table class="hs-lb"><thead><tr><th>#</th><th class="hs-name">Attack</th>{head}'
            f'<th class="hs-rank"></th></tr></thead><tbody>{"".join(body)}</tbody></table></div></div>')


# --------------------------------------------------------------------------- the page

def scale_point() -> dict | None:
    """What the chart compares the attacks' scale with: the largest program of the Hamiltonian
    Simulation section that runs whole on a machine, read from its record."""
    p = Path(hs.__file__).resolve().parent / "points" / "cyclone126_n2.json"
    if not p.exists():
        return None
    rec = json.loads(p.read_text(encoding="utf-8"))
    return {"title": "one Trotter step of the Heisenberg ring", "ions": rec["ions"], "s": rec["T_ms"] / 1000,
            "href": ROOT_MARK + "hamsim/"}


def _layers(boards: list[dict] | None) -> str:
    n = f"{len(boards)} boards, among them " if boards else ""
    names = ", ".join(html.escape(t["title"]) for t in (boards or [])[:3])
    rows = [
        ("gadgets/", "The full stack", "a program from the language it is written in to the ions that run it: every layer a "
         "program, every line linked to the line it comes from, every layer checked"),
        ("gadgets/places/", "The places", "every logical gadget the machines are built from, each verified as hardware and as logic"),
        ("gadgets/algorithms/", "Logical Algorithm", "programs written directly as gadget instructions, each signed off end to end"),
        ("gadgets/plan/", "The design", "how a machine of places, roads and junctions is built and judged: heat, the machine's rules, shared planes"),
        ("board/#architecture", "QEC rounds on a machine",
         f"{n}{names}{'; ' if names else ''}machines ranked by the time of one verified syndrome round"),
        ("board/#memory", "Logical memories", "machines ranked by the logical error rate of a memory experiment, shuttle machines and swap-or-stay lattices"),
        ("board/#compiler", "The compiler", "compilers ranked on a suite of circuit and machine pairs, against the reference"),
        ("board/noise/", "The noise model", "how a run on a machine becomes a noisy circuit, and that a logical error rate"),
        ("gadgets/showcase/", "Beta at scale", "bivariate-bicycle blocks on thousands of ions: hardware only, logic not verified"),
    ]
    return ('<div class="tw"><table class="bc-layers"><tbody>' + "".join(
        f'<tr><td><a href="{ROOT_MARK}{u}">{html.escape(t)}</a></td><td class="muted">{d}</td></tr>' for u, t, d in rows)
        + "</tbody></table></div>")


def _verdicts(cat: dict) -> str:
    """Each scheme's standing in a line, from its own rows: the best compiled row, else the best
    projected one, else what is missing.  A tile opens its scheme."""
    out = []
    for sch in cat["schemes"]:
        rows = [r for r in cat["rows"] if any(k.id == r.key and k.scheme == sch.id for k in cat["keys"])]
        timed = lambda kind: sorted((r for r in rows if r.kind == kind and r.number("ions") and r.number("t_break")),
                                    key=lambda r: r.number("t_break").value)
        compiled, projected = timed("compiled"), timed("projected")
        key = next((k for k in cat["keys"] if k.scheme == sch.id and (compiled or projected or [None])[0] is not None
                    and k.id == (compiled or projected)[0].key), None)
        if compiled:
            few = min(compiled, key=lambda r: r.number("ions").value)
            run, runs = few.number("t_run"), few.number("runs")
            big, line, tag = (few.number("t_break").shown, f"{key.title} on {few.number('ions').value:,} ions"
                              + (f", {runs.shown} runs of {run.shown}" if run and runs else "")
                              + f"; or {compiled[0].number('t_break').shown} on {cg.fmt_count(compiled[0].number('ions').value)}",
                              "compiled and checked")
        elif projected:
            r = projected[0]
            blocks = r.number("blocks")
            big, line, tag = (r.number("t_break").shown, f"{key.title.split(' (')[0]}: {blocks.shown} blocks pass meanwhile, "
                              "so only a key at rest is in reach", "projected, not compiled")
        elif sch.future:
            big, line, tag = "no attack known", "nothing to compile, nothing estimated", "future"
        else:
            big, line, tag = "open", "the published circuits fit no machine laid out here yet", "no row compiled"
        c = dg.SCHEME_HEX.get(sch.id, dg.GREY)
        out.append(f'<a class="bc-verdict" href="#{sch.id}" style="--c:{c}"><small>{html.escape(sch.title)}</small>'
                   f'<b>{html.escape(big)}</b><span>{html.escape(line)}</span><em>{tag}</em></a>')
    return '<div class="bc-verdicts">' + "".join(out) + "</div>"


def index_body(cat: dict, boards: list[dict] | None = None) -> str:
    rows, keys = cat["rows"], cat["keys"]
    s = cg.summary(cat)
    programs = sum(cg.record(r.id)["programs"]["pass"] for r in rows if r.kind == "compiled" and r.key == "rsa-2048")
    plural = lambda n, word: f"<b>{n}</b> {word}{'' if n == 1 else 's'}"
    few, fast = s["fewest"], s["fastest"]
    b = [f"<h1>{TITLE}</h1>",
         f'<p class="bc-head">{HEADLINE}</p>',
         f'<p class="hs-goal"><b>Goal</b>{GOAL}</p>',
         '<div class="hs-chips" title="what is listed today">'
         f'<span>{plural(s["schemes"], "scheme")}</span><span>{plural(s["keys"], "key")}</span>'
         f'<span>{plural(s["compiled"], "attack")} compiled and checked</span>'
         f'<span><b>{programs:,}</b> machine programs checked at d = 11</span>'
         f'<span>RSA-2048: <b>{few.number("t_break").shown}</b> on <b>{few.number("ions").value:,}</b> ions</span></div>',
         _verdicts(cat),
         dg.steps(cat),
         f'<p class="bc-cap"><b>One attack, layer by layer:</b> RSA-2048 in {html.escape(few.title.split(":")[0])}, '
         f'the compiled row with the fewest ions. A card opens its layer.</p>']
    pts = dg.points(cat, scale_point())
    sc = next((p for p in pts if p["id"] == "hamsim"), None)
    cap = ('<p class="bc-cap"><b>Reading it.</b> A mark is a row of a leaderboard below; click it to go there. '
           "Lower is faster, left is smaller. An attack on a Bitcoin transaction in flight must finish under the orange line.")
    if sc:
        fx, fy = few.number("ions").value / sc["x"], few.number("t_break").value / sc["y"]
        cap += (f' <b>The scale.</b> The smallest compiled attack on RSA-2048 needs {fx:,.0f} times the ions and '
                f'{hs.fmt(fy)} times the machine time of one whole Trotter step of '
                f'<a href="{ROOT_MARK}hamsim/">Hamiltonian simulation</a>: the same co-design problem, far larger.')
    b += ['<h2 id="stands">Where every attack stands</h2>',
          f'<div class="bc-plot">{dg.legend(pts)}{dg.chart(pts)}</div>', cap + "</p>"]
    for sch in cat["schemes"]:
        mine = [k for k in keys if k.scheme == sch.id]
        b.append(f'<h2 id="{sch.id}">{html.escape(sch.title)}</h2>')
        b.append(f'<div class="bc-scheme"><p>{html.escape(sch.about)}<span class="bc-how"><b>The hard problem:</b> '
                 f'{html.escape(sch.problem)}. <b>The attack:</b> {html.escape(sch.attack)}.</span></p>'
                 f'{dg.scheme_art(sch.id)}</div>')
        if sch.future:
            b.append('<div class="hs-inst bc-future"><div class="hs-formula">No leaderboard yet.</div>'
                     '<p class="bc-cap" style="margin:0">A scheme gets its leaderboard when there is an attack program to '
                     "compile. Until then nothing is ranked here, and nothing is estimated.</p></div>")
        for k in mine:
            b.append(_board(k, [r for r in rows if r.key == k.id]))
    b.append('<h2 id="layers">Every layer has its own leaderboard</h2>'
             '<p class="bc-cap" style="margin-top:-6px">An attack is as good as the layers under it. Each is designed, checked '
             "and ranked on its own page.</p>" + _layers(boards))
    b.append('<p class="hs-legend"><b>Numbers.</b> <span title="read from a compiled, checked build">Upright: concrete.</span> '
             '<span class="k-composed" title="computed from concrete and quoted numbers by a stated formula">Italic: composed.</span> '
             '<span title="a published figure, with its source"><span class="k-quoted">Marked</span>: quoted.</span> '
             'Hover a number for how it was made. <b>Rows.</b> Compiled: lowered to a QCCD machine here and checked. '
             'Projected: a published gate count at a compiled machine\'s rate. Published: an estimate for other hardware, for scale.</p>')
    return ('<div class="hs bc">' + "\n".join(x for x in b if x) + "</div>").replace(ROOT_MARK, "../")


def _page(PAGE: str, STYLE: str, body: str) -> str:
    hints = ("<script>window.QCCD_HINTS = Object.assign(window.QCCD_HINTS || {}, "
             + json.dumps(HINTS) + ");</script>")
    return PAGE.replace("<main>", '<main class="wide">', 1).format(
        title=f"{TITLE} - QCCD studio", style=STYLE, extra_css=CSS,
        body=body + hints + "<script>" + hs.RANK_JS + TIP_JS + "</script>")


def build_section(out, put, runs: dict | None = None, boards: list[dict] | None = None) -> dict:
    """Write the section with the site's `put`.  `runs`: the full-stack runs the gadgets section
    built in this build, if it did; a record that disagrees with one stops the build.  `boards`:
    the site's tasks, for the layers table."""
    from ..site.build import PAGE, STYLE
    bad = records.agree(runs or {})
    if bad:
        raise ValueError("Break Crypto: a leaderboard row no longer says what its page does:\n  " + "\n  ".join(bad))
    cat = cg.catalogue()
    put(f"{SECTION}/index.html", _page(PAGE, STYLE, index_body(cat, boards)), 1, SECTION)
    s = cg.summary(cat)
    return {"keys": s["keys"], "compiled": s["compiled"], "projected": s["projected"], "published": s["published"]}


def standalone(out, index_json: str, boards: list[dict] | None = None) -> Path:
    """Only crypto/ into the site directory `out`, wrapped as the site wraps its pages: for a
    deploy that rebuilds nothing else."""
    from ..site.build import FOOTER, with_nav
    idx = index_json.replace("</", "<\\/")

    def put(rel, page_, depth, active, app=False, extra=""):
        p = Path(out) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        page_ = with_nav(page_, depth, active, idx, app=app, extra=extra)
        p.write_text(page_.replace("__FOOTER__", FOOTER).replace("__SITEROOT__", "../" * depth),
                     encoding="utf-8", newline="")
    build_section(out, put, boards=boards)
    return Path(out) / SECTION / "index.html"


def standalone_index(path) -> None:
    """The index alone, to look at: the site's shell and bar, an empty search index."""
    from ..site.build import tasks
    out = Path(path)
    made = standalone(out.parent / ".crypto-look", "[]", boards=tasks())
    out.write_text(made.read_text(encoding="utf-8"), encoding="utf-8", newline="")


def index_entries() -> list[dict]:
    """The site search's entries: the section, its schemes, its keys and its compiled rows."""
    cat = cg.catalogue()
    out = [{"t": TITLE, "d": "how long a QCCD machine takes to break RSA, elliptic curves and Bitcoin, and on how "
            "many ions: a leaderboard for each key", "u": f"{SECTION}/", "k": "page"}]
    out += [{"t": f"{s.title}: {s.problem}", "d": f"{TITLE} · scheme", "u": f"{SECTION}/#{s.id}", "k": "doc"}
            for s in cat["schemes"]]
    out += [{"t": k.title, "d": f"{TITLE} · leaderboard", "u": f"{SECTION}/#{k.id}", "k": "task"} for k in cat["keys"]]
    return out
