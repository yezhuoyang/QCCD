from copy import deepcopy
from io import BytesIO
from itertools import product
import json
from zipfile import ZipFile

import pytest

from qccd.distributed.admission import FACTORY_BUDGET, certify, verification_session
from qccd.distributed.factory_budget import bind_runs, check_budget, compile_budget, family, lane_wirings


def test_sharing_a_factory_preserves_its_native_issue_order_and_other_modules():
    from qccd.distributed.admission import FACTORY_SHARING
    from qccd.site.distributed_diamond import ASSETS

    with ZipFile(ASSETS / "diamond-cross-3.zip") as archive:
        machine = json.loads(archive.read("machine.json"))
        clock = json.loads(archive.read("native-programs.json"))["endpointClock"]
    with verification_session():
        hub = certify({"machine": machine, "owner": 0, "clock": clock}, checker=FACTORY_SHARING)
        leaf = certify({"machine": machine, "owner": 2, "clock": clock}, checker=FACTORY_SHARING)
        damaged = dict(clock, starts=[1, *clock["starts"][1:]])
        with pytest.raises(ValueError, match="installed clock differs"):
            certify({"machine": machine, "owner": 0, "clock": damaged}, checker=FACTORY_SHARING)
    assert hub["theorem"] == "QCCD.Distributed.LaneRefinement.native_split_starts"
    assert hub["installedStarts"] == leaf["sharedStarts"] == clock["starts"]
    assert all(fine <= shared for fine, shared in zip(clock["starts"], hub["sharedStarts"], strict=True))
    assert (hub["installedFinishNs"], hub["sharedFinishNs"]) == (16_977_784, 19_008_789)


def test_wiring_generator_covers_labelled_port_partitions():
    def normalize(raw):
        labels = list(dict.fromkeys(raw))
        return tuple(labels.index(a) for a in raw)

    for slots in ([0], [0, 3, 1], [2, 2], [3, 3, 1], [4, 0]):
        domains = [{normalize(row) for row in product(range(n), repeat=n)} for n in slots]
        for budget in range(sum(slots) + 2):
            expected = {matrix for matrix in product(*domains) if sum(len(set(r)) for r in matrix) == budget}
            actual = [tuple(map(tuple, matrix)) for matrix in lane_wirings(slots, budget)]
            assert len(actual) == len(expected) and set(actual) == expected
    for budget, row in [(1, [0] * 1500), (1500, list(range(1500)))]:
        assert list(lane_wirings([1500], budget)) == [[row]]
    assert list(lane_wirings([1] * 1500, 1500)) == [[[0]] * 1500]


def test_non_alternating_wiring_improves_the_native_ghz_replay():
    from qccd.site.distributed_two_hubs import ASSETS, SOURCE, wiring_family
    from qccd.site.distributed_triangle import signed_branches

    _, machines = wiring_family()
    assert len(machines) == 11
    times = {}
    reference = None
    for slug, machine in machines.items():
        with ZipFile(ASSETS / f"{slug}.zip") as archive:
            assert json.loads(archive.read("machine.json")) == machine
            assert archive.read("input.qasm").decode() == SOURCE.read_text(encoding="utf-8")
            run = json.loads(archive.read("source-run.json"))
            clock = json.loads(archive.read("native-programs.json"))["endpointClock"]
        rows = run["machine"]["factoryLanes"]
        assert rows == machine["factoryLanes"]
        assert signed_branches(run) == 32768
        sample = [(j["gate"], j["m1"], j["m2"], j["prep"]["attempts"]) for j in run["jobs"] if j["prep"]]
        assert len(sample) == 5 and (reference is None or reference == sample)
        reference = sample
        key = tuple(map(tuple, rows[:2]))
        times[key] = max(t for n, t in zip(clock["nodes"], clock["starts"], strict=True) if n["kind"] == "done")
    assert len(times) == 11
    assert times[(0, 0, 1), (0, 0, 1)] < times[(0, 1, 0), (0, 1, 0)]


@verification_session()
def test_lean_checks_every_wiring_and_binds_the_physical_template():
    base = dict(capacity=[1, 1], slots=[3, 2], homes=[0, 1])
    machines, receipt = family(base, 4)
    assert receipt["candidates"] == 4 and receipt["laneRenaming"].endswith(".represents")
    with pytest.raises(ValueError, match="more than 3"):
        family(base, 4, limit=3)
    for forged in (machines[:-1], [machines[0], *machines[:-1]],
                   [dict(machines[0], homes=[1, 0]), *machines[1:]]):
        with pytest.raises(ValueError, match="complete factory wiring family"):
            certify(dict(template=base, budget=4, machines=forged), checker=FACTORY_BUDGET)


@verification_session()
def test_timing_comparison_rejects_a_duplicate_native_wiring():
    from qccd.site.distributed_two_hubs import ASSETS, wiring_family

    base, machines = wiring_family()
    runs = []
    for slug in machines:
        with ZipFile(ASSETS / f"{slug}.zip") as archive:
            runs.append(json.loads(archive.read("source-run.json")))
    request = dict(template=base, budget=8)
    assert bind_runs(request, runs)["proof"]["candidates"] == 11
    runs[2] = runs[1]
    with pytest.raises(ValueError, match="candidate 2 uses a different machine"):
        bind_runs(request, runs)


@verification_session()
def test_empty_wiring_family_has_replayable_proof(tmp_path):
    machine = tmp_path / "machine.json"
    machine.write_text(json.dumps(dict(capacity=[1, 1], homes=[0, 1], slots=[1, 1],
                                       links=[dict(a=0, b=1, channel=0)], singleNs=1, localCxNs=1, remoteCxNs=1)))
    path = tmp_path / "portfolio.zip"
    source = 'OPENQASM 2.0; include "qelib1.inc"; qreg q[2]; cx q[0],q[1];'
    result = compile_budget(source, machine, 1, path, bell_bound_ns=5000000)
    assert result["status"] == "infeasible-budget" and result["factoryBudget"]["candidates"] == 0
    bundle = tmp_path / "proof.zip"
    assert check_budget(path, templates=[machine], expected_budget=1, portfolio_proof=bundle) == result
    with ZipFile(bundle) as proof:
        receipt = json.loads(proof.read("receipt.json"))
        assert receipt["theorem"].endswith(".no_controller")
        assert receipt["controllers"] == [] and receipt["selectedInput"] is None
    with pytest.raises(ValueError, match="lane budget"):
        check_budget(path, expected_budget=2)
    with pytest.raises(ValueError, match="no feasible factory wiring"):
        check_budget(path, tmp_path / "winner.zip")
    assert not (tmp_path / "winner.zip").exists()


@verification_session()
def test_wiring_portfolio_reprices_the_actual_signed_controllers(tmp_path):
    from qccd.distributed.admission import FACTORY_PORTFOLIO
    from qccd.distributed.native_codesign import _candidate
    from qccd.site.distributed_two_hubs import ASSETS, SIGNED_BUDGET

    cases = []
    with ZipFile(ASSETS / f"{SIGNED_BUDGET}.zip") as outer:
        template = json.loads(outer.read("template.json"))
        source = outer.read("input.qasm").decode()
        with ZipFile(BytesIO(outer.read("native.zip"))) as inner:
            for i in (0, 1):
                machine = json.loads(inner.read(f"machines/{i}.json"))
                path = tmp_path / f"{i}.zip"
                path.write_bytes(inner.read(f"designs/{i}.zip"))
                with ZipFile(path) as native:
                    receipt = json.loads(native.read("receipt.json"))
                witness, _ = _candidate(path, str(i), receipt, machine=machine, submission=True)
                cases.append(dict(machine=machine, schedule=witness))
    packet = dict(template=template, budget=3, inputs=cases, source=source, bellBoundNs=5_000_000,
                  minimizeRelayPairs=False)
    proof = certify(packet, checker=FACTORY_PORTFOLIO)
    assert proof["selectedInput"] == 0 and proof["costs"] == [7_151_000, 7_151_000]
    assert proof["selectedFactoryLanes"] == cases[0]["machine"]["factoryLanes"]
    assert proof["theorem"].endswith(".selected_wiring")
    missing = dict(packet, inputs=cases[1:])
    wrong_clock = deepcopy(packet)
    wrong_clock["inputs"][0]["schedule"]["worstBlockSumNs"] -= 1
    wrong_wiring = deepcopy(packet)
    wrong_wiring["inputs"][0]["schedule"]["machine"]["factoryLanes"] = cases[1]["machine"]["factoryLanes"]
    for bad in (missing, wrong_clock, wrong_wiring):
        with pytest.raises(ValueError):
            certify(bad, checker=FACTORY_PORTFOLIO)


@verification_session()
def test_wiring_portfolio_proves_every_candidate_disconnected(tmp_path):
    from qccd.site.distributed_two_hubs import EXAMPLES

    template = json.loads((EXAMPLES / "two-ports-per-hub.machine.json").read_bytes())
    machine = tmp_path / "unconnected.json"
    machine.write_text(json.dumps(dict(template, links=[])))
    source = (EXAMPLES / "reverse-cnot.qasm").read_text()
    archive = tmp_path / "result.zip"
    result = compile_budget(source, machine, 3, archive, bell_bound_ns=5_000_000)
    assert result["status"] == "infeasible"
    proof = result["factorySelection"]
    assert proof["costs"] == [None, None] and proof["selectedFactoryLanes"] is None
    assert proof["theorem"].endswith(".no_finite_wiring")
    assert check_budget(archive, templates=[machine], expected_budget=3) == result
