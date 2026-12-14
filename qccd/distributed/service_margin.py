"""Certify the maximum uniform Bell service time tolerated by installed controllers."""
import json
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from .admission import SERVICE_MARGIN, certify, run_bytes, verification_session
from .controller_bundle import write_bundle
from .circuit import source_gates
from .native_sequence import check_sequence, clock_at_services, simulate_sequence


def capped_trace(program, cap):
    """Choose the longest signed arm of each used bank and replay it at this service time."""
    choices = {}
    for k in dict.fromkeys(program["order"]):
        longest, index = -1, None
        for i, arm in enumerate(program["banks"][k]):
            clock = arm["clock"]
            services = {n["job"]: cap for n in clock["nodes"] if n["kind"] == "factory"}
            _, finish = clock_at_services(clock, services)
            if finish > longest:
                longest, index = finish, i
        if index is None:
            raise ValueError("empty installed signed bank")
        choices[k] = longest, index
    return (sum(choices[k][0] for k in program["order"]),
            [choices[k][1] for k in program["order"]])


def simulate_boundary(program, receipt, row):
    probes = [(row["probeBellNs"], row["armIndices"], row.get("nextFinishNs", row.get("zeroServiceFinishNs")))]
    if row["status"] == "finite":
        cap = row["maximumBellNs"]
        _, indices = capped_trace(program, cap)
        probes.insert(0, (cap, indices, row["maxFinishNs"]))
    traces = []
    for cap, indices, expected in probes:
        chosen = [(k, i, program["banks"][k][i]) for k, i in zip(program["order"], indices, strict=True)]
        sim, _, _ = simulate_sequence(program, receipt, chosen, None, service_ns=cap)
        if sim["elapsedNs"] != expected or not sim["processFidelity"] >= 1 - 1e-10:
            raise ValueError("boundary simulation differs from the source or certified native clock")
        traces.append(dict(bellServiceNs=cap, armIndices=indices, **sim))
    return traces


def read_native_candidates(source_file, archives, output, machines=None):
    source_file, output = Path(source_file), Path(output)
    paths = list(map(Path, archives))
    machines = None if machines is None else list(map(Path, machines))
    if machines is not None and len(machines) != len(paths):
        raise ValueError("supply one machine per submitted controller, in the same order")
    if not paths or output.resolve() in {p.resolve() for p in [source_file, *paths, *(machines or [])]}:
        raise ValueError("supply native controllers and a separate proof destination")
    source = source_file.read_text(encoding="utf-8")
    width, _ = source_gates(source)
    candidates, receipts = [], []
    for i, path in enumerate(paths):
        digest = sha256(path.read_bytes()).hexdigest()
        receipt = check_sequence(path, source_file=source_file)
        with ZipFile(path) as archive:
            program = json.loads(archive.read("sequence.json"))
        if sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError("controller archive changed during verification")
        installed = program["banks"][0][0]["circuit"]["machine"]
        machine = (dict(installed, homes=installed["homes"][:width]) if machines is None else
                   json.loads(machines[i].read_bytes()))
        candidates.append(dict(machine=machine, program=program, name=path.name, archiveSha256=digest))
        receipts.append(receipt)
    return source, candidates, receipts


@verification_session()
def prove_service_margin(source_file, archives, deadline, output, *, simulate=False, machines=None):
    """Rank native sequences for the same original circuit and export a standalone proof."""
    if type(deadline) is not int or deadline < 0:
        raise ValueError("the completion deadline must be a nonnegative integer")
    output = Path(output)
    source, candidates, receipts = read_native_candidates(source_file, archives, output, machines)
    witness = dict(format="qccd.service-margin.v1", source=source, deadlineNs=deadline, candidates=candidates)
    proof = certify(witness, checker=SERVICE_MARGIN)
    if not simulate:
        write_bundle(output, run_bytes(witness), proof)
        return proof
    simulations = [simulate_boundary(p["program"], receipt, result)
                   for p, receipt, result in zip(candidates, receipts, proof["controllers"], strict=True)]
    output.parent.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=output.parent) as tmp:
        staged = Path(tmp) / "margin.zip"
        write_bundle(staged, run_bytes(witness), proof)
        with ZipFile(staged, "a", ZIP_DEFLATED) as archive:
            archive.writestr("simulations.json", run_bytes(simulations))
        staged.replace(output)
    return dict(proof, simulations=simulations)
