import copy
import itertools
import random

import pytest

from qccd.cert.toolchain import available
from qccd.distributed.admission import certify
from qccd.distributed.circuit import check_performance, compile_circuit


from qccd.distributed.circuit_replay import (
    check_clifford,
    check_inputs,
    simulate_output,
)
from qccd.site.distributed import example


def test_preparation_overlaps_only_on_independent_lanes_and_optical_channels():
    base = example("ghz")
    schedules = []
    for lanes, channel in (([4, 4], 1), ([4, 9], 1), ([4, 9], 0)):
        machine = copy.deepcopy(base["machine"])
        machine["factoryLanes"] = [[0, 0], lanes, [0, 0]]
        machine["links"][1]["channel"] = channel
        run = compile_circuit(base["source"], machine, seed=1)
        check_performance(run)
        assert simulate_output(run)[0] == pytest.approx(1)
        a, b = [j["prep"] for j in run["jobs"] if j["prep"]]
        assert a["slots"][1] != b["slots"][0]
        schedules.append((a, b))
    assert [b["beginNs"] < a["readyNs"] for a, b in schedules] == [False, True, False]
    assert all(a["attempts"] == schedules[0][0]["attempts"] and b["attempts"] == schedules[0][1]["attempts"]
               for a, b in schedules)


@pytest.mark.parametrize("rows", [[], [[0, 0], [0], [0, 0]], [[0, 0], [0, True], [0, 0]]])
def test_invalid_preparation_lanes_are_rejected(rows):
    base = example("ghz")
    with pytest.raises(ValueError, match="factoryLanes"):
        compile_circuit(base["source"], dict(base["machine"], factoryLanes=rows))


def test_placement_separates_parallel_factories_without_changing_the_hardware():
    from qccd.site.distributed import placement_designs
    from qccd.distributed.placement import placement_witness

    (_, fixed), (_, chosen) = placement_designs()
    assert fixed["machine"]["homes"] == [0, 1, 2, 3]
    assert chosen["machine"] == dict(fixed["machine"], homes=[0, 2, 1, 3])
    assert chosen["placement"]["placementsScored"] == 16
    assert chosen["placement"]["exhaustiveActivePlacements"]
    assert chosen["placement"]["predictedNs"] < chosen["placement"]["baselinePredictedNs"]
    w = placement_witness(chosen)
    assert w["lowerNs"] == w["predictedNs"] == 4662954
    assert simulate_output(chosen)[0] == pytest.approx(1)
    check_performance(chosen)
    chosen["placement"]["predictedNs"] += 1
    with pytest.raises(ValueError, match="placement differs"):
        check_performance(chosen)


def test_unplaced_register_preserves_local_nonclifford_gates_and_idle_wires():
    source = "qreg q[5];\nt q[2];\ncx q[0],q[2];\ncx q[1],q[3];"
    m = {"capacity": [2, 3], "slots": [0, 0], "links": [], "singleNs": 1,
         "localCxNs": 10, "remoteCxNs": 20}
    run = compile_circuit(source, m)
    homes = run["machine"]["homes"]
    assert "homes" not in m and homes[0] == homes[2] and homes[1] == homes[3]
    assert run["placement"]["baselinePredictedNs"] is None and run["placement"]["remoteGates"] == 0
    assert homes.count(0) == 2 and homes.count(1) == 3
    assert simulate_output(run)[0] == pytest.approx(1)
    check_performance(run)
    with pytest.raises(ValueError, match="no capacity-respecting"):
        compile_circuit(source + "\ncx q[2],q[3];", m)


def test_placement_cost_is_seed_independent_and_keeps_equal_cost_supplied_homes():
    m = {"homes": [1, 0, 2], "capacity": [1]*3, "slots": [1]*3,
         "links": [{"a": 0, "b": 1, "channel": 0}], "singleNs": 1, "localCxNs": 2, "remoteCxNs": 3}
    args = "qreg q[3];\ncx q[0],q[1];", m
    fixed = compile_circuit(*args)
    runs = [compile_circuit(*args, optimize_placement=True, seed=i) for i in (1, 2)]
    assert "placement" not in fixed and all(r["machine"] == m for r in runs)
    assert runs[0]["placement"] == runs[1]["placement"]
    overloaded = dict(m, homes=[0, 0, 0])
    with pytest.raises(ValueError, match="exceeds module capacity"):
        compile_circuit(args[0], overloaded)
    repaired = compile_circuit(args[0], overloaded, optimize_placement=True)
    assert repaired["placement"]["baselinePredictedNs"] is None and len(set(repaired["machine"]["homes"])) == 3


def test_small_placement_search_matches_exhaustive_fixed_home_compilation():
    rng = random.Random(2027)
    for _ in range(12):
        m = {"capacity": [2, 1, 1], "slots": [rng.randrange(2) for _ in range(3)],
             "links": [{"a": a, "b": b, "channel": rng.randrange(2)}
                       for a, b in itertools.combinations(range(3), 2) if rng.randrange(2)],
             "singleNs": 13, "localCxNs": 25000, "remoteCxNs": 1400000}
        pairs = [rng.sample(range(4), 2) for _ in range(3)]
        qasm = "qreg q[4];\n" + "\n".join(f"cx q[{a}],q[{b}];" for a, b in pairs)
        costs = []
        for homes in set(itertools.permutations([0, 0, 1, 2])):
            try:
                fixed = compile_circuit(qasm, dict(m, homes=list(homes)))
            except ValueError as error:
                assert "direct link" in str(error)
                continue
            costs.append(min(p["predictedNs"] for p in fixed["comparison"]))
        if costs:
            run = compile_circuit(qasm, m)
            assert run["placement"]["predictedNs"] == min(costs)
            assert simulate_output(run)[0] == pytest.approx(1)
        else:
            with pytest.raises(ValueError, match="no capacity-respecting"):
                compile_circuit(qasm, m)


def test_layout_placement_matches_exhaustive_data_and_port_choices():
    from qccd.site.distributed import chain_grid_run

    rng = random.Random(31)
    machine = chain_grid_run()["machine"]
    del machine["homes"]
    machine.update(capacity=[3, 3], slots=[2, 2])
    chain, grid = machine["endpoints"]
    chain["ports"], grid["ports"] = ["C2", "C3"], ["T0_2h", "T0_1v"]
    logical = {k: v for k, v in machine.items() if k != "endpoints"}
    for _ in range(24):
        chain["residentSites"] = rng.sample(["C0", "C1", "C2", "C3"], rng.randint(1, 4))
        grid["residentSites"] = rng.sample(["T0_0h", "T0_1h", "T0_2h", "T0_1v"], rng.randint(1, 4))
        width = rng.randint(3, 5)
        wires = [rng.sample(range(width), 2) for _ in range(3)]
        source = f"qreg q[{width}]; " + " ".join(f"cx q[{a}],q[{b}];" for a, b in wires)
        costs = []
        for homes in itertools.product(range(2), repeat=width):
            counts = [homes.count(m) for m in range(2)]
            if any(n > min(3, len(d["residentSites"])) for n, d in zip(counts, [chain, grid])):
                continue
            # Independent oracle enumerates every subset of each module's optical ports.
            slots = [max(k for k in range(3) for ports in itertools.combinations(d["ports"], k)
                         if n <= len(set(d["residentSites"]).difference(ports)))
                     for n, d in zip(counts, [chain, grid])]
            if 0 in slots and any(homes[a] != homes[b] for a, b in wires):
                continue
            fixed = compile_circuit(source, dict(logical, homes=list(homes), slots=slots))
            costs.append(min(row["predictedNs"] for row in fixed["comparison"]))
        if costs:
            chosen = compile_circuit(source, machine)
            assert chosen["placement"]["predictedNs"] == min(costs)
            check_performance(chosen)
        else:
            with pytest.raises(ValueError, match="capacity"):
                compile_circuit(source, machine)


@pytest.mark.skipif(not available(), reason="requires the QCCDCert artifact")
def test_lean_rejects_claim_of_optimality_for_a_slower_placement():
    from qccd.distributed.admission import PLACEMENT
    from qccd.distributed.placement import placement_witness
    from qccd.site.distributed import placement_designs

    (_, fixed), _ = placement_designs()
    w = placement_witness(fixed)
    assert w["predictedNs"] > w["lowerNs"]
    w["lowerNs"] = w["predictedNs"]
    with pytest.raises(ValueError, match="invalid placement lower bound"):
        certify(w, checker=PLACEMENT)


def test_ghz_live_data_and_pair_storage():
    run = example("ghz")
    first, second = run["jobs"][1:]
    assert first["prep"]["pair"] != second["prep"]["pair"]
    assert second["prep"]["beginNs"] < first["endNs"] <= second["startNs"]
    assert first["prep"]["slots"][1] != second["prep"]["slots"][0]
    assert set(simulate_output(run, reference=False)[1].amp) == {0, 7}
    assert simulate_output(run)[0] == pytest.approx(1)
    assert check_clifford(run) == {"choiStabilizers": 6, "independentReadouts": 4}
    machine = copy.deepcopy(run["machine"])
    machine["slots"][1] = 1
    constrained = compile_circuit(run["source"], machine)
    assert constrained["jobs"][2]["prep"]["beginNs"] >= constrained["jobs"][1]["endNs"]
    assert constrained["jobs"][-1]["endNs"] > run["jobs"][-1]["endNs"]


def test_preparation_order_is_chosen_before_sampling():
    seeds = [example("contention", s) for s in range(12)]
    for run in seeds:
        assert run["policy"] == "critical-prefetch"
        assert run["comparison"][2]["predictedNs"] < run["comparison"][1]["predictedNs"]
        # Gate 3 is later in the source but feeds gate 4, so it gets the shared channel first.
        assert run["jobs"][3]["prep"]["readyNs"] <= run["jobs"][2]["prep"]["beginNs"]
        assert run["jobs"][4]["prep"]["beginNs"] < run["jobs"][2]["prep"]["readyNs"]
        assert simulate_output(run)[0] == pytest.approx(1)
    assert len({run["comparison"][2]["realizedNs"] for run in seeds}) > 1
    assert len({run["comparison"][2]["predictedNs"] for run in seeds}) == 1
    run = seeds[0]
    check_performance(run)
    run["comparison"][0]["realizedNs"] += 1
    with pytest.raises(ValueError, match="makespans"):
        check_performance(run)


def test_order_search_beats_both_priority_rules():
    m = example("contention")["machine"]
    m["links"] = [{"a": a, "b": b, "channel": (a+b) % 3} for a,b in itertools.combinations(range(5), 2)]
    pairs = [(4,0), (4,1), (3,2), (1,2), (1,0), (4,1)]
    source = "qreg q[5];" + "".join(f"cx q[{a}],q[{b}];" for a,b in pairs)
    run = compile_circuit(source, m)
    assert run["policy"] == "searched-prefetch"
    scores = [x["predictedNs"] for x in run["comparison"]]
    assert scores[-1] < min(scores[:-1])
    assert check_clifford(run)["choiStabilizers"] == 10


def test_nonclifford_and_local_cnot_survive_placement():
    m = {"homes": [0,0,1], "capacity": [2,1], "slots": [1,1], "links": [{"a":0,"b":1,"channel":0}],
         "singleNs": 10, "localCxNs": 100, "remoteCxNs": 300}
    run = compile_circuit("qreg q[3]; h q[0]; cx q[0],q[1]; t q[1]; cx q[2],q[1]; tdg q[2];", m)
    assert [i for i,j in enumerate(run["jobs"]) if j["prep"]] == [3]
    assert simulate_output(run)[0] == pytest.approx(1)
    with pytest.raises(ValueError, match="non-Clifford"):
        check_clifford(run)


def test_register_size_and_symbolic_measurement_branches():
    run = example("ghz32")
    assert check_clifford(run) == {"choiStabilizers": 64, "independentReadouts": 62}
    with pytest.raises(ValueError, match="eight"):
        simulate_output(run)
    assert sum(j["prep"] is not None for j in run["jobs"]) == 31


def test_random_placements_and_nonclifford_circuits():
    rng = random.Random(792)
    for seed in range(32):
        n = rng.randrange(2, 6)
        homes = [rng.randrange(3) for _ in range(n)]
        m = {"homes": homes, "capacity": [homes.count(i) for i in range(3)],
             "slots": [rng.randrange(1, 4) for _ in range(3)],
             "links": [{"a": a, "b": b, "channel": rng.randrange(2)}
                       for a, b in itertools.combinations(range(3), 2)],
             "singleNs": 17, "localCxNs": 320, "remoteCxNs": 90_000}
        if seed % 2:
            m["factoryLanes"] = [[rng.randrange(count) for _ in range(count)] for count in m["slots"]]
        source = [f"qreg q[{n}];"]
        for _ in range(rng.randrange(12)):
            a, b = rng.sample(range(n), 2)
            if rng.randrange(3):
                source.append(f"cx q[{a}],q[{b}];")
            else:
                source.append(f"{rng.choice(['h', 't', 's', 'y', 'tdg'])} q[{a}];")
        run = compile_circuit("\n".join(source), m, seed=seed)
        assert simulate_output(run)[0] == pytest.approx(1)
        selected = next(x for x in run["comparison"] if x["policy"] == run["policy"])
        assert selected["predictedNs"] == min(x["predictedNs"] for x in run["comparison"])


def test_broken_link_phase_timeout_and_explicit_barrier():
    run = example("ghz")
    m = copy.deepcopy(run["machine"])
    m["links"].clear()
    with pytest.raises(ValueError, match="direct link"):
        compile_circuit(run["source"], m)
    with pytest.raises(ValueError, match="fence"):
        compile_circuit(run["source"]+"barrier q[1];", run["machine"])
    incomplete = compile_circuit(run["source"], run["machine"], seed=1, attempt_limit=1)
    assert incomplete["status"] == "timeout" and "jobs" not in incomplete
    run["jobs"][1]["negative"] = not run["jobs"][1]["negative"]
    with pytest.raises(ValueError, match="Bell phase"):
        check_inputs(run)


@pytest.mark.skipif(not available(), reason="requires the QCCDCert artifact")
@pytest.mark.parametrize("defect", ["reused_pair", "occupied_memory", "early_gate", "optical_conflict"])
def test_lean_refuses_forged_circuit(defect):
    run = example("contention" if defect == "optical_conflict" else "ghz")
    if defect == "reused_pair":
        run["jobs"][2]["prep"]["pair"] = run["jobs"][1]["prep"]["pair"]
    elif defect == "occupied_memory":
        run["jobs"][2]["prep"]["slots"][0] = run["jobs"][1]["prep"]["slots"][1]
    elif defect == "early_gate":
        gate = run["jobs"][2]
        gate["startNs"] = gate["prep"]["readyNs"] - 1
        gate["endNs"] = gate["startNs"] + run["machine"]["remoteCxNs"]
    else:
        prep = run["jobs"][2]["prep"]
        prep["readyNs"] -= prep["beginNs"]
        prep["beginNs"] = 0
    with pytest.raises(ValueError, match="invalid circuit"):
        certify(run, circuit=True)


def test_ghz_star_prefetches_three_pairs_for_sequential_gates():
    from qccd.site.distributed import factory_lane_run

    parallel = factory_lane_run(design="star-ghz")
    serial = factory_lane_run(False, design="star-ghz")
    requests = [job for job in parallel["jobs"] if job["prep"]]
    baseline = [job["prep"] for job in serial["jobs"] if job["prep"]]
    assert [job["gate"]["wires"] for job in requests] == [[0, 1], [0, 2], [0, 3]]
    assert [job["prep"]["attempts"] for job in requests] == [p["attempts"] for p in baseline]
    assert max(job["prep"]["beginNs"] for job in requests) < min(job["prep"]["readyNs"] for job in requests)
    assert all(a["readyNs"] <= b["beginNs"] for a, b in zip(baseline, baseline[1:]))
    assert requests[-1]["endNs"] < serial["jobs"][-1]["endNs"]
    compact = factory_lane_run(design="compact-star")
    assert compact["source"] == parallel["source"]
    hub = compact["machine"]["endpoints"][0]
    assert (hub["architecture"], hub["ports"], compact["machine"]["factoryLanes"][0]) == (
        "chain4", ["C2", "C3"], [0, 0])
    deliveries = [j["prep"] for j in compact["jobs"] if j["prep"]]
    assert [p["attempts"] for p in deliveries] == [p["attempts"] for p in baseline]
    assert all(a["readyNs"] <= b["beginNs"] for a, b in zip(deliveries, deliveries[1:]))
    junction = factory_lane_run(design="junction-star")
    assert junction["source"] == parallel["source"]
    assert junction["machine"]["endpoints"][1:] == parallel["machine"]["endpoints"][1:]
    deliveries = [j["prep"] for j in junction["jobs"] if j["prep"]]
    assert [p["attempts"] for p in deliveries] == [p["attempts"] for p in baseline]
    west, east, reused = deliveries
    assert west["slots"][0] == reused["slots"][0] != east["slots"][0]
    assert west["beginNs"] == east["beginNs"] < west["readyNs"] <= reused["beginNs"]

