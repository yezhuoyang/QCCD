"""Compile a cross-block native controller that waits on actual factory heralds."""
from itertools import product

from .admission import HERALD_PREFETCH, certify
from .block_prefetch import witness
from .native_sequence import clock_at_services, selected_rows


def check_observed_path(clocks, starts):
    """Compare the retimed hardware effect stream with the native statevector instrument."""
    words = [[], []]
    serial_end = finish = early = 0
    for b, (clock, times) in enumerate(zip(clocks, starts, strict=True)):
        origin, before = serial_end, finish
        for i, (n, s, t) in enumerate(zip(clock["nodes"], clock["starts"], times, strict=True)):
            ns, kind = n["ns"], n["kind"]
            serial_end = max(serial_end, origin + s + ns)
            finish = max(finish, t + ns)
            early += kind == "factory" and t < before
            if kind in ("init", "cool", "done"):
                continue
            delivery = kind in ("factory", "m1", "m2", "returned")
            delta = ns if delivery else 0
            for word, when in zip(words, (origin+s, t), strict=True):
                word.append((when + delta, b, int(not delivery), i))
    serial, online = ([event[1:] for event in sorted(word)] for word in words)
    if serial != online:
        raise ValueError("herald-driven schedule changed the signed native quantum effect stream")
    return serial_end - finish, early


def policy_input(request, receipt, minimum_ns, branch_limit, flags, services, queries=(), audit=False):
    if type(minimum_ns) is not int or minimum_ns < 1:
        raise ValueError("the declared Bell service minimum must be positive")
    count = 8 ** receipt["remoteCalls"]
    if type(branch_limit) is not int or branch_limit < count:
        raise ValueError(f"online compilation needs {count} signed paths")
    if count != receipt["signedBranches"]:
        raise ValueError("signed path count differs from the native controller")
    if len(flags) != 3 * receipt["remoteCalls"] or set(flags) - {"0", "1"}:
        raise ValueError("supply a herald sign and two readouts for each remote call")
    order = request["order"]
    installed = list(dict.fromkeys(order))
    banks = []
    for k in installed:
        rows = []
        for arm in request["banks"][k]:
            floors = {n["job"]: minimum_ns for n in arm["clock"]["nodes"] if n["kind"] == "factory"}
            clock, _ = clock_at_services(arm["clock"], floors)
            rows.append({"network": arm, "floorClock": clock})
        banks.append(rows)
    positions = {k: i for i, k in enumerate(installed)}
    paths, profiles = [], []
    for values in product("01", repeat=3 * receipt["remoteCalls"]):
        chosen = list(selected_rows(request, receipt, "".join(values)))
        packet = witness([banks[positions[k]][i]["floorClock"] for k, i, _ in chosen])
        del packet["clocks"]
        paths.append(dict(packet, indices=[i for _, i, _ in chosen]))
        if audit:
            profiles.append([sum(attempt["durationNs"] for attempt in job["prep"]["attempts"])
                             for _, _, arm in chosen for job in arm["circuit"]["jobs"] if job["prep"]])
    return {
        "source": request["source"], "minimumNs": minimum_ns, "banks": banks, "order": [positions[k] for k in order],
        "paths": paths, "flags": [v == "1" for v in flags], "services": list(services),
        "queries": list(queries), "auditProfiles": profiles,
    }


def compile_policy(request, receipt, minimum_ns, branch_limit, chosen, flags, clocks, queries=(), audit=False):
    # Global service IDs follow source jobs, even when their reservations issue out of order.
    durations = []
    for (_, _, arm), clock in zip(chosen, clocks, strict=True):
        jobs = {n["job"]: n["ns"] for n in clock["nodes"] if n["kind"] == "factory"}
        durations.extend(jobs[i] for i, j in enumerate(arm["circuit"]["jobs"]) if j["prep"] is not None)
    packet = policy_input(request, receipt, minimum_ns, branch_limit, flags, durations, queries, audit)
    return certify(packet, checker=HERALD_PREFETCH), packet
