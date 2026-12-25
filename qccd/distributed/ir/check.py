"""Hold each program of the pipeline against the one above it.

`check_machine`  the distributed circuit against the machine it was written for
`check_dqc`  the distributed circuit against the source circuit
`run_net`    plays the unit programs against each other: every unit and link does its next
             statement when what it waits for is there
`check_net`  the unit programs against the distributed circuit

Every answer is a list of `{ok, claim, how, line}`; `line` is where a program first goes wrong.
The conditions are among those of `accept` in `lean/Check.lean`, which gives the verdict that counts;
this file says where and why, and runs in the reader's browser.
"""
from __future__ import annotations

import re
from collections import namedtuple
from dataclasses import dataclass

from .program import KINDS, Close, Dqc, Event, Gate, Net, Operand, ProgramError, Relay, Share, lower, show_op, split

__all__ = ["Source", "Programs", "read_qasm", "plain", "check_machine", "check_dqc", "check_net", "run_net", "passes", "event_wires"]

Source = namedtuple("Source", "name params args line")       # one gate of the source circuit


@dataclass(kw_only=True)
class Programs:
    """The texts of one case, and what they say."""
    text: str                            # the source circuit
    source: list[Source]
    p: Dqc                               # as read back from `dqc`, so its statements have lines
    dqc: str
    net: Net                             # as read back from `units`, each statement with its event
    units: str
    ham: str | None = None               # the Hamiltonian the circuit simulates


def read_qasm(text: str) -> tuple[int, list[Source]]:
    """The gates of an OpenQASM 2 circuit on one register, without measurements.  A `swap` is
    three `cx`."""
    n, gates, reg = 0, [], None
    for line, raw in enumerate(text.replace("\r\n", "\n").split("\n"), start=1):
        for s in raw.split("//")[0].split(";"):
            s = s.strip()
            if not s or s.startswith(("OPENQASM", "include", "creg", "barrier")):
                continue
            if m := re.match(r"qreg (\w+)\[(\d+)\]$", s):
                if reg:
                    raise ProgramError(line, "one qreg, please")
                reg, n = m[1], int(m[2])
                continue
            m = re.match(r"([a-z][a-z0-9]*)\s*(?:\((.*)\))?\s+(.*)$", s)
            if not m or (m[1] not in KINDS and m[1] != "swap"):
                raise ProgramError(line, f"`{s}` is not a gate this compiler distributes")
            args = []
            for a in m[3].split(","):
                k = re.match(rf"\s*{reg}\[(\d+)\]\s*$", a) if reg else None
                if not k or int(k[1]) >= n:
                    raise ProgramError(line, f"`{a.strip()}` is not a qubit of this circuit")
                args.append(int(k[1]))
            if len(args) != (2 if m[1] == "swap" else KINDS[m[1]][0]) or len(set(args)) != len(args):
                raise ProgramError(line, f"`{m[1]}` with operands {m[3]}")
            if m[1] == "swap":
                a, b = args
                gates += [Source("cx", "", p, line) for p in ((a, b), (b, a), (a, b))]
            else:
                gates.append(Source(m[1], (m[2] or "").replace(" ", ""), tuple(args), line))
    return n, gates


def plain(source: list[Source]) -> list[Source]:
    """`cz` as `h`, `cx`, `h`: how the runs compiled before these programs existed performed it."""
    out = []
    for g in source:
        if g.name == "cz":
            a, b = g.args
            out += [g._replace(name=n, args=w) for n, w in (("h", (b,)), ("cx", (a, b)), ("h", (b,)))]
        else:
            out.append(g)
    return out


def _result(ok, claim, how="", line=None):
    return dict(ok=bool(ok), claim=claim, how=how, line=line)


def _apart(a: tuple, b: tuple) -> bool:
    """Two gates (name, params, qubits) may change places when they share no qubit.  Gates on one qubit
    keep the order the circuit gives them, whether they commute or not."""
    return not set(a[2]) & set(b[2])


def _match(ran, want, free):
    """Rearrange `ran` into `want`, exchanging neighbours only where `free` allows it.  Returns
    None, or the position in `ran` where that first fails and the element expected there."""
    left = list(range(len(ran)))
    for w in want:
        for k, i in enumerate(left):
            if ran[i] == w:
                del left[k]
                break
            if not free(ran[i], w):
                return i, w
        else:
            return None, w
    return (left[0], None) if left else None


# ---------------------------------------------------------------- the distributed circuit

def _wanted(p: Dqc, source: list[Source]):
    """The source's gates, with the four gates of a relayed `cx` in its place."""
    relays = [s for s in p.body if isinstance(s, Relay)]
    out = []
    for g in source:
        via = next((r for r in relays if g.name == "cx" and g.args == (r.a, r.c)), None)
        if via:
            relays.remove(via)
            a, c, b = via.a, via.c, via.b
            out += [(("cx", "", pair), g) for pair in ((a, b), (b, c), (a, b), (b, c))]
        else:
            out.append(((g.name, g.params, g.args), g))
    return out, relays


def check_machine(p: Dqc, machine: dict) -> list[dict]:
    """`machine`: units (floorplan names), ports (how many each can use at once), links
    [(a, b, channel)] and, when it is known, capacity.  They are given; a distributed circuit may only use what is there."""
    links = {(min(a, b), max(a, b), c) for a, b, c in machine["links"]}
    ours = {(min(a, b), max(a, b), c) for a, b, c in p.links}
    cap = machine.get("capacity")
    over = [u for u in range(len(p.units)) if cap and u < len(cap) and p.homes.count(u) > cap[u]]
    why = (f"the machine's units are {', '.join(machine['units'])}" if p.units != list(machine["units"]) else
           "the machine has no such link: " + ", ".join(f"M{a} -- M{b} channel {c}" for a, b, c in sorted(ours - links))
           if ours - links else
           f"M{over[0]} has room for {cap[over[0]]} qubits" if over else "")
    out = [_result(not why, "Its units and links are this machine's", why or
                   f"{len(p.units)} units, {len(links)} link{'s' * (len(links) != 1)}, all given")]
    if why:
        return out
    ports, held, peak, open_ = machine["ports"], [0] * len(p.units), [0] * len(p.units), {}
    for s in p.body:
        if isinstance(s, Share):
            for u in (s.src, s.dst):
                held[u] += 1
                peak[u] = max(peak[u], held[u])
                if held[u] > ports[u]:
                    return [*out, _result(False, "Every half of a pair finds a free loading port", f"M{u} can use {ports[u]} "
                                          f"port{'s' * (ports[u] != 1)} at once, all taken: close a copy first", s.line)]
            held[s.src] -= 1                 # read at once, so its port is free again
            open_[s.pair] = s.dst
        elif isinstance(s, Close) and s.pair in open_:
            held[open_.pop(s.pair)] -= 1
    return [*out, _result(True, "Every half of a pair finds a free loading port", "at most " + ", ".join(
        f"{k} of {n} in M{u}" for u, (k, n) in enumerate(zip(peak, ports, strict=True))))]


def check_dqc(p: Dqc, source: list[Source]) -> list[dict]:
    links = {frozenset((a, b)) for a, b, _ in p.links}
    checks, bad = [], None

    open_, used = {}, set()                 # pair -> (qubit, unit)
    for s in p.body:
        if isinstance(s, Gate):
            _, t = split(s.name, s.args)
            for a in s.args:
                if a.pair is None and p.homes[a.qubit] != s.unit:
                    bad = (s.line, f"{a} lives in M{p.homes[a.qubit]}, not in M{s.unit}: share it first")
                elif a.pair is not None and open_.get(a.pair) != (a.qubit, s.unit):
                    bad = (s.line, f"no open copy of q[{a.qubit}] in M{s.unit} from pair e{a.pair}")
            if t is not None and t.pair is not None:
                bad = (s.line, f"`{s.name}` changes {t}: a copy can only be read")
            elif t is not None and any(q == t.qubit for q, _ in open_.values()):
                bad = (s.line, f"`{s.name}` changes {t} while a copy of it is open")
        elif isinstance(s, Share):
            if s.of.pair is None and p.homes[s.qubit] != s.src:
                bad = (s.line, f"{s.of} lives in M{p.homes[s.qubit]}, so M{s.src} cannot share it")
            elif s.of.pair is not None and open_.get(s.of.pair) != (s.qubit, s.src):
                bad = (s.line, f"no open copy {s.of} in M{s.src}")
            elif frozenset((s.src, s.dst)) not in links:
                bad = (s.line, f"no link between M{s.src} and M{s.dst}")
            open_[s.pair] = (s.qubit, s.dst)
            used.add(s.pair)
        elif isinstance(s, Close):
            if s.pair not in open_:
                bad = (s.line, f"pair e{s.pair} has no open copy")
            open_.pop(s.pair, None)
        if bad:
            break
    if not bad and open_:
        bad = (None, "never closed: " + ", ".join(f"e{e}" for e in open_))
    checks.append(_result(not bad, "Every gate has its operands in its own unit, as qubits or as open copies",
                          bad[1] if bad else f"{len(used)} pair{'s' * (len(used) != 1)}, each opened once and closed once", bad and bad[0]))

    ran = [(s.name, s.params, tuple(a.qubit for a in s.args)) for s in p.gates]
    want, spare = _wanted(p, source)
    miss = _match(ran, [w for w, _ in want], _apart)
    if miss is None and not spare:
        order = "in the same order" if ran == [w for w, _ in want] else "every qubit's in the same order"
        checks.append(_result(True, "Its gates are the source circuit's gates", f"{len(source)} gates, {order}"))
    else:
        at, w = miss or (None, None)
        show = lambda g: f"{g[0]}{f'({g[1]})' if g[1] else ''} {', '.join(f'q[{q}]' for q in g[2])}"  # noqa: E731
        why = (f"a relay on line {spare[0].line} that no gate of the source needs" if miss is None else
               f"the source has no `{show(ran[at])}` here" if w is None else
               f"`{show(w)}` of the source is missing" if at is None else
               f"the source has `{show(w)}` before `{show(ran[at])}`, and they share a qubit")
        line = p.gates[at].line if at is not None else spare[0].line if miss is None else None
        checks.append(_result(False, "Its gates are the source circuit's gates", why, line))
    return checks


# ---------------------------------------------------------------- the unit programs

def event_wires(e: Event, shares) -> tuple[set, set]:
    """The ions an event changes, and those it only reads (as in `Ev.sets`, `Ev.reads`)."""
    wire = lambda o: ("q", o.qubit) if o.pair is None else ("b", o.pair)  # noqa: E731
    a, b = ("a", e.pair), ("b", e.pair)
    if e.op == "gate":
        zs, t = split(e.label.split("(")[0], e.args)
        return ({wire(t)} if t is not None else set()), set(map(wire, zs))
    return {"fail": (set(), set()), "pair": ({a, b}, {a}), "sign": (set(), {a}), "readA": ({a}, set()),
            "copy": ({a}, {wire(e.args[0])} if e.args else set()), "fixZ": (set(), {("q", e.qubit)}),
            "flip": ({b}, set()), "fixX": ({b}, set()), "turn": ({b}, set()), "readB": ({b}, set())}[e.op]


def passes(a: Event, b: Event, shares) -> bool:
    """May two neighbouring events change places?  Yes when each only reads the ions they share; two gates
    of the circuit only when they share none, so every ion keeps the order of its gates."""
    (sa, ra), (sb, rb) = event_wires(a, shares), event_wires(b, shares)
    if a.op == b.op == "gate":
        return not (sa | ra) & (sb | rb)
    return not sa & (sb | rb) and not sb & ra


def _event(o, u: int, shares) -> Event:
    """What a unit's gate or readout is, in the lowered circuit's terms."""
    name, half = o.label.split("(")[0], [int(a[1:]) for a in o.args if a[0] == "e"]
    e = half[-1] if half else None
    if e is not None and (e not in shares or u not in (shares[e].src, shares[e].dst)):
        raise ProgramError(o.line, f"e{e} has no half in M{u}")
    if o.kind == "measure":
        side = "a" if u == shares[o.pair].src else "b"
        if o.bit != (o.pair, side):
            raise ProgramError(o.line, f"M{u} reads its half of e{o.pair} into e{o.pair}.{side}")
        return Event("readA" if side == "a" else "readB", u, o.pair)
    if o.cond:
        e, bit = o.cond
        if (bit, name, o.args) == ("sign", "z", (f"e{e}",)):
            return Event("sign", u, e)
        if (bit, name, o.args) == ("a", "x", (f"e{e}",)):
            return Event("fixX", u, e)
        if (bit, name) == ("b", "z") and o.args[0][0] == "q":
            return Event("fixZ", u, e, int(o.args[0][1:]))
        raise ProgramError(o.line, f"`{show_op(o)}` is not one of the three corrections")
    if e is not None and u == shares[e].src and name == "cx" and o.args[1] == f"e{e}":
        c = o.args[0]
        got = Operand(int(c[1:])) if c[0] == "q" else Operand(shares[int(c[1:])].qubit, int(c[1:]))
        return Event("copy", u, e, got.qubit, args=(got,))
    if name in ("x", "h") and o.args[0][0] == "e":
        return Event("flip" if name == "x" else "turn", u, e)
    return Event("gate", u, label=o.label, args=tuple(
        Operand(int(a[1:])) if a[0] == "q" else Operand(shares[int(a[1:])].qubit, int(a[1:])) for a in o.args))


def run_net(n: Net, p: Dqc, fails: dict[int, int] | None = None):
    """Play every program to its end.  Returns (events, the statement behind each event).

    A unit waits at `receive` for the delivery and at `await` for the message; nothing else
    makes it wait.  Which unit goes first when several can is therefore without effect."""
    shares, fails = p.shares, fails or {}
    programs = {**{("link", *k): v for k, v in n.links.items()}, **{("unit", u): v for u, v in n.units.items()}}
    at = dict.fromkeys(programs, 0)
    arrived, sent, taken, clean, events, whose = {}, {}, {}, {}, [], []

    def step(key, o) -> bool:
        u = key[1]
        if o.kind == "try":
            s = shares.get(o.pair)
            if s is None or {s.src, s.dst} != set(key[1:]):
                raise ProgramError(o.line, f"e{o.pair} is not a pair of this link")
            for op in ["fail"] * fails.get(o.pair, 0):
                events.append(Event(op, s.src, o.pair, other=s.dst))
                whose.append(o)
            events.append(Event("pair", s.src, o.pair, other=s.dst))
            whose.append(o)
        elif o.kind == "deliver":
            arrived[o.pair] = set(key[1:])
        elif o.kind == "receive":
            if u not in arrived.get(o.pair, ()):
                return False
            arrived[o.pair].discard(u)
            clean[u, o.pair] = "held"
        elif o.kind == "send":
            if taken.get(o.bit) != u:
                raise ProgramError(o.line, f"M{u} has not read e{o.bit[0]}.{o.bit[1]}")
            sent[o.bit, o.peer] = u
        elif o.kind == "await":
            if (o.bit, u) not in sent:
                return False
            if sent[o.bit, u] != o.peer:
                raise ProgramError(o.line, f"e{o.bit[0]}.{o.bit[1]} comes from M{sent[o.bit, u]}, not from M{o.peer}")
            taken[o.bit, u] = True
        elif o.kind == "reset":
            if clean.get((u, o.pair)) != "read":
                raise ProgramError(o.line, f"e{o.pair} is reset before M{u} has read it")
            clean[u, o.pair] = "reset"
        else:
            for a in o.args if o.kind == "gate" else (f"e{o.pair}",):
                if a[0] == "e" and clean.get((u, int(a[1:]))) != "held":
                    raise ProgramError(o.line, f"M{u} does not hold {a} here")
                if a[0] == "q" and p.homes[int(a[1:])] != u:
                    raise ProgramError(o.line, f"q[{a[1:]}] lives in M{p.homes[int(a[1:])]}, not in M{u}")
            if o.cond and o.cond[1] != "sign" and (o.cond, u) not in taken and taken.get(o.cond) != u:
                raise ProgramError(o.line, f"M{u} does not know e{o.cond[0]}.{o.cond[1]} here")
            events.append(_event(o, u, shares))
            whose.append(o)
            if o.kind == "measure":
                taken[o.bit] = u
                clean[u, o.pair] = "read"
        return True

    moved = True
    while moved:
        moved = False
        for key, ops in programs.items():
            while at[key] < len(ops) and step(key, ops[at[key]]):
                at[key] += 1
                moved = True
    stuck = [(key, ops[at[key]]) for key, ops in programs.items() if at[key] < len(ops)]
    if stuck:
        raise ProgramError(stuck[0][1].line, "the units wait for each other: " + "; ".join(
            f"M{key[1]} at `{show_op(o)}`" for key, o in stuck))
    left = [f"M{u}'s half of e{e}" for (u, e), s in clean.items() if s != "reset"]
    if left:
        raise ProgramError(0, "never read and reset: " + ", ".join(left))
    return events, whose


def check_net(n: Net, p: Dqc) -> list[dict]:
    try:
        events, whose = run_net(n, p)
    except ProgramError as e:
        return [_result(False, "The units and links run to the end", e.reason, e.line or None)]
    checks = [_result(True, "The units and links run to the end",
                      "no unit waits for something that never comes, and every ion is read and reset")]
    want = [e for e, _ in lower(p)]
    miss = _match(events, want, lambda a, b: passes(a, b, p.shares))
    how, line = f"{len(events)} steps; whatever the order in which the units run", None
    if miss:
        at, w = miss
        how = (f"the distributed circuit does not ask for `{events[at]}`" if w is None else
               f"`{w}` is missing" if at is None else f"`{w}` must come before `{events[at]}`")
        line = whose[at].line if at is not None else None
    checks.append(_result(not miss, "Together they do the distributed circuit", how, line))
    return checks
