"""Compile and execute a feedback controller over continuous QCCDCert module programs."""
from __future__ import annotations

import hashlib
import itertools
import json
import math
import random
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from ..cost import corrected_model
from .admission import (
    ADAPTIVE, NATIVE_BRANCH, NATIVE_CLOCK, ONLINE, SLOT_REUSE, TIMEOUT, certify, checker_hash,
    receipt_matches, replay_receipt, run_bytes, verification_session,
)
from .circuit import MEAN_PAIR_NS, compile_circuit, describe, plan, validate_machine
from .calibrations import link_designs
from .circuit_replay import check_inputs
from .continuous import (
    exact_input,
    native_output,
    native_route_groups,
    optimize_native,
    physical_graph,
    replay_targets,
    target_transport_sites,
)
from .factory import CYCLE_NS, SERIAL_FIXED_US, sample_attempt
from .feedback_placement import compile_branch_programs, verify_branch_placements
from .handoff import DEFAULT_FLIGHT_NS

LEGACY_CONTROLLER_HASH = "f38c07a54e990e14a2bb454d2bdb81d83da7a6e5f3c9a49bf4eb9fbccd767bac"
LINKED_BANK = "qccd.linked-controller-bank.v1"
ORDER_THEOREM = "QCCD.Distributed.TimeoutExecution.owner_ready_before_use"


def _calibration_index(mapping, index):
    if type(index) is not int or not 0 <= index < len(mapping):
        raise ValueError("instruction references an undeclared calibration")
    return mapping[index]

def digest(value):
    return hashlib.sha256(run_bytes(value)).hexdigest()


def scenario_template(run):
    """Fix placement, slot choice and resource order using the compiler's expected-cost plan."""
    width = check_inputs(run)
    machine = run["machine"]
    ops, critical = describe(machine, run["sourceGates"], validate_machine(machine, width))
    _, predictions, winner = plan(machine, ops, critical)
    template = deepcopy(run)
    remote = []
    for i, (job, (start, end, prep)) in enumerate(zip(template["jobs"], predictions[winner][1], strict=True)):
        job.update(startNs=start, endNs=end)
        if prep is not None:
            job["prep"].update(prep)
            remote.append(i)
    return template, remote


def scenarios(run, limit):
    template, remote = scenario_template(run)
    if 8**len(remote) > limit:
        raise ValueError(f"online synthesis needs {8**len(remote)} outcome assignments (limit {limit})")
    for bits in itertools.product((False, True), repeat=3*len(remote)):
        branch = deepcopy(template)
        observations = {}
        for pos, i in enumerate(remote):
            negative, m1, m2 = bits[3*pos:3*pos+3]
            job = branch["jobs"][i]
            signs = job["prep"]["attempts"][-1]["signs"]
            signs[1] = -signs[0] if negative else signs[0]
            job.update(negative=negative, m1=m1, m2=m2)
            observations.update({f"pair/{i}": negative, f"m1/{i}": m1, f"m2/{i}": m2})
        yield branch, observations


def target_bank(run, folder, limit):
    cases = [branch for branch, _ in scenarios(run, limit)]
    if run["machine"].get("endpointRouting") == "place-and-route":
        from .local_feedback import compile_local_bank, outcome_keys, selected

        bank = compile_local_bank(run, folder, limit)
        bindings = [{m: digest(target) for m, target in selected(bank, outcome_keys(case)).items()} for case in cases]
        return dict(format=LINKED_BANK, pool=bank["pool"], bindings=bindings, feedbackPlacement=bank["feedbackPlacement"])
    bank = compile_branch_programs(cases, folder, run["machine"].get("endpointRouting", "greedy-first"))
    linked = bind_devices(bank)
    if "feedbackPlacement" in bank:
        linked["feedbackPlacement"] = bank["feedbackPlacement"]
    return linked


def bind_devices(bank):
    """Link branch-local calibration references against one device per physical module."""
    pool, bindings = {}, [{} for _ in bank["bindings"]]
    for m in bank["bindings"][0]:
        refs = list(dict.fromkeys(row[m] for row in bank["bindings"]))
        common, maps = link_designs(bank["pool"][ref]["design"] for ref in refs)
        programs = {}
        for ref, (gate_ids, profile_ids) in zip(refs, maps, strict=True):
            target = bank["pool"][ref]
            execution = deepcopy(target["execution"])
            for ins in execution["instructions"]:
                if "pulse" in ins:
                    p = ins["pulse"]
                    p["calibration"] = _calibration_index(gate_ids, p["calibration"])
                elif "broadcast" in ins:
                    p = ins["broadcast"]
                    p["profile"] = _calibration_index(profile_ids, p["profile"])
                    p["calibrations"] = [_calibration_index(gate_ids, i) for i in p["calibrations"]]
            programs[ref] = execution
        linked = {}
        for ref in refs:
            target = dict(bank["pool"][ref], controllerExecution=programs[ref], controllerDesign=common)
            linked[ref] = digest(target)
            pool[linked[ref]] = target
        for row, out in zip(bank["bindings"], bindings, strict=True):
            out[m] = linked[row[m]]
    return {"format": LINKED_BANK, "pool": pool, "bindings": bindings}


def device_operation(raw):
    """Origins identify source statements and are absent from the device wire format."""
    op = deepcopy(raw)
    if "pulse" in op:
        op["pulse"]["operation"].pop("origin")
    elif "readout" in op:
        op["readout"].pop("origin")
    elif "pump" in op:
        op["pump"].pop("origin")
    return op


def public_graph(branch, targets, flight_ns, *, shared_placement=False):
    modules, prepared = replay_targets(branch, targets, shared_placement=shared_placement)
    nodes = physical_graph(branch, modules, prepared, network_lookahead=True, flight_ns=flight_ns,
                           transport_sites=target_transport_sites(targets))
    names = {k: k for k in nodes}
    operations = {}
    hardware = {}
    for m, (prog, _) in prepared.items():
        raw = targets[str(m)].get("controllerExecution")
        for pos, ins in enumerate(prog.instructions):
            key = f"local/{m}/{ins.id}"
            names[key] = f"lane/{m}/{pos}"
            payload = ins.to_json()
            del payload["id"]
            payload.pop("meta", None)  # compiler provenance is not sent to the device
            operations[key] = payload
            if raw is not None and ins.type != "cool":
                hardware[key] = ({"initial": raw["initial"]} if ins.type == "init" else
                                 device_operation(raw["instructions"][ins.id-1]))
    commands, original = {}, {}
    planning_nodes = {k: dict(n, ns=MEAN_PAIR_NS) if n["kind"] == "factory" else n for k, n in nodes.items()}
    preference, _ = optimize_native(planning_nodes)
    for node in preference["nodes"]:
        k = node["key"]
        public = names[k]
        command = {"key": public, "kind": node["kind"], "locks": node["locks"],
                   "parents": sorted(names[p] for p in node["parents"])}
        if node["kind"] != "factory":
            command["ns"] = node["ns"]
        if k in operations:
            command["instruction"] = operations[k]
        if k in hardware:
            command["hardware"] = hardware[k]
        if node["kind"] == "factory" and hardware:
            job = branch["jobs"][node["job"]]
            command["slots"] = [[branch["machine"]["homes"][q], slot]
                                for q, slot in zip(job["gate"]["wires"], job["prep"]["slots"], strict=True)]
        commands[public] = command
        original[public] = nodes[k]
    return commands, original, modules, prepared


def synthesize(graphs, assignments):
    """Post common commands in advance, for execution when dependencies and locks clear."""
    pool, interned, stages = [], {}, []
    ranks = [{k: pos for pos, k in enumerate(g)} for g in graphs]
    # Different compiler paths can impose different dependencies on an identical pulse.
    # The common command must honor all of them.
    signatures = [{k: run_bytes({a: v for a, v in cmd.items() if a != "parents"})
                   for k, cmd in g.items()} for g in graphs]

    def build(cases, posted, observed, ends, free):
        posted, ends, free = posted.copy(), ends.copy(), free.copy()
        stage = {"issue": [], "watch": None, "zero": 0, "one": 0}
        idx = len(stages)
        stages.append(stage)
        first = cases[0]
        floor = max((ends[k] for k in observed), default=0)
        while True:
            ready = []
            for k, cmd in graphs[first].items():
                if k in posted or any(signatures[c].get(k) != signatures[first][k] for c in cases):
                    continue
                parents = {p for c in cases for p in graphs[c][k]["parents"]}
                if not parents <= posted.keys():
                    continue
                time = max([floor, *(ends[p] for p in parents), *(free.get(l, 0) for l in cmd["locks"])])
                ready.append((time, max(ranks[c][k] for c in cases), k, parents))
            if not ready:
                break
            start, _, k, parents = min(ready)
            cmd = dict(graphs[first][k], parents=sorted(parents))
            sig = run_bytes(cmd)
            if sig not in interned:
                interned[sig] = len(pool)
                pool.append(cmd)
            posted[k] = interned[sig]
            stage["issue"].append(posted[k])
            ends[k] = start + cmd.get("ns", MEAN_PAIR_NS)
            free.update(dict.fromkeys(cmd["locks"], ends[k]))
        pending = set(assignments[first]).intersection(posted).difference(observed)
        if pending:
            watch = min(pending, key=lambda k: (ends[k], k))
            stage["watch"] = posted[watch]
            for bit, child in ((False, "zero"), (True, "one")):
                subset = [c for c in cases if assignments[c][watch] == bit]
                if not subset:
                    raise ValueError(f"missing outcome for {watch}")
                stage[child] = build(subset, posted, observed | {watch}, ends, free)
        elif len(cases) != 1 or posted.keys() != graphs[first].keys():
            raise ValueError("native programs diverge before a distinguishing observation is available")
        return idx

    build(list(range(len(graphs))), {}, set(), {}, {})
    return {"commands": pool, "stages": stages}


def controller(policy):
    """Yield a block of reservations and its awaited completion. Accept one tagged bit at a time."""
    index = 0
    seen = set()
    while True:
        if type(index) is not int or not 0 <= index < len(policy["stages"]) or index in seen:
            raise ValueError("invalid feedback transition")
        seen.add(index)
        stage = policy["stages"][index]
        watch = stage["watch"]
        tag = None if watch is None else policy["commands"][watch]["key"]
        reply = yield stage["issue"], tag
        if tag is None:
            return
        if not isinstance(reply, tuple) or len(reply) != 2 or reply[0] != tag or type(reply[1]) is not bool:
            raise ValueError(f"expected a delivered Boolean observation for {tag}")
        index = stage["one" if reply[1] else "zero"]


@dataclass(frozen=True)
class Exhausted:
    duration_ns: int


class FactoryStop(Exception):
    def __init__(self, time, failed, rows, observations):
        super().__init__(*failed)
        self.time = time
        self.failed = failed
        self.rows = rows
        self.observations = observations


def execute(policy, duration, receive):
    """Discrete-event backend. Device completions supply variable durations and feedback.

    Reservations on each lock execute FIFO. A board may buffer a reply that completes before
    it is requested. Only the simulator sees the future calendar, never the controller.
    """
    driver = controller(policy)
    block, watch = next(driver)
    finish, free, issued, observations, rows = {}, {}, [], [], []
    floor = 0
    failures = {}
    while True:
        for command_id in block:
            cmd = policy["commands"][command_id]
            key = cmd["key"]
            if key in finish or any(p not in finish for p in cmd["parents"]):
                raise ValueError(f"invalid reservation for {key}")
            start = max([floor, *(finish[p] for p in cmd["parents"]), *(free.get(l, 0) for l in cmd["locks"])])
            ns = duration(key) if cmd["kind"] == "factory" else cmd["ns"]
            failed = isinstance(ns, Exhausted)
            if failed:
                ns = ns.duration_ns
            if type(ns) is not int or ns < 0:
                raise ValueError(f"invalid duration for {key}")
            finish[key] = start + ns
            if failed:
                if ns == 0:
                    raise ValueError("an exhausted factory must spend time on its attempts")
                failures[key] = finish[key]
            free.update(dict.fromkeys(cmd["locks"], finish[key]))
            rows.append({"command": command_id, "start": start, "finish": finish[key]})
            issued.append((cmd, tuple(tag for tag, _ in observations)))
        if watch is not None and (watch not in finish or any(tag == watch for tag, _ in observations)):
            raise ValueError("feedback requires a fresh, submitted observer")
        if failures:
            cut = min(failures.values())
            if watch is None or max(floor, finish[watch]) >= cut:
                raise FactoryStop(cut, [k for k, end in failures.items() if end == cut], rows, observations)
        if watch is None:
            return issued, rows, observations
        floor = max(floor, finish[watch])
        bit = receive(watch, floor)
        block, next_watch = driver.send((watch, bit))
        observations.append((watch, bit))
        watch = next_watch


def factory_sampler(seed, attempt_limit, profiles=None):
    """Independent per-request factories and the feedback bits read after their heralds."""
    if type(attempt_limit) is not int or attempt_limit < 1:
        raise ValueError("attempt limit must be positive")
    signs, detectors, histories = {}, {}, {}

    def prepare(key):
        job = key.split("/")[1]
        rng = random.Random(f"qccd-serial-factory/{seed}/{job}")
        elapsed = 0
        histories[key] = []
        limit, fractions = profiles[key] if profiles is not None else (attempt_limit, None)
        for _ in range(limit):
            attempt = sample_attempt(rng, good_fractions=fractions)
            ns = round(sum(attempt["cycles"]) * CYCLE_NS) + 1000 * SERIAL_FIXED_US
            histories[key].append({"durationNs": ns, "targets": attempt["targets"], "signs": attempt["signs"]})
            elapsed += ns
            if attempt["targets"] == [1, 1]:
                signs[key] = attempt["signs"][0] != attempt["signs"][1]
                detectors[job] = rng
                return elapsed
        return Exhausted(elapsed)

    def receive(key, time):
        kind, job = key.split("/")
        if kind == "pair":
            return signs[key]
        return bool(detectors[job].randrange(2))

    return prepare, receive, histories


def sample_online(policy, seed, *, attempt_limit=64):
    """Run a saved policy against fresh serial factories and uniformly random protocol bits."""
    prepare, receive, histories = factory_sampler(seed, attempt_limit)
    try:
        _, rows, seen = execute(policy, prepare, receive)
    except FactoryStop as stop:
        return _timeout_report(policy, stop, histories, attempt_limit)
    gates, intervals = {}, {}
    for row in rows:
        command = policy["commands"][row["command"]]
        if command["kind"] == "done":
            gates[command["key"]] = row["finish"]
        elif command["kind"] == "factory":
            intervals[command["key"]] = {"startNs": row["start"], "acceptedNs": row["finish"]}
    return {"status": "completed", "attempts": {k: len(v) for k, v in histories.items()}, "bits": dict(seen),
            "factoryIntervals": intervals, "gateReadyNs": gates, "dataReadyNs": max(gates.values(), default=0),
            "allReturnedNs": max((r["finish"] for r in rows), default=0)}


def _timeout_report(policy, stop, histories, limit):
    events, factories, gates = [], {}, {}
    for row in stop.rows:
        cmd = policy["commands"][row["command"]]
        key, start, end = cmd["key"], row["start"], row["finish"]
        event = {"command": row["command"], "key": key, "state": "queued"}
        if start < stop.time:
            event.update(startNs=start, state="inFlight")
            if end <= stop.time:
                event.update(finishNs=end, state="failed" if key in stop.failed else "completed")
                if cmd["kind"] == "done":
                    gates[key] = end
            if cmd["kind"] == "factory":
                t, finished = start, []
                for attempt in histories[key]:
                    t += attempt["durationNs"]
                    if t > stop.time:
                        break
                    finished.append(attempt)
                factories[key] = finished
        events.append(event)
    return {"status": "timeout", "factory": stop.failed[0], "failedFactories": stop.failed,
            "attemptLimit": limit, "stoppedNs": stop.time, "factoryReadouts": factories, "events": events,
            "gateReadyNs": gates, "replies": [{"key": k, "bit": b} for k, b in stop.observations]}


def execution_inputs(run, bank, limit, flight_ns):
    from .shared_clock import endpoint_layout, pulse_witness, simulate, thermal_replay

    cases = list(scenarios(run, limit))
    if any(digest(v) != k for k, v in bank["pool"].items()):
        raise ValueError("invalid online module target fingerprint")
    shared = "feedbackPlacement" in bank
    verify_branch_placements(bank, (b for b, _ in cases), run["machine"].get("endpointRouting"), linked=True)
    paths, graphs = [], []
    for (branch, _), refs in zip(cases, bank["bindings"], strict=True):
        targets = {m: bank["pool"][k] for m, k in refs.items()}
        cmds, native, modules, prepared = public_graph(branch, targets, flight_ns, shared_placement=shared)
        paths.append((native, modules, prepared))
        graphs.append(cmds)
    policy = synthesize(graphs, [obs for _, obs in cases])
    runs, clocks, semantics, summary, leaves = [], [], [], [], []
    devices, programs = {}, {}
    linked = bank.get("format") == LINKED_BANK or any("controllerExecution" in t for t in bank["pool"].values())
    if linked:
        model = corrected_model()
    for (branch, bits), (native, modules, prepared), cmds, refs in zip(cases, paths, graphs, bank["bindings"], strict=True):
        issued, rows, observations = execute(policy, lambda k, nodes=native: nodes[k]["ns"],
                                             lambda k, t, outcomes=bits: outcomes[k])
        if {cmd["key"] for cmd, _ in issued} != native.keys() or dict(observations) != bits:
            raise ValueError("controller did not cover the physical branch")
        order = []
        ancestors = {}
        for cmd, guards in issued:
            k = cmd["key"]
            expected = cmds[k]
            if (dict(cmd, parents=expected["parents"]) != expected or
                    not set(expected["parents"]) <= set(cmd["parents"])):
                raise ValueError("issued command differs from its compiled native target")
            parents = set(cmd["parents"])
            inherited = set().union(*(ancestors[p] for p in parents)) if linked else set()
            parents.update(set(guards) - inherited)
            if linked:
                ancestors[k] = parents.union(*(ancestors[p] for p in parents))
            order.append(dict(native[k], parents=sorted(native[p]["key"] for p in parents)))
        witness = {"nodes": order, "sourceSha256": digest(branch)}
        starts = [r["start"] for r in rows]
        exact = exact_input(branch, modules, prepared, witness, starts)
        if exact is None and not linked:
            raise ValueError("online native certification requires the supported exact quarter-turn profile")
        if exact is None:
            sim = simulate(branch, modules, prepared, witness, starts)
        else:
            sim = {"processFidelity": native_output(branch, modules, prepared, witness, starts)["processFidelity"]}
        commands_by_key = {policy["commands"][r["command"]]["key"]: r["command"] for r in rows}
        runs.append({"events": rows, "replies": [{"watch": commands_by_key[k], "bit": v} for k, v in observations]})
        if linked:
            audits = thermal_replay(prepared, witness, starts, {m: mod["layout"].arch for m, mod in modules.items()}, model)
            for m, (_, audit) in audits.items():
                if not audit["check"]["ok"]:
                    raise ValueError(f"feedback path {bits} exceeds the MS gate-entry thermal budget on module {m}")
            for m, ref in refs.items():
                target = bank["pool"][ref]
                design = target["controllerDesign"]
                if m in devices and devices[m] != design:
                    raise ValueError("physical device changes with feedback")
                devices[m] = design
                programs[ref] = target["controllerExecution"]
            full_clock = dict(witness, circuit=branch, layout=endpoint_layout(branch, modules))
            # Match the canonical JSON object key order before forming order-sensitive arrays.
            leaves.append({"run": runs[-1], "bindings": [[int(m), refs[m]] for m in sorted(refs)],
                           "branch": pulse_witness(branch, modules, prepared, full_clock, starts)})
        clocks.append(witness)
        semantics.append(exact)
        summary.append({"bits": bits, **sim,
                        "dataReadyNs": max((r["finish"] for r, n in zip(rows, order) if n["kind"] == "done"), default=0),
                        "allReturnedNs": max((r["finish"] for r in rows), default=0)})
    inputs = {"controller": {**policy, "runs": runs}, "clock": {"cases": clocks}}
    if all(model is not None for model in semantics):
        inputs["exact"] = {"cases": semantics}
    if linked:
        inputs["adaptive"] = {**policy, "source": run["sourceGates"], "machine": run["machine"], "cases": leaves,
                              "devices": [dict(devices[m], module=int(m)) for m in sorted(devices)], "programs": programs,
                              "flightNs": flight_ns, "layout": leaves[0]["branch"]["clock"]["layout"]}
    return policy, summary, inputs


def factory_order_proof(adaptive, original, saved=None):
    witness = {"adaptive": adaptive}
    if digest(adaptive) != original["run_sha256"]:
        raise ValueError("factory-order input differs from its physical controller")
    proof = replay_receipt(witness, TIMEOUT, saved)
    if (proof["run_sha256"] != digest(witness) or proof["checker_sha256"] != checker_hash(TIMEOUT) or
            proof["qccdcert"] != original["qccdcert"] or proof["retimingTheorem"] != ORDER_THEOREM or
            proof["guardedPaths"] != original["paths"]):
        raise ValueError("factory-order certificate differs from its physical controller")
    return proof


def slot_reuse_proof(adaptive, original, saved=None):
    proof = replay_receipt(adaptive, SLOT_REUSE, saved)
    if (proof["run_sha256"] != digest(adaptive) or proof["run_sha256"] != original["run_sha256"]
            or proof["checker_sha256"] != checker_hash(SLOT_REUSE) or proof["qccdcert"] != original["qccdcert"]
            or proof["paths"] != original["paths"]
            or proof["theorem"] != "QCCD.Distributed.SlotReuse.retimed_ownership"
            or proof["prefixTheorem"] != "QCCD.Distributed.SlotReuse.prefix_ownership"):
        raise ValueError("slot-reuse proof differs from the compiled feedback controller")
    return proof


@verification_session()
def study_online(run, bank, *, limit=64, flight_ns=DEFAULT_FLIGHT_NS, cached=None,
                 factory_order=True, slot_reuse=True):
    policy, summary, inputs = execution_inputs(run, bank, limit, flight_ns)
    runs = inputs["controller"]["runs"]
    receipts = {}
    checkers = [("controller", ONLINE), ("clock", NATIVE_CLOCK)]
    if "exact" in inputs:
        checkers.append(("exact", NATIVE_BRANCH))
    if "adaptive" in inputs:
        checkers.append(("adaptive", ADAPTIVE))
    for name, checker in checkers:
        receipt = replay_receipt(inputs[name], checker, None if cached is None else cached[name])
        if name == "controller" and "adaptive" not in inputs and receipt["checker_sha256"] == LEGACY_CONTROLLER_HASH:
            current = certify(inputs[name], checker=checker)
            if dict(current, checker_sha256=LEGACY_CONTROLLER_HASH) != receipt:
                raise ValueError("legacy controller differs from fresh Lean replay")
            receipt = current
        if (receipt["run_sha256"] != digest(inputs[name]) or receipt["checker_sha256"] != checker_hash(checker)
                or any(v["compiler"] != receipt["qccdcert"] for v in bank["pool"].values())):
            raise ValueError(f"stale online {name} receipt")
        receipts[name] = receipt
    if "adaptive" in inputs and (receipts["adaptive"]["paths"] != len(runs) or
            receipts["adaptive"]["theorem"] != "QCCD.Distributed.AdaptiveExecution.all_terminal_correct" or
            receipts["adaptive"]["completionTheorem"] != "QCCD.Distributed.AdaptiveExecution.terminates_for_all"):
        raise ValueError("incomplete adaptive execution proof")
    if factory_order and "adaptive" in inputs:
        receipts["factoryOrder"] = factory_order_proof(inputs["adaptive"], receipts["adaptive"],
                                                       None if cached is None else cached["factoryOrder"])
    if slot_reuse and "adaptive" in inputs:
        receipts["slotReuse"] = slot_reuse_proof(inputs["adaptive"], receipts["adaptive"],
                                                  None if cached is None else cached["slotReuse"])
    if ([c["starts"] for c in receipts["clock"]["cases"]] != [[e["start"] for e in r["events"]] for r in runs]
            or receipts["controller"]["paths"] != len(runs)
            or ("exact" in receipts and len(receipts["exact"]["cases"]) != len(runs))):
        raise ValueError("Lean replay differs from the online executions")
    return policy, summary, inputs, receipts


def save_study(path, run, bank, *, limit=64, flight_ns=DEFAULT_FLIGHT_NS):
    policy, rows, inputs, receipts = study_online(run, bank, limit=limit, flight_ns=flight_ns)
    path = Path(path)
    with TemporaryDirectory(dir=path.parent) as scratch:
        fresh = Path(scratch) / path.name
        with ZipFile(fresh, "w", compression=ZIP_DEFLATED) as archive:
            for name, doc in {"policy": policy, "run": run, "bank": bank, "branches": rows, "receipts": receipts,
                              "flight-ns": flight_ns, **{k+"-input": v for k, v in inputs.items()}}.items():
                archive.writestr(name+".json", run_bytes(doc))
        fresh.replace(path)
    return rows


def same_rows(a, b):
    """Two result tables say the same.  A simulated fidelity or probability may differ in its last
    digits from one Python version or operating system to the next; everything else is exact."""
    if isinstance(a, float) or isinstance(b, float):
        return isinstance(a, (int, float)) and isinstance(b, (int, float)) and math.isclose(a, b, rel_tol=1e-12)
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same_rows(v, b[k]) for k, v in a.items())
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(map(same_rows, a, b))
    return a == b


def read_study(path, run=None, compiler=None, *, recheck=False, design=None, branch_index=0):
    with ZipFile(path) as archive:
        def read(name):
            return json.loads(archive.read(name+".json"))
        receipts = read("receipts")
        archived_run = read("run")
        if (run is not None and run != archived_run or
                compiler is not None and receipts["controller"]["qccdcert"] != compiler):
            raise ValueError("stale online source or compiler")
        bank = read("bank")
        archived_rows = read("branches")
        if design is not None and not 0 <= branch_index < len(archived_rows):
            raise ValueError(f"feedback branch must be between 0 and {len(archived_rows)-1}")
        policy, rows, inputs, fresh = study_online(archived_run, bank, flight_ns=read("flight-ns"),
                                                   cached=None if recheck else receipts, limit=len(archived_rows),
                                                   factory_order="factoryOrder" in receipts,
                                                   slot_reuse="slotReuse" in receipts)
        expected = dict(receipts)
        if "adaptive" not in inputs and expected["controller"]["checker_sha256"] == LEGACY_CONTROLLER_HASH:
            expected["controller"] = dict(expected["controller"], checker_sha256=checker_hash(ONLINE))
        updated = {"adaptive": ADAPTIVE, "factoryOrder": TIMEOUT}
        if fresh.keys() != expected.keys() or any(not receipt_matches(expected[k], v, updated.get(k))
                                                  for k, v in fresh.items()):
            raise ValueError("archived online certificates differ from verification")
        if policy != read("policy") or not same_rows(rows, archived_rows) or any(v != read(k+"-input") for k, v in inputs.items()):
            raise ValueError("stale online controller evidence")
        if design is not None:
            from .continuous import render_machine_design, render_timed_modules

            branch, bits = next(itertools.islice(scenarios(archived_run, len(rows)), branch_index, None))
            targets = {m: bank["pool"][ref] for m, ref in bank["bindings"][branch_index].items()}
            _, prepared = replay_targets(branch, targets, shared_placement="feedbackPlacement" in bank)
            nodes = inputs["clock"]["cases"][branch_index]["nodes"]
            starts = fresh["clock"]["cases"][branch_index]["starts"]
            routing = [(m, sum(map(len, native_route_groups(targets[m]["execution"]))), proof["worstMoves"])
                       for m, proof in bank.get("feedbackPlacement", {}).items()]
            with TemporaryDirectory() as folder:
                clock = render_timed_modules(branch, targets, prepared, folder, nodes, starts)
                render_machine_design(branch, folder, clock, design, feedback=dict(
                    index=branch_index, count=len(rows), bits=bits, routing=routing))
        return policy, rows, fresh


def replay_study(path, run, compiler):
    policy, rows, _ = read_study(path, run, compiler)
    return policy, rows


def retry_study(path, seed, *, attempt_limit=64, saved=None):
    """Replay the shipped controller and target bank on a new finite factory history."""
    policy, _, original = read_study(path)
    if "adaptive" not in original:
        raise ValueError("fresh physical replay requires a linked device bank")
    observed = sample_online(policy, seed, attempt_limit=attempt_limit)
    result = {"seed": seed, "policySha256": digest(policy), **observed}
    if observed["status"] != "completed":
        with ZipFile(path) as archive:
            adaptive = json.loads(archive.read("adaptive-input.json"))
        if digest(adaptive) != original["adaptive"]["run_sha256"]:
            raise ValueError("stopped controller differs from the certified device bank")
        witness = {"adaptive": adaptive, "stop": observed}
        proof = replay_receipt(witness, TIMEOUT, saved)
        posted_ids = {e["key"]: e["command"] for e in observed["events"]}
        replies = [{"watch": posted_ids[r["key"]], "bit": r["bit"]} for r in observed["replies"]]
        compatible = sum(case["run"]["replies"][:len(replies)] == replies for case in adaptive["cases"])
        if (proof["run_sha256"] != digest(witness) or proof["checker_sha256"] != checker_hash(TIMEOUT) or
                proof["qccdcert"] != original["adaptive"]["qccdcert"] or
                proof["theorem"] != "QCCD.Distributed.TimeoutExecution.no_failed_ion_access" or
                proof["retimingTheorem"] != ORDER_THEOREM or proof["guardedPaths"] != original["adaptive"]["paths"] or
                proof["commands"] != len(observed["events"]) or proof["stoppedNs"] != observed["stoppedNs"] or
                not compatible or proof["compatiblePaths"] != compatible):
            raise ValueError("timeout certificate differs from the stopped controller")
        return dict(result, timeout=proof)
    with ZipFile(path) as archive:
        source = json.loads(archive.read("run.json"))
        bank = json.loads(archive.read("bank.json"))
        flight = json.loads(archive.read("flight-ns.json"))
    run = compile_circuit(source["source"], source["machine"], seed=seed, attempt_limit=attempt_limit)
    if run["status"] != "completed":
        raise ValueError("factory history disagrees with the controller run")
    rebuilt, rows, inputs = execution_inputs(run, bank, original["adaptive"]["paths"], flight)
    if rebuilt != policy:
        raise ValueError("new factory history changes the issued controller")
    matches = [row for row in rows if row["bits"] == observed["bits"]]
    if len(matches) != 1 or any(matches[0][k] != observed[k] for k in ("dataReadyNs", "allReturnedNs")):
        raise ValueError("new feedback trajectory disagrees with physical branch replay")
    witness = inputs["adaptive"]
    proof = replay_receipt(witness, ADAPTIVE, saved)
    if (proof["run_sha256"] != digest(witness) or proof["paths"] != len(rows) or
            any(proof[k] != original["adaptive"][k] for k in
                ("theorem", "completionTheorem", "devices", "sourceGates", "checker_sha256", "qccdcert"))):
        raise ValueError("adaptive proof differs from the controller or the fresh factory history")
    return dict(result, adaptive=proof)
