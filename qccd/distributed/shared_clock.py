"""Check a continuous distributed Clifford execution on the calibrated common clock."""
from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from graphlib import TopologicalSorter
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from ..compile.physical_stages import (
    analyze_thermal, bind_operating_points, check_cooling, insert_required_cooling,
)
from ..cost import corrected_model
from ..verify import verify
from .admission import (
    CONTINUOUS_BRANCH, NETWORK_SEMANTICS, OPTIMAL_CLOCK, RAW_EXECUTION, RETRY_CLOCK, ROUTED_HANDOFF, SHARED_CLOCK,
    certify, checker_hash, receipt_matches, replay_receipt, run_bytes,
)
from .circuit_replay import CliffordReplay, input_gates
from .continuous import (
    certify_endpoints, certify_network, endpoint_clock, endpoint_side, optimize_native, physical_graph,
    price_order, pulse_events, register_layout, replay_targets, transport_reservations, with_endpoint_hardware,
)
from .handoff import DEFAULT_FLIGHT_NS, GATE as GATE


def reserve_queued_ports(nodes):
    """Keep a queued pair's output free of later, outcome-dependent cooling."""
    from .thermal_order import clock_ancestors

    factories = {key: n for key, n in nodes.items() if n["kind"] == "factory"}
    for key, pair in factories.items():
        lanes = {lock for lock in pair["locks"] if lock.startswith("factory/")}
        prior = {k for k in pair["parents"] & factories.keys()
                 if not lanes.isdisjoint(factories[k]["locks"])}
        if not prior or any(k.startswith("returned/") for k in pair["parents"]):
            continue
        pred = {k: n["parents"] for k, n in nodes.items()}
        ancestors = clock_ancestors({k: pred[k] for k in TopologicalSorter(pred).static_order()})
        for k, n in nodes.items():
            if (n["kind"] == "cool" and prior & ancestors[k] and k not in ancestors[key]
                    and not set(n["locks"]).isdisjoint(pair["locks"])):
                n["parents"].add(key)


def thermal_replay(prepared, graph, starts, arch, model, *, native_targets=None):
    intervals = {e["key"]: (s / 1000, (s + e["ns"]) / 1000)
                 for e, s in zip(graph["nodes"], starts, strict=True)}
    audits = {}
    for m, (prog, _) in prepared.items():
        device = arch[m] if isinstance(arch, dict) else arch
        timed = bind_operating_points(prog, device, model)
        instructions = []
        for ins in timed:
            start, end = intervals[f"local/{m}/{ins.id}"]
            instructions.append(replace(ins, t0=start, t1=end))
        timed.instructions = instructions
        target = native_targets[str(m)] if native_targets is not None else None
        audit = analyze_thermal(timed, device, model, native_target=target)
        if not audit["check"]["ok"] and not audit["violations"]:
            raise ValueError(f'module {m} failed physical replay: {audit["check"]["diagnostics"]}')
        audits[m] = timed, audit
    return audits


def schedule(run, modules, original, *, prefetch, flight_ns, transport_sites=None, native_targets=None):
    model = corrected_model()
    devices = {m: mod["layout"].arch for m, mod in modules.items()}
    prepared = original.copy()
    durations = {}
    if native_targets is not None:
        from ..cert.frames import Device

        for name, target in native_targets.items():
            device = Device(target["design"])
            for i, ins in enumerate(target["execution"]["instructions"], start=1):
                durations[f"local/{name}/{i}"] = 1000 * device.duration(ins)
    repaired = {}
    while True:
        nodes = physical_graph(run, modules, prepared, prefetch=prefetch,
                               network_lookahead=True, flight_ns=flight_ns, transport_sites=transport_sites)
        for key, duration in durations.items():
            nodes[key]["ns"] = duration
        for (m, gate), cool_id in repaired.items():
            cool = nodes[f"local/{m}/{cool_id}"]
            # Late cooling must follow every external wait on its protected MS gate.
            cool["parents"].update(nodes[f"local/{m}/{gate}"]["parents"] - {cool["key"]})
        if "reservedWorkPorts" in run["machine"] and prefetch:
            reserve_queued_ports(nodes)
        graph, starts = optimize_native(nodes)
        audits = thermal_replay(prepared, graph, starts, devices, model, native_targets=native_targets)
        if all(a["check"]["ok"] for _, a in audits.values()):
            return graph, starts, prepared, audits, len(repaired)
        for m, (timed, audit) in audits.items():
            if audit["check"]["ok"]:
                continue
            gates = {(m, v["instruction_id"]) for v in audit["violations"]}
            if not gates or repaired.keys() & gates:
                raise ValueError(f"cannot meet the gate-entry thermal budget on module {m}")
            arch = modules[m]["layout"].arch
            prog = insert_required_cooling(timed, audit, arch, model)
            check = check_cooling(timed, prog, arch, model)
            report = verify(prog, arch, model, check_metrics=False)
            if not check["ok"] or not report.ok():
                raise ValueError(f"shared-clock cooling repair failed on module {m}")
            prepared[m] = prog, report
            old_ids = {ins.id for ins in timed}
            for ins in prog:
                if ins.id not in old_ids:
                    repaired[m, ins.meta["before_instruction"]] = ins.id


def simulate(run, modules, prepared, graph, starts):
    data = len(run["machine"]["homes"])
    width, wires = register_layout(run, modules, references=False)
    state = CliffordReplay(data, width)
    operations = returns = 0

    def work(job, m):
        side = endpoint_side(job, m, run["machine"]["homes"])
        slot = job["prep"]["slots"][side]
        return wires[m][f'q{modules[m]["ions"][slot]}']

    for event, ops in pulse_events(run, modules, prepared, graph, starts):
        if event["kind"] == "factory":
            job = run["jobs"][event["job"]]
            for q in job["gate"]["wires"]:
                if not state.is_zero(work(job, run["machine"]["homes"][q])):
                    raise ValueError("factory received a dirty work ion")
        for op in ops:
            state.pulse(**op)
        operations += len(ops)
        if event["kind"] == "reset":
            if not state.is_zero(work(run["jobs"][event["job"]], event["module"])):
                raise ValueError("native reset left a dirty work ion")
            returns += 1
    state.check_source(input_gates(run))
    return {"referenceStabilizers": 2 * data, "cleanReturns": returns, "nativeOperations": operations,
            "uniformReadouts": state.reads, "workIons": width - data}


def digest(value):
    return hashlib.sha256(run_bytes(value)).hexdigest()


def endpoint_layout(run, modules):
    return [{"module": m, "ports": list(modules[m]["layout"].ports[:run["machine"]["slots"][m]]),
             "gateSites": [modules[m]["layout"].gate]}
            for m in sorted(modules)]


def pulse_witness(run, modules, prepared, graph, starts):
    """Bind the native instructions, sampled projectors and Bell preparations to clock events."""
    data_width = len(run["machine"]["homes"])
    width, wires = register_layout(run, modules, references=False)
    work = [None] * (width - data_width)
    for m, mod in modules.items():
        for slot, ion in mod["ions"].items():
            work[wires[m][f"q{ion}"] - data_width] = [m, slot]
    decoded = {e["key"]: ops for e, ops in pulse_events(run, modules, prepared, graph, starts)}
    packets = [{"key": e["key"], "ops": decoded[e["key"]]} for e in graph["nodes"]]
    return {"clock": graph, "starts": starts, "work": work, "packets": packets}


def concurrency_profile(graph, starts):
    """Count simultaneous factories and pulses from their half-open physical clock intervals."""
    changes = {}
    for event, start in zip(graph["nodes"], starts, strict=True):
        if event["kind"] not in ("factory", "gate"):
            continue
        column = int(event["kind"] == "gate")
        for time, delta in ((start, 1), (start + event["ns"], -1)):
            changes.setdefault(time, [0, 0])[column] += delta
    prior = factories = gates = overlap = peak_gates = peak_pairs = 0
    for time, (df, dg) in sorted(changes.items()):
        if factories and gates:
            overlap += time - prior
        factories += df
        gates += dg
        peak_gates = max(peak_gates, gates)
        peak_pairs = max(peak_pairs, factories)
        prior = time
    return dict(factoryPulseOverlapNs=overlap, peakNativeGates=peak_gates, peakBellPairs=peak_pairs)


def concurrency(graph, starts):
    profile = concurrency_profile(graph, starts)
    return profile["factoryPulseOverlapNs"], profile["peakNativeGates"]


def price_factory_history(policies, run):
    """Timing sensitivity at fixed pulse branches and issue orders, varying only factory waits."""
    durations = {i: sum(a["durationNs"] for a in j["prep"]["attempts"])
                 for i, j in enumerate(run["jobs"]) if j["prep"]}
    result = {}
    for policy, record in policies.items():
        witness = record["witness"]
        original = witness["circuit"]
        if run["machine"] != original["machine"] or run["sourceGates"] != original["sourceGates"]:
            raise ValueError("factory history belongs to another circuit or design")
        order = [dict(e, ns=durations[e["job"]]) if e["kind"] == "factory" else e for e in witness["nodes"]]
        (data, returned), _ = price_order(order, estimate=False)
        result[policy] = {"dataReadyNs": data, "allReturnedNs": returned}
    return {"factoryDurationsNs": durations, "policies": result}


def factory_trials(policies, runs):
    trials = []
    for run in runs:
        trial = {"seed": run["seed"], "status": run["status"]}
        if run["status"] == "completed":
            trial.update(price_factory_history(policies, run))
        trials.append(trial)
    return trials


def check_issue_order(policies, saved=None):
    names = ("on-demand", "route-aware")
    witness = {"policies": [{"nodes": policies[p]["witness"]["nodes"], "starts": policies[p]["receipt"]["starts"]}
                            for p in names]}
    proof = certify(witness, checker=OPTIMAL_CLOCK) if saved is None else saved
    if (proof["run_sha256"] != digest(witness) or proof["checker_sha256"] != checker_hash(OPTIMAL_CLOCK) or
            proof["theorem"] != "QCCD.Distributed.OptimalClock.admitted_earliest" or proof["policies"] != len(names) or
            any(proof["qccdcert"] != policies[p]["receipt"]["qccdcert"] for p in names)):
        raise ValueError("earliest-start proof disagrees with the physical issue orders")
    return proof


def check_retry_timings(policies, trials, saved=None):
    names = ("on-demand", "route-aware")
    fields = ("key", "ns", "parents", "locks", "kind", "job")
    plans = [[{k: e.get(k) for k in fields} for e in policies[p]["witness"]["nodes"]] for p in names]
    if any(t["status"] not in ("completed", "timeout") for t in trials):
        raise ValueError("unknown factory trial outcome")
    samples = [{"seed": t["seed"], "durations": sorted((int(j), ns) for j, ns in t["factoryDurationsNs"].items()),
                "expected": [[t["policies"][p]["dataReadyNs"], t["policies"][p]["allReturnedNs"]] for p in names]}
               for t in trials if t["status"] == "completed"]
    witness = {"plans": plans, "trials": samples}
    proof = certify(witness, checker=RETRY_CLOCK) if saved is None else saved
    if (proof["run_sha256"] != digest(witness) or proof["checker_sha256"] != checker_hash(RETRY_CLOCK) or
            proof["theorem"] != "QCCD.Distributed.RetryClock.retry_sound" or
            proof["causalityTheorem"] != "QCCD.Distributed.RetryClock.issue_causal" or
            proof["plans"] != len(names) or proof["trials"] != len(samples) or
            any(proof["qccdcert"] != policies[p]["receipt"]["qccdcert"] for p in names)):
        raise ValueError("retry timing proof disagrees with the issue order, factory durations or reported times")
    return dict(proof, issueOrder=check_issue_order(policies, saved["issueOrder"] if saved is not None else None))


def study(run, targets, *, flight_ns=DEFAULT_FLIGHT_NS, saved=None, transport_sites=None):
    modules, original = replay_targets(run, targets)
    policies = {}
    for policy in ("on-demand", "route-aware"):
        graph, starts, prepared, audits, repairs = schedule(
            run, modules, original, prefetch=policy == "route-aware", flight_ns=flight_ns,
            transport_sites=transport_sites)
        graph.update(circuit=run, layout=endpoint_layout(run, modules), targetsSha256=digest(targets))
        cert = certify(graph, checker=SHARED_CLOCK) if saved is None else saved[policy]["receipt"]
        if (cert["run_sha256"] != digest(graph) or cert["starts"] != starts or
                cert["checker_sha256"] != checker_hash(SHARED_CLOCK, run["machine"]) or
                any(t["compiler"] != cert["qccdcert"] for t in targets.values())):
            raise ValueError("shared-clock certificate disagrees with the physical events or compiler")
        simulation = simulate(run, modules, prepared, graph, starts)
        if cert["leases"] != simulation["cleanReturns"]:
            raise ValueError("quantum replay and clock disagree on released slots")
        pulse_input = pulse_witness(run, modules, prepared, graph, starts)
        if saved is None:
            pulse_receipt = certify(pulse_input, checker=CONTINUOUS_BRANCH)
        else:
            pulse_receipt = saved[policy]["pulseCertificate"]
        if (pulse_receipt["run_sha256"] != digest(pulse_input) or
                pulse_receipt["checker_sha256"] != checker_hash(CONTINUOUS_BRANCH) or
                pulse_receipt["qccdcert"] != cert["qccdcert"] or
                pulse_receipt.get("theorem") != "QCCD.Distributed.ContinuousComposition.certified_branch" or
                pulse_receipt["sourceGates"] != len(run["sourceGates"]) or
                pulse_receipt["pulses"] != simulation["nativeOperations"]):
            raise ValueError("pulse certificate disagrees with native targets or their physical clock")
        entries = [{"module": m, "instruction": ins.id, "startUs": row["t0"], "budget": audit["budget"],
                    "quanta": {q: row["at_start"][q] for q in pair}}
                   for m, (timed, audit) in sorted(audits.items())
                   for ins, row in zip(timed, audit["trace"], strict=True) if ins.gate == "MS"
                   for pair in ins.pairs]
        overlap, peak = concurrency(graph, starts)
        ends = [(e["kind"], s + e["ns"]) for e, s in zip(graph["nodes"], starts, strict=True)]
        summary = {"events": len(ends), "modules": len(modules), "insertedCools": repairs,
                   "checkedMS": len(entries), "factoryPulseOverlapNs": overlap, "peakConcurrentPulses": peak,
                   "maxMSGateEntryQuanta": max((max(e["quanta"].values()) for e in entries), default=0),
                   "allReturnedNs": max((end for _, end in ends), default=0),
                   "dataReadyNs": max((end for k, end in ends if k == "done"), default=0), **simulation}
        policies[policy] = {"witness": graph, "receipt": cert, "summary": summary, "gateEntries": entries,
                            "pulseCertificate": pulse_receipt, "packets": pulse_input["packets"],
                            "work": pulse_input["work"]}
        if saved is not None and policies[policy] != saved[policy]:
            raise ValueError(f"saved {policy} execution differs from replay")
    return policies, prepared


def raw_witness(executions, policies, devices=None):
    branches = []
    for name in ("on-demand", "route-aware"):
        p = policies[name]
        branches.append(dict(clock=p["witness"], starts=p["receipt"]["starts"], work=p["work"], packets=p["packets"]))
    witness = {"executions": [{"module": int(m), "execution": executions[m]} for m in sorted(executions, key=int)],
               "branches": branches}
    if devices is not None:
        if set(devices) != set(executions):
            raise ValueError("endpoint devices do not cover the raw programs")
        witness["devices"] = [dict(devices[m], module=int(m)) for m in sorted(devices, key=int)]
    return witness


def check_raw(executions, policies, targets, saved=None, *, devices=None):
    if set(executions) != set(targets):
        raise ValueError("raw QCCDCert programs do not cover the participating modules")
    witness = raw_witness(executions, policies, devices)
    checker = RAW_EXECUTION if devices is None else ROUTED_HANDOFF
    proof = replay_receipt(witness, checker, saved)
    if (proof["run_sha256"] != digest(witness) or proof["checker_sha256"] != checker_hash(checker) or
            any(proof["qccdcert"] != t["compiler"] for t in targets.values()) or
            proof["branchPulses"] != [policies[p]["pulseCertificate"]["pulses"] for p in ("on-demand", "route-aware")] or
            proof["theorem"] != policies["route-aware"]["pulseCertificate"]["theorem"] or
            proof.get("pulseTheorem") != "QCCD.Distributed.RawPulseSemantics.pulse_sound" or
            proof["modules"] != len(targets) or
            proof["rawInstructions"] != sum(len(v["instructions"]) for v in executions.values())):
        raise ValueError("raw execution certificate disagrees with the programs, compiler or scheduled pulses")
    if devices is not None:
        if (proof.get("factoryTheorem") != "QCCD.Distributed.FactoryHandoff.delivery_sound" or
                proof.get("ownershipTheorem") != "QCCD.Distributed.FactoryHandoff.owner_unique" or
                proof.get("routingTheorem") != "QCCD.Distributed.RoutedHandoff.module_sound" or
                proof.get("handoffTheorem") != "QCCD.Distributed.RoutedHandoff.routed_delivery_sound"):
            raise ValueError("incomplete routed handoff certificate")
        for name, row in zip(("on-demand", "route-aware"), proof["handoffs"], strict=True):
            if row["roundTrips"] != policies[name]["summary"]["cleanReturns"] or row["roundTrips"] != 2*row["pairs"]:
                raise ValueError("routed handoffs disagree with the simulated returns")
    return proof


def write_study(path, run, targets, *, flight_ns=DEFAULT_FLIGHT_NS):
    executions = {m: t["execution"] for m, t in targets.items() if "execution" in t}
    devices = {m: t["design"] for m, t in targets.items() if "design" in t}
    targets = {m: {k: v for k, v in t.items() if k not in ("execution", "design")} for m, t in targets.items()}
    if devices and set(devices) != set(executions):
        raise ValueError("endpoint devices do not cover the raw programs")
    logical = certify(run, circuit=True)
    paths = transport_reservations(executions, devices or None)
    policies, _ = study(run, targets, flight_ns=flight_ns, transport_sites=paths)
    raw = check_raw(executions, policies, targets, devices=devices or None) if executions else None
    endpoints = (certify_endpoints(run, with_endpoint_hardware(targets, executions, devices),
                                   clock=endpoint_clock(policies["route-aware"])) if devices else None)
    network = (certify_network(run, with_endpoint_hardware(targets, executions, devices),
                               endpoint_clock(policies["route-aware"])) if devices else None)
    path = Path(path)
    with TemporaryDirectory(dir=path.parent) as scratch:
        new = Path(scratch) / path.name
        with ZipFile(new, "w", compression=ZIP_DEFLATED) as archive:
            archive.writestr("logical-certificate.json", run_bytes(logical))
            archive.writestr("run.json", run_bytes(run))
            archive.writestr("targets.json", run_bytes(targets))
            archive.writestr("flight-ns.json", run_bytes(flight_ns))
            for name, record in policies.items():
                archive.writestr(name + ".json", run_bytes(record))
            if raw is not None:
                archive.writestr("raw-executions.json", run_bytes(executions))
                archive.writestr("raw-certificate.json", run_bytes(raw))
                if devices:
                    archive.writestr("endpoint-devices.json", run_bytes(devices))
                    archive.writestr("endpoint-semantics.json", run_bytes(endpoints))
                    archive.writestr("network-semantics.json", run_bytes(network))
        new.replace(path)
    return {k: v["summary"] for k, v in policies.items()}


def read_study(path, run=None, *, recheck=False):
    with ZipFile(path) as archive:
        archived_run = json.loads(archive.read("run.json"))
        if run is not None and run != archived_run:
            raise ValueError("shared-clock archive belongs to a different circuit")
        run = archived_run
        targets = json.loads(archive.read("targets.json"))
        logical = json.loads(archive.read("logical-certificate.json"))
        if (logical["run_sha256"] != digest(run) or logical["checker_sha256"] != checker_hash(witness=run["machine"]) or
                any(t["compiler"] != logical["qccdcert"] for t in targets.values())):
            raise ValueError("stale logical schedule or compiler fingerprint")
        saved = {p: json.loads(archive.read(p + ".json")) for p in ("on-demand", "route-aware")}
        flight_ns = json.loads(archive.read("flight-ns.json"))
        members = set(archive.namelist())
        if ("raw-executions.json" in members) != ("raw-certificate.json" in members):
            raise ValueError("incomplete raw execution archive")
        raw = executions = devices = None
        endpoints = None
        network = None
        if "network-semantics.json" in members:
            if "endpoint-semantics.json" not in members:
                raise ValueError("shared-register proof requires the endpoint hardware")
            network = json.loads(archive.read("network-semantics.json"))
        if "endpoint-semantics.json" in members:
            if "endpoint-devices.json" not in members:
                raise ValueError("endpoint semantics require the original devices")
            endpoints = json.loads(archive.read("endpoint-semantics.json"))
        if "endpoint-devices.json" in members:
            devices = json.loads(archive.read("endpoint-devices.json"))
            if "raw-certificate.json" not in members or not isinstance(devices, dict):
                raise ValueError("incomplete routed handoff archive")
        if "raw-certificate.json" in members:
            raw = json.loads(archive.read("raw-certificate.json"))
            executions = json.loads(archive.read("raw-executions.json"))
            if not isinstance(raw, dict) or not isinstance(executions, dict):
                raise ValueError("invalid raw execution archive")
    paths = transport_reservations(executions, devices)
    if recheck:
        if certify(run, circuit=True) != logical:
            raise ValueError("logical certificate differs from fresh Lean verification")
        policies, prepared = study(run, targets, flight_ns=flight_ns, transport_sites=paths)
        for name, old in saved.items():
            current = policies[name]
            # Original shared-clock archives predate the pulse checker. Verify their complete
            # original payload and generate the new quantum evidence from their raw targets.
            if set(old) == {"witness", "receipt", "summary", "gateEntries"}:
                current = {field: current[field] for field in old}
            if current != old:
                raise ValueError(f"archived {name} result differs from fresh verification")
    else:
        if any("pulseCertificate" not in record for record in saved.values()):
            raise ValueError("this archive needs check-shared-clock to generate its pulse proof")
        policies, prepared = study(run, targets, flight_ns=flight_ns, saved=saved, transport_sites=paths)
    if raw is not None:
        result = check_raw(executions, policies, targets, saved=None if recheck else raw, devices=devices)
        if not receipt_matches(raw, result, RAW_EXECUTION if devices is None else ROUTED_HANDOFF):
            raise ValueError("archived raw certificate differs from fresh Lean verification")
        for record in policies.values():
            record["rawCertificate"] = result
    if endpoints is not None:
        result = certify_endpoints(run, with_endpoint_hardware(targets, executions, devices),
                                   cached=None if recheck else endpoints, clock=endpoint_clock(policies["route-aware"]))
        if result != endpoints:
            raise ValueError("endpoint interactions differ from fresh Lean verification")
        policies["route-aware"]["endpointSemantics"] = result
    if network is not None:
        result = certify_network(run, with_endpoint_hardware(targets, executions, devices),
                                 endpoint_clock(policies["route-aware"]), cached=None if recheck else network)
        if not receipt_matches(network, result, NETWORK_SEMANTICS):
            raise ValueError("shared-register program differs from fresh Lean verification")
        policies["route-aware"]["networkSemantics"] = result
    return targets, policies, prepared
