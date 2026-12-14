"""Package and independently replay selected-controller and complete-portfolio Lean proofs."""
import argparse
import hashlib
import json
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

CHECKERS = {
    "QCCD.Distributed.OpenPortfolio.minimax": ("OpenPortfolio.lean", "QCCD_OPEN_PORTFOLIO"),
    "QCCD.Distributed.NativeOpenService.installed_bound": ("NativeOpenService.lean", "QCCD_NATIVE_OPEN_SERVICE"),
    "QCCD.Distributed.NativeBlockBudget.excluded": ("NativeBlockBudget.lean", "QCCD_NATIVE_BLOCK_BUDGET"),
    "QCCD.Distributed.NativeBlockMachines.selected": ("NativeBlockMachines.lean", "QCCD_NATIVE_BLOCK_MACHINES"),
    "QCCD.Distributed.NativeBlockMachines.exhausted": ("NativeBlockMachines.lean", "QCCD_NATIVE_BLOCK_MACHINES"),
    "QCCD.Distributed.BlockLimitedMachines.selected": ("BlockLimitedMachines.lean", "QCCD_BLOCK_LIMITED_MACHINES"),
    "QCCD.Distributed.BlockLimitedMachines.exhausted": ("BlockLimitedMachines.lean", "QCCD_BLOCK_LIMITED_MACHINES"),
    "QCCD.Distributed.LocalBlockBudget.cover_iff": ("LocalBlockBudget.lean", "QCCD_LOCAL_BLOCK_BUDGET"),
    "QCCD.Distributed.LocalBlockBudget.free_cut": ("LocalBlockBudget.lean", "QCCD_LOCAL_BLOCK_BUDGET"),
    "QCCD.Distributed.ChannelWirings.selected": ("ChannelWirings.lean", "QCCD_CHANNEL_WIRINGS"),
    "QCCD.Distributed.ChannelWirings.exhausted": ("ChannelWirings.lean", "QCCD_CHANNEL_WIRINGS"),
    "QCCD.Distributed.ChannelWirings.impossible": ("ChannelWirings.lean", "QCCD_CHANNEL_WIRINGS"),
    "QCCD.Distributed.ChannelMachines.selected": ("ChannelMachines.lean", "QCCD_CHANNEL_MACHINES"),
    "QCCD.Distributed.ChannelMachines.exhausted": ("ChannelMachines.lean", "QCCD_CHANNEL_MACHINES"),
    "QCCD.Distributed.ChannelProfile.optimal": ("ChannelProfile.lean", "QCCD_CHANNEL_PROFILE"),
    "QCCD.Distributed.ServiceMargin.Selection.optimal": ("ServiceMargin.lean", "QCCD_SERVICE_MARGIN"),
    "QCCD.Distributed.FactoryDeadline.minimum": ("FactoryDeadline.lean", "QCCD_FACTORY_DEADLINE"),
    "QCCD.Distributed.FactoryDeadline.exhausted": ("FactoryDeadline.lean", "QCCD_FACTORY_DEADLINE"),
    "QCCD.Distributed.RoundResources.combined_bound": ("RoundResources.lean", "QCCD_ROUND_RESOURCES"),
    "QCCD.Distributed.BellDepth.minimum_depth": ("BellDepth.lean", "QCCD_BELL_DEPTH"),
    "QCCD.Distributed.BatchWindows.placed_windows": ("BatchWindows.lean", "QCCD_BATCH_WINDOWS"),
    "QCCD.Distributed.GatePriceCover.optimal_channel": ("GatePriceCover.lean", "QCCD_GATE_PRICE_COVER"),
    "QCCD.Distributed.TraceCover.compiled_channel": ("TraceCover.lean", "QCCD_TRACE_COVER"),
    "QCCD.Distributed.TraceCover.unavailable": ("TraceCover.lean", "QCCD_TRACE_COVER"),
    "QCCD.Distributed.Arbitration.sequence_lower": ("ArbitrationDispatch.lean", "QCCD_ARBITRATION_DISPATCH"),
    "QCCD.Distributed.BlockDispatch.sequence_exact": ("ParallelDispatch.lean", "QCCD_PARALLEL_DISPATCH"),
    "QCCD.Distributed.HeraldClock.issue_exact": ("HeraldPrefetch.lean", "QCCD_HERALD_PREFETCH"),
    "QCCD.Distributed.SelectedController.selected_program": ("SelectedController.lean", "QCCD_SELECTED_CONTROLLER"),
    "QCCD.Distributed.ControllerPortfolio.optimal": ("ControllerPortfolio.lean", "QCCD_CONTROLLER_PORTFOLIO"),
    "QCCD.Distributed.ControllerPortfolio.no_controller": ("ControllerPortfolio.lean", "QCCD_CONTROLLER_PORTFOLIO"),
    "QCCD.Distributed.RegisterFamilies.programs_exact": ("RegisterLibraries.lean", "QCCD_REGISTER_LIBRARIES"),
    "QCCD.Distributed.NativeCoverSearch.search_minimum": ("NativeCoverInput.lean", "QCCD_NATIVE_COVER_INPUT"),
    "QCCD.Distributed.NativeCoverSearch.search_none_iff": ("NativeCoverInput.lean", "QCCD_NATIVE_COVER_INPUT"),
    "QCCD.Distributed.JoinCapacity.maximum_attained": ("JoinCapacity.lean", "QCCD_JOIN_CAPACITY"),
    "QCCD.Distributed.JoinCapacity.unbounded_sources": ("JoinCapacity.lean", "QCCD_JOIN_CAPACITY"),
    "QCCD.Distributed.LibraryLanguage.compile_all_words": ("LibraryLanguage.lean", "QCCD_LIBRARY_LANGUAGE"),
    "QCCD.Distributed.LibraryController.compile_source_channel": ("LibraryController.lean", "QCCD_LIBRARY_CONTROLLER"),
    "QCCD.Distributed.RelayLibrary.compile_logical_channel": ("RelayLibrary.lean", "QCCD_RELAY_LIBRARY"),
    "QCCD.Distributed.RelayLibrary.missing_expansion": ("RelayLibrary.lean", "QCCD_RELAY_LIBRARY"),
    "QCCD.Distributed.LibraryCodesign.choose_correct": ("LibraryCodesign.lean", "QCCD_LIBRARY_CODESIGN"),
    "QCCD.Distributed.LibraryCodesignHeat.selected_heat_safe": ("LibraryCodesignHeat.lean", "QCCD_LIBRARY_CODESIGN_HEAT"),
    "QCCD.Distributed.CircuitPortfolio.selected_channel": ("CircuitPortfolio.lean", "QCCD_CIRCUIT_PORTFOLIO"),
    "QCCD.Distributed.CircuitPortfolio.unavailable_iff": ("CircuitPortfolio.lean", "QCCD_CIRCUIT_PORTFOLIO"),
    "QCCD.Distributed.NativeRelayRoutes.wire_paths_exact": ("NativeRelayRoutes.lean", "QCCD_NATIVE_RELAY_ROUTES"),
    "QCCD.Distributed.ProductPortfolio.issued_channel": ("ProductPortfolio.lean", "QCCD_PRODUCT_PORTFOLIO"),
    "QCCD.Distributed.ProductPortfolio.unavailable_iff": ("ProductPortfolio.lean", "QCCD_PRODUCT_PORTFOLIO"),
    "QCCD.Distributed.LibraryLanguage.missing_word": ("LibraryLanguage.lean", "QCCD_LIBRARY_LANGUAGE"),
    "QCCD.Distributed.SequenceHeat.repeated_heat_safe": ("SequenceHeat.lean", "QCCD_SEQUENCE_HEAT"),
    "QCCD.Distributed.SequenceHeat.library_safe": ("SequenceHeat.lean", "QCCD_SEQUENCE_HEAT"),
}


EXECUTION_MODULES = {
    "NativeBlockMachines.lean": "NativeBlockCoverage.lean",
    "ProductPortfolio.lean": "ProductExecution.lean",
    "TraceCover.lean": "TraceCoverCorrectness.lean",
}


def receipt_checker(receipt):
    if "preHeraldRelay" in receipt:
        return "PlannedRelayRounds.lean", "QCCD_PLANNED_RELAY_ROUNDS"
    if "arbitration" in receipt:
        return CHECKERS[receipt["arbitration"]["lowerTheorem"]]
    if receipt["theorem"].startswith("QCCD.Distributed.ProductPortfolio."):
        return CHECKERS[receipt["theorem"]]
    if receipt.get("routeEnumerationTheorem") == "QCCD.Distributed.NativeRelayRoutes.wire_paths_exact":
        return CHECKERS[receipt["routeEnumerationTheorem"]]
    return CHECKERS[receipt.get("libraryTheorem", receipt["theorem"])]


def logical_source(request):
    return request["source"] if "routedProgram" in request else request.get("sourceOrder", request)["source"]


def issued_source(request):
    return request.get("issuedSource", request.get("routedProgram", request)["source"])


def check_gate_listings(archive, request):
    routed, ordered = "routedProgram" in request, "sourceOrder" in request
    if ("issuedSource" in request) != (routed and ordered):
        raise ValueError("issued relay source requires both routing and gate-order witnesses")
    for name, expected in (("issued.qasm", issued_source(request) if ordered else None),
                           ("routed.qasm", request["routedProgram"]["source"] if routed else None)):
        if (name in archive.namelist()) != (expected is not None):
            raise ValueError(f"archived {name} differs from the declared gate listings")
        if expected is not None and archive.read(name).decode() != expected:
            raise ValueError(f"archived {name} differs from the linked gates")


def check_profile_program(packet, receipt, path):
    check_channel_program(packet, receipt["selectedInput"], path)


def wiring_programs(receipt):
    """Find the fastest generated program for each feasible physical wiring."""
    start = 0
    for machine, row in enumerate(receipt["machines"]):
        count = row["controllerCount"]
        if count:
            i = min(range(start, start + count), key=lambda j: receipt["controllers"][j]["worstNs"])
            yield machine, i, "selected.zip" if i == receipt["selectedInput"] else f"alternatives/{machine}.zip"
        start += count


def check_channel_program(packet, index, path):
    candidate = packet["candidates"][index]
    if hashlib.sha256(Path(path).read_bytes()).hexdigest() != candidate["archiveSha256"]:
        raise ValueError("selected controller archive differs from the channel profile witness")
    with ZipFile(path) as archive:
        program = json.loads(archive.read("sequence.json"))
        if json.dumps(program, sort_keys=True) != json.dumps(candidate["program"], sort_keys=True):
            raise ValueError("selected native instructions differ from the channel profile proof")
        source = archive.read("input.qasm").decode()
        if (source != logical_source(program) or
                source.replace("\r\n", "\n").replace("\r", "\n") != packet["source"]):
            raise ValueError("selected native source differs from the channel profile input")
        check_gate_listings(archive, program)


CHANNEL_FORMATS = ("qccd.channel-profile.v1", "qccd.channel-machines.v1", "qccd.channel-wirings.v1",
                   "qccd.block-limited-machines.v1", "qccd.native-block-machines.v1")


def channel_designs(packet):
    if packet["format"] in ("qccd.channel-machines.v1", "qccd.channel-wirings.v1",
                            "qccd.block-limited-machines.v1", "qccd.native-block-machines.v1"):
        return packet["machines"]
    return packet["candidates"]


def qasm_files(packet):
    if packet.get("format") in ("qccd.open-service.v1", "qccd.open-portfolio.v1"):
        for i, case in enumerate(packet["cases"]):
            run = case["circuit"]
            yield f"designs/{i}/input.qasm", run.get("routing", {}).get("source", run["source"])
        return
    if packet.get("format") in ("qccd.local-block-budget.v1", "qccd.native-block-budget.v1"):
        yield "input.qasm", packet["source"]
        yield "machine.json", json.dumps(packet["machine"], indent=2) + "\n"
        return
    if packet.get("format") in ("qccd.service-margin.v1", *CHANNEL_FORMATS):
        yield "input.qasm", packet["source"]
        if packet["format"] != "qccd.service-margin.v1":
            yield "profile.json", json.dumps(packet["profile"], indent=2) + "\n"
        designs = channel_designs(packet)
        for i, candidate in enumerate(designs):
            yield f"designs/{i}/machine.json", json.dumps(candidate["machine"], indent=2) + "\n"
        return
    if "issuedSource" in packet:
        yield "issued.qasm", packet["issuedSource"]
    if packet.get("format") in ("qccd.round-resources.v1", "qccd.round-resources.v2"):
        yield "machine.json", json.dumps(packet["machine"], indent=2) + "\n"
        yield "input.qasm", packet["originalSource"]
        if "routedProgram" in packet:
            yield "routed-input.qasm", packet["source"]
        if "relayDemand" in packet:
            yield "input-machine.json", json.dumps(packet["inputMachine"], indent=2) + "\n"
            yield "relay-plan.json", json.dumps(packet["relayDemand"]["plan"], indent=2) + "\n"
        return
    if packet.get("format") in ("qccd.library-codesign.v1", "qccd.circuit-portfolio.v1",
                                "qccd.native-route-portfolio.v1", "qccd.product-portfolio.v1"):
        yield "input.qasm", packet["source"]
        for i, library in enumerate(packet["libraries"]):
            prefix = f"libraries/{i}/"
            if "routes" in library:
                for j, rule in enumerate(library["routes"]):
                    yield f"{prefix}fragments/{j}.qasm", rule["routing"]["source"]
                    yield f"{prefix}expansions/{j}.qasm", rule["source"]
            else:
                for name, source in qasm_files(library):
                    yield prefix + name, source
            machine = library["banks"][0][0]["circuit"]["machine"]
            yield prefix + "machine.json", json.dumps(machine, indent=2) + "\n"
        return
    if "fragmentRoutes" in packet:
        yield "input.qasm", packet["sampleRoute"]["routing"]["source"]
        yield "routed-input.qasm", packet["source"]
        for i, route in enumerate(packet["fragmentRoutes"]):
            yield f"alphabet/{i}.qasm", route["routing"]["source"]
            yield f"routed-alphabet/{i}.qasm", route["source"]
    else:
        yield "input.qasm", packet["source"]
        for i, fragment in enumerate(packet.get("alphabet", [])):
            yield f"alphabet/{i}.qasm", fragment


def check_open_service_archive(packet, i, data):
    from io import BytesIO

    if hashlib.sha256(data).hexdigest() != packet["archiveDigests"][i]:
        raise ValueError("native design archive differs from the open-service proof")
    case = packet["cases"][i]
    with ZipFile(BytesIO(data)) as archive:
        run = json.loads(archive.read("source-run.json"))
        native = json.loads(archive.read("native-programs.json"))
    if run != case["circuit"] or native["endpointClock"] != dict(case["clock"], clockModel="device"):
        raise ValueError("native design circuit or issue order differs from the proof")
    targets = native["targets"]
    if set(targets) != {str(ep["hardware"]["module"]) for ep in case["endpoints"]}:
        raise ValueError("native design has a different endpoint register")
    for ep in case["endpoints"]:
        module = ep["hardware"]["module"]
        target = targets[str(module)]
        if ep["hardware"] != dict(target["design"], module=module) or ep["execution"] != target["execution"]:
            raise ValueError("installed QCCD or pulse program differs from the open-service proof")


def write_bundle(target, witness, receipt):
    from ..cert.toolchain import find
    from .admission import SELECTED_CONTROLLER, checker_hash, checker_sources, module_bytes, run_bytes

    toolchain = find()
    if toolchain.fingerprint() != receipt["qccdcert"]:
        raise ValueError("the QCCDCert checkout differs from the verified one")
    checker = SELECTED_CONTROLLER.with_name(receipt_checker(receipt)[0])
    if (hashlib.sha256(witness).hexdigest() != receipt["run_sha256"]
            or checker_hash(checker, witness) != receipt["checker_sha256"]):
        raise ValueError("selection evidence differs from the checked input or Lean sources")
    sources = checker_sources(checker, b'"factoryLanes":' in witness,
                              persistent=b'"reservedWorkPorts":' in witness)
    names = [s.name for s in sources]
    if len(names) != len(set(names)):
        raise ValueError("ambiguous Lean module names in the controller proof")
    target = Path(target)
    packet = json.loads(witness)
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as tmp:
        path = Path(tmp) / "proof.zip"
        with ZipFile(path, "w", ZIP_DEFLATED) as z:
            z.writestr("witness.json", witness)
            z.writestr("receipt.json", run_bytes(receipt))
            for name, source in qasm_files(packet):
                z.writestr(name, source)
            if "fragmentRoutes" in packet:
                z.writestr("machine.json", run_bytes(packet["banks"][0][0]["circuit"]["machine"]))
            if "libraryTheorem" in receipt:
                z.writestr("machine.json", run_bytes(packet["machine"]))
            if "template" in packet:
                z.writestr("template.json", run_bytes(packet["template"]))
            z.writestr("modules.json", json.dumps(names))
            z.writestr("qccdcert-files.json", json.dumps([p.relative_to(toolchain.root).as_posix()
                                                         for p in toolchain.source_files()]))
            z.write(__file__, "replay.py")
            for source in sources:
                z.writestr(f"lean/{source.name}", module_bytes(checker, source))
            if contract := EXECUTION_MODULES.get(checker.name):
                z.write(checker.with_name(contract), f"lean/{contract}")
        path.replace(target)


def deadline_programs(packet, receipt):
    """Locate a minimum-bound native program at each hardware size with a compiled candidate."""
    for inputs, budget in zip(packet["tiers"], receipt["budgets"], strict=True):
        if budget["worstNs"] is None:
            continue
        if budget["lanes"] == receipt["minimumLanes"]:
            index, filename = receipt["selectedInput"], "selected.zip"
        else:
            index = next(i for i, r in enumerate(inputs) if
                         r.get("schedule", {}).get("worstBlockSumNs") == budget["worstNs"])
            filename = f'alternatives/{budget["lanes"]}.zip'
        yield budget["lanes"], filename, inputs[index]


def check_deadline_program(row, source, path):
    """Bind the playable native archive and its pulse table to the checked portfolio row."""
    if hashlib.sha256(path.read_bytes()).hexdigest() != row["schedule"]["archiveSha256"]:
        raise ValueError("downloadable controller differs from the ranked native archive")
    with ZipFile(path) as archive:
        if (json.dumps(json.loads(archive.read("sequence.json")), sort_keys=True) != json.dumps(row["program"], sort_keys=True)
                or archive.read("input.qasm").decode() != source):
            raise ValueError("downloadable controller differs from the verified deadline winner")


def check_channel_inputs(packet, source_file=None, machines=None, profile=None, template=None, lane_budget=None,
                         block_limit=None):
    """Bind a portable receipt to the caller's original source, ordered machine files and profile."""
    placement = packet.get("format") in ("qccd.local-block-budget.v1", "qccd.native-block-budget.v1")
    if not placement and packet.get("format") not in CHANNEL_FORMATS:
        raise ValueError("external channel inputs require a channel comparison bundle")
    if block_limit is not None and (type(block_limit) is not int or packet.get("blockLimit") != block_limit):
        raise ValueError("original block limit differs from the signed arm budget")
    if source_file is not None and Path(source_file).read_text(encoding="utf-8") != packet["source"]:
        raise ValueError("original source differs from the channel comparison")
    def encoded(obj):
        return json.dumps(obj, sort_keys=True, allow_nan=False)
    if template is not None or lane_budget is not None:
        if "template" not in packet:
            raise ValueError("original template and budget require a channel wiring proof")
        if template is not None and encoded(json.loads(Path(template).read_bytes())) != encoded(packet["template"]):
            raise ValueError("original factory template differs from the wiring comparison")
        if lane_budget is not None and (type(lane_budget) is not int or lane_budget != packet["budget"]):
            raise ValueError("original lane budget differs from the wiring comparison")
    if machines is not None:
        entries = [packet] if placement else channel_designs(packet)
        originals = [json.loads(Path(path).read_bytes()) for path in machines]
        if encoded(originals) != encoded([entry["machine"] for entry in entries]):
            raise ValueError("original machines or their order differ from the channel comparison")
    if profile is not None and (placement or encoded(json.loads(Path(profile).read_bytes())) != encoded(packet["profile"])):
        raise ValueError("original channel bounds differ from the channel comparison")


def replay(folder, qccdcert, *, execution_theorem=False, source_file=None, machines=None, profile=None,
           template=None, lane_budget=None, block_limit=None):
    """Run from an extracted bundle with Python, Lake and a built QCCDCert checkout."""
    folder, qccdcert = Path(folder).resolve(), Path(qccdcert).resolve()
    receipt = json.loads((folder / "receipt.json").read_bytes())
    witness = folder / "witness.json"
    if hashlib.sha256(witness.read_bytes()).hexdigest() != receipt["run_sha256"]:
        raise ValueError("witness differs from the selected-controller receipt")
    packet = json.loads(witness.read_bytes())
    if packet.get("format") in ("qccd.open-service.v1", "qccd.open-portfolio.v1"):
        for i in range(len(packet["cases"])):
            check_open_service_archive(packet, i, (folder / f"designs/{i}.zip").read_bytes())
    if any(value is not None for value in (source_file, machines, profile, template, lane_budget, block_limit)):
        check_channel_inputs(packet, source_file, machines, profile, template, lane_budget, block_limit)
    if packet.get("format") in CHANNEL_FORMATS:
        selected = folder / "selected.zip"
        if receipt["selectedInput"] is not None:
            check_profile_program(packet, receipt, selected)
        elif selected.exists():
            raise ValueError("unexpected native program for an all-cut submission")
        if "template" in packet:
            for _, index, filename in wiring_programs(receipt):
                if filename != "selected.zip":
                    check_channel_program(packet, index, folder / filename)
    for name, source in qasm_files(packet):
        if (folder / name).read_text(encoding="utf-8") != source.replace("\r\n", "\n").replace("\r", "\n"):
            raise ValueError(f"original circuit differs from the proof witness in {name}")
    if ("fragmentRoutes" in packet and
            json.loads((folder / "machine.json").read_bytes()) != packet["banks"][0][0]["circuit"]["machine"]):
        raise ValueError("installed machine differs from the relay proof witness")
    if "template" in packet and json.loads((folder / "template.json").read_bytes()) != packet["template"]:
        raise ValueError("factory template differs from the proof witness")
    if "libraryTheorem" in receipt and json.loads((folder / "machine.json").read_bytes()) != packet["machine"]:
        raise ValueError("placed machine differs from the register proof witness")
    checker, variable = receipt_checker(receipt)
    if execution_theorem and checker not in EXECUTION_MODULES and checker != "GatePriceCover.lean":
        raise ValueError("this bundle has no additional general execution theorem")
    names = json.loads((folder / "modules.json").read_bytes())
    if (not names or names[-1] != checker or len(set(names)) != len(names)
            or any(not name.endswith(".lean") or not name[:-5].isidentifier() for name in names)):
        raise ValueError("invalid controller proof module list")
    sources = [folder / "lean" / name for name in names]
    digest = hashlib.sha256(b"\0".join(s.read_bytes().replace(b"\r\n", b"\n") for s in sources)).hexdigest()
    if digest != receipt["checker_sha256"]:
        raise ValueError("distributed Lean sources differ from the selected-controller receipt")
    if (qccdcert / "lean-toolchain").read_text(encoding="utf-8").strip() != receipt["qccdcert"]["lean"]:
        raise ValueError("the QCCDCert checkout uses a different Lean version")
    listed = json.loads((folder / "qccdcert-files.json").read_bytes())
    files = [*qccdcert.glob("QCCD/**/*.lean"), *qccdcert.glob("*Main.lean"),
             qccdcert / "lakefile.toml", qccdcert / "lean-toolchain"]
    if (len(listed) != receipt["qccdcert"]["files"] or len(listed) != len(set(listed))
            or set(listed) != {p.relative_to(qccdcert).as_posix() for p in files}):
        raise ValueError("the QCCDCert source list differs from the verified checkout")
    fingerprint = hashlib.sha256()
    for name in listed:
        fingerprint.update(name.encode() + b"\0")
        fingerprint.update((qccdcert / name).read_bytes().replace(b"\r\n", b"\n") + b"\0")
    if fingerprint.hexdigest()[:16] != receipt["qccdcert"]["sources_sha256"]:
        raise ValueError("the QCCDCert sources differ from the verified checkout")
    with TemporaryDirectory() as tmp:
        env = dict(os.environ, LEAN_PATH=tmp)
        for _, key in CHECKERS.values():
            env.pop(key, None)
        for source in sources[:-1]:
            subprocess.run(["lake", "env", "lean", f"--root={source.parent}", "-o",
                            str(Path(tmp) / (source.stem + ".olean")), str(source)],
                           cwd=qccdcert, env=env, check=True)
        env[variable] = str(witness)
        main = sources[-1]
        output = [f"--root={main.parent}", "-o", str(Path(tmp) / main.with_suffix(".olean").name)] if execution_theorem else []
        checked = subprocess.run(["lake", "env", "lean", *output, str(main)], env=env, cwd=qccdcert,
                                 capture_output=True, text=True, encoding="utf-8", check=False)
        if checked.returncode:
            raise ValueError(checked.stdout + checked.stderr)
        if execution_theorem and checker in EXECUTION_MODULES:
            env.pop(variable)
            proof = folder / "lean" / EXECUTION_MODULES[checker]
            subprocess.run(["lake", "env", "lean", str(proof)], cwd=qccdcert, env=env, check=True)
    report = json.loads(checked.stdout.strip().splitlines()[-1])
    expected = {key: value for key, value in receipt.items() if key not in ("run_sha256", "checker_sha256", "qccdcert")}
    if json.dumps(report, sort_keys=True) != json.dumps(expected, sort_keys=True):
        raise ValueError("Lean returned a different proof result")
    if packet.get("format") == "qccd.factory-deadline.v1":
        if report["minimumLanes"] is None and (folder / "selected.zip").exists():
            raise ValueError("unexpected controller for an unmet deadline")
        for _, name, row in deadline_programs(packet, report):
            check_deadline_program(row, packet["source"], folder / name)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Replay the distributed selection proof directly with Lean")
    parser.add_argument("qccdcert", type=Path, help="path to a built QCCDCert checkout")
    parser.add_argument("--bundle", type=Path, default=Path(__file__).parent, help="extracted proof directory")
    parser.add_argument("--execution-theorem", action="store_true",
                        help="also check the general execution theorem against the rebuilt compiler module")
    parser.add_argument("--source", type=Path, help="compare a channel proof to your original QASM file")
    parser.add_argument("--machines", nargs="+", type=Path, help="original machine JSON files in submitted order")
    parser.add_argument("--profile", type=Path, help="original channel service bounds JSON")
    parser.add_argument("--template", type=Path, help="original factory wiring template")
    parser.add_argument("--lane-budget", type=int, help="original total installed lane count")
    parser.add_argument("--block-limit", type=int, help="original signed arms allowed per block")
    args = parser.parse_args()
    print(json.dumps(replay(args.bundle, args.qccdcert, execution_theorem=args.execution_theorem,
                            source_file=args.source, machines=args.machines, profile=args.profile,
                            template=args.template, lane_budget=args.lane_budget, block_limit=args.block_limit), indent=2))
