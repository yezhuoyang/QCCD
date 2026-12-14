from copy import deepcopy
import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from qccd.distributed.admission import SOURCE_REQUESTS, certify, verification_session
from qccd.distributed.design_selection import logical_requests, request_ids, source_request_input


def route_packet():
    assets = Path(__file__).resolve().parents[1] / "qccd/site/compiled/distributed"
    runs = []
    for slug in ("source-direct", "source-relay"):
        with ZipFile(assets / f"{slug}.zip") as bundle:
            runs.append(json.loads(bundle.read("source-run.json")))
    signatures = [logical_requests(run) for run in runs]
    ids, labels = request_ids(signatures, fixed_feedback=True)
    mappings = [[(i, ids[key]) for i, (key, _) in jobs.items()] for _, jobs in signatures]
    return source_request_input(runs, labels, mappings, fixed_feedback=True)


@verification_session()
def test_one_shared_request_and_four_distinct_relay_services():
    packet = route_packet()
    proof = certify(packet, checker=SOURCE_REQUESTS)
    assert proof["requests"] == 6 and proof["fixedFeedback"]
    direct, relay = packet["mappings"]
    assert direct[0] == relay[0]
    assert {j for _, j in direct} & {j for _, j in relay} == {direct[0][1]}
    # Even a permutation preserving every count and cross-design shared ID is unsound.
    wrong = deepcopy(packet)
    a, b = relay[1], relay[3]
    wrong["mappings"][1][1] = a[0], b[1]
    wrong["mappings"][1][3] = b[0], a[1]
    with pytest.raises(ValueError, match="directed edge and occurrence"):
        certify(wrong, checker=SOURCE_REQUESTS)
    changed = deepcopy(packet)
    idx = relay[0][0]
    job = changed["runs"][1]["jobs"][idx]
    job["m1"] = not job["m1"]
    with pytest.raises(ValueError, match="different recorded feedback"):
        certify(changed, checker=SOURCE_REQUESTS)
    changed["fixedFeedback"] = False
    assert not certify(changed, checker=SOURCE_REQUESTS)["fixedFeedback"]


@verification_session()
def test_lean_parses_both_source_programs_and_checks_relay_lowering():
    packet = route_packet()
    run = packet["runs"][1]
    for obj in (run, run["routing"]):
        obj["source"] = obj["source"].replace("h q[1]", "x q[1]")
    with pytest.raises(ValueError, match="different input circuits"):
        certify(packet, checker=SOURCE_REQUESTS)
    packet = route_packet()
    packet["runs"][1]["source"] = packet["runs"][1]["source"].replace("cx q[1],q[2]", "cx q[2],q[1]", 1)
    with pytest.raises(ValueError, match="relay CNOT segment"):
        certify(packet, checker=SOURCE_REQUESTS)


@verification_session()
def test_same_gate_can_use_zero_or_one_bell_pair():
    from qccd.distributed.circuit import compile_circuit

    source = 'OPENQASM 2.0; include "qelib1.inc"; qreg q[2]; h q[0]; cx q[0],q[1];'
    config = dict(homes=[0,1], capacity=[1,1], slots=[1,1], links=[dict(a=0,b=1,channel=0)],
                  singleNs=10_000, localCxNs=550_000, remoteCxNs=1_602_000)
    separate = compile_circuit(source, config, seed=2)
    local = compile_circuit(source, dict(config, homes=[0,0], capacity=[2], slots=[1], links=[]), seed=2)
    runs = [local, separate]
    _, labels = request_ids([logical_requests(r) for r in runs], fixed_feedback=False)
    q = source_request_input(runs, labels, [[], [(1, 1)]])
    assert certify(q, checker=SOURCE_REQUESTS)["requests"] == 1
    local["jobs"][1]["prep"] = separate["jobs"][1]["prep"]
    with pytest.raises(ValueError, match="two data homes"):
        certify(q, checker=SOURCE_REQUESTS)
