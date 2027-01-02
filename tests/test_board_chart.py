"""A board's chart page is drawn from the board's rows, and says nothing they do not
(`qccd/site/chartpage.py`, `qccd/site/board_texts.py`)."""

from __future__ import annotations

import json
import re

import pytest

from qccd.site import board_texts, chartpage
from qccd.site.boardrows import tasks

BOARDS = {t["id"]: t for t in tasks() if t["all_rows"]}


def _chart(board: str, rows: list[dict] | None = None) -> str:
    t = BOARDS[board]
    rows = t["all_rows"] if rows is None else rows
    return chartpage.render(rows, board_texts.about(t, rows))


def _dots(page: str) -> list[dict]:
    return json.loads(re.search(r"var DATA = (\[.*?\]);\n", page, re.S).group(1))


@pytest.mark.parametrize("board", sorted(BOARDS))
def test_every_entry_is_a_dot_or_is_listed_with_what_it_breaks(board):
    page, rows = _chart(board), BOARDS[board]["all_rows"]
    out = [r for r in rows if not chartpage.ranked(r)]
    assert [d["key"] for d in _dots(page)] == [r["key"] for r in rows if chartpage.ranked(r)]
    assert ('id="disqualified"' in page) == bool(out)
    for r in out:
        listed = page.split('id="disqualified"')[1]
        assert r["page"] in listed and all(f'rules/#{x}"' in listed for x in r["rules_failed"])
    assert not re.search(r"__[A-Z_]+__", page), "a placeholder was left in the page"


def test_a_memory_board_opens_on_its_logical_error_rate_and_names_its_own_clock():
    page = _chart("surface3xz_mem")
    assert ": 'ler_round_1e4'; xsel.value" in page and "{k:'T_quantinuum'" in page
    assert all(d["decoder"].startswith("Minimum-weight perfect matching") for d in _dots(page) if "zip" in d)
    assert ": 'T_jones'; xsel.value" in _chart("steane") and "ler_round_1e4" not in _chart("steane")


def test_the_swap_or_stay_boards_name_the_router_that_compiled_them():
    assert "compiled by the baseline C2LR router" in _chart("c2lr_rep5_mem_basr")
    assert "compiled by the reference compiler" in _chart("rep5_mem")


def test_an_order_that_means_nothing_is_called_so():
    """A few logical errors in all: the page says that the ranking is not significant."""
    rows = [r for r in BOARDS["surface3_mem"]["rows"] if r.get("ler")]
    said = "the order among them is not significant"
    assert said not in _chart("surface3_mem", rows)
    assert said in _chart("surface3_mem", [{**r, "ler": {**r["ler"], "errors": 3}} for r in rows])


def test_the_144_qubit_boards_account_is_read_off_its_rows():
    """What compiled, what is ranked and what does not compile yet: the counts follow the rows."""
    t = BOARDS["bb144"]
    page = _chart("bb144", t["rows"] + t["disqualified"])
    ranked = [r for r in t["rows"] if r.get("prefix")]
    refused = [r for r in t["rows"] if not r.get("prefix")]
    assert f"<b>What is ranked.</b> {len(ranked)} designs" in page and refused
    for r in refused:
        assert board_texts.BB144_NAMES[r["key"]] in page.split("What does not compile yet.")[1]
    fewer = _chart("bb144", ranked[1:])
    assert f"<b>What is ranked.</b> {len(ranked) - 1} designs" in fewer and "What does not compile yet." not in fewer
