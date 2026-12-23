"""Where a unit's ions go between its pulses: a plan for QCCDCert, which checks all of it.

`plan` serves the unit's operations in their order.  For each it finds the fewest single-ion moves
that bring its ions together in a trap that can do it, whoever is in the way (a breadth-first
search over where all the ions stand).  Half of a pair that is not there yet keeps its loading
port to itself: until the ion's next use nobody moves it, and nobody joins it there.  So a port that
starts to wait may cut the unit in two; that is done only when everybody else is on one side of the
cut, where they can meet.

`best` does this for the ways to seat the unit's qubits and keeps the plan with the fewest moves.
Nothing here is trusted: QCCDCert admits every move with a proof that it is legal where it is made
(its routing-proposal stage), and the pulses are read back from the finished program.
"""
from __future__ import annotations

from itertools import islice, permutations

from ...cert.planner import NoPlan, Planner

__all__ = ["plan", "best", "NoPlan"]

SEATINGS = 60            # ways to seat the unit's qubits that are planned
STATES = 60_000          # placements one search may look at


def _sides(planner: Planner, gates: set[int], shut: set[int]) -> tuple[frozenset, ...]:
    """The parts of the unit between the ports in `shut`, of those that can do a gate."""
    near: dict[int, set[int]] = {}
    for a, paths in planner.out.items():
        for path in paths:
            b = planner.paths[path]["dst"]
            if a not in shut and b not in shut:
                near.setdefault(a, set()).add(b)
                near.setdefault(b, set()).add(a)
    out, left = [], gates - shut
    while left:
        part, todo = set(), [min(left)]
        while todo:
            a = todo.pop()
            if a not in part:
                part.add(a)
                todo += near.get(a, ())
        out.append(frozenset(part))
        left = left - part
    return tuple(out)


def _together(pos, sides, waiting) -> bool:
    others = {p for i, p in enumerate(pos) if i not in waiting}
    return not others or any(others <= side for side in sides)


def _search(planner: Planner, pos: tuple, ions: list[int], sites: set[int], waiting: frozenset,
            sides: tuple[frozenset, ...] | None, known: dict):
    """The shortest list of (ion, path) from `pos` to a placement with all `ions` in one of `sites`.
    With `sides`, nobody else is there and all other ions that are not waiting are on one side."""
    key = pos, tuple(ions), frozenset(sites), waiting, sides
    if key in known:
        return known[key]
    shut = {pos[i] for i in waiting}

    def done(p):
        at = p[ions[0]]
        if at not in sites or any(p[i] != at for i in ions):
            return False
        return sides is None or p.count(at) == len(ions) and _together(p, sides, waiting | set(ions))

    before, layer = {pos: None}, [pos]
    found = pos if done(pos) else None
    while found is None and layer and len(before) < STATES:
        after = []
        for p in layer:
            for ion in range(len(p)):
                if ion in waiting:
                    continue
                for path in planner.out.get(p[ion], ()):
                    there = planner.paths[path]["dst"]
                    if there in shut or not planner.legal(p, ion, path):
                        continue
                    q = (*p[:ion], there, *p[ion + 1:])
                    if q in before:
                        continue
                    before[q] = p, ion, path
                    if done(q):
                        found = q
                        break
                    after.append(q)
                if found is not None:
                    break
            if found is not None:
                break
        layer = after
    if found is None:
        why = NoPlan(f"no moves bring ions {ions} together")
        why.ions = tuple(ions)
        raise why
    moves, p = [], found
    while before[p] is not None:
        p, ion, path = before[p]
        moves.append((ion, path))
    known[key] = moves[::-1], found
    return known[key]


def plan(planner: Planner, tokens: list[dict], start: list[int], ports: dict[int, int], known: dict | None = None) -> dict:
    """`start`: where every ion begins; `ports`: work ion -> its loading port."""
    known = {} if known is None else known
    pos, waiting, steps = tuple(start), frozenset(ports), []
    gates = set().union(*(sites for need in map(planner.need, tokens) if need for ions, sites in [need] if len(ions) > 1))
    sides = lambda: _sides(planner, gates, {ports[i] for i in waiting})  # noqa: E731
    if gates and not _together(pos, sides(), waiting):
        raise NoPlan("the waiting ports keep two qubits apart from the start")
    for n, token in enumerate(tokens):
        need, events = planner.need(token), []
        if need:
            ions, sites = need
            waiting -= set(ions)
            home = "reset" in token and ions[0] in ports
            if home:
                sites = sites & {ports[ions[0]]}     # the next half arrives where this one is emptied
            if not sites:
                raise NoPlan(f"operation {n}: no trap of this unit can do it")
            if home:
                waiting |= {ions[0]}
            moves, pos = _search(planner, pos, ions, sites, waiting - set(ions),
                                 sides() if home and gates else None, known)
            events = [[{"ion": ion, "path": path}] for ion, path in moves]
        steps.append(events)
    return dict(initial=list(start), transports=steps)


def best(planner: Planner, tokens: list[dict], seats: list[int], count: int, ports: dict[int, int]) -> dict:
    """The plan with the fewest moves over the ways to put `count` qubits on `seats`."""
    known, kept, why = {}, None, None
    for chosen in islice(permutations(seats, count), SEATINGS):
        try:
            got = plan(planner, tokens, [*chosen, *ports.values()], ports, known)
        except NoPlan as e:
            why = why or e
            continue
        moves = sum(map(len, got["transports"]))
        if kept is None or moves < kept[0]:
            kept = moves, got
    if kept is None:
        raise why or NoPlan("the unit has too few traps for its qubits")
    return kept[1]
