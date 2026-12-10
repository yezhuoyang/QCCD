import json
from zipfile import ZipFile

import pytest

from qccd.distributed.admission import BLOCK_LIMITED_MACHINES, LOCAL_BLOCK_BUDGET, certify, run_bytes, verification_session
from qccd.distributed.channel_profile import compile_channel_profile
from qccd.distributed.controller_bundle import check_channel_inputs, check_profile_program
from qccd.distributed.local_block_budget import plan_local_blocks
from qccd.distributed.sequence_synthesis import check_synthesis, prepare_native
from qccd.site import distributed_block_limit as study
from qccd.site import distributed_comb_eight as remote


@verification_session()
def test_budget_repairs_remote_placement_and_binds_the_native_program(tmp_path):
    source = study.SOURCE.read_text()
    with ZipFile(study.ASSETS / study.PROOF) as archive:
        packet, receipt, simulations = (json.loads(archive.read(name)) for name in
                                       ("witness.json", "receipt.json", "simulations.json"))
        chosen = tmp_path / "chosen.zip"
        chosen.write_bytes(archive.read("selected.zip"))
    assert [entry["machine"] for entry in packet["machines"]] == study.proposals()
    assert packet["source"] == source and packet["blockLimit"] == 7
    assert (receipt["selectedMachine"], receipt["selectedInput"]) == (3, 0)
    disconnected, pinned, crowded, working = receipt["machines"]
    assert disconnected["cut"]["status"] == "infeasible"
    assert pinned["blockCut"]["minimumArmsPerRemoteBlock"] == crowded["blockCut"]["minimumArmsPerRemoteBlock"] == 8
    assert working["controllerCount"] == 1
    check_profile_program(packet, receipt, chosen)
    candidate, = packet["candidates"]
    program = candidate["program"]
    homes = program["synthesis"]["localBlockPlacement"]["homes"]
    machine = candidate["machine"]
    old = prepare_native(source, machine)["machine"]["homes"]
    assert old[0] != old[2] and old[1] != old[3]
    assert homes[0] == homes[2] and homes[1] == homes[3] and homes[0] != homes[1]
    assert all(len(bank) == 1 for bank in program["banks"])
    sim, = simulations
    assert sim["processFidelity"] >= 1 - 1e-10 and sim["elapsedNs"] == receipt["controllers"][0]["worstNs"]
    assert sim["peakBellPairs"] == 0
    wrong = dict(program["synthesis"]["localBlockPlacement"], homes=[1-h for h in homes])
    altered = dict(program, synthesis=dict(program["synthesis"], localBlockPlacement=wrong))
    with pytest.raises(ValueError, match="differs from the signed block budget proof"):
        check_synthesis(altered, run_bytes(machine), [])


@verification_session()
def test_local_budget_covers_all_homes_and_rejects_forged_partitions():
    source = study.SOURCE.read_text()
    _, fixed, small, free = study.proposals()
    packet, cut = plan_local_blocks(source, small, 1)
    assert cut["status"] == "requires-remote" and cut["theorem"].endswith(".free_cut")
    for forged, error in ((dict(packet, machine=free), "fit in the available modules"),
                          (dict(packet, groups=[[0, 1], [2, 3]]), "invalid partition"),
                          (dict(packet, blockLimit=8), "one to seven"),
                          (dict(packet, blockLimit=0), "one to seven")):
        with pytest.raises(ValueError, match=error):
            certify(forged, checker=LOCAL_BLOCK_BUDGET)
    pinned, report = plan_local_blocks(source, fixed, 7)
    assert report["status"] == "requires-remote" and report["theorem"].endswith(".cover_iff")
    with pytest.raises(ValueError, match="invalid data homes"):
        certify(dict(pinned, homes=[0, 1, 0, 1]), checker=LOCAL_BLOCK_BUDGET)


@verification_session()
def test_long_connected_circuit_requires_a_remote_call_for_every_placement():
    width = 64
    free = study.proposals()[-1]
    machine = dict(free, capacity=[2] * (width // 2), slots=[2] * (width // 2),
                   links=[dict(a=i, b=i+1, channel=i) for i in range(width // 2 - 1)])
    for field in ("endpoints", "factoryLanes"):
        machine[field] = free[field] * (width // 4)
    source = ('OPENQASM 2.0;\ninclude "qelib1.inc";\n' + f'qreg q[{width}];\n'
              + ''.join(f'cx q[{i}],q[{i+1}];\n' for i in range(width-1)))
    packet, result = plan_local_blocks(source, machine, 7)
    assert result["status"] == "requires-remote" and packet["groups"] == [list(range(width))]


@verification_session()
def test_complete_lane_family_distinguishes_arm_and_lane_budgets(tmp_path):
    template = tmp_path / "template.json"
    profile = tmp_path / "profile.json"
    original = study.proposals()[1]
    original.pop("factoryLanes")
    template.write_bytes(run_bytes(original))
    profile.write_bytes(run_bytes(study.PROFILE))
    destination = tmp_path / "result.zip"
    for budget, count, status in ((3, 2, "no-controller-within-block-limit"), (0, 0, "infeasible-budget")):
        result = compile_channel_profile(study.SOURCE, [template], profile, destination, limit=7, lane_budget=budget)
        assert result["wirings"] == count and result["status"] == status and result["selectedInput"] is None
        with ZipFile(destination) as archive:
            assert "selected.zip" not in archive.namelist()
            packet = json.loads(archive.read("witness.json"))
        check_channel_inputs(packet, study.SOURCE, template=template, lane_budget=budget, block_limit=7)
        with pytest.raises(ValueError, match="original block limit"):
            check_channel_inputs(packet, block_limit=8)
        if count:
            group, rest = packet["machines"]
            for altered, error in ((dict(group, controllerCount=1), "also claims"),
                                   (dict(group, blockCut={"machine": original}), "unexpected signed budget witness field")):
                with pytest.raises(ValueError, match=error):
                    certify(dict(packet, machines=[altered, rest]), checker=BLOCK_LIMITED_MACHINES)


@verification_session()
def test_an_eight_arm_native_program_cannot_be_submitted_at_seven():
    with ZipFile(remote.ASSETS / remote.PROOF) as archive:
        packet = json.loads(archive.read("witness.json"))
    with pytest.raises(ValueError, match="installed bank exceeds the arm budget"):
        certify(dict(packet, format="qccd.block-limited-machines.v1", blockLimit=7), checker=BLOCK_LIMITED_MACHINES)
