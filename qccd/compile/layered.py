"""What the Cyclone and WISE compilers share: writing a programme and its certificate.

Both compilers decide transport their own way and hand this module the instructions.  It keeps
the ions' positions, writes the certificate's moves from the participants, and turns a batch of
source gates into native pulses (`c2lr_router.pulses`, which are qccdc's).  Nothing here changes
the order of a qubit's gates: `play` runs each op's pulses in the op's order, and a batch holds
ops on disjoint qubits.

The certificate is the reference compiler's format (`Compiler/bridge/check_cert.py`).

Where the order inside the chains is kept (`chains`, `qccd.verify.chains`), the programme states it:
every transport step is preceded by the physical swaps that bring each leaving ion to the end it
leaves by (`swap` instructions, one pair of positions a step, `chains.plan_rounds`), each participant
says where it left and joined (`at`), and every pulse, readout and reset says the position it reaches.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Iterable, Mapping, Sequence

from ..ir.gate_sets import DEFAULT as DEFAULT_GATE_SET, ENTANGLERS, KIND as _KIND
from ..ir.tsir import TSIR, Instruction
from ..verify.chains import laser_operands, plan_rounds
from .c2lr_router import SourceOp, pulse_claims, pulses

__all__ = ["Emitter", "certificate"]


@dataclass
class Emitter:
    """A programme under construction, and the state its certificate is read from."""

    prog: TSIR
    pos: dict[str, str]
    #: put only identical pulses in one instruction: WISE's one gate kind per layer (rule W10).
    #: Otherwise a batch's pulses run together, each at its own angle.
    one_kind: bool = False
    moves: list[dict] = field(default_factory=list)
    gates: list[dict] = field(default_factory=list)
    cycle: dict[int, int] = field(default_factory=dict)
    #: the order inside every chain (`qccd.verify.chains`), kept as instructions are written, so a
    #: layer's pulses can be packed by the chain position they address (R34); None keeps no order
    chains: object = None
    #: the native gate set the gates are lowered to (`qccd.ir.gate_sets`); a programme in another
    #: set than the default says so in its `meta`
    gate_set: str = DEFAULT_GATE_SET

    def __post_init__(self) -> None:
        if self.gate_set != DEFAULT_GATE_SET:
            self.prog.meta["gate_set"] = self.gate_set

    def pulses(self, op: SourceOp, ion: Mapping[int, str]) -> list:
        """The op's native pulses in this programme's gate set (`c2lr_router.pulses`)."""
        return pulses(op, ion, self.gate_set)

    def emit(self, **kw) -> Instruction:
        """Write one instruction.  With the chain order kept, a transport step first gets the swaps
        it needs and its positions, and a laser step the position it reaches."""
        ch = self.chains
        if ch is not None and kw.get("type") == "simd" and kw.get("participants"):
            parts = tuple(kw["participants"])
            moves = [(p.ion, p.src, p.dst, *ch.route_rails(p.src, p.dst, p.via)) for p in parts]
            for step in plan_rounds(ch.exits(moves)):
                self.emit(type="swap", pairs=tuple((a, b) for a, b, _ in step),
                          at=(step[0][2], step[0][2] + 1),
                          meta={"kind": "swap", **({"step": kw["meta"]["step"]}
                                                   if "step" in (kw.get("meta") or {}) else {})})
            got = ch.move(moves)["at"]
            kw["participants"] = tuple(replace(p, at=got.get(p.ion)) for p in parts)
            return self._add(Instruction(id=self.prog.next_id(), **kw))
        ins = Instruction(id=self.prog.next_id(), **kw)
        if ch is not None:
            if ins.type == "init":
                ch.start(ins.placement)
            elif ins.type == "swap":
                bad = ch.swap(ins.pairs, ins.at)
                if bad:
                    raise ValueError(f"the compiler wrote a swap that is not one: {bad[0]}")
            else:
                pats = {ch.pattern(o) for o in laser_operands(ins)}
                if len(pats) == 1 and None not in pats:
                    ins = replace(ins, at=next(iter(pats))[1])
        return self._add(ins)

    def _add(self, ins: Instruction) -> Instruction:
        t = self.cycle[ins.id] = len(self.prog.instructions)
        for p in ins.participants:
            self.moves.append({"t": t, "ion": p.ion, "from": p.src, "to": p.dst, "via": list(p.via)})
            self.pos[p.ion] = p.dst
        self.prog.add(ins)
        return ins

    def pattern(self, ions: Sequence[str]):
        """The chain position a laser must address to reach `ions` (R34), or None if no order is kept."""
        return self.chains.pattern(ions) if self.chains is not None else None

    def witness(self, op: SourceOp, ins: Instruction, ions: Sequence[str]) -> None:
        """Op `op` ran at instruction `ins`, with `ions` standing together where the first is."""
        self.gates.append({"dag": op.i, "instr": ins.id, "t": self.cycle[ins.id],
                           "site": self.pos[ions[0]], "ions": list(ions)})

    def pulse_group(self, gate: str, group: Sequence[tuple], ops: Iterable[int]) -> Instruction:
        """One native instruction: `group` holds each operand's `(operands, params)`."""
        meta = {"kind": _KIND[gate], "op": sorted(set(ops))}
        params = tuple(tuple(float(x) for x in p) for _, p in group)
        if gate in ENTANGLERS:
            return self.emit(type="gate", gate=gate, mode="intra", params=params,
                             pairs=tuple(tuple(o) for o, _ in group), meta=meta)
        return self.emit(type="gate", gate=gate, mode="intra", arity=1, params=params,
                         ions=tuple(o[0] for o, _ in group), meta=meta)

    def play(self, ops: Sequence[SourceOp], ion: Mapping[int, str],
             seqs: Mapping[int, Sequence] | None = None, *, witness: bool = True) -> dict[int, Instruction]:
        """The ops' pulses, each op's in its own order, packed into as few instructions as the
        layer's rule allows.  A frame change takes no time, so a ready one goes first.  Returns
        each op's last pulse; `witness` names it as the op's witness."""
        given = seqs or {}
        seqs = {op.i: list(given[op.i] if op.i in given else self.pulses(op, ion)) for op in ops}
        at = {op.i: 0 for op in ops}
        last: dict[int, Instruction] = {}
        while True:
            ready: dict[tuple, list] = {}
            for op in ops:
                k = at[op.i]
                if k < len(seqs[op.i]):
                    gate, operands, params = seqs[op.i][k]
                    key = (gate, tuple(params)) if self.one_kind and gate != "VZ" else (gate, ())
                    if gate != "VZ":
                        key += (self.pattern(operands),)
                    ready.setdefault(key, []).append((op, operands, params))
            if not ready:
                break
            # the frame changes first, as they cost nothing; then the largest group, and among
            # equals the first in the circuit, so the same input always gives the same programme
            key = min(ready, key=lambda k: (k[0] != "VZ", -len(ready[k]), ready[k][0][0].i))
            group = ready[key]
            ins = self.pulse_group(key[0], [(o, p) for _, o, p in group], [op.i for op, _, _ in group])
            for op, _, _ in group:
                at[op.i] += 1
                last[op.i] = ins
        if witness:
            for op in ops:
                self.witness(op, last[op.i], [ion[q] for q in op.qubits])
        return last

    def play_queues(self, queues: Sequence[Sequence[SourceOp]], ion: Mapping[int, str]) -> None:
        """Ops in queues that run side by side, one op at a time in each and in its order (a
        trap's ops, R12): every instruction plays the next pulse, readout or reset of the queues
        that share one gate and one chain position (R34), the most queues first.  A frame change
        costs nothing, so a ready one goes first.  Each op's witness is its last instruction."""
        seqs: dict[int, list] = {}
        for q in queues:
            for op in q:
                if op.name in ("measure", "reset"):
                    seqs[op.i] = [(op.name, (ion[op.qubits[0]],), ())]
                else:
                    seqs[op.i] = list(self.pulses(op, ion))
        head = [0] * len(queues)          # the op each queue is on
        at = [0] * len(queues)            # its next pulse
        last: dict[int, Instruction] = {}
        while True:
            ready: dict[tuple, list] = {}
            for n, q in enumerate(queues):
                while head[n] < len(q) and at[n] >= len(seqs[q[head[n]].i]):
                    head[n] += 1
                    at[n] = 0
                if head[n] >= len(q):
                    continue
                op = q[head[n]]
                gate, operands, params = seqs[op.i][at[n]]
                key = (gate, tuple(params)) if self.one_kind and gate not in ("VZ", "measure", "reset") else (gate, ())
                if gate != "VZ":
                    key += (self.pattern(operands),)
                ready.setdefault(key, []).append((n, op, operands, params))
            if not ready:
                break
            key = min(ready, key=lambda k: (k[0] != "VZ", -len(ready[k]), ready[k][0][1].i))
            group = ready[key]
            gate = key[0]
            if gate in ("measure", "reset"):
                ins = self.emit(type=gate, ions=tuple(o[0] for _, _, o, _ in group),
                                meta={"kind": "readout" if gate == "measure" else "reset",
                                      "op": sorted(op.i for _, op, _, _ in group)})
            else:
                ins = self.pulse_group(gate, [(o, p) for _, _, o, p in group], [op.i for _, op, _, _ in group])
            for n, op, _, _ in group:
                at[n] += 1
                last[op.i] = ins
        for q in queues:
            for op in q:
                if op.name not in ("measure", "reset"):      # as `play`: the gates' witnesses
                    self.witness(op, last[op.i], [ion[x] for x in op.qubits])


def certificate(prog: TSIR, ops: Sequence[SourceOp], name: str, arch_name: str, n: int,
                ion: Mapping[int, str], init: Mapping[str, str], em: Emitter, compiler: str) -> dict:
    """The programme's certificate: what `compile_with_qccdc` writes beside its programme."""
    return {
        "version": 1, "circuit": name, "arch": arch_name, "n_qubits": n,
        "circuit_ops": [o.to_json() for o in ops],
        "map": {str(q): ion[q] for q in range(n)}, "init": dict(init),
        "moves": em.moves, "gates": em.gates, "rotations": [], "unrealised": [],
        "claims": pulse_claims(prog, em.gate_set),
        "compiler": compiler,
    }
