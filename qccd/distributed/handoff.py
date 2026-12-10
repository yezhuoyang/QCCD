"""Physical handoff witness from the two replayed consumer targets.

The two copies of grid2x3 give q0 a gate site and q1 an optical delivery port.
QCCDCert checks the local targets. Studio prices their instructions including
its cooling pass. Lean checks the resulting route and schedules both lanes.
"""
from __future__ import annotations

import math

from .factory import CYCLE_NS, SERIAL_FIXED_US
from .protocol import operands

PORT, STORE, GATE = "T0_2h", "T0_1h", "T0_0h"
DEFAULT_FLIGHT_NS = 1_000  # example one-way classical latency, independently configurable


def nanoseconds(us):
    value = us * 1000
    if not math.isfinite(value) or value < 0 or abs(round(value) - value) > 1e-6:
        raise ValueError(f"duration {us} us is outside the integer-nanosecond model")
    return round(value)


def lane(prog, replay, pair):
    """Project every non-init cycle, in target order, with its stable instruction ID."""
    initial = prog.instructions[0]
    if initial.type != "init" or dict(initial.placement) != {"q0": GATE, "q1": PORT}:
        raise ValueError("handoff requires data at the gate and the live network ion at the port")
    net = PORT
    rows = []
    for ins, cycle in zip(prog.instructions, replay.cycles, strict=True):
        if ins.id != cycle.instr_id:
            raise ValueError("local instruction and cycle disagree")
        if ins.type == "init" and ins is initial:
            continue
        src = net
        if ins.type == "simd" and len(ins.participants) == 1:
            move = ins.participants[0]
            if move.ion != "q1" or move.src != net:
                raise ValueError("discontinuous network-ion transport")
            net = move.dst
            kind = "move"
        elif ins.type == "cool":
            kind = "cool"
        elif ins.type == "gate" and ins.gate == "MS" and len(ins.pairs) == 1:
            if set(ins.pairs[0]) != {"q0", "q1"} or list(ins.sites) != [GATE] or net != GATE:
                raise ValueError("the MS pulse needs both live ions at the gate")
            kind = "ms"
        elif ins.type == "gate" and ins.gate == "R" and len(ins.ions) == 1:
            if ins.ions[0] not in ("q0", "q1") or list(ins.sites) != [GATE]:
                raise ValueError("unexpected local rotation")
            kind = "data" if ins.ions[0] == "q0" else "net"
        elif ins.type == "measure" and tuple(ins.ions) == ("q1",):
            kind = "read"
        else:
            raise ValueError(f"unsupported handoff instruction {ins.id}: {ins.type}")
        rows.append({"id": ins.id, "kind": kind, "src": src, "dst": net,
                     "ns": nanoseconds(cycle.t1) - nanoseconds(cycle.t0)})
    return {"pair": pair, "netIon": "q1", "dataIon": "q0", "rows": rows}


def witness(run, lanes, flight_ns=DEFAULT_FLIGHT_NS):
    if type(flight_ns) is not int or flight_ns < 0:
        raise ValueError("one-way latency must be a nonnegative integer in nanoseconds")
    if run["consumer"] is None:
        raise ValueError("the factory timed out before delivering a live pair")
    control, _ = operands(run["source"])
    attempts = run["attempts"]
    # Serial reference clock, from the same three blocks as factory.study.
    cycles = sum(sum(a["cycles"]) for a in attempts)
    ready = round(cycles * CYCLE_NS) + len(attempts) * SERIAL_FIXED_US * 1000
    return {"run": run, "control": control, "lanes": lanes, "flightNs": flight_ns,
            "factoryReadyNs": ready}
