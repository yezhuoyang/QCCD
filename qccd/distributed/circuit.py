"""Schedule a register of fixed-home data ions and endpoint Bell factories on a direct-link network."""
from __future__ import annotations

import random
from collections import Counter
from itertools import product

from ..qec.qasm import parse_qasm
from .factory import (
    CYCLE_NS,
    EXCITATION,
    HERALD_PROBABILITY,
    SERIAL_FIXED_US,
    sample_attempt,
)

MEAN_PAIR_NS = round((2 * CYCLE_NS / HERALD_PROBABILITY + SERIAL_FIXED_US * 1000)
                     / ((1 - EXCITATION) ** 2 / 2))


class NoPhysicalPlacement(ValueError):
    """Placement or routing failed to find a usable QCCD assignment."""


def source_gates(source):
    circuit = parse_qasm(source, extra_single={"t": "T", "tdg": "T_DAG"}, strict_circuit=True)
    gates = []
    for op in circuit.ops:
        if op.name in ("M", "R"):
            raise ValueError(f"line {op.line}: {op.name} needs explicit lowering to the distributed gate set")
        if op.name == "CZ":
            a, b = op.qubits
            gates.extend([dict(name="H", wires=[b]), dict(name="CX", wires=[a, b]), dict(name="H", wires=[b])])
        elif op.name == "SWAP":
            a, b = op.qubits
            gates.extend(dict(name="CX", wires=[control, target]) for control, target in ((a, b), (b, a), (a, b)))
        else:
            gates.append({"name": op.name, "wires": list(op.qubits)})
    return circuit.n_qubits, gates


def gates_qasm(width, gates):
    qasm = ["OPENQASM 2.0;", 'include "qelib1.inc";', f'qreg q[{width}];']
    for gate in gates:
        name = {"I": "id", "S_DAG": "sdg", "T_DAG": "tdg"}.get(gate["name"], gate["name"].lower())
        qasm.append(f"{name} " + ",".join(f"q[{q}]" for q in gate["wires"]) + ";")
    return "\n".join(qasm) + "\n"


def check_source_lowering(source):
    from .admission import SOURCE_LOWERING, certify

    width, gates = source_gates(source)
    return certify(dict(source=source, expanded=gates_qasm(width, gates)), checker=SOURCE_LOWERING)


def register_interface(run):
    """The active local registers and ordered work ports at a possible block boundary."""
    homes = run["machine"]["homes"]
    rows = run["machine"].get("reservedWorkPorts")
    active = {m: set(rows[m]) for m in set(homes)} if rows is not None else {}
    for job in run["jobs"]:
        for side, wire in enumerate(job["gate"]["wires"]):
            ports = active.setdefault(homes[wire], set())
            if job["prep"] is not None:
                ports.add(job["prep"]["slots"][side])
    return tuple(homes), tuple((m, tuple(sorted(ports))) for m, ports in sorted(active.items()))


def natural(x):
    return type(x) is int and x >= 0


def factory_lane(machine, module, slot):
    return machine["factoryLanes"][module][slot] if "factoryLanes" in machine else 0


def factory_lock(machine, module, slot):
    lane = factory_lane(machine, module, slot)
    return f"factory/{module}/{lane}" if lane else f"factory/{module}"


JOINT_POLICIES = ("joint-shuttles", "whole-itinerary")
ENDPOINT_POLICIES = ("greedy-first", "minimum-moves", "place-and-route", *JOINT_POLICIES)
FIXED_ENTRY_POLICIES = ("greedy-first", "minimum-moves", *JOINT_POLICIES)


def validate_machine(machine, width, *, gates=None, hardware=None):
    if "factorySearchLimit" in machine and (not natural(machine["factorySearchLimit"]) or not machine["factorySearchLimit"]):
        raise ValueError("factorySearchLimit must be a positive number of assignments")
    if machine.get("endpointRouting", "greedy-first") not in ENDPOINT_POLICIES:
        raise ValueError("unknown endpoint routing policy")
    if machine.get("factoryPortPolicy", "ordered") not in ("ordered", "lane-aware"):
        raise ValueError("unknown factory port allocation policy")
    if machine.get("routing", "direct") not in ("bridge", "direct"):
        raise ValueError("unknown distributed routing mode")
    homes, capacities, slots = (machine[k] for k in ("homes", "capacity", "slots"))
    if (len(homes) != width or len(slots) != len(capacities)
            or not all(natural(v) for v in [*homes, *capacities, *slots])
            or any(h >= len(capacities) for h in homes)):
        raise ValueError("invalid register placement or module capacity")
    if "factoryLanes" in machine:
        lanes = machine["factoryLanes"]
        if (not isinstance(lanes, list) or len(lanes) != len(slots) or
                any(not isinstance(row, list) or len(row) != count or not all(natural(k) for k in row)
                    for row, count in zip(lanes, slots))):
            raise ValueError("factoryLanes must name one preparation lane per output slot on each module")
    occupancy = Counter(homes)
    if "reservedWorkPorts" in machine:
        rows = machine["reservedWorkPorts"]
        if (not isinstance(rows, list) or len(rows) != len(slots)
                or any(not isinstance(row, list) or not all(natural(s) and s < count for s in row)
                       or sorted(set(row)) != row for row, count in zip(rows, slots))):
            raise ValueError("reservedWorkPorts must list distinct installed ports in ascending order per module")
    if any(occupancy[m] > cap for m, cap in enumerate(capacities)):
        raise ValueError("data placement exceeds module capacity")
    if gates is not None and "endpoints" in machine:
        from .endpoints import layouts, resident_limits

        hardware = layouts(machine) if hardware is None else hardware
        limits = resident_limits(machine, hardware, homes, gates)
        for m, limit in enumerate(limits):
            if occupancy[m] > limit:
                if not any(s < slots[m] for s in hardware[m].connected_ports) and slots[m] and limit == 0:
                    raise NoPhysicalPlacement(f"module {m} has no usable factory port with a shuttle route through "
                                              f"{hardware[m].storage} to {hardware[m].gate}")
                raise NoPhysicalPlacement(f"module {m} lacks distinct resident sites after reserving its active factory ports")
    links = {}
    for item in machine["links"]:
        a, b, channel = (item[k] for k in ("a", "b", "channel"))
        if (not all(natural(x) for x in (a, b, channel)) or not a < b < len(capacities)
                or (a, b) in links):
            raise ValueError("links require unique ordered module pairs and a channel")
        links[a, b] = channel
    if any(not natural(machine[k]) or machine[k] == 0 for k in ("singleNs", "localCxNs", "remoteCxNs")):
        raise ValueError("gate durations must be positive integer nanoseconds")
    return links


def describe(machine, gates, links):
    """Find the last user of each wire, then estimate the longest remaining dependency chain."""
    last, ops = {}, []
    for i, gate in enumerate(gates):
        wires = gate["wires"]
        modules = tuple(dict.fromkeys(machine["homes"][q] for q in wires))
        channel = None
        if len(modules) == 2:
            channel = links.get(tuple(sorted(modules)))
            if channel is None or any(machine["slots"][m] == 0 for m in modules):
                raise ValueError(f"gate {i} requires a direct link and a pair slot at both ends")
        duration = machine["remoteCxNs" if channel is not None else "localCxNs" if len(wires) == 2 else "singleNs"]
        parents = {last[q] for q in wires if q in last}
        ops.append((modules, channel, duration, parents))
        last.update(dict.fromkeys(wires, i))
    downstream = [0] * len(ops)
    for i in reversed(range(len(ops))):
        _, channel, duration, parents = ops[i]
        downstream[i] += duration + (MEAN_PAIR_NS if channel is not None else 0)
        for parent in parents:
            downstream[parent] = max(downstream[parent], downstream[i])
    return ops, sorted(range(len(ops)), key=lambda i: (-downstream[i], i))


def usable_slots(machine, hardware=None):
    if "endpoints" not in machine:
        return [range(count) for count in machine["slots"]]
    from .endpoints import layouts

    occupancy = Counter(machine["homes"])
    if hardware is None:
        hardware = layouts(machine)
    lane_rows = machine.get("factoryLanes") if machine.get("factoryPortPolicy") == "lane-aware" else None
    return [layout.available_slots(count, occupancy[m], lane_rows[m] if lane_rows else None)
            for m, (layout, count) in enumerate(zip(hardware, machine["slots"], strict=True))]


def dispatch_slots(machine, available):
    if "reservedWorkPorts" not in machine:
        return available
    return [[s for s in row if s in parked] or row
            for row, parked in zip(available, machine["reservedWorkPorts"], strict=True)]


def schedule(machine, ops, order, prefetch, durations, fixed_slots=None, *, available=None):
    """Use distinct clocks for computation, factory ports, optical channels and output memories.

    Resource order and slot assignments come from expected costs. Replaying with measured
    attempt durations changes only event times and never consults future detector outcomes.
    """
    compute = [0] * len(machine["capacity"])
    lanes = {}
    channels = {}
    memory = [[0] * s for s in machine["slots"]]
    available = usable_slots(machine) if available is None else available
    # Issue new requests to the parked work ions when their ports are usable.
    # Recorded schedules can still replay older allocations with additional active ports.
    if fixed_slots is None:
        available = dispatch_slots(machine, available)
    rows = [None] * len(ops)
    choices = {}
    for i in order:
        modules, channel, duration, parents = ops[i]
        ready = max((rows[p][1] for p in parents), default=0)
        gate_ready = max(ready, *(compute[m] for m in modules))
        prep = None
        if channel is not None:
            def slot_ready(m, s):
                return max(memory[m][s], lanes.get((m, factory_lane(machine, m, s)), 0))

            slots = (fixed_slots[i] if fixed_slots is not None else
                     tuple(min(available[m], key=lambda s: (slot_ready(m, s), memory[m][s])) for m in modules))
            if fixed_slots is not None and any(s not in available[m] for m, s in zip(modules, slots, strict=True)):
                raise ValueError("factory slot displaces a resident ion on the selected layout")
            choices[i] = slots
            begin = max(0 if prefetch else gate_ready, channels.get(channel, 0),
                        *(slot_ready(m, s) for m, s in zip(modules, slots)))
            arrival = begin + durations[i]
            prep = {"pair": i, "beginNs": begin, "readyNs": arrival, "slots": list(slots)}
            channels[channel] = arrival
            for m, s in zip(modules, slots):
                lanes[m, factory_lane(machine, m, s)] = arrival
            gate_ready = max(gate_ready, arrival)
        end = gate_ready + duration
        for m in modules:
            compute[m] = end
        if prep is not None:
            for m, s in zip(modules, choices[i]):
                memory[m][s] = end
        rows[i] = gate_ready, end, prep
    return max(compute, default=0), rows, choices


def search_order(machine, ops, estimates, initial, *, available=None):
    """Exhaust small dependency graphs. On larger graphs try bounded precedence-safe insertions."""
    best = list(initial)
    available = usable_slots(machine) if available is None else available
    score = schedule(machine, ops, best, True, estimates, available=available)[0]

    def consider(candidate):
        nonlocal best, score
        finish = schedule(machine, ops, candidate, True, estimates, available=available)[0]
        if finish < score:
            score, best = finish, candidate.copy()

    if len(ops) <= 7:
        def visit(prefix, remaining):
            if not remaining:
                consider(prefix)
                return
            for i in sorted(remaining):
                if ops[i][3].isdisjoint(remaining):
                    visit([*prefix, i], remaining - {i})
        visit([], set(initial))
    elif estimates:
        # Promote remote requests past independent work. Re-evaluate the complete
        # calendar, so an earlier start cannot hide a later conflict on another link.
        trials = 0
        positions = {gate: idx for idx, gate in enumerate(best)}
        for i in initial:
            if i not in estimates:
                continue
            at = positions[i]
            lower = max((positions[p] + 1 for p in ops[i][3]), default=0)
            base = best
            for dest in sorted({lower, (at + lower) // 2, at - 1}):
                if lower <= dest < at:
                    consider(base[:dest] + [i] + base[dest:at] + base[at+1:])
                    trials += 1
                    if trials == 64:
                        return best
            if best is not base:
                positions = {gate: idx for idx, gate in enumerate(best)}
    return best


def port_domains(machine, ops, order, reference, available):
    """Grow a bounded Cartesian product around the earliest-ready port choices."""
    eligible = dispatch_slots(machine, available)
    rows = {}
    axes = []
    for i in order:
        if i not in reference:
            continue
        rows[i] = []
        for m, first in zip(ops[i][0], reference[i], strict=True):
            domain = [first]
            rows[i].append(domain)
            same_lane = factory_lane(machine, m, first)
            others = sorted((s for s in eligible[m] if s != first),
                            key=lambda s: (factory_lane(machine, m, s) == same_lane, s))
            if others:
                axes.append((domain, others))
    size = 1
    while axes:
        pending = []
        for domain, others in axes:
            count = len(domain)
            expanded = size // count * (count + 1)
            if expanded > machine["factorySearchLimit"]:
                continue
            domain.append(others[count-1])
            size = expanded
            if count < len(others):
                pending.append((domain, others))
        axes = pending
    return rows


def search_ports(machine, ops, order, durations, reference, available):
    domains = port_domains(machine, ops, order, reference[2], available)
    axes = [(i, side, row) for i, sides in domains.items() for side, row in enumerate(sides) if len(row) > 1]
    choices = {i: list(pair) for i, pair in reference[2].items()}
    best = reference
    alternatives = product(*(row for _, _, row in axes))
    next(alternatives)  # The first assignment is the already priced incumbent.
    for assignment in alternatives:
        for (i, side, _), slot in zip(axes, assignment, strict=True):
            choices[i][side] = slot
        fixed = {i: tuple(pair) for i, pair in choices.items()}
        candidate = schedule(machine, ops, order, True, durations, fixed, available=available)
        if candidate[0] < best[0]:
            best = candidate
    return best


def plan(machine, ops, critical, *, available=None):
    available = usable_slots(machine) if available is None else available
    original = list(range(len(ops)))
    estimates = {i: MEAN_PAIR_NS for i in original if ops[i][1] is not None}
    policies = [("on-demand", original, False), ("source-prefetch", original, True),
                ("critical-prefetch", critical, True)]
    predictions = [schedule(machine, ops, order, early, estimates, available=available) for _, order, early in policies]
    best = min((1, 2), key=lambda k: predictions[k][0])
    improved = search_order(machine, ops, estimates, policies[best][1], available=available) if estimates else original
    policies.append(("searched-prefetch", improved, True))
    ports = schedule(machine, ops, improved, True, estimates, available=available)
    if "factorySearchLimit" in machine and estimates:
        ports = search_ports(machine, ops, improved, estimates, ports, available)
    predictions.append(ports)
    winner = min(range(len(policies)), key=lambda k: predictions[k][0])
    return policies, predictions, winner


def realize(machine, ops, planning, actual):
    policies, predictions, winner = planning
    available = usable_slots(machine)
    realized = [schedule(machine, ops, order, early, actual, predicted[2], available=available)
                for (_, order, early), predicted in zip(policies, predictions)]
    comparison = [{"policy": name, "predictedNs": predicted[0], "realizedNs": result[0]}
                  for (name, _, _), predicted, result in zip(policies, predictions, realized)]
    return policies[winner][0], realized[winner][1], comparison


def check_placement(bundle):
    """Replay the placement search when the optimizer selected data homes."""
    machine, gates = bundle["machine"], bundle["sourceGates"]
    if "placement" in bundle:
        from .placement import choose_homes

        original = dict(machine)
        supplied = bundle["placement"]["inputHomes"]
        if supplied is None:
            original.pop("homes")
        else:
            original["homes"] = supplied
        selected, report = choose_homes(original, len(machine["homes"]), gates)
        if selected != machine or report != bundle["placement"]:
            raise ValueError("reported placement differs from the replayed hardware search")


def check_performance(bundle):
    """Recover policy selection and all four reported makespans solely from the saved attempts."""
    check_placement(bundle)
    machine, gates = bundle["machine"], bundle["sourceGates"]
    links = validate_machine(machine, len(machine["homes"]), gates=gates)
    ops, critical = describe(machine, gates, links)
    actual = {i: sum(a["durationNs"] for a in j["prep"]["attempts"])
              for i, j in enumerate(bundle["jobs"]) if j["prep"] is not None}
    policy, rows, comparison = realize(machine, ops, plan(machine, ops, critical), actual)
    if bundle["policy"] != policy or bundle["comparison"] != comparison:
        raise ValueError("reported policy or makespans disagree with the replayed cost model")
    for j, (start, end, prep) in zip(bundle["jobs"], rows, strict=True):
        recorded = j["prep"]
        reservation = {k: v for k, v in recorded.items() if k != "attempts"} if recorded else None
        if (j["startNs"], j["endNs"], reservation) != (start, end, prep):
            raise ValueError("reported schedule differs from the selected policy")


def timed_attempt(rng):
    attempt = sample_attempt(rng)
    attempt["durationNs"] = round(sum(attempt["cycles"]) * CYCLE_NS) + 1000 * SERIAL_FIXED_US
    return attempt


def factory_draws(seed, job, limit):
    """Draw one bounded factory history using the same stream on competing floorplans."""
    rng = random.Random(f"qccd-serial-factory/{seed}/{job}")
    attempts = []
    for _ in range(limit):
        attempt = timed_attempt(rng)
        attempts.append(attempt)
        if attempt["targets"] == [1, 1]:
            negative = attempt["signs"][0] != attempt["signs"][1]
            return attempts, (negative, bool(rng.randrange(2)), bool(rng.randrange(2)))
    return attempts, None


def scheduled_jobs(machine, gates, ops, planning, histories, actual, flags):
    policy, rows, comparison = realize(machine, ops, planning, actual)
    jobs = []
    for i, (start, end, prep) in enumerate(rows):
        if prep is not None:
            prep["attempts"] = histories[i]
        negative, x, z = flags.get(i, (False, False, False))
        jobs.append({"gate": gates[i], "startNs": start, "endNs": end, "prep": prep,
                     "negative": negative, "m1": x, "m2": z})
    return {"policy": policy, "comparison": comparison, "jobs": jobs}


def prepare_circuit(source, machine, *, optimize_placement=False, relay_policy=None):
    """Resolve homes, routes and candidate issue orders before any optical observation."""
    from .optical_cut import OpticalPlacementError

    try:
        return _prepare_circuit(source, machine, optimize_placement=optimize_placement, relay_policy=relay_policy)
    except NoPhysicalPlacement as failure:
        # The native register treats reservations as exclusive. Ordinary circuit
        # scheduling can still fall back to another port, so its failures need
        # a witness under the original circuit policy.
        if "endpoints" not in machine or "reservedWorkPorts" in machine:
            raise
        from .native_rails import rail_cut
        from .native_seats import seat_cut

        proposal = {k: v for k, v in machine.items() if k != "homes"} if optimize_placement else machine
        try:
            width, gates = source_gates(source)
            seat_cut(source, proposal, width, gates)
            rail_cut(source, proposal, width, gates)
        except OpticalPlacementError as cut:
            raise OpticalPlacementError(str(failure), cut.witness) from failure
        raise


def _prepare_circuit(source, machine, *, optimize_placement, relay_policy):
    # Preserve the original port policy for historical replays. Record the new policy
    # when different lanes compete for the same pool of resident sites.
    lanes = machine.get("factoryLanes")
    if ("factoryPortPolicy" not in machine and "endpoints" in machine and isinstance(lanes, list)
            and any(isinstance(row, list) and all(natural(k) for k in row) and 1 < len(set(row)) < len(row)
                    for row in lanes)):
        machine = dict(machine, factoryPortPolicy="lane-aware")
    routing = {}
    if machine.get("routing") == "bridge":
        from .bridge import routed_source

        source, machine, route = routed_source(source, machine, optimize_placement=optimize_placement,
                                              policy="load-aware" if relay_policy is None else relay_policy)
        routing["routing"] = route
        optimize_placement = False
    elif relay_policy is not None:
        raise ValueError("select the bridge routing profile to use a relay policy")
    width, gates = source_gates(source)
    placement = {}
    if not routing:
        from .optical_cut import check_direct, check_regions
        check_regions(source, machine, width, gates, fixed="homes" in machine and not optimize_placement)
        if "homes" in machine and not optimize_placement:
            check_direct(source, machine, width, gates, fixed=True)
    if optimize_placement or "homes" not in machine:
        from .placement import choose_homes

        try:
            machine, report = choose_homes(machine, width, gates)
        except ValueError:
            if not routing:
                check_direct(source, machine, width, gates, fixed=False)
            raise
        placement["placement"] = report
    links = validate_machine(machine, width, gates=gates)
    ops, critical = describe(machine, gates, links)
    planning = plan(machine, ops, critical)
    return dict(source=source, machine=machine, sourceGates=gates, **placement, **routing), ops, planning


def compile_circuit(source, machine, *, seed=1, attempt_limit=64, optimize_placement=False, relay_policy=None):
    """Return a finite sampled branch, or a timeout with no completed-circuit claim."""
    if not natural(attempt_limit) or attempt_limit == 0:
        raise ValueError("attempt limit must be positive")
    prepared, ops, planning = prepare_circuit(source, machine, optimize_placement=optimize_placement,
                                              relay_policy=relay_policy)
    machine, gates = prepared["machine"], prepared["sourceGates"]
    actual, histories, flags = {}, {}, {}
    for i, (_, channel, _, _) in enumerate(ops):
        if channel is None:
            continue
        trials, outcomes = factory_draws(seed, i, attempt_limit)
        if outcomes is None:
            stopped = {"status": "timeout", "sourceGate": i, "attempts": trials, "seed": seed,
                       **({"machine": machine, "placement": prepared["placement"]} if "placement" in prepared else {})}
            if "routing" in prepared:
                route = prepared["routing"]
                spans = iter(route["cxSpans"])
                offset = 0
                for original, gate in enumerate(source_gates(route["source"])[1]):
                    size = next(spans) if gate["name"] == "CX" else 1
                    if i < offset + size:
                        stopped.update(sourceGate=original, loweredGate=i, relayStep=i-offset,
                                       machine=machine, source=prepared["source"], routing=route)
                        break
                    offset += size
            return stopped
        histories[i] = trials
        actual[i] = sum(x["durationNs"] for x in trials)
        flags[i] = outcomes
    return {"format": "qccd.distributed-circuit.v1", "status": "completed", "seed": seed, **prepared,
            **scheduled_jobs(machine, gates, ops, planning, histories, actual, flags)}


def calibrate_circuit(source, machine):
    """Build one admissible reference arm at the model's mean Bell service time for pulse synthesis."""
    prepared, ops, planning = prepare_circuit(source, machine)
    fixed = SERIAL_FIXED_US * 1000
    cycles = max(1, round((MEAN_PAIR_NS - fixed) / (2 * CYCLE_NS)))
    duration = fixed + round(2 * cycles * CYCLE_NS)
    histories = {i: [dict(cycles=[cycles, cycles], signs=[1, 1], targets=[1, 1], durationNs=duration)]
                 for i, (_, channel, _, _) in enumerate(ops) if channel is not None}
    actual = dict.fromkeys(histories, duration)
    flags = dict.fromkeys(histories, (False, False, False))
    jobs = scheduled_jobs(prepared["machine"], prepared["sourceGates"], ops, planning, histories, actual, flags)
    return dict(format="qccd.distributed-circuit.v1", status="completed", factoryCalibration="mean-service",
                **prepared, **jobs)
