"""The architectures' real sizes (qccd/arch/sizes.py): the team's slide of 2026-11-30.

Its two requirements: (1) a shuttle's time is its real length over the shuttling speed, and (2) the
animation draws each element's real number of DC electrodes.  These pin the slide's numbers, where
they put every node, what a rail then costs at a speed (in Python and in the page's engine alike),
and the technology a page is drawn in.
"""

from __future__ import annotations

import json
import math
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GOAL = ROOT / "goals" / "goal3"
for p in (str(ROOT), str(GOAL)):
    if p not in sys.path:
        sys.path.insert(0, p)

from qccd.arch import cyclone, loads, sizes, speed, wise  # noqa: E402
from qccd.cost.models import corrected_model  # noqa: E402

PHYSICS = json.loads((ROOT / "qccd" / "workspace" / "physics" / "qccd-physics@3.json").read_text(encoding="utf-8"))


def _um(doc, family, params=None):
    return sizes.segment_um(doc, family, params)


def _by_ends(doc, um):
    return {tuple(sg["ends"]): um[sg["id"]] for sg in doc["geometry"]["segments"]}


def test_the_table_is_the_slide_s():
    fams = {r.family for r in sizes.TABLE}
    assert fams == set(sizes.FAMILIES)
    assert len(sizes.TABLE) == 11
    assert all(r.source for r in sizes.TABLE)
    assert sizes.cyclone_trap(5) == (250.0, 5)
    assert sizes.cyclone_trap(6) == (350.0, 7)
    assert sizes.cyclone_trap(15) == (350.0, 7)
    assert sizes.cyclone_trap(30) == (450.0, 9)
    with pytest.raises(ValueError):
        sizes.cyclone_trap(31)


@pytest.mark.parametrize("h", [3, 5, 7])
def test_a_wise_cell_is_250_plus_150_n(h):
    doc = wise.device_doc(h, 2, 2)
    placed = sizes.place(doc, "WISE")
    pos = {n["id"]: n["pos"] for n in placed["geometry"]["nodes"]}
    # one cell, junction to junction: (250 + 150 h) um, in 50 um steps
    assert (pos[wise.junction_zone(0, h + 1)][0] - pos[wise.junction_zone(0, 0)][0]) * 50 == 250 + 150 * h
    # rows one junction (250 um) apart
    assert (pos[wise.junction_zone(1, 0)][1] - pos[wise.junction_zone(0, 0)][1]) * 50 == 250
    um = _um(doc, "WISE")
    ends = _by_ends(doc, um)
    assert ends[(wise.gate_zone(0, 1), wise.gate_zone(0, 2))] == pytest.approx(150.0)     # zone to zone
    assert ends[(wise.junction_zone(0, 0), wise.gate_zone(0, 1))] == pytest.approx(200.0)  # 125 + 75
    assert ends[(wise.junction_zone(0, 0), wise.junction_zone(1, 0))] == pytest.approx(250.0)
    # the topology is untouched
    assert [n["id"] for n in placed["geometry"]["nodes"]] == [n["id"] for n in doc["geometry"]["nodes"]]
    assert placed["geometry"]["segments"] == doc["geometry"]["segments"]


@pytest.mark.parametrize("n, trap", [(3, 250.0), (9, 350.0), (20, 450.0)])
def test_a_cyclone_trap_is_as_long_as_its_ions_say(n, trap):
    doc = cyclone.device_doc(8, n)
    um = _um(doc, "Cyclone", {"n": n})
    kinds = {node["id"]: node["kind"] for node in doc["geometry"]["nodes"]}
    for sg in doc["geometry"]["segments"]:
        a, b = (kinds[e] for e in sg["ends"])
        if a == b == "site":
            assert um[sg["id"]] == pytest.approx(trap)
        elif a == b == "junction":                       # the short side, corner to corner
            assert um[sg["id"]] == pytest.approx(250.0)
        else:                                            # a trap next to its corner
            assert um[sg["id"]] == pytest.approx(trap / 2 + 125.0)


@pytest.mark.parametrize("family", ["C2LR", "Grid"])
def test_a_c2lr_leg_is_half_a_375_um_cell(family):
    from qccd.api import Machine
    doc = Machine.grid(3, 3, name="g").arch.to_json()
    um = _um(doc, family)
    assert set(round(v, 9) for v in um.values()) == {187.5}
    # drawn as it is, at 375 um a step
    assert sizes.place(doc, family) == doc


def test_helios_ring_and_zones():
    from qccd.arch import helios
    doc = helios.device_doc("helios98")
    um = _um(doc, "Helios")
    ring = [v for k, v in um.items() if k.startswith("ER")]
    assert len(ring) == 83
    # 83 stops round a 2.8 mm ring
    assert ring[1] == pytest.approx(2 * 1400 * math.sin(math.pi / 83), rel=1e-3)
    zones = [v for k, v in um.items() if "O" in k and k[0] in "UL" and not k.startswith("E")]
    ops = [um[sg["id"]] for sg in doc["geometry"]["segments"]
           if all("O" in e and e[0] in "UL" for e in sg["ends"])]
    assert ops and all(v == pytest.approx(750.0) for v in ops)
    placed, tech = sizes.drawn(doc, "Helios")
    assert placed == doc
    del zones


def test_a_helios_page_measures_its_drawing_at_50_um_a_unit():
    """The scale bar on a Helios page read 20 mm across a 2.8 mm ring (2026-12-03): the page measured
    a drawing made at 50 um a unit at the default technology's 464 um.  Measured as the page
    measures it, the ring is the paper's 2.8 mm and the machine its 15.3 mm."""
    from qccd.arch import helios
    from qccd.viz.scale import tech_view_model
    doc = helios.device_doc("helios98")
    _, tech = sizes.drawn(doc, "Helios")
    v = tech_view_model(tech)
    assert v["nm_per_unit_x"] == v["nm_per_unit_y"] == 50000
    xs = [n["pos"][0] for n in doc["geometry"]["nodes"]]
    ys = [n["pos"][1] for n in doc["geometry"]["nodes"]]
    ring = [n["pos"] for n in doc["geometry"]["nodes"] if n["id"].startswith("R")]
    diameter_mm = (max(p[1] for p in ring) - min(p[1] for p in ring)) * v["nm_per_unit_y"] / 1e6
    assert diameter_mm == pytest.approx(2.8, abs=0.01)
    assert (max(xs) - min(xs)) * v["nm_per_unit_x"] / 1e6 == pytest.approx(15.3, abs=0.1)
    assert (max(ys) - min(ys)) * v["nm_per_unit_y"] / 1e6 == pytest.approx(2.8, abs=0.01)
    # its electrodes are the default process's: none is published
    assert v["n_dc_pairs"] == tech_view_model()["n_dc_pairs"]


def test_at_speed_declares_the_speed_and_prices_each_rail_by_its_length():
    doc = wise.device_doc(3, 2, 2)
    prims = speed.at_speed(wise.primitives(PHYSICS["primitives"]), 5.0, family="WISE")
    assert prims["shuttle_speed"] == {**prims["shuttle_speed"], "speed_m_s": 5.0, "um_per_length": 50.0}
    paths = sizes.wise_paths_um()
    assert paths == {"h": 150.0, "x": 400.0, "v": 650.0}
    assert prims["wise_swap"]["us_by_kind"] == pytest.approx({k: 2 * um / 5.0 for k, um in paths.items()})
    lengths, unit = sizes.with_lengths(doc, "WISE")
    assert unit == 50.0
    arch = loads(json.dumps({**lengths, "primitives": prims, "heating": PHYSICS["heating"],
                             "species": PHYSICS["species"], "budget": PHYSICS["budget"]}))
    model = corrected_model("helios")
    um = _um(doc, "WISE")
    for sid, seg in arch.device.segments.items():
        a, b = seg.ends
        # a move's own time, without any junction crossing it overlaps with (`move` charges the
        # crossing at the far end, and WISE prices that crossing at 0 us)
        assert model.move(arch, seg, a, b).us == pytest.approx(um[sid] / 5.0)
    # without a speed, every rail keeps the family's own time
    plain = loads(json.dumps({**doc, "primitives": wise.primitives(PHYSICS["primitives"]),
                              "heating": PHYSICS["heating"], "species": PHYSICS["species"],
                              "budget": PHYSICS["budget"]}))
    seg = next(iter(plain.device.segments.values()))
    assert model.move(plain, seg, *seg.ends).us == pytest.approx(wise.SWAP_US / 2)


def test_a_c2lr_swap_is_750_um_of_travel():
    from qccd.arch import c2lr
    prims = {**PHYSICS["primitives"], **{k: dict(v) for k, v in c2lr.C2LR_DECK["Yb-Ba"].items()}}
    out = speed.at_speed(prims, 3.3, family="C2LR")
    assert out["swap_or_stay"]["us"] == pytest.approx(750.0 / 3.3)
    assert out["swap_or_stay"]["quanta_swap"] == prims["swap_or_stay"]["quanta_swap"]   # the deck's heat
    assert out["reorder_or_not"] == prims["reorder_or_not"]                              # its own time
    # without a family the step keeps its own time, as before
    assert speed.at_speed(prims, 3.3)["swap_or_stay"]["us"] == prims["swap_or_stay"]["us"]


@pytest.mark.parametrize("family, params, pairs, junction, pitch_nm", [
    ("C2LR", {}, 9, 0, 37500), ("Grid", {}, 9, 0, 37500), ("WISE", {}, 3, 5, 50000),
    ("Cyclone", {"n": 3}, 5, 5, 50000), ("Cyclone", {"n": 12}, 7, 5, 50000), ("Cyclone", {"n": 30}, 9, 5, 50000),
    ("Conveyor", {}, 3, 5, 50000)])
def test_a_page_is_drawn_with_the_slide_s_electrodes(family, params, pairs, junction, pitch_nm):
    from qccd.phys.tech import Technology
    from qccd.viz.scale import tech_view_model
    t = sizes.technology(family, params)
    v = tech_view_model(t)
    assert (v["n_dc_pairs"], v["n_dc_pairs_junction"], v["dc_pitch"]) == (pairs, junction, pitch_nm)
    assert v["nm_per_unit_x"] == v["nm_per_unit_y"] == int(sizes.sizes(family, params).um_per_unit * 1000)
    # a technology file says the junction count too, and reads it back
    back = Technology.from_json(json.loads(json.dumps(t.to_json())))
    assert back.n_junction_pairs == junction and back.n_dc_pairs == pairs
    # and the shipped default still draws no junction electrodes
    assert tech_view_model()["n_dc_pairs_junction"] == 0


def test_the_page_engine_prices_a_rail_as_python_does(tmp_path):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on PATH")
    doc = cyclone.device_doc(8, 9)
    prims = speed.at_speed(cyclone.primitives(PHYSICS["primitives"], 9), 7.0, family="Cyclone", params={"n": 9})
    lengths, _ = sizes.with_lengths(doc, "Cyclone", {"n": 9})
    arch = loads(json.dumps({**lengths, "primitives": prims, "heating": PHYSICS["heating"],
                             "species": PHYSICS["species"], "budget": PHYSICS["budget"]}))
    model = corrected_model("helios")
    want = {sid: model.move(arch, seg, *seg.ends).us for sid, seg in arch.device.segments.items()}
    curves = {k: v["curve"] for k, v in prims.items() if isinstance(v, dict) and "curve" in v}
    scalars = {k: v for k, v in prims.items() if isinstance(v, dict) and "curve" not in v and "curve_by_degree" not in v}
    segs = {sid: {"length": seg.length} for sid, seg in arch.device.segments.items()}
    case = {"prims": {"curves": curves, "scalars": scalars,
                      "degree_curves": {"junction_cross": prims["junction_cross"]["curve_by_degree"]}},
            "segs": segs, "moves": [[sid, *seg.ends] for sid, seg in arch.device.segments.items()]}
    (tmp_path / "case.json").write_text(json.dumps(case), encoding="utf-8")
    js = tmp_path / "run.mjs"
    js.write_text(
        "import fs from 'fs';\n"
        f"new Function(fs.readFileSync({json.dumps(str(ROOT / 'qccd' / 'viz' / 'js' / 'edit.js'))}, 'utf8'))();\n"
        f"new Function(fs.readFileSync({json.dumps(str(ROOT / 'qccd' / 'viz' / 'engine.js'))}, 'utf8'))();\n"
        "const c = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));\n"
        "const m = globalThis.QCCD.makeModel(c.prims, new Map(), new Map(), c.segs, {policy: {table: 'helios', objective: 'fastest'}});\n"
        "const out = {}; for (const [sid, a, b] of c.moves) out[sid] = m.move(sid, a, b, []).us;\n"
        "console.log(JSON.stringify(out));\n", encoding="utf-8")
    got = json.loads(subprocess.run([node, str(js), str(tmp_path / "case.json")], capture_output=True, text=True,
                                    check=True).stdout)
    assert got == want                                    # bit for bit
    assert len(set(round(v, 6) for v in got.values())) == 3          # trap to trap, trap to corner, corner to corner
