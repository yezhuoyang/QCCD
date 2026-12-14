"""Place independent waits before an installed cooling operation when a gate may overheat."""
from graphlib import TopologicalSorter
from heapq import heapify, heappop, heappush

from .continuous import price_order
from .dispatch_order import UnusableController


def resource_predecessors(nodes):
    """Expand implicit resource order once so moving a row preserves every reservation order."""
    last = {}
    pred = {}
    for n in nodes:
        pred[n["key"]] = set(n["parents"]) | {last[k] for k in n["locks"] if k in last}
        last.update(dict.fromkeys(n["locks"], n["key"]))
    return pred


def _latest(times):
    terms = {}
    for paths in times:
        for jobs, elapsed in paths.items():
            terms[jobs] = max(terms.get(jobs, 0), elapsed)
    return {jobs: elapsed for jobs, elapsed in terms.items()
            if not any(jobs < other and elapsed <= delay for other, delay in terms.items())}


def _first_hot(nodes, pred, models, *, only=None):
    # One term per surviving predecessor path. A factory job appears at most once in a path.
    zero = {frozenset(): 0}
    finish = {}
    epochs = {m["module"]: [None]*len(m["initial"]) for m in models}
    bases = {m["module"]: m["initial"].copy() for m in models}
    module = {m["module"]: m for m in models}
    steps = {(m["module"], s["index"]): s for m in models for s in m["steps"]}
    for n in nodes:
        key = n["key"]
        start = _latest([zero, *(finish[k] for k in pred[key])])
        if n["kind"] == "factory":
            finish[key] = {jobs | {n["job"]}: delay for jobs, delay in start.items()}
        else:
            finish[key] = {jobs: delay+n["ns"] for jobs, delay in start.items()}
        owner = n.get("module")
        if owner is None:
            continue
        spec, step = module[owner], steps[owner, n["instruction"]]
        for ion in step["gates"]:
            if only is not None and (key, ion) != only:
                continue
            free = spec["budget"] - bases[owner][ion]
            last_cool = epochs[owner][ion]
            origin = finish[last_cool] if last_cool is not None else zero
            if free < 0 or (spec["rate"] and not all(
                any(jobs <= old and delay <= elapsed + free // spec["rate"] for old, elapsed in origin.items())
                for jobs, delay in start.items()
            )):
                return key, ion, last_cool
        for ion, deposited in enumerate(step["deposit"]):
            bases[owner][ion] += deposited
        cool = step["cooling"]
        if cool:
            for ion in range(len(step["deposit"])) if cool["broadcast"] else cool["ions"]:
                epochs[owner][ion] = key
                bases[owner][ion] = 0
    return None


def clock_ancestors(pred):
    ancestors = {}
    for k, parents in pred.items():
        ancestors[k] = parents.union(*(ancestors[p] for p in parents))
    return ancestors


def add_prerequisites(nodes, pred, event, guards):
    """Add waits to one event while preserving the order on every shared resource."""
    graph = TopologicalSorter({k: parents | guards if k == event else parents for k, parents in pred.items()})
    graph.prepare()
    index = {n["key"]: i for i, n in enumerate(nodes)}
    ready = [index[k] for k in graph.get_ready()]
    heapify(ready)
    result = []
    while ready:
        n = nodes[heappop(ready)]
        if n["key"] == event:
            n = dict(n, parents=sorted(set(n["parents"]) | guards))
        result.append(n)
        graph.done(n["key"])
        for k in graph.get_ready():
            heappush(ready, index[k])
    return result


def schedule_cooling(clock, models):
    """Keep the native instructions, cooling masks, and resource order. Return added dependencies."""
    nodes = clock["nodes"]
    edges = []
    while True:
        pred = resource_predecessors(nodes)
        hot = _first_hot(nodes, pred, models)
        if hot is None:
            if not edges:
                return clock, edges
            return dict(clock, nodes=nodes, starts=price_order(nodes, estimate=False)[1]), edges
        gate, ion, cool = hot
        if cool is None:
            raise UnusableController(f"{gate} ion {ion} requires a cooling operation before the gate")
        ancestors = clock_ancestors(pred)
        external = {k for k in ancestors[gate] - ancestors[cool] - {cool} if cool not in ancestors[k]}
        guards = {k for k in external if not any(k in ancestors[p] for p in external)}

        def candidate(required):
            trial = add_prerequisites(nodes, pred, cool, required)
            if _first_hot(trial, resource_predecessors(trial), models, only=(gate, ion)) is None:
                return trial
            return None

        chosen = candidate(guards) if guards else None
        if chosen is None:
            raise UnusableController(f"{gate} ion {ion} needs additional cooling or a different native route")
        # Remove redundant waits, favoring data-ready time and then final return time.
        while len(guards) > 1:
            options = []
            for k in sorted(guards):
                trial = candidate(guards - {k})
                if trial is not None:
                    options.append((price_order(trial, estimate=True)[0], k, trial))
            if not options:
                break
            _, k, chosen = min(options, key=lambda opt: (opt[0], opt[1]))
            guards.remove(k)
        nodes = chosen
        edges.extend((p, cool) for p in sorted(guards))
