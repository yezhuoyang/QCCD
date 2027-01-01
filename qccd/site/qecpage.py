"""The QEC section's own furniture (board/ and board/memory/), drawn as the Break Crypto page is:
a kicker and a headline, the research lines as tiles, one co-design layer by layer, and every code
with its picture and its numbers.

    head(chips)             the index's title, headline, goal and chips
    lines(...)              the two research lines: QEC Memory (its page) and logical operations
    strip()                 one co-design of the study, layer by layer, with its own numbers
    codes_section(ts)       every code family: what it is, its drawing, where it is studied
    memory_head(chips)      the QEC Memory page's head
    moved_script()          a link to a part of the index that is now on the QEC Memory page still lands

Everything said about a code is read from the code (`qec_art.stored`, the circuits the studies
compile) and every number of a study from the study's data (`goal3.data`): a page built without
them leaves the part out, it does not invent one.  Every control here is a link.
"""
from __future__ import annotations

import html
import json

from . import boards, qec_art as art

e = html.escape

CSS = """
.qe h1{font-size:15px;letter-spacing:.14em;text-transform:uppercase;color:#a8611a;margin:0 0 6px;font-family:var(--sans)}
.qe h1 a{color:inherit;text-decoration:none}.qe h1 a:hover{text-decoration:underline}
.qe h1 span{color:#c9a57c;margin:0 6px}
.qe .qe-head{font:600 27px/1.25 var(--sans);letter-spacing:-.01em;color:var(--head);max-width:900px;margin:4px 0 14px}
.qe .qe-cap{font:12.5px/1.5 var(--sans);color:#8a8985;margin:6px 0 0;max-width:900px}
.qe .qe-cap b{color:#52514e;font-weight:600}
.qe .qe-cap a{color:#1f5bb5}
.qe-pic{width:100%;height:auto;display:block;background:#f7f8fb;border-radius:7px;padding:5px;box-sizing:border-box}
/* the research lines */
.qe-lines{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:14px;margin:18px 0 6px}
.qe-line{display:grid;grid-template-columns:150px 1fr;gap:14px;align-items:center;padding:12px 14px;border:1px solid #e6e5e1;
 border-left:4px solid var(--c,#2a78d6);border-radius:10px;background:#fff;text-decoration:none;color:inherit;font-family:var(--sans);
 transition:border-color .12s,box-shadow .12s}
.qe-line:hover{box-shadow:0 2px 12px rgba(18,16,28,.11);text-decoration:none}
.qe-line small{display:block;font-size:10.5px;letter-spacing:.08em;text-transform:uppercase;color:#a8611a;font-weight:600}
.qe-line b{display:block;font-size:20px;line-height:1.25;color:#0b0b0b;letter-spacing:-.01em;margin:1px 0 3px}
.qe-line span{display:block;font-size:13px;line-height:1.45;color:#52514e}
.qe-line em{display:block;font-style:normal;font-size:12px;color:#1f5bb5;font-weight:600;margin-top:6px}
@media (max-width:520px){.qe-line{grid-template-columns:1fr}}
/* one co-design, layer by layer */
.qe-steps{display:grid;grid-template-columns:repeat(2,minmax(0,1fr) 62px) minmax(0,1fr);align-items:stretch;margin:20px 0 6px;row-gap:12px}
.qe-steps .qe-arrow:nth-of-type(3){display:none}
@media (max-width:860px){.qe-steps{grid-template-columns:1fr} .qe-steps .qe-arrow{display:none}}
.qe-step{display:flex;gap:11px;align-items:center;padding:8px 10px;border:1px solid #e6e5e1;border-radius:10px;background:#fff;
 text-decoration:none;color:inherit;font-family:var(--sans);transition:border-color .12s,box-shadow .12s}
.qe-step:hover{border-color:#2a78d6;box-shadow:0 2px 10px rgba(42,120,214,.14);text-decoration:none}
.qe-step .qe-pic{flex:none;width:112px;height:auto}
.qe-step div{display:flex;flex-direction:column;gap:1px;min-width:0}
.qe-step small{font-size:10.5px;letter-spacing:.08em;text-transform:uppercase;color:#a8611a;font-weight:600}
.qe-step b{font-size:14.5px;line-height:1.25;color:#0b0b0b}
.qe-step span{font-size:12.5px;line-height:1.3;color:#52514e}
.qe-arrow{display:flex;flex-direction:column;align-items:center;justify-content:center;font-family:var(--sans)}
.qe-arrow::before{content:"";width:8px;height:8px;border:solid #b8b7b2;border-width:0 1.8px 1.8px 0;transform:rotate(-45deg);margin-left:-4px}
.qe-arrow i{font-style:normal;font-size:10.5px;color:#8a8985;margin-top:5px;white-space:nowrap;letter-spacing:.02em}
/* a code */
.qe-codes>h2{margin-top:34px}
.qe-code{border:1px solid #e6e5e1;border-radius:10px;background:#fff;padding:14px 18px 14px;margin:14px 0 20px}
.qe-code h3{font-family:var(--serif);font-size:22px;line-height:1.25;font-weight:600;color:var(--head,#1a2540);margin:0 0 2px}
.qe-code .qe-what{font:700 10.5px/1 var(--sans);letter-spacing:.09em;text-transform:uppercase;color:#a8611a;margin:0 0 8px}
.qe-row{display:flex;gap:16px 28px;align-items:center;flex-wrap:wrap}
.qe-row .qe-say{flex:1 1 360px;max-width:640px}
.qe-row .qe-say p{margin:0 0 8px;color:#3b3a40}
.qe-row .qe-say p.qe-why{font:13.5px/1.5 var(--sans);color:#52514e}
.qe-row .qe-say p.qe-why b{color:#0b0b0b;font-weight:600}
.qe-art{flex:0 1 400px;width:400px;max-width:100%;height:auto;background:transparent}
.qe-code .tw{overflow-x:auto;margin-top:10px}
table.qe-t{width:100%;border-collapse:collapse;font:13px/1.4 var(--sans)}
table.qe-t th,table.qe-t td{text-align:left;padding:6px 8px;border-bottom:1px solid #eeede9;vertical-align:top;white-space:nowrap}
table.qe-t th{white-space:normal;vertical-align:bottom;font-size:11px;letter-spacing:.05em;text-transform:uppercase;color:#56545e;font-weight:600}
table.qe-t td.n,table.qe-t th.n{text-align:right;font-variant-numeric:tabular-nums}
table.qe-t td small{color:#8a8985}
table.qe-t td.qe-mono{font-family:var(--mono,ui-monospace,Consolas,monospace);font-weight:600}
.qe-also{display:flex;gap:8px;flex-wrap:wrap;margin:10px 0 0;font:13px/1.3 var(--sans);align-items:center;color:#8a8985}
.qe-also a{border:1px solid #e6e5e1;border-radius:12px;padding:3px 10px;background:#fff;text-decoration:none;color:#1f5bb5;font-weight:600}
.qe-also a:hover{border-color:#1f5bb5}
.qe-codelinks{display:flex;gap:8px;flex-wrap:wrap;margin:2px 0 12px;font:13px/1.3 var(--sans)}
.qe-codelinks a{border:1px solid #e6e5e1;border-radius:12px;padding:3px 10px;background:#fff;text-decoration:none;color:#1f5bb5;font-weight:600}
.qe-codelinks a:hover{border-color:#1f5bb5;text-decoration:none}
"""


def _data():
    try:
        from . import goal3
        return goal3.data()
    except Exception:                       # the study's results are optional for a site build
        return None


def head(chips: list[str]) -> str:
    return (f"<h1>{e(boards.INDEX_TITLE)}</h1>"
            f'<p class="qe-head">{e(boards.INDEX_HEAD)}</p>'
            f'<p class="cd-goal"><b>Goal</b>{e(boards.INDEX_GOAL)}</p>'
            f'<div class="cd-chips">{"".join(chips)}</div>')


def memory_head(chips: list[str]) -> str:
    """The QEC Memory page's head: where it is (under QEC), what it is for."""
    return (f'<h1><a href="../">{e(boards.INDEX_TITLE)}</a><span>&rsaquo;</span>{e(boards.MEMORY_TITLE)}</h1>'
            f'<p class="qe-head">{e(boards.MEMORY_GOAL)}</p>'
            f'<div class="cd-chips">{"".join(chips)}</div>')


# --------------------------------------------------------------------------- the research lines

def lines(n_studies: int, n_memory: int, n_logic: int) -> str:
    """The two lines of research of the section.  QEC Memory is a page of the section; the logical
    operations are today the verified gadgets and the algorithms written on them, which have their own
    pages (and no ranking yet: the tile says so)."""
    plural = lambda n, w: f"{n} {w}{'' if n == 1 else 's'}"            # noqa: E731
    mem = (f'<a class="qe-line" href="{boards.MEMORY_DIR}" style="--c:#2a78d6">{art.pic_memory()}<div>'
           f'<small>Research line</small><b>{e(boards.MEMORY_TITLE)}</b>'
           '<span>Keep a logical qubit alive: for each code, the machine and the compiler with the shortest syndrome '
           'round and the lowest logical error rate.</span>'
           f'<em>{plural(n_studies, "study").replace("studys", "studies")} &middot; {plural(n_memory, "memory board")} &rarr;</em></div></a>')
    logic = (f'<a class="qe-line" href="../gadgets/algorithms/" style="--c:#c2308a">{art.pic_logic()}<div>'
             '<small>Research line</small><b>QEC Logic Operations</b>'
             '<span>Act on encoded qubits: lattice surgery, transversal gates, magic-state injection and readout, each '
             'verified as hardware and as logic. Not ranked yet.</span>'
             + (f'<em>{plural(n_logic, "logical algorithm")} on verified gadgets &rarr;</em>' if n_logic
                else '<em>The verified gadgets &rarr;</em>') + '</div></a>')
    return f'<div class="qe-lines" role="group" aria-label="the research lines">{mem}{logic}</div>'


# --------------------------------------------------------------------------- one co-design, layer by layer

#: the code the strip follows: the smallest of the study's
STRIP_CODE = "surface3"


def strip() -> str:
    """One co-design through every layer, with its own numbers: the study's distance-3 surface code on
    the machine that gives it the lowest logical error rate.  Each card opens the page of its layer."""
    d = _data()
    c = next((c for c in (d or {}).get("codes", []) if c.get("code") == STRIP_CODE), None)
    pts = [p for p in (c or {}).get("points", []) if p.get("l") is not None and p.get("t") is not None]
    if not pts:
        return ""
    p = min(pts, key=lambda p: p["l"])
    f = art.facts(STRIP_CODE)
    study = f"goal3/#{c['task']}"
    page = "goal3/" + p["u"] if p.get("u") else study
    families = len(d.get("families") or [])
    cards = [
        ("#surface", "code", f"surface code, d = {f['d']}", f"{f['nkd']}: {f['k']} logical qubit in {f['n']} data qubits", art.pic_code(f["d"]), "measure it"),
        (study, "circuit", f"{f['rounds']} syndrome rounds", f"{f['ions']} ions, {f['gates2']} two-qubit gates", art.pic_circuit(), "place it"),
        (page, "machine", f"{p['f']}: {p['n']}", f"one of {len(c['points'])} machines in {families} families", art.pic_machine(), "compile it"),
        (page, "program", f"{p['t']:.1f} ms a round", "compiled, then checked against every rule", art.pic_program(), "price it"),
        ("goal3/#model", "noise", "every operation priced", "gates, idling, shuttling and heat", art.pic_noise(), "sample it"),
        (study, "result", f"{p['l']:.1e} a round", f"logical error rate: {p['e']:,} errors in {p['sh']:,} shots",
         art.pic_ler(), ""),
    ]
    out = []
    for i, (href, layer, title, fig, pic, verb) in enumerate(cards):
        out.append(f'<a class="qe-step" href="{e(href, quote=True)}">{pic}<div><small>{i + 1} · {e(layer)}</small><b>{e(title)}</b>'
                   f'<span>{e(fig)}</span></div></a>')
        if verb:
            out.append(f'<span class="qe-arrow" aria-hidden="true"><i>{e(verb)}</i></span>')
    return ('<div class="qe-steps" role="group" aria-label="one co-design, layer by layer">' + "".join(out) + "</div>"
            f'<p class="qe-cap"><b>One co-design, layer by layer:</b> the distance-{f["d"]} surface code on {e(p["n"])}, the machine '
            f'that gives it the lowest logical error rate in <a href="{study}">the study</a>. A card opens its layer.</p>')


# --------------------------------------------------------------------------- the codes

#: every code family: its id, name, kind, the study's codes of it, its drawing, what it is, and
#: what it asks of a QCCD machine
FAMILIES = (
    ("surface", "Surface code", "topological &middot; one logical qubit a patch", ("surface3", "surface5", "surface7"),
     lambda: art.art_surface(5),
     "Data qubits sit on a d × d grid. Every coloured face is one check, measured through one ancilla, and it acts "
     "only on the two or four data qubits at its corners. The logical qubit is a pair of strings that cross the patch, "
     "so it takes d errors in a line to flip it.",
     "Every gate is between neighbours on a grid, so a round needs little shuttling; the price is the size, d² data "
     "qubits for one logical qubit."),
    ("colour", "Colour code", "topological &middot; one logical qubit a triangle", ("color3", "color5", "color7"),
     lambda: art.art_colour(5),
     "Data qubits sit on the corners of hexagons that tile a triangle, coloured so that no two neighbouring faces "
     "share a colour. Every face is two checks at once, an X check and a Z check on the same qubits. The smallest one, "
     "three faces on seven qubits, is the Steane code.",
     "Fewer qubits than a surface code of the same distance, and the Clifford gates act qubit by qubit. Its checks "
     "act on up to six qubits, and the study measures both checks of a face with one ancilla, so a round is longer."),
    ("bb", "Bivariate bicycle code", "quantum LDPC &middot; many logical qubits a block", ("bb72",),
     lambda: art.art_bb("bb72"),
     "Two blocks of data qubits, L and R, on an l × m torus. Every check acts on six data qubits, three of each "
     "block, at offsets fixed by two polynomials. The picture joins one X check and one Z check to their six qubits: "
     "some are several cells away, however the torus is laid flat.",
     "One block holds 12 logical qubits in 72 data qubits, where a surface code holds one in d². The far partners are "
     "the co-design problem: on a QCCD machine they are paid for in shuttling, and the machine's shape decides how much."),
    ("hgp", "Hypergraph product code", "quantum LDPC &middot; many logical qubits a block", ("hgp58",),
     lambda: art.art_hgp("hgp58"),
     "The product of a classical code with itself: one square block of data qubits (bit × bit), a smaller one "
     "(check × check), and the checks between them. A check acts along part of one line of each block, as the "
     "picture shows for one X check and one Z check.",
     "Many logical qubits at a fixed check weight, from any good classical code. Its checks reach across a whole "
     "row or column, so every round moves ions far."),
)

#: the open boards that run a family's code: (the board's id, on the QEC Memory page or on this one)
ALSO = {
    "surface": (("surface17", False), ("surface3_mem", True), ("surface3xz_mem", True), ("surface5xz_mem", True)),
    "colour": (("steane", False),),
    "bb": (("bb144", False),),
}
#: the codes that have boards and are not a family above
OTHER = (("rep9", False), ("rep5_mem", True), ("five_qubit", False))


def _point(p: dict | None, value: str, study: str) -> str:
    """A point of the study, as a number that opens its page (the ions moving, the program, the rules)."""
    if p is None:
        return "&ndash;"
    href = "goal3/" + p["u"] if p.get("u") else study
    return (f'<a href="{e(href, quote=True)}" title="open this point: the machine, the program and its noise">{value}</a> '
            f'<small>{e(p["n"])} &middot; {e(p["f"])}</small>')


def _rows(keys, d) -> str:
    by_code = {c["code"]: c for c in (d or {}).get("codes", [])}
    out = []
    for key in keys:
        try:
            f = art.facts(key)
        except (OSError, ValueError):
            continue
        c = by_code.get(key)
        study = f"goal3/#{c['task']}" if c else "goal3/"
        pts = (c or {}).get("points", [])
        timed = [p for p in pts if p.get("t") is not None]
        rated = [p for p in pts if p.get("l") is not None]
        fast = min(timed, key=lambda p: p["t"]) if timed else None
        best = min(rated, key=lambda p: p["l"]) if rated else None
        t = f'{fast["t"]:.1f} ms' if fast else ""
        ler = f'{best["l"]:.1e}' if best else ""
        out.append(
            f'<tr><td class="qe-mono"><a href="{study}">{e(f["nkd"])}</a></td><td class="n">{f["ions"]}</td>'
            f'<td class="n">{f["x"] + f["z"]}</td><td class="n">{f["gates2"] // f["rounds"]}</td>'
            f'<td>{_point(fast, t, study)}</td>'
            f'<td>{_point(best, ler, study)}</td>'
            f'<td class="n">{len(pts) or "&ndash;"}</td></tr>')
    if not out:
        return ""
    return ('<div class="tw"><table class="qe-t"><thead><tr><th>code</th><th class="n">ions</th><th class="n">checks</th>'
            '<th class="n">two-qubit gates a round</th><th>shortest round</th><th>lowest logical error rate a round</th>'
            '<th class="n">machines</th></tr></thead><tbody>' + "".join(out) + "</tbody></table></div>")


def _also(items, titles: dict) -> str:
    links = [f'<a href="{boards.MEMORY_DIR if on_memory else ""}#{e(tid)}">{e(titles[tid])}</a>'
             for tid, on_memory in items if tid in titles]
    return f'<p class="qe-also">Also on the open boards: {"".join(links)}</p>' if links else ""


def codes_section(ts: list[dict]) -> str:
    """Every code family the section studies: what the code is, its drawing, the study's sizes of it
    with each one's best points, and the open boards that run it."""
    d = _data()
    titles = {t["id"]: t["title"] for t in ts}
    out = []
    for fid, name, kind, keys, draw, what, asks in FAMILIES:
        try:
            pic = draw()
        except (OSError, ValueError, KeyError):
            continue                      # the code's circuit is not in this build
        out.append(
            f'<article class="qe-code"><h3 id="{fid}">{e(name)}</h3><p class="qe-what">{kind}</p>'
            f'<div class="qe-row"><div class="qe-say"><p>{e(what)}</p>'
            f'<p class="qe-why"><b>On a QCCD machine.</b> {e(asks)}</p></div>{pic}</div>'
            + _rows(keys, d) + _also(ALSO.get(fid, ()), titles) + "</article>")
    other = _also(OTHER, titles)
    if other:
        try:
            out.append(
                '<article class="qe-code"><h3 id="small-codes">Small codes</h3><p class="qe-what">the first tests of a machine</p>'
                '<div class="qe-row"><div class="qe-say"><p>The repetition code is a line of data qubits with a check '
                'between neighbours. It corrects bit flips only, so it is a classical code run on quantum hardware: the '
                'first round a new machine is asked to run. The five-qubit code is the smallest code that corrects any '
                f'single error.</p></div>{art.art_repetition(5)}</div>'
                + other.replace("Also on the open boards", "On the open boards") + "</article>")
        except (ValueError, ImportError):
            pass
    if not out:
        return ""
    note = ""
    if d:
        note = ('<p class="qe-cap"><b>Reading the tables.</b> A row is one size of the code, as '
                '<a href="goal3/">the study</a> runs it: a Z memory and an X memory on the same ions, on every machine of every '
                'architecture family, under one hardware error model. A number opens the point it comes from. The shortest '
                'round and the lowest error rate are usually two different machines.</p>')
    return ('<section class="qe-codes" id="codes" aria-label="The codes"><h2>The codes</h2>'
            '<p class="qe-cap" style="margin-top:-6px">Each picture is drawn from the circuit the studies compile: every '
            'face and every line is a check of that circuit.</p>' + "".join(out) + note + "</section>")


def code_links(base: str = "") -> str:
    """A link to each code of the study, on the study's card (`base`: the path to board/)."""
    d = _data()
    if not d:
        return ""
    return ('<div class="qe-codelinks" aria-label="the study, code by code">'
            + "".join(f'<a href="{base}goal3/#{e(c["task"])}">{e(c["short"])}</a>' for c in d["codes"]) + "</div>")


# --------------------------------------------------------------------------- what moved

def moved_ids(ts: list[dict]) -> list[str]:
    """The anchors of the index that are now on the QEC Memory page: the studies and the memory boards."""
    ids = ["goals", "studies", "goal3", "goal1", "paper-map", "goal1-codes", "memory", "c2lr"]
    ids += [b.manifest["task"] for b in boards.memory_boards()]
    ids += [t["id"] for t in ts if t.get("rank_by") == "ler_per_round"]
    return sorted(set(ids))


def moved_script(ts: list[dict]) -> str:
    """An address of the index with one of those anchors opens the QEC Memory page at it: the pages,
    search rows and workspaces that still name the old place keep working."""
    return ("<script>(function(){var MOVED=" + json.dumps(moved_ids(ts)) + ",h=location.hash.slice(1);"
            "if(h&&MOVED.indexOf(h)>=0&&!document.getElementById(h))location.replace("
            + json.dumps(boards.MEMORY_DIR) + "+location.hash);})();</script>")
