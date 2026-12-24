"""Plan the work of all units and factories: who does what first, which pair comes to which port.

`distribute` says which unit does each gate and which qubits are shared.  Taken in the order of the
listing, gates that have nothing to do with each other still wait for each other, because a unit does
its statements one after another.  `plan` finds a better order.  It plays the lowered circuit on the
whole machine with typical durations: every unit does one step at a time and every link tries for one
pair at a time.  A unit takes the next step of the listing that is ready, or the most urgent one, the
one with the most work behind it, where that finishes sooner.  Pairs are the slow part (three attempts
of a millisecond each, on average), so they are started as early as a port is free.

What may change places is what `accept` in `lean/Check.lean` allows: steps on different ions, or
steps that leave the ions they share alone.  Gates on one qubit keep the order of the circuit.  The
plan is not trusted: Lean checks the programs it leads to, and proves that no run of them gets stuck.

The pairs are numbered in the order in which they queue for the ports.  A number is a ticket, as in
Lamport's bakery: a port serves the lowest one first.  `_play` finds the queue in two ways and keeps
the faster: it follows the listing, or it lets any pair go ahead whose ports and lines are free.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from heapq import heapify, heappop, heappush
from itertools import product

from .check import Source, event_wires
from .distribute import NoRoom, distribute
from .program import KINDS, Close, Dqc, Gate, Operand, Relay, Share, lower

__all__ = ["Plan", "plan", "best"]

ATTEMPT, CHANCE = 960, 0.32                         # a factory attempt in us, and its odds
PAIR = ATTEMPT / CHANCE                             # what a pair costs on average
FLIGHT = 1
COST = dict(one=15, two=200, measure=120, reset=160)  # us, with the moves that go with them


@dataclass
class Plan:
    p: Dqc                                          # its statements in the planned order, pairs numbered by ticket
    order: list[int]                                # the events of `lower(p)` in the planned order
    queue: list[int]                                # the pairs in the order in which the ports serve them
    ports: dict[int, tuple[int, int]]               # pair -> the loading ports of its two halves
    time: float                                     # us, with typical durations


def _cost(ev) -> float:
    if ev.op == "pair":
        return PAIR
    if ev.op == "gate":
        return COST["one" if KINDS[ev.label.split("(")[0]][0] == 1 else "two"]
    return {"copy": COST["two"], "readA": COST["measure"], "readB": COST["measure"]}.get(ev.op, COST["one"])


def _after(events, shares) -> list[set[int]]:
    """For each event, the events that have to be done before it."""
    out: list[set[int]] = []
    last_set, readers, last_gate, read = {}, {}, {}, {}
    for k, ev in enumerate(events):
        sets, reads = event_wires(ev, shares)
        need = {last_set[w] for w in sets | reads if w in last_set}
        for w in sets:
            need |= readers.get(w, set())
        if ev.op == "gate":
            qubits = {a.qubit for a in ev.args}      # read here or, through a copy, in another unit
            need |= {last_gate[q] for q in qubits if q in last_gate}
            last_gate.update(dict.fromkeys(qubits, k))
        elif ev.op in ("readA", "readB"):
            read[ev.pair, ev.op] = k
        elif ev.op in ("fixX", "fixZ"):
            need.add(read[ev.pair, "readA" if ev.op == "fixX" else "readB"])
        for w in sets:
            last_set[w], readers[w] = k, set()
        for w in reads - sets:
            readers.setdefault(w, set()).add(k)
        out.append(need - {k})
    return out


class Stuck(ValueError):
    """The ports are too few for this order of the pairs."""


def _play(p: Dqc, events, need, m: dict, queue: list[int] | None, urgent: bool):
    """The lowered circuit on the whole machine.  `queue`: the pairs in the order of their tickets;
    without it the most urgent pair whose ports and lines are free goes first.  `urgent`: of the steps
    that are ready, a unit does the one with the most work behind it, otherwise the next of the listing.
    Returns (start of every event, ports of every pair, the time it all takes)."""
    n, shares = len(events), p.shares
    then: list[list[int]] = [[] for _ in range(n)]
    for k, ks in enumerate(need):
        for j in ks:
            then[j].append(k)
    cost = [_cost(ev) for ev in events]
    behind = [0.0] * n                              # the longest chain of work from this event to the end
    for k in range(n - 1, -1, -1):
        behind[k] = cost[k] + max((behind[j] for j in then[k]), default=0)
    pair = {ev.pair: k for k, ev in enumerate(events) if ev.op == "pair"}
    channel = {frozenset((a, b)): c for a, b, c in p.links}
    served = [0] * len(p.units)                     # pairs that have come to each unit

    def slots(u):                                   # the ports the next pair of this unit may come to
        mine = m["slots"][u]
        return [mine[served[u] % len(mine)]] if u in m.get("turns", ()) else mine

    waits = [len(x) for x in need]
    start, ports = [None] * n, {}
    ready: dict[int, list] = {}                     # unit -> heap of (-urgency, event)
    idle, lines, taken = set(range(len(p.units))), set(), set()
    lines_of = {}
    clock, happening = 0.0, []                      # heap of (time, kind, what)
    left = sorted(shares, key=lambda e: -behind[pair[e]]) if queue is None else list(queue)

    def offer(k):
        if events[k].op != "pair":
            heappush(ready.setdefault(events[k].unit, []), (-behind[k] if urgent else 0, k))

    for k in range(n):
        if not waits[k]:
            offer(k)
    done, freed = 0, True
    while True:
        # factories: in the order of the tickets, wherever a port and its lines are free
        closed = set()                              # units where an earlier pair still waits
        for e in list(left) if freed else ():
            s = shares[e]
            line = ("channel", channel[frozenset((s.src, s.dst))])
            if line in closed or s.src in closed or s.dst in closed:
                closed |= {line, s.src, s.dst}
                continue
            spot = [next(((slot, ("lane", u, m["lanes"][u][slot])) for slot in slots(u)
                          if (u, slot) not in taken and ("lane", u, m["lanes"][u][slot]) not in lines), None)
                    for u in (s.src, s.dst)]
            if line in lines or None in spot:
                closed |= {line, s.src, s.dst} if queue else set()
                continue
            left.remove(e)
            ports[e] = spot[0][0], spot[1][0]
            taken |= {(s.src, ports[e][0]), (s.dst, ports[e][1])}
            served[s.src] += 1
            served[s.dst] += 1
            lines_of[e] = {line, spot[0][1], spot[1][1]}
            lines |= lines_of[e]
            start[pair[e]] = clock
            heappush(happening, (clock + PAIR, 0, pair[e]))
        # units: the most urgent step that is ready
        for u in sorted(idle):
            if ready.get(u):
                _, k = heappop(ready[u])
                start[k] = clock
                idle.discard(u)
                spent = COST["reset"] if events[k].op in ("readA", "readB") else 0
                if spent:
                    heappush(happening, (clock + cost[k] + FLIGHT, 0, k))       # the bit is out before the reset
                    heappush(happening, (clock + cost[k] + spent, 1, k))
                else:
                    heappush(happening, (clock + cost[k], 2, k))
        if not happening:
            break
        clock, freed = happening[0][0], False
        while happening and happening[0][0] <= clock:
            _, kind, k = heappop(happening)
            ev = events[k]
            if kind in (0, 2):
                done += 1
                for j in then[k]:
                    waits[j] -= 1
                    if not waits[j]:
                        offer(j)
            if ev.op == "pair":
                lines -= lines_of[ev.pair]
                freed = True
            elif kind:
                idle.add(ev.unit)
                if kind == 1:
                    taken.discard((ev.unit, ports[ev.pair][0 if ev.op == "readA" else 1]))
                    freed = True
    if done < n:
        raise Stuck(f"{n - done} steps of {n} wait for ever")
    return start, ports, clock


def _rewrite(p: Dqc, start, queue) -> Dqc:
    """The statements in the order in which the plan does them, and the pairs numbered as they queue.
    A share stands where its qubit is copied, a close where the copy is given up."""
    at = {}
    for k, (ev, i) in enumerate(lower(p)):
        if ev.op in ("gate", "copy", "turn"):
            at[i] = start[k], k
    number = {e: n for n, e in enumerate(queue)}
    new = lambda o: Operand(o.qubit, None if o.pair is None else number[o.pair])  # noqa: E731
    body = [replace(s, args=tuple(map(new, s.args))) if isinstance(s, Gate) else
            replace(s, pair=number[s.pair], of=new(s.of)) if isinstance(s, Share) else Close(number[s.pair])
            for s in (p.body[i] for i in sorted(at, key=at.get))]
    return Dqc(p.machine, p.units, p.homes, p.links, body)


def _order(events, start, need) -> list[int]:
    """The events by the time at which they start; at one instant, what comes first in the circuit."""
    then: list[list[int]] = [[] for _ in events]
    for k, ks in enumerate(need):
        for j in ks:
            then[j].append(k)
    waits, out = [len(x) for x in need], []
    todo = [(start[k], k) for k in range(len(events)) if not waits[k]]
    heapify(todo)
    while todo:
        _, k = heappop(todo)
        out.append(k)
        for j in then[k]:
            waits[j] -= 1
            if not waits[j]:
                heappush(todo, (start[j], j))
    return out


def _try(p: Dqc, m: dict, queues) -> tuple[Plan, list[float]] | None:
    """The fastest of the plans these queues lead to, with the start of every event."""
    events = [ev for ev, _ in lower(p)]
    need, out = _after(events, p.shares), None
    # the listing's order first: another one costs shuttling that is not counted here, so it has to be faster
    for urgent, queue in product((False, True), queues):
        try:
            start, ports, time = _play(p, events, need, m, queue, urgent)
        except Stuck:
            continue
        if out is None or time < out[0].time - 1e-6:
            began = {ev.pair: (start[k], k) for k, ev in enumerate(events) if ev.op == "pair"}
            out = Plan(p, _order(events, start, need), queue or sorted(began, key=began.get), ports, time), start
    return out


def plan(p: Dqc, m: dict, keep: bool = False, rounds: int = 4) -> Plan:
    """The best plan found for a distributed circuit.  `m`: "slots" (the loading ports each unit can use
    at once; the first free one is taken), "turns" (the units that use theirs strictly in turn, if any)
    and "lanes" (the factory lane behind each port).  With `keep` its statements and the numbers
    of its pairs stay as they are, and only the units' own steps are planned."""
    got = _try(p, m, ([s.pair for s in p.body if isinstance(s, Share)], None))
    if got is None:
        raise NoRoom("the loading ports are too few for this order of the pairs")
    if keep or any(isinstance(s, Relay) for s in p.body):       # the four gates of a relay stand together
        return got[0]
    kept = None
    for _ in range(rounds):
        # write it in the planned order, with the pairs numbered as they queue, and plan that again
        p = _rewrite(got[0].p, got[1], got[0].queue)
        settled = _try(p, m, [sorted(p.shares)])
        if settled and (kept is None or settled[0].time < kept.time - 1e-6):
            kept = settled[0]
        elif kept:
            break
        got = _try(p, m, (sorted(p.shares), None))
    return kept or got[0]


def best(source: list[Source], m: dict, homes) -> Plan:
    """Distribute and plan, then distribute again with the gates in the planned order while that helps:
    which copies stay open depends on what the ports are needed for next."""
    kept, tried = None, source
    for _ in range(4):
        got = plan(distribute(tried, m, homes), m)
        if kept is not None and got.time >= kept.time - 1e-6:
            break
        kept = got
        tried = [Source(g.name, g.params, tuple(a.qubit for a in g.args), 0) for g in got.p.gates]
    return kept
