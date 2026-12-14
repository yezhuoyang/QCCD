import json
from copy import deepcopy
from itertools import product
from zipfile import ZipFile

import pytest

from qccd.distributed.admission import NATIVE_BLOCK_BUDGET, NATIVE_BLOCK_MACHINES, certify, run_bytes, verification_session
from qccd.distributed.channel_profile import compile_channel_profile
from qccd.distributed.controller_bundle import check_channel_inputs
from qccd.distributed.local_block_budget import plan_local_blocks
from qccd.site.distributed_block_limit import proposals
from qccd.site import distributed_native_block_seats as study


SOURCE = 'OPENQASM 2.0; include "qelib1.inc"; qreg q[2]; h q[0]; cx q[0],q[1];'


def one_seat_each():
    machine = proposals()[-1]
    for endpoint in machine["endpoints"]:
        endpoint["residentSites"] = [endpoint["gate"]]
    return machine


@pytest.mark.parametrize("pair,single,idle", [((0, 1), 2, 3), ((1, 3), 0, 2), ((2, 0), 3, 1)])
def test_gate_access_keeps_the_full_register_and_uses_sparse_operand_ids(pair, single, idle):
    from qccd.distributed.circuit import gates_qasm, source_gates
    from qccd.distributed.endpoints import layouts
    from qccd.distributed.local_block_budget import prefer_gate_access

    machine = dict(study.split_rail_machine(1), links=[])
    gates = [dict(name="CX", wires=list(pair)), dict(name="H", wires=[single])]
    source = gates_qasm(4, gates)
    original = [int(q in pair) for q in range(4)]
    homes = prefer_gate_access(source, machine, gates, layouts(machine), machine["capacity"], original)
    assert len(homes) == 4 and homes.count(0) == homes.count(1) == 2
    assert [homes[q] for q in (*pair, single, idle)] == [0, 0, 1, 1]
    assert source_gates(source) == (4, gates)
    # No preference can split an interacting pair, even when it would free a trap.
    extra = [*gates, dict(name="H", wires=[idle])]
    assert prefer_gate_access(gates_qasm(4, extra), machine, extra, layouts(machine),
                              machine["capacity"], original) == original


def test_idle_register_archive_binds_source_and_both_native_modules():
    with ZipFile(study.ASSETS / f"{study.IDLE}.zip") as archive:
        assert archive.read("input.qasm") == study.IDLE_SOURCE.encode()
        assert json.loads(archive.read("machine.json")) == study.split_rail_machine(1)
        receipt = json.loads(archive.read("receipt.json"))
        assert receipt["machineBinding"]["installedHomes"] == [0, 0, 1, 1]
        assert (receipt["dataQubits"], receipt["remoteCalls"], receipt["signedBranches"]) == (4, 0, 1)


@verification_session()
def test_free_placement_routes_around_a_severed_storage_rail():
    machine = one_seat_each()
    for ep in machine["endpoints"]:
        ep["residentSites"].append(ep["storage"])
    _, original = plan_local_blocks(SOURCE, machine, 7)
    module = original["homes"][0]
    ep = machine["endpoints"][module]
    geometry = ep["architecture"]["geometry"]
    geometry["segments"] = [s for s in geometry["segments"] if ep["storage"] not in s["ends"]]
    _, repaired = plan_local_blocks(SOURCE, machine, 7)
    assert repaired["homes"] == [1-module, 1-module]
    # A planning preference cannot discard fixed homes or certify an unreachable controller.
    fixed = dict(machine, homes=[module, module])
    _, declared = plan_local_blocks(SOURCE, fixed, 7)
    assert declared["homes"] == fixed["homes"]
    other = machine["endpoints"][1-module]
    other["architecture"]["geometry"]["segments"] = [
        s for s in other["architecture"]["geometry"]["segments"] if other["storage"] not in s["ends"]]
    assert plan_local_blocks(SOURCE, machine, 7)[1]["status"] == "local"


@verification_session()
def test_native_seat_cut_binds_original_hardware_and_signed_budget(tmp_path):
    machine = one_seat_each()
    packet, receipt = plan_local_blocks(SOURCE, machine, 7)
    assert packet["machine"] == machine and packet["machine"]["links"]
    assert receipt["residentCapacity"] == [1, 1] and receipt["minimumArmsPerRemoteBlock"] == 8
    legal = [homes for homes in product(range(2), repeat=2) if max(map(homes.count, (0, 1))) <= 1]
    assert legal == [(0, 1), (1, 0)]
    roomy = deepcopy(machine)
    ep = roomy["endpoints"][0]
    ep["residentSites"].append(ep["storage"])
    for change in (dict(machine=roomy), dict(blockLimit=8), dict(groups=[[0], [1]]),
                   dict(source=SOURCE.replace("cx q[0],q[1];", "x q[1];"))):
        with pytest.raises(ValueError):
            certify(dict(packet, **change), checker=NATIVE_BLOCK_BUDGET)
    _, placed = plan_local_blocks(SOURCE, roomy, 7)
    assert placed["homes"] == [0, 0]
    original = tmp_path / "original.json"
    original.write_bytes(run_bytes(machine))
    check_channel_inputs(packet, machines=[original], block_limit=7)
    with pytest.raises(ValueError, match="original block limit"):
        check_channel_inputs(packet, block_limit=8)


@verification_session()
def test_exhausted_wiring_family_checks_the_unmodified_template(tmp_path):
    machine = one_seat_each()
    machine.pop("factoryLanes")
    template, source, profile, proof = (tmp_path / n for n in ("template.json", "bell.qasm", "profile.json", "proof.zip"))
    template.write_bytes(run_bytes(machine))
    source.write_text(SOURCE)
    profile.write_bytes(run_bytes(dict(defaultNs=8000000, channels=[])))
    verdict = compile_channel_profile(source, [template], profile, proof, limit=7, lane_budget=3, simulate=True)
    assert verdict["status"] == "no-controller-within-block-limit" and verdict["wirings"] == 2
    assert verdict["selectedInput"] is None and verdict["simulations"] == []
    assert all(g["blockCut"]["residentCapacity"] == [1, 1] for g in verdict["machines"])
    with ZipFile(proof) as archive:
        packet = json.loads(archive.read("witness.json"))
        assert "selected.zip" not in archive.namelist()
        assert json.loads(archive.read("template.json")) == machine
    check_channel_inputs(packet, source, profile=profile, template=template, lane_budget=3, block_limit=7)
    groups = packet["machines"]
    for bad in (groups[:1], groups[::-1], [dict(groups[0], controllerCount=1), groups[1]],
                [dict(groups[0], nativeBlockCut=dict(groups[0]["nativeBlockCut"], machine={})), groups[1]]):
        with pytest.raises(ValueError):
            certify(dict(packet, machines=bad), checker=NATIVE_BLOCK_MACHINES)


@verification_session()
def test_selected_index_and_semantics_bind_the_real_machine(tmp_path):
    from qccd.distributed.controller_bundle import check_profile_program

    with ZipFile(study.ASSETS / study.PROOF) as archive:
        packet, receipt, sims = (json.loads(archive.read(n)) for n in ("witness.json", "receipt.json", "simulations.json"))
        winner = tmp_path / "winner.zip"
        winner.write_bytes(archive.read("selected.zip"))
    assert (receipt["selectedMachine"], receipt["selectedInput"]) == (1, 0)
    assert [g["machine"] for g in packet["machines"]] == list(study.machines())
    assert packet["source"] == study.SOURCE == SOURCE
    assert receipt["machines"][0]["blockCut"]["residentCapacity"] == [1, 1]
    assert sims[0]["elapsedNs"] == receipt["controllers"][0]["worstNs"] and sims[0]["processFidelity"] > 1-1e-10
    check_profile_program(packet, receipt, winner)
    a, b = packet["machines"]
    permuted = certify(dict(packet, machines=[b, a]), checker=NATIVE_BLOCK_MACHINES)
    assert (permuted["selectedMachine"], permuted["selectedInput"]) == (0, 0)
    assert permuted["controllers"] == receipt["controllers"]
    with pytest.raises(ValueError):
        certify(dict(packet, machines=[a, dict(b, machine=a["machine"])]), checker=NATIVE_BLOCK_MACHINES)
    with pytest.raises(ValueError):
        check_profile_program(packet, receipt, study.ASSETS / f"{study.REMOTE}.zip")
