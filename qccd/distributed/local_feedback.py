"""Compile all native endpoint variants for a fixed feedback schedule using local readouts."""
import json
import re
from copy import deepcopy
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from ..cert.toolchain import find
from .admission import (
    CAUSAL_FEEDBACK, FEEDBACK_DISPATCH, FEEDBACK_POLICY, LOCAL_FEEDBACK, NATIVE_LOCAL_FEEDBACK,
    REGISTER_RETURN, RETIMED_CHANNEL, RETIMED_DISPATCH,
    SCHEDULED_FEEDBACK, certify, run_bytes, verification_session,
)
from .continuous import (check_fixed_itinerary, check_declared_devices, check_endpoint_layout, compile_module, initial_sites,
                         module_route_problem, native_route_groups, projections, work_itineraries)
from .feedback_placement import solve_local_placement
from .circuit_replay import check_inputs
from .circuit import FIXED_ENTRY_POLICIES
from .online import bind_devices, digest, scenario_template


def outcome_keys(run):
    return {3*i + k for i, job in enumerate(run["jobs"]) if job["prep"] is not None
            for k, field in enumerate(("negative", "m1", "m2")) if job[field]}


def observed_branch(run, outcomes):
    """Keep sampled factory reservations when choosing a readout branch for network replay."""
    branch = deepcopy(run)
    remote = [i for i, job in enumerate(branch["jobs"]) if job["prep"] is not None]
    if outcomes is not None:
        if len(outcomes) != 3*len(remote) or any(c not in "01" for c in outcomes):
            raise ValueError(f"expected {3*len(remote)} binary outcomes")
        for i, j in enumerate(remote):
            job = branch["jobs"][j]
            job.update(zip(("negative", "m1", "m2"), (c == "1" for c in outcomes[3*i:3*i+3]), strict=True))
            signs = job["prep"]["attempts"][-1]["signs"]
            signs[1] = -signs[0] if job["negative"] else signs[0]
    return branch, remote


def selected(bank, true_keys):
    targets = {}
    for table in bank["modules"]:
        picks = sorted(true_keys.intersection(table["keys"]))
        row = next((r for r in table["rows"] if r["trueKeys"] == picks), None)
        if row is None:
            raise ValueError(f"missing native feedback variant on module {table['module']}")
        targets[str(table["module"])] = bank["pool"][row["target"]]
    return targets


def installed_branch(bank, true_keys):
    """Resolve each controller instruction against its module's single installed device."""
    targets = selected(bank, true_keys)
    sources = {}
    for table in bank["modules"]:
        owner = str(table["module"])
        sources[owner] = list(dict.fromkeys(bank["pool"][r["target"]]["source"] for r in table["rows"]))
        target = targets[owner]
        targets[owner] = dict(target, design=target["controllerDesign"], execution=target["controllerExecution"])
    return targets, sources


def native_witness(bank, *, planned=False):
    run = bank["run"]
    jobs = scenario_template(run)[0]["jobs"] if planned else run["jobs"]
    devices, programs, refs = {}, [], {}
    for ref, target in sorted(bank["pool"].items()):
        hardware = dict(target["controllerDesign"], module=0)
        device_id = devices.setdefault(run_bytes(hardware), len(devices))
        refs[ref] = len(programs)
        programs.append(dict(text=target["source"], deviceId=device_id, execution=target["controllerExecution"]))
    tables = []
    for table in bank["modules"]:
        rows = [dict(trueKeys=r["trueKeys"], target=refs[r["target"]]) for r in table["rows"]]
        first = programs[rows[0]["target"]]
        tables.append(dict(owner=table["module"], initial=first["execution"]["initial"], deviceId=first["deviceId"],
                           keys=table["keys"], rows=rows))
    witness = dict(machine=run["machine"], jobs=jobs, limit=bank["limit"],
                   devices=[json.loads(d) for d in devices], programs=programs, tables=tables)
    if not planned:
        witness["sourceGates"] = run["sourceGates"]
    return witness


@verification_session()
def compile_local_bank(run, folder, limit, *, cache=None, restore_register=False, whole_itinerary=False):
    if type(limit) is not int or limit < 1:
        raise ValueError("local feedback limit must be positive")
    template, remote = scenario_template(run)
    base = projections(template)
    policy = run["machine"].get("endpointRouting", "greedy-first")
    if restore_register and policy not in FIXED_ENTRY_POLICIES:
        raise ValueError("return synthesis requires a fixed-entry endpoint policy")
    if whole_itinerary and (policy != "joint-shuttles" or restore_register):
        raise ValueError("an alternative open joint itinerary requires the joint-shuttles policy")
    cover = certify(dict(machine=template["machine"], jobs=template["jobs"], limit=limit), checker=LOCAL_FEEDBACK)
    if (cover["theorem"] != "QCCD.Distributed.LocalFeedback.exact_sources" or
            cover["selectionTheorem"] != "QCCD.Distributed.LocalFeedback.select_source" or
            [item["module"] for item in cover["modules"]] != sorted(base)):
        raise ValueError("local specialization certificate differs from the active modules")
    tables, pool, proofs = [], {}, {}
    programs, families = {}, {}
    if cache is None:
        cache = {}
    tc = find()
    root = Path(folder)
    root.mkdir(parents=True, exist_ok=True)
    for item in cover["modules"]:
        m = item["module"]
        owner, mod = str(m), base[m]
        layout = mod["layout"]
        # Lexicographic global readouts induce this order on a module's local assignments.
        keys = sorted(item["keys"])
        rows = sorted(item["rows"], key=lambda r: tuple(k in r["trueKeys"] for k in keys))
        variants = {r["source"]: dict(mod, source=r["source"]) for r in rows}
        if mod["source"] not in variants:
            raise ValueError("source projection differs from the certified local family")
        native = {}
        if policy != "place-and-route":
            strategy = "whole-itinerary" if whole_itinerary else policy
            native = {src: compile_module(v, root/owner/str(i), strategy, cache=cache, restore_register=restore_register)
                      for i, (src, v) in enumerate(variants.items())}
            if whole_itinerary:
                native = {src: dict(t, routingSearch=dict(t["routingSearch"], wholeItinerary=True))
                          for src, t in native.items()}
        if not native or len({tuple(t["execution"]["initial"]) for t in native.values()}) > 1:
            if policy == "minimum-moves":
                raise ValueError("fixed initial placement differs between local variants")
            shape = (digest(layout.arch.to_json()), initial_sites(mod), layout.resident_sites,
                     tuple(work_itineraries(mod).items()))
            problems = []
            for src, v in variants.items():
                key = (shape, src)
                if key not in programs:
                    programs[key] = module_route_problem(v, root/"endpoint.qasm", tc, vary=True)
                problems.append(programs[key])
            fingerprint = digest(problems)
            if fingerprint not in families:
                families[fingerprint] = solve_local_placement(owner, problems, tc)
            proof, plans = families[fingerprint]
            proofs[owner] = proof
            for i, ((src, v), plan, witness) in enumerate(zip(variants.items(), plans, proof["branches"], strict=True)):
                target = compile_module(v, root/owner/str(i), policy, cache=cache, plan=plan)
                if (target["execution"]["initial"] != proof["initial"] or
                        native_route_groups(target["execution"]) != witness["groups"]):
                    raise ValueError("native execution differs from the certified feedback route")
                native[src] = target
        refs = {src: digest(target) for src, target in native.items()}
        linked = bind_devices(dict(pool={refs[src]: t for src, t in native.items()},
                                   bindings=[{owner: refs[r["source"]]} for r in rows]))
        pool.update(linked["pool"])
        bound = []
        for row, binding in zip(rows, linked["bindings"], strict=True):
            ref = binding[owner]
            bound.append(dict(trueKeys=sorted(row["trueKeys"]), target=ref))
        tables.append(dict(module=m, keys=keys, rows=bound))
    bank = dict(format="qccd.local-feedback.v1", run=run, limit=limit, globalOutcomes=8**len(remote),
                coverage={k:v for k,v in cover.items() if k != "modules"}, modules=tables,
                pool=pool, feedbackPlacement=proofs)
    if whole_itinerary:
        bank["wholeItinerary"] = True
    return bank


def summary(bank):
    return dict(globalOutcomes=bank["globalOutcomes"], localRows=sum(len(t["rows"]) for t in bank["modules"]),
                nativePrograms=len(bank["pool"]), modules=len(bank["modules"]), coverage=bank["coverage"]["theorem"],
                worstShuttlesByModule={m:r["worstMoves"] for m,r in bank["feedbackPlacement"].items()})


def check_installation(bank):
    targets, sources = installed_branch(bank, set())
    run = bank["run"]
    modules = projections(run)
    if set(targets) != {str(m) for m in modules}:
        raise ValueError("installed devices differ from the participating modules")
    for owner, target in targets.items():
        check_endpoint_layout(modules[int(owner)], target, run["machine"].get("endpointRouting", "greedy-first"),
                              shared_placement=True, linked=True)
    # The Lean coverage theorem fixes one device across all rows of a module. Re-elaborate
    # its entire table from the declared floorplan and every source contributing calibrations.
    ends = [dict(hardware=dict(t["design"], module=int(m)), source=t["source"], calibrationSources=sources[m])
            for m, t in targets.items()]
    check_declared_devices(run, [dict(endpoints=ends)])


def verify_native_coverage(bank):
    check_installation(bank)
    proof = certify(native_witness(bank), checker=SCHEDULED_FEEDBACK)
    if (proof["theorem"] != "QCCD.Distributed.NativeLocalFeedback.all_native" or
            proof["scheduleTheorem"] != "QCCD.Distributed.ScheduledFeedback.all_schedules" or
            proof["modules"] != [m["module"] for m in bank["modules"]] or
            proof["rows"] != sum(len(m["rows"]) for m in bank["modules"]) or
            proof["programs"] != len(bank["pool"])):
        raise ValueError("native coverage differs from the compiled modules")
    return proof


@verification_session()
def next_command(path, owner, issued, observations):
    if type(owner) is not int or owner < 0 or type(issued) is not int or issued < 0:
        raise ValueError("module and issued instruction count must be nonnegative integers")
    names = ("herald", "m1", "m2")
    seen = {}
    for item in observations:
        match = re.fullmatch(r"(herald|m1|m2)/([0-9]+)=([01])", item)
        if match is None:
            raise ValueError("expected a local observation such as herald/1=0 or m2/1=1")
        key = 3 * int(match[2]) + names.index(match[1])
        if key in seen:
            raise ValueError("each observed readout must be supplied once")
        seen[key] = match[3] == "1"
    with ZipFile(path) as archive:
        bank = json.loads(archive.read("bank.json"))
        logical = json.loads(archive.read("logical.json"))
    if bank["format"] != "qccd.local-feedback.v1":
        raise ValueError("expected a compiled local feedback bank")
    check_inputs(bank["run"])
    if certify(bank["run"], circuit=True) != logical:
        raise ValueError("archived logical schedule differs from fresh verification")
    check_installation(bank)
    witness = native_witness(bank)
    answer = certify(dict(bank=witness, owner=owner, issued=issued, seen=sorted(seen.items())), checker=FEEDBACK_DISPATCH)
    answer["unobserved"] = [f"{names[k % 3]}/{k // 3}" for k in answer["unobservedKeys"]]
    hardware = dict(witness["devices"][answer["device"]])
    del hardware["module"]
    return dict(answer, installedDeviceSha256=digest(hardware))


def check_return_targets(bank):
    rows = []
    for ref in sorted(bank["pool"]):
        target = bank["pool"][ref]
        rows.append(dict(endpoints=[dict(hardware=target["design"], execution=target["execution"])]))
    return certify(dict(banks=[rows]), checker=REGISTER_RETURN)


def check_bank_routes(bank, *, closed=False, whole=False):
    """Bind each distinct feedback program to the search that chose its native packets."""
    policy = bank["run"]["machine"].get("endpointRouting", "greedy-first")
    if policy == "greedy-first" and closed:
        return  # This policy uses an opportunistic suffix repair and certifies closure separately.
    modules = projections(bank["run"])
    tc = find()
    with TemporaryDirectory() as folder:
        path = Path(folder) / "endpoint.qasm"
        for table in bank["modules"]:
            m = table["module"]
            for ref in dict.fromkeys(row["target"] for row in table["rows"]):
                target = bank["pool"][ref]
                mod = dict(modules[m], source=target["source"])
                check_fixed_itinerary(m, mod, target, policy, path, tc, closed=closed, whole=whole)


def check_return_routes(bank):
    check_bank_routes(bank, closed=True)


@verification_session()
def write_bank(run, out, limit, *, cache=None, restore_register=False, whole_itinerary=False):
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as scratch:
        bank = compile_local_bank(run, scratch, limit, cache=cache, restore_register=restore_register,
                                  whole_itinerary=whole_itinerary)
        logical = certify(run, circuit=True)
        native = verify_native_coverage(bank)
        staged = Path(scratch)/"bank.zip"
        with ZipFile(staged, "w", compression=ZIP_DEFLATED) as archive:
            archive.writestr("bank.json", run_bytes(bank))
            archive.writestr("logical.json", run_bytes(logical))
            archive.writestr("native-coverage.json", run_bytes(native))
            if restore_register:
                archive.writestr("register-return.json", run_bytes(check_return_targets(bank)))
        staged.replace(out)
    return dict(summary(bank), nativeCoverageTheorem=native["theorem"], scheduleTheorem=native["scheduleTheorem"])


def physical_branch(bank, branch, guard_table, *, schedule_heat=False, thermal_cases=None,
                    calibration_sources=None):
    from .continuous import feedback_schedule
    from .dispatch_order import observation_order
    from .handoff import DEFAULT_FLIGHT_NS

    targets, sources = installed_branch(bank, outcome_keys(branch))
    if calibration_sources is not None:
        sources = calibration_sources
    modules, prepared, _, _, witness = feedback_schedule(
        branch, targets, DEFAULT_FLIGHT_NS, clock_model="device", shared_placement=True, calibration_sources=sources)
    clock = dict(witness["clock"], clockModel="device")
    edges = []
    if guard_table is not None:
        clock, edges = observation_order(clock, branch, guard_table, targets)
    if schedule_heat or thermal_cases is not None:
        from .thermal import thermal_case
        case = thermal_case(modules, prepared, dict(witness, clock=clock))
        if schedule_heat:
            from .thermal_order import schedule_cooling
            clock, guards = schedule_cooling(clock, case["modules"])
            if guards:
                clock = dict(clock, coolingEdges=guards)
        if thermal_cases is not None:
            thermal_cases.append(dict(case, clock=clock))
    return targets, sources, modules, prepared, dict(witness, clock=clock), edges


def recorded_queries(witness):
    """Read the controller inputs available at each event boundary on a concrete clock."""
    nodes = witness["clock"]["nodes"]
    starts = witness["clock"]["starts"]
    jobs = witness["circuit"]["jobs"]
    ticks, signals, issues, cools = {0}, [], {}, {}
    for event, start in zip(nodes, starts, strict=True):
        finish = start + event["ns"]
        ticks.update((start, finish))
        kind, job = event["kind"], event.get("job")
        label = event["key"]
        if kind == "cool":
            owner = event["module"]
            ordinal = cools.get(owner, 0)
            label = f"cool/{owner}/{ordinal}"
            cools[owner] = ordinal + 1
        issues.setdefault(start, []).append(label)
        if kind in ("factory", "m1", "m2"):
            name = "herald" if kind == "factory" else kind
            bit = jobs[job]["negative" if kind == "factory" else kind]
            signals.append((finish, f"{name}/{job}", bit, (job, event["ns"]) if kind == "factory" else None))
    queries = []
    for tick in sorted(ticks):
        arrived = [s for s in signals if s[0] <= tick]
        queries.append(dict(tickNs=tick, completedServices=[s[3] for s in arrived if s[3] is not None],
                            observed=[[s[1], s[2]] for s in arrived]))
    return queries, issues


def policy_witnesses(bank, table, selected_witness, *, thermal_cases=None, schedule_heat=False):
    """Lower the installed programs in canonical herald and measurement order."""
    selected_run = selected_witness["circuit"]
    selected_keys = outcome_keys(selected_run)
    width = 3 * sum(j["prep"] is not None for j in selected_run["jobs"])
    networks, by_sign = [], {}
    for flags in product("01", repeat=width):
        branch, _ = observed_branch(bank["run"], "".join(flags))
        if thermal_cases is None and outcome_keys(branch) == selected_keys:
            witness = selected_witness
        else:
            witness = physical_branch(bank, branch, table, schedule_heat=schedule_heat, thermal_cases=thermal_cases)[4]
        networks.append(witness)
        by_sign.setdefault("".join(flags[::3]), []).append(witness)
    return networks, by_sign


def branch_clocks(networks):
    from .design_selection import clock_plan

    return [dict(trueKeys=sorted(outcome_keys(w["circuit"])), plan=clock_plan(w["clock"])) for w in networks]


def verify_policy(bank, table, selected_witness, *, statevector, queries=None, thermal=False, schedule_heat=False,
                  include_clocks=False, native_payload=None):
    """Check the same native witnesses for cross-branch dispatch and full source channels."""
    from .boundary_replay import simulate_network
    from .continuous import network_receipt, validate_instrument

    thermal_cases = [] if thermal else None
    networks, by_sign = policy_witnesses(bank, table, selected_witness, thermal_cases=thermal_cases,
                                         schedule_heat=schedule_heat)
    replay, issues = recorded_queries(selected_witness)
    requests = replay + (queries or [])
    proof = certify(dict(networks=networks, bank=table, queries=requests), checker=FEEDBACK_POLICY)
    answers = proof["queries"]
    if len(answers) != len(requests):
        raise ValueError("incomplete controller response")
    for row, request in zip(answers[:len(replay)], replay, strict=True):
        ids = sorted(c["id"] for c in row["commands"])
        if row["tickNs"] != request["tickNs"] or ids != sorted(issues.get(request["tickNs"], [])):
            raise ValueError("online dispatch differs from the selected hardware trace")
    channels, fidelities = [], []
    for signs, cases in by_sign.items():
        run = cases[0]["circuit"]
        payload = dict(sourceRun=run, cases=cases)
        receipt = network_receipt(run, payload, RETIMED_CHANNEL)
        if receipt["channelTheorem"] != "QCCD.Distributed.RetimedChannel.complete_channel":
            raise ValueError("missing source-channel proof for arbitrary Bell-service times")
        for witness, report in zip(cases, receipt["cases"], strict=True):
            if "sourceRouting" in receipt:
                report = dict(report, sourceRouting=receipt["sourceRouting"])
            validate_instrument(witness["circuit"], report)
            if statevector:
                fidelities.append(simulate_network(witness["circuit"], report)["processFidelity"])
        channels.append(dict(heraldSigns=signs, branches=len(cases), runSha256=receipt["run_sha256"],
                             checkerSha256=receipt["checker_sha256"]))
    result = dict(proof, queries=answers[len(replay):], replayedTicks=len(replay), channels=channels,
                  channelTheorem=receipt["channelTheorem"])
    if thermal:
        from .thermal import bind_cooling_queries, verify_thermal
        result["thermal"] = verify_thermal(thermal_cases)
        bind_cooling_queries(answers, result["thermal"])
    if statevector:
        result["minimumProcessFidelity"] = min(fidelities)
    if include_clocks:
        from .admission import NATIVE_CONTROLLER_TRACE

        result["branchClocks"] = branch_clocks(networks)
        doc = dict(cases=networks)
        result["nativeTrace"] = certify(doc, checker=NATIVE_CONTROLLER_TRACE)
        if native_payload is not None:
            Path(native_payload).write_bytes(run_bytes(doc))
    return result


def render_feedback_design(bank, branch, remote, targets, prepared, physical, result, folder, design, *,
                           title="Distributed computation", reproduction=None, related_designs=()):
    """Replay the same calibrated branch on a single Studio stage for the CLI and public catalog."""
    from .continuous import render_machine_design, render_timed_modules

    if digest(physical) != result["networkWitnessSha256"]:
        raise ValueError("the verified physical branch differs from the displayed machine")
    clock = physical["clock"]
    view = render_timed_modules(branch, targets, prepared, folder, clock["nodes"], clock["starts"])
    observed = {f"{field}/{j}": branch["jobs"][j][field] for j in remote for field in ("negative", "m1", "m2")}
    index = int("".join("1" if v else "0" for v in observed.values()) or "0", 2)
    costs = [(m, sum(map(len, native_route_groups(targets[m]["execution"]))), p["worstMoves"])
             for m, p in bank["feedbackPlacement"].items()]
    feedback = dict(index=index, count=bank["globalOutcomes"], bits=observed, routing=costs,
                    causal=result.get("causalDispatch"), retiming=result.get("retimedDispatch"),
                    observationEdges=result.get("observationEdges"), timingSweep=result.get("timingSweep"),
                    policy=result.get("feedbackPolicy"),
                    thermal=result.get("thermal") or result.get("feedbackPolicy", {}).get("thermal"))
    return render_machine_design(branch, folder, view, design, feedback=feedback,
                                 title=title, reproduction=reproduction, related_designs=related_designs)


@verification_session()
def replay_bank(path, outcomes=None, *, design=None, statevector=False, causal=False, require_retiming=False,
                timing_trials=None, timing_attempt_limit=64, policy_limit=None, policy_queries=None,
                verify_heat=False, schedule_heat=False, include_clocks=False, native_payload=None):
    from .boundary_replay import simulate_network
    from .continuous import MAX_REFERENCE_DATA, certify_network

    verify_heat = verify_heat or schedule_heat
    if verify_heat:
        require_retiming = True
    if policy_queries is not None and (policy_limit is None or not isinstance(policy_queries, list)):
        raise ValueError("policy queries need --verify-policy and a JSON array of observations")
    if timing_trials is not None:
        if (type(timing_trials) is not int or timing_trials < 1 or
                type(timing_attempt_limit) is not int or timing_attempt_limit < 1):
            raise ValueError("trial count and factory attempt limit must be positive integers")
        require_retiming = True
    with ZipFile(path) as archive:
        saved = json.loads(archive.read("bank.json"))
        returned = json.loads(archive.read("register-return.json")) if "register-return.json" in archive.namelist() else None
        logical = json.loads(archive.read("logical.json"))
        native = json.loads(archive.read("native-coverage.json")) if "native-coverage.json" in archive.namelist() else None
        if "execution-policy.json" in archive.namelist():
            if json.loads(archive.read("execution-policy.json")) != dict(format="qccd-controller-policy-v1", scheduleHeat=True):
                raise ValueError("unknown installed controller schedule")
            schedule_heat = verify_heat = require_retiming = True
    run = saved["run"]
    if policy_limit is not None:
        count = 8 ** sum(job["prep"] is not None for job in run["jobs"])
        if type(policy_limit) is not int or policy_limit < count:
            raise ValueError(f"policy verification needs {count} branches, exceeding the requested limit {policy_limit}")
        require_retiming = True
    if certify(run, circuit=True) != logical:
        raise ValueError("archived logical schedule differs from fresh verification")
    with TemporaryDirectory() as scratch:
        bank = compile_local_bank(run, scratch, saved["limit"], restore_register=returned is not None,
                                  whole_itinerary=saved.get("wholeItinerary", False))
        if returned is None and run_bytes(bank) != run_bytes(saved) and run["machine"].get(
                "endpointRouting", "greedy-first") == "greedy-first":
            # A linked sequence also carries return variants in ordinary v1 controller archives.
            # Require physical closure before attempting this second supported reconstruction.
            check_return_targets(saved)
            bank = compile_local_bank(run, scratch, saved["limit"], restore_register=True)
        if run_bytes(bank) != run_bytes(saved):
            raise ValueError("archived local feedback bank differs from fresh compilation")
        if returned is not None and check_return_targets(bank) != returned:
            raise ValueError("return receipt differs from the regenerated controller")
        coverage = verify_native_coverage(bank)
        if native is not None:
            # Earlier v1 banks attest endpoint programs in expected-cost order.
            archived_check = coverage if "scheduleTheorem" in native else certify(
                native_witness(bank, planned=True), checker=NATIVE_LOCAL_FEEDBACK)
            if native != archived_check:
                raise ValueError("archived native coverage differs from fresh verification")
        # The expected-cost plan fixes endpoint instruction order. The network checker
        # needs the actual reservations whose lengths match the sampled factory histories.
        branch, remote = observed_branch(run, outcomes)
        program_table = native_witness(bank) if causal or require_retiming else None
        selected_thermal = [] if verify_heat and policy_limit is None else None
        targets, sources, modules, prepared, physical, guard_edges = physical_branch(
            bank, branch, program_table if require_retiming else None,
            schedule_heat=schedule_heat, thermal_cases=selected_thermal)
        clock = physical["clock"]
        network = certify_network(branch, targets, clock, shared_placement=True, calibration_sources=sources)
        result = dict(summary(bank), nativeCoverageTheorem=coverage["theorem"], scheduleTheorem=coverage["scheduleTheorem"],
                      nativeTheorem=network["theorem"], instrument=network["instrument"],
                      networkWitnessSha256=network["run_sha256"],
                      installedDevices={m: digest(t["design"]) for m, t in targets.items()})
        if causal or require_retiming:
            if digest(physical) != network["run_sha256"]:
                raise ValueError("causal dispatcher and network proof use different physical witnesses")
            dispatch = dict(bank=program_table, network=physical)
            if require_retiming:
                timing = certify(dispatch, checker=RETIMED_DISPATCH)
                receipt = timing["causalDispatch"]
                if (timing["theorem"] != "QCCD.Distributed.RetimedDispatch.issue_all_durations" or
                        timing["traceTheorem"] != "QCCD.Distributed.RetimedDispatch.retimed_trace_exact" or
                        timing["commands"] != len(clock["nodes"]) or timing["issued"] != receipt["issued"]):
                    raise ValueError("retimed dispatch coverage differs from the installed program")
                result["retimedDispatch"] = {k: v for k, v in timing.items() if k != "causalDispatch"}
                result["observationEdges"] = guard_edges
                if schedule_heat:
                    result["coolingEdges"] = clock.get("coolingEdges", [])
            else:
                receipt = certify(dispatch, checker=CAUSAL_FEEDBACK)
            commands = sum(len(t["execution"]["instructions"]) for t in targets.values())
            if (receipt["issued"] != commands or receipt["modules"] != len(targets) or
                    receipt["traceTheorem"] != "QCCD.Distributed.CausalFeedback.trace_exact" or
                    receipt["theorem"] != "QCCD.Distributed.CausalFeedback.issue_iff"):
                raise ValueError("causal dispatch receipt differs from the installed native programs")
            result["causalDispatch"] = receipt
        if timing_trials is not None:
            from functools import partial
            from ..cost import corrected_model
            from .dispatch_order import timing_sweep
            from .shared_clock import thermal_replay

            devices = {m: mod["layout"].arch for m, mod in modules.items()}
            heat_replay = partial(thermal_replay, prepared, arch=devices, model=corrected_model(),
                                  native_targets=targets)
            result["timingSweep"] = timing_sweep(clock, timing_trials, timing_attempt_limit, heat_replay=heat_replay)
        if statevector:
            if len(run["machine"]["homes"]) > MAX_REFERENCE_DATA:
                raise ValueError(f"numerical network replay supports up to {MAX_REFERENCE_DATA} data qubits")
            result["networkReplay"] = simulate_network(branch, network)
        if policy_limit is not None:
            result["feedbackPolicy"] = verify_policy(bank, program_table, physical, statevector=statevector,
                                                     queries=policy_queries, thermal=verify_heat, schedule_heat=schedule_heat,
                                                     include_clocks=include_clocks, native_payload=native_payload)
        elif verify_heat:
            from .thermal import verify_thermal
            result["thermal"] = verify_thermal(selected_thermal)
        if design is not None:
            render_feedback_design(bank, branch, remote, targets, prepared, physical, result,
                                   Path(scratch)/"design", design)
            result["design"] = str(design)
        return result
