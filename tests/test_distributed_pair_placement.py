from copy import deepcopy
from itertools import combinations, product
from random import Random

import pytest

from qccd.distributed.admission import PAIR_PLACEMENT, certify, verification_session
from qccd.distributed.circuit import compile_circuit, gates_qasm, prepare_circuit, source_gates
from qccd.distributed.circuit_replay import simulate_process
from qccd.distributed.pair_placement import apply, limits_for, optimize, select_homes, verify
from qccd.distributed.placement import choose_homes


def test_minimum_matches_exhaustive_placements_with_shared_seats():
    rng = Random(43)
    for _ in range(600):
        width, mods = rng.randint(1, 5), rng.randint(1, 4)
        caps = [rng.randrange(4) for _ in range(mods)]
        limits = [(a, rng.randrange(a+1)) for a in caps]
        links = {edge for edge in combinations(range(mods), 2) if rng.randrange(2)}
        m = dict(capacity=caps, slots=[rng.randrange(3) for _ in caps], links=[dict(a=a,b=b) for a,b in links])
        edges = [e for e in combinations(range(width), 2) for _ in range(rng.randrange(3))]
        gates = [dict(name="CX", wires=e) for e in edges]

        def cost(homes):
            remote = [(homes[q], homes[r]) for q,r in edges if homes[q] != homes[r]]
            uses = {n for edge in remote for n in edge}
            if (any(tuple(sorted(e)) not in links for e in remote) or any(not m["slots"][n] for n in uses)
                    or any(homes.count(i) > caps_with_port[i in uses] for i,caps_with_port in enumerate(limits))):
                return None
            return len(remote)

        expected = min((n for h in product(range(mods), repeat=width) if (n := cost(h)) is not None), default=None)
        initial = [rng.randrange(mods) for _ in range(width)]
        chosen = select_homes(m, width, gates, limits, initial)
        assert (chosen is None) == (expected is None)
        if chosen is not None:
            assert cost(chosen) == expected


def test_shared_and_reserved_loading_ports_change_which_homes_can_serve_a_pair():
    src = "qreg q[3]; cx q[0],q[1]; cx q[1],q[2];"
    left = dict(architecture="chain4",gate="C0",storage="C1",ports=["C3"],residentSites=["C0","C3"])
    right = dict(architecture="chain4",gate="C0",storage="C1",ports=["C3"],residentSites=["C0"])
    m = dict(capacity=[2,1], slots=[1,1], links=[dict(a=0,b=1,channel=0)],endpoints=[left,right],
             singleNs=10,localCxNs=100,remoteCxNs=1602)
    assert limits_for(m) == [[2,1],[1,1]]
    assert select_homes(m,*source_gates(src),limits_for(m)) is None
    left["ports"] = ["C2"]
    assert limits_for(m) == [[2,2],[1,1]]
    assert select_homes(m,*source_gates(src),limits_for(m)) is not None
    parked = dict(m,reservedWorkPorts=[[],[0]])
    assert limits_for(parked) == [[2,0],[1,1]]
    assert select_homes(parked,*source_gates(src),limits_for(parked)) is None


def test_parallel_time_breaks_ties_among_low_pair_placements():
    edges = [(0,2),(1,4),(2,1),(0,4),(1,2),(1,0),(1,4)]
    gates = [dict(name="H",wires=[0]),dict(name="H",wires=[3]),*(dict(name="CX",wires=e) for e in edges)]
    source = gates_qasm(5,gates)
    m = dict(capacity=[2,2,1],slots=[2,2,2],factoryLanes=[[0,1],[0,0],[0,1]],
             links=[dict(a=a,b=b,channel=i) for i,(a,b) in enumerate(combinations(range(3),2))],
             singleNs=10_000,localCxNs=550_000,remoteCxNs=1_602_000)
    candidates = []
    for h in product(range(3),repeat=5):
        if all(h.count(i) <= cap for i,cap in enumerate(m["capacity"])):
            _,_,(_,pred,winner) = prepare_circuit(source,dict(m,homes=list(h)))
            candidates.append((sum(h[q] != h[r] for q,r in edges),pred[winner][0]))
    fast, regular = choose_homes(m,5,gates)
    low, constrained = choose_homes(m,5,gates,minimize_pairs=True)
    assert select_homes(m,5,gates,limits_for(m),low["homes"]) == low["homes"]
    assert (constrained["remoteGates"],constrained["predictedNs"]) == min(candidates)
    assert regular["remoteGates"] > constrained["remoteGates"] and regular["predictedNs"] < constrained["predictedNs"]
    for machine in (fast,low):
        assert simulate_process(compile_circuit(source,machine))["processFidelity"] == pytest.approx(1)


@verification_session()
def test_minimum_binds_placement_and_each_actual_bell_request():
    src = 'OPENQASM 2.0; include "qelib1.inc"; qreg q[3]; h q[0]; cx q[0],q[1]; swap q[1],q[2];'
    m = dict(capacity=[2,1], slots=[1,1], homes=[0,0,1], links=[dict(a=0,b=1,channel=0)],
             singleNs=10, localCxNs=500, remoteCxNs=1602)
    record = optimize(src,m)
    assert record["certificate"]["pairs"] == 1 and record["certificate"]["sourceCnots"] == 4
    placed = apply(src,m,record)
    actual = compile_circuit(src,placed,seed=2)
    assert verify(record,run=actual)["scheduledPairs"] == 1
    assert simulate_process(actual)["processFidelity"] == pytest.approx(1)
    packet = {k:v for k,v in record.items() if k != "certificate"}
    with pytest.raises(ValueError, match="consumes fewer"):
        certify(dict(packet, homes=m["homes"]), checker=PAIR_PLACEMENT)
    with pytest.raises(ValueError, match="different"):
        verify(record,run=compile_circuit(src,m))
    damaged = deepcopy(actual)
    next(job for job in damaged["jobs"] if job["prep"])["prep"] = None
    with pytest.raises(ValueError):
        verify(record,run=damaged)
    with pytest.raises(ValueError, match="different circuit"):
        apply(src,dict(m,slots=[2,1]),record)
    with pytest.raises(ValueError, match="limits differ"):
        verify(dict(record, seatLimits=[[1,1],[1,1]]))


@verification_session()
def test_infeasible_and_unit_capacity_certificates():
    src = 'qreg q[3]; cx q[0],q[1]; cx q[2],q[0]; cx q[1],q[2];'
    m = dict(capacity=[1]*3, slots=[1]*3, links=[dict(a=0,b=1,channel=0),dict(a=1,b=2,channel=1)],
             singleNs=10,localCxNs=500,remoteCxNs=1602)
    assert optimize(src,m)["certificate"]["status"] == "infeasible"
    m["links"].append(dict(a=0,b=2,channel=2))
    record = optimize(src,m)
    assert record["certificate"]["pairs"] == 3 and record["certificate"]["theorem"].endswith(".single_seats")
    with pytest.raises(ValueError, match="eligible placement exists"):
        certify(dict(record,homes=None),checker=PAIR_PLACEMENT)
    with pytest.raises(ValueError, match="direct routing"):
        limits_for(dict(m,routing="bridge"))
