"""The chart page of a board: one plot on which every design is a dot, ranked by the measure the
reader picks.

`Rank by` chooses the measure; the dots stand best to worst from left to right, or against a second
measure.  Colour is the design's family, a hollow dot is a design that cannot be built, and a design
the compiler refused stands as a cross in a column of its own, because "no result" is a result.  A
click opens the design's numbers, its claim and the steps to check it on.  A design that breaks a rule
or needs more hardware than its task allows is not ranked: it is listed below the chart with the
reason.

    render(rows, board)    the page, from a board's rows (its manifest.json) and its words and
                           measures (`qccd/site/board_texts.py`)

The page itself is qccd/site/chart/: chart.html, chart.css and chart.js.
"""
from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Mapping

from ..qec import reproduce as repro

__all__ = ["Board", "ranked", "render"]

SRC = Path(__file__).parent / "chart"
#: the colours of families that are not on every board: a page names one only where it has such a design
FAMILY_COLOURS = {"conveyor sandwich": "#b5357f"}


@dataclass(frozen=True)
class Board:
    """What a board's chart page says about itself, and what it measures beyond what every board has."""
    title: str
    subtitle: str
    intro: str = ""                                     # HTML between the subtitle and the controls
    rank_by: str = "T_jones"                            # the measure the chart opens on
    metrics: str = ""                                   # measures offered before the others: lines of chart.js's METRICS
    columns: tuple[str, ...] = ("T_jones",)             # the table's first columns
    names: Mapping[str, str] = field(default_factory=dict)   # a dot's name, where the rows carry none
    budget: Mapping | None = None                       # the release's sampling budget, which a decoder's label names
    empty: str = "Click a dot to see the design's numbers, its claim, and the steps to check it on."


def ranked(row: Mapping) -> bool:
    """Is the design on the chart?  One that breaks a rule or is over its task's budget is not."""
    return not (row.get("rules_failed") or row.get("over_budget"))


def render(rows: Iterable[Mapping], board: Board) -> str:
    shown = [r for r in rows if r.get("status") == "ok"]
    families = {r.get("family") for r in shown}
    script = _fill("chart.js", {
        "DATA": json.dumps([_dot(r, board) for r in shown if ranked(r)], separators=(",", ":")).replace("</", "<\\/"),
        "METRICS": board.metrics,
        "FAMILIES": "".join(f"'{f}':'{c}'," for f, c in FAMILY_COLOURS.items() if f in families),
        "RANK_BY": board.rank_by,
        "COLUMNS": ",".join(f"'{c}'" for c in board.columns)})
    return _fill("chart.html", {
        "TITLE": board.title, "SUBTITLE": board.subtitle, "EMPTY": board.empty,
        "INTRO": f'<div class="intro">{board.intro}</div>\n' if board.intro else "",
        "DISQUALIFIED": _disqualified([r for r in shown if not ranked(r)]),
        "CSS": (SRC / "chart.css").read_text(encoding="utf-8"), "JS": script})


def _fill(name: str, values: Mapping[str, str]) -> str:
    return re.sub(r"__([A-Z_]+)__", lambda m: values[m.group(1)], (SRC / name).read_text(encoding="utf-8"))


def _dot(r: Mapping, board: Board) -> dict:
    """What the chart needs to know of a design."""
    n = r.get("numbers") or {}
    return {
        "key": r["key"], "title": r["title"], "family": r["family"], "short": r.get("short") or board.names.get(r["key"], r["title"]),
        "answer": bool(r.get("answer")), "page": r.get("page"), "gif": r.get("gif"),
        "claim": r.get("claim", ""), "refusal": r.get("refusal"),
        "compiled": bool(r.get("prefix")),
        "rules_failed": r.get("rules_failed") or [],
        "rules_passed": r.get("rules_passed"),
        "instructions": r.get("instructions"),
        "sites": r.get("sites"), "junctions": r.get("junctions"), "loops": r.get("loops"),
        "numbers": {k: v for k, v in n.items() if k not in ("batch_sizes", "drc")},
        "drc": sum((n.get("drc") or {}).values()) if n.get("drc") else None,
        "marks": [{"step": m["step"], "label": m["label"], "kind": m["kind"]} for m in (r.get("marks") or [])],
        # the row's "Download and reproduce", and, where its number is a logical error rate, the decoder behind it
        **({"zip": r["reproduce"]["href"], "zipname": r["reproduce"]["name"]} if r.get("reproduce") else {}),
        **({"decoder": repro.decoder_label(r["ler"], board.budget or {})} if r.get("ler") else {}),
    }


def _disqualified(rows: list[Mapping]) -> str:
    """The designs that are not ranked, each with the rules it breaks (linked to the Rules page) and
    a way into its programme, where every violation is shown on its step."""
    if not rows:
        return ""

    def broken(r):
        rules = " ".join(f'<a href="../../rules/#{html.escape(x)}">{html.escape(x)}</a>'
                         for x in r.get("rules_failed") or [])
        # the task's hardware budget is not a rule of the programme: it is the grader's refusal of the
        # device (DEVICE.OVER_BUDGET), said as the grader says it
        budget = "; ".join(f"over budget: {html.escape(x)}" for x in r.get("over_budget") or [])
        return " ".join(x for x in (rules, budget) if x)

    def r10(r):
        v = (r.get("numbers") or {}).get("r10")
        return "passed" if v is True else "FAILED" if v is False else "not run"

    trs = "".join(
        f'<tr><td><a href="{html.escape(r["page"])}">{html.escape(r["title"])}</a>'
        f'<div class="dqc">{html.escape(r.get("claim") or "")}</div></td>'
        f'<td>{html.escape(r.get("family") or "")}</td><td class="dqr">{broken(r)}</td>'
        f'<td>{r10(r)}</td></tr>'
        for r in sorted(rows, key=lambda r: r["key"]))
    n = len(rows)
    return ('<section class="dq" id="disqualified"><h2>Disqualified &mdash; not ranked</h2>'
            f'<p class="sub">{n} design{"s" if n != 1 else ""} ran the same circuit but '
            f'break{"s" if n == 1 else ""} at least one rule or need{"s" if n == 1 else ""} more hardware than the task '
            f'allows, so {"it is" if n == 1 else "they are"} not ranked above. Each is listed with '
            'what it breaks; open one to see every violation on its step in the design '
            'tool.</p><div class="dqw"><table class="tbl dqt"><tr><th>design</th><th>family</th>'
            '<th>breaks</th><th>R10</th></tr>' + trs + '</table></div></section>')
