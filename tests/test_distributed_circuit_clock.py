import copy
import json
import itertools
from pathlib import Path

import pytest

pytest.importorskip("numpy")

from qccd.cert.toolchain import available
from qccd.distributed.__main__ import main
from qccd.distributed.admission import CIRCUIT_CLOCK, certify, verification_session
from qccd.distributed.circuit import MEAN_PAIR_NS, compile_circuit, usable_slots
from qccd.distributed.circuit_clock import certify_dispatch, plan_circuit, port_witness
from qccd.distributed.circuit_replay import simulate_output
from qccd.distributed.continuous import initial_sites, projections
from qccd.distributed.endpoints import layouts


EVIDENCE = Path(__file__).resolve().parents[1] / "qccd/site/compiled/distributed"


def mixed():
    return ((EVIDENCE / "ghz.qasm").read_text(),
            json.loads((EVIDENCE / "mixed-ghz.machine.json").read_bytes()))


def crowded():
    machine = Path(__file__).resolve().parents[1] / "examples/distributed/crowded-racetrack.machine.json"
    return (EVIDENCE / "ghz.qasm").read_text(), json.loads(machine.read_bytes())


def cut_hub(edge):
    path = Path(__file__).resolve().parents[1] / "examples/distributed/h-tree.machine.json"
    machine = json.loads(path.read_bytes())
    hub, chain = machine["endpoints"][0], machine["endpoints"][3]
    hub["ports"] = ["NW", "NE"]
    geom = hub["architecture"]["geometry"]
    geom["segments"] = [s for s in geom["segments"] if s["id"] != edge]
    return dict(machine, endpoints=[hub, chain], slots=[2, 1], homes=[0, 1], capacity=[1, 1],
                factoryLanes=[[4, 8], [2]], links=[dict(a=0, b=1, channel=0)])


def test_disconnected_factory_falls_back_without_renumbering_ports_or_lanes():
    source = 'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[2];\ncx q[0],q[1];'
    for edge, slot in [("NW_Left", 1), (None, 0)]:
        run = compile_circuit(source, cut_hub(edge), seed=2)
        assert run["jobs"][0]["prep"]["slots"] == [slot, 0]
        assert simulate_output(run)[0] == pytest.approx(1)
    machine = cut_hub("Store_Gate")
    with pytest.raises(ValueError, match="shuttle route through Store to Gate"):
        compile_circuit(source, machine)
    local = compile_circuit(source.replace("cx q[0],q[1];", "h q[0];"), machine)
    assert local["jobs"][0]["prep"] is None


@verification_session()
def test_rail_cut_binds_native_geometry_source_and_parked_ports():
    from qccd.distributed.admission import NATIVE_RAIL_CUT, NATIVE_RAIL_SUBMISSION
    from qccd.distributed.circuit import source_gates
    from qccd.distributed.native_rails import rail_cut
    from qccd.distributed.optical_cut import OpticalPlacementError, verify_cut

    source = 'OPENQASM 2.0; include "qelib1.inc"; qreg q[2]; h q[0]; cx q[0],q[1];'
    args = source_gates(source)
    broken = cut_hub("NW_Left")
    assert rail_cut(source, broken, *args) is None
    parked = dict(broken, reservedWorkPorts=[[0], [0]])
    with pytest.raises(OpticalPlacementError) as exc:
        rail_cut(source, parked, *args)
    witness = exc.value.witness
    assert verify_cut(witness)["railCuts"] == [dict(module=0, slots=[0], blockedJourneys=[["NW", "Store"]])]
    altered = copy.deepcopy(witness)
    altered["boundaries"][0]["nativeGeometry"]["paths"].pop()
    with pytest.raises(ValueError, match="translated QCCDCert geometry"):
        verify_cut(altered)
    crossing = copy.deepcopy(witness)
    crossing["boundaries"][0]["gateSide"].remove("NE")
    with pytest.raises(ValueError, match="declared rails"):
        certify(crossing, checker=NATIVE_RAIL_CUT)
    repaired = dict(cut_hub(None), reservedWorkPorts=[[0], [0]])
    packet = dict(source=source, inputs=[dict(machine=repaired, cut=witness)],
                  minimizeRelayPairs=False, bellBoundNs=5_000_000)
    with pytest.raises(ValueError, match="declared rails"):
        certify(packet, checker=NATIVE_RAIL_SUBMISSION)
    local = source.replace("cx q[0],q[1];", "h q[1];")
    assert rail_cut(local, parked, *source_gates(local)) is None
    candidate = dict(cut_hub("Store_Gate"), routing="bridge")
    del candidate["homes"]
    with pytest.raises(OpticalPlacementError) as free:
        rail_cut(source, candidate, *args)
    assert verify_cut(free.value.witness)["routingTheorem"].endswith(".no_routed_placement")
    assert rail_cut(source, dict(candidate, capacity=[2, 1]), *args) is None


@pytest.mark.skipif(not available(), reason="requires a built QCCDCert")
def test_round_port_uses_the_uncut_branch_of_the_actual_floorplan():
    from qccd.distributed.sequence_synthesis import plan_native_rounds

    source = "qreg q[2]; cx q[0],q[1];"
    machine = cut_hub("NW_Left")
    proof = plan_native_rounds(source, machine)
    hub = next(axis for axis in proof["resourceUsage"] if axis["resource"] == "factory 0")
    assert proof["portAllocations"][0]["disconnectedSlots"] == [0]
    assert hub["capacity"] == hub["issueCapacity"] == 1
    assert hub["portAssignments"] == [dict(round=0, gate=0, slot=1, lane=8)]


def test_placement_and_relay_routing_avoid_a_cut_factory():
    source = "qreg q[2]; h q[0]; cx q[0],q[1];"
    machine = cut_hub("Store_Gate")
    broken, chain = machine["endpoints"]
    diamond = dict(machine, endpoints=[chain, broken, chain, chain], capacity=[1]*4,
                   slots=[1, 2, 1, 1], factoryLanes=[[0], [4, 8], [0], [0]], homes=[0, 3],
                   links=[dict(a=a, b=b, channel=i) for i, (a, b) in
                          enumerate([(0, 1), (1, 3), (0, 2), (2, 3)])])
    direct = compile_circuit(source, diamond, optimize_placement=True)
    assert 1 not in direct["machine"]["homes"]
    relay = compile_circuit(source, dict(diamond, routing="bridge"))
    assert relay["machine"]["homes"] == [0, 3, 2]
    for run in (direct, relay):
        assert simulate_output(run)[0] == pytest.approx(1)


@pytest.mark.skipif(not available(), reason="requires a built QCCDCert")
def test_transport_cut_and_directed_walks_bind_to_the_native_geometry():
    from qccd.distributed.admission import FACTORY_PORTS

    machine = cut_hub("NW_Left")
    rows = port_witness(layouts(machine), usable_slots(machine))
    with verification_session():
        def check(allocations):
            return certify(dict(machine=machine, portAllocations=allocations), checker=FACTORY_PORTS)
        hub = check(rows)["portAllocations"][0]
        assert hub["reachablePorts"] == ["NE"] and hub["blockedJourneys"] == [["NW", "Store"]]
        assert hub["slots"] == [1] and hub["disconnectedSlots"] == [0]
        crossed = copy.deepcopy(rows)
        native = crossed[0]["nativeGeometry"]
        ids = [s["name"] for s in native["sites"]]
        native["paths"].append(dict(native["paths"][0], src=ids.index("NW"), dst=ids.index("Store"), via=[]))
        with pytest.raises(ValueError, match="crosses the claimed endpoint cut"):
            check(crossed)
        short = copy.deepcopy(rows)
        short[0]["nativeJourneys"][0]["legs"][0] = []
        with pytest.raises(ValueError, match="misses its waypoint"):
            check(short)


def test_crowded_factory_retains_independent_lanes_and_seats_the_data_ion():
    source, machine = crowded()
    optimized = compile_circuit(source, machine, seed=2)
    baseline = compile_circuit(source, dict(machine, factoryPortPolicy="ordered"), seed=2)
    assert optimized["machine"]["factoryPortPolicy"] == "lane-aware"
    assert usable_slots(optimized["machine"])[1] == [0, 2]
    assert usable_slots(baseline["machine"])[1] == [0, 1]
    assert initial_sites(projections(optimized)[1]) == ("S4", "S2", "S6")
    assert optimized["jobs"][-1]["endNs"] < baseline["jobs"][-1]["endNs"]
    assert simulate_output(optimized)[0] == pytest.approx(1)


def test_port_allocation_matches_every_feasible_subset_on_small_layouts():
    from dataclasses import replace

    _, machine = crowded()
    layout = layouts(machine)[1]
    for mask, lanes in itertools.product(range(8), itertools.product([2, 7, 9], repeat=3)):
        seats = ["S0"] + [p for i, p in enumerate(layout.ports) if mask & (1 << i)]
        endpoint = replace(layout, resident_sites=tuple(seats))
        for n in range(len(seats) + 1):
            chosen = endpoint.available_slots(3, n, lanes)
            scores = [(len(work), len({lanes[i] for i in work}))
                      for k in range(4) for work in itertools.combinations(range(3), k)
                      if len(set(seats) - {layout.ports[i] for i in work}) >= n]
            assert len(chosen) == max(count for count, _ in scores)
            assert len({lanes[i] for i in chosen}) == max(count for _, count in scores)
            assert len(set(endpoint.initial(range(n), chosen))) == n + len(chosen)


def test_portable_design_embeds_all_modules_and_archived_factory_times(tmp_path):
    from zipfile import ZipFile
    from qccd.distributed.continuous import render_machine_design, render_timed_modules, replay_targets
    from test_distributed import machine_of

    with ZipFile(EVIDENCE / "mixed-ghz.zip") as evidence:
        run = json.loads(evidence.read("source-run.json"))
        record = json.loads(evidence.read("native-programs.json"))
    targets, clock = record["targets"], record["endpointClock"]
    _, prepared = replay_targets(run, targets)
    frames = tmp_path / "frames"
    view = render_timed_modules(run, targets, prepared, frames, clock["nodes"], clock["starts"])
    page = render_machine_design(run, frames, view, tmp_path / "machine.html").read_text(encoding="utf-8")
    model = machine_of(page)
    assert [m["architecture"] for m in model["modules"]] == ["chain4", "race8", "ring6d"]
    assert [(p["start"], p["end"]) for p in model["pairs"]] == [
        (t, t + node["ns"]) for node, t in zip(clock["nodes"], clock["starts"], strict=True)
        if node["kind"] == "factory"]
    assert "__FOOTER__" not in page and "<iframe" not in page


def test_plan_is_independent_of_optical_observations(monkeypatch):
    def sampled(*_):
        pytest.fail("the planner sampled a herald")

    monkeypatch.setattr("qccd.distributed.circuit.timed_attempt", sampled)
    source, machine = mixed()
    plan = plan_circuit(source, machine)
    assert len(plan["candidates"]) == 4 and "jobs" not in plan
    forged = copy.deepcopy(plan)
    forged["candidates"][1]["choices"][2]["slots"][0] ^= 1
    with pytest.raises(ValueError, match="pre-herald optimizer"):
        certify_dispatch(forged)


@pytest.mark.skipif(not available(), reason="requires a built QCCDCert")
def test_certified_clock_cli_forecast_execution_and_invalid_order(tmp_path, capsys):
    path = tmp_path / "plan.json"
    with verification_session():
        assert main(["compile-circuit", str(EVIDENCE / "ghz.qasm"), str(EVIDENCE / "mixed-ghz.machine.json"),
                     "--plan-only", "--out", str(path)]) == 0
        bundle = json.loads(path.read_bytes())
        assert main(["check-circuit", str(path)]) == 0
        schedule = bundle["schedule"]
        assert schedule["policy"] == "source-prefetch"
        assert [g["prepareNs"] for g in schedule["gates"]] == [None, 0, 0]
        schedule["gates"][2]["readyNs"] += 1
        path.write_text(json.dumps(bundle))
        assert main(["check-circuit", str(path)]) == 1
        assert "saved forecast differs" in capsys.readouterr().err

        run = compile_circuit(*mixed(), seed=2)
        proof = certify_dispatch(run)
        assert proof["comparison"] == run["comparison"]
        assert proof["rows"][-1][-1] == 6395696
        proposals = bundle["candidates"]
        choices = proposals[-1]["choices"]
        proposals[-1]["choices"] = list(reversed(choices))
        with pytest.raises(ValueError, match="shared wire"):
            certify(dict(machine=run["machine"], source=run["source"], sourceGates=run["sourceGates"],
                         portAllocations=port_witness(layouts(run["machine"]), usable_slots(run["machine"])),
                         pairNs=MEAN_PAIR_NS, candidates=proposals, jobs=None), checker=CIRCUIT_CLOCK)


@pytest.mark.skipif(not available(), reason="requires a built QCCDCert")
def test_port_certificate_checks_seats_lanes_and_every_gate_binding():
    source, machine = crowded()
    plan = plan_circuit(source, machine)
    m = plan["machine"]
    with verification_session():
        receipt = certify_dispatch(plan)["portAllocations"][1]
        assert receipt["availableLanes"] == receipt["maximumLanes"] == 2
        assert receipt["dataSites"] == ["S4"]
        assert receipt["optimalityTheorem"].endswith(".optimal")
        w = dict(source=source, sourceGates=plan["sourceGates"], machine=m, candidates=plan["candidates"],
                 jobs=None, pairNs=MEAN_PAIR_NS, portAllocations=port_witness(layouts(m), usable_slots(m)))
        for slots, error in [([0, 1], "lane idle"), ([0, 1, 2], "displace"), ([1, 2], "verified lane-aware")]:
            w["portAllocations"][1]["slots"] = slots
            with pytest.raises(ValueError, match=error):
                certify(w, checker=CIRCUIT_CLOCK)
        w["portAllocations"][1]["slots"] = [0, 2]
        next(c for c in w["candidates"][-1]["choices"] if c["id"] == 2)["slots"][0] = 1
        with pytest.raises(ValueError, match="outside the seated allocation"):
            certify(w, checker=CIRCUIT_CLOCK)
