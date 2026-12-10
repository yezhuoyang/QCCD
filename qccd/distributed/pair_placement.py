"""Certify the minimum number of direct Bell requests before scheduling a circuit."""
from collections import Counter
import json
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from .admission import PAIR_PLACEMENT, certify, run_bytes, verification_session
from .circuit import prepare_circuit, source_gates, validate_machine
from .endpoints import layouts, seat_limits
from .placement import choose_homes


FORMAT = "qccd.minimum-direct-pairs.v1"


def limits_for(machine):
    validate_machine(dict(machine, homes=[]), 0)
    if machine.get("routing", "direct") != "direct":
        raise ValueError("minimum direct Bell placement requires direct routing")
    if "endpoints" in machine or "reservedWorkPorts" in machine:
        return [list(p) for p in seat_limits(machine, layouts(machine), reserved_only="reservedWorkPorts" in machine)]
    return [[cap, cap if slots else 0] for cap, slots in zip(machine["capacity"], machine["slots"], strict=True)]


def select_homes(machine, width, gates, limits, initial=None):
    """Branch on interacting wires first. Each assigned cross-module edge irrevocably costs its multiplicity."""
    links = {(e["a"], e["b"]) for e in machine["links"] if machine["slots"][e["a"]] and machine["slots"][e["b"]]}
    uses = [Counter() for _ in range(width)]
    for gate in gates:
        if gate["name"] == "CX":
            a, b = gate["wires"]
            uses[a][b] += 1
            uses[b][a] += 1
    order = sorted((q for q in range(width) if uses[q]), key=lambda q: (-uses[q].total(), q))
    modules = [m for m, (local, _) in enumerate(limits) if local]
    if sum(limits[m][0] for m in modules) < width:
        return None
    idle = [q for q in range(width) if not uses[q]]
    initial = list(initial) if initial is not None else []
    if initial and (len(initial) != width or any(type(m) is not int or not 0 <= m < len(limits) for m in initial)):
        raise ValueError("invalid initial homes for pair placement")

    def extend(homes, occupied, ports, q, m):
        added = 0
        remote = set()
        for r, count in uses[q].items():
            n = homes[r]
            if n < 0 or n == m:
                continue
            if (min(m, n), max(m, n)) not in links:
                return None
            added += count
            remote.update((m, n))
        active = ports | remote
        if any(occupied[n] + (n == m) > limits[n][int(n in active)] for n in remote | {m}):
            return None
        return added, active

    def finish(homes, occupied, ports):
        result = homes.copy()
        free = [pair[int(i in ports)] - occupied[i] for i, pair in enumerate(limits)]
        if len(idle) > sum(free):
            return None
        available = [i for i in reversed(modules) if free[i]]
        for q in idle:
            while available and not free[available[-1]]:
                available.pop()
            m = initial[q] if initial and free[initial[q]] else available[-1]
            result[q] = m
            free[m] -= 1
        return result

    empty = [-1] * width
    counts = [0] * len(limits)
    if not order:
        return finish(empty, counts, set())
    best, cost = None, float("inf")
    if initial:
        h, used, ports, total = empty.copy(), counts.copy(), set(), 0
        for q in order:
            m = initial[q]
            step = extend(h, used, ports, q, m)
            if step is None:
                break
            delta, ports = step
            total += delta
            h[q] = m
            used[m] += 1
        else:
            best = finish(h, used, ports)
            if best is not None:
                cost = total
    floor = (sum(g["name"] == "CX" and g["wires"][0] != g["wires"][1] for g in gates)
             if max(local for local, _ in limits) <= 1 else 0)
    # A stack avoids a recursion limit on long registers, including single-seat machines.
    stack = [(0, 0, empty, counts, set())]
    while stack and cost > floor:
        depth, prefix_cost, homes, occupied, ports = stack.pop()
        if prefix_cost >= cost:
            continue
        if depth == len(order):
            candidate = finish(homes, occupied, ports)
            if candidate is not None:
                best, cost = candidate, prefix_cost
            continue
        q = order[depth]
        options = []
        for m in modules:
            step = extend(homes, occupied, ports, q, m)
            if step is not None and prefix_cost + step[0] < cost:
                options.append((step[0], bool(initial and m != initial[q]), m, step[1]))
        for delta, _, m, active in sorted(options, reverse=True):
            child, used = homes.copy(), occupied.copy()
            child[q] = m
            used[m] += 1
            stack.append((depth+1, prefix_cost+delta, child, used, active))
    return best


@verification_session()
def verify(record, *, run=None):
    if record.get("format") != FORMAT:
        raise ValueError("unrecognized pair placement")
    packet = {k: record[k] for k in ("format", "source", "machine", "seatLimits", "homes")}
    machine, source = packet["machine"], packet["source"]
    if run_bytes(packet["seatLimits"]) != run_bytes(limits_for(machine)):
        raise ValueError("placement limits differ from installed seats and ports")
    proof = certify(packet, checker=PAIR_PLACEMENT)
    if run_bytes(record.get("certificate")) != run_bytes(proof):
        raise ValueError("pair placement receipt differs from fresh Lean verification")
    if run is None:
        return proof
    from .circuit_replay import check_inputs

    if proof["status"] != "optimal":
        raise ValueError("execution requires a feasible pair placement")
    expected = prepare_circuit(source, dict(machine, homes=proof["dataHomes"]))[0]["machine"]
    if run["source"] != source or run_bytes(run["machine"]) != run_bytes(expected):
        raise ValueError("execution uses a different source, hardware or qubit homes")
    check_inputs(run)
    return certify(dict(packet, execution=dict(sourceGates=run["sourceGates"], jobs=run["jobs"])), checker=PAIR_PLACEMENT)


def optimize(source, machine):
    limits = limits_for(machine)
    width, gates = source_gates(source)
    supplied = machine.get("homes")
    if supplied is not None and (len(supplied) != width or any(
            type(m) is not int or not 0 <= m < len(limits) for m in supplied)):
        raise ValueError("invalid initial homes for pair placement")
    # Among the placement planner's finalists, price the parallel clock to break pair-count ties.
    try:
        suggested, _ = choose_homes(machine, width, gates, minimize_pairs=True)
        initial = suggested["homes"]
    except ValueError:
        initial = machine.get("homes")
    homes = select_homes(machine, width, gates, limits, initial)
    packet = dict(format=FORMAT, source=source, machine=machine, seatLimits=limits, homes=homes)
    return dict(packet, certificate=certify(packet, checker=PAIR_PLACEMENT))


def apply(source, machine, record):
    if record["source"] != source or run_bytes(record["machine"]) != run_bytes(machine):
        raise ValueError("pair placement belongs to a different circuit or input machine")
    proof = verify(record)
    if proof["status"] != "optimal":
        raise ValueError("the direct placement is infeasible")
    return dict(machine, homes=proof["dataHomes"])


@verification_session()
def verify_native(record, archive, *, simulate_all=None):
    from .native_sequence import check_sequence

    placement = verify(record)
    if placement["status"] != "optimal":
        raise ValueError("native execution requires a feasible placement")
    machine = dict(record["machine"], homes=placement["dataHomes"])
    with TemporaryDirectory() as tmp:
        path = Path(copyfile(archive, Path(tmp) / "installed.zip"))
        with ZipFile(path) as bundle:
            if ("machine.json" not in bundle.namelist() or run_bytes(json.loads(bundle.read("machine.json"))) != run_bytes(machine)
                    or bundle.read("input.qasm").decode("utf-8") != record["source"]):
                raise ValueError("native archive belongs to a different source or placed machine")
            request = json.loads(bundle.read("sequence.json"))
            if run_bytes(request["synthesis"]["machine"]) != run_bytes(machine) or any(
                    run_bytes(arm["circuit"]["machine"]["homes"]) != run_bytes(placement["dataHomes"])
                    for bank in request["banks"] for arm in bank):
                raise ValueError("installed native register differs from the certified placement")
        native = check_sequence(path, simulate_all=simulate_all)
    if native["remoteCalls"] != placement["pairs"]:
        raise ValueError("installed controller consumes a different number of Bell pairs")
    result = dict(placement, scheduledPairs=native["remoteCalls"], signedBranches=native["signedBranches"],
                  nativeTheorem=native["theorem"], nativeRunSha256=native["run_sha256"])
    if "bellBoundNs" in native:
        result.update(bellBoundNs=native["bellBoundNs"], worstBlockSumNs=native["worstBlockSumNs"],
                      checkedPrograms=native["checkedPrograms"], blocks=native["blocks"],
                      optimizerTheorem=native["optimizerTheorem"])
    if simulate_all is not None:
        result["exhaustiveSimulation"] = native["exhaustiveSimulation"]
    return result
