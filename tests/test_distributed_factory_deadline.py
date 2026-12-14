import json
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from qccd.distributed.admission import FACTORY_DEADLINE, certify, verification_session
from qccd.distributed.factory_deadline import check_deadline, compile_deadline


def test_racetrack_demo_keeps_the_rejected_and_selected_machines_playable(tmp_path):
    from qccd.distributed.controller_bundle import check_deadline_program, deadline_programs
    from qccd.distributed.native_sequence import sample_clock
    from qccd.site.distributed_factory_deadline import ASSETS, CAP, DEADLINE, PROOF, SOURCE, template

    with ZipFile(ASSETS / PROOF) as z:
        packet = json.loads(z.read("witness.json"))
        decision = json.loads(z.read("receipt.json"))
        assert (packet["source"], packet["template"]) == (SOURCE, template())
        assert (decision["minimumLanes"], decision["deadlineNs"], decision["bellBoundNs"]) == (4, DEADLINE, CAP)
        traces = []
        runnable = list(deadline_programs(packet, decision))
        assert [r[:2] for r in runnable] == [(3, "alternatives/3.zip"), (4, "selected.zip")]
        for count, name, row in runnable:
            archive = tmp_path / f"native-{count}.zip"
            archive.write_bytes(z.read(name))
            check_deadline_program(row, SOURCE, archive)
            with ZipFile(archive) as native:
                program = json.loads(native.read("sequence.json"))
                checked = json.loads(native.read("receipt.json"))
            assert program["synthesis"]["factoryCalibration"] == "mean-service"
            assert (checked["worstBlockSumNs"] <= DEADLINE) == (count == 4)
            traces.append(sample_clock(program, checked, 17))
        shared, independent = traces
        assert shared["serviceNs"] == independent["serviceNs"]
        assert (shared["peakBellPairs"], independent["peakBellPairs"]) == (1, 2)
        assert independent["elapsedNs"] < shared["elapsedNs"]
        with pytest.raises(ValueError, match="ranked native archive"):
            check_deadline_program(runnable[0][2], SOURCE, tmp_path / "native-4.zip")


@verification_session()
def test_deadline_proof_rejects_a_different_circuit_bound_or_missing_wiring():
    from qccd.site.distributed_factory_deadline import ASSETS, PROOF

    with ZipFile(ASSETS / PROOF) as archive:
        packet = json.loads(archive.read("witness.json"))
    for substitution in ({"source": packet["source"] + "x q[0];\n"},
                         {"bellBoundNs": packet["bellBoundNs"] + 1},
                         {"tiers": packet["tiers"][1:]}):
        with pytest.raises(ValueError):
            certify(dict(packet, **substitution), checker=FACTORY_DEADLINE)


@verification_session()
def test_disconnected_optical_pair_exhausts_every_factory_size(tmp_path):
    machine = dict(capacity=[1, 1], slots=[2, 1], homes=[0, 1], links=[],
                   singleNs=1, localCxNs=1, remoteCxNs=2)
    template = tmp_path / "machine.json"
    template.write_text(json.dumps(machine))
    source = 'OPENQASM 2.0; include "qelib1.inc"; qreg q[2]; cx q[0],q[1];'
    archive = tmp_path / "deadline.zip"
    decision = compile_deadline(source, template, 100, archive, bell_bound_ns=5)
    assert decision["theorem"].endswith(".exhausted")
    assert decision["minimumLanes"] is None
    assert decision["budgets"] == [dict(lanes=n, wirings=1, worstNs=None) for n in (2, 3)]
    assert check_deadline(archive, templates=[template], expected_deadline=100) == decision
    with ZipFile(archive) as z:
        assert "selected.zip" not in z.namelist()
        files = {p: z.read(p) for p in z.namelist()}
    packet = json.loads(files["witness.json"])
    for incomplete in (packet["tiers"][:1], packet["tiers"][1:], [[], packet["tiers"][1]]):
        with pytest.raises(ValueError):
            certify(dict(packet, tiers=incomplete), checker=FACTORY_DEADLINE)
    with pytest.raises(ValueError, match="requested bound"):
        check_deadline(archive, expected_deadline=99)
    with pytest.raises(ValueError, match="requested Bell bound"):
        check_deadline(archive, expected_bell_bound=6)
    dest = tmp_path / "old.zip"
    dest.write_bytes(b"previous controller")
    with pytest.raises(ValueError, match="no controller met"):
        check_deadline(archive, selected_out=dest)
    assert dest.read_bytes() == b"previous controller"
    files["lean/FactoryDeadline.lean"] += b"-- changed"
    with ZipFile(archive, "w", ZIP_DEFLATED) as z:
        for name, content in files.items():
            z.writestr(name, content)
    with pytest.raises(ValueError, match="portable deadline proof"):
        check_deadline(archive)


def test_deadline_search_preserves_existing_files_on_invalid_input(tmp_path):
    template = tmp_path / "template.json"
    template.write_text('{"capacity":[1],"slots":[1]}')
    output = tmp_path / "old.zip"
    output.write_bytes(b"previous proof")
    with pytest.raises(ValueError, match="nonnegative"):
        compile_deadline("", template, 4, output, bell_bound_ns=-1)
    with pytest.raises(ValueError, match="separate"):
        compile_deadline("", template, 4, template, bell_bound_ns=1)
    assert output.read_bytes() == b"previous proof"


@verification_session()
def test_purely_local_gate_needs_zero_factory_lanes(tmp_path):
    from qccd.distributed.native_sequence import check_sequence

    template = tmp_path / "one-chain.json"
    template.write_text(json.dumps(dict(
        capacity=[1], slots=[0], homes=[0], links=[], singleNs=10000, localCxNs=550000,
        remoteCxNs=1602000, endpoints=[dict(architecture="chain4", gate="C0", storage="C1", ports=[])])))
    source = 'OPENQASM 2.0; include "qelib1.inc"; qreg q[1]; h q[0];'
    path, selected = tmp_path / "proof.zip", tmp_path / "native.zip"
    receipt = compile_deadline(source, template, 10_000_000, path, bell_bound_ns=0)
    assert receipt["minimumLanes"] == 0 and receipt["selectedFactoryLanes"] == [[]]
    assert check_deadline(path, selected_out=selected) == receipt
    replay = check_sequence(selected, factory_seed=17, simulate_all=1)
    assert replay["exhaustiveSimulation"]["minimumProcessFidelity"] > 1 - 1e-10
    with ZipFile(path) as archive:
        packet = json.loads(archive.read("witness.json"))
    exact = certify(dict(packet, deadlineNs=receipt["worstNs"]), checker=FACTORY_DEADLINE)
    assert exact["minimumLanes"] == 0
    early = certify(dict(packet, deadlineNs=receipt["worstNs"] - 1), checker=FACTORY_DEADLINE)
    assert early["status"] == "deadline-unmet"
