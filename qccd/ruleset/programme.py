"""A programme, as the rules see it: replayed once, step by step.

The replay is the verifier's own (`qccd.verify.replay`), read through its per-step view, so
where an ion is at every instant is exactly what the rest of the platform computes.  Each
step becomes a few instants and a list of operations:

    before step k     the state the step starts from (= after step k-1)
    during step k     only for a step that moves ions: a site counts the ions resting there
                      before or after the step, whichever is more, plus every ion passing
                      through it; a rail counts the ions crossing it
    after the last    the final state

A two-qubit gate is one operation per pair; a batch of single-ion pulses is one operation
per ion; a swap is one operation per pair; a transport step is one operation per moving ion,
from where it stood to where it stops, with every rail it crosses as a hop.  Where in its chain
each ion stands is the replay's (`CycleView.chain`, `qccd.verify.chains`): what each laser
operation reaches (`pattern`), who left a chain from inside it, and every position the
programme states that the order does not have (R0's `found`).
"""

from __future__ import annotations

from collections import Counter
from types import MappingProxyType
from typing import Any, Mapping, Sequence

from ..ir.tsir import iter_operands, iter_pairs
from .model import (
    CircuitOpData, Execution, Hardware, Hop, Ion, Op, Rail, Site, Timeline,
)

__all__ = ["hardware_of", "programme_execution", "Claim"]


class Claim:
    """One figure a programme states about itself (R9)."""

    __slots__ = ("label_", "claimed", "replayed")
    kind = "claim"

    def __init__(self, label: str, claimed: Any, replayed: Any):
        self.label_ = label
        self.claimed = claimed
        self.replayed = replayed

    def label(self) -> str:
        return f"the claimed {self.label_}"

    def __hash__(self) -> int:
        return hash(("claim", self.label_))

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Claim) and other.label_ == self.label_

    def __lt__(self, other: "Claim") -> bool:
        return self.label_ < other.label_


def hardware_of(arch) -> Hardware:
    """The machine of an architecture document, in the rules' terms."""
    dev = arch.device
    nodes = [Site(n) for n in dev.nodes]
    sites = [Site(n) for n, node in dev.nodes.items() if node.kind == "site"]
    junctions = [Site(n) for n in dev.junction_nodes]
    rails = [Rail(s) for s in dev.segments]
    cap: dict[Any, int] = {Site(n): int(node.capacity) for n, node in dev.nodes.items()}
    cap.update({Rail(s): int(seg.capacity) for s, seg in dev.segments.items()})
    abilities: dict[Site, frozenset[str]] = {}
    for n, node in dev.nodes.items():
        zt = node.zone_type
        if zt is None:
            abilities[Site(n)] = frozenset()
            continue
        try:
            z = arch.zone(zt)
        except KeyError:
            abilities[Site(n)] = frozenset()
            continue
        abilities[Site(n)] = frozenset([k for k in ("gate", "spam", "cool", "measure", "reset",
                                                    "background_cool")
                                        if z.get(k, False)]
                                       # a two-ion gate: the zone's `gate` unless it says `gate2`
                                       + (["gate2"] if arch.can(n, "gate2") else []))
    try:
        curve = arch.primitives.degree_curve("junction_cross")
        priced = frozenset(d for d in range(0, 16) if curve.get(d) is not None)
    except KeyError:
        priced = frozenset()
    from ..verify.rules import geometry_limits
    max_deg, min_angle = geometry_limits(arch)
    numbers: dict[str, Any] = {}
    from ..arch.c2lr import NotC2LR, geometry as c2lr_geometry, is_c2lr
    if is_c2lr(arch):
        # C2LR (docs/c2lr.md): the legs, and what C8 and C10 read off the document -- through
        # the legacy verifier's own checks, so the two cannot read the device differently
        from ..verify.rules import c2lr_document_violations
        try:
            numbers["c2lr_legs"] = [Site(n) for n in c2lr_geometry(arch).legs]
            numbers["c2lr_device"] = True
        except NotC2LR:
            numbers["c2lr_legs"] = []
        numbers["c2lr_wiring_problems"] = [v.message for v in c2lr_document_violations(arch)]
        numbers["c2lr_com_mhz"] = arch.primitives.scalars.get("swap_or_stay", {}).get("com_mhz")
    return Hardware(
        name=arch.name, sites=sites, junctions=junctions, nodes=nodes, rails=rails,
        capacity=cap, degree={Site(n): dev.degree(n) for n in dev.nodes},
        zone={Site(n): node.zone_type for n, node in dev.nodes.items()},
        abilities=abilities,
        ends={Rail(s): (Site(seg.ends[0]), Site(seg.ends[1])) for s, seg in dev.segments.items()},
        rails_at={Site(n): tuple(Rail(s) for s in dev.incidence[n]) for n in dev.nodes},
        loops={lid: tuple(Site(n) for n in lp.nodes) for lid, lp in dev.loops.items()},
        numbers={"max_junction_degree": max_deg, "min_rail_angle_deg": min_angle,
                 "max_simd_classes": arch.max_simd_classes(),
                 "control_model": str(arch.control.get("model", "simd_classes")),
                 "priced_degrees": priced,
                 "duty_budget": arch.budget.get("duty_cycle") if isinstance(arch.budget, Mapping) else None,
                 **numbers},
        arch=arch,
    )


def _misstated(o: Op, ins) -> str | None:
    """R0 for a laser operation: the chain positions its instruction states (`at`) are where its
    ions stand, or what is wrong.  An instruction that states none claims nothing."""
    if not ins.at or not o.facts.get("laser"):
        return None
    pat = o.facts.get("pattern")
    if pat is not None and tuple(pat[1]) == tuple(ins.at):
        return None
    from ..verify.chains import pattern_text
    return f"{o.text or o.kind} states position(s) {list(ins.at)}; its ions stand at {pattern_text(pat)}"


def programme_execution(prog, arch, model, *, circuit: Sequence[CircuitOpData] | None = None,
                        computes_circuit: bool | None = None,
                        rule_config: Mapping[str, object] | None = None,
                        check_metrics: bool = True, views: list | None = None) -> Execution:
    """Replay `prog` on `arch` under the clock `model` and build its execution.  `views`, when
    given, receives the replay's per-step views (one per step, in order): the debugger reads
    each step's state from them without replaying a second time."""
    from ..verify import verify_metrics
    from ..verify.replay import replay
    from dataclasses import replace as _with
    from ..verify.rules import (lane_docks, motion_signatures, r4_drivable, r4_simd_classes, hop_label,
                                loop_node_set)

    hw = hardware_of(arch)
    dev = arch.device
    on_loop = loop_node_set(dev)
    # A bend on a loop (`Device.is_bend`: a junction corner) is passed inside one slot move
    # and is no place to stand: it is neither a site nor, at two rails, a junction, so no
    # capacity rule ever looks at it.  An operation that leaves an ion there, or a start
    # that places one there, names a stop the device does not have (R0's `well_formed`,
    # `setup_ok`).  Empty on every device without junction corners.
    bends = frozenset(n for lp in dev.loops.values() for n in lp.nodes if dev.is_bend(n))
    # A trap between two closed loops (`qccd.verify.rules.is_lane_dock`) has two readings, and the
    # rule set chosen AFTER this replay says which (`param lane_dock`).  So a step and a move on a
    # machine that has one carry both: `motion` and `drivable` as a translation reads them, the
    # reading of every rule set that does not say, and `motion_mirror` and `drivable_mirror` as
    # mirrored docks read them.  Whatever `rule_config` says of it is left to the legacy verifier.
    lanes = bool(lane_docks(dev))
    readings: dict = {}
    # What a hop is called depends on the device and the hop alone, and a loop is thousands of
    # slots long: each distinct hop is named once for the whole programme (one memo per reading of
    # a lane dock, `motion_signatures`), and a node's place on its loop is looked up, not searched.
    hop_names: dict[bool, dict] = {False: {}, True: {}}
    hop_labels: dict[tuple, str] = {}
    place_on: dict[str, dict[str, int]] = {}
    for lid, lp in dev.loops.items():
        at = place_on[lid] = {}
        for j, n in enumerate(lp.nodes):
            at.setdefault(n, j)

    def read_as(v, mirror: bool):
        """`v` judged with lane docks read one way: the same view under another configuration, one
        per reading for the whole programme, so the rules' memos in it last as long as they do."""
        if not readings:
            plain = {k: x for k, x in dict(v.config or {}).items() if k != "lane_dock"}
            readings[False], readings[True] = plain, {**plain, "lane_dock": "mirror"}
        return _with(v, config=readings[mirror])
    keep = views

    occ = Timeline(0)
    pos = Timeline(None)
    instants: list[str] = ["the start"]
    times: list[float] = [0.0]
    ops: list[Op] = []
    hops: list[Hop] = []
    steps: list[dict] = []
    heat: dict[Ion, dict[int, float]] = {}
    ions_seen: dict[str, Ion] = {}

    def ion(i: str) -> Ion:
        x = ions_seen.get(i)
        if x is None:
            x = ions_seen[i] = Ion(i)
        return x

    # What each timeline last heard of a node or an ion.  Most of a machine does not change in a
    # step, and `Timeline.set` with the value it already holds changes nothing: asking these two
    # first spares a call, a `Site` and two hashes for every node and ion of every step.
    said_occ: dict[str, int] = {}
    said_pos: dict[str, str | None] = {}
    # ONE OBJECT PER DISTINCT VALUE.  A programme of 140,000 steps has five million operations on
    # the same few hundred ions and few thousand routes, so a node, a rail, a route, the ions of an
    # operation, the words about it and its facts are made once and shared: a few pointers each.
    sites: dict[str, Site] = {s.id: s for s in hw.nodes}
    rails: dict[str, Rail] = {r.id: r for r in hw.rails}
    walks: dict[tuple, tuple] = {}         # first node and rails -> the sites and rails passed
    teams: dict[tuple, tuple] = {}         # names -> the ions of one operation
    words: dict[str, str] = {}
    facts_of: dict[tuple, Mapping[str, Any]] = {}

    def place(n: str) -> Site:
        x = sites.get(n)
        if x is None:
            x = sites[n] = Site(n)
        return x

    def rail(s: str) -> Rail:
        x = rails.get(s)
        if x is None:
            x = rails[s] = Rail(s)
        return x

    def walk(ms) -> tuple:
        """The sites and the rails one ion passes in its hops `ms`."""
        key = (ms[0].src, *[m.seg.id for m in ms])
        got = walks.get(key)
        if got is None:
            got = walks[key] = ((place(ms[0].src), *[place(m.dst) for m in ms]),
                                tuple([rail(m.seg.id) for m in ms]))
        return got

    def team(names: Sequence[str]) -> tuple:
        names = tuple(names)
        got = teams.get(names)
        if got is None:
            got = teams[names] = tuple([ion(i) for i in names])
        return got

    def shared(facts: dict) -> Mapping[str, Any]:
        key = tuple(facts.items())
        got = facts_of.get(key)
        if got is None:
            got = facts_of[key] = MappingProxyType(facts)
        return got

    def also(o: Op, **more) -> None:
        """Say more about `o`, and about no other operation that shares its facts."""
        o.facts = shared({**o.facts, **more})

    def occupies(n: str, i: int, c: int) -> None:
        if said_occ.get(n, said_occ) != c:
            said_occ[n] = c
            occ.set(place(n), i, c)

    def stands(i: str, k: int, s: str | None) -> None:
        if said_pos.get(i, said_pos) != s:
            said_pos[i] = s
            pos.set(ion(i), k, place(s) if s is not None else None)

    cur_occ: dict[str, int] = {}
    cur_pos: dict[str, str] = {}
    seen = 0
    from ..verify.chains import laser_operands
    t = 0.0
    budget_known = None
    # C2LR: C1's exception per leg (`entered`), and the instants during a swap-or-stay step
    # (`exchange`), both read off the replay's own account of each cycle (`CycleView.c2lr`)
    entered = Timeline(False)
    cur_exc: set[str] = set()
    exchange_instants: set[int] = set()
    # the background cooling that is open (`Instruction.background`): its operation, which ends
    # where its barrier closes it, and its step
    open_cool: list = []

    def excepted(i: int, legs) -> None:
        nonlocal cur_exc
        legs = set(legs)
        for leg in legs ^ cur_exc:
            entered.set(Site(leg), i, leg in legs)
        cur_exc = legs

    def take(v) -> None:
        """One step, read as the replay plays it.  A step's view holds where every ion stands
        before and after it; the execution keeps what changed, and the view is let go, so a
        programme is read in the memory of its machine and not of its length times that."""
        nonlocal t, cur_occ, cur_pos, budget_known, seen
        k = seen
        seen += 1
        if keep is not None:
            keep.append(v)
        if k == 0:
            for n, c in v.occ_before.items():
                occupies(n, 0, c)
            for i, s in v.pos_before.items():
                stands(i, 0, s)
            cur_occ, cur_pos = v.occ_before, v.pos_before
        ins = v.instr
        cs = v.chain
        before = len(instants) - 1
        c2 = v.c2lr
        if c2 is not None and c2.check_before:
            excepted(before, c2.excepted_before)
        # an `init` between steps re-places ions: the step's own view says where they are
        if v.occ_before != cur_occ:
            for n in set(cur_occ) | set(v.occ_before):
                occupies(n, before, v.occ_before.get(n, 0))
        if v.pos_before != cur_pos:
            for i in set(cur_pos) | set(v.pos_before):
                stands(i, before, v.pos_before.get(i))
        t0, t1 = t, t + float(v.duration_us or 0.0)
        moving = ins.type == "simd" and bool(v.moves)
        transit = v.transits or {}
        # The nodes and ions this step can have changed.  A transport step changes the count at
        # the ends of its hops and where it passes through, and the place of the ions it moves;
        # every other node and ion holds what the timelines last heard of it (`said_occ`,
        # `said_pos`), so naming it again would change nothing.  A step that moves nothing and
        # still differs before and after is read in full, as every step once was.
        if moving:
            touched = set(transit)
            carried = set()
            for m in v.moves:
                touched.add(m.src)
                touched.add(m.dst)
                carried.add(m.ion)
        else:
            touched = (set(v.occ_before) | set(v.occ_after) | set(transit)
                       if transit or v.occ_before != v.occ_after else ())
            carried = (set(v.pos_before) | set(v.pos_after)
                       if v.pos_before != v.pos_after else ())
        if moving:
            during = len(instants)
            instants.append(f"during step {k}")
            times.append(t0)
            for n in touched:
                occupies(n, during, max(v.occ_before.get(n, 0), v.occ_after.get(n, 0)) + transit.get(n, 0))
            for sid, c in Counter(m.seg.id for m in v.moves).items():
                occ.set(rail(sid), during, c)
            for m in v.moves:
                stands(m.ion, during, None)
            if c2 is not None:
                excepted(during, c2.excepted_before | c2.excepted_after)
                if c2.exchange:
                    exchange_instants.add(during)
        after = len(instants)
        instants.append(f"after step {k}")
        times.append(t1)
        if c2 is not None:
            excepted(after, c2.excepted_after)
        for n in touched:
            occupies(n, after, v.occ_after.get(n, 0))
        if moving:
            for sid in {m.seg.id for m in v.moves}:
                occ.set(rail(sid), after, 0)
        for i in carried:
            if v.pos_before.get(i) != v.pos_after.get(i) or moving:
                stands(i, after, v.pos_after.get(i))
        cur_occ, cur_pos = v.occ_after, v.pos_after

        serves = tuple(int(x) for x in ((ins.meta or {}).get("op") or ())
                       if isinstance(x, (int, float)) or str(x).isdigit()) \
            if isinstance((ins.meta or {}).get("op"), (list, tuple)) else \
            ((int(ins.meta["op"]),) if isinstance((ins.meta or {}).get("op"), int) else ())

        def mk(kind: str, ions_: Sequence[str], text: str, site: str | None = None, **facts) -> Op:
            o = Op(index=len(ops), kind=kind, ions=team(ions_), start=before, end=after, t0=t0, t1=t1,
                   site=place(site) if site is not None else None, step=k, serves=serves,
                   facts=shared(facts), text=words.setdefault(text, text))
            ops.append(o)
            return o

        # the instruction itself and one fact about the step, never the replay's view of it: that
        # holds the ions' positions before and after, which on a long programme is gigabytes
        st: dict[str, Any] = {"index": k, "instr": ins.id, "instruction": ins,
                              "holds_two": any(n >= 2 for n in v.occ_after.values()),
                              "type": ins.type, "cls": ins.cls,
                              "mode": ins.mode, "carries_gates": bool(ins.pairs or ins.gate)
                              if ins.type == "simd" else False}
        # A BACKGROUND COOLING (docs/tsir.md): the replay's account of it rides on the view.  A step
        # under one knows which (`cooling_under`); what the step does that the cooling does not
        # allow makes the operations that do it ill formed (R0's `well_formed`), each with its reason.
        bgv = v.background
        first_op = len(ops)
        if bgv is not None:
            st["background"] = bgv
            if bgv.role == "under" and open_cool:
                st["under"] = open_cool[0]
        if c2 is not None:
            st["exchange"] = c2.exchange
            st["c2lr_template"] = c2.template
            st["c2lr_form"] = c2.variation.form if c2.variation is not None else None
            st["c1"], st["c2"], st["c6"] = list(c2.c1), list(c2.c2), list(c2.c6)
            st["c9"] = sorted(set(v.pos_before) - set(c2.heated)) if c2.template else []
        if ins.type == "simd":
            st["class_declared"] = not r4_simd_classes(v)
            vt, vm = (read_as(v, False), read_as(v, True)) if lanes else (v, None)
            st["drivable"] = not r4_drivable(vt)
            if vm is not None:
                st["drivable_mirror"] = not r4_drivable(vm)
            # one operation per participant: a participant's route is contiguous, so an ion's
            # next hop that does not start where its last one ended is a second listing of
            # the same ion in this step -- which R8 must see as two operations, not one walk
            motion = motion_signatures(vt, cache=hop_names[False])
            motion_mirror = motion_signatures(vm, cache=hop_names[True]) if vm is not None else None
            routes: list[tuple[str, list]] = []
            last: dict[str, tuple[int, str]] = {}
            for m in v.moves:
                prev = last.get(m.ion)
                if prev is not None and prev[1] == m.src:
                    routes[prev[0]][1].append(m)
                    last[m.ion] = (prev[0], m.dst)
                else:
                    routes.append((m.ion, [m]))
                    last[m.ion] = (len(routes) - 1, m.dst)
            inside = set(cs.from_inside) if cs is not None else set()
            passed = dict(cs.passed) if cs is not None else {}
            stated = {p.ion: p.at for p in ins.participants if p.at is not None}
            for i, ms in routes:
                entails = ms[0].entails
                facts: dict[str, Any] = {"motion": motion[i]}
                if motion_mirror is not None:
                    facts["motion_mirror"] = motion_mirror[i]
                # a reorder is a swap instruction of its own, never paid inside a move
                facts.update(split="split" in entails, merge="merge" in entails, swap_paid=False,
                             at_chain_end=i not in inside, from_inside=i in inside,
                             passes=i in passed, exchange=bool(c2 is not None and c2.exchange))
                got = cs.moved.get(i) if cs is not None else None
                if i in stated and got is not None and tuple(stated[i]) != tuple(got):
                    facts["misplaced"] = True
                    facts["chain_problem"] = (f"{i} states positions {list(stated[i])}, the chains "
                                              f"give {list(got)}")
                if got is not None:
                    facts["at"] = tuple(got)
                if i in passed:
                    facts["passes_what"] = passed[i]
                if ms[-1].dst in bends:
                    facts["malformed"] = True
                o = mk("move", [i], f"move {i} {ms[0].src}→{ms[-1].dst}", **facts)
                o.path, o.rails = walk(ms)
                for m in ms:
                    # the loop step of one RAIL: a corner's two rails are each one step
                    # along the loop, as a straight rail is, so R11 sees one direction
                    loop = m.seg.loop
                    shift = None
                    at = place_on.get(loop) if loop is not None else None
                    if at is not None and m.src in at and m.dst in at:
                        n = len(dev.loops[loop].nodes)
                        d = (at[m.dst] - at[m.src]) % n
                        shift = d if d <= n // 2 else d - n
                    named = (m.src, m.dst, m.seg.id)
                    label = hop_labels.get(named)
                    if label is None:
                        label = hop_labels[named] = hop_label(dev, on_loop, m.src, m.dst, m.seg)
                    hops.append(Hop(len(hops), o, ion(i), place(m.src), place(m.dst), rail(m.seg.id),
                                    loop=loop, shift=shift,
                                    label_=label))
        elif ins.type == "swap":
            bad = list(cs.problems) if cs is not None else []
            for a, b in ins.pairs:
                o = mk("swap", [a, b], f"swap {a},{b}", v.pos_before.get(a), at=tuple(ins.at))
                mine = [x for x in bad if x.startswith(f"swap {a},{b}:") or x.startswith("swap at ")]
                if mine:
                    also(o, misplaced=True, chain_problem="; ".join(mine))
        elif ins.type == "gate":
            declared = tuple(ins.sites)
            # a frame change and an identity are no pulse: no laser reaches the ion
            pulse = ins.gate not in ("VZ", "I")
            reach = dict(zip(laser_operands(ins), cs.patterns)) if cs is not None else {}
            for operands in iter_operands(ins):
                site = v.pos_before.get(operands[0])
                if len(operands) == 2:
                    o = mk("gate2", operands, f"{ins.gate or 'gate'} {operands[0]},{operands[1]}", site,
                           gate=ins.gate, declared_sites=declared, laser=True,
                           pattern=reach.get(tuple(operands)))
                    hk = before
                    for i in operands:
                        heat.setdefault(ion(i), {})[hk] = float(v.quanta.get(i, 0.0))
                else:
                    o = mk("gate1", operands, f"{ins.gate or 'gate'} {operands[0]}", site,
                           gate=ins.gate, declared_sites=declared, laser=pulse,
                           pattern=reach.get(tuple(operands)))
                wrong = _misstated(o, ins)
                if wrong is not None:
                    also(o, misplaced=True, chain_problem=wrong)
        elif ins.type in ("measure", "reset"):
            reach = dict(zip(laser_operands(ins), cs.patterns)) if cs is not None else {}
            for i in ins.ions:
                o = mk(ins.type, [i], f"{ins.type} {i}", v.pos_before.get(i), laser=True,
                       pattern=reach.get((i,)))
                wrong = _misstated(o, ins)
                if wrong is not None:
                    also(o, misplaced=True, chain_problem=wrong)
        elif ins.type == "cool":
            cooled = ins.ions or (tuple(v.pos_before) if ins.broadcast else ())
            o = mk("cool", cooled, "cool" + (" all" if not ins.ions else " " + ",".join(ins.ions[:4])))
            if bgv is not None and bgv.role == "opens":
                also(o, background=True, closed_by=bgv.closed_by)
                o.text += " in background"
                if bgv.reasons():
                    also(o, malformed=True, background_problem="; ".join(bgv.reasons()))
                open_cool[:] = [o]
        if bgv is not None and bgv.role == "under":
            for o in ops[first_op:]:
                why = None
                reached = [str(i.id) for i in o.ions if i.id in bgv.ions]
                entered = [str(s.id) for s in o.path if s.id in bgv.sites]
                if o.kind == "cool":
                    why = (f"a cooling starts before a barrier has closed the background cooling "
                           f"#{bgv.cool}")
                elif reached:
                    why = (f"{o.text or o.kind} reaches {', '.join(reached[:4])}, which cooling "
                           f"#{bgv.cool} is still cooling in the background")
                elif entered:
                    why = (f"{o.text or o.kind} enters {', '.join(entered[:4])}, where cooling "
                           f"#{bgv.cool} is still cooling an ion in the background")
                if why is not None:
                    also(o, malformed=True, background_problem=why)
        elif bgv is not None and bgv.role == "closes" and open_cool:
            # the cooling ends here: it lasted from its own step to the end of this wait
            open_cool[0].end = after
            open_cool[0].t1 = t1
            also(open_cool[0], closed_at_step=k)
            st["closes"] = open_cool[0]
            del open_cool[:]
        steps.append(st)
        t = t1
        if budget_known is None:
            budget_known = v.gate_budget()

    res = replay(prog, arch, model, check_rules=False, keep_cycles=True,
                 rule_config=rule_config, on_cycle=take)

    exe = Execution(kind="programme", hardware=hw, ions=sorted(ions_seen.values()), ops=ops,
                    instants=instants, instant_time=times, occupancy=occ, position=pos,
                    hops=hops, steps=steps, heat=heat,
                    circuit=list(circuit) if circuit is not None else None,
                    name=getattr(prog, "name", ""))
    from ..verify.replay import conveyed_paths
    # the slots a conveyor carries ions through (`rotated`): a bend is not one
    exe.facts["rotated_nodes"] = frozenset(
        Site(n) for lid in conveyed_paths(prog, arch) if lid in dev.loops for n in dev.loop_slots(lid))
    if bends and any(n in bends for ins in prog.instructions if ins.type == "init"
                     for n in ins.placement.values()):
        exe.facts["malformed_start"] = True
    exe.facts["exchange_instants"] = frozenset(exchange_instants)
    exe.facts["assumed"] = list(res.assumed)
    if entered.keys():
        exe.timelines["entered"] = entered
    exe.facts["heat_budget"] = budget_known if budget_known is not None else float("inf")
    exe.facts["models_heating"] = bool(getattr(model, "models_heating", False))
    exe.facts["computes_circuit"] = computes_circuit
    if check_metrics:
        rep, _ = verify_metrics(prog, res, model_name=getattr(model, "name", None))
        if rep.get("skipped"):
            exe.facts["claims_skipped"] = rep["skipped"]
        else:
            exe.facts["claims"] = [Claim(lbl, rep["claims"][lbl], rep["replayed"][lbl])
                                   for lbl in rep.get("checked", ())
                                   if rep["claims"].get(lbl) is not None]
            # the per-batch and per-instruction annotations, through the same comparison
            for c in prog.meta.get("batch_claims", ()):
                got = res.per_batch.get(c["batch"])
                for f in ("cost", "steps", "contacts"):
                    exe.facts["claims"].append(Claim(f"{f} of batch {c['batch']}", c[f],
                                                     None if got is None else got[f]))
    else:
        exe.facts["claims_skipped"] = "the programme's own figures were not checked"
    exe.facts["replay"] = res
    exe.facts["program_meta"] = dict(getattr(prog, "meta", None) or {})
    return exe
