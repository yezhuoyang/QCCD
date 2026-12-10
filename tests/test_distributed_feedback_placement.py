from copy import deepcopy
import json
from pathlib import Path

import pytest

from qccd.cert.toolchain import available, find
from qccd.distributed.admission import FEEDBACK_PLACEMENT, certify, verification_session
from qccd.distributed.circuit import compile_circuit
from qccd.distributed.continuous import module_route_problem, projections
from qccd.distributed.feedback_placement import check_feedback_placement, common_initials


def test_default_router_recompiles_incompatible_feedback_starts(tmp_path, monkeypatch):
    from qccd.distributed import feedback_placement as placement

    def compile_case(branch, folder, *, cache, feedback_plans):
        initial = [branch, 3] if feedback_plans is None else feedback_plans["0"]["initial"]
        return {"0": {"execution": {"initial": initial, "instructions": [{"barrier": {}}]}}}

    def choose(cases):
        assert cases == [0, 2]
        return {"0": "common"}, [{"0": {"initial": [1, 3], "transports": [[]]}} for _ in cases]

    monkeypatch.setattr(placement, "compile_targets", compile_case)
    monkeypatch.setattr(placement, "feedback_placement", choose)
    bank = placement.compile_branch_programs([0, 2], tmp_path, "greedy-first")
    assert common_initials(bank) and bank["feedbackPlacement"] == {"0": "common"}
    assert next(iter(bank["pool"].values()))["execution"]["initial"] == [1, 3]
    with pytest.raises(ValueError, match="fixed initial"):
        placement.compile_branch_programs([0, 2], tmp_path, "minimum-moves")
    assert "feedbackPlacement" not in placement.compile_branch_programs([0, 0], tmp_path, "greedy-first")


def test_replay_checks_both_physical_initials_and_transport_streams():
    move = {"ion": 0, "path": 2}
    plan = {"initial": [1, 3], "transports": [[[move]]]}
    raw = {"initial": [1, 3], "instructions": [{"transport": {"moves": [move]}}, {"barrier": {}}]}
    target = {"execution": raw, "controllerExecution": deepcopy(raw)}
    bank = {"pool": {"ref": target}, "bindings": [{"0": "ref"}], "feedbackPlacement": {"0": "proof"}}
    args = bank["feedbackPlacement"], [{"0": plan}]
    check_feedback_placement(bank, *args, linked=True)
    for field in target:
        for change in ({"initial": [0, 3]}, {"instructions": [{"barrier": {}}]}):
            altered = deepcopy(bank)
            altered["pool"]["ref"][field].update(change)
            with pytest.raises(ValueError, match="native feedback route"):
                check_feedback_placement(altered, *args, linked=True)
    with pytest.raises(ValueError, match="common-start certificate"):
        check_feedback_placement(bank, {}, args[1], linked=True)
    assert common_initials(bank)
    bank["pool"]["later"] = deepcopy(target)
    bank["bindings"].append({"0": "later"})
    for raw in bank["pool"]["later"].values():
        raw["initial"] = [0, 3]
    assert not common_initials(bank)


@pytest.mark.skipif(not available(), reason="needs a built QCCDCert")
def test_minimax_chooses_a_compromise_and_detects_incompatible_origins(tmp_path):
    root = Path(__file__).resolve().parents[1]
    machine = json.loads((root / "examples/distributed/resident-routing.machine.json").read_bytes())
    source = (root / "qccd/site/compiled/cx/circuit.qasm").read_text()
    mod = projections(compile_circuit(source, machine))[0]
    r = module_route_problem(mod, tmp_path / "endpoint.qasm", find(), vary=True)
    r.update(residentSites=[0, 1, 2], trips=[])
    # Use actual lowered rotations on the resident ion. This calibration profile
    # drives one rotation only at C0 and the other only at C2.
    rotations, waves = [], []
    for token in r["source"]["code"]:
        rotation = token.get("pulse", {}).get("operation", {}).get("pulse", {}).get("r", {})
        if rotation.get("ion") == 0:
            wave = {"r": {k: v for k, v in rotation.items() if k != "ion"}}
            if wave not in waves:
                rotations.append(token)
                waves.append(wave)
        if len(waves) == 2:
            break
    assert len(waves) == 2
    device = r["device"]["base"]
    device["calibrations"] = [c for c in device["calibrations"]
                              if (c["site"], c["waveform"]) in [(0, waves[0]), (2, waves[1])]]
    assert len(device["calibrations"]) == 2
    left, right = (dict(r, source=dict(r["source"], code=[op])) for op in rotations)
    with verification_session():
        # Individually each branch can start at its destination for zero shuttles.
        for problem, goal in [(left, 0), (right, 2)]:
            single = certify([problem], checker=FEEDBACK_PLACEMENT)
            assert (single["initial"], single["worstMoves"]) == ([goal, 3], 0)
        joint = certify([left, right], checker=FEEDBACK_PLACEMENT)
        assert (joint["initial"], joint["worstMoves"]) == ([1, 3], 1)
        assert [p["moves"] for p in joint["branches"]] == [1, 1]
        # Removing the middle edge makes both branches individually reachable, yet
        # no initial placement can serve both. The common-start checker must reject.
        geom = r["device"]["base"]["geometry"]
        geom["paths"] = [p for p in geom["paths"] if {p["src"], p["dst"]} != {1, 2}]
        assert certify([left, right], checker=FEEDBACK_PLACEMENT)["status"] == "unreachable"
