"""Join the Lean-exported endpoint segments on one reference-entangled statevector."""
import cmath
import math
from collections import defaultdict
from functools import lru_cache

from ..cert.tsir import angle
from ..gadget.logic.statevec import SparseState
from .circuit_replay import input_gates, local_gate
from .check import rotate
from .continuous import MAX_REFERENCE_DATA, inject_pair, projections, reference_inputs


def apply_piece(state, wires, piece, observation):
    """Interpret a normalized U/CX or a pulse from a word split by a network event."""
    representation, operation = next(iter(piece.items()))
    kind, args = next(iter(operation.items()))
    if args.get("guarded"):
        raise ValueError("expected branch-specialized endpoint instructions")

    def wire(i):
        return wires[f"q{i}"]

    if representation == "source" and kind == "gate":
        gate, g = next(iter(args["operation"]["gate"].items()))
        if gate == "cx":
            state.cx(wire(g["control"]), wire(g["target"]))
        elif gate == "u":
            q = wire(g["target"])
            state.phase(q, cmath.exp(1j * angle(g["lambda"])))
            rotate(state, 1 << q, angle(g["theta"]), math.pi / 2)
            state.phase(q, cmath.exp(1j * angle(g["phi"])))
        else:
            raise ValueError(f"unexpected normalized gate {gate}")
    elif representation == "pulse" and kind == "pulse":
        name, p = next(iter(args["operation"]["pulse"].items()))
        if name == "r":
            rotate(state, 1 << wire(p["ion"]), angle(p["theta"]), angle(p["phi"]))
        elif name == "ms":
            rotate(state, (1 << wire(p["control"])) | (1 << wire(p["target"])), angle(p["theta"]))
        else:
            raise ValueError(f"unexpected selected pulse {name}")
    elif kind == "measure":
        if observation is None or args["ion"] != observation["ion"]:
            raise ValueError("measurement missed its endpoint observation")
        return state.postselect(wire(args["ion"]), observation["value"])
    elif kind == "reset":
        state.reset(wire(args["ion"]))
    else:
        raise ValueError(f"unsupported endpoint piece {representation}/{kind}")
    return None


def simulate_boundaries(run, proof):
    """Advance each lane to an interaction, joining both halves before injecting a pair."""
    modules = projections(run)
    state, oracle, wires = reference_inputs(run, modules)
    lanes = {row["module"]: row for row in proof["interactions"]}
    if set(lanes) != set(modules):
        raise ValueError("missing endpoint interaction program")
    events = defaultdict(list)
    for m, lane in lanes.items():
        for row in lane["events"]:
            events[row["event"]["order"]].append((m, row))
    cursor = dict.fromkeys(lanes, 0)
    probability, reads = 1.0, {}

    def advance(m, count, event=None):
        nonlocal probability
        start = cursor[m]
        end = start + count
        if count < 0 or end > len(lanes[m]["program"]):
            raise ValueError("endpoint cut is outside its program")
        observed = event is not None and event["kind"] == "read"
        if observed and not count:
            raise ValueError("empty measurement segment")
        for i in range(start, end):
            read = observed and i == end - 1
            p = apply_piece(state, wires[m], lanes[m]["program"][i], event if read else None)
            if read:
                if p is None or not math.isclose(p, 0.5, rel_tol=0, abs_tol=1e-10):
                    raise ValueError("joint endpoint readout differs from its protocol probability")
                if (event["job"], m) in reads:
                    raise ValueError("duplicate readout of a Bell-pair half")
                reads[event["job"], m] = event["value"]
                probability *= p
        cursor[m] = end

    for _, group in sorted(events.items()):
        for m, row in group:
            advance(m, row["pieces"], row["event"])
        m, row = group[0]
        event = row["event"]
        job = run["jobs"][event["job"]]
        homes = [run["machine"]["homes"][q] for q in job["gate"]["wires"]]
        if event["kind"] == "pair":
            halves = {owner: r["event"] for owner, r in group}
            if (len(group) != 2 or set(halves) != set(homes) or
                    any(h["kind"] != "pair" or h["job"] != event["job"] or h["value"] != job["negative"]
                        for h in halves.values())):
                raise ValueError("pair injection did not join the scheduled halves")
            ions = [wires[owner][f'q{halves[owner]["ion"]}'] for owner in homes]
            inject_pair(state, job, *ions)
        elif len(group) != 1:
            raise ValueError("unrelated endpoint interactions share an event")
        elif event["kind"] in ("m1", "m2"):
            sender = homes[0 if event["kind"] == "m1" else 1]
            if reads.get((event["job"], sender)) != event["value"]:
                raise ValueError("delivered bit differs from the sender's observation")
        elif event["kind"] == "return":
            if not math.isclose(state.prob(wires[m][f'q{event["ion"]}'], 1), 0, abs_tol=1e-10):
                raise ValueError("returned slot is occupied")
        elif event["kind"] != "read":
            raise ValueError(f'unknown endpoint interaction {event["kind"]}')

    for m, lane in lanes.items():
        advance(m, len(lane["program"]) - cursor[m])
    fidelity = abs(sum(a.conjugate()*state.amp.get(k, 0) for k, a in oracle.amp.items()))**2
    if not math.isclose(fidelity, 1, rel_tol=0, abs_tol=1e-10):
        raise ValueError(f"interleaved source and pulse segments differ from source: fidelity={fidelity}")
    return {"processFidelity": fidelity, "readouts": len(reads), "branchProbability": probability}


def simulate_network(run, proof):
    """Execute the exported chronological program on half of a maximally entangled input."""
    data = len(run["machine"]["homes"])
    return simulate_network_sequence(data, input_gates(run), proof["qubits"], [(run, proof)])


def _sequence_inputs(data, gates, n):
    if data > MAX_REFERENCE_DATA:
        raise ValueError("shared-register statevector supports up to eight data qubits")
    state, oracle = SparseState(n + data), SparseState(n + data)
    for s in (state, oracle):
        for q in range(data):
            s.h(q)
            s.cx(q, n + q)
    for gate in gates:
        local_gate(oracle, gate)
    wires = {f"q{i}": i for i in range(n)}
    return state, oracle, wires


def _apply_segment(state, wires, data, n, run, proof):
    if proof["qubits"] != n or len(run["machine"]["homes"]) != data:
        raise ValueError("native sequence changes the shared register")
    return _apply_network(state, wires, run, proof)


def _sequence_fidelity(oracle, amplitudes):
    fidelity = abs(sum(a.conjugate() * amplitudes.get(k, 0) for k, a in oracle.amp.items())) ** 2
    if not math.isclose(fidelity, 1, rel_tol=0, abs_tol=1e-10):
        raise ValueError(f"shared-register program differs from input circuit: fidelity={fidelity}")
    return fidelity


def _reference_evolution(data, gates, n, programs):
    initial, oracle, wires = _sequence_inputs(data, gates, n)

    @lru_cache(maxsize=128)
    def advance(key, amplitudes):
        state = SparseState(n + data)
        state.amp = dict(amplitudes)
        _apply_segment(state, wires, data, n, *programs[key])
        return tuple(state.amp.items())

    return tuple(initial.amp.items()), advance, lambda state: _sequence_fidelity(oracle, dict(state))


def outcome_fidelity(data, gates, n, programs):
    """Reuse a signed arm only on an identical ordered sparse state, including the reference."""
    start, advance, finish = _reference_evolution(data, gates, n, programs)

    def replay(order):
        amplitudes = start
        for key in order:
            amplitudes = advance(key, amplitudes)
        return finish(amplitudes)

    return replay


def grouped_outcome_fidelity(data, gates, n, programs, layers, *, state_limit=128):
    """Count histories with identical ordered amplitudes at the same native block boundary."""
    start, advance, finish = _reference_evolution(data, gates, n, programs)
    layers = tuple(layers)
    if state_limit < 1:
        raise ValueError("a statevector batch must hold at least one state")

    def batches(frontier, choices):
        following = {}
        for state, (count, first) in frontier.items():
            for key, bits in choices:
                end = advance(key, state)
                path = first + bits
                if end in following:
                    prior_count, prior_first = following[end]
                    following[end] = prior_count + count, min(prior_first, path)
                else:
                    if len(following) == state_limit:
                        yield following
                        following = {}
                    following[end] = count, path
        if following:
            yield following

    # Process each overflow batch to completion before asking for the next one.
    # A split can repeat work at later layers, but each signed prefix contributes once.
    stack = [iter([{start: (1, "")}])]
    branches, minimum = 0, None
    while stack:
        frontier = next(stack[-1], None)
        if frontier is None:
            stack.pop()
            continue
        layer = len(stack) - 1
        if layer < len(layers):
            stack.append(batches(frontier, layers[layer]))
            continue
        for state, (count, first) in frontier.items():
            result = finish(state), first
            minimum = result if minimum is None else min(minimum, result)
            branches += count
    if minimum is None:
        raise ValueError("the native sequence has no signed execution")
    return dict(branches=branches, minimumProcessFidelity=minimum[0], minimumAt=minimum[1])


def simulate_network_sequence(data, gates, n, segments):
    """Keep the data, reference, and recycled work ions alive across native block boundaries."""
    state, oracle, wires = _sequence_inputs(data, gates, n)
    count, probability = 0, 1.0
    for run, proof in segments:
        measured, weight = _apply_segment(state, wires, data, n, run, proof)
        count += measured
        probability *= weight
    fidelity = _sequence_fidelity(oracle, state.amp)
    return {"processFidelity": fidelity, "readouts": count, "branchProbability": probability}


def _apply_network(state, wires, run, proof):
    program = proof["program"]
    messages, pending = {}, None
    count, probability = 0, 1.0
    for k, piece in enumerate(program):
        if "network" in piece:
            kind, event = next(iter(piece["network"].items()))
            if kind == "observe":
                if pending != (event["detector"], event["value"]) or event["message"] in messages:
                    raise ValueError("shared-register observation has no matching fresh detector result")
                messages[event["message"]] = event["value"]
                pending = None
            elif kind == "deliver":
                if messages.get(event["message"]) != event["value"]:
                    raise ValueError("shared-register delivery disagrees with the sender")
            elif kind == "pair":
                job = run["jobs"][event["job"]]
                if event["negative"] != job["negative"]:
                    raise ValueError("shared-register pair differs from the accepted herald")
                inject_pair(state, job, event["a"], event["b"])
            elif kind == "release":
                if not math.isclose(state.prob(event["ion"], 1), 0, abs_tol=1e-10):
                    raise ValueError("shared-register slot returned dirty")
            else:
                raise ValueError(f"unknown network action {kind}")
            continue
        _, op = next(iter(piece.items()))
        args = op.get("measure")
        observation = None
        if args is not None:
            next_piece = program[k + 1] if k + 1 < len(program) else {}
            observed = next_piece.get("network", {}).get("observe")
            if observed is None or observed["detector"] != args["bit"]:
                raise ValueError("shared-register measurement lacks its detector observation")
            observation = {"ion": args["ion"], "value": observed["value"]}
            pending = (args["bit"], observed["value"])
        if "barrier" in op:
            continue
        weight = apply_piece(state, wires, piece, observation)
        if weight is not None:
            if not math.isclose(weight, 0.5, abs_tol=1e-10, rel_tol=0):
                raise ValueError("shared-register readout probability differs from the Bell protocol")
            probability *= weight
            count += 1
    return count, probability
