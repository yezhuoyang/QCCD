"""The replay engine: execute a TSIR program against an architecture and a cost model.

This is the piece everything else is measured against.  Its contract is narrow on
purpose:

* it owns **no** cost knowledge -- every number comes from the `CostModel` handed to it,
  which is why the identical program can be replayed under the deck's model (M1) and
  under the corrected one (M2) with every difference attributable to the model;
* it owns **no** schedule knowledge -- instructions execute in list order, each
  atomically, and `t0`/`t1` are computed, so a claimed annotation is always a *claim*
  that R9 gets to falsify;
* it carries per-ion `n-bar` **by component** -- shuttle, junction, split/merge, gate,
  anomalous -- because a single opaque total cannot be checked against a published
  budget, and PLAN §0.4's budget is stated as three named components.

Aggregation inside one cycle: `cost` sums over participants, `depth` and duration take
the maximum, and heating accrues per ion.  That is the deck's own rule ("one rigid hop
takes the maximum primitive edge depth used by any moving ion in that hop") and it is
also what a broadcast-wired machine physically does.
"""

from __future__ import annotations

import inspect
from collections import Counter
from dataclasses import dataclass, field
from typing import Callable, Mapping, Sequence

from ..arch import Architecture
from ..cost.models import QUANTA_COMPONENTS, Charge, CostModel
from ..ir.tsir import C2LR_TEMPLATES, TSIR, Instruction, Participant, iter_operands, iter_pairs
from .c2lr import StepError as _C2LRError, tracker_for, why_not_c2lr as _not_c2lr
from .chains import Chains, ChainStep, passing
from .rules import (Background, CycleView, ResolvedMove, RuleReport, check_cycle, conveyor_nodes,
                    rails_to_loop)

__all__ = ["ReplayResult", "CycleRecord", "replay", "ReplayError", "bend_vias", "background_spans"]


class ReplayError(RuntimeError):
    """The program is not executable at all (unknown ion, no such segment, ...)."""


@dataclass(slots=True)
class CycleRecord:
    """A compact per-cycle trace entry.  ~40 bytes of state, not a full snapshot."""

    instr_id: int
    type: str
    cls: str | None
    t0: float
    t1: float
    cost: float
    depth: int
    n_participants: int
    batch: object = None


@dataclass
class ReplayResult:
    arch_name: str
    program_name: str
    model: Mapping
    total_cost: float = 0.0
    total_steps: int = 0
    total_us: float = 0.0
    quanta_components: dict[str, float] = field(default_factory=dict)
    per_ion_quanta: dict[str, dict[str, float]] = field(default_factory=dict)
    junction_transits: Counter = field(default_factory=Counter)
    junction_transits_by_node: Counter = field(default_factory=Counter)
    moves_per_ion: Counter = field(default_factory=Counter)
    gates_per_ion: Counter = field(default_factory=Counter)
    n_gates: int = 0
    #: single-qubit gates, counted apart from `n_gate_pairs` because they are priced
    #: from a different primitive (`1q_gate`, not `ms_gate`)
    n_1q_gates: int = 0
    n_gate_pairs: int = 0
    n_measure: int = 0
    n_reset: int = 0
    gate_error_sum: float = 0.0
    gate_quanta_sum: float = 0.0
    max_gate_quanta_seen: float = 0.0
    #: G1: how many ions shared the trap at each two-qubit gate -- the same quantity R13
    #: caps at 15.  Histogram rather than a mean, because the mean of a distribution that
    #: is 99 % twos hides the tail that the chain-length term is about.
    chain_len_at_gate: Counter = field(default_factory=Counter)
    us_by_type: dict[str, float] = field(default_factory=dict)
    us_by_class: dict[str, float] = field(default_factory=dict)
    cost_by_class: dict[str, float] = field(default_factory=dict)
    steps_by_class: dict[str, int] = field(default_factory=dict)
    hops_by_class: dict[str, int] = field(default_factory=dict)
    cycles: list[CycleRecord] = field(default_factory=list)
    per_batch: dict[object, dict[str, float]] = field(default_factory=dict)
    rules: RuleReport = field(default_factory=RuleReport)
    peak_quanta: float = 0.0
    peak_quanta_ion: str | None = None
    final_positions: dict[str, str] = field(default_factory=dict)
    #: per-ion n-bar as the program ends -- what a cool zeroed stays zeroed here,
    #: unlike `per_ion_quanta`, which is the lifetime deposit and never comes down
    final_quanta: dict[str, float] = field(default_factory=dict)
    #: the order of every chain as the program ends, from each site's position 1
    #: (`qccd.verify.chains`)
    final_chains: dict[str, list[str]] = field(default_factory=dict)
    #: the steps whose physics the source did not demonstrate, in words -- on a C2LR device
    #: the two-pair checkerboard swap-or-stay steps (docs/c2lr.md); empty everywhere else
    assumed: list[str] = field(default_factory=list)

    # ---------------------------------------------------------------- views

    def total_quanta(self) -> float:
        return sum(self.quanta_components.values())

    def mean_quanta_per_ion(self, ions: Sequence[str] | None = None) -> dict[str, float]:
        names = list(ions) if ions is not None else list(self.per_ion_quanta)
        if not names:
            return {}
        out: dict[str, float] = {c: 0.0 for c in QUANTA_COMPONENTS}
        for ion in names:
            for c, val in self.per_ion_quanta.get(ion, {}).items():
                out[c] = out.get(c, 0.0) + val
        return {c: v / len(names) for c, v in out.items()}

    def metrics(self) -> dict:
        return {
            "total_cost": self.total_cost,
            "total_steps": self.total_steps,
            "runtime_us": self.total_us,
            "total_quanta": self.total_quanta(),
            "peak_quanta": self.peak_quanta,
            "n_cycles": len(self.cycles),
            "n_gate_pairs": self.n_gate_pairs,
            "gate_error_sum": self.gate_error_sum,
            "max_gate_quanta_seen": self.max_gate_quanta_seen,
            "chain_len_at_gate": {str(k): v for k, v in sorted(self.chain_len_at_gate.items())},
        }


def bend_vias(dev, loop_id: str, step: int) -> dict[str, tuple[str, ...]]:
    """`{slot: the rails one slot of rotation carries its ion along}`, for every slot of the
    loop whose next slot in direction `step` (+1 or -1) lies beyond a bend.

    A bend (`Device.is_bend`) is passed, never landed on, so the ion on the slot before a
    junction corner travels `Device.slot_walk` -- slot, corner, slot -- in one cycle, and
    the replay prices and judges that walk rail by rail, exactly as it does any participant
    whose `via` names several rails.  A slot whose next slot is the next node is absent:
    the replay resolves that one rail itself, so a loop with no bend on it -- every loop
    written before junction corners -- gets `{}` and its participants are what they were.
    """
    loop = dev.loops[loop_id]
    seq = loop.nodes
    k = len(seq)
    out: dict[str, tuple[str, ...]] = {}
    for i, node in enumerate(seq):
        j = i + step
        if dev.is_bend(node) or not (loop.closed or 0 <= j < k) or not dev.is_bend(seq[j % k]):
            continue
        walk = dev.slot_walk(loop_id, node, step)
        if not loop.closed and (seq.index(walk[-1]) - i) * step <= 0:
            continue                  # an open path's walk ran off its end: no next slot
        out[node] = tuple(dev.segment_between(a, b).id for a, b in zip(walk, walk[1:]))
    return out


def _resolve_participants(
    arch: Architecture, instr: Instruction, pos: Mapping[str, str]
) -> list[list[Participant]]:
    """Return the sub-cycles of an instruction, each a list of participants.

    A `loop_shift` template with `|delta| > 1` decomposes into `|delta|` unit sub-cycles;
    each is a real machine cycle with its own depth, duration and rule check.  A unit
    shift moves every ion one SLOT (`Device.shift_map`); an ion whose next slot lies beyond
    a bend carries the rails of the walk round it as its `via` (`bend_vias`).
    """
    if instr.template:
        kind = instr.template.get("kind")
        if kind in C2LR_TEMPLATES:
            # expanded from the device by `replay` itself (`qccd.verify.c2lr`), which needs the
            # two-crystal state of every leg as well as the positions
            raise ReplayError(f"instruction {instr.id}: a {kind} step is expanded by the replay "
                              f"from the machine's matching, not from positions alone")
        if kind != "loop_shift":
            raise ReplayError(f"unknown movement template kind {kind!r}")
        loop_id = str(instr.template["loop"])
        delta = int(instr.template["delta"])
        if loop_id not in arch.device.loops:
            raise ReplayError(f"template references unknown loop {loop_id!r}")
        if delta == 0:
            # a zero-hop rotation is a real (if degenerate) cycle: record it with no
            # participants so its cost/step claims are still exposed to R9 rather than
            # being waved through by an instruction that produced no trace at all
            return [[]]
        step = 1 if delta >= 0 else -1
        sub: list[list[Participant]] = []
        live = dict(pos)
        vias: dict[str, tuple[str, ...]] | None = None
        for _ in range(abs(delta)):
            shift = arch.device.shift_map(loop_id, step)   # raises first on an open loop
            if vias is None:
                vias = bend_vias(arch.device, loop_id, step)
            here: dict[str, str] = {}
            for ion, node in live.items():
                if node in shift:
                    here[ion] = shift[node]
            sub.append(
                [
                    Participant(ion=ion, src=live[ion], dst=dst, via=vias.get(live[ion], ()))
                    for ion, dst in sorted(here.items())
                ]
            )
            live.update(here)
        return sub
    return [list(instr.participants)]


def _segments_for(arch: Architecture, p: Participant) -> list:
    if p.via:
        return [arch.device.segments[s] for s in p.via]
    try:
        return [arch.device.segment_between(p.src, p.dst)]
    except KeyError as exc:
        raise ReplayError(f"ion {p.ion}: {exc}") from None


#: the order the derived primitives are charged in, whatever produced them
_ENTAIL_ORDER = ("split", "merge")


def move_entails(declared: Sequence[str], sub: Sequence[Participant], occ: Mapping[str, int],
                 routes: Sequence[Sequence], conveyor,
                 rails: Mapping[str, int]) -> list[tuple[tuple[str, ...], tuple[str, ...]]]:
    """What each move of one cycle splits and merges -- from what it DOES, not what its class
    is called (#16, #17).

    The class's `entails` was the only source, so a move the class did not declare paid for
    nothing: the router's `shuttle` took an ion out of a chain and into another and charged
    neither, and a machine that deleted its `dock`/`undock` classes docked through `shuttle`
    and dropped the split, the merge and the cooling they force.  Three sources now, and a
    move pays each primitive at most once:

    - the class, as before: a declared dock still costs what it always has;
    - the path: a hop across a spur off a CONVEYOR -- a rail on no named path from a node of a
      closed loop (`conveyor_nodes`) to a dead end, a node with exactly one rail to it
      (`rails`; a chord is a translation here as in R22, #18) -- lifts an ion out of the
      conveyor's moving potential into a separate trap, which is a dock -- split and merge --
      whatever the class is called (`Architecture.entails` explains why that is a property of
      the motion, even for a lone ion).  Off an OPEN path it is not: a road is not a moving
      potential, and a lone ion stepping from it into a stub (a gadget's port) is transport,
      priced by the chains like any other move (qccd-12's channel leaf paid 320 us for it);
    - the chains: an ion leaves a site where ions stay behind or go elsewhere (a split), or
      arrives where ions stay or others arrive from elsewhere (a merge).  Ions that leave
      one site for one destination together are one chain moving whole, which is why a
      rotation -- every slot moving with the potential into a slot vacated in the same
      cycle -- still costs neither.

    `occ` is the occupancy BEFORE the cycle; `routes[k]` is the route of `sub[k]`.  Returns,
    aligned with `sub`, `(priced, judged)`: what the move is charged, and what R14 judges --
    the CLASS's declaration alone, exactly as before #16.  R14 asks whether the ion was at the
    end of its chain, and the replay does not track chain order: its test is "a chain of more
    than two", sound only where the declared docks go into traps of capacity <= 2.  A split
    read off the path or the chains is charged, but judged by that test it refuses legal
    moves: a gadget door holds a bundle of nine and feeds the ring one ion at a time from the
    end facing it.  Judging every split honestly needs chain order (#22).
    """
    leaving = Counter(p.src for p in sub)
    arriving = Counter(p.dst for p in sub)
    together = Counter((p.src, p.dst) for p in sub)
    out: list[tuple[tuple[str, ...], tuple[str, ...]]] = []

    def ordered(need: set) -> tuple[str, ...]:
        return tuple(w for w in declared if w in need) + tuple(
            w for w in _ENTAIL_ORDER if w in need and w not in declared)

    judged = tuple(declared)
    for p, route in zip(sub, routes):
        need = set(declared)
        if p.src != p.dst:
            n = together[(p.src, p.dst)]
            if occ.get(p.src, 0) > n:
                need.add("split")
            if occ.get(p.dst, 0) - leaving.get(p.dst, 0) > 0 or arriving[p.dst] > n:
                need.add("merge")
            for s in route:
                a, b = s.ends
                if s.loop is None and (a in conveyor) != (b in conveyor) \
                        and rails.get(b if a in conveyor else a, 0) == 1:
                    need.update(_ENTAIL_ORDER)
                    break
        out.append((ordered(need), judged))
    return out


def _accepts_chain(fn) -> bool:
    """Does this cost-model method take G1's `n_chain` argument?

    `False` for anything written against the pre-G1 signature, and `False` when the
    signature cannot be read at all (a C extension, a callable object) -- because the
    safe default is the argument the method definitely has, not the one it might.
    A `**kwargs` catch-all counts as accepting it.
    """
    if fn is None:
        return False
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):          # pragma: no cover - unreadable signature
        return False
    return "n_chain" in params or any(
        p.kind is inspect.Parameter.VAR_KEYWORD or p.kind is inspect.Parameter.VAR_POSITIONAL
        for p in params.values()
    )


def _moves_a_path(spec: Mapping) -> bool:
    """Whether a movement class is a shift along a named path (a loop, or "rail")."""
    return spec.get("type") == "shift" and spec.get("orbit") not in (None, "any", "spurs")


def conveyed_paths(prog: TSIR, arch: Architecture) -> frozenset[str]:
    """The named loops and open paths this programme moves as a conveyor (R23's exemption).

    A conveyor carries every ion on it through every slot, so a slot where three rails meet
    is not a place a router chose to park an ion.  Two spellings of a conveyor step: the
    rotation template (`loop_shift`), and a transport cycle that moves EVERY ion standing on
    one named path along it, with a shift class the machine declares for a path (its
    `orbit` names a loop or "rail", not "any" or "spurs") -- the conveyor rails of a
    transversal-CNOT station, say, whose sites each have a rung to a gate trap and so meet
    three rails.  One ion shuttled along a loop past others is not a conveyor step, and
    neither is an odd-even sort, which moves pairs.
    """
    dev = arch.device
    out: set[str] = set()
    pos: dict[str, str] = {}
    for ins in prog.instructions:
        if ins.type == "init":
            pos.update(ins.placement)
            continue
        if ins.type != "simd":
            continue
        tpl = ins.template or {}
        if tpl.get("kind") == "loop_shift":
            loop = str(tpl.get("loop"))
            out.add(loop)
            delta = int(tpl.get("delta", 0) or 0)
            if loop in dev.loops and delta:
                step = 1 if delta > 0 else -1
                for _ in range(abs(delta)):
                    shift = dev.shift_map(loop, step)
                    pos = {i: shift.get(n, n) for i, n in pos.items()}
            continue
        parts = ins.participants
        if parts and ins.cls:
            try:
                spec = arch.simd_class(ins.cls)
            except KeyError:
                spec = {}
            # ONE loop a cycle on a planar machine, under a class that moves a path.
            groups = [list(parts)] if _moves_a_path(spec) else []
            if dev.dim == 3 and len(dev.layers) > 1 and not arch.broadcast_per_loop:
                # ONE WAVEFORM A LAYER.  On a machine built in layers a cycle is a waveform in
                # each layer, and the instruction names one class for them all.  So the same
                # test is made a layer at a time, on the moves that stay in that layer, when
                # the machine declares a class that moves a path: a loop may turn in one
                # layer beside a hop between two others, or beside a loop in another layer.
                groups = []
                if _moves_a_path(spec) or any(_moves_a_path(c) for c in arch.simd_classes.values()):
                    by_layer: dict = {}
                    for q in parts:
                        if dev.layer_of(q.src) == dev.layer_of(q.dst):
                            by_layer.setdefault(dev.layer_of(q.src), []).append(q)
                    groups = list(by_layer.values())
            elif arch.broadcast_per_loop:
                # ONE WAVEFORM A LOOP, on a machine that declares a broadcast for each closed
                # loop (`Architecture.broadcast_per_loop`).  A cycle may turn several loops,
                # each on its own waveform, so the same test is made a loop at a time, on the
                # moves that stay on that loop: a loop turns as a conveyor beside another that
                # turns the other way, or beside ions that dock from a third.
                groups = []
                if _moves_a_path(spec) or any(_moves_a_path(c) for c in arch.simd_classes.values()):
                    by_loop: dict = {}
                    for q in parts:
                        try:
                            on = {seg.loop for seg in _segments_for(arch, q)}
                        except (KeyError, ReplayError):
                            continue
                        if len(on) == 1 and None not in on:
                            by_loop.setdefault(next(iter(on)), []).append(q)
                    groups = list(by_loop.values())
            for moving in groups:
                loops: set = set()
                for p in moving:
                    try:
                        loops.update(seg.loop for seg in _segments_for(arch, p))
                    except (KeyError, ReplayError):
                        loops.add(None)
                if len(loops) == 1 and None not in loops:
                    loop = str(next(iter(loops)))
                    if loop in dev.loops:
                        on = set(dev.loops[loop].nodes)
                        riders = {i for i, n in pos.items() if n in on}
                        if riders <= {p.ion for p in moving}:
                            out.add(loop)
        for p in parts:
            pos[p.ion] = p.dst
    return frozenset(out)


def recorded_advance(prog: TSIR) -> list[float] | None:
    """How far the shared clock advances during each instruction, in us, for a programme whose
    `meta.clock` is "recorded"; None for every other programme.

    Such a programme is several machines running side by side: its instructions are listed in
    the order they start, and carry the times they start and end at.  An instruction lasts,
    for the clock and for the ions that only wait, until the next one starts.  Adding up the
    instructions' own durations instead would time and heat 32 machines as if they took turns.
    The cycle records keep each instruction's own duration, so they overlap."""
    if (prog.meta or {}).get("clock") != "recorded":
        return None
    out, now, end = [], 0.0, 0.0
    for instr in prog.instructions:
        if instr.type != "init" and (instr.t0 is None or instr.t1 is None):
            raise ReplayError(f"instruction {instr.id}: a programme with a recorded clock gives every "
                              f"instruction its start and its end")
        start = max(now, (instr.t0 or 0) / 1000.0)
        end = max(end, (instr.t1 or 0) / 1000.0)
        if out:
            out[-1] = start - now
        out.append(0.0)
        now = start
    if out:
        out[-1] = max(0.0, end - now)
    return out


def background_spans(prog: TSIR) -> dict[int, tuple[Instruction, Instruction | None, tuple[Instruction, ...]]]:
    """The background coolings of a programme (`Instruction.background`, docs/tsir.md), keyed by
    `id()` of the cooling: `(the cooling, the barrier that closes it or None, the instructions that
    run under it)`.  A background cooling is closed by the next `barrier`; one written while
    another is still open opens nothing (it is read as an ordinary cooling, and R0 refuses it).
    Empty for every programme without one, which is what leaves all of them as they were."""
    out: dict[int, tuple] = {}
    opened, under = None, []
    for instr in prog.instructions:
        if opened is None:
            if instr.type == "cool" and instr.background:
                opened, under = instr, []
        elif instr.type == "barrier":
            out[id(opened)] = (opened, instr, tuple(under))
            opened = None
        else:
            under.append(instr)
    if opened is not None:
        out[id(opened)] = (opened, None, tuple(under))
    return out


def replay(
    prog: TSIR,
    arch: Architecture,
    model: CostModel,
    *,
    check_rules: bool = True,
    only_rules: Sequence[str] | None = None,
    keep_cycles: bool = True,
    probe: Callable[[Instruction, Mapping[str, float]], None] | None = None,
    rule_config: Mapping[str, object] | None = None,
    on_cycle: Callable[["CycleView"], None] | None = None,
) -> ReplayResult:
    """Execute `prog` and return everything the objective and the rules need.

    `probe(instruction, current_quanta)` is called immediately before each
    instruction, which is how the cooling pass reads the n-bar a cool is about to
    remove without the replay having to store a trace for every cycle.

    `on_cycle(view)` is called with the SAME `CycleView` the rule pass judges, before
    it is judged.  That is the whole point: anything derived from it -- the control
    record the page shows, say -- cannot disagree with the verifier, because it is
    looking at the same object.  The view is built for the rules anyway, so collecting
    is free and no second replay is needed.
    """
    res = ReplayResult(
        arch_name=arch.name, program_name=prog.name, model=model.describe()
    )
    res.quanta_components = {c: 0.0 for c in QUANTA_COMPONENTS}

    # G1 widened `gate` and `gate_error` with an `n_chain` argument.  A model written
    # before that -- and any subclass overriding the old three-argument `gate` -- must
    # keep working unchanged, so ask each method whether it accepts the argument rather
    # than assuming it does.  Passing it blind is what broke `test_review_regressions`'s
    # `HotGate`, and a user's own cost model would have broken the same way with no test
    # to catch it.  Probed once per replay, not once per gate.
    takes_chain = {name: _accepts_chain(getattr(model, name, None))
                   for name in ("gate", "gate_error")}

    pos: dict[str, str] = {}
    current: dict[str, float] = {}
    lifetime: dict[str, dict[str, float]] = {}
    occ: Counter[str] = Counter()
    conveyor = conveyor_nodes(arch.device)
    # how many rails join each node off a conveyor to one: 1 is a dead end, a spur (`move_entails`)
    rails = {n: rails_to_loop(arch.device, conveyor, n) for n in arch.device.nodes if n not in conveyor}
    t = 0.0
    anomalous_per_us = model.anomalous_per_us(arch)
    rule_config = dict(rule_config or {})
    # R23 exempts the slots of a loop the programme rotates, which is a fact about the whole
    # programme and has to be known before its first cycle is judged.
    rule_config.setdefault("rotated_loops", conveyed_paths(prog, arch))
    # On a C2LR device the two-crystal state of every leg is followed through the whole
    # programme (C1), and each cycle's account of it rides on its `CycleView`.  None on any
    # other device, where nothing below changes.
    c2lr = tracker_for(arch)
    # THE ORDER INSIDE EVERY CHAIN (`qccd.verify.chains`): part of the programme's semantics,
    # kept here so that every rule, the noise model and the page read one order.  Each cycle's
    # account of it rides on its view (`CycleView.chain`).
    chain_order = Chains(arch.device)
    # the trapping sites, where an ion carried through would pass the ions standing there (R44)
    trap_sites = frozenset(n.id for n in arch.device.nodes.values() if n.kind == "site")

    def _bump(ion: str, component: str, value: float) -> None:
        if value == 0.0:
            return
        slot = lifetime.setdefault(ion, {})
        slot[component] = slot.get(component, 0.0) + value
        now = current.get(ion, 0.0) + value
        current[ion] = now
        if now > res.peak_quanta:
            res.peak_quanta = now
            res.peak_quanta_ion = ion
        res.quanta_components[component] = res.quanta_components.get(component, 0.0) + value

    def _bump_all(component: str, value: float) -> None:
        """`_bump(ion, component, value)` for every ion in the machine, in their order: the same
        sums in the same order, without a call an ion (the background heating of every step)."""
        if value == 0.0:
            return
        peak, peak_ion = res.peak_quanta, res.peak_quanta_ion
        total = res.quanta_components.get(component, 0.0)
        for ion in pos:
            slot = lifetime.get(ion)
            if slot is None:
                slot = lifetime[ion] = {}
            slot[component] = slot.get(component, 0.0) + value
            now = current.get(ion, 0.0) + value
            current[ion] = now
            if now > peak:
                peak, peak_ion = now, ion
            total = total + value
        if pos:
            res.quanta_components[component] = total
        res.peak_quanta, res.peak_quanta_ion = peak, peak_ion

    # THE MERGE BEFORE THE COOL (qccd-physics@6, the paper's Fig. 3: a gate is cooled first when
    # either ion's n-bar exceeds 1, and on C2LR the n-bar the gate meets is after its leg's merge).
    # A broadcast cool whose `meta.c2lr_merge` is set merges the legs of the gate that follows it
    # (`meta.c2lr_merged`) before cooling: it lasts the merge's time and the cool's, and the gate
    # then pays only MS and split.  The merge's heat is the cool's to wipe.  A merged gate must
    # follow such a cool directly.
    merge_cool_pending = False
    recorded, clock = recorded_advance(prog), 0.0
    # BACKGROUND COOLING (`Instruction.background`, docs/tsir.md).  A background cooling starts
    # and the clock does not wait: the instructions after it run while it lasts, and the next
    # barrier closes it -- there the clock waits for whatever is left of the cooling's time, and
    # there the cooling takes effect (the n-bar of its ions is reset).  `bg` is the one open, or
    # None; `spans` is empty for a programme without one, and then nothing below runs.
    spans = background_spans(prog)
    if spans and recorded is not None:
        raise ReplayError("a programme with a recorded clock cannot hold a background cooling: "
                          "its times are stated, and a background cooling's are computed")
    bg: dict | None = None

    def _under(instr: Instruction, touched_ions=(), touched_nodes=(), what: str = "") -> Background:
        """This cycle's account of the cooling it runs under: what it does that the cooling does
        not allow -- reach an ion being cooled, or a site one of them stands in."""
        problems = []
        hit = [i for i in touched_ions if i in bg["ions"]]
        if hit:
            problems.append(f"{what or instr.type} reaches {', '.join(sorted(set(hit))[:4])}, which cooling "
                            f"#{bg['instr'].id} is still cooling in the background")
        nodes = [n for n in touched_nodes if n in bg["sites"]]
        if nodes and not hit:
            problems.append(f"{what or instr.type} enters {', '.join(sorted(set(nodes))[:4])}, where cooling "
                            f"#{bg['instr'].id} is still cooling an ion in the background")
        if instr.type == "cool":
            problems.append(f"a cooling starts before a barrier has closed the background cooling "
                            f"#{bg['instr'].id}")
        return Background("under", bg["instr"].id, bg["ions"], bg["sites"], bg["closed_by"],
                          tuple(problems))

    def _close(wait: float) -> float:
        """Close the open background cooling after the clock waited `wait` us for it: it takes
        effect here, and its record gets the time it lasted.  Returns how long it lasted."""
        lasted = bg["elapsed"] + wait
        for ion in bg["ions"]:
            current[ion] = 0.0
        if bg["record"] is not None:
            bg["record"].t1 = bg["t0"] + lasted
        return lasted

    # WHAT A HOP COSTS depends on the machine, the model and the hop alone (`CostModel.move`), and a
    # programme drives the same hops thousands of times: each is priced once in a replay.
    priced: dict[tuple, Charge] = {}

    def hop(seg, src: str, dst: str, entails: tuple[str, ...]) -> Charge:
        key = (seg.id, src, dst, entails)
        cost = priced.get(key)
        if cost is None:
            cost = priced[key] = Charge().then(model.move(arch, seg, src, dst, entails=entails))
        return cost

    leader = train = None
    for index, instr in enumerate(prog.instructions):
        t0 = t
        # a step that FOLLOWS (`meta.train`) is led by the transport step directly before it, and by no other
        leader, train = train, None
        advance = None if recorded is None else recorded[index]
        if advance is not None:
            if index:
                # every ion on the machine warmed while the shared clock came to this start
                t0 = t = clock = clock + recorded[index - 1]
                _bump_all("anomalous", anomalous_per_us * recorded[index - 1])
            if advance and instr.type in ("init", "barrier", "decode"):
                res.total_us += advance
                res.us_by_type[instr.type] = res.us_by_type.get(instr.type, 0.0) + advance
        if probe is not None:
            probe(instr, current)
        merged = bool((instr.meta or {}).get("c2lr_merged"))
        if merged and not (merge_cool_pending and instr.type == "gate"):
            raise ReplayError(f"instruction {instr.id}: a gate whose legs are merged (c2lr_merged) must "
                              f"directly follow a cool that merges them (c2lr_merge)")
        if instr.type not in ("decode", "barrier"):     # neither moves nor heats an ion
            merge_cool_pending = False

        # ---------------------------------------------------------- init
        if instr.type == "init":
            if bg is not None:
                raise ReplayError(f"instruction {instr.id}: an init under the background cooling "
                                  f"#{bg['instr'].id}, which no barrier has closed yet")
            placed_before = dict(pos)
            for ion, node in instr.placement.items():
                if node not in arch.device.nodes:
                    raise ReplayError(f"init places {ion} at unknown node {node!r}")
                # a later `init` that re-places an ion must vacate the node it was on,
                # or the occupancy counters leak a phantom ion that no later cycle can
                # ever clear and R1/R2/R13 start reading corrupted occupancies
                previous = pos.get(ion)
                if previous is not None:
                    occ[previous] -= 1
                    if occ[previous] <= 0:
                        del occ[previous]
                pos[ion] = node
                occ[node] += 1
                current[ion] = float(instr.quanta.get(ion, 0.0))
                if current[ion] > res.peak_quanta:      # an ion may start hotter than it ever gets
                    res.peak_quanta, res.peak_quanta_ion = current[ion], ion
                lifetime.setdefault(ion, {c: 0.0 for c in QUANTA_COMPONENTS})
            chain_order.start(instr.placement)
            if c2lr is not None:
                c2lr.init(placed_before, pos)
            res.cycles.append(
                CycleRecord(instr.id, "init", None, t0, t0, 0.0, 0, len(instr.placement),
                            instr.meta.get("batch"))
            )
            continue

        if instr.type == "barrier" and bg is not None:
            # THE BARRIER THAT CLOSES A BACKGROUND COOLING.  The clock waits here until the
            # cooling has lasted the machine's cooling time (nothing, if what ran under it took
            # longer), every ion warms through the wait as through any other, and then the
            # cooling takes effect.  The barrier is a cycle of its own here: the rules, the noise
            # and the page see the wait and where the cooling ends.
            wait = max(0.0, bg["us"] - bg["elapsed"])
            quanta_at_start = dict(current)
            if anomalous_per_us and wait:
                _bump_all("anomalous", anomalous_per_us * wait)
            lasted = _close(wait)
            res.total_us += wait
            res.us_by_type["cool"] = res.us_by_type.get("cool", 0.0) + wait
            res.us_by_class["cool"] = res.us_by_class.get("cool", 0.0) + wait
            if check_rules or on_cycle is not None:
                here, held = dict(pos), dict(occ)
                view = CycleView(
                    arch=arch, instr=instr, moves=(), pos_before=here, pos_after=here,
                    occ_before=held, occ_after=held, quanta=quanta_at_start, duration_us=wait,
                    config=rule_config,
                    background=Background("closes", bg["instr"].id, bg["ions"], bg["sites"], instr.id,
                                          waited_us=wait, lasted_us=lasted),
                )
                if on_cycle is not None:
                    on_cycle(view)
                if check_rules:
                    res.rules.extend(check_cycle(view, only_rules))
            if keep_cycles:
                res.cycles.append(CycleRecord(instr.id, "barrier", None, t0, t0 + wait, 0.0, 0, 0,
                                              instr.meta.get("batch")))
            bg = None
            t = t0 + wait
            continue

        if instr.type == "barrier":
            res.cycles.append(
                CycleRecord(instr.id, "barrier", None, t0, t0, 0.0, 0, 0,
                            instr.meta.get("batch"))
            )
            continue

        if instr.type == "decode":
            # THE DECODER WORKS ALONGSIDE THE IONS.  A decode sends measured outcomes to the
            # classical processor and moves no ion, heats none, occupies no site and holds
            # no rail, so on the machine's clock it takes no time: the next instruction
            # starts when the ions are ready, exactly as if the line were not there.  Its
            # classical latency is real and is drawn and budgeted by the QEC-cycle layer
            # (`qccd.analysis.feedback`); charging it here would move every board's
            # runtime for a cost the ions never pay.  No rule sees it, because there is
            # nothing on the device for a rule to judge.
            res.cycles.append(
                CycleRecord(instr.id, "decode", None, t0, t0, 0.0, 0, 0,
                            instr.meta.get("batch"))
            )
            continue

        # ---------------------------------------------------------- transport
        if instr.type == "simd":
            declared = arch.entails(instr.cls) if instr.cls else ()
            kind = (instr.template or {}).get("kind")
            # A C2LR template is expanded HERE, from the device's matching and the legs' state
            # (`qccd.verify.c2lr`): the programme supplies the bits, the device the routes.
            # Its price is one primitive per step, not a shuttle and a crossing per rail.
            c2lr_step = None
            if kind in C2LR_TEMPLATES:
                if c2lr is None:
                    raise ReplayError(f"instruction {instr.id}: a {kind} step needs a C2LR "
                                      f"machine; {_not_c2lr(arch)}")
                try:
                    c2lr_step, _ = c2lr.expand(instr, pos)
                except _C2LRError as exc:
                    raise ReplayError(str(exc)) from None
                try:
                    mover_c, stayer_c = model.c2lr_step(arch, kind)
                except KeyError as exc:
                    raise ReplayError(f"instruction {instr.id}: {exc.args[0]}; the machine "
                                      f"prices no {kind} step") from None
                subs = [list(c2lr_step.participants)]
                if c2lr_step.assumed:
                    res.assumed.append(
                        f"instruction {instr.id}: swap-or-stay {c2lr_step.variation.label} -- "
                        f"two pairs crossing one junction at once, not demonstrated in "
                        f"arXiv:2403.00756 (assumed)")
            else:
                subs = _resolve_participants(arch, instr, pos)
            for sub in subs:
                pos_before = dict(pos)
                occ_before = Counter(occ)
                moves: list[ResolvedMove] = []
                transits: Counter[str] = Counter()
                cycle_cost = 0.0
                cycle_depth = 0
                cycle_us = 0.0
                per_ion_charge: dict[str, Charge] = {}
                for p in sub:
                    if pos.get(p.ion) != p.src:
                        raise ReplayError(
                            f"instruction {instr.id}: ion {p.ion} declared at {p.src} "
                            f"but is at {pos.get(p.ion)}"
                        )
                routes = [_segments_for(arch, p) for p in sub]
                moved = chain_order.move([(p.ion, p.src, p.dst, segs[0].id if segs else None,
                                      segs[-1].id if segs else None) for p, segs in zip(sub, routes)])
                claimed = [f"{p.ion} {p.src}->{p.dst} states positions {list(p.at)}, the chains give "
                           f"{list(moved['at'][p.ion])}" for p in sub
                           if getattr(p, "at", None) is not None and p.ion in moved["at"]
                           and tuple(p.at) != tuple(moved["at"][p.ion])]
                # every ion the step carries past another (R44): along a rail the other way, or
                # through a trap where an ion stays
                movers = {p.ion for p in sub}
                hops_of = []
                for p, segs in zip(sub, routes):
                    node_, hops = p.src, []
                    for seg in segs:
                        nxt_ = seg.other(node_)
                        hops.append((seg.id, node_, nxt_))
                        node_ = nxt_
                    hops_of.append((p.ion, hops))
                # who stands where a mover's route runs THROUGH, which is all `passing` asks of
                # it: most steps run through no trap, and then no ion of the machine is read
                through = {b for _, hops in hops_of for _, _, b in hops[:-1]} & trap_sites
                standing: dict[str, list[str]] = {}
                if through:
                    for ion_, here_ in pos_before.items():
                        if here_ in through and ion_ not in movers:
                            standing.setdefault(here_, []).append(ion_)
                chain_step = ChainStep(from_inside=tuple(moved["from_inside"]), moved=moved["at"],
                                       problems=tuple(claimed),
                                       passed=passing(hops_of, standing, trap_sites))
                implied = (move_entails(declared, sub, occ, routes, conveyor, rails)
                           if c2lr_step is None else [((), ())] * len(sub))
                for p, segs, (entails, judged) in zip(sub, routes, implied):
                    charge = Charge() if c2lr_step is None else mover_c
                    node = p.src
                    # `entails` (split at the source, merge at the destination; see
                    # `move_entails` for where they come from) belongs to the MOVE, not to
                    # each segment of the route: one dock is one split plus one merge
                    # however long the spur is.  Charge it once, on the first segment.
                    for i, seg in enumerate(segs):
                        nxt = seg.other(node)
                        if c2lr_step is None:
                            cost = hop(seg, node, nxt, entails if i == 0 else ())
                            charge = cost if i == 0 else charge.then(cost)
                        moves.append(
                            ResolvedMove(p.ion, node, nxt, seg, judged)
                        )
                        if arch.device.degree(nxt) >= 3:
                            res.junction_transits[p.ion] += 1
                            res.junction_transits_by_node[nxt] += 1
                        node = nxt
                    if node != p.dst:
                        raise ReplayError(
                            f"instruction {instr.id}: ion {p.ion} `via` ends at {node}, "
                            f"not the declared {p.dst}"
                        )
                    # every node the path entered except the last is passed THROUGH,
                    # and a site with no room to spare there is a roadblock (R1)
                    for m in moves[-len(segs):][:-1]:
                        transits[m.dst] += 1
                    per_ion_charge[p.ion] = charge
                    cycle_cost += charge.cost
                    cycle_depth = max(cycle_depth, charge.depth)
                    cycle_us = max(cycle_us, charge.us)
                    res.moves_per_ion[p.ion] += 1
                if c2lr_step is not None:
                    # one waveform: the step lasts the primitive's time even if nothing
                    # moves, and every other crystal on the device plays it too (C9)
                    cycle_us = max(mover_c.us, stayer_c.us)
                    cycle_depth = max(mover_c.depth, stayer_c.depth)
                    for ion in c2lr_step.stayers:
                        per_ion_charge.setdefault(ion, stayer_c)
                    if c2lr_step.kind == "reorder_or_not":
                        for ion in c2lr_step.reversed:
                            per_ion_charge[ion] = mover_c
                        cycle_cost = mover_c.cost * len(c2lr_step.reversed)

                # keyed by ion: a program that lists one ion twice in a cycle is
                # illegal (R8 reports it), but it must not be able to corrupt the
                # occupancy counters on the way to being reported
                final = {p.ion: p.dst for p in sub}
                for ion, dst in final.items():
                    here = pos[ion]
                    occ[here] -= 1
                    if occ[here] <= 0:
                        del occ[here]
                    pos[ion] = dst
                for dst in final.values():
                    occ[dst] += 1

                for ion, charge in per_ion_charge.items():
                    for comp, val in charge.quanta.items():
                        _bump(ion, comp, val)
                own_us = cycle_us                   # what the cycle itself takes
                nodes = [sub[0].src] + [b for _, _, b in hops_of[0][1]] if len(sub) == 1 else None
                sets_off = None
                if (instr.meta or {}).get("train") == "follow":
                    # A FOLLOWING STEP (a train through a junction).  Its ion sets off one following time
                    # after the ion of the step before it did, and travels behind it along that ion's own
                    # route, from the site next behind: the two are on the move together, so the clock
                    # advances only by what this step ends later than that one.  It is replayed and judged
                    # as the lone step it is, AFTER the one before: one ion in the junction at a time (R2)
                    # is then a matter of the following time (the ion ahead has left the junction before
                    # this one reaches it).  Only a machine that prices it (`primitives.train_follow`) plays it.
                    try:
                        spec = arch.primitives.scalar("train_follow")
                    except KeyError:
                        raise ReplayError(f"instruction {instr.id}: a following step (meta.train) needs a "
                                          f"machine that prices one (primitives.train_follow)") from None
                    if (leader is None or nodes is None or len(subs) != 1 or c2lr_step is not None
                            or advance is not None):
                        raise ReplayError(f"instruction {instr.id}: a following step is one ion's move, directly "
                                          f"after another ion's")
                    if nodes[1:] != leader["nodes"][:len(nodes) - 1]:
                        raise ReplayError(f"instruction {instr.id}: {sub[0].ion} follows only an ion that set off "
                                          f"from the next site, along that ion's own route and no further")
                    if not any(arch.device.degree(n) >= 3 for n in nodes[1:-1]):
                        raise ReplayError(f"instruction {instr.id}: a following step crosses a junction")
                    # never sooner than this ion's own first rail takes: the ion ahead has then left that
                    # rail's far end, whatever the pitch of the sites the train stood in
                    gap = max(float(spec["us"]), model.move(arch, routes[0][0], nodes[0], nodes[1], entails=()).us)
                    sets_off = leader["start"] + gap
                    cycle_us = max(0.0, sets_off + own_us - t0)
                if nodes is not None and len(subs) == 1 and c2lr_step is None and advance is None:
                    train = {"start": t0 if sets_off is None else sets_off, "nodes": nodes}
                if advance is not None:
                    cycle_us = advance / len(subs)
                elif anomalous_per_us and cycle_us:
                    _bump_all("anomalous", anomalous_per_us * cycle_us)
                under = None
                if bg is not None:
                    # a cycle that runs while a background cooling lasts
                    bg["elapsed"] += cycle_us
                    under = _under(instr, [p.ion for p in sub],
                                   [n for m in moves for n in (m.src, m.dst)], "a transport step")

                res.total_cost += cycle_cost
                res.total_steps += cycle_depth
                res.total_us += cycle_us
                key = instr.cls or "simd"
                res.cost_by_class[key] = res.cost_by_class.get(key, 0.0) + cycle_cost
                res.steps_by_class[key] = res.steps_by_class.get(key, 0) + cycle_depth
                res.hops_by_class[key] = res.hops_by_class.get(key, 0) + 1
                res.us_by_class[key] = res.us_by_class.get(key, 0.0) + cycle_us
                res.us_by_type[instr.type] = res.us_by_type.get(instr.type, 0.0) + cycle_us
                t1 = t0 + (own_us if sets_off is None else cycle_us)
                # every cycle on a C2LR device tells the tracker what it did, judged or not
                facts = c2lr_step if c2lr_step is not None else (
                    c2lr.observe(pos_before, pos, instr) if c2lr is not None else None)
                if check_rules or on_cycle is not None:
                    view = CycleView(
                        arch=arch,
                        instr=instr,
                        moves=tuple(moves),
                        pos_before=pos_before,
                        pos_after=dict(pos),
                        occ_before=dict(occ_before),
                        occ_after=dict(occ),
                        quanta=dict(current),
                        duration_us=cycle_us,
                        config=rule_config,
                        transits=dict(transits),
                        c2lr=facts,
                        chain=chain_step,
                        background=under,
                    )
                    if on_cycle is not None:
                        on_cycle(view)
                    if check_rules:
                        res.rules.extend(check_cycle(view, only_rules))
                if keep_cycles:
                    res.cycles.append(
                        CycleRecord(instr.id, "simd", instr.cls, t0, t1, cycle_cost,
                                    cycle_depth, len(sub), instr.meta.get("batch"))
                    )
                _accumulate_batch(res, instr, cycle_cost, cycle_depth, cycle_us, 0)
                t0 = t1
                t = t1
            continue

        # ---------------------------------------------------------- non-transport
        pos_before = dict(pos)
        occ_before = Counter(occ)
        charge = Charge()
        n_pairs = 0
        split_after: tuple | None = None
        # what the instruction reaches in the chains, read before it runs (a swap changes them)
        chain_step = chain_order.step(instr)
        if instr.type == "gate":
            pairs = list(iter_pairs(instr))
            n_pairs = len(pairs)
            # A gate instruction is either two-qubit (pairs) or single-qubit (one ion).
            # They are priced from different primitives, so they are counted separately
            # rather than folded together -- see `CostModel.gate_1q`.
            singles = [o[0] for o in iter_operands(instr) if len(o) == 1]
            if singles:
                charge = model.gate_1q(arch, instr.gate or "R", len(singles))
                res.n_1q_gates += len(singles)
                for a in singles:
                    res.gates_per_ion[a] += 1
            else:
                # G1: how many ions share the trap, which is what R13 caps at 15 and what
                # the chain-length term of the gate model reads.  A gate instruction can
                # hold several pairs in several traps; its DURATION is set by the longest
                # chain involved, because the cycle ends when its slowest gate does.
                chains = [occ_before.get(pos_before[a], 0) for a, b in pairs]
                longest = max(chains) if chains else None
                charge = (model.gate(arch, instr.gate or "MS", n_pairs, longest)
                          if takes_chain["gate"]
                          else model.gate(arch, instr.gate or "MS", n_pairs))
                if c2lr is not None:
                    # C2LR: the two crystals of a leg sit in two wells after an enter (C1), so
                    # the gate is merge, MS, split.  The merge's heat is deposited BEFORE the
                    # n-bar is read below, because that is the n-bar the MS gate sees -- the one
                    # R7 bounds and R16 prices; the split's lands after the gate.
                    in_leg = sorted({i for a, b in pairs
                                     if pos_before.get(a) == pos_before.get(b)
                                     and pos_before.get(a) in c2lr.legs for i in (a, b)})
                    if in_leg:
                        merge_c, split_c = model.c2lr_gate(arch)
                        if merged:
                            # merged by the cool before it, which also took the merge's time
                            merge_c = Charge()
                        for ion in in_leg:
                            for comp, val in merge_c.quanta.items():
                                _bump(ion, comp, val)
                        charge = Charge(cost=merge_c.cost + charge.cost + split_c.cost,
                                        depth=merge_c.depth + charge.depth + split_c.depth,
                                        us=merge_c.us + charge.us + split_c.us,
                                        quanta=dict(charge.quanta))
                        split_after = (split_c, in_leg)
            res.n_gates += 1
            res.n_gate_pairs += n_pairs
            for a, b in pairs:
                res.gates_per_ion[a] += 1
                res.gates_per_ion[b] += 1
                # R16: gate error is a function of the accumulated quanta of the
                # participating ions at gate time, not a constant.  The hotter of the
                # two sets the pair's error, since both share the motional mode.  This
                # is the same n-bar R7 tests, by construction -- see `quanta_at_start`.
                nbar = max(current.get(a, 0.0), current.get(b, 0.0))
                # R6b puts both ions of a pair in ONE gate zone, so either one names the
                # chain.  Read it the way R13 does -- occupancy of the site before the
                # cycle -- so the error model and the rule that caps it cannot disagree.
                n_chain = occ_before.get(pos_before[a], 0)
                res.gate_error_sum += (
                    model.gate_error(arch, nbar, n_chain) if takes_chain["gate_error"]
                    else model.gate_error(arch, nbar)
                )
                res.gate_quanta_sum += nbar
                res.chain_len_at_gate[n_chain] += 1
                if nbar > res.max_gate_quanta_seen:
                    res.max_gate_quanta_seen = nbar
        elif instr.type == "swap":
            # A PHYSICAL SWAP: each pair, two neighbouring ions of one chain, exchange places.
            # Nobody changes site, so the replay's positions stand; WHERE in the chain is the
            # chain order's (`qccd.verify.chains`), which R0 holds the instruction to.  One
            # waveform: the step lasts one swap, and each ion of every pair takes its heat.  A
            # pair that is not two neighbours of one chain (two sites, say) is R0's to judge, as a
            # gate on two sites is R6b's: the replay goes on.
            for a, b in instr.pairs:
                for i in (a, b):
                    if i not in pos:
                        raise ReplayError(f"instruction {instr.id}: swap names unplaced ion {i!r}")
            try:
                charge = model.swap(arch, len(instr.pairs))
            except KeyError as exc:
                raise ReplayError(f"instruction {instr.id}: {exc.args[0]}") from None
            if c2lr is not None:
                # C2LR: two crystals sharing a leg sit in two wells (C1), so a swap there is merge,
                # swap, split, as a gate there is merge, MS, split: the merge's heat before, the
                # split's after, and both their times in the instruction's
                in_leg = sorted({i for a, b in instr.pairs
                                 if pos.get(a) == pos.get(b) and pos.get(a) in c2lr.legs for i in (a, b)})
                if in_leg:
                    merge_c, split_c = model.c2lr_gate(arch)
                    for ion in in_leg:
                        for comp, val in merge_c.quanta.items():
                            _bump(ion, comp, val)
                    charge = Charge(cost=merge_c.cost + charge.cost + split_c.cost,
                                    depth=merge_c.depth + charge.depth + split_c.depth,
                                    us=merge_c.us + charge.us + split_c.us,
                                    quanta=dict(charge.quanta))
                    split_after = (split_c, in_leg)
        elif instr.type in ("cool", "measure", "reset"):
            # named ions must exist, exactly as a transport participant must be where it
            # says it is -- otherwise a one-character typo surfaces as a bare KeyError
            # out of a rule instead of as an unexecutable program
            unknown = [i for i in instr.ions if i not in pos]
            if unknown:
                raise ReplayError(
                    f"instruction {instr.id}: {instr.type} names unplaced ion(s) "
                    f"{unknown[:5]}"
                )
            charge = {
                "cool": model.cool,
                "measure": model.measure,
                "reset": model.reset,
            }[instr.type](arch)
            if instr.type == "cool" and (instr.meta or {}).get("recool"):
                # A RE-COOL: the short cooling a machine gives a crystal it has just shifted, whole, to the
                # next zone (Helios: ~300 us after the four-ion shift, arXiv:2511.05465 Sec. II.3).  It
                # names its ions, is no background cooling, and only a machine that prices it
                # (`primitives.recool`) plays it.  Which ions may be re-cooled is a rule's business.
                try:
                    spec = arch.primitives.scalar("recool")
                except KeyError:
                    raise ReplayError(f"instruction {instr.id}: a re-cool (meta.recool) needs a machine that "
                                      f"prices one (primitives.recool)") from None
                if not instr.ions or instr.broadcast or instr.background:
                    raise ReplayError(f"instruction {instr.id}: a re-cool names its ions, and is neither a "
                                      f"broadcast nor a background cooling")
                charge = Charge(cost=0.0, depth=1, us=float(spec["us"]))
            if instr.type == "cool" and (instr.meta or {}).get("c2lr_merge"):
                if c2lr is None or not instr.broadcast:
                    raise ReplayError(f"instruction {instr.id}: a merging cool (c2lr_merge) needs a C2LR "
                                      f"machine and a broadcast cool")
                merge_c, _ = model.c2lr_gate(arch)
                charge = Charge(cost=merge_c.cost + charge.cost, depth=merge_c.depth + charge.depth,
                                us=merge_c.us + charge.us, quanta=dict(charge.quanta))
                merge_cool_pending = True
            if instr.type == "measure":
                res.n_measure += len(instr.ions)
            elif instr.type == "reset":
                res.n_reset += len(instr.ions)
        else:
            raise ReplayError(f"instruction {instr.id}: unknown type {instr.type!r}")

        # a background cooling opens here unless one is open already (then it is an ordinary
        # cooling under that one, which R0 refuses)
        opening = instr.type == "cool" and instr.background and bg is None
        if instr.type == "cool" and instr.background:
            if not instr.ions:
                raise ReplayError(f"instruction {instr.id}: a background cooling names its ions")
            if (instr.meta or {}).get("c2lr_merge"):
                raise ReplayError(f"instruction {instr.id}: a merging cool (c2lr_merge) cannot be a "
                                  f"background cooling")
        cycle_us = charge.us
        # the n-bar a rule sees for this instruction is the one at its START: R7 asks
        # what the ions are at *gate time*, and R16 evaluates the same gate's error, so
        # both read this snapshot rather than one before and one after the gate's own
        # anomalous heating
        quanta_at_start = dict(current)
        if charge.quanta:
            # `Charge.quanta` is keyed by QUANTA_COMPONENTS, never by ion.  A gate,
            # cool, measure or reset heats the ions it acts on (or every ion, for a
            # broadcast operation), so the component value is deposited on each of them.
            targets = list(instr.ions) or (
                [i for pair in iter_pairs(instr) for i in pair]
                if instr.type == "gate"
                else [i for pair in instr.pairs for i in pair]
                if instr.type == "swap"
                else list(pos)
            )
            for component, val in charge.quanta.items():
                for ion in targets:
                    _bump(ion, component, val)
        if split_after is not None:
            split_c, in_leg = split_after
            for ion in in_leg:
                for comp, val in split_c.quanta.items():
                    _bump(ion, comp, val)
        own_us = cycle_us
        if opening:
            cycle_us = 0.0                      # the clock does not wait for a background cooling
        elif advance is not None:
            cycle_us = advance
        elif anomalous_per_us and cycle_us:
            _bump_all("anomalous", anomalous_per_us * cycle_us)

        if instr.type == "cool":
            cooled = instr.ions if instr.ions else (tuple(pos) if instr.broadcast else ())
            if not cooled:
                raise ReplayError(
                    f"instruction {instr.id}: cool names no ions and is not broadcast"
                )
            if not opening:                     # a background cooling takes effect at its barrier
                for ion in cooled:
                    current[ion] = 0.0
        background = None
        if opening:
            span = spans[id(instr)]
            where = frozenset(pos[i] for i in instr.ions if i in pos)
            problems = []
            undeclared = sorted(n for n in where if not arch.can(n, "background_cool"))
            if span[1] is None:
                problems.append("a background cooling that no barrier closes before the programme ends")
            background = Background("opens", instr.id, frozenset(instr.ions), where,
                                    span[1].id if span[1] is not None else None, tuple(problems),
                                    tuple(undeclared))
        elif bg is not None:
            bg["elapsed"] += cycle_us
            background = _under(instr, list(instr.ions) or [i for o in iter_operands(instr) for i in o]
                                or [i for pr in instr.pairs for i in pr]
                                or (list(pos) if instr.type == "cool" else []))

        res.total_cost += charge.cost
        res.total_steps += charge.depth
        res.total_us += cycle_us
        res.us_by_type[instr.type] = res.us_by_type.get(instr.type, 0.0) + cycle_us
        res.us_by_class[instr.type] = res.us_by_class.get(instr.type, 0.0) + cycle_us
        t1 = t0 + own_us
        facts = c2lr.observe(pos_before, pos, instr) if c2lr is not None else None
        if check_rules or on_cycle is not None:
            view = CycleView(
                arch=arch,
                instr=instr,
                moves=(),
                pos_before=pos_before,
                pos_after=dict(pos),
                occ_before=dict(occ_before),
                occ_after=dict(occ),
                quanta=quanta_at_start,
                duration_us=cycle_us,
                config=rule_config,
                c2lr=facts,
                chain=chain_step,
                background=background,
            )
            if on_cycle is not None:
                on_cycle(view)
            if check_rules:
                res.rules.extend(check_cycle(view, only_rules))
        record = None
        if keep_cycles:
            record = CycleRecord(instr.id, instr.type, instr.cls, t0, t1, charge.cost,
                                 charge.depth, n_pairs, instr.meta.get("batch"))
            res.cycles.append(record)
        _accumulate_batch(res, instr, charge.cost, charge.depth, cycle_us, n_pairs)
        if opening:
            # open from here: the clock stays, and the cooling's record ends where its barrier
            # closes it (`_close`)
            bg = {"instr": instr, "ions": background.ions, "sites": background.sites,
                  "closed_by": background.closed_by, "us": own_us, "elapsed": 0.0, "t0": t0,
                  "record": record}
        else:
            t = t1

    if bg is not None:
        # never closed (R0 says so on the cooling itself): the programme's end closes it, after
        # the rest of its time
        wait = max(0.0, bg["us"] - bg["elapsed"])
        if anomalous_per_us and wait:
            _bump_all("anomalous", anomalous_per_us * wait)
        _close(wait)
        res.total_us += wait
        res.us_by_type["cool"] = res.us_by_type.get("cool", 0.0) + wait
        res.us_by_class["cool"] = res.us_by_class.get("cool", 0.0) + wait
    if recorded:
        _bump_all("anomalous", anomalous_per_us * recorded[-1])
    res.per_ion_quanta = lifetime
    res.final_chains = {s: list(c) for s, c in chain_order.order.items()}
    res.final_positions = dict(pos)
    res.final_quanta = dict(current)
    return res


def _accumulate_batch(
    res: ReplayResult, instr: Instruction, cost: float, depth: int, us: float, pairs: int
) -> None:
    batch = instr.meta.get("batch")
    if batch is None:
        return
    d = res.per_batch.setdefault(
        batch, {"cost": 0.0, "steps": 0, "us": 0.0, "contacts": 0}
    )
    d["cost"] += cost
    d["steps"] += depth
    d["us"] += us
    d["contacts"] += pairs
