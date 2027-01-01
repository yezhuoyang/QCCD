import json
from copy import deepcopy
from pathlib import Path
from zipfile import ZipFile

import pytest

from qccd.distributed.admission import (
    LIBRARY_CONTROLLER,
    LIBRARY_LANGUAGE,
    certify,
    verification_session,
)
from qccd.distributed.circuit import gates_qasm, source_gates
from qccd.distributed.join_capacity import block_graph
from qccd.distributed.library_language import language_certificate

ASSETS = Path(__file__).resolve().parents[1] / "qccd/site/compiled/distributed"


def test_fragment_may_finish_inside_a_native_block_and_silent_transfers_can_cycle():
    # 'a' alone terminates on block 0. A longer string can start on block 1,
    # consume the second 'a' later, and use silent block 2 to start another block.
    proof = language_certificate(["a", "aa", ""], [[], [2], [0, 1, 2]], ["a", ""])
    first = proof["rows"][0]["routes"][0]
    assert set(proof["rows"][first["target"]]["cursors"]) == {(1, 1), (2, 1)}
    assert any(2 in move["extra"] for row in proof["rows"] for route in row["routes"] for move in route["moves"])
    assert "rows" in language_certificate([], [], [""])
    assert language_certificate([], [], ["a"]) == {"counterexample": [0]}


def test_fourier_source_matches_all_four_columns_including_signs_and_wire_order():
    from qccd.site.distributed_fourier import SOURCE, fourier_error

    source = SOURCE.read_text()
    assert fourier_error(source) < 1e-12
    assert fourier_error(source.replace("tdg q[1]", "t q[1]")) > 0.1


def packet_for(slug):
    with ZipFile(ASSETS / (slug + ".zip")) as archive:
        request = json.loads(archive.read("sequence.json"))
    packet = {key: request[key] for key in ("source", "banks", "controllers")}
    words, edges = block_graph(packet)
    alphabet = list(dict.fromkeys(gates_qasm(*source_gates(rows[0]["circuit"]["source"])) for rows in packet["banks"]))
    packet["alphabet"] = alphabet
    packet["languageCertificate"] = language_certificate(words, edges, [source_gates(text)[1] for text in alphabet])
    return packet


@verification_session()
def test_all_native_channels_and_untrusted_transition_witnesses():
    packet = packet_for("alternating-remote-phase")
    proof = certify(packet, checker=LIBRARY_CONTROLLER)
    assert proof["universal"] and proof["theorem"].endswith(".compile_source_channel")
    assert (len(proof["fragments"]), proof["frontiers"]) == (8, 13)
    broken = deepcopy(packet)
    broken["languageCertificate"]["rows"][0]["routes"][0]["moves"] = []
    with pytest.raises(ValueError, match="invalid physical source-language certificate"):
        certify(broken, checker=LIBRARY_LANGUAGE)
    packet["controllers"].pop()
    with pytest.raises(ValueError, match="missing installed controller"):
        certify(packet, checker=LIBRARY_CONTROLLER)


@verification_session()
def test_two_individually_covered_fragments_can_fail_at_the_join():
    packet = packet_for("fanout-register-two")
    assert certify(packet, checker=LIBRARY_LANGUAGE)["counterexample"] == [0, 0]
    packet["languageCertificate"] = {"counterexample": [0]}
    with pytest.raises(ValueError, match="has a physical cover"):
        certify(packet, checker=LIBRARY_LANGUAGE)

@verification_session()
def test_all_fourier_native_signs_and_readouts_against_the_analytic_transform():
    from qccd.site.distributed_fourier import FOURIER, simulate_fourier_outcomes

    paths, minimum = simulate_fourier_outcomes(ASSETS / (FOURIER + ".zip"))
    assert paths == 32768 and minimum > 1 - 1e-10

@verification_session()
@pytest.mark.cert
def test_compile_a_different_qasm_file_on_the_downloaded_fourier_library(tmp_path):
    from qccd.distributed.__main__ import main
    from qccd.site.distributed_fourier import FOURIER

    library = ASSETS / (FOURIER + ".zip")
    source = tmp_path / "new.qasm"
    source.write_text('OPENQASM 2.0; include "qelib1.inc"; qreg q[2]; tdg q[1]; cx q[1],q[0]; h q[0];')
    target = tmp_path / "program.zip"
    assert main(["compile-native-sequence", str(source), "--library", str(library), "--out", str(target)]) == 0
    with ZipFile(target) as compiled, ZipFile(library) as original:
        program = json.loads(compiled.read("sequence.json"))
        receipt = json.loads(compiled.read("receipt.json"))
        old = json.loads(original.read("sequence.json"))
        assert compiled.read("input.qasm").decode() == source.read_text()
        assert program["controllerArchives"] == old["controllerArchives"]
        assert receipt["bellBoundNs"] == old["bellBoundNs"]
        assert receipt["signedBranches"] == 8 and receipt["blocks"] == 3
