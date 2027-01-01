"""The landing page: one sentence, a tile for each part of the site, and a design that plays."""

from __future__ import annotations

import html
from pathlib import Path

from .. import project
from . import videos
from .boardrows import proved, round_ms
from .shell import FOOTER_BLOCK

HERE = Path(__file__).resolve().parent

PARTS = (("learn", "Tutorial", "learn/", "the course, the reference docs, and worked examples"),
         ("design", "Design Studio", "studio.html#design", "build a machine and program it, in the browser"),
         ("research", "Research", "research/", "how a fault-tolerant QCCD computer is laid out and what it is for: "
                                               "breaking public-key cryptography, simulating Hamiltonians and computing "
                                               "across linked machines, each co-designed down to the ions"),
         ("board", "QEC", "board/", "QEC codes, machines and compilers, co-designed: the codes, the studies of memories "
                                    "and the open benchmarks, ranked by speed and logical error rate"),
         ("architecture", "Architecture Design", "architecture/", "a fault-tolerant QCCD computer at scale: what it is built "
                                                           "from, what its designer decides, how a design is judged"),
         ("discuss", "Discuss", "discuss/", "questions, designs, rules and bugs: threads with equations, figures and "
                                            "designs that play"))

#: The running example on the landing: one seed entry, embedded as the page it is, in
#: embed mode (the page's own #embed) so only its stage and transport show.
EXAMPLE = {"task": "five_qubit", "device": "ring24_8_j",
           "what": "The five-qubit code's syndrome round on a 24-site ring with 8 docks and junction corners"}


def landing(ts: list[dict]) -> str:
    n_all = sum(len(t["rows"]) for t in ts)
    n = sum(1 for t in ts for r in t["rows"] if r.get("status") == "ok" and round_ms(r) is not None)
    # the page is every visitor's: it has no tile for a part that is for members (their bar has its link)
    from . import access
    tiles = "".join(
        f'<a class="tile" href="{u}"><b>{label}</b><span>{blurb}</span></a>'
        for key, label, u, blurb in PARTS if access.guard_of(u) is None)
    # the running example: the clip of one seed entry, captioned from that entry's own row
    ex = EXAMPLE
    task = next((t for t in ts if t["id"] == ex["task"]), None)
    row = next((r for r in (task["rows"] if task else []) if ex["device"] in r["key"]), None)
    if row:
        n_ins = row.get("instructions")
        cap = (f'{ex["what"]}: {n_ins} instructions, {round_ms(row):.1f} ms on the leaderboard\'s clock, '
               f'every rule holds{" and R10 holds, by the proved checker and the tableau" if proved(row) else ""}. '
               f'Step through it &rarr;')
        page = f'board/{task["id"]}/{row["page"]}'
        url = page + "#embed&play&step=2"
    else:
        cap, url, page = ex["what"], "board/", "board/"
    return ((HERE / "landing.html").read_text(encoding="utf-8")
            .replace("__TILES__", tiles).replace("__N__", f"{n_all} designs on {len(ts)} tasks, {n} run their round")
            .replace("__EXAMPLE_PAGE__", page + "#step=2").replace("__EXAMPLE_URL__", url)
            .replace("__EXAMPLE_CAPTION__", cap).replace("__EXAMPLE_ALT__", html.escape(ex["what"]))
            .replace("__VIDEO__", videos.home_block()).replace("__VIDEO_CSS__", videos.CSS + videos.HOME_CSS)
            .replace("__VIDEO_JS__", videos.JS).replace("__FOOTER__", FOOTER_BLOCK)
            .replace("__REPOSITORY__", project.REPOSITORY))
