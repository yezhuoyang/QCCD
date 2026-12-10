"""Choose initial resident sites for the planned factory port assignments before feedback."""
import hashlib
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from ..cert.toolchain import find
from .admission import LOCAL_FEEDBACK, RESIDENT_FEEDBACK, certify, run_bytes, verification_session
from .calibrations import link_designs
from .circuit import prepare_circuit
from .continuous import module_route_problem, project_jobs
from .endpoints import layouts


def planned_jobs(gates, planning):
    policies, predictions, winner = planning
    rows = predictions[winner][1]
    jobs = [dict(gate=gate, startNs=start, endNs=end, negative=False, m1=False, m2=False,
                 prep=None if prep is None else dict(prep, attempts=[]))
            for gate, (start, end, prep) in zip(gates, rows, strict=True)]
    return policies[winner][0], jobs


@verification_session()
def optimize_residents(source, machine, limit=256, *, requests_dir=None):
    if type(limit) is not int or limit < 1:
        raise ValueError("the local feedback limit must be positive")
    design = deepcopy(machine)
    if "endpoints" not in design:
        design["endpoints"] = [dict(architecture=layout.arch.to_json(), ports=list(layout.ports),
                                    storage=layout.storage, gate=layout.gate,
                                    residentSites=list(layout.resident_sites)) for layout in layouts(machine)]
    design["endpointRouting"] = "whole-itinerary"
    prepared, _, planning = prepare_circuit(source, design)
    placed = prepared["machine"]
    policy, jobs = planned_jobs(prepared["sourceGates"], planning)
    modules = project_jobs(placed, jobs)
    cover = certify(dict(machine=placed, jobs=jobs, limit=limit), checker=LOCAL_FEEDBACK)
    if [row["module"] for row in cover["modules"]] != sorted(modules):
        raise ValueError("feedback sources differ from the planned module assignment")

    design = deepcopy(placed)
    reports = []
    tc = find()
    with TemporaryDirectory() as folder:
        path = Path(folder) / "endpoint.qasm"
        for table in cover["modules"]:
            owner = table["module"]
            mod = modules[owner]
            variants = list(dict.fromkeys(r["source"] for r in table["rows"]))
            if mod["source"] not in variants:
                raise ValueError("feedback family omits the projected source program")
            problems = [module_route_problem(dict(mod, source=text), path, tc, vary=True, joint=True)
                        for text in variants]
            installed, _ = link_designs(dict(device=q["endpoint"]["device"], rules=q["rules"]) for q in problems)
            layouts_used = [{k: v for k, v in q["endpoint"].items() if k not in ("device", "source")} for q in problems]
            if any(layout != layouts_used[0] for layout in layouts_used[1:]):
                raise ValueError("feedback changes the resident seats or work-ion assignments")
            request = dict(machine=placed, jobs=jobs, owner=owner,
                           layout=dict(installed, **layouts_used[0], bits=problems[0]["endpoint"]["source"]["bits"]),
                           variants=[dict(text=text, source=q["endpoint"]["source"])
                                     for text, q in zip(variants, problems, strict=True)])
            proof = certify(request, checker=RESIDENT_FEEDBACK, toolchain=tc)
            if requests_dir is not None:
                folder_out = Path(requests_dir)
                folder_out.mkdir(parents=True, exist_ok=True)
                (folder_out / f"module-{owner}.json").write_bytes(run_bytes(request))
            variant_ids = {text: i for i, text in enumerate(variants)}
            row = dict(module=owner, keys=table["keys"],
                       outcomes=[dict(trueKeys=r["trueKeys"], variant=variant_ids[r["source"]]) for r in table["rows"]],
                       sourceSha256=[hashlib.sha256(v.encode()).hexdigest() for v in variants],
                       receipt=proof)
            reports.append(row)
            if proof["status"] == "unreachable":
                continue
            if (proof["status"] != "routed" or len(variants) != len(proof["branchEvents"]) or
                    max(proof["branchEvents"]) != proof["worstEvents"]):
                raise ValueError("invalid whole-itinerary resident certificate")
            sites = problems[0]["endpoint"]["device"]["base"]["geometry"]["sites"]
            initial = tuple(sites[i]["name"] for i in proof["initial"])
            residents = initial[:len(mod["residents"])]
            design["endpoints"][owner]["residentSites"] = [
                *residents, *(s for s in mod["layout"].resident_sites if s not in residents)]
            row["initialSites"] = list(initial)
            row["routeRequestSha256"] = []
            for problem in problems:
                endpoint = {k: v for k, v in problem["endpoint"].items() if k not in ("residentCount", "residentSites")}
                fixed = dict(problem, endpoint=dict(endpoint, initial=proof["initial"]))
                row["routeRequestSha256"].append(hashlib.sha256(run_bytes(fixed)).hexdigest())
    success = all(row["receipt"]["status"] == "routed" for row in reports)
    result = dict(format="qccd.resident-itineraries.v1", source=source, inputMachine=machine,
                  limit=limit, schedulingPolicy=policy, coverage={k: v for k, v in cover.items() if k != "modules"},
                  modules=reports, status="routed" if success else "unreachable")
    if success:
        final_layouts = layouts(design)
        for row in reports:
            owner = row["module"]
            mod = modules[owner]
            if tuple(row["initialSites"]) != final_layouts[owner].initial(mod["residents"], mod["ions"]):
                raise ValueError("exported machine selects different resident sites or factory ports")
        selected, _, selected_planning = prepare_circuit(source, design)
        if (selected["source"] != prepared["source"] or
                planned_jobs(selected["sourceGates"], selected_planning) != (policy, jobs)):
            raise ValueError("exported machine changes the planned source order or factory reservations")
        result["machine"] = design
    return result


def recheck(record):
    fresh = optimize_residents(record["source"], record["inputMachine"], record["limit"])
    if run_bytes(fresh) != run_bytes(record):
        raise ValueError("saved resident placement differs from the rebuilt feedback family or routes")
    return fresh


def apply_residents(source, machine, record, **options):
    if source != record["source"] or run_bytes(machine) != run_bytes(record["inputMachine"]):
        raise ValueError("resident placement was prepared for a different input circuit or machine")
    checked = recheck(record)
    if checked["status"] != "routed":
        raise ValueError("no common resident placement for this circuit and machine")
    design = checked["machine"]
    if any(options.values()):
        intended, _, original = prepare_circuit(source, design)
        revised, _, planning = prepare_circuit(source, design, **options)
        if (revised["machine"] != design or revised["source"] != intended["source"] or
                planned_jobs(revised["sourceGates"], planning) != planned_jobs(intended["sourceGates"], original)):
            raise ValueError("requested network changes differ from the resident placement's proved itinerary")
    return design


def check_execution(record, run, native):
    from .continuous import certify_endpoints
    from .local_feedback import outcome_keys

    if record["status"] != "routed" or run_bytes(record["machine"]) != run_bytes(run["machine"]):
        raise ValueError("execution uses a different machine from the selected resident placement")
    logical_source = run.get("routing", {}).get("source", run["source"])
    if logical_source != record["source"]:
        raise ValueError("execution uses a different input circuit")
    if "endpointClock" not in native:
        raise ValueError("checking the realized placement requires the native clock")
    observed = outcome_keys(run)
    targets = native["targets"]
    if set(targets) != {str(row["module"]) for row in record["modules"]}:
        raise ValueError("execution modules differ from the resident placement")
    evidence = certify_endpoints(run, targets, clock=native["endpointClock"])
    counts = {r["module"]: r["events"] for r in evidence["routeSearches"]}
    for row in record["modules"]:
        owner = row["module"]
        target = targets[str(owner)]
        keys = sorted(observed.intersection(row["keys"]))
        variant = next(entry["variant"] for entry in row["outcomes"] if sorted(entry["trueKeys"]) == keys)
        receipt = row["receipt"]
        if (hashlib.sha256(run_bytes(target["routingSearch"]["request"])).hexdigest() != row["routeRequestSha256"][variant] or
                hashlib.sha256(target["source"].encode()).hexdigest() != row["sourceSha256"][variant] or
                target["execution"]["initial"] != receipt["initial"] or
                counts[owner] != receipt["branchEvents"][variant]):
            raise ValueError(f"module {owner} execution differs from its pre-feedback itinerary")
    return dict(eventsByModule=counts, endpointTheorem=evidence["theorem"])
