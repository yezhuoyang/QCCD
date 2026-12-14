"""Synthesize and independently check a complete native comparison at a fixed lane budget."""
import json
from itertools import islice
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from .admission import CONTROLLER_PORTFOLIO, FACTORY_BUDGET, FACTORY_PORTFOLIO, certify, run_bytes, verification_session
from .circuit import check_source_lowering, compile_circuit
from .native_codesign import _export_files, codesign, check_codesign, same_portfolio
from .native_sequence import check_original_source


def _rows(n, width):
    """Visit restricted growth strings of exactly this width in lexicographic order."""
    if n == width:
        yield list(range(n))
        return
    if width == 1:
        yield [0] * n
        return
    row = [0] * (n - width + 1) + list(range(1, width))
    while True:
        yield row.copy()
        opened = [0]
        for lane in row:
            opened.append(max(opened[-1], lane + 1))
        for i in reversed(range(1, n)):
            if row[i] + 1 < min(width, opened[i] + 1):
                row[i] += 1
                used = max(opened[i], row[i] + 1)
                # Fill the suffix with the earliest choices that still open every required lane.
                row[i + 1:] = [0] * (n - i - 1 - (width - used)) + list(range(used, width))
                break
        else:
            return


def lane_wirings(slots, budget):
    if type(budget) is not int or budget < 0:
        raise ValueError("the installed lane budget must be a nonnegative integer")
    if not isinstance(slots, list) or not slots or any(type(n) is not int or n < 0 for n in slots):
        raise ValueError("provide an output slot count for every module")

    minimum, maximum = [0] * (len(slots) + 1), [0] * (len(slots) + 1)
    for index in reversed(range(len(slots))):
        minimum[index] = minimum[index + 1] + int(slots[index] > 0)
        maximum[index] = maximum[index + 1] + slots[index]

    def choices(index, remaining):
        n = slots[index]
        lower = max(int(n > 0), remaining - maximum[index + 1])
        upper = min(n, remaining - minimum[index + 1])
        for width in range(lower, upper + 1):
            for row in _rows(n, width):
                yield row, remaining - width

    prefix, stack = [], [choices(0, budget)]
    while stack:
        option = next(stack[-1], None)
        if option is None:
            stack.pop()
            if prefix:
                prefix.pop()
            continue
        row, remaining = option
        if len(stack) == len(slots):
            yield [r.copy() for r in (*prefix, row)]
        else:
            prefix.append(row)
            stack.append(choices(len(stack), remaining))


def family(template, budget, limit=None):
    if not isinstance(template, dict):
        raise ValueError("the factory template must be a machine description")
    capacity, slots = template.get("capacity"), template.get("slots")
    if not isinstance(capacity, list) or not isinstance(slots, list) or len(capacity) != len(slots):
        raise ValueError("module capacity and port counts must have the same length")
    wires = lane_wirings(slots, budget)
    if limit is not None:
        if type(limit) is not int or limit < 1:
            raise ValueError("the wiring candidate limit must be positive")
        wires = islice(wires, limit + 1)
    machines = [dict(template, factoryLanes=lanes) for lanes in wires]
    if limit is not None and len(machines) > limit:
        raise ValueError(f"more than {limit} wiring candidates; increase the limit for a complete comparison")
    proof = certify(dict(template=template, budget=budget, machines=machines), checker=FACTORY_BUDGET)
    if proof["candidates"] != len(machines):
        raise ValueError("Lean and the hardware generator disagree on the size of the family")
    return machines, proof


def _machine_files(folder, machines):
    files = []
    for i, machine in enumerate(machines):
        path = folder / f"wiring-{i}.json"
        path.write_bytes(run_bytes(machine))
        files.append(path)
    return files


def bind_runs(request, runs):
    """Bind a verified timing comparison to all wirings of the original installed hardware."""
    template, budget = request["template"], request["budget"]
    machines, proof = family(template, budget, limit=len(runs))
    if len(machines) != len(runs):
        raise ValueError("timing candidates differ from the complete factory wiring family")
    for i, (machine, run) in enumerate(zip(machines, runs, strict=True)):
        installed = run_bytes(run["machine"])
        if run_bytes(machine) != installed:
            source = run.get("routing", {}).get("source", run["source"])
            compiled = compile_circuit(source, machine, seed=run["seed"])
            if run_bytes(compiled["machine"]) != installed:
                raise ValueError(f"native timing candidate {i} uses a different machine or factory wiring")
    return dict(template=template, budget=budget, proof=proof)


def _result(native, proof, machines, source, request, bound):
    if native is None:
        check_source_lowering(source)
        packet = dict(request, source=source, bellBoundNs=bound, inputs=[], minimizeRelayPairs=False)
        selection = certify(packet, checker=FACTORY_PORTFOLIO)
        return dict(status="infeasible-budget", selectedInput=None, worstNs=None, factoryBudget=proof,
                    factorySelection=selection, controllerPortfolio=certify(packet, checker=CONTROLLER_PORTFOLIO))
    best = native["selectedInput"]
    lanes = None if best is None else machines[best]["factoryLanes"]
    if native["factorySelection"]["selectedFactoryLanes"] != lanes:
        raise ValueError("compiled winner differs from the wiring selected in Lean")
    return dict(native, factoryBudget=proof, selectedFactoryLanes=lanes)


@verification_session()
def compile_budget(source, template_path, budget, target, *, candidate_limit=None, **options):
    template_path, target = Path(template_path), Path(target)
    if target.resolve() == template_path.resolve():
        raise ValueError("use a separate output for the hardware comparison")
    bound = options.get("bell_bound_ns")
    if type(bound) is not int or bound < 0:
        raise ValueError("supply a nonnegative Bell service bound")
    template = json.loads(template_path.read_bytes())
    machines, proof = family(template, budget, candidate_limit)
    request = dict(template=template, budget=budget)
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as tmp:
        folder = Path(tmp)
        comparison = folder / "native.zip"
        native = None
        if machines:
            native = codesign(source, _machine_files(folder, machines), comparison, machines=True,
                              factory_request=request, **options)
        result = _result(native, proof, machines, source, request, bound)
        stage = folder / "portfolio.zip"
        with ZipFile(stage, "w", ZIP_DEFLATED) as archive:
            archive.writestr("input.qasm", source)
            archive.writestr("template.json", run_bytes(template))
            archive.writestr("factory-budget.json", run_bytes(dict(lanes=budget, bellBoundNs=bound)))
            archive.writestr("selection.json", run_bytes(result))
            if machines:
                archive.write(comparison, "native.zip")
        stage.replace(target)
    return result


@verification_session()
def check_budget(path, selected_out=None, *, templates=None, expected_budget=None, source_file=None,
                 portfolio_proof=None):
    path = Path(path)
    originals = [] if templates is None else list(map(Path, templates))
    protected = {Path(p).resolve() for p in (path, *originals, source_file) if p is not None}
    if selected_out is not None and Path(selected_out).resolve() in protected:
        raise ValueError("use a separate output for the selected machine")
    if selected_out is not None:
        protected.add(Path(selected_out).resolve())
    if portfolio_proof is not None and Path(portfolio_proof).resolve() in protected:
        raise ValueError("use a separate output for the portfolio proof")
    with ZipFile(path) as archive, TemporaryDirectory() as tmp:
        folder = Path(tmp)
        source = archive.read("input.qasm").decode("utf-8")
        check_original_source(source, source_file)
        template = json.loads(archive.read("template.json"))
        if templates is not None:
            if len(originals) != 1 or run_bytes(json.loads(originals[0].read_bytes())) != run_bytes(template):
                raise ValueError("factory template differs from the supplied machine")
        request = json.loads(archive.read("factory-budget.json"))
        budget, bound = request["lanes"], request["bellBoundNs"]
        if type(bound) is not int or bound < 0 or (expected_budget is not None and budget != expected_budget):
            raise ValueError("unexpected lane budget or invalid Bell service bound")
        machines, proof = family(template, budget)
        family_request = dict(template=template, budget=budget)
        names = ["input.qasm", "template.json", "factory-budget.json", "selection.json"]
        native = None
        legacy = True
        legacy_controller = False
        selection_format = None
        if machines:
            names.append("native.zip")
            comparison = folder / "native.zip"
            comparison.write_bytes(archive.read("native.zip"))
            with ZipFile(comparison) as inner:
                if inner.read("input.qasm").decode("utf-8") != source:
                    raise ValueError("native wiring comparison belongs to a different source circuit")
                manifest = json.loads(inner.read("inputs.json"))
                legacy = "factoryBudget" not in manifest
                legacy_controller = manifest.get("selectionFormat", 1) == 1
                selection_format = manifest.get("selectionFormat", 1)
            native = check_codesign(comparison, folder / "selected.zip" if selected_out else None,
                                    machines=_machine_files(folder, machines), factory_request=family_request,
                                    portfolio_proof=folder / "proof.zip" if portfolio_proof is not None else None)
            if native["bellBoundNs"] != bound:
                raise ValueError("native wiring comparison uses a different Bell service bound")
        if sorted(names) != sorted(archive.namelist()):
            raise ValueError("unexpected or missing factory portfolio members")
        result = _result(native, proof, machines, source, family_request, bound)
        saved = json.loads(archive.read("selection.json"))
        expected = dict(result)
        if (selection_format is None and "controllerPortfolio" not in saved
                or selection_format is not None and selection_format < 4):
            expected.pop("controllerPortfolio")
        if legacy and "factorySelection" not in saved:
            expected.pop("factorySelection")
        if legacy_controller:
            expected.pop("selectedController", None)
        if not same_portfolio(saved, expected):
            raise ValueError("factory wiring selection differs from fresh verification")
        outputs = []
        if selected_out is not None:
            if result["selectedInput"] is None:
                raise ValueError("no feasible factory wiring to export")
            outputs.append((selected_out, folder / "selected.zip"))
        if portfolio_proof is not None:
            if not machines:
                from .controller_bundle import write_bundle

                packet = dict(family_request, source=source, bellBoundNs=bound, inputs=[], minimizeRelayPairs=False)
                write_bundle(folder / "proof.zip", run_bytes(packet), result["controllerPortfolio"])
            outputs.append((portfolio_proof, folder / "proof.zip"))
        _export_files(outputs)
        return result
