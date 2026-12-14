"""Bind the optimizer's candidate orders and port assignments to the QCCDCert scheduler."""
from .admission import BRIDGE_CONNECTIVITY, CIRCUIT_CLOCK, PORT_DISPATCH, certify, run_bytes
from .circuit import (MEAN_PAIR_NS, check_placement, describe, plan, port_domains, prepare_circuit, schedule, source_gates,
                      usable_slots, validate_machine)
from .endpoints import layouts

PLAN_FORMAT = "qccd.distributed-plan.v3"
PLAN_FORMATS = (PLAN_FORMAT, "qccd.distributed-plan.v2", "qccd.distributed-plan.v1")


def relay_record(placement):
    """Return the single placement witness and the name used in native archives."""
    if ("plan" in placement) == ("run" in placement):
        raise ValueError("expected exactly one relay plan or completed relay run")
    if "plan" in placement:
        if placement["plan"].get("format") not in PLAN_FORMATS:
            raise ValueError("unrecognized relay plan format")
        return placement["plan"], "relay-plan.json"
    return placement["run"], "relay-run.json"


def relay_demand_input(plan):
    from .bridge import optical_levels

    source = plan["routing"]["source"]
    return dict(source=source, plan=plan,
                levels=optical_levels(plan["machine"], source_gates(source)[1], all_homes=True))


def check_saved_forecast(plan, proof):
    if ("schedule" in plan and run_bytes(plan["schedule"]) != run_bytes(forecast(proof, plan["format"]))
            or "certificate" in plan and run_bytes(plan["certificate"]) != run_bytes(proof)):
        raise ValueError("saved relay forecast differs from fresh verification")


def forecast(proof, plan_format=PLAN_FORMAT):
    fields = ("sourceGate", "prepareNs", "readyNs", "gateStartNs", "gateEndNs")
    schedule = dict(policy=proof["policy"], predictedNs=proof["predictedNs"], comparison=proof["comparison"],
                    gates=[dict(zip(fields, row, strict=True)) for row in proof["rows"]])
    if plan_format == PLAN_FORMAT:
        schedule["portAllocations"] = proof["portAllocations"]
        if "portSearch" in proof:
            schedule["portSearch"] = proof["portSearch"]
    elif plan_format == "qccd.distributed-plan.v2":
        transport = {"reachablePorts", "journeyChecker", "blockedJourneys", "disconnectedSlots", "transportCutTheorem"}
        schedule["portAllocations"] = [{k: v for k, v in row.items() if k not in transport}
                                       for row in proof["portAllocations"]]
    return schedule


def candidates(planning):
    policies, predictions, _ = planning
    return [dict(policy=name, prefetch=early, choices=[
        dict(id=i, slots=list(slots[i]) if i in slots else None) for i in order])
        for (name, order, early), (_, _, slots) in zip(policies, predictions, strict=True)]


def plan_circuit(source, machine, *, optimize_placement=False, relay_policy=None):
    prepared, _, planning = prepare_circuit(source, machine, optimize_placement=optimize_placement,
                                            relay_policy=relay_policy)
    return dict(format=PLAN_FORMAT, status="planned", **prepared, candidates=candidates(planning))


def port_witness(hardware, available):
    from ..cert.machine import translate
    from ..cost import corrected_model

    rows = []
    for layout, slots in zip(hardware, available, strict=True):
        row = dict(geometry=layout.arch.device.to_json(), slots=list(slots))
        if layout.ports:
            tr = translate(layout.arch, corrected_model(), [])
            geometry = tr.hardware["device"]["base"]["geometry"]
            row["nativeGeometry"] = geometry
            row["nativeJourneys"] = native_journeys(layout, geometry)
        rows.append(row)
    return rows


def native_journeys(layout, geometry):
    """Give Lean directed path IDs for each port's outward and return journey."""
    from collections import defaultdict

    outgoing = defaultdict(list)
    for i, path in enumerate(geometry["paths"]):
        outgoing[path["src"]].append((path["dst"], i))
    indices = {site["name"]: i for i, site in enumerate(geometry["sites"])}

    def route(src, dst):
        start, end = indices[src], indices[dst]
        previous = {start: None}
        queue = [start]
        for site in queue:
            if site == end:
                break
            for neighbor, path in outgoing[site]:
                if neighbor not in previous:
                    previous[neighbor] = (site, path)
                    queue.append(neighbor)
        else:
            raise ValueError(f"{layout.arch.name} has no native shuttle path from {src} to {dst}")
        paths = []
        while end != start:
            end, path = previous[end]
            paths.append(path)
        return paths[::-1]

    if not layout.connected_ports:
        return []
    s, g = layout.storage, layout.gate
    outward, inward = route(s, g), route(g, s)
    ports = (layout.ports[i] for i in layout.connected_ports)
    return [dict(port=p, legs=[route(p, s), outward, inward, route(s, p)]) for p in ports]


def certify_dispatch(bundle):
    machine = bundle["machine"]
    width, gates = source_gates(bundle["source"])
    if gates != bundle["sourceGates"]:
        raise ValueError("resource plan differs from the source circuit")
    hardware = layouts(machine) if "endpoints" in machine else None
    links = validate_machine(machine, width, gates=gates, hardware=hardware)
    available = usable_slots(machine, hardware)
    ops, critical = describe(machine, gates, links)
    planning = plan(machine, ops, critical, available=available)
    policies, predictions, winner = planning
    proposed = candidates(planning)
    planned = bundle["format"] in PLAN_FORMATS
    if planned and (bundle["status"] != "planned" or "jobs" in bundle
                    or run_bytes(bundle["candidates"]) != run_bytes(proposed)):
        raise ValueError("saved plan differs from the pre-herald optimizer")
    if planned:
        check_placement(bundle)
    witness = dict(machine=machine, source=bundle["source"], sourceGates=gates, candidates=proposed,
                   pairNs=MEAN_PAIR_NS, jobs=None if planned else bundle["jobs"])
    if hardware is not None:
        witness["portAllocations"] = port_witness(hardware, available)
    checker = CIRCUIT_CLOCK
    if "factorySearchLimit" in machine:
        order = policies[-1][1]
        estimates = {i: MEAN_PAIR_NS for i in order if ops[i][1] is not None}
        reference = schedule(machine, ops, order, True, estimates, available=available)[2]
        domains = port_domains(machine, ops, order, reference, available)
        witness["portDomains"] = [dict(id=i, ports=domains.get(i), reference=reference.get(i)) for i in order]
        checker = PORT_DISPATCH
    proof = certify(witness, checker=checker)
    if (proof["policy"] != policies[winner][0] or proof["predictedNs"] != predictions[winner][0]
            or [row["predictedNs"] for row in proof["comparison"]] != [p[0] for p in predictions]):
        raise ValueError("optimizer forecasts or policy selection differ from the Lean scheduler")
    if planned:
        _, rows, _ = predictions[winner]
        expected = []
        for i in policies[winner][1]:
            begin, end, prep = rows[i]
            expected.append([i, prep["beginNs"] if prep else None, prep["readyNs"] if prep else None, begin, end])
        if proof["rows"] != expected:
            raise ValueError("forecast gate or pair timing differs from the Lean scheduler")
        if machine.get("routing") == "bridge" or "routing" in bundle:
            from .bridge import check_routing

            check_routing(bundle)
            proof["sourceRouting"] = certify(bundle, checker=BRIDGE_CONNECTIVITY)
    elif bundle["policy"] != proof["policy"] or bundle["comparison"] != proof["comparison"]:
        raise ValueError("recorded policy or completion times differ from the Lean scheduler")
    return proof
