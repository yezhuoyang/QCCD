"""One distributed programme with all of its layers, whoever compiled it.

`compile_case`  source circuit and machine -> a bundle that carries its programs (`bundle["ir"]`)
`open_case`     a bundle -> its `Case`: the texts of the layers, and which step of which unit
                every instruction of the hardware program belongs to

A bundle that was compiled before these layers existed carries the gates its run performed
(`segment["circuit"]`, written by `whole_machine.run_segment`).  Its distributed circuit is read
off them: each gate between units used one pair, so it is a `share`, the gate and a `close`.
"""
from __future__ import annotations

from dataclasses import dataclass

from .check import Programs, Source, plain, read_qasm
from .program import (Close, Dqc, Gate, Net, Operand, ProgramError, Relay, Share, make_net, parse_dqc, parse_net,
                      print_dqc, print_net)
from .readback import Hardware

__all__ = ["Case", "compile_case", "open_case", "recorded_circuit"]

QASM = {"S_DAG": "sdg", "T_DAG": "tdg", "I": "id"}


@dataclass(kw_only=True)
class Case(Programs):
    hw: Hardware
    machine: dict                        # its units, ports and links (`check.check_machine`)
    attempts: dict[int, list[dict]]
    compiled: bool                       # False: read off a run compiled one pair to a gate
    units_named: dict[str, int]          # the name a recorded run gives a unit -> its number


def compile_case(name: str, text: str, machine: dict, *, homes=None, seed: int = 1, dqc: str | None = None) -> dict:
    """The bundle of a circuit compiled for a machine whose units, links and factories are fixed.
    `text` is an OpenQASM circuit, or a Hamiltonian to simulate (`hamiltonian.py`).  `dqc` is a
    distributed circuit written by hand: it is checked and used in the place of the compiler's."""
    from . import hamiltonian, native
    from .check import check_dqc, check_machine
    from .distribute import NoRoom, distribute, place

    ham = None if "OPENQASM" in text else text
    if ham:
        text = hamiltonian.circuit(ham)
    width, source = read_qasm(text)

    def distributed(view) -> Dqc:
        if dqc is None:
            return distribute(source, view, homes or view.get("homes") or place(source, width, view))
        p = parse_dqc(dqc)
        for row in check_machine(p, view) + check_dqc(p, source):
            if not row["ok"]:
                raise ProgramError(row["line"] or 0, f"{row['claim']}: no, {row['how']}")
        return p

    usable = native.usable_ports(machine)
    try:
        view = native.machine_view(name, machine, usable)
        p = distributed(view)
    except (NoRoom, ProgramError):
        # a port behind another one still serves a circuit that empties the inner one first
        usable = native.installed_ports(machine)
        view = native.machine_view(name, machine, usable)
        p = distributed(view)
    ports = native.assign_ports(p, machine, usable)
    net = make_net(p, _port_names(p, machine, ports))
    played = native.play(p, net, machine, native.compile_units(p, net, machine, ports), ports, seed)
    steps = {}
    for (u, i), k in played.lines.items():
        steps.setdefault(str(u), {})[str(i)] = k
    bundle = played.bundle
    bundle["ir"] = dict(source=text, dqc=print_dqc(p), net=print_net(net), steps=steps,
                        ports={str(e): list(v) for e, v in ports.items()},
                        bits=[[e, k, v] for (e, k), v in sorted(played.bits.items())], ends=played.ends)
    bundle["ir"].update(capacity=view["capacity"], usable=view["ports"])
    if ham:
        bundle["ir"]["ham"] = ham
    return bundle


def _port_names(p: Dqc, machine: dict, ports) -> dict[int, tuple[str, str]]:
    from ..endpoints import layouts

    sites = [x.ports for x in layouts(machine)]
    return {s.pair: (f"M{s.src}.{sites[s.src][ports[s.pair][0]]}", f"M{s.dst}.{sites[s.dst][ports[s.pair][1]]}")
            for s in p.shares.values()}


# ---------------------------------------------------------------- runs compiled before

def recorded_circuit(run: dict) -> dict:
    """What a run did, gate by gate in the order of its schedule, for `whole_machine.run_segment`."""
    route = run.get("routing", {})
    jobs = sorted(enumerate(run["jobs"]), key=lambda x: x[1]["startNs"])
    return dict(source=route.get("source", run["source"]), spans=route.get("cxSpans"),
                homes=run["machine"]["homes"],
                jobs=[[i, j["gate"]["name"], j["gate"]["wires"], j["prep"] and j["prep"]["slots"],
                       [int(j["negative"]), int(j["m1"]), int(j["m2"])]] for i, j in jobs])


def _relays(source: list[Source], spans, homes, jobs):
    """The `relay` statement that goes before each run of four `cx`: {position in circuit order}."""
    order = {}
    k, spans = 0, iter(spans)
    by_index = {i: wires for i, _, wires, *_ in jobs}
    for g in source:
        n = next(spans) if g.name == "cx" else 1
        if n == 4:
            (a, b), (b2, c) = by_index[k], by_index[k + 1]
            if (a, c) != tuple(g.args) or b != b2:
                raise ValueError(f"line {g.line}: the four gates of this run are not a relay")
            order[k] = Relay(a, c, b)
        elif n != 1:
            return None                      # more than one unit in between: show the routed circuit
        k += n
    return order


def _recorded(bundle: dict):
    """The programs of a bundle that carries only its runs' gates."""
    modules, segments = bundle["modules"], bundle["segments"]
    index = {m["name"]: u for u, m in enumerate(modules)}
    first = segments[0]["circuit"]
    homes = first["homes"]
    links = [(index[a], index[b], c) for a, b, c in bundle["links"]]
    p = Dqc(bundle.get("name", "machine"), [m["arch"]["name"] for m in modules], list(homes), links)
    source, bits, ports, pair_of, spans = [], {}, {}, {}, []
    for number, seg in enumerate(segments):
        c = seg["circuit"]
        _, gates = read_qasm(c["source"])
        gates = plain(gates)
        relays = _relays(gates, c["spans"], homes, c["jobs"]) if c["spans"] else {}
        if relays is None:
            gates = [Source(QASM.get(n, n.lower()), "", tuple(w), 0) for _, n, w, *_ in sorted(c["jobs"])]
            relays = {}
        spans.append((number, len(p.body)))
        source.append((c["source"], gates))
        shift = min((x["job"] for x in seg["pairs"]), default=0) - min(
            (i for i, *_, slots, _ in c["jobs"] if slots), default=0)
        for i, name, wires, slots, (neg, m1, m2) in c["jobs"]:
            if i in relays:
                p.body.append(relays[i])
            label = QASM.get(name, name.lower())
            if slots is None:
                p.body.append(Gate(homes[wires[0]], label, "", tuple(map(Operand, wires))))
                continue
            e, (q, t) = len(ports), wires
            ports[e] = tuple(slots)
            pair_of[i + shift] = e
            bits.update({(e, "sign"): neg, (e, "a"): m1, (e, "b"): m2})
            p.body += [Share(e, Operand(q), homes[q], homes[t]),
                       Gate(homes[t], label, "", (Operand(q, e), Operand(t))), Close(e)]
    return p, source, bits, ports, pair_of, spans


def open_case(bundle: dict, prog, ids: dict) -> Case:
    """`prog`, `ids`: the whole machine's program, and (segment, unit, native id) -> instruction."""
    modules = bundle["modules"]
    port_names = lambda ports, p: {  # noqa: E731
        s.pair: (f"M{s.src}.{modules[s.src]['ports'][ports[s.pair][0]]}",
                 f"M{s.dst}.{modules[s.dst]['ports'][ports[s.pair][1]]}") for s in p.shares.values()}
    if "ir" in bundle:
        ir = bundle["ir"]
        p = parse_dqc(ir["dqc"])
        ports = {int(e): tuple(v) for e, v in ir["ports"].items()}
        bits = {(e, k): v for e, k, v in ir["bits"]}
        step = {ids[0, int(u), int(i)]: (int(u), k) for u, row in ir["steps"].items() for i, k in row.items()}
        text, source, pair_of = ir["source"], read_qasm(ir["source"])[1], {e: e for e in ports}
        made, compiled = make_net(p, port_names(ports, p)), True
        units = ir["net"]
        if units != print_net(made):
            raise ValueError("the unit programs differ from the distributed circuit's")
    else:
        p, parts, bits, ports, pair_of, spans = _recorded(bundle)
        text, source = _join(parts)
        made, compiled = make_net(p, port_names(ports, p)), False
        step = _match_steps(bundle, p, made, bits, ids, spans)
        dqc_text = print_dqc(p)
        p, units = parse_dqc(dqc_text), print_net(made)
    if compiled:
        dqc_text = ir["dqc"]
    attempts = {pair_of[x["job"]]: x["attempts"] for s in bundle["segments"] for x in s["pairs"]}
    hw = Hardware(prog, step, ports, pair_of, bits)
    named = {m["name"]: u for u, m in enumerate(modules)}
    machine = dict(units=[m["arch"]["name"] for m in modules], ports=[len(m["ports"]) for m in modules],
                   links=[(named[a], named[b], c) for a, b, c in bundle["links"]])
    if compiled:
        machine.update(capacity=ir["capacity"], ports=ir["usable"])
    return Case(text=text, source=source, p=p, dqc=dqc_text, net=parse_net(units), made=made, units=units, hw=hw,
                machine=machine, attempts=attempts, compiled=compiled, units_named=named,
                ham=ir.get("ham") if compiled else None)


def _join(parts):
    """One listing of the circuits that ran one after another."""
    if len(parts) == 1:
        text, gates = parts[0]
        return text, gates
    lines, gates = [], []
    for n, (text, block) in enumerate(parts, start=1):
        rows = text.rstrip("\n").split("\n")
        head = [r for r in rows if r.strip().startswith(("OPENQASM", "include", "qreg", "creg"))]
        if n == 1:
            lines += head
        lines.append(f"// block {n}")
        at = {}
        for k, r in enumerate(rows, start=1):
            if r not in head:
                lines.append(r)
                at[k] = len(lines)
        gates += [g._replace(line=at.get(g.line, 0)) for g in block]
    return "\n".join(lines) + "\n", gates


def _match_steps(bundle, p: Dqc, net: Net, bits, ids, spans) -> dict[int, tuple[int, int]]:
    """Which step of its unit each instruction of a recorded run performs.  The units' circuits
    were written gate by gate in this order, without the corrections whose bit was 0, so the
    n-th operation of a unit's circuit is the n-th step that did something."""
    from .program import lower

    stmt = [i for _, i in lower(p)]
    ends = [a for _, a in spans[1:]] + [len(p.body)]
    todo = {}
    for u, ops in net.units.items():
        for k, o in enumerate(ops):
            if o.kind in ("measure", "reset") or (o.kind == "gate" and (o.cond is None or bits[o.cond])):
                block = next(b for b, end in enumerate(ends) if stmt[o.event] < end)
                todo.setdefault((block, u), []).append(k)
    out = {}
    for b, seg in enumerate(bundle["segments"]):
        for u, mod in enumerate(bundle["modules"]):
            if mod["name"] not in seg["programs"]:
                continue
            want = todo.get((b, u), [])
            count = len(seg["sources"][mod["name"]]["certificate"]["circuit_ops"])
            while len(want) > count and b == len(spans) - 1 and net.units[u][want[-1]].kind == "reset":
                want = want[:-1]                 # the run ended before it reset the last ion
            if count != len(want):
                raise ValueError(f"M{u}: its circuit has {count} operations and its program {len(want)} steps")
            for ins in seg["programs"][mod["name"]]["instructions"]:
                op = (ins.get("meta") or {}).get("op") or []
                if op and ins["type"] != "init":
                    out[ids[b, u, ins["id"]]] = (u, want[op[0]])
    return out

