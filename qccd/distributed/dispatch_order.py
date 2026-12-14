"""Add missing local observation prerequisites to a native shared-clock issue order."""
from itertools import combinations
from statistics import median

OBSERVATION_BITS = {"factory": 0, "m1": 1, "m2": 2}


class UnusableController(ValueError):
    """An installed instruction order cannot execute on its physical clock."""
    block_index = None


class UnavailableOutcome(UnusableController):
    """A native instruction would have to use feedback before it arrives."""

    def __init__(self, instruction, alternatives):
        super().__init__(f"{instruction} requires an unavailable outcome in the fixed native order")
        self.instruction = instruction
        self.alternatives = alternatives


def observation_order(clock, branch, bank, targets):
    """Keep the existing clock when possible and wait for independent detectors when needed."""
    from .continuous import price_order
    from .thermal_order import add_prerequisites, clock_ancestors, resource_predecessors

    delayed = []
    while True:
        try:
            guarded, edges = _on_time_order(clock, branch, bank, targets)
            return guarded, delayed + edges
        except UnavailableOutcome as missing:
            nodes = clock["nodes"]
            pred = resource_predecessors(nodes)
            ancestors = clock_ancestors(pred)
            ready = []
            for node, start in zip(nodes, clock["starts"], strict=True):
                key = node["key"]
                if (node["kind"] in OBSERVATION_BITS and missing.instruction not in ancestors[key]
                        and key not in ancestors[missing.instruction]):
                    bit = 3*node["job"] + OBSERVATION_BITS[node["kind"]]
                    ready.append((start + node["ns"], key, bit))
            guards = set()
            for difference in missing.alternatives:
                if any(bit in difference and key in guards for _, key, bit in ready):
                    continue
                earliest = min((event for event in ready if event[2] in difference), default=None)
                if earliest is None:
                    raise
                guards.add(earliest[1])
            nodes = add_prerequisites(nodes, pred, missing.instruction, guards)
            delayed.extend((key, missing.instruction) for key in sorted(guards))
            clock = dict(clock, nodes=nodes, starts=price_order(nodes, estimate=False)[1])


def _on_time_order(clock, branch, bank, targets):
    """Preserve nominal starts and minimize new edges at each instruction in the fixed order."""
    tables = {t["owner"]: t for t in bank["tables"]}
    fields = ("negative", "m1", "m2")
    actual = {3*i+k for i, job in enumerate(branch["jobs"]) if job["prep"]
              for k, field in enumerate(fields) if job[field]}
    arrivals, inherited, last = {}, {}, {}
    nodes, edges = [], []
    for node, start in zip(clock["nodes"], clock["starts"], strict=True):
        name = node["key"]
        parents = list(node["parents"])
        predecessors = parents + [last[r] for r in node["locks"] if r in last]
        known = set().union(*(inherited[k] for k in predecessors))
        if node["kind"] in OBSERVATION_BITS:
            key = 3*node["job"] + OBSERVATION_BITS[node["kind"]]
            arrivals[key] = name, start + node["ns"]
            known.add(key)
        elif node.get("instruction") is not None and node["kind"] not in ("cool", "init"):
            owner = node["module"]
            table = tables[owner]
            pc = node["instruction"] - 1
            cmd = targets[str(owner)]["execution"]["instructions"][pc]
            keys = set(table["keys"])
            wrong = []
            for row in table["rows"]:
                difference = keys.intersection(actual.symmetric_difference(row["trueKeys"]))
                if difference & known:
                    continue
                code = bank["programs"][row["target"]]["execution"]["instructions"]
                if pc >= len(code) or code[pc] != cmd:
                    wrong.append(difference)
            if wrong:
                eligible = sorted(k for k in keys - known if k in arrivals and arrivals[k][1] <= start)
                # Waiting for one signal also delivers the signals that causally preceded it.
                covers = {k: {i for i, diff in enumerate(wrong) if diff & inherited[arrivals[k][0]]}
                          for k in eligible}
                need = set(range(len(wrong)))
                if set().union(*covers.values()) != need:
                    raise UnavailableOutcome(name, [diff for i, diff in enumerate(wrong)
                                                    if not any(i in covered for covered in covers.values())])
                eligible = [k for k in eligible if covers[k]]
                options = (group for size in range(1, len(eligible)+1) for group in combinations(eligible, size))
                guards = next(g for g in options if set().union(*(covers[k] for k in g)) == need)
                for k in guards:
                    source = arrivals[k][0]
                    parents.append(source)
                    edges.append((source, name))
                    known.update(inherited[source])
        for r in node["locks"]:
            last[r] = name
        inherited[name] = known
        nodes.append(dict(node, parents=parents))
    return dict(clock, nodes=nodes), edges


def timing_sweep(clock, trials, attempt_limit, *, heat_replay=None, cached_proof=None):
    """Simulate hardware timing at fixed feedback values and verify the completed sample clocks."""
    from hashlib import sha256
    from .admission import RETRY_CLOCK, checker_hash, replay_receipt, run_bytes
    from .circuit import factory_draws
    from .continuous import price_order
    from .shared_clock import concurrency

    if type(trials) is not int or trials < 1 or type(attempt_limit) is not int or attempt_limit < 1:
        raise ValueError("trial count and factory attempt limit must be positive integers")
    nodes = clock["nodes"]
    jobs = sorted(n["job"] for n in nodes if n["kind"] == "factory")
    completed, stopped, overheated, samples = [], [], [], []
    for seed in range(trials):
        durations = {}
        for job in jobs:
            attempts, accepted = factory_draws(seed, job, attempt_limit)
            if accepted is None:
                stopped.append(dict(seed=seed, job=job))
                break
            durations[job] = sum(a["durationNs"] for a in attempts)
        else:
            order = [dict(n, ns=durations[n["job"]]) if n["kind"] == "factory" else n for n in nodes]
            cost, starts = price_order(order, estimate=False)
            overlap, peak = concurrency({"nodes": order}, starts)
            samples.append(dict(durations=sorted(durations.items()), expected=[list(cost)]))
            row = dict(seed=seed, dataReadyNs=cost[0], allReturnedNs=cost[1],
                       factoryGateOverlapNs=overlap, peakSimultaneousGates=peak)
            if heat_replay is not None:
                audits = heat_replay({"nodes": order}, starts)
                failures = {m: a["violations"] for m, (_, a) in audits.items() if not a["check"]["ok"]}
                if failures:
                    overheated.append(dict(row, violations=failures))
                    continue
            completed.append(row)
    fields = ("key", "ns", "parents", "locks", "kind", "job")
    plan = [{k: n.get(k) for k in fields} for n in nodes]
    witness = dict(plans=[plan], trials=samples)
    proof = replay_receipt(witness, RETRY_CLOCK, cached_proof)
    if (proof["plans"] != 1 or proof["trials"] != len(samples)
            or proof["theorem"] != "QCCD.Distributed.RetryClock.retry_sound"
            or proof["run_sha256"] != sha256(run_bytes(witness)).hexdigest()
            or proof["checker_sha256"] != checker_hash(RETRY_CLOCK, witness)):
        raise ValueError("Lean timing replay differs from the completed factory histories")
    return dict(trials=trials, attemptLimit=attempt_limit, completed=completed, timeouts=stopped,
                heatChecked=heat_replay is not None, thermalFailures=overheated, timingProof=proof,
                medianDataReadyNs=median(r["dataReadyNs"] for r in completed) if completed else None)
