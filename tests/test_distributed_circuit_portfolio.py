import json
from zipfile import ZipFile

import pytest

from qccd.distributed.admission import verification_session
from qccd.distributed.library_codesign import (
    circuit_library,
    compile_portfolio,
    verify_portfolio,
)
from qccd.distributed.native_sequence import plan_archived_cover
from qccd.site.distributed_partial import ASSETS, BOUND_NS, FIRMWARE, SOURCE


def packet(source, names):
    libraries = []
    for name in names:
        with ZipFile(ASSETS / name) as installed:
            libraries.append(circuit_library(source, json.loads(installed.read("sequence.json"))))
    return {"format": "qccd.native-route-portfolio.v1", "source": source,
            "bellBoundNs": BOUND_NS, "libraries": libraries}


def test_native_relays_recover_a_missing_direct_cnot_and_preserve_spectators():
    ticket = packet(SOURCE.read_text(), ["bell-on-reserved-line.zip", FIRMWARE])
    with verification_session():
        proof = verify_portfolio(ticket)
    small, triangle = proof["programs"]
    assert small["unavailable"] == "register too narrow"
    assert proof["selected"] == 1 and triangle["cxSpans"] == [4]
    assert triangle["order"] == [0, 1, 0, 1] and triangle["remoteCalls"] == 4
    assert proof["nativeRelayPaths"] == [0, 1]
    assert proof["theorem"] == "QCCD.Distributed.CircuitPortfolio.selected_channel"


def test_no_program_certificate_and_invalid_hardware_are_distinct():
    ticket = packet("qreg q[2]; t q[0];", ["bell-on-reserved-line.zip"])
    with verification_session():
        proof = verify_portfolio(ticket)
        assert proof["selected"] is None and proof["theorem"].endswith(".unavailable_iff")
        assert proof["programs"][0]["unavailable"] == "no physically joinable native cover"
        ticket["libraries"][0]["controllers"] = []
        with pytest.raises(ValueError, match="missing installed controller"):
            verify_portfolio(ticket)


def test_failed_full_basis_probe_still_compiles_the_workload(tmp_path):
    machine = ASSETS / "bell-on-reserved-line.zip"
    coverage = tmp_path / "basis.zip"
    target = tmp_path / "result.zip"
    with ZipFile(machine) as archived:
        source = archived.read("input.qasm").decode()
    with verification_session():
        probe = plan_archived_cover(machine, clifford_t=True, proof_out=coverage)
        assert probe["universal"] is False
        result = compile_portfolio(source, [(machine, coverage)], target)
    assert result["comparison"]["selected"] == 0
    assert result["comparison"]["theorem"].endswith("ProductPortfolio.issued_channel")
    with ZipFile(target) as built:
        assert built.read("input.qasm").decode() == source


def test_unavailable_machine_must_match_its_declared_optical_links(tmp_path):
    altered = tmp_path / "unconnected.zip"
    with ZipFile(ASSETS / "bell-on-reserved-line.zip") as original, ZipFile(altered, "w") as copy:
        for item in original.infolist():
            data = original.read(item)
            if item.filename == "machine.json":
                declared = json.loads(data)
                assert declared["links"]
                data = json.dumps(dict(declared, links=[])).encode()
            copy.writestr(item, data)
    with verification_session(), pytest.raises(ValueError, match="differs from the requested machine"):
        compile_portfolio("qreg q[2]; t q[0];", [(altered,)], tmp_path / "no-program.zip")
