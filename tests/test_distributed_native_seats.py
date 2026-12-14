from copy import deepcopy
import json
from pathlib import Path

import pytest

from qccd.distributed.admission import NATIVE_SEAT_CUT, NATIVE_SEAT_SUBMISSION, certify, verification_session
from qccd.distributed.circuit import source_gates
from qccd.distributed.native_codesign import _proposal
from qccd.distributed.native_seats import seat_cut
from qccd.distributed.optical_cut import OpticalPlacementError


SOURCE = 'OPENQASM 2.0; include "qelib1.inc"; qreg q[2]; h q[0]; cx q[0],q[1];'


def machine():
    path = Path(__file__).resolve().parents[1] / "examples/distributed/resident-routing.machine.json"
    return json.loads(path.read_bytes())


def witness(m):
    with pytest.raises(OpticalPlacementError) as exc:
        seat_cut(SOURCE, m, *source_gates(SOURCE))
    return exc.value.witness


@verification_session()
def test_a_parked_factory_ion_removes_a_resident_trap():
    m = machine()
    m.update(capacity=[2, 1], links=[], reservedWorkPorts=[[0], [0]])
    m["endpoints"][0]["residentSites"] = ["C0", "C3"]
    free = _proposal(m, True)
    cut = witness(free)
    checked = certify(cut, checker=NATIVE_SEAT_CUT)
    assert checked["residentCapacity"] == [1, 1] and checked["portUpperBounds"] == [1, 1]
    assert checked["routingTheorem"].endswith(".no_routed_placement")
    # A larger physical inventory makes the original regional cut invalid.
    roomy = deepcopy(free)
    roomy["endpoints"][0]["residentSites"].append("C1")
    assert seat_cut(SOURCE, roomy, *source_gates(SOURCE)) is None
    with pytest.raises(ValueError, match="fit in the declared optical regions"):
        certify(dict(cut, machine=roomy), checker=NATIVE_SEAT_CUT)
    packed = dict(m, homes=[0, 0])
    fixed_cut = witness(packed)
    assert certify(fixed_cut, checker=NATIVE_SEAT_CUT)["theorem"].endswith(".residents_le")
    # Releasing fixed homes cannot carry an impossibility certificate about those homes into the search.
    case = dict(machine=packed, cut=fixed_cut)
    packet = dict(source=SOURCE, inputs=[case], bellBoundNs=100, minimizeRelayPairs=True)
    with pytest.raises(ValueError, match="fixed data ions fit"):
        certify(packet, checker=NATIVE_SEAT_SUBMISSION)


@verification_session()
def test_physical_ports_and_free_seats_bind_the_cut_to_the_submitted_machine():
    m = machine()
    m["endpoints"][0]["residentSites"] = ["C3"]
    cut = witness(m)
    assert cut["cut"]["interaction"] == [0, 1]
    checked = certify(cut, checker=NATIVE_SEAT_CUT)
    assert checked["portUpperBounds"] == [0, 1]
    assert checked["routingTheorem"].endswith(".fixed_no_routed")
    other = deepcopy(m)
    other["endpoints"][0]["residentSites"] = ["C0"]
    # Replacing hardware or the original circuit from inside a nested cut is forbidden.
    case = dict(machine=other, cut=dict(cut, machine=m))
    with pytest.raises(ValueError, match="available optical link crosses"):
        certify(dict(source=SOURCE, inputs=[case], bellBoundNs=100, minimizeRelayPairs=False),
                checker=NATIVE_SEAT_SUBMISSION)
    free = _proposal(m, True)
    fresh = certify(witness(free), checker=NATIVE_SEAT_CUT)
    assert fresh["regionSeats"] == [[0, 1], [1, 1]]


def test_work_port_bound_accounts_for_every_placement_and_preserves_spare_ports():
    m = _proposal(machine(), True)
    m["capacity"] = [2, 1]
    m["endpoints"][0]["residentSites"] = ["C0", "C3"]
    source = SOURCE.replace("q[2]", "q[3]") + " cx q[1],q[2];"
    with pytest.raises(OpticalPlacementError):
        seat_cut(source, m, *source_gates(source))
    # Moving both interacting wires to the chain leaves enough space for a local CNOT.
    assert seat_cut(SOURCE, m, *source_gates(SOURCE)) is None
    m["endpoints"][0]["residentSites"].append("C1")
    assert seat_cut(source, m, *source_gates(source)) is None


@verification_session()
def test_default_reserved_ports_and_embedded_trap_inventory():
    implicit = machine()
    del implicit["endpoints"]
    implicit["reservedWorkPorts"] = [[], [0]]
    assert certify(witness(implicit), checker=NATIVE_SEAT_CUT)["portUpperBounds"] == [0, 1]
    path = Path(__file__).resolve().parents[1] / "examples/distributed/relay-and-independent-cnot.machine.json"
    spec = json.loads(path.read_bytes())["endpoints"][0]
    spec.pop("residentSites", None)
    from qccd.distributed.endpoints import layouts
    m = machine()
    m["endpoints"][0] = spec
    layout = layouts(m)[0]
    width = len(layout.resident_sites) + 1
    m.update(capacity=[width, 1], homes=[0] * width)
    source = SOURCE.replace("q[2]", f"q[{width}]")
    with pytest.raises(OpticalPlacementError) as exc:
        seat_cut(source, m, *source_gates(source))
    proof = certify(exc.value.witness, checker=NATIVE_SEAT_CUT)
    assert proof["residentCapacity"][0] == width - 1


def test_no_seat_cut_excludes_a_feasible_small_entry_register():
    from itertools import combinations, product

    gates = source_gates(SOURCE)[1]
    checked = feasible = excluded = 0
    for cap, seats, reserve, link, fixed in product(
            (1, 2), (["C0"], ["C3"], ["C0", "C3"]), (None, [], [0]), (False, True),
            (None, [0, 1], [1, 0], [0, 0])):
        if fixed == [0, 0] and cap < 2:
            continue
        m = machine()
        m.update(capacity=[cap, 1], links=m["links"] if link else [])
        m["endpoints"][0]["residentSites"] = seats
        if reserve is not None:
            m["reservedWorkPorts"] = [reserve, [0]]
        if fixed is None:
            del m["homes"]
        else:
            m["homes"] = fixed
        exists = False
        for homes in ([fixed] if fixed is not None else product(range(2), repeat=2)):
            counts = [homes.count(i) for i in range(2)]
            if counts[0] > cap or counts[1] > 1:
                continue
            remote = homes[0] != homes[1]
            if remote and (not link or reserve == []):
                continue
            for used in combinations(seats, counts[0]):
                if "C3" in used and (remote or reserve == [0]):
                    continue
                exists = True
        try:
            seat_cut(SOURCE, m, 2, gates)
        except OpticalPlacementError:
            assert not exists, m
            excluded += 1
        checked += 1
        feasible += exists
    assert checked == 126 and feasible > 20 and excluded > 20


@verification_session()
def test_native_reserved_route_can_go_around_a_module_without_a_work_ion():
    from qccd.distributed.admission import RESERVED_RELAY_PORTS
    from qccd.distributed.circuit import compile_circuit
    from qccd.distributed.circuit_replay import check_inputs, simulate_process

    links = [dict(a=a, b=b, channel=i) for i, (a, b) in enumerate([(0, 1), (0, 2), (1, 3), (2, 3)])]
    m = dict(capacity=[1] * 4, slots=[1] * 4, homes=[0, 3], links=links, reservedWorkPorts=[[0], [], [0], [0]],
             routing="bridge", singleNs=10000, localCxNs=550000, remoteCxNs=1602000)
    run = compile_circuit(SOURCE, m, seed=17, relay_policy="reserved-ports")
    check_inputs(run)
    assert run["machine"]["homes"] == [0, 3, 2] and run["routing"]["cxSpans"] == [4]
    for op in run["jobs"]:
        if op["prep"]:
            for wire, port in zip(op["gate"]["wires"], op["prep"]["slots"], strict=True):
                assert port in m["reservedWorkPorts"][run["machine"]["homes"][wire]]
    assert simulate_process(run)["processFidelity"] > 1 - 1e-10
    assert certify(run, checker=RESERVED_RELAY_PORTS)["scheduledPairs"] == 4
    changed = deepcopy(run)
    changed["machine"]["reservedWorkPorts"][2] = []
    with pytest.raises(ValueError, match="unreserved port"):
        certify(changed, checker=RESERVED_RELAY_PORTS)
