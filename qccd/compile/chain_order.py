"""The order inside every chain, made explicit in a programme whose compiler keeps none (qccdc).

Where an ion stands in its trap is part of a programme's meaning (`qccd.verify.chains`): a
broadcast laser reaches one chain position a step (rule R34) and an ion leaves a chain only from
the end that faces the rail it leaves by (R42).  A compiler that does not track the order -- the
released qccdc, a hand-written programme -- can break both, so this pass rewrites its programme
to keep them and to say so:

* before every transport step, the physical swaps that bring each leaving ion to the end it leaves
  by, written as `swap` instructions: one pair of neighbouring positions a step in every trap it
  plays in (`chains.plan_rounds`), each priced by the machine's `ion_swap`;
* every laser instruction (pulses, readouts, resets) that reaches more than one position pattern is
  split into one instruction per pattern, played one after another in the order of their first
  operands, and every laser instruction states the position it reaches (`at`);
* every participant states where it left and joined its chains (`at`).

Nothing else changes: the moves, the frame changes (VZ and I are no pulse), every operand's angle.
The certificate needs no new moves -- a physical swap carries each qubit with its ion, so which ion
holds which qubit is untouched -- and each gate's witness that sat in a split instruction names the
part that now holds the op's last pulse there.  The routes are the replay's (`qccd.verify.replay`),
so a loop rotation or a multi-rail move is read exactly as every rule reads it.  Running the pass
twice changes nothing the second time.

    explicit(prog, cert, arch, *, model=None) -> (prog, cert, report)

`report` counts what was added: `swaps` (instructions), `swapped` (pairs), `splits` (instructions
added by splitting) and `unswappable` (moves in the second unit step of one transport instruction
that would need a swap between its unit steps, which no instruction can hold; R42 judges them).

    check(before, after, arch, *, model=None) -> (ok, messages)

is the pass's independent check, as the workspace's verified pipeline records it
(`qccd.compile.driver`): `after` is `before` but for physical swaps, laser instructions split by
chain position and stated positions -- every other instruction, operand, angle and move as it was,
in its order -- and the rule language finds R34 and R42 holding on it, and R0 failing nowhere it
did not fail on `before`.
"""

from __future__ import annotations

import copy
from collections import Counter
from typing import Mapping

from ..ir.tsir import TSIR, Instruction, Participant
from ..verify.chains import Chains, laser_operands, plan_rounds

__all__ = ["explicit", "check"]

#: what the pass may write on an instruction it keeps: the positions it states, and on a split
#: instruction which operands (and their angles, sites and source ops) it still holds
_RESTATED = ("at", "pairs", "ions", "params", "sites")
_RESTATED_META = ("op", "source_op", "position_part")


def _routes(prog: TSIR, arch, model) -> dict[int, list[list[tuple]]]:
    """instruction id -> each unit step's moves as the replay resolved them, each
    `(ion, src, dst, first rail, last rail)`."""
    from ..verify.replay import replay
    views: list = []
    replay(prog, arch, model, check_rules=False, keep_cycles=False, on_cycle=views.append)
    out: dict[int, list[list[tuple]]] = {}
    for v in views:
        if v.instr.type != "simd":
            continue
        walk: dict[str, list] = {}
        for m in v.moves:
            w = walk.get(m.ion)
            if w is None or w[2] != m.src:          # a fresh listing of the ion (R8 judges a second)
                walk[m.ion] = [m.ion, m.src, m.dst, m.seg.id, m.seg.id]
            else:
                w[2], w[4] = m.dst, m.seg.id
        out.setdefault(v.instr.id, []).append([tuple(w) for w in walk.values()])
    return out


def _part(ins: Instruction, idx: list[int], new_id: int, ops: list[tuple], at: tuple[int, ...],
          pos: Mapping[str, str], op_ions: Mapping[int, set] | None = None) -> Instruction:
    """The operands `idx` of laser instruction `ins` as an instruction of their own, at `at`.

    The circuit ops it is stamped with (`meta.op`, `meta.source_op`) are no list per operand, so
    each stays on the parts that hold an ion of its qubits (`op_ions`, from the certificate's qubit
    map: an ion keeps its qubit through every move and swap), as R10's order check reads them; an
    op on none of the instruction's ions, or unknown to the certificate, stays on every part."""
    d = ins.to_json()
    d["id"] = new_id
    n = len(ops)
    if ins.type == "gate" and ins.pairs:
        d["pairs"] = [list(ops[k]) for k in idx]
    elif ins.type == "gate" and len(ops) == 1 and len(ops[0]) == 2:
        d["ions"] = list(ops[0])
    else:
        d["ions"] = [ops[k][0] for k in idx]
    if ins.params and len(ins.params) == n:
        d["params"] = [list(ins.params[k]) for k in idx]
    if ins.sites:
        d["sites"] = sorted({pos[i] for k in idx for i in ops[k] if i in pos})
    meta = dict(ins.meta or {})
    if len(idx) < n:
        mine, every = {i for k in idx for i in ops[k]}, {i for op in ops for i in op}
        for key in ("op", "source_op"):
            v = meta.get(key)
            if isinstance(v, list) and op_ions:
                meta[key] = [o for o in v if o not in op_ions or op_ions[o] & mine or not op_ions[o] & every]
        meta["position_part"] = True
    d["meta"] = meta
    d["at"] = list(at)
    return Instruction.from_json(d)


def explicit(prog: TSIR, cert: dict | None, arch, *, model=None) -> tuple[TSIR, dict | None, dict]:
    """`prog` with its chain order made explicit (module doc), and `cert` to match."""
    if model is None:
        from ..cost.models import corrected_model
        model = corrected_model("helios")
    routes = _routes(prog, arch, model)
    chains = Chains(arch.device)
    # fresh ids past every id the programme holds, whatever its id_seq says (a hand-built one says 0)
    out = TSIR(name=prog.name, arch_spec=prog.arch_spec, meta=copy.deepcopy(prog.meta),
               metrics=copy.deepcopy(prog.metrics),
               id_seq=max(prog.id_seq, 1 + max((i.id for i in prog.instructions), default=-1)))
    report = {"swaps": 0, "swapped": 0, "splits": 0, "unswappable": 0}
    part_of: dict[int, list[tuple[int, set]]] = {}     # split instruction id -> its parts' ids and ions
    # circuit op -> the ions that hold its qubits (the certificate's qubit map)
    qmap = (cert or {}).get("map") or {}
    op_ions: dict[int, set] = {o["i"]: {qmap[str(q)] for q in o.get("qubits", ()) if str(q) in qmap}
                               for o in (cert or {}).get("circuit_ops", ()) if isinstance(o.get("i"), int)}
    pos: dict[str, str] = {}
    for ins in prog.instructions:
        if ins.type == "init":
            chains.start(ins.placement)
            pos.update(ins.placement)
            out.instructions.append(ins)
            continue
        if ins.type == "swap":
            chains.swap(ins.pairs, ins.at)
            out.instructions.append(ins)
            continue
        if ins.type == "simd":
            units = routes.get(ins.id, [])
            got: dict[str, tuple] = {}
            for u, moves in enumerate(units):
                need = chains.exits(moves)
                if need and u == 0:
                    for step in plan_rounds(need):
                        out.instructions.append(Instruction(
                            type="swap", id=out.next_id(), pairs=tuple((a, b) for a, b, _ in step),
                            at=(step[0][2], step[0][2] + 1), meta={"kind": "swap", "before": ins.id}))
                        report["swaps"] += 1
                        report["swapped"] += len(step)
                        chains.swap([(a, b) for a, b, _ in step])
                elif need:
                    report["unswappable"] += sum(len(v) for v in need.values())
                got.update(chains.move(moves)["at"])
                for ion, _src, dst, _f, _l in moves:
                    pos[ion] = dst
            if ins.participants and len(units) == 1:
                ins = Instruction.from_json({**ins.to_json(), "participants": [
                    Participant(p.ion, p.src, p.dst, p.via, got.get(p.ion)).to_json() for p in ins.participants]})
            out.instructions.append(ins)
            continue
        ops = laser_operands(ins)
        if not ops:
            out.instructions.append(ins)
            continue
        by: dict = {}
        for k, o in enumerate(ops):
            by.setdefault(chains.pattern(o), []).append(k)
        if len(by) == 1:
            pat = next(iter(by))
            out.instructions.append(_part(ins, list(range(len(ops))), ins.id, ops, pat[1], pos)
                                    if pat is not None else ins)
            continue
        parts = []
        for g, (pat, idx) in enumerate(by.items()):
            p = _part(ins, idx, ins.id if g == 0 else out.next_id(), ops, pat[1] if pat is not None else (), pos,
                      op_ions)
            if pat is None:
                p = Instruction.from_json({k: v for k, v in p.to_json().items() if k != "at"})
            parts.append((p.id, {i for k in idx for i in ops[k]}))
            out.instructions.append(p)
        part_of[ins.id] = parts
        report["splits"] += len(parts) - 1
    if cert is None or not part_of:
        return out, cert, report
    c = copy.deepcopy(cert)
    for g in c.get("gates", []):
        parts = part_of.get(g.get("instr"))
        if parts:
            # the witness is an op's last pulse: of the parts, the last that pulses any of its ions
            ions = set(g.get("ions") or ())
            k = max((j for j, (_, have) in enumerate(parts) if ions & have), default=len(parts) - 1)
            g["instr"] = parts[k][0]
    claims = c.get("claims")
    if isinstance(claims, dict) and isinstance(claims.get("cycles"), int):
        claims["cycles"] += report["splits"]
    return out, c, report


def _operands(d: Mapping) -> Counter:
    """A laser instruction's operands with their angles, as a multiset."""
    ins = Instruction.from_json(dict(d))
    ops = laser_operands(ins)
    params = d.get("params") or []
    if len(params) != len(ops):
        params = [params] * len(ops) if ops else []
    return Counter((o, repr(p)) for o, p in zip(ops, params))


def _body(d: Mapping) -> dict:
    """An instruction as the pass must leave it, positions and operand lists aside."""
    out = {k: v for k, v in d.items() if k not in _RESTATED and k != "id"}
    meta = {k: v for k, v in (d.get("meta") or {}).items() if k not in _RESTATED_META}
    out.pop("meta", None)
    if meta:
        out["meta"] = meta
    if d.get("participants"):
        out["participants"] = [{k: v for k, v in p.items() if k != "at"} for p in d["participants"]]
    return out


def check(before: TSIR, after: TSIR, arch, *, model=None) -> tuple[bool, list[str]]:
    """The pass's independent check (module doc): True and no messages when `after` keeps
    `before`'s meaning and the chain-order rules hold on it."""
    msgs: list[str] = []
    if (before.name, before.arch_spec, before.meta) != (after.name, after.arch_spec, after.meta):
        msgs.append("the programme's name, machine or meta changed")
    old = {i.id: i.to_json() for i in before.instructions}
    groups: list[tuple[int, list[dict]]] = []
    for i in after.instructions:
        d = i.to_json()
        if i.id in old:
            groups.append((i.id, [d]))
        elif i.type == "swap" and (i.meta or {}).get("kind") == "swap":
            continue
        elif (i.meta or {}).get("position_part") and groups:
            groups[-1][1].append(d)
        else:
            msgs.append(f"instruction {i.id} ({i.type}) is neither the programme's, a swap nor a part of one")
    if [g for g, _ in groups] != [i.id for i in before.instructions]:
        msgs.append("the programme's own instructions are not all there, in their order")
    for gid, parts in groups:
        was = old.get(gid)
        if was is None:
            continue
        if any(_body(p) != _body(was) for p in parts):
            msgs.append(f"instruction {gid} changed beyond its stated positions")
        elif sum((_operands(p) for p in parts), Counter()) != _operands(was):
            msgs.append(f"instruction {gid}'s operands or angles changed when it was split by position")
    if msgs:
        return False, msgs[:20]
    from ..ruleset import FAILS
    from ..ruleset import check as check_rules
    from ..ruleset import load
    from ..ruleset.programme import programme_execution
    if model is None:
        from ..cost.models import corrected_model
        model = corrected_model("helios")
    rs = load('ruleset "chain-order"\ntitle "the order inside a chain"\nabout "R0, R34 and R42"\n'
               'use R0\nuse R34\nuse R42\n')

    def fails(p):
        exe = programme_execution(p, arch, model, check_metrics=False)
        return {r.id: r for r in check_rules(rs, exe).results
                if r.verdict == FAILS and r.id in ("R0", "R34", "R42")}
    now, was = fails(after), fails(before)
    for rid, r in now.items():
        if rid in ("R34", "R42") or (rid == "R0" and r.count > getattr(was.get("R0"), "count", 0)):
            msgs.append(f"{rid} fails {r.count} time(s)" + (": " + "; ".join(r.examples[:2]) if r.examples else ""))
    return not msgs, msgs
