"""Necessary native entry-space and Bell-port bounds on a submitted machine."""
from .endpoints import layouts
from .optical_cut import DIRECT_FORMAT, FORMAT, SEAT_FORMAT, OpticalPlacementError, check_direct, check_regions


def seat_cut(source, machine, width, gates, *, hardware=None):
    """Leave unspecified trap inventories at their advertised capacity."""
    specs = machine.get("endpoints")
    parked = machine.get("reservedWorkPorts")
    if specs is None and parked is None:
        return
    caps, slots = machine["capacity"], machine["slots"]
    if specs is None:
        specs = [{"ports": list(range(count))} for count in slots]
    fixed = "homes" in machine
    spaces, channels = [], []
    for i, (cap, count, spec) in enumerate(zip(caps, slots, specs, strict=True)):
        ports = spec["ports"][:count]
        reserved = {ports[k] for k in parked[i]} if parked is not None else set()
        active = reserved if parked is not None else set(ports)
        seats = set(spec["residentSites"]) - reserved if "residentSites" in spec else None
        arch = spec.get("architecture")
        if seats is None and isinstance(arch, dict) and {"nodes", "segments"} <= arch["geometry"].keys():
            if hardware is None:
                hardware = layouts(machine)
            seats = set(hardware[i].unreserved_seats)
        spaces.append(min(cap, len(seats)) if seats is not None else cap)
        channels.append((active, seats))
    total = sum(spaces)
    usable = []
    for i, (active, seats) in enumerate(channels):
        minimum = max(1, machine["homes"].count(i) if fixed else width - (total - spaces[i]))
        limit = len(active)
        if seats is not None:
            limit = min(limit, len(active - seats) + max(0, len(seats) - minimum))
        usable.append(limit)
    if spaces == caps and all(bool(a) == bool(b) for a, b in zip(usable, slots)):
        return
    witness = dict(format=SEAT_FORMAT, source=source, machine=machine)
    if fixed and any(machine["homes"].count(i) > n for i, n in enumerate(spaces)):
        raise OpticalPlacementError("fixed data ions exceed the available resident traps",
                                    dict(witness, obstruction="fixed-seats"))
    projected = {k: machine[k] for k in ("links", "singleNs", "localCxNs", "remoteCxNs", "routing", "homes")
                 if k in machine}
    projected.update(capacity=spaces, slots=usable)
    try:
        check_regions(source, projected, width, gates, fixed=fixed)
        check_direct(source, projected, width, gates, fixed=fixed)
    except OpticalPlacementError as exc:
        cut = {k: v for k, v in exc.witness.items() if k not in ("machine", "source", "fixedHomes")}
        if cut["format"] not in (DIRECT_FORMAT, FORMAT):
            raise
        raise OpticalPlacementError(str(exc), dict(witness, obstruction="optical", cut=cut)) from exc
