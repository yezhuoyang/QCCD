"""A Helios router for the published ring/cache/logic floorplan: batches in the eight zones.

This is a baseline, not Quantinuum's proprietary real-time compiler.  It works the way the paper
describes Helios working (arXiv:2511.05465, Fig. 2; rule HL4): qubits rest in the rotatable storage
ring, the ring turns to bring the crystal wanted to the X junction, and a batch of up to sixteen
qubits is processed in the eight two-ion operation zones at once.  Only four of the eight run a
two-qubit gate: the 2nd and 4th of each leg from the junction (Ke Sun, "Helios Rules and Layout",
2026-12-02, H6; zone type `operation_2q`, `gate2`); the other four run single-qubit gates,
preparation and measurement only (H10, H12, H13).

    homes      qubit q rests on ring-storage site R<q>.  The X junction sits on the ring between R81
               and R0; nothing ever rests on it, so an ion crossing it passes nobody.
    a batch    up to eight loads, one a zone, from the front of the circuit: the two qubits of a
               two-qubit gate whose turn it is for both (at most one a two-qubit zone: four), or
               one or two qubits whose next operation is on one qubit (a pulse, a readout, a
               reset).  Earliest operation first.
    zones      a gate's pair goes to a two-qubit zone; one or two single-qubit loads go to a
               single-qubit zone first, then to a two-qubit zone left free.
    loading    a leg (X0 - cache - four operation zones) fills from its far zone inwards, so a qubit
               on its way passes only empty zones; the ring turns (the shorter way) to bring each
               qubit to R0, and it moves R0 -> X0 -> the cache's sites -> its zone.  The next qubit
               fetched is the one nearest R0 among those whose zone is next on either leg.
    running    every zone plays, in order, each operation all of whose qubits are in it and whose
               turn it is, and a two-qubit gate only in a two-qubit zone; the zones play side by
               side (`Emitter.play_queues`): a laser step addresses one chain position (R34), one
               operation at a time in a zone (R12), so the four two-qubit zones gate together (H9).
    unloading  the near zones first, and in a zone the ion at the end toward X0 first, so an ion
               leaves a zone the way it came in, and every qubit goes back to its home on the ring.
    rotation   one storage site a step, every ion on the ring moving to the next site (the declared
               helios_rotate_cw / helios_rotate_ccw classes).  A step is one waveform, so the ion a
               step carries across the junction (R81 <-> R0, through X0) goes alone in a step of its
               own (`_Helios._step`).

Gates run in each qubit's input order (R25); no ion passes another; every emitted operation is
replayed and rule-checked.  At most 81 qubits: the ring keeps a free site to turn.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from collections import deque
from pathlib import Path
from typing import Sequence

from ..arch import Architecture
from ..cost.models import corrected_model
from ..ir.gate_sets import DEFAULT as DEFAULT_GATE_SET, resolve as resolve_gate_set
from ..ir.tsir import Participant, TSIR
from ..verify import verify
from ..verify.chains import Chains
from .c2lr_router import GATES_2Q, U3, Refused, RouteError, SourceOp, _parse
from .layered import Emitter, certificate

COMPILER_NAME = "helios-batch-router (baseline)"
RING = "storage_ring"
ROTATE = {1: "helios_rotate_cw", -1: "helios_rotate_ccw"}
#: each leg's operation zones from X0 outwards (the slides' zones 1-4; 2 and 4 run two-qubit gates)
LEGS = {"U": ("UO0", "UO1", "UO2", "UO3"), "L": ("LO0", "LO1", "LO2", "LO3")}
ONE_QUBIT = set(U3) | {"measure", "reset"}


def _path(arch: Architecture, src: str, dst: str) -> list[str]:
    back: dict[str, str | None] = {src: None}
    todo = deque([src])
    while todo:
        here = todo.popleft()
        if here == dst:
            break
        for sid in arch.device.incidence[here]:
            nxt = arch.device.segments[sid].other(here)
            if nxt not in back:
                back[nxt] = here
                todo.append(nxt)
    if dst not in back:
        raise RouteError(f"no Helios transport path from {src} to {dst}")
    out = [dst]
    while back[out[-1]] is not None:
        out.append(back[out[-1]])
    return list(reversed(out))


def _storage(arch: Architecture) -> tuple[str, ...]:
    """The ring's storage sites in rotation order, R0 first: its slots less the junction."""
    dev = arch.device
    slots = dev.loop_slots(RING)
    i = slots.index("X0") if "X0" in slots else -1
    if i < 0 or dev.nodes["X0"].kind != "junction":
        raise RouteError("the Helios ring must pass through its X junction X0")
    order = slots[i + 1:] + slots[:i]
    if order[0] != "R0" or any(dev.nodes[n].kind != "site" for n in order):
        raise RouteError("the Helios ring must run X0, R0, ... with storage sites only")
    return order


class _Helios:
    """The programme under construction: where every ion is, each qubit's home on the ring, and what
    each operation zone holds (in the order its ions came in)."""

    def __init__(self, arch: Architecture, em: Emitter, ion: dict[int, str], home: dict[int, int]):
        self.arch, self.em, self.ion = arch, em, ion
        self.slots = _storage(arch)
        self.home = dict(home)
        self._us: tuple[float, float] | None = None           # (a rail, a junction crossing), in us
        self.zone_of: dict[int, str] = {}                     # qubit -> its zone, while it is in one
        self.held: dict[str, list[int]] = {z: [] for zs in LEGS.values() for z in zs}
        #: the zones that run a two-qubit gate (H6): `gate2` on their zone type
        self.two = frozenset(z for z in self.held if arch.can(z, "gate2"))

    # ---------------------------------------------------------------- moving

    def _move(self, q: int, dst: str, ops: Sequence[int]) -> None:
        """One ion from where it is to `dst`, a stop at each site on the way (a bare junction is
        crossed inside a step).  Refuses to pass anyone: every place between must be empty."""
        ion = self.ion[q]
        full = _path(self.arch, self.em.pos[ion], dst)
        taken = {n for i, n in self.em.pos.items() if i != ion}
        if taken & set(full[1:-1]):
            raise RouteError(f"{ion} would pass {sorted(taken & set(full[1:-1]))} on its way to {dst}")
        dev = self.arch.device
        stops = [n for n in full if dev.nodes[n].kind == "site"]
        at = {n: i for i, n in enumerate(full)}
        for a, b in zip(stops, stops[1:]):
            route = full[at[a]:at[b] + 1]
            via = tuple(dev.segment_between(x, y).id for x, y in zip(route, route[1:]))
            self.em.emit(type="simd", cls="helios_shuttle", mode="inter",
                         participants=(Participant(ion, a, b, via=via),),
                         meta={"kind": "helios_route", "op": list(ops)})

    def _hop(self, a: str, b: str) -> tuple[str, ...]:
        route = _path(self.arch, a, b)
        return tuple(self.arch.device.segment_between(x, y).id for x, y in zip(route, route[1:]))

    def _distance(self, q: int) -> int:
        k = len(self.slots)
        d = (-self.home[q]) % k
        return min(d, k - d)

    def _ring(self) -> set[int]:
        return {self.home[p] for p in self.ion if p not in self.zone_of}

    def _turn_us(self, way: tuple[int, int]) -> float:
        """What turning one way costs in time on this machine: `way` is (crossings, steps).  A step
        is one rail for the ions it carries; an ion that crosses the junction goes alone, in a step
        of its own that lasts the crossing, and the run behind it follows in a third (`_step`)."""
        crossings, steps = way
        if self._us is None:
            prims = self.arch.primitives
            pick = lambda curve: min(p.us for p in curve)            # noqa: E731
            rail = pick(prims.curve("shuttle_segment"))
            cross = max(rail, pick(prims.degree_curve("junction_cross").get(self.arch.device.degree("X0"))))
            self._us = (rail, cross)
        rail, cross = self._us
        return steps * rail + crossings * (cross + rail)

    def _turn(self, forward: tuple[int, int], back: tuple[int, int], ops: Sequence[int]) -> None:
        """Turn the ring the way that takes less time at this machine's own prices, and on a tie the
        way with fewer steps: each way is (crossings, steps).  A turn all the way round carries no
        ion across the junction and a short turn back carries several; which is quicker depends on
        what a rail and a crossing cost.  At 5 us a rail the long way round wins (75 rails are 375 us,
        7 crossings 875 us), and at a shuttling speed of a few m/s the short way through the junction
        does (the team's feedback, 2026-11-23: "why a full loop rather than back and forth?")."""
        f, b = self._turn_us(forward), self._turn_us(back)
        step, n = (1, forward[1]) if (f, forward[1]) <= (b, back[1]) else (-1, back[1])
        for _ in range(n):
            self._step(step, ops)

    def _rotate_to_r0(self, q: int, ops: Sequence[int]) -> None:
        """Turn the ring until qubit q's home is R0, next to the junction.  Forward, q and every ion past
        it cross X0 on the way; back, every ion before it does."""
        k, h = len(self.slots), self.home[q]
        if h == 0:
            return
        on = self._ring()
        self._turn((sum(1 for i in on if i >= h), k - h), (sum(1 for i in on if i < h), h), ops)

    def _step(self, step: int, ops: Sequence[int]) -> None:
        """The ring turns one storage site.  Every step is one waveform: its ions all move one site
        the same way.  An ion that would cross the junction (R0 going back, R81 going on) goes alone,
        through X0, in a step of its own; so the ions move in up to three steps --
            1. every ion but that one and the run of ions right behind it,
            2. that one, across the junction to the far storage site (step 1 emptied it),
            3. the run behind it, into the place it left.
        A ring that is not full always has a hole, so the run ends."""
        k = len(self.slots)
        on = {self.home[p]: p for p in self.ion if p not in self.zone_of}
        edge = 0 if step < 0 else k - 1
        cross = on.get(edge)
        behind: list[int] = []
        if cross is not None:
            j = (edge - step) % k
            while j in on and len(behind) < k:
                behind.append(on[j])
                j = (j - step) % k
        rest = [p for p in on.values() if p != cross and p not in behind]

        def cycle(qs, cls, kind):
            parts = tuple(Participant(self.ion[p], self.slots[self.home[p]], self.slots[(self.home[p] + step) % k],
                                      via=self._hop(self.slots[self.home[p]], self.slots[(self.home[p] + step) % k]))
                          for p in sorted(qs))
            if parts:
                self.em.emit(type="simd", cls=cls, mode="inter", participants=parts,
                             meta={"kind": kind, "op": list(ops)})
        cycle(rest, ROTATE[step], "helios_rotate")
        if cross is not None:
            cycle([cross], "helios_shuttle", "helios_rotate_junction")
            cycle(behind, ROTATE[step], "helios_rotate")
        for p in self.home:
            self.home[p] = (self.home[p] + step) % k

    # ---------------------------------------------------------------- a batch

    def assign(self, units: list[tuple[tuple[int, ...], bool]]) -> dict[str, tuple[int, ...]]:
        """A zone for each unit (its qubits, and whether they come for a two-qubit gate): a gate's
        pair in a two-qubit zone, single-qubit loads in a single-qubit zone first, then in a
        two-qubit zone left free; each kind spread over the leg with more room."""
        free = {kind: {leg: [z for z in zs if not self.held[z] and (z in self.two) == kind]
                       for leg, zs in LEGS.items()} for kind in (True, False)}
        out: dict[str, tuple[int, ...]] = {}
        for qs, pair in sorted(units, key=lambda u: not u[1]):
            kinds = (True,) if pair else (False, True)
            kind = next((k for k in kinds if any(free[k].values())), None)
            if kind is None:
                raise RouteError(f"no free {'two-qubit' if pair else 'operation'} zone for {qs}")
            leg = max(free[kind], key=lambda g: len(free[kind][g]))
            out[free[kind][leg].pop()] = qs            # the far zone first: the leg fills inwards
        return out

    def load(self, units: list[tuple[tuple[int, ...], bool]], ops: Sequence[int]) -> None:
        """Bring each unit (one or two qubits) to a zone of its own (`assign`): each leg fills from
        its far zone inwards; the next qubit fetched is the one nearest R0 among those that may go
        next."""
        where = self.assign(units)
        todo = {leg: [z for z in reversed(zs) if z in where] for leg, zs in LEGS.items()}
        while any(todo.values()):
            heads = [zs[0] for zs in todo.values() if zs]
            zone = min(heads, key=lambda z: min(self._distance(q) for q in where[z]))
            next(zs for zs in todo.values() if zs and zs[0] == zone).pop(0)
            rest = list(where[zone])
            while rest:
                q = min(rest, key=self._distance)
                rest.remove(q)
                self._rotate_to_r0(q, ops)
                self._move(q, zone, ops)
                self.held[zone].append(q)
                self.zone_of[q] = zone

    def _free_r0(self, ops: Sequence[int]) -> None:
        """Turn the ring, the quicker way at this machine's prices, until R0 is free."""
        k = len(self.slots)
        on = self._ring()
        if 0 not in on:
            return
        # forward d steps brings the free site k-d to R0, and the ions at k-d .. k-1 cross; back d steps
        # brings the free site d, and the ions at 0 .. d-1 cross
        quickest = lambda way: (self._turn_us(way), way[1])       # noqa: E731
        best_f = min(((sum(1 for i in on if i >= k - d), d) for d in range(1, k) if (k - d) not in on), key=quickest)
        best_b = min(((sum(1 for i in on if i < d), d) for d in range(1, k) if d not in on), key=quickest)
        self._turn(best_f, best_b, ops)

    def unload(self, ops: Sequence[int]) -> None:
        """Every qubit in a zone goes back to the ring: the near zones first, in a zone the last one in
        first.  A qubit takes the free site nearest R0 (the ring turns at most a site or two), and that
        is its home from then on: qubits used together stay near each other, and near the junction."""
        for zs in LEGS.values():
            for z in zs:
                while self.held[z]:
                    q = self.held[z][-1]
                    self._free_r0(ops)                         # it stays in the zone while the ring turns
                    self.held[z].pop()
                    del self.zone_of[q]
                    self.home[q] = 0
                    self._move(q, self.slots[0], ops)


def _batch(queues: dict[int, deque], zones: int, two_qubit_zones: int) -> list[tuple[tuple[int, ...], bool]]:
    """The next batch's loads, each (its qubits, whether they come for a two-qubit gate): earliest
    operation first, a two-qubit gate whose turn it is for both its qubits as a pair while a
    two-qubit zone is left (H6), a qubit whose next operation is on it alone paired with the next
    such."""
    heads = []
    for q, qq in queues.items():
        if qq:
            heads.append((qq[0].i, q))
    heads.sort()
    units: list[tuple[tuple[int, ...], bool]] = []
    used: set[int] = set()
    single: int | None = None
    pairs = 0
    for _, q in heads:
        if q in used or len(units) >= zones:
            continue
        op = queues[q][0]
        if op.name in GATES_2Q:
            a, b = op.qubits
            other = b if q == a else a
            if pairs >= two_qubit_zones or other in used or not queues[other] or queues[other][0].i != op.i:
                continue
            units.append(((a, b), True))
            used |= {a, b}
            pairs += 1
        else:
            if single is None:
                single = q
                units.append(((q,), False))
            else:
                units[units.index(((single,), False))] = ((single, q), False)
                single = None
            used.add(q)
    return units


def compile_helios(qasm_text: str, arch: Architecture, *, name: str = "circuit",
                   gate_set: str = DEFAULT_GATE_SET, background_cool: bool = False,
                   scheduler: bool = False) -> tuple[TSIR, dict]:
    """Compile OpenQASM onto Helios: qubits rest in the storage ring, which turns to bring each batch
    to the X junction, and up to sixteen at a time run in the eight operation zones.  `gate_set` is
    the native gate set the gates are lowered to (`qccd.ir.gate_sets`): "ms", the default, or "rzz",
    the set Helios itself runs (arXiv:2511.05465).  `background_cool` (off by default) cools each
    batch in the background and sorts the next one under that cooling (the slides' H5, rule HS5:
    `qccd.compile.helios_background`).  `scheduler` (off by default) hands the circuit to the dedicated
    scheduler instead (`qccd.compile.helios_scheduler`: sixteen ions a cooling, a crystal shift with a
    re-cool, trains through the junction), which cools in the background itself and needs the machine
    option that declares its steps (`qccd.arch.helios.shift_machine`)."""
    if scheduler:
        from .helios_scheduler import compile_scheduled
        return compile_scheduled(qasm_text, arch, name=name, gate_set=gate_set)
    if background_cool:
        from .helios_background import compile_background
        return compile_background(qasm_text, arch, name=name, gate_set=gate_set)
    gate_set = resolve_gate_set(gate_set)
    if (arch.device.params or {}).get("family") != "helios":
        raise Refused(f"{arch.name} is not a Helios functional floorplan")
    if RING not in arch.device.loops or any(z not in arch.device.nodes for zs in LEGS.values() for z in zs):
        raise Refused(f"{arch.name} has no {RING} or not its eight operation zones")
    n, ops, _ = _parse(qasm_text)
    slots = _storage(arch)
    if n >= len(slots):
        raise Refused(f"this baseline keeps every qubit on the storage ring, with a free site to turn it: {n} "
                      f"qubits, {len(slots)} ring sites")
    for op in ops:
        if op.name not in ONE_QUBIT and op.name not in GATES_2Q and op.name != "barrier":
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
    h = _Helios(arch, em, ion, home)
    queues: dict[int, deque] = {q: deque() for q in range(n)}
    for op in ops:
        if op.name != "barrier":
            for q in op.qubits:
                queues[q].append(op)
    zones = sum(len(zs) for zs in LEGS.values())
    two = sum(1 for zs in LEGS.values() for z in zs if arch.can(z, "gate2"))
    if not two:
        raise Refused(f"{arch.name} has no operation zone that runs a two-qubit gate")
    while any(queues.values()):
        units = _batch(queues, zones, two)
        if not units:
            raise RouteError("no operation can run: the circuit's order is stuck")
        h.load(units, [queues[u[0][0]][0].i for u in units])
        plays: list[list[SourceOp]] = []
        for z, qs in h.held.items():
            if not qs:
                continue
            here, play = set(qs), []
            while True:                                      # this zone's operations, in order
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
        em.play_queues(plays, ion)
        h.unload([p[-1].i for p in plays if p])
    return prog, certificate(prog, ops, name, arch.name, n, ion, placement, em, COMPILER_NAME)


def compile_with_router(qasm_text: str, arch_path, workdir, *, table: str = "helios",
                        name: str = "circuit", gate_set: str = DEFAULT_GATE_SET,
                        pack: bool = True, background_cool: bool = False,
                        scheduler: bool = False) -> tuple[Path, Path]:
    """Write, cool, replay, and check a certified Helios compilation.  `gate_set`: the native gate
    set ("ms", the default, or "rzz").  `pack` runs broadcast packing
    (`qccd.compile.broadcast_pack`) on the certified programme.  `background_cool` and `scheduler`
    are `compile_helios`'s."""
    from .cooling import CoolingPolicy, insert_cooling
    t0 = time.time()
    work = Path(workdir)
    work.mkdir(parents=True, exist_ok=True)
    arch_path = Path(arch_path).resolve()
    arch = Architecture.from_json(json.loads(arch_path.read_text(encoding="utf-8")))
    (work / "circuit.qasm").write_text(qasm_text, encoding="utf-8")
    bridge = Path(__file__).resolve().parents[2] / "Compiler" / "bridge"
    ex = subprocess.run([sys.executable, str(bridge / "export_arch.py"), str(arch_path), "-o",
                         str(work / "device.expanded.json")], capture_output=True, text=True)
    if ex.returncode:
        raise RouteError(f"export_arch failed: {(ex.stdout + ex.stderr)[-400:]}")
    prog, cert = compile_helios(qasm_text, arch, name=name, gate_set=gate_set,
                                **({"background_cool": True} if background_cool else {}),
                                **({"scheduler": True} if scheduler else {}))
    if pack:
        # as few laser steps as the rules allow: same operation, same position, one step
        from .broadcast_pack import pack as pack_broadcasts
        prog, cert, _ = pack_broadcasts(prog, cert, arch, model=corrected_model(table))
    prog.save(str(work / "prog.tsir.json"), indent=None)
    (work / "prog.qcert.json").write_text(json.dumps(cert), encoding="utf-8")
    model = corrected_model(table)
    cooled = insert_cooling(prog, arch, model, policy=CoolingPolicy(lazy=True)).program
    cooled.meta.update(prog.meta)
    final = work / "prog.cooled.tsir.json"
    cooled.save(str(final), indent=None)
    rep = verify(cooled, arch, model, check_metrics=False)
    failed = sorted(rep.rules.summary().get("failed") or [])
    if failed:
        violation = next(v for v in rep.rules.violations if v.rule in failed)
        raise RouteError(f"the Helios router fails {failed}: {violation.rule}: {violation.message}")
    (work / "compile.json").write_text(json.dumps({
        "mode": "helios-batch-router", "table": table, **({"background_cool": True} if background_cool else {}),
        **({"scheduler": True} if scheduler else {}),
        "compile_s": round(time.time() - t0, 3), "instructions": len(cooled.instructions),
    }, indent=1), encoding="utf-8")
    return final, work / "prog.qcert.json"
