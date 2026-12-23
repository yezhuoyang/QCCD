"""Choose a compiled design before Bell service times are known."""
import hashlib
import json
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import BadZipFile, ZipFile

from .admission import DURATION_COMPARISON, NETWORK_RETIMING, NETWORK_SEMANTICS, SOURCE_REQUESTS, certify, receipt_matches, run_bytes, verification_session
from .chain_swaps import RECORD, swap_record, with_swaps
from .circuit import compile_circuit, source_gates
from .continuous import certify_network, check_declared_devices, feedback_schedule, network_checker, price_order
from .handoff import DEFAULT_FLIGHT_NS
from .heralds import timing_ranges


def clock_plan(clock):
    fields = ("key", "ns", "parents", "locks", "kind", "job")
    return [{field: node.get(field) for field in fields} for node in clock["nodes"]]


def service_intervals(jobs, default, overrides):
    def validate(bounds):
        low, high = bounds
        if type(low) is not int or type(high) is not int or not 0 < low <= high:
            raise ValueError("Bell service intervals require 0 < low <= high in nanoseconds")

    validate(default)
    ranges = dict.fromkeys(jobs, default)
    seen = set()
    for job, low, high in overrides:
        if job not in ranges or job in seen:
            raise ValueError("interval override names an absent or repeated factory job")
        validate((low, high))
        ranges[job] = low, high
        seen.add(job)
    return [dict(job=j, low=lo, high=hi) for j, (lo, hi) in sorted(ranges.items())]


def logical_requests(run):
    routing = run.get("routing", {})
    source = source_gates(routing.get("source", run["source"]))
    spans = iter(routing["cxSpans"]) if "cxSpans" in routing else None
    requests = {}
    pos = 0
    for gate_id, gate in enumerate(source[1]):
        count = next(spans, 0) if spans is not None and gate["name"] == "CX" else 1
        if type(count) is not int or count < 1 or pos + count > len(run["jobs"]):
            raise ValueError("invalid source gate span in the native design")
        occurrences = {}
        for idx in range(pos, pos + count):
            job = run["jobs"][idx]
            wires = tuple(job["gate"]["wires"])
            occurrence = occurrences.get(wires, 0)
            occurrences[wires] = occurrence + 1
            if job["prep"] is not None:
                requests[idx] = ((gate_id, wires, occurrence), (job["negative"], job["m1"], job["m2"]))
        pos += count
    if pos != len(run["jobs"]) or (spans is not None and next(spans, None) is not None):
        raise ValueError("source gate spans do not cover the native jobs")
    return source, requests


def _checked_native_plan(path, *, statevector=False, swaps=True):
    """A design's certified run and its issue order: with the swaps its ions need, or as compiled."""
    data = path.read_bytes()
    try:
        with ZipFile(BytesIO(data)) as archive:
            run = json.loads(archive.read("source-run.json"))
            native = json.loads(archive.read("native-programs.json"))
            saved = json.loads(archive.read(RECORD)) if RECORD in archive.namelist() else None
            source = run.get("routing", {}).get("source", run["source"])
            if "input.qasm" in archive.namelist() and source_gates(archive.read("input.qasm").decode()) != source_gates(source):
                raise ValueError("archived input circuit differs from the native program")
            if "machine.json" in archive.namelist():
                machine = json.loads(archive.read("machine.json"))
                if (run_bytes(machine) != run_bytes(run["machine"]) and
                        run_bytes(compile_circuit(source, machine, seed=run["seed"])) != run_bytes(run)):
                    raise ValueError("archived machine does not reproduce the selected execution")
    except BadZipFile as exc:
        raise ValueError(f"{path.name} is not a valid distributed design ZIP") from exc
    clock = native["endpointClock"]
    if clock.get("clockModel") != "device":
        raise ValueError("design selection requires a calibrated device clock")
    flights = {n["ns"] for n in clock["nodes"] if n["kind"] in ("m1", "m2")}
    if len(flights) > 1:
        raise ValueError("the compiler requires a common classical flight time on this design")
    targets = native["targets"]
    _, prepared, graph, starts, witness = feedback_schedule(run, targets, next(iter(flights), DEFAULT_FLIGHT_NS),
                                                            clock_model="device")
    if clock != dict(witness["clock"], clockModel="device"):
        raise ValueError("saved issue order differs from the native compiler")
    check_declared_devices(run, [witness])
    network = certify_network(run, targets, clock)
    if "networkSemantics" in native and not receipt_matches(native["networkSemantics"], network,
                                                             network_checker(run, NETWORK_SEMANTICS)):
        raise ValueError("the network certificate inside the compiled archive differs from fresh verification")
    compiler = network["qccdcert"]
    device = timing_ranges([witness], compiler, required=True)
    retiming = certify(dict(cases=[witness]), checker=NETWORK_RETIMING)
    if (retiming["theorem"] != "QCCD.Distributed.NetworkRetiming.compiled_clock" or
            retiming["protocolTheorem"] != "QCCD.Distributed.ProtocolTiming.admitted_order"):
        raise ValueError("missing retimed native schedule or Bell protocol proof")
    report = dict(archive=path.name, sha256=hashlib.sha256(data).hexdigest(), network=network["run_sha256"],
                  deviceRetiming=device, networkRetiming=retiming)
    if statevector:
        from .boundary_replay import simulate_network

        report["networkReplay"] = simulate_network(run, network)
    if swaps:
        swapped = with_swaps(run, targets, prepared, graph["nodes"], starts)
        if saved is not None and swap_record(*swapped) != saved:
            raise ValueError("the archive's swaps differ from the ones its run needs")
        if swapped[3]:
            clock = dict(nodes=swapped[1])
            report["swaps"] = swapped[3]
    return run, clock_plan(clock), report, witness


def checked_plan(path, *, statevector=False):
    run, clock, report, _ = _checked_native_plan(path, statevector=statevector)
    return logical_requests(run), clock, report


def source_request_input(runs, labels, mappings, *, fixed_feedback=False):
    return dict(runs=runs, requests=labels, mappings=mappings, fixedFeedback=fixed_feedback)


def verify_source_requests(runs, labels, mappings, *, fixed_feedback=False):
    return certify(source_request_input(runs, labels, mappings, fixed_feedback=fixed_feedback), checker=SOURCE_REQUESTS)


def request_ids(signatures, *, fixed_feedback):
    source, _ = signatures[0]
    observed = {}
    for other_source, requests in signatures:
        if other_source != source:
            raise ValueError("designs implement different input circuits")
        for key, values in requests.values():
            if observed.setdefault(key, values) != values and fixed_feedback:
                raise ValueError("shared Bell requests have different feedback outcomes")
    next_id = len(source[1])
    ids, labels = {}, []
    for key in sorted(observed):
        gate, wires, occurrence = key
        if list(wires) == source[1][gate]["wires"] and occurrence == 0:
            variable = gate
        else:
            variable = next_id
            next_id += 1
        ids[key] = variable
        labels.append(dict(job=variable, sourceGate=gate, wires=wires, occurrence=occurrence))
    return ids, labels


def align_requests(checked):
    ids, labels = request_ids([sig for sig, _, _ in checked], fixed_feedback=True)
    plans = []
    for (_, requests), nodes, report in checked:
        mapping = {idx: ids[key] for idx, (key, _) in requests.items()}
        if {n["job"] for n in nodes if n["kind"] == "factory"} != set(mapping):
            raise ValueError("native factory events differ from the lowered source requests")
        report["factoryJobMap"] = sorted(mapping.items())
        plans.append([dict(n, job=mapping[n["job"]]) if n["kind"] == "factory" else n for n in nodes])
    return plans, labels


def replay_bounds(plans, intervals, receipt, *, branch_plan=None):
    limits = {r["job"]: (r["low"], r["high"]) for r in intervals}
    for metric, key in enumerate(("dataReady", "allReturned")):
        result = receipt[key]
        rows = result["rows"]
        if [r["design"] for r in rows] != list(range(len(plans))):
            raise ValueError("timing proof omitted a design")
        for i, row in enumerate(rows):
            delay = 0
            if [w["against"] for w in row["witnesses"]] != list(range(len(plans))):
                raise ValueError("timing proof omitted a comparison")
            for j, w in enumerate(row["witnesses"]):
                durations = dict(w["durations"])
                if (set(durations) != set(limits) or len(w["durations"]) != len(limits) or
                        any(not lo <= durations[k] <= hi for k, (lo, hi) in limits.items())):
                    raise ValueError("timing witness lies outside the declared factory intervals")
                times = []
                for plan in (plans[i], plans[j]):
                    if branch_plan is not None:
                        plan = branch_plan(plan, w["trueKeys"])
                    repriced = [dict(n, ns=durations[n["job"]]) if n["kind"] == "factory" else n for n in plan]
                    times.append(price_order(repriced, estimate=False)[0][metric])
                if times != [w["leftNs"], w["rightNs"]]:
                    raise ValueError("physical replay differs from the extremal clock witness")
                delay = max(delay, times[0] - times[1])
            if delay != row["maxDelayNs"]:
                raise ValueError("the reported worst delay has no attaining witness")
        winner = min(rows, key=lambda r: r["maxDelayNs"])
        if (result["selected"], result["maxDelayNs"]) != (winner["design"], winner["maxDelayNs"]):
            raise ValueError("selected design differs from the certified minimum")


def matched_native_clocks(paths, *, statevector, swaps):
    native = [_checked_native_plan(path, statevector=statevector, swaps=swaps) for path in paths]
    checked = [(logical_requests(run), clock, report) for run, clock, report, _ in native]
    plans, labels = align_requests(checked)
    reports = [report for _, _, report in checked]
    runs = [run for run, _, _, _ in native]
    matched = verify_source_requests(runs, labels, [r["factoryJobMap"] for r in reports], fixed_feedback=True)
    return runs, plans, labels, reports, matched, [witness for _, _, _, witness in native]


@verification_session()
def select_design(paths, default, overrides=(), *, objective="dataReady", selected_out=None, statevector=False,
                  factory_budget=None):
    if not paths or objective not in ("dataReady", "allReturned"):
        raise ValueError("design selection needs a candidate and a known timing objective")
    paths = [Path(p) for p in paths]
    if selected_out is not None and Path(selected_out).resolve() in {p.resolve() for p in paths}:
        raise ValueError("write the selected archive to a separate output path")
    runs, plans, labels, reports, matched, _ = matched_native_clocks(paths, statevector=statevector, swaps=True)
    extra = {}
    if factory_budget is not None:
        from .factory_budget import bind_runs
        extra["factoryBudget"] = bind_runs(factory_budget, runs)
    intervals = service_intervals([label["job"] for label in labels], default, overrides)
    request = dict(plans=plans, intervals=intervals)
    receipt = certify(request, checker=DURATION_COMPARISON)
    if receipt["theorem"] != "QCCD.Distributed.DurationComparison.select":
        raise ValueError("missing minimax design selection proof")
    replay_bounds(plans, intervals, receipt)
    selected = receipt[objective]["selected"]
    if selected_out is not None:
        export_selected(paths[selected], reports[selected]["sha256"], selected_out)
    return dict(objective=objective, selected=selected, designs=reports, requests=labels,
                  comparisonInput=request, receipt=receipt, sourceRequests=matched, **extra)


def export_selected(path, digest, selected_out):
    dest = Path(selected_out)
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("selected archive changed after verification")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=dest.parent, delete=False) as out:
        temp = Path(out.name)
    try:
        temp.write_bytes(data)
        temp.replace(dest)
    finally:
        temp.unlink(missing_ok=True)
