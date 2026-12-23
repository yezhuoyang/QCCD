"""Play a two-qubit QFT and check which programs its installed controllers can compile."""
import json
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from ..distributed.admission import run_bytes
from ..distributed.circuit import gates_qasm, source_gates
from ..distributed.circuit_replay import local_gate
from ..distributed.native_sequence import (
    check_sequence,
    plan_archived_cover,
    playback_segments,
)
from ..gadget.logic.statevec import SparseState
from .distributed_boards import NAMES
from .distributed_h_tree import ASSETS

FOURIER = "two-qubit-fourier"
OPEN_RACK = "fanout-register-two"
SOURCE = Path(__file__).resolve().parents[2] / "examples/distributed/two-qubit-fourier.qasm"


def fragments(request, *, single_gates=False):
    alphabet = []
    for arms in request["banks"]:
        run = arms[0]["circuit"]
        width, gates = source_gates(run.get("routing", run)["source"])
        if single_gates and len(gates) != 1:
            continue
        text = gates_qasm(width, gates)
        if text not in alphabet:
            alphabet.append(text)
    return alphabet


def fourier_error(source):
    width, gates = source_gates(source)
    if width != 2:
        raise ValueError("this Fourier example requires two data qubits")
    largest = 0.0
    for x in range(4):
        state = SparseState(2)
        state.amp = {x: 1}
        for gate in gates:
            local_gate(state, gate)
        for y in range(4):
            largest = max(largest, abs(state.amp.get(y, 0) - 1j ** (x * y) / 2))
    return largest


def simulate_fourier_outcomes(archive):
    """Compose the simulated Kraus matrices of the actual signed native programs."""
    import numpy as np

    from ..distributed.boundary_replay import _apply_network

    with ZipFile(archive) as saved:
        request = json.loads(saved.read("sequence.json"))
        receipt = json.loads(saved.read("receipt.json"))
    n = receipt["physicalQubits"]
    if receipt["dataQubits"] != 2 or receipt["remoteCalls"] != 5:
        raise ValueError("expected the two-qubit five-pair Fourier circuit")
    wires = {f"q{i}": i for i in range(n)}
    arms = [(k, i, arm) for k in dict.fromkeys(request["order"]) for i, arm in enumerate(request["banks"][k])]
    segments, _, _, _ = playback_segments(arms, None)
    matrices = {}
    for (k, _, _), (run, program) in zip(arms, segments, strict=True):
        # The two references preserve relative phases between all four input columns.
        state = SparseState(n + 2)
        for q in range(2):
            state.h(q)
            state.cx(q, n + q)
        _, probability = _apply_network(state, wires, run, program)
        matrix = np.zeros((4, 4), dtype=complex)
        for basis, amplitude in state.amp.items():
            x, y = divmod(basis, 1 << n)
            if y >= 4:
                if abs(amplitude) > 1e-12:
                    raise ValueError("a Fourier block leaves a work ion excited")
            else:
                matrix[y, x] = 2 * amplitude * probability**0.5
        matrices.setdefault(k, []).append(matrix)
    paths = np.eye(4, dtype=complex)[None, :, :]
    for k in request["order"]:
        # Cartesian product of the next block's signed arms and complete preceding paths.
        paths = (np.asarray(matrices[k])[:, None] @ paths).reshape(-1, 4, 4)
    target = 1j ** np.outer(np.arange(4), np.arange(4)) / 2
    weights = np.sum(abs(paths)**2, axis=(1, 2)) / 4
    fidelity = abs(np.einsum("ij,kij->k", target.conj(), paths))**2 / (16 * weights)
    if (len(paths) != 8**5 or not np.allclose(weights, 4**-5, rtol=0, atol=1e-12) or
            not np.allclose(fidelity, 1, rtol=0, atol=1e-10)):
        raise ValueError("a native signed path differs from the Fourier transform or its readout probability")
    return len(paths), float(fidelity.min())


def simulation_text(archive):
    paths, minimum = simulate_fourier_outcomes(archive)
    return (f'Across all {paths:,} signed paths, the smallest simulated process fidelity against the '
            f'Fourier matrix was {minimum:.10f}. Each set of gate readouts had probability 1/1,024 '
            'conditional on its herald signs.')


def refresh(bell_archive):
    from ..distributed.circuit import compile_circuit
    from ..distributed.local_feedback import write_bank
    from ..distributed.native_sequence import compile_sequence

    with TemporaryDirectory() as tmp, ZipFile(bell_archive) as saved:
        request = json.loads(saved.read("sequence.json"))
        machine = request["banks"][0][0]["circuit"]["machine"]
        controllers = []
        for i in range(len(request["banks"])):
            path = Path(tmp) / f"bell-{i}.zip"
            path.write_bytes(saved.read(f"controllers/{i}.zip"))
            controllers.append(path)
        # The Bell library already has H on q0, the forward CNOT, and their combined block.
        cache = {}
        header = 'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[2];\n'
        for i, op in enumerate(("h q[1]", "t q[0]", "t q[1]", "tdg q[0]", "tdg q[1]", "cx q[1],q[0]")):
            path = Path(tmp) / f"gate-{i}.zip"
            write_bank(compile_circuit(header + op + ";\n", machine, seed=2), path, 8, cache=cache)
            controllers.append(path)
        compile_sequence(SOURCE.read_text(), controllers, ASSETS / f"{FOURIER}.zip", 8, bell_bound_ns=5_000_000)


def check_language(folder, slug):
    archive = ASSETS / f"{slug}.zip"
    with ZipFile(archive) as saved:
        alphabet = fragments(json.loads(saved.read("sequence.json")), single_gates=slug == FOURIER)
    return plan_archived_cover(archive, alphabet=alphabet, proof_out=folder / f"{slug}-language.zip")


def catalog(folder, put):
    name = f"{FOURIER}.zip"
    archive = Path(copyfile(ASSETS / name, folder / name))
    export_machine(archive, folder)
    rel = f"distributed/designs/{FOURIER}/index.html"
    page = folder.parent / rel
    result = check_sequence(archive, design=page, design_title=NAMES[FOURIER], source_file=SOURCE, factory_seed=17,
                            archive_href=f"../../{name}",
                            library_heat=True, heat_proof_out=folder / f"{FOURIER}-heat.zip")
    proof = check_language(folder, FOURIER)
    missing = check_language(folder, OPEN_RACK)
    if (fourier_error(SOURCE.read_text()) > 1e-12 or result["remoteCalls"] != 5 or
            result["replay"]["processFidelity"] < 1 - 1e-10 or proof["fragments"] != [1] * 8 or
            not proof["theorem"].endswith(".compile_source_channel") or missing.get("counterexample") != [0, 0]):
        raise ValueError("Fourier transform, installed gate alphabet or fanout counterexample differs")
    put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
    return (f'<h2 id="universal-native-library"><a href="designs/{FOURIER}/">Play a distributed Fourier transform</a></h2>'
            '<p>The chain holds one data ion and the eight-site racetrack holds the other. Five Bell pairs carry '
            'the remote CNOTs for a two-qubit Fourier transform. Press Play to follow both factories and QCCDs. '
            'Click an ion to inspect the preparation, shuttle or pulse at that instant.</p>'
            f'<p>The seed-17 run finished in {result["replay"]["elapsedNs"]/1e6:.3f} ms with process fidelity '
            f'{result["replay"]["processFidelity"]:.10f} in the reference-entangled simulation. The source was '
            'also checked against all 16 entries of the Fourier matrix. '
            + simulation_text(archive) + '</p>'
            '<details open><summary>Which other circuits can this hardware run?</summary>'
            '<p>The chain and racetrack have installed controllers for H, T and T† on either data ion and '
            'CNOT in both directions. Lean proves that the linker finds a physically compatible native program '
            'with the source quantum channel for every finite sequence of those gates. With a 5 ms Bell-service '
            'bound, it minimizes the sum of worst-case block durations among the installed choices. '
            + heat_text(result["libraryHeat"]) + '</p>'
            f'<p>The <a href="designs/{OPEN_RACK}/">three-QCCD fanout design</a> illustrates a failed join. '
            'Its library can run H on q0 followed by CNOT from q0 to q1 once. Repeating that fragment needs '
            'a physical entry placement the first copy cannot provide.</p>'
            f'<p><a href="{name}" download>Fourier circuit and native controllers</a> · '
            f'<a href="{FOURIER}-language.zip" download>Eight-gate library and Lean proof</a> · '
            f'<a href="{FOURIER}-heat.zip" download>Gate-entry heat proof for every block sequence</a> · '
            f'<a href="{OPEN_RACK}-language.zip" download>Fanout counterexample and Lean proof</a></p>'
            + reproduce_help() + '</details>')


def reproduce_help():
    return ('<p>The language proofs include their source fragments in the alphabet directory. Extract any '
            'proof archive and run <code>python replay.py PATH_TO_QCCDCert</code> to recheck it.</p>'
            '<p>To run your own two-qubit circuit on the chain and racetrack, download the Fourier '
            'controller archive and compile your QASM file against it.</p>'
            f'<pre>python -m qccd.distributed compile-native-sequence my-circuit.qasm --library {FOURIER}.zip '
            '--out compiled.zip\npython -m qccd.distributed check-native-sequence compiled.zip --library-heat '
            '--factory-seed 17 --design design.html</pre>'
            f'<p><a href="{FOURIER}-machine.json" download>Download the chain and racetrack machine</a> '
            'to change the endpoint geometry, optical links, ports or lane assignments. Compile the edited '
            'machine and open its joint Design.</p>'
            f'<pre>python -m qccd.distributed compile-native-sequence my-circuit.qasm --machine {FOURIER}-machine.json '
            '--out redesigned.zip\npython -m qccd.distributed check-native-sequence redesigned.zip '
            '--factory-seed 17 --design redesigned.html</pre>')


def export_machine(archive, folder):
    with ZipFile(archive) as saved:
        request = json.loads(saved.read("sequence.json"))
    (folder / f"{FOURIER}-machine.json").write_bytes(run_bytes(request["banks"][0][0]["circuit"]["machine"]))


def heat_text(proof):
    return (f'For all {len(proof["ions"])} ions, Lean also checks gate-entry heat for every finite sequence '
            'of these blocks and arbitrary finite Bell waits under the installed heating and cooling model.')
