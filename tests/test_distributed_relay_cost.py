from copy import deepcopy
from itertools import product

import pytest

from qccd.distributed.admission import RELAY_COST, certify, verification_session
from qccd.distributed.bridge import bridge_edges, certify_relay_cost, optical_levels
from qccd.distributed.circuit import compile_circuit, gates_qasm, source_gates
from qccd.distributed.circuit_replay import check_inputs, simulate_process


def optical_line(capacity, homes):
    return dict(routing="bridge", capacity=capacity, slots=[1]*len(capacity), homes=homes,
                links=[dict(a=i, b=i+1, channel=i) for i in range(len(capacity)-1)],
                singleNs=10, localCxNs=500, remoteCxNs=1602)


def test_four_sweep_price_includes_local_hops_and_repeated_modules():
    for size in range(2, 8):
        for path in product(range(4), repeat=size):
            if any(abs(a-b) > 1 for a, b in zip(path, path[1:])):
                continue
            distance = abs(path[-1]-path[0])
            count = sum(a != b for a,b in bridge_edges(path))
            assert count >= (distance if distance <= 1 else 4*(distance-1))


@verification_session()
def test_triangle_relay_minimum_survives_all_data_placements():
    source = "qreg q[3]; h q[0]; cx q[0],q[1]; cx q[1],q[2]; cx q[0],q[2];"
    run = compile_circuit(source, optical_line([1,1,1], [0,1,2]), seed=2)
    proof = certify_relay_cost(run, all_homes=True)
    assert proof["gateLowerBounds"] == [1,1,4]
    assert proof["attained"] and proof["scheduledPairs"] == proof["allHomes"]["lowerBound"] == 6
    assert proof["allHomes"]["attained"]
    assert simulate_process(run)["processFidelity"] == pytest.approx(1)
    _, gates = source_gates(source)
    levels = optical_levels(run["machine"], gates)
    levels[0][2] = 4
    with pytest.raises(ValueError, match="distance witness"):
        certify(dict(run=run, levels=levels), checker=RELAY_COST)
    damaged = deepcopy(run)
    next(j for j in damaged["jobs"] if j["prep"])["prep"] = None
    with pytest.raises(ValueError, match="circuit admission"):
        certify_relay_cost(damaged)


@verification_session()
def test_added_relays_and_changed_homes_have_distinct_minima():
    source = "qreg q[2]; h q[0]; cx q[0],q[1];"
    machine = optical_line([2,1,1,1],[0,3])
    run = compile_circuit(source, machine, seed=2)
    proof = certify_relay_cost(run, all_homes=True)
    assert run["machine"]["homes"] == [0,3,1,2]
    assert proof["attained"] and proof["gateLowerBounds"] == [8]
    assert proof["allHomes"]["lowerBound"] == 0 and not proof["allHomes"]["attained"]
    colocated = compile_circuit(source, dict(machine, homes=[0,0]), seed=2)
    best = certify_relay_cost(colocated, all_homes=True)
    assert best["scheduledPairs"] == 0 and best["allHomes"]["attained"]
    for case in (run, colocated):
        assert simulate_process(case)["processFidelity"] == pytest.approx(1)


@verification_session()
def test_shortcut_requires_a_relay_seat_and_a_working_port():
    source = "qreg q[2]; cx q[0],q[1];"
    machine = optical_line([1,1,1,1,0], [0,3])
    machine["links"] = [*machine["links"][:3], dict(a=0,b=4,channel=3), dict(a=3,b=4,channel=4)]
    run = compile_circuit(source, machine, seed=2)
    proof = certify_relay_cost(run)
    assert (proof["lowerBound"], proof["scheduledPairs"], proof["attained"]) == (8,8,True)
    # A valid but uninformative set of levels only certifies a lower bound.
    weak = certify(dict(run=run, levels=[]), checker=RELAY_COST)
    assert weak["lowerBound"] == 0 and weak["scheduledPairs"] == 8 and not weak["attained"]
    machine["capacity"][-1] = 1
    machine["slots"][-1] = 0
    proof = certify_relay_cost(compile_circuit(source, machine, seed=2))
    assert proof["lowerBound"] == 8 and proof["attained"]


@verification_session()
def test_pair_search_finds_better_homes_beyond_initial_placement_candidates():
    edges = [(1,4),(5,1),(4,1),(3,1),(4,0),(5,4),(4,0),(2,3),(2,5),(2,4)]
    source = gates_qasm(6,[dict(name="H",wires=[0]), *[dict(name="CX",wires=list(e)) for e in edges]])
    machine = optical_line([2,2,2,1], [0,1,2,3,0,2])
    machine.update(slots=[2]*4, singleNs=10_000, localCxNs=550_000, remoteCxNs=1_602_000)
    initial = compile_circuit(source, machine, optimize_placement=True, seed=2)
    searched = compile_circuit(source, dict(machine, relayPlacementObjective="bell-pairs"),
                               optimize_placement=True, seed=2)
    check_inputs(searched)
    certificate = certify_relay_cost(searched, all_homes=True)
    assert certificate["allHomes"]["attained"] and certificate["scheduledPairs"] == 9
    assert sum(job["prep"] is not None for job in initial["jobs"]) > certificate["scheduledPairs"]
    assert searched["routing"]["placement"]["predictedNs"] < initial["routing"]["placement"]["predictedNs"]
    assert simulate_process(searched)["processFidelity"] == pytest.approx(1)
