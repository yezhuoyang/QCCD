"""The Tutorial: the course's parts and lessons, the reference documents, and designs to start from."""

from __future__ import annotations

import html
import re

from ..repo_paths import REPO
from .boardrows import entry_ok, proved, round_ms, short_name
from .docspage import DOC_BLURBS, DOC_NAMES, DOC_TAGS
from .shell import PAGE, STYLE

TUTORIAL_JS = REPO / "qccd" / "viz" / "js" / "tutorial.js"

#: One pictogram and one sentence per part of the course, keyed by the part id.
PART_ART = {
    "A": ("The map you will build on: sites, junctions, segments, loops and zones, and what one move costs.",
          '<svg class="ic" viewBox="0 0 64 64" aria-hidden="true"><rect x="8" y="14" width="48" height="36" rx="18" fill="none" stroke="#2a78d6" stroke-width="3"/>'
          '<rect x="26" y="4" width="12" height="9" rx="2" fill="#e8b940"/><rect x="26" y="51" width="12" height="9" rx="2" fill="#e8b940"/>'
          '<circle cx="20" cy="14" r="4" fill="#1c2a4a"/><circle cx="44" cy="50" r="4" fill="#1c2a4a"/><circle cx="56" cy="32" r="4" fill="#1c2a4a"/></svg>'),
    "B": ("Ions on the map: a CNOT, a Bell pair and a docked rotation, written by hand in the eleven verbs.",
          '<svg class="ic" viewBox="0 0 64 64" aria-hidden="true"><rect x="8" y="10" width="48" height="44" rx="6" fill="none" stroke="#eb6834" stroke-width="3"/>'
          '<path d="M16 22h12M16 30h22M16 38h16M16 46h26" stroke="#eb6834" stroke-width="3" stroke-linecap="round"/>'
          '<path d="M44 20l6 4-6 4" fill="none" stroke="#1c2a4a" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/></svg>'),
    "R": ("Every rule the machine obeys, broken on purpose and repaired, or the honest reason it cannot be checked here.",
          '<svg class="ic" viewBox="0 0 64 64" aria-hidden="true"><path d="M32 6l22 8v16c0 14-9 24-22 28C19 54 10 44 10 30V14z" fill="none" stroke="#1baf7a" stroke-width="3" stroke-linejoin="round"/>'
          '<path d="M22 32l7 7 13-14" fill="none" stroke="#1baf7a" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round"/></svg>'),
    "C": ("A syndrome round and a plaquette, scheduled by hand under all the rules, with the heat paid for.",
          '<svg class="ic" viewBox="0 0 64 64" aria-hidden="true"><path d="M6 20h52M6 44h52" stroke="#4a3aa7" stroke-width="3" stroke-linecap="round"/>'
          '<circle cx="24" cy="20" r="4.5" fill="#4a3aa7"/><path d="M24 20v24" stroke="#4a3aa7" stroke-width="3"/>'
          '<circle cx="24" cy="44" r="8" fill="#fff" stroke="#4a3aa7" stroke-width="3"/><path d="M24 36v16M16 44h16" stroke="#4a3aa7" stroke-width="3"/>'
          '<rect x="42" y="12" width="14" height="16" rx="2" fill="#fff" stroke="#4a3aa7" stroke-width="3"/>'
          '<text x="49" y="24.5" font-size="11" font-weight="700" text-anchor="middle" fill="#4a3aa7" font-family="ui-sans-serif,system-ui,sans-serif">H</text></svg>'),
    "D": ("Let the compiler do it, then judge an architecture from measured numbers on the leaderboard's tasks.",
          '<svg class="ic" viewBox="0 0 64 64" aria-hidden="true"><path d="M10 56h44" stroke="#8a8985" stroke-width="3" stroke-linecap="round"/>'
          '<rect x="14" y="30" width="9" height="24" rx="2" fill="#2a78d6"/><rect x="28" y="18" width="9" height="36" rx="2" fill="#eb6834"/><rect x="42" y="38" width="9" height="16" rx="2" fill="#1baf7a"/>'
          '<path d="M12 14l14-6 12 8 16-8" fill="none" stroke="#1c2a4a" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/></svg>'),
}
PART_COLOR = {"A": "#2a78d6", "B": "#eb6834", "R": "#1baf7a", "C": "#4a3aa7", "D": "#1c2a4a"}


def lessons() -> tuple[list[dict], list[dict]]:
    """The course's parts and lessons, read out of `tutorial.js` (pure data).  A tree
    without the course (it ships on `docs/TUTORIAL_PLAN.md`'s schedule) builds a site that
    says so rather than none."""
    if not TUTORIAL_JS.exists():
        return [], []
    src = TUTORIAL_JS.read_text(encoding="utf-8")
    s = lambda x: x.replace("\\'", "'")
    # the studio's own parts only: `parts: [...]`, not the `continues` list that links on to
    # the Lean parts (those are drawn from qccd/site/book.py by progress.py, once)
    own = re.search(r"\n {2}parts: \[(.*?)\n {2}\]", src, re.S)
    parts = [{"id": a, "title": s(b)}
             for a, b in re.findall(r"\{ id: '([A-Z])', title: '((?:[^'\\]|\\.)*)'", own.group(1) if own else src)]
    less = [{"id": a, "part": b, "title": s(c)}
            for a, b, c in re.findall(r"\{ id: '([A-Z]\d+)', part: '([A-Z])', title: '((?:[^'\\]|\\.)*)'", src)]
    return parts, less


def learn_page(parts: list[dict], less: list[dict], docs: dict, ts: list[dict]) -> str:
    from . import progress
    body = ["<h1>Tutorial</h1>",
            "<p class=\"sub\">One path: the tutorial, then the reference, then a real design stepped "
            "instruction by instruction. Its first parts open the design tool on an exercise and check "
            "your work against the page's own verdicts; its later parts are the verified compiler, in "
            "Lean, run in this browser. Your progress is kept in this browser, and on your account when "
            "you are signed in. <a href=\"../studio.html#learn\">Open the tutorial</a>.</p>",
            "<h2>The tutorial</h2>"]
    if not parts:
        body.append('<p class="note">This build carries no tutorial: the lessons were not in the tree it was '
                    'built from.</p>')
    else:
        # one card per lesson -- the studio's parts and the Lean parts alike -- and the
        # reader's progress over them (qccd/site/progress.py)
        body.append(progress.course_section(parts, less, PART_ART, PART_COLOR))
    body.append("<h2>The reference</h2><div class=\"docs\">")
    body.append('<a class="doc" href="../physics/"><span class="tag">background</span><b>The physics, from one trapped ion to the noise model</b>'
                '<span>Traps, qubits, gates, transport, the control system, where the noise comes from and how this website simulates it.</span></a>')
    body.append('<a class="doc" href="../machine/"><span class="tag">the machine</span><b>The machine as a text: grammar, well-formedness, meaning</b>'
                '<span>What a machine document may say, which documents are machines, what is derived from one, and who reads which part: the language, the rules, the compiler, the evaluation.</span></a>')
    body.append('<a class="doc" href="../language/"><span class="tag">the language</span><b>Every statement, with a running example</b>'
                '<span>The syntax, what each statement does to the machine, what it costs, and the IR beneath it.</span></a>')
    body.append('<a class="doc" href="../rules/"><span class="tag">the rules</span><b>All 27 rules, each with a programme that passes and one that fails</b>'
                '<span>The verifier\'s own verdicts, runnable here.</span></a>')
    body.append('<a class="doc" href="../compilation/"><span class="tag">compilation</span><b>From QASM to hardware instructions, verified</b>'
                '<span>The pipeline on a Bell pair, then every basic gate compiled, mapped, witnessed and checked.</span></a>')
    body.append('<a class="doc" href="../evaluation/"><span class="tag">evaluation</span><b>Every metric, and the noisy circuit a run becomes</b>'
                '<span>Speed, heat, hardware and the logical error rate, each a term of a language; the noise model as text; a Goal 1 entry recomputed.</span></a>')
    for name in DOC_NAMES:
        body.append(f'<a class="doc" href="../docs/{name}/"><span class="tag">{DOC_TAGS[name]}</span>'
                    f'<b>{html.escape(docs[name]["title"])}</b><span>{DOC_BLURBS[name]}</span></a>')
    body.append("</div>")
    body.append("<h2>A real design</h2><p class=\"sub\">Every leaderboard entry is a worked example: the executing "
                "instruction is marked in the programme, the circuit statement it discharges beside it, and "
                "<code>#step=N</code> links any step. The fastest verified round of each task:</p><ul>")
    for t in (t for t in ts if t.get("rank_by") != "ler_per_round"):     # the round-time boards
        best = [r for r in t["rows"] if entry_ok(r) and proved(r) and round_ms(r) is not None]
        best.sort(key=round_ms)
        if best:
            b = best[0]
            body.append(f'<li><a href="../board/{t["id"]}/{b["page"]}#step=1">{html.escape(t["title"])}</a> on '
                        f'<b>{html.escape(short_name(b))}</b> '
                        f'<span style="color:#0b7a4b;font-weight:600">{round_ms(b):.2f} ms</span> '
                        f'<span style="color:var(--ink3)">&middot; {b.get("instructions")} instructions</span></li>')
    body.append("</ul>")
    return PAGE.format(title="Tutorial - QCCD studio", style=STYLE, extra_css=progress.LEARN_CSS, body="\n".join(body))
