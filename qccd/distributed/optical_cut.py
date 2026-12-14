"""Optical reachability and resident placement for gate-by-gate CNOT relay compilation."""
from bisect import bisect_left, insort
from collections import Counter, defaultdict

from .admission import (DIRECT_PLACEMENT, NATIVE_RAIL_CUT, RAIL_SEAT_CUT, NATIVE_SEAT_CUT, OPTICAL_CUT, OPTICAL_PLACEMENT,
                        OPTICAL_SOURCE, certify, run_bytes, verification_session)


FORMAT = "qccd.optical-cut.v1"
DIRECT_FORMAT = "qccd.direct-placement-cut.v1"
SEAT_FORMAT = "qccd.native-seat-cut.v1"
RAIL_FORMAT = "qccd.native-rail-cut.v1"
RAIL_SEAT_FORMAT = "qccd.rail-seat-cut.v1"
PLACEMENT_FORMAT = "qccd.optical-placement.v1"


class OpticalPlacementError(ValueError):
    def __init__(self, message, witness):
        super().__init__(message)
        self.witness = witness


def components(graph):
    """Return connected blocks with each new member adjacent to an earlier member."""
    seen = set()
    blocks = []
    for root in range(len(graph)):
        if root in seen:
            continue
        block = [root]
        seen.add(root)
        for vertex in block:
            for neighbor in sorted(graph[vertex]):
                if neighbor not in seen:
                    seen.add(neighbor)
                    block.append(neighbor)
        blocks.append(block)
    return blocks


def _pack(sizes, seats):
    """Return a region per connected wire group. Equal residual capacities are interchangeable."""
    if not sizes:
        return ()
    total = sum(sizes)
    for region, capacity in seats.items():
        if capacity >= total:
            return (region,) * len(sizes)
    if total > sum(seats.values()):
        return None
    # Best fit is cheap on large regular machines. Backtrack if the choices fragment a region.
    by_capacity = defaultdict(list)
    for region, n in seats.items():
        if n:
            by_capacity[n].append(region)
    amounts = sorted(by_capacity)
    greedy = []
    for n in sizes:
        at = bisect_left(amounts, n)
        if at == len(amounts):
            break
        capacity = amounts[at]
        region = by_capacity[capacity].pop()
        if not by_capacity[capacity]:
            amounts.pop(at)
        left = capacity - n
        if left:
            if not by_capacity[left]:
                insort(amounts, left)
            by_capacity[left].append(region)
        greedy.append(region)
    else:
        return tuple(greedy)
    todo = [((), tuple(sorted(((n, region) for region, n in seats.items()), reverse=True)))]
    seen = set()
    while todo:
        assigned, free = todo.pop()
        i = len(assigned)
        if i == len(sizes):
            return assigned
        if sizes[i] == 1:
            # Do not enumerate unused physical seats when capacities far exceed demand.
            tail = []
            for capacity, region in free:
                tail.extend([region] * min(capacity, len(sizes) - i - len(tail)))
                if i + len(tail) == len(sizes):
                    break
            return (*assigned, *tail)
        key = i, tuple(cap for cap, _ in free)
        if key in seen:
            continue
        seen.add(key)
        n = sizes[i]
        for j, (capacity, region) in enumerate(free):
            if capacity < n:
                break
            if j and capacity == free[j-1][0]:
                continue
            rest = (*free[:j], (capacity-n, region), *free[j+1:])
            todo.append(((*assigned, region), tuple(sorted(rest, reverse=True))))
    return None


def check_regions(source, machine, width, gates, *, fixed, construct=False):
    from .circuit import natural, validate_machine

    if fixed:
        validate_machine(machine, width)
    else:
        validate_machine(dict(machine, homes=[]), 0)
        initial = machine.get("homes")
        if initial is not None and (len(initial) != width or any(
                not natural(m) or m >= len(machine["capacity"]) for m in initial)):
            raise ValueError("invalid initial register placement")
    caps, slots = machine["capacity"], machine["slots"]
    network = [{} for _ in caps]
    for index, link in enumerate(machine["links"]):
        a, b = link["a"], link["b"]
        if caps[a] and caps[b] and slots[a] and slots[b]:
            network[a][b] = network[b][a] = index
    regions = [0]*len(caps)
    seats = Counter()
    blocks = components(network)
    for block in blocks:
        for m in block:
            regions[m] = block[0]
            seats[block[0]] += caps[m]
    witness = dict(format=FORMAT, source=source, machine=machine, regions=regions, fixedHomes=fixed)
    if fixed:
        homes = machine["homes"]
        for i, g in enumerate(gates):
            if g["name"] == "CX":
                q, r = g["wires"]
                a, b = homes[q], homes[r]
                if regions[a] != regions[b]:
                    direct = (f"gate {i} requires a direct link and a pair slot at both ends. "
                              if machine.get("routing", "direct") == "direct" else "")
                    raise OpticalPlacementError(
                        f"{direct}no optical path from module {a} to {b} for CX q[{q}],q[{r}] at the supplied homes",
                        dict(witness, interaction=[q,r]))
        if construct:
            return _placement(source, machine, fixed, homes, blocks, network)
        return
    if not construct and max(seats.values(), default=0) >= width:
        return
    graph = [set() for _ in range(width)]
    for g in gates:
        if g["name"] == "CX":
            q, r = g["wires"]
            graph[q].add(r)
            graph[r].add(q)
    groups = sorted(components(graph), key=len, reverse=True)
    sizes = [len(g) for g in groups]
    capacities = list(seats.values())
    # Each group uses at least floor(size/k) whole units, in a single region.
    divisor = next((k for k in sorted(set(sizes) | {1}, reverse=True)
                    if sum(n//k for n in sizes) > sum(cap//k for cap in capacities)), None)
    assigned = _pack(sizes, seats) if divisor is None else None
    if assigned is None:
        reason = ("insufficient module capacity" if sum(capacities) < width else
                  "no capacity-respecting placement for the interacting groups")
        raise OpticalPlacementError(
            f"{reason}: interacting wire groups {sizes} "
            f"cannot fit in optical regions with {capacities} resident seats",
            dict(witness, groups=groups, divisor=divisor or 1))
    if construct:
        # Allocate only the requested data wires. A module with no data can still relay.
        available = {block[0]: [m for m in reversed(block) if caps[m]] for block in blocks}
        remaining = list(caps)
        homes = [0]*width
        for group, region in zip(groups, assigned, strict=True):
            modules = available[region]
            for q in group:
                m = modules[-1]
                homes[q] = m
                remaining[m] -= 1
                if not remaining[m]:
                    modules.pop()
        return dict(_placement(source, machine, fixed, homes, blocks, network), groups=groups)


def _placement(source, machine, fixed, homes, blocks, network):
    forest = [None] * len(network)
    for block in blocks:
        root = block[0]
        forest[root] = dict(root=root, parent=root, depth=0, edge=0)
        for m in block:
            for neighbor, edge in network[m].items():
                if forest[neighbor] is None:
                    forest[neighbor] = dict(root=root, parent=m, depth=forest[m]["depth"]+1, edge=edge)
    return dict(format=PLACEMENT_FORMAT, source=source, machine=machine, homes=homes,
                fixedHomes=fixed, forest=forest)


def verify_placement(witness):
    if witness.get("format") != PLACEMENT_FORMAT:
        raise ValueError("unrecognized optical placement format")
    return certify(witness, checker=OPTICAL_PLACEMENT)


def assess_relays(source, machine, *, optimize_placement=False):
    machine = dict(machine, routing="bridge")
    fixed = "homes" in machine and not optimize_placement
    with verification_session():
        parsed = certify(dict(source=source, machine=machine), checker=OPTICAL_SOURCE)
        gates = [dict(name="CX", wires=edge) for edge in parsed["interactions"]]
        try:
            witness = check_regions(source, machine, parsed["width"], gates, fixed=fixed, construct=True)
        except OpticalPlacementError as exc:
            witness = exc.witness
            proof = verify_cut(witness)
        else:
            proof = verify_placement(witness)
    return dict(witness, certificate=proof)


def apply_placement(source, machine, record):
    """Bind a saved assessment to the exact inputs before the compiler adopts its homes."""
    witness = {k: v for k, v in record.items() if k != "certificate"}
    if witness.get("source") != source or run_bytes(witness.get("machine")) != run_bytes(machine):
        raise ValueError("optical placement was issued for a different source or machine")
    if witness.get("format") == FORMAT:
        raise ValueError("compilation requires a routable placement. This file describes an optical cut")
    verified = verify_placement(witness)
    if run_bytes(record.get("certificate")) != run_bytes(verified):
        raise ValueError("saved optical placement differs from fresh Lean verification")
    return dict(machine, homes=verified["dataHomes"])


def verify_cut(witness):
    if witness.get("format") in (RAIL_FORMAT, RAIL_SEAT_FORMAT):
        from .native_rails import check_geometry
        check_geometry(witness)
        return certify(witness, checker=NATIVE_RAIL_CUT if witness["format"] == RAIL_FORMAT else RAIL_SEAT_CUT)
    if witness.get("format") == SEAT_FORMAT:
        return certify(witness, checker=NATIVE_SEAT_CUT)
    if witness.get("format") == DIRECT_FORMAT:
        return certify(witness, checker=DIRECT_PLACEMENT)
    if witness.get("format") != FORMAT:
        raise ValueError("unrecognized optical cut format")
    return certify(witness, checker=OPTICAL_CUT)


def check_direct(source, machine, width, gates, *, fixed):
    """Find a direct placement on the declared seats and links, before native port routing."""
    if machine.get("routing", "direct") != "direct":
        return
    caps, slots = machine["capacity"], machine["slots"]
    links = {(edge["a"], edge["b"]) for edge in machine["links"] if slots[edge["a"]] and slots[edge["b"]]}
    def adjacent(a, b):
        return a == b or (min(a, b), max(a, b)) in links

    edges = {tuple(sorted(gate["wires"])) for gate in gates if gate["name"] == "CX"}
    witness = dict(format=DIRECT_FORMAT, machine=machine, source=source, fixedHomes=fixed)
    if fixed:
        homes = machine["homes"]
        for q, r in sorted(edges):
            if not adjacent(homes[q], homes[r]):
                raise OpticalPlacementError(
                    f"CX q[{q}],q[{r}] requires a direct link and a pair slot at both ends", witness)
        return
    if max(caps, default=0) >= width:
        return
    packed = []
    for m, capacity in enumerate(caps):
        packed.extend([m] * min(capacity, width - len(packed)))
        if len(packed) == width:
            break
    if len(packed) == width and all(adjacent(packed[q], packed[r]) for q, r in edges):
        return
    neighbors = [set() for _ in range(width)]
    for q, r in edges:
        neighbors[q].add(r)
        neighbors[r].add(q)
    # Isolated wires can fill any remaining seats. Branch on heavily constrained wires first.
    order = sorted((q for q in range(width) if neighbors[q]), key=lambda q: -len(neighbors[q]))
    free, homes = list(caps), {}
    stack = [iter(range(len(caps)))] if len(packed) == width else []
    while stack:
        depth = len(stack) - 1
        q = order[depth]
        if q in homes:
            free[homes.pop(q)] += 1
        for m in stack[-1]:
            if free[m] and all(adjacent(m, homes[r]) for r in neighbors[q] if r in homes):
                homes[q] = m
                free[m] -= 1
                if depth + 1 == len(order):
                    return
                stack.append(iter(range(len(caps))))
                break
        else:
            stack.pop()
    raise OpticalPlacementError("no capacity-respecting direct-link placement for the source interactions", witness)
