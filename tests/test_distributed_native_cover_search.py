import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from qccd.distributed.admission import NATIVE_COVER_SEARCH, certify, verification_session
from qccd.distributed.native_sequence import plan_archived_cover, search_native_cover


ROOT = Path(__file__).resolve().parents[1]
QASM = 'OPENQASM 2.0; include "qelib1.inc"; qreg q[2];\n'


@pytest.fixture(scope="module", autouse=True)
def lean_imports():
    with verification_session():
        yield


def test_lean_constructs_the_cheapest_cover_through_zero_gate_transfers():
    def block(gates, price, start, exits):
        return dict(source=QASM + gates, price=price, entry=[[start]], exits=[[[end]] for end in exits])

    banks = [
        block("h q[0];", 1, 0, [1]),
        block("", 0, 1, [1]),
        block("", 2, 1, [2]),
        block("cx q[0],q[1];", 3, 2, [3]),
        block("cx q[0],q[1];", 19, 1, [3]),
    ]
    src = QASM + "h q[0]; cx q[0],q[1];"
    def solve(rows, source=src):
        return certify(dict(source=source, entries=rows), checker=NATIVE_COVER_SEARCH)

    proof = solve(banks)
    assert (proof["order"], proof["cost"]) == ([0, 2, 3], 6)
    assert proof["theorem"].endswith(".search_minimum")
    # If the transfer has two possible exits, neither one suffices for a static splice.
    banks[2]["exits"].append([[3]])
    assert solve(banks)["order"] == [0, 4]
    failure = solve(banks[:-1])
    assert failure["order"] is None and failure["theorem"].endswith(".search_none_iff")
    idle = solve(banks, QASM)
    assert (idle["order"], idle["cost"]) == ([], 0)


def test_shared_suffixes_on_a_500_gate_closed_register():
    h = "h q[0];\n"
    entries = [dict(source=QASM + h * n, price=n % 5 + 1, entry=[[0]], exits=[[[0]]])
               for n in range(1, 17)]
    proof = certify(dict(source=QASM + h * 500, entries=entries), checker=NATIVE_COVER_SEARCH)
    assert sum(i + 1 for i in proof["order"]) == 500
    assert proof["cost"] == 34


def test_archived_fanout_cover_and_missing_signed_arm():
    archive = ROOT / "qccd/site/compiled/distributed/fanout-independent.zip"
    with ZipFile(archive) as z:
        req = json.loads(z.read("sequence.json"))
        receipt = json.loads(z.read("receipt.json"))
    proof = plan_archived_cover(archive)
    assert proof["physicalSplices"] and proof["order"] == req["order"]
    assert proof["cost"] == receipt["worstBlockSumNs"] == 9_676_000
    source = req["source"] + "\nh q[0]; cx q[0],q[1]; cx q[0],q[2];"
    assert plan_archived_cover(archive, source)["order"] is None
    req["banks"][0].pop()
    with pytest.raises(ValueError, match="incomplete signed feedback table"):
        search_native_cover(req["source"], req["banks"], req["bellBoundNs"])


def test_published_repeat_search_matches_the_six_gate_source_and_checked_bank_prices():
    from qccd.distributed.admission import run_bytes
    from qccd.distributed.circuit import source_gates
    from qccd.site.distributed_sequence import ASSETS, FANOUT_REPEAT
    from hashlib import sha256

    with ZipFile(ASSETS / f"{FANOUT_REPEAT}.zip") as archive:
        request = json.loads(archive.read("sequence.json"))
        proof = json.loads(archive.read("receipt.json"))
    source = (ROOT / "examples/distributed/fanout-repeat.qasm").read_text()
    cover = request["coverSearch"]
    assert request["source"] == source and len(source_gates(source)[1]) == cover["gates"] == 6
    assert proof["signedBranches"] == 4096 and cover["theorem"].endswith(".search_minimum")
    assert sum(proof["libraryWorstNs"][k] for k in request["order"]) == cover["cost"] == proof["worstBlockSumNs"]
    assert sha256(run_bytes(request)).hexdigest() == proof["run_sha256"]


def test_library_bounds_and_cycles_with_silent_transfers():
    from qccd.distributed.join_capacity import capacity_certificate

    # A zero-gate bridge may cycle without increasing the longest attainable word.
    finite = capacity_certificate([2, 0, 3], [[1], [1, 2], []])
    assert finite == dict(limits=[5, 3, 3, 0], path=[0, 1, 2])
    assert capacity_certificate([], []) == dict(limits=[0], path=[])
    circuit = capacity_certificate([0, 2], [[1], [0]])["path"]
    assert circuit in ([0, 1], [1, 0])


@pytest.mark.parametrize("slug, field", [
    ("fanout-register-two", "maximumGates"), ("fanout-return-parallel", "gatesPerCycle")])
def test_capacity_derived_from_signed_native_shuttles(tmp_path, slug, field):
    from qccd.distributed.admission import JOIN_CAPACITY
    from qccd.site.distributed_sequence import ASSETS

    path = tmp_path / "standalone.zip"
    receipt = plan_archived_cover(ASSETS / f"{slug}.zip", capacity=True, proof_out=path)
    assert receipt[field] == 3
    assert receipt["sourceCover"]["order"] is not None
    with ZipFile(path) as archive:
        witness = json.loads(archive.read("witness.json"))
        assert json.loads(archive.read("receipt.json")) == receipt
        assert "lean/JoinCapacity.lean" in archive.namelist()
    if field == "maximumGates":
        assert all(not block["successors"] for block in receipt["blocks"])
        witness["capacityCertificate"]["limits"][0] += 1
        error = "unattained maximum"
    else:
        # Replacing the return controller by an open one breaks the physical cycle.
        witness["capacityCertificate"]["path"] = [0]
        error = "do not close"
    with pytest.raises(ValueError, match=error):
        certify(witness, checker=JOIN_CAPACITY)
