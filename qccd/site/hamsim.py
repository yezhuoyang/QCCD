"""The website's Fault-tolerant Hamiltonian Simulation section (docs/hamsim.md, L7).  Two kinds of
page and no other:

    hamsim/index.html              the goal, and a leaderboard for each Hamiltonian
    hamsim/index.public.html       the same without unpublished entries: what a visitor is served
    hamsim/e/<entry>.studio.html   a published co-design's design page: its machine programme,
                                   animated, under its programs, layer beside layer
    hamsim/m/<entry>.studio.html   an unpublished one's, under a path only members are served

A co-design is four programs: a Hamiltonian (.ham), a logical circuit (.lq), the code's protocols
(.qec) and the circuit a machine was compiled from (docs/hamsim-languages.md).  Every link of a
leaderboard opens the co-design's design page, where the texts are read, edited and checked (the
Layers view, `render_html(layers=...)`).  Each leaderboard ranks by the metric its reader picks.
Every number says whether it is concrete, composed or quoted, and how it was made.  Where the
section has total errors (`boards.py`), they lead: a section for each class of Hamiltonians, a
leaderboard for each Hamiltonian, ranked by the total error of the whole simulation.  The web server
picks the index form (qccd/site/deploy/nginx-access.conf); `qccd/site/access.py` lists the guarded
path and the permission (`hamsim`) an account needs to read the unpublished co-designs.
"""
from __future__ import annotations

import html
import json
import math
import re

from ..hamsim import boards as bd, catalogue as cg
from ..hamsim.lang import ham as hamlang
from .shell import document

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
.hs .hs-legend{font:12.5px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif;color:#8a8985;margin-top:18px}
.hs .hs-legend b{color:#52514e;font-weight:600}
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


def _tip(n: cg.Number) -> str:
    return html.escape(f"{n.kind}: {n.how}" if n.how else n.kind, quote=True)


def _num_cell(n: cg.Number | None, key: str = "") -> str:
    k = f' data-k="{key}"' if key else ""
    if n is None:
        return f"<td{k}>—</td>"
    return f'<td{k} class="k-{n.kind}" title="{_tip(n)}">{fmt(n.value)}{(" " + n.unit) if n.unit and n.value is not None else ""}</td>'


def _studio(j: cg.Judged) -> str:
    """The co-design's design page, from the section's index: the one page every link opens."""
    return f"{MEMBER_DIR if j.entry.restricted else PUBLIC_DIR}/{j.entry.id}.studio.html"


def _machine_name(j: cg.Judged) -> str:
    fam, name = j.entry.machine
    return f"{html.escape(fam)} {html.escape(name)}"


def _statement(prog, key: str) -> str:
    """A statement of a Hamiltonian program as it is written, across its continuation lines."""
    lines = prog.text.split("\n")
    start = prog.lines[key]
    ends = sorted(v for v in prog.lines.values() if isinstance(v, int) and v > start)
    return " ".join(lines[start - 1:(ends[0] - 1 if ends else len(lines))])


# --------------------------------------------------------------------------- the index

#: the columns every board shows, when some entry has them; any number an entry states can be
#: the board's last column, the one it is ranked by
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
        t, ts = j.number("t_round"), j.number("t_step")
        what = ("open the design: its programs layer by layer, and "
                + (f"one whole Trotter step on {_machine_name(j)}, {fmt(ts.value)} s" if ts else
                   f"one syndrome round of the code on {_machine_name(j)}" + (f", {fmt(t.value)} ms" if t else "")))
        rows.append(f'<tr {data} data-shown="{shown}"><td>·</td><td class="hs-name"><a href="{_studio(j)}" title="{what}">'
                    f'{html.escape(j.entry.title)}</a>{tag}<div class="hs-by">{html.escape(code.value if code else "")} · '
                    f'{_machine_name(j)} · {html.escape(j.entry.by)}</div></td>'
                    + "".join(_num_cell(j.number(c.id), c.id) for c in cols) + "<td class=\"hs-rankv\"></td></tr>")
    return (f'<div class="hs-inst" id="{inst.id}"><div class="hs-top">{_instance_head(inst, formula)}'
            f'<div class="hs-rankby">Rank by <select data-hint="hamsim:rank" aria-label="rank by">{opts}</select></div></div>'
            f'<div class="tw"><table class="hs-lb"><thead><tr><th>#</th><th class="hs-name">Co-design</th>{head}'
            f'<th class="hs-rank"></th></tr></thead><tbody>{"".join(rows)}</tbody></table></div></div>')


def index_body(cat: dict, boards: dict | None = None) -> str:
    """The section's index.  `boards` (`boards.load`) are the total-error leaderboards: they lead, class by class, and
    a design without a total error is listed after its class's."""
    entries, insts = cat["entries"], cat["instances"]
    b = [f"<h1>{TITLE}</h1>", f'<p class="hs-goal"><b>Goal</b>{GOAL}</p>']
    old = {f.id: "\n".join(_board(i, [j for j in entries if j.instance.id == i.id], f.formula) for i in insts if i.form == f.id)
           for f in cat["forms"]}
    if boards:
        b += [bd.intro(boards), bd.ledger(boards)]
        for c in boards["classes"]:
            b.append(f'<h2 id="{c["id"]}">{html.escape(c["title"])}</h2><p class="sub">{html.escape(c["about"])}</p>')
            b += [bd.board(h, boards) for h in c["hamiltonians"]]
            if old.get(c["id"]):
                b.append('<p class="hs-old">Earlier designs of this class, with a program for every layer. Their total error is not composed yet.</p>'
                         + old.pop(c["id"]))
        b.append(bd.legend(boards))
    else:
        codes = {j.number("code").value for j in entries if j.number("code")}
        machines = {j.entry.machine for j in entries if j.entry.machine}
        checks = sum(len(j.checks) for j in entries)
        plural = lambda n, word: f"<b>{n}</b> {word}{'' if n == 1 else 's'}"
        b.append('<div class="hs-chips" title="what is listed today; a co-design is listed only when every check of every layer passes">'
                 f'<span>{plural(len(insts), "Hamiltonian")}</span><span>{plural(len(entries), "co-design")}</span>'
                 f'<span>{plural(len(codes), "code")}</span><span>{plural(len(machines), "machine")}</span>'
                 f'<span><b>{checks}</b> checks, all pass</span></div>')
    for f in cat["forms"]:
        if f.id in old:
            b.append(f'<h2 id="{f.id}" title="{html.escape(f.about, quote=True)}">{html.escape(f.title)}</h2>' + old[f.id])
    b.append('<p class="hs-legend"><b>Numbers.</b> <span title="computed from the entry\'s own texts">Upright: concrete.</span> '
             '<span class="k-composed" title="computed from concrete numbers by a stated formula">Italic: composed.</span> '
             '<span title="a published figure, with its source"><span class="k-quoted">Marked</span>: quoted.</span> '
             'Hover a number for how it was made.</p>')
    return '<div class="hs">' + "\n".join(x for x in b if x) + "</div>"


# --------------------------------------------------------------------------- the build

#: the total-error leaderboards' data and their design pages, as `render_html` wrote them: unpublished today, so both
#: are read from the private folder when it is there
BOARDS, BOARD_PAGES = cg.PRIVATE.parent / "boards.json", cg.PRIVATE.parent / "pages"


_ROW_LINK = re.compile(r'<a href="((?:%s|%s)/[^"]+\.studio\.html)"([^>]*)>(.*?)</a>' % (PUBLIC_DIR, MEMBER_DIR), re.S)


def _task(page: str) -> str:
    """What a row's design page plays, so that Side by side can say when two rows' pages play different things."""
    name = page.rsplit("/", 1)[-1].removesuffix(".studio.html")
    part = re.fullmatch(r"(.*)-seg-\d+", name)
    if part:                                    # two machines cut their steps at different places
        return f"a segment of one Trotter step of {part[1]}"
    return "one Trotter step" if name.endswith("-step") else "one round of error correction"


def offer_compare(text: str) -> str:
    """`text` with every link to a design page naming that page to the Side by side picker (docs/side-by-side.md),
    which puts its control beside the link.  A text that has them already comes back as it is."""
    def one(m):
        page, rest, label = m.groups()
        if "data-compare-page" in rest:
            return m[0]
        name = " ".join(html.unescape(re.sub(r"<[^>]+>", "", label)).split())
        attrs = "".join(f' data-compare-{k}="{html.escape(v, quote=True)}"'
                        for k, v in (("page", page), ("name", name), ("group", _task(page))))
        return f'<a href="{page}"{rest}{attrs}>{label}</a>'
    return _ROW_LINK.sub(one, text)


def _page(title: str, body: str) -> str:
    from . import battlepage
    body = offer_compare(body)
    hints = ("<script>window.QCCD_HINTS = Object.assign(window.QCCD_HINTS || {}, "
             + json.dumps(HINTS | bd.HINTS) + ");</script>")
    return document(title, css=CSS + bd.CSS, wide=True, body=body + hints + "<script>" + RANK_JS + bd.JS + "</script>" + battlepage.picker(1))


def build_section(out, put) -> dict:
    """Write the section with the site's `put`.  Returns what was written, for the build log."""
    full = cg.catalogue(private=True)
    public = cg.catalogue(private=False)
    # what a design page checks edited texts with: the worker and the languages' own sources
    from pathlib import Path
    from ..hamsim.lang import web
    check = Path(out) / "hamsim" / "check"
    check.mkdir(parents=True, exist_ok=True)
    (check / "worker.js").write_text((Path(cg.__file__).parent / "web" / "worker.js").read_text(encoding="utf-8"),
                                     encoding="utf-8", newline="\n")
    (check / "lang.json").write_text(json.dumps(web.bundle(), ensure_ascii=False, separators=(",", ":")),
                                     encoding="utf-8", newline="\n")
    boards = bd.load(BOARDS)
    put("hamsim/index.html", _page(TITLE, index_body(full, boards)), 1, "hamsim")
    put("hamsim/index.public.html", _page(TITLE, index_body(public)), 1, "hamsim")
    for j in full["entries"]:
        for rel, page in studio_pages(j, out):
            put(f"hamsim/{rel}", page, 2, "hamsim", app=True)
    for page in sorted({r["page"] for h in bd.hamiltonians(boards) for r in h["rows"]}) if boards else ():
        put(f"hamsim/{page}", (BOARD_PAGES / Path(page).name.replace(".studio.html", ".html")).read_text(encoding="utf-8"), 2, "hamsim", app=True)
    return {"entries": len(full["entries"]), "public": len(public["entries"]),
            "refused": [j.entry.id for j in full["refused"]]}


#: the page checker's worker, from a design page (`build_section` writes it under hamsim/check/)
CHECKER = "../check/worker.js"


def studio_pages(j: cg.Judged, out):
    """The co-design's design pages, each as (address under hamsim/, text): what its machine runs
    (one whole Trotter step, or its code's syndrome round), by `render_html`, from the point's
    compile, under its own programs as the layers above the circuit -- read, edited and checked
    there.  The first is the page the leaderboard opens (`_studio`); a step is shown whole, a
    part a page, the others beside it.  Without a work folder, a step is drawn from the
    programme kept with its record, and a round is compiled again (seconds); either must agree
    with its committed record, as a Goal 3 page must replay to its row."""
    from pathlib import Path
    from ..hamsim import machine as mc
    fam, name = j.entry.machine
    private = bool(j.entry.restricted)
    work = mc.work_dir(name, private)
    rec = mc.record(name, private)
    stack = cg.stack_of(j.entry, j.instance)
    if not (work / "result.json").exists() and not mc.restore(name, private, work):
        if j.entry.runs == "step":
            mc.compile_step(stack, rec["plan"]["x"], work, private=private, plan=rec["plan"], save=False)
        else:
            mc.compile_point(j.entry.code, fam, name, work, private=private, rounds=rec["rounds"], basis=rec["basis"],
                             save=False)
    got = json.loads((work / "result.json").read_text(encoding="utf-8"))
    if abs(got["T_ms"] - rec["T_ms"]) > 1e-6 * max(1.0, rec["T_ms"]) or got["rules_failed"] != rec["rules_failed"]:
        raise ValueError(f"{name}: the compile in {work} disagrees with its record")
    rel = _studio(j)
    folder, _, first = rel.rpartition("/")
    tmp = Path(out) / ".hamsim-render" / first
    made = mc.render(work, tmp, title=j.entry.title, index_href=f"../#{j.instance.id}", stack=stack,
                     check=CHECKER if stack is not None else None)
    for f in map(Path, made["pages"]):
        text = f.read_text(encoding="utf-8")
        f.unlink()
        yield f"{folder}/{f.name}", text
    try:
        tmp.parent.rmdir()
    except OSError:
        pass


def index_entries() -> list[dict]:
    """The site search's entries: the section and its published co-designs only."""
    cat = cg.catalogue(private=False)
    out = [{"t": TITLE, "d": "any Hamiltonian, compiled through five layers; a co-design leaderboard for each",
            "u": "hamsim/", "k": "page"}]
    out += [{"t": i.title, "d": f"{TITLE} · leaderboard", "u": f"hamsim/#{i.id}", "k": "task"}
            for i in cat["instances"]]
    out += [{"t": j.entry.title, "d": f"{TITLE} · {j.instance.title}", "u": f"hamsim/{_studio(j)}", "k": "entry"} for j in cat["entries"]]
    return out
