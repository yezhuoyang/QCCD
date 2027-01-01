import json
from pathlib import Path

import pytest

from qccd.distributed.admission import run_bytes
from qccd.distributed.circuit import source_gates
from qccd.distributed.sequence_synthesis import candidate_libraries, check_synthesis, parallel_batches


EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "distributed"


def cx(a, b):
    return dict(name="CX", wires=[a, b])


def test_critical_priority_saves_a_round_on_optically_shared_links():
    from qccd.distributed.sequence_synthesis import bell_priorities

    source = (EXAMPLES / "critical-bell-chain.qasm").read_text()
    machine = json.loads((EXAMPLES / "critical-bell-chain.machine.json").read_bytes())
    gates = source_gates(source)[1]
    priorities = bell_priorities(gates, machine["homes"])
    assert priorities == [4, 3, 1, 3, 2, 1]
    assert len(parallel_batches(gates, machine, 64)) == len(parallel_batches(gates, machine, 64, late=True)) == 5
    rounds = parallel_batches(gates, machine, 64, priorities=priorities)
    assert rounds == [[0, 3], [1], [4], [2, 5]]
    evidence = {}
    candidate_libraries(source, machine, 64, 2, parallel=True, critical=True, batch_evidence=evidence)
    assert evidence["witness"]["rounds"] == rounds
    assert evidence["receipt"]["bellDepth"] == len(rounds)
    assert evidence["receipt"]["proposedBellLayers"] == len(rounds)
    assert evidence["receipt"]["depthTheorem"] == "QCCD.Distributed.BellDepth.minimum_depth"
    assert evidence["receipt"]["theorem"] == "QCCD.Distributed.RoundResources.combined_bound"
    assert evidence["receipt"]["minimumLayersAttained"]


def test_critical_paths_propagate_through_local_gates_and_are_checked_against_the_placement():
    from qccd.distributed.admission import BELL_DEPTH, certify, verification_session
    from qccd.distributed.circuit import gates_qasm
    from qccd.distributed.sequence_synthesis import bell_priorities

    # The two remote calls touch distinct wires. The intervening local CX connects their paths.
    gates = [cx(0, 1), cx(1, 2), dict(name="H", wires=[2]), cx(2, 3)]
    homes = [0, 1, 1, 2]
    priorities = bell_priorities(gates, homes)
    assert priorities == [2, 1, 1, 1]
    source = gates_qasm(4, gates)
    packet = dict(source=source, issuedSource=source, homes=homes, rounds=[[0], [1, 2, 3]],
                  blockLimit=8, priorities=priorities)
    with verification_session():
        assert certify(packet, checker=BELL_DEPTH)["bellDepth"] == 2
        with pytest.raises(ValueError, match="Bell priorities differ"):
            certify(dict(packet, priorities=[1, 1, 1, 1]), checker=BELL_DEPTH)
        with pytest.raises(ValueError, match="Bell priorities differ"):
            certify(dict(packet, homes=[0, 0, 0, 0]), checker=BELL_DEPTH)
        with pytest.raises(ValueError, match="dependent remote calls"):
            certify(dict(packet, rounds=[[0, 1, 2, 3]], blockLimit=64), checker=BELL_DEPTH)
        assert certify(dict(packet, homes=[0]*4, priorities=[0]*4), checker=BELL_DEPTH)["bellDepth"] == 0


def test_critical_order_preserves_every_wire_with_local_and_remote_ties():
    from itertools import permutations
    from qccd.distributed.sequence_synthesis import bell_priorities

    machine = dict(homes=[0, 1, 1, 2], slots=[1, 2, 1], factoryLanes=[[0], [0, 1], [0]],
                   links=[dict(a=0, b=1, channel=0), dict(a=1, b=2, channel=1)])
    gates = [cx(0, 1), cx(2, 3), cx(1, 2), dict(name="H", wires=[2]), cx(0, 1)]
    for program in permutations(gates):
        depths = bell_priorities(program, machine["homes"])
        groups = parallel_batches(program, machine, 64, priorities=depths)
        issued = [i for row in groups for i in row]
        for q in range(4):
            assert [i for i in issued if q in program[i]["wires"]] == [
                i for i, gate in enumerate(program) if q in gate["wires"]]


def test_round_capacity_proof_binds_the_circuit_reserved_lanes_and_shared_channels(tmp_path):
    from zipfile import ZipFile
    from qccd.distributed.admission import ROUND_RESOURCES, certify, verification_session
    from qccd.distributed.sequence_synthesis import plan_native_rounds

    source = (EXAMPLES / "critical-bell-chain.qasm").read_text()
    machine = json.loads((EXAMPLES / "critical-bell-chain.machine.json").read_bytes())
    file = tmp_path / "rounds.zip"
    with verification_session():
        checked = plan_native_rounds(source, machine, proof_out=file)
        assert (checked["bellDepth"], checked["resourceLowerBound"], checked["proposedBellLayers"]) == (4, 3, 4)
        early = plan_native_rounds(source, machine, order="early")
        assert early["proposedBellLayers"] == 5 and not early["minimumLayersAttained"]
        with ZipFile(file) as z:
            packet = json.loads(z.read("witness.json"))
            assert json.loads(z.read("machine.json")) == packet["machine"]
            assert z.read("input.qasm").decode() == source
        installed = packet["machine"]
        shared = dict(installed, links=[dict(e, channel=0) for e in installed["links"]])
        with pytest.raises(ValueError, match="capacity of channel 0"):
            certify(dict(packet, machine=shared), checker=ROUND_RESOURCES)
        ports = [*installed["reservedWorkPorts"][:-1], []]
        with pytest.raises(ValueError, match="capacity of factory 4"):
            certify(dict(packet, machine=dict(installed, reservedWorkPorts=ports)), checker=ROUND_RESOURCES)
        with pytest.raises(ValueError, match="different original circuit"):
            certify(dict(packet, originalSource=source.replace("cx", "cz")), checker=ROUND_RESOURCES)
        serial = plan_native_rounds(source, shared)
        assert (serial["bellDepth"], serial["resourceLowerBound"], serial["proposedBellLayers"]) == (4, 6, 6)
        assert serial["minimumLayersAttained"] and serial["layerLowerBound"] == 6


def test_h_tree_factory_width_and_feedback_budget_independently_bound_rounds():
    from qccd.distributed.admission import verification_session
    from qccd.distributed.circuit import gates_qasm
    from qccd.distributed.sequence_synthesis import plan_native_rounds

    machine = json.loads((EXAMPLES / "h-tree.machine.json").read_bytes())
    machine["homes"] = [0, 0, 1, 2]
    machine["capacity"][0] = 2
    source = gates_qasm(4, [cx(0, 2), cx(1, 3)])
    one_lane = dict(machine, factoryLanes=[[0]*4, *machine["factoryLanes"][1:]])
    with verification_session():
        for design, limit, layers, resource in ((machine, 64, 1, "factory 0"), (one_lane, 64, 2, "factory 0"),
                                                (machine, 63, 2, "signed bank")):
            proof = plan_native_rounds(source, design, limit)
            assert proof["bellDepth"] == 1
            assert proof["proposedBellLayers"] == proof["resourceLowerBound"] == layers
            assert next(r for r in proof["resourceUsage"] if r["resource"] == resource)["minimumRounds"] == layers


def test_rounds_distinguish_installed_lanes_resident_seats_and_selected_ports(tmp_path):
    from zipfile import ZipFile

    from qccd.distributed.admission import ROUND_RESOURCES, certify, verification_session
    from qccd.distributed.circuit import compile_circuit, gates_qasm
    from qccd.distributed.circuit_replay import simulate_output
    from qccd.distributed.sequence_synthesis import plan_native_rounds

    base = json.loads((EXAMPLES / "crowded-racetrack.machine.json").read_bytes())
    base.update(homes=[0, 1, 1, 2], capacity=[1, 2, 1])
    source = gates_qasm(4, [cx(0, 1), cx(2, 3)])
    archive = tmp_path / "rounds.zip"
    with verification_session():
        for seats, policy, usable, possible, rounds, finish in (
            (3, "lane-aware", 1, 1, 2, 8047612),
            (4, "ordered", 1, 2, 2, 6445612),
            (4, "lane-aware", 2, 2, 1, 5232906),
        ):
            leaf, hub, other = base["endpoints"]
            sites = ["S2", "S4", "S6", "S3"][:seats]
            machine = dict(base, factoryPortPolicy=policy, endpoints=[leaf, dict(hub, residentSites=sites), other])
            report = plan_native_rounds(source, machine, 64, proof_out=archive)
            limits = next(r for r in report["resourceUsage"] if r["resource"] == "factory 1")
            assert (limits["issueCapacity"], limits["capacity"]) == (usable, possible)
            assert report["proposedBellLayers"] == rounds
            assert report["minimumLayersAttained"] == (rounds == limits["minimumRounds"])
            assert report["portAllocations"][1]["journeyChecker"].endswith(".bindWalk")
            assert report["portCapacityTheorem"].endswith(".feasible_iff")
            issued = limits["portAssignments"]
            assert [row["gate"] for row in issued] == [0, 1]
            assert all(row["slot"] in report["portAllocations"][1]["slots"] for row in issued)
            assert all(row["lane"] == machine["factoryLanes"][1][row["slot"]] for row in issued)
            assert len({(row["round"], row["lane"]) for row in issued}) == 2
            run = compile_circuit(source, machine, seed=17)
            assert max(j["endNs"] for j in run["jobs"]) == finish
            assert simulate_output(run)[0] == pytest.approx(1)
            with ZipFile(archive) as z:
                packet = json.loads(z.read("witness.json"))
            if rounds == 2:
                with pytest.raises(ValueError, match="capacity of factory 1"):
                    certify(dict(packet, rounds=[[0, 1]]), checker=ROUND_RESOURCES)
        packet["portAllocations"][1]["nativeJourneys"][0]["legs"][0] = []
        with pytest.raises(ValueError, match="journey misses its waypoint"):
            certify(packet, checker=ROUND_RESOURCES)


def test_batch_portfolio_selects_by_native_cost_even_when_round_counts_favor_another_order(tmp_path, monkeypatch):
    from qccd.distributed import sequence_synthesis as synthesis

    source = (EXAMPLES / "critical-bell-chain.qasm").read_text()
    machine = json.loads((EXAMPLES / "critical-bell-chain.machine.json").read_bytes())
    # Exercise policy selection independently of expensive native timing calibration.
    calls = []
    def priced(source, library, path, limit, settings, *args, **kwargs):
        mode = settings.get("batchOrder", "early")
        calls.append(mode)
        path.write_text(mode)
        return {"worstBlockSumNs": {"early": 20, "late": 10, "critical": 30}[mode]}

    monkeypatch.setattr(synthesis, "link_library", priced)
    monkeypatch.setattr(synthesis, "sequence_inputs", lambda *_, **__: (source, machine, machine, None, {}))
    program = tmp_path / "winner"
    synthesis.synthesize_sequence(source, machine, program, 64, commute_independent=True)
    assert calls == ["early", "late", "critical"]
    assert program.read_text() == "late"
    calls.clear()
    synthesis.synthesize_sequence(source, machine, program, 64, batch_order=["critical", "early", "critical"])
    assert calls == ["critical", "early"]
    assert program.read_text() == "early"


def test_native_round_certificate_keeps_the_original_source_through_relay_lowering():
    from qccd.distributed.circuit import compile_circuit
    from qccd.distributed.sequence_synthesis import relay_run_inputs

    original = (EXAMPLES / "independent-before-relay.qasm").read_text()
    machine = json.loads((EXAMPLES / "relay-and-independent-cnot.machine.json").read_bytes())
    run = compile_circuit(original, machine, seed=2)
    declared, route = relay_run_inputs(original, machine, run)
    library, = candidate_libraries(run["source"], run["machine"], 64, 2, parallel=True, critical=True)
    synthesis = dict(machine=declared, seed=2, blockLimit=64, parallelBatches=True, batchOrder="critical",
                     relayPlacement=dict(inputMachine=machine, run=run))
    request = dict(source=original, sourceOrder=dict(source=run["source"]), routedProgram=route, synthesis=synthesis)
    evidence = {}
    check_synthesis(request, run_bytes(declared), library, batch_evidence=evidence)
    assert evidence["witness"]["originalSource"] == original
    assert evidence["receipt"]["bridge"]["addedRelayIons"] == 1
    assert evidence["receipt"]["bridge"]["sourceGates"] == 2


def test_lean_rejects_exchanging_dependent_relay_hops_or_changing_the_lowering():
    from qccd.distributed.admission import ROUTED_SEQUENCE, certify, verification_session
    from qccd.distributed.bridge import installed_route
    from qccd.distributed.circuit import compile_circuit, gates_qasm

    source = (EXAMPLES / "independent-before-relay.qasm").read_text(encoding="utf-8")
    machine = json.loads((EXAMPLES / "relay-and-independent-cnot.machine.json").read_bytes())
    installed = compile_circuit(source, machine, seed=2)["machine"]
    route = installed_route(source, installed)
    width, gates = source_gates(route["source"])
    wrong = [gates[i] for i in [0, 2, 1, 3, 4]]
    request = dict(source=source, routedProgram=route, sourceOrder=dict(source=route["source"]),
                   issuedSource=gates_qasm(width, wrong))
    with verification_session():
        with pytest.raises(ValueError, match="changes a wire dependency"):
            certify(request, checker=ROUTED_SEQUENCE)
        with pytest.raises(ValueError, match="different relay lowering"):
            certify(dict(request, sourceOrder=dict(source=source)), checker=ROUTED_SEQUENCE)


def test_machine_synthesizes_one_parallel_word_for_three_source_rounds():
    source = (EXAMPLES / "independent-source.qasm").read_text()
    machine = json.loads((EXAMPLES / "feedback-parallel.machine.json").read_bytes())
    gates = source_gates(source)[1]
    assert parallel_batches(gates, machine, 64) == [[0, 6, 1, 7], [2, 8, 3, 9], [4, 10, 5, 11]]
    library, = candidate_libraries(source, machine, 64, 2, parallel=True)
    run, = library
    assert run["sourceGates"] == [gates[i] for i in (0, 6, 1, 7)]
    request = dict(source=run["source"], sourceOrder=dict(source=source),
                   synthesis=dict(machine=machine, seed=2, blockLimit=64, parallelBatches=True))
    check_synthesis(request, run_bytes(machine), library)
    with pytest.raises(ValueError, match="original gate-order witness"):
        check_synthesis(dict(request, synthesis=dict(request["synthesis"], parallelBatches=False)),
                        run_bytes(machine), library)
    with pytest.raises(ValueError, match="differ from the source"):
        check_synthesis(dict(request, sourceOrder=dict(source=source.replace("h q[2]", "x q[2]"))),
                        run_bytes(machine), library)


def test_parallel_batches_obey_capacity_channels_signed_arm_budget_and_shared_wires():
    machine = dict(homes=[0, 0, 1, 2], slots=[2, 1, 1], factoryLanes=[[0, 1], [0], [0]],
                   links=[dict(a=0,b=1,channel=0), dict(a=0,b=2,channel=1)])
    source = [cx(0, 2), cx(0, 2), cx(1, 3), cx(1, 3)]
    assert parallel_batches(source, machine, 64) == [[0, 2], [1, 3]]
    for limited in (dict(machine, factoryLanes=[[0, 0], [0], [0]]),
                    dict(machine, reservedWorkPorts=[[1], [0], [0]]),
                    dict(machine, links=[dict(a=0,b=1,channel=1), dict(a=0,b=2,channel=1)])):
        assert parallel_batches(source, limited, 64) == [[0], [1], [2], [3]]
        assert all(len(row) == 1 for row in parallel_batches(source, limited, 64, late=True))
    assert parallel_batches(source, machine, 63) == [[0], [1], [2], [3]]
    assert all(len(row) == 1 for row in parallel_batches(source, machine, 63, late=True))
    assert parallel_batches([cx(0, 2), cx(0, 3)], machine, 64) == [[0], [1]]


def test_late_rounds_keep_dependent_local_gates_in_order_and_use_distinct_factory_lanes():
    from itertools import permutations

    machine = json.loads((EXAMPLES / "feedback-parallel.machine.json").read_bytes())
    gates = [dict(name="H", wires=[0]), cx(0, 1), dict(name="T", wires=[0]), cx(2, 3)]
    for circuit in permutations(gates):
        groups = parallel_batches(circuit, machine, 64, late=True)
        issued = [i for row in groups for i in row]
        assert sorted(issued) == list(range(len(circuit)))
        for wire in range(4):
            assert [i for i in issued if wire in circuit[i]["wires"]] == [
                i for i, g in enumerate(circuit) if wire in g["wires"]]
    shared = dict(machine, links=[dict(link, channel=0) for link in machine["links"]])
    assert all(len(group) == 1 for group in parallel_batches([cx(0, 1), cx(2, 3)], shared, 64, late=True))


def test_late_synthesis_can_hide_an_independent_request_in_the_last_relay_hop(monkeypatch):
    from qccd.distributed.circuit import compile_circuit
    from qccd.distributed import sequence_synthesis

    original = (EXAMPLES / "independent-before-relay.qasm").read_text(encoding="utf-8")
    design = json.loads((EXAMPLES / "relay-and-independent-cnot.machine.json").read_bytes())
    routed = compile_circuit(original, design, seed=2)
    source, machine = routed["source"], routed["machine"]
    gates = source_gates(source)[1]
    assert parallel_batches(gates, machine, 64, late=True) == [[1], [2], [3], [4, 0]]
    library, = candidate_libraries(source, machine, 64, 2, parallel=True, late=True)
    words = [r["sourceGates"] for r in library]
    assert [gates[1], gates[2]] in words and [gates[2], gates[3]] in words
    assert [gates[4], gates[0]] in words
    assert all(len(word) <= 2 for word in words)
    settings = dict(machine=machine, seed=2, blockLimit=64, parallelBatches=True, batchOrder="late")
    req = dict(source=source, sourceOrder=dict(source=source), synthesis=settings)
    evidence = {}
    check_synthesis(req, run_bytes(machine), library, batch_evidence=evidence)
    assert evidence["receipt"]["roundCalls"] == [1, 1, 1, 2]
    assert sum(len(r.get("portAssignments", [])) for r in evidence["receipt"]["resourceUsage"]) == 10
    assert evidence["receipt"]["windows"] == [[0, 1], [0, 2], [1, 2], [1, 3], [2, 3], [3, 4]]
    with pytest.raises(ValueError, match="differ from the source and machine"):
        check_synthesis(dict(req, synthesis={k: v for k, v in settings.items() if k != "batchOrder"}),
                        run_bytes(machine), library)
    original_windows = sequence_synthesis.batch_windows

    def omit_first_window(*args, **kwargs):
        windows = original_windows(*args, **kwargs)
        next(windows)
        yield from windows

    monkeypatch.setattr(sequence_synthesis, "batch_windows", omit_first_window)
    with pytest.raises(ValueError, match="differ from the Lean round enumeration"):
        check_synthesis(req, run_bytes(machine), library)


def test_lean_rejects_a_batch_witness_that_duplicates_or_exchanges_dependent_occurrences():
    from qccd.distributed.admission import BATCH_WINDOWS, certify, verification_session
    from qccd.distributed.circuit import gates_qasm

    gates = [cx(0, 1), cx(1, 2)]
    source = gates_qasm(3, gates)
    packet = dict(source=source, issuedSource=source, homes=[0, 1, 2], blockLimit=63)
    with verification_session():
        assert certify(dict(packet, rounds=[[0], [1]]), checker=BATCH_WINDOWS)["windows"] == [[0, 1], [1, 2]]
        with pytest.raises(ValueError, match="partition the input"):
            certify(dict(packet, rounds=[[1], [1]]), checker=BATCH_WINDOWS)
        with pytest.raises(ValueError, match="differs from the proposed rounds"):
            certify(dict(packet, rounds=[[1], [0]]), checker=BATCH_WINDOWS)
        with pytest.raises(ValueError, match="wire dependency"):
            certify(dict(packet, rounds=[[1], [0]], issuedSource=gates_qasm(3, gates[::-1])), checker=BATCH_WINDOWS)
        repeated = gates_qasm(3, [gates[0], gates[0]])
        with pytest.raises(ValueError, match="wire dependency"):
            certify(dict(packet, rounds=[[1], [0]], source=repeated, issuedSource=repeated), checker=BATCH_WINDOWS)


def test_unbuildable_merged_window_preserves_other_late_blocks(tmp_path, monkeypatch):
    from qccd.cert.planner import NoPlan
    from qccd.distributed import sequence_synthesis as synthesis
    from qccd.distributed.circuit import compile_circuit

    source = (EXAMPLES / "independent-before-relay.qasm").read_text(encoding="utf-8")
    machine = json.loads((EXAMPLES / "relay-and-independent-cnot.machine.json").read_bytes())
    run = compile_circuit(source, machine, seed=2)
    lowered, hardware = run["source"], run["machine"]
    library, = candidate_libraries(lowered, hardware, 64, 2, parallel=True, late=True)
    settings = dict(machine=hardware, seed=2, blockLimit=64, parallelBatches=True, batchOrder="late")
    failed = []

    def write(block, path, limit, *, restore_register, **kwargs):
        if restore_register:
            raise NoPlan("no return route")
        if block is library[1]:
            failed.append(block)
            raise NoPlan("unavailable merged window")

    def link(text, paths, path, limit, *, synthesis, **kwargs):
        indices = synthesis["sourceBlocks"]
        assert indices == [0, 2, 3, 4]
        check_synthesis(dict(source=text, sourceOrder=dict(source=text), synthesis=synthesis),
                        run_bytes(hardware), [library[i] for i in indices])
        return indices

    monkeypatch.setattr(synthesis, "write_bank", write)
    monkeypatch.setattr(synthesis, "_compile_sequence", link)
    indices = synthesis.link_library(lowered, library, tmp_path/"filtered.zip", 64, settings, None, {}, {}, 5000000)
    assert len(indices) == 4 and failed == [library[1]]
