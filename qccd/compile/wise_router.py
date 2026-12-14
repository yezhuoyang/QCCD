"""WISE's compiler: an OpenQASM circuit onto a grid of zones, sorted by parallel switched swaps.

The device is `qccd.arch.wise`'s.  Gate layers and reconfiguration layers alternate (deck S10).
Each layer of the circuit plays as

  1. its one-qubit gates, readouts and resets where the qubits stand, one kind to a layer;
  2. a reconfiguration: its shim charge, then sort steps until each two-qubit gate's qubits stand
     in two neighbouring gate zones;
  3. the gates' first pulses; the merge of each pair into one well, one parity at a time; the
     MS pulse; the split; the gates' last pulses.

THE GATES ARE NEVER REORDERED.  The ops go into layers in program order, so an op is only ever
delayed and ops in one layer share no qubit; only a run of readouts reads out together
(`c2lr_router.layers_reading_together`).

A sort step is one kind of pair and one parity across the whole chip (S4, S5), and the kinds are
`qccd.arch.wise.ctl_classes`', each pairing an odd zone with an even one on the chip's chessboard
(W12: the odd zones share one waveform set and the even ones another).  So a step within the cells
pairs, in every row at once, each zone of one parity with its east neighbour, and a pair's merge
half and split half are one step each for the whole chip; a qubit crosses into the next cell of its
row through the junction zones between rows (`vd`, `va`), never straight across one junction zone
(`x`), whose two zones have the same parity.

THE TWO IONS OF A PAIR NEVER PASS EACH OTHER (R44; the project lead, 2026-12-03).  A pair trades
them by a merge half (one ion moves into its partner's zone), a physical swap (a `swap`
instruction: 200 us and 2 quanta on each ion in the paper's table) and a split half (the other
moves out): `_Build.step`.  The chain order is kept as the programme is written
(`qccd.verify.chains`), so the swap is the one the split needs, written by the emitter as every
compiler's chain-keeping emitter writes it (`qccd.compile.layered.Emitter`), and every laser step
states the chain position it reaches (R34).  The router weighs each kind by what trading one of its
pairs costs on this machine (`exchange_us`).  The paper's odd-even sort reaches any arrangement in
at most 2m + kn sort steps (S7).  This router takes a real schedule from the same steps rather than that worst
case: at each step, the kind whose swaps bring the layer's qubits closest per unit of time.  Only
the qubits of the layer's gates have somewhere to be, and any other qubit may be displaced.  When
no swap helps, one qubit goes one zone further along its shortest path, displacing what stands
there, which is what ends every deadlock.
"""

from __future__ import annotations

import json
import random
import subprocess
import sys
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping, Sequence

from ..arch import Architecture
from ..arch.wise import Edge, NotWise, Zones
from ..ir.gate_sets import DEFAULT as DEFAULT_GATE_SET, ENTANGLER, ENTANGLERS, resolve as resolve_gate_set
from ..ir.tsir import TSIR, Participant
from ..verify.chains import Chains
from .c2lr_router import GATES_2Q, U3, Refused, RouteError, SourceOp, _parse, layers_reading_together
from .layered import Emitter, certificate

__all__ = ["compile_wise", "compile_with_router", "exchange_us", "COMPILER_NAME"]

COMPILER_NAME = "wise-router (baseline)"


def place(z: Zones, n: int, plan: Sequence[Sequence[SourceOp]], *, seed: int = 0, iters: int = 60000) -> dict[int, str]:
    """qubit -> gate zone: annealed so two-qubit partners stand close, each distinct pair once.
    Deterministic for a seed."""
    if n > len(z.sites):
        raise Refused(f"{n} qubits and {len(z.sites)} gate zones: while sorting a zone holds one qubit")
    partners: dict[int, list[int]] = {q: [] for q in range(n)}
    seen: set = set()
    for layer in plan:
        for op in layer:
            if op.name in GATES_2Q:
                pair = frozenset(op.qubits)
                if pair not in seen:
                    seen.add(pair)
                    a, b = op.qubits
                    partners[a].append(b)
                    partners[b].append(a)
    sites = list(z.sites)
    at = {q: sites[q] for q in range(n)}
    held = {s: q for q, s in at.items()}
    rng = random.Random(seed)

    def cost(q: int, s: str) -> int:
        return sum(z.dist[s][at[p]] for p in partners[q])

    temp = 1.5
    for i in range(iters):
        q = rng.randrange(n)
        s = rng.choice(sites)
        here = at[q]
        if s == here:
            continue
        other = held.get(s)
        before = cost(q, here) + (cost(other, s) if other is not None else 0)
        at[q] = s
        if other is not None:
            at[other] = here
        after = cost(q, s) + (cost(other, here) if other is not None else 0)
        t = temp * (1 - i / iters) + 1e-3
        if after <= before or rng.random() < pow(2.718281828, (before - after) / t):
            held[s] = q
            if other is not None:
                held[here] = other
            else:
                del held[here]
        else:
            at[q] = here
            if other is not None:
                at[other] = s
    return at


@dataclass
class _Build:
    z: Zones
    em: Emitter
    ion: Mapping[int, str]
    limit: int = 0
    at: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.at = {s: i for i, s in self.em.pos.items()}
        self.limit = 60 * len(self.z.sites) + 2000

    # -- a sort step: every active pair moves its ions one zone, never through each other (R44)

    def step(self, kind: str, edges: Sequence[Edge]) -> None:
        """Every pair of `edges` (one kind, one parity) moves its ions to the other zone of the pair.
        A pair holding one ion moves it into its empty partner.  A pair holding two trades them: the
        merge half brings the ion in `v` into `u`, the emitter writes the `swap` that brings the ion
        of `u` to the end it leaves by, and the split half takes it out into `v`.  Each half is one
        step for the whole chip; the swaps between them are one instruction (both ions of every pair
        stand at positions 1 and 2 of their zone)."""
        merge, split = [], []
        for e in edges:
            x, y = self.at.get(e.u), self.at.get(e.v)
            if y is not None:
                merge.append(Participant(y, e.v, e.u, via=e.in_))
            if x is not None:
                split.append(Participant(x, e.u, e.v, via=e.out))
        if merge:
            self.em.emit(type="simd", cls=f"wise_{kind}_a", mode="inter", participants=tuple(merge),
                         meta={"kind": "sort_merge", "pair_kind": kind, "half": "a"})
        if split:
            self.em.emit(type="simd", cls=f"wise_{kind}_b", mode="inter", participants=tuple(split),
                         meta={"kind": "sort_split", "pair_kind": kind, "half": "b"})
        self.at = {s: i for i, s in self.em.pos.items()}

    # -- a reconfiguration

    def route(self, want: Mapping[str, str]) -> None:
        """Sort steps until each ion of `want` stands in its zone."""
        z = self.z
        pos = self.em.pos
        settled = all(pos[i] == s for i, s in want.items())
        if settled:
            return
        self.settle()
        steps = 0
        # Odd-even transposition, as WISE sorts (S7): every ion gets a target -- the layer's qubits
        # their zones, every other ion the nearest zone nobody needs -- and a step swaps EVERY pair
        # of its kind and parity that is out of order, all at once.  "Out of order" is a pair whose
        # swap lowers the sum of the squared distances to the targets: on a line that is exactly
        # odd-even transposition's test (the left ion's target lies right of the right ion's), and
        # since every step lowers that sum, the steps can never go round in a circle.  The kind
        # taken is the one that lowers it most per unit of time.  Where no pair of any kind is out
        # of order before the layer's qubits are home, `_finish` takes them the rest of the way.
        # (Until 2026-11-30 only the layer's qubits had targets, so a qubit that had to pass one
        # already home stalled the sort and `_finish` moved one qubit a step: 5,435 of surface
        # d=5's 5,880 swap steps on wise_h5_4x3 -- Ke's "the compiler might not make full use of
        # parallel operations for WISE".)
        target = self._targets(want)
        while not all(pos[i] == s for i, s in want.items()):
            steps += 1
            if steps > self.limit:
                raise Refused(f"unroutable: {steps} sort steps and {sum(pos[i] != s for i, s in want.items())} "
                              f"qubit(s) still not home")
            best = None
            for kind, edges in sorted(z.drivable.items()):
                active, gain = [], 0
                for e in edges:
                    x, y = self.at.get(e.u), self.at.get(e.v)
                    if x is None and y is None:
                        continue
                    g = 0
                    for ion, here, there in ((x, e.u, e.v), (y, e.v, e.u)):
                        if ion is not None:
                            t = target[ion]
                            g += z.dist[here][t] ** 2 - z.dist[there][t] ** 2
                    if g > 0:
                        active.append(e)
                        gain += g
                rate = gain / z.cost(kind)
                if active and (best is None or rate > best[0]):
                    best = (rate, kind, active)
            if best is None:
                self._finish(want)
                return
            self.step(best[1], best[2])

    def _targets(self, want: Mapping[str, str]) -> dict[str, str]:
        """Every ion's zone at the end of the reconfiguration: the layer's qubits their own; an
        ion standing in a zone no qubit of the layer needs stays; one that stands in the way goes
        to the nearest zone left free (nearest first, then by name, so the programme is the same
        every time)."""
        z, pos = self.z, self.em.pos
        target = dict(want)
        taken = set(want.values())
        moved = []
        for ion in sorted(pos):
            if ion in target:
                continue
            if pos[ion] not in taken:
                target[ion] = pos[ion]
                taken.add(pos[ion])
            else:
                moved.append(ion)
        free = [s for s in z.sites if s not in taken]
        cands = sorted((z.dist[pos[ion]][s], ion, s) for ion in moved for s in free)
        for _, ion, s in cands:
            if ion not in target and s not in taken:
                target[ion] = s
                taken.add(s)
        return target

    def _finish(self, want: Mapping[str, str]) -> None:
        """What greedy steps leave: one qubit at a time goes all the way home, keeping its turn
        until it arrives, so two qubits cannot push each other back and forth.  Its path avoids
        qubits already home where it can; one it cannot avoid is displaced, and goes home on its
        own turn."""
        z, pos = self.z, self.em.pos
        steps = 0
        while True:
            todo = sorted(i for i in want if pos[i] != want[i])
            if not todo:
                return
            mover = todo[0]
            while pos[mover] != want[mover]:
                steps += 1
                if steps > self.limit:
                    raise Refused(f"unroutable: {steps} sort steps and "
                                  f"{sum(pos[i] != s for i, s in want.items())} qubit(s) still not home")
                home = {want[i] for i in want if i != mover and pos[i] == want[i]}
                nxt = self._next_hop(pos[mover], want[mover], home)
                kind, edges = self._edge(pos[mover], nxt)
                self.step(kind, edges + self._alongside(kind, edges[0], want, mover))

    def _alongside(self, kind: str, taken: Edge, want: Mapping[str, str], mover: str) -> list[Edge]:
        """The other pairs of `kind` that can swap in the mover's step: every pair where a qubit
        not yet home gets one zone nearer home and nothing else loses -- no qubit of the layer
        moves away from home, none already home is disturbed.  The step is one kind and one
        parity across the chip (W2), so whatever else of that kind helps rides along for free
        (2026-11-30: the mover used to go alone, one pair a step, which is most of what made the
        WISE animations look sequential)."""
        z = self.z
        out: list[Edge] = []
        for e in z.drivable[kind]:
            if e is taken:
                continue
            x, y = self.at.get(e.u), self.at.get(e.v)
            if x is None and y is None or mover in (x, y):
                continue
            ok, gain = True, 0
            for ion, here, there in ((x, e.u, e.v), (y, e.v, e.u)):
                if ion is None or ion not in want:
                    continue
                d = z.dist[there][want[ion]] - z.dist[here][want[ion]]
                if d >= 0:
                    ok = False
                    break
                gain -= d
            if ok and gain > 0:
                out.append(e)
        return out

    def _next_hop(self, here: str, goal: str, home: set[str]) -> str:
        """The first hop of a shortest path that avoids `home`, or of a shortest path if none does."""
        back = {goal: None}
        todo = deque([goal])
        while todo:
            x = todo.popleft()
            for y in self.z.nbrs[x]:
                if y not in back and (y == here or y not in home):
                    back[y] = x
                    todo.append(y)
        if here in back:
            return back[here]
        d = self.z.dist[goal]
        return next(y for y in self.z.nbrs[here] if d[y] == d[here] - 1)

    def _edge(self, a: str, b: str) -> tuple[str, list[Edge]]:
        for kind, edges in sorted(self.z.drivable.items()):
            for e in edges:
                if {e.u, e.v} == {a, b}:
                    return kind, [e]
        raise RouteError(f"no step joins {a} and {b}")

    def settle(self) -> None:
        """A reconfiguration opens with its shim charge (S11): a layer with no pulse, whose price
        is the identity's.  It acts on no qubit, and no noise channel charges an identity."""
        first = next(iter(sorted(self.em.pos)))
        self.em.emit(type="gate", gate="I", mode="intra", arity=1, params=((0.0,),), ions=(first,),
                     meta={"kind": "shim_charge"})

    # -- a layer

    def one_qubit(self, ops: Sequence[SourceOp]) -> None:
        if ops:
            self.em.play(ops, self.ion)

    def assign(self, ops: Sequence[SourceOp]) -> tuple[list[tuple[SourceOp, Edge]], list[SourceOp]]:
        """Each gate its pair of neighbouring zones, the nearest first; those that find none wait.
        The pairs are all of one parity where that seats as many gates for no more than one hop more
        a gate, so the layer merges in one step and splits in one (W12: one parity's zones play one
        operation, so pairs of both parities merge in two steps)."""
        mixed = self._assign(ops, self.z.slots)
        best = mixed
        for kind in ("h0", "h1"):
            one = self._assign(ops, [e for e in self.z.slots if e.kind == kind])
            if len(one[0]) == len(mixed[0]) and one[2] <= mixed[2] + len(ops) and (best is mixed or one[2] < best[2]):
                best = one
        return best[0], best[1]

    def _assign(self, ops: Sequence[SourceOp], slots: Sequence[Edge]) -> tuple[list[tuple[SourceOp, Edge]], list[SourceOp], int]:
        z, pos, ion = self.z, self.em.pos, self.ion
        used: set[str] = set()
        got, later = [], []
        total = 0

        def price(op: SourceOp, e: Edge) -> tuple[int, int]:
            a, b = pos[ion[op.qubits[0]]], pos[ion[op.qubits[1]]]
            return min((z.dist[e.u][a] + z.dist[e.v][b], 0), (z.dist[e.v][a] + z.dist[e.u][b], 1))

        order = sorted(ops, key=lambda o: (z.dist[pos[ion[o.qubits[0]]]][pos[ion[o.qubits[1]]]], o.i))
        for op in order:
            best = None
            for e in slots:
                if e.u in used or e.v in used:
                    continue
                c = price(op, e)
                if best is None or c < best[0]:
                    best = (c, e)
            if best is None:
                later.append(op)
                continue
            used |= {best[1].u, best[1].v}
            got.append((op, best[1]))
            total += best[0][0]
        return got, sorted(later, key=lambda o: o.i), total

    def two_qubit(self, ops: Sequence[SourceOp]) -> None:
        pending = list(ops)
        while pending:
            got, later = self.assign(pending)
            if not got:
                raise Refused("no pair of neighbouring gate zones is free for a layer's gate")
            pos, ion = self.em.pos, self.ion
            want: dict[str, str] = {}
            placed: dict[int, tuple[Edge, str, str]] = {}
            for op, e in got:
                a, b = ion[op.qubits[0]], ion[op.qubits[1]]
                d = self.z.dist
                direct = d[e.u][pos[a]] + d[e.v][pos[b]] <= d[e.v][pos[a]] + d[e.u][pos[b]]
                # the ion in `v` moves: it merges into `u`, the zone of the pair's well
                stay, mover = (a, b) if direct else (b, a)
                want[stay], want[mover] = e.u, e.v
                placed[op.i] = (e, stay, mover)
            self.route(want)
            mine = [op for op, _ in got]
            seqs = {op.i: self.em.pulses(op, ion) for op in mine}
            first = {i: next(k for k, p in enumerate(s) if p[0] in ENTANGLERS) for i, s in seqs.items()}
            self.em.play(mine, ion, {i: s[:first[i]] for i, s in seqs.items()}, witness=False)
            for kind in ("h0", "h1"):
                parts = [Participant(m, e.v, e.u) for op in mine for e, _, m in [placed[op.i]] if e.kind == kind]
                if parts:
                    self.em.emit(type="simd", cls=f"wise_{kind}_a", mode="inter", participants=tuple(parts),
                                 meta={"kind": "merge_for_gate", "pair_kind": kind, "half": "a"})
            ms = self.em.pulse_group(ENTANGLER[self.em.gate_set],
                                     [(seqs[op.i][first[op.i]][1], seqs[op.i][first[op.i]][2]) for op in mine],
                                     [op.i for op in mine])
            for op in mine:
                self.em.witness(op, ms, [ion[q] for q in op.qubits])
            for kind in ("h0", "h1"):
                parts = [Participant(m, e.u, e.v) for op in mine for e, _, m in [placed[op.i]] if e.kind == kind]
                if parts:
                    self.em.emit(type="simd", cls=f"wise_{kind}_b", mode="inter", participants=tuple(parts),
                                 meta={"kind": "split_after_gate", "pair_kind": kind, "half": "b"})
            self.at = {s: i for i, s in self.em.pos.items()}
            self.em.play(mine, ion, {i: s[first[i] + 1:] for i, s in seqs.items()}, witness=False)
            pending = later


def exchange_us(z: Zones, arch: Architecture, model) -> dict[str, float]:
    """kind -> how long trading the two ions of one of its pairs takes on `arch` under `model`: the
    merge half (the ion of `v` along its route into `u`, with the merge), the swap, and the split
    half (the other ion splitting off and along its route into `v`), each priced as the replay
    prices it (`CostModel.move`, `CostModel.swap`)."""
    from ..cost.models import Charge
    dev = arch.device
    swap_us = model.swap(arch, 1).us
    out: dict[str, float] = {}
    for kind, edges in z.edges.items():
        e = edges[0]

        def half(src: str, rails: Sequence[str], dst: str, entail: str) -> float:
            sids = list(rails) or [dev.segment_between(src, dst).id]
            node, c = src, Charge()
            for i, sid in enumerate(sids):
                seg = dev.segments[sid]
                nxt = seg.other(node)
                c = c.then(model.move(arch, seg, node, nxt, entails=(entail,) if i == 0 else ()))
                node = nxt
            return c.us

        out[kind] = half(e.v, e.in_, e.u, "merge") + swap_us + half(e.u, e.out, e.v, "split")
    return out


def compile_wise(qasm_text: str, arch: Architecture, *, name: str = "circuit", seed: int = 0,
                 gate_set: str = DEFAULT_GATE_SET, model=None) -> tuple[TSIR, dict]:
    """`(programme, certificate)` for `qasm_text` on the chip `arch`, uncooled.  `gate_set` is the
    native gate set the gates are lowered to (`qccd.ir.gate_sets`: "ms", the default, or "rzz").
    `model` prices the sort steps the router weighs (`exchange_us`; default the Helios table's)."""
    from ..cost.models import corrected_model
    gate_set = resolve_gate_set(gate_set)
    try:
        z = Zones(arch)
    except NotWise as exc:
        raise Refused(str(exc)) from None
    z.prices = exchange_us(z, arch, model if model is not None else corrected_model("helios"))
    if not z.routable:
        raise Refused(f"{arch.name}: the steps two waveform sets can play (W12) do not join every gate zone; "
                      "a chip of one row crosses a junction zone only by an x swap, whose two zones have one parity")
    n, ops, _ = _parse(qasm_text)
    plan = layers_reading_together(ops)
    at = place(z, n, plan, seed=seed)
    ion = {q: f"q{q}" for q in range(n)}
    placement = {ion[q]: at[q] for q in range(n)}
    prog = TSIR(name=name, arch_spec=f"arch/{arch.name}.arch.json",
                meta={"compiler": COMPILER_NAME, "qubit_map": {str(q): ion[q] for q in range(n)}})
    # the order inside every zone kept as the programme is written: the swap a pair's split half
    # needs is written before it, and every laser step states its chain position (R34, R42, R44)
    em = Emitter(prog, dict(placement), one_kind=True, gate_set=gate_set, chains=Chains(arch.device))
    em.emit(type="init", placement=dict(placement), quanta={i: 0.0 for i in placement},
            meta={"compiler": COMPILER_NAME, "circuit": name, "arch": arch.name})
    em.emit(type="cool", broadcast=True, meta={"kind": "state_prep"})
    b = _Build(z, em, ion)
    for layer in plan:
        b.one_qubit([o for o in layer if o.name in U3])
        for kind in ("measure", "reset"):
            group = [o for o in layer if o.name == kind]
            if group:
                em.emit(type=kind, ions=tuple(ion[o.qubits[0]] for o in group),
                        meta={"kind": "readout" if kind == "measure" else "reset", "op": [o.i for o in group]})
        b.two_qubit([o for o in layer if o.name in GATES_2Q])
    return prog, certificate(prog, ops, name, arch.name, n, ion, placement, em, COMPILER_NAME)


def compile_with_router(qasm_text: str, arch_path, workdir, *, table: str = "helios",
                        name: str = "circuit", gate_set: str = DEFAULT_GATE_SET,
                        pack: bool = True) -> tuple[Path, Path]:
    """`compile_with_qccdc`'s outputs from this router; returns (final programme, certificate).
    `gate_set`: the native gate set ("ms", the default, or "rzz").  `pack` runs broadcast packing
    (`qccd.compile.broadcast_pack`, one angle a step: W10) on the certified programme."""
    from ..compile.cooling import CoolingPolicy, insert_cooling
    from ..cost.models import corrected_model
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
    prog, cert = compile_wise(qasm_text, arch, name=name, gate_set=gate_set, model=corrected_model(table))
    if pack:
        # as few laser steps as the rules allow: same operation, same position, one step
        from .broadcast_pack import pack as pack_broadcasts
        prog, cert, _ = pack_broadcasts(prog, cert, arch, same_angle=True,
                                        model=corrected_model(table))
    prog.save(str(work / "prog.tsir.json"), indent=None)
    (work / "prog.qcert.json").write_text(json.dumps(cert), encoding="utf-8")
    # one broadcast cool before a batch over the budget, counted from the last cool (R7, the
    # same rule for every Goal 3 family: the team's feedback Q2)
    cooled = insert_cooling(prog, arch, corrected_model(table), policy=CoolingPolicy(lazy=True)).program
    cooled.meta.update(prog.meta)
    final = work / "prog.cooled.tsir.json"
    cooled.save(str(final), indent=None)
    (work / "compile.json").write_text(json.dumps({"mode": "wise-router", "compiler": COMPILER_NAME,
                                                   "seconds": round(time.time() - t0, 3)}), encoding="utf-8")
    return final, work / "prog.qcert.json"
