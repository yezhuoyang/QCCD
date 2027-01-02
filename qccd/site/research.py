"""Research (research/): the research sections of the website on one page, and the bar's Research menu.

    Architecture Design                      architecture/
    Break Crypto                             crypto/
    Fault-tolerant Hamiltonian Simulation    hamsim/
    Distributed Computation                  distributed/
    QEC                                      board/        (for members)

The user, 2026-12-14: these are places under one new page, "Research" (Architecture Design joined them
the same day, renamed from Architecture).  Each is a card: a
picture, what the section is for, and what it holds today, read from the section's own catalogue.
The bar's Research menu (`nav.html`) lists the same places; a member's QEC link is given to the
bar by the accounts service, as every link to a members' page is (`comments_api.MEMBER_LINKS`).

The page has two forms, like the Hamiltonian section's index: `research/index.html` for members,
with every card, and `research/index.public.html` for visitors, which names no members' page.  The
web server chooses (`deploy/nginx-access.conf`).  Every control on the page is a link.
"""
from __future__ import annotations

import html

from . import access, qec_art as art

TITLE = "Research"
SECTION = "research"
HEADLINE = "How a fault-tolerant QCCD computer is laid out and what it is for, co-designed down to the ions"
GOAL = ("Lay out a QCCD computer at scale; then take a problem worth a quantum computer and design the algorithm, the QEC "
        "code, the machine and the compiler for it together, verify every layer, and measure what it costs in time and in ions.")

e = html.escape

CSS = """
.rs h1{font-size:15px;letter-spacing:.14em;text-transform:uppercase;color:#a8611a;margin:0 0 6px;font-family:var(--sans)}
.rs .rs-head{font:600 27px/1.25 var(--sans);letter-spacing:-.01em;color:var(--head);max-width:900px;margin:4px 0 14px}
.rs .rs-goal{font-size:19px;line-height:1.45;max-width:880px;margin:6px 0 18px;color:#0b0b0b}
.rs .rs-goal b{font:700 11px/1 var(--sans);letter-spacing:.09em;text-transform:uppercase;color:#a8611a;margin-right:8px;vertical-align:2px}
.rs-cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(430px,1fr));gap:16px;margin:8px 0 10px}
@media (max-width:560px){.rs-cards{grid-template-columns:1fr}}
.rs-card{display:grid;grid-template-columns:210px 1fr;gap:16px;align-items:center;padding:14px 16px;border:1px solid #e6e5e1;
 border-top:4px solid var(--c,#2a78d6);border-radius:10px;background:#fff;text-decoration:none;color:inherit;font-family:var(--sans);
 transition:box-shadow .12s,border-color .12s}
.rs-card:hover{box-shadow:0 3px 14px rgba(18,16,28,.12);text-decoration:none}
@media (max-width:560px){.rs-card{grid-template-columns:1fr}}
.rs-card .qe-pic{width:100%;height:auto;display:block;background:#f7f8fb;border-radius:7px;padding:6px;box-sizing:border-box}
.rs-card small{display:block;font-size:10.5px;letter-spacing:.08em;text-transform:uppercase;color:#a8611a;font-weight:600}
.rs-card b.rs-t{display:block;font:600 21px/1.25 var(--serif);color:var(--head,#1a2540);margin:2px 0 5px}
.rs-card span.rs-d{display:block;font-size:13.5px;line-height:1.45;color:#3b3a40}
.rs-card .rs-chips{display:flex;gap:6px;flex-wrap:wrap;margin:9px 0 0}
.rs-card .rs-chips i{font-style:normal;font-size:12px;line-height:1.3;border:1px solid #e6e5e1;border-radius:12px;padding:2px 9px;color:#52514e;background:#fbfaf7}
.rs-card .rs-chips i b{color:#0b0b0b;font-weight:600}
.rs-card em{display:block;font-style:normal;font-size:12.5px;color:#1f5bb5;font-weight:600;margin-top:9px}
.rs .rs-cap{font:12.5px/1.5 var(--sans);color:#8a8985;margin:10px 0 0;max-width:900px}
"""


def _plural(n: int, word: str, many: str | None = None) -> str:
    return f"<b>{n}</b> {word if n == 1 else (many or word + 's')}"


def _architecture() -> dict:
    from . import gadgets as gs
    chips = ["places, roads and a control floor"]
    try:
        rows = gs.index_entries()
        kinds = sum(1 for r in rows if str(r.get("u", "")).startswith(f"{gs.SECTION}/places/#cat-"))
        algs = sum(1 for r in rows if str(r.get("u", "")).startswith(f"{gs.SECTION}/algorithms/") and r.get("k") == "gadgets")
        chips = ([_plural(kinds, "kind of verified place", "kinds of verified place")] if kinds else []) + (
            [_plural(algs, "logical algorithm")] if algs else []) + chips
    except Exception:                       # the section's records are optional for a look at the page
        pass
    return {"id": "architecture", "href": f"{gs.HOME}/", "title": gs.TITLE, "c": "#0e9aa7", "pic": art.pic_architecture(),
            "about": "A fault-tolerant QCCD computer at scale: what it is built from, what its designer decides, and how "
                     "a design is judged, with designs measured.", "chips": chips}


def _crypto() -> dict:
    from ..crypto import catalogue as cg
    from . import crypto as cs
    chips = []
    try:
        s = cg.summary(cg.catalogue())
        few = s["fewest"]
        chips = [_plural(s["schemes"], "scheme"), f"{_plural(s['compiled'], 'attack')} compiled and checked",
                 f"RSA-2048: <b>{e(few.number('t_break').shown)}</b> on <b>{few.number('ions').value:,}</b> ions"]
    except Exception:                       # the section's records are optional for a look at the page
        pass
    return {"id": "crypto", "href": "crypto/", "title": cs.TITLE, "c": "#257de0", "pic": art.pic_crypto(),
            "about": "How long a QCCD machine takes to break RSA, elliptic curves and Bitcoin keys, and on how many ions: "
                     "every attack compiled down to the machine and checked.", "chips": chips}


def _hamsim() -> dict:
    from . import hamsim as hs
    chips = []
    try:
        from ..hamsim import catalogue as hc
        cat = hc.catalogue(private=False)
        chips = [_plural(len(cat["instances"]), "Hamiltonian"), f"{_plural(len(cat['entries']), 'co-design')} on a machine"]
    except Exception:
        pass
    return {"id": "hamsim", "href": "hamsim/", "title": hs.TITLE, "c": "#c2308a", "pic": art.pic_hamsim(),
            "about": hs.GOAL, "chips": chips}


def _distributed() -> dict:
    return {"id": "distributed", "href": "distributed/", "title": "Distributed Computation", "c": "#7c5bfa",
            "pic": art.pic_distributed(),
            "about": "Several QCCD machines joined by Bell-pair factories and run on one clock: a circuit scheduled "
                     "across modules, every link, port and handoff checked.",
            "chips": ["Bell-pair distillation", "a remote CNOT on two machines"]}


def _qec() -> dict:
    from . import boards
    chips = []
    try:
        from . import goal3
        codes = goal3.codes()
        if codes:
            chips.append(f"{_plural(len(codes), 'code')} in the study")
    except Exception:
        pass
    chips += [f"{_plural(len(boards.GOALS), 'study', 'studies')} of memories", "surface, colour, bivariate bicycle, hypergraph product"]
    return {"id": "qec", "href": "board/", "title": boards.INDEX_TITLE, "c": "#e8890c", "pic": art.pic_code(3),
            "about": "QEC memories and basic logical operations, co-designed with the machine: every code on every "
                     "architecture family, timed and sampled for its logical error rate.", "chips": chips}


def sections(member: bool) -> list[dict]:
    """The research sections a reader is shown, in the bar's order: a visitor's list has no page
    that is for members."""
    out = [_architecture(), _crypto(), _hamsim(), _distributed(), _qec()]
    return [s for s in out if member or access.guard_of(s["href"]) is None]


def _card(s: dict) -> str:
    chips = "".join(f"<i>{c}</i>" for c in s["chips"])
    return (f'<a class="rs-card" id="{s["id"]}" href="../{e(s["href"], quote=True)}" style="--c:{s["c"]}">{s["pic"]}<div>'
            f'<small>Research</small><b class="rs-t">{e(s["title"])}</b><span class="rs-d">{e(s["about"])}</span>'
            + (f'<div class="rs-chips">{chips}</div>' if chips else "") + "<em>Open &rarr;</em></div></a>")


def body(member: bool) -> str:
    return (f'<div class="rs"><h1>{TITLE}</h1><p class="rs-head">{e(HEADLINE)}</p>'
            f'<p class="rs-goal"><b>Goal</b>{e(GOAL)}</p>'
            f'<div class="rs-cards">{"".join(_card(s) for s in sections(member))}</div>'
            '<p class="rs-cap">Each section has its own leaderboards and its own design pages, where a result plays on '
            "its machine.</p></div>")


def _page(PAGE: str, STYLE: str, member: bool) -> str:
    from .qecpage import CSS as QEC_CSS
    return PAGE.replace("<main>", '<main class="wide">', 1).format(
        title=f"{TITLE} - QCCD studio", style=STYLE, extra_css=CSS + QEC_CSS, body=body(member))


def build_section(out, put) -> dict:
    """Write the page's two forms with the site's `put`."""
    from .shell import PAGE, STYLE
    public = _page(PAGE, STYLE, member=False)
    for s in sections(member=True):
        if access.guard_of(s["href"]) is not None and (f'href="../{s["href"]}"' in public or s["title"] + "<" in public):
            raise ValueError(f"the visitor's Research page names {s['href']}, which is for members")
    put(f"{SECTION}/index.html", _page(PAGE, STYLE, member=True), 1, SECTION)
    put(f"{SECTION}/index.public.html", public, 1, SECTION)
    return {"sections": len(sections(True)), "public": len(sections(False))}
