from copy import deepcopy
from itertools import product
import json
from zipfile import ZipFile

import pytest

from qccd.distributed.admission import DURATION_COMPARISON, certify, verification_session
from qccd.distributed.continuous import price_order
from qccd.distributed.design_selection import align_requests, checked_plan, logical_requests, replay_bounds, service_intervals


def node(key, kind, ns=0, parents=(), job=None):
    return dict(key=key, kind=kind, ns=ns, parents=list(parents), locks=[], job=job)


@verification_session()
def test_exact_selection_against_exhaustive_physical_clocks():
    # Equal resource counts can hide different critical paths and different cleanup costs.
    plans = []
    for left_delay, right_delay, cleanup in ((4, 0, 1), (0, 5, 1), (2, 2, 7)):
        plans.append([node("a", "factory", job=0), node("b", "factory", job=1),
                      node("x", "gate", left_delay, ["a"]), node("y", "gate", right_delay, ["b"]),
                      node("out", "done", parents=["x", "y"]), node("return", "reset", cleanup, ["out"])])
    intervals = service_intervals([0, 1], (1, 6), [(1, 2, 7)])
    receipt = certify(dict(plans=plans, intervals=intervals), checker=DURATION_COMPARISON)
    replay_bounds(plans, intervals, receipt)
    worst = [[0] * len(plans) for _ in range(2)]
    for durations in product(range(1, 7), range(2, 8)):
        times = [price_order([dict(n, ns=durations[n["job"]]) if n["kind"] == "factory" else n
                              for n in p], estimate=False)[0] for p in plans]
        for metric, costs in enumerate(zip(*times, strict=True)):
            for i, cost in enumerate(costs):
                worst[metric][i] = max(worst[metric][i], cost - min(costs))
    for values, key in zip(worst, ("dataReady", "allReturned"), strict=True):
        assert values == [row["maxDelayNs"] for row in receipt[key]["rows"]]
        assert receipt[key]["selected"] == values.index(min(values))
    assert receipt["dataReady"]["selected"] != receipt["allReturned"]["selected"]
    altered = deepcopy(receipt)
    altered["dataReady"]["rows"][0]["witnesses"][1]["leftNs"] += 1
    with pytest.raises(ValueError, match="extremal clock"):
        replay_bounds(plans, intervals, altered)
    with pytest.raises(ValueError, match="disagree on Bell requests"):
        certify(dict(plans=plans, intervals=intervals[:1]), checker=DURATION_COMPARISON)
    single = [node("out", "done", 12)]
    different = [plans[0], single]
    subset = certify(dict(plans=different, intervals=intervals), checker=DURATION_COMPARISON)
    replay_bounds(different, intervals, subset)
    assert subset["dataReady"]["rows"][0]["maxDelayNs"] == 0
    assert subset["dataReady"]["rows"][1]["maxDelayNs"] == 7


def test_bind_relay_requests_by_source_gate_and_wire_pair():
    source = 'OPENQASM 2.0; include "qelib1.inc"; qreg q[3]; cx q[0],q[2];'
    def job(a, b, remote=True):
        return dict(gate=dict(name="CX", wires=[a, b]), prep={} if remote else None,
                    negative=False, m1=False, m2=False)
    direct = dict(source=source, jobs=[job(0, 2)])
    bridge = dict(source=source, routing=dict(source=source, cxSpans=[4]),
                  jobs=[job(0, 1), job(1, 2), job(0, 1), job(1, 2)])
    local = dict(source=source, jobs=[job(0, 2, False)])
    checked = []
    for run in (direct, bridge, local):
        sig = logical_requests(run)
        nodes = [node(str(i), "factory", job=i) for i in sig[1]]
        checked.append((sig, nodes, {}))
    plans, labels = align_requests(checked)
    assert len(labels) == 5
    assert [n["job"] for n in plans[0]] == [0]
    assert [n["job"] for n in plans[1]] == [1, 3, 2, 4]
    assert plans[2] == []


def test_reject_bad_service_intervals():
    for overrides in ([(3, 1, 4)], [(0, 1, 4), (0, 2, 5)], [(0, 4, 2)], [(0, 0, 2)]):
        with pytest.raises(ValueError):
            service_intervals([0, 1], (1, 6), overrides)


def test_selection_rejects_conflicting_archived_source(tmp_path):
    path = tmp_path / "design.zip"
    source = 'OPENQASM 2.0; include "qelib1.inc"; qreg q[1]; h q[0];'
    with ZipFile(path, "w") as archive:
        archive.writestr("input.qasm", source.replace("h q[0]", "x q[0]"))
        archive.writestr("source-run.json", json.dumps(dict(source=source)))
        archive.writestr("native-programs.json", "{}")
    with pytest.raises(ValueError, match="archived input circuit"):
        checked_plan(path)


def test_ghz_gallery_binds_the_timing_comparison_to_all_nine_downloads(tmp_path):
    from shutil import copyfile
    from qccd.site.distributed_ghz_floorplans import ASSETS, SELECTION, selection_note, variants

    names = [f"{slug}.zip" for slug, *_ in variants()]
    for name in names:
        copyfile(ASSETS / name, tmp_path / name)
    note = selection_note(tmp_path)
    assert all(name in note for name in names)
    with ZipFile(tmp_path / f"{SELECTION}.zip") as archive:
        assert set(archive.namelist()) == {"selection.json", *names}
    copyfile(tmp_path / names[1], tmp_path / names[0])
    with pytest.raises(ValueError, match="differs from the hardware comparison"):
        selection_note(tmp_path)


def test_diamond_timing_witness_reproduces_when_two_lanes_finish_first(tmp_path):
    from shutil import copyfile
    from qccd.site.distributed_diamond import ASSETS, HUBS, SELECTION, WIDTHS
    from qccd.site.distributed_ghz_floorplans import checked_floorplan_comparison

    slugs = [f"diamond-{hub}-{n}" for hub in HUBS for n in WIDTHS]
    for slug in slugs:
        copyfile(ASSETS / f"{slug}.zip", tmp_path / f"{slug}.zip")
    files, result = checked_floorplan_comparison(tmp_path, SELECTION, slugs, [5, 8, 11, 14, 17])
    selected = result["selected"]
    assert files[selected] == "diamond-cross-3.zip" and result["maxDelayNs"] == 0
    comb = files.index("diamond-comb-3.zip")
    witness = next(w for w in result["rows"][comb]["witnesses"] if files[w["against"]] == "diamond-comb-2.zip")
    assert witness["leftNs"] - witness["rightNs"] == 157_000

