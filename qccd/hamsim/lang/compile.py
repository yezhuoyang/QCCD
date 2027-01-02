"""The two lowerings between the layers a person writes.

    Hamiltonian (.ham)  --lower-->  logical circuit (.lq)  --gates-->  gates (OpenQASM)

`lower` compiles a Hamiltonian's product formula into the instructions of a code, for a design:
the code's protocol file and where each spin starts (the head of a logical circuit: its `use`,
`block`, `spin` and `place` lines).  For every layer of the formula it finds, for each pair of
blocks, the one cyclic shift that brings the two ends of every bond face to face, changes basis
on whole blocks, and writes  cx; rz; cx  (no error correction: each of these instructions ends
with its own round, by its protocol).  When the code cannot do a layer it says which
instruction is missing and why, at the Hamiltonian's line: a block's instructions act on every
logical qubit, so a layer that needs to turn only some of them is refused (addressability).
What it writes is then verified against the Hamiltonian by `logical.verify`, so a wrong
lowering is an error, not an output.

`gates` expands each logical instruction through its protocol into physical operations and
`qasm` writes them as OpenQASM 2: one wire per ion, a `shift` as a relabelling of which ion
stands where (it is transport, not a gate), a small Z-product rotation as the gate `zrot`.
"""
from __future__ import annotations

from dataclasses import dataclass

from . import ham as hamlang, logical
from .lex import LangError, show
from .qec import Op, QecProgram

__all__ = ["CompileError", "lower", "head_of", "gates", "qasm", "Lowered"]


class CompileError(LangError):
    """The Hamiltonian cannot be lowered to this code's instructions; `line` is the
    Hamiltonian's line."""


def _roles(qecp: QecProgram) -> dict[str, str]:
    """Which protocol plays each part: cx, h, s, sdg, rz, shift."""
    out = {}
    for name, spec in qecp.instructions().items():
        if spec["kind"] == "transversal" and spec["gate"] in ("cx", "h", "s", "sdg"):
            out.setdefault(spec["gate"], name)
        elif spec["kind"] == "star":
            out.setdefault("rz", name)
        elif spec["kind"] == "automorphism" and len(spec["params"]) == 2:
            out.setdefault("shift", name)
    return out


def head_of(text: str) -> str:
    """The design of a logical circuit: everything before its `repeat` -- the protocol file, the
    blocks, where each spin starts.  `lower` writes the rest."""
    out = []
    for ln in text.split("\n"):
        if ln.strip().startswith("repeat") and ln.strip()[6:7] in (" ", "{", ""):
            break
        out.append(ln)
    return "\n".join(out).rstrip() + "\n"


def lower(h: hamlang.HamProgram, qecp: QecProgram, head: str, merge: bool = False) -> str:
    """The logical circuit of `h`'s product formula on the design `head`; verified.

    `merge` writes a second-order formula merged (`logical.formula(h, True)`): a layer that follows
    itself, within a step or from one step to the next, is played once at the whole angle, and the
    circuit is `first { }`, `repeat N - 1 { }`, `last { }`."""
    pre = logical.parse(head, qecp.instructions())
    if pre.spins is None or not pre.places:
        raise CompileError(1, 1, "the design does not say where the spins start: spin s[copies][sites]; place ...")
    roles = _roles(qecp)
    k = qecp.code.k
    copies = pre.spins[1]
    if pre.spins[2] != h.n:
        raise CompileError(h.lines.get("lattice", 1), 1, f"the design places {pre.spins[2]} spins; the Hamiltonian has {h.n}")
    where = {(c, s): (inst, r) for c, s, inst, r, _ in pre.places}
    held: dict[str, set] = {}
    for (c, s), (inst, r) in where.items():
        held.setdefault(inst, set()).add(r)
    missing = [(c, s) for c in range(copies) for s in range(h.n) if (c, s) not in where]
    if missing:
        raise CompileError(1, 1, f"spin [{missing[0][0]}][{missing[0][1]}] is not placed on any logical qubit")
    arrays = pre.blocks
    insts = pre.instances()
    rank = {b: k for k, b in enumerate(insts)}
    dt = h.evolve["dt"] if h.evolve else 1.0
    hl = h.layers()
    try:
        parts = logical.formula(h, merge)
    except ValueError as e:
        raise CompileError(h.lines.get("H", 1), 1, str(e))
    period = qecp.code.l

    def need(role: str, line: int, why: str) -> str:
        if role not in roles:
            raise CompileError(line, 1, f"this code has no `{role}` instruction, which {why}")
        return roles[role]

    def shift_for(pairs: list[tuple[int, int]], line: int, X: str, Y: str) -> int:
        nm = need("shift", line, "a layer between two blocks needs to line their logical qubits up") if any(a != b for a, b in pairs) else None
        for d in range(period):
            act = qecp.action(nm, (d, 0)) if nm else {r: r for r in range(k)}
            if all(act[a] == b for a, b in pairs):
                return d
        raise CompileError(line, 1, f"no cyclic shift of {X} lines it up with {Y} for this layer: the bonds join "
                                    + ", ".join(f"{X}[{a}]-{Y}[{b}]" for a, b in pairs[:4]))

    def stmt(name: str, nums: tuple, rows: list[tuple[str, ...]]) -> str:
        """One instruction on several block tuples, as compactly as the language allows."""
        head_ = name + (f"({', '.join(show(v) for v in nums)})" if nums else "")
        # rows that are a whole array (or whole arrays paired up) are written as the array
        groups: dict[tuple, list] = {}
        for row in rows:
            groups.setdefault(tuple(b.split("[")[0] for b in row), []).append(row)
        parts = []
        for bases, rs in groups.items():
            n = arrays[bases[0]]
            whole = n is not None and all(arrays[b] == n for b in bases) and \
                sorted(rs) == sorted(tuple(f"{b}[{x}]" for b in bases) for x in range(n))
            parts += [f"{head_} {', '.join(bases)};"] if whole else [f"{head_} {', '.join(row)};" for row in rs]
        return "  ".join(parts)

    PRE = {"X": ["h"], "Y": ["sdg", "h"], "Z": []}
    POST = {"X": ["h"], "Y": ["h", "s"], "Z": []}
    out: list[str] = []
    aligned: dict[str, int] = {}

    def realign(want: dict[str, int], line: int):
        change = [b for b in insts if aligned.get(b, 0) != want.get(b, 0)]
        back = [(b, (period - aligned[b]) % period) for b in change if aligned.get(b, 0)]
        fwd = [(b, want[b]) for b in change if want.get(b, 0)]
        nm = roles.get("shift")
        for group in (back, fwd):
            by_d: dict[int, list] = {}
            for b, d in group:
                by_d.setdefault(d, []).append((b,))
            for d, rows in by_d.items():
                out.append("    " + stmt(nm, (d, 0), rows))
        aligned.clear()
        aligned.update({b: d for b, d in want.items() if d})

    done: dict[str, list[str]] = {}                 # a part of the circuit -> its lines
    line0 = hl[0].terms and h.terms[hl[0].terms[0]].line or 1
    now = None
    for part, L, w in [(part, L, w) for part, seq in parts.items() for L, w in seq]:
        if part != now:
            if now is not None:
                realign({}, line0)                  # every part ends with its blocks back in place
                done[now] = out[:]
                out.clear()
            now = part
        terms = [h.terms[t] for t in L.terms]
        line = terms[0].line
        need("rz", line, "every term of a Hamiltonian needs")
        if len(L.letters) >= 2:
            # A term on w spins, each in a block of its own: the blocks in the order the design declares
            # them.  The last is the one that is rotated; every other one is shifted until its logical
            # qubits face the last one's, and gives it its parity through one transversal cx.
            need("cx", line, "a term on two or more spins needs")
            tuples: dict[tuple[str, ...], list] = {}
            for t in terms:
                for c in range(copies):
                    at = [(*where[(c, u)], pu) for u, pu in t.paulis]
                    if len({b for b, _, _ in at}) < len(at):
                        b2 = next(b for b, _, _ in at if sum(1 for x, _, _ in at if x == b) > 1)
                        two = [u for u, _ in t.paulis if where[(c, u)][0] == b2][:2]
                        raise CompileError(t.line, 1, f"spins {two[0]} and {two[1]} are both in block {b2}: a transversal cx joins "
                                                      "two blocks, so the spins of a term must be placed in different blocks")
                    at.sort(key=lambda e: rank[e[0]])
                    tuples.setdefault(tuple(b for b, _, _ in at), []).append(
                        (tuple(r for _, r, _ in at), t.coef, tuple(pl for _, _, pl in at)))
            used: dict[str, tuple] = {}
            want: dict[str, int] = {}
            plan = []
            for blocks_, ents in tuples.items():
                for b in blocks_:
                    if b in used:
                        other = next(x for x in used[b] if x != b)
                        mine = next(x for x in blocks_ if x != b)
                        raise CompileError(line, 1, f"block {b} meets two partners ({other} and {mine}) in one layer; group the "
                                                    "Hamiltonian's terms so that each block meets one")
                    used[b] = blocks_
                Y = blocks_[-1]
                if len({e[1] for e in ents}) > 1 or len({e[2] for e in ents}) > 1:
                    raise CompileError(line, 1, f"the terms between {' and '.join(blocks_)} have different couplings; `rz` turns "
                                                f"every logical qubit of a block by one angle")
                if any({e[0][i] for e in ents} != held.get(b, set()) for i, b in enumerate(blocks_)):
                    raise CompileError(line, 1, f"this layer has a term for only some spins of {' or '.join(blocks_)}; `cx` and `rz` "
                                                "act on every logical qubit of a block, so the others would be turned too")
                for i, X in enumerate(blocks_[:-1]):
                    d = shift_for(sorted({(e[0][i], e[0][-1]) for e in ents}), line, X, Y)
                    if d:
                        want[X] = d
                plan.append((blocks_, ents[0][1], ents[0][2]))
            sites = ", ".join("-".join(map(str, t.sites)) for t in terms[:3]) + (", ..." if len(terms) > 3 else "")
            out.append(f"    // group {L.group + 1}, {L.letters} on {'bonds' if len(L.letters) == 2 else 'sites'} {sites}"
                       + (f"  (x{w:g})" if w != 1 else ""))
            realign(want, line)
            pre_rows: dict[str, list] = {}
            post_rows: dict[str, list] = {}
            for blocks_, coef, letters in plan:
                for b, p in zip(blocks_, letters):
                    for g in PRE[p]:
                        pre_rows.setdefault(g, []).append((b,))
                    for g in POST[p]:
                        post_rows.setdefault(g, []).append((b,))
            for g in ("sdg", "h"):
                if g in pre_rows:
                    out.append("    " + stmt(need(g, line, f"a {L.letters} term needs to change basis"), (), pre_rows[g]))
            by_angle: dict[float, list] = {}
            for blocks_, coef, _ in plan:
                by_angle.setdefault(2 * coef * dt * w, []).append(blocks_[-1])
            gather = [stmt(roles["cx"], (), [(bl[i], bl[-1]) for bl, *_ in plan]) for i in range(len(L.letters) - 1)]
            for ln in gather:
                out.append("    " + ln)
            for th, rows in by_angle.items():
                out.append("    " + stmt(roles["rz"], (th,), [(Y,) for Y in rows]))
            for ln in reversed(gather):
                out.append("    " + ln)
            for g in ("h", "s"):
                if g in post_rows:
                    out.append("    " + stmt(need(g, line, f"a {L.letters} term needs to change basis"), (), post_rows[g]))
        else:
            p = L.letters
            by: dict[str, set] = {}
            coef: dict[str, set] = {}
            for t in terms:
                for c in range(copies):
                    b, r = where[(c, t.sites[0])]
                    by.setdefault(b, set()).add(r)
                    coef.setdefault(b, set()).add(t.coef)
            for b in by:
                if by[b] != held[b] or len(coef[b]) > 1:
                    raise CompileError(line, 1, f"the {p} field is not the same on every spin of block {b}; `rz` turns every "
                                                "logical qubit of a block by one angle")
            out.append(f"    // {p} on {len(terms)} site(s)" + (f"  (x{w:g})" if w != 1 else ""))
            realign({}, line)
            rows = [(b,) for b in by]
            for g in PRE[p]:
                out.append("    " + stmt(need(g, line, f"a {p} term needs to change basis"), (), rows))
            by_angle = {}
            for b in by:
                by_angle.setdefault(2 * next(iter(coef[b])) * dt * w, []).append((b,))
            for th, rs in by_angle.items():
                out.append("    " + stmt(roles["rz"], (th,), rs))
            for g in POST[p]:
                out.append("    " + stmt(need(g, line, f"a {p} term needs to change basis"), (), rows))
    realign({}, line0)
    done[now] = out[:]
    steps = h.steps or 1
    block = lambda word, part: f"{word} {{\n" + "\n".join(done.get(part, [])) + "\n}\n"
    if merge:
        text = head.rstrip() + "\n\n" + block("first", "first") + "\n" + block(f"repeat {steps - 1}", "body") + "\n" + block("last", "last")
    else:
        text = head.rstrip() + "\n\n" + block(f"repeat {steps}", "body")
    prog = logical.parse(text, qecp.instructions())
    rep = logical.verify(prog, qecp, h)
    if not rep.ok:
        f = next(f for f in rep.findings if not f.ok)
        raise CompileError(h.lines.get("H", 1), 1, f"the lowering does not verify ({f.claim}): {f.how}")
    return text


# --------------------------------------------------------------------------- to gates

@dataclass
class Lowered:
    """One logical instruction, as the physical operations its protocol gives."""
    instr: logical.Instr
    ops: list[Op]

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for o in self.ops:
            out[o.kind] = out.get(o.kind, 0) + 1
        return out


def gates(prog: logical.LogicalProgram, qecp: QecProgram) -> list[Lowered]:
    """Every instruction of one step, expanded through its protocol (each distinct instruction
    is expanded once).  Of a merged circuit this is the repeated part; `prog.part("first")` and
    `prog.part("last")` are the circuits of the other two."""
    cache: dict = {}
    out = []
    for i in prog.body:
        key = (i.name, i.numbers, i.blocks)
        if key not in cache:
            cache[key] = qecp.expand(i.name, list(i.blocks), list(i.numbers))
        out.append(Lowered(i, cache[key]))
    return out


@dataclass
class StepCircuit:
    """One step of a logical circuit as the circuit a machine's compiler is given: one statement
    a line, in the gates it reads (cx, the one-qubit Cliffords, rz(angle), reset, measure)."""
    qasm: str
    registers: list[tuple[str, int]]        # in the order declared: a machine numbers its qubits this way
    ops: list[tuple[str, tuple[int, ...], float | None]]    # (gate, qubits, angle), a statement each
    owner: list[tuple[int, tuple[int, ...]]]                # per op: (instruction of the body, its protocol lines)
    wires: dict[str, dict]                                  # register -> {size, data, moved, of}
    helpers: dict[int, tuple[int, ...]]     # an ancilla a small rotation goes through -> the qubits it rotates, in order
    tops: list[int]                         # per op: the top-level statement of its instruction's protocol (`Op.top`)


@dataclass
class QecLevel:
    """One step of a logical circuit as operations on the code, a line each (`qec_level`)."""
    rows: list[tuple[int, int, object]]     # (instruction of the body, depth, Step | "{" | "}"); -1: the repeat's own lines
    at: dict[tuple[int, int], int]          # (instruction of the body, top-level statement of its protocol) -> line, from 1

    def of(self, k: int) -> list[int]:
        """The lines of instruction `k` of the body."""
        return [n + 1 for n, r in enumerate(self.rows) if r[0] == k]


def qec_level(prog: logical.LogicalProgram, qecp: QecProgram) -> QecLevel:
    """THE LOGICAL CIRCUIT, LOWERED TO THE CODE.  A logical circuit names instructions; this is
    what each of them is on the code, in order and in full: the transversal gate, the movement
    that is an automorphism, the steps of a small rotation, and the round of error correction
    that ends every one of them, which a logical circuit never writes.  Each line is one
    operation on whole blocks (`QecProgram.outline`); a protocol that is not one piece holds its
    steps between braces.  Every physical operation of the step belongs to exactly one line
    (`at`), so a machine that runs the step is always on one line of this program."""
    cache: dict = {}
    rows: list = []
    at: dict = {}
    d = 0
    if prog.repeat is not None:
        rows.append((-1, 0, "{"))
        d = 1
    for k, i in enumerate(prog.body):
        key = (i.name, i.numbers, i.blocks)
        if key not in cache:
            cache[key] = qecp.outline(i.name, list(i.blocks), list(i.numbers))
        for s in cache[key]:
            rows.append((k, d, s))
            for t in s.tops:
                at[(k, t)] = len(rows)
            for b in s.body:
                rows.append((k, d + 1, b))
                for t in b.tops:
                    at[(k, t)] = len(rows)
            if s.body:
                rows.append((k, d, "}"))
    if prog.repeat is not None:
        rows.append((-1, 0, "}"))
    return QecLevel(rows, at)


def step_wires(lowered: list[Lowered], qecp: QecProgram) -> dict[str, dict]:
    """The registers one step needs, in the order the step first uses them: a block's data
    (`data`), whether a shift moves it (`moved`), and the register it belongs to (`of`: a block's
    ancillas belong to the block, a protocol's own block to the block the protocol acts on)."""
    n = qecp.code.n
    out: dict[str, dict] = {}
    name = lambda b: b.replace("[", "_").replace("]", "")
    for L in lowered:
        tops = {name(b) for b in L.instr.blocks}
        for o in L.ops:
            for q in o.qubits:
                r, i = _wire(q)
                w = out.setdefault(r, {"size": n if q[0] == "d" else 0, "data": q[0] == "d", "moved": False, "of": None})
                w["size"] = max(w["size"], i + 1)
                if q[0] == "a":
                    w["of"] = name(q[1])
                elif r not in tops and w["of"] is None:
                    w["of"] = next((t for t in sorted(tops, key=len, reverse=True) if r.startswith(t + "_")), None)
            if o.kind == "move":
                out[_wire(o.qubits[0])[0]]["moved"] = True
    return out


def step_circuit(lowered: list[Lowered], qecp: QecProgram, order: list[str] | None = None,
                 title: str = "") -> StepCircuit:
    """One step, for a machine.  It is `qasm`'s circuit with two changes a compiler needs.  An
    X-basis preparation or readout is the Z-basis one and a Hadamard.  And a small Z-product
    rotation is written through a helper, one of the block's own ancillas, so that no two qubits
    of one block ever gate each other (on a machine whose blocks move as a whole they never
    meet): the helper is reset, each qubit of the product is a cx onto it, it is turned by the
    angle (rz) and read in the X basis.  Reading 1 is a Z on every qubit of the product, which is
    kept in the Pauli frame and is no gate.  A product's helper is the same ancilla every time
    (`helpers`).

    `order` is the order the registers are declared in (a machine may tell its qubits' roles by
    their numbers); every statement is one line, under a comment that names the logical
    instruction it belongs to."""
    wires = step_wires(lowered, qecp)
    n = qecp.code.n
    order = list(order) if order is not None else list(wires)
    if sorted(order) != sorted(wires):
        raise ValueError(f"the order names {sorted(order)}, the step uses {sorted(wires)}")
    base, tot = {}, 0
    for r in order:
        base[r] = tot
        tot += wires[r]["size"]
    # the helper of each small rotation: the block's ancillas in the order declared, one a product
    spare: dict[str, list[tuple[str, int]]] = {}
    help_of: dict[tuple, tuple[str, int]] = {}
    for L in lowered:
        for o in L.ops:
            if o.kind != "zrot" or tuple(o.qubits) in help_of:
                continue
            reg = _wire(o.qubits[0])[0]
            if reg not in spare:
                spare[reg] = [(r, i) for r in order if wires[r]["of"] == reg and not wires[r]["data"]
                              for i in range(wires[r]["size"])]
            if not spare[reg]:
                raise ValueError(f"the small rotations of {reg} need more helpers than the block has ancillas in this step")
            help_of[tuple(o.qubits)] = spare[reg].pop(0)
    measured = [r for r in order if any(o.kind in ("measure", "measure_x") and _wire(o.qubits[0])[0] == r
                                        for L in lowered for o in L.ops) or any(h[0] == r for h in help_of.values())]
    lines = ([f"// {title}"] if title else []) + ["OPENQASM 2.0;", 'include "qelib1.inc";']
    lines += [f"qreg {r}[{wires[r]['size']}];" for r in order] + [f"creg c_{r}[{wires[r]['size']}];" for r in measured]
    ops: list = []
    owner: list = []
    tops: list = []
    helpers: dict[int, tuple[int, ...]] = {}
    at: dict[str, list[int]] = {}                 # block register -> which ion stands at each place

    def w(q) -> tuple[str, int]:
        r, i = _wire(q)
        if q[0] == "d" and r in at:
            i = at[r][i]
        return f"{r}[{i}]", base[r] + i

    for k, L in enumerate(lowered):
        i = L.instr
        lines.append(f"// {k}: {i.name}" + (f"({', '.join(show(v) for v in i.numbers)})" if i.numbers else "")
                     + " " + ", ".join(i.blocks))
        moves = [o for o in L.ops if o.kind == "move"]
        if moves:
            reg = _wire(moves[0].qubits[0])[0]
            old = at.get(reg, list(range(n)))
            new = list(old)
            for o in moves:
                new[o.qubits[1][2]] = old[o.qubits[0][2]]
            at[reg] = new
            lines.append(f"// transport: the {len(moves)} ions of {reg} move, no gate")

        def put(gate: str, qs: list, o: Op, angle: float | None = None, tail: str = ""):
            head = gate if angle is None else f"{gate}({angle!r})"
            lines.append(f"{head} {', '.join(t for t, _ in qs)}{tail};")
            ops.append((gate, tuple(x for _, x in qs), angle))
            owner.append((k, tuple(ln for _, ln in o.stack) + (o.line,)))
            tops.append(o.top)

        for o in L.ops:
            if o.kind in ("move", "postselect", "retry"):
                continue                          # transport, and two classical decisions: no gate
            qs = [w(q) for q in o.qubits]
            if o.kind in ("cx", "h", "s", "sdg", "x", "z"):
                put(o.kind, qs, o)
            elif o.kind == "zrot":
                hr, hi = help_of[tuple(o.qubits)]
                hq = [(f"{hr}[{hi}]", base[hr] + hi)]
                helpers[hq[0][1]] = tuple(x for _, x in qs)
                put("reset", hq, o)
                for a in qs:
                    put("cx", [a, hq[0]], o)
                put("rz", hq, o, float(o.arg))
                put("h", hq, o)
                put("measure", hq, o, tail=f" -> c_{hr}[{hi}]")
            elif o.kind in ("reset", "reset_x"):
                put("reset", qs, o)
                if o.kind == "reset_x":
                    put("h", qs, o)
            elif o.kind in ("measure", "measure_x"):
                if o.kind == "measure_x":
                    put("h", qs, o)
                r, idx = _wire(o.qubits[0])
                put("measure", qs, o, tail=f" -> c_{r}[{idx}]")
            else:
                raise ValueError(o.kind)
    return StepCircuit("\n".join(lines) + "\n", [(r, wires[r]["size"]) for r in order], ops, owner, wires, helpers, tops)


def _wire(q: tuple) -> tuple[str, int]:
    """(register, index) of a physical qubit: a block's data, or an ancilla register of it."""
    name = lambda b: b.replace("[", "_").replace("]", "")
    if q[0] == "d":
        return name(q[1]), q[2]
    return f"{name(q[1])}_{q[2]}", q[3]


def qasm(lowered: list[Lowered], qecp: QecProgram, title: str = "") -> tuple[str, list[int]]:
    """The operations as OpenQASM 2, and for each line the index into `lowered` it belongs to
    (-1 for the header).  A wire is an ion: after a `shift`, a block's qubit q is whichever ion
    was moved there."""
    n = qecp.code.n
    regs: dict[str, int] = {}
    cregs: dict[str, int] = {}
    for L in lowered:
        for o in L.ops:
            for q in o.qubits:
                r, i = _wire(q)
                regs[r] = max(regs.get(r, n if q[0] == "d" else 0), i + 1)
            if o.kind in ("measure", "measure_x"):
                r, _ = _wire(o.qubits[0])
                cregs["c_" + r] = regs[r]
    head = ["OPENQASM 2.0;", 'include "qelib1.inc";']
    if title:
        head.insert(0, f"// {title}")
    head += ["gate zrot2(phi) a, b { cx a, b; rz(phi) b; cx a, b; }",
             "gate zrot3(phi) a, b, c { cx a, c; cx b, c; rz(phi) c; cx b, c; cx a, c; }"]
    head += [f"qreg {r}[{regs[r]}];" for r in regs] + [f"creg {r}[{cregs[r]}];" for r in cregs]
    lines, owner = list(head), [-1] * len(head)
    at: dict[str, list[int]] = {}                 # block register -> which ion stands at each place

    def w(q) -> str:
        r, i = _wire(q)
        if q[0] == "d" and r in at:
            i = at[r][i]
        return f"{r}[{i}]"

    for k, L in enumerate(lowered):
        i = L.instr
        lines.append(f"// {i.name}" + (f"({', '.join(show(v) for v in i.numbers)})" if i.numbers else "") + " " + ", ".join(i.blocks))
        owner.append(k)
        moves = [o for o in L.ops if o.kind == "move"]
        if moves:
            reg = _wire(moves[0].qubits[0])[0]
            old = at.get(reg, list(range(n)))
            new = list(old)
            for o in moves:
                new[o.qubits[1][2]] = old[o.qubits[0][2]]
            at[reg] = new
            lines.append(f"// transport: {len(moves)} ions of {reg} move, no gate")
            owner.append(k)
        for o in L.ops:
            if o.kind == "move":
                continue
            if o.kind in ("cx", "h", "s", "sdg", "x", "z"):
                t = f"{o.kind} {', '.join(w(q) for q in o.qubits)};"
            elif o.kind == "zrot":
                g = {1: "rz", 2: "zrot2", 3: "zrot3"}.get(len(o.qubits))
                if g is None:
                    raise ValueError("zrot on more than three qubits has no gate here")
                t = f"{g}({show(o.arg)}) {', '.join(w(q) for q in o.qubits)};"
            elif o.kind == "reset":
                t = f"reset {w(o.qubits[0])};"
            elif o.kind == "reset_x":
                t = f"reset {w(o.qubits[0])}; h {w(o.qubits[0])};"
            elif o.kind in ("measure", "measure_x"):
                r, idx = _wire(o.qubits[0])
                pre = f"h {w(o.qubits[0])}; " if o.kind == "measure_x" else ""
                t = f"{pre}measure {w(o.qubits[0])} -> c_{r}[{idx}];"
            elif o.kind == "postselect":
                t = f"// postselect: keep the run only if {', '.join(o.arg)} are all 0"
            elif o.kind == "retry":
                t = f"// repeat until success: rows of {o.arg[3]} with odd parity run {o.arg[0]}({show(o.arg[2][0])}) again"
            else:
                raise ValueError(o.kind)
            lines.append(t)
            owner.append(k)
    return "\n".join(lines) + "\n", owner
