import json
from zipfile import ZipFile

import pytest

from qccd.distributed.admission import SERVICE_MARGIN, certify, verification_session
from qccd.distributed.service_margin import capped_trace, prove_service_margin


def test_critical_arm_can_switch_as_service_slows_and_banks_repeat():
    def arm(kind, duration):
        return {"clock": {"nodes": [dict(key="event", job=0, kind=kind, ns=duration, parents=[], locks=[])]}}

    program = dict(order=[0, 1, 0], banks=[[arm("local", 10), arm("factory", 100)], [arm("local", 3)]])
    assert capped_trace(program, 5) == (23, [0, 0, 0])
    assert capped_trace(program, 10) == (23, [0, 0, 0])
    assert capped_trace(program, 11) == (25, [1, 0, 1])


@verification_session()
def test_local_nominal_controller_is_unbounded_or_impossible(tmp_path):
    from qccd.distributed.sequence_synthesis import synthesize_sequence

    source = tmp_path / "local.qasm"
    source.write_text('OPENQASM 2.0; include "qelib1.inc"; qreg q[1]; h q[0];')
    design = dict(capacity=[1], slots=[0], homes=[0], links=[], singleNs=10000, localCxNs=550000,
                  remoteCxNs=1602000, endpoints=[dict(architecture="chain4", gate="C0", storage="C1", ports=[])])
    machine = tmp_path / "chain.json"
    machine.write_text(json.dumps(design))
    native, bundle = tmp_path / "local.zip", tmp_path / "proof.zip"
    synthesize_sequence(source.read_text(), design, native, 1, pre_herald=True)
    with ZipFile(native) as z:
        program = json.loads(z.read("sequence.json"))
        assert "bellBoundNs" not in program
    finish, indices = capped_trace(program, 0)
    result = prove_service_margin(source, [native], finish, bundle, simulate=True, machines=[machine])
    row = result["controllers"][0]
    assert (result["selectedInput"], row["status"], row["zeroServiceFinishNs"]) == (0, "unbounded", finish)
    assert row["armIndices"] == indices and result["simulations"][0][0]["processFidelity"] > 1 - 1e-10
    with ZipFile(bundle) as z:
        packet = json.loads(z.read("witness.json"))
        assert json.loads(z.read("designs/0/machine.json")) == design
    early = certify(dict(packet, deadlineNs=finish - 1), checker=SERVICE_MARGIN)
    assert early["selectedInput"] is None and early["controllers"][0]["status"] == "deadline-unmet"
    twice = certify(dict(packet, candidates=packet["candidates"] * 2), checker=SERVICE_MARGIN)
    assert twice["selectedInput"] == 0 and twice["controllers"] == [row, row]
    candidate = packet["candidates"][0]
    for bad in (dict(packet, candidates=[]), dict(packet, source=packet["source"] + "x q[0];"),
                dict(packet, candidates=[dict(candidate, machine=dict(design, slots=[1]))])):
        with pytest.raises(ValueError):
            certify(bad, checker=SERVICE_MARGIN)


def test_published_pulse_tables_reach_and_miss_the_racetrack_deadline():
    from qccd.site.distributed_factory_deadline import ASSETS, DEADLINE, MARGIN, SOURCE

    with ZipFile(ASSETS / MARGIN) as z:
        packet, result, runs = (json.loads(z.read(name)) for name in
                                ("witness.json", "receipt.json", "simulations.json"))
    assert packet["source"] == SOURCE and packet["deadlineNs"] == DEADLINE
    assert result["selectedInput"] == 1
    for p, row, sim, hi in zip(packet["candidates"], result["controllers"], runs,
                               (2_902_000, 5_178_000), strict=True):
        assert row["status"] == "finite" and row["maximumBellNs"] == hi
        assert row["maxFinishNs"] <= DEADLINE < row["nextFinishNs"]
        assert row["probeBellNs"] == hi + 1
        assert capped_trace(p["program"], hi + 1) == (row["nextFinishNs"], row["armIndices"])
        assert [s["elapsedNs"] for s in sim] == [row["maxFinishNs"], row["nextFinishNs"]]
        assert all(s["processFidelity"] > 1 - 1e-10 for s in sim)
