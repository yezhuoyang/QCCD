"""Assign logical wires to fixed QCCD homes before observing any factory attempts."""
from __future__ import annotations

from collections import Counter
from heapq import nsmallest
from itertools import chain, islice, product

from .circuit import MEAN_PAIR_NS, NoPhysicalPlacement, describe, plan, usable_slots, validate_machine


def choose_homes(machine, width, gates, *, minimize_pairs=False):
    caps, slots = machine["capacity"], machine["slots"]
    links = validate_machine(dict(machine, homes=[]), 0)
    hardware = None
    if "endpoints" in machine:
        from .endpoints import layouts, resident_limits

        hardware = layouts(machine)
        caps = resident_limits(machine, hardware, (), ())
    if sum(caps) < width:
        raise NoPhysicalPlacement("insufficient module capacity for the source register")
    supplied = machine.get("homes")
    if supplied is not None and (len(supplied) != width or any(
            type(m) is not int or not 0 <= m < len(caps) for m in supplied)):
        raise ValueError("invalid initial register placement")
    compact = []
    for m, cap in enumerate(caps):
        compact.extend([m] * min(cap, width - len(compact)))
    baseline = tuple(compact if supplied is None else supplied)
    neighbors = [Counter() for _ in range(width)]
    singles = Counter()
    for gate in gates:
        wires = gate["wires"]
        if len(wires) == 1:
            singles[wires[0]] += 1
        else:
            a, b = wires
            neighbors[a][b] += 1
            neighbors[b][a] += 1
    unplaced = {q for q in range(width) if neighbors[q] or singles[q]}
    order, connected = [], Counter()
    while unplaced:
        q = max(unplaced, key=lambda i: (connected[i], neighbors[i].total(), singles[i], -i))
        unplaced.remove(q)
        order.append(q)
        connected.update(neighbors[q])
    # Idle wires can occupy seats needed for a second prefetched Bell pair. Include
    # their module counts in the search only when that changes factory parallelism.
    idle_predecessor = {}
    if hardware is not None and any(neighbors) and any(
            len(layout.available_slots(count, 0)) > max(1, len(layout.available_slots(count, cap)))
            for layout, count, cap in zip(hardware, slots, caps, strict=True)):
        idle = sorted(set(range(width)).difference(order))
        order.extend(idle)
        idle_predecessor = dict(zip(idle[1:], idle))
    modules = [m for m, cap in enumerate(caps) if cap]
    has_port = ([bool(layout.available_slots(n, 1)) for layout, n in zip(hardware, slots, strict=True)]
                if hardware is not None else slots)
    channels = {(a, b): ch for (a, b), ch in links.items() if has_port[a] and has_port[b]}
    channels.update({(b, a): ch for (a, b), ch in list(channels.items())})
    reachable = {m: {m} for m in modules}
    for a, b in channels:
        if caps[a] and caps[b]:
            reachable[a].add(b)
    # Each distinct logical neighbor needs a data seat locally or across one available link.
    seats = {m: sum(caps[n] for n in reachable[m]) for m in modules}
    domains = {q: {m for m in modules if seats[m] > len(neighbors[q])} for q in order}

    def extensions(homes, q):
        occupied = Counter(homes)
        adjacent = {homes[n] for n in neighbors[q] if homes[n] >= 0}
        allowed = domains[q].intersection(*(reachable[n] for n in adjacent))
        future = [r for r in neighbors[q] if homes[r] < 0]
        for m in sorted(allowed):
            if q in idle_predecessor and m < homes[idle_predecessor[q]]:
                continue  # permutations of unreferenced wires have the same cost
            if occupied[m] >= caps[m]:
                continue
            free = {n for n in reachable[m] if occupied[n] + (n == m) < caps[n]}
            if sum(caps[n] - occupied[n] - (n == m) for n in free) < len(future):
                continue
            if all(not free.isdisjoint(domains[r]) for r in future):
                yield homes[:q] + (m,) + homes[q+1:]

    lanes_per_module = ([len(set(row)) for row in machine["factoryLanes"]]
                        if "factoryLanes" in machine else [1] * len(slots))

    def pressure(homes):
        compute, ports, optical = Counter(), Counter(), Counter()
        pairs = 0
        for q in order:
            m = homes[q]
            if m < 0:
                continue
            compute[m] += singles[q] * machine["singleNs"]
            for r, count in neighbors[q].items():
                n = homes[r]
                if r >= q or n < 0:
                    continue
                if m == n:
                    compute[m] += count * machine["localCxNs"]
                else:
                    pairs += count
                    compute[m] += count * machine["remoteCxNs"]
                    compute[n] += count * machine["remoteCxNs"]
                    ports[m] += count
                    ports[n] += count
                    optical[channels[m,n]] += count
        loads = ((count + lanes_per_module[m] - 1) // lanes_per_module[m] for m, count in ports.items())
        serial = max(max(loads, default=0), max(optical.values(), default=0))
        return max(max(compute.values(), default=0), serial * MEAN_PAIR_NS), pairs, homes

    def fill_idle(homes):
        result = list(homes)
        limits = caps if hardware is None else resident_limits(machine, hardware, homes, gates)
        free = Counter(dict(enumerate(limits)))
        free.subtract(m for m in homes if m >= 0)
        if any(n < 0 for n in free.values()) or sum(free.values()) < homes.count(-1):
            return None
        for q, m in enumerate(homes):
            if m < 0:
                preferred = baseline[q]
                chosen = preferred if free[preferred] else next(m for m in modules if free[m])
                result[q] = chosen
                free[chosen] -= 1
        return tuple(result)

    empty = (-1,) * width
    frontier, truncated = [empty], False
    for q in order:
        candidates = (h for base in frontier for h in extensions(base, q))
        first = list(islice(candidates, 65))
        if len(first) > 64:
            truncated = True
            frontier = nsmallest(64, chain(first, candidates), key=pressure)
        else:
            frontier = first
        if not frontier:
            break
    occupancy = Counter(baseline)
    feasible_baseline = (all(occupancy[m] <= caps[m] for m in occupancy) and fill_idle(baseline) is not None and
                         all(baseline[q] == baseline[n] or (baseline[q], baseline[n]) in channels
                             for q in order for n in neighbors[q]))
    finalists = {complete for h in frontier if (complete := fill_idle(h)) is not None}
    if feasible_baseline:
        finalists.add(baseline)
    if not finalists and truncated:
        # Beam pruning is a cost heuristic. It cannot decide that a topology is infeasible.
        stack = [iter([empty])]
        while stack:
            h = next(stack[-1], None)
            if h is None:
                stack.pop()
            elif len(stack) > len(order):
                complete = fill_idle(h)
                if complete is not None:
                    finalists.add(complete)
                    break
            else:
                stack.append(extensions(h, order[len(stack)-1]))
    if not finalists:
        raise NoPhysicalPlacement("no capacity-respecting direct-link placement for the source interactions")

    def score(homes):
        candidate = dict(machine, homes=list(homes))
        ops, critical = describe(candidate, gates, links)
        _, predictions, winner = plan(candidate, ops, critical, available=usable_slots(candidate, hardware))
        return predictions[winner][0], sum(op[1] is not None for op in ops)

    scores = {homes: score(homes) for homes in finalists}
    def rank(homes):
        duration, calls = scores[homes]
        objective = (calls, duration) if minimize_pairs else (duration, calls)
        return objective, homes != baseline, homes

    best = min(scores, key=rank)
    prediction, pairs = scores[best]
    return dict(machine, homes=list(best)), {
        "inputHomes": supplied, "baselineHomes": list(baseline),
        "baselinePredictedNs": scores[baseline][0] if feasible_baseline else None,
        "predictedNs": prediction, "remoteGates": pairs, "placementsScored": len(scores),
        "exhaustiveActivePlacements": not truncated,
    }


def placement_witness(run):
    """Build a uniform-service forecast and a lower bound, independently checked in Lean."""
    machine, gates = run["machine"], run["sourceGates"]
    width = len(machine["homes"])
    ops, critical = describe(machine, gates, validate_machine(machine, width))
    _, predictions, winner = plan(machine, ops, critical)
    predicted, rows, _ = predictions[winner]
    forecast = []
    for job, (start, finish, prep) in zip(run["jobs"], rows, strict=True):
        if prep is not None:
            prep = dict(prep, attempts=[{"targets": [1, 1], "durationNs": MEAN_PAIR_NS}])
        forecast.append(dict(job, startNs=start, endNs=finish, prep=prep))

    local, remote = machine["localCxNs"], machine["remoteCxNs"] + MEAN_PAIR_NS
    unary = machine["singleNs"] if any(len(g["wires"]) == 1 for g in gates) else 0
    pairs = {tuple(g["wires"]) for g in gates if len(g["wires"]) == 2}
    capacities = machine["capacity"]
    enumerate_homes = len(capacities)**width <= 65536
    lower = max(unary, min(local, remote) if pairs else 0)
    if enumerate_homes and pairs:
        floors = (max(unary, *(local if h[q] == h[r] else remote for q, r in pairs))
                  for h in product(range(len(capacities)), repeat=width)
                  if all(h.count(m) <= cap for m, cap in enumerate(capacities)))
        lower = min(floors)
    return {"machine": machine, "sourceGates": gates, "jobs": run["jobs"], "forecast": forecast,
            "pairNs": MEAN_PAIR_NS, "lowerNs": lower, "predictedNs": predicted, "enumerate": enumerate_homes}


def certify_placement(run, saved=None):
    import hashlib

    from .admission import PLACEMENT, certify, checker_hash, run_bytes

    witness = placement_witness(run)
    proof = certify(witness, checker=PLACEMENT) if saved is None else saved
    if (proof["checker_sha256"] != checker_hash(PLACEMENT, witness["machine"]) or
            proof["run_sha256"] != hashlib.sha256(run_bytes(witness)).hexdigest() or
            proof["theorem"] != "QCCD.Distributed.Placement.all_schedules_bound" or
            proof["circuitTheorem"] != "QCCD.Distributed.Circuit.compile_correct" or
            any(proof[k] != witness[k] for k in ("pairNs", "lowerNs", "predictedNs")) or
            proof["optimal"] != (witness["lowerNs"] == witness["predictedNs"])):
        raise ValueError("placement proof differs from the circuit or forecast schedule")
    return proof
