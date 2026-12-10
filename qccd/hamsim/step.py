"""One Trotter step of a co-design on one Cyclone ring: which ions stand still, which turn, where.

A Cyclone ring (`qccd.arch.cyclone`) keeps some ions still in its traps and turns the others round
it in lockstep, one trap a step; a still ion and a turning one gate when they stand in one trap,
and two ions of one kind never do.  The ring has a trap for every ion that turns (rule Y6) and
every trap holds the same number of still ions (rule Y5).  A whole step of a logical circuit
(`lang.compile.step_circuit`) fits that machine when its registers take these roles (`roles`):

* a code block that a `shift` moves TURNS with the ring.  The shift is then no operation at all:
  the block's rows start a third of the ring apart, so after a third of a turn every ion faces
  the partner the shifted block pairs it with, and the compiler finds that step by itself;
* every other code block STANDS STILL, its ions in the traps the turning block's ions start in:
  a transversal gate between the two blocks is one step, when the ring is aligned;
* a block's ancillas are the other kind than the block: they turn past a still block, and a
  turning block passes them where they stand;
* a protocol's own block (STAR's resource block) is the other kind than the block the protocol
  acts on.  The qubits of one small Z-product rotation never meet each other, so the rotation
  goes through a helper, one of the block's ancillas (`step_circuit`): the helper stands just
  ahead of the traps its qubits start in, and they pass it one after another.

`design` writes the step's circuit with the still registers first (the Cyclone compiler takes the
first qubits as the ones that stand still), places it (`initial`: the layout above) and anneals
what is free -- which trap of a third each column of the code takes, where each ancilla stands or
starts, where each rotation's qubits start with their helper -- to the fewest steps (`anneal`).
A design is a `RingPlan`: the trap of every qubit, register by register, which a point's record
keeps, so the step is compiled again from it without the search.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass

from .lang import compile as comp

__all__ = ["roles", "order", "RingPlan", "initial", "steps", "anneal", "design", "CannotPlace"]

STILL, TURNS = "still", "turns"


class CannotPlace(ValueError):
    """The step does not fit one ring this way; the reason says what does not."""


def roles(wires: dict[str, dict]) -> dict[str, str]:
    """Each register's role on the ring (see the module's text)."""
    out: dict[str, str] = {}
    for r, w in wires.items():
        if w["of"] is None:
            out[r] = TURNS if w["moved"] else STILL
    left = [r for r in wires if r not in out]
    while left:
        ready = [r for r in left if wires[r]["of"] in out]
        if not ready:
            raise CannotPlace(f"register {left[0]} belongs to {wires[left[0]]['of']}, which the step does not use")
        for r in ready:
            out[r] = STILL if out[wires[r]["of"]] == TURNS else TURNS
            left.remove(r)
    return out


def order(wires: dict[str, dict]) -> list[str]:
    """The registers, those that stand still first."""
    role = roles(wires)
    return [r for r in wires if role[r] == STILL] + [r for r in wires if role[r] == TURNS]


@dataclass
class RingPlan:
    """Where every qubit of a step stands (a still register) or starts (a turning one): its trap,
    counted round the ring."""
    x: int
    capacity: int
    place: dict[str, list[int]]

    def to_json(self) -> dict:
        return {"x": self.x, "capacity": self.capacity, "place": self.place}

    @classmethod
    def from_json(cls, doc: dict) -> "RingPlan":
        return cls(int(doc["x"]), int(doc["capacity"]), {r: [int(t) for t in v] for r, v in doc["place"].items()})

    def router_plan(self, sc: comp.StepCircuit):
        """The plan as the Cyclone compiler takes one, and how many qubits stand still."""
        from ..compile.cyclone_router import Plan
        role = roles(sc.wires)
        data, start, base = {}, {}, 0
        for r, size in sc.registers:
            if len(self.place.get(r, ())) != size:
                raise CannotPlace(f"the plan places {len(self.place.get(r, ()))} qubits of {r}, the step has {size}")
            for i, t in enumerate(self.place[r]):
                (data if role[r] == STILL else start)[base + i] = t
            base += size
        if sorted(data) != list(range(len(data))):
            raise CannotPlace("the still registers are not declared first")
        return Plan(self.x, data, start), len(data)


def _load(sc: comp.StepCircuit, place: dict[str, list[int]], role: dict[str, str], x: int) -> dict[str, list[int]]:
    """How many still and how many turning ions each trap holds so far."""
    load = {STILL: [0] * x, TURNS: [0] * x}
    for r, traps in place.items():
        for t in traps:
            if t >= 0:
                load[role[r]][t] += 1
    return load


def initial(code, sc: comp.StepCircuit, x: int, seed: int = 0) -> RingPlan:
    """The layout of the module's text on a ring of `x` traps, before any search: the code blocks
    in thirds, each small rotation's qubits just behind their helper, the other ancillas filling
    the traps that are left."""
    role = roles(sc.wires)
    count = {kind: sum(size for r, size in sc.registers if role[r] == kind) for kind in (STILL, TURNS)}
    if x < count[TURNS]:
        raise CannotPlace(f"{count[TURNS]} ions turn and the ring has {x} traps: a ring has a trap for every ion "
                          f"that turns (rule Y6)")
    if x % code.l or (x // code.l) % (2 * code.m):
        raise CannotPlace(f"a ring of {x} traps is not {code.l} thirds of {2 * code.m} places each")
    arc = x // code.l
    per = arc // (2 * code.m)
    level = {STILL: math.ceil(count[STILL] / x), TURNS: 1}
    rng = random.Random(seed)
    reg_of = [(r, i) for r, size in sc.registers for i in range(size)]
    place: dict[str, list[int]] = {r: [-1] * size for r, size in sc.registers}
    # the code blocks: row i in its third, the 2 m qubits of a row each in a trap of their own
    for r, w in sc.wires.items():
        if w["of"] is None:
            place[r] = [arc * i + per * (2 * j + b) for b, i, j in (code.name(q) for q in range(code.n))]
    load = _load(sc, place, role, x)
    for kind in (STILL, TURNS):
        if max(load[kind]) > level[kind]:
            raise CannotPlace(f"{max(load[kind])} ions of the code blocks would {kind} in one trap, and a trap holds {level[kind]}")
    # each small rotation: its helper in a free trap, its qubits in the nearest free traps behind it
    todo = sorted(sc.helpers.items())
    for g, (h, members) in enumerate(todo):
        hr, hi = reg_of[h]
        kind = role[hr]
        other = TURNS if kind == STILL else STILL
        if any(role[reg_of[q][0]] != other for q in members):
            raise CannotPlace(f"the helper {hr}[{hi}] and the qubits it rotates are of one kind: they never meet")
        t = (g * x) // len(todo)
        while load[kind][t % x] >= level[kind]:
            t += 1
        t %= x
        place[hr][hi] = t
        load[kind][t] += 1
        back = 1 if kind == STILL else -1          # a turning qubit reaches a still helper from behind
        u = t
        for q in members:
            u = (u - back) % x
            while load[other][u] >= level[other]:
                u = (u - back) % x
            qr, qi = reg_of[q]
            place[qr][qi] = u
            load[other][u] += 1
    # the ancillas that are left fill every trap to its level
    for kind in (STILL, TURNS):
        left = [(r, i) for r, size in sc.registers if role[r] == kind for i in range(size) if place[r][i] < 0]
        slots = [t for t in range(x) for _ in range(level[kind] - load[kind][t])]
        if len(slots) < len(left):
            raise CannotPlace(f"{len(left)} ions that {kind} have {len(slots)} places left")
        rng.shuffle(slots)
        for (r, i), t in zip(left, slots):
            place[r][i] = t
    return RingPlan(x, level[STILL] + level[TURNS], place)


def steps(sc: comp.StepCircuit, plan: RingPlan, upto: int | None = None) -> int:
    """The ring's steps the circuit takes with this plan (its first `upto` operations)."""
    from ..compile.c2lr_router import SourceOp
    from ..compile.cyclone_router import plan_times
    pl, _ = plan.router_plan(sc)
    ops = [SourceOp(i, g, q, 0) for i, (g, q, _) in enumerate(sc.ops[:upto])]
    return max(plan_times(ops, pl), default=0)


def anneal(code, sc: comp.StepCircuit, plan: RingPlan, *, iters: int = 4000, upto: int | None = None,
           seed: int = 0, log=None) -> RingPlan:
    """`plan` with what is free moved to take the fewest steps over the circuit's first `upto`
    operations.  A move swaps two columns of the code (in every block, every third), two ancillas
    of one kind, or two small rotations of one size (their qubits and their helpers): each keeps
    every trap's count."""
    from ..compile.c2lr_router import SourceOp
    from ..compile.cyclone_router import plan_times
    role = roles(sc.wires)
    ops = [SourceOp(i, g, q, 0) for i, (g, q, _) in enumerate(sc.ops[:upto])]
    place = {r: list(v) for r, v in plan.place.items()}
    tops = [r for r, w in sc.wires.items() if w["of"] is None]
    reg_of = [(r, i) for r, size in sc.registers for i in range(size)]
    units = [[reg_of[h]] + [reg_of[q] for q in ms] for h, ms in sorted(sc.helpers.items())]
    held = {w for u in units for w in u}
    anc = {kind: [(r, i) for r in sc.wires if r not in tops and role[r] == kind
                  for i in range(sc.wires[r]["size"]) if (r, i) not in held] for kind in (STILL, TURNS)}
    cols = [(b, j) for b in (0, 1) for j in range(code.m)]
    rng = random.Random(seed)

    def cost() -> int:
        pl, _ = RingPlan(plan.x, plan.capacity, place).router_plan(sc)
        return max(plan_times(ops, pl), default=0)

    cur = best_c = cost()
    best = {r: list(v) for r, v in place.items()}
    for it in range(iters):
        temp = max(0.01, 3.0 * (1 - it / iters))
        pick = rng.random()
        undo: list[tuple[str, int, int]] = []

        def put(r: str, i: int, t: int):
            undo.append((r, i, place[r][i]))
            place[r][i] = t

        if pick < 0.15:
            (b1, j1), (b2, j2) = rng.sample(cols, 2)
            for r in tops:
                for i in range(code.l):
                    q1, q2 = code.index(b1, i, j1), code.index(b2, i, j2)
                    t1, t2 = place[r][q1], place[r][q2]
                    put(r, q1, t2)
                    put(r, q2, t1)
        elif pick < 0.30 and len(units) > 1:
            u1, u2 = rng.sample(units, 2)
            if len(u1) != len(u2):
                continue
            for (r1, i1), (r2, i2) in zip(u1, u2):
                t1, t2 = place[r1][i1], place[r2][i2]
                put(r1, i1, t2)
                put(r2, i2, t1)
        else:
            pool = anc[STILL if (pick < 0.65 and anc[STILL]) or not anc[TURNS] else TURNS]
            (r1, i1), (r2, i2) = rng.sample(pool, 2)
            t1, t2 = place[r1][i1], place[r2][i2]
            put(r1, i1, t2)
            put(r2, i2, t1)
        c = cost()
        if c <= cur or rng.random() < math.exp((cur - c) / temp):
            cur = c
            if c < best_c:
                best_c, best = c, {r: list(v) for r, v in place.items()}
                if log:
                    log(f"  {it}: {c} steps")
        else:
            for r, i, t in reversed(undo):
                place[r][i] = t
    return RingPlan(plan.x, plan.capacity, best)


def design(st, x: int, *, iters: int = 4000, polish: int = 300, seed: int = 0, log=None):
    """`(circuit, plan)`: one step of the stack `st` for a Cyclone ring of `x` traps, placed and
    annealed -- first over the step's first rotation layer, where a move is cheap to judge, then
    `polish` moves over the whole step."""
    low = st.lowered()
    wires = comp.step_wires(low, st.qec)
    sc = comp.step_circuit(low, st.qec, order(wires), title=f"one Trotter step of {st.lq_file}")
    plan = initial(st.qec.code, sc, x, seed)
    first = next((k for k, L in enumerate(low) if st.qec.instructions().get(L.instr.name, {}).get("kind") == "star"), 0)
    upto = next((i for i, (k, _) in enumerate(sc.owner) if k > first + 3), None)
    if log:
        log(f"{len(sc.ops)} operations, {sum(s for _, s in sc.registers)} ions on {x} traps of {plan.capacity}; "
            f"{steps(sc, plan)} steps before the search")
    plan = anneal(st.qec.code, sc, plan, iters=iters, upto=upto, seed=seed, log=log)
    if polish:
        plan = anneal(st.qec.code, sc, plan, iters=polish, seed=seed + 1, log=log)
    if log:
        log(f"{steps(sc, plan)} steps")
    return sc, plan
