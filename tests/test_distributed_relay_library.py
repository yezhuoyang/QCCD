import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from qccd.distributed.bridge import installed_route
from qccd.distributed.circuit import NoPhysicalPlacement, source_gates
from qccd.distributed.circuit_replay import local_gate
from qccd.distributed.gate_library import clifford_t_alphabet, prepare_library
from qccd.gadget.logic.statevec import SparseState

EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "distributed"


def test_fixed_register_routes_around_an_empty_relay():
    machine = {"homes": [0, 3, 2], "slots": [1] * 4, "capacity": [1] * 4,
                   "singleNs": 10000, "localCxNs": 550000, "remoteCxNs": 1602000,
                   "links": [{"a": a, "b": b, "channel": i} for i, (a, b) in enumerate(
                       ((0, 1), (1, 3), (0, 2), (2, 3)))]}
    route = installed_route("qreg q[2]; cx q[0],q[1];", machine)
    width, gates = source_gates(route["source"])
    assert width == 3
    assert [g["wires"] for g in gates] == [[0, 2], [2, 1], [0, 2], [2, 1]]
    repeated = installed_route("qreg q[2]; cx q[0],q[1]; cx q[0],q[1];", machine)
    assert source_gates(repeated["source"])[1] == gates + gates
    with pytest.raises(NoPhysicalPlacement, match="no optical path"):
        installed_route(route["routing"]["source"], dict(machine, homes=[0, 3]))


def test_toffoli_on_all_basis_inputs_and_two_optical_topologies():
    source = (EXAMPLES / "relay-toffoli.qasm").read_text()
    width, logical = source_gates(source)
    assert (width, len(logical)) == (3, 15)
    basis = clifford_t_alphabet(width)
    assert len(set(basis)) == 15
    line = json.loads((EXAMPLES / "phase-ghz3.machine.json").read_bytes())
    triangle = dict(line, links=line["links"] + [{"a": 0, "b": 2, "channel": 2}])
    for machine, gates in ((line, 21), (triangle, 15)):
        fixed, words = prepare_library(source, machine, basis, 8, 2)
        assert fixed["endpoints"] == line["endpoints"]
        assert [len(set(lanes)) for lanes in fixed["factoryLanes"]] == [2, 1, 3]
        assert fixed["reservedWorkPorts"] and words
        _, physical = source_gates(installed_route(source, fixed)["source"])
        assert len(physical) == gates
        for x in range(8):
            state = SparseState(3)
            state.amp = {x: 1}
            for gate in physical:
                local_gate(state, gate)
            target = x ^ 4 if x & 3 == 3 else x
            assert all(abs(state.amp.get(y, 0) - int(y == target)) < 1e-12 for y in range(8))


def test_lean_requires_every_oriented_cnot_for_full_basis_coverage():
    from qccd.distributed.admission import verification_session
    from qccd.distributed.native_sequence import search_native_cover

    archive = EXAMPLES.parents[1] / "qccd/site/compiled/distributed/two-qubit-fourier.zip"
    with ZipFile(archive) as saved:
        request = json.loads(saved.read("sequence.json"))
    basis = clifford_t_alphabet(2)

    def check(fragments):
        return search_native_cover(request["source"], request["banks"], request["bellBoundNs"],
                                   controllers=request["controllers"], alphabet=fragments, route=True,
                                   basis_width=2)

    with verification_session():
        receipt = check(basis)
        assert receipt["universal"] and receipt["basisGates"] == 8
        assert receipt["basisTheorem"] == "QCCD.Distributed.RelayLibrary.compile_basis_channel"
        with pytest.raises(ValueError, match="omits a logical gate"):
            check(basis[:-1])


def test_unsampled_fragment_can_prepare_two_independent_pairs_together():
    from qccd.distributed.circuit import compile_circuit

    machine = {"homes": list(range(4)), "slots": [1] * 4, "capacity": [1] * 4,
               "singleNs": 10000, "localCxNs": 550000, "remoteCxNs": 1602000,
               "links": [{"a": 0, "b": 1, "channel": 0}, {"a": 2, "b": 3, "channel": 1}]}
    sample = "qreg q[4]; h q[0];"
    fragment = "qreg q[4]; cx q[0],q[1]; cx q[2],q[3];"
    fixed, words = prepare_library(sample, machine, [fragment], 64, 2)
    word = next(w for w in words if source_gates(w) == source_gates(fragment))
    jobs = compile_circuit(word, fixed, seed=2)["jobs"]
    assert len(jobs) == 2
    assert max(j["prep"]["beginNs"] for j in jobs) < min(j["prep"]["readyNs"] for j in jobs)
    _, serial = prepare_library(sample, machine, [fragment], 8, 2)
    assert all(source_gates(w) != source_gates(fragment) for w in serial)
