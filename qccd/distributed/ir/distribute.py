"""Write the distributed circuit for a machine whose units, links and factories are fixed.

The gates keep the source's order.  What is decided here:

* which unit holds which qubit (`place`), unless the machine says so;
* for each gate between units, which operand is copied to the other's unit.  A gate's target has
  to stay; a gate without one (`rzz`, `cz`) may be done in either unit, and the choice is the
  smallest set of copies that serves them all (a vertex cover, per pair of units);
* how long a copy lives.  It serves every gate up to the next one that changes its qubit, so one
  pair often serves many gates.  When a unit's ports are all taken, the copy needed again last is
  closed first;
* the way to a unit without a direct link: from copy to copy, one pair a link.
"""
from __future__ import annotations

from collections import deque

from .check import Source
from .program import Close, Dqc, Gate, Operand, Share, split

__all__ = ["distribute", "place", "NoRoom"]


class NoRoom(ValueError):
    """The machine cannot run this circuit: too few ports, or no way between two units."""


def _paths(n: int, links) -> list[dict[int, int]]:
    """For every unit, the next unit on a shortest way back to it from each other one."""
    near = [[] for _ in range(n)]
    for a, b, _ in links:
        near[a].append(b)
        near[b].append(a)
    out = []
    for root in range(n):
        back, queue = {root: root}, deque([root])
        while queue:
            u = queue.popleft()
            for v in sorted(near[u]):
                if v not in back:
                    back[v] = u
                    queue.append(v)
        out.append(back)
    return out


def _cover(edges, forced):
    """The fewest nodes that touch every edge of a graph with sides `left`, `right`, given that
    `forced` nodes are taken: a maximum matching, then Konig's theorem."""
    edges = [(a, b) for a, b in edges if a not in forced and b not in forced]
    near = {}
    for a, b in edges:
        near.setdefault(a, []).append(b)
    mate = {}

    def augment(a, seen):
        for b in near[a]:
            if b not in seen:
                seen.add(b)
                if b not in mate or augment(mate[b], seen):
                    mate[b] = a
                    return True
        return False

    for a in near:
        augment(a, set())
    matched = set(mate.values())
    left, right, todo = {a for a in near if a not in matched}, set(), [a for a in near if a not in matched]
    while todo:
        for b in near[todo.pop()]:
            if b not in right:
                right.add(b)
                if mate[b] not in left:
                    left.add(mate[b])
                    todo.append(mate[b])
    return (set(near) - left) | right


def _plan(gates: list[Source], homes):
    """For every gate its unit and the qubits copied there: (unit, {qubit}).  And the epoch of
    every qubit at every gate: gates of one epoch leave the qubit's value alone."""
    epoch, now = [], [0] * len(homes)
    for g in gates:
        zs, t = split(g.name, g.args)
        epoch.append({q: now[q] for q in g.args})
        if t is not None:
            now[t] += 1
    plan, forced, choice = [None] * len(gates), set(), {}
    for i, g in enumerate(gates):
        zs, t = split(g.name, g.args)
        units = {homes[q] for q in g.args}
        if t is not None or len(units) == 1:
            u = homes[t] if t is not None else homes[g.args[0]]
            plan[i] = (u, [q for q in zs if homes[q] != u])
            forced |= {(q, epoch[i][q], u) for q in plan[i][1]}
        else:
            a, b = sorted(g.args, key=lambda q: homes[q])
            choice.setdefault((homes[a], homes[b]), []).append(
                (i, a, b, (a, epoch[i][a], homes[b]), (b, epoch[i][b], homes[a])))
    for rows in choice.values():
        taken = _cover([(x, y) for *_, x, y in rows], forced) | forced
        for i, a, b, x, y in rows:
            plan[i] = (homes[b], [a]) if x in taken else (homes[a], [b])
    return plan, epoch


def distribute(source: list[Source], machine: dict, homes=None) -> Dqc:
    """`machine`: name, units (floorplan names), ports (how many each can use at once), capacity, links [(a, b, channel)].

    Raises `NoRoom` with the gate it could not serve."""
    homes = list(homes if homes is not None else machine["homes"])
    units, ports, links = machine["units"], machine["ports"], [tuple(x) for x in machine["links"]]
    back = _paths(len(units), links)
    plan, epoch = _plan(source, homes)

    uses = {}                               # (qubit, epoch, unit) -> gates that read the copy there
    for i, (u, copied) in enumerate(plan):
        for q in copied:
            uses.setdefault((q, epoch[i][q], u), []).append(i)

    body, live, pairs = [], {}, 0           # live: (qubit, unit) -> pair of the open copy
    held, now = [0] * len(units), [0] * len(homes)
    never = len(source)

    def next_use(q, u, i):
        """The next gate from `i` on that reads `q` in unit `u` before `q` changes."""
        return next((g for g in uses.get((q, now[q], u), ()) if g >= i), never)

    def close(q, u):
        body.append(Close(live.pop((q, u))))
        held[u] -= 1

    def room(u, i, keep):
        """Free a port of `u`, giving up the copy that is needed again last."""
        if held[u] < ports[u]:
            return
        spare = [(next_use(q, v, i), q) for (q, v) in live if v == u and (q, v) not in keep]
        if not spare:
            g = source[i]
            raise NoRoom(f"line {g.line}: `{g.name}` needs one more loading port in M{u}, which can use {ports[u]} at once")
        close(max(spare)[1], u)

    for i, g in enumerate(source):
        u, copied = plan[i]
        _, t = split(g.name, g.args)
        for q in copied:
            if (q, u) in live:
                continue
            # the nearest unit that has the qubit or a copy of it, and the way from there
            there = [v for v in [homes[q], *(v for (c, v) in live if c == q)] if v in back[u]]
            if not there:
                raise NoRoom(f"line {g.line}: no way from M{homes[q]} to M{u}")
            v = min(there, key=lambda v: (_distance(back[u], v), v != homes[q]))
            while v != u:
                w = back[u][v]
                keep = {(c, u) for c in copied} | {(q, v)}
                room(v, i, keep)
                room(w, i, keep)
                body.append(Share(pairs, Operand(q, live.get((q, v))), v, w))
                live[q, w] = pairs
                held[w] += 1
                pairs += 1
                if v != homes[q] and next_use(q, v, i) == never:
                    close(q, v)             # the copy in the middle has done its work
                v = w
        body.append(Gate(u, g.name, g.params, tuple(Operand(q, live[q, u] if q in copied else None) for q in g.args)))
        if t is not None:
            now[t] += 1
        for q, v in sorted(live, key=live.get):
            if next_use(q, v, i + 1) == never:
                close(q, v)
    return Dqc(machine["name"], list(units), homes, links, body)


def _distance(back, v):
    d = 0
    while back[v] != v:
        v, d = back[v], d + 1
    return d


def pairs_needed(source, machine, homes) -> int:
    try:
        return sum(isinstance(s, Share) for s in distribute(source, machine, homes).body)
    except NoRoom:
        return 10 ** 9


def place(source: list[Source], width: int, machine: dict, tries: int = 4) -> list[int]:
    """Homes within the units' capacities that need few pairs: fill in order, then move or swap
    qubits while that saves a pair.  Small registers end at a home no single change improves."""
    cap = machine["capacity"]
    if sum(cap) < width:
        raise NoRoom(f"{width} qubits, and the units hold {sum(cap)}")
    best, cost = None, None
    seats = [u for u, c in enumerate(cap) for _ in range(c)]
    for k in range(tries):
        homes = [seats[(q * (2 * k + 1) + k) % len(seats)] for q in range(width)] if k else seats[:width]
        if any(homes.count(u) > cap[u] for u in range(len(cap))):
            continue
        c = pairs_needed(source, machine, homes)
        better = True
        while better:
            better = False
            options = [(q, u) for q in range(width) for u in range(len(cap)) if u != homes[q]]
            for q, u in options:
                trial = list(homes)
                if homes.count(u) < cap[u]:
                    trial[q] = u
                else:
                    trial = None
                swaps = [trial] if trial else []
                for r in range(q):
                    if homes[r] == u:
                        s = list(homes)
                        s[q], s[r] = s[r], s[q]
                        swaps.append(s)
                for s in swaps:
                    n = pairs_needed(source, machine, s)
                    if n < c:
                        homes, c, better = s, n, True
        if cost is None or c < cost:
            best, cost = homes, c
    return best
