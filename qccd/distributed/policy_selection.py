"""Choose an installed native controller before Bell signs, readouts or durations are observed."""
import hashlib
import json
from io import BytesIO
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

from .admission import (CONTROLLER_CLOCK, NATIVE_CONTROLLER_TRACE, POLICY_COMPARISON, SOURCE_REQUESTS, certify, checker_hash,
                        checker_sources, run_bytes, verification_session)
from .design_selection import (checked_plan, logical_requests, replay_bounds, request_ids, service_intervals,
                               source_request_input, verify_source_requests)
from .local_feedback import native_witness, observed_branch, physical_branch, replay_bank, verify_native_coverage, write_bank


CONTROLLER_MEMBERS = ("bank.json", "logical.json", "native-coverage.json")
EXECUTION_POLICY = dict(format="qccd-controller-policy-v1", scheduleHeat=True)


def native_checker_sources(machine):
    persistent = "reservedWorkPorts" in machine
    lanes = "factoryLanes" in machine
    profile = "persistent" if persistent else "lanes" if lanes else "serial"
    return f"lean/{profile}", checker_sources(NATIVE_CONTROLLER_TRACE, lanes=lanes, persistent=persistent)


def prepare_bank(path, folder, limit):
    archive_bytes = path.read_bytes()
    installed = folder / "controller.zip"
    try:
        with ZipFile(BytesIO(archive_bytes)) as archive:
            names = set(archive.namelist())
            if "bank.json" in names:
                installed.write_bytes(archive_bytes)
                run = json.loads(archive.read("bank.json"))["run"]
            else:
                run = json.loads(archive.read("source-run.json"))
                if 8 ** sum(j["prep"] is not None for j in run["jobs"]) > limit:
                    raise ValueError("native design exceeds the requested feedback branch limit")
                checked_plan(path)
                if path.read_bytes() != archive_bytes:
                    raise ValueError("candidate design changed during verification")
                if "controller.zip" in names:
                    installed.write_bytes(archive.read("controller.zip"))
                else:
                    write_bank(run, installed, limit)
        with ZipFile(installed) as archive:
            bank = json.loads(archive.read("bank.json"))
            if run_bytes(bank["run"]) != run_bytes(run):
                raise ValueError("installed controller belongs to a different machine or source run")
    except BadZipFile as exc:
        raise ValueError(f"{path.name} is not a valid controller or design archive") from exc
    return installed, run, hashlib.sha256(archive_bytes).hexdigest()


def policy_input(run, ids, clocks):
    _, requests = logical_requests(run)
    mapping = {i: ids[key] for i, (key, _) in requests.items()}
    keys = [3*i + k for i in mapping for k in range(3)]
    if len(clocks) != 2 ** len(keys):
        raise ValueError("physical policy does not cover every feedback branch")
    refs, pool, branches = {}, [], []
    for index, row in enumerate(clocks):
        expected = sorted(k for bit, k in enumerate(reversed(keys)) if (index >> bit) & 1)
        if row["trueKeys"] != expected:
            raise ValueError("feedback outcome differs from its native clock row")
        nodes = row["plan"]
        if sorted(n["job"] for n in nodes if n["kind"] == "factory") != sorted(mapping):
            raise ValueError("physical policy has a different set of factory requests")
        plan = [dict(n, job=mapping[n["job"]]) if n["kind"] == "factory" else n for n in nodes]
        encoded = run_bytes(plan)
        if encoded not in refs:
            refs[encoded] = len(pool)
            pool.append(plan)
        branches.append(refs[encoded])
    return dict(jobs=list(mapping.values()), plans=pool, branches=branches)


def branch_plan(policy, picks):
    mask = set(picks)
    idx = 0
    for job in policy["jobs"]:
        for k in range(3):
            idx = 2*idx + (3*job+k in mask)
    return policy["plans"][policy["branches"][idx]]


def clock_binding_input(policy, labels, index, traces, run):
    _, jobs = logical_requests(run)
    return dict(policy=policy, ids=[row["job"] for row in labels], index=index, traces=traces, localJobs=list(jobs))


@verification_session()
def replay_selection_clocks(path, *, factory_budget=None):
    """Check the native schedules, observation registers and selection in a public timing bundle."""
    with ZipFile(path) as archive:
        result = json.loads(archive.read("selection.json"))
        if factory_budget is not None:
            declared = result.get("factoryBudget", {})
            if run_bytes({k: declared.get(k) for k in ("template", "budget")}) != run_bytes(factory_budget):
                raise ValueError("timing comparison differs from the supplied factory template or lane budget")
        request = json.loads(archive.read("comparison-input.json"))
        if (not result["designs"] or request != result["comparisonInput"]
                or len(result["designs"]) != len(request["policies"])
                or result["objective"] not in ("dataReady", "allReturned")
                or result["selected"] not in range(len(result["designs"]))):
            raise ValueError("comparison does not match the reported candidates")
        if any("clockBinding" not in d for d in result["designs"]):
            raise ValueError("this comparison predates native timing evidence; regenerate with --all-feedback and --proof-out")
        receipts = []
        signatures = []
        runs = []
        source_sets = {"lean": checker_sources(CONTROLLER_CLOCK, lanes=False)}
        for i, (design, policy) in enumerate(zip(result["designs"], request["policies"], strict=True)):
            native_input = json.loads(archive.read(f"native/{i}.json"))
            installed = archive.read(f"controllers/{i}.zip")
            if hashlib.sha256(installed).hexdigest() != design["clockBinding"]["controllerSha256"]:
                raise ValueError("controller bytes differ from the compared native bank")
            with ZipFile(BytesIO(installed)) as controller:
                bank = json.loads(controller.read("bank.json"))
                if i == result["selected"]:
                    with ZipFile(BytesIO(archive.read("selected.zip"))) as selected:
                        members = [name for name in CONTROLLER_MEMBERS if name in controller.namelist()]
                        if (set(selected.namelist()) != {*members, "execution-policy.json"}
                                or json.loads(selected.read("execution-policy.json")) != EXECUTION_POLICY
                                or any(selected.read(k) != controller.read(k) for k in members)):
                            raise ValueError("exported controller differs from the selected bank")
            verify_native_coverage(bank)
            table = native_witness(bank)
            run = bank["run"]
            runs.append(run)
            directory, sources = native_checker_sources(run["machine"])
            source_sets[directory] = sources
            width = 3 * sum(j["prep"] is not None for j in run["jobs"])
            for bits, case in zip(product("01", repeat=width), native_input["cases"], strict=True):
                branch, _ = observed_branch(run, "".join(bits))
                rebuilt = physical_branch(bank, branch, table, schedule_heat=True)[4]
                if run_bytes(case) != run_bytes(rebuilt):
                    raise ValueError("physical schedule differs from the installed controller")
            native = certify(native_input, checker=NATIVE_CONTROLLER_TRACE)
            traces = native.pop("traces")
            saved = design["clockBinding"]
            if native != saved["native"] or traces != saved["traces"]:
                raise ValueError("published native traces differ from the calibrated controller")
            signatures.append(logical_requests(run))
            query = clock_binding_input(policy, result["requests"], i, traces, run)
            if query != json.loads(archive.read(f"agreement/{i}.json")):
                raise ValueError("published comparison uses a different native branch or request map")
            proof = certify(query, checker=CONTROLLER_CLOCK)
            if proof != saved["agreement"]:
                raise ValueError("published clock binding differs from fresh Lean verification")
            receipts.append(proof)
        ids, labels = request_ids(signatures, fixed_feedback=False)
        expected = [[ids[key] for key, _ in jobs.values()] for _, jobs in signatures]
        if (run_bytes(labels) != run_bytes(result["requests"])
                or expected != [p["jobs"] for p in request["policies"]]):
            raise ValueError("native controllers use different logical Bell requests")
        if "factoryBudget" in result:
            from .factory_budget import bind_runs
            if run_bytes(bind_runs(result["factoryBudget"], runs)) != run_bytes(result["factoryBudget"]):
                raise ValueError("published factory family differs from the native controllers")
        packet = source_request_input(runs, labels, [r["jobs"] for r in receipts])
        matched = certify(packet, checker=SOURCE_REQUESTS)
        if "sourceRequests" in result:
            if result["sourceRequests"] != matched or run_bytes(json.loads(archive.read("source-requests.json"))) != run_bytes(packet):
                raise ValueError("published source request correspondence differs from fresh verification")
            lanes = any("factoryLanes" in r["machine"] for r in runs)
            persistent = any("reservedWorkPorts" in r["machine"] for r in runs)
            source_sets["lean/requests"] = checker_sources(SOURCE_REQUESTS, lanes=lanes, persistent=persistent)
        for directory, sources in source_sets.items():
            for src in sources:
                shipped = archive.read(f"{directory}/{src.name}").replace(b"\r\n", b"\n")
                if shipped != src.read_bytes().replace(b"\r\n", b"\n"):
                    raise ValueError(f"archived Lean source differs from the installed verifier: {src.name}")
    receipt = certify(request, checker=POLICY_COMPARISON)
    if result["receipt"] != receipt or result["selected"] != receipt[result["objective"]]["selected"]:
        raise ValueError("published winner or timing bounds differ from fresh Lean verification")
    replay_bounds(request["policies"], request["intervals"], receipt, branch_plan=branch_plan)
    verified = dict(selected=result["designs"][result["selected"]]["archive"], objective=result["objective"],
                    maxDelayNs=receipt[result["objective"]]["maxDelayNs"], branches=[r["branches"] for r in receipts],
                    theorem=receipts[0]["boundTheorem"], optimalityTheorem=receipts[0]["optimalityTheorem"],
                    sourceRequests=matched)
    if "factoryBudget" in result:
        verified["factoryBudget"] = result["factoryBudget"]["proof"]
    return verified


def export_policy(bank, dest):
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=dest.parent) as stage:
        path = Path(stage) / "controller.zip"
        with ZipFile(bank) as src, ZipFile(path, "w", compression=ZIP_DEFLATED) as out:
            for name in CONTROLLER_MEMBERS:
                if name in src.namelist():
                    out.writestr(name, src.read(name))
            out.writestr("execution-policy.json", run_bytes(EXECUTION_POLICY))
        path.replace(dest)


def write_selection_bundle(dest, result, banks, native_inputs):
    """Publish a replay packet only after its native clocks and optimizer inputs match."""
    from .online import digest

    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    request = result["comparisonInput"]
    with TemporaryDirectory(dir=dest.parent) as stage:
        selected, bundle = Path(stage) / "selected.zip", Path(stage) / "proof.zip"
        export_policy(banks[result["selected"]], selected)
        with ZipFile(bundle, "w", compression=ZIP_DEFLATED) as archive:
            archive.write(selected, "selected.zip")
            archive.writestr("selection.json", run_bytes(result))
            archive.writestr("comparison-input.json", run_bytes(request))
            versions = {}
            runs = []
            mappings = []
            for i, (doc, design, policy, bank) in enumerate(zip(native_inputs, result["designs"], request["policies"], banks, strict=True)):
                run = doc["cases"][0]["circuit"]
                binding = design["clockBinding"]
                installed = Path(bank).read_bytes()
                if hashlib.sha256(installed).hexdigest() != binding["controllerSha256"]:
                    raise ValueError("native controller bytes differ from the checked design")
                archive.writestr(f"controllers/{i}.zip", installed)
                with ZipFile(BytesIO(installed)) as controller:
                    runs.append(json.loads(controller.read("bank.json"))["run"])
                mappings.append(binding["agreement"]["jobs"])
                query = clock_binding_input(policy, result["requests"], i, binding["traces"], run)
                for evidence, checker, payload in ((binding["native"], NATIVE_CONTROLLER_TRACE, doc),
                                                    (binding["agreement"], CONTROLLER_CLOCK, query)):
                    if evidence["run_sha256"] != digest(payload) or evidence["checker_sha256"] != checker_hash(checker, payload):
                        raise ValueError("native timing evidence differs from the controller or comparison")
                archive.writestr(f"native/{i}.json", run_bytes(doc))
                archive.writestr(f"agreement/{i}.json", run_bytes(query))
                directory, sources = native_checker_sources(run["machine"])
                versions[directory] = sources
            packet = source_request_input(runs, result["requests"], mappings)
            if (result["sourceRequests"]["run_sha256"] != digest(packet)
                    or result["sourceRequests"]["checker_sha256"] != checker_hash(SOURCE_REQUESTS, packet)):
                raise ValueError("source request proof differs from the exported controllers")
            archive.writestr("source-requests.json", run_bytes(packet))
            lanes = any("factoryLanes" in r["machine"] for r in runs)
            persistent = any("reservedWorkPorts" in r["machine"] for r in runs)
            for src in checker_sources(SOURCE_REQUESTS, lanes=lanes, persistent=persistent):
                archive.write(src, f"lean/requests/{src.name}")
            for src in checker_sources(CONTROLLER_CLOCK, lanes=False):
                archive.write(src, f"lean/{src.name}")
            for directory, sources in sorted(versions.items()):
                for src in sources:
                    archive.write(src, f"{directory}/{src.name}")
        bundle.replace(dest)


@verification_session()
def select_policies(paths, default, overrides=(), *, limit, objective="dataReady", selected_out=None,
                    statevector=False, proof_out=None, factory_budget=None):
    paths = list(map(Path, paths))
    if not paths or type(limit) is not int or limit < 1 or objective not in ("dataReady", "allReturned"):
        raise ValueError("policy selection requires candidates, a positive branch limit and a timing objective")
    outputs = [Path(p).resolve() for p in (selected_out, proof_out) if p is not None]
    if len(set(outputs)) != len(outputs) or set(outputs).intersection(p.resolve() for p in paths):
        raise ValueError("write the controller and timing proof to separate output paths")
    with TemporaryDirectory() as tmp:
        checked = []
        for i, path in enumerate(paths):
            folder = Path(tmp) / str(i)
            folder.mkdir()
            checked.append(prepare_bank(path, folder, limit))
        extra = {}
        if factory_budget is not None:
            from .factory_budget import bind_runs
            extra["factoryBudget"] = bind_runs(factory_budget, [run for _, run, _ in checked])
        ids, labels = request_ids([logical_requests(run) for _, run, _ in checked], fixed_feedback=False)
        intervals = service_intervals([label["job"] for label in labels], default, overrides)
        policies, reports = [], []
        for path, (bank, run, digest) in zip(paths, checked, strict=True):
            verified = replay_bank(bank, policy_limit=limit, schedule_heat=True, statevector=statevector,
                                   include_clocks=True, native_payload=bank.parent / "native.json" if proof_out else None)
            proof = verified["feedbackPolicy"]
            policy = policy_input(run, ids, proof.pop("branchClocks"))
            native = proof.pop("nativeTrace")
            traces = native.pop("traces")
            binding = certify(clock_binding_input(policy, labels, len(policies), traces, run), checker=CONTROLLER_CLOCK)
            if (native["theorem"] != "QCCD.Distributed.NativeControllerTrace.native_commands"
                    or binding["theorem"] != "QCCD.Distributed.ControllerClock.native_elapsed"
                    or binding["boundTheorem"] != "QCCD.Distributed.ControllerClock.installed_bound"
                    or binding["optimalityTheorem"] != "QCCD.Distributed.ControllerClock.installed_minimax"
                    or binding["branches"] != proof["branches"]):
                raise ValueError("the selected timing model lacks a complete native clock binding")
            policies.append(policy)
            reports.append(dict(archive=path.name, sha256=digest, verification=verified,
                                clockBinding=dict(native=native, agreement=binding, traces=traces,
                                                  controllerSha256=hashlib.sha256(bank.read_bytes()).hexdigest())))
        request = dict(policies=policies, intervals=intervals)
        receipt = certify(request, checker=POLICY_COMPARISON)
        if receipt["theorem"] != "QCCD.Distributed.PolicyComparison.select":
            raise ValueError("missing all-outcome design selection proof")
        replay_bounds(policies, intervals, receipt, branch_plan=branch_plan)
        selected = receipt[objective]["selected"]
        matched = verify_source_requests([run for _, run, _ in checked], labels,
                                         [r["clockBinding"]["agreement"]["jobs"] for r in reports])
        result = dict(objective=objective, selected=selected, designs=reports, requests=labels,
                      comparisonInput=request, receipt=receipt, sourceRequests=matched, **extra)
        if proof_out is not None:
            inputs = (json.loads((bank.parent / "native.json").read_bytes()) for bank, _, _ in checked)
            write_selection_bundle(proof_out, result, [bank for bank, _, _ in checked], inputs)
        if selected_out is not None:
            export_policy(checked[selected][0], selected_out)
    return result
