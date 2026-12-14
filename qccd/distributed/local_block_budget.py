"""Place data when the controller budget admits local gates only."""
from collections import Counter

from .admission import LOCAL_BLOCK_BUDGET, NATIVE_BLOCK_BUDGET, certify
from .circuit import NoPhysicalPlacement, gates_qasm, source_gates, validate_machine
from .endpoints import layouts, seat_limits
from .native_seats import seat_cut
from .optical_cut import OpticalPlacementError, check_regions
from .placement import choose_homes


def prefer_gate_access(source, local, gates, hardware, caps, homes):
    """Try reachable resident traps when a proposed local register spans a broken rail."""
    reachable = [min(cap, sum(s in layout.gate_component for s in layout.unreserved_seats))
                 for cap, layout in zip(caps, hardware, strict=True)]
    if reachable == caps:
        return homes
    active = sorted({q for gate in gates for q in gate["wires"]})
    demand = Counter(homes[q] for q in active)
    if all(demand[m] <= reachable[m] for m in demand):
        return homes
    target = dict(local, capacity=reachable)
    # Only gate operands need space on the working rails. Keep the full source register
    # for native compilation and its channel proof, including arbitrary idle input states.
    wires = list(range(len(homes)))
    if sum(reachable) < len(homes):
        if len(active) > sum(reachable):
            return homes
        wires = active
        index = {q: i for i, q in enumerate(wires)}
        gates = [dict(gate, wires=[index[q] for q in gate["wires"]]) for gate in gates]
        source = gates_qasm(len(wires), gates)
    try:
        packed = check_regions(source, target, len(wires), gates, fixed=False, construct=True)
    except OpticalPlacementError:
        # Idle ions and gates elsewhere on a rail can still fit outside the gate component.
        # Keep this search preference out of infeasibility certificates.
        return homes
    placed, _ = choose_homes(dict(target, homes=packed["homes"]), len(wires), gates)
    if len(wires) == len(homes):
        return placed["homes"]
    chosen = dict(zip(wires, placed["homes"], strict=True))
    remaining = Counter(dict(enumerate(caps)))
    remaining.subtract(chosen.values())
    for q, original in enumerate(homes):
        if q not in chosen and remaining[original] > 0:
            chosen[q] = original
            remaining[original] -= 1
    spare = iter(remaining.elements())
    return [chosen[q] if q in chosen else next(spare) for q in range(len(homes))]


def plan_local_blocks(source, machine, limit):
    if type(limit) is not int or not 1 <= limit < 8:
        raise ValueError("local block placement requires a block limit from 1 to 7")
    width, gates = source_gates(source)
    fixed = "homes" in machine
    validate_machine(machine if fixed else dict(machine, homes=[]), width if fixed else 0)
    if width > sum(machine["capacity"]):
        raise NoPhysicalPlacement("insufficient module capacity for the source register")
    hardware = layouts(machine)
    packet = dict(format="qccd.local-block-budget.v1", source=source, machine=machine, blockLimit=limit)
    local = dict(machine, links=[])
    try:
        packed = check_regions(source, local, width, gates, fixed=fixed, construct=True)
    except OpticalPlacementError as exc:
        # Lean checks the original width, capacities and homes before issuing a budget exclusion.
        if not fixed:
            packet.update(groups=exc.witness["groups"], divisor=exc.witness["divisor"])
        return packet, certify(packet, checker=LOCAL_BLOCK_BUDGET)
    if fixed:
        homes = packed["homes"]
    else:
        caps = [c for c, _ in seat_limits(machine, hardware)]
        if caps != machine["capacity"]:
            try:
                packed = check_regions(source, dict(local, capacity=caps), width, gates,
                                       fixed=False, construct=True)
            except OpticalPlacementError as exc:
                if sum(caps) >= width:
                    # Reconstruct the conservative count using only the submitted trap inventory.
                    # Named layouts can have fewer resolved seats than their declaration proves.
                    try:
                        seat_cut(source, local, width, gates, hardware=hardware)
                    except OpticalPlacementError as native:
                        cut = native.witness.get("cut", {})
                        if cut.get("format") == "qccd.optical-cut.v1" and "groups" in cut:
                            packet.update(format="qccd.native-block-budget.v1", groups=cut["groups"],
                                          divisor=cut["divisor"])
                            return packet, certify(packet, checker=NATIVE_BLOCK_BUDGET)
                raise NoPhysicalPlacement("the local interaction groups exceed the available native resident seats") from exc
        # Give the timing search a feasible starting point, including when its beam is truncated.
        optimized, _ = choose_homes(dict(local, homes=packed["homes"], capacity=caps), width, gates)
        homes = prefer_gate_access(source, local, gates, hardware, caps, optimized["homes"])
    validate_machine(dict(machine, homes=homes), width, gates=gates, hardware=hardware)
    packet["homes"] = homes
    return packet, certify(packet, checker=LOCAL_BLOCK_BUDGET)
