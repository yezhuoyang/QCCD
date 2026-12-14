from copy import deepcopy
import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from qccd.distributed.admission import NATIVE_SEQUENCE, certify, verification_session
from qccd.distributed.native_sequence import best_cover, placement_cover, selected_rows


EXAMPLE = Path(__file__).resolve().parents[1] / "qccd/site/compiled/distributed/alternating-remote-phase.zip"


def test_cover_minimizes_measured_cost_and_can_leave_dead_suffixes_unreachable():
    gates = ["H", "CX", "H"]
    order, bounds = best_cover(gates, [["H", "CX", "H"], ["H"], ["CX", "H"]], [10, 2, 3])
    assert order == [1, 2] and bounds[0] == 5
    with pytest.raises(ValueError, match="do not cover"):
        best_cover(gates, [["CX"], ["H", "CX"]], [1, 2])
    assert best_cover([], [], []) == ([], [0])


def test_selected_rows_use_distinct_sign_and_readout_for_each_remote_call():
    run = dict(jobs=[dict(prep={}), dict(prep=None), dict(prep={})])
    cases = [dict(circuit=run) for _ in range(64)]
    request = dict(banks=[cases], order=[0, 0])
    proof = dict(remoteCalls=4)
    # Two remote calls per block. First row has sign bits 10 and detector bits 0110.
    assert [i for _, i, _ in selected_rows(request, proof, "101010000111")] == [38, 19]
    with pytest.raises(ValueError, match="three bits"):
        list(selected_rows(request, proof, "1"))


def test_native_cover_prices_only_compatible_ion_placements_across_every_arm():
    rest, gate = ((0, 1),), ((1, 1),)
    words = [["H"], ["H"], ["CX"], ["CX"]]
    costs = [1, 3, 1, 8]
    interfaces = [(rest, {rest, gate}), (rest, {gate}), (gate, {rest}), (rest, {gate})]
    order, bounds = placement_cover(["H", "CX"], words, costs, interfaces)
    assert order == [1, 2]
    assert bounds[0][0] == 4
    # An ambiguous exit is fine after the final instruction.
    assert placement_cover(["H"], words, costs, interfaces)[0] == [0]
    with pytest.raises(ValueError, match="every feedback outcome"):
        placement_cover(["H", "CX"], [words[0], words[2]], [1, 1], [interfaces[0], interfaces[2]])


@verification_session()
def test_local_entangling_gate_can_finish_at_its_gate_but_cannot_restart_from_its_old_traps(tmp_path):
    from qccd.distributed.admission import SEQUENCE_HEAT
    from qccd.distributed.circuit import compile_circuit
    from qccd.distributed.local_feedback import write_bank
    from qccd.distributed.native_sequence import install, native_rows, placements
    from qccd.distributed.thermal import sequence_heat_input

    root = Path(__file__).resolve().parents[1] / "examples" / "distributed"
    machine = json.loads((root / "feedback-chain-racetrack.machine.json").read_bytes())
    machine.update(homes=[0, 0], capacity=[2, 1])
    source = 'OPENQASM 2.0; include "qelib1.inc"; qreg q[2]; h q[0]; cx q[0],q[1];'
    archive = tmp_path / "local.zip"
    write_bank(compile_circuit(source, machine, seed=2), archive, 8)
    banks, sources = install([archive.read_bytes()])
    _, rows = native_rows(banks[0], sources, 8)
    start, end = placements(rows[0])
    assert start != end
    packet = dict(sequence_heat_input([rows], [0]), physicalSplices=True)
    assert certify(packet, checker=SEQUENCE_HEAT)["blocks"] == 1
    with pytest.raises(ValueError, match="physical exits differ"):
        certify(dict(packet, order=[0, 0]), checker=SEQUENCE_HEAT)


def test_seed_samples_each_occurrence_even_when_the_native_block_is_reused():
    from qccd.distributed.native_sequence import sequence_draws

    with ZipFile(EXAMPLE) as z:
        request = json.loads(z.read("sequence.json"))
    bits, histories = sequence_draws(request, 17)
    assert sequence_draws(request, 17) == (bits, histories)
    chosen = list(selected_rows(request, dict(remoteCalls=5), bits))
    assert any(left[0] == right[0] and histories[i] != histories[j]
               for i, left in enumerate(chosen) for j, right in enumerate(chosen) if i < j)
    for (_, _, arm), calls in zip(chosen, histories, strict=True):
        for j, attempts in calls.items():
            job = arm["circuit"]["jobs"][j]
            assert attempts[-1]["targets"] == [1, 1]
            assert job["negative"] == (attempts[-1]["signs"][0] != attempts[-1]["signs"][1])


@verification_session()
def test_native_pulse_playback_reorders_independent_effects_at_extreme_service_times():
    from qccd.distributed.admission import RETIMED_PLAYBACK
    from qccd.distributed.boundary_replay import simulate_network_sequence
    from qccd.distributed.circuit import source_gates

    with ZipFile(EXAMPLE) as z:
        request = json.loads(z.read("sequence.json"))
    cases = [dict(arm=rows[0], profiles=[[0], [1], [10**12]]) for rows in request["banks"]]
    proof = certify(dict(cases=cases), checker=RETIMED_PLAYBACK)
    assert len({json.dumps(row["program"]) for row in proof["runs"][0]}) > 1
    calls = [(cases[k]["arm"]["circuit"], proof["runs"][k][i])
             for k, i in zip(request["order"], [0, 1, 2, 0, 2], strict=True)]
    width, gates = source_gates(request["source"])
    replay = simulate_network_sequence(width, gates, calls[0][1]["qubits"], calls)
    assert replay["processFidelity"] == pytest.approx(1) and replay["readouts"] == 10
    with pytest.raises(ValueError, match="one service duration per Bell request"):
        certify(dict(cases=[dict(cases[0], profiles=[[]])]), checker=RETIMED_PLAYBACK)


def test_heat_replay_charges_the_idle_tail_and_converts_block_units_exactly():
    from qccd.distributed.thermal import replay_sequence_heat, sequence_heat_input

    def arm(scale, deposit):
        model = dict(module=0, rate=scale, budget=20*scale, scale=scale, initial=[0],
                     steps=[dict(index=0, gates=[0], deposit=[deposit], cooling=None)])
        clock = dict(starts=[0, 0], nodes=[dict(key="local/0/0", ns=1), dict(key="factory", ns=5)])
        return dict(modules=[model], clock=clock)

    packet = sequence_heat_input([[arm(2, 1)], [arm(3, 1)]], [0, 1])
    proof = dict(ions=[dict(module=0, ion=0, initial=0, boundaryCeilings=[33, 65])])
    first, second = replay_sequence_heat(packet, [0, 0], proof)
    assert first[0]["scale"] == 6 and first[0]["exit"] == 33
    assert second[0]["peakGateEntry"] == second[0]["entry"] == 33
    assert second[0]["exit"] == 65
    proof["ions"][0]["boundaryCeilings"][0] = 32
    with pytest.raises(ValueError, match="boundary ceiling"):
        replay_sequence_heat(packet, [0, 0], proof)


@verification_session()
def test_two_locally_safe_controllers_can_fail_the_whole_run_heat_check():
    from qccd.distributed.admission import SEQUENCE_HEAT
    from qccd.distributed.native_sequence import install, native_rows
    from qccd.distributed.thermal import sequence_heat_input

    from qccd.distributed.circuit import source_gates
    examples = EXAMPLE.parents[4] / "examples" / "distributed"
    with ZipFile(EXAMPLE) as z:
        arms = json.loads(z.read("sequence.json"))["banks"]
        words = [source_gates(rows[0]["circuit"]["source"]) for rows in arms]
        indices = [words.index(source_gates((examples / name).read_text()))
                   for name in ("feedback-junction-ring.qasm", "reverse-cnot.qasm")]
        banks, sources = install([z.read(f"controllers/{i}.zip") for i in indices])
    packet = sequence_heat_input([native_rows(b, sources, 8)[1] for b in banks], [0, 1])
    # Isolate heat from a final transport deposit. In the second controller
    # targeted cooling reaches only ion 1. Ion 0 is still hot at its first MS gate.
    for k, arms in enumerate(packet["banks"]):
        for case in arms:
            m = next(m for m in case["modules"] if m["module"] == 0)
            m.update(rate=0, budget=100*m["scale"])
            if k == 0:
                m["steps"][-1]["deposit"][0] = m["budget"]+1
            else:
                for step in m["steps"]:
                    if step["cooling"] is not None:
                        step["cooling"] = dict(broadcast=False, ions=[1])
    for bank in (0, 1):
        receipt = certify(dict(packet, order=[bank]), checker=SEQUENCE_HEAT)
        assert receipt["signedBranches"] == 8
    with pytest.raises(ValueError, match="cannot certify linked gate-entry heat or clock order for module 0 ion 0"):
        certify(packet, checker=SEQUENCE_HEAT)

    # The second controller leaves a small transport deposit on the uncooled ion.
    # Two safe laps alone must not certify arbitrarily many laps.
    for case in packet["banks"][1]:
        model = next(m for m in case["modules"] if m["module"] == 0)
        model["steps"][-1]["deposit"][0] += model["scale"]
    twice = dict(banks=[packet["banks"][1]], order=[0, 0])
    row = next(r for r in certify(twice, checker=SEQUENCE_HEAT)["ions"]
               if (r["module"], r["ion"]) == (0, 0))
    first, second = row["boundaryCeilings"]
    assert 0 < first < second < row["budget"]
    with pytest.raises(ValueError, match="thermal ceilings after the first and second lap differ"):
        certify(dict(twice, cycleBlocks=1), checker=SEQUENCE_HEAT)


@verification_session()
def test_lean_rejects_an_open_ion_route_and_an_incomplete_feedback_library():
    with ZipFile(EXAMPLE) as z:
        request = json.loads(z.read("sequence.json"))
    truncated = deepcopy(request)
    truncated["banks"][0].pop()
    with pytest.raises(ValueError, match="incomplete native feedback table"):
        certify(truncated, checker=NATIVE_SEQUENCE)
    broken = deepcopy(request)
    code = broken["banks"][0][0]["endpoints"][0]["execution"]["instructions"]
    last_move = max(i for i, op in enumerate(code) if "transport" in op)
    del code[last_move]
    with pytest.raises(ValueError, match="return its ions"):
        certify(broken, checker=NATIVE_SEQUENCE)
    swapped = deepcopy(request)
    rows = swapped["banks"][0]
    rows[0], rows[1] = rows[1], rows[0]
    with pytest.raises(ValueError, match="duplicate herald/readout"):
        certify(swapped, checker=NATIVE_SEQUENCE)


@verification_session()
def test_lean_rejects_forged_timing_claim_and_wrong_block_order():
    with ZipFile(EXAMPLE) as z:
        request = json.loads(z.read("sequence.json"))
    request["boundsNs"][0] += 1
    with pytest.raises(ValueError, match="invalid lower bound"):
        certify(request, checker=NATIVE_SEQUENCE)
    request["order"][1] = request["order"][0]
    with pytest.raises(ValueError, match="block order differs"):
        certify(request, checker=NATIVE_SEQUENCE)


def test_bell_service_bound_can_change_the_optimal_parallel_schedule():
    from qccd.distributed.native_sequence import make_request

    source = 'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[2];\ncx q[0],q[1];\n'

    def program(local_ns, parents):
        nodes = [dict(key="pair", kind="factory", locks=["lane"], parents=[], ns=2),
                 dict(key="local", kind="local", locks=["gate"], parents=parents, ns=local_ns)]
        return [dict(circuit=dict(source=source), clock=dict(nodes=nodes, starts=[0, 2 if parents else 0]))]

    banks = [program(3, ["pair"]), program(8, [])]
    for cap, entry, cost in [(0, 0, 3), (2, 0, 5), (7, 1, 8), (30, 1, 30)]:
        result = make_request(source, banks, bell_bound_ns=cap)
        assert result["order"] == [entry] and result["boundsNs"][0] == cost
    for bad in (-1, 1.5, True):
        with pytest.raises(ValueError, match="nonnegative integer"):
            make_request(source, banks, bell_bound_ns=bad)


@verification_session()
def test_lean_binds_the_worst_case_price_to_the_bell_limit():
    from qccd.distributed.native_sequence import make_request

    with ZipFile(EXAMPLE) as archive:
        installed = json.loads(archive.read("sequence.json"))
    zero = make_request(installed["source"], installed["banks"], bell_bound_ns=0)
    zero["controllers"] = installed["controllers"]
    receipt = certify(zero, checker=NATIVE_SEQUENCE)
    assert receipt["optimizerTheorem"].endswith(".optimal_worst_case")
    assert receipt["worstBlockSumNs"] == sum(receipt["libraryWorstNs"][i] for i in zero["order"])
    zero["bellBoundNs"] = 5_000_000
    with pytest.raises(ValueError, match="misses the certified optimum"):
        certify(zero, checker=NATIVE_SEQUENCE)


def test_alternating_floorplans_change_both_module_geometry_and_factory_size():
    from qccd.distributed.endpoints import layouts
    from qccd.distributed.native_sequence import sequence_draws
    from qccd.site.distributed_sequence import ASSETS, BELL_BOUND_NS, DESIGNS, FACTORY_SEED

    hardware, workloads = [], []
    for slug, _, _ in DESIGNS:
        with ZipFile(ASSETS / f"{slug}.zip") as archive:
            packet = json.loads(archive.read("sequence.json"))
        machine = packet["banks"][0][0]["circuit"]["machine"]
        hardware.append([(endpoint.arch.name, len(set(lanes))) for endpoint, lanes in
                         zip(layouts(machine), machine["factoryLanes"], strict=True)])
        signs, histories = sequence_draws(packet, FACTORY_SEED)
        attempts = [a for jobs in histories for a in jobs.values()]
        workloads.append((packet["source"], signs, attempts, packet["bellBoundNs"]))
    assert hardware == [[("chain4", 1), ("race8", 1)], [("T-junction", 2), ("ring6d", 1)]]
    assert workloads[0] == workloads[1] and workloads[0][-1] == BELL_BOUND_NS


def test_outcome_replay_reuses_only_matching_reference_entangled_states():
    from qccd.distributed.boundary_replay import outcome_fidelity, simulate_network_sequence

    gate = {"source": {"gate": {"operation": {"gate": {"cx": {"control": 0, "target": 1}}}}}}
    arm = ({"machine": {"homes": [0, 1]}}, {"qubits": 2, "program": [gate]})
    replay = outcome_fidelity(2, [], 2, {0: arm})
    assert replay([0, 0]) == simulate_network_sequence(2, [], 2, [arm, arm])["processFidelity"]
    with pytest.raises(ValueError, match="differs from input circuit"):
        replay([0])
    assert replay([0, 0]) == pytest.approx(1)


def test_exhaustive_simulation_includes_the_empty_outcome_and_enforces_the_limit():
    from qccd.distributed.native_sequence import simulate_all_outcomes

    request = dict(source='OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[1];\n', order=[], banks=[])
    receipt = dict(remoteCalls=0, signedBranches=1, dataQubits=1, physicalQubits=1)
    result = simulate_all_outcomes(request, receipt, 1)
    assert (result["branches"], result["nativeArms"], result["minimumAt"]) == (1, 0, "")
    assert result["minimumProcessFidelity"] == pytest.approx(1)
    for limit in (0, -1, True):
        with pytest.raises(ValueError, match="needs 1 signed outcome"):
            simulate_all_outcomes(request, receipt, limit)
    with pytest.raises(ValueError, match="signed outcome count"):
        simulate_all_outcomes(request, dict(receipt, signedBranches=8), 1)


def test_grouped_statevectors_preserve_branch_multiplicity_and_detect_a_wrong_arm():
    from qccd.distributed.boundary_replay import grouped_outcome_fidelity, outcome_fidelity

    gate = {"source": {"gate": {"operation": {"gate": {"cx": {"control": 0, "target": 1}}}}}}
    circuit = {"machine": {"homes": [0, 1]}}
    pulse = circuit, {"qubits": 2, "program": [gate]}
    identity = circuit, {"qubits": 2, "program": []}
    programs = {0: pulse, 1: pulse, 2: identity}
    choices = [(0, "1"), (1, "0")]
    result = grouped_outcome_fidelity(2, [], 2, programs, [choices, choices], state_limit=1)
    assert result == dict(branches=4, minimumAt="00",
                          minimumProcessFidelity=outcome_fidelity(2, [], 2, programs)([0, 1]))
    mixed = [(0, "0"), (2, "1")]
    with pytest.raises(ValueError, match="differs from input circuit"):
        grouped_outcome_fidelity(2, [], 2, programs, [mixed, choices], state_limit=1)


def test_exhaustive_state_batches_keep_the_first_minimum_across_splits(monkeypatch):
    from itertools import product
    from qccd.distributed import boundary_replay

    def step(key, state):
        return (2*state + key) % 3

    def score(state):
        return 1.0 if state == 0 else 1.0 - 1e-14

    monkeypatch.setattr(boundary_replay, "_reference_evolution", lambda *_: (0, step, score))
    choices = [(0, "11"), (1, "10"), (1, "01"), (0, "00")]
    results = []
    for history in product(choices, repeat=3):
        state = 0
        for key, _ in history:
            state = step(key, state)
        results.append((score(state), "".join(bits for _, bits in history)))
    for size in (1, 2, 128):
        result = boundary_replay.grouped_outcome_fidelity(0, [], 0, {}, [choices]*3, state_limit=size)
        assert result["branches"] == len(results)
        assert (result["minimumProcessFidelity"], result["minimumAt"]) == min(results)
