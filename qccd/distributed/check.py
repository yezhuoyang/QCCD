"""Independent replay of the recorded operations using reference-entangled data.

The herald record supplies a conditional quantum resource. No production
decisions, random draws or calls to the distributed compiler occur in replay.
"""
from __future__ import annotations

import cmath
import math
from itertools import product

from ..gadget.logic.statevec import SparseState
from .factory import branches
from .protocol import ARCH, FORMAT, operands

WIRES = {"A.data": 0, "B.data": 1, "A.net": 2, "B.net": 3}


def integer_pair(value, allowed):
    return (isinstance(value, list) and len(value) == 2
            and all(type(x) is int and x in allowed for x in value))


def reference():
    state = SparseState(6)
    for q in (0, 1):
        state.h(q)
        state.cx(q, q + 4)
    return state


def with_resource(resource):
    state = reference()
    state.amp = {basis | (net << 2): x * y for basis, x in state.amp.items()
                 for net, y in enumerate(resource) if y}
    return state


def process_fidelity(state, control, target):
    # Independent oracle from the CNOT truth table on the four input labels.
    control_bit = WIRES[control + ".data"]
    target_bit = WIRES[target + ".data"]
    ideal = {}
    for label in range(4):
        data = label ^ (1 << target_bit) if label & (1 << control_bit) else label
        ideal[(label << 4) | data] = 0.5
    overlaps = [0j] * 4
    for basis, amplitude in state.amp.items():
        net = (basis >> 2) & 3
        overlaps[net] += ideal.get(basis & ~12, 0.0) * amplitude
    return sum(abs(x) ** 2 for x in overlaps)


def branch(program, resource, negative, bits, control, target):
    state = with_resource(resource)
    local = {"A": {"negative": negative}, "B": {"negative": negative}}
    sent = {}
    measured = set()
    readouts = set()
    probability = 1.0
    for instruction in program:
        if not isinstance(instruction, list) or not all(isinstance(v, str) for v in instruction):
            raise ValueError("malformed remote instruction")
        match instruction:
            case ["SEND", src, dst, bit]:
                if {src, dst} != {"A", "B"} or bit not in readouts or bit not in local[src]:
                    raise ValueError("message requires a local measurement")
                if bit in sent:
                    raise ValueError("measurement sent twice")
                sent[bit] = (dst, local[src][bit])
            case ["RECEIVE", dst, bit]:
                if bit not in sent or sent[bit][0] != dst or bit in local[dst]:
                    raise ValueError("message missing, misdirected or already received")
                local[dst][bit] = sent[bit][1]
            case [op, wire, *args] if wire in WIRES:
                module = wire[0]
                q = WIRES[wire]
                if wire in measured:
                    raise ValueError("measured ion reused")
                match op, args:
                    case "M", [bit] if wire.endswith(".net") and bit in bits and bit not in readouts:
                        measured.add(wire)
                        readouts.add(bit)
                        local[module][bit] = bits[bit]
                        probability *= state.postselect(q, bits[bit])
                    case "CX", [other] if (other in WIRES and other[0] == module
                                          and other != wire and other not in measured):
                        state.cx(q, WIRES[other])
                    case "H", []:
                        state.h(q)
                    case "X", []:
                        state.x(q)
                    case ("Z_IF" | "X_IF"), [bit] if bit in local[module]:
                        if local[module][bit]:
                            if op == "Z_IF":
                                state.phase(q, -1)
                            else:
                                state.x(q)
                    case _:
                        raise ValueError(f"illegal local operation or unavailable bit: {instruction}")
            case _:
                raise ValueError(f"unknown instruction: {instruction}")
    if measured != {"A.net", "B.net"} or readouts != set(bits):
        raise ValueError("both network ions must be measured")
    if any(bit not in local[endpoint] for endpoint in local for bit in bits):
        raise ValueError("missing classical result exchange")
    # Fidelity with the ideal pure Choi state, tracing out measured ions.
    return probability, process_fidelity(state, control, target)


def native_rotation(state, ins, wires):
    """Apply the addressed QCCDCert R or MS pulse to a sparse register."""
    if ins.gate == "R" and len(ins.ions) == 1:
        theta, phi = ins.params[0]
        mask = 1 << wires[ins.ions[0]]
    elif ins.gate == "MS" and len(ins.pairs) == 1:
        (theta,) = ins.params[0]
        phi = 0
        a, b = ins.pairs[0]
        mask = (1 << wires[a]) | (1 << wires[b])
    else:
        raise ValueError(f"unsupported native rotation {ins.id}")
    rotate(state, mask, theta, phi)


def rotate(state, mask, theta, phi=0):
    """Apply an equatorial ion rotation or, with two set bits and zero phase, an MS pulse."""
    same, flip = math.cos(theta / 2), -1j * math.sin(theta / 2)
    rotated = {b: same * a for b, a in state.amp.items()}
    for b, a in state.amp.items():
        phase = cmath.exp(1j * (-phi if b & mask else phi))
        rotated[b ^ mask] = rotated.get(b ^ mask, 0) + flip * phase * a
    state.amp = {b: a for b, a in rotated.items() if abs(a) > 1e-14}


def native_branch(run, programs, clock):
    """Execute the priced programs' actual R/MS angles on reference-entangled data."""
    c, t = operands(run["source"])
    _, resource = branches(tuple(run["attempts"][-1]["signs"]))
    state = with_resource(resource)
    bits = dict(zip((c, t), run["consumer"]["bits"], strict=True))
    instructions = {(m, ins.id): ins for m, prog in programs.items() for ins in prog.instructions}
    probability = 1.0
    for e in sorted(clock["clock"], key=lambda row: row["startNs"]):
        if e["id"] is None:
            continue
        m = e["owner"]
        ins = instructions[m, e["id"]]
        data, net = WIRES[m + ".data"], WIRES[m + ".net"]
        if ins.type in ("simd", "cool"):
            continue  # ideal transport and cooling preserve the internal state
        if ins.type == "measure":
            probability *= state.postselect(net, bits[m])
            continue
        if ins.type != "gate":
            raise ValueError(f"unsupported physical operation {ins.id} on {m}")
        native_rotation(state, ins, {"q0": data, "q1": net})
    fidelity = process_fidelity(state, c, t)
    if not (math.isclose(probability, 0.25, abs_tol=1e-10)
            and math.isclose(fidelity, 1, abs_tol=1e-10)):
        raise ValueError(f"native pulses disagree with source CNOT: p={probability}, fidelity={fidelity}")
    return {"probability": probability, "ideal_process_fidelity": fidelity}


def check(run: dict) -> dict:
    if run["format"] != FORMAT or run["modules"] != {"A": ARCH, "B": ARCH}:
        raise ValueError("unsupported run format or module fixture")
    control, target = operands(run["source"])
    limit, attempts = run["attempt_limit"], run["attempts"]
    if type(limit) is not int or limit < 1 or not isinstance(attempts, list) or not 1 <= len(attempts) <= limit:
        raise ValueError("invalid attempt count")
    accepted = None
    for number, attempt in enumerate(attempts, 1):
        if accepted is not None:
            raise ValueError("attempt recorded after acquisition")
        if (not integer_pair(attempt["signs"], (-1, 1)) or not integer_pair(attempt["targets"], (0, 1))
                or not isinstance(attempt["cycles"], list) or len(attempt["cycles"]) != 2
                or any(type(x) is not int or x < 1 for x in attempt["cycles"])):
            raise ValueError("invalid herald or target readout")
        outcomes, resource = branches(tuple(attempt["signs"]))
        targets = tuple(attempt["targets"])
        if dict(outcomes)[targets] <= 0:
            raise ValueError("impossible distillation outcome")
        if targets == (1, 1):
            accepted = number
    consumer = run["consumer"]
    if accepted is None:
        if consumer is not None or len(attempts) != limit:
            raise ValueError("missing pair or premature timeout")
        return {"status": "timeout", "attempts": len(attempts), "completed_source_gates": 0}
    if (not isinstance(consumer, dict) or type(consumer["pair"]) is not int
            or consumer["pair"] != accepted or not integer_pair(consumer["bits"], (0, 1))):
        raise ValueError("consumer must use the accepted pair and record both readouts")
    fidelities = []
    sign_a, sign_b = attempts[-1]["signs"]
    for m1, m2 in product((0, 1), repeat=2):
        p, fidelity = branch(run["program"], resource, sign_a != sign_b,
                             {"m1": m1, "m2": m2}, control, target)
        if abs(p - 0.25) > 1e-10 or abs(fidelity - 1) > 1e-10:
            raise ValueError(f"source CNOT mismatch for outcomes {(m1, m2)}: p={p}, fidelity={fidelity}")
        fidelities.append(fidelity)
    return {"status": "completed", "attempts": len(attempts), "completed_source_gates": 1,
            "consumer_branches_checked": len(fidelities), "minimum_ideal_process_fidelity": min(fidelities)}
