"""The leaderboard's design pages are drawn by the website, and by nothing else (`qccd/site/entry.py`).

Until 2027 a page was written once by a board's script, committed, and copied by the website.  A page
stayed as it was while the Studio moved on: eleven of sixty-nine could not open their editor
(2026-09-17), and the stim circuit behind every logical error rate was lost from all of them
(2026-12-26).  Now the repository keeps a design's machine, programme and measured row, and a page
is refused when they do not agree.  A board's chart is drawn from the same rows
(`qccd/site/chartpage.py`).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from concurrent.futures import Future

import pytest

from qccd.repo_paths import REPO
from qccd.site import entry
from qccd.site.boardrows import entry_ok, proved, tasks
from qccd.viz import linked

BOARDS = {t["id"]: t for t in tasks() if t["all_rows"]}


def _row(board: str, key: str) -> dict:
    return next(r for r in BOARDS[board]["all_rows"] if r["key"] == key)


def _shortest(board: str) -> dict:
    return min((r for r in BOARDS[board]["all_rows"] if r.get("prefix") and r.get("status") == "ok"
                and not r["rules_failed"]), key=lambda r: r["instructions"])


def test_an_entry_is_drawn_from_its_row_its_machine_and_its_programme():
    row = _shortest("steane")
    data = json.loads(linked.read(entry.draw(BOARDS["steane"], row)).blob)
    assert data["headline"] == row["title"] and data["lede"].startswith(row["claim"])
    assert f"{row['instructions']} instructions against" in data["lede"] and "rules all pass" in data["lede"]
    assert data["reproduce"]["href"] == f"reproduce/{row['key']}.zip"


def test_a_row_that_its_programme_does_not_bear_out_is_refused():
    row = _shortest("steane")
    with pytest.raises(ValueError, match=rf"{row['key']}: the rules it breaks.*measure the entry again"):
        entry.draw(BOARDS["steane"], {**row, "rules_failed": ["R4"]})
    faster = {**row["numbers"], "T_jones": row["numbers"]["T_jones"] / 2}
    with pytest.raises(ValueError, match="its running time in ms"):
        entry.draw(BOARDS["steane"], {**row, "numbers": faster})


def test_a_ranked_programme_keeps_the_order_inside_its_chains():
    """Eight programmes of the [[144,12,12]] board were made again on 2026-12-03 so that they do, and a
    redraw of the board from an older build folder brought the old ones back two weeks later."""
    broken = next(r for r in BOARDS["steane"]["all_rows"] if r["key"] == "04_torus4x4")
    assert broken["rules_failed"]                                          # listed apart, never ranked
    with pytest.raises(ValueError, match=r"ranked, and its programme takes q\d+ out of the inside of its chain \(R42"):
        entry.draw(BOARDS["steane"], {**broken, "rules_failed": []})


def test_a_compiled_entry_is_recorded_with_the_proved_checkers_verdict():
    """A run that does not find the Lean checker records "R10 partial", and the page then says so
    for good: the eleven programmes of the [[144,12,12]] board did, though all of them pass."""
    without = [f"{board}/{r['key']}" for board, t in BOARDS.items() for r in t["all_rows"]
               if r.get("prefix") and entry_ok(r) and not proved(r)]
    assert not without, f"measure these again where `qccd toolchain status` finds qcheck: {without}"


@pytest.mark.extras
def test_a_memory_entry_shows_the_stim_circuit_its_rate_was_sampled_from():
    row = _shortest("rep5_mem")
    page = entry.draw(BOARDS["rep5_mem"], row)
    assert "DETECTOR" in page and "../noise/" in page and "../../evaluation/" in page
    line = next(k for k, v in row["budget"].items() if v)
    with pytest.raises(ValueError, match="the error budget"):
        entry.draw(BOARDS["rep5_mem"], {**row, "budget": {**row["budget"], line: row["budget"][line] * 1.01}})


def test_a_page_refused_stops_the_build(monkeypatch):
    """The error reaches the builder, and the pages not yet begun are given up."""
    calls = []

    class Pool:
        def __init__(self, n): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def shutdown(self, **kw): calls.append(kw)

        def submit(self, fn, task, row):
            done = Future()
            done.set_exception(ValueError(row["key"]))
            return done
    monkeypatch.setattr(entry, "ProcessPoolExecutor", Pool)
    rows = [{"key": "short", "status": "ok", "page": "a.html", "instructions": 1, "sites": 1},
            {"key": "long", "status": "ok", "page": "b.html", "instructions": 9, "sites": 9},
            {"key": "none", "status": "missing x"}]
    with pytest.raises(ValueError, match="long"), entry.drawing([{"id": "toy", "all_rows": rows}]) as drawn:
        assert list(drawn) == [("toy", "long"), ("toy", "short")]                 # the longest is begun first
        drawn["toy", "long"].result()
    assert calls == [{"wait": False, "cancel_futures": True}]


@pytest.mark.skipif(not (shutil.which("git") and (REPO / ".git").exists()), reason="not a git checkout")
def test_every_entry_can_be_drawn_from_this_repository_alone():
    """Its files are committed, and no drawn page is."""
    kept = set(subprocess.run(["git", "-C", str(REPO), "ls-files"], capture_output=True, text=True).stdout.splitlines())
    lost, drawn = [], []
    for t in BOARDS.values():
        for r in t["all_rows"]:
            if r.get("status") != "ok" or not r.get("page"):
                continue
            files = [r["arch"]]
            if r.get("prefix"):
                files += [r["prefix"] + ".cooled.tsir.json", r["prefix"] + ".qcert.json", r.get("qasm") or r["prefix"] + ".qasm"]
            lost += [f"{t['id']}/{r['key']}: {f}" for f in files if f not in kept]
        folder = t["seed_dir"].relative_to(REPO).as_posix()
        drawn += [f for f in kept if re.fullmatch(re.escape(folder) + r"/[^/]+\.html", f)]
    assert sum(len(t["all_rows"]) for t in BOARDS.values()) >= 140
    assert not lost, lost
    assert not drawn, drawn
