"""Lower CNOTs across fixed QCCD homes using occupied relay wires on optical paths."""
from collections import Counter, defaultdict, deque
from heapq import heappop, heappush
from itertools import product

from .circuit import NoPhysicalPlacement, describe, gates_qasm, plan, source_gates, usable_slots, validate_machine
from .optical_cut import check_regions, components


def bridge_edges(wires):
    edges = list(zip(wires, wires[1:]))
    if len(edges) <= 1:
        return edges
    # The two return sweeps cancel all dependence on the relays' original data.
    return [*edges, *reversed(edges[:-1]), *edges[1:], *reversed(edges[1:-1])]


def _path(start, end, network, load, ports):
    queue = [(0, 0, (start,))]
    seen = set()
    while queue:
        hops, pressure, path = heappop(queue)
        here = path[-1]
        if here == end:
            return path
        if here in seen:
            continue
        seen.add(here)
        for other, channel in network[here]:
            if other not in seen:
                heappush(queue, (hops + 1, pressure + load[channel] + ports[other], (*path, other)))
    raise NoPhysicalPlacement(f"no optical path with relay seats and usable ports from module {start} to {end}")


def _lower(machine, gates, policy, hardware, *, fixed_register=False):
    homes = list(machine["homes"])
    links = validate_machine(machine, len(homes))
    available = usable_slots(machine, hardware)
    residents, network = defaultdict(list), defaultdict(list)
    for q, m in enumerate(homes):
        residents[m].append(q)
    for m, capacity in enumerate(machine["capacity"]):
        if not residents[m]:
            if fixed_register or capacity == 0 or hardware is not None and not hardware[m].unreserved_seats:
                available[m] = ()
            elif hardware is not None:
                available[m] = hardware[m].available_slots(machine["slots"][m], 1)
    if policy == "reserved-ports":
        available = [set(row).intersection(parked)
                     for row, parked in zip(available, machine["reservedWorkPorts"], strict=True)]
    for (a, b), channel in links.items():
        if available[a] and available[b]:
            network[a].append((b, channel))
            network[b].append((a, channel))
    output, spans, pressure, port_load, touches = [], [], Counter(), Counter(), Counter()
    for gate in gates:
        wires = gate["wires"]
        if gate["name"] != "CX":
            output.append(gate)
            touches.update(wires)
            continue
        c, t = wires
        a, b = homes[c], homes[t]
        mids = _path(a, b, network, pressure, port_load)[1:-1] if a != b else ()
        relays = []
        for m in mids:
            if not residents[m]:
                residents[m].append(len(homes))
                homes.append(m)
            relays.append(min(residents[m], key=lambda q: (touches[q], q)))
        edges = bridge_edges([c, *relays, t])
        spans.append(len(edges))
        for u, v in edges:
            output.append({"name": "CX", "wires": [u, v]})
            touches.update((u, v))
            if policy != "shortest" and homes[u] != homes[v]:
                pressure[links[tuple(sorted((homes[u], homes[v])))]] += 1
                port_load.update((homes[u], homes[v]))
    used = dict(machine, homes=homes)
    validate_machine(used, len(homes), gates=output, hardware=hardware)
    return used, output, spans


def installed_route(source, machine):
    """Lower each gate on the installed register. A fragment has the same route in any circuit."""
    from .endpoints import layouts

    width, gates = source_gates(source)
    register = len(machine["homes"])
    if width > register:
        raise ValueError("source addresses more data wires than the installed register")
    hardware = layouts(machine) if "endpoints" in machine else None
    policy = "reserved-ports" if "reservedWorkPorts" in machine else "shortest"
    output, spans, choices = [], [], {}
    for gate in gates:
        if gate["name"] != "CX":
            output.append(gate)
            continue
        key = tuple(gate["wires"])
        if key not in choices:
            _, edges, _ = _lower(machine, [gate], policy, hardware, fixed_register=True)
            choices[key] = edges
        edges = choices[key]
        output.extend(edges)
        spans.append(len(edges))
    return {"source": gates_qasm(register, output), "routing": {"source": source, "cxSpans": spans}}


def _placements(machine, width, gates):
    caps = machine["capacity"]
    if sum(caps) < width:
        raise ValueError("insufficient module capacity for the source register")
    if "homes" in machine:
        yield tuple(machine["homes"])
    modules = [m for m, cap in enumerate(caps) if cap]
    if len(modules) ** width <= 256:
        for homes in product(modules, repeat=width):
            if all(n <= caps[m] for m, n in Counter(homes).items()):
                yield homes
    else:
        yield tuple(m for m in modules for _ in range(min(caps[m], width)))[:width]
        yield tuple(m for seat in range(min(width, max(caps))) for m in modules if seat < caps[m])[:width]
        # Seed a placement by the source interaction graph and optical path lengths.
        links = validate_machine(dict(machine, homes=[]), 0)
        neighbors = defaultdict(list)
        for a, b in links:
            if machine["slots"][a] and machine["slots"][b]:
                neighbors[a].append(b)
                neighbors[b].append(a)
        distances = {}
        for start in modules:
            pending = deque([start])
            distances[start, start] = 0
            while pending:
                a = pending.popleft()
                for b in neighbors[a]:
                    if (start, b) not in distances:
                        distances[start, b] = distances[start, a] + 1
                        pending.append(b)
        interactions = [Counter() for _ in range(width)]
        for gate in gates:
            if gate["name"] == "CX":
                u, v = gate["wires"]
                interactions[u][v] += 1
                interactions[v][u] += 1
        homes, used = {}, Counter()
        for q in sorted(range(width), key=lambda q: -interactions[q].total()):
            def cost(m):
                return sum(k * distances.get((m, homes[v]), len(caps)+1)
                           for v, k in interactions[q].items() if v in homes), used[m], m
            m = min((m for m in modules if used[m] < caps[m]), key=cost)
            homes[q] = m
            used[m] += 1
        yield tuple(homes[q] for q in range(width))


def _components(graph, n):
    return {m: block[0] for block in components([graph[i] for i in range(n)]) for m in block}


def _remaining_homes(machine, width, gates, hardware, *, pair_budget=None):
    """Enumerate feasible assignments, pruning partial assignments outside the current pair budget."""
    caps = list(machine["capacity"])
    optical = [count > 0 and cap > 0 for count, cap in zip(machine["slots"], caps, strict=True)]
    if hardware is not None:
        for m, layout in enumerate(hardware):
            caps[m] = min(caps[m], len(layout.unreserved_seats))
            optical[m] = caps[m] > 0 and bool(layout.available_slots(machine["slots"][m], 1))
    neighbors = defaultdict(list)
    for a, b in validate_machine(dict(machine, homes=[]), 0):
        if optical[a] and optical[b]:
            neighbors[a].append(b)
            neighbors[b].append(a)
    component = _components(neighbors, len(caps))
    adjacent = [set() for _ in range(width)]
    interactions = Counter()
    for g in gates:
        if g["name"] == "CX":
            a,b = g["wires"]
            adjacent[a].add(b)
            adjacent[b].add(a)
            interactions[min(a,b), max(a,b)] += 1
    order = sorted(range(width), key=lambda q: -len(adjacent[q]))
    groups = _components(adjacent, width)
    sizes = Counter(groups.values())
    totals = Counter()
    for m, cap in enumerate(caps):
        totals[component[m]] += cap

    levels = optical_levels(machine, gates, all_homes=True) if pair_budget else None
    single_seats = max(caps, default=0) == 1

    def may_improve(homes):
        cost = 0
        for (q,r), occurrences in interactions.items():
            a, b = homes[q], homes[r]
            if a < 0 or b < 0:
                # Two distinct wires cannot share a single-seat machine's module.
                cost += occurrences if single_seats and q != r else 0
            else:
                hops = levels[a][b]
                cost += occurrences * (hops if hops <= 1 else 4*(hops-1))
        return cost < pair_budget()

    def extend(homes, q):
        counts = Counter(homes)
        bound = {component[homes[v]] for v in adjacent[q] if homes[v] >= 0}
        for m, cap in enumerate(caps):
            if counts[m] >= cap or (bound and bound != {component[m]}):
                continue
            if totals[component[m]] < sizes[groups[q]]:
                continue
            yield homes[:q] + (m,) + homes[q+1:]

    frontier = [iter([(-1,)*width])]
    while frontier:
        homes = next(frontier[-1], None)
        if homes is None:
            frontier.pop()
        elif pair_budget and not may_improve(homes):
            continue
        elif len(frontier) > width:
            yield homes
        else:
            frontier.append(extend(homes, order[len(frontier)-1]))


def routed_source(source, machine, *, optimize_placement=False, policy="load-aware", pack_regions=True):
    from .endpoints import layouts

    if policy not in ("load-aware", "shortest", "reserved-ports"):
        raise ValueError("unknown optical relay policy")
    if policy == "reserved-ports" and "reservedWorkPorts" not in machine:
        raise ValueError("reserved-port routing needs an explicit native work register")
    objective = machine.get("relayPlacementObjective", "time")
    if objective not in ("time", "bell-pairs"):
        raise ValueError("unknown relay placement objective")
    width, gates = source_gates(source)
    selection = None
    check_regions(source, machine, width, gates, fixed="homes" in machine and not optimize_placement)
    hardware = layouts(machine) if "endpoints" in machine else None
    if policy == "reserved-ports":
        from .native_rails import rail_cut
        from .native_seats import seat_cut

        declared = {k: v for k, v in machine.items() if k != "homes"} if optimize_placement else machine
        seat_cut(source, declared, width, gates, hardware=hardware)
        rail_cut(source, declared, width, gates, hardware=hardware)
    if "homes" in machine and not optimize_placement:
        used, output, spans = _lower(machine, gates, policy, hardware)
    else:
        def score_homes(homes):
            candidate = dict(machine, homes=list(homes))
            try:
                candidate, output, spans = _lower(candidate, gates, policy, hardware)
            except ValueError:
                return None
            ops, order = describe(candidate, output, validate_machine(candidate, len(candidate["homes"])))
            _, estimates, winner = plan(candidate, ops, order, available=usable_slots(candidate, hardware))
            score = estimates[winner][0], sum(spans), homes != tuple(machine.get("homes", ())), homes
            if objective == "bell-pairs":
                pairs = sum(channel is not None for _, channel, _, _ in ops)
                score = (pairs, *score)
            return score, candidate, output, spans

        candidates = dict.fromkeys(_placements(machine, width, gates))
        best, scored = None, 0
        for homes in candidates:
            result = score_homes(homes)
            if result is not None:
                scored += 1
                if best is None or result[0] < best[0]:
                    best = result
        exhaustive = sum(cap > 0 for cap in machine["capacity"])**width <= 256
        recovered = False
        used_packing = False
        if best is None and not exhaustive:
            # Detailed endpoint layouts can still rule out a logical placement.
            if pack_regions:
                packed = check_regions(source, machine, width, gates, fixed=False, construct=True)
                homes = tuple(packed["homes"])
                if homes not in candidates:
                    candidates[homes] = None
                    best = score_homes(homes)
            used_packing = best is not None
            if best is None:
                for homes in _remaining_homes(machine, width, gates, hardware):
                    if homes not in candidates and (best := score_homes(homes)) is not None:
                        break
            recovered = best is not None
        if best is None:
            raise NoPhysicalPlacement("placement search found no feasible optical relay route")
        if objective == "bell-pairs" and not exhaustive:
            for homes in _remaining_homes(machine, width, gates, hardware, pair_budget=lambda: best[0][0]):
                if homes not in candidates and (row := score_homes(homes)) is not None:
                    scored += 1
                    if row[0] < best[0]:
                        best = row
        _, used, output, spans = best
        selection = {"inputHomes": machine.get("homes"), "placementsScored": scored + int(recovered),
                     "predictedNs": best[0][int(objective == "bell-pairs")],
                     "exhaustiveHomes": exhaustive, "recovered": recovered}
        if objective == "bell-pairs":
            selection.update(objective=objective, scheduledPairs=best[0][0])
        if recovered and used_packing:
            selection["recovery"] = "region-packing"
    route = {"source": source, "cxSpans": spans}
    if selection is not None:
        route["placement"] = selection
    if policy != "load-aware":
        route["policy"] = policy
    return gates_qasm(len(used["homes"]), output), used, route


def check_routing(run):
    if run["machine"].get("routing") != "bridge":
        if "routing" in run:
            raise ValueError("source routing requires the bridge machine profile")
        return
    routing = run.get("routing", {})
    if not isinstance(routing.get("source"), str):
        raise ValueError("missing original input for bridge routing")
    width, _ = source_gates(routing["source"])
    original = dict(run["machine"], homes=run["machine"]["homes"][:width])
    if "placement" in routing:
        initial = routing["placement"]["inputHomes"]
        if initial is None:
            del original["homes"]
        else:
            original["homes"] = initial
    text, used, expected = routed_source(routing["source"], original, optimize_placement="placement" in routing,
                                         policy=routing.get("policy", "load-aware"),
                                         pack_regions=routing.get("placement", {}).get("recovery") == "region-packing")
    if run["source"] != text or routing != expected or used != run["machine"]:
        raise ValueError("bridge program or CNOT spans disagree with the original circuit and placement")


def optical_levels(machine, gates, *, all_homes=False):
    """Offer a distance witness for each control module used by the original circuit."""
    slots = machine["slots"]
    graph = [[] for _ in slots]
    for edge in machine["links"]:
        a, b = edge["a"], edge["b"]
        if slots[a] and slots[b] and machine["capacity"][a] and machine["capacity"][b]:
            graph[a].append(b)
            graph[b].append(a)
    rows = [[] for _ in slots]
    origins = ({m for m, capacity in enumerate(machine["capacity"]) if capacity} if all_homes else
               {machine["homes"][g["wires"][0]] for g in gates if g["name"] == "CX"})
    for start in origins:
        distances = {start: 0}
        queue = deque([start])
        while queue:
            a = queue.popleft()
            for b in graph[a]:
                if b not in distances:
                    distances[b] = distances[a] + 1
                    queue.append(b)
        # All unreachable modules share one level, including every edge of each disjoint component.
        rows[start] = [distances.get(i, len(slots)) for i in range(len(slots))]
    return rows


def certify_relay_cost(run, *, all_homes=False):
    from .admission import RELAY_COST, RELAY_PLACEMENT_COST, certify

    _, gates = source_gates(run["routing"]["source"])
    levels = optical_levels(run["machine"], gates, all_homes=all_homes)
    return certify(dict(run=run, levels=levels), checker=RELAY_PLACEMENT_COST if all_homes else RELAY_COST)
