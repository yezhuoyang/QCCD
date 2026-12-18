"""qccd-physics@8: the paper's composition rules as Ke Sun's comparison of the draft with qccd-noise@8 reads
them (2026-12-17).

* No background heat while an ion is transported: a split, merge, swap or junction crossing carries exactly
  the table's heat (App. B).  The replay accrues the background on every ion over every step, so each such
  row is priced net of the background over its own time; a linear shuttle's heat IS the background,
  kappa_lin d, so a rail adds none of its own.
* A junction crossing adds its 1 us to the rails' time (the table), rather than overlapping them.
* A C2LR swap-or-stay costs the same whether the crystal swaps or stays (Sec. Architectures).

Each test states one of these on the priced machine every Goal 3 family gets (`qccd.arch.paper`).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from qccd.arch import Architecture, paper

ROOT = Path(__file__).resolve().parent.parent
PHYS = ROOT / "qccd" / "workspace" / "physics"
FAMILIES = {"C2LR": {"a": 4, "b": 4}, "Grid": {"a": 4, "b": 4}, "WISE": {"h": 3, "cx": 3, "cy": 3},
            "Cyclone": {"x": 8, "n": 3}, "Helios": {}, "Conveyor": {"traps": 10, "loops": 1, "capacity": 2}}


def _doc(n: int) -> dict:
    return json.loads((PHYS / f"qccd-physics@{n}.json").read_text(encoding="utf-8"))


def _priced(n: int, fam: str) -> dict:
    ph = _doc(n)
    return paper.primitives(ph["primitives"], fam, FAMILIES[fam], ph.get("composition"), ph.get("heating"))


def _points(row: dict) -> list[dict]:
    return row["curve"] if "curve" in row else [p for ps in row["curve_by_degree"].values() for p in ps]


def test_physics_8_is_physics_7_with_the_three_rules_and_nothing_else():
    a, b = _doc(7), _doc(8)
    assert paper.PHYSICS_ID == "qccd-physics@8"
    assert b["composition"]["transport_heat_net_of_background"] and b["composition"]["c2lr_stay_as_swap"]
    assert b["primitives"]["shuttle_speed"]["junction_adds_time"]
    for doc in (a, b):
        doc.pop("about")
        doc["composition"] = {k: v for k, v in doc["composition"].items()
                              if k not in ("transport_heat_net_of_background", "c2lr_stay_as_swap", "note")}
        doc["heating"].pop("note", None)
        sp = doc["primitives"]["shuttle_speed"]
        sp.pop("junction_adds_time", None), sp.pop("note", None)
        for p in _points(doc["primitives"]["junction_cross"]):
            p.pop("label", None)
    assert a == b


@pytest.mark.parametrize("fam", sorted(FAMILIES))
def test_a_transport_row_is_the_table_less_the_background_over_its_time(fam):
    rate = float(_doc(8)["heating"]["anomalous_rate_quanta_per_ms"]) / 1000.0
    old, new = _priced(7, fam), _priced(8, fam)
    for key in ("split", "merge", "ion_swap", "junction_cross"):
        for p7, p8 in zip(_points(old[key]), _points(new[key]), strict=True):
            assert float(p8["us"]) == float(p7["us"])
            assert float(p8["quanta"]) == pytest.approx(float(p7["quanta"]) - rate * float(p7["us"]), abs=1e-12)
            assert 0 < float(p8["quanta"]) < float(p7["quanta"])
    # a rail adds no heat of its own over the background (kappa_lin d is the background over its time)
    assert [float(p["quanta"]) for p in _points(new["shuttle_segment"])] == \
        [float(p["quanta"]) for p in _points(old["shuttle_segment"])]
    # the gates, the readout, the reset and the cooling are the table's, untouched
    for key in ("1q_gate", "ms_gate", "measure", "reset", "cool"):
        assert new[key] == old[key], key


@pytest.mark.parametrize("fam", ["C2LR", "Grid"])
def test_a_c2lr_crystal_that_stays_pays_what_one_that_swaps_does(fam):
    rate = float(_doc(8)["heating"]["anomalous_rate_quanta_per_ms"]) / 1000.0
    old, new = _priced(7, fam)["swap_or_stay"], _priced(8, fam)["swap_or_stay"]
    j = _doc(8)["primitives"]["junction_cross"]["curve_by_degree"]["3"][0]
    assert old["quanta_stay"] == 0.0 and old["quanta_swap"] == float(j["quanta"])
    # the travel and one crossing, its 1 us added; the crossing's heat net of the background over it
    assert new["us"] == pytest.approx(old["us"] + float(j["us"]))
    assert new["quanta_swap"] == new["quanta_stay"] == pytest.approx(float(j["quanta"]) - rate * float(j["us"]))
    # an in-chain reversal is a swap, net of the background as the swap row is
    assert _priced(8, fam)["reorder_or_not"]["quanta_reverse"] == pytest.approx(
        float(_points(_priced(8, fam)["ion_swap"])[0]["quanta"]))


def test_a_junction_crossing_adds_its_time_to_the_rails():
    """`CorrectedModel.move` over a rail into a junction: overlapped (the default) the step takes the longer
    of the two; with `junction_adds_time` both elapse.  The heat and the step count are the same."""
    from qccd.cost.models import corrected_model
    doc = json.loads((ROOT / "arch" / "grid9x9.arch.json").read_text(encoding="utf-8"))
    model = corrected_model()
    got = {}
    for adds in (False, True):
        d = json.loads(json.dumps(doc))
        d["primitives"]["shuttle_speed"] = {"speed_m_s": 4.0, "um_per_length": 100.0,
                                            **({"junction_adds_time": True} if adds else {})}
        arch = Architecture.from_json(d)
        seg, src, dst = next((s, a, b) for s in arch.device.segments.values() for a, b in (s.ends, s.ends[::-1])
                             if arch.device.degree(b) >= 3)
        got[adds] = (model.move(arch, seg, src, dst), arch, seg, dst)
    (plain, arch, seg, dst), (added, *_) = got[False], got[True]
    jp = model.junction_point(arch, arch.device.degree(dst))
    rail_us = float(seg.length) * 100.0 / 4.0
    assert plain.us == pytest.approx(max(rail_us, jp.us))
    assert added.us == pytest.approx(rail_us + jp.us)
    assert (added.cost, added.depth, dict(added.quanta)) == (plain.cost, plain.depth, dict(plain.quanta))


@pytest.mark.parametrize("fam", ["C2LR", "Helios"])
def test_the_ladder_s_background_off_gives_each_transport_row_the_table_s_heat_whole(fam):
    """The noise ladder's `-background_heat`: with no background, the ions a split, merge, swap or crossing
    moves carry the table's heat and nothing else, so the rows netted of the background get it back."""
    from qccd.qec import noise_ladder as L
    ph = _doc(8)
    doc = {"primitives": _priced(8, fam), "heating": dict(ph["heating"])}
    off = L.machine_variant(doc, [f.key for f in L.FACTORS if f.key != "background_heat"], ph)
    pr, table = off["primitives"], _doc(7)["primitives"]
    assert off["heating"]["anomalous_rate_quanta_per_ms"] == 0
    for key in ("split", "merge", "ion_swap", "junction_cross"):
        assert [pytest.approx(float(p["quanta"])) for p in _points(pr[key])] == \
            [float(p["quanta"]) for p in _points(table[key])], key
    if fam == "C2LR":
        j = float(table["junction_cross"]["curve_by_degree"]["3"][0]["quanta"])
        assert pr["swap_or_stay"]["quanta_swap"] == pytest.approx(j) == pr["swap_or_stay"]["quanta_stay"]
        assert pr["reorder_or_not"]["quanta_reverse"] == pytest.approx(float(table["ion_swap"]["curve"][0]["quanta"]))
    # priced by a physics that does not net (qccd-physics@7), the rows stay as they are
    assert L.machine_variant(doc, [f.key for f in L.FACTORS if f.key != "background_heat"], _doc(7)
                             )["primitives"]["split"] == doc["primitives"]["split"]
