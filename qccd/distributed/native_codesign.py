"""Choose a bounded native schedule across alternative machines and replay the comparison."""
from contextlib import ExitStack
import hashlib
import json
from os.path import samestat
from pathlib import Path
from shutil import copy2, copyfile
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from .admission import (CODESIGN_SUBMISSION, CONTROLLER_PORTFOLIO, DIRECT_SUBMISSION, FACTORY_PORTFOLIO, NATIVE_CODESIGN,
                        NATIVE_RAIL_SUBMISSION, NATIVE_SEAT_SUBMISSION, PLACED_SUBMISSION, RAIL_SEAT_SUBMISSION,
                        SELECTED_CONTROLLER,
                        certify, receipt_matches, run_bytes, verification_session)
from .circuit import source_gates
from .endpoints import layouts
from .native_sequence import check_original_source, check_sequence, logical_source
from .native_rails import rail_cut
from .native_seats import seat_cut
from .optical_cut import (DIRECT_FORMAT, RAIL_FORMAT, RAIL_SEAT_FORMAT, SEAT_FORMAT, OpticalPlacementError,
                          check_direct, check_regions, verify_cut)
from .sequence_synthesis import searches_relay_homes, synthesize_sequence


CONTROLLER_WITNESS = "selected-controller.json"
PORTFOLIO_WITNESS = "controller-portfolio.json"


def _export_files(outputs):
    """Stage verified outputs next to their destinations before replacing existing files."""
    with ExitStack() as scratch:
        staged = []
        for target, source in outputs:
            target = Path(target)
            if target.is_dir():
                raise IsADirectoryError(str(target))
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = Path(scratch.enter_context(TemporaryDirectory(dir=target.parent)))
            copyfile(source, tmp / "new")
            # Only earlier replacements need rolling back if a later one fails.
            backup = None
            if len(staged) + 1 < len(outputs) and (target.exists() or target.is_symlink()):
                backup = tmp / "previous"
                copy2(target, backup, follow_symlinks=False)
            staged.append((target, tmp / "new", backup))
        installed = []
        try:
            for target, new, backup in staged:
                identity = new.stat()
                new.replace(target)
                installed.append((target, backup, identity))
        except OSError:
            for target, backup, identity in reversed(installed):
                try:
                    current = target.lstat()
                except FileNotFoundError:
                    continue
                if not samestat(current, identity) or current.st_mtime_ns != identity.st_mtime_ns:
                    continue
                if backup is None:
                    target.unlink()
                else:
                    backup.replace(target)
            raise


def same_portfolio(saved, fresh):
    previous = dict(saved)
    for field, checker in (("selectedController", SELECTED_CONTROLLER), ("controllerPortfolio", CONTROLLER_PORTFOLIO)):
        old, new = saved.get(field), fresh.get(field)
        if (isinstance(old, dict) and isinstance(new, dict) and "checker_sha256" in new
                and old.get("checker_sha256") != new["checker_sha256"] and receipt_matches(old, new, checker)):
            previous[field] = dict(old, checker_sha256=new["checker_sha256"])
    return run_bytes(previous) == run_bytes(fresh)


def _candidate(path, name, receipt, *, machine=None, submission=False):
    from .native_sequence import check_gate_listings
    with ZipFile(path) as archive:
        request = json.loads(archive.read("sequence.json"))
        check_gate_listings(archive, request)
        placement = request.get("synthesis", {}).get("relayPlacement")
        original = "input-machine.json" if placement is not None else "machine.json"
        if machine is not None:
            if original not in archive.namelist() or archive.read(original) != run_bytes(machine):
                raise ValueError("compiled schedule belongs to a different input machine")
    if submission and searches_relay_homes(machine):
        from .circuit_clock import relay_record

        if (placement is None or relay_record(placement)[0]["routing"].get("placement", {}).get("objective") != "bell-pairs"
                or receipt.get("relayConsumption", {}).get("scheduledPairs") != receipt["remoteCalls"]):
            raise ValueError("the submitted Bell-pair placement search needs a verified native relay run")
    if receipt["optimizerTheorem"] not in {
        "QCCD.Distributed.NativeSequence.optimal_worst_case",
        "QCCD.Distributed.NativeSequence.optimal_spliced_worst_case",
    }:
        raise ValueError(f"{name} needs an explicit Bell service bound")
    installed = request["banks"][0][0]["circuit"]["machine"]
    witness = dict(name=name, source=logical_source(request), machine=installed, bellBoundNs=request["bellBoundNs"],
                   clocks=[[arm["clock"] for arm in bank] for bank in request["banks"]],
                   order=request["order"], worstBlockSumNs=receipt["worstBlockSumNs"],
                   archiveSha256=hashlib.sha256(path.read_bytes()).hexdigest())
    if submission:
        witness["declaredMachine"] = machine
    row = dict(name=name, archiveSha256=witness["archiveSha256"], modules=len(installed["capacity"]),
               blocks=receipt["blocks"], signedBranches=receipt["signedBranches"],
               remoteCalls=receipt["remoteCalls"], worstNs=receipt["worstBlockSumNs"])
    return witness, row


def _comparison(source, candidates, bound):
    witnesses, rows = zip(*candidates, strict=True)
    if bound is None:
        bound = witnesses[0]["bellBoundNs"]
    if any(w["bellBoundNs"] != bound for w in witnesses):
        raise ValueError("compare designs at the same Bell service bound")
    proof = certify(dict(source=source, designs=list(witnesses), bellBoundNs=bound), checker=NATIVE_CODESIGN)
    return dict(designs=list(rows), selected=proof["selected"], worstNs=proof["worstNs"], proof=proof)


def _selected_controller(packet, report, folder, selected_input):
    index = report["selected"]
    with ZipFile(Path(folder) / f"{index}.zip") as archive:
        program = json.loads(archive.read("sequence.json"))
    witness = dict(packet, program=program)
    winner = certify(witness, checker=SELECTED_CONTROLLER)
    if (winner["selectedInput"] != selected_input or winner["worstNs"] != report["worstNs"]
            or winner["signedBranches"] != report["designs"][index]["signedBranches"]):
        raise ValueError("exported native controller differs from the verified hardware winner")
    (Path(folder) / CONTROLLER_WITNESS).write_bytes(run_bytes(witness))
    return winner


def _with_programs(packet, archives):
    cases = []
    index = 0
    for entry in packet["inputs"]:
        row = dict(entry)
        if "schedule" in entry:
            if index >= len(archives):
                raise ValueError("ranked schedule has no native archive")
            with ZipFile(archives[index]) as archive:
                row["program"] = json.loads(archive.read("sequence.json"))
            index += 1
        cases.append(row)
    if index != len(archives):
        raise ValueError("native archive has no ranked input")
    return dict(packet, inputs=cases)


def _controller_portfolio(packet, report, folder):
    paths = [Path(folder) / f"{i}.zip" for i in range(len(report["designs"]))]
    witness = _with_programs(packet, paths)
    proof = certify(witness, checker=CONTROLLER_PORTFOLIO)
    expected = [r["signedBranches"] for r in report["designs"]]
    if ([c["signedBranches"] for c in proof["controllers"] if c is not None] != expected
            or [c["installedArms"] if c else None for c in proof["controllers"]] !=
            [sum(map(len, r["program"]["banks"])) if "program" in r else None for r in witness["inputs"]]
            or proof["costs"] != [entry.get("schedule", {}).get("worstBlockSumNs") for entry in packet["inputs"]]
            or proof["selectedInput"] != report.get("selectedInput", report.get("selected"))
            or proof["worstNs"] != report["worstNs"]):
        raise ValueError("complete native portfolio differs from the ranked input designs")
    (Path(folder) / PORTFOLIO_WITNESS).write_bytes(run_bytes(witness))
    return proof


def _compiled_request(source, candidates):
    width, _ = source_gates(source)
    cases = []
    for schedule, _ in candidates:
        installed = schedule["machine"]
        # Relay archives can also carry work wires in the installed address table.
        # Keep the original data addresses fixed. The checker compares the full
        # installed machine, including every remaining address, to every native arm.
        requested = schedule.get("declaredMachine", dict(installed, homes=installed["homes"][:width]))
        cases.append(dict(machine=requested, schedule=dict(schedule, declaredMachine=requested)))
    return dict(source=source, inputs=cases, bellBoundNs=candidates[0][0]["bellBoundNs"],
                minimizeRelayPairs=False)


def prove_compiled_controllers(source, paths, output, *, machine=None, minimize_relay_pairs=False):
    """Bind every native program to the original circuit and installed machine in one Lean bundle."""
    from .controller_bundle import write_bundle

    paths = list(map(Path, paths))
    if not paths or Path(output).resolve() in {p.resolve() for p in paths}:
        raise ValueError("supply native controllers and a separate proof destination")
    candidates = []
    for path in paths:
        with ZipFile(path) as archive:
            original = archive.read("input.qasm").decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
            receipt = json.loads(archive.read("receipt.json"))
        candidate = _candidate(path, path.name, receipt, machine=machine, submission=machine is not None)
        program_source = candidate[0]["source"].replace("\r\n", "\n").replace("\r", "\n")
        if original != program_source:
            raise ValueError(f"the original source in {path.name} differs from its pulse program")
        candidates.append(candidate)
    packet = _compiled_request(source, candidates)
    packet["minimizeRelayPairs"] = minimize_relay_pairs
    witness = _with_programs(packet, paths)
    proof = certify(witness, checker=CONTROLLER_PORTFOLIO)
    write_bundle(output, run_bytes(witness), proof)
    return proof


def _compiled_report(source, candidates, bound, folder):
    report = _comparison(source, candidates, bound)
    packet = _compiled_request(source, candidates)
    report["selectedController"] = _selected_controller(packet, report, folder, report["selected"])
    report["controllerPortfolio"] = _controller_portfolio(packet, report, folder)
    report["selectionFormat"] = 4
    return report


def _proposal(machine, search):
    if not search:
        return machine
    free = dict(machine, routing="bridge", relayPlacementObjective="bell-pairs")
    free.pop("homes", None)
    return free


def _classify(source, submission):
    """Exclude a machine only after checking its original links, routing mode and homes."""
    bound = submission["bellBoundNs"]
    if type(bound) is not int or bound < 0 or not submission["machines"]:
        raise ValueError("a machine comparison requires candidates and a nonnegative Bell service bound")
    return classify_machines(source, submission["machines"], submission.get("minimizeRelayPairs", False))


def classify_machines(source, machines, minimize_relay_pairs=False):
    """Keep every proposed machine unless a source-bound cut passes its Lean checker."""
    width, gates = source_gates(source)
    inputs, compiled = [], []
    for i, entry in enumerate(machines):
        machine = _proposal(entry["machine"], minimize_relay_pairs)
        name = entry["name"]
        try:
            fixed = "homes" in machine
            check_regions(source, machine, width, gates, fixed=fixed)
            check_direct(source, machine, width, gates, fixed=fixed)
            seat_cut(source, machine, width, gates)
            rail_cut(source, machine, width, gates)
        except OpticalPlacementError as exc:
            layouts(machine)
            proof = verify_cut(exc.witness)
            if proof["status"] != "infeasible":
                raise ValueError("missing optical infeasibility proof")
            cut = {k: v for k, v in exc.witness.items() if k not in ("source", "machine")}
            inputs.append(dict(name=name, cut=cut, certificate=proof))
        else:
            inputs.append(dict(name=name, design=len(compiled)))
            compiled.append(i)
    return inputs, compiled


def _machine_report(source, candidates, submission, inputs, compiled, folder, *, rank_factory=True):
    bound = submission["bellBoundNs"]
    cases = []
    for entry, outcome in zip(submission["machines"], inputs, strict=True):
        machine = entry["machine"]
        if "design" in outcome:
            native, _ = candidates[outcome["design"]]
            cases.append(dict(machine=machine, schedule=native))
        else:
            cases.append(dict(machine=machine, cut=outcome["cut"]))
    checker = (DIRECT_SUBMISSION if any(case.get("cut", {}).get("format") == DIRECT_FORMAT for case in cases)
               else CODESIGN_SUBMISSION)
    packet = dict(source=source, bellBoundNs=bound, inputs=cases)
    search = submission.get("minimizeRelayPairs", False)
    if any(case.get("cut", {}).get("format") == RAIL_SEAT_FORMAT for case in cases):
        checker = RAIL_SEAT_SUBMISSION
        packet["minimizeRelayPairs"] = search
    elif any(case.get("cut", {}).get("format") == RAIL_FORMAT for case in cases):
        checker = NATIVE_RAIL_SUBMISSION
        packet["minimizeRelayPairs"] = search
    elif any(case.get("cut", {}).get("format") == SEAT_FORMAT for case in cases):
        checker = NATIVE_SEAT_SUBMISSION
        packet["minimizeRelayPairs"] = search
    elif search or any("schedule" in case and searches_relay_homes(case["machine"]) for case in cases):
        checker = PLACED_SUBMISSION
        packet["minimizeRelayPairs"] = search
    coverage = certify(packet, checker=checker)
    if checker in (PLACED_SUBMISSION, NATIVE_SEAT_SUBMISSION, NATIVE_RAIL_SUBMISSION, RAIL_SEAT_SUBMISSION):
        pairs = [candidates[row["design"]][1]["remoteCalls"] if "design" in row else None for row in inputs]
        if coverage["bellPairs"] != pairs:
            raise ValueError("hardware comparison and native controller disagree on Bell demand")
    result = (_comparison(source, candidates, bound) if candidates else
              dict(designs=[], selected=None, worstNs=None))
    selected = compiled[result["selected"]] if candidates else None
    if coverage["selectedInput"] != selected or coverage["worstNs"] != result["worstNs"]:
        raise ValueError("hardware selection disagrees with the checked original input order")
    report = dict(result, status="selected" if candidates else "infeasible", inputs=inputs, selectedInput=selected,
                  bellBoundNs=bound, coverage=coverage)
    if "factoryBudget" in submission:
        request = submission["factoryBudget"]
        selection = certify(dict(packet, template=request["template"], budget=request["budget"],
                                 minimizeRelayPairs=search), checker=FACTORY_PORTFOLIO)
        if (selection["costs"] != coverage["costs"] or selection["selectedInput"] != selected
                or selection["worstNs"] != report["worstNs"]):
            raise ValueError("factory portfolio differs from the verified native costs")
        report["factorySelection"] = selection
    winner_request = dict(packet, minimizeRelayPairs=search)
    if rank_factory and "factoryBudget" in submission:
        winner_request.update(submission["factoryBudget"])
    if selected is not None:
        report["selectedController"] = _selected_controller(winner_request, result, folder, selected)
    report["controllerPortfolio"] = _controller_portfolio(
        dict(winner_request, **submission.get("factoryBudget", {})), report, folder)
    return report


@verification_session()
def codesign(source, paths, target, *, machines=False, bell_bound_ns=None, limit=64, seed=2,
             repeat_unit=False, shuttle_search=None, minimize_relay_pairs=False, factory_request=None,
             all_windows=False, pre_herald=False, portfolio_proof=None):
    """Compile machine descriptions or compare existing compiled circuit archives."""
    paths, target = list(map(Path, paths)), Path(target)
    if not paths:
        raise ValueError("supply at least one design")
    if target.resolve() in {path.resolve() for path in paths}:
        raise ValueError("use a separate output archive for the hardware comparison")
    if portfolio_proof is not None and Path(portfolio_proof).resolve() in {p.resolve() for p in [target, *paths]}:
        raise ValueError("use a separate destination for the portfolio proof")
    if machines and bell_bound_ns is None:
        raise ValueError("supply a common Bell service bound for machine synthesis")
    if pre_herald and not machines:
        raise ValueError("--pre-herald requires machine synthesis")
    if repeat_unit and all_windows:
        raise ValueError("choose either all source windows or a fixed repeating unit")
    if machines and (type(limit) is not int or limit < 1 or shuttle_search not in (None, "all", "repair")):
        raise ValueError("machine synthesis needs a positive block limit and a supported shuttle search")
    if not machines and (all_windows or repeat_unit or shuttle_search is not None or minimize_relay_pairs or factory_request is not None):
        raise ValueError("placement, source-window and shuttle search options require machine synthesis")
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as folder:
        tmp = Path(folder)
        if machines:
            submission = dict(bellBoundNs=bell_bound_ns, machines=[
                dict(name=p.name, machine=json.loads(p.read_bytes())) for p in paths])
            if minimize_relay_pairs:
                submission["minimizeRelayPairs"] = True
            if factory_request is not None:
                submission["factoryBudget"] = factory_request
            inputs, compiled = _classify(source, submission)
        else:
            compiled = range(len(paths))
        candidates = []
        native_cache = {}
        for index, i in enumerate(compiled):
            path = paths[i]
            native = tmp / f"{index}.zip"
            machine = _proposal(submission["machines"][i]["machine"], minimize_relay_pairs) if machines else None
            try:
                if machines:
                    receipt = synthesize_sequence(source, machine, native, limit,
                                                  seed=seed, bell_bound_ns=bell_bound_ns, repeat_unit=repeat_unit,
                                                  shuttle_search="all" if shuttle_search is None else shuttle_search,
                                                  native_cache=native_cache, all_windows=all_windows, pre_herald=pre_herald)
                else:
                    copyfile(path, native)
                    receipt = check_sequence(native)
                candidates.append(_candidate(native, path.name, receipt, machine=machine, submission=machines))
            except ValueError as exc:
                raise ValueError(f"design {i + 1} ({path.name}): {exc}") from exc
        report = (_machine_report(source, candidates, submission, inputs, compiled, tmp) if machines else
                  _compiled_report(source, candidates, bell_bound_ns, tmp))
        staged = tmp / "comparison.zip"
        with ZipFile(staged, "w", ZIP_DEFLATED) as archive:
            archive.writestr("input.qasm", source)
            archive.writestr("selection.json", run_bytes(report))
            if machines:
                archive.writestr("inputs.json", run_bytes(dict(submission, selectionFormat=4,
                                                              machines=[p.name for p in paths])))
                for i, entry in enumerate(submission["machines"]):
                    archive.writestr(f"machines/{i}.json", run_bytes(entry["machine"]))
            for i in range(len(candidates)):
                archive.write(tmp / f"{i}.zip", f"designs/{i}.zip")
            if report["selected"] is not None:
                archive.write(tmp / CONTROLLER_WITNESS, CONTROLLER_WITNESS)
        if portfolio_proof is None:
            staged.replace(target)
        else:
            from .controller_bundle import write_bundle

            bundle = tmp / "proof.zip"
            write_bundle(bundle, (tmp / PORTFOLIO_WITNESS).read_bytes(), report["controllerPortfolio"])
            _export_files([(target, staged), (portfolio_proof, bundle)])
    return report


@verification_session()
def check_codesign(path, selected_out=None, *, machines=None, factory_request=None, source_file=None,
                   portfolio_proof=None):
    """Reconstruct each native controller before recomputing the winner and its optimum."""
    path = Path(path)
    paths = [] if machines is None else list(map(Path, machines))
    protected = {Path(p).resolve() for p in (path, *paths, source_file) if p is not None}
    if selected_out is not None and Path(selected_out).resolve() in protected:
        raise ValueError("use a separate output for the selected machine")
    if selected_out is not None:
        protected.add(Path(selected_out).resolve())
    if portfolio_proof is not None and Path(portfolio_proof).resolve() in protected:
        raise ValueError("use a separate output for the portfolio proof")
    originals = None if machines is None else [json.loads(p.read_bytes()) for p in paths]
    with ZipFile(path) as archive, TemporaryDirectory() as folder:
        source = archive.read("input.qasm").decode("utf-8")
        check_original_source(source, source_file)
        saved = json.loads(archive.read("selection.json"))
        designs = saved["designs"]
        names = ["input.qasm", "selection.json", *(f"designs/{i}.zip" for i in range(len(designs)))]
        submission = None
        verify_extra_family = False
        legacy_selection = False
        selection_format = saved.get("selectionFormat", 1)
        if "inputs.json" in archive.namelist():
            names.append("inputs.json")
            manifest = json.loads(archive.read("inputs.json"))
            selection_format = manifest.get("selectionFormat", 1)
            legacy_selection = selection_format == 1
            labels = manifest["machines"]
            if not isinstance(labels, list) or not all(isinstance(name, str) for name in labels):
                raise ValueError("invalid ordered machine list")
            files = [f"machines/{i}.json" for i in range(len(labels))]
            names.extend(files)
            submission = dict(bellBoundNs=manifest["bellBoundNs"], machines=[
                dict(name=label, machine=json.loads(archive.read(file))) for label, file in zip(labels, files, strict=True)])
            if "factoryBudget" in manifest:
                stored_request = manifest["factoryBudget"]
                if not isinstance(stored_request, dict) or set(stored_request) != {"template", "budget"}:
                    raise ValueError("invalid factory wiring request in the native comparison")
                if factory_request is not None and run_bytes(stored_request) != run_bytes(factory_request):
                    raise ValueError("native comparison belongs to a different factory template or budget")
                submission["factoryBudget"] = stored_request
            elif factory_request is not None:
                # Older machine submissions stored the complete ordered case list without its generating rule.
                submission["factoryBudget"] = factory_request
                verify_extra_family = True
            if "minimizeRelayPairs" in manifest:
                if manifest["minimizeRelayPairs"] is not True:
                    raise ValueError("invalid placement search in the hardware submission")
                submission["minimizeRelayPairs"] = True
            if originals is not None and run_bytes(originals) != run_bytes(
                    [entry["machine"] for entry in submission["machines"]]):
                raise ValueError("submitted machines differ from the supplied designs or their order")
            inputs, compiled = _classify(source, submission)
            if len(compiled) != len(designs):
                raise ValueError("compiled machines differ from the optically admissible input set")
        elif factory_request is not None or not designs or originals is not None and len(originals) != len(designs):
            raise ValueError("compiled design count differs from the hardware comparison")
        if type(selection_format) is not int or selection_format not in (1, 2, 3, 4):
            raise ValueError("unsupported hardware selection format")
        has_witness = selection_format >= 3 and saved["selected"] is not None
        if has_witness:
            names.append(CONTROLLER_WITNESS)
        if sorted(archive.namelist()) != sorted(names):
            raise ValueError("incomplete or unexpected machine archive in the comparison")
        candidates = []
        for i, row in enumerate(designs):
            data = archive.read(f"designs/{i}.zip")
            if hashlib.sha256(data).hexdigest() != row["archiveSha256"]:
                raise ValueError("installed machine differs from its compiled archive")
            native = Path(folder) / f"{i}.zip"
            native.write_bytes(data)
            entry = submission["machines"][compiled[i]] if submission is not None else row
            machine = None
            if submission is not None:
                machine = _proposal(entry["machine"], submission.get("minimizeRelayPairs", False))
            elif originals is not None:
                machine = originals[i]
            candidates.append(_candidate(native, entry["name"], check_sequence(native),
                                         machine=machine, submission=submission is not None))
        fresh = (_machine_report(source, candidates, submission, inputs, compiled, folder,
                                 rank_factory=legacy_selection or not verify_extra_family) if submission is not None else
                 _compiled_report(source, candidates, None, folder))
        expected = dict(fresh)
        if selection_format < 4:
            expected.pop("controllerPortfolio")
        if has_witness and archive.read(CONTROLLER_WITNESS) != (Path(folder) / CONTROLLER_WITNESS).read_bytes():
            raise ValueError("saved selected-controller witness differs from the installed programs")
        if verify_extra_family:
            expected.pop("factorySelection")
        if legacy_selection:
            expected.pop("selectedController", None)
        if submission is None and "selectionFormat" not in saved:
            expected.pop("selectedController")
            expected.pop("selectionFormat")
        elif submission is None:
            expected["selectionFormat"] = selection_format
        if not same_portfolio(saved, expected):
            raise ValueError("hardware choice differs from fresh native verification")
        outputs = []
        if selected_out is not None:
            if fresh["selected"] is None:
                raise ValueError("all submitted designs have certified optical cuts; no schedule to export")
            outputs.append((selected_out, Path(folder) / f"{fresh['selected']}.zip"))
        if portfolio_proof is not None:
            from .controller_bundle import write_bundle

            bundle = Path(folder) / "proof.zip"
            write_bundle(bundle, (Path(folder) / PORTFOLIO_WITNESS).read_bytes(), fresh["controllerPortfolio"])
            outputs.append((portfolio_proof, bundle))
        _export_files(outputs)
    return fresh
