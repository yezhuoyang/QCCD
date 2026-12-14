"""Retiming of a signed sequence at a specified factory-service profile."""
from collections import deque

from .admission import BLOCK_PREFETCH, certify


def _network(kind):
    return kind in ("factory", "m1", "m2", "returned")


def _propose(clocks):
    """Least nonnegative solution of the event-time constraints at this service profile."""
    edges, serial, durations, effects = [], [], [], []
    last_lock, last_instruction, offset, previous_returns, feedback = {}, {}, 0, [], None
    for block, clock in enumerate(clocks):
        keys, current_effects, returns, readouts = {}, [], [], []
        base = len(serial)
        for i, (node, t) in enumerate(zip(clock["nodes"], clock["starts"], strict=True)):
            v, ns, kind = base + i, node["ns"], node["kind"]
            for parent in node["parents"]:
                u = keys[parent]
                edges[u].append((v, durations[u]))
            for lock in node["locks"]:
                if lock in last_lock:
                    u = last_lock[lock]
                    if u != v:
                        edges[u].append((v, durations[u]))
                last_lock[lock] = v
            if kind == "factory":
                for u in previous_returns:
                    edges[u].append((v, durations[u]))
            if kind == "returned":
                returns.append(v)
            if feedback is not None:
                edges[feedback].append((v, durations[feedback]))
            if kind in ("m1", "m2"):
                readouts.append((t + ns, v))
            keys[node["key"]] = v
            edges.append([])
            serial.append(offset + t)
            if node.get("instruction") is not None and node.get("module") is not None:
                owner = node["module"]
                if owner in last_instruction:
                    u = last_instruction[owner]
                    # A cooling pulse moving too far before its gate can increase gate-entry heat.
                    edges[v].append((u, serial[u] - serial[v]))
                last_instruction[owner] = v
            durations.append(ns)
            # A network effect is delivered at completion. Native effects occur at issue.
            # Sorting by block at a common tick preserves the signed seam convention.
            if kind not in ("init", "cool", "done"):
                delta = ns if _network(kind) else 0
                priority = (block, int(not _network(kind)), i)
                current_effects.append((t + delta, priority, v, delta))
        effects.extend(sorted(current_effects))
        if returns:
            previous_returns = returns
        if readouts:
            feedback = max(readouts)[1]
        offset = max((start + ns for start, ns in zip(serial[base:], durations[base:], strict=True)),
                     default=offset)
    for (_, prior, u, a), (_, later, v, b) in zip(effects, effects[1:]):
        edges[u].append((v, a - b + int(prior > later)))

    # The serial clock is a feasible upper bound. Relaxing from zero yields attainable
    # earliest timestamps even when a long optical wait crosses a shorter gate.
    starts = [0] * len(serial)
    queue = deque(range(len(serial)))
    queued = set(queue)
    while queue:
        u = queue.popleft()
        queued.remove(u)
        for v, lag in edges[u]:
            proposed = starts[u] + lag
            if proposed > starts[v]:
                if proposed > serial[v]:
                    raise ValueError("cross-block constraints contradict the verified serial execution")
                starts[v] = proposed
                if v not in queued:
                    queue.append(v)
                    queued.add(v)
    ranks, parents = [0] * len(starts), [0] * len(starts)
    queue.extend(i for i, t in enumerate(starts) if t == 0)
    reached = set(queue)
    while queue:
        u = queue.popleft()
        for v, lag in edges[u]:
            if v not in reached and starts[v] == starts[u] + lag:
                parents[v], ranks[v] = u, ranks[u] + 1
                reached.add(v)
                queue.append(v)
    if len(reached) != len(starts):
        raise ValueError("no tight dependency witness for the earliest issue time")
    result, pos = [], 0
    for clock in clocks:
        stop = pos + len(clock["nodes"])
        result.append(starts[pos:stop])
        pos = stop
    return result, ranks, parents


def witness(clocks):
    starts, ranks, parents = _propose(clocks)
    return {"clocks": clocks, "starts": starts, "ranks": ranks, "parents": parents}


def compare(clocks):
    return certify(witness(clocks), checker=BLOCK_PREFETCH)
