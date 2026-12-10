import pytest

from qccd.distributed.admission import LIBRARY_CODESIGN, certify, verification_session
from qccd.distributed.circuit import source_gates
from qccd.distributed.library_codesign import (
    bind_calibration,
    bind_choice,
    read_candidate,
    read_heat,
    selected_route,
    verify_portfolio,
)
from qccd.site.distributed_toffoli import (
    ASSETS,
    BOUND_NS,
    DESIGNS,
    SOURCE,
    machine_for,
    source_error,
)


def test_toffoli_machine_comparison_changes_only_the_closing_optical_link():
    line, triangle = [machine_for(slug) for slug in DESIGNS]
    assert dict(triangle, links=triangle["links"][:-1]) == line
    assert triangle["links"][-1] == {"a": 0, "b": 2, "channel": 2}
    assert source_error(SOURCE.read_text()) < 1e-12


def test_portfolio_checks_a_new_source_on_both_physical_networks():
    libraries = [read_candidate(ASSETS / f"{slug}.zip", ASSETS / f"{slug}-basis.zip") for slug in DESIGNS]
    src = "qreg q[3]; cx q[0],q[2];"
    packet = {"format": "qccd.library-codesign.v1", "source": src, "libraries": libraries, "bellBoundNs": BOUND_NS}
    with verification_session():
        receipt = certify(packet, checker=LIBRARY_CODESIGN)
    assert [r["cxSpans"] for r in receipt["programs"]] == [[4], [1]]
    assert receipt["selected"] == 1
    assert receipt["worstNs"] == min(r["worstNs"] for r in receipt["programs"])
    for witness, row in zip(libraries, receipt["programs"], strict=True):
        route = selected_route(src, witness, row)
        assert len(source_gates(route["source"])[1]) == row["remoteCalls"]
        assert route["routing"]["source"] == src
    row, winner = receipt["programs"][1], libraries[1]
    request = {k: winner[k] for k in ("banks", "controllers", "bellBoundNs")}
    request.update(source=src, routedProgram=selected_route(src, winner, row), order=row["order"])
    program = {"remoteCalls": row["remoteCalls"], "physicalQubits": row["physicalQubits"], "worstBlockSumNs": row["worstNs"]}
    bind_choice(packet, receipt, request, program)
    with pytest.raises(ValueError, match="kernel-selected"):
        bind_choice(packet, receipt, dict(request, banks=libraries[0]["banks"]), program)


def test_controller_and_coverage_downloads_cannot_be_interchanged():
    with pytest.raises(ValueError, match="different controllers"):
        read_candidate(ASSETS / "toffoli-line.zip", ASSETS / "toffoli-triangle-basis.zip")


def test_thermal_portfolio_rejects_a_changed_native_clock():
    slug = "toffoli-line"
    candidate = read_candidate(ASSETS / f"{slug}.zip", ASSETS / f"{slug}-basis.zip")
    thermal = read_heat(ASSETS / f"{slug}-heat.zip")
    thermal["banks"][0][0]["clock"]["nodes"][0]["ns"] += 1
    packet = {"format": "qccd.library-codesign.v1", "source": "qreg q[3]; h q[0];",
              "bellBoundNs": BOUND_NS, "libraries": [candidate], "thermalLibraries": [thermal]}
    with verification_session(), pytest.raises(ValueError, match="calibrated banks differ"):
        verify_portfolio(packet)


def test_thermal_calibration_must_match_the_device_coefficients():
    with pytest.raises(ValueError, match="thermal calibration"):
        bind_calibration({"banks": [[{"rate": 0}]]}, {"banks": [[{"rate": 1}]]})
