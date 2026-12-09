"""The two lowerings between the layers a person writes.

    Hamiltonian (.ham)  --lower-->  logical circuit (.lq)  --gates-->  gates (OpenQASM)

`lower` compiles a Hamiltonian's product formula into the instructions of a code, for a design:
the code's protocol file and where each spin starts (the head of a logical circuit: its `use`,
`block`, `spin` and `place` lines).  For every layer of the formula it finds, for each pair of
blocks, the one cyclic shift that brings the two ends of every bond face to face, changes basis
on whole blocks, and writes  cx; rz; cx.  When the code cannot do a layer it says which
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
    """Which protocol plays each part: cx, h, s, sdg, rz, shift, syndrome."""
    out = {}
    for name, spec in qecp.instructions().items():
        if spec["kind"] == "transversal" and spec["gate"] in ("cx", "h", "s", "sdg"):
            out.setdefault(spec["gate"], name)
        elif spec["kind"] == "star":
            out.setdefault("rz", name)
        elif spec["kind"] == "automorphism" and len(spec["params"]) == 2:
            out.setdefault("shift", name)
        elif spec["kind"] == "extraction":
            out.setdefault("syndrome", name)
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


def lower(h: hamlang.HamProgram, qecp: QecProgram, head: str, *, correct: bool = True) -> str:
    """The logical circuit of `h`'s product formula on the design `head`; verified."""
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
    dt = h.evolve["dt"] if h.evolve else 1.0
    order = h.evolve["order"] if h.evolve else 1
    hl = h.layers()
    seq = [(L, 1.0) for L in hl] if order == 1 else [(L, 0.5) for L in hl] + [(L, 0.5) for L in reversed(hl)]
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

    for L, w in seq:
        terms = [h.terms[t] for t in L.terms]
        line = terms[0].line
        if len(L.letters) > 2:
            raise CompileError(line, 1, f"a rotation of {len(L.letters)} spins ({L.letters}) has no protocol in this code: "
                                        "its instructions give one- and two-spin rotations")
        need("rz", line, "every term of a Hamiltonian needs")
        if len(L.letters) == 2:
            need("cx", line, "a two-spin term needs")
            pairs: dict[tuple[str, str], list] = {}
            for t in terms:
                (u, pu), (v, pv) = t.paulis
                for c in range(copies):
                    (bu, ru), (bv, rv) = where[(c, u)], where[(c, v)]
                    if bu == bv:
                        raise CompileError(t.line, 1, f"spins {u} and {v} are both in block {bu}: a transversal cx joins "
                                                      "two blocks, so the two ends of a bond must be placed in different blocks")
                    key, ent = (bu, bv), (ru, rv, t.coef, pu, pv)
                    if (bv, bu) in pairs:
                        key, ent = (bv, bu), (rv, ru, t.coef, pv, pu)
                    pairs.setdefault(key, []).append(ent)
            used: dict[str, tuple] = {}
            want: dict[str, int] = {}
            plan = []
            for (X, Y), ents in pairs.items():
                for b in (X, Y):
                    if b in used:
                        raise CompileError(line, 1, f"block {b} meets two partners ({used[b][1 - used[b].index(b)]} and "
                                                    f"{Y if b == X else X}) in one layer; group the Hamiltonian's bonds so that "
                                                    "each block meets one")
                    used[b] = (X, Y)
                if len({e[2] for e in ents}) > 1 or len({(e[3], e[4]) for e in ents}) > 1:
                    raise CompileError(line, 1, f"the bonds between {X} and {Y} have different couplings; `rz` turns every "
                                                f"logical qubit of a block by one angle")
                if {e[0] for e in ents} != held.get(X, set()) or {e[1] for e in ents} != held.get(Y, set()):
                    raise CompileError(line, 1, f"this layer has a bond for only some spins of {X} or {Y}; `cx` and `rz` act on "
                                                "every logical qubit of a block, so the others would be turned too")
                d = shift_for(sorted({(e[0], e[1]) for e in ents}), line, X, Y)
                if d:
                    want[X] = d
                plan.append((X, Y, ents[0][2], ents[0][3], ents[0][4]))
            sites = ", ".join("-".join(map(str, t.sites)) for t in terms[:3]) + (", ..." if len(terms) > 3 else "")
            out.append(f"    // group {L.group + 1}, {L.letters} on bonds {sites}" + (f"  (x{w:g})" if w != 1 else ""))
            realign(want, line)
            pre_rows: dict[str, list] = {}
            post_rows: dict[str, list] = {}
            for X, Y, coef, pu, pv in plan:
                for b, p in ((X, pu), (Y, pv)):
                    for g in PRE[p]:
                        pre_rows.setdefault(g, []).append((b,))
                    for g in POST[p]:
                        post_rows.setdefault(g, []).append((b,))
            for g in ("sdg", "h"):
                if g in pre_rows:
                    out.append("    " + stmt(need(g, line, f"a {L.letters} term needs to change basis"), (), pre_rows[g]))
            by_angle: dict[float, list] = {}
            for X, Y, coef, _, _ in plan:
                by_angle.setdefault(2 * coef * dt * w, []).append((X, Y))
            out.append("    " + stmt(roles["cx"], (), [(X, Y) for X, Y, *_ in plan]))
            for th, rows in by_angle.items():
                out.append("    " + stmt(roles["rz"], (th,), [(Y,) for _, Y in rows]))
            out.append("    " + stmt(roles["cx"], (), [(X, Y) for X, Y, *_ in plan]))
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
        if correct and "syndrome" in roles:
            out.append("    " + stmt(roles["syndrome"], (), [(b,) for b in insts]))
    realign({}, hl[0].terms and h.terms[hl[0].terms[0]].line or 1)
    steps = h.steps or 1
    text = head.rstrip() + "\n\n" + f"repeat {steps} {{\n" + "\n".join(out) + "\n}\n"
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
    is expanded once)."""
    cache: dict = {}
    out = []
    for i in prog.body:
        key = (i.name, i.numbers, i.blocks)
        if key not in cache:
            cache[key] = qecp.expand(i.name, list(i.blocks), list(i.numbers))
        out.append(Lowered(i, cache[key]))
    return out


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
