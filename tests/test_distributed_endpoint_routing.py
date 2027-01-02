import json
from copy import deepcopy
from pathlib import Path

import pytest

from qccd.distributed.admission import ENDPOINT_ROUTE, certify, verification_session
from qccd.distributed.circuit import compile_circuit
from qccd.distributed.continuous import (
    check_route_searches, compile_targets, feedback_schedule, native_route_groups, routing_receipts,
)
from qccd.distributed.endpoint_routing import check_feedback, compile_endpoint
from qccd.distributed.handoff import DEFAULT_FLIGHT_NS


def narrow_chain():
    compiled = Path(__file__).resolve().parents[1] / "qccd/site/compiled"
    machine = json.loads((compiled / "distributed/chain-grid.machine.json").read_bytes())
    arch = json.loads((compiled / "chain4.arch.json").read_bytes())
    site = next(n for n in arch["geometry"]["nodes"] if n["id"] == "C1")
    site.update(capacity=1, capacity_explicit=True)
    machine["endpoints"][0] = dict(architecture=arch, gate="C0", storage="C2", ports=["C3"], residentSites=["C1"])
    return compile_circuit('OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[2];\ncx q[0],q[1];', machine, seed=2)


def test_minimum_policy_requires_evidence():
    with pytest.raises(ValueError, match="requires a route proof"):
        check_route_searches({"machine": {"endpointRouting": "minimum-moves"}}, {"0": {}})


def test_place_and_route_requires_evidence_on_every_module():
    with pytest.raises(ValueError, match="requires a route proof"):
        check_route_searches({"machine": {"endpointRouting": "place-and-route"}}, {"1": {}})


def test_route_groups_preserve_scalar_pulse_boundaries():
    move = {"ion": 2, "path": 3}
    execution = {"instructions": [{"transport": {"moves": [move]}}, {"idle": {}},
                                  {"broadcast": {"pulses": [{}, {}]}}, {"reset": {}}]}
    assert native_route_groups(execution) == [[move], [], []]
    execution["instructions"].append({"transport": {"moves": [move]}})
    with pytest.raises(ValueError, match="after the last endpoint token"):
        native_route_groups(execution)


@pytest.mark.parametrize("options, says", [
    (dict(restore_register=True, feedback_plan={}), "fixed entry placement"),
    (dict(restore_register=True, minimum_moves=True, resident_sites=("C0",)), "fixed entry placement"),
    (dict(joint_shuttles=True, minimum_moves=True), "its own endpoint routing policy"),
    (dict(whole_itinerary=True, feedback_plan={}, resident_sites=("C0",)), "its own endpoint routing policy"),
    (dict(feedback_plan={}), "its resident domain"),
])
def test_routers_that_exclude_each_other_are_refused(options, says):
    with pytest.raises(ValueError, match=says):
        compile_endpoint(None, None, "endpoint.qasm", "out", initial_sites=("C0",), **options)


def test_a_callers_plan_starts_on_declared_seats_and_its_own_ports():
    start, trips, seats = [0, 2], {1: (2, 1)}, {0, 4}                # one resident, one work ion at port 2
    check_feedback({"initial": [4, 2]}, start, trips, seats)
    for initial in ([4, 3], [5, 2], [2, 2], [4], [True, 2]):
        with pytest.raises(ValueError, match="declared resident sites or work ports"):
            check_feedback({"initial": initial}, start, trips, seats)


@pytest.mark.cert
def test_minimum_round_trip_through_occupied_chain(tmp_path):
    run = narrow_chain()
    with verification_session():
        targets = compile_targets(run, tmp_path)
        # A downloaded fixed-seat receipt from before the shared state-space lemma.
        targets["0"]["routingSearch"]["receipt"]["checker_sha256"] = (
            "e0892736fa5dcf9983a12094a0b2cb35d1df3af73ea9c7172aecf1ab7629bb20")
        assert check_route_searches(run, targets) == [
            dict(module=0, moves=7, theorem="QCCD.Distributed.EndpointRouteSearch.route")]
        groups = native_route_groups(targets["0"]["execution"])
        # Six edges take the work ion out and back. One move clears the single-capacity site.
        assert [move["ion"] for group in groups for move in group] == [0] + [1] * 6

        search = targets["0"]["routingSearch"]
        impossible = deepcopy(search["request"])
        geometry = impossible["device"]["base"]["geometry"]
        geometry["paths"] = [p for p in geometry["paths"] if p["src"] != 3]
        assert certify(impossible, checker=ENDPOINT_ROUTE)["status"] == "unreachable"

        search["request"]["initial"].reverse()
        with pytest.raises(ValueError, match="source or floorplan"):
            check_route_searches(run, targets)


@pytest.mark.cert
def test_joint_search_routes_from_another_declared_seat(tmp_path):
    run = narrow_chain()
    spec = run["machine"]["endpoints"][0]
    geometry = spec["architecture"]["geometry"]
    geometry["nodes"].append(dict(geometry["nodes"][0], id="Pocket", pos=[0, 2], degree=0))
    spec["residentSites"] = ["Pocket", "C1", "C0", "C3"]
    # The data ion can never leave Pocket. C1 costs seven moves. C0 costs six.
    # The work ion already occupies C3.
    run = compile_circuit(run["source"], run["machine"], seed=2)
    with verification_session():
        targets = compile_targets(run, tmp_path / "fallback")
        target = targets["0"]
        proof = target["routingSearch"]["receipt"]
        assert proof["initial"] == target["execution"]["initial"] == [0, 3]
        assert (proof["placements"], proof["moves"]) == (3, 6)
        assert check_route_searches(run, targets)[0]["theorem"] == "QCCD.Distributed.ResidentRouting.route"
        feedback_schedule(run, targets, DEFAULT_FLIGHT_NS, clock_model="device")

        # The explicit policy must search even when the default arrangement is feasible.
        spec = run["machine"]["endpoints"][0]
        spec["residentSites"] = ["C1", "C0"]
        run["machine"]["endpointRouting"] = "place-and-route"
        run = compile_circuit(run["source"], run["machine"], seed=2)
        chosen = compile_targets(run, tmp_path / "optimized")
        assert all("residentSites" in t["routingSearch"]["request"] for t in chosen.values())
        assert chosen["0"]["routingSearch"]["receipt"]["moves"] == 6
        reports, joint = routing_receipts(run, chosen)
        assert joint["theorem"] == "QCCD.Distributed.ResidentNetwork.total_minimum"
        assert joint["totalMoves"] == sum(row["moves"] for row in reports)
        altered = deepcopy(chosen)
        move = next(event for event in altered["0"]["execution"]["instructions"] if "transport" in event)
        move["transport"]["moves"][0]["ion"] = 0
        with pytest.raises(ValueError, match="executed transports differ"):
            check_route_searches(run, altered)
        chosen["0"]["routingSearch"]["request"]["residentSites"].reverse()
        with pytest.raises(ValueError, match="source or floorplan"):
            check_route_searches(run, chosen)
