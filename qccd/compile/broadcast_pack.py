"""Broadcast packing: as few laser steps as the rules allow, for any compiler's programme.

A compiler writes a layer's pulses op by op: a CNOT's five pulses (R on the control, the
entangling pulse, R on the control, R on the target, R on the control) come out as five slots, and
every op's k-th pulse goes in slot k.  Two pulses that are the same operation on different ions --
the control's R(-pi/2, 0) and the target's R(-pi/2, 0) -- then land in two instructions although
nothing stops them from running in one, and so do pulses that arrive one batch apart with nothing
moved between.  On Goal 3 that was 10 to 20 percent of every family's gate instructions (Ke,
2026-11-30: "Same operations on different ions at the same positions of the trapping sites should
happen at the same time").

This pass re-packs every RUN of laser instructions -- consecutive gates, readouts and resets with
no transport, cooling or shim layer between them, so no ion moves and every chain keeps its order
-- by list scheduling:

* a pulse waits for every earlier pulse on any of its ions, so every ion sees its pulses in the
  order the compiler wrote them (and every qubit its gates in the circuit's order: the gates are
  never reordered);
* one instruction holds one kind of operation (one gate; a readout; a reset), on disjoint ions,
  at ONE chain position (R34: the position pattern the rules read, `qccd.verify.chains`), and,
  where the rule set asks for it (`same_angle`, WISE's W10), at one angle;
* a frame change (VZ) is no pulse and addresses no position; an identity (`I`, WISE's shim layer)
  is a layer of its own and ends a run;
* an instruction never mixes two ops so that it touches an ion of one op that op does not pulse
  there (the certificate's order check reads each instruction's ions against its ops' qubits).

A run is replaced only when the packing is strictly shorter; otherwise it is left exactly as
written.  The certificate follows: every gate witness inside a re-packed run names the
instruction that now holds the op's last pulse there, and `claims.cycles` the new length.  The
cycle clock (`t`) is left alone: inside a run nothing moves, so every witness still finds its
ions where the certificate's replay puts them.

    pack(prog, cert, arch, *, same_angle=False, model=None) -> (prog, cert, saved)

Run it on the certified programme, before cooling.
"""

from __future__ import annotations

import copy
from typing import Mapping, Sequence

from ..ir.tsir import TSIR, Instruction

__all__ = ["pack", "patterns_of"]

#: operations a laser plays (R34's `laser`); a frame change is packed but addresses no position
_LASER_TYPES = ("gate", "measure", "reset")


def patterns_of(prog: TSIR, arch, model=None) -> dict[int, list]:
    """instruction id -> `(position pattern, site)` of each of its operands, in operand order, as
    the rules read them (`qccd.ruleset.programme`: R34's `pattern`, R12's `site`)."""
    from ..cost.models import corrected_model
    from ..ruleset.programme import programme_execution
    exe = programme_execution(prog, arch, model or corrected_model("helios"), check_metrics=False)
    by_step: dict[int, list] = {}
    for o in exe.ops:
        if o.step is not None and o.kind in ("gate1", "gate2", "measure", "reset"):
            by_step.setdefault(o.step, []).append((o.facts.get("pattern"),
                                                   str(o.site) if o.site is not None else None))
    out: dict[int, list] = {}
    for k, st in enumerate(exe.steps):
        if k in by_step:
            out[int(st["instr"])] = by_step[k]
    return out


def _operands(ins: Instruction) -> list[tuple[str, ...]]:
    if ins.type == "gate":
        if ins.pairs:
            return [tuple(p) for p in ins.pairs]
        if ins.arity == 1 or len(ins.ions) != 2:
            return [(i,) for i in ins.ions]
        return [tuple(ins.ions)]
    return [(i,) for i in ins.ions]


def _is_member(ins: Instruction) -> bool:
    """Can `ins` be part of a run?  Gates (but not the shim layer `I`), readouts, resets."""
    if ins.type == "gate":
        return ins.gate not in (None, "I") and not ins.participants
    return ins.type in ("measure", "reset")


class _Pulse:
    __slots__ = ("k", "src", "ions", "key", "params", "op", "site")

    def __init__(self, k, src, ions, key, params, op, site):
        self.k, self.src, self.ions, self.key = k, src, ions, key
        self.params, self.op, self.site = params, op, site


def _schedule(pulses: Sequence[_Pulse], op_ions: Mapping[int, frozenset], critical: bool) -> list[list[int]]:
    """Groups of pulse indices, in the order they run."""
    n = len(pulses)
    preds: list[set] = [set() for _ in range(n)]
    last: dict[str, int] = {}                  # ion -> its latest pulse
    last_op: dict[str, int] = {}               # ion -> the latest op on it
    of_op: dict[int, list[int]] = {}           # op -> its pulses so far
    for k, p in enumerate(pulses):
        for i in p.ions:
            if i in last:
                preds[k].add(last[i])
        # an op starts -- on ANY of its ions -- only after every earlier op on any of its qubits has
        # ENDED (R25, and the order check, which reads an op's witness as touching all its ions)
        for i in op_ions.get(p.op) or p.ions:
            prev = last_op.get(i)
            if prev is not None and prev != p.op:
                preds[k].update(of_op.get(prev, ()))
        for i in p.ions:
            last[i] = k
            last_op[i] = p.op
        of_op.setdefault(p.op, []).append(k)
    succ: list[list[int]] = [[] for _ in range(n)]
    for k in range(n):
        for j in preds[k]:
            succ[j].append(k)
    height = [0] * n
    for k in range(n - 1, -1, -1):
        height[k] = 1 + max((height[j] for j in succ[k]), default=0)
    done: set[int] = set()
    out: list[list[int]] = []
    while len(done) < n:
        ready: dict[tuple, list[int]] = {}
        for k in range(n):
            if k not in done and preds[k] <= done:
                ready.setdefault(pulses[k].key, []).append(k)
        if critical:
            key = max(ready, key=lambda q: (max(height[k] for k in ready[q]), len(ready[q]), -min(ready[q])))
        else:
            key = max(ready, key=lambda q: (len(ready[q]), -min(ready[q])))
        group: list[int] = []
        used: set[str] = set()
        sites: set = set()
        for k in ready[key]:
            p = pulses[k]
            if used & set(p.ions):
                continue
            # R12: a trap's laser serves one gate at a time
            if p.site is not None and p.site in sites:
                continue
            # the order check: no op in the instruction may have an ion there it does not pulse
            clash = False
            for j in group:
                q = pulses[j]
                if q.op != p.op and ((set(p.ions) & op_ions.get(q.op, frozenset()))
                                     or (set(q.ions) & op_ions.get(p.op, frozenset()))):
                    clash = True
                    break
            if clash:
                continue
            group.append(k)
            used |= set(p.ions)
            if p.site is not None:
                sites.add(p.site)
        done |= set(group)
        out.append(group)
    return out


def pack(prog: TSIR, cert: dict, arch, *, same_angle: bool = False, model=None,
         patterns: Mapping[int, list] | None = None) -> tuple[TSIR, dict, int]:
    """`prog` with every run of laser instructions packed into as few as the rules allow, and
    `cert` to match.  Returns (programme, certificate, instructions saved).  `same_angle` keeps one
    angle an instruction (WISE's W10).  `patterns` (instruction id -> operand patterns,
    `patterns_of`) saves a replay when the caller has one."""
    pats = patterns if patterns is not None else patterns_of(prog, arch, model)
    qmap = {int(q): str(i) for q, i in (cert.get("map") or {}).items()}
    op_ions = {int(o["i"]): frozenset(qmap.get(q, f"?{q}") for q in o.get("qubits", ()))
               for o in cert.get("circuit_ops", [])}
    ins_list = list(prog.instructions)
    new: list[Instruction] = []
    witness_map: dict[int, dict[int, int]] = {}      # old instr id -> {op -> new instr id}
    saved = 0
    seq = [max(prog.id_seq, max((i.id for i in ins_list), default=-1) + 1)]

    def fresh() -> int:
        # an id is an identity, never re-targeted (`TSIR.id_seq`): a packed instruction keeps the
        # id of one instruction whose pulses it holds, and one that holds none new gets a new id
        seq[0] += 1
        return seq[0] - 1
    k = 0
    while k < len(ins_list):
        if not _is_member(ins_list[k]):
            new.append(ins_list[k])
            k += 1
            continue
        j = k
        while j < len(ins_list) and _is_member(ins_list[j]):
            j += 1
        run = ins_list[k:j]
        got = _pack_run(run, pats, op_ions, same_angle, fresh)
        if got is None:
            new.extend(run)
        else:
            built, wmap = got
            new.extend(built)
            witness_map.update(wmap)
            saved += len(run) - len(built)
        k = j
    if not saved:
        return prog, cert, 0
    out = TSIR(name=prog.name, arch_spec=prog.arch_spec, meta=copy.deepcopy(prog.meta))
    out.instructions = new
    out.id_seq = seq[0]
    c = copy.deepcopy(cert)
    for g in c.get("gates", []):
        m = witness_map.get(g.get("instr"))
        if m is not None and int(g["dag"]) in m:
            g["instr"] = m[int(g["dag"])]
    claims = c.get("claims")
    if isinstance(claims, dict) and isinstance(claims.get("cycles"), int):
        claims["cycles"] = len(new)
    return out, c, saved


def _pack_run(run: Sequence[Instruction], pats: Mapping[int, list], op_ions: Mapping[int, frozenset],
              same_angle: bool, fresh):
    """The run re-packed, and its witness map; None to leave it as written."""
    if len(run) < 2:
        return None
    pulses: list[_Pulse] = []
    for ins in run:
        ops = _operands(ins)
        labels = [int(x) for x in ((ins.meta or {}).get("op") or [])]
        pat = pats.get(ins.id)
        if ins.type == "gate" and ins.gate != "VZ" and (pat is None or len(pat) != len(ops)):
            return None                      # no reading of its positions: leave the run alone
        params = list(ins.params or ())
        for n, o in enumerate(ops):
            mine = [x for x in labels if set(o) <= op_ions.get(x, frozenset())]
            if len(mine) != 1:
                return None                  # which op a pulse serves is not plain: leave it
            par = tuple(float(v) for v in params[n]) if n < len(params) else ()
            pn, site = pat[n] if pat is not None and n < len(pat) else (None, None)
            if ins.type == "gate" and ins.gate == "VZ":
                key = ("gate", "VZ")
            elif ins.type == "gate":
                key = ("gate", ins.gate, ins.arity if ins.arity is not None else len(o),
                       _freeze(pn)) + ((tuple(round(v, 12) for v in par),) if same_angle else ())
            else:
                key = (ins.type, _freeze(pn))
                site = None                  # R12 is about gates; a readout is R34's alone
            pulses.append(_Pulse(len(pulses), ins, o, key, par, mine[0], site))
    best = None
    for critical in (True, False):
        groups = _schedule(pulses, op_ions, critical)
        if best is None or len(groups) < len(best):
            best = groups
    if len(best) >= len(run):
        return None
    ids: list[int] = []
    taken: set[int] = set()
    for group in best:
        own = sorted({pulses[x].src.id for x in group} - taken)
        nid = own[0] if own else fresh()
        taken.add(nid)
        ids.append(nid)
    built: list[Instruction] = []
    where: dict[int, int] = {}                # pulse index -> new instruction id
    for g, group in enumerate(best):
        ps = [pulses[x] for x in group]
        first = ps[0].src
        d = first.to_json()
        d["id"] = ids[g]
        if first.type == "gate":
            if first.pairs or (first.arity != 1 and len(ps[0].ions) == 2):
                d["pairs"] = [list(p.ions) for p in ps]
                d.pop("ions", None)
            else:
                d["ions"] = [p.ions[0] for p in ps]
            if any(p.params for p in ps):
                d["params"] = [list(p.params) for p in ps]
        else:
            d["ions"] = [p.ions[0] for p in ps]
        sites = sorted({s for p in ps for s in (p.src.sites or ())})
        if sites:
            d["sites"] = sites
        meta = dict(first.meta or {})
        meta["op"] = sorted({p.op for p in ps})
        if len({p.src.id for p in ps}) > 1:
            meta["packed"] = True
        d["meta"] = meta
        built.append(Instruction.from_json(d))
        for x in group:
            where[x] = ids[g]
    # each op's last pulse in the run: what its witness names when the old witness is in the run
    last_of: dict[int, int] = {}
    order = {iid: n for n, iid in enumerate(ids)}
    for x, p in enumerate(pulses):
        w = where[x]
        if p.op not in last_of or order[w] > order[last_of[p.op]]:
            last_of[p.op] = w
    wmap: dict[int, dict[int, int]] = {}
    for ins in run:
        wmap[ins.id] = {op: last_of[op] for op in {p.op for p in pulses if p.src is ins}}
    return built, wmap


def _freeze(x):
    if isinstance(x, list):
        return tuple(_freeze(v) for v in x)
    return x
