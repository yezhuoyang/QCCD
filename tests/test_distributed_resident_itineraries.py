"""Whole-itinerary placement must work for outcomes unknown when the ions are loaded."""
import json
from copy import deepcopy
from pathlib import Path

import pytest

from qccd.cert.toolchain import available, find
from qccd.distributed.admission import RESIDENT_FEEDBACK, RESIDENT_ITINERARIES, certify, verification_session
from qccd.distributed.circuit import compile_circuit
from qccd.distributed.continuous import module_route_problem, projections
from qccd.distributed.resident_itineraries import optimize_residents, recheck

EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "distributed"
pytestmark = pytest.mark.skipif(not available(), reason="requires the QCCDCert Lean build")


@verification_session()
def test_conflicting_optima_and_disconnected_readout(tmp_path):
    machine = json.loads((EXAMPLES / "joint-shuttles.machine.json").read_bytes())
    source = (EXAMPLES / "joint-shuttles.qasm").read_text()
    run = compile_circuit(source, machine, seed=2)
    mod = projections(run)[0]
    req = module_route_problem(mod, tmp_path / "input.qasm", find(), vary=True, joint=True)
    ep = req["endpoint"]
    device = ep["device"]
    device["readouts"] = [r for r in device["readouts"] if r["site"] == 0]
    device["pumps"] = [r for r in device["pumps"] if r["site"] == 6]
    branches = []
    for name in ("measure", "reset"):
        token = deepcopy(next(op for op in ep["source"]["code"] if name in op))
        token[name]["ion"] = 0
        branch = dict(ep, residentSites=list(range(7)), residentCount=1, initial=[0], trips=[],
                      source=dict(qubits=1, bits=1, code=[token]))
        branches.append(dict(req, endpoint=branch))
    result = certify(branches, checker=RESIDENT_ITINERARIES)
    assert (result["placements"], result["initial"], result["worstEvents"], result["branchEvents"]) == (
        7, [3], 3, [3, 3])
    # Each branch on its own can still start exactly where its operation is calibrated.
    for i, path in enumerate(device["base"]["geometry"]["paths"]):
        if {path["src"], path["dst"]} == {3, 4}:
            req["rules"].append({"eq": {"lhs": {"pathUse": {"path": i}},
                                        "rhs": {"base": {"expression": {"const": {"value": 0}}}}}})
    assert certify(branches, checker=RESIDENT_ITINERARIES)["status"] == "unreachable"
    for branch in branches:
        assert certify([branch], checker=RESIDENT_ITINERARIES)["worstEvents"] == 0


@verification_session()
def test_export_keeps_reserved_ports_and_binds_feedback(tmp_path):
    source = (EXAMPLES / "joint-shuttles.qasm").read_text()
    machine = json.loads((EXAMPLES / "joint-shuttles.machine.json").read_bytes())
    # C6 is an eligible resident site whenever its factory slot is unused.
    sites = ["C0", "C4", "C6"]
    machine["endpoints"][0]["residentSites"] = sites
    record = optimize_residents(source, machine, requests_dir=tmp_path)
    assert record["status"] == "routed"
    row = record["modules"][0]
    assert row["receipt"]["placements"] == 2
    assert row["initialSites"][-1] == "C6"
    selected = record["machine"]["endpoints"][0]["residentSites"]
    assert set(selected) == set(sites) and selected[:2] == row["initialSites"][:2]
    assert machine["endpoints"][0]["residentSites"] == sites
    assert len(row["outcomes"]) == 2 ** len(row["keys"])
    request = json.loads((tmp_path / "module-0.json").read_bytes())
    assert len(request["variants"]) > 1
    with pytest.raises(ValueError, match="differs from the distributed feedback sources"):
        certify(dict(request, variants=request["variants"][1:]), checker=RESIDENT_FEEDBACK)
    altered = deepcopy(request)
    altered["variants"][0]["source"] = request["variants"][1]["source"]
    with pytest.raises(ValueError, match="differs from the QCCDCert source program"):
        certify(altered, checker=RESIDENT_FEEDBACK)
    modified = deepcopy(record)
    modified["modules"][0]["outcomes"][0]["variant"] += 1
    with pytest.raises(ValueError, match="rebuilt feedback family"):
        recheck(modified)
