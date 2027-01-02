"""The total-error leaderboards (qccd/hamsim/boards.py): a section for each class of Hamiltonians, a
leaderboard for each Hamiltonian, ranked by the total error, with the share of every source.  On made-up
numbers: the real ones are unpublished and never in the repository."""
from __future__ import annotations

import copy
import json
import re

import pytest

pytest.importorskip("numpy")

from qccd.hamsim import boards as bd, catalogue as cg
from qccd.site import hamsim as site


def _row(code, machine, one, half, **k):
    return {"code": code, "machine": machine, "page": f"m/{code}-{machine}.studio.html", "sites": 72, "spins": 72, "copies": 2,
            "block": {"code": 30, "ancilla": 20, "cooling": 40, "k": 6}, "blocks": [[24, 12], [24, 24]],
            "seconds": [100.0, 9000.0], "steps": [20, 80], "p_L": [{"v": 1.2e-7, "mark": "*", "how": "composed: scaled"}] * 2,
            "parts": [one, half], **k}


DATA = {"goal": 0.01, "max_ions": 6000, "classes": [
    {"id": "ising", "title": "Ising models", "about": "ZZ and a field.", "hamiltonians": [
        {"id": "ising-ring", "title": "Ising ring", "formula": "H", "params": ["<i>h</i> = <i>J</i>"], "rows": [
            _row("[[B]]", "machine 2", [2.0, .1, .5, .1], [.1, .01, .05, .01]),
            _row("[[A]]", "machine 1", [.006, .006, .026, .002], [.001, .003, .001, .0002]),
            *(_row(f"[[C{i}]]", "machine 1", [.1 * i, .1, .1, .1], None) for i in range(1, 10))]}]},
    {"id": "heisenberg", "title": "Heisenberg models", "about": "XX, YY and ZZ.", "hamiltonians": [
        {"id": "heis", "title": "Heisenberg ring", "formula": "H", "params": [], "rows": [_row("[[A]]", "machine 1", [.1, .1, .1, .1], [.01, .01, .01, .01])]}]}]}


@pytest.fixture(scope="module")
def body():
    return site.index_body(cg.catalogue(private=False), DATA)


def test_every_class_is_a_section_and_every_hamiltonian_a_leaderboard(body):
    for c in DATA["classes"]:
        at = body.index(f'<h2 id="{c["id"]}">')
        for h in c["hamiltonians"]:
            assert body.index(f'class="hs-inst hs-res" id="{h["id"]}"') > at
            assert f'<a href="#{h["id"]}">' in body
    assert body.count("<h2 ") == len(DATA["classes"])            # the published class joins the new one of its name


def test_rows_are_ranked_by_the_total_error(body):
    box = body[body.index('id="ising-ring"'):body.index('<h2 id="heisenberg"')]
    totals = [float(x) for x in re.findall(r'data-total-one="([\d.e-]+)"', box)]
    assert len(totals) == 11 and totals == sorted(totals)
    assert box.count("class=extra") == len(totals) - bd.TOP and "Show all 11" in box


def test_the_shares_add_to_a_hundred_and_every_source_is_named(body):
    for txt in re.findall(r'<div class="hs-pct">(.*?)</div>', body):
        assert sum(int(x) for x in re.findall(r"<b>(\d+)%</b>", txt)) == 100
    for s in bd.SOURCES:
        assert s[1] in body
    assert bd.percents([1, 1, 1, 0]) == [34, 33, 33, 0]


def test_the_goal_is_marked_only_where_it_is_met(body):
    box = body[body.index('id="ising-ring"'):body.index('<h2 id="heisenberg"')]
    assert box.count("meets the goal") == 1                      # [[A]] at the halved rates


def test_the_ions_and_the_logical_qubits_are_split_by_purpose(body):
    box = body[body.index('id="ising-ring"'):body.index('<h2 id="heisenberg"')]
    assert "216<small>144 + 72</small>" in box and "3,240<small>2,160 + 1,080</small>" in box
    assert "288<small>144 + 144</small>" in box                  # more Star blocks at the halved rates
    led = body[body.index('id="ions"'):body.index('<h2 id="ising"')]
    for row in re.findall(r"<tbody>(.*?)</tbody>", led)[0].split("</tr>")[:-1]:
        _, _, _, data, star, spins, inject, *ions, whole = [int(x.replace(",", "")) for x in re.findall(r"<td[^>]*>(?:<a[^>]*>)?(?:<b>)?([\d,]+|\D[^<]*)<", row.replace("Ising ring", "0").replace("Heisenberg ring", "0"))]
        assert sum(ions) == whole == (data + star) * 90 and spins + inject == (data + star) * 6


def test_every_row_opens_a_design_page(body):
    links = re.findall(r'<td class="hs-name"><a href="([^"]+)"', body)
    assert len(links) >= 12 and all(x.endswith(".studio.html") for x in links)


def test_every_control_is_declared(body):
    used = set(re.findall(r'data-hint="([\w:-]+)"', body))
    assert set(bd.HINTS) <= used <= set(bd.HINTS) | set(site.HINTS)


@pytest.mark.parametrize("breakage, why", [(lambda r: r.pop("page"), "no design page"), (lambda r: r["blocks"][0].__setitem__(1, 43), "needs 6030 ions"),
                                           (lambda r: r.update(spins=71), "144 logical qubits hold 2 copies of 71 spins"),
                                           (lambda r: r["parts"][0].pop(), "the sources of error")])
def test_data_that_breaks_a_rule_is_refused(tmp_path, breakage, why):
    d = copy.deepcopy(DATA)
    breakage(d["classes"][0]["hamiltonians"][0]["rows"][0])
    (tmp_path / "b.json").write_text(json.dumps(d), encoding="utf-8")
    with pytest.raises(ValueError, match=why):
        bd.load(tmp_path / "b.json")


def test_the_public_index_has_no_total_error_board():
    assert "hs-res" not in site.index_body(cg.catalogue(private=False))


def test_the_ion_table_shows_the_design_analyzed_in_full():
    """A tagged row is the one the ion table lists, although another co-design ranks above it; a caution stands under the summary."""
    d = copy.deepcopy(DATA)
    h = bd.hamiltonians(d)[0]
    last = max((r for r in h["rows"] if bd.total(r, 0) is not None), key=lambda r: bd.total(r, 0))
    last["tag"] = "searched"
    assert bd.studied(h) is last
    assert "cannot be ranked" in bd.intro(d | {"caution": "Two codes cannot be ranked yet."})
