"""The Helios batch router with the logic region cooled in the background (`compile_helios(...,
background_cool=True)`; off by default, and then nothing here runs).

The slides' H5 (Ke Sun, "Helios Rules and Layout", 2026-12-02; rule HS5, docs/tsir.md "Background
cooling"): while the batch in the operation zones is cooled, the ring turns and the next batch crosses
the junction into the cache.  The baseline router (`helios_router.compile_helios`) cannot use it as it
is: it brings a batch back to the ring through the cache after its gates, so a batch waiting in the
cache would stand in its way.  With the option on, the router therefore keeps the slides' stack too
(H14-H18), and this is all that changes:

    batches    the baseline's own rule (`helios_router._batch`: earliest operation first, up to eight
               loads, a gate's pair in a two-qubit zone), over the qubits that stand on the ring.
    cooling    a batch with a two-qubit gate is cooled where it stands by a cooling that names its
               ions and runs in the background (`cool ... background=True`).
    sorting    under that cooling the next batch is fetched as the baseline fetches it (the ring
               turns, the nearest qubit of the next zone first, one ion through the junction at a
               time) and packs at the far end of its leg's cache.  Ring, junction and cache only.
    barrier    a `barrier` closes the cooling (the clock waits for what is left of it, if anything)
               and the cooled batch plays its gates.
    moving on  then each leg moves as a train, one site a step: the played batch into leg storage,
               the next batch from the cache into its zones.
    the ring   every qubit goes back to the ring when the next batch, taken from the ring alone, would
               hold fewer gates than the baseline's batch (a qubit it needs is in a leg), when leg
               storage is short, and at the end.  The cooling open then has nothing sorted under it.

Homes, the ring's turns, one ion in the junction at a time, the zones' play in input order (R25), the
certificate, broadcast packing and the replay are the baseline's.
"""

from __future__ import annotations

from collections import deque
from typing import Sequence

from ..arch import Architecture
from ..ir.gate_sets import DEFAULT as DEFAULT_GATE_SET, resolve as resolve_gate_set
from ..ir.tsir import Participant, TSIR
from ..verify.chains import Chains
from . import helios_router as hr
from .c2lr_router import GATES_2Q, Refused, RouteError, SourceOp, _parse
from .layered import Emitter, certificate

COMPILER_NAME = "helios-batch-router (baseline, background cooling)"


class _Background(hr._Helios):
    """The baseline's machine state, with each leg as a line of sites from the junction outwards (the
    cache, the four zones, leg storage) on which ions move one behind another."""

    def __init__(self, arch: Architecture, em: Emitter, ion: dict[int, str], home: dict[int, int]):
        super().__init__(arch, em, ion, home)
        dev = arch.device
        self.leg: dict[str, list[str]] = {}
        self.base: dict[str, int] = {}                  # the first leg-storage site's index
        for g, zs in hr.LEGS.items():
            last = max((n for n in dev.nodes if n.startswith(f"{g}L") and n[2:].isdigit()), key=lambda n: int(n[2:]))
            path = hr._path(arch, f"{g}C0", last)
            self.leg[g] = [n for n in path if dev.nodes[n].kind == "site"]
            self.base[g] = self.leg[g].index(zs[-1]) + 1
        self.idx = {n: (g, i) for g, ns in self.leg.items() for i, n in enumerate(ns)}
        self.cap = {n: int(dev.nodes[n].capacity or 1) for ns in self.leg.values() for n in ns}
        self.ncache = {g: self.idx[hr.LEGS[g][0]][1] for g in hr.LEGS}     # cache sites before the first zone
        self.at: dict[int, tuple[str, int]] = {}        # qubit -> (leg, index) while it is in a leg
        self.tgt: dict[int, int] = {}                   # ... the index it is going to
        self.real: dict[int, int] = {}                  # ... a sorted qubit's zone index, while it waits in the cache
        self.seq: dict[int, int] = {}                   # ... when it came in (the order along the leg)
        self.bat: dict[int, int] = {}                   # ... and in which batch
        self.nbat = 0
        self.new: set[int] = set()
        self.stored: dict[str, list[int]] = {g: [] for g in hr.LEGS}
        self._n = 0

    def _occ(self, g: str) -> dict[int, list[int]]:
        occ: dict[int, list[int]] = {}
        for q, (gg, i) in self.at.items():
            if gg == g:
                occ.setdefault(i, []).append(q)
        return occ

    def _cross(self, q: int, src: str, dst: str, ops: Sequence[int]) -> None:
        self.em.emit(type="simd", cls="helios_shuttle", mode="inter",
                     participants=(Participant(self.ion[q], src, dst, via=self._hop(src, dst)),),
                     meta={"kind": "helios_route", "op": list(ops)})

    def _train(self, movers: set[int], step: int, ops: Sequence[int]) -> None:
        """One transport step: every mover one site along its leg (+1 outwards, -1 inwards)."""
        parts = []
        for q in sorted(movers):
            g, i = self.at[q]
            a, b = self.leg[g][i], self.leg[g][i + step]
            parts.append(Participant(self.ion[q], a, b, via=self._hop(a, b)))
            self.at[q] = (g, i + step)
        self.em.emit(type="simd", cls="helios_shuttle", mode="inter", participants=tuple(parts),
                     meta={"kind": "helios_train", "op": list(ops)})

    def _outward(self, only: set[int] | None = None) -> set[int]:
        """Who moves in one outward step: every ion short of where it is going whose next site is free,
        is being left in this step, or is its own zone with room.  One ion leaves a site a step."""
        movers: set[int] = set()
        for g in hr.LEGS:
            occ = self._occ(g)
            for i in sorted(occ, reverse=True):
                for q in sorted(occ[i], key=lambda p: self.seq[p]):
                    if i >= self.tgt[q] or (only is not None and q not in only):
                        continue
                    ahead = [p for p in occ.get(i + 1, []) if p not in movers]
                    room = self.cap[self.leg[g][i + 1]] if i + 1 == self.tgt[q] else 1
                    if len(ahead) < room:
                        movers.add(q)
                    break
        return movers

    def room(self, g: str) -> int:
        return len(self.leg[g]) - self.base[g] - len(self.stored[g])

    def presort(self, where: dict[str, tuple[int, ...]], ops: Sequence[int]) -> None:
        """The batch crosses into the caches, fetched as `_Helios.load` fetches it (each leg's far zone
        first, the nearest qubit to R0 next), and packs at the caches' far end."""
        queue = {g: [[z, list(where[z])] for z in reversed(zs) if z in where] for g, zs in hr.LEGS.items()}
        self.nbat += 1
        self.new = set()
        entered = {g: 0 for g in hr.LEGS}
        for _ in range(20000):
            while True:
                cands = []
                for g in hr.LEGS:
                    if queue[g] and 0 not in self._occ(g):
                        q = min(queue[g][0][1], key=self._distance)
                        cands.append((self._distance(q), g, q))
                if not cands:
                    break
                _, g, q = min(cands)
                z, rest = queue[g][0]
                rest.remove(q)
                if not rest:
                    queue[g].pop(0)
                self._rotate_to_r0(q, ops)
                self._cross(q, self.slots[0], self.leg[g][0], ops)
                self.zone_of[q] = z
                self.held[z].append(q)
                self.at[q] = (g, 0)
                self.real[q] = self.idx[z][1]
                self.tgt[q] = self.ncache[g] - 1 - entered[g]
                if self.tgt[q] < 0:
                    raise RouteError("a batch holds more ions than a leg's cache")
                entered[g] += 1
                self._n += 1
                self.seq[q] = self._n
                self.bat[q] = self.nbat
                self.new.add(q)
            movers = self._outward(self.new)
            if movers:
                self._train(movers, +1, ops)
            elif not any(queue.values()):
                return
        raise RouteError("the cache loader does not finish")

    def advance(self, ops: Sequence[int]) -> None:
        """The legs move on: the sorted batch from the cache into its zones, the played one into leg storage."""
        for q in self.new:
            self.tgt[q] = self.real.pop(q)
        self.new = set()
        for _ in range(20000):
            movers = self._outward()
            if not movers:
                if any(self.at[q][1] != self.tgt[q] for q in self.at):
                    raise RouteError("a leg's train is stuck")
                return
            self._train(movers, +1, ops)
        raise RouteError("a leg's train does not finish")

    def stow(self) -> None:
        """The batch just played is bound for leg storage: it leaves the zones in the steps that bring the
        next batch in.  Leg storage is a stack, the first batch in the deepest."""
        for g, zs in hr.LEGS.items():
            batch = sorted((q for z in zs for q in self.held[z]), key=lambda p: self.seq[p])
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

    def _free_side(self, ops: Sequence[int]) -> bool:
        """Make R0 free in one step: the unbroken run of ions standing at it moves one site away from the
        junction, into the first hole.  Nobody crosses."""
        k = len(self.slots)
        on = {self.home[p]: p for p in self.ion if p not in self.zone_of}
        run, j = [], 0
        while j in on and len(run) < k:
            run.append(on[j])
            j = (j + 1) % k
        if not run:
            return True
        if len(run) >= k - 1:
            return False
        parts = tuple(Participant(self.ion[p], self.slots[self.home[p]], self.slots[(self.home[p] + 1) % k],
                                  via=self._hop(self.slots[self.home[p]], self.slots[(self.home[p] + 1) % k]))
                      for p in sorted(run))
        self.em.emit(type="simd", cls=hr.ROTATE[1], mode="inter", participants=parts,
                     meta={"kind": "helios_rotate", "op": list(ops)})
        for p in run:
            self.home[p] = (self.home[p] + 1) % k
        return True

    def unload(self, ops: Sequence[int], partner=lambda q: None) -> None:  # type: ignore[override]
        """Every ion in the legs goes back to the ring: the legs move inwards, single file, and an ion
        leaves through the junction as it reaches the cache's first site, to R0 (its home from then on).
        Of the two legs' front ions the later batch goes first, then the one whose next partner went
        just before it."""
        last = None
        for _ in range(40000):
            if not self.at:
                return
            while True:
                front = {g: occ[0][0] for g in hr.LEGS for occ in (self._occ(g),) if 0 in occ}
                if not front:
                    break
                pick = max(front, key=lambda g: (self.bat[front[g]], last is not None and partner(front[g]) == last,
                                                 sum(1 for p in self.at.values() if p[0] == g)))
                q = front[pick]
                if not self._free_side(ops):
                    self._free_r0(ops)
                z = self.zone_of.pop(q)
                if z != "stored":
                    self.held[z].remove(q)
                else:
                    self.stored[pick].remove(q)
                del self.at[q], self.tgt[q], self.seq[q]
                self.real.pop(q, None)
                self.home[q] = 0
                self._cross(q, self.leg[pick][0], self.slots[0], ops)
                last = q
            movers = set()
            for g in hr.LEGS:
                occ = self._occ(g)
                for i in sorted(occ):
                    if i == 0:
                        continue
                    q = max(occ[i], key=lambda p: self.seq[p])
                    if not [p for p in occ.get(i - 1, []) if p not in movers]:
                        movers.add(q)
            if movers:
                self._train(movers, -1, ops)
        raise RouteError("the legs do not empty")


def compile_background(qasm_text: str, arch: Architecture, *, name: str = "circuit",
                       gate_set: str = DEFAULT_GATE_SET) -> tuple[TSIR, dict]:
    """`helios_router.compile_helios` with the logic region cooled in the background (this module's
    docstring).  The machine must declare it (`background_cool` on its operation zones)."""
    gate_set = resolve_gate_set(gate_set)
    if (arch.device.params or {}).get("family") != "helios":
        raise Refused(f"{arch.name} is not a Helios functional floorplan")
    if hr.RING not in arch.device.loops or any(z not in arch.device.nodes for zs in hr.LEGS.values() for z in zs):
        raise Refused(f"{arch.name} has no {hr.RING} or not its eight operation zones")
    if not all(arch.can(z, "background_cool") for zs in hr.LEGS.values() for z in zs):
        raise Refused(f"{arch.name} does not declare background cooling on its operation zones")
    n, ops, _ = _parse(qasm_text)
    slots = hr._storage(arch)
    if n >= len(slots):
        raise Refused(f"this baseline keeps every qubit on the storage ring, with a free site to turn it: {n} "
                      f"qubits, {len(slots)} ring sites")
    for op in ops:
        if op.name not in hr.ONE_QUBIT and op.name not in GATES_2Q and op.name != "barrier":
            raise Refused(f"line {op.line}: {op.name} is not a gate this baseline plays")
    ion = {q: f"q{q}" for q in range(n)}
    home = {q: q for q in range(n)}
    placement = {ion[q]: slots[home[q]] for q in range(n)}
    prog = TSIR(name=name, arch_spec=f"arch/{arch.name}.arch.json",
                meta={"compiler": COMPILER_NAME, "qubit_map": {str(q): ion[q] for q in range(n)}})
    em = Emitter(prog, dict(placement), chains=Chains(arch.device), gate_set=gate_set)
    em.emit(type="init", placement=dict(placement), quanta={i: 0.0 for i in placement},
            meta={"compiler": COMPILER_NAME, "circuit": name, "arch": arch.name})
    em.emit(type="cool", broadcast=True, meta={"kind": "state_prep"})
    h = _Background(arch, em, ion, home)
    queues: dict[int, deque] = {q: deque() for q in range(n)}
    for op in ops:
        if op.name != "barrier":
            for q in op.qubits:
                queues[q].append(op)
    zones = sum(len(zs) for zs in hr.LEGS.values())
    two = sum(1 for zs in hr.LEGS.values() for z in zs if arch.can(z, "gate2"))
    if not two:
        raise Refused(f"{arch.name} has no operation zone that runs a two-qubit gate")
    most = max(2 * len(zs) for zs in hr.LEGS.values())            # the ions one batch can leave in a leg
    pending: list[list[SourceOp]] | None = None                   # the batch cooling in the background

    def partner(q: int) -> int | None:
        for op in queues[q]:
            if op.name in GATES_2Q:
                return op.qubits[1] if op.qubits[0] == q else op.qubits[0]
        return None

    def close() -> None:
        """The barrier that ends the background cooling, then the cooled batch's operations."""
        nonlocal pending
        if pending is not None:
            em.emit(type="barrier", meta={"kind": "cool_end"})
            em.play_queues(pending, ion)
            pending = None

    def size(units) -> tuple[int, int]:
        return sum(1 for _, pair in units if pair), len(units)

    empty: deque = deque()
    while any(queues.values()):
        units = hr._batch({q: (qq if q not in h.zone_of else empty) for q, qq in queues.items()}, zones, two)
        if h.at:
            every = hr._batch(queues, zones, two)
            if size(units) < size(every) or any(h.room(g) < most for g in hr.LEGS):
                close()                                           # nothing is sorted under this cooling
                h.unload([queues[u[0][0]][0].i for u in every], partner)
                units = hr._batch(queues, zones, two)
        if not units:
            raise RouteError("no operation can run: the circuit's order is stuck")
        tag = [queues[u[0][0]][0].i for u in units]
        h.presort(h.assign(units), tag)                           # under the cooling of the batch before, if any
        close()
        h.advance(tag)
        plays: list[list[SourceOp]] = []
        for z, qs in h.held.items():
            if not qs:
                continue
            here, play = set(qs), []
            while True:                                           # this zone's operations, in order
                nxt = None
                for q in qs:
                    if queues[q]:
                        op = queues[q][0]
                        if op.name in GATES_2Q and z not in h.two:
                            continue                              # H6: not in a single-qubit zone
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
        cooled = tuple(sorted(ion[q] for qs in h.held.values() for q in qs))
        gated = any(op.name in GATES_2Q for play in plays for op in play)
        last = [p[-1].i for p in plays if p]
        h.stow()
        if gated:
            em.emit(type="cool", ions=cooled, background=True, meta={"kind": "cool", "trigger": "R7_gate"})
            pending = plays
        else:
            em.play_queues(plays, ion)
    close()
    h.unload(last if ops else [], partner)                        # as the baseline ends: every qubit on the ring
    return prog, certificate(prog, ops, name, arch.name, n, ion, placement, em, COMPILER_NAME)
