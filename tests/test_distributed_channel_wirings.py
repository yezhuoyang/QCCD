from zipfile import ZipFile
import json

import pytest

from qccd.distributed.admission import CHANNEL_WIRINGS, certify, run_bytes, verification_session
from qccd.distributed.channel_profile import compile_channel_profile
from qccd.distributed.controller_bundle import check_channel_inputs, check_channel_program, wiring_programs
from qccd.site import distributed_comb_eight as study


def test_each_playable_machine_uses_its_own_fastest_controller():
    rows = [{"controllerCount": n} for n in (0, 3, 1, 2)]
    controllers = [{"worstNs": t} for t in (17, 11, 11, 13, 6, 8)]
    assert list(wiring_programs(dict(machines=rows, controllers=controllers, selectedInput=4))) == [
        (1, 1, "alternatives/1.zip"), (2, 3, "alternatives/2.zip"), (3, 4, "selected.zip")]


def test_wiring_search_keeps_the_original_inputs_and_rejects_partial_search(tmp_path):
    source = study.SOURCE
    template = tmp_path / "hardware.json"
    profile = tmp_path / "profile.json"
    template.write_bytes(run_bytes(study.template()))
    profile.write_bytes(run_bytes(study.PROFILE))
    with pytest.raises(ValueError, match="distinct proof destination"):
        compile_channel_profile(source, [template], profile, template, lane_budget=3)
    with pytest.raises(ValueError, match="increase the limit"):
        compile_channel_profile(source, [template], profile, tmp_path / "p.zip", lane_budget=3, candidate_limit=1)
    assert not (tmp_path / "p.zip").exists()


@verification_session()
def test_all_wirings_with_an_optical_cut_and_impossible_budgets(tmp_path):
    template = tmp_path / "hardware.json"
    profile = tmp_path / "profile.json"
    machine = dict(study.template(), links=[])
    template.write_bytes(run_bytes(machine))
    profile.write_bytes(run_bytes(study.PROFILE))
    proof = tmp_path / "proof.zip"
    for budget, count, status in ((3, 2, "infeasible"), (0, 0, "infeasible-budget"), (5, 0, "infeasible-budget")):
        result = compile_channel_profile(study.SOURCE, [template], profile, proof, lane_budget=budget, simulate=True)
        assert result["status"] == status and result["budget"] == budget and result["wirings"] == count
        assert result["selectedFactoryLanes"] is None and result["simulations"] == []
        assert len(result["machines"]) == count
        assert all(g["cut"]["status"] == "infeasible" for g in result["machines"])
        with ZipFile(proof) as z:
            assert "selected.zip" not in z.namelist()
            packet = json.loads(z.read("witness.json"))
            assert json.loads(z.read("template.json")) == machine
        check_channel_inputs(packet, study.SOURCE, profile=profile, template=template, lane_budget=budget)
        if count:
            groups = packet["machines"]
            for altered in (groups[::-1], groups[:1], [groups[0]]*2):
                with pytest.raises(ValueError, match="complete factory wiring family"):
                    certify(dict(packet, machines=altered), checker=CHANNEL_WIRINGS)
            with pytest.raises(ValueError, match="complete factory wiring family"):
                certify(dict(packet, template=dict(machine, singleNs=machine["singleNs"] + 1)), checker=CHANNEL_WIRINGS)
        with pytest.raises(ValueError, match="original lane budget"):
            check_channel_inputs(packet, lane_budget=budget+1)


@verification_session()
def test_zero_lanes_on_modules_without_ports_is_one_real_wiring(tmp_path):
    machine = dict(study.template(), slots=[0, 0], links=[])
    template, profile = tmp_path / "template.json", tmp_path / "profile.json"
    template.write_bytes(run_bytes(machine))
    profile.write_bytes(run_bytes(study.PROFILE))
    proof = tmp_path / "zero.zip"
    result = compile_channel_profile(study.SOURCE, [template], profile, proof, lane_budget=0)
    assert result["wirings"] == 1 and result["status"] == "infeasible"
    with ZipFile(proof) as archive:
        group, = json.loads(archive.read("witness.json"))["machines"]
    assert group["machine"]["factoryLanes"] == [[], []] and group["cut"]["format"] == "qccd.optical-cut.v1"


def test_playable_wirings_bind_both_factories_and_every_signed_outcome(tmp_path):
    with ZipFile(study.ASSETS / study.PROOF) as archive:
        packet, result, sims = (json.loads(archive.read(n)) for n in ("witness.json","receipt.json","simulations.json"))
        assert result["budget"] == 3 and result["wirings"] == 2
        assert packet["template"] == study.template() and packet["source"] == study.SOURCE.read_text()
        layouts = [m["machine"]["factoryLanes"] for m in packet["machines"]]
        assert layouts == [[[0, 0], [0, 1]], [[0, 1], [0, 0]]]
        assert result["selectedFactoryLanes"] == layouts[result["selectedMachine"]]
        assert len(result["controllers"]) == len(sims)
        for sim, row in zip(sims, result["controllers"], strict=True):
            assert sim["elapsedNs"] == row["worstNs"] and sim["processFidelity"] >= 1 - 1e-10
        paths = []
        for m, i, member in wiring_programs(result):
            path = tmp_path / f"machine-{m}.zip"
            path.write_bytes(archive.read(member))
            check_channel_program(packet, i, path)
            assert packet["candidates"][i]["machine"]["factoryLanes"] == layouts[m]
            paths.append((i,path))
        assert len(paths) == 2
        with pytest.raises(ValueError, match="archive differs"):
            check_channel_program(packet, paths[0][0], paths[1][1])
