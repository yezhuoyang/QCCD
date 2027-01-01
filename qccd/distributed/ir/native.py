"""Compile each unit's program to shuttling and pulses, and play all of them on one clock.

Every unit is compiled by itself, by QCCDCert, from its own program: a data qubit is an ion that
starts in the unit, a pair is an ion that starts at a loading port and is replaced after each
reset, and a condition is a classical bit, so one compiled program serves every herald and
every readout.  The clock then runs the units, the factories and the messages against each other:

* a unit does its instructions one after another;
* a gate, readout or reset waits for every `receive` and `await` that its unit's program has before it;
  only moves go on meanwhile, and not those of an ion that is still to come;
* a pair is tried for when its optical channel, its two factory lanes and its two ports are free,
  in the order of the plan's queue (`schedule.py`), and as often as the detectors say no.

The result is the bundle `qccd.distributed.whole_machine` draws.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from itertools import combinations
from pathlib import Path
from tempfile import TemporaryDirectory, gettempdir
from threading import get_ident

from ..circuit import factory_draws, factory_lane
from ..endpoints import layouts
from ..handoff import DEFAULT_FLIGHT_NS, nanoseconds
from ...ir.provenance import blank_root
from . import route
from .program import Dqc, Net, Op, ProgramError

__all__ = ["machine_view", "installed_ports", "usable_ports", "unit_qasm", "compile_units", "play", "Blocked", "Played"]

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
    """A machine file as `distribute` and `schedule` read it, with the loading ports that may be used."""
    floor = layouts(machine)
    return dict(name=name, units=[x.arch.name for x in floor], ports=list(map(len, usable)), slots=usable,
                names=[list(x.ports) for x in floor], capacity=list(machine["capacity"]),
                lanes=[[factory_lane(machine, u, s) for s in range(k)] for u, k in enumerate(machine["slots"])],
                links=[(x["a"], x["b"], x["channel"]) for x in machine["links"]],
                **({"homes": machine["homes"]} if "homes" in machine else {}))


class Blocked(ProgramError):
    """No moves inside unit `unit` do its program: an ion that waits at a port stands in another one's way."""

    def __init__(self, unit: int, message: str):
        super().__init__(0, f"M{unit} {message}")
        self.unit = unit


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


def _content(unit: Unit, layout) -> tuple[str, str]:
    """What QCCDCert is given for a unit, with its conditions numbered in the place of the pairs' names,
    and a key for it: units that do the same are compiled once."""
    names: dict[str, str] = {}
    qasm = re.sub(r"\be\d+_(sign|a|b)\b", lambda m: names.setdefault(m[0], f"c{len(names)}"), unit.qasm)
    what = [qasm, layout.arch.to_json(), len(unit.residents), [layout.ports[s] for s in unit.slots], layout.unreserved_seats,
            hashlib.sha256(Path(route.__file__).read_bytes()).hexdigest()]
    return qasm, hashlib.sha256(json.dumps(what, sort_keys=True).encode()).hexdigest()


def _compile(unit: Unit, layout, text: str, key: str) -> dict:
    """QCCDCert on one unit, kept by content in a cache folder: {target, certificate}."""
    from ...cert.driver import SPREAD
    from ...cert.toolchain import find
    from ...cost import corrected_model
    from ..endpoint_routing import compile_endpoint

    n = len(unit.residents)
    trips = {n + i: (layout.ports[s], layout.storage, layout.gate) for i, s in enumerate(unit.slots)}
    kept = Path(gettempdir()) / "qccd-units" / f"{key}.json"
    if kept.is_file():
        return json.loads(kept.read_text(encoding="utf-8"))
    with TemporaryDirectory() as folder:
        qasm = Path(folder) / "unit.qasm"
        qasm.write_text(text, encoding="utf-8")
        tc = find()
        plan = _route(unit, layout, qasm, tc)
        start = plan.pop("sites")
        got = compile_endpoint(layout.arch, corrected_model(), qasm, Path(folder), tc=tc, initial_sites=start,
                               extra_rules=[SPREAD], round_trips=trips, resident_sites=layout.resident_sites,
                               feedback_plan=plan)
        guarded = [k for k, i in enumerate(got.compilation.execution["instructions"])
                   if i.get("pulse", {}).get("guarded")]
        out = dict(target=got.tsir, certificate=got.certificate, guarded=guarded,
                   compiler=got.compilation.fingerprint)
    kept.parent.mkdir(exist_ok=True)
    part = kept.with_suffix(f".{os.getpid()}-{get_ident()}")
    part.write_text(json.dumps(out), encoding="utf-8")
    os.replace(part, kept)                         # another process reads the whole file or none
    return out


def compile_units(p: Dqc, net: Net, machine: dict, ports, at_once: int = 4):
    """{unit: (Unit, cooled program, QCCDCert's answer)} for every unit that has something to do.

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
    given = {u: _content(unit, hardware[u]) for u, unit in units.items()}
    first = {key: u for u, (_, key) in reversed(given.items())}         # the unit that stands for its equals

    def compiled(u):
        try:
            got = _compile(units[u], hardware[u], *given[u])
        except route.NoPlan as e:
            unit, n = units[u], len(units[u].residents)
            ions = [f"q[{unit.residents[i]}]" if i < n else f"the ion at port {hardware[u].ports[unit.slots[i - n]]}"
                    for i in getattr(e, "ions", ())]
            raise Blocked(u, f"({hardware[u].arch.name}): "
                          + (f"no moves bring {' and '.join(ions)} together" if ions else str(e))) from e
        before = TSIR.from_json(got["target"])
        after, _, _ = chain_order.explicit(before, None, hardware[u].arch, model=corrected_model())
        same, why = chain_order.check(before, after, hardware[u].arch, model=corrected_model())
        if not same:
            raise ValueError(f"M{u}: the swaps changed its program: {why[0]}")
        prog, _ = heat(after.to_json(), hardware[u].arch, corrected_model())
        report = verify(prog, hardware[u].arch, corrected_model(), check_metrics=False)
        if not report.ok():
            raise ValueError(f"M{u}: the compiled program breaks a hardware rule: {report.summary()['rules']}")
        return prog, got

    with ThreadPoolExecutor(at_once) as pool:
        got = dict(zip(first, pool.map(compiled, first.values())))
    return {u: (unit, *got[given[u][1]]) for u, unit in units.items()}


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


def play(p: Dqc, net: Net, machine: dict, compiled, ports, queue, seed: int = 1, *, bits=None,
         flight_ns: int = DEFAULT_FLIGHT_NS) -> Played:
    """Run the compiled units, the factories and the messages on one clock.  `queue`: the pairs in the
    order in which ports, lanes and channels serve them."""
    from ...cost import corrected_model
    from ...verify.replay import replay
    from ..whole_machine import machine_links, machine_modules, with_deliveries

    machine = dict(machine, homes=p.homes)
    modules = machine_modules(machine)
    priced = {}                                            # equal programs on equal units take equal times

    def durations(u, prog):
        key = id(prog), tuple(modules[u]["ports"]), tuple(modules[u]["lanes"])
        if key not in priced:
            cycles = replay(prog, with_deliveries(modules[u]), corrected_model(), check_rules=False).cycles
            priced[key] = [nanoseconds(c.t1) - nanoseconds(c.t0) for c in cycles]
        return priced[key]

    shares = p.shares
    attempts, drawn = draw(p, seed)
    bits = {**drawn, **(bits or {})}
    channel = {frozenset((a, b)): c for a, b, c in p.links}

    known = {}                                             # when a readout's bit is known where it is used
    delivered, returned, started = {}, {}, {}
    free = {}                                              # channel, lane or port -> free from
    clock = dict.fromkeys(compiled, 0)
    at = dict.fromkeys(compiled, 0)
    times = {str(u): {} for u in compiled}
    messages, lines, pairs, programs = [], {}, [], {}
    waiting = {}                                           # unit -> its instructions, with needs
    for u, (unit, prog, _) in compiled.items():
        epochs = {unit.ion(slot=s): [e for e in queue if (shares[e].src == u and ports[e][0] == s)
                                     or (shares[e].dst == u and ports[e][1] == s)] for s in unit.slots}
        turn, rows = dict.fromkeys(epochs, 0), []
        for ins, ns in zip(prog.instructions, durations(u, prog), strict=True):
            ions = {int(x[1:]) for x in [*ins.ions, *(q for pr in ins.pairs for q in pr),
                                         *(m.ion for m in ins.participants)]}
            need = {epochs[i][turn[i]] for i in ions & set(epochs)} if ins.type != "init" else set()
            op = ins.meta.get("op") or []
            pos = unit.ops[op[0]] if len(op) == 1 else None
            if pos is not None:
                lines[u, ins.id] = pos
            rows.append((ins, ns, need, pos))
            if ins.type == "reset":
                i, = ions
                returned[epochs[i][turn[i]], u] = None
                turn[i] += 1
        waiting[u] = rows

    left = {e: shares[e] for e in queue}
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
                ins, ns, need, pos = rows[at[u]]
                before = net.units[u][:pos] if ins.type in ("gate", "barrier", "measure", "reset") else []
                need = need | {o.pair for o in before if o.kind == "receive"}
                told = [o.bit for o in before if o.kind == "await"]
                if not need <= delivered.keys() or not known.keys() >= set(told):
                    break
                t = max([clock[u], *(delivered[e] for e in need), *(known[b] for b in told)])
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
                    e = net.units[u][pos].pair
                    free["port", u, ports[e][0 if shares[e].src == u else 1]] = clock[u]
        if not moved:
            raise ValueError("the units wait for each other: the ports are too few for this order")

    for u, (unit, prog, got) in compiled.items():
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
                            for u, (unit, _, got) in compiled.items()})
    bundle = dict(modules=modules, segments=[segment], links=machine_links(machine))
    return Played(bundle, bits, attempts, ports, max(clock.values(), default=0), lines)
