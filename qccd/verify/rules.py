"""Layer 3 -- the rules R1..R18 as machine-checkable invariants.  PLAN §5.

Every rule traces to a source; the statements below are quoted from
`Knowledge/notes/constraints.yaml` (`python Knowledge/kg/query.py rules`).  Each check
runs against one replay cycle, so a violation names the instruction that caused it.

What each rule can and cannot see
---------------------------------
R1-R8, R11-R14      per-cycle state checks; complete
R9                  program-level: claimed metrics vs replayed ones
R10                 needs symbolic circuit tracking; reported as `skipped`, not `passed`
R15                 the interference term needs a phase model the corpus does not supply
                    for these primitives; additive composition is used and reported as an
                    upper bound, so R15 is `partial`
R16, R17            model-level assertions: does the model in use make gate error a
                    function of n-bar, and does it accrue heating with elapsed time?

A rule that cannot be checked reports `skipped` and never `passed`.  A verifier that
prints a green tick for a check it did not run is worse than no verifier.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Callable, Mapping, Sequence

from ..arch import Architecture, Segment
from ..ir.tsir import Instruction, iter_operands, iter_pairs

__all__ = [
    "Violation",
    "ResolvedMove",
    "CycleView",
    "action_label",
    "path_actions",
    "architecture_violations",
    "concurrency_violations",
    "RuleReport",
    "CYCLE_RULES",
    "check_cycle",
    "rule_statements",
    "geometry_violations",
    "geometry_limits",
    "device_exchange",
    "c2lr_document_violations",
    "C2LR_RULE_STATEMENTS",
    "C2LR_RULE_SOURCES",
    "motion_signature",
    "motion_signatures",
    "hop_label",
    "enters_bend",
    "direction_label",
    "rails_to_loop",
    "is_lane_dock",
    "broadcasts_of",
    "broadcast_groups",
    "lane_docks",
    "is_dock_end",
    "lane_dock_mirrored",
    "conveyor_nodes",
    "loop_node_set",
]


RULE_SOURCES: Mapping[str, str] = {
    "R1": "deck_v3, 2004.04706, 2511.15910",
    "R2": "deck_v3, 2510.23519",
    "R3": "deck_v3, 2510.23519",
    "R4": "deck_v3, 2504.17886",
    "R4d": "deck_v3, 2403.00756, 2305.03828",
    "R4b": "2504.17886",
    "R5": "deck_v3",
    "R6": "deck_v3, 2504.17886",
    "R6b": "2504.17886",
    "R7": "deck_v3, 2511.15910",
    "R7b": "2504.17886",
    "R7c": "2510.23519, 2606.06455",
    "R8": "deck_v3",
    "R9": "local",
    "R10": "local, zac",
    "R11": "2511.15910",
    "R12": "2511.15910, 2004.04706",
    "R13": "2511.15910, 2004.04706",
    "R14": "2510.23519",
    "R15": "2605.25118",
    "R16": "2510.23519, 2605.25118",
    "R17": "2605.25118",
    "R18": "quant-ph/0702175, 2305.03828, 1210.3655",
    "R19": "collaborator review 2026-09 (Ke), 2201.12579",
    "R20": "collaborator review 2026-09 (Ke; Jaewon; Jack), 2201.12579",
    "R21": "collaborator review 2026-09 (Ke), quant-ph/0702175",
    "R22": "collaborator review 2026-09 (Ke), 2510.23519, 2305.12773",
    "R23": "reader report 2026-09 (Jack), deck_v3, 2510.23519",
}

RULE_STATEMENTS: Mapping[str, str] = {
    "R1": "occupancy(site) <= site.capacity at every instant",
    "R2": "at most one ion occupies any junction at any instant",
    "R3": "at most segment.capacity ions occupy any shuttling segment",
    "R4": "at most max_simd_classes_per_cycle classes active; a class fixes "
          "(type, direction); participation is variadic",
    "R4d": "a cycle must be drivable by the declared control channels: one channel "
           "carries one waveform, and opting out needs a per-site switch",
    "R4b": "intra-trap and inter-trap transport never overlap in time",
    "R5": "no two ions exchange positions along one segment in a single step",
    "R6": "gate / measure / cool only where the zone type has the capability",
    "R6b": "a 2Q gate acts only on ions co-located in the same gate zone",
    "R7": "a 2Q gate requires both ions' n-bar <= ms_gate.max_quanta",
    "R7b": "per-gate-zone thermal duty-cycle budget, not just instantaneous occupancy",
    "R7c": "cooling is mandatory under broadcast wiring",
    "R8": "the ion->site map is a bijection over time outside explicit load/unload",
    "R9": "claimed steps/cost/duration/quanta equal the replayed values",
    "R10": "the compiled program implements the input circuit",
    "R11": "shuttling is unidirectional; a trap connects to <= 2 shuttling paths",
    "R12": "intra-trap parallelism = 1; inter-trap parallelism unconstrained",
    "R13": "2Q gate time degrades sharply above ~15 ions per trap",
    "R14": "an ion splits only from the end of its chain that faces its rail; one further in is first brought there by physical swaps (swap: 200 us and 2 quanta on each ion)",
    "R15": "quanta compose with an interference term, not additively",
    "R16": "2Q gate error is a function of accumulated n-bar at gate time",
    "R17": "anomalous heating accrues with elapsed time whether or not an ion moves",
    "R18": "a node is a junction only if three or more trap axes meet at it",
    "R19": "a junction joins at most max_junction_degree rails (6 unless the document declares fewer)",
    "R20": "two rails meeting at a node subtend at least min_rail_angle_deg (60 degrees)",
    "R21": "rails are planar: a rail meets only the nodes it ends at, and rails cross only at a shared node",
    "R22": "one transport cycle is one waveform: every moving ion performs the same motion; a site may only opt out",
    "R23": "a junction is crossed, not rested on: no ion ends a cycle where three or more rails meet "
           "while the traps off the junctions have room, unless a conveyor carries it there",
}


@dataclass(frozen=True, slots=True)
class Violation:
    rule: str
    instr_id: int
    message: str
    severity: str = "error"

    def __str__(self) -> str:
        return f"[{self.rule}] instruction {self.instr_id}: {self.message}"


@dataclass(frozen=True, slots=True)
class ResolvedMove:
    """One participant's movement, with the segment it uses resolved."""

    ion: str
    src: str
    dst: str
    seg: Segment
    entails: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Background:
    """What one cycle has to do with a background cooling (`Instruction.background`,
    docs/tsir.md): kept by the replay and never read from the programme's own claims.

    `role` is "opens" on the cooling itself, "under" on every cycle that runs while it lasts,
    and "closes" on the barrier that ends it.  `problems` says, in words, what the cycle does
    that a background cooling does not allow (R0)."""

    role: str
    #: the instruction id of the cooling this cycle opens, runs under or closes
    cool: int
    #: the ions it cools, and the sites they stand in
    ions: frozenset = frozenset()
    sites: frozenset = frozenset()
    #: the id of the barrier that closes the cooling (None: the programme never closes it)
    closed_by: int | None = None
    #: what the cycle does that the cooling does not allow, in words (R4b reports each)
    problems: tuple[str, ...] = ()
    #: on the cooling itself: the sites it cools in where the machine declares no background
    #: cooling (a zone type's `background_cool`; R6 reports them)
    undeclared: tuple[str, ...] = ()
    #: on the closing barrier: how long the clock waited there, and how long the cooling lasted
    waited_us: float = 0.0
    lasted_us: float = 0.0

    def undeclared_reason(self) -> str | None:
        """R6's sentence for `undeclared`, or None."""
        if not self.undeclared:
            return None
        return (f"a background cooling in {', '.join(self.undeclared[:4])}: the machine declares no "
                f"background cooling there (a zone type's `background_cool`)")

    def reasons(self) -> tuple[str, ...]:
        """Everything this cycle does that a background cooling does not allow."""
        first = self.undeclared_reason()
        return ((first,) if first else ()) + tuple(self.problems)


@dataclass
class CycleView:
    """Everything a per-cycle rule needs about one instruction."""

    arch: Architecture
    instr: Instruction
    moves: tuple[ResolvedMove, ...]
    pos_before: Mapping[str, str]
    pos_after: Mapping[str, str]
    occ_before: Mapping[str, int]
    occ_after: Mapping[str, int]
    quanta: Mapping[str, float]
    duration_us: float = 0.0
    config: Mapping[str, object] = field(default_factory=dict)
    #: node id -> how many ions pass THROUGH it this cycle without stopping there.
    #: A multi-segment move enters every node on its path; only the last is a resting
    #: place, and the others are transits.
    transits: Mapping[str, int] = field(default_factory=dict)
    #: On a C2LR device, what this cycle did to the legs (`qccd.verify.c2lr.C2LRStep`),
    #: computed by the replay and never read from the programme; None on any other device.
    c2lr: object = None
    #: What this cycle did to the order inside the chains and what it reached there
    #: (`qccd.verify.chains.ChainStep`), kept by the replay from the programme's start; None
    #: only for a view built by hand.
    chain: object = None
    #: What this cycle has to do with a background cooling (`Background`): set on the cooling
    #: that opens one, on every cycle under it and on the barrier that closes it; None on every
    #: other cycle, which is every cycle of a programme without one.
    background: object = None
    #: On a transport cycle, the splits and merges the clock charged each ion's move
    #: (`qccd.verify.replay.move_entails`); empty on every other cycle and on a C2LR step,
    #: which is one primitive.
    entails: Mapping[str, tuple[str, ...]] = field(default_factory=dict)

    def gate_sites(self) -> tuple[str, ...]:
        """Where the gates of this instruction actually happen.

        Derived from the *replayed* positions of the operands, not from the optional
        `sites` annotation.  A check driven by what a program claims about itself can be
        switched off by omitting the claim; the replay is the thing that establishes
        where the ions are, so R6, R6b and R13 read it.  `sites`, when present, is a
        claim that R6b cross-checks.
        """
        out: dict[str, None] = {}       # a dict for its order: a large cycle has thousands of sites
        for operands in iter_operands(self.instr):
            for ion in operands:
                site = self.pos_before.get(ion)
                if site is not None:
                    out[site] = None
        for site in self.instr.sites:
            out[site] = None
        return tuple(out)

    def gate_budget(self) -> float:
        """R7's n-bar budget: the policy override if one was supplied, else the
        architecture's `ms_gate.max_quanta`, else unbounded."""
        override = self.config.get("max_gate_quanta")
        if override is not None:
            return float(override)  # type: ignore[arg-type]
        try:
            spec = self.arch.primitives.scalar("ms_gate")
        except KeyError:
            return math.inf
        return float(spec.get("max_quanta", math.inf))


@dataclass
class RuleReport:
    """Outcome per rule across a whole replay."""

    violations: list[Violation] = field(default_factory=list)
    checked: set[str] = field(default_factory=set)
    skipped: dict[str, str] = field(default_factory=dict)
    partial: dict[str, str] = field(default_factory=dict)
    notes: dict[str, object] = field(default_factory=dict)

    def add(self, v: Violation | None) -> None:
        if v is not None:
            self.violations.append(v)

    def extend(self, vs: Sequence[Violation]) -> None:
        self.violations.extend(vs)

    def by_rule(self) -> dict[str, int]:
        c: Counter[str] = Counter(v.rule for v in self.violations)
        return dict(sorted(c.items()))

    def failed(self) -> set[str]:
        return {v.rule for v in self.violations if v.severity == "error"}

    def passed(self) -> list[str]:
        bad = self.failed()
        return sorted(
            r for r in self.checked if r not in bad and r not in self.skipped
        )

    def ok(self) -> bool:
        return not self.failed()

    def summary(self) -> dict:
        out = {
            "passed": self.passed(),
            "failed": sorted(self.failed()),
            "partial": dict(self.partial),
            "skipped": dict(self.skipped),
            "violations": len(self.violations),
            "by_rule": self.by_rule(),
        }
        # what the verdict rests on that the source did not demonstrate (C2LR's two-pair
        # checkerboard steps): present only when there is some, so every other summary is
        # what it always was
        if self.notes.get("assumed"):
            out["assumed"] = list(self.notes["assumed"])
        return out


# --------------------------------------------------------------------------- rules


def r1_capacity(v: CycleView) -> list[Violation]:
    """R1 -- `occupancy(site) <= site.capacity` **at every instant**.

    Two instants matter, and only one of them used to be checked:

    * where an ion **comes to rest**, which is the post-cycle occupancy; and
    * where an ion **passes through**. A move whose path crosses an occupied trap has to
      fit inside it on the way past, and if it does not, that trap is a *roadblock* --
      the central problem the whole field is organised around ("a filled trap can block
      the movement of another ion"; arXiv:2511.15910 calls the resulting serialization
      the reason grids lose on non-local codes).

    The transit test is deliberately conservative. The IR does not order events inside a
    cycle, so a resident that leaves during the cycle cannot be assumed to leave *first*;
    the check therefore uses `max(before, after)` occupancy and admits no ordering it was
    not told about. Junctions are excluded because they hold no ions by construction and
    are governed by R2, which is what a junction is for.
    """
    out = []
    dev = v.arch.device
    for node_id, occ in v.occ_after.items():
        cap = dev.nodes[node_id].capacity
        if occ > cap:
            out.append(
                Violation(
                    "R1",
                    v.instr.id,
                    f"site {node_id} holds {occ} ions but capacity is {cap}; "
                    f"a rebalance must be scheduled explicitly",
                )
            )
    for node_id, n in (v.transits or {}).items():
        node = dev.nodes.get(node_id)
        if node is None or node.kind != "site":
            continue  # a junction holds no ions; R2 governs it
        resident = max(v.occ_before.get(node_id, 0), v.occ_after.get(node_id, 0))
        if resident + n > node.capacity:
            out.append(
                Violation(
                    "R1",
                    v.instr.id,
                    f"ROADBLOCK: {n} ion(s) transit site {node_id}, which already holds "
                    f"{resident} of its {node.capacity}; there is no room to pass "
                    f"through and the route must go around or wait",
                )
            )
    return out


def device_exchange(v: CycleView) -> bool:
    """Is this cycle a C2LR swap-or-stay step, whose routes the replay derived from the
    machine's own matching?

    R2, R3 and R22 do not judge its crossings: the shared junction waveform moves every crystal
    of the step at once (arXiv:2403.00756), and a crystal's motion differs from its partner's
    by design.  The exemption is earned by where the routes come from, not by what the
    programme calls its step: `CycleView.c2lr` is set by the replay alone, so the same step
    written as plain moves, even under the class `swap_or_stay`, is judged in full.  R5 judges
    it like any other step: two crystals that trade legs pass each other on a rail, which only a
    swap instruction may do (R44; the project lead, 2026-12-03)."""
    step = v.c2lr
    return step is not None and bool(getattr(step, "exchange", False))


def r2_junction_exclusive(v: CycleView) -> list[Violation]:
    out = []
    dev = v.arch.device
    for node_id, occ in v.occ_after.items():
        if occ > 1 and dev.degree(node_id) >= 3:
            out.append(
                Violation(
                    "R2",
                    v.instr.id,
                    f"junction {node_id} (degree {dev.degree(node_id)}) holds {occ} ions",
                )
            )
    # two ions entering the same junction within one cycle is equally illegal -- except in
    # a swap-or-stay step, whose crossings are the device's exchange (`device_exchange`)
    entering: Counter[str] = Counter(
        m.dst for m in v.moves if dev.degree(m.dst) >= 3
    ) if not device_exchange(v) else Counter()
    for node_id, n in entering.items():
        if n > 1:
            out.append(
                Violation(
                    "R2", v.instr.id, f"{n} ions cross junction {node_id} in one cycle"
                )
            )
    return out


def r3_segment_capacity(v: CycleView) -> list[Violation]:
    if device_exchange(v):
        return []
    use: Counter[str] = Counter(m.seg.id for m in v.moves)
    return [
        Violation(
            "R3",
            v.instr.id,
            f"segment {sid} carries {n} ions but capacity is "
            f"{v.arch.device.segments[sid].capacity}",
        )
        for sid, n in use.items()
        if n > v.arch.device.segments[sid].capacity
    ]


def r4_simd_classes(v: CycleView) -> list[Violation]:
    if v.instr.type != "simd":
        return []
    out = []
    limit = v.arch.max_simd_classes()
    # one instruction is one cycle and carries one class, so the count is 1 by
    # construction; what is worth checking is that the class was actually declared
    if v.instr.cls is not None and v.arch.simd_classes:
        if v.instr.cls not in v.arch.simd_classes:
            out.append(
                Violation(
                    "R4",
                    v.instr.id,
                    f"movement class {v.instr.cls!r} is not declared by the architecture",
                )
            )
    if 1 > limit:
        out.append(
            Violation("R4", v.instr.id, f"cycle uses 1 class but the limit is {limit}")
        )
    return out


def action_label(loop: str, delta: int) -> str:
    """The action signature a channel has to produce: `"L0:+1"`.

    Naming the path as well as the direction is what makes the verifier's message and
    the control panel's message byte-identical -- and it turns "asked to do 2 different
    things (-1 and 1)" into "(L0:+1 and L0:-1)", which says which conveyor.
    """
    return f"{loop}:{delta:+d}"


def path_actions(v: CycleView) -> dict[str, dict[str, int]]:
    """`{path: {source site: signed hops ALONG that path}}` for this cycle.

    The only frame in which the action is well defined: a named path is one conveyor, so
    "forward one slot" is the same instruction to every site on it, however the path
    bends in the lab frame.  Moves off a named path are ABSENT -- no conveyor, no
    direction, no verdict -- which is why `r4_drivable` is silent about a dock, and why
    silence there is not a pass.
    """
    dev = v.arch.device
    by_path: dict[str, dict[str, int]] = {}
    index: dict[str, dict[str, int]] = {}      # hoisted: was rebuilt per move
    for m in v.moves:
        if dev.nodes[m.src].kind != "site":
            continue
        loop = m.seg.loop
        if loop is None or loop not in dev.loops:
            continue                      # off a named path: no conveyor, no verdict
        seq = dev.loops[loop].nodes
        idx = index.get(loop)
        if idx is None:
            idx = index[loop] = {n: i for i, n in enumerate(seq)}
        if m.src not in idx or m.dst not in idx:
            continue
        k = len(seq)
        # how far and which way ALONG THE PATH, not in the lab frame: a conveyor drives
        # a whole loop forward with one waveform even where the loop bends
        d = (idx[m.dst] - idx[m.src]) % k
        by_path.setdefault(loop, {})[m.src] = d if d <= k // 2 else d - k
    return by_path


def spur_actions(v: CycleView) -> tuple[dict[str, str], frozenset[str]]:
    """`({acting site: "spur:inward" | "spur:outward"}, every site that has a spur)`.

    The second thing a broadcast machine does besides rotate a loop: lift every rider that
    is beside a dock into its dock, together, with one waveform on the spur electrodes.
    A dock is a move off every named path, so `path_actions` says nothing about it -- and
    the schedules that win do so by docking a SUBSET of the docks in every batch (38 of
    55 batches on the code-aware BB round dock 12 of 24). That is drivable only where
    every spur site has its own switch; without switches every spur is all-or-nothing.
    So the spur ACTION is judged against the sites that HAVE a spur: a rail slot with no
    spur cannot dock anything.  What that slot does instead, if it is loaded, is HOLD
    while its channel carries the dock waveform -- and holding is not free without a
    switch either: that is `r4_drivable`'s hold clause, which judges every loaded site of
    an engaged channel, on a path or off it.

    A spur is what R22 calls one (`rails_to_loop`): a rail off every path whose off-path
    end has no other rail to a path.  A trap between two path sites is a chord, and a
    move across it is a translation for the lab-frame clause of `r4_drivable`, not a
    dock.  Both ends must also be SITES here, as before, because what R4d judges is
    which channel drives which site, and the control plane's channel groups contain only
    sites; R22's label needs no such condition, since a waveform moves an ion off a bare
    junction as surely as off a trap.
    """
    dev = v.arch.device
    on_loop = loop_node_set(dev)

    def sites_with_a_spur() -> frozenset[str]:
        out: set[str] = set()
        for sg in dev.segments.values():
            if sg.loop is not None:
                continue
            a, b = sg.ends
            if dev.nodes[a].kind == "site" and dev.nodes[b].kind == "site" \
                    and (a in on_loop) != (b in on_loop) \
                    and rails_to_loop(dev, on_loop, b if a in on_loop else a) == 1:
                # a DEAD END only.  A lane dock (`is_lane_dock`) is not a spur site here, whatever
                # the rule set's `lane_dock` says: its two spurs are two rails, which a machine may
                # wire to two channels, and this clause would make every rider of BOTH lanes dock
                # together.  Its moves are judged by the off-path clause, by their motion
                # signatures (`motion_signatures`).
                out.update((a, b))
        return frozenset(out)
    spur_sites = _of_device(dev, "spur_sites", sites_with_a_spur)
    acts: dict[str, str] = {}
    for m in v.moves:
        seg = m.seg
        if seg.loop is not None or m.src not in spur_sites or m.dst not in spur_sites:
            continue
        label = "spur:inward" if (m.src in on_loop and m.dst not in on_loop) else "spur:outward"
        acts[m.src] = label
        acts[m.dst] = label
    return acts, spur_sites


def r4_drivable(v: CycleView) -> list[Violation]:
    """R4, derived from the wiring rather than declared.

    A movement class is not a label the program picks; it is whatever one setting of the
    control channels can produce. So the real check is: given which electrodes share a
    channel, can these sites be asked to do these things at the same instant?

    Scoped to one path at a time, deliberately. Within a single named path the verdict is
    layout-independent and absolute: a path is one conveyor, so two ions on it that share
    a channel cannot be driven in opposite directions, however the electrodes are shaped.
    ACROSS paths there is no verdict, because whether one waveform advances a top-rail
    and a bottom-rail ion alike depends on whether their electrode layouts are mirrored
    or translated -- a field solve over one machine's geometry, which is exactly what
    PLAN §2 puts out of scope. Silence there is the honest answer, not a pass.

    That argument is about two MOVING sites.  It does not cover a loaded site that does
    nothing while its channel carries a motion waveform, and that case has a verdict
    everywhere: without a per-site switch a channel's sites are all-or-nothing (the
    module docstring of `qccd.arch.control`), so a loaded site on an engaged channel that
    no move leaves, enters or passes through is told to move and does not.  The hold
    clause below judges it on a path or off one -- a docked ancilla while the loop
    rotates, a loop rider away from a dock while the riders beside docks dock.  A hold
    is a waveform of its own: the deck's two-way switch selects it from a second bank of
    DACs (p.19; WISE's N_set = 2, arXiv:2305.12773 Table I), and arXiv:2403.00756 does it
    with one digital input per site.  A machine with neither cannot hold a site still.

    An architecture that has not declared its channel map is not judged at all.
    """
    if v.instr.type != "simd" or not v.moves:
        return []
    plane = v.arch.control_plane
    if not plane.declared or not plane.groups:
        return []
    dev = v.arch.device
    occ = getattr(v, "occ_before", {}) or {}
    #: loaded sites already named by a path or spur clause, so the hold clause does not
    #: report the same site twice
    reported: set[str] = set()

    def judge(where: str, labels: dict[str, str], must_act: set[str]) -> None:
        """Two failures, one channel at a time: two different things on one waveform
        (impossible with or without switches), and -- without switches -- a site in
        `must_act` idling while its channel-mates move.  `must_act` is the set the
        all-or-nothing rule is judged over HERE: the OCCUPIED sites of this path, or the
        riders standing beside a dock.  An empty slot under a waveform is not a site
        idling, it is a site with nothing to move.  A loaded site outside `must_act` is
        the hold clause's, after every path and spur has been judged."""
        for e in plane.engagement(labels):
            g = e.group
            if len(e.actions) > 1:
                a, b = sorted(e.actions)[:2]
                out.append(Violation(
                    "R4", v.instr.id,
                    f"{where}: channel {g.id!r} drives {len(g.sites)} sites with one "
                    f"waveform, but they are asked to do {len(e.actions)} different "
                    f"things ({a} and {b}); that needs {len(e.actions)} channels"))
            elif not plane.switch_per_site:
                idle = sorted((g.sites & must_act) - set(labels))
                if idle:
                    reported.update(idle)
                    out.append(Violation(
                        "R4", v.instr.id,
                        f"{where}: channel {g.id!r} has no per-site switch, so its "
                        f"{len(g.sites & must_act)} loaded sites here are all-or-nothing; "
                        f"{len(idle)} would have to idle while the rest move "
                        f"(e.g. {idle[:4]})"))

    out: list[Violation] = []
    for loop, deltas in sorted(path_actions(v).items()):
        labels = {s: action_label(loop, d) for s, d in deltas.items()}
        # the loaded SLOTS: a bend is passed, never loaded (`Device.loop_slots`)
        loaded = {s for s in dev.loop_slots(loop) if occ.get(s, 0) > 0}
        judge(f"on path {loop!r}", labels, loaded)
    # Moves on no named path at all -- a lattice, a rung, a highway on-ramp.  There is no
    # conveyor to take a direction along, so the action is the direction in the LAB frame.
    #
    # Asking something here matters: a grid has no loops, so `path_actions` is empty and
    # R4d judged nothing at all on the whole family, which let a lattice report the same
    # programme under broadcast wiring as under direct -- 57 DACs against 12,480.
    #
    # But only the COUNTING question can be asked, and this is the correction to the first
    # version of this clause.  That version asked, per channel group, whether the sites
    # sharing it were being asked to do two different things -- the same question the
    # named-path clause asks.  It is the wrong question here, because NO device document in
    # this repository partitions its sites across channels: every declared plane makes each
    # channel an all-sites group (checked across `arch/*.arch.json` and the built devices),
    # since the documents record a channel COUNT and a per-site switch, never which sites a
    # given channel reaches.  Under an all-sites plane the per-group question always finds
    # a conflict as soon as an instruction moves two ions differently anywhere on the
    # device -- which failed `deck_unit_cell` on a walk that merely turns a corner, and
    # would fail every lattice programme ever compiled.  It was a false positive, not a
    # discovery, and the honest verdict on WHICH waveform drives which site is silence:
    # with a per-site switch the assignment of sites to channels is free, so the document
    # simply does not say.
    #
    # What the document does say is how many channels exist, and how many of them ONE
    # motion takes: every electrode role of the cell (`roles_per_site`, 16 on the deck's
    # array).  So `k` distinct motions need `k` channel SETS, not `k` channels -- the first
    # version of this count compared `k` with all 32 channels of a WISE block, which is 16
    # times too generous.  A set is a bank (`ControlPlane.banks`): the deck's 32 are two
    # banks of 16, a motion bank and a hold bank selected per site by its two-way switch.
    # Counted per class of sites that see exactly the same channels (`bank_class`), which
    # under broadcast is one class with `banks` sets and under row wiring one per line:
    # sites in one class compete for the same banks whatever the switch assignment, so
    # `k > banks` there is a real, layout-independent impossibility.  The hold is NOT
    # counted here: with a switch a site may simply disconnect (WISE fn. [46]), and the
    # waveform census (`qccd.cost.waveforms`) reports the hold bank separately.  A `direct`
    # plane gives every site channels of its own, so there is nothing shared to count.
    acts, spur_sites = spur_actions(v)
    if plane.grouping != "direct":
        off: dict[str, str] = {}             # ion -> the site it leaves
        for m in v.moves:
            # a spur is the mirrored case, and it has its own clause below: a dock on the
            # top rail moves an ion down while a dock on the bottom rail moves one up, and
            # one waveform on symmetric spur electrodes does both.  In the lab frame those
            # look like two directions, and judging them there would fail every ring ever
            # compiled.
            if (m.seg.loop is not None or dev.nodes[m.src].kind != "site"
                    or m.src in spur_sites or m.dst in spur_sites):
                continue
            off.setdefault(m.ion, m.src)
        if off:
            sigs = motion_signatures(v, off)
            classes = plane.bank_class
            want: dict[int, set[str]] = {}
            sets: dict[int, int] = {}
            movers: Counter[int] = Counter()
            for ion, site in off.items():
                got = classes.get(site)
                if got is None:
                    continue                 # no channel reaches it: nothing to count
                want.setdefault(got[0], set()).add(sigs[ion])
                sets[got[0]] = got[1]
                movers[got[0]] += 1
            for k in sorted(want):
                w = sorted(want[k])
                if len(w) > max(1, sets[k]):
                    out.append(Violation(
                        "R4", v.instr.id,
                        f"off any named path: {movers[k]} ions are asked to move in {len(w)} "
                        f"different ways at once (e.g. {w[0]} and {w[1]}), but a site here "
                        f"is reached by {sets[k]} channel set(s) of {plane.roles_per_site} "
                        f"(one channel per electrode role); {len(w)} motions need {len(w)} "
                        f"sets"))

    # the spurs: every acting spur must do the same thing, and without per-site switches
    # every rider standing beside a dock must dock (inward) and every docked rider must
    # leave (outward) together
    if acts:
        on_loop: set[str] = set()
        for lp in dev.loops.values():
            on_loop.update(lp.nodes)
        inward = any(a == "spur:inward" for a in acts.values())
        if inward:
            must = {s for s in spur_sites if s in on_loop and occ.get(s, 0) > 0}
        else:
            must = {s for s in spur_sites if s not in on_loop and occ.get(s, 0) > 1}
        judge("on the spurs", acts, must)

    # The hold clause: without per-site switches, every LOADED site of a channel that
    # carries a waveform this cycle must follow it, on a path or off one.  A site acts if
    # a move leaves it, enters it or passes through it; the channels engaged are those of
    # the acting sites.  One set intersection over the union of the engaged channels'
    # sites (cached per engagement shape by `covered`), then one violation per held site
    # naming the first engaged channel that drives it -- O(acting x channels + held), so a
    # 324-site broadcast replay pays nothing per channel per loaded site.
    if not plane.switch_per_site:
        acting: set[str] = set()
        for m in v.moves:
            acting.add(m.src)
            acting.add(m.dst)
        acting.update(v.transits or ())
        engaged = plane.engagement(dict.fromkeys(acting, "move"))
        if engaged:
            held = plane.covered(e.group.id for e in engaged).intersection(occ)
            held -= acting
            held -= reported
            if held:
                by_id = {e.group.id: e for e in engaged}
                for s in sorted(held):
                    if occ.get(s, 0) <= 0:
                        continue
                    e = next((by_id[c] for c in plane.channels_of(s) if c in by_id), None)
                    if e is None:
                        continue
                    out.append(Violation(
                        "R4", v.instr.id,
                        f"channel {e.group.id!r} has no per-site switch, so loaded site {s} "
                        f"must follow its waveform; it holds while {e.acting} site(s) on it "
                        f"move (a hold needs a switch, or a channel of its own)"))
    return out


def r4b_intra_inter(v: CycleView) -> list[Violation]:
    out = []
    if v.instr.type == "simd":
        if v.instr.mode not in ("intra", "inter"):
            out.append(
                Violation("R4b", v.instr.id, f"transport cycle has mode {v.instr.mode!r}")
            )
        if v.instr.pairs or v.instr.gate:
            out.append(
                Violation(
                    "R4b",
                    v.instr.id,
                    "a cycle carries both transport and gates: intra- and inter-trap "
                    "control pathways are distinct and cannot overlap",
                )
            )
    # a background cooling (`CycleView.background`): what overlaps it in time and may not
    if v.background is not None:
        out.extend(Violation("R4b", v.instr.id, m) for m in v.background.problems)
    return out


def r5_no_exchange(v: CycleView) -> list[Violation]:
    # no machine is exempt (R44): two ions trade places only by a swap instruction
    seen: dict[str, set[tuple[str, str]]] = defaultdict(set)
    out = []
    for m in v.moves:
        seen[m.seg.id].add((m.src, m.dst))
    for sid, pairs in seen.items():
        for src, dst in pairs:
            if (dst, src) in pairs:
                out.append(
                    Violation(
                        "R5",
                        v.instr.id,
                        f"ions exchange positions across segment {sid} in one step",
                    )
                )
                break
    return out


def r6_capability(v: CycleView) -> list[Violation]:
    out = []
    arch = v.arch
    if v.instr.type == "gate":
        for site in v.gate_sites():
            if not arch.can(site, "gate"):
                zt = arch.device.nodes[site].zone_type
                out.append(
                    Violation(
                        "R6", v.instr.id, f"gate at {site} whose zone type {zt!r} has gate=false"
                    )
                )
        # a two-ion gate needs a zone that runs two-ion gates (`gate2`)
        seen: dict[str, None] = {}
        for a, b in iter_pairs(v.instr):
            for ion in (a, b):
                site = v.pos_before.get(ion)
                if site is not None and site not in seen:
                    seen[site] = None
        for site in seen:
            if arch.can(site, "gate") and not arch.can(site, "gate2"):
                zt = arch.device.nodes[site].zone_type
                out.append(
                    Violation(
                        "R6", v.instr.id, f"two-ion gate at {site} whose zone type {zt!r} has gate2=false"
                    )
                )
    elif v.instr.type in ("measure", "reset"):
        for ion in v.instr.ions:
            site = v.pos_before.get(ion)
            if site is None:
                out.append(Violation("R6", v.instr.id, f"{v.instr.type} on unplaced ion {ion}"))
            elif not arch.can(site, "spam"):
                out.append(
                    Violation("R6", v.instr.id, f"{v.instr.type} at {site}: no spam capability")
                )
    elif v.instr.type == "cool":
        ions = v.instr.ions or tuple(v.pos_before)
        for ion in ions:
            site = v.pos_before.get(ion)
            if site is None:
                out.append(Violation("R6", v.instr.id, f"cool on unplaced ion {ion}"))
            elif not arch.can(site, "cool"):
                out.append(Violation("R6", v.instr.id, f"cool at {site}: no cool capability"))
        # a background cooling only where the machine declares one
        why = v.background.undeclared_reason() if v.background is not None else None
        if why:
            out.append(Violation("R6", v.instr.id, why))
    return out


def r6b_colocation(v: CycleView) -> list[Violation]:
    if v.instr.type != "gate":
        return []
    out = []
    declared = set(v.instr.sites)
    for a, b in iter_pairs(v.instr):
        sa, sb = v.pos_before.get(a), v.pos_before.get(b)
        if sa is None or sb is None:
            out.append(Violation("R6b", v.instr.id, f"gate on unplaced ion(s) {a}, {b}"))
            continue
        if sa != sb:
            out.append(
                Violation("R6b", v.instr.id, f"2Q gate on {a}@{sa} and {b}@{sb}: not co-located")
            )
        elif declared and sa not in declared:
            out.append(
                Violation(
                    "R6b",
                    v.instr.id,
                    f"gate on {a},{b} happens at {sa} but the instruction declares {sorted(declared)}",
                )
            )
    return out


def r7_thermal(v: CycleView) -> list[Violation]:
    if v.instr.type != "gate":
        return []
    budget = v.gate_budget()
    out = []
    for a, b in iter_pairs(v.instr):
        for ion in (a, b):
            n = v.quanta.get(ion, 0.0)
            if n > budget:
                out.append(
                    Violation(
                        "R7",
                        v.instr.id,
                        f"ion {ion} enters a 2Q gate at n-bar={n:.3f} > {budget}; "
                        f"a cooling operation must precede it",
                    )
                )
    return out


def r8_bijection(v: CycleView) -> list[Violation]:
    out = []
    if set(v.pos_before) != set(v.pos_after):
        lost = sorted(set(v.pos_before) - set(v.pos_after))[:5]
        made = sorted(set(v.pos_after) - set(v.pos_before))[:5]
        out.append(
            Violation("R8", v.instr.id, f"ion set changed outside load/unload (lost {lost}, new {made})")
        )
    once: Counter[str] = Counter(p.ion for p in v.instr.participants)
    if v.instr.type == "swap":
        once.update(i for pair in v.instr.pairs for i in pair)
    for ion, n in once.items():
        if n > 1 and v.instr.type == "swap":
            out.append(Violation("R8", v.instr.id, f"ion {ion} is in {n} pairs of one swap"))
        elif n > 1:
            out.append(
                Violation(
                    "R8",
                    v.instr.id,
                    f"ion {ion} is a participant {n} times in one cycle; the ion->site "
                    f"map would not be a function",
                )
            )
    # the ion's declared origin is the FIRST resolved hop's source, not the last:
    # a participant whose `via` crosses several segments produces several ResolvedMoves,
    # and the intermediate nodes are not where the ion started
    origin: dict[str, str] = {}
    for m in v.moves:
        origin.setdefault(m.ion, m.src)
    for ion, before in v.pos_before.items():
        after = v.pos_after.get(ion)
        if after == before:
            continue
        if ion not in origin:
            out.append(
                Violation("R8", v.instr.id, f"ion {ion} moved {before} -> {after} with no participant")
            )
        elif origin[ion] != before:
            out.append(
                Violation("R8", v.instr.id, f"ion {ion} declared from {origin[ion]} but was at {before}")
            )
    return out


def r11_unidirectional(v: CycleView) -> list[Violation]:
    """Shuttling is unidirectional per path.

    Within one cycle every ion moving along a given loop must move the same way.  The
    complementary half of R11 -- that a trap connecting to more than two shuttling paths
    needs a junction -- is a property of the architecture rather than of a cycle, and is
    checked once per program by `architecture_violations`.
    """
    out = []
    per_loop: dict[str, set[int]] = defaultdict(set)
    for m in v.moves:
        loop = m.seg.loop
        if loop is None:
            continue
        at = v.arch.device.loop_positions[loop]
        per_loop[loop].add((at[m.dst] - at[m.src]) % len(at))
    for loop, deltas in per_loop.items():
        if len(deltas) > 1:
            out.append(
                Violation(
                    "R11",
                    v.instr.id,
                    f"ions move along loop {loop} by {sorted(deltas)} in one cycle; "
                    f"shuttling is unidirectional per path",
                )
            )
    return out


def concurrency_violations(arch: Architecture, prog) -> list[Violation]:
    """R4 and R4b across *time*, once a program carries explicit `t0`/`t1`.

    One instruction is one class, so the per-cycle check is trivially satisfied and says
    nothing about a machine that can drive several classes at once. The real constraint
    lives between instructions that OVERLAP IN TIME: at any instant, at most
    `max_simd_classes_per_cycle` distinct movement classes may be active (R4), and
    intra- and inter-trap transport may never be active together (R4b).

    Without explicit times a program is a strict sequence and nothing overlaps, so this
    check is a no-op -- which is the honest answer for a program that has not been
    scheduled, not a pass.
    """
    out: list[Violation] = []
    timed = [i for i in prog.instructions
             if i.t0 is not None and i.t1 is not None and i.t1 > i.t0]
    if not timed:
        return out
    limit = arch.max_simd_classes()

    # sweep the interval endpoints; between two consecutive endpoints the active set is
    # constant, so checking there checks every instant
    points = sorted({i.t0 for i in timed} | {i.t1 for i in timed})
    for a, b in zip(points, points[1:]):
        mid = (a + b) / 2
        live = [i for i in timed if i.t0 <= mid < i.t1]
        transport = [i for i in live if i.type == "simd"]
        classes = {i.cls for i in transport if i.cls}
        if len(classes) > limit:
            out.append(Violation(
                "R4", transport[0].id,
                f"{len(classes)} movement classes active together at t={mid:.3f} us "
                f"({sorted(classes)}) but the machine drives {limit}"))
        modes = {i.mode for i in transport if i.mode}
        if len(modes) > 1:
            out.append(Violation(
                "R4b", transport[0].id,
                f"intra- and inter-trap transport overlap at t={mid:.3f} us; they use "
                f"distinct control pathways"))
    return out


def architecture_violations(arch: Architecture) -> list[Violation]:
    """Program-level checks that need the architecture but no state.

    R11's structural half: every node the graph makes a junction has to be *priceable*
    at that degree, or the architecture cannot charge for what it built.  R18 then reads
    the price off the degree.
    """
    out: list[Violation] = []
    dev = arch.device
    try:
        curve = arch.primitives.degree_curve("junction_cross")
    except KeyError:
        curve = None
    for nid in dev.junction_nodes:
        deg = dev.degree(nid)
        if curve is None or curve.get(deg) is None:
            out.append(
                Violation(
                    "R11",
                    -1,
                    f"node {nid} has degree {deg} but the architecture prices no "
                    f"junction_cross at degree {deg}",
                )
            )
    return out


# ---------------------------------------------------------------- R19-R21: geometry

#: The limits a document may declare in `budget`, and the defaults: a junction of up to six rails
#: (a trap built in more than one layer has them; collaborators' review, October 2026) and
#: 60 degrees between rails.
DEFAULT_MAX_JUNCTION_DEGREE = 6
DEFAULT_MIN_RAIL_ANGLE_DEG = 60.0
#: Coincidence tolerance for R21, in lattice units.  Positions are declared numbers, so
#: a rail is "through" a node when the node is within this distance of the rail's axis.
RAIL_EPS = 1e-6
#: Slack on R20's angle, in degrees.  Generators store COMPUTED positions, so a corner drawn
#: at exactly the limit comes back a hair under it: a surface17 design whose rails meet at
#: 60 degrees reads 59.99998, and a tolerance of 1e-9 failed it.  A thousandth of a degree is
#: far below anything a drawing or a fabricated trap can mean, and far above float noise.
R20_TOL_DEG = 1e-3


def geometry_limits(arch: Architecture) -> tuple[int, float]:
    """`(max_junction_degree, min_rail_angle_deg)` from the document's `budget`, else the
    defaults (6 rails at a junction, 60 degrees between rails)."""
    b = arch.budget or {}
    return (int(b.get("max_junction_degree", DEFAULT_MAX_JUNCTION_DEGREE)),
            float(b.get("min_rail_angle_deg", DEFAULT_MIN_RAIL_ANGLE_DEG)))


def _xy(pos) -> tuple[float, float]:
    return (float(pos[0]), float(pos[1]) if len(pos) > 1 else 0.0)


def rail_angle_deg(dev, node_id: str, seg_a: str, seg_b: str) -> float:
    """The angle, in degrees, between two rails leaving `node_id`: each rail's direction
    is the straight line from the node to the rail's other end.

    A riser is vertical (R21), so it stands at 90 degrees to every rail of its layer and
    at 180 to a riser going the other way.  Those are stated, not computed from `z`:
    lattice to lab is a diagonal map with a scale of its own on every axis, which keeps a
    right angle between an axis and the plane across it and no other angle out of the
    plane, so a computed one would measure the drawing."""
    ra, rb = dev.is_riser(seg_a), dev.is_riser(seg_b)
    if ra or rb:
        if not (ra and rb):
            return 90.0
        here = dev.layer_of(node_id)
        up_a = dev.layer_of(dev.segments[seg_a].other(node_id)) > here
        up_b = dev.layer_of(dev.segments[seg_b].other(node_id)) > here
        return 180.0 if up_a != up_b else 0.0
    o = _xy(dev.nodes[node_id].pos)
    a = _xy(dev.nodes[dev.segments[seg_a].other(node_id)].pos)
    b = _xy(dev.nodes[dev.segments[seg_b].other(node_id)].pos)
    ax, ay, bx, by = a[0] - o[0], a[1] - o[1], b[0] - o[0], b[1] - o[1]
    la, lb = math.hypot(ax, ay), math.hypot(bx, by)
    if la == 0.0 or lb == 0.0:
        return 0.0
    c = (ax * bx + ay * by) / (la * lb)
    c = 1.0 if c > 1.0 else -1.0 if c < -1.0 else c
    return math.degrees(math.acos(c))


def _point_on_segment(p, a, b, eps: float = RAIL_EPS) -> bool:
    """Is `p` strictly inside the straight segment `a`-`b` (not at either end)?"""
    abx, aby = b[0] - a[0], b[1] - a[1]
    apx, apy = p[0] - a[0], p[1] - a[1]
    l2 = abx * abx + aby * aby
    if l2 == 0.0:
        return False
    cross = abx * apy - aby * apx
    if abs(cross) > eps * math.sqrt(l2):
        return False
    t = (apx * abx + apy * aby) / l2
    return eps < t < 1.0 - eps


def _segments_cross(a, b, c, d, eps: float = RAIL_EPS) -> bool:
    """Do the straight segments `a`-`b` and `c`-`d` cross at an interior point of both?
    Touching at an end or running collinear is not a crossing here: the shared-node case
    is excluded by the caller, and collinear overlap is caught as a node on a rail."""
    def orient(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    o1, o2, o3, o4 = orient(a, b, c), orient(a, b, d), orient(c, d, a), orient(c, d, b)
    return (o1 > eps and o2 < -eps or o1 < -eps and o2 > eps) and \
           (o3 > eps and o4 < -eps or o3 < -eps and o4 > eps)


class _Cells:
    """Rail boxes and node points by cell of a uniform grid, about one rail long: only what shares a cell can touch.
    A machine of 60,000 nodes has 3 * 10^9 pairs of rails and a few dozen that could meet."""

    def __init__(self, boxes: Mapping[str, tuple]):
        self.size = 1.0
        if boxes:
            span = max(max(b[2] for b in boxes.values()) - min(b[0] for b in boxes.values()),
                       max(b[3] for b in boxes.values()) - min(b[1] for b in boxes.values()))
            mean = sum(max(b[2] - b[0], b[3] - b[1]) for b in boxes.values()) / len(boxes)
            self.size = max(mean, span / 1024, 1e-3)

    def of_point(self, p) -> tuple:
        return (math.floor(p[0] / self.size), math.floor(p[1] / self.size))

    def of_box(self, box) -> list:
        c0, r0 = self.of_point((box[0], box[1]))
        c1, r1 = self.of_point((box[2], box[3]))
        return [(c, r) for c in range(c0, c1 + 1) for r in range(r0, r1 + 1)]


def geometry_violations(arch: Architecture) -> list[Violation]:
    """R19, R20 and R21: the shape of the rail graph, judged from the declared node
    positions alone.  These need no programme and no technology; they say whether the
    drawing is a surface trap at all.

    R19  no node has more rails than `budget.max_junction_degree` (default 6)
    R20  at every node with two or more rails, any two of them subtend at least
         `budget.min_rail_angle_deg` (default 60)
    R21  rails are planar: no rail passes through a node it does not end at, and no
         two rails cross except at a node they share

    On a machine built in layers (`Device.dim == 3`) R21 reads "rails lie in layers": a
    rail stays in one layer or is a riser, which stands vertical between two adjacent
    layers; and the two planar tests are made layer by layer, since a rail of one layer
    is nowhere near a node or a rail of another.  A planar machine is one layer, and gets
    the verdicts and the words it always did.
    """
    out: list[Violation] = []
    dev = arch.device
    max_deg, min_ang = geometry_limits(arch)
    layered = dev.dim == 3
    for nid in sorted(dev.nodes):
        deg = dev.degree(nid)
        if deg > max_deg:
            out.append(Violation(
                "R19", -1,
                f"node {nid} has degree {deg}, but a junction on this machine may join at "
                f"most {max_deg} rails (budget.max_junction_degree)"))
        segs = list(dev.incidence[nid])
        for i in range(len(segs)):
            for j in range(i + 1, len(segs)):
                ang = rail_angle_deg(dev, nid, segs[i], segs[j])
                if ang < min_ang - R20_TOL_DEG:
                    out.append(Violation(
                        "R20", -1,
                        f"rails {segs[i]} and {segs[j]} meet at {nid} at {ang:.1f} degrees, "
                        f"less than the {min_ang:g} degrees the machine requires "
                        f"(budget.min_rail_angle_deg)"))
    pos = {nid: _xy(n.pos) for nid, n in dev.nodes.items()}
    sids = sorted(dev.segments)
    boxes = {}
    for sid in sids:
        a, b = dev.segments[sid].ends
        pa, pb = pos[a], pos[b]
        boxes[sid] = (min(pa[0], pb[0]) - RAIL_EPS, min(pa[1], pb[1]) - RAIL_EPS,
                      max(pa[0], pb[0]) + RAIL_EPS, max(pa[1], pb[1]) + RAIL_EPS)
    riser: dict[str, bool] = {sid: layered and dev.is_riser(sid) for sid in sids}
    lay: dict[str, int] = {nid: dev.layer_of(nid) for nid in dev.nodes} if layered else {}
    if layered:
        for sid in sids:
            if not riser[sid]:
                continue
            a, b = dev.segments[sid].ends
            pa, pb = pos[a], pos[b]
            if abs(pa[0] - pb[0]) > RAIL_EPS or abs(pa[1] - pb[1]) > RAIL_EPS:
                out.append(Violation(
                    "R21", -1,
                    f"rail {sid} ({a}-{b}) joins layers {dev.layer_name(lay[a])} and "
                    f"{dev.layer_name(lay[b])} but is not vertical; a rail lies in one layer "
                    f"or rises straight up to the next"))
            elif abs(lay[a] - lay[b]) != 1:
                out.append(Violation(
                    "R21", -1,
                    f"rail {sid} ({a}-{b}) joins layers {dev.layer_name(lay[a])} and "
                    f"{dev.layer_name(lay[b])}, which are not adjacent; a riser joins a layer "
                    f"to the next one"))
    cells = _Cells(boxes)
    nodes_in: dict = defaultdict(list)
    for nid, p in pos.items():
        nodes_in[cells.of_point(p)].append(nid)
    rails_in: dict = defaultdict(list)
    for j, sid in enumerate(sids):
        for cell in cells.of_box(boxes[sid]):
            rails_in[cell].append(j)
    for sid in sids:
        if riser[sid]:
            continue
        a, b = dev.segments[sid].ends
        x0, y0, x1, y1 = boxes[sid]
        near = sorted(nid for cell in cells.of_box(boxes[sid]) for nid in nodes_in.get(cell, ()))
        for nid in near:
            if nid == a or nid == b:
                continue
            if layered and lay[nid] != lay[a]:
                continue
            p = pos[nid]
            if p[0] < x0 or p[0] > x1 or p[1] < y0 or p[1] > y1:
                continue
            if _point_on_segment(p, pos[a], pos[b]):
                out.append(Violation(
                    "R21", -1,
                    f"rail {sid} ({a}-{b}) passes through node {nid}, which it does not "
                    f"end at; a rail may only meet a node it is joined to"))
    for i in range(len(sids)):
        s1 = sids[i]
        if riser[s1]:
            continue
        a, b = dev.segments[s1].ends
        bx0, by0, bx1, by1 = boxes[s1]
        near = sorted({j for cell in cells.of_box(boxes[s1]) for j in rails_in[cell] if j > i})
        for j in near:
            s2 = sids[j]
            if riser[s2]:
                continue
            c, d = dev.segments[s2].ends
            if a == c or a == d or b == c or b == d:
                continue
            if layered and lay[a] != lay[c]:
                continue
            cx0, cy0, cx1, cy1 = boxes[s2]
            if cx0 > bx1 or cx1 < bx0 or cy0 > by1 or cy1 < by0:
                continue
            if _segments_cross(pos[a], pos[b], pos[c], pos[d]):
                out.append(Violation(
                    "R21", -1,
                    f"rails {s1} ({a}-{b}) and {s2} ({c}-{d}) cross without a junction; "
                    f"rails may only cross at a node they share"))
    return out


# ---------------------------------------------------------------- R22: one waveform

def motion_signature(v: CycleView, ion: str) -> str:
    """What one ion does in this cycle, as the waveform it needs: the class and, hop by
    hop, the direction -- along a named path as `L0:+1`, on a spur as `spur:inward` /
    `spur:outward`, and anywhere else as the lab-frame direction: `+x`, `-y` along an
    axis, `+x+y@30` off one (see `direction_label`).

    Two ions with the same signature ride the same waveform; two with different ones
    need two cycles under broadcast control.  The compiler's uniformising pass and R22
    agree because they both call this.

    A slot move round a junction corner is ONE hop along the loop, like a straight one:
    the rail into the bend (`enters_bend`) adds no label, and the rail out of it carries
    the loop step, so the ion beside a corner rides the same `L0:+1` waveform as the rest.

    A trap between two closed loops (`is_lane_dock`) is read as the rule set's `lane_dock`
    parameter says (`lane_dock_mirrored`): by lab-frame direction unless it says "mirror",
    and then as a dock, with a crossing -- in from one lane and out to the other -- labelled
    by the two lanes (`_relabel_crossings`).
    """
    dev = v.arch.device
    on_loop = loop_node_set(dev)
    mirror = lane_dock_mirrored(v)
    hops = [(m, hop_label(dev, on_loop, m.src, m.dst, m.seg, mirror=mirror)) for m in v.moves
            if m.ion == ion and not enters_bend(dev, m.src, m.dst, m.seg)]
    if mirror:
        hops = _relabel_crossings(dev, hops)
    return f"{v.instr.cls or 'shuttle'} {','.join(l for _, l in hops)}"


def motion_signatures(v: CycleView, ions=None,
                      cache: dict | None = None) -> dict[str, str]:
    """`motion_signature` for every mover (or for `ions`), in ONE pass over the moves.

    Byte-identical to calling `motion_signature(v, ion)` per ion -- the same hops, in the
    same order, through the same `hop_label` -- but the loop-node set is built once and
    the moves are walked once, where the per-ion call walks every move for every ion.  On
    a 288-slot rotation that is 288 walks of 288 moves.  R4d's counting clause and the
    waveform census (`qccd.cost.waveforms`) ask it every transport cycle.

    `cache`, when given, memoises `hop_label` by `(src, dst, segment id)` -- a pure
    function of the device and the hop -- so a caller replaying one device for a whole
    programme pays for each distinct hop once (`hop_label` scans the loop's node list,
    which on a 288-slot ring is most of a rotation's cost).  It must not be shared
    between devices, nor between two readings of a lane dock (`lane_dock_mirrored`)."""
    dev = v.arch.device
    on_loop = None
    mirror = lane_dock_mirrored(v)
    hops: dict[str, list] = {}
    docks = False                    # a spur:inward was seen: a crossing is possible
    for m in v.moves:
        if ions is not None and m.ion not in ions:
            continue
        key = (m.src, m.dst, m.seg.id)
        label = cache.get(key) if cache is not None else None
        if label is None:
            if on_loop is None:
                on_loop = loop_node_set(dev)
            # "" for the rail into a bend, which `motion_signature` leaves out
            label = ("" if enters_bend(dev, m.src, m.dst, m.seg)
                     else hop_label(dev, on_loop, m.src, m.dst, m.seg, mirror=mirror))
            if cache is not None:
                cache[key] = label
        mine = hops.setdefault(m.ion, [])
        if label:
            mine.append((m, label))
            docks = docks or (mirror and label == "spur:inward")
    cls = v.instr.cls or "shuttle"
    fix = (lambda h: _relabel_crossings(dev, h)) if docks else (lambda h: h)
    return {ion: f"{cls} {','.join(l for _, l in fix(h))}" for ion, h in hops.items()}


def _of_device(dev, name: str, make):
    """A fact of the device alone, worked out once.  A `Device` is immutable and keeps its own
    derived quantities the same way (`cached_property`); the rules ask for theirs at every step
    of a programme, and a machine of thousands of traps has thousands of rails to read each
    time."""
    memo = dev.__dict__
    key = "_rules_" + name
    if key not in memo:
        memo[key] = make()
    return memo[key]


def loop_node_set(dev) -> frozenset[str]:
    """Every node that lies on a named loop or path."""
    def make() -> frozenset[str]:
        out: set[str] = set()
        for lp in dev.loops.values():
            out.update(lp.nodes)
        return frozenset(out)
    return _of_device(dev, "loop_node_set", make)


def conveyor_nodes(dev) -> frozenset[str]:
    """Every node of a CLOSED loop -- a conveyor, whose slots ride one moving potential --
    which the split/merge price asks about (`replay.move_entails`): a hop from one to a dead
    end is a dock.  Closed as the RAILS say: as many rails carry the loop's id as it has nodes
    (an open path of k nodes has k - 1).  Read off the rails rather than `Loop.closed`, because
    the browser is handed the loops as bare node lists and the rails with their `loop`, and it
    must decide this exactly as the replay does (`_conveyorNodes` in engine.js)."""
    count = Counter(s.loop for s in dev.segments.values() if s.loop is not None)
    out: set[str] = set()
    for lid, lp in dev.loops.items():
        if len(lp.nodes) > 2 and count.get(lid, 0) >= len(lp.nodes):
            out.update(lp.nodes)
    return frozenset(out)


def rails_to_loop(dev, on_loop, node: str) -> int:
    """How many rails join `node` to a node on a named path.

    A spur is a dead end, so its off-path end has exactly ONE: a dock, or the first trap
    of a longer spur.  A trap with two is a chord -- both its ends are on the path, as on
    a loop declared through junctions -- and an ion crossing it is translated, not
    docked.  R22 (`hop_label`) and R4d (`spur_actions`) both ask this, so they agree on
    what a spur is.
    """
    return sum(1 for sid in dev.incidence[node] if dev.segments[sid].other(node) in on_loop)


def is_lane_dock(dev, node: str, closed_ids=None) -> bool:
    """Is `node` a LANE DOCK: a trap between two transport lanes, entered from either?

    Its shape: on no named path; exactly two rails, neither on a path; the far end of each on
    exactly one named path, that path a closed loop, the two loops different -- a data
    trap between the two loops of a two-loop conveyor, say.  Two rails to the path make it a chord, which
    `rails_to_loop` alone reads as a translation (#18).

    What one waveform does at such a trap is a fact about its electrodes, and there are two
    answers.  Both are one waveform; no machine plays both in one step.  A rule set says which
    one its machines are built for, with its `lane_dock` parameter (`lane_dock_mirrored`):

    * "translate", the reading of every rule set that does not say: the trap's wells move one
      way.  An ion may leave it for one lane as another enters it from the other lane, both
      moving the same way in the lab frame, and a hop is labelled by that direction.  Goal 3's
      two-loop Conveyor points are compiled for this.
    * "mirror": mirror-symmetric electrodes squeeze the wells at both ends toward the middle,
      so a rider stepping in from EITHER lane makes the same motion in the dock's own frame,
      as a dock above a rail and one below it do (`hop_label`); the reverse sends each ion
      back out of the end of the chain it stands at (R14's chain-end rule decides which side
      that is).  A single hop in or out is labelled like a dead-end spur's, whatever its
      lab-frame direction -- where a loop bends, its docks point different ways.  What stays a
      translation is a CROSSING, in from one lane and out to the other in one cycle, which no
      mirrored waveform does: it is labelled by its two lanes (`_relabel_crossings`).

    `closed_ids`: the loops that count as closed; `Loop.closed` by default.

    Only the motion LABEL reads the parameter (R22, and R4d's off-path clause).  R4d's spur
    clause takes dead ends alone under both readings (see `spur_actions`), and the replay
    prices a hop into a lane dock by its chains, not as a dock: whether docking off a moving
    lane into a trap between two lanes must pay a split and a merge is a cost-model question,
    left as it was."""
    if closed_ids is None:
        closed_ids = dev.closed_loops
    sids = dev.incidence.get(node, ())
    if len(sids) != 2:
        return False
    member = lambda n: dev.loops_of.get(n, ())
    if member(node):
        return False
    lanes = []
    for sid in sids:
        sg = dev.segments[sid]
        if sg.loop is not None:
            return False
        ls = member(sg.other(node))
        if len(ls) != 1 or ls[0] not in closed_ids:
            return False
        lanes.append(ls[0])
    return lanes[0] != lanes[1]


def lane_docks(dev, closed_ids=None) -> frozenset[str]:
    """Every lane dock of the device (`is_lane_dock`).  Only a node with two rails to the
    path can be one, so the full test runs on chords alone."""
    on_loop = loop_node_set(dev)
    return frozenset(n for n in dev.nodes if n not in on_loop
                     and rails_to_loop(dev, on_loop, n) == 2 and is_lane_dock(dev, n, closed_ids))


def lane_dock_mirrored(v) -> bool:
    """Does the rule set judging this cycle read a lane dock as mirrored (`is_lane_dock`)?
    It says so with `param lane_dock = "mirror";`, which reaches a rule as `config`."""
    config = getattr(v, "config", None)
    return isinstance(config, Mapping) and config.get("lane_dock") == "mirror"


def is_dock_end(dev, on_loop, node: str, mirror: bool = False) -> bool:
    """The off-path end of a dock: a dead end (one rail to the path) or, where lane docks are
    read as mirrored (`mirror`), a lane dock."""
    r = rails_to_loop(dev, on_loop, node)
    return r == 1 or (mirror and r == 2 and is_lane_dock(dev, node))


def _relabel_crossings(dev, hops: list) -> list:
    """`hops`: one ion's (move, label) in the order it makes them in a cycle.  A lane-dock
    CROSSING -- `spur:inward` into a dock, then `spur:outward` out of it to the OTHER lane --
    is no dock and undock: it is a translation through the dock, from lane P to lane Q.  Both
    its hops are labelled `across:P>Q`, in the dock's own frame like the dock itself: every
    crossing from P to Q is one waveform (the same way through every dock between the two loops), and
    one from Q to P is another -- so two opposite crossings never share one (#18).  A dead
    end has one neighbour, so an in-and-out there returns where it came from and is never a
    crossing: on a device without lane docks this changes nothing.  Called only where lane
    docks are read as mirrored (`lane_dock_mirrored`)."""
    out = list(hops)
    for k in range(len(out) - 1):
        (a, la), (b, lb) = out[k], out[k + 1]
        if la == "spur:inward" and lb == "spur:outward" and a.dst == b.src and a.src != b.dst:
            lane = lambda n: min(dev.loops_of.get(n, ()))
            label = f"across:{lane(a.src)}>{lane(b.dst)}"
            out[k], out[k + 1] = (a, label), (b, label)
    return out


#: Added before `direction_label` rounds an angle to whole degrees, so that a rail at
#: exactly x.5 degrees (a chord of an 8-site circle runs at 112.5) rounds the same way in
#: Python, OCaml and JavaScript.  Their `atan2` can come from different libms (V8 ships
#: its own) and may differ in the last bit; without the nudge
#: `floor(112.49999999999999 + 0.5)` and `floor(112.5 + 0.5)` would label one hop 112 in
#: the verifier and 113 in the router.  A last-bit difference is ~1e-14 degrees, far
#: inside the nudge, and no rail anyone draws sits 1e-9 degrees below a half degree.
HOP_ANGLE_TIE = 1e-9


def direction_label(dx: float, dy: float, dz: float = 0.0) -> str:
    """A hop's lab-frame direction, as R22 labels a hop that has no path or spur to be
    labelled by: `+x`, `-y` (or `0`) along an axis, and off an axis the signs AND the
    angle, `+x+y@30` -- whole degrees counter-clockwise from +x, in [0, 360).

    A hop up or down a riser is `+z` or `-z`.  (A rail that changes layer without being
    vertical breaks R21; its label is the `z` sign in front of the planar one, so that it
    is at least never mistaken for a hop inside a layer.)

    The signs alone were the label until 2026-10 (issue #19), and they are too coarse:
    rails at 30 and 60 degrees both read `+x+y`, so R22 let one broadcast waveform drive
    two hops in two directions.  Only PARALLEL hops share a waveform, so the angle is
    part of the label.  Whole degrees, so that a 60-degree rail a generator stored as
    59.99998 is still parallel to one stored as 60.0; `floor(x + 0.5)` rather than
    `round`, whose half-to-even has no twin in OCaml or JavaScript.  The signs stay in
    front so that an axis-aligned hop -- every hop on a grid, a ladder or a rectangular
    ring -- keeps its old label byte for byte; and a hop at 45 degrees is `+x+y@45` like
    any other.
    """
    if dz > RAIL_EPS or dz < -RAIL_EPS:
        flat = direction_label(dx, dy)
        return ("+z" if dz > 0.0 else "-z") + ("" if flat == "0" else flat)
    sx = "+x" if dx > RAIL_EPS else "-x" if dx < -RAIL_EPS else ""
    sy = "+y" if dy > RAIL_EPS else "-y" if dy < -RAIL_EPS else ""
    if not (sx and sy):
        return (sx + sy) or "0"
    deg = math.degrees(math.atan2(dy, dx))
    if deg < 0.0:
        deg += 360.0
    return f"{sx}{sy}@{math.floor(deg + 0.5 + HOP_ANGLE_TIE) % 360}"


def hop_label(dev, on_loop, src: str, dst: str, seg, mirror: bool = False) -> str:
    """One hop's motion label, the unit R22's signature is made of: `L0:+1` along a
    named path, `spur:inward` / `spur:outward` on a spur, else the lab-frame direction
    (`direction_label`).  `mirror`: a trap between two closed loops is a dock too
    (`is_lane_dock`, the rule set's `lane_dock = "mirror"`); a router that compiles for such
    a rule set passes it, so what it packs into a cycle is what R22 reads."""
    # A riser first: a hop between two layers is `+z` or `-z` whatever stands at its ends.
    # It is never a dock -- a spur's label says which way a mirrored pair of electrodes is
    # taken, and up is not the mirror image of down.
    if dev.dim == 3 and dev.layer_of(src) != dev.layer_of(dst):
        a, b = dev.nodes[src].pos, dev.nodes[dst].pos
        return direction_label(float(b[0]) - float(a[0]), float(b[1]) - float(a[1]),
                               float(b[2]) - float(a[2]))
    loop = seg.loop
    # CLOSED loops only.  A rotation is one waveform whose ions move in different lab-frame
    # directions, so the loop-relative step is the honest label there.  An open path's `+1`
    # is a plain translation, and two parallel rails shifted the same way are one waveform:
    # labelling those `TOP:+1` and `BOTTOM:+1` invents a difference the electrodes do not
    # have, and made R22 refuse a legal shift of both rails of a ladder.
    if loop is not None and loop in dev.loops and dev.loops[loop].closed:
        at = dev.loop_positions[loop]
        if src in at and dst in at:
            k = len(at)
            d = (at[dst] - at[src]) % k
            d = d if d <= k // 2 else d - k
            return action_label(loop, d)
    # A spur is labelled by which way it is taken, not by where it points: one waveform
    # on symmetric spur electrodes docks the riders above a rail and below it alike.
    # That holds only for a DEAD END, whose off-path end has one rail to the path.  A trap
    # between two path nodes is a chord, and labelling it this way gave J1->T->J2 and
    # J2->T->J1 the same signature `spur:inward,spur:outward` -- two opposite
    # translations on one waveform (issue #18).  A chord is labelled by direction --
    # except, under `mirror`, a LANE DOCK (`is_lane_dock`), a trap between two loops: one
    # hop into it or out of it is a dock, and the crossing that #18 is about is relabelled
    # by its two lanes where the whole trip is seen (`_relabel_crossings`).
    if loop is None and (src in on_loop) != (dst in on_loop):
        if is_dock_end(dev, on_loop, dst if src in on_loop else src, mirror):
            return "spur:inward" if src in on_loop else "spur:outward"
    a, b = _xy(dev.nodes[src].pos), _xy(dev.nodes[dst].pos)
    return direction_label(b[0] - a[0], b[1] - a[1])


def enters_bend(dev, src: str, dst: str, seg) -> bool:
    """Is this hop the rail INTO a bend of the closed loop it runs along?

    A bend (`Device.is_bend`: a bare junction where only the loop's two rails meet) is
    passed inside one slot move, never stopped on, so the move round a junction corner is
    slot -> bend -> slot.  Its motion is one step along the loop, the same as a straight
    hop's, and R22 must read it so: the signature leaves the rail into the bend out and
    labels the rail out of it (`hop_label`, `L0:+1`).  Only on a CLOSED loop, where a hop
    is labelled by its loop step; a lab-frame label (an open path, a lattice turning at a
    degree-2 junction) names the direction of every rail and is left as it was.
    """
    if not dev.is_bend(dst):
        return False
    loop = seg.loop
    if loop is None or loop not in dev.loops or not dev.loops[loop].closed:
        return False
    seq = dev.loops[loop].nodes
    return dst in seq and src in seq


def broadcasts_of(dev, nodes) -> frozenset[str]:
    """The broadcasts that drive a move through `nodes`, on a machine that declares one for
    each closed loop (`Architecture.broadcast_per_loop`): the closed loops the move touches.

    A turn of a loop touches that loop alone.  So does a dock or an undock, whose rail has a
    slot of the loop at one end: a loop's broadcast drives its slots, the traps beside them
    included.  A crossing, in from one loop and out to another, is moved by both.  A move
    that touches no closed loop is on the broadcast of the rest of the machine, named ""."""
    loops_of, closed = dev.loops_of, dev.closed_loops
    out = {lid for n in nodes for lid in loops_of.get(n, ()) if lid in closed}
    if out:
        return frozenset(out)
    if dev.dim == 3 and len(dev.layers) > 1:
        # on a machine built in layers the rest of each layer is that layer's broadcast
        return frozenset(_LAYER + dev.layer_name(dev.layer_of(n)) for n in nodes)
    return _REST


_REST = frozenset({""})
#: how the broadcast of the rest of a layer is named (no loop's id begins so)
_LAYER = "/layer "


def broadcast_groups(sets: Mapping) -> list[list]:
    """`sets`: mover -> the broadcasts that drive it (`broadcasts_of`).  The movers in groups,
    each group the movers that one waveform reaches directly or through a mover on two
    broadcasts: "moved by a common broadcast" is not transitive when a crossing is on two, but
    "does the same thing as" is, so the movers of one group must all do one thing, and movers
    of two groups are driven apart.  Groups and members keep the order they were given in."""
    parent: dict = {}

    def find(x):
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for bs in sets.values():
        first = None
        for b in sorted(bs):
            if first is None:
                first = find(b)
            else:
                parent[find(b)] = first
    groups: dict = {}
    for mover, bs in sets.items():
        groups.setdefault(find(min(bs)), []).append(mover)
    return list(groups.values())


def r22_uniform_motion(v: CycleView) -> list[Violation]:
    """R22.  Under broadcast control one cycle is one waveform, so every ion that moves in
    a cycle must do the exact same thing; a site may opt out, never do something else."""
    if v.instr.type != "simd" or not v.moves:
        return []
    if str(v.arch.control.get("model", "simd_classes")) == "direct":
        return []
    if device_exchange(v):
        return []                # one waveform by construction; see `device_exchange`
    dev = v.arch.device
    if dev.dim == 3 and len(dev.layers) > 1 and not v.arch.broadcast_per_loop:
        # EACH LAYER HAS A BROADCAST OF ITS OWN.  Two layers are two sets of electrodes on
        # two sets of DACs, so one cycle is one waveform PER LAYER: the ions that move in
        # layer A do one thing, and those in layer B may do another.  An ion on a riser
        # leaves one layer's electrodes and arrives on the other's, so its motion is in
        # both layers' cycles.
        movers: dict[int, list[str]] = {}
        for m in v.moves:
            for k in sorted({dev.layer_of(m.src), dev.layer_of(m.dst)}):
                mine = movers.setdefault(k, [])
                if m.ion not in mine:
                    mine.append(m.ion)
        all_sigs = motion_signatures(v)
        out: list[Violation] = []
        for k in sorted(movers):
            sigs = sorted({all_sigs[ion] for ion in movers[k]})
            if len(sigs) > 1:
                out.append(Violation(
                    "R22", v.instr.id,
                    f"in layer {dev.layer_name(k)}, {len(movers[k])} ions move in "
                    f"{len(sigs)} different ways in one cycle ({sigs[0]} and {sigs[1]}); "
                    f"one cycle is one waveform a layer, so unlike motions in one layer "
                    f"need {len(sigs)} cycles"))
        return out
    each = motion_signatures(v)
    sigs = sorted(set(each.values()))
    if len(sigs) <= 1:
        return []
    if v.arch.broadcast_per_loop:
        # EACH CLOSED LOOP HAS A BROADCAST OF ITS OWN, because the machine says so.  One cycle
        # is then one waveform PER LOOP: the ions one loop's electrodes move do one thing, and
        # those of another loop may do another.  An ion that crosses from one loop to another
        # is moved by both (`broadcasts_of`, `broadcast_groups`).
        touched: dict[str, set[str]] = {}
        for m in v.moves:
            touched.setdefault(m.ion, set()).update((m.src, m.dst))
        out = []
        for group in broadcast_groups({i: broadcasts_of(dev, ns) for i, ns in touched.items()}):
            mine = sorted({each[i] for i in group})
            if len(mine) > 1:
                on = sorted(set().union(*(broadcasts_of(dev, touched[i]) for i in group)))
                off = [x for x in on if x == "" or x.startswith(_LAYER)]
                where = ("off every closed loop" if off == on else
                         "on loop " + ", ".join(x for x in on if x not in off))
                out.append(Violation(
                    "R22", v.instr.id,
                    f"{where}, {len(group)} ions move in {len(mine)} different ways in one "
                    f"cycle ({mine[0]} and {mine[1]}); one cycle is one waveform a loop, so "
                    f"unlike motions on one loop need {len(mine)} cycles"))
        return out
    return [Violation(
        "R22", v.instr.id,
        f"{len(each)} ions move in {len(sigs)} different ways in one cycle "
        f"({sigs[0]} and {sigs[1]}); one cycle is one waveform, so unlike motions need "
        f"{len(sigs)} cycles")]


# ---------------------------------------------------------------- R23: junctions are crossed
#
# R2 says how MANY ions a junction holds at an instant (one).  It does not say an ion may
# stay, and a router that reads it as a capacity parks ions there: on a hexagon lattice
# whose corners were declared as sites, a Steane round stopped an ion on a corner 77 times,
# once for 17 instructions, with empty traps on every side (reported 2026-09-29).  An ion
# standing where three rails meet blocks every route through it.
#
# Two things are NOT that, and the rule says so rather than failing them:
#
#   * a slot of a loop the programme ROTATES.  A conveyor carries every ion on it through
#     every slot, the dock slots of a ring included; the ion is being conveyed, and it is
#     the device's design, not a router's choice, that the slot has a spur on it.
#   * a device with NO ROOM off its junctions.  If the traps where fewer than three rails
#     meet cannot hold the programme's ions, some ion has to stand on a crossing.
#
# Room is counted the way the compiler counts it (`Arch.eff_capacity`): a trap's capacity,
# capped at R13's chain limit.

#: R13's bound on a chain that will host a gate; the compiler's `gate_chain_limit`.
R23_CHAIN_LIMIT = 15


def r23_junctions_crossed(v: CycleView) -> list[Violation]:
    """R23.  Reported once per stay, at the first cycle the ion is seen resting."""
    dev = v.arch.device
    cache = v.config if isinstance(v.config, dict) else {}
    facts = cache.get("_r23")
    if facts is None or facts[0] is not dev:
        junctions = frozenset(dev.junction_nodes)
        room = sum(min(n.capacity, R23_CHAIN_LIMIT) for i, n in dev.nodes.items()
                   if n.kind == "site" and i not in junctions)
        # the SLOTS of a conveyed loop, where it carries ions (`Device.loop_slots`); a bend
        # has two rails, so it is never a junction to exempt in the first place
        conveyor = frozenset(n for lid in (v.config.get("rotated_loops") or ())
                             if lid in dev.loops for n in dev.loop_slots(lid))
        facts = (dev, junctions - conveyor, room, set())
        cache["_r23"] = facts
    _, parked_on, room, resting = facts
    if not parked_on or room < len(v.pos_after):
        resting.clear()
        return []
    now = {(ion, s) for ion, s in v.pos_after.items() if s in parked_on}
    new = sorted(now - resting)
    resting.clear()
    resting.update(now)
    return [Violation(
        "R23", v.instr.id,
        f"ion {ion} comes to rest on junction {s} ({dev.degree(s)} rails meet there) while "
        f"the traps off the junctions have room for all {len(v.pos_after)} ions "
        f"({room} places); a junction is crossed in one move, not stood on")
        for ion, s in new]


# ---------------------------------------------------------------- C1-C10: C2LR swap-or-stay
#
# docs/c2lr.md section 4.  Every C rule judges a C2LR device only, from the facts the replay
# put on the view (`CycleView.c2lr`, a `qccd.verify.c2lr.C2LRStep`); on any other device the
# view carries none and they are silent.  C3, C4 and C9 hold by construction of the replay
# and are checked anyway, so a regression in the expansion shows as a rule; C8 is recorded,
# not decided, and C10 is a fact about the document (`qccd.verify.c2lr_document_violations`).

def _c2lr_legs(v: CycleView) -> frozenset[str]:
    from ..arch.c2lr import geometry
    return frozenset(geometry(v.arch).legs)


def c1_one_crystal(v: CycleView) -> list[Violation]:
    """C1.  A leg holds one crystal, or two between an enter and the next exit of the same
    step type.  Judged at the instants the rule language judges (`occupancy` and
    `entered`): before the cycle when nothing judged that state yet, during a cycle that
    moves (a leg counts the larger of before and after, plus what passes through), and
    after; and every exit from a leg the exception covers is the entered crystal's, by the
    variation it entered by."""
    step = v.c2lr
    if step is None:
        return []
    legs = _c2lr_legs(v)
    out: list[Violation] = []

    def judge(occ: Mapping[str, int], ok: frozenset[str], when: str) -> None:
        for leg in sorted(legs):
            n = occ.get(leg, 0)
            if n > 1 and leg not in ok:
                out.append(Violation("C1", v.instr.id,
                                     f"leg {leg} holds {n} crystals {when}, but a leg holds one, "
                                     f"or two only between a swap-or-stay enter and its exit"))

    if step.check_before:
        judge(v.occ_before, step.excepted_before, "before the step")
    if v.instr.type == "simd" and v.moves:
        during = {leg: max(v.occ_before.get(leg, 0), v.occ_after.get(leg, 0))
                  + (v.transits or {}).get(leg, 0) for leg in legs}
        judge(during, step.excepted_before | step.excepted_after, "during the step")
    judge(v.occ_after, step.excepted_after, "after the step")
    out += [Violation("C1", v.instr.id, m) for m in step.c1]
    return out


def c2_bits_only(v: CycleView) -> list[Violation]:
    """C2.  A C2LR step's only per-leg choice is the direction bit.  A template with any
    other per-crystal field is refused before it replays (`qccd.ir.tsir.template_problems`);
    what is left to judge is a step of a C2LR class that writes its own routes."""
    step = v.c2lr
    return [] if step is None else [Violation("C2", v.instr.id, m) for m in step.c2]


def c3_axes_independent(v: CycleView) -> list[Violation]:
    """C3.  Horizontal and vertical legs choose independently in one step: the template
    carries one bit per crystal and no field per axis, so there is nothing to tie them."""
    return []


def c4_one_waveform(v: CycleView) -> list[Violation]:
    """C4.  A step is C2LR, the shared junction waveform, C2LR⁻¹: one primitive, priced
    once whatever moves (`CostModel.c2lr_step`).  By construction of the replay."""
    return []


def c5_leg_centres(v: CycleView) -> list[Violation]:
    """C5.  Every crystal at rest is at a leg centre: a C2LR machine has nowhere else to hold
    one.  A template step ends there by construction; a plain move or a placement may not."""
    if v.c2lr is None:
        return []
    legs = _c2lr_legs(v)
    out = []
    states = [(v.pos_before, "before")] if v.c2lr.check_before else []
    states.append((v.pos_after, "after"))
    for pos, when in states:
        for ion, s in sorted(pos.items()):
            if s not in legs:
                out.append(Violation("C5", v.instr.id,
                                     f"crystal {ion} rests at {s} {when} the step, which is not a "
                                     f"leg; every crystal ends a step at a leg centre"))
    return out


def c6_matching(v: CycleView) -> list[Violation]:
    """C6.  A swap-or-stay step's pairs are the machine's matching under one variation: every
    crystal it shifts toward a junction has a partner leg there, the machine offers the
    variation, and the rule set allows its form (`c2lr_forms`: `c2lr-demonstrated` allows
    the diagonals only)."""
    step = v.c2lr
    if step is None or not step.exchange:
        return []
    out = [Violation("C6", v.instr.id, m) for m in step.c6]
    forms = v.config.get("c2lr_forms") if isinstance(v.config, Mapping) else None
    if forms is not None and step.variation is not None and step.variation.form not in forms:
        out.append(Violation(
            "C6", v.instr.id,
            f"a {step.variation.form} step ({step.variation.label}), which this rule set does "
            f"not allow (it allows {', '.join(sorted(forms)) or 'none'}): the two-pair "
            f"checkerboard steps were not demonstrated in arXiv:2403.00756"))
    return out


def c7_no_junction_rest(v: CycleView) -> list[Violation]:
    """C7.  No crystal ends a step in a junction -- R23 without its room clause, because a
    C2LR lattice has a leg for every crystal it can hold."""
    if v.c2lr is None:
        return []
    js = frozenset(v.arch.device.junction_nodes)
    out = []
    states = [(v.pos_before, "before")] if v.c2lr.check_before else []
    states.append((v.pos_after, "after"))
    for pos, when in states:
        for ion, s in sorted(pos.items()):
            if s in js:
                out.append(Violation("C7", v.instr.id,
                                     f"crystal {ion} rests on junction {s} {when} the step"))
    return out


def c9_every_crystal_heated(v: CycleView) -> list[Violation]:
    """C9.  Every crystal plays every waveform: a C2LR step heats every crystal on the machine,
    the ones that stay included (the replay's charge)."""
    step = v.c2lr
    if step is None or not step.template:
        return []
    missed = sorted(set(v.pos_before) - set(step.heated))
    if not missed:
        return []
    return [Violation("C9", v.instr.id,
                      f"{len(missed)} crystal(s) not heated by the step's waveform "
                      f"(e.g. {missed[:4]})")]


def c2lr_document_violations(arch: Architecture) -> list[Violation]:
    """C10, once per programme: a C2LR machine's control is a fixed set of shared signals plus
    one digital input and one switch per leg (arXiv:2403.00756, p4: 27 shared analog
    signals), so its document says so -- and its drawing is the lattice of legs those inputs
    drive."""
    from ..arch.c2lr import NotC2LR, declared, geometry
    try:
        geometry(arch)
    except NotC2LR as exc:
        return [Violation("C10", -1, f"the machine declares C2LR control but is not a lattice of "
                                     f"legs: {exc}")]
    d = declared(arch)
    out = []
    sig = d.get("shared_signals")
    if isinstance(sig, bool) or not isinstance(sig, int) or sig < 1:
        out.append(Violation("C10", -1, "the machine's control.c2lr declares no number of shared "
                                        "analog signals (shared_signals)"))
    for key, what in (("inputs_per_leg", "digital input"), ("switches_per_leg", "switch")):
        if d.get(key) != 1:
            out.append(Violation("C10", -1, f"the machine's control.c2lr gives each leg "
                                            f"{d.get(key)!r} {what}(s) ({key}); C2LR's per-leg "
                                            f"control is exactly one"))
    return out


#: C2LR's rules, apart from `RULE_STATEMENTS` on purpose: those 28 are what every page and
#: the browser's mirror list, and these judge one kind of device only.  The catalogue
#: (`qccd/ruleset/library/catalogue.rules`) is where they are written in full.
C2LR_RULE_STATEMENTS: Mapping[str, str] = {
    "C1": "a leg holds one crystal, or two between an enter and the next exit of the same step type",
    "C2": "a C2LR step's only per-leg choice is the direction bit",
    "C3": "horizontal and vertical legs choose independently in one step",
    "C4": "a step is C2LR, one shared junction waveform, C2LR⁻¹",
    "C5": "every crystal ends a step at a leg centre",
    "C6": "a step's pairs are the machine's matching under one variation the rule set allows",
    "C7": "no crystal ends a step in a junction",
    "C8": "the COM frequency is held during a shift (recorded from the primitive, not decided)",
    "C9": "every crystal is heated by every waveform",
    "C10": "control is the fixed shared signals plus one input and one switch per leg",
}
C2LR_RULE_SOURCES: Mapping[str, str] = {r: "arXiv:2403.00756" for r in C2LR_RULE_STATEMENTS}


def r12_intra_parallelism(v: CycleView) -> list[Violation]:
    if v.instr.type != "gate":
        return []
    per_site: Counter[str] = Counter()
    for operands in iter_operands(v.instr):
        # intra-trap parallelism is 1 for a gate of ANY arity: one trap, one beam
        site = v.pos_before.get(operands[0])
        if site is not None:
            per_site[site] += 1
    return [
        Violation("R12", v.instr.id, f"{n} gates in trap {site} in one cycle; intra-trap parallelism is 1")
        for site, n in per_site.items()
        if n > 1
    ]


def r13_chain_length(v: CycleView, limit: int = 15) -> list[Violation]:
    if v.instr.type != "gate":
        return []
    out = []
    for site in set(v.gate_sites()):
        occ = v.occ_before.get(site, 0)
        if occ > limit:
            out.append(
                Violation(
                    "R13",
                    v.instr.id,
                    f"2Q gate in a chain of {occ} ions at {site}; gate time degrades "
                    f"sharply above ~{limit}",
                )
            )
    return out


def r14_split_at_edge(v: CycleView) -> list[Violation]:
    """An ion splits out of its chain only from the end that faces the rail it leaves by.

    Read from the order inside the chains (`qccd.verify.chains`, kept by the replay): an ion
    with a staying ion between it and that end needs physical swaps first, `swap`
    instructions, and a programme that has none asks for something no trap can do.  A chain
    of two is no exception: its far ion has the near one in the way.
    """
    inside = set(v.chain.from_inside) if v.chain is not None else set()
    out, seen = [], set()
    for m in v.moves:
        if "split" not in m.entails or m.ion not in inside or m.ion in seen:
            continue
        seen.add(m.ion)
        out.append(
            Violation(
                "R14",
                v.instr.id,
                f"ion {m.ion} splits from inside its chain at {m.src}: an ion stands between "
                f"it and the end it leaves by, and no swap brought it there",
            )
        )
    return out


#: Rules evaluated once per replayed cycle.
CYCLE_RULES: Mapping[str, Callable[[CycleView], list[Violation]]] = {
    "R1": r1_capacity,
    "R2": r2_junction_exclusive,
    "R3": r3_segment_capacity,
    "R4": r4_simd_classes,
    "R4d": r4_drivable,
    "R4b": r4b_intra_inter,
    "R5": r5_no_exchange,
    "R6": r6_capability,
    "R6b": r6b_colocation,
    "R7": r7_thermal,
    "R8": r8_bijection,
    "R11": r11_unidirectional,
    "R12": r12_intra_parallelism,
    "R13": r13_chain_length,
    "R14": r14_split_at_edge,
    "R22": r22_uniform_motion,
    "R23": r23_junctions_crossed,
    # C2LR swap-or-stay (docs/c2lr.md section 4); silent on every other device
    "C1": c1_one_crystal,
    "C2": c2_bits_only,
    "C3": c3_axes_independent,
    "C4": c4_one_waveform,
    "C5": c5_leg_centres,
    "C6": c6_matching,
    "C7": c7_no_junction_rest,
    "C9": c9_every_crystal_heated,
}


def check_cycle(view: CycleView, only: Sequence[str] | None = None) -> list[Violation]:
    out: list[Violation] = []
    for name, fn in CYCLE_RULES.items():
        if only is not None and name not in only:
            continue
        out.extend(fn(view))
    return out


def _rule_order(rule: str) -> tuple[int, str]:
    """R1 < R4 < R4b < R4d < R7 < R7b ... -- numeric first, then the letter suffix."""
    digits = "".join(c for c in rule[1:] if c.isdigit())
    return (int(digits or 0), rule)


def rule_statements() -> dict[str, dict[str, str]]:
    return {
        r: {"statement": RULE_STATEMENTS[r], "sources": RULE_SOURCES.get(r, "")}
        for r in sorted(RULE_STATEMENTS, key=_rule_order)
    }
