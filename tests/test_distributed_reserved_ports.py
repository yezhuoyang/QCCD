from copy import deepcopy
from dataclasses import replace
from itertools import combinations
import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from qccd.distributed.admission import FACTORY_PORTS, INSTALLED_PORTS, certify, verification_session
from qccd.distributed.circuit import usable_slots, validate_machine
from qccd.distributed.circuit_clock import port_witness
from qccd.distributed.endpoints import layouts
from qccd.distributed.native_sequence import installed_ports_input
from qccd.distributed.sequence_synthesis import candidate_libraries, route_before_partition


ROOT = Path(__file__).resolve().parents[1]
BELL = 'OPENQASM 2.0; include "qelib1.inc"; qreg q[2]; h q[0]; cx q[0],q[1];'


def crowded_chain():
    path = ROOT / "examples/distributed/feedback-chain-racetrack.machine.json"
    m = json.loads(path.read_bytes())
    m["factoryPortPolicy"] = "lane-aware"
    m["endpoints"][0]["residentSites"] = ["C3", "C2"]
    m["reservedWorkPorts"] = [[1], [0]]
    return m


def test_parked_port_is_chosen_with_only_one_spare_seat():
    m = crowded_chain()
    assert usable_slots(m) == [[1], [0]]
    lib, = candidate_libraries(BELL, m, 8, 2)
    run, = lib
    assert [j["prep"]["slots"] for j in run["jobs"] if j["prep"]] == [[1, 0]]
    m.update(homes=[0, 0], capacity=[2, 1])
    with pytest.raises(ValueError, match="distinct resident sites"):
        validate_machine(m, 2, gates=[])


def test_pinned_allocation_matches_exhaustive_port_and_lane_maxima():
    m = crowded_chain()
    m["endpoints"][0] = dict(architecture="race8", gate="S0", storage="S1",
                            ports=["S2", "S3", "S5", "S6"], residentSites=["S0", "S2", "S3", "S5"])
    layout = layouts(m)[0]
    lanes = [0, 0, 1, 2]
    subsets = [set(group) for k in range(5) for group in combinations(range(4), k)]
    for fixed in subsets:
        hw = replace(layout, reserved_ports=tuple(sorted(fixed)))
        for residents in range(len(hw.unreserved_seats) + 1):
            feasible = [s for s in subsets if fixed <= s and
                        len(set(hw.resident_sites) - {hw.ports[i] for i in s}) >= residents]
            selected = set(hw.available_slots(4, residents, lanes))
            assert selected in feasible
            assert len(selected) == max(map(len, feasible))
            assert len({lanes[i] for i in selected}) == max(len({lanes[i] for i in s}) for s in feasible)


def test_routing_uses_the_relay_with_work_ions_and_preserves_the_installed_links():
    leaf = dict(architecture="chain4", gate="C0", storage="C1", ports=["C3"])
    links = [dict(a=a, b=b, channel=i) for i, (a, b) in enumerate([(0, 1), (1, 3), (0, 2), (2, 3)])]
    machine = dict(crowded_chain(), capacity=[1]*4, homes=[0, 3], slots=[1]*4, routing="bridge",
                   endpoints=[leaf]*4, factoryLanes=[[0]]*4, reservedWorkPorts=[[0], [], [0], [0]], links=links)
    _, installed, route = route_before_partition(BELL, machine)
    assert route["routing"]["cxSpans"] == [4]
    assert installed["homes"] == [0, 3, 2] and installed["links"] == links


@verification_session()
def test_lean_rejects_replacing_a_reserved_port_with_another_reachable_port():
    machine = crowded_chain()
    rows = port_witness(layouts(machine), usable_slots(machine))
    packet = dict(machine=machine, portAllocations=rows)
    result = certify(packet, checker=FACTORY_PORTS)["portAllocations"][0]
    assert result["parkedSites"] == ["C2"] and result["dataSites"] == ["C3"]
    assert result["optimalityTheorem"].endswith(".optimal_with_parked")
    assert result["allocator"].endswith(".allocate_with_parked")
    rows[0]["slots"] = [0]
    with pytest.raises(ValueError, match="omits a reachable reserved"):
        certify(packet, checker=FACTORY_PORTS)


@verification_session()
def test_lean_binds_issued_leases_and_native_work_ions_on_a_signed_arm():
    archive = ROOT / "qccd/site/compiled/distributed/phase-ghz3.zip"
    with ZipFile(archive) as z:
        request = json.loads(z.read("sequence.json"))
    packet = installed_ports_input(request)
    packet["banks"] = [[packet["banks"][0][0]]]
    assert certify(packet, checker=INSTALLED_PORTS)["issuedEndpoints"] == 2
    wrong_slot = deepcopy(packet)
    job = next(j for j in wrong_slot["banks"][0][0]["circuit"]["jobs"] if j["prep"])
    job["prep"]["slots"][0] = 1
    with pytest.raises(ValueError, match="unreserved or unreachable"):
        certify(wrong_slot, checker=INSTALLED_PORTS)
    endpoint = packet["banks"][0][0]["endpoints"][0]
    initial = endpoint["execution"]["initial"]
    initial[-1] = initial[0]
    with pytest.raises(ValueError, match="native work register"):
        certify(packet, checker=INSTALLED_PORTS)


def test_fanout_reservations_change_which_preparations_can_overlap():
    from qccd.distributed.circuit import compile_circuit

    examples = ROOT / "examples/distributed"
    source = (examples / "factory-fanout.qasm").read_text()
    machines = []
    for name, simultaneous in (("shared", False), ("independent", True)):
        machine = json.loads((examples / f"fanout-{name}.machine.json").read_bytes())
        run = compile_circuit(source, machine, seed=2)
        first, second = (job["prep"] for job in run["jobs"] if job["prep"])
        assert (second["beginNs"] < first["readyNs"]) == simultaneous
        assert [first["slots"][0], second["slots"][0]] == machine.pop("reservedWorkPorts")[0]
        machines.append(machine)
    assert machines[0] == machines[1]


def test_shared_lane_reserves_the_next_output_before_branch_dependent_cooling():
    from qccd.distributed.shared_clock import reserve_queued_ports

    def event(kind, parents, locks):
        return dict(kind=kind, parents=set(parents), locks=locks)

    clock = {
        "first": event("factory", [], ["factory/0", "site/0/S2"]),
        "second": event("factory", ["first"], ["factory/0", "site/0/S4"]),
        "detector": event("m2", ["first"], []),
        "recool": event("cool", ["detector"], ["site/0/S4"]),
        "initialCool": event("cool", [], ["site/0/S4"]),
    }
    reserve_queued_ports(clock)
    assert clock["recool"]["parents"] == {"detector", "second"}
    assert clock["initialCool"]["parents"] == set()


def test_published_fanout_registers_bind_each_native_arm_to_the_editable_machine():
    from hashlib import sha256
    from qccd.distributed.admission import run_bytes
    from qccd.site.distributed_sequence import ASSETS, PORT_DESIGNS

    examples = ROOT / "examples/distributed"
    for slug, _ in PORT_DESIGNS:
        with ZipFile(ASSETS / f"{slug}.zip") as archive:
            request = json.loads(archive.read("sequence.json"))
            receipt = json.loads(archive.read("receipt.json"))
            machine = json.loads((examples / f"{slug}.machine.json").read_bytes())
            assert machine == json.loads(archive.read("machine.json")) == request["synthesis"]["machine"]
            assert request["source"] == (examples / "factory-fanout.qasm").read_text()
        assert receipt["run_sha256"] == sha256(run_bytes(request)).hexdigest()
        proof = receipt["installedPorts"]
        assert proof["arms"] == receipt["checkedPrograms"] and receipt["signedBranches"] == 64
        assert [row["reservedSlots"] for row in proof["portAllocations"]] == machine["reservedWorkPorts"]
