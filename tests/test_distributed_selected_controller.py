from copy import deepcopy
from io import BytesIO
import json
from zipfile import ZipFile

import pytest

from qccd.distributed.admission import CONTROLLER_PORTFOLIO, SELECTED_CONTROLLER, certify, verification_session
from qccd.distributed.native_codesign import _candidate
from qccd.site.distributed_two_hubs import ASSETS, SIGNED_BUDGET


def native_case(path, machine):
    with ZipFile(path) as archive:
        program = json.loads(archive.read("sequence.json"))
        receipt = json.loads(archive.read("receipt.json"))
    witness, _ = _candidate(path, path.name, receipt, machine=machine, submission=True)
    return dict(machine=machine, schedule=witness), program


@verification_session()
def test_winner_is_bound_to_the_actual_installed_program(tmp_path):
    cases, programs = [], []
    with ZipFile(ASSETS / f"{SIGNED_BUDGET}.zip") as outer:
        template = json.loads(outer.read("template.json"))
        source = outer.read("input.qasm").decode()
        with ZipFile(BytesIO(outer.read("native.zip"))) as inner:
            for i in (0, 1):
                path = tmp_path / f"{i}.zip"
                path.write_bytes(inner.read(f"designs/{i}.zip"))
                case, program = native_case(path, json.loads(inner.read(f"machines/{i}.json")))
                cases.append(case)
                programs.append(program)
    packet = dict(template=template, budget=3, inputs=cases, program=programs[0],
                  bellBoundNs=5_000_000, source=source, minimizeRelayPairs=False)
    result = certify(packet, checker=SELECTED_CONTROLLER)
    assert result["selectedInput"] == 0 and result["worstNs"] == 7_151_000
    assert result["signedBranches"] == result["installedArms"] == 8
    assert result["rankingTheorem"].endswith(".selected_wiring")
    assert result["channelTheorem"].endswith(".retimed_source_channel")
    # The other machine has exactly the same cost and source, but different installed lanes.
    with pytest.raises(ValueError, match="exported controller clocks|different installed machine"):
        certify(dict(packet, program=programs[1]), checker=SELECTED_CONTROLLER)
    # Clocks, source, bound and machine still match. Remove the actual local pulse programs.
    broken = deepcopy(programs[0])
    broken["controllers"][0]["programs"] = []
    with pytest.raises(ValueError, match="Lean SelectedController failed"):
        certify(dict(packet, program=broken), checker=SELECTED_CONTROLLER)
    # Reprice the original clocks while supplying a controller built at a different service bound.
    with pytest.raises(ValueError, match="source, bound or block order"):
        certify(dict(packet, program=dict(programs[0], bellBoundNs=4_000_000)), checker=SELECTED_CONTROLLER)


@verification_session()
def test_complete_portfolio_rejects_an_invalid_losing_controller():
    with ZipFile(ASSETS / f"{SIGNED_BUDGET}.zip") as outer, ZipFile(BytesIO(outer.read("native.zip"))) as inner:
        packet = json.loads(inner.read("selected-controller.json"))
        packet.pop("program")
        for i, entry in enumerate(packet["inputs"]):
            with ZipFile(BytesIO(inner.read(f"designs/{i}.zip"))) as design:
                entry["program"] = json.loads(design.read("sequence.json"))
    result = certify(packet, checker=CONTROLLER_PORTFOLIO)
    assert result["selectedInput"] == 0 and result["costs"] == [7_151_000] * 2
    assert result["controllers"] == [dict(installedArms=8, signedBranches=8)] * 2
    loser = packet["inputs"][1]
    original = loser.pop("program")
    with pytest.raises(ValueError, match="each ranked schedule needs"):
        certify(packet, checker=CONTROLLER_PORTFOLIO)
    loser["program"] = packet["inputs"][0]["program"]
    with pytest.raises(ValueError, match="controller clocks|different installed machine"):
        certify(packet, checker=CONTROLLER_PORTFOLIO)
    loser["program"] = original
    loser["program"]["controllers"][0]["programs"] = []
    with pytest.raises(ValueError, match="Lean ControllerPortfolio failed"):
        certify(packet, checker=CONTROLLER_PORTFOLIO)


@verification_session()
def test_reserved_relay_winner_implements_the_original_source():
    path = ASSETS / "bell-on-reserved-line.zip"
    with ZipFile(path) as archive:
        machine = json.loads(archive.read("input-machine.json"))
    case, program = native_case(path, machine)
    packet = dict(program=program, source=program["source"], inputs=[case],
                  bellBoundNs=program["bellBoundNs"], minimizeRelayPairs=False)
    # This standalone placement experiment released the submitted data homes.
    # A comparison that requires the old homes to be fixed must reject it.
    with pytest.raises(ValueError, match="fixed homes"):
        certify(packet, checker=SELECTED_CONTROLLER)
    installed = case["schedule"]["machine"]
    packet["inputs"] = [dict(machine=installed, schedule=dict(case["schedule"], declaredMachine=installed))]
    proof = certify(packet, checker=SELECTED_CONTROLLER)
    assert proof["channelTheorem"].endswith(".retimed_original_channel")
    assert proof["installedArms"] == proof["signedBranches"] == 8
    broken = deepcopy(program)
    broken["routedProgram"]["routing"]["source"] = broken["source"].replace("h q[0];", "x q[0];")
    with pytest.raises(ValueError, match="bridge certificate belongs to another input"):
        certify(dict(packet, program=broken), checker=SELECTED_CONTROLLER)


def test_direct_portfolio_export_checks_the_archived_source(tmp_path):
    from qccd.distributed.__main__ import main
    from qccd.distributed.native_codesign import prove_compiled_controllers

    changed = tmp_path / "changed.zip"
    with ZipFile(ASSETS / "fanout-shared.zip") as source, ZipFile(changed, "w") as target:
        original = source.read("input.qasm").decode()
        for name in source.namelist():
            target.writestr(name, original.replace("cx ", "cz ") if name == "input.qasm" else source.read(name))
    output = tmp_path / "proof.zip"
    output.write_bytes(b"previous proof")
    with pytest.raises(ValueError, match="differs from its pulse program"):
        prove_compiled_controllers(original, [changed], output)
    assert output.read_bytes() == b"previous proof"
    qasm = tmp_path / "source.qasm"
    qasm.write_text(original)
    assert main(["prove-compiled-controllers", str(qasm), str(changed), "--out", str(qasm)]) != 0
    assert qasm.read_text() == original


def test_replay_checks_the_callers_source_and_machine_before_export(tmp_path):
    from qccd.distributed.factory_budget import check_budget
    from qccd.distributed.native_sequence import check_original_source, check_sequence

    archive = ASSETS / f"{SIGNED_BUDGET}.zip"
    source = tmp_path / "input.qasm"
    source.write_bytes(b"OPENQASM 2.0;\r\nqreg q[2];\r\nx q[0];\r\n")
    check_original_source(source.read_text().replace("\n", "\r\n"), source)
    target = tmp_path / "winner.zip"
    with pytest.raises(ValueError, match="supplied source circuit"):
        check_budget(archive, target, source_file=source)
    assert not target.exists()
    relay = ASSETS / "bell-on-reserved-line.zip"
    with pytest.raises(ValueError, match="supplied source circuit"):
        check_sequence(relay, source_file=source)
    with ZipFile(relay) as bundle:
        source.write_bytes(bundle.read("input.qasm"))
        placed = json.loads(bundle.read("machine.json"))
        assert placed != json.loads(bundle.read("input-machine.json"))
    machine = tmp_path / "machine.json"
    machine.write_text(json.dumps(placed))
    with pytest.raises(ValueError, match="supplied machine"):
        check_sequence(relay, source_file=source, original_machine=machine)
    with pytest.raises(ValueError, match="separate file"):
        check_sequence(relay, design=source, source_file=source)
