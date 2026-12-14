from copy import deepcopy
import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from qccd.cert.toolchain import available
from qccd.cost import corrected_model
from qccd.distributed.admission import verification_session
from qccd.distributed.continuous import price_order
from qccd.distributed.local_feedback import native_witness, observed_branch, physical_branch
from qccd.distributed.shared_clock import thermal_replay
from qccd.distributed.thermal import bind_cooling_queries, thermal_case, verify_thermal
from qccd.distributed.thermal_order import schedule_cooling


def parallel_case():
    path = Path(__file__).resolve().parents[1] / "qccd/site/compiled/distributed/feedback-parallel.zip"
    with ZipFile(path) as archive:
        bank = json.loads(archive.read("bank.json"))
    run, remote = observed_branch(bank["run"], "010101")
    targets, _, modules, prepared, witness, _ = physical_branch(bank, run, native_witness(bank))
    case = thermal_case(modules, prepared, witness)
    return case, modules, prepared, targets, remote


def test_cooling_can_follow_a_later_listed_service_while_other_work_stays_parallel():
    model = dict(module=0, rate=1, budget=10, initial=[0], steps=[
        dict(index=0, deposit=[0], gates=[], cooling=dict(broadcast=False, ions=[0])),
        dict(index=1, deposit=[0], gates=[0], cooling=None),
    ])
    nodes = [
        dict(key="cool", kind="cool", module=0, instruction=0, locks=["lane/0"], parents=[], ns=3),
        dict(key="independent", kind="done", locks=["lane/1"], parents=[], ns=8),
        dict(key="pair/2", kind="factory", job=2, locks=["optical"], parents=[], ns=2),
        dict(key="gate", kind="gate", module=0, instruction=1, locks=["lane/0"], parents=["pair/2"], ns=1),
    ]
    clock = dict(nodes=nodes, starts=price_order(nodes, estimate=False)[1])
    assert schedule_cooling(clock, [dict(model, rate=0)]) == (clock, [])
    fixed, guards = schedule_cooling(clock, [model])
    assert guards == [("pair/2", "cool")]
    start = {n["key"]: t for n, t in zip(fixed["nodes"], fixed["starts"], strict=True)}
    assert start == {"pair/2": 0, "independent": 0, "cool": 2, "gate": 5}


def test_scheduler_moves_only_the_independent_wait_that_heats_the_gate():
    case, modules, prepared, targets, remote = parallel_case()
    original = case["clock"]
    assert schedule_cooling(original, case["modules"]) == (original, [])
    clock = deepcopy(original)
    nodes = clock["nodes"]
    gates = {s["index"] for s in case["modules"][0]["steps"] if s["gates"]}
    i = next(i for i, e in enumerate(nodes) if e.get("module") == 0 and e["instruction"] in gates)
    gate = nodes[i]
    cool = next(e for e in reversed(nodes[:i]) if e.get("module") == 0)
    assert cool["kind"] == "cool"
    other = f"pair/{remote[1]}"
    gate["parents"].append(other)
    assert price_order(nodes, estimate=False)[1] == original["starts"]
    fixed, edges = schedule_cooling(clock, case["modules"])
    assert edges == [(other, cool["key"])]
    assert fixed["starts"] == original["starts"]
    assert schedule_cooling(fixed, case["modules"]) == (fixed, [])

    devices = {m: mod["layout"].arch for m, mod in modules.items()}
    for plan, safe in [(clock, False), (fixed, True)]:
        late = [dict(e, ns=100_000_000) if e["key"] == other else e for e in plan["nodes"]]
        _, starts = price_order(late, estimate=False)
        audits = thermal_replay(prepared, {"nodes": late}, starts, devices, corrected_model(), native_targets=targets)
        report = audits[0][1]
        assert report["check"]["ok"] == safe
        if not safe:
            assert {v["ion"] for v in report["violations"]} == {"q0", "q1"}
            assert report["violations"][0]["quanta"] == pytest.approx(4.7235652)


@pytest.mark.skipif(not available(), reason="requires QCCDCert")
def test_lean_binds_cooling_positions_operands_and_heat_deadlines():
    case, _, _, _, remote = parallel_case()
    model = case["modules"][0]
    gate = next(s for s in model["steps"] if s["gates"])
    node = next(e for e in case["clock"]["nodes"] if e.get("module") == 0 and e["instruction"] == gate["index"])
    node["parents"].append(f"pair/{remote[1]}")
    with verification_session():
        with pytest.raises(ValueError, match="gate-entry heat"):
            verify_thermal([case])
        case["clock"], _ = schedule_cooling(case["clock"], case["modules"])
        proof = verify_thermal([case])
        assert proof["gateIonChecks"] == [8]
        assert proof["theorem"] == "QCCD.Distributed.ThermalSafety.gate_entry_safe"
        key, scope = next(iter(proof["coolingScopes"].items()))
        name, locks, duration = json.loads(key)
        cmd = dict(kind="cool", id=name, resources=locks, durationNs=duration)
        bind_cooling_queries([dict(commands=[cmd])], proof)
        assert cmd["operation"] == scope

        missing = deepcopy(case)
        next(s for s in missing["modules"][0]["steps"] if s["gates"])["gates"] = []
        with pytest.raises(ValueError, match="native MS operands"):
            verify_thermal([missing])
        incapable = deepcopy(case)
        incapable["modules"][0]["coolSites"] = []
        with pytest.raises(ValueError, match="capable reserved site"):
            verify_thermal([incapable])
        changed = deepcopy(case)
        changed["modules"][0]["rate"] += 1
        with pytest.raises(ValueError, match="depends on a future outcome"):
            verify_thermal([case, changed])


@pytest.mark.skipif(not available(), reason="requires QCCDCert")
def test_exact_heat_budget_allows_a_fixed_wait_at_the_boundary():
    case, _, _, _, _ = parallel_case()
    model = case["modules"][0]
    gate = next(step["index"] for step in model["steps"] if step["gates"])
    nodes = case["clock"]["nodes"]
    i = next(i for i, e in enumerate(nodes) if e.get("module") == 0 and e["instruction"] == gate)
    cool = next(e for e in reversed(nodes[:i]) if e.get("module") == 0)
    gap, remainder = divmod(model["budget"], model["rate"])
    assert cool["kind"] == "cool" and gap > 0 and remainder == 0
    timer = dict(key="hold-after-cooling", kind="done", job=None, locks=[], parents=[cool["key"]], ns=gap)
    nodes[i]["parents"].append(timer["key"])
    nodes.insert(i, timer)
    with verification_session():
        case["clock"]["starts"] = price_order(nodes, estimate=False)[1]
        assert verify_thermal([case])["gateIonChecks"] == [8]
        timer["ns"] += 1
        case["clock"]["starts"] = price_order(nodes, estimate=False)[1]
        with pytest.raises(ValueError, match="gate-entry heat"):
            verify_thermal([case])
