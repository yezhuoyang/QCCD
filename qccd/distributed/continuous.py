"""Compile, schedule and replay continuous per-module QCCDCert programs."""
from __future__ import annotations

import hashlib
import itertools
import json
import math
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from ..cert.driver import SPREAD, compile_for_machine, rules_for_machine
from ..cert.extensions import heat
from ..cert.machine import translate, waveforms
from ..cert.toolchain import find
from ..cost import corrected_model
from ..gadget.logic.statevec import SparseState
from ..ir.source_map import build as source_map
from ..verify import verify
from ..verify.replay import _resolve_participants
from ..viz.render import render_html
from .admission import (
    BRIDGE_NATIVE, CHRONOLOGICAL_HASH, LAYOUT_NETWORK, RETIMED_CHANNEL, receipt_matches, replay_receipt,
    ENDPOINT_SEMANTICS, NATIVE_BRANCH, NATIVE_CLOCK, NETWORK_BATCH, NETWORK_SEMANTICS, certify, checker_hash, run_bytes,
)
from .check import native_rotation
from .calibrations import link_designs, split_calibrations
from .circuit import JOINT_POLICIES, MEAN_PAIR_NS, factory_lock
from .circuit_replay import check_inputs, input_gates, local_gate
from .factory import branches
from .endpoints import PORTS as PORTS, layouts
from .handoff import DEFAULT_FLIGHT_NS, nanoseconds
from .protocol import remote_cnot

MAX_REFERENCE_DATA = 8


def projections(run):
    check_inputs(run)
    return project_jobs(run["machine"], run["jobs"])


def project_jobs(machine, jobs):
    homes = machine["homes"]
    hardware = layouts(machine)
    rows = machine.get("reservedWorkPorts")
    modules = ({m: {"slots": set(rows[m]), "statements": [], "layout": hardware[m]} for m in sorted(set(homes))}
               if rows is not None else {})
    ordered = sorted(enumerate(jobs), key=lambda item: item[1]["startNs"])
    for idx, job in ordered:
        qubits = job["gate"]["wires"]
        for side, q in enumerate(qubits):
            m = homes[q]
            mod = modules.setdefault(m, {"slots": set(), "statements": [], "layout": hardware[m]})
            if job["prep"]:
                slot = job["prep"]["slots"][side]
                if slot not in range(len(hardware[m].ports)):
                    raise ValueError(f"module {m} has no output port for slot {slot}")
                mod["slots"].add(slot)
    for m, mod in modules.items():
        mod["residents"] = [q for q, home in enumerate(homes) if home == m]
        mod["ions"] = {slot: len(mod["residents"])+i for i, slot in enumerate(sorted(mod.pop("slots")))}
    for idx, job in ordered:
        qs = job["gate"]["wires"]
        if job["prep"] is None:
            mod = modules[homes[qs[0]]]
            args = ",".join(f'q[{mod["residents"].index(q)}]' for q in qs)
            name = {"S_DAG": "sdg", "T_DAG": "tdg", "I": "id"}.get(job["gate"]["name"], job["gate"]["name"].lower())
            mod["statements"].append((idx, "", "", f"{name} {args};"))
            continue
        waits = {"A": "", "B": ""}
        bits = {"negative": job["negative"], "m1": job["m1"], "m2": job["m2"]}
        for op, wire, *args in remote_cnot("A", "B"):
            if op == "RECEIVE":
                waits[wire] = args[0]
                continue
            if op == "SEND":
                continue
            side, role = wire.split(".")
            end = ("A", "B").index(side)
            mod = modules[homes[qs[end]]]
            ion = mod["ions"][job["prep"]["slots"][end]]
            net = f"q[{ion}]"
            data = f'q[{mod["residents"].index(qs[end])}]'
            arg = net if role == "net" else data
            stmts = mod["statements"]
            if op == "M":
                bit = ion - len(mod["residents"])
                stmts.append((idx, waits[side], args[0], f"measure {net} -> c[{bit}];"))
                stmts.append((idx, "", "recycle", f"reset {net};"))
                continue
            if op.endswith("_IF"):
                if not bits[args[0]]:
                    continue
                op = op[0]
            if op == "CX":
                arg += "," + (net if args[0].endswith(".net") else data)
            stmts.append((idx, waits[side], "", f"{op.lower()} {arg};"))
    for mod in modules.values():
        count = len(mod["ions"])
        lines = ["OPENQASM 2.0;", 'include "qelib1.inc";', f'qreg q[{len(mod["residents"])+count}];']
        if count:
            lines.append(f"creg c[{count}];")
        mod["source"] = "\n".join(lines + [s[3] for s in mod["statements"]]) + "\n"
    return modules


def initial_sites(mod):
    return mod["layout"].initial(mod["residents"], mod["ions"])


def native_initial_sites(mod, target, policy, *, shared_placement=False):
    default = initial_sites(mod)
    varied = "residentSites" in target.get("routingSearch", {}).get("request", {})
    if policy != "place-and-route" and not (policy == "greedy-first" and (varied or shared_placement)):
        return default
    device_sites = target["design"]["device"]["base"]["geometry"]["sites"]
    indices = target["execution"]["initial"]
    if len(indices) != len(default) or any(type(i) is not int or not 0 <= i < len(device_sites) for i in indices):
        raise ValueError("resident placement differs from the endpoint register")
    actual = tuple(device_sites[i]["name"] for i in indices)
    n = len(mod["residents"])
    if (len(set(actual)) != len(actual) or actual[n:] != default[n:] or
            not set(actual[:n]).issubset(mod["layout"].resident_sites)):
        raise ValueError("resident placement differs from the declared seats or reserved factory ports")
    return actual


def work_itineraries(mod):
    layout = mod["layout"]
    return {ion: (layout.ports[slot], layout.storage, layout.gate) for slot, ion in mod["ions"].items()}


def endpoint_side(job, m, homes):
    return next(i for i, q in enumerate(job["gate"]["wires"]) if homes[q] == m)


def compile_targets(run, folder, *, cache=None, feedback_plans=None):
    policy = run["machine"].get("endpointRouting", "greedy-first")
    return {str(m): compile_module(mod, Path(folder) / str(m), policy, cache=cache,
                                   plan=None if feedback_plans is None else feedback_plans[str(m)])
            for m, mod in projections(run).items()}


def compile_module(mod, folder, policy, *, cache=None, plan=None, restore_register=False):
    model = corrected_model()
    layout = mod["layout"]
    arch = layout.arch
    routes = work_itineraries(mod)
    initial = initial_sites(mod)
    seats = layout.resident_sites if policy != "minimum-moves" else None
    key = (mod["source"], run_bytes(arch.to_json()), initial, layout.storage, tuple(routes.items()),
           policy, seats, run_bytes(plan) if plan is not None else None, restore_register)
    if cache is not None and key in cache:
        return cache[key]
    local = Path(folder)
    local.mkdir(parents=True, exist_ok=True)
    qasm = local / "endpoint.qasm"
    qasm.write_text(mod["source"], encoding="utf-8")
    result = compile_for_machine(arch, model, qasm, local, initial_sites=initial,
                                 extra_rules=[SPREAD], round_trips=routes,
                                 minimum_moves=plan is None and policy in ("place-and-route", "minimum-moves"),
                                 joint_shuttles=plan is None and policy == "joint-shuttles",
                                 whole_itinerary=plan is None and policy == "whole-itinerary",
                                 resident_sites=seats, feedback_plan=plan, restore_register=restore_register)
    effective = json.loads((result.compilation.folder / "effective.json").read_bytes())
    design = {"device": effective["device"], "rules": effective["rules"],
              "qubits": result.compilation.target["qubits"], "bits": result.compilation.target["bits"],
              "storage": [layout.storage] if layout.storage is not None else []}
    target = {"source": mod["source"], "target": result.tsir, "certificate": result.certificate,
              "compiler": result.compilation.fingerprint, "execution": result.compilation.execution,
              "design": design}
    if result.routing_search:
        target["routingSearch"] = result.routing_search
    if cache is not None:
        cache[key] = target
    return target


def endpoint_clock(result):
    return {"nodes": result["witness"]["nodes"], "starts": result["receipt"]["starts"]}


def native_route_groups(execution, *, packets=False):
    """Project the checked native instruction stream to proposal transports before each scalar token."""
    groups, pending = [], []
    for item in execution["instructions"]:
        op, args = next(iter(item.items()))
        if op == "transport":
            if packets:
                pending.append(args["moves"])
            else:
                pending.extend(args["moves"])
        elif op != "idle":
            count = len(args["pulses"]) if op == "broadcast" else 1
            for _ in range(count):
                groups.append(pending)
                pending = []
    if pending:
        raise ValueError("native target has transport after the last endpoint token")
    return groups


def check_route_searches(run, targets):
    reports, _ = routing_receipts(run, targets)
    return reports


def module_route_problem(mod, path, tc, *, vary, joint=False):
    from ..cert.planner import endpoint_request

    path.write_text(mod["source"], encoding="utf-8")
    prog = json.loads(tc.run("qccd-dynamic", "pulses", path, "--qasm-profile", "qiskit"))["pulses"]
    tr = translate(mod["layout"].arch, corrected_model(), waveforms(path, tc))
    routes = {ion: tuple(tr.site_ids.index(s) for s in sites) for ion, sites in work_itineraries(mod).items()}
    initial = [tr.site_ids.index(s) for s in initial_sites(mod)]
    seats = [tr.site_ids.index(s) for s in mod["layout"].resident_sites] if vary else None
    endpoint = endpoint_request(tr.hardware, tr.rest, prog, initial, (), routes, seats)
    if joint:
        from .shuttles import native_rules
        rules = rules_for_machine(mod["layout"].arch, tr, [SPREAD], joint_shuttles=True)
        return dict(endpoint=endpoint, rules=native_rules(tr.hardware, rules, tc))
    return endpoint


def check_fixed_itinerary(owner, mod, target, policy, path, tc, *, closed, whole=False):
    """Replay the path search, including its strategy and every executed packet boundary."""
    from .admission import REGISTER_RETURN
    from .shuttles import route_itinerary

    saved = target.get("routingSearch", {})
    if closed and (saved.get("restoreRegister") is not True or policy not in ("minimum-moves", *JOINT_POLICIES)):
        raise ValueError(f"module {owner} lacks its fixed-entry return certificate")
    if whole and (saved.get("wholeItinerary") is not True or policy != "joint-shuttles" or closed):
        raise ValueError(f"module {owner} lacks its whole-itinerary certificate")
    if saved.get("restoreRegister", False) is not closed or saved.get("wholeItinerary", False) is not whole:
        raise ValueError(f"module {owner} has inconsistent routing certificates")
    joint = policy in JOINT_POLICIES
    if not joint and not closed:
        raise ValueError("an open packet itinerary requires a joint routing policy")
    request = module_route_problem(mod, path, tc, vary=False, joint=joint)
    endpoint = request["endpoint"] if joint else request
    if (run_bytes(saved["request"]) != run_bytes(request) or target["design"]["device"] != endpoint["device"]
            or (joint and target["design"]["rules"] != request["rules"])):
        raise ValueError(f"module {owner} routing request differs from its source, device or rules")
    if joint:
        checker, proof, dead_end = route_itinerary(request, tc, whole=whole or policy == "whole-itinerary", closed=closed)
    else:
        checker, dead_end = REGISTER_RETURN, None
        proof = certify(dict(itinerary=request), checker=checker, toolchain=tc)
    if saved.get("stageFailure") != dead_end:
        raise ValueError(f"module {owner} stage failure differs from the checked itinerary")
    if proof["status"] != "routed" or not receipt_matches(saved["receipt"], proof, checker):
        raise ValueError(f"module {owner} route receipt differs from fresh verification")
    executions = [target["execution"]]
    if "controllerExecution" in target:
        executions.append(target["controllerExecution"])
    for execution in executions:
        if (execution["initial"] != endpoint["initial"] or
                native_route_groups(execution, packets=True) != proof["transports"]):
            raise ValueError(f"module {owner} itinerary differs from the native packets")
    if joint:
        return dict(module=owner, events=proof["events"], stageEvents=proof["stageEvents"], theorem=proof["theorem"])
    return dict(module=owner, moves=sum(map(len, proof["transports"])), theorem=proof["theorem"])


def routing_receipts(run, targets):
    from .admission import ENDPOINT_ROUTE, RESIDENT_ROUTE, RESIDENT_NETWORK

    policy = run["machine"].get("endpointRouting", "greedy-first")
    if policy != "greedy-first" and any("routingSearch" not in t for t in targets.values()):
        raise ValueError(f"{policy} policy requires a route proof for each active endpoint")
    selected = {int(m): t for m, t in targets.items() if "routingSearch" in t}
    if not selected and policy != "place-and-route":
        return [], None
    modules = projections(run)
    if set(targets) != {str(m) for m in modules}:
        raise ValueError("routing evidence does not cover the participating modules")
    if not selected:
        return [], certify([], checker=RESIDENT_NETWORK)
    tc = find()
    reports = []
    observations = []
    with TemporaryDirectory() as folder:
        path = Path(folder) / "endpoint.qasm"
        for m, target in sorted(selected.items()):
            mod = modules[m]
            saved = target["routingSearch"]
            closed = saved.get("restoreRegister", False)
            if type(closed) is not bool:
                raise ValueError("invalid fixed-entry routing certificate")
            if closed or policy in JOINT_POLICIES:
                reports.append(check_fixed_itinerary(m, mod, target, policy, path, tc, closed=closed,
                                                     whole="wholeItinerary" in saved))
                continue
            varied = policy == "place-and-route" or (policy == "greedy-first" and "residentSites" in saved["request"])
            expected = module_route_problem(mod, path, tc, vary=varied)
            if run_bytes(expected) != run_bytes(saved["request"]) or target["design"]["device"] != expected["device"]:
                raise ValueError(f"module {m} routing request differs from its source or floorplan")
            groups = native_route_groups(target["execution"])
            if varied:
                observations.append(dict(owner=m, problem=expected, initial=target["execution"]["initial"], groups=groups))
                continue
            proof = certify(expected, checker=ENDPOINT_ROUTE, toolchain=tc)
            receipt = saved["receipt"]
            # The original fixed-seat checker used the same search with its state-space bound inlined.
            if receipt.get("checker_sha256") == "e0892736fa5dcf9983a12094a0b2cb35d1df3af73ea9c7172aecf1ab7629bb20":
                receipt = dict(receipt, checker_sha256=proof["checker_sha256"])
            if (run_bytes(proof) != run_bytes(receipt) or proof["status"] != "routed" or
                    proof["initial"] != target["execution"]["initial"]):
                raise ValueError(f"module {m} has a different endpoint routing receipt")
            moves = [[move for event in group for move in event] for group in proof["transports"]]
            if moves != groups:
                raise ValueError(f"module {m} native transports differ from its minimum-move plan")
            reports.append(dict(module=m, moves=proof["moves"], theorem=proof["theorem"]))
    network = None
    if observations:
        joint = certify(observations, checker=RESIDENT_NETWORK, toolchain=tc)
        if joint["modules"] != [row["owner"] for row in observations] or joint["totalMoves"] != sum(joint["moves"]):
            raise ValueError("joint routing receipt differs from the endpoint register")
        for row, moves, count in zip(observations, joint["moves"], joint["placements"], strict=True):
            m = row["owner"]
            # The joint checker has matched each native origin and group against the selected shortest route.
            receipt = dict(status="routed", initial=row["initial"], moves=moves, placements=count,
                           transports=[[[move] for move in group] for group in row["groups"]],
                           theorem="QCCD.Distributed.ResidentRouting.route", checker_sha256=checker_hash(RESIDENT_ROUTE),
                           run_sha256=hashlib.sha256(run_bytes(row["problem"])).hexdigest(), qccdcert=joint["qccdcert"])
            if run_bytes(receipt) != run_bytes(selected[m]["routingSearch"]["receipt"]):
                raise ValueError(f"module {m} has a different endpoint routing receipt")
            reports.append(dict(module=m, moves=moves, theorem=receipt["theorem"]))
        if len(observations) == len(targets):
            network = joint
    return sorted(reports, key=lambda report: report["module"]), network


def check_endpoint_layout(mod, target, policy="greedy-first", *, shared_placement=False, linked=False):
    """Reconstruct the selected device, including its transport paths and calibrated durations."""
    layout = mod["layout"]
    device = target["design"]["device"]
    waves = {}
    if not linked:
        for calibration in device["base"]["calibrations"]:
            waves.setdefault(calibration["site"], []).append(calibration["waveform"])
    translation = translate(layout.arch, corrected_model(), max(waves.values(), key=len, default=[]))
    storage = [layout.storage] if layout.storage is not None else []
    initial = native_initial_sites(mod, target, policy, shared_placement=shared_placement)
    expected = translation.hardware["device"]
    same_device = (split_calibrations(device)[0] == split_calibrations(expected)[0] if linked else device == expected)
    if (not same_device or target["design"]["storage"] != storage or
            target["execution"]["initial"] != [translation.site_ids.index(s) for s in initial]):
        raise ValueError("native endpoint device, storage or initial placement differs from its declared layout")


def check_declared_devices(run, cases):
    """Bind fresh proofs to QCCDCert's elaboration of the source-specific hardware and rule program."""
    hardware = layouts(run["machine"])
    tc, model, checked = find(), corrected_model(), {}
    identities = [run_bytes(layout.arch.to_json()) for layout in hardware]
    with TemporaryDirectory() as scratch:
        folder = Path(scratch)
        for case in cases:
            for ep in case["endpoints"]:
                design, source = ep["hardware"], ep["source"]
                module = design["module"]
                sources = ep.get("calibrationSources", [source])
                if source not in sources or len(set(sources)) != len(sources):
                    raise ValueError("linked calibration sources differ from the selected endpoint program")
                variants = []
                for text in sources:
                    key = identities[module], text
                    if key not in checked:
                        arch = hardware[module].arch
                        qasm = folder / "endpoint.qasm"
                        qasm.write_text(text, encoding="utf-8")
                        tr = translate(arch, model, waveforms(qasm, tc))
                        tc.strict("hardware", tr.hardware, folder / "hardware.json")
                        rules = rules_for_machine(arch, tr, [SPREAD],
                                                  joint_shuttles=run["machine"].get("endpointRouting") in JOINT_POLICIES)
                        tc.strict("rules", rules, folder / "rules.json")
                        tc.run("qccd-rules", "hardware.json", "rules.json", "effective.json", cwd=folder)
                        effective = json.loads((folder / "effective.json").read_bytes())
                        checked[key] = {k: effective[k] for k in ("device", "rules")}
                    variants.append(checked[key])
                effective = link_designs(variants)[0] if "calibrationSources" in ep else variants[0]
                if any(design[k] != effective[k] for k in ("device", "rules")):
                    raise ValueError(f"module {module} disagrees with its declared device or QCCDCert rules")


def endpoint_witness(run, targets, *, clock=None, prepared=None, device_clock=False, shared_placement=False,
                     calibration_sources=None):
    if clock is not None and "clockModel" in clock:
        if clock["clockModel"] not in ("device", "studio"):
            raise ValueError("unknown endpoint clock model")
        if device_clock and clock["clockModel"] != "device":
            raise ValueError("endpoint clock differs from the requested device clock")
        device_clock = clock["clockModel"] == "device"
    modules = projections(run)
    if set(targets) != {str(m) for m in modules}:
        raise ValueError("endpoint set differs from the source projection")
    ends = []
    for m in sorted(modules):
        target = targets[str(m)]
        if "endpoints" in run["machine"] or device_clock:
            check_endpoint_layout(modules[m], target, run["machine"].get("endpointRouting", "greedy-first"),
                                  shared_placement=shared_placement, linked=calibration_sources is not None)
        if target["source"] != modules[m]["source"]:
            raise ValueError("endpoint source differs from the specialized circuit")
        ends.append({"hardware": dict(target["design"], module=m), "execution": target["execution"],
                     "source": modules[m]["source"]})
        if calibration_sources is not None:
            ends[-1]["calibrationSources"] = calibration_sources[str(m)]
    witness = {"circuit": run, "endpoints": ends}
    if clock is not None:
        if "endpoints" in run["machine"] or device_clock:
            from .shared_clock import thermal_replay

            if prepared is None:
                _, prepared = replay_targets(run, targets, shared_placement=shared_placement)
            devices = {m: mod["layout"].arch for m, mod in modules.items()}
            audits = thermal_replay(prepared, clock, clock["starts"], devices, corrected_model(),
                                    native_targets=targets if device_clock else None)
            for m, (_, audit) in audits.items():
                if not audit["check"]["ok"]:
                    raise ValueError(f"module {m} exceeds its gate-entry thermal budget on the scheduled clock")
        witness["clock"] = clock
    return witness


def certify_endpoints(run, targets, *, cached=None, clock=None):
    witness = endpoint_witness(run, targets, clock=clock)
    routes, network_routing = routing_receipts(run, targets)
    if cached is not None and (("routeSearches" in cached and cached["routeSearches"] != routes) or
                               ("networkRouting" in cached and cached["networkRouting"] != network_routing)):
        raise ValueError("archived routing certificate differs from the executed endpoint routes")
    if cached is None and "endpoints" in run["machine"]:
        check_declared_devices(run, [witness])
    proof = certify(witness, checker=ENDPOINT_SEMANTICS) if cached is None else cached
    if (proof["run_sha256"] != hashlib.sha256(run_bytes(witness)).hexdigest() or
            proof["checker_sha256"] != checker_hash(ENDPOINT_SEMANTICS, run["machine"]) or
            any(t["compiler"] != proof["qccdcert"] for t in targets.values()) or
            proof["modules"] != sorted(map(int, targets)) or
            proof["parsedSource"] is not True or
            proof["interleavingTheorem"] != "QCCD.Distributed.EndpointSemantics.hardware_source_at_cuts" or
            [row["module"] for row in proof["interactions"]] != ([] if clock is None else proof["modules"]) or
            proof["logicalTheorem"] != "QCCD.Distributed.Circuit.compile_correct" or
            (proof["wholeSource"] and len(targets) != 1) or
            proof["scalarModules"] != sorted(int(m) for m, t in targets.items()
                if all("broadcast" not in op for op in t["execution"]["instructions"])) or
            proof["scalarTheorem"] != "QCCD.Distributed.EndpointSemantics.hardware_with_references" or
            proof["theorem"] != "QCCD.Distributed.EndpointSemantics.hardware_source" or
            proof["references"] != "QCCD.Distributed.EndpointSemantics.reference_refinement"):
        raise ValueError("endpoint semantics receipt differs from source, hardware or checker")
    if routes:
        proof = dict(proof, routeSearches=routes)
    return dict(proof, networkRouting=network_routing) if network_routing else proof


def certify_network(run, targets, clock, *, cached=None, shared_placement=False, calibration_sources=None):
    witness = endpoint_witness(run, targets, clock=clock, shared_placement=shared_placement,
                               calibration_sources=calibration_sources)
    if calibration_sources is not None and "endpoints" not in run["machine"] and cached is None:
        check_declared_devices(run, [witness])
    proof = network_receipt(run, witness, NETWORK_SEMANTICS, cached)
    validate_instrument(run, proof)
    if (proof["run_sha256"] != hashlib.sha256(run_bytes(witness)).hexdigest() or
            proof["checker_sha256"] != checker_hash(network_checker(run, NETWORK_SEMANTICS), run["machine"]) or
            proof["theorem"] != "QCCD.Distributed.NetworkSemantics.chronological_refinement" or
            proof["factoryTheorem"] != "QCCD.Distributed.NetworkFactory.accepted_joint" or
            any(t["compiler"] != proof["qccdcert"] for t in targets.values())):
        raise ValueError("shared-register receipt differs from the circuit, clock, hardware or checker")
    return proof


def network_checker(run, checker):
    if checker in (NETWORK_SEMANTICS, NETWORK_BATCH) and run["machine"].get("routing") == "bridge":
        return BRIDGE_NATIVE
    return checker


def network_receipt(run, witness, checker, cached=None):
    actual = network_checker(run, checker)
    if "endpoints" not in run["machine"]:
        return replay_receipt(witness, actual, cached)
    cases = witness["cases"] if checker in (NETWORK_BATCH, RETIMED_CHANNEL) else [witness]
    if cached is None:
        check_declared_devices(run, cases)
    proof = replay_receipt(witness, actual, cached)
    routes = certify(witness, checker=LAYOUT_NETWORK) if cached is None else cached.get("layoutRoutes", {})
    counts = [sum(j["prep"] is not None for j in case["circuit"]["jobs"]) for case in cases]
    if (routes.get("theorem") != "QCCD.Distributed.RoutedHandoff.routed_delivery_sound" or
            routes.get("checker_sha256") != checker_hash(LAYOUT_NETWORK, run["machine"]) or
            routes.get("run_sha256") != proof["run_sha256"] or routes.get("qccdcert") != proof["qccdcert"] or
            [(row["pairs"], row["roundTrips"]) for row in routes.get("cases", [])] != [(r, 2*r) for r in counts]):
        raise ValueError("physical layouts lack the checked port, storage, gate and return journeys")
    return dict(proof, layoutRoutes=routes)


def validate_instrument(run, proof):
    if run["machine"].get("routing") == "bridge" and (
            proof.get("sourceRouting", {}).get("theorem") != "QCCD.Distributed.Bridge.native_source"):
        raise ValueError("missing original-source theorem for the routed native circuit")
    pairs = sum(j["prep"] is not None for j in run["jobs"])
    instrument = proof.get("instrument", {})
    if (not isinstance(instrument, dict) or
            instrument.get("sourceTheorem") != "QCCD.Distributed.NetworkCircuit.native_source" or
            instrument.get("remoteCalls") != pairs or
            any(instrument.get(k) != 2*pairs for k in
                ("conditionalWeightDenominatorPowerOfTwo", "readouts", "pumps", "cleanReturns"))):
        raise ValueError("network proof lacks the source equality, exact branch weight or clean work-ion returns")


def read_native_record(path):
    from zipfile import is_zipfile

    if is_zipfile(path):
        with ZipFile(path) as archive:
            if "native-programs.json" in archive.namelist():
                return json.loads(archive.read("native-programs.json"))
            def read(name):
                return json.loads(archive.read(name + ".json"))
            record = {"targets": with_endpoint_hardware(read("targets"), read("raw-executions"), read("endpoint-devices")),
                      "endpointClock": endpoint_clock(read("route-aware"))}
            if "endpoint-semantics.json" in archive.namelist():
                record["endpointSemantics"] = read("endpoint-semantics")
            if "network-semantics.json" in archive.namelist():
                record["networkSemantics"] = read("network-semantics")
            return record
    return json.loads(Path(path).read_bytes())


def with_endpoint_hardware(targets, executions, devices):
    if set(targets) != set(executions) or set(devices) != set(targets):
        raise ValueError("native archive has incomplete endpoint hardware")
    return {m: dict(target, execution=executions[m], design=devices[m]) for m, target in targets.items()}


def endpoint_receipt_matches(saved, fresh):
    # Earlier downloads certified whole endpoints and contained no physical network clock.
    legacy = "fb997179e9144d8841b53e1832db69cfa43f7a0313007308911ff5b064142a83"
    if saved.get("checker_sha256") == legacy and not fresh["interactions"]:
        original = {k: v for k, v in fresh.items() if k not in ("interactions", "interleavingTheorem")}
        return saved == dict(original, checker_sha256=legacy)
    return saved == fresh


def replay_targets(run, targets, *, shared_placement=False):
    model = corrected_model()
    modules = projections(run)
    if set(targets) != {str(m) for m in modules}:
        raise ValueError("endpoint set does not cover the participating modules")
    prepared = {}
    for m, mod in modules.items():
        target = targets[str(m)]
        arch = mod["layout"].arch
        recorded_arch = target["target"].get("arch_spec")
        if (recorded_arch or "endpoints" in run["machine"]) and recorded_arch != arch.name:
            raise ValueError(f"native target for module {m} belongs to a different architecture")
        if target["source"] != mod["source"]:
            raise ValueError(f"module {m} disagrees with the specialized circuit")
        mod["nativeInitial"] = native_initial_sites(mod, target, run["machine"].get("endpointRouting", "greedy-first"),
                                                    shared_placement=shared_placement)
        prog, _ = heat(target["target"], arch, model)
        report = verify(prog, arch, model, check_metrics=False)
        if not report.ok():
            raise ValueError(f"continuous module {m} failed local Studio replay: {report.summary()['rules']}")
        prepared[m] = (prog, report)
    return modules, prepared


def transport_reservations(executions, devices):
    """Recover every traversed trap and junction from the compiler's effective device."""
    if devices is None:
        return None
    if set(devices) != set(executions):
        raise ValueError("endpoint devices do not cover the raw programs")
    reservations = {}
    for module, design in devices.items():
        geometry = design["device"]["base"]["geometry"]
        instructions = {}
        for index, instruction in enumerate(executions[module]["instructions"], start=1):
            if "transport" not in instruction:
                continue
            sites = set()
            for move in instruction["transport"]["moves"]:
                path_id = move["path"]
                if type(path_id) is not int or not 0 <= path_id < len(geometry["paths"]):
                    raise ValueError(f"module {module} instruction {index} uses an undeclared transport path")
                path = geometry["paths"][path_id]
                for site in (path["src"], *path["via"], path["dst"]):
                    if type(site) is not int or not 0 <= site < len(geometry["sites"]):
                        raise ValueError(f"module {module} path {path_id} crosses an undeclared site")
                    sites.add(geometry["sites"][site]["name"])
            if sites:
                instructions[index] = sites
        reservations[int(module)] = instructions
    return reservations


def target_transport_sites(targets):
    devices = {m: t["design"] for m, t in targets.items() if "design" in t}
    if not devices:
        return None
    return transport_reservations({m: t["execution"] for m, t in targets.items()}, devices)


def physical_graph(run, modules, prepared, *, prefetch=True, network_lookahead=False,
                   flight_ns=DEFAULT_FLIGHT_NS, transport_sites=None):
    """Bind both copies of each accepted pair to actual instructions and sampled readouts."""
    if type(flight_ns) is not int or flight_ns < 0:
        raise ValueError("message latency must be a nonnegative integer in nanoseconds")
    nodes = {}
    jobs = run["jobs"]
    homes = run["machine"]["homes"]
    links = {(l["a"], l["b"]): l["channel"] for l in run["machine"]["links"]}
    last_wire, prior, wire_deps = {}, [], []
    for idx, job in enumerate(jobs):
        wires = job["gate"]["wires"]
        prior.append({f"done/{last_wire[q]}" for q in wires if q in last_wire})
        wire_deps.append({q: f"done/{last_wire[q]}" for q in wires if q in last_wire})
        last_wire.update(dict.fromkeys(wires, idx))

    def add(key, ns, locks, parents=(), **meta):
        if key in nodes:
            raise ValueError(f"duplicate physical event {key}")
        nodes[key] = {"key": key, "ns": ns, "locks": sorted(set(locks)), "parents": set(parents), **meta}

    # Preserve the proposed optical issue order and wait for the actual reset on any reused slot.
    last_factory, last_slot = {}, {}
    remote = sorted((i for i, j in enumerate(jobs) if j["prep"]), key=lambda i: jobs[i]["prep"]["beginNs"])
    for idx in remote:
        j = jobs[idx]
        mods = [homes[q] for q in j["gate"]["wires"]]
        p = j["prep"]
        channel = links[tuple(sorted(mods))]
        locks = [f"optical/{channel}"]
        deps = set() if prefetch else prior[idx].copy()
        for m, slot in zip(mods, p["slots"], strict=True):
            locks.extend([factory_lock(run["machine"], m, slot), f"site/{m}/{modules[m]['layout'].ports[slot]}"])
            if (m, slot) in last_slot:
                deps.add(f"returned/{last_slot[m, slot]}/{m}")
            last_slot[m, slot] = idx
        key = f"pair/{idx}"
        deps.update(last_factory[l] for l in locks if l in last_factory)
        last_factory.update(dict.fromkeys(locks, key))
        add(key, sum(a["durationNs"] for a in p["attempts"]), locks, deps, kind="factory", job=idx)

    data_ends = [set() for _ in jobs]
    for m, mod in modules.items():
        prog, report = prepared[m]
        layout = mod["layout"]
        initial = mod["nativeInitial"] if "nativeInitial" in mod else initial_sites(mod)
        positions = {f"q{i}": site for i, site in enumerate(initial)}
        data = {f"q{i}": q for i, q in enumerate(mod["residents"])}
        if not prog.instructions or prog.instructions[0].type != "init" or dict(prog.instructions[0].placement) != positions:
            raise ValueError(f"wrong live-in placement on module {m}")
        previous = None
        seen = {}
        parking = {}
        batches = {}
        before = dict(positions)
        for step in prog.instructions:
            if step.type == "simd":
                moves, = _resolve_participants(layout.arch, step, before)
                batches[step.id] = moves
                before.update((move.ion, move.dst) for move in moves)
        steps = {step.id: step for step in prog.instructions}
        owner = None
        for step in reversed(prog.instructions):
            if step.type in ("gate", "measure", "reset"):
                origins = step.meta.get("op", [])
                owner = origins[0] if len(origins) == 1 else None
            # Joint proposals group every packet with its consuming token. A spectator's
            # next use may be several Bell pairs later than the operation it makes room for.
            elif (step.type == "simd" and owner is not None and
                  (run["machine"].get("endpointRouting") in JOINT_POLICIES or
                   all(move.ion in data for move in batches[step.id]))):
                parking[step.id] = [owner]
        for ins, cycle in zip(prog.instructions, report.result.cycles, strict=True):
            if cycle.instr_id != ins.id:
                raise ValueError("cycle does not belong to the priced instruction")
            key = f"local/{m}/{ins.id}"
            deps = {previous} if previous else set()
            previous = key
            sites = set(ins.sites)
            idx = None
            if ins.type == "init":
                if ins is not prog.instructions[0]:
                    raise ValueError("extra module initialization")
            elif ins.type == "cool":
                sites.update(positions.values() if ins.broadcast else (positions[q] for q in ins.ions))
            elif ins.type == "swap":
                # The swap serves the move it stands before, so it waits for the same pair.
                served = steps[ins.meta["before"]]
                origins = parking.get(served.id, served.meta.get("op", []))
                if len(origins) != 1 or not 0 <= origins[0] < len(mod["statements"]):
                    raise ValueError(f"native swap has ambiguous source on module {m}")
                idx = mod["statements"][origins[0]][0]
                if jobs[idx]["prep"]:
                    deps.add(f"pair/{idx}")
                sites.update(positions[q] for pair in ins.pairs for q in pair)
            else:
                origins = parking.get(ins.id, ins.meta.get("op", []))
                if len(origins) != 1 or not 0 <= origins[0] < len(mod["statements"]):
                    raise ValueError(f"native operation has ambiguous source on module {m}")
                idx, wait, role, _ = mod["statements"][origins[0]]
                job = jobs[idx]
                operands = {ion for ion, q in data.items() if q in job["gate"]["wires"]}
                add_read = None
                if job["prep"]:
                    side = endpoint_side(job, m, homes)
                    slot = job["prep"]["slots"][side]
                    net = f'q{mod["ions"][slot]}'
                    deps.add(f"pair/{idx}")
                    status = seen.setdefault(idx, {"stored": False, "ms": 0, "read": False, "reset": False})
                    if status["reset"] and ins.type != "simd" and (ins.type != "gate" or not set(ins.ions) <= operands):
                        raise ValueError("reused retired endpoint ion")
                if ins.type == "simd":
                    for move in batches[ins.id]:
                        if (positions.get(move.ion) != move.src or
                                move.ion not in data and (not job["prep"] or move.ion != net or status["reset"])):
                            raise ValueError("unexpected transport of a live ion")
                        sites.update([move.src, move.dst, *(segment.rsplit(".", 1)[0] for segment in move.via)])
                        if job["prep"] and move.ion == net and move.dst == layout.storage and not status["read"]:
                            status["stored"] = True
                    if transport_sites is not None:
                        sites.update(transport_sites[m][ins.id])
                    positions.update((move.ion, move.dst) for move in batches[ins.id])
                elif ins.type == "gate":
                    addressed = set(ins.ions) | {q for pair in ins.pairs for q in pair}
                    if not network_lookahead:
                        deps.update(prior[idx])
                    else:
                        deps.update(wire_deps[idx][data[ion]] for ion in addressed
                                    if ion in data and data[ion] in wire_deps[idx])
                    if wait:
                        deps.add(f"{wait}/{idx}")
                    if ins.gate == "MS":
                        expected = operands | {net} if job["prep"] else operands
                        if (len(ins.pairs) != 1 or set(ins.pairs[0]) != expected or
                                job["prep"] and (not status["stored"] or status["read"] or positions[net] != layout.gate)):
                            raise ValueError("MS gate uses the wrong ions, placement or pair")
                        if job["prep"]:
                            status["ms"] += 1
                    elif (ins.gate != "R" or len(ins.ions) != 1 or
                          not (ins.ions[0] in operands or (job["prep"] and ins.ions[0] == net and not status["read"]))):
                        raise ValueError("unexpected rotation operand")
                    if len(ins.sites) != 1 or any(positions[q] != ins.sites[0] for q in addressed):
                        raise ValueError("native pulse missed its compute site")
                elif ins.type == "measure":
                    if (not job["prep"] or role != ("m1", "m2")[side] or tuple(ins.ions) != (net,)
                            or status["ms"] != 1 or status["read"] or positions[net] != layout.gate):
                        raise ValueError("incorrect remote readout")
                    status["read"] = True
                    add_read = role
                    sites.add(layout.gate)
                elif ins.type == "reset":
                    if (not job["prep"] or role != "recycle" or tuple(ins.ions) != (net,)
                            or not status["read"] or positions[net] != layout.ports[slot]):
                        raise ValueError("pair recycling requires the measured ion back at its output site")
                    status["reset"] = True
                    sites.add(layout.ports[slot])
                    add(f"returned/{idx}/{m}", 0, [], [key], kind="returned", job=idx)
                else:
                    raise ValueError(f"unsupported native operation {ins.type}")
                if ins.type in ("gate", "measure"):
                    data_ends[idx].add(key)
                if add_read:
                    add(f"{add_read}/{idx}", flight_ns, [], [key], kind=add_read, job=idx)
            add(key, nanoseconds(cycle.t1)-nanoseconds(cycle.t0),
                [f"lane/{m}", *(f"site/{m}/{s}" for s in sites)], deps,
                kind=ins.type, module=m, instruction=ins.id, job=idx)
        if any(not st["reset"] for st in seen.values()):
            raise ValueError("module left a communication ion unreturned")
    for idx, deps in enumerate(data_ends):
        if not deps:
            raise ValueError(f"source gate {idx} has no native realization")
        if jobs[idx]["prep"]:
            deps.update((f"m1/{idx}", f"m2/{idx}"))
            for q in jobs[idx]["gate"]["wires"]:
                if f"returned/{idx}/{homes[q]}" not in nodes:
                    raise ValueError("missing pair-half return")
        add(f"done/{idx}", 0, [], deps, kind="done", job=idx)
    return nodes


def dispatch(nodes, *, estimate=False):
    """Issue ready events at the earliest free resource time, respecting fixed local order."""
    finish, free, ordered, starts = {}, {}, [], []
    children = {k: [] for k in nodes}
    remaining = {k: len(n["parents"]) for k, n in nodes.items()}
    ready = {k for k, count in remaining.items() if count == 0}
    for key, node in nodes.items():
        for parent in node["parents"]:
            if parent not in children:
                raise ValueError("cyclic or missing physical dependency")
            children[parent].append(key)
    while ready:
        choices = []
        for key in ready:
            node = nodes[key]
            start = max([0, *(finish[k] for k in node["parents"]), *(free.get(l, 0) for l in node["locks"])])
            choices.append((start, node["kind"] not in ("init", "cool"), key))
        start, _, key = min(choices)
        ready.remove(key)
        node = nodes[key]
        finish[key] = start + (MEAN_PAIR_NS if estimate and node["kind"] == "factory" else node["ns"])
        free.update(dict.fromkeys(node["locks"], finish[key]))
        ordered.append(dict(node, parents=sorted(node["parents"])))
        starts.append(start)
        for child in children[key]:
            remaining[child] -= 1
            if remaining[child] == 0:
                ready.add(child)
    if len(ordered) != len(nodes):
        raise ValueError("cyclic or missing physical dependency")
    return {"nodes": ordered}, starts


def price_order(order, *, estimate):
    ends, free, starts = {}, {}, []
    for node in order:
        start = max([0, *(ends[k] for k in node["parents"]), *(free.get(l, 0) for l in node["locks"])])
        end = start + (MEAN_PAIR_NS if estimate and node["kind"] == "factory" else node["ns"])
        ends[node["key"]] = end
        free.update(dict.fromkeys(node["locks"], end))
        starts.append(start)
    score = (max((ends[n["key"]] for n in order if n["kind"] == "done"), default=0),
             max(ends.values(), default=0))
    return score, starts


def optimize_native(nodes):
    """Move factory reservations past conflicting independent work, using expected herald times."""
    graph, _ = dispatch(nodes, estimate=True)
    best = graph["nodes"]
    score, _ = price_order(best, estimate=True)
    tried = 0
    for factory in [n for n in best if n["kind"] == "factory"]:
        original = best
        pos = original.index(factory)
        for direction in (-1, 1):
            for dest in range(pos + direction, len(original) if direction > 0 else -1, direction):
                other = original[dest]
                if other["key"] in factory["parents"] or factory["key"] in other["parents"]:
                    break
                if set(other["locks"]).isdisjoint(factory["locks"]):
                    continue
                candidate = original.copy()
                candidate.insert(dest, candidate.pop(pos))
                trial, _ = price_order(candidate, estimate=True)
                if trial < score:
                    best, score = candidate, trial
                tried += 1
                if tried >= 64:
                    break
            if tried >= 64:
                break
        if tried >= 64:
            break
    return {"nodes": best}, price_order(best, estimate=False)[1]


def register_layout(run, modules, *, references):
    n = len(run["machine"]["homes"])
    next_wire = 2*n if references else n
    wires = {}
    for m, mod in modules.items():
        wires[m] = {f"q{i}": q for i, q in enumerate(mod["residents"])}
        for ion in mod["ions"].values():
            wires[m][f"q{ion}"] = next_wire
            next_wire += 1
    return next_wire, wires


def time_order(witness, starts):
    events = [(t + (e["ns"] if e["kind"] == "factory" else 0), e["kind"] != "factory", i, e)
              for i, (e, t) in enumerate(zip(witness["nodes"], starts, strict=True))]
    return [e for _, _, _, e in sorted(events)]


def reference_inputs(run, modules):
    n = len(run["machine"]["homes"])
    if n > MAX_REFERENCE_DATA:
        raise ValueError("reference-state native simulation supports up to eight data qubits")
    next_wire, wires = register_layout(run, modules, references=True)
    state, oracle = SparseState(next_wire), SparseState(2*n)
    for st in (state, oracle):
        for q in range(n):
            st.h(q)
            st.cx(q, n+q)
    for g in input_gates(run):
        local_gate(oracle, g)
    return state, oracle, wires


def inject_pair(state, job, a, b):
    if any(x & ((1 << a) | (1 << b)) for x in state.amp):
        raise ValueError("factory overwrote a live network ion")
    _, pair = branches(tuple(job["prep"]["attempts"][-1]["signs"]))
    state.amp = {x | ((i & 1) << a) | ((i >> 1) << b): amp * coefficient
                 for x, amp in state.amp.items() for i, coefficient in enumerate(pair) if coefficient}


def native_output(run, modules, prepared, witness, starts):
    """Execute actual cooled target pulses on a common data/reference register."""
    state, oracle, wires = reference_inputs(run, modules)
    instructions = {m: {i.id: i for i in prog.instructions} for m, (prog, _) in prepared.items()}
    reads = 0
    for e in time_order(witness, starts):
        kind = e["kind"]
        if kind == "factory":
            job = run["jobs"][e["job"]]
            indices = []
            for q, slot in zip(job["gate"]["wires"], job["prep"]["slots"], strict=True):
                m = run["machine"]["homes"][q]
                indices.append(wires[m][f'q{modules[m]["ions"][slot]}'])
            inject_pair(state, job, *indices)
        elif kind in ("gate", "measure", "reset"):
            m = e["module"]
            ins = instructions[m][e["instruction"]]
            if kind == "gate":
                native_rotation(state, ins, wires[m])
            elif kind == "reset":
                state.reset(wires[m][ins.ions[0]])
            else:
                job = run["jobs"][e["job"]]
                side = endpoint_side(job, m, run["machine"]["homes"])
                prob = state.postselect(wires[m][ins.ions[0]], job[("m1", "m2")[side]])
                if not math.isclose(prob, 0.5, abs_tol=1e-10):
                    raise ValueError("native readout disagrees with a uniform protocol bit")
                reads += 1
    fidelity = abs(sum(amp.conjugate()*state.amp.get(x, 0) for x, amp in oracle.amp.items()))**2
    if not math.isclose(fidelity, 1, abs_tol=1e-10):
        raise ValueError(f"continuous native program differs from source: fidelity={fidelity}")
    return {"processFidelity": fidelity, "readouts": reads, "branchProbability": 0.5**reads}


class UnsupportedPulse(ValueError):
    """A native rotation cannot be encoded using the exact Clifford table."""


def pulse_events(run, modules, prepared, witness, starts):
    """Decode each timed event into exact Clifford operations on data and named work ions."""
    _, wires = register_layout(run, modules, references=False)

    def op(kind, q, t=0, turn=0, axis=0):
        return {"kind": kind, "q": q, "t": t, "turn": turn, "axis": axis}

    def quarter(angle):
        k = round(angle/(math.pi/2))
        return k % 4 if angle == k*(math.pi/2) else None

    instructions = {m: {i.id: i for i in prog.instructions} for m, (prog, _) in prepared.items()}
    for e in time_order(witness, starts):
        native = []
        kind = e["kind"]
        if kind == "factory":
            job = run["jobs"][e["job"]]
            pair = []
            for q, slot in zip(job["gate"]["wires"], job["prep"]["slots"], strict=True):
                m = run["machine"]["homes"][q]
                pair.append(wires[m][f'q{modules[m]["ions"][slot]}'])
            a, b = pair
            native.extend([op("H", a), op("CX", a, b), op("X", b)])
            if job["negative"]:
                native.append(op("Z", a))
        elif kind in ("gate", "measure", "reset"):
            m = e["module"]
            ins = instructions[m][e["instruction"]]
            if kind == "gate":
                angles = [quarter(v) for v in ins.params[0]]
                if ins.gate == "R" and angles[0] == 2 and angles[1] is None:
                    # A pi pulse flips the bit. Up to a global scalar the output |1> then
                    # acquires exp(2i phi), a Gaussian unit even on the diagonal Clifford axes.
                    phi = ins.params[0][1]
                    eighth = round(phi / (math.pi/4))
                    if phi == eighth * (math.pi/4) and eighth % 2:
                        q = wires[m][ins.ions[0]]
                        native.extend([op("X", q), op("S" if eighth % 4 == 1 else "S_DAG", q)])
                        yield e, native
                        continue
                if None in angles:
                    raise UnsupportedPulse("native pulse is outside the exact Clifford model")
                if ins.gate == "R":
                    native.append(op("R", wires[m][ins.ions[0]], turn=angles[0], axis=angles[1]))
                else:
                    a, b = ins.pairs[0]
                    native.append(op("MS", wires[m][a], wires[m][b], angles[0]))
            else:
                job = run["jobs"][e["job"]]
                side = endpoint_side(job, m, run["machine"]["homes"])
                one = job[("m1", "m2")[side]]
                q = wires[m][ins.ions[0]]
                if kind == "measure":
                    native.append(op("P1" if one else "P0", q))
                elif one:
                    native.append(op("X", q))
        yield e, native


def exact_input(run, modules, prepared, witness, starts):
    n = len(run["machine"]["homes"])
    width, _ = register_layout(run, modules, references=False)
    if width > 12 or n+width > 16 or any(g["name"] in ("T", "T_DAG") for g in run["sourceGates"]):
        return None
    source = []
    for gate in run["sourceGates"]:
        wires = gate["wires"]
        source.append({"kind": gate["name"], "q": wires[0], "t": wires[1] if len(wires) == 2 else 0,
                       "turn": 0, "axis": 0})
    try:
        native = [op for _, ops in pulse_events(run, modules, prepared, witness, starts) for op in ops]
    except UnsupportedPulse:
        return None
    return {"dataWidth": n, "width": width, "source": source, "native": native,
            "clockSha256": hashlib.sha256(run_bytes(witness)).hexdigest()}


def study_native(run, targets, *, receipts=None, flight_ns=DEFAULT_FLIGHT_NS):
    """Rebuild both policy graphs and compare their local replay and Lean shared times."""
    modules, prepared = replay_targets(run, targets)
    results = {}
    transport_sites = target_transport_sites(targets)
    for policy in ("on-demand", "prefetch", "route-aware"):
        nodes = physical_graph(run, modules, prepared, prefetch=policy != "on-demand",
                               network_lookahead=policy == "route-aware", flight_ns=flight_ns, transport_sites=transport_sites)
        graph, starts = optimize_native(nodes) if policy == "route-aware" else dispatch(nodes)
        graph["sourceSha256"] = hashlib.sha256(run_bytes(run)).hexdigest()
        graph["targetsSha256"] = hashlib.sha256(run_bytes(targets)).hexdigest()
        receipt = certify(graph, checker=NATIVE_CLOCK) if receipts is None else receipts[policy]
        if (receipt["run_sha256"] != hashlib.sha256(run_bytes(graph)).hexdigest()
                or receipt["checker_sha256"] != checker_hash(NATIVE_CLOCK) or starts != receipt["starts"]
                or any(ep["compiler"] != receipt["qccdcert"] for ep in targets.values())):
            raise ValueError("stale native clock, target or compiler fingerprint")
        finish = {e["key"]: start + e["ns"] for e, start in zip(graph["nodes"], starts, strict=True)}
        results[policy] = {"witness": graph, "receipt": receipt,
                           "dataReadyNs": max((finish[f"done/{i}"] for i in range(len(run["jobs"]))), default=0),
                           "allReturnedNs": max(finish.values(), default=0),
                           "simulation": (native_output(run, modules, prepared, graph, starts)
                                          if len(run["machine"]["homes"]) <= MAX_REFERENCE_DATA else None)}
    return results, prepared


def certify_output(run, targets, results, prepared, *, cached=None):
    result = results["route-aware"]
    w = exact_input(run, projections(run), prepared, result["witness"], result["receipt"]["starts"])
    if w is None:
        return None
    receipt = certify(w, checker=NATIVE_BRANCH) if cached is None else cached
    if (receipt["checker_sha256"] != checker_hash(NATIVE_BRANCH)
            or receipt["run_sha256"] != hashlib.sha256(run_bytes(w)).hexdigest()
            or any(ep["compiler"] != receipt["qccdcert"] for ep in targets.values())):
        raise ValueError("exact branch receipt disagrees with the routed program")
    return {"witness": w, "receipt": receipt}


def feedback_runs(run):
    remote = [i for i, job in enumerate(run["jobs"]) if job["prep"]]
    for flags in itertools.product((False, True), repeat=2*len(remote)):
        branch = deepcopy(run)
        for i, idx in enumerate(remote):
            branch["jobs"][idx]["m1"], branch["jobs"][idx]["m2"] = flags[2*i:2*i+2]
        yield flags, branch


def feedback_schedule(branch, targets, flight_ns, *, clock_model="studio", shared_placement=False,
                      calibration_sources=None):
    modules, prepared = replay_targets(branch, targets, shared_placement=shared_placement)
    sites = target_transport_sites(targets)
    if clock_model == "device":
        from .shared_clock import schedule

        graph, starts, prepared, _, _ = schedule(
            branch, modules, prepared, prefetch=True, flight_ns=flight_ns,
            transport_sites=sites, native_targets=targets)
    elif clock_model == "studio":
        nodes = physical_graph(branch, modules, prepared, network_lookahead=True, flight_ns=flight_ns,
                               transport_sites=sites)
        graph, starts = optimize_native(nodes)
    else:
        raise ValueError("unknown native clock model")
    graph["sourceSha256"] = hashlib.sha256(run_bytes(branch)).hexdigest()
    graph["targetsSha256"] = hashlib.sha256(run_bytes(targets)).hexdigest()
    witness = endpoint_witness(branch, targets, clock={"nodes": graph["nodes"], "starts": starts},
                               prepared=prepared, device_clock=clock_model == "device", shared_placement=shared_placement,
                               calibration_sources=calibration_sources)
    return modules, prepared, graph, starts, witness


def sweep_readouts(run, folder, *, limit=64, flight_ns=DEFAULT_FLIGHT_NS, archive=None):
    """Recompile each feed-forward branch for the same accepted factory histories."""
    from .boundary_replay import simulate_network

    remote = [i for i, j in enumerate(run["jobs"]) if j["prep"]]
    if 4**len(remote) > limit:
        raise ValueError(f"this circuit has {4**len(remote)} readout branches, above the requested limit {limit}")
    targets_cache, clocks, cases, predicted, summaries = {}, [], [], [], []
    simulate = len(run["machine"]["homes"]) <= MAX_REFERENCE_DATA
    for number, (flags, branch) in enumerate(feedback_runs(run)):
        targets = compile_targets(branch, Path(folder) / str(number), cache=targets_cache)
        modules, prepared, graph, starts, witness = feedback_schedule(branch, targets, flight_ns)
        cases.append(witness)
        state = native_output(branch, modules, prepared, graph, starts) if simulate else None
        end = {n["key"]: t+n["ns"] for n, t in zip(graph["nodes"], starts, strict=True)}
        summaries.append({"bits": list(map(int, flags)), "processFidelity": state["processFidelity"] if state else None,
                          "moduleTargets": {m: hashlib.sha256(run_bytes(ep)).hexdigest() for m, ep in targets.items()},
                          "dataReadyNs": max((end[f"done/{i}"] for i in range(len(branch["jobs"]))), default=0),
                          "allReturnedNs": max(end.values(), default=0),
                          "clockSha256": hashlib.sha256(run_bytes(graph)).hexdigest()})
        clocks.append(graph)
        predicted.append(starts)
    timing = certify({"cases": clocks}, checker=NATIVE_CLOCK)
    if [r["starts"] for r in timing["cases"]] != predicted:
        raise ValueError("native clock differs from the branch schedules")
    inputs = {"sourceRun": run, "cases": cases}
    semantics = network_receipt(run, inputs, NETWORK_BATCH)
    for row, model, proof in zip(summaries, cases, semantics["cases"], strict=True):
        validate_instrument(model["circuit"], proof)
        row["exactSha256"] = hashlib.sha256(run_bytes(model)).hexdigest()
        row["networkReplay"] = simulate_network(model["circuit"], proof) if simulate else None
    summary = {"sourceSha256": hashlib.sha256(run_bytes(run)).hexdigest(), "flightNs": flight_ns,
               "distinctModuleTargets": len(targets_cache), "branches": summaries,
               "timing": timing, "semantics": semantics}
    if archive is not None:
        pool = {hashlib.sha256(run_bytes(v)).hexdigest(): v for v in targets_cache.values()}
        destination = Path(archive)
        with TemporaryDirectory(dir=destination.parent) as scratch:
            new = Path(scratch) / destination.name
            with ZipFile(new, "w", compression=ZIP_DEFLATED) as z:
                for name, doc in (("source-run", run), ("module-targets", pool), ("branches", summaries),
                                  ("clock-inputs", {"cases": clocks}), ("branch-inputs", inputs)):
                    z.writestr(name + ".json", run_bytes(doc))
                z.writestr("summary.json", run_bytes(summary))
            new.replace(destination)
    return summary


def replay_sweep_cache(run, summary, archive, compiler, *, recheck=False):
    """Bind the cached Lean batch receipts to every branch, its local targets and its price."""
    from .boundary_replay import simulate_network

    def digest(doc):
        return hashlib.sha256(run_bytes(doc)).hexdigest()

    with ZipFile(archive) as z:
        clocks = json.loads(z.read("clock-inputs.json"))
        exact = json.loads(z.read("branch-inputs.json"))
        pool = json.loads(z.read("module-targets.json"))
        if (json.loads(z.read("source-run.json")) != run or json.loads(z.read("branches.json")) != summary["branches"]
                or summary["sourceSha256"] != digest(run)):
            raise ValueError("stale all-readout source or branch manifest")
    network = "sourceRun" in exact
    if ("endpoints" in run["machine"] or run["machine"].get("routing") == "bridge") and not network:
        raise ValueError("declared layouts and routed sources require a complete native network witness")
    if network and (exact["sourceRun"] != run or
                    summary["semantics"].get("coverageTheorem") != "QCCD.Distributed.NetworkBatch.covers"):
        raise ValueError("all-readout network proof belongs to another circuit or misses coverage")
    for receipt, checker, payload in ((summary["semantics"], NETWORK_BATCH if network else NATIVE_BRANCH, exact),
                                      (summary["timing"], NATIVE_CLOCK, clocks)):
        actual = network_checker(run, checker)
        legacy = actual in CHRONOLOGICAL_HASH and receipt["checker_sha256"] == CHRONOLOGICAL_HASH[actual]
        if ((not legacy and receipt["checker_sha256"] != checker_hash(actual, run["machine"])) or receipt["run_sha256"] != digest(payload)
                or receipt["qccdcert"] != compiler):
            raise ValueError("stale all-readout Lean batch")
        if recheck or legacy:
            fresh = network_receipt(run, payload, checker) if checker == NETWORK_BATCH else certify(payload, checker=checker)
            if not receipt_matches(receipt, fresh, checker):
                raise ValueError("archived all-readout result differs from fresh Lean verification")
            if legacy:
                summary = dict(summary, semantics=fresh)
        elif checker == NETWORK_BATCH:
            network_receipt(run, payload, checker, cached=receipt)
    if network and summary["semantics"].get("channelTheorem") != "QCCD.Distributed.NetworkBatch.complete_channel":
        raise ValueError("all-readout evidence lacks the summed native channel")
    if any(digest(v) != k or v["compiler"] != compiler for k, v in pool.items()):
        raise ValueError("stale module target in all-readout archive")
    remote = [i for i, j in enumerate(run["jobs"]) if j["prep"]]
    for flags, row, clock, model, timing, proof in zip(
            itertools.product((0, 1), repeat=2*len(remote)), summary["branches"], clocks["cases"], exact["cases"],
            summary["timing"]["cases"], summary["semantics"]["cases"], strict=True):
        branch = deepcopy(run)
        for i, idx in enumerate(remote):
            branch["jobs"][idx]["m1"], branch["jobs"][idx]["m2"] = map(bool, flags[2*i:2*i+2])
        targets = {m: pool[k] for m, k in row["moduleTargets"].items()}
        mods, prepared = replay_targets(branch, targets)
        rebuilt, starts = optimize_native(physical_graph(branch, mods, prepared, network_lookahead=True,
                                                        flight_ns=summary.get("flightNs", DEFAULT_FLIGHT_NS),
                                                        transport_sites=target_transport_sites(targets)))
        rebuilt.update(sourceSha256=digest(branch), targetsSha256=digest(targets))
        end = {n["key"]: s+n["ns"] for n, s in zip(rebuilt["nodes"], starts, strict=True)}
        if network:
            validate_instrument(branch, proof)
            expected = endpoint_witness(branch, targets, clock={"nodes": rebuilt["nodes"], "starts": starts},
                                        prepared=prepared)
            if proof["theorem"] != "QCCD.Distributed.NetworkSemantics.chronological_refinement":
                raise ValueError("missing all-readout shared-register refinement")
            if len(run["machine"]["homes"]) <= MAX_REFERENCE_DATA:
                replay = simulate_network(branch, proof)
                recorded = row["networkReplay"]
                if (replay["readouts"] != 2*len(remote) or replay["readouts"] != recorded["readouts"] or
                        any(not math.isclose(replay[k], recorded[k], rel_tol=1e-10)
                            for k in ("branchProbability", "processFidelity"))):
                    raise ValueError("all-readout network replay disagrees with the verified program")
            elif row["networkReplay"] is not None:
                raise ValueError("unexpected statevector result for large shared register")
        else:
            expected = exact_input(branch, mods, prepared, rebuilt, starts)
            if proof["inputColumns"] != 2**model["dataWidth"] or proof["nativePivot"] == [0, 0]:
                raise ValueError("all-readout branch has incomplete clean-input columns")
        if (row["bits"] != list(flags) or clock != rebuilt or timing["starts"] != starts
                or row["dataReadyNs"] != max((end[f"done/{i}"] for i in range(len(branch["jobs"]))), default=0)
                or row["allReturnedNs"] != max(end.values(), default=0)
                or model != expected or row["exactSha256"] != digest(model) or row["clockSha256"] != digest(clock)):
            raise ValueError("all-readout evidence disagrees with compiled branch")
    return summary


def render_modules(run, targets, results, prepared, folder):
    result = results["route-aware"]
    return render_timed_modules(run, targets, prepared, folder, result["witness"]["nodes"], result["receipt"]["starts"])


def render_machine_design(run, frames, clock, path, *, network_routing=None, feedback=None,
                          title="Distributed computation", description="", reproduction=None, related_designs=(),
                          request_map=None):
    from html import escape
    from .whole_machine import CHECKER, html_facts, load_bundle, render_bundle, summary

    bundle = load_bundle(frames)
    scene = summary(bundle)
    source = run.get("routing", {}).get("source", run["source"])
    details = ""
    if feedback is not None:
        bits = ", ".join(f'{escape(k)} = {int(v)}' for k, v in feedback["bits"].items()) or "no readouts"
        details = (f'<h2>Feedback branch {feedback["index"] + 1} of {feedback["count"]}</h2>'
                   f'<p>Observed outcomes were {bits}.</p>')
        if feedback["routing"]:
            rows = []
            for owner, moves, worst in feedback["routing"]:
                module = scene["modules"][int(owner)]
                homes = ", ".join(f'q{q} → {escape(module["initial"][f"q{i}"])}'
                                  for i, q in enumerate(module["homes"]))
                rows.append(f'<tr><td>{escape(owner)}</td><td>{homes}</td><td>{moves}</td><td>{worst}</td></tr>')
            details += ('<p>Each module starts from the same resident sites on every branch. Lean verified '
                        'the smallest worst-case shuttle count for its programs and assigned ports.</p>'
                        '<table><thead><tr><th>QCCD</th><th>Resident starting sites</th><th>Shuttles on this branch</th>'
                        '<th>Worst-case shuttles</th></tr></thead><tbody>' + "".join(rows) + '</tbody></table>')
    if feedback is not None and feedback.get("causal"):
        report = feedback["causal"]
        rows = [f'<tr><td>{lane["module"]}</td><td>{lane["issued"]}</td><td>{lane["beforeAllReadouts"]}</td></tr>'
                for lane in report["lanes"]]
        details += ('<h2>When the controller can issue a command</h2>'
                    '<p>Lean checked each native instruction against the readouts delivered to its module '
                    'by its issue time. A module can continue while readouts are pending when every '
                    'remaining local branch calls for the same instruction.</p>'
                    '<table><thead><tr><th>QCCD</th><th>Native instructions</th>'
                    '<th>Issued while multiple branches were possible</th></tr></thead><tbody>'
                    + ''.join(rows) + '</tbody></table>')
    if feedback is not None and feedback.get("retiming"):
        timing = feedback["retiming"]
        details += (f'<h2>Factory retry timing</h2><p>Lean checked {timing["issued"]} native instructions '
                    f'and {timing["protocolPrerequisites"]} protocol prerequisites. On this readout branch, '
                    'the same instruction sequence can run for any finite factory service times. '
                    'The player shows the recorded service times.</p>')
        edges = feedback["observationEdges"]
        if edges:
            rows = ''.join(f'<tr><td>{escape(sender)}</td><td>{escape(receiver)}</td></tr>'
                           for sender, receiver in edges)
            details += ('<table><thead><tr><th>Required delivery</th><th>Instruction waiting for it</th>'
                        '</tr></thead><tbody>' + rows + '</tbody></table>')
        else:
            details += '<p>The compiled resource order already enforces every required delivery.</p>'
        sweep = feedback.get("timingSweep")
        if sweep:
            details += (f'<p>With up to {sweep["attemptLimit"]} attempts per Bell request, '
                        f'{len(sweep["completed"])} of {sweep["trials"]} simulated factory histories completed. ')
            if sweep["completed"]:
                details += (f'The median data-ready time among completed histories was '
                            f'{sweep["medianDataReadyNs"] / 1e6:.3f} ms. ')
            details += f'{len(sweep["timeouts"])} timed out. '
            if sweep.get("heatChecked"):
                details += f'{len(sweep["thermalFailures"])} exceeded a cooling or gate-entry heat limit. '
            details += 'These timings use the displayed native feedback branch.</p>'
        policy = feedback.get("policy")
        if policy:
            details += (f'<h2>Feedback policy</h2><p>Lean checked all {policy["branches"]} readout branches. '
                        'At each tick the controller can issue its batch using the delivered readouts and '
                        'the durations of completed Bell requests. '
                        f'The online dispatcher reproduced all {policy["replayedTicks"]} event boundaries '
                        'in the displayed run. ')
            if policy.get("channelTheorem") == "QCCD.Distributed.RetimedChannel.complete_channel":
                details += ('For each herald sign pattern, the readout branches together implement the '
                            'input circuit for every finite assignment of Bell-preparation times.</p>')
            else:
                details += 'The readout branches together implement the input circuit on the recorded clock.</p>'
        thermal = feedback.get("thermal")
        if thermal:
            counts = thermal["gateIonChecks"]
            details += (f'<h2>Gate-entry heat</h2><p>Lean checked {sum(counts)} ion entries into two-ion gates '
                        f'across {len(counts)} {"branch" if len(counts) == 1 else "branches"}. Each ion stays '
                        'within the device’s declared heat budget at its gate for every finite Bell-preparation '
                        'time. Cooling takes effect when the addressed ions finish cooling.</p>')
    if network_routing is not None:
        rows = []
        for owner, moves, count in zip(network_routing["modules"], network_routing["moves"],
                                       network_routing["placements"], strict=True):
            module = scene["modules"][owner]
            homes = ", ".join(f'q{q} → {escape(module["initial"][f"q{i}"])}'
                              for i, q in enumerate(module["homes"]))
            rows.append(f"<tr><td>{owner}</td><td>{homes}</td><td>{count}</td><td>{moves}</td></tr>")
        details = (f'<h2>Verified routing</h2><p>The complete machine uses {network_routing["totalMoves"]} '
                   'single-ion shuttles. Lean verified this minimum over the eligible resident placements '
                   'and delivery routes for these programs and factory ports.</p>'
                   '<table><thead><tr><th>QCCD</th><th>Resident starting sites</th>'
                   '<th>Eligible placements</th><th>Shuttles</th></tr></thead>'
                   f'<tbody>{"".join(rows)}</tbody></table>')
    if request_map is not None:
        from .circuit import source_gates

        _, gates = source_gates(source)
        rows = []
        for pair in scene["pairs"]:
            label = request_map[pair["job"]]
            gate = gates[label["sourceGate"]]
            c, t = gate["wires"]
            a, b = label["wires"]
            rows.append(f'<tr><td>{pair["job"]}</td><td>{label["sourceGate"] + 1} · CX q{c} → q{t}</td>'
                        f'<td>q{a} → q{b}</td><td>{label["occurrence"] + 1}</td><td>{label["job"]}</td>'
                        f'<td>{pair["start"] / 1e6:.3f}–{pair["end"] / 1e6:.3f} ms</td></tr>')
        details += ('<h2>Which source gate requested this pair?</h2>'
                    '<p>Select a factory ion during preparation and find its job in this table. '
                    'Matching comparison IDs use the same Bell preparation duration in both designs.</p>'
                    '<table><thead><tr><th>Factory job</th><th>Input gate</th><th>Physical CNOT</th>'
                    '<th>Visit within gate</th><th>Comparison ID</th><th>Preparation in playback</th>'
                    '</tr></thead><tbody>' + ''.join(rows) + '</tbody></table>')
    facts = html_facts(details)
    reproduce = None
    if reproduction:
        links, command = reproduction
        archive = next((href for _, href in links if href.endswith(".zip")), None)
        if archive:
            reproduce = {"href": archive, "name": Path(archive).name}
        facts.append("Files: " + ", ".join(f"{label} ({href})" for label, href in links))
        facts.append("Reproduce: " + " ; ".join(line for line in command.splitlines() if line.strip()))
    if related_designs:
        facts.append("Same circuit on another machine: " + ", ".join(label for label, _ in related_designs))
    return render_bundle(bundle, path, title=title, lede=description or title, facts=facts,
                         index="../../" if reproduction else None, reproduce=reproduce,
                         check=CHECKER if reproduction else None)


def render_timed_modules(run, targets, prepared, folder, nodes, starts):
    folder = Path(folder)
    hardware = layouts(run["machine"])
    folder.mkdir(parents=True, exist_ok=True)
    lanes = {}
    for m, (prog, report) in prepared.items():
        target = targets[str(m)]
        qasm = folder / f"native-{m}.qasm"
        qasm.write_text(target["source"], encoding="utf-8")
        frames = {ins.id: frame for frame, ins in enumerate(prog.instructions)}
        lane = lanes[str(m)] = []
        marks = []
        for node, t in zip(nodes, starts, strict=True):
            if node.get("module") == m:
                i = node["instruction"]
                lane.append([t, t + node["ns"], frames[i], node["kind"]])
                marks.append({"id": i, "frame": frames[i], "label": node["kind"],
                              "note": f'Shared time {t/1e6:.6f}–{(t+node["ns"])/1e6:.6f} ms'})
        residents = [q for q, home in enumerate(run["machine"]["homes"]) if home == m]
        binding = ". ".join(f"Local data ion q{i} holds source qubit q{q}" for i, q in enumerate(residents))
        render_html(hardware[m].arch, prog, report.result, corrected_model(), folder / f"native-{m}.html",
                    headline=f"Continuous distributed execution · module {m}",
                    lede=f"{binding}. This module executes its part of the {len(run['jobs'])}-gate source circuit.",
                    notes={"title": "Shared execution clock", "marks": marks},
                    source=source_map(prog, target["certificate"], qasm))
    network = []
    for node, t in zip(nodes, starts, strict=True):
        if node["kind"] in ("factory", "m1", "m2"):
            job = run["jobs"][node["job"]]
            a, b = [run["machine"]["homes"][q] for q in job["gate"]["wires"]]
            kind = node["kind"]
            name = f"Bell factory {a} ↔ {b}" if kind == "factory" else f"Feedback {kind} · {a} ↔ {b}"
            network.append([t, t + node["ns"], name, str(a), str(b), kind, node["job"]])
    clock = {"lanes": lanes, "network": network}
    (folder / "design-clock.json").write_text(json.dumps(clock), encoding="utf-8")
    from .whole_machine import machine_links, machine_modules, run_segment, save_bundle
    save_bundle(folder, machine_modules(run["machine"]), [run_segment(run, targets, prepared, nodes, starts)],
                machine_links(run["machine"]))
    return clock
