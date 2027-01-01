"""QEC: the boards and their entries, Goal 1 and Goal 3.

These pages are for signed-in readers.  The web server guards the index, the QEC Memory page, the
studies, each board's ranking, the compiler benchmark and the noise model, and answers a visitor
with the sign-in page (qccd/site/access.py, qccd/site/deploy/nginx-access.conf).
"""

from __future__ import annotations

import json
from concurrent.futures import Future
from typing import Mapping

from ...qec import reproduce as repro
from .. import entry, goal3, goal3_ladder, goal3_tasks, leaderboard, qec_cycle
from .. import boards as lb
from ..build import BOARD_SKIN, FOOTER_BLOCK, PAGE, ROOT, STYLE, board_index, memory_index, public_paths

#: every entry's page, {(board, entry): the page to come}
Drawn = Mapping[tuple[str, str], Future]


def build(site) -> None:
    indexes(site)
    site.put("board/compiler/index.html", lb.compiler_page(PAGE, STYLE), 2, "board")
    site.put("board/noise/index.html", lb.noise_page(PAGE, STYLE), 2, "board")
    boards = [t for t in site.tasks if (t["seed_dir"] / "index.html").exists()]
    with entry.drawing(boards) as drawn:
        for t in boards:
            restricted_board(site, t, drawn)
            public_board(site, t, drawn)
    for t in site.tasks:
        if t not in boards:
            print(f"  {t['id']:12s} no results under {t['seed_dir']}")
    goal_1(site)
    goal_3(site)


def indexes(site) -> None:
    site.put("board/index.html", board_index(site.tasks), 1, "board")
    site.put(f"board/{lb.MEMORY_DIR}index.html", memory_index(site.tasks), 2, "board")


def _json(rows) -> str:
    """Rows as published: where one names a file on the machine that built it, the published copy
    names the file and not the path."""
    return json.dumps(public_paths(rows), indent=1, default=str) + "\n"


def _entry(site, t: dict, row: dict, folder: str, active: str, drawn: Drawn) -> bool:
    """An entry's page (`qccd/site/entry.py`).  It IS a circuit: it gets the classical layer and
    the cycle panel too, so the half of the machine that reads the ions is visible there as well."""
    if row.get("status") != "ok" or not row.get("page"):
        return False
    site.put(f"{folder}/{row['page']}", drawn[t["id"], row["key"]].result(), 2, active,
             app=True, extra=qec_cycle.studio_block())
    return True


def restricted_board(site, t: dict, drawn: Drawn) -> None:
    """A board with unpublished entries, whole, under the area its permission guards."""
    src = t["seed_dir"]
    for perm in t["restricted"]:
        folder = f"{perm}/{t['id']}"
        site.put(f"{folder}/index.html", lb.declare_board_controls((src / "index.html").read_text(encoding="utf-8")),
                 2, perm, extra=FOOTER_BLOCK + BOARD_SKIN)
        site.write(f"{folder}/manifest.json", _json(t["all_rows"]))
        for r in t["all_rows"]:
            _entry(site, t, r, folder, perm, drawn)
        repro.write_board(t, t["all_rows"], site.out / folder, log=print)


def public_board(site, t: dict, drawn: Drawn) -> None:
    """The board without its unpublished entries: its chart, its rows, its entries and their zips."""
    src, folder = t["seed_dir"], f"board/{t['id']}"
    index = src / ("index.public.html" if t["restricted"] else "index.html")
    # the chart's controls are declared as the page is copied, and the official leaderboard's
    # entries join its chart, live
    site.put(f"{folder}/index.html",
             lb.declare_board_controls(leaderboard.with_submissions(index.read_text(encoding="utf-8"), t["id"], t["title"])),
             2, "board", extra=FOOTER_BLOCK + BOARD_SKIN)
    # only the listed designs; the seed directory keeps the full record, disqualified rows included
    site.write(f"{folder}/manifest.json", _json(t["rows"]))
    if (src / "rows.json").exists():
        listed = {r["key"] for r in t["rows"]}
        raw = json.loads((src / "rows.json").read_text(encoding="utf-8"))
        site.write(f"{folder}/rows.json",
                   _json([r for r in raw if not isinstance(r, dict) or r.get("key") is None or r["key"] in listed]))
    # the disqualified designs' pages too: the task page links each from its list
    rows = t["rows"] + t["disqualified"]
    for r in rows:
        if _entry(site, t, r, folder, "board", drawn) and r.get("gif") and (src.parent / r["gif"]).exists():
            site.write(f"board/{r['gif']}", (src.parent / r["gif"]).read_bytes())
    # "Download and reproduce": every compiled entry's zip beside its page, built here from the
    # entry's tracked files (qccd/qec/reproduce.py).  An entry without one is named: its page's
    # button would lead nowhere.
    zips = repro.write_board(t, rows, site.out / folder, log=print)
    lost = sorted(set(zips["missing"]) | set(zips["failed"]))
    print(f"  {t['id']:12s} {sum(r.get('status') == 'ok' for r in t['rows']):3d} entries from {src.relative_to(ROOT)}"
          f", {zips['built']} reproduce zips ({zips['bytes'] / 1e6:.1f} MB)"
          + (f"; NO ZIP for {', '.join(lost)}" if lost else ""))


def goal_1(site) -> None:
    """Every implementation under 200 ions on one ranking, every code's official entries together,
    drawn in a memory board's chart."""
    goal = leaderboard.goal_info("goal1") or {}
    seeds = {t["id"]: t["seed_dir"] / "index.html" for t in site.tasks}
    chart = next((seeds[task] for task, _, _ in goal.get("boards", []) if task in seeds and seeds[task].exists()), None)
    page = leaderboard.goal_page(chart.read_text(encoding="utf-8"), "goal1") if chart else None
    if page:
        site.put("board/goal1/index.html", lb.declare_board_controls(page), 2, "board", extra=FOOTER_BLOCK + BOARD_SKIN)
        print(f"  goal1        {len(goal['boards'])} board(s): {', '.join(t for t, _, _ in goal['boards'])}")


def goal_3(site) -> None:
    """Per fixed code, every architecture family; every case's noise ladder, which the page fetches
    when a reader asks for it; and the newest campaign's cases as tasks (docs/goal3-tasks.md)."""
    page = goal3.page(PAGE, STYLE)
    if not page:
        return
    site.put("board/goal3/index.html", page, 2, "board")
    print("  goal3        the reference sweep and the official entries, code by code")
    files = goal3_ladder.write_files(site.out / "board" / "goal3", goal3.codes())
    print(f"  goal3 ladder {len(files)} file(s): every case's noise ladder, and the ladder campaign's index")
    site.put("board/goal3/tasks/index.html", goal3_tasks.page(PAGE, STYLE), 3, "board")
    print("  goal3 tasks  the campaign's cases: claim a shard, submit a result, every record")
