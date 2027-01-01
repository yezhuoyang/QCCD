"""A dedicated Helios scheduler: sixteen ions a cooling, a crystal shift, trains through the junction
(`compile_helios(..., scheduler=True)`; off by default, and then nothing here runs).

It was written to reproduce a published Helios experiment (the colour-code memory of arXiv:2610.24077)
and schedules a layer the way the Helios paper describes the machine working (arXiv:2511.05465, Sec. II;
Ke Sun's slides "Helios Rules and Layout", 2026-12-02, H5, H8, H9, H14-H18).  It is not Quantinuum's
compiler.  Against the baseline router (`helios_router.compile_helios`) it keeps the homes on the ring,
the ring's turns, the zones' play in the circuit's order (R25), the certificate, broadcast packing and
the replay, and changes how a batch is chosen, cooled and moved:

    batches      a batch is up to EIGHT ready two-qubit gates, a pair in every operation zone: those
                 whose ions are nearest the junction on the ring (a gate is ready when every operation
                 before it, on both its qubits, is on one qubit; those run in the zone before the gate).
                 Only when no gate is ready does a batch of up to sixteen single qubits go (the data
                 preparation and the final readout).
    cooling      the batch is cooled once, where it stands, by a cooling that names its ions and runs
                 in the background (`cool ... background=True`); under it the NEXT batch is sorted
                 into the caches (rule HS5); a `barrier` closes it.
    the shift    the pairs standing in the four two-qubit zones are gated; then every pair moves one
                 zone outward as one crystal, in one step (the pair in a leg's last zone goes on to leg
                 storage); the pairs that arrived in the two-qubit zones are re-cooled (a `cool` whose
                 meta says `recool`, the machine's ~300 us) and gated.  (Sec. II.3; H8, H9; rule HS8.)
    trains in    an ion is taken off the ring by ONE move, from where it stands to its place in the
                 cache, when every ring site between it and the junction is empty; and it FOLLOWS the
                 ion before it (`meta.train = "follow"`) when that one set off from the next site for
                 the next cache place.  An ion with others in its way is brought to R0 by turning the
                 ring, as the baseline does.
    leg storage  a played batch moves on into its leg's storage, a stack (H14-H18): the legs move as
                 trains, single file, one site a step.
    trains out   every ion goes back to the ring when the next batch, taken from the ring alone, would
                 be short of gates, or leg storage is short: the ions standing in a cache leave as one
                 train, the first to its ring site and each further one following.  A leg's ions go to
                 the ring sites on its side of the junction.

Three of these need a machine that says it can: zone rails that carry a pair, a re-cool and a following
time (`qccd.arch.helios.shift_machine`); on any other machine the scheduler refuses.  Every instruction
is replayed and judged like any other programme's, by the rule set `helios-shift`.
"""

from __future__ import annotations

from collections import deque
from typing import Sequence

from ..arch import Architecture
from ..ir.gate_sets import DEFAULT as DEFAULT_GATE_SET, resolve as resolve_gate_set
from ..ir.tsir import Participant, TSIR
from ..verify.chains import Chains
from . import helios_router as hr
from .c2lr_router import GATES_2Q, Refused, RouteError, _parse
from .layered import Emitter, certificate

COMPILER_NAME = "helios-scheduler (dedicated): sixteen a cooling, crystal shift, trains through the junction"
LEGS = hr.LEGS
#: the side of the junction a leg's ions go back to the ring by: R0 (0) or the ring's last site (-1)
SIDE = {"U": 0, "L": -1}
#: what the last compile did: its batches, shifts and re-cools, and the ions taken in and out
STATS: dict = {}


class _Schedule(hr._Helios):
    """The baseline's machine state, with each leg as a line of sites from the junction outwards (the
    cache, the four zones, leg storage) on which ions move one behind another, or a pair as a crystal."""

    def __init__(self, arch: Architecture, em: Emitter, ion: dict[int, str], home: dict[int, int]):
        super().__init__(arch, em, ion, home)
        dev = arch.device
        self.leg: dict[str, list[str]] = {}
        self.base: dict[str, int] = {}                  # the first leg-storage site's index
        for g, zs in LEGS.items():
            last = max((n for n in dev.nodes if n.startswith(f"{g}L") and n[2:].isdigit()), key=lambda n: int(n[2:]))
            path = hr._path(arch, f"{g}C0", last)
            self.leg[g] = [n for n in path if dev.nodes[n].kind == "site"]
            self.base[g] = self.leg[g].index(zs[-1]) + 1
        self.idx = {n: (g, i) for g, ns in self.leg.items() for i, n in enumerate(ns)}
        self.cap = {n: int(dev.nodes[n].capacity or 1) for ns in self.leg.values() for n in ns}
        self.ncache = {g: self.idx[LEGS[g][0]][1] for g in LEGS}       # cache sites before the first zone
        self.at: dict[int, tuple[str, int]] = {}        # qubit -> (leg, index) while it is in a leg
        self.tgt: dict[int, int] = {}                   # ... and the index it is going to
        self.real: dict[int, int] = {}                  # ... a presorted ion's zone index, while it waits in the cache
        self.seq: dict[int, int] = {}                   # ... and when it came in (the order along the leg)
        self.bat: dict[int, int] = {}                   # ... and in which batch
        self.nbat = 0
        self.new: set[int] = set()                      # the batch that waits in the caches
        self.coming: dict[str, list[int]] = {}          # ... and the zones it is for
        self.stored: dict[str, list[int]] = {g: [] for g in LEGS}      # leg storage's stack, the outermost ion first
        self._n = 0
        self.x0 = hr._path(arch, self.slots[0], self.leg["U"][0])[1]
        self.last_in = None             # (instruction count, leg, side, home, cache index) of the last ion taken in
        self.n_follow_in = self.n_in = self.n_follow_out = self.n_out = self.n_direct = 0

    # ------------------------------------------------------------ helpers

    def _occ(self, g: str) -> dict[int, list[int]]:
        occ: dict[int, list[int]] = {}
        for q, (gg, i) in self.at.items():
            if gg == g:
                occ.setdefault(i, []).append(q)
        return occ

    def _via(self, nodes: Sequence[str]) -> tuple[str, ...]:
        dev = self.arch.device
        return tuple(dev.segment_between(a, b).id for a, b in zip(nodes, nodes[1:]))

    def _cross(self, q: int, src: str, dst: str, ops: Sequence[int]) -> None:
        self.em.emit(type="simd", cls="helios_shuttle", mode="inter",
                     participants=(Participant(self.ion[q], src, dst, via=self._hop(src, dst)),),
                     meta={"kind": "helios_route", "op": list(ops)})

    def _lone(self, q: int, nodes: Sequence[str], ops: Sequence[int], follow: bool = False) -> None:
        """One ion along `nodes` in one step; with `follow`, behind the ion of the step before."""
        meta = {"kind": "helios_route", "op": list(ops)}
        if follow:
            meta["train"] = "follow"
        self.em.emit(type="simd", cls="helios_shuttle", mode="inter",
                     participants=(Participant(self.ion[q], nodes[0], nodes[-1], via=self._via(nodes)),), meta=meta)

    def _train(self, movers, step: int, ops: Sequence[int]) -> None:
        """One transport step: every mover one site along its leg (`step` +1 outward, -1 inward)."""
        parts = []
        for q in sorted(movers):
            g, i = self.at[q]
            a, b = self.leg[g][i], self.leg[g][i + step]
            parts.append(Participant(self.ion[q], a, b, via=self._hop(a, b)))
            self.at[q] = (g, i + step)
        self.em.emit(type="simd", cls="helios_shuttle", mode="inter", participants=tuple(parts),
                     meta={"kind": "helios_train", "op": list(ops)})

    def _free_side(self, side: int, ops: Sequence[int]) -> bool:
        """Make R0 (side 0) or the last ring site (side -1) free: the unbroken run of ions standing at it
        moves one site away from the junction, into the first hole.  One rotate step, nobody crosses."""
        k = len(self.slots)
        on = {self.home[p]: p for p in self.ion if p not in self.zone_of}
        edge, away = (0, 1) if side == 0 else (k - 1, -1)
        run, j = [], edge
        while j in on and len(run) < k:
            run.append(on[j])
            j = (j + away) % k
        if not run:
            return True
        if len(run) >= k - 1:
            return False
        parts = tuple(Participant(self.ion[p], self.slots[self.home[p]], self.slots[(self.home[p] + away) % k],
                                  via=self._hop(self.slots[self.home[p]], self.slots[(self.home[p] + away) % k]))
                      for p in sorted(run))
        self.em.emit(type="simd", cls=hr.ROTATE[away], mode="inter", participants=parts,
                     meta={"kind": "helios_rotate", "op": list(ops)})
        for p in run:
            self.home[p] = (self.home[p] + away) % k
        return True

    def _ring_run(self, h: int, side: int) -> list[str]:
        """The ring sites from slot h to the junction, by R0 (side 0) or by the last site (side -1)."""
        k = len(self.slots)
        return [self.slots[i] for i in (range(h, -1, -1) if side == 0 else range(h, k))]

    def _clear(self, q: int):
        """The side an ion on the ring can leave by without a turn: every site between it and the junction is empty."""
        on, h = self._ring(), self.home[q]
        if not any(i < h for i in on):
            return 0
        if not any(i > h for i in on):
            return -1
        return None

    def room(self, g: str) -> int:
        return len(self.leg[g]) - self.base[g] - len(self.stored[g])

    def held_in(self, g: str) -> int:
        return sum(len(self.held[z]) for z in LEGS[g])

    def _outward(self) -> set:
        """Who moves in one outward train step: every ion short of where it is going, if the site ahead is
        free, is being left in this step, or is its own zone with room; one ion leaves a site a step,
        except a pair in an operation zone bound for the next one, which moves whole or waits."""
        movers: set[int] = set()
        for g in LEGS:
            occ = self._occ(g)
            lo, hi = self.ncache[g], self.base[g]
            for i in sorted(occ, reverse=True):          # far first, so a follower sees the leader move
                qs = [q for q in sorted(occ[i], key=lambda p: self.seq[p]) if i < self.tgt[q]]
                if not qs:
                    continue
                node = self.leg[g][i + 1]
                ahead = [p for p in occ.get(i + 1, []) if p not in movers]
                if len(qs) == 2 and len(occ[i]) == 2 and lo <= i and i + 1 < hi and self.cap[node] >= 2:
                    if not ahead:
                        movers.update(qs)                  # a pair, whole, to the next zone
                    continue                               # ... or it waits: a pair is not split between two zones
                q = qs[0]
                room = self.cap[node] if i + 1 == self.tgt[q] else 1
                if len(ahead) < room:
                    movers.add(q)
        return movers

    def _settle(self, ops: Sequence[int], what: str) -> None:
        """Outward train steps until every ion in the legs stands where it is going."""
        guard = 0
        while True:
            guard += 1
            if guard > 20000:
                raise RouteError(f"{what} does not finish")
            movers = self._outward()
            if movers:
                self._train(movers, +1, ops)
            else:
                if any(self.at[q][1] != self.tgt[q] for q in self.at):
                    bad = sorted((self.at[q], self.tgt[q], q, self.zone_of.get(q)) for q in self.at
                                 if self.at[q][1] != self.tgt[q])
                    raise RouteError(f"{what} is stuck: (leg, index), target, qubit, zone = {bad[:12]}; "
                                     f"cache ends at {self.ncache}, storage starts at {self.base}")
                return

    # ------------------------------------------------------------ ring -> cache

    def presort(self, where: dict[str, tuple[int, ...]], ops: Sequence[int]) -> None:
        """The next batch (`where`: zone -> its qubits) into the caches, each leg's far zone first: ring,
        junction and cache only.  The batch in the zones keeps `held` (it still plays and shifts): the new
        one's zones are `coming` until the train moves on (`advance`)."""
        keep = {z: list(qs) for z, qs in self.held.items()}
        for z in self.held:
            self.held[z] = []
        queue: dict[str, list] = {g: [] for g in LEGS}
        for g, zs in LEGS.items():
            for z in reversed(zs):
                if z in where:
                    queue[g].append([z, list(where[z])])
        self.nbat += 1
        self.new = set()
        entered = {g: 0 for g in LEGS}
        while any(queue.values()):
            cands = []
            for g in LEGS:
                if queue[g]:
                    z, rest = queue[g][0]
                    for q in rest:
                        side = self._clear(q)
                        t = self.ncache[g] - 1 - entered[g]
                        li = self.last_in
                        follows = (side is not None and li is not None and li[0] == len(self.em.prog.instructions)
                                   and li[1] == g and li[2] == side and li[4] == t + 1
                                   and self.home[q] == li[3] + (1 if side == 0 else -1))
                        cands.append((0 if follows else 1 if side is not None else 2, self._distance(q), g, q, side, follows))
            _, _, g, q, side, follows = min(cands)
            z, rest = queue[g][0]
            rest.remove(q)
            if not rest:
                queue[g].pop(0)
            t = self.ncache[g] - 1 - entered[g]
            if t < 0:
                raise RouteError("more ions than the cache holds")
            if side is None:
                self._rotate_to_r0(q, ops)
                side = 0
            else:
                self.n_direct += 1
            h = self.home[q]
            nodes = self._ring_run(h, side) + [self.x0] + self.leg[g][:t + 1]
            self._lone(q, nodes, ops, follow=follows)
            self.n_in += 1
            self.n_follow_in += bool(follows)
            self.last_in = (len(self.em.prog.instructions), g, side, h, t)
            self.zone_of[q] = z
            self.held[z].append(q)
            self.at[q] = (g, t)
            self.real[q] = self.idx[z][1]
            self.tgt[q] = t
            entered[g] += 1
            self._n += 1
            self.seq[q] = self._n
            self.bat[q] = self.nbat
            self.new.add(q)
        self.coming = {z: qs for z, qs in self.held.items() if qs}
        self.held = keep

    def advance(self, ops: Sequence[int]) -> None:
        """The train moves on: the presorted batch from the cache into its zones, the played one to leg storage."""
        for z, qs in self.coming.items():
            self.held[z] = self.held[z] + qs
        self.coming = {}
        for q in self.new:
            self.tgt[q] = self.real.pop(q)
        self.new = set()
        self._settle(ops, "the train")

    # ------------------------------------------------------------ the shift, and leg storage

    def shift(self, ops: Sequence[int]) -> None:
        """Every pair one zone outward; the pair in a leg's last zone goes on to leg storage."""
        for g, zs in LEGS.items():
            batch = sorted(self.held[zs[-1]], key=lambda p: self.seq[p])
            m = len(batch)
            if m:
                for q in self.stored[g]:
                    self.tgt[q] += m
                for j, q in enumerate(batch):
                    self.tgt[q] = self.base[g] + (m - 1 - j)
                    self.zone_of[q] = "stored"
                self.stored[g] += batch
                self.held[zs[-1]] = []
            for a, b in reversed(list(zip(zs, zs[1:]))):
                for q in self.held[a]:
                    self.tgt[q] = self.idx[b][1]
                    self.zone_of[q] = b
                self.held[b], self.held[a] = self.held[a], []
        self._settle(ops, "the shift")

    def stow(self) -> None:
        """The batch just played is bound for the leg storage: it leaves the zones in the steps that
        bring the next batch in (`advance`)."""
        for g, zs in LEGS.items():
            batch = sorted((q for z in zs for q in self.held[z]), key=lambda p: self.seq[p])   # outermost first
            if not batch:
                continue
            m = len(batch)
            for q in self.stored[g]:
                self.tgt[q] += m
            for j, q in enumerate(batch):
                self.tgt[q] = self.base[g] + (m - 1 - j)
                self.zone_of[q] = "stored"
            self.stored[g] += batch
            for z in zs:
                self.held[z] = []

    # ------------------------------------------------------------ back to the ring

    def unload(self, ops: Sequence[int]) -> None:
        """Every ion in the legs goes back to the ring: the legs' trains move inward, single file, and the
        ions standing in a cache leave as one train, the first to its ring site and each further one
        following it."""
        k = len(self.slots)
        guard = 0
        while self.at:
            guard += 1
            if guard > 20000:
                raise RouteError("the train unloader does not finish")
            for g in LEGS:
                occ = self._occ(g)
                run, i = [], 0
                while i < self.ncache[g] and len(occ.get(i, ())) == 1:
                    run.append(occ[i][0])
                    i += 1
                if not run:
                    continue
                left = sum(1 for p in self.at.values() if p[0] == g)       # this leg's ions still to come out
                on = self._ring()
                c = 0
                for side in (SIDE[g], -1 - SIDE[g]):
                    free = (min(on) if on else k) if side == 0 else ((k - 1 - max(on)) if on else k)
                    c = min(len(run), free)
                    if c:
                        break
                if not c:
                    # no free site next to the junction: the run at R0 moves on one site, one ion leaves
                    q = run[0]
                    if not self._free_side(0, ops):
                        self._free_r0(ops)
                    self._leave(q, g)
                    self.home[q] = 0
                    self._cross(q, self.leg[g][0], self.slots[0], ops)
                    self.n_out += 1
                    continue
                first = min(free, left) - 1                               # how deep the train's first ion goes
                for j, q in enumerate(run[:c]):
                    d = first - j
                    if d < 0:
                        break
                    slot = d if side == 0 else k - 1 - d
                    ring = [self.slots[x] for x in (range(0, slot + 1) if side == 0 else range(k - 1, slot - 1, -1))]
                    nodes = self.leg[g][j::-1] + [self.x0] + ring
                    self._lone(q, nodes, ops, follow=j > 0)
                    self._leave(q, g)
                    self.home[q] = slot
                    self.n_out += 1
                    self.n_follow_out += j > 0
            movers = set()
            for g in LEGS:
                occ = self._occ(g)
                for i in sorted(occ):
                    if i == 0:
                        continue
                    q = max(occ[i], key=lambda p: self.seq[p])       # the ion toward the junction first
                    ahead = [p for p in occ.get(i - 1, []) if p not in movers]
                    if not ahead:
                        movers.add(q)
            if movers:
                self._train(movers, -1, ops)

    def _leave(self, q: int, g: str) -> None:
        z = self.zone_of.pop(q)
        if z != "stored":
            self.held[z].remove(q)
        else:
            self.stored[g].remove(q)
        del self.at[q], self.tgt[q], self.seq[q]
        self.real.pop(q, None)


def _depths(ops, n: int) -> dict[int, int]:
    """Each two-qubit gate's layer: one more than the latest layer of an earlier gate on its qubits."""
    last = [0] * n
    out = {}
    for op in ops:
        if op.name in GATES_2Q:
            a, b = op.qubits
            out[op.i] = last[a] = last[b] = max(last[a], last[b]) + 1
    return out


def _ready_gates(queues: dict[int, deque]) -> list:
    """Two-qubit gates all of whose predecessors, on both qubits, are single-qubit operations."""
    first = {}
    for q, qq in queues.items():
        for op in qq:
            if op.name in GATES_2Q:
                first[q] = op
                break
    out = {}
    for q, op in first.items():
        a, b = op.qubits
        if first.get(a) is op and first.get(b) is op:
            out[op.i] = op
    return [out[i] for i in sorted(out)]


def _refuse_unless_equipped(arch: Architecture) -> None:
    """The scheduler's three steps need a machine that declares them (`qccd.arch.helios.shift_machine`)."""
    for name, what in (("recool", "a re-cool"), ("train_follow", "a following step")):
        try:
            arch.primitives.scalar(name)
        except KeyError:
            raise Refused(f"{arch.name} does not price {what} (primitives.{name}): the Helios scheduler needs "
                          "the machine option that declares it (qccd.arch.helios.shift_machine)") from None
    dev = arch.device
    for zs in LEGS.values():
        for a, b in zip(zs, zs[1:]):
            if int(dev.segment_between(a, b).capacity or 1) < 2:
                raise Refused(f"{arch.name}: the rail from {a} to {b} carries one ion, and the Helios scheduler "
                              "shifts a pair along it as one crystal (qccd.arch.helios.shift_machine)")


def compile_scheduled(qasm_text: str, arch: Architecture, *, name: str = "circuit",
                      gate_set: str = DEFAULT_GATE_SET) -> tuple[TSIR, dict]:
    """Compile OpenQASM onto Helios with the dedicated scheduler (this module's docstring)."""
    gate_set = resolve_gate_set(gate_set)
    if (arch.device.params or {}).get("family") != "helios":
        raise Refused(f"{arch.name} is not a Helios functional floorplan")
    if hr.RING not in arch.device.loops or any(z not in arch.device.nodes for zs in LEGS.values() for z in zs):
        raise Refused(f"{arch.name} has no {hr.RING} or not its eight operation zones")
    _refuse_unless_equipped(arch)
    n, ops, _ = _parse(qasm_text)
    slots = hr._storage(arch)
    if n >= len(slots):
        raise Refused(f"{n} qubits, {len(slots)} ring sites")
    ion = {q: f"q{q}" for q in range(n)}
    home = {q: q for q in range(n)}
    placement = {ion[q]: slots[home[q]] for q in range(n)}
    prog = TSIR(name=name, arch_spec=f"arch/{arch.name}.arch.json",
                meta={"compiler": COMPILER_NAME, "qubit_map": {str(q): ion[q] for q in range(n)}})
    em = Emitter(prog, dict(placement), chains=Chains(arch.device), gate_set=gate_set)
    em.emit(type="init", placement=dict(placement), quanta={i: 0.0 for i in placement},
            meta={"compiler": COMPILER_NAME, "circuit": name, "arch": arch.name})
    em.emit(type="cool", broadcast=True, meta={"kind": "state_prep"})
    h = _Schedule(arch, em, ion, home)
    queues: dict[int, deque] = {q: deque() for q in range(n)}
    for op in ops:
        if op.name != "barrier":
            for q in op.qubits:
                queues[q].append(op)
    two = [z for g in LEGS for z in reversed(LEGS[g]) if z in h.two]
    two = [two[0], two[2], two[1], two[3]] if len(two) == 4 else two              # UO3 LO3 UO1 LO1
    one = [z for k in (2, 0) for g in LEGS for z in (LEGS[g][k],)]                # UO2 LO2 UO0 LO0
    zones = two + one
    every = [z for k in range(3, -1, -1) for g in LEGS for z in (LEGS[g][k],)]
    depth = _depths(ops, n)
    pending = None                      # (plays, shift?, tag) of the batch that is cooling in the background
    stats = STATS
    stats.clear()
    stats.update(bg_cools=0, sorted_under=0, closed_empty=0, batches=0, shifts=0, recools=0, recooled_ions=0, unloads=0)

    def collect():
        """What each zone can play as its ions stand: its ions' next operations, in the circuit's order."""
        plays = []
        for z, qs in h.held.items():
            if not qs:
                continue
            here, play = set(qs), []
            while True:
                nxt = None
                for q in qs:
                    if queues[q]:
                        op = queues[q][0]
                        if op.name in GATES_2Q and z not in h.two:
                            continue                         # H6: not in a single-qubit zone
                        if set(op.qubits) <= here and all(queues[p] and queues[p][0].i == op.i for p in op.qubits):
                            if nxt is None or op.i < nxt.i:
                                nxt = op
                if nxt is None:
                    break
                play.append(nxt)
                for p in nxt.qubits:
                    queues[p].popleft()
            if play:
                plays.append(play)
        return plays

    def waiting():
        """Whether a pair stands in a single-qubit zone with its gate next: the batch shifts."""
        for z, qs in h.held.items():
            if z in h.two or len(qs) != 2:
                continue
            a, b = qs
            if queues[a] and queues[b] and queues[a][0].i == queues[b][0].i and queues[a][0].name in GATES_2Q:
                return True
        return False

    def second_half(tag):
        """The shift, the re-cool of the pairs that arrived in the two-qubit zones, and their gates."""
        h.shift(tag)
        stats["shifts"] += 1
        plays = collect()
        re = tuple(sorted(ion[q] for p in plays if any(op.name in GATES_2Q for op in p)
                          for q in {x for op in p for x in op.qubits}))
        if re:
            em.emit(type="cool", ions=re, meta={"kind": "cool", "recool": True, "trigger": "HS7_shift"})
            stats["recools"] += 1
            stats["recooled_ions"] += len(re)
        em.play_queues(plays, ion)

    def close(empty=False):
        """The barrier that ends the background cooling, then the cooled batch's gates, its shift and the rest."""
        nonlocal pending
        if pending is not None:
            plays, shifts, tag = pending
            if empty:
                stats["closed_empty"] += 1
            em.emit(type="barrier", meta={"kind": "cool_end"})
            em.play_queues(plays, ion)
            if shifts:
                second_half(tag)
            h.stow()
            pending = None

    def ready_now():
        """The ready gates of the earliest layer waiting, without those the batch in the zones still
        plays after its shift."""
        mine = [set(qs) for qs in h.held.values() if len(qs) == 2] if pending is not None and pending[1] else []
        ready = [op for op in _ready_gates(queues) if set(op.qubits) not in mine]
        if ready:
            first = min(depth[op.i] for op in ready)
            ready = [op for op in ready if depth[op.i] <= first]
        return ready

    while any(queues.values()):
        ready = ready_now()
        if not ready and pending is not None:
            close(empty=True)                                                # the batch in the zones has the only ready gates
            ready = ready_now()
            if not any(queues.values()):
                break
        on_ring = lambda q: q not in h.zone_of                               # noqa: E731
        where: dict[str, tuple[int, ...]] = {}
        if ready:
            here = [op for op in ready if all(on_ring(q) for q in op.qubits)]
            if (len(here) < min(len(zones), len(ready)) and (h.at or pending is not None)) \
                    or any(h.room(g) - h.held_in(g) < 2 * len(LEGS[g]) for g in LEGS):
                close(empty=True)                                            # nothing to sort under it: the layer ends
                if h.at:
                    h.unload([ready[0].i])
                    stats["unloads"] += 1
                ready = ready_now()
                here = [op for op in ready if all(on_ring(q) for q in op.qubits)]
            here.sort(key=lambda op: (max(h._distance(q) for q in op.qubits), op.i))      # nearest the junction first
            for z, op in zip(zones, here):
                where[z] = tuple(op.qubits)
        else:
            close(empty=True)
            if h.at:
                h.unload([0])
                stats["unloads"] += 1
            singles = sorted((q for q, qq in queues.items() if qq), key=lambda q: (h._distance(q), q))[:2 * len(every)]
            for k, z in enumerate(every):
                if singles[2 * k:2 * k + 2]:
                    where[z] = tuple(singles[2 * k:2 * k + 2])
        if not where:
            raise RouteError("no operation can run")
        tag = [queues[qs[0]][0].i for qs in where.values()]
        if pending is not None:
            stats["sorted_under"] += 1
        h.presort(where, tag)                   # under the cooling of the batch before, when there is one
        close()
        h.advance(tag)
        plays = collect()
        shifts = waiting()
        if not plays and not shifts:
            raise RouteError("a batch played nothing")
        stats["batches"] += 1
        cooled = tuple(sorted(ion[q] for qs in h.held.values() for q in qs))
        gated = shifts or any(op.name in GATES_2Q for p in plays for op in p)
        if gated:
            em.emit(type="cool", ions=cooled, background=True, meta={"kind": "cool", "trigger": "R7_gate"})
            stats["bg_cools"] += 1
            pending = (plays, shifts, tag)
        else:
            em.play_queues(plays, ion)
            if shifts:
                second_half(tag)
            h.stow()
    close(empty=True)
    stats.update(ions_in=h.n_in, followed_in=h.n_follow_in, direct_in=h.n_direct, ions_out=h.n_out,
                 followed_out=h.n_follow_out)
    return prog, certificate(prog, ops, name, arch.name, n, ion, placement, em, COMPILER_NAME)
