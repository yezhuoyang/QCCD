"""The distributed circuit (`.dqc`) and the unit programs (`.net`): text, statements, lowering.

THE DISTRIBUTED CIRCUIT is one listing for the whole machine.  Every gate says which unit runs
it, and a qubit another unit has to read is shared with that unit through one Bell pair:

    machine "two-units";
    unit M0 race8  holds q[0], q[1];
    unit M1 chain4 holds q[2], q[3];
    link M0 -- M1 channel 0;

    M0: h q[0];
    share e0: q[0] from M0 to M1;      // one Bell pair; M1 now reads q[0] as q[0]@e0
    M1: cx q[0]@e0, q[2];
    M1: cx q[0]@e0, q[3];              // the same pair serves every gate that only reads q[0]
    close e0;                          // the copy is erased, the pair is spent

While a qubit is shared, only gates that are diagonal on it may touch it (a control, a `z`, an
`rzz`).  A copy can be shared on: `share e1: q[0]@e0 from M1 to M2;` takes q[0] past a unit in the
middle.  `relay cx q[a], q[c] through q[b];` announces that the next four gates are one `cx`
between units without a link, by way of a data qubit in between.

THE UNIT PROGRAMS are what each unit does by itself: one program per unit, and one per link for
the factory between its two units.  Nothing in a unit's program names another unit's ion; what
it needs from outside it receives:

    link M0 -- M1 {
      try e0 until heralded;           // each attempt succeeds with probability p
      deliver e0 to M0.S2, M1.C3;
    }
    unit M0 {
      h q[0];
      receive e0;                      // its half of the pair
      if (e0.sign) z e0;               // the detectors said which Bell state it is
      cx q[0], e0;
      e0.a = measure e0;
      send e0.a to M1;
      reset e0;                        // its loading port is free for the next pair
      await e0.b from M1;
      if (e0.b) z q[0];
    }

`lower` turns the first into the second, and `make_net` hands every unit its own steps, in the
order the compiler planned for it (`schedule.py`).  `lean/Lower.lean` proves the first step right for
every herald, every readout and every number of failed attempts.  `lean/Machine.lean` takes the unit
programs as one concurrent machine, specified as Lamport specifies one, and `accept_sound` in
`lean/Check.lean` proves of every behaviour of it that it never gets stuck and ends in the
circuit's state.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace

__all__ = ["ProgramError", "Operand", "Gate", "Share", "Close", "Relay", "Dqc", "Event", "Op", "Net",
           "KINDS", "split", "parse_dqc", "print_dqc", "lower", "make_net", "name_steps", "parse_net", "port_names",
           "print_net"]


class ProgramError(ValueError):
    """A program that does not read or does not hold together: the line and the reason."""

    def __init__(self, line: int, reason: str):
        super().__init__(f"line {line}: {reason}" if line else reason)
        self.line, self.reason = line, reason


# ---------------------------------------------------------------- gates

#: name -> (operands, has a target).  Every operand but the target is only read: the gate is
#: diagonal on it, so a copy of the qubit serves as well as the qubit.
KINDS = {**{g: (1, False) for g in ("z", "s", "sdg", "t", "tdg", "rz", "p", "u1")},
         **{g: (1, True) for g in ("h", "x", "y", "sx", "sxdg", "rx", "ry", "u", "u2", "u3", "id")},
         **{g: (2, True) for g in ("cx", "cy", "ch", "crx", "cry", "cu3")},
         **{g: (2, False) for g in ("cz", "cp", "cu1", "crz", "rzz")},
         "ccx": (3, True)}


def split(name: str, args) -> tuple[tuple, object]:
    """The operands a gate only reads, and the one it changes (None for a diagonal gate)."""
    return (tuple(args[:-1]), args[-1]) if KINDS[name][1] else (tuple(args), None)


@dataclass(frozen=True)
class Operand:
    qubit: int
    pair: int | None = None        # the pair that carries the copy, or None for the qubit itself

    def __str__(self):
        return f"q[{self.qubit}]" + ("" if self.pair is None else f"@e{self.pair}")


@dataclass(frozen=True)
class Gate:
    unit: int
    name: str
    params: str
    args: tuple[Operand, ...]
    line: int = 0

    @property
    def label(self) -> str:
        return self.name + (f"({self.params})" if self.params else "")


@dataclass(frozen=True)
class Share:
    pair: int
    of: Operand                    # the qubit, or the copy of it at `src`, that is copied
    src: int
    dst: int
    line: int = 0

    @property
    def qubit(self) -> int:
        return self.of.qubit


@dataclass(frozen=True)
class Close:
    pair: int
    line: int = 0


@dataclass(frozen=True)
class Relay:
    """The next four gates are `cx a, c` through `b`."""
    a: int
    c: int
    b: int
    line: int = 0


@dataclass
class Dqc:
    machine: str
    units: list[str]                      # each unit's floorplan
    homes: list[int]                      # the unit that holds each qubit
    links: list[tuple[int, int, int]]     # unit, unit, optical channel
    body: list = field(default_factory=list)

    @property
    def shares(self) -> dict[int, Share]:
        return {s.pair: s for s in self.body if isinstance(s, Share)}

    @property
    def gates(self) -> list[Gate]:
        return [s for s in self.body if isinstance(s, Gate)]


# ---------------------------------------------------------------- text of the distributed circuit

_ARG = re.compile(r"q\[(\d+)\](?:@e(\d+))?$")
_NAME = r"[a-z][a-z0-9]*"


def _statements(text: str):
    """(line, statement) of a text whose statements end with `;` and stand on lines of their own."""
    for n, raw in enumerate(text.replace("\r\n", "\n").split("\n"), start=1):
        for part in raw.split("//")[0].split(";"):
            if part.strip():
                yield n, part.strip()


def _params(text: str) -> tuple[str, str, str]:
    """`rz(a*(b+c)) q[0]` -> ("rz", "a*(b+c)", "q[0]")."""
    m = re.match(_NAME, text)
    if not m:
        return "", "", text
    name, rest = m.group(), text[m.end():]
    if not rest.startswith("("):
        return name, "", rest.strip()
    depth = 0
    for i, c in enumerate(rest):
        depth += (c == "(") - (c == ")")
        if depth == 0:
            return name, rest[1:i].replace(" ", ""), rest[i + 1:].strip()
    return name, "", rest


def _operands(text: str, line: int) -> tuple[Operand, ...]:
    out = []
    for a in text.split(","):
        m = _ARG.match(a.strip())
        if not m:
            raise ProgramError(line, f"`{a.strip()}` is not a qubit (q[0]) or a copy (q[0]@e1)")
        out.append(Operand(int(m[1]), None if m[2] is None else int(m[2])))
    return tuple(out)


def _gate(unit: int, text: str, line: int) -> Gate:
    name, params, rest = _params(text)
    if name not in KINDS:
        raise ProgramError(line, f"`{name or text}` is not a gate")
    args = _operands(rest, line)
    if len(args) != KINDS[name][0]:
        raise ProgramError(line, f"`{name}` takes {KINDS[name][0]} operand(s), not {len(args)}")
    if len({a.qubit for a in args}) != len(args):
        raise ProgramError(line, f"`{name}` names one qubit twice")
    return Gate(unit, name, params, args, line)


def parse_dqc(text: str) -> Dqc:
    name, units, holds, links, body = "", {}, {}, [], []
    pairs = {}
    for line, s in _statements(text):
        if m := re.match(r'machine "([^"]*)"$', s):
            name = m[1]
        elif m := re.match(r"unit M(\d+) (\S+)(?: holds (.*))?$", s):
            u = int(m[1])
            if u != len(units):
                raise ProgramError(line, f"units are declared in order: expected M{len(units)}")
            units[u] = m[2]
            for q in _operands(m[3], line) if m[3] else ():
                if q.qubit in holds or q.pair is not None:
                    raise ProgramError(line, f"{q} is already placed")
                holds[q.qubit] = u
        elif m := re.match(r"link M(\d+) -- M(\d+) channel (\d+)$", s):
            links.append((int(m[1]), int(m[2]), int(m[3])))
        elif m := re.match(r"M(\d+): (.*)$", s):
            body.append(_gate(int(m[1]), m[2], line))
        elif m := re.match(r"share e(\d+): (\S+) from M(\d+) to M(\d+)$", s):
            e = int(m[1])
            if e in pairs:
                raise ProgramError(line, f"pair e{e} is already used on line {pairs[e]}: a pair is spent once")
            pairs[e] = line
            body.append(Share(e, _operands(m[2], line)[0], int(m[3]), int(m[4]), line))
        elif m := re.match(r"close e(\d+)$", s):
            body.append(Close(int(m[1]), line))
        elif m := re.match(r"relay cx q\[(\d+)\], q\[(\d+)\] through q\[(\d+)\]$", s):
            body.append(Relay(int(m[1]), int(m[2]), int(m[3]), line))
        else:
            raise ProgramError(line, f"not a statement of a distributed circuit: `{s}`")
    if sorted(holds) != list(range(len(holds))):
        raise ProgramError(0, "the units hold q[0], q[1], ... without a gap")
    for s in body:
        for u in ([s.unit] if isinstance(s, Gate) else [s.src, s.dst] if isinstance(s, Share) else []):
            if u not in units:
                raise ProgramError(s.line, f"no unit M{u} on this machine")
        for q in ([a.qubit for a in s.args] if isinstance(s, Gate) else [s.qubit] if isinstance(s, Share) else []):
            if q not in holds:
                raise ProgramError(s.line, f"no unit holds q[{q}]")
    return Dqc(name, [units[u] for u in range(len(units))], [holds[q] for q in range(len(holds))], links, body)


def print_dqc(p: Dqc, notes: dict[int, str] | None = None) -> str:
    """The text, and `notes`: body position -> a comment on that statement."""
    notes = notes or {}
    out = [f'machine "{p.machine}";']
    for u, arch in enumerate(p.units):
        qs = ", ".join(f"q[{q}]" for q, h in enumerate(p.homes) if h == u)
        out.append(f"unit M{u} {arch}" + (f" holds {qs}" if qs else "") + ";")
    out += [f"link M{a} -- M{b} channel {c};" for a, b, c in p.links] + [""]
    for i, s in enumerate(p.body):
        if isinstance(s, Gate):
            t = f"M{s.unit}: {s.label} {', '.join(map(str, s.args))};"
        elif isinstance(s, Share):
            t = f"share e{s.pair}: {s.of} from M{s.src} to M{s.dst};"
        elif isinstance(s, Close):
            t = f"close e{s.pair};"
        else:
            t = f"relay cx q[{s.a}], q[{s.c}] through q[{s.b}];"
        out.append(t + (f"  // {notes[i]}" if i in notes else ""))
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- the lowering

def ref(o: Operand) -> str:
    """An operand as `lean/Main.lean` reads it."""
    return f"{o.qubit}" + ("" if o.pair is None else f"@{o.pair}")


@dataclass(frozen=True)
class Event:
    """One step of the lowered circuit, named as in `lean/Lower.lean`.  `unit` is where it happens
    (`other` is the second unit of a pair)."""
    op: str
    unit: int
    pair: int | None = None
    qubit: int | None = None
    other: int | None = None
    label: str = ""
    args: tuple[Operand, ...] = ()

    def __str__(self):
        """The event as the unit programs write it."""
        e, u = self.pair, f"M{self.unit}: "
        if self.op == "gate":
            return u + f"{self.label} {', '.join(map(str, self.args))}"
        if self.op in ("pair", "fail"):
            return f"M{self.unit} -- M{self.other}: " + (f"pair e{e}" if self.op == "pair" else f"a failed attempt for e{e}")
        return u + {"sign": f"if (e{e}.sign) z e{e}", "copy": f"cx {', '.join(map(str, self.args))}, e{e}",
                    "readA": f"e{e}.a = measure e{e}", "flip": f"x e{e}", "fixX": f"if (e{e}.a) x e{e}", "turn": f"h e{e}",
                    "readB": f"e{e}.b = measure e{e}", "fixZ": f"if (e{e}.b) z q[{self.qubit}]"}[self.op]

    def lean(self) -> str:
        """The event as `lean/Main.lean` reads it."""
        if self.op == "gate":
            zs, t = split(self.label.split("(")[0], self.args)
            return " ".join(["gate", str(self.unit), self.label, "-" if t is None else str(t.qubit), *map(ref, zs)])
        if self.op in ("pair", "fail"):
            return f"{self.op} {self.pair} {self.unit} {self.other}"
        if self.op == "copy":
            return f"copy {ref(self.args[0])} {self.pair} {self.unit}"
        if self.op == "fixZ":
            return f"fixZ {self.qubit} {self.pair} {self.unit}"
        return f"{self.op} {self.pair} {self.unit}"


def lower(p: Dqc) -> list[tuple[Event, int]]:
    """Every event of the distributed circuit with the position of the statement it comes from."""
    out, shares = [], p.shares
    for i, s in enumerate(p.body):
        if isinstance(s, Gate):
            out.append((Event("gate", s.unit, label=s.label, args=s.args), i))
        elif isinstance(s, Share):
            a, b, e, q = s.src, s.dst, s.pair, s.qubit
            out += [(ev, i) for ev in (Event("pair", a, e, other=b), Event("sign", a, e), Event("copy", a, e, q, args=(s.of,)),
                                       Event("readA", a, e), Event("flip", b, e), Event("fixX", b, e))]
        elif isinstance(s, Close):
            sh = shares.get(s.pair)
            if sh is None:
                raise ProgramError(s.line, f"pair e{s.pair} was never shared")
            out += [(ev, i) for ev in (Event("turn", sh.dst, sh.pair), Event("readB", sh.dst, sh.pair),
                                       Event("fixZ", p.homes[sh.qubit], sh.pair, sh.qubit))]
    return out


# ---------------------------------------------------------------- the unit programs

@dataclass(frozen=True)
class Op:
    """One statement of a unit's or a link's program.

    kind      fields
    try       pair                      deliver  pair, ports
    receive   pair                      gate     label, args (qubits "q3" and pairs "e1"), cond
    measure   pair, bit                 reset    pair
    send      bit, peer                 await    bit, peer
    `cond` and `bit` are (pair, "sign" | "a" | "b")."""
    kind: str
    pair: int | None = None
    label: str = ""
    args: tuple[str, ...] = ()
    cond: tuple[int, str] | None = None
    bit: tuple[int, str] | None = None
    peer: int | None = None
    ports: tuple[str, ...] = ()
    line: int = 0
    event: int | None = None           # position in `lower(...)`, when it was made from one


@dataclass
class Net:
    machine: str
    links: dict[tuple[int, int], list[Op]]
    units: dict[int, list[Op]]


def port_names(p: Dqc, names: list[list[str]], ports) -> dict[int, tuple[str, str]]:
    """The two loading ports of every pair as the unit programs write them.  `names`: each unit's ports."""
    return {s.pair: (f"M{s.src}.{names[s.src][ports[s.pair][0]]}", f"M{s.dst}.{names[s.dst][ports[s.pair][1]]}")
            for s in p.shares.values()}


def make_net(p: Dqc, ports: dict[int, tuple[str, str]] | None = None, order: list[int] | None = None) -> Net:
    """The program of every unit and link.  `ports` gives a pair's two loading ports.  `order` is the
    planned order of the events of `lower(p)`, by position; without it they keep that order.
    A unit receives its half of a pair right before it first uses it: until then it can work on."""
    links: dict[tuple[int, int], list[Op]] = {(a, b): [] for a, b, _ in p.links}
    units: dict[int, list[Op]] = {u: [] for u in range(len(p.units))}
    shares, coming = p.shares, {}                   # (unit, pair) -> the event that made the pair

    def name(o: Operand) -> str:
        return f"q{o.qubit}" if o.pair is None else f"e{o.pair}"

    steps = lower(p)
    for k in order or range(len(steps)):
        ev, _ = steps[k]
        e, u = ev.pair, ev.unit
        if (u, e) in coming and ev.op != "pair":
            units[u].append(Op("receive", e, event=coming.pop((u, e))))
        put = units[u].extend
        if ev.op == "gate":
            put([Op("gate", label=ev.label, args=tuple(map(name, ev.args)), event=k)])
        elif ev.op == "pair":
            key = (min(u, ev.other), max(u, ev.other))
            if key not in links:
                raise ProgramError(p.body[_].line, f"no link between M{u} and M{ev.other}: pair e{e} cannot be made")
            where = ports.get(e, ()) if ports else ()
            links[key] += [Op("try", e, event=k), Op("deliver", e, ports=where, event=k)]
            coming.update({(u, e): k, (ev.other, e): k})
        elif ev.op == "sign":
            put([Op("gate", label="z", args=(f"e{e}",), cond=(e, "sign"), event=k)])
        elif ev.op == "copy":
            put([Op("gate", label="cx", args=(name(ev.args[0]), f"e{e}"), event=k)])
        elif ev.op in ("readA", "readB"):
            bit = (e, "a" if ev.op == "readA" else "b")
            peer = shares[e].dst if ev.op == "readA" else p.homes[shares[e].qubit]
            put([Op("measure", e, bit=bit, event=k), Op("send", bit=bit, peer=peer, event=k), Op("reset", e, event=k)])
        elif ev.op == "flip":
            put([Op("gate", label="x", args=(f"e{e}",), event=k)])
        elif ev.op == "fixX":
            put([Op("await", bit=(e, "a"), peer=shares[e].src, event=k),
                 Op("gate", label="x", args=(f"e{e}",), cond=(e, "a"), event=k)])
        elif ev.op == "turn":
            put([Op("gate", label="h", args=(f"e{e}",), event=k)])
        elif ev.op == "fixZ":
            put([Op("await", bit=(e, "b"), peer=shares[e].dst, event=k),
                 Op("gate", label="z", args=(f"q{ev.qubit}",), cond=(e, "b"), event=k)])
    return Net(p.machine, links, units)


def name_steps(n: Net, p: Dqc) -> Net:
    """The same programs, each statement with the event of `lower(p)` it belongs to (None where the
    distributed circuit has no such step).  Equal gates of one unit are taken in turn."""
    want: dict[tuple, list[int]] = {}
    for u, ops in make_net(p).units.items():
        for o in ops:
            want.setdefault((u, *_step(o)), []).append(o.event)
    pair = {ev.pair: k for k, (ev, _) in enumerate(lower(p)) if ev.op == "pair"}

    def named(o: Op, u: int | None) -> Op:
        left = want.get((u, *_step(o)))
        return replace(o, event=pair.get(o.pair) if u is None else left.pop(0) if left else None)

    return Net(n.machine, {k: [named(o, None) for o in ops] for k, ops in n.links.items()},
               {u: [named(o, u) for o in ops] for u, ops in n.units.items()})


def _step(o: Op) -> tuple:
    return o.kind, o.pair, o.label, o.args, o.cond, o.bit


def _show(a: str) -> str:
    return f"q[{a[1:]}]" if a[0] == "q" else a


def show_op(o: Op) -> str:
    if o.kind == "try":
        return f"try e{o.pair} until heralded;"
    if o.kind == "deliver":
        return f"deliver e{o.pair}" + (f" to {', '.join(o.ports)}" if o.ports else "") + ";"
    if o.kind in ("receive", "reset"):
        return f"{o.kind} e{o.pair};"
    if o.kind == "measure":
        return f"e{o.bit[0]}.{o.bit[1]} = measure e{o.pair};"
    if o.kind in ("send", "await"):
        return f"{o.kind} e{o.bit[0]}.{o.bit[1]} {'to' if o.kind == 'send' else 'from'} M{o.peer};"
    return (f"if (e{o.cond[0]}.{o.cond[1]}) " if o.cond else "") + f"{o.label} {', '.join(map(_show, o.args))};"


def print_net(n: Net, heads: dict | None = None) -> str:
    """The text.  `heads` adds a comment to a block's first line: {("unit", 0): "...", ...}."""
    heads = heads or {}
    out = [f'machine "{n.machine}";', ""]
    for key, ops in [*((("link", *k), v) for k, v in n.links.items()), *((("unit", u), v) for u, v in n.units.items())]:
        title = f"link M{key[1]} -- M{key[2]} {{" if key[0] == "link" else f"unit M{key[1]} {{"
        out.append(title + (f"  // {heads[key]}" if key in heads else ""))
        out += ["  " + show_op(o) for o in ops] + ["}", ""]
    return "\n".join(out[:-1]) + "\n"


_BIT = r"e(\d+)\.(sign|a|b)"


def _net_op(s: str, line: int, in_link: bool) -> Op:
    if m := re.match(r"try e(\d+) until heralded$", s):
        o = Op("try", int(m[1]), line=line)
    elif m := re.match(r"deliver e(\d+)(?: to (.*))?$", s):
        o = Op("deliver", int(m[1]), ports=tuple(x.strip() for x in m[2].split(",")) if m[2] else (), line=line)
    elif m := re.match(r"(receive|reset) e(\d+)$", s):
        o = Op(m[1], int(m[2]), line=line)
    elif m := re.match(_BIT + r" = measure e(\d+)$", s):
        o = Op("measure", int(m[3]), bit=(int(m[1]), m[2]), line=line)
    elif m := re.match(r"(send|await) " + _BIT + r" (to|from) M(\d+)$", s):
        if (m[1] == "send") != (m[4] == "to"):
            raise ProgramError(line, "write `send ... to M1` and `await ... from M1`")
        o = Op(m[1], bit=(int(m[2]), m[3]), peer=int(m[5]), line=line)
    else:
        cond = None
        if m := re.match(r"if \(" + _BIT + r"\) (.*)$", s):
            cond, s = (int(m[1]), m[2]), m[3]
        name, params, rest = _params(s)
        if name not in KINDS:
            raise ProgramError(line, f"not a statement of a unit program: `{s}`")
        args = []
        for a in rest.split(","):
            m = re.match(r"q\[(\d+)\]$|e(\d+)$", a.strip())
            if not m:
                raise ProgramError(line, f"`{a.strip()}` is not a qubit (q[0]) or this unit's half of a pair (e1)")
            args.append(f"q{m[1]}" if m[1] is not None else f"e{m[2]}")
        if len(args) != KINDS[name][0]:
            raise ProgramError(line, f"`{name}` takes {KINDS[name][0]} operand(s), not {len(args)}")
        o = Op("gate", label=name + (f"({params})" if params else ""), args=tuple(args), cond=cond, line=line)
    if in_link != (o.kind in ("try", "deliver")):
        raise ProgramError(line, "a link makes pairs (`try`, `deliver`); everything else is a unit's")
    return o


def parse_net(text: str) -> Net:
    name, links, units, here = "", {}, {}, None
    for n, raw in enumerate(text.replace("\r\n", "\n").split("\n"), start=1):
        s = raw.split("//")[0].strip()
        if not s:
            continue
        if m := re.match(r'machine "([^"]*)";$', s):
            name = m[1]
        elif s.endswith("{") and here is not None:
            raise ProgramError(n, "the program above is not closed: end it with `}`")
        elif m := re.match(r"link M(\d+) -- M(\d+) \{$", s):
            here = links.setdefault((int(m[1]), int(m[2])), [])
        elif m := re.match(r"unit M(\d+) \{$", s):
            here = units.setdefault(int(m[1]), [])
        elif s == "}":
            here = None
        elif here is None:
            raise ProgramError(n, f"`{s}` stands outside a unit and a link")
        elif not s.endswith(";") or ";" in s[:-1]:
            raise ProgramError(n, "one statement a line, ended by `;`")
        else:
            here.append(_net_op(s[:-1].strip(), n, any(here is v for v in links.values())))
    if here is not None:
        raise ProgramError(n, "the last program is not closed: end it with `}`")
    return Net(name, links, units)
