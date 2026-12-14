from copy import deepcopy
from itertools import combinations, product

import pytest

from qccd.distributed.admission import RAIL_SEAT_CUT, RAIL_SEAT_SUBMISSION, certify, verification_session
from qccd.distributed.circuit import compile_circuit, source_gates
from qccd.distributed.circuit_clock import plan_circuit
from qccd.distributed.circuit_replay import simulate_output
from qccd.distributed.native_rails import rail_cut
from qccd.distributed.native_seats import seat_cut
from qccd.distributed.optical_cut import OpticalPlacementError, RAIL_SEAT_FORMAT, verify_cut
from qccd.site.distributed_screening import SOURCE, comb_proposals, rail_proposals


def obstruction(machine):
    with pytest.raises(OpticalPlacementError) as exc:
        rail_cut(SOURCE, machine, *source_gates(SOURCE))
    assert exc.value.witness["format"] == RAIL_SEAT_FORMAT
    return exc.value.witness


@verification_session()
def test_comb_requires_a_deliverable_work_port_and_a_distinct_resident_site():
    (_, bad), (_, seat), (_, spine) = comb_proposals()
    assert seat_cut(SOURCE, bad, *source_gates(SOURCE)) is None
    packet = obstruction(bad)
    for compile_fn in (compile_circuit, plan_circuit):
        for free_homes in (False, True):
            with pytest.raises(OpticalPlacementError) as failure:
                compile_fn(SOURCE, bad, optimize_placement=free_homes)
            assert failure.value.witness["format"] == RAIL_SEAT_FORMAT
            assert ("homes" in failure.value.witness["machine"]) == (not free_homes)
    result = verify_cut(packet)
    assert result["portUpperBounds"] == [0, 1] and result["residentCapacity"] == [1, 1]
    assert result["railCuts"] == [dict(module=0, slots=[1, 2],
                                      blockedJourneys=[["Port1", "Store"], ["Port2", "Store"]])]
    assert result["deliveryBound"].endswith(".delivered_ports_le")
    false = deepcopy(packet)
    false["boundaries"][0]["blockedSlots"].append(0)
    with pytest.raises(ValueError, match="active port"):
        certify(false, checker=RAIL_SEAT_CUT)
    case = dict(machine=seat, cut=dict(packet, cut=dict(packet["cut"], machine=bad)))
    with pytest.raises(ValueError, match="available optical link crosses"):
        certify(dict(source=SOURCE, minimizeRelayPairs=False, inputs=[case], bellBoundNs=1), checker=RAIL_SEAT_SUBMISSION)
    free = {k: v for k, v in bad.items() if k != "homes"}
    assert verify_cut(obstruction(free))["routingTheorem"].endswith(".no_routed_placement")
    assert rail_cut(SOURCE, dict(free, capacity=[1, 2]), *source_gates(SOURCE)) is None
    for repair, slot in ((seat, 0), (spine, 1)):
        assert rail_cut(SOURCE, repair, *source_gates(SOURCE)) is None
        run = compile_circuit(SOURCE, repair, seed=2)
        assert [j["prep"]["slots"] for j in run["jobs"] if j["prep"]] == [[slot, 0]]
        assert simulate_output(run)[0] == pytest.approx(1)


@verification_session()
def test_parked_ions_remain_on_disconnected_ports_when_pricing_relay_seats():
    (_, broken), _, _ = rail_proposals()
    hub, chain = broken["endpoints"]
    occupied = dict(chain, residentSites=["C3"])
    machine = dict(broken, routing="bridge", capacity=[1]*4, homes=[0, 3], slots=[1, 2, 1, 1],
                   endpoints=[chain, hub, occupied, chain], factoryLanes=[[0], [4, 8], [0], [0]],
                   reservedWorkPorts=[[0], [0, 1], [0], [0]], links=[
                       dict(a=a, b=b, channel=i) for i, (a, b) in enumerate(((0, 1), (1, 3), (0, 2), (2, 3)))])
    packet = obstruction(machine)
    result = verify_cut(packet)
    assert result["residentCapacity"] == [1, 1, 0, 1]
    assert [r["module"] for r in result["railCuts"]] == [1]
    repaired = deepcopy(machine)
    repaired["endpoints"][2]["residentSites"].append("C0")
    assert rail_cut(SOURCE, repaired, *source_gates(SOURCE)) is None
    run = compile_circuit(SOURCE, repaired, seed=2, relay_policy="reserved-ports")
    assert all(1 not in [run["machine"]["homes"][q] for q in j["gate"]["wires"]] for j in run["jobs"])
    assert sum(j["prep"] is not None for j in run["jobs"]) == 4
    assert simulate_output(run)[0] == pytest.approx(1)


def test_combined_exclusion_agrees_with_explicit_entry_assignments():
    (_, intact) = comb_proposals()[2]
    sites = ["Gate", "Port0", "Port1", "Port2"]
    passed = rejected = 0
    for severed, count, n, parked in product((False, True), range(1, 5), (1, 2, 3),
                                              (None, [0], [1], [0, 1])):
        source = f"qreg q[{n+1}]; h q[0]; cx q[0],q[{n}];"
        args = source_gates(source)
        for data in combinations(sites, count):
            m = deepcopy(intact)
            m.update(capacity=[n, 1], homes=[0]*n + [1])
            ep = m["endpoints"][0]
            ep["residentSites"] = list(data)
            if severed:
                graph = ep["architecture"]["geometry"]
                graph["segments"] = [s for s in graph["segments"] if s["id"] != "J0_S1"]
            reachable = ["Port0"] if severed else ep["ports"]
            reserved = []
            if parked is not None:
                m["reservedWorkPorts"] = [parked, [0]]
                reserved = [ep["ports"][s] for s in parked]
                reachable = [site for site in reachable if site in reserved]
            assignment = any(work not in residents and all(p not in residents for p in reserved)
                             for residents, work in product(combinations(data, n), reachable))
            try:
                seat_cut(source, m, *args)
                rail_cut(source, m, *args)
            except OpticalPlacementError:
                assert not assignment
                rejected += 1
            else:
                assert assignment
                passed += 1
    assert passed > 0 and rejected > 0 and passed + rejected == 360
