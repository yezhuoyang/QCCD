"""Find the minimum installed Bell-lane count meeting a bounded native runtime."""
import json
from pathlib import Path
from shutil import copyfileobj
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from ..cert.toolchain import find
from .admission import FACTORY_DEADLINE, certify, checker_sources, run_bytes, verification_session
from .controller_bundle import check_deadline_program, deadline_programs, write_bundle
from .factory_budget import _machine_files, family
from .native_codesign import _export_files, codesign
from .native_sequence import check_original_source, check_sequence


FORMAT = "qccd.factory-deadline.v1"


def write_selection(packet, target, programs):
    """Check the budget prefix and package each tier's best playable controller."""
    target = Path(target)
    if target.resolve() in {Path(p).resolve() for p in programs.values()}:
        raise ValueError("use a separate destination for the deadline proof")
    receipt = certify(packet, checker=FACTORY_DEADLINE)
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as tmp:
        folder = Path(tmp)
        proof = folder / "proof.zip"
        write_bundle(proof, run_bytes(packet), receipt)
        with ZipFile(proof, "a", ZIP_DEFLATED) as archive:
            for count, name, row in deadline_programs(packet, receipt):
                program = programs[count]
                check_deadline_program(row, packet["source"], program)
                archive.write(program, name)
        proof.replace(target)
    return receipt


@verification_session()
def compile_deadline(source, template_path, deadline, target, *, candidate_limit=None, **options):
    template_path, target = Path(template_path), Path(target)
    if template_path.resolve() == target.resolve():
        raise ValueError("use an output separate from the factory template")
    bound = options.get("bell_bound_ns")
    if any(type(n) is not int or n < 0 for n in (deadline, bound)):
        raise ValueError("provide a nonnegative completion deadline and Bell service bound")
    template = json.loads(template_path.read_bytes())
    slots = template.get("slots") if isinstance(template, dict) else None
    if not isinstance(slots, list) or not slots or any(type(n) is not int or n < 0 for n in slots):
        raise ValueError("supply an installed port count for every QCCD")
    packet = dict(format=FORMAT, source=source, template=template, deadlineNs=deadline,
                  bellBoundNs=bound, minimizeRelayPairs=options.get("minimize_relay_pairs", False), tiers=[])
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as tmp:
        folder = Path(tmp)
        comparison, proof = folder / "controllers.zip", folder / "portfolio.zip"
        programs = {}
        for count in range(sum(n > 0 for n in slots), sum(slots) + 1):
            machines, _ = family(template, count, limit=candidate_limit)
            result = codesign(source, _machine_files(folder, machines), comparison, machines=True,
                              factory_request=dict(template=template, budget=count), portfolio_proof=proof,
                              **dict(options, pre_herald=True))
            with ZipFile(proof) as archive:
                witness = json.loads(archive.read("witness.json"))
            packet["tiers"].append(witness["inputs"])
            if result["selected"] is not None:
                program = folder / f"lanes-{count}.zip"
                with ZipFile(comparison) as z, z.open(f'designs/{result["selected"]}.zip') as src, program.open("wb") as dst:
                    copyfileobj(src, dst)
                programs[count] = program
            if result["worstNs"] is not None and result["worstNs"] <= deadline:
                break
        return write_selection(packet, target, programs)


@verification_session()
def check_deadline(path, *, expected_deadline=None, expected_bell_bound=None, templates=None, source_file=None,
                   selected_out=None, portfolio_proof=None):
    path = Path(path)
    inputs = [path, *(templates or []), *([source_file] if source_file is not None else [])]
    used = {Path(p).resolve() for p in inputs}
    for p in (selected_out, portfolio_proof):
        if p is not None:
            if Path(p).resolve() in used:
                raise ValueError("use separate files for the deadline proof, source, machine and outputs")
            used.add(Path(p).resolve())
    with ZipFile(path) as archive, TemporaryDirectory() as tmp:
        folder = Path(tmp)
        members = archive.namelist()
        if len(set(members)) != len(members):
            raise ValueError("duplicate deadline archive members")
        data = archive.read("witness.json")
        packet = json.loads(data)
        if packet.get("format") != FORMAT:
            raise ValueError("expected a factory deadline proof")
        if expected_deadline is not None and expected_deadline != packet["deadlineNs"]:
            raise ValueError("factory deadline differs from the requested bound")
        if expected_bell_bound is not None and expected_bell_bound != packet["bellBoundNs"]:
            raise ValueError("factory service time differs from the requested Bell bound")
        if (templates is not None and (len(templates) != 1 or
                run_bytes(json.loads(Path(templates[0]).read_bytes())) != run_bytes(packet["template"]))):
            raise ValueError("deadline template differs from the submitted machine")
        check_original_source(packet["source"], source_file)
        if (archive.read("input.qasm").decode() != packet["source"] or
                run_bytes(json.loads(archive.read("template.json"))) != run_bytes(packet["template"])):
            raise ValueError("downloadable deadline inputs differ from the verified inputs")
        receipt = certify(packet, checker=FACTORY_DEADLINE)
        if run_bytes(receipt) != run_bytes(json.loads(archive.read("receipt.json"))):
            raise ValueError("factory deadline receipt differs from fresh verification")
        sources = checker_sources(FACTORY_DEADLINE, b'"factoryLanes":' in data,
                                  persistent=b'"reservedWorkPorts":' in data)
        tc = find()
        if (data != run_bytes(packet) or
                json.loads(archive.read("modules.json")) != [p.name for p in sources] or
                json.loads(archive.read("qccdcert-files.json")) !=
                [p.relative_to(tc.root).as_posix() for p in tc.source_files()] or
                any(archive.read(f"lean/{p.name}").replace(b"\r\n", b"\n") !=
                    p.read_bytes().replace(b"\r\n", b"\n") for p in sources)):
            raise ValueError("portable deadline proof differs from the verified sources")
        winner = folder / "selected.zip"
        exports = {}
        for _, name, row in deadline_programs(packet, receipt):
            program = folder / name
            program.parent.mkdir(exist_ok=True)
            with archive.open(name) as src, program.open("wb") as dst:
                copyfileobj(src, dst)
            check_deadline_program(row, packet["source"], program)
            exports[name] = program
        if {n for n in members if n.endswith(".zip")} != set(exports):
            raise ValueError("playable downloads differ from the checked budget tiers")
        outputs = []
        if winner.exists():
            checked = check_sequence(winner, source_file=source_file)
            if checked["worstBlockSumNs"] != receipt["worstNs"]:
                raise ValueError("exported controller exceeds or differs from its certified worst-case cost")
            if selected_out is not None:
                outputs.append((selected_out, winner))
        elif selected_out is not None:
            raise ValueError("no controller met the deadline")
        if portfolio_proof is not None:
            # Recreate the portable proof from this checkout's checked sources.
            proof = folder / "portable.zip"
            write_bundle(proof, run_bytes(packet), receipt)
            with ZipFile(proof, "a", ZIP_DEFLATED) as portable:
                for name, program in exports.items():
                    portable.write(program, name)
            outputs.append((portfolio_proof, proof))
        _export_files(outputs)
    return receipt
