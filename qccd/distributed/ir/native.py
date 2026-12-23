"""Compile each unit's program to shuttling and pulses, and play all of them on one clock.

Every unit is compiled by itself, by QCCDCert, from its own program: a data qubit is an ion that
starts in the unit, a pair is an ion that starts at a loading port and is replaced after each
reset, and a condition is a classical bit, so one compiled program serves every herald and
every readout.  The clock then runs the units, the factories and the messages against each other:

* a unit does its instructions one after another;
* an instruction that uses a pair waits for its delivery, a correction for the message;
* a pair is tried for when its optical channel, its two factory lanes and its two ports are free,
  in the order of the distributed circuit, and as often as the detectors say no.

The result is the bundle `qccd.distributed.whole_machine` draws.
"""
from __future__ import annotations

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from itertools import combinations
from pathlib import Path
from tempfile import TemporaryDirectory, gettempdir

from ..circuit import factory_draws, factory_lane
from ..endpoints import layouts
from ..handoff import DEFAULT_FLIGHT_NS, nanoseconds
from ...ir.provenance import blank_root
from . import route
from .program import Close, Dqc, Net, Op, ProgramError, Share

__all__ = ["machine_view", "assign_ports", "unit_qasm", "compile_units", "play", "Played"]

ATTEMPTS = 64          # a pair that needs more ends the run


def installed_ports(machine: dict) -> list[list[int]]:
    """For each unit, its loading ports: all of them, or those the machine file reserves for pairs."""
    return [list(x) for x in machine.get("reservedWorkPorts") or map(range, machine["slots"])]


def usable_ports(machine: dict) -> list[list[int]]:
    """For each unit, the loading ports it can use at once: from each an ion reaches the gate while
    others wait at the rest.  In a chain the outer of two ports is behind the inner one, so only one
    of them counts.  Of the largest such sets, the one that is fed by the most factory lanes."""
    def reaches(layout, port, shut):
        seen, todo = {port}, [port]
        while todo:
            for n in layout.arch.device.neighbours(todo.pop()):
                if n not in seen and n not in shut:
                    seen.add(n)
                    todo.append(n)
        return layout.gate in seen

    out = []
    for u, (layout, slots) in enumerate(zip(layouts(machine), installed_ports(machine), strict=True)):
        name = layout.ports
        for k in range(len(slots), 0, -1):
            free = [c for c in combinations(slots, k) if all(
                reaches(layout, name[s], {name[o] for o in c if o != s}) for s in c)]
            if free:
                out.append(list(max(free, key=lambda c: len({factory_lane(machine, u, s) for s in c}))))
                break
        else:
            out.append([])
    return out


def machine_view(name: str, machine: dict, usable: list[list[int]]) -> dict:
    """A machine file as `distribute` reads it, with the loading ports that may be used."""
    floor = [x.arch.name for x in layouts(machine)]
    return dict(name=name, units=floor, ports=list(map(len, usable)), capacity=list(machine["capacity"]),
                links=[(x["a"], x["b"], x["channel"]) for x in machine["links"]],
                **({"homes": machine["homes"]} if "homes" in machine else {}))


def assign_ports(p: Dqc, machine: dict, usable: list[list[int]]) -> dict[int, tuple[int, int]]:
    """The two loading ports of every pair.  The port that has been free longest is taken, on the
    factory lane that has been idle longest, so that the next pair can be made ahead of time."""
    n = len(machine["slots"])
    busy = [dict() for _ in range(n)]                    # unit: port -> pair
    freed = [[-1] * k for k in machine["slots"]]         # when, as a position in the listing
    lane_used = [{} for _ in range(n)]
    out, shares = {}, p.shares

    def take(u, e, i, line):
        spare = [s for s in usable[u] if s not in busy[u]]
        if not spare:
            raise ProgramError(line, f"M{u} can use {len(usable[u])} loading port(s) at once, all taken")
        s = min(spare, key=lambda s: (lane_used[u].get(factory_lane(machine, u, s), -1), freed[u][s], s))
        lane_used[u][factory_lane(machine, u, s)] = i
        busy[u][s] = e
        return s

    def give(u, s, i):
        del busy[u][s]
        freed[u][s] = i

    for i, s in enumerate(p.body):
        if isinstance(s, Share):
            out[s.pair] = (take(s.src, s.pair, i, s.line), take(s.dst, s.pair, i, s.line))
            give(s.src, out[s.pair][0], i)
        elif isinstance(s, Close):
            give(shares[s.pair].dst, out[s.pair][1], i)
    return out


# ---------------------------------------------------------------- one unit's circuit

@dataclass
class Unit:
    residents: list[int]
    slots: list[int]                              # the ports it uses
    qasm: str = ""
    ops: list[int] = field(default_factory=list)  # QASM operation -> position in the unit's program
    bits: list[tuple[int, str]] = field(default_factory=list)   # the conditions, one register each

    def ion(self, q=None, slot=None) -> int:
        return self.residents.index(q) if slot is None else len(self.residents) + self.slots.index(slot)


def _gate_lines(o: Op, args: list[str]) -> list[str]:
    name, params = o.label.split("(")[0], o.label.partition("(")[2][:-1]
    if name == "rzz":
        a, b = args
        return [f"cx {a},{b};", f"rz({params}) {b};", f"cx {a},{b};"]
    name = {"p": "u1", "cp": "cu1"}.get(name, name)
    return [f"{name}{f'({params})' if params else ''} {','.join(args)};"]


def unit_qasm(u: int, p: Dqc, ops: list[Op], ports: dict[int, tuple[int, int]]) -> Unit:
    """The unit's program as OpenQASM 2: its ions, and one classical bit per condition."""
    shares = p.shares
    slot = lambda e: ports[e][0 if shares[e].src == u else 1]  # noqa: E731
    mine = [e for e in ports if u in (shares[e].src, shares[e].dst)]
    unit = Unit([q for q, h in enumerate(p.homes) if h == u], sorted({slot(e) for e in mine}))
    where = lambda a: unit.ion(int(a[1:])) if a[0] == "q" else unit.ion(slot=slot(int(a[1:])))  # noqa: E731
    lines = []

    def put(k, *text):
        lines.extend(text)
        unit.ops.extend([k] * len(text))

    for k, o in enumerate(ops):
        if o.kind == "gate":
            text = _gate_lines(o, [f"q[{where(a)}]" for a in o.args])
            if o.cond:
                if o.cond not in unit.bits:
                    unit.bits.append(o.cond)
                text = [f"if(e{o.cond[0]}_{o.cond[1]}==1) {t}" for t in text]
            put(k, *text)
        elif o.kind == "measure":
            put(k, f"measure q[{unit.ion(slot=slot(o.pair))}] -> m[{unit.slots.index(slot(o.pair))}];")
        elif o.kind == "reset":
            put(k, f"reset q[{unit.ion(slot=slot(o.pair))}];")
    head = ["OPENQASM 2.0;", 'include "qelib1.inc";', f"qreg q[{len(unit.residents) + len(unit.slots)}];"]
    head += [f"creg m[{len(unit.slots)}];"] if unit.slots else []
    head += [f"creg e{e}_{b}[1];" for e, b in unit.bits]
    unit.qasm = "\n".join(head + lines) + "\n"
    return unit


def _route(unit: Unit, layout, qasm: Path, tc) -> dict:
    """Seats and moves for the unit's ions (`route.best`), in QCCDCert's numbers."""
    from ...cert import machine as M
    from ...cert.planner import Planner
    from ...cost import corrected_model

    tr = M.translate(layout.arch, corrected_model(), M.waveforms(qasm, tc))
    pulses = json.loads(tc.run("qccd-dynamic", "pulses", qasm.resolve(), "--qasm-profile", "qiskit"))["pulses"]
    at, n = tr.site_ids.index, len(unit.residents)
    ports = {n + i: at(layout.ports[s]) for i, s in enumerate(unit.slots)}
    seats = [at(s) for s in layout.unreserved_seats if at(s) not in ports.values()]
    plan = route.best(Planner(tr.hardware, tr.rest), pulses["code"], seats, n, ports)
    return dict(plan, sites=tuple(tr.site_ids[s] for s in plan["initial"]))


def _compile(unit: Unit, layout) -> dict:
    """QCCDCert on one unit, kept by content in a cache folder: {target, certificate}."""
    from ...cert.driver import SPREAD, compile_for_machine
    from ...cert.toolchain import find
    from ...cost import corrected_model

    n = len(unit.residents)
    trips = {n + i: (layout.ports[s], layout.storage, layout.gate) for i, s in enumerate(unit.slots)}
    key = hashlib.sha256(json.dumps([unit.qasm, layout.arch.to_json(), trips, layout.unreserved_seats,
                                     hashlib.sha256(Path(route.__file__).read_bytes()).hexdigest()], sort_keys=True).encode()).hexdigest()
    kept = Path(gettempdir()) / "qccd-units" / f"{key}.json"
    if kept.is_file():
        return json.loads(kept.read_text(encoding="utf-8"))
    with TemporaryDirectory() as folder:
        qasm = Path(folder) / "unit.qasm"
        qasm.write_text(unit.qasm, encoding="utf-8")
        tc = find()
        plan = _route(unit, layout, qasm, tc)
        start = plan.pop("sites")
        got = compile_for_machine(layout.arch, corrected_model(), qasm, Path(folder), tc=tc, initial_sites=start,
                                  extra_rules=[SPREAD], round_trips=trips, resident_sites=layout.resident_sites,
                                  feedback_plan=plan)
        guarded = [k for k, i in enumerate(got.compilation.execution["instructions"])
                   if i.get("pulse", {}).get("guarded")]
        out = dict(target=got.tsir, certificate=got.certificate, guarded=guarded,
                   compiler=got.compilation.fingerprint)
    kept.parent.mkdir(exist_ok=True)
    kept.write_text(json.dumps(out), encoding="utf-8")
    return out


def compile_units(p: Dqc, net: Net, machine: dict, ports, at_once: int = 4):
    """{unit: (Unit, cooled program, its replay)} for every unit that has something to do.

    QCCDCert keeps no order inside a trap, so an ion of its program can leave past another one.  No
    trap can do that: `chain_order.explicit` writes the physical swaps such a move needs, which take
    their time on the clock, and `chain_order.check` finds the program otherwise unchanged."""
    from ...cert.extensions import heat
    from ...compile import chain_order
    from ...cost import corrected_model
    from ...ir.tsir import TSIR
    from ...verify import verify

    hardware = layouts(machine)
    units = {u: unit_qasm(u, p, ops, ports) for u, ops in net.units.items() if ops}

    def compiled(u):
        try:
            return _compile(units[u], hardware[u])
        except route.NoPlan as e:
            unit, n = units[u], len(units[u].residents)
            ions = [f"q[{unit.residents[i]}]" if i < n else f"the ion at port {hardware[u].ports[unit.slots[i - n]]}"
                    for i in getattr(e, "ions", ())]
            raise ProgramError(0, f"M{u} ({hardware[u].arch.name}): "
                               + (f"no moves bring {' and '.join(ions)} together" if ions else str(e))) from e

    with ThreadPoolExecutor(at_once) as pool:
        got = dict(zip(units, pool.map(compiled, units)))
    out = {}
    for u, unit in units.items():
        before = TSIR.from_json(got[u]["target"])
        after, _, _ = chain_order.explicit(before, None, hardware[u].arch, model=corrected_model())
        same, why = chain_order.check(before, after, hardware[u].arch, model=corrected_model())
        if not same:
            raise ValueError(f"M{u}: the swaps changed its program: {why[0]}")
        prog, _ = heat(after.to_json(), hardware[u].arch, corrected_model())
        report = verify(prog, hardware[u].arch, corrected_model(), check_metrics=False)
        if not report.ok():
            raise ValueError(f"M{u}: the compiled program breaks a hardware rule: {report.summary()['rules']}")
        out[u] = (unit, prog, report, got[u])
    return out


# ---------------------------------------------------------------- one clock

@dataclass
class Played:
    bundle: dict
    bits: dict[tuple[int, str], int]            # what was heralded and read
    attempts: dict[int, list[dict]]
    ports: dict[int, tuple[int, int]]
    ends: int                                   # when the last gate, readout or correction is done
    lines: dict[tuple[int, int], int]           # (unit, native instruction) -> position in its program


def draw(p: Dqc, seed: int, limit: int = ATTEMPTS):
    """What the factories and the detectors do in one run: attempts of every pair, and the bits."""
    attempts, bits = {}, {}
    for e in p.shares:
        tries, said = factory_draws(seed, e, limit)
        if said is None:
            raise ValueError(f"pair e{e} was not heralded in {limit} attempts")
        attempts[e] = tries
        bits.update({(e, k): int(v) for k, v in zip(("sign", "a", "b"), said)})
    return attempts, bits


def play(p: Dqc, net: Net, machine: dict, compiled, ports, seed: int = 1, *, bits=None,
         flight_ns: int = DEFAULT_FLIGHT_NS) -> Played:
    """Run the compiled units, the factories and the messages on one clock."""
    from ..whole_machine import machine_links, machine_modules

    machine = dict(machine, homes=p.homes)
    shares = p.shares
    attempts, drawn = draw(p, seed)
    bits = {**drawn, **(bits or {})}
    channel = {frozenset((a, b)): c for a, b, c in p.links}

    known = {(e, "sign"): None for e in shares}            # when a bit is known where it is used
    delivered, returned, started = {}, {}, {}
    free = {}                                              # channel, lane or port -> free from
    clock = dict.fromkeys(compiled, 0)
    at = dict.fromkeys(compiled, 0)
    times = {str(u): {} for u in compiled}
    messages, lines, pairs, programs = [], {}, [], {}
    waiting = {}                                           # unit -> its instructions, with needs
    for u, (unit, prog, report, _) in compiled.items():
        epochs = {unit.ion(slot=s): [e for e in ports if (shares[e].src == u and ports[e][0] == s)
                                     or (shares[e].dst == u and ports[e][1] == s)] for s in unit.slots}
        turn, rows = dict.fromkeys(epochs, 0), []
        for ins, cycle in zip(prog.instructions, report.result.cycles, strict=True):
            ions = {int(x[1:]) for x in [*ins.ions, *(q for pr in ins.pairs for q in pr),
                                         *(m.ion for m in ins.participants)]}
            need = {epochs[i][turn[i]] for i in ions & set(epochs)} if ins.type != "init" else set()
            op = ins.meta.get("op") or []
            pos = unit.ops[op[0]] if len(op) == 1 else None
            if pos is not None:
                lines[u, ins.id] = pos
            cond = net.units[u][pos].cond if pos is not None and ins.type in ("gate", "barrier") else None
            rows.append((ins, nanoseconds(cycle.t1) - nanoseconds(cycle.t0), need, cond, pos))
            if ins.type == "reset":
                i, = ions
                returned[epochs[i][turn[i]], u] = None
                turn[i] += 1
        waiting[u] = rows

    left = dict(shares)
    while left or any(at[u] < len(waiting[u]) for u in waiting):
        moved = False
        blocked = set()
        for e, s in list(left.items()):
            keys = [("channel", channel[frozenset((s.src, s.dst))])]
            for u, slot in ((s.src, ports[e][0]), (s.dst, ports[e][1])):
                keys += [("lane", u, factory_lane(machine, u, slot)), ("port", u, slot)]
            if any(k in blocked or free.get(k, 0) is None for k in keys):
                blocked.update(keys)               # an earlier pair goes first
                continue
            t = max(free.get(k, 0) for k in keys)
            end = t + sum(a["durationNs"] for a in attempts[e])
            started[e], delivered[e] = t, end
            pairs.append(dict(job=e, owners=[str(s.src), str(s.dst)], slots=list(ports[e]), start=t, end=end,
                              attempts=attempts[e]))
            for k in keys:
                free[k] = None if k[0] == "port" else end   # a port is free again after the reset
            del left[e]
            moved = True
        for u, rows in waiting.items():
            while at[u] < len(rows):
                ins, ns, need, cond, pos = rows[at[u]]
                if cond and cond[1] == "sign":
                    need = need | {cond[0]}        # the heralding light says it with the pair itself
                if not need <= delivered.keys() or (cond and cond not in known):
                    break
                t = max([clock[u], *(delivered[e] for e in need), known.get(cond) or 0])
                times[str(u)][str(ins.id)] = [t, t + ns, ins.type]
                clock[u] = t + ns
                at[u] += 1
                moved = True
                if ins.type == "measure":
                    bit = net.units[u][pos].bit
                    peer = next(o.peer for o in net.units[u] if o.kind == "send" and o.bit == bit)
                    known[bit] = clock[u] + flight_ns
                    messages.append([clock[u], known[bit], str(u), str(peer), f"e{bit[0]}.{bit[1]}"])
                elif ins.type == "reset":
                    e, = need
                    free["port", u, ports[e][0 if shares[e].src == u else 1]] = clock[u]
        if not moved:
            raise ValueError("the units wait for each other: the ports are too few for this order")

    for u, (unit, prog, _, got) in compiled.items():
        doc = blank_root(prog.to_json())
        for ins in doc["instructions"]:
            pos = lines.get((u, ins["id"]))
            cond = net.units[u][pos].cond if pos is not None and ins["type"] == "gate" else None
            if cond and not bits[cond]:
                # the guard is 0: the slot passes and no pulse is applied
                for k in ("gate", "arity", "params", "ions", "pairs", "sites", "mode"):
                    ins.pop(k, None)
                ins["type"] = "barrier"
                ins["meta"] = dict(ins["meta"], note=f"not applied: e{cond[0]}.{cond[1]} is 0", skipped=True)
        programs[str(u)] = doc
    segment = dict(programs=programs, times=times, pairs=pairs, messages=messages,
                   sources={str(u): dict(source=unit.qasm, certificate=got["certificate"])
                            for u, (unit, _, _, got) in compiled.items()})
    bundle = dict(modules=machine_modules(machine), segments=[segment], links=machine_links(machine))
    return Played(bundle, bits, attempts, ports, max(clock.values(), default=0), lines)
