"""Synthesize reusable native feedback controllers from a logical gate alphabet and a QCCD design."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from ..cert.planner import NoPlan
from .admission import SYNTHESIZED_MACHINE, certify, run_bytes, verification_session
from .bridge import installed_route
from .circuit import compile_circuit, gates_qasm, register_interface, source_gates
from .dispatch_order import UnusableController
from .local_feedback import write_bank
from .native_sequence import _compile_sequence, placements, search_native_cover
from .sequence_synthesis import block_windows


def clifford_t_alphabet(width):
    """H, T and T† at every address and CNOT for every ordered pair of distinct data wires."""
    gates = [{"name": name, "wires": [q]} for q in range(width) for name in ("H", "T", "T_DAG")]
    gates.extend({"name": "CX", "wires": [a, b]} for a in range(width) for b in range(width) if a != b)
    return [gates_qasm(width, [gate]) for gate in gates]


def prepare_library(source, machine, alphabet, limit, seed):
    """Provision dirty relays and a common work register before compiling individual native blocks."""
    width, sample = source_gates(source)
    parsed = [source_gates(s) for s in alphabet]
    if any(n != width for n, _ in parsed):
        raise ValueError("use the sample circuit's logical width for every library fragment")
    register = len(machine.get("homes", []))
    if "homes" in machine and register < width:
        raise ValueError("the declared homes omit an input data wire")
    program = gates_qasm(max(width, register), sample + [g for _, gs in parsed for g in gs])
    probe = compile_circuit(program, dict(machine, routing="bridge"), seed=seed,
                            relay_policy="reserved-ports" if "reservedWorkPorts" in machine else None)
    if probe.get("status") != "completed":
        raise ValueError("factory simulation timed out while provisioning the controller library")
    homes, used = register_interface(probe)
    fixed = dict(machine, homes=list(homes))
    if "reservedWorkPorts" not in fixed:
        used = dict(used)
        fixed["reservedWorkPorts"] = [list(used.get(m, ())) for m in range(len(machine["capacity"]))]

    n = len(homes)
    words = {}
    fragments = []
    for logical in alphabet:
        _, gs = source_gates(installed_route(logical, fixed)["source"])
        fragments.append(gs)
        for gate in gs:
            words[gates_qasm(n, [gate])] = None
    _, sample_hops = source_gates(installed_route(source, fixed)["source"])
    # Let future calls use a whole parallel fragment, even if it never occurs in the sample.
    for fragment in [sample_hops, *fragments]:
        for i, j in block_windows(fragment, homes, limit):
            if i < j:
                words[gates_qasm(n, fragment[i:j])] = None
    if not words:
        words[gates_qasm(n, [{"name": "I", "wires": [i]} for i in range(n)])] = None
    return fixed, list(words)


def open_bank(path):
    """Compare every signed endpoint exit against its own initial ion placement."""
    with ZipFile(path) as archive:
        bank = json.loads(archive.read("bank.json"))
    for target in bank["pool"].values():
        entry, exit_sites = placements({"endpoints": [{"hardware": target["design"], "execution": target["execution"]}]})
        if entry != exit_sites:
            return True
    return False


def check_library_machine(request, machine):
    """Bind the submitted hardware and every explicitly placed wire to the native banks."""
    source = request["source"]
    width, gates = source_gates(source)
    declared = len(machine.get("homes", []))
    if declared > width:
        source = gates_qasm(declared, gates)
    return certify({"source": source, "banks": request["banks"], "synthesis": {"machine": machine}},
                   checker=SYNTHESIZED_MACHINE)


def attach_library_machine(archive, request, machine):
    proof = check_library_machine(request, machine)
    with ZipFile(archive, "a", compression=ZIP_DEFLATED) as saved:
        saved.writestr("machine.json", run_bytes(machine))
        saved.writestr("library-machine-proof.json", run_bytes(proof))
    return proof


@verification_session()
def build_library(source, machine, target, limit, *, alphabet=None, seed=2,
                  bell_bound_ns=None, proof_out=None, heat_proof_out=None):
    from .native_codesign import _export_files

    destinations = [Path(p).resolve() for p in (target, proof_out, heat_proof_out) if p is not None]
    if len(set(destinations)) != len(destinations):
        raise ValueError("use separate outputs for the native library and its proofs")
    basis_width = source_gates(source)[0] if alphabet is None else None
    if basis_width is not None:
        alphabet = clifford_t_alphabet(basis_width)
    else:
        alphabet = list(alphabet)
    fixed, words = prepare_library(source, machine, alphabet, limit, seed)
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        paths, cache = [], {}
        for i, word in enumerate(words):
            run = compile_circuit(word, fixed, seed=seed)
            if run.get("status") != "completed":
                continue
            normal = folder / f"bank-{i}.zip"
            try:
                write_bank(run, normal, limit, cache=cache)
            except NoPlan:
                pass
            else:
                paths.append(normal)
                if not open_bank(normal):
                    continue
            restored = folder / f"return-{i}.zip"
            try:
                write_bank(run, restored, limit, cache=cache, restore_register=True)
            except NoPlan:
                continue
            paths.append(restored)

        archive = folder / "program.zip"
        prior_rows = {}
        thermal_banks = [] if heat_proof_out is not None else None
        while paths:
            try:
                program = _compile_sequence(source, paths, archive, limit, bell_bound_ns=bell_bound_ns,
                                            prior_rows=prior_rows, route_library=True, thermal_banks_out=thermal_banks)
                break
            except UnusableController as exc:
                paths.pop(exc.block_index)
        else:
            raise ValueError("no installed feedback controller can be issued for the proposed register")

        with ZipFile(archive) as saved:
            request = json.loads(saved.read("sequence.json"))
        proof = folder / "language.zip"
        language = search_native_cover(source, request["banks"], bell_bound_ns, alphabet=alphabet,
                                       controllers=request["controllers"], route=True,
                                       basis_width=basis_width, proof_out=proof if proof_out else None)
        binding = attach_library_machine(archive, request, machine)
        outputs = [(target, archive)]
        if proof_out is not None:
            outputs.append((proof_out, proof))
        extra = {}
        if heat_proof_out is not None:
            from .thermal import sequence_heat_input, verify_library_heat
            heat = folder / "heat.zip"
            extra["libraryHeat"] = verify_library_heat(sequence_heat_input(thermal_banks, []), source, proof_out=heat)
            outputs.append((heat_proof_out, heat))
        _export_files(outputs)
    return {"status": "covered" if language["universal"] else "uncovered", "program": program,
            "language": language, "machine": fixed, "libraryMachine": binding, **extra}
