import json
from copy import deepcopy
from pathlib import Path

import pytest

from qccd.cert.toolchain import available
from qccd.distributed.admission import JOINT_SHUTTLES, certify, verification_session
from qccd.distributed.boundary_replay import simulate_network
from qccd.distributed.circuit import compile_circuit
from qccd.distributed.continuous import (
    certify_network, check_route_searches, compile_targets, feedback_schedule,
)
from qccd.distributed.handoff import DEFAULT_FLIGHT_NS
from qccd.distributed.shuttles import assess

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples" / "distributed"
pytestmark = pytest.mark.skipif(not available(), reason="requires the QCCDCert Lean build")


@verification_session()
def test_closed_conveyor_itinerary_moves_and_returns_a_spectator(tmp_path):
    from qccd.cert.toolchain import find
    from qccd.distributed.admission import JOINT_ITINERARY, JOINT_REGISTER_RETURN
    from qccd.distributed.continuous import module_route_problem, projections

    machine = json.loads((EXAMPLES / "joint-shuttles.machine.json").read_bytes())
    run = compile_circuit((EXAMPLES / "joint-shuttles.qasm").read_text(), machine, seed=2)
    request = module_route_problem(projections(run)[1], tmp_path / "ring.qasm", find(), vary=False, joint=True)
    ep = request["endpoint"]
    device = ep["device"]
    device["readouts"] = [r for r in device["readouts"] if r["site"] == 1]
    device["pumps"] = [r for r in device["pumps"] if r["site"] in (0, 1)]
    code = [op for op in ep["source"]["code"] if "measure" in op or "reset" in op]
    assert [next(iter(op)) for op in code] == ["measure", "reset"]
    for op in code:
        next(iter(op.values()))["ion"] = 0
    ep.update(initial=[0, 3], trips=[], source=dict(qubits=2, bits=1, code=code))
    request["rules"].append({"eq": {"lhs": {"channelUse": {"channel": 0}},
                                    "rhs": {"base": {"expression": {"const": {"value": 0}}}}}})
    open_route = certify(request, checker=JOINT_ITINERARY)
    assert open_route["events"] == 1 and open_route["final"] == [1, 4]
    closed = certify(request, checker=JOINT_REGISTER_RETURN)
    assert closed["itineraryTheorem"] == "QCCD.Distributed.JointRegisterReturn.exact_walk"
    assert closed["nativeMinimum"] == "QCCD.Distributed.JointRegisterReturn.native_minimum"
    assert closed["final"] == closed["initial"] == [0, 3]
    assert closed["events"] == 2 and closed["stageEvents"] == [1, 1]
    assert [[{m["ion"] for m in packet} for packet in group] for group in closed["transports"]] == [
        [{0, 1}], [{0, 1}]]
    device["pumps"] = [r for r in device["pumps"] if r["site"] == 1]
    assert certify(request, checker=JOINT_REGISTER_RETURN)["status"] == "unreachable"
    ep["source"]["code"] = []
    idle = certify(request, checker=JOINT_REGISTER_RETURN)
    assert idle["events"] == 0 and idle["final"] == ep["initial"] and idle["transports"] == []


@pytest.mark.parametrize("policy", ["minimum-moves", "joint-shuttles", "whole-itinerary"])
@verification_session()
def test_closed_endpoint_receipt_binds_the_executed_packets(tmp_path, policy):
    from qccd.distributed.continuous import compile_module, projections
    from qccd.distributed.local_feedback import check_return_routes, check_return_targets

    machine = json.loads((EXAMPLES / "feedback-chain-racetrack.machine.json").read_bytes())
    machine["endpointRouting"] = policy
    machine["endpoints"][0].update(residentSites=["C2"], ports=["C3"])
    machine["factoryLanes"][0] = [0]
    machine["slots"][0] = 1
    source = 'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[2];\nh q[0];\ncx q[0],q[1];\n'
    run = compile_circuit(source, machine, seed=2)
    targets = {str(m): compile_module(mod, tmp_path / str(m), policy, restore_register=True)
               for m, mod in projections(run).items()}
    reports = check_route_searches(run, targets)
    assert len(reports) == 2 and all(t["routingSearch"]["restoreRegister"] for t in targets.values())
    assert check_return_targets(dict(pool=targets))["signedPrograms"] == 2
    damaged = deepcopy(targets)
    code = damaged["0"]["execution"]["instructions"]
    del code[next(i for i, ins in enumerate(code) if "transport" in ins)]
    with pytest.raises(ValueError, match="native transports|native packets"):
        check_route_searches(run, damaged)
    # Even a non-selected table row must carry its own source-specific return proof.
    damaged = deepcopy(targets["0"])
    damaged["routingSearch"].pop("restoreRegister")
    bank = dict(run=run, pool={"unobserved": damaged, **targets},
                modules=[dict(module=0, rows=[dict(target="unobserved"), dict(target="0")])])
    with pytest.raises(ValueError, match="lacks its fixed-entry return certificate"):
        check_return_routes(bank)


@verification_session()
def test_capacity_broadcast_and_search_depth():
    machine = json.loads((EXAMPLES / "branching-tree.machine.json").read_bytes())
    ring = assess(machine, 0, ["S0", "S3"], [[0, "S1"], [1, "S4"]])
    assert ring["finalSites"] == ["S1", "S4"]
    assert [len(b) for b in ring["shuttles"]] == [2]
    stopped = assess(machine, 0, ["S0", "S3"], [[0, "S1"], [1, "S4"]], max_events=0)
    assert (stopped["receipt"]["status"], stopped["receipt"]["minimumEvents"]) == ("limited", 1)

    # Two compatible same-direction moves fit both traps, but share a capacity-one rail.
    shared = assess(machine, 2, ["C0", "C0"], [[0, "C1"], [1, "C1"]])
    assert [len(b) for b in shared["shuttles"]] == [1, 1]

    # The two paths use distinct rails but ask one docked ring to run in opposite directions.
    docked = assess(machine, 3, ["A0", "S2"], [[0, "S5"], [1, "A3"]], max_events=1)
    assert docked["receipt"]["minimumEvents"] == 2

    # Every path exists individually. A full connected chain cannot exchange these ions.
    arch = json.loads((ROOT / "qccd/site/compiled/chain4.arch.json").read_bytes())
    for site in arch["geometry"]["nodes"]:
        if site["id"] != "C0":
            site.update(capacity=1, capacity_explicit=True)
    machine["endpoints"][2] = dict(architecture=arch, gate="C0", storage="C1", ports=["C2", "C3"])
    full = assess(machine, 2, ["C0", "C0", "C1", "C2", "C3"], [[2, "C2"], [3, "C1"]])
    assert full["receipt"]["status"] == "unreachable"


@verification_session()
def test_mandatory_waveform_carries_its_spectator():
    from qccd.cert.machine import translate
    from qccd.cost import corrected_model
    from qccd.distributed.endpoints import layouts

    machine = json.loads((EXAMPLES / "joint-shuttles.machine.json").read_bytes())
    tr = translate(layouts(machine)[1].arch, corrected_model(), [])
    # Disable independently addressed shuttles. Only full conveyor rotations remain.
    device = tr.hardware["device"]
    off = {"eq": {"lhs": {"channelUse": {"channel": 0}},
                  "rhs": {"base": {"expression": {"const": {"value": 0}}}}}}
    req = dict(device=device, rules=[off], initial=[0, 3], targets=[[(0, 1)]], maxEvents=None)
    moved = certify(req, checker=JOINT_SHUTTLES)
    assert moved["final"] == [1, 4] and [len(b) for b in moved["batches"]] == [2]
    refused = certify(dict(req, targets=[[(0, 1), (1, 3)]]), checker=JOINT_SHUTTLES)
    assert refused["status"] == "unreachable"


@pytest.mark.parametrize(("policy", "expected_events"), [("joint-shuttles", 13), ("whole-itinerary", 12)])
@verification_session()
def test_joint_endpoint_binds_executed_packets(tmp_path, policy, expected_events):
    machine = json.loads((EXAMPLES / "joint-shuttles.machine.json").read_bytes())
    machine["endpointRouting"] = policy
    run = compile_circuit((EXAMPLES / "joint-shuttles.qasm").read_text(), machine, seed=2)
    targets = compile_targets(run, tmp_path)
    reports = check_route_searches(run, targets)
    assert sum(r["events"] for r in reports) == expected_events
    assert all(r["events"] == sum(r["stageEvents"]) for r in reports)
    _, _, _, _, witness = feedback_schedule(run, targets, DEFAULT_FLIGHT_NS, clock_model="device")
    proof = certify_network(run, targets, dict(witness["clock"], clockModel="device"))
    assert simulate_network(run, proof)["processFidelity"] == pytest.approx(1)

    false_failure = deepcopy(targets)
    false_failure["0"]["routingSearch"]["stageFailure"] = {"status": "stage-unreachable", "stage": 0}
    with pytest.raises(ValueError, match="stage failure differs"):
        check_route_searches(run, false_failure)

    altered = deepcopy(targets)
    for target in altered.values():
        code = target["execution"]["instructions"]
        for i, instruction in enumerate(code):
            moves = instruction.get("transport", {}).get("moves", [])
            if len(moves) > 1:
                code[i:i+1] = [dict(transport=dict(moves=[m])) for m in moves]
                with pytest.raises(ValueError, match="differs from the native packets"):
                    check_route_searches(run, altered)
                return
    pytest.fail("the example must execute a simultaneous shuttle")

@verification_session()
def test_complete_itinerary_avoids_a_measurement_dead_end(tmp_path):
    from qccd.cert.toolchain import find
    from qccd.distributed.admission import JOINT_ENDPOINT, JOINT_ITINERARY
    from qccd.distributed.continuous import module_route_problem, projections

    machine = json.loads((EXAMPLES / "joint-shuttles.machine.json").read_bytes())
    run = compile_circuit((EXAMPLES / "joint-shuttles.qasm").read_text(), machine, seed=2)
    request = module_route_problem(projections(run)[0], tmp_path / "input.qasm", find(), vary=False, joint=True)
    endpoint = request["endpoint"]
    device = endpoint["device"]
    device["readouts"] = [r for r in device["readouts"] if r["site"] in (0, 2)]
    device["pumps"] = [r for r in device["pumps"] if r["site"] == 2]
    source = [op for op in endpoint["source"]["code"] if "measure" in op or "reset" in op]
    assert [next(iter(op)) for op in source] == ["measure", "reset"]
    for op in source:
        next(iter(op.values()))["ion"] = 0
    endpoint.update(initial=[1], trips=[], source=dict(qubits=1, bits=1, code=source))

    paths = device["base"]["geometry"]["paths"]
    exit_path = next(i for i, p in enumerate(paths) if (p["src"], p["dst"]) == (0, 1))
    request["rules"].append({"eq": {"lhs": {"pathUse": {"path": exit_path}},
                                    "rhs": {"base": {"expression": {"const": {"value": 0}}}}}})
    greedy = certify(request, checker=JOINT_ENDPOINT)
    assert (greedy["status"], greedy["stage"], greedy["placement"]) == ("stage-unreachable", 1, [0])
    optimum = certify(request, checker=JOINT_ITINERARY)
    assert (optimum["status"], optimum["stageEvents"], optimum["final"]) == ("routed", [1, 0], [2])

    # If measurement is possible only at the dead end, neither route can reach the reset.
    device["readouts"] = [r for r in device["readouts"] if r["site"] == 0]
    assert certify(request, checker=JOINT_ITINERARY)["status"] == "unreachable"


@verification_session()
def test_joint_proposal_recovers_before_native_compilation(tmp_path):
    from qccd.cert.compile import compile_dir
    from qccd.cert.examples import device
    from qccd.cert.planner import NoPlan, propose
    from qccd.distributed.continuous import native_route_groups

    paths = [dict(src=1, dst=dest, via=[], channel=i, waveform=0) for i, dest in enumerate((0, 2))]
    hardware = device("Fork", [("left", 2), ("entry", 1), ("right", 2)], paths, [2, 2], [(0, 7), (2, 8)])
    native = hardware["device"]
    native["pumps"] = [pump for pump in native["pumps"] if pump["site"] == 2]
    qasm = 'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[1];\ncreg c[1];\nmeasure q[0] -> c[0];\nreset q[0];\n'
    source = tmp_path / "readout.qasm"
    source.write_text(qasm)
    evidence = {}
    plan = propose(hardware, [], source, initial=[1], joint_rules=[], route_evidence=evidence)
    assert (evidence["stageFailure"]["stage"], evidence["stageFailure"]["placement"]) == (1, [0])
    assert evidence["receipt"]["final"] == [2] and evidence["receipt"]["events"] == 1
    compiled = compile_dir(tmp_path / "native", hardware, [], qasm, profile="qiskit", route_plan=plan)
    assert native_route_groups(compiled.execution, packets=True) == plan["transports"]
    assert compiled.execution["initial"] == [1]
    native["readouts"] = [r for r in native["readouts"] if r["site"] == 0]
    with pytest.raises(NoPlan, match="complete itinerary"):
        propose(hardware, [], source, initial=[1], joint_rules=[])
