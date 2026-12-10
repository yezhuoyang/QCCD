import json
import math
import random
from copy import deepcopy
from zipfile import ZipFile

import pytest

from qccd.cert.toolchain import available
from qccd.distributed.admission import BRIDGE, BRIDGE_CONNECTIVITY, certify, checker_hash, run_bytes
from qccd.distributed.boundary_replay import simulate_network
from qccd.distributed.circuit import compile_circuit
from qccd.distributed.circuit_replay import check_clifford, check_inputs, simulate_output, simulate_process
from qccd.distributed.continuous import certify_network
from qccd.site.distributed import CIRCUITS, example


def line(n):
    return {"routing": "bridge", "capacity": [1]*n, "slots": [1]*n, "homes": list(range(n)),
            "links": [{"a": m, "b": m+1, "channel": m} for m in range(n-1)],
            "singleNs": 10000, "localCxNs": 550000, "remoteCxNs": 1602000}


@pytest.mark.parametrize("width", [3, 4, 6])
def test_relays_preserve_entangled_data_in_both_directions(width):
    src = f"qreg q[{width}]; cx q[{width-1}],q[0]; h q[1]; cx q[0],q[{width-1}];"
    run = compile_circuit(src, line(width))
    assert run["routing"]["cxSpans"] == [4*(width-2)]*2
    assert all(abs(a-b) == 1 for g in run["sourceGates"] if g["name"] == "CX"
               for a, b in [g["wires"]])
    assert check_clifford(run)["choiStabilizers"] == 2*width
    if width <= 4:
        assert simulate_output(run)[0] == pytest.approx(1)


def test_relay_selection_uses_channel_load_and_allocates_a_spare_data_seat():
    machine = line(4)
    machine["links"] = [dict(a=a, b=b, channel=i) for i, (a,b) in enumerate(
        [(0,1), (1,3), (0,2), (2,3)])]
    run = compile_circuit("qreg q[4]; cx q[0],q[3]; cx q[0],q[3];", machine)
    assert [run["sourceGates"][i]["wires"] for i in (0,4)] == [[0,1],[0,2]]
    spare = dict(line(3), homes=[0,2])
    borrowed = compile_circuit("qreg q[2]; h q[1]; cx q[0],q[1];", spare)
    assert borrowed["machine"]["homes"] == [0,2,1]
    assert check_clifford(borrowed)["choiStabilizers"] == 6
    assert simulate_output(borrowed)[0] == pytest.approx(1)
    broken = dict(spare, capacity=[1,0,1])
    with pytest.raises(ValueError, match="no optical path"):
        compile_circuit("qreg q[2]; cx q[0],q[1];", broken)
    auto = line(4)
    del auto["homes"]
    placed = compile_circuit("qreg q[4]; cx q[0],q[1]; cx q[0],q[2]; cx q[0],q[3];", auto)
    assert max(placed["routing"]["cxSpans"]) == 4
    assert check_clifford(placed)["choiStabilizers"] == 8


def test_random_tree_and_mesh_designs_restore_arbitrary_relay_data():
    rng = random.Random(117)
    for n in range(3, 10):
        for mesh in (False, True):
            machine = line(n)
            links = {(rng.randrange(b), b) for b in range(1, n)}
            if mesh:
                links.update(tuple(sorted(rng.sample(range(n), 2))) for _ in range(n))
            machine["links"] = [dict(a=a, b=b, channel=rng.randrange(3)) for a,b in sorted(links)]
            width = rng.randrange(2, n+1)
            machine["homes"] = rng.sample(range(n), width)
            gates = [f"cx q[{u}],q[{v}];" for u,v in (rng.sample(range(width), 2) for _ in range(4))]
            gates.insert(2, "s q[0];")
            source = f"qreg q[{width}]; h q[0]; " + " ".join(gates)
            run = compile_circuit(source, machine, seed=n)
            assert check_clifford(run)["choiStabilizers"] == 2*len(run["machine"]["homes"])
            assert run["machine"]["homes"][:width] == machine["homes"]
            if n <= 5:
                phase = compile_circuit(source.replace("s q[0]", "t q[0]"), machine, seed=n)
                assert simulate_output(phase)[0] == pytest.approx(1)


def test_large_placement_search_recovers_a_feasible_optical_component():
    from qccd.distributed.bridge import check_routing, routed_source

    machine = dict(line(4), capacity=[2]*4, links=[dict(a=2, b=3, channel=0)])
    del machine["homes"]
    source = "qreg q[5]; cx q[0],q[1]; cx q[1],q[2];"
    run = compile_circuit(source, machine)
    assert run["routing"]["placement"]["recovery"] == "region-packing"
    assert set(run["machine"]["homes"][:3]) == {2,3}
    assert check_clifford(run)["choiStabilizers"] == 10
    earlier, used, route = routed_source(source, machine, pack_regions=False)
    assert route["placement"]["recovered"] and "recovery" not in route["placement"]
    check_routing(dict(source=earlier, machine=used, routing=route))


def test_factored_statevectors_merge_wires_using_the_same_relay():
    def star(width):
        machine = dict(line(width), links=[dict(a=i, b=4, channel=i) for i in range(4)])
        source = f"qreg q[{width}]; h q[0]; t q[0]; cx q[0],q[1]; cx q[2],q[3];"
        return compile_circuit(source, machine)

    wide = star(9)
    result = simulate_process(wide)
    assert result["statevectorComponents"] == 5 and result["largestStatevectorComponent"] == 5
    assert result["processFidelity"] == pytest.approx(simulate_output(star(5))[0], abs=1e-12)
    late = deepcopy(wide)
    late["jobs"][0]["startNs"] = max(j["endNs"] for j in late["jobs"])+1
    with pytest.raises(ValueError, match="differs from source"):
        simulate_process(late)
    connected = "qreg q[9]; " + " ".join(f"cx q[{i}],q[{i+1}];" for i in range(8))
    with pytest.raises(ValueError, match="eight wires per interacting component"):
        simulate_process(compile_circuit(connected, line(9)))


def test_routing_preserves_original_input_and_rejects_an_edited_program():
    run = example("bridge")
    assert simulate_output(run)[0] == pytest.approx(1)
    for field in ("source", "cxSpans"):
        changed = deepcopy(run)
        changed["routing"][field] = "qreg q[3]; cx q[2],q[0];" if field == "source" else [3]
        with pytest.raises(ValueError, match="disagree"):
            check_inputs(changed)
    failed = compile_circuit(run["routing"]["source"], run["machine"], seed=4, attempt_limit=1)
    assert failed["status"] == "timeout"
    assert (failed["sourceGate"], failed["loweredGate"], failed["relayStep"]) == (3, 4, 1)


def test_independent_bridges_overlap_factory_preparation_on_the_same_machine():
    from qccd.site.distributed import parallel_relay_trials

    times = parallel_relay_trials(range(8))
    assert all(chosen < shortest for shortest, chosen in times)
    assert times[0] == (44_927_891, 30_994_765)


@pytest.mark.skipif(not available(), reason="requires QCCDCert")
def test_lean_refuses_a_bridge_that_fails_to_restore_the_relay():
    run = compile_circuit("qreg q[3]; cx q[0],q[2];", line(3))
    run["source"] = run["source"].rsplit("cx ", 1)[0]
    run["routing"]["cxSpans"] = [3]
    with pytest.raises(ValueError, match="relay CNOT segment changes the source map"):
        certify(run, checker=BRIDGE)


@pytest.mark.skipif(not available(), reason="requires QCCDCert")
def test_lean_refuses_an_equivalent_bridge_on_a_missing_optical_link():
    run = example("bridge")
    run["machine"]["links"].pop()
    with pytest.raises(ValueError, match="undeclared link"):
        certify(run, checker=BRIDGE_CONNECTIVITY)


def test_archived_native_relay_run_checks_original_source_and_all_returns():
    import hashlib

    run = example("bridge")
    path = json.loads((CIRCUITS / "bridge-path.json").read_bytes())
    assert path["wirePaths"] == [[0, 1, 2]]
    assert path["synthesisTheorem"] == "QCCD.Distributed.BridgeConnectivity.verified_synthesis"
    assert path["pathTheorem"] == "QCCD.Distributed.BridgePath.four_sweeps"
    assert path["neighborTheorem"] == "QCCD.Distributed.BridgePath.program_neighbors"
    assert path["lengthTheorem"] == "QCCD.Distributed.BridgePath.program_length"
    assert path["checker_sha256"] == checker_hash(BRIDGE_CONNECTIVITY)
    assert path["run_sha256"] == hashlib.sha256(run_bytes(run)).hexdigest()
    with ZipFile(CIRCUITS / "bridge.zip") as archive:
        assert json.loads(archive.read("source-run.json")) == run
        record = json.loads(archive.read("native-programs.json"))
    proof = certify_network(run, record["targets"], record["endpointClock"], cached=record["networkSemantics"])
    assert proof["sourceRouting"] == {"sourceGates": 5, "loweredGates": 8, "addedRelayIons": 0,
                                      "theorem": "QCCD.Distributed.Bridge.native_source"}
    assert proof["layoutRoutes"]["cases"][0]["roundTrips"] == 8
    replay = simulate_network(run, proof)
    assert replay["branchProbability"] == pytest.approx(1/256)
    assert replay["processFidelity"] == pytest.approx(1)


def test_load_aware_native_schedule_finishes_before_shared_relay_baseline():
    from qccd.site.distributed import parallel_relay_run

    finish = []
    for policy in ("shortest", "load-aware"):
        run = parallel_relay_run(0, policy)
        with ZipFile(CIRCUITS / f"parallel-relays-{policy}.zip") as archive:
            record = json.loads(archive.read("native-programs.json"))
            assert json.loads(archive.read("source-run.json")) == run
        clock = record["endpointClock"]
        proof = certify_network(run, record["targets"], clock, cached=record["networkSemantics"])
        assert proof["layoutRoutes"]["cases"][0]["roundTrips"] == 16
        assert simulate_network(run, proof)["branchProbability"] == pytest.approx(1/65536)
        finish.append(max(t + e["ns"] for e,t in zip(clock["nodes"], clock["starts"], strict=True)
                          if e["kind"] == "done"))
    assert finish == [40_327_891, 29_030_765]


def test_relay_archive_covers_all_eight_bit_feedback_records():
    from itertools import product

    with ZipFile(CIRCUITS / "bridge-readouts.zip") as archive:
        summary = json.loads(archive.read("summary.json"))
        assert json.loads(archive.read("source-run.json")) == example("bridge")
    rows = summary["branches"]
    assert [tuple(r["bits"]) for r in rows] == list(product((0, 1), repeat=8))
    assert summary["semantics"]["channelTheorem"] == "QCCD.Distributed.NetworkBatch.complete_channel"
    assert summary["semantics"]["sourceRouting"]["sourceGates"] == 5
    assert all(c["roundTrips"] == 8 for c in summary["semantics"]["layoutRoutes"]["cases"])
    assert all(r["networkReplay"]["processFidelity"] == pytest.approx(1) for r in rows)
    assert math.fsum(r["networkReplay"]["branchProbability"] for r in rows) == pytest.approx(1)
