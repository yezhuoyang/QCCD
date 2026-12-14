"""Certify loss of optical service when no installed work port can reach the gate."""
from ..cert.machine import translate
from ..cost import corrected_model
from .endpoints import layouts
from .native_seats import seat_cut
from .optical_cut import RAIL_FORMAT, RAIL_SEAT_FORMAT, OpticalPlacementError, check_direct, check_regions


def _geometry(layout):
    return translate(layout.arch, corrected_model(), []).hardware["device"]["base"]["geometry"]


def rail_cut(source, machine, width, gates, *, hardware=None):
    specs = machine.get("endpoints", [])
    slots = machine["slots"].copy()
    boundaries = []
    masks = {}
    for i, spec in enumerate(specs):
        arch = spec["architecture"]
        if not slots[i] or not isinstance(arch, dict) or not {"nodes", "segments"} <= arch["geometry"].keys():
            continue
        if hardware is None:
            hardware = layouts(machine)
        layout = hardware[i]
        active = layout.reserved_ports if "reservedWorkPorts" in machine else range(slots[i])
        blocked = sorted(set(active).difference(layout.connected_ports))
        if blocked:
            masks[i] = blocked
            if len(blocked) == len(active):
                boundaries.append(dict(module=i, gateSide=sorted(layout.gate_component)))
                slots[i] = 0
    if not masks:
        return
    fixed = "homes" in machine
    projected = {k: v for k, v in machine.items() if k not in ("factoryLanes", "reservedWorkPorts", "endpoints")}
    projected["slots"] = slots
    try:
        if boundaries:
            check_regions(source, projected, width, gates, fixed=fixed)
            check_direct(source, projected, width, gates, fixed=fixed)
    except OpticalPlacementError as exc:
        for b in boundaries:
            b["nativeGeometry"] = _geometry(hardware[b["module"]])
        cut = {k: v for k, v in exc.witness.items() if k not in ("source", "machine", "fixedHomes")}
        blocked = ", ".join(str(b["module"]) for b in boundaries)
        message = f"No active factory port can deliver through storage to the gate on module(s) {blocked}. {exc}"
        raise OpticalPlacementError(message, dict(format=RAIL_FORMAT, source=source, machine=machine,
                                                  boundaries=boundaries, cut=cut)) from exc
    # Preserve every parked ion's occupancy. A reserved register loses optical
    # service only on modules with no usable parked port. In a flexible register
    # retain the physical names of the usable entries for the seat-count proof.
    limited = dict(machine)
    if "reservedWorkPorts" in machine:
        isolated = {b["module"] for b in boundaries}
        if not isolated:
            return
        limited["links"] = [e for e in machine["links"] if e["a"] not in isolated and e["b"] not in isolated]
    else:
        limited.pop("factoryLanes", None)
        limited["endpoints"] = specs.copy()
        limited["slots"] = machine["slots"].copy()
        for i, blocked in masks.items():
            ports = specs[i]["ports"][:machine["slots"][i]]
            kept = [p for s, p in enumerate(ports) if s not in blocked]
            limited["endpoints"][i] = dict(specs[i], ports=kept)
            limited["slots"][i] = len(kept)
    try:
        seat_cut(source, limited, width, gates, hardware=hardware)
    except OpticalPlacementError as exc:
        rows = [dict(module=i, blockedSlots=blocked, gateSide=sorted(hardware[i].gate_component),
                     nativeGeometry=_geometry(hardware[i])) for i, blocked in masks.items()]
        inner = {k: v for k, v in exc.witness.items() if k not in ("source", "machine")}
        raise OpticalPlacementError(f"No joint allocation of reachable factory ports and data traps. {exc}",
                                    dict(format=RAIL_SEAT_FORMAT, source=source, machine=machine,
                                         boundaries=rows, cut=inner)) from exc


def check_geometry(witness):
    hardware = layouts(witness["machine"])
    for row in witness["boundaries"]:
        i = row["module"]
        if type(i) is not int or not 0 <= i < len(hardware) or row["nativeGeometry"] != _geometry(hardware[i]):
            raise ValueError("rail cut differs from the translated QCCDCert geometry")
