"""Physical endpoint layouts for native distributed compilation and replay."""
from dataclasses import dataclass
from functools import cached_property
import json
from pathlib import Path

from ..arch import Architecture
from ..cert.toolchain import ROOT
from .handoff import GATE, PORT, STORE

PORTS = (PORT, "T0_1v")


@dataclass(frozen=True)
class EndpointLayout:
    arch: Architecture
    ports: tuple[str, ...]
    storage: str | None
    gate: str
    resident_sites: tuple[str, ...]
    reserved_ports: tuple[int, ...] = ()

    @cached_property
    def unreserved_seats(self):
        parked = {self.ports[s] for s in self.reserved_ports}
        return tuple(site for site in self.resident_sites if site not in parked)

    @cached_property
    def gate_component(self):
        seen = {self.gate}
        frontier = [self.gate]
        for site in frontier:
            for neighbor in self.arch.device.neighbours(site):
                if neighbor not in seen:
                    seen.add(neighbor)
                    frontier.append(neighbor)
        return frozenset(seen)

    @cached_property
    def connected_ports(self):
        """Installed slot IDs from which a shuttle can reach storage and the gate."""
        seen = self.gate_component
        return tuple(i for i, port in enumerate(self.ports) if port in seen and self.storage in seen)

    def initial(self, residents, slots):
        if any(not 0 <= slot < len(self.ports) for slot in slots):
            raise ValueError(f"{self.arch.name} has no output port for the assigned slot")
        work = [self.ports[s] for s in slots]
        data = [s for s in self.unreserved_seats if s not in work][:len(residents)]
        if len(data) != len(residents):
            raise ValueError(f"{self.arch.name} has too few starting sites for its resident and work ions")
        return tuple(data + work)

    def available_slots(self, count, residents, lanes=None):
        """Keep as many ports as fit, preferring independent lanes when seats are scarce."""
        seats = set(self.unreserved_seats)
        spare = max(0, len(seats) - residents)
        ports = [s for s in self.connected_ports if s < count]
        shared = [s for s in ports if self.ports[s] in seats]
        free = [s for s in ports if self.ports[s] not in seats]
        kept = shared[:spare]
        if lanes is not None and len(shared) > spare:
            covered = {lanes[s] for s in free}
            representatives = []
            additional = []
            for s in shared:
                if lanes[s] in covered:
                    additional.append(s)
                else:
                    representatives.append(s)
                    covered.add(lanes[s])
            kept = (representatives + additional)[:spare]
        return sorted(free + kept)


def _layout(spec, named, parked=()):
    raw = spec["architecture"]
    if isinstance(raw, str):
        if not raw or not all(c.isalnum() or c in "-_" for c in raw):
            raise ValueError("expected a Studio architecture name or an embedded architecture object")
        if raw not in named:
            path = ROOT / "qccd" / "site" / "compiled" / f"{raw}.arch.json"
            if not path.is_file():
                raise ValueError(f"unknown Studio architecture {raw!r}")
            named[raw] = Architecture.from_json(json.loads(path.read_bytes()))
        arch = named[raw]
    elif isinstance(raw, dict):
        arch = Architecture.from_json(raw)
    else:
        raise ValueError("endpoint architecture must be a Studio name or architecture object")
    gate, storage, ports = spec["gate"], spec.get("storage"), spec["ports"]
    traps = [n.id for n in arch.device.sites() if not arch.device.is_junction(n.id)]
    residents = spec.get("residentSites", [gate, *(s for s in traps if s != gate)])
    if not isinstance(ports, list) or not isinstance(residents, list):
        raise ValueError("endpoint ports and residentSites must be ordered site lists")
    roles = [gate, *([storage] if storage is not None else []), *ports]
    if any(not isinstance(s, str) or s not in traps for s in [*roles, *residents]):
        raise ValueError(f"{arch.name} assigns an endpoint role to a missing or non-resting site")
    if len(set(roles)) != len(roles) or len(set(residents)) != len(residents):
        raise ValueError("factory ports, storage and gate must be distinct, with unique resident sites")
    if ports and (storage is None or not arch.can(gate, "gate") or not arch.can(gate, "spam") or
                  arch.device.nodes[gate].capacity < 2 or any(not arch.can(p, "spam") for p in ports)):
        raise ValueError("a remote endpoint requires a two-ion gate with readout and reset-capable ports")
    if any(type(s) is not int or not 0 <= s < len(ports) for s in parked):
        raise ValueError(f"{arch.name} has no physical output port for a reserved work ion")
    return EndpointLayout(arch, tuple(ports), storage, gate, tuple(residents), tuple(parked))


def layouts(machine):
    count = len(machine["capacity"])
    named = {}
    parked = machine.get("reservedWorkPorts", [()] * count)
    if not isinstance(parked, (tuple, list)) or len(parked) != count or any(
            not isinstance(row, (tuple, list)) for row in parked):
        raise ValueError("reservedWorkPorts must have one row per module")
    if "endpoints" not in machine:
        ports = list(PORTS)
        spec = {"architecture": "grid2x3", "ports": ports, "storage": STORE, "gate": GATE,
                "residentSites": [GATE, "T0_0v", "T1_0v", "T1_1v", STORE, *ports]}
        default = _layout(spec, named)
        return [_layout(spec, named, row) if row else default for row in parked]
    specs = machine["endpoints"]
    if not isinstance(specs, list) or len(specs) != count:
        raise ValueError("endpoints must contain one physical layout per module")
    result = []
    for module, spec in enumerate(specs):
        if not isinstance(spec, dict) or not {"architecture", "ports", "gate"} <= spec.keys():
            raise ValueError(f"module {module} requires architecture, ports and gate")
        layout = _layout(spec, named, parked[module])
        if len(layout.ports) < machine["slots"][module]:
            raise ValueError(f"module {module} declares more pair slots than physical output ports")
        result.append(layout)
    return result


def seat_limits(machine, hardware, *, reserved_only=False):
    """Resident capacity with local gates only, and with one usable Bell work port."""
    limits = []
    for cap, slots, layout in zip(machine["capacity"], machine["slots"], hardware, strict=True):
        seats = set(layout.unreserved_seats)
        active_ports = {layout.ports[s] for s in layout.connected_ports if s < slots and
                        (not reserved_only or s in layout.reserved_ports)}
        local = min(cap, len(seats))
        remote = min(cap, len(seats) - int(not active_ports.difference(seats))) if active_ports else 0
        limits.append((local, max(0, remote)))
    return limits


def resident_limits(machine, hardware, homes, gates):
    """Maximum number of residents compatible with the circuit's required optical links."""
    remote = set()
    for gate in gates:
        if len(gate["wires"]) == 2:
            a, b = (homes[q] for q in gate["wires"])
            if a != b:
                remote.update((a, b))
    return [port_cap if i in remote else local_cap
            for i, (local_cap, port_cap) in enumerate(seat_limits(machine, hardware))]
