"""Choose a native library for a logical circuit and emit the selected runnable controller."""
import hashlib
import json
from io import BytesIO
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from .admission import (
    CIRCUIT_PORTFOLIO,
    LIBRARY_CODESIGN,
    LIBRARY_CODESIGN_HEAT,
    NATIVE_RELAY_ROUTES,
    PRODUCT_PORTFOLIO,
    certify,
    run_bytes,
    verification_session,
)
from .bridge import installed_route
from .circuit import NoPhysicalPlacement, gates_qasm, source_gates
from .controller_bundle import qasm_files, write_bundle
from .gate_library import attach_library_machine, check_library_machine
from .native_codesign import _export_files
from .native_sequence import (
    _compile_sequence,
    controller_archives,
    installed_blocks,
    native_cases,
)
from .thermal import sequence_heat_input


def read_candidate(archive, coverage):
    """Bind the language witness to the signed native arms in this particular archive."""
    with ZipFile(archive) as saved:
        request = json.loads(saved.read("sequence.json"))
    with ZipFile(coverage) as proof:
        data = proof.read("witness.json")
        receipt = json.loads(proof.read("receipt.json"))
        if receipt.get("run_sha256") != hashlib.sha256(data).hexdigest():
            raise ValueError("coverage witness differs from its receipt")
        witness = json.loads(data)
        if "fragmentRoutes" not in witness:
            raise ValueError("supply a logical relay library witness for each design")
        for name, source in qasm_files(witness):
            if proof.read(name).decode() != source:
                raise ValueError("readable source differs from the coverage witness")
        machine = witness["banks"][0][0]["circuit"]["machine"]
        if json.loads(proof.read("machine.json")) != machine:
            raise ValueError("readable hardware differs from the coverage witness")
    if "controllers" not in witness and "counterexample" in witness.get("languageCertificate", {}):
        witness["controllers"] = request["controllers"]
    if any(run_bytes(witness.get(key)) != run_bytes(request[key]) for key in ("banks", "controllers")):
        raise ValueError("coverage proof and native archive describe different controllers")
    return witness


def circuit_library(source, native):
    """Check installed relay fragments alongside canonical routes for the actual source gates."""
    first = native["banks"][0][0]["circuit"]
    machine = first["machine"]
    routes = list(native.get("fragmentRoutes", []))
    sample = native.get("sampleRoute", native.get("routedProgram"))
    if sample is not None:
        routes.append(sample)
    width, gates = source_gates(source)
    if width <= len(machine["homes"]):
        seen = set()
        for gate in gates:
            fragment = gates_qasm(width, [gate])
            if fragment in seen:
                continue
            seen.add(fragment)
            try:
                routes.append(installed_route(fragment, machine))
            except NoPhysicalPlacement:
                continue
    unique = {run_bytes(route): route for route in routes}
    return {"banks": native["banks"], "controllers": native["controllers"],
            "source": first.get("routing", first)["source"], "routes": list(unique.values())}


def selected_route(source, witness, row):
    """Recover the winning physical gate stream and its certified logical CNOT boundaries."""
    gates = []
    for block in row["order"]:
        run = witness["banks"][block][0]["circuit"]
        width, word = source_gates(run.get("routing", run)["source"])
        if width != row["installedWires"]:
            raise ValueError("selected native block changes the installed register")
        gates.extend(word)
    if len(gates) != row["routedGates"]:
        raise ValueError("native block lengths differ from the certified gate expansion")
    return {"source": gates_qasm(row["installedWires"], gates),
            "routing": {"source": source, "cxSpans": row["cxSpans"]}}


def read_heat(path):
    with ZipFile(path) as proof:
        data = proof.read("witness.json")
        receipt = json.loads(proof.read("receipt.json"))
        model = json.loads(data)
        if (receipt.get("theorem") != "QCCD.Distributed.SequenceHeat.library_safe"
                or receipt.get("run_sha256") != hashlib.sha256(data).hexdigest()
                or proof.read("input.qasm").decode() != model["source"]):
            raise ValueError("supply an intact whole-library heat proof for each candidate")
        return model


def verify_portfolio(packet):
    if packet.get("format") == "qccd.product-portfolio.v1":
        return certify(packet, checker=PRODUCT_PORTFOLIO)
    if packet.get("format") == "qccd.native-route-portfolio.v1":
        return certify(packet, checker=NATIVE_RELAY_ROUTES)
    if packet.get("format") == "qccd.circuit-portfolio.v1":
        return certify(packet, checker=CIRCUIT_PORTFOLIO)
    checker = LIBRARY_CODESIGN_HEAT if "thermalLibraries" in packet else LIBRARY_CODESIGN
    return certify(packet, checker=checker)


def bind_choice(packet, answer, request, program):
    """Tie the result of the family-wide proof to the emitted signed program."""
    chosen = answer["selected"]
    witness, row = packet["libraries"][chosen], answer["programs"][chosen]
    if (packet["source"] != request["source"] or packet["bellBoundNs"] != request["bellBoundNs"]
            or any(run_bytes(request[k]) != run_bytes(witness[k]) for k in ("banks", "controllers"))
            or request["routedProgram"] != selected_route(packet["source"], witness, row)
            or request["order"] != row["order"] or program["worstBlockSumNs"] != answer["worstNs"]
            or program["physicalQubits"] != row["physicalQubits"] or program["remoteCalls"] != row["remoteCalls"]):
        raise ValueError("emitted controller differs from the kernel-selected hardware or program")


def bind_calibration(witness, regenerated):
    if witness["banks"] != regenerated["banks"]:
        raise ValueError("thermal calibration differs from the installed native controllers")


def checked_choice(data):
    with ZipFile(BytesIO(data)) as proof:
        payload = proof.read("witness.json")
        saved = json.loads(proof.read("receipt.json"))
        if hashlib.sha256(payload).hexdigest() != saved["run_sha256"]:
            raise ValueError("hardware comparison witness differs from the receipt")
        packet = json.loads(payload)
        if packet.get("format") not in ("qccd.circuit-portfolio.v1", "qccd.library-codesign.v1",
                                         "qccd.native-route-portfolio.v1", "qccd.product-portfolio.v1"):
            raise ValueError("expected a native hardware comparison proof")
        for name, text in qasm_files(packet):
            if proof.read(name).decode() != text:
                raise ValueError("downloadable hardware comparison inputs differ from their witness")
    answer = verify_portfolio(packet)
    if answer != saved:
        raise ValueError("hardware comparison differs from fresh Lean verification")
    return packet, answer


def replay_choice(data, request, program, heat_input):
    packet, answer = checked_choice(data)
    if answer["selected"] is None:
        raise ValueError("a runnable controller cannot embed a no-program certificate")
    bind_choice(packet, answer, request, program)
    if "thermalLibraries" in packet:
        bind_calibration(packet["thermalLibraries"][answer["selected"]], heat_input)
    return answer


@verification_session()
def check_portfolio(path, *, source_file=None):
    from .native_sequence import check_original_source, check_sequence

    with ZipFile(path) as saved:
        program = "sequence.json" in saved.namelist()
        if program and "library-choice.zip" not in saved.namelist():
            raise ValueError("the program contains no hardware comparison")
    if program:
        return check_sequence(path, source_file=source_file)["libraryChoice"]
    packet, answer = checked_choice(Path(path).read_bytes())
    check_original_source(packet["source"], source_file)
    return answer


@verification_session()
def compile_portfolio(source, candidates, target, *, bell_bound_ns=None, proof_out=None, heat_proofs=None,
                      circuit_specific=False):
    candidates = list(candidates)
    if any(len(pair) not in (1, 2) for pair in candidates):
        raise ValueError("supply a native archive and optionally its relay coverage witness")
    candidates = [(Path(pair[0]), Path(pair[1]) if len(pair) == 2 and pair[1] is not None else None)
                  for pair in candidates]
    inputs = {p.resolve() for pair in candidates for p in pair if p is not None}
    if heat_proofs is not None:
        heat_proofs = [Path(p) for p in heat_proofs]
        if len(heat_proofs) != len(candidates):
            raise ValueError("supply one heat proof per candidate in the same order")
        inputs.update(p.resolve() for p in heat_proofs)
    outputs = [Path(target)] + ([] if proof_out is None else [Path(proof_out)])
    destinations = {p.resolve() for p in outputs}
    if not candidates or len(destinations) != len(outputs) or destinations & inputs:
        raise ValueError("supply at least one library and distinct input and output files")
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        archives, libraries = [], []
        for i, (archive, proof) in enumerate(candidates):
            staged = Path(copyfile(archive, folder / f"candidate-{i}.zip"))
            if proof is None:
                with ZipFile(staged) as saved:
                    libraries.append(json.loads(saved.read("sequence.json")))
            else:
                libraries.append(read_candidate(staged, proof))
            archives.append(staged)
        if bell_bound_ns is None:
            bell_bound_ns = libraries[0].get("bellBoundNs")
            if any(lib.get("bellBoundNs") != bell_bound_ns for lib in libraries):
                raise ValueError("set a common Bell service bound to reprice these designs")
        if type(bell_bound_ns) is not int or bell_bound_ns < 0:
            raise ValueError("hardware comparison needs a nonnegative Bell service bound")
        width, gates = source_gates(source)
        full_basis = all(proof is not None and lib.get("basisWidth", -1) >= width
                         and "rows" in lib.get("languageCertificate", {})
                         for (_, proof), lib in zip(candidates, libraries, strict=True))
        specialize = (circuit_specific or not full_basis
                      or any(g["name"] not in {"H", "T", "T_DAG", "CX"} for g in gates))
        if specialize:
            packet = {"format": "qccd.product-portfolio.v1", "source": source, "bellBoundNs": bell_bound_ns,
                      "libraries": [circuit_library(source, lib) for lib in libraries]}
        else:
            packet = {"format": "qccd.library-codesign.v1", "source": source, "bellBoundNs": bell_bound_ns,
                      "libraries": [dict(lib, bellBoundNs=bell_bound_ns) for lib in libraries]}
        if heat_proofs is not None:
            packet["thermalLibraries"] = [read_heat(p) for p in heat_proofs]
        answer = verify_portfolio(packet)
        chosen = answer["selected"]
        # The winner is regenerated by compile_sequence. Reinstall each alternative as well,
        # so the costs compared by Lean belong to the actual supplied native programs.
        for i, archive in enumerate(archives):
            if i == chosen:
                continue
            with ZipFile(archive) as z:
                request = json.loads(z.read("sequence.json"))
                signed = controller_archives(z, request)
                if "machine.json" in z.namelist():
                    check_library_machine(request, json.loads(z.read("machine.json")))
            _, _, blocks = installed_blocks(request, signed)
            arms = [rows for _, rows in blocks]
            if run_bytes(native_cases(arms)) != run_bytes(request["banks"]):
                raise ValueError("competing native archive differs from its regenerated controllers")
            if heat_proofs is not None:
                bind_calibration(packet["thermalLibraries"][i], sequence_heat_input(arms, []))
        proof = folder / "portfolio.zip"
        write_bundle(proof, run_bytes(packet), answer)
        if chosen is None:
            _export_files([(p, proof) for p in outputs])
            return {"status": "unavailable", "comparison": answer}
        row = answer["programs"][chosen]
        route = selected_route(source, libraries[chosen], row)
        staged = folder / "program.zip"
        arms = [] if heat_proofs is not None else None
        program = _compile_sequence(source, [], staged, None, library=archives[chosen],
                                    bell_bound_ns=bell_bound_ns, routed_program=route, thermal_banks_out=arms)
        if arms is not None:
            bind_calibration(packet["thermalLibraries"][chosen], sequence_heat_input(arms, []))
        with ZipFile(staged) as z:
            request = json.loads(z.read("sequence.json"))
        bind_choice(packet, answer, request, program)
        with ZipFile(archives[chosen]) as original:
            machine = (json.loads(original.read("machine.json")) if "machine.json" in original.namelist()
                       else libraries[chosen]["banks"][0][0]["circuit"]["machine"])
        machine_proof = attach_library_machine(staged, request, machine)
        with ZipFile(staged, "a") as compiled:
            compiled.write(proof, "library-choice.zip")
        files = [(target, staged)]
        if proof_out is not None:
            files.append((proof_out, proof))
        _export_files(files)
    return {"selectedArchive": candidates[chosen][0].name, "comparison": answer, "program": program,
            "libraryMachine": machine_proof}
