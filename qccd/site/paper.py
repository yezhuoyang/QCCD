"""The paper behind the QEC Memory pages, and where each of its results is on the website.

One table, `MAP`: a section, figure or table of the paper, what it shows, and the pages of this
website that hold it.  The QEC Memory page prints it under the study's title
(`qccd/site/boards.py`), and the study's own page (`qccd/site/goal3.py`) takes its section
headings' references from `REF`, so the two cannot name different places.

The numbers are the draft's (`DRAFT`): when the paper's numbering moves, change them here.
Every path is from the site's root; a path under `board/goal3/` is a members' page, as the index the
map is printed on is (`qccd/site/access.py`).
"""

from __future__ import annotations

import html

__all__ = ["TITLE", "SHORT", "DRAFT", "QUESTIONS", "REF", "MAP", "map_table", "CSS"]

TITLE = "Co-Designing Fault-Tolerant QCCD Quantum Memories under Realistic Noise and Shuttling"
SHORT = "QCCDStudio"
DRAFT = "the draft of December 2026"
REPO = "https://github.com/yezhuoyang/QCCD/blob/compiler/"

#: the paper's two research questions, each with the section of the study's page that answers it
QUESTIONS = (
    ("RQ1", "For a fixed QEC memory circuit, which QCCD architecture gives the shortest time per syndrome "
            "round, and which gives the lowest logical error rate?", "results"),
    ("RQ2", "How does accounting for the timing and noise of individual shuttling operations change which "
            "QCCD design we would choose?", "gap"),
)

G3 = "board/goal3/"

#: the study page's sections (their ids), each with the part of the paper it holds
REF = {
    "breakeven": "",
    "results": "Paper §III-D · Fig. 4, Table III",
    "gap": "Paper §III-D · Tables IV and V",
    "speed": "",
    "model": "Paper §III-B · Table I, Fig. 3, App. B",
    "methods": "Paper §III-A, §III-C · Fig. 2, Table II, App. A and C",
    "reproduce": "Paper App. D and E",
    "contribute": "",
}

#: (in the paper, what it shows, ((link text, path from the site's root, or a full URL), ...))
MAP = (
    ("§I", "The two research questions",
     (("RQ1: time and logical error rate, code by code", G3 + "#results"),
      ("RQ2: what a uniform noise model misses", G3 + "#gap"))),
    ("§II · Fig. 1", "The framework and its workflow: design a machine, compile, check the rules, evaluate",
     (("Design Studio", "studio.html#design"), ("Compilation", "compilation/"), ("Rules", "rules/"),
      ("Evaluation", "evaluation/"), ("Tutorial", "learn/"))),
    ("§III-A · Fig. 2", "The benchmarked architectures: C2LR, WISE, Cyclone, Helios, Conveyor and the baseline Grid",
     (("The six families and what is swept", G3 + "#architectures"),
      ("Any point of the charts opens its machine, animated", G3 + "#charts"),
      ("Each architecture's own paper, reproduced", "reproduce/"))),
    ("§III-B · Table I", "Timing and noise parameters of the Helios-based error model",
     (("The error model, factor by factor", G3 + "#model"), ("Every cost term, with what is charged", G3 + "#g3-costs"),
      ("The noise model, channel by channel", "board/noise/"), ("Physics", "physics/"))),
    ("§III-B · Fig. 3, Eqs. 1 and 2", "How errors are assigned along a compiled schedule; idle dephasing; "
                                     "the heated two-qubit gate",
     (("A point's page, Noise view: the stim circuit block by block", G3 + "#charts"),
      ("Evaluation: the noisy circuit a run becomes", "evaluation/"))),
    ("§III-C · Table II", "The eight QEC codes and their memory experiments",
     (("One tab a code, with its circuit's size and decoder", G3 + "#results"),
      ("The codes and their sources (repository)", REPO + "goals/goal3/CODES.md"))),
    ("§III-C · Eq. 3", "The compilation pipeline, decoding and the logical error rate per round",
     (("Compilation", "compilation/"), ("Decoders, rules and failed sizes", G3 + "#methods"))),
    ("§III-D · Fig. 4", "Logical error rate per round against time per round, every code and architecture",
     (("The two charts, one code a tab", G3 + "#charts"),)),
    ("§III-D · Table III", "Best time per round and best logical error rate for each code",
     (("Each family's best, with its files", G3 + "#best"),)),
    ("§III-D · Table IV", "The full model against a uniform noise model",
     (("The size of the gap, every code", G3 + "#gap-size"),)),
    ("§III-D · Table V", "The gap attributed factor by factor; transport costs time, not heat",
     (("Where the gap comes from", G3 + "#gap-origin"), ("Every code, one factor at a time", G3 + "#gap-code"),
      ("The shuttling speed, every code and architecture", G3 + "#speed"),
      ("The charts under the full model, or with one factor off", G3 + "#noise"))),
    ("§IV", "Agent-assisted design review",
     (("Agentic Design", "agentic/"), ("Debug", "debug/"))),
    ("App. A", "Ion placement and routing",
     (("Compilation", "compilation/"),)),
    ("App. B", "Derivation of the error model",
     (("Every cost term, with what is charged", G3 + "#g3-costs"), ("The noise model, channel by channel", "board/noise/"))),
    ("App. C · Table VI", "Syndrome-extraction circuits",
     (("Each point's kit holds its circuit (circuit.qasm)", G3 + "#every-point"),
      ("The codes and their sources (repository)", REPO + "goals/goal3/CODES.md"))),
    ("App. D", "Simulation and decoding: shots, logical errors, decoders",
     (("Reproduce a point, and the precision standard", G3 + "#reproduce"), ("Tasks: sample a case", G3 + "tasks/"))),
    ("App. E", "Extended results: every size of every family",
     (("Every point, with its numbers and files", G3 + "#every-point"), ("The sizes that failed, and why", G3 + "#failed"))),
    ("Supplementary", "The interface, the tutorial, the animations and the configuration files",
     (("Design Studio", "studio.html#design"), ("Tutorial", "learn/"),
      ("Any point's page (animation) and kit (files)", G3 + "#every-point"))),
)

CSS = """
table.pm{width:100%;border-collapse:collapse;margin:8px 0 2px;font:13.5px/1.45 var(--sans)}
table.pm th{text-align:left;font-size:11px;letter-spacing:.06em;text-transform:uppercase;color:var(--ink2,#56545e);
 padding:4px 10px 6px 0;border-bottom:1px solid var(--line,#e4e2db);font-weight:600}
table.pm td{padding:7px 10px 7px 0;border-bottom:1px solid var(--grid,#efeee9);vertical-align:top;color:var(--ink,#15141a)}
table.pm td.pm-ref{white-space:nowrap;font-weight:600;color:var(--head,#1a2540);width:18%}
table.pm td.pm-what{width:36%}
table.pm td.pm-at a{display:inline-block;margin:0 14px 2px 0;white-space:nowrap;text-decoration:none;font-weight:600}
table.pm td.pm-at a:hover{text-decoration:underline}
@media (max-width:760px){table.pm td.pm-ref{white-space:normal} table.pm td.pm-at a{white-space:normal}}
"""


def map_table(root: str) -> str:
    """`MAP` as a table: in the paper, what it shows, on this website.  `root` is the path from the
    page that prints it to the site's root ("../" from board/)."""
    rows = []
    for ref, what, at in MAP:
        links = "".join(f'<a href="{html.escape(u if u.startswith("http") else root + u)}">{html.escape(t)} &rarr;</a>'
                        for t, u in at)
        rows.append(f'<tr><td class="pm-ref">{html.escape(ref)}</td><td class="pm-what">{html.escape(what)}</td>'
                    f'<td class="pm-at">{links}</td></tr>')
    return ('<div class="tw"><table class="pm"><thead><tr><th>In the paper</th><th>What it shows</th>'
            '<th>On this website</th></tr></thead><tbody>' + "".join(rows) + "</tbody></table></div>")
