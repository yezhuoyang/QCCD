import json
import math
from copy import deepcopy
from dataclasses import replace
from itertools import product
from zipfile import ZipFile

import pytest

from qccd.cert.toolchain import available
from qccd.distributed.admission import NATIVE_BRANCH, NATIVE_CLOCK, certify
from qccd.distributed.circuit import compile_circuit
from qccd.distributed.boundary_replay import simulate_boundaries, simulate_network
from qccd.distributed.continuous import (
    check_declared_devices,
    certify_endpoints,
    certify_network,
    certify_output,
    compile_targets,
    dispatch,
    exact_input,
    native_output,
    optimize_native,
    physical_graph,
    price_order,
    read_native_record,
    replay_sweep_cache,
    replay_targets,
    study_native,
    target_transport_sites,
)
from qccd.site.distributed import CIRCUITS, example, grover_designs


def test_grover_endpoint_receipts_cover_actual_devices_and_bind_native_instructions():
    for n, _, run in grover_designs():
        record = read_native_record(CIRCUITS / f"grover4-{n}-native.zip")
        targets, proof = record["targets"], record["endpointSemantics"]
        assert certify_endpoints(run, targets, cached=proof, clock=record["endpointClock"])["parsedSource"]
        assert proof["wholeSource"] == (n == 1)
        assert proof["scalarModules"] == list(range(n))
        assert proof["projectedInstructions"] == {1: 1236, 2: 1686, 3: 2613}[n]
        interactions = proof["interactions"]
        assert sum(len(lane["events"]) for lane in interactions) == {1: 0, 2: 192, 3: 576}[n]
        assert sum(lane["interruptedInstructions"] for lane in interactions) == {1: 0, 2: 18, 3: 36}[n]
        replay = simulate_boundaries(run, proof)
        assert abs(replay["processFidelity"] - 1) < 1e-10
        assert math.isclose(replay["branchProbability"], 0.5**replay["readouts"], rel_tol=1e-10)
        joint = certify_network(run, targets, record["endpointClock"], cached=record["networkSemantics"])
        checks = simulate_network(run, joint)
        instrument = joint["instrument"]
        assert instrument["sourceTheorem"] == "QCCD.Distributed.NetworkCircuit.native_source"
        assert instrument["remoteCalls"] == {1: 0, 2: 24, 3: 72}[n]
        assert instrument["cleanReturns"] == instrument["pumps"] == instrument["readouts"] == checks["readouts"]
        assert checks["branchProbability"] == pytest.approx(
            math.ldexp(1.0, -instrument["conditionalWeightDenominatorPowerOfTwo"]), rel=1e-10, abs=0)
        assert checks["readouts"] == replay["readouts"]
        assert math.isclose(checks["branchProbability"], replay["branchProbability"], rel_tol=1e-10)
        assert abs(checks["processFidelity"] - 1) < 1e-10
        pairs = [p["network"]["pair"] for p in joint["program"] if "pair" in p.get("network", {})]
        assert len(pairs) == {1: 0, 2: 24, 3: 72}[n]
        assert all(p["a"] != p["b"] for p in pairs)
        if n == 2:
            altered = dict(joint, instrument=dict(instrument, conditionalWeightDenominatorPowerOfTwo=0))
            with pytest.raises(ValueError, match="exact branch weight"):
                certify_network(run, targets, record["endpointClock"], cached=altered)
            delivery = next(p["network"]["deliver"] for p in joint["program"] if "deliver" in p.get("network", {}))
            delivery["message"] += len(run["jobs"]) * 2
            with pytest.raises(ValueError, match="delivery disagrees"):
                simulate_network(run, joint)
        targets["0"]["execution"]["instructions"].pop()
        with pytest.raises(ValueError, match="endpoint semantics receipt"):
            certify_endpoints(run, targets, cached=proof, clock=record["endpointClock"])


@pytest.mark.skipif(not available(), reason="requires QCCDCert")
def test_endpoint_clock_rejects_correction_before_delivery_even_when_resources_fit():
    n, _, run = next(design for design in grover_designs() if design[0] == 2)
    record = read_native_record(CIRCUITS / f"grover4-{n}-native.zip")
    clock = record["endpointClock"]
    nodes = clock["nodes"]
    message = next(node for node in nodes if node["kind"] == "m1")
    message["ns"] += 1_000_000_000
    for node in nodes:
        if message["key"] in node["parents"]:
            node["parents"].remove(message["key"])
    _, clock["starts"] = price_order(nodes, estimate=False)
    with pytest.raises(ValueError, match="before feedback arrived"):
        certify_endpoints(run, record["targets"], clock=clock)


@pytest.mark.skipif(not available(), reason="requires QCCDCert")
def test_empty_network_program_requires_no_endpoint_or_bell_pair():
    machine = dict(homes=[], capacity=[], slots=[], links=[], singleNs=1, localCxNs=1, remoteCxNs=1)
    run = compile_circuit("OPENQASM 2.0;", machine)
    proof = certify_endpoints(run, {})
    assert proof["parsedSource"] and proof["modules"] == []
    assert proof["projectedInstructions"] == 0
    joint = certify_network(run, {}, {"nodes": [], "starts": []})
    assert joint["program"] == [] and joint["qubits"] == 0
    assert simulate_network(run, joint)["processFidelity"] == 1


@pytest.mark.skipif(not available(), reason="requires QCCDCert")
def test_endpoint_checker_rejects_an_altered_physical_pulse():
    n, _, run = next(grover_designs())
    targets = read_native_record(CIRCUITS / f"grover4-{n}-native.zip")["targets"]
    instructions = targets["0"]["execution"]["instructions"]
    pulse = next(ins["pulse"] for ins in instructions
                 if "pulse" in ins and "r" in ins["pulse"]["operation"]["pulse"])
    rotation = pulse["operation"]["pulse"]["r"]
    epsilon = {"rational": {"numerator": 1, "denominator": 10**20}}
    rotation["phi"] = {"add": {"left": rotation["phi"], "right": epsilon}}
    # Supply a matching calibration so the altered pulse is physically legal.
    calibrations = targets["0"]["design"]["device"]["base"]["calibrations"]
    calibration = deepcopy(calibrations[pulse["calibration"]])
    calibration["waveform"]["r"]["phi"] = rotation["phi"]
    pulse["calibration"] = len(calibrations)
    calibrations.append(calibration)
    with pytest.raises(ValueError, match="raw hardware projection differs"):
        certify_endpoints(run, targets)


@pytest.mark.skipif(not available(), reason="requires QCCDCert")
def test_native_t_gates_across_a_link_for_every_feedback_branch(tmp_path):
    source = "qreg q[2]; h q[0]; t q[0]; cx q[0],q[1]; tdg q[1]; h q[1];"
    machine = dict(example("ghz")["machine"], homes=[0, 1], capacity=[1, 1], slots=[1, 1],
                   links=[{"a": 0, "b": 1, "channel": 0}])
    template = compile_circuit(source, machine)
    cache = {}
    for negative in (False, True):
        probability = 0.0
        for m1, m2 in product((False, True), repeat=2):
            run = deepcopy(template)
            remote = next(job for job in run["jobs"] if job["prep"])
            remote.update(negative=negative, m1=m1, m2=m2)
            remote["prep"]["attempts"][-1]["signs"] = [1, -1 if negative else 1]
            targets = compile_targets(run, tmp_path / f"{int(negative)}{int(m1)}{int(m2)}", cache=cache)
            modules, programs = replay_targets(run, targets)
            graph, starts = optimize_native(physical_graph(
                run, modules, programs, network_lookahead=True, transport_sites=target_transport_sites(targets)))
            simulation = native_output(run, modules, programs, graph, starts)
            assert simulation["readouts"] == 2
            assert abs(simulation["processFidelity"] - 1) < 1e-10
            probability += simulation["branchProbability"]
        assert probability == 1.0


@pytest.mark.skipif(not available(), reason="requires QCCDCert")
def test_exact_diagonal_pi_pulses_preserve_phase_and_reject_nearby_axes(tmp_path):
    cases = []
    for name in ("s", "sdg"):
        source = f'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[3];\n{name} q[1];\n'
        run = compile_circuit(source, example("ghz")["machine"])
        modules, prepared = replay_targets(run, compile_targets(run, tmp_path / name))
        graph, starts = dispatch(physical_graph(run, modules, prepared))
        cases.append(exact_input(run, modules, prepared, graph, starts))
        assert native_output(run, modules, prepared, graph, starts)["processFidelity"] == pytest.approx(1)
        prog, report = prepared[1]
        def perturb(ins):
            if ins.gate == "R" and abs(ins.params[0][1]) % (math.pi/2) == math.pi/4:
                theta, phi = ins.params[0]
                return replace(ins, params=((theta, math.nextafter(phi, math.inf)),))
            return ins
        changed = replace(prog, instructions=tuple(perturb(ins) for ins in prog.instructions))
        assert exact_input(run, modules, {1: (changed, report)}, graph, starts) is None
    assert len(certify({"cases": cases}, checker=NATIVE_BRANCH)["cases"]) == 2


def record():
    return json.loads((CIRCUITS / "ghz-native.json").read_bytes())


def test_continuous_program_matches_native_timing_and_exact_branch():
    run, saved = example("ghz"), record()
    results, prepared = study_native(run, saved["targets"], receipts=saved["receipts"])
    branch = certify_output(run, saved["targets"], results, prepared, cached=saved["exact"])
    assert (branch["receipt"]["inputColumns"], branch["receipt"]["outputRows"]) == (8, 128)
    middle = prepared[1][0].instructions
    assert sum(ins.type == "init" for ins in middle) == 1
    assert {tuple(ins.ions) for ins in middle if ins.type == "reset"} == {("q1",), ("q2",)}
    first, second = (e for e in middle if e.type == "gate" and e.gate == "MS")
    assert set(first.pairs[0]) == {"q0", "q1"}
    assert set(second.pairs[0]) == {"q0", "q2"}
    native = results["route-aware"]
    assert native["dataReadyNs"] < native["allReturnedNs"]
    assert native["dataReadyNs"] < results["on-demand"]["dataReadyNs"]
    assert native["simulation"]["processFidelity"] == pytest.approx(1)
    assert native["simulation"]["branchProbability"] == pytest.approx(1/16)
    finish, free = {}, {}
    for n, start in zip(native["witness"]["nodes"], native["receipt"]["starts"], strict=True):
        assert all(finish[p] <= start for p in n["parents"])
        assert all(free.get(l, 0) <= start for l in n["locks"])
        finish[n["key"]] = start+n["ns"]
        free.update(dict.fromkeys(n["locks"], finish[n["key"]]))


def test_all_four_readouts_with_both_signs_from_the_accepted_pairs():
    saved = record()
    sweep = json.loads((CIRCUITS / "ghz-native-readouts.json").read_bytes())
    assert len(sweep["branches"]) == 16
    assert sweep["semantics"]["channelTheorem"] == "QCCD.Distributed.NetworkBatch.complete_channel"
    assert math.fsum(r["networkReplay"]["branchProbability"] for r in sweep["branches"]) == pytest.approx(1)
    replay_sweep_cache(example("ghz"), sweep, CIRCUITS / "ghz-native-readouts.zip", saved["exact"]["qccdcert"])


def test_t_gate_feedback_archives_cover_both_heralds_and_every_readout():
    signs = set()
    for seed in (1, 2):
        run = example("t-link", seed)
        path = CIRCUITS / f"t-link-seed{seed}.zip"
        with ZipFile(path) as archive:
            summary = json.loads(archive.read("summary.json"))
        replay_sweep_cache(run, summary, path, summary["semantics"]["qccdcert"])
        signs.add(next(j["negative"] for j in run["jobs"] if j["prep"]))
        assert summary["semantics"]["feedbackBits"] == 2
        assert summary["semantics"]["channelTheorem"] == "QCCD.Distributed.NetworkBatch.complete_channel"
        for case in summary["semantics"]["cases"]:
            assert case["instrument"]["sourceTheorem"] == "QCCD.Distributed.NetworkCircuit.native_source"
            assert case["instrument"]["conditionalWeightDenominatorPowerOfTwo"] == 2
        assert [r["bits"] for r in summary["branches"]] == [[0, 0], [0, 1], [1, 0], [1, 1]]
        for row in summary["branches"]:
            assert row["networkReplay"]["branchProbability"] == pytest.approx(0.25)
            assert row["networkReplay"]["processFidelity"] == pytest.approx(1)
    assert signs == {False, True}


def test_chain_and_grid_verify_every_feedback_and_both_physical_round_trips():
    from qccd.site.distributed import chain_grid_run

    run = chain_grid_run()
    path = CIRCUITS / "chain-grid.zip"
    with ZipFile(path) as archive:
        summary = json.loads(archive.read("summary.json"))
        pool = json.loads(archive.read("module-targets.json"))
    replay_sweep_cache(run, summary, path, summary["semantics"]["qccdcert"])
    assert {t["target"]["arch_spec"] for t in pool.values()} == {"chain4", "grid2x3"}
    routes = summary["semantics"]["layoutRoutes"]
    assert routes["run_sha256"] == summary["semantics"]["run_sha256"]
    assert [c["roundTrips"] for c in routes["cases"]] == [2] * 4
    assert all(row["networkReplay"]["branchProbability"] == pytest.approx(0.25)
               for row in summary["branches"])
    assert all(row["networkReplay"]["processFidelity"] == pytest.approx(1)
               for row in summary["branches"])
    stale = deepcopy(summary)
    stale["semantics"]["layoutRoutes"]["cases"][0]["roundTrips"] = 1
    with pytest.raises(ValueError, match="return journeys"):
        replay_sweep_cache(run, stale, path, summary["semantics"]["qccdcert"])


def test_chain_gate_rejects_a_long_wait_after_cooling():
    from qccd.distributed.continuous import endpoint_witness

    with ZipFile(CIRCUITS / "chain-grid.zip") as archive:
        case = json.loads(archive.read("branch-inputs.json"))["cases"][0]
        ids = json.loads(archive.read("branches.json"))[0]["moduleTargets"]
        pool = json.loads(archive.read("module-targets.json"))
    targets = {m: pool[key] for m, key in ids.items()}
    clock = case["clock"]
    _, prepared = replay_targets(case["circuit"], targets)
    gate = next(ins for ins in prepared[0][0] if ins.gate == "MS")
    time = next(t for step, t in zip(clock["nodes"], clock["starts"], strict=True)
                if step["key"] == f"local/0/{gate.id}")
    clock["starts"] = [t + 40_000_000 if t >= time else t for t in clock["starts"]]
    with pytest.raises(ValueError, match="module 0 exceeds its gate-entry thermal budget"):
        endpoint_witness(case["circuit"], targets, clock=clock)


@pytest.mark.skipif(not available(), reason="requires QCCDCert")
def test_placement_keeps_residents_clear_of_active_ports(tmp_path):
    from qccd.distributed.circuit import check_performance
    from qccd.site.distributed import chain_grid_run

    machine = chain_grid_run()["machine"]
    machine.update(capacity=[2, 2], homes=[0, 0, 1])
    machine["endpoints"][0]["residentSites"] = ["C0", "C2"]
    source = "qreg q[3]; cx q[0],q[1]; cx q[1],q[2];"
    with pytest.raises(ValueError, match="active factory ports"):
        compile_circuit(source, machine)
    chosen = compile_circuit(source, machine, optimize_placement=True)
    assert chosen["placement"]["baselinePredictedNs"] is None
    assert chosen["machine"]["homes"].count(0) == 1
    check_performance(chosen)
    targets = compile_targets(chosen, tmp_path / "mixed")
    replay_targets(chosen, targets)
    local = compile_circuit("qreg q[2]; cx q[0],q[1];", dict(machine, homes=[0, 0]))
    assert local["jobs"][0]["prep"] is None
    assert set(compile_targets(local, tmp_path / "local")) == {"0"}
    machine["endpoints"][0]["ports"].append("C3")
    machine["slots"][0] = 2
    paired = compile_circuit("qreg q[3]; cx q[0],q[2]; cx q[1],q[2];", machine)
    assert [j["prep"]["slots"][0] for j in paired["jobs"]] == [1, 1]
    targets = compile_targets(paired, tmp_path / "shared")
    modules, prepared = replay_targets(paired, targets)
    graph, starts = optimize_native(physical_graph(
        paired, modules, prepared, network_lookahead=True, transport_sites=target_transport_sites(targets)))
    clock = {event["key"]: (s, s + event["ns"]) for event, s in zip(graph["nodes"], starts, strict=True)}
    reset = next(e["key"] for e in graph["nodes"] if e["kind"] == "reset" and e["job"] == 0 and e["module"] == 0)
    assert clock[reset][1] <= clock["pair/1"][0]


@pytest.mark.skipif(not available(), reason="requires QCCDCert")
def test_embedded_device_and_ports_bind_the_target_cache_and_effective_rules(tmp_path):
    from qccd.distributed.continuous import endpoint_witness
    from qccd.site.distributed import chain_grid_run

    run = chain_grid_run()
    cache = {}
    first = compile_targets(run, tmp_path / "first", cache=cache)
    chain = run["machine"]["endpoints"][0]
    chain["architecture"] = json.loads((CIRCUITS.parent / "chain4.arch.json").read_bytes())
    assert compile_targets(run, tmp_path / "inline", cache=cache)["0"] is first["0"]
    node = next(n for n in chain["architecture"]["geometry"]["nodes"] if n["id"] == "C3")
    original_capacity = node["capacity"]
    node["capacity"] += 1
    node["capacity_explicit"] = True
    new_device = compile_targets(run, tmp_path / "capacity", cache=cache)
    assert new_device["0"]["design"]["device"] != first["0"]["design"]["device"]
    assert new_device["1"] is first["1"]
    with pytest.raises(ValueError, match="native endpoint device"):
        endpoint_witness(run, first)
    node["capacity"] = original_capacity
    del node["capacity_explicit"]
    chain["ports"] = ["C3"]
    alternate = compile_targets(run, tmp_path / "alternate", cache=cache)
    assert alternate["0"]["execution"]["initial"] != first["0"]["execution"]["initial"]
    assert alternate["1"] is first["1"]
    with pytest.raises(ValueError, match="initial placement"):
        endpoint_witness(run, first)
    witness = endpoint_witness(run, alternate)
    witness["endpoints"][0]["hardware"]["rules"] = []
    with pytest.raises(ValueError, match="QCCDCert rules"):
        check_declared_devices(run, [witness])


def test_search_can_delay_a_factory_to_unblock_cooling():
    def node(key, ns, locks, parents, kind):
        return {"key": key, "ns": ns, "locks": locks, "parents": set(parents), "kind": kind}
    items = [node("factory", 2_000_000, ["site"], [], "factory"), node("lead", 5, [], [], "gate"),
             node("cool", 500, ["site"], ["lead"], "cool"), node("long", 8_000_000, [], ["cool"], "gate"),
             node("done", 0, [], ["factory", "long"], "done")]
    nodes = {n["key"]: n for n in items}
    greedy, _ = dispatch(nodes, estimate=True)
    best, _ = optimize_native(nodes)
    assert price_order(best["nodes"], estimate=True)[0] < price_order(greedy["nodes"], estimate=True)[0]


@pytest.mark.skipif(not available(), reason="requires QCCDCert")
def test_independent_remote_calls_can_reverse_their_shared_slot_order(tmp_path):
    machine = dict(example("ghz")["machine"], homes=[0, 1, 0, 2], capacity=[2, 1, 1], slots=[1, 1, 1],
                   links=[dict(a=0, b=1, channel=0), dict(a=0, b=2, channel=1)])
    run = compile_circuit("qreg q[4]; cx q[0],q[1]; cx q[2],q[3]; t q[3]; h q[3];", machine)
    first, second = run["jobs"][:2]
    assert first["prep"]["slots"][0] == second["prep"]["slots"][0]
    assert second["startNs"] < first["startNs"]
    targets = compile_targets(run, tmp_path)
    mods, prepared = replay_targets(run, targets)
    graph, starts = optimize_native(physical_graph(run, mods, prepared, network_lookahead=True,
                                                  transport_sites=target_transport_sites(targets)))
    proof = certify_network(run, targets, {"nodes": graph["nodes"], "starts": starts})
    assert proof["instrument"]["remoteCalls"] == 2
    replay = simulate_network(run, proof)
    assert replay["processFidelity"] == pytest.approx(1)
    assert replay["branchProbability"] == pytest.approx(1/16)


@pytest.mark.skipif(not available(), reason="requires QCCDCert")
def test_reusing_one_factory_slot_waits_for_physical_reset(tmp_path):
    original = example("ghz")
    machine = deepcopy(original["machine"])
    machine["slots"] = [1,1,1]
    run = compile_circuit(original["source"], machine)
    targets = compile_targets(run, tmp_path)
    mods, prep = replay_targets(run, targets)
    graph, starts = optimize_native(physical_graph(run, mods, prep, network_lookahead=True))
    times = {n["key"]: (s,s+n["ns"]) for n,s in zip(graph["nodes"], starts, strict=True)}
    assert times["returned/1/1"][1] <= times["pair/2"][0]
    assert native_output(run, mods, prep, graph, starts)["processFidelity"] == pytest.approx(1)


@pytest.mark.skipif(not available(), reason="requires QCCDCert")
def test_spectator_can_move_before_its_next_remote_pair_is_ready(tmp_path):
    from qccd.distributed.shared_clock import simulate

    machine = dict(example("resident-ghz")["machine"], slots=[2, 2])
    source = """
        qreg q[3];
        h q[1];
        cx q[0],q[2];
        cx q[2],q[1];
        cx q[2],q[1];
        cx q[1],q[0];
        h q[2];
    """
    run = compile_circuit(source, machine, seed=21)
    modules, programs = replay_targets(run, compile_targets(run, tmp_path))
    graph, starts = optimize_native(physical_graph(run, modules, programs))
    result = simulate(run, modules, programs, graph, starts)
    assert (result["referenceStabilizers"], result["cleanReturns"]) == (6, 6)
    assert native_output(run, modules, programs, graph, starts)["processFidelity"] == pytest.approx(1)


@pytest.mark.skipif(not available(), reason="requires QCCDCert")
def test_lean_rejects_a_branch_relative_phase_and_forward_dependency():
    src = {"kind":"I","q":0,"t":0,"turn":0,"axis":0}
    # Acting on |0> alone misses this defect. The second input column has a different sign.
    with pytest.raises(ValueError, match="native branch differs"):
        certify({"dataWidth":1,"width":1,"source":[src],"native":[dict(src,kind="Z")]}, checker=NATIVE_BRANCH)
    with pytest.raises(ValueError, match="missing predecessor"):
        certify({"nodes":[{"key":"use","ns":1,"parents":["future"],"locks":[]}]}, checker=NATIVE_CLOCK)
