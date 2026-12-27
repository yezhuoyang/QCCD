"""The logical circuit language: a circuit on code blocks, in the instructions the code has.

    LOGICAL 1.0;
    use "bc42.qec";                         // the instruction set: one protocol per instruction
    block A, B;                             // code blocks; A[0..5] are block A's logical qubits
    spin s[2][6];                           // what is simulated: 2 copies of a 6-spin Hamiltonian
    place s[c][2*i]   at A[3*c + i]  for c in 0..2, i in 0..3;
    place s[c][2*i+1] at B[3*c + i]  for c in 0..2, i in 0..3;

    repeat 100 {
        cx A, B;  rz(0.02) B;  cx A, B;      // ZZ on the bonds A[r]-B[r]
        shift(1, 0) A;                       // cyclic movement: A[r] moves to A[r+1]
        ...
    }

It reads like OpenQASM, with three differences that are the point of the layer:

* **An instruction acts on a whole code block.**  `cx A, B` is a CNOT from every logical qubit
  of A to the same one of B; `rz(θ) B` turns every logical qubit of B.  There is no way to
  name one logical qubit in an instruction, because the code has no way to address one.
* **The instruction set is the code's.**  A word is an instruction only if the `use`d protocol
  file defines a protocol of that name; there is no T gate unless a protocol gives one.
* **Error correction is not written.**  Every instruction's protocol ends with a round of it
  (`qec.check` requires that), so a logical circuit has no syndrome instruction and one that
  writes it is refused.

Declarations: `block A, B;` or `block A[6];` (an array of blocks; an instruction on two arrays
pairs them up, as a QASM register does).  `spin s[C][N];` and `place s[c][e] at A[e'] for ...;`
say where each simulated spin starts (`A[x][e']` in an array).  Any statement may end in
`for v in a..b, w in c..d` (a..b is a, ..., b-1).  `repeat N { ... }` is N Trotter steps.

A second-order formula plays every layer twice a step, at half the angle, the second time in
reverse order; so the last layer of a step's first half is followed by itself, and the last
layer of a step by the first layer of the next.  A circuit may play such neighbours once, at
the whole angle (`formula(h, merged=True)`).  The steps are then not all alike, and the circuit
says so:

    first { ... }           // once: the first half of step 1, and the middle layer
    repeat 99 { ... }       // the second half of a step with the first half of the next, merged
    last { ... }            // once: the second half of the last step

`first`, `repeat N` and `last` together are N + 1 steps.

`verify` decides whether the circuit is the product formula of a Hamiltonian
(`qccd.hamsim.lang.ham`).  It follows the Clifford instructions and the movements exactly
(`pauli.Frame`), so every `rz` is read as the Pauli rotation it really performs on the spins,
sign and angle included, and compares these, in order, with the Hamiltonian's layers.  It also
records, for each instruction, which terms of the Hamiltonian it serves: the link a page draws
between the two layers.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from . import ham as hamlang, pauli as pl
from .lex import Cursor, LangError, Tok, evaluate, expr, lex, show
from .qec import QecProgram

__all__ = ["LogicalProgram", "Instr", "Finding", "Report", "parse", "verify"]


@dataclass(frozen=True)
class Instr:
    name: str
    numbers: tuple
    blocks: tuple[str, ...]          # block instances: "A" or "A[3]"
    line: int
    col: int


@dataclass
class Finding:
    claim: str
    ok: bool
    how: str
    line: int


@dataclass
class LogicalProgram:
    text: str
    uses: str | None
    blocks: dict[str, int | None]            # name -> array length, None for a single block
    spins: tuple[str, int, int] | None       # (name, copies, sites)
    places: list[tuple[int, int, str, int, int]]      # (copy, spin, block instance, logical index, line)
    body: list[Instr]
    repeat: int | None
    lines: dict
    first: list[Instr] = field(default_factory=list)      # played once before the repeat (a merged formula)
    last: list[Instr] = field(default_factory=list)       # played once after it

    def written(self) -> list[Instr]:
        """Every instruction the circuit writes: `first`, the repeated part, `last`."""
        return [*self.first, *self.body, *self.last]

    def part(self, name: str) -> "LogicalProgram":
        """The circuit whose body is this circuit's `first`, `body` or `last`: what plays that part alone."""
        from dataclasses import replace
        return replace(self, body=list({"first": self.first, "body": self.body, "last": self.last}[name]), first=[], last=[])

    def instances(self) -> list[str]:
        out = []
        for name, n in self.blocks.items():
            out += [name] if n is None else [f"{name}[{i}]" for i in range(n)]
        return out


# --------------------------------------------------------------------------- parsing

class _P(Cursor):
    def loops(self) -> list[tuple[str, object, object]]:
        """An optional ` for v in a..b, w in c..d` before the `;`."""
        out = []
        if self.at("for"):
            self.take()
            while True:
                v = self.name("an index")
                self.take("in")
                lo = expr(self)
                self.take("..")
                hi = expr(self)
                out.append((v.text, lo, hi))
                if not self.at(","):
                    break
                self.take()
        return out

    def skip_loops(self) -> int:
        """Find the statement's `for` clause without consuming the statement: returns the index
        of the `for` token, or of the `;` when there is none."""
        j, depth = self.i, 0
        while self.t[j].kind != "end":
            tx = self.t[j].text
            if tx in ("(", "["):
                depth += 1
            elif tx in (")", "]"):
                depth -= 1
            elif not depth and (tx == ";" or (tx == "for" and self.t[j].kind == "id")):
                return j
            elif tx in ("{", "}"):
                break
            j += 1
        self.fail(self.cur, "this statement is never closed with ;")


def _envs(loops, base: dict) -> list[dict]:
    envs = [dict(base)]
    for v, lo, hi in loops:
        nxt = []
        for e in envs:
            a, b = evaluate(lo, e), evaluate(hi, e)
            nxt += [{**e, v: x} for x in range(int(a), int(b))]
        envs = nxt
    return envs


def parse(text: str, instructions: dict | None = None) -> LogicalProgram:
    """Read a logical circuit.  With `instructions` (a protocol file's `instructions()`), every
    instruction's name and shape is checked against it."""
    c = _P(lex(text))
    if c.at("LOGICAL"):
        c.take()
        c.take()
        c.take(";")
    uses = None
    blocks: dict[str, int | None] = {}
    spins = None
    places: list = []
    body: list[Instr] = []
    first_part: list[Instr] = []
    last_part: list[Instr] = []
    repeat = None
    lines: dict = {"blocks": {}}
    seen_repeat = False

    def braces(tok, what: str, into: list) -> None:
        c.take("{")
        while not c.at("}"):
            if c.cur.kind == "end":
                c.fail(tok, f"this {what}'s {{ is never closed")
            instruction(into)
        c.take("}")

    def block_ref(env) -> str:
        tok = c.name("a block")
        if tok.text not in blocks:
            c.fail(tok, f"no block named {tok.text}" + (f" (declared: {', '.join(blocks)})" if blocks else ": declare `block A, B;` first"))
        n = blocks[tok.text]
        if c.at("["):
            if n is None:
                c.fail(tok, f"{tok.text} is one block, and an instruction acts on all of it: a single logical qubit "
                            f"cannot be addressed (write `{tok.text}`)")
            c.take()
            e = expr(c)
            c.take("]")
            v = evaluate(e, env)
            if int(v) != v or not 0 <= v < n:
                c.fail(tok, f"{tok.text}[{show(v)}] is outside the array {tok.text}[0..{n - 1}]")
            return f"{tok.text}[{int(v)}]"
        return tok.text

    def instruction(into: list):
        tok = c.name("an instruction")
        name = tok.text
        if instructions is not None and name not in instructions:
            c.fail(tok, f"`{name}` is not an instruction of this code: its protocol file defines "
                        f"{', '.join(n for n, s in instructions.items() if s['kind'] != 'extraction')}")
        if instructions is not None and instructions[name]["kind"] == "extraction":
            c.fail(tok, f"`{name}` is error correction, which a logical circuit does not write: the protocol of "
                        "every instruction ends with it")
        num_exprs = []
        if c.at("("):
            c.take()
            num_exprs.append(expr(c))
            while c.at(","):
                c.take()
                num_exprs.append(expr(c))
            c.take(")")
        start = c.i
        stop = c.skip_loops()
        save = c.i
        c.i = stop
        loops = c.loops()
        end = c.i
        c.take(";")
        after = c.i
        for env in _envs(loops, {}):
            c.i = start
            refs = [block_ref(env)]
            while c.at(","):
                c.take()
                refs.append(block_ref(env))
            if c.i != stop:
                c.fail(c.cur, f"unexpected {c.cur.text!r}")
            nums = tuple(evaluate(e, env) for e in num_exprs)
            # an array named without an index stands for each of its blocks, paired up in order
            sizes = {blocks[r] for r in refs if "[" not in r and blocks[r] is not None}
            if len(sizes) > 1:
                c.fail(tok, "the block arrays named here have different lengths, so they do not pair up")
            width = next(iter(sizes)) if sizes else None
            rows = [refs] if width is None else [[f"{r}[{x}]" if "[" not in r and blocks[r] is not None else r for r in refs]
                                                 for x in range(width)]
            for row in rows:
                if len(set(row)) != len(row):
                    c.fail(tok, f"{name} names the block {row[0]} twice")
                if instructions is not None:
                    want = instructions[name]
                    if len(row) != want["blocks"] or len(nums) != len(want["params"]):
                        shape = name + (f"({', '.join(want['params'])})" if want["params"] else "") + " " + \
                            ", ".join("ABCD"[:want["blocks"]])
                        c.fail(tok, f"{name} takes {want['blocks']} block(s) and {len(want['params'])} number(s): {shape};")
                into.append(Instr(name, nums, tuple(row), tok.line, tok.col))
        c.i = after
        _ = save, end

    while c.cur.kind != "end":
        tok = c.cur
        if c.at("use"):
            c.take()
            f = c.take()
            if f.kind != "str":
                c.fail(f, 'name the protocol file in quotes: use "bc42.qec";')
            c.take(";")
            uses = f.text.strip('"')
            lines["use"] = tok.line
        elif c.at("block"):
            c.take()
            while True:
                name = c.name("a block's name")
                if name.text in blocks:
                    c.fail(name, f"block {name.text} is declared twice")
                size = None
                if c.at("["):
                    c.take()
                    n = c.take()
                    if n.kind != "num" or not n.text.isdigit() or int(n.text) < 1:
                        c.fail(n, "an array of blocks has a whole number of blocks")
                    size = int(n.text)
                    c.take("]")
                blocks[name.text] = size
                lines["blocks"][name.text] = tok.line
                if not c.at(","):
                    break
                c.take()
            c.take(";")
        elif c.at("spin"):
            c.take()
            name = c.name("the spins' name")
            dims = []
            for _ in range(2):
                c.take("[")
                n = c.take()
                if n.kind != "num" or not n.text.isdigit():
                    c.fail(n, "spin s[copies][sites];")
                dims.append(int(n.text))
                c.take("]")
            c.take(";")
            spins = (name.text, dims[0], dims[1])
            lines["spin"] = tok.line
        elif c.at("place"):
            c.take()
            if spins is None:
                c.fail(tok, "declare the spins first: spin s[copies][sites];")
            start = c.i
            stop = c.skip_loops()
            c.i = stop
            loops = c.loops()
            c.take(";")
            after = c.i
            for env in _envs(loops, {}):
                c.i = start
                c.take(spins[0])
                idx = []
                for _ in range(2):
                    c.take("[")
                    idx.append(evaluate(expr(c), env))
                    c.take("]")
                c.take("at")
                b = c.name("a block")
                if b.text not in blocks:
                    c.fail(b, f"no block named {b.text}")
                inst = b.text
                c.take("[")
                first = evaluate(expr(c), env)
                c.take("]")
                if blocks[b.text] is not None:
                    if not 0 <= first < blocks[b.text]:
                        c.fail(b, f"{b.text}[{show(first)}] is outside the array")
                    inst = f"{b.text}[{int(first)}]"
                    c.take("[")
                    first = evaluate(expr(c), env)
                    c.take("]")
                if not (0 <= idx[0] < spins[1] and 0 <= idx[1] < spins[2]):
                    c.fail(tok, f"{spins[0]}[{show(idx[0])}][{show(idx[1])}] is not one of the {spins[1]} x {spins[2]} spins")
                places.append((int(idx[0]), int(idx[1]), inst, int(first), tok.line))
            c.i = after
        elif c.at("repeat"):
            if seen_repeat or body:
                c.fail(tok, "a circuit is one `repeat N { ... }` (the Trotter steps), or its steps written once")
            c.take()
            n = c.take()
            if n.kind != "num" or not n.text.isdigit() or int(n.text) < 1:
                c.fail(n, "repeat a whole number of times")
            repeat = int(n.text)
            lines["repeat"] = tok.line
            braces(tok, "repeat", body)
            seen_repeat = True
        elif c.at("first") and c.t[c.i + 1].text == "{":
            if seen_repeat or body or "first" in lines:
                c.fail(tok, "`first { ... }` comes once, before the `repeat N { ... }`")
            c.take()
            lines["first"] = tok.line
            braces(tok, "first", first_part)
        elif c.at("last") and c.t[c.i + 1].text == "{":
            if not seen_repeat or "last" in lines:
                c.fail(tok, "`last { ... }` comes once, after the `repeat N { ... }`")
            c.take()
            lines["last"] = tok.line
            braces(tok, "last", last_part)
        elif tok.kind == "id":
            if seen_repeat or "first" in lines:
                c.fail(tok, "the instructions belong inside the `repeat { ... }`")
            instruction(body)
        else:
            c.fail(tok, f"expected a declaration or an instruction here, not {tok.text!r}")
    if "first" in lines and not seen_repeat:
        c.fail(c.cur, "after `first { ... }` comes the `repeat N { ... }`")
    return LogicalProgram(text, uses, blocks, spins, places, body, repeat, lines, first_part, last_part)


# --------------------------------------------------------------------------- meaning

@dataclass
class Report:
    findings: list[Finding] = field(default_factory=list)
    links: dict[int, list[int]] = field(default_factory=dict)      # logical line -> Hamiltonian term indices
    counts: dict[str, int] = field(default_factory=dict)           # instructions of each name, per step
    rotations: int = 0                                             # logical rotations on spins, per step
    spare: int = 0                                                 # rotations on logical qubits that hold no spin
    layers: int = 0                                                # product-formula layers completed
    spans: list[tuple[int, int]] = field(default_factory=list)     # (opener, closer): a Clifford or a shift and the
                                                                   # instruction that undoes it, as places in the body
    parts: dict[str, dict] = field(default_factory=dict)           # a merged formula: "first" and "last" -> their
                                                                   # counts, rotations, spare, layers, spans (those
                                                                   # above are then the repeated part's)

    @property
    def ok(self) -> bool:
        return all(f.ok for f in self.findings)


def formula(h: hamlang.HamProgram, merged: bool = False) -> dict[str, list]:
    """The layers a circuit of `h` plays, in order, each with the share of the step's angle it turns by.

    As written (`merged=False`): {"body": ...}, every step alike; a second-order step is every layer at half
    the angle and then every layer again, in reverse order.

    Merged (second order, layers L1 ... Lm, two steps or more): {"first": ..., "body": ..., "last": ...}.
    The step is A' Lm Lm B' with A' = L1 ... L(m-1) and B' its reverse, all at a half; Lm Lm is Lm at the
    whole angle, so N steps are

        first  = A' Lm(1)
        body   = B' A' Lm(1)        N - 1 times
        last   = B'

    and in B' A' = L(m-1) ... L1 L1 ... L(m-1) the two L1 are one at the whole angle, and so is every layer
    after it whose terms commute with all the terms between its two halves.  Nothing but rotations that
    commute change places, so the merged circuit is the same unitary as the one written step by step."""
    order = h.evolve["order"] if h.evolve else 1
    hl = h.layers()
    if merged and not hl:
        raise ValueError("the Hamiltonian has no term")
    if not merged:
        return {"body": [(L, 1.0) for L in hl] if order == 1 else [(L, 0.5) for L in hl] + [(L, 0.5) for L in reversed(hl)]}
    if order != 2:
        raise ValueError("a circuit in `first`, `repeat` and `last` is a merged second-order formula; this evolution is "
                         f"of order {order}, which plays no layer twice in a row")
    if (h.steps or 0) < 2:
        raise ValueError("a merged formula needs two steps or more")
    P = [[pl.string(dict(h.terms[t].paulis)) for t in L.terms] for L in hl]
    commute = lambda a, b: all(x.commutes(y) for x in P[a] for y in P[b])
    whole = lambda j: all(x.commutes(y) for n, x in enumerate(P[j]) for y in P[j][n + 1:])   # Lj Lj is Lj at the whole angle
    m = len(hl) - 1
    if not whole(m):
        raise ValueError(f"the terms of the layer {hl[m].letters} do not commute with one another, so it does not merge "
                         "with itself")
    core: list = []
    for j in range(m):
        if whole(j) and all(commute(j, i) for i in range(j)):
            core = core + [(hl[j], 1.0)]
        else:
            core = [(hl[j], 0.5)] + core + [(hl[j], 0.5)]
    half = [(L, 0.5) for L in hl[:m]]
    return {"first": half + [(hl[m], 1.0)], "body": core + [(hl[m], 1.0)], "last": half[::-1]}


def _pauli_text(letters: dict[int, str]) -> str:
    return " ".join(f"{p}{q}" for q, p in sorted(letters.items()))


def verify(prog: LogicalProgram, qecp: QecProgram, h: hamlang.HamProgram) -> Report:
    """Is `prog` the product formula of `h`, in the instructions `qecp` gives?"""
    rep = Report()
    F = lambda claim, ok, how, line: rep.findings.append(Finding(claim, bool(ok), how, line))
    ins = qecp.instructions()
    k = qecp.code.k
    insts = prog.instances()
    base = {b: i * k for i, b in enumerate(insts)}
    K = k * len(insts)
    top = prog.lines.get("spin", 1)

    # -- the placement
    if prog.spins is None:
        F("the circuit says where the simulated spins are", False, "declare `spin s[copies][sites];` and place them", 1)
        return rep
    _, copies, sites = prog.spins
    F(f"the circuit simulates the Hamiltonian's {h.n} spins", sites == h.n,
      f"spin {prog.spins[0]}[{copies}][{sites}]" + ("" if sites == h.n else f", but the Hamiltonian has {h.n}"), top)
    where: dict[tuple[int, int], int] = {}
    who: dict[int, tuple[int, int]] = {}
    clash = None
    for cpy, s, inst, r, line in prog.places:
        if not 0 <= r < k:
            clash = clash or (f"{inst}[{r}] does not exist: a block has logical qubits 0..{k - 1}", line)
            continue
        q = base[inst] + r
        if (cpy, s) in where or q in who:
            clash = clash or (f"{inst}[{r}] or spin [{cpy}][{s}] is placed twice", line)
        where[(cpy, s)] = q
        who[q] = (cpy, s)
    missing = [(c_, s) for c_ in range(copies) for s in range(sites) if (c_, s) not in where]
    F(f"every spin of the {copies} cop{'y' if copies == 1 else 'ies'} starts on a logical qubit of its own",
      clash is None and not missing,
      clash[0] if clash else (f"spin [{missing[0][0]}][{missing[0][1]}] is not placed" if missing
                              else f"{len(where)} spins on {len(insts)} blocks x {k} logical qubits"),
      clash[1] if clash else prog.places[0][4] if prog.places else top)
    if clash or missing or sites != h.n:
        return rep

    # -- the product formula the Hamiltonian asks for: layers of {(copy, Pauli key): [angle, term]}
    dt = h.evolve["dt"] if h.evolve else 1.0
    merged = bool(prog.first or prog.last or "first" in prog.lines or "last" in prog.lines)
    try:
        parts = formula(h, merged)
    except ValueError as e:
        F("the circuit's parts are those of a product formula of this Hamiltonian", False, str(e), prog.lines.get("first", top))
        return rep

    def qubits(i: Instr, order_):
        return [base[i.blocks[j]] for j in order_]

    def walk(body: list[Instr], seq: list, tag: str) -> dict:
        """Read one part of the circuit against the layers `seq` it is to play; its findings begin with `tag`."""
        expected = []
        for L, w in seq:
            want = {}
            for ti in L.terms:
                t = h.terms[ti]
                for cpy in range(copies):
                    p = pl.string({where[(cpy, s)]: letter for s, letter in t.paulis})
                    want[p.key()] = [2 * t.coef * dt * w, ti, False]
            expected.append((L, want))

        frame = pl.Frame(K)
        stack: list[tuple[Instr, tuple]] = []           # open Clifford instructions, for the links
        spans: list[tuple[int, int]] = []               # (index of opener, index of closer) in body
        rz_terms: dict[int, set] = {}                   # body index -> term indices
        counts: dict[str, int] = {}
        cur = rotations = spare = layers = 0
        bad = None

        for bi, i in enumerate(body):
            spec = ins.get(i.name)
            if spec is None:
                bad = bad or (f"`{i.name}` is not an instruction of this code ({', '.join(ins)})", i.line)
                continue
            if len(i.blocks) != spec["blocks"] or len(i.numbers) != len(spec["params"]):
                bad = bad or (f"{i.name} takes {spec['blocks']} block(s) and {len(spec['params'])} number(s)", i.line)
                continue
            kind = spec["kind"]
            if kind == "extraction":
                bad = bad or (f"`{i.name}` is error correction, which a logical circuit does not write: the protocol of "
                              "every instruction ends with it", i.line)
                continue
            counts[i.name] = counts.get(i.name, 0) + 1
            if kind == "transversal":
                offs = qubits(i, spec["order"])
                for r in range(k):
                    frame.apply(spec["gate"], tuple(o + r for o in offs))
                _match(stack, spans, bi, i, (spec["gate"], i.blocks), body, ins)
            elif kind == "automorphism":
                try:
                    act = qecp.action(i.name, i.numbers)
                except LangError as e:
                    bad = bad or (e.reason, i.line)
                    continue
                o = base[i.blocks[0]]
                frame.move({o + a: o + b for a, b in act.items()})
                _match(stack, spans, bi, i, ("perm", i.blocks, tuple(sorted(act.items()))), body, ins, qecp)
            elif kind == "star":
                theta = i.numbers[0]
                o = base[i.blocks[0]]
                for r in range(k):
                    img = frame.Z[o + r]
                    try:
                        sign = img.sign
                    except ValueError:
                        bad = bad or ("this rotation is not about a Pauli", i.line)
                        continue
                    letters = img.letters()
                    held = [q in who for q in letters]
                    if not any(held):
                        spare += 1
                        continue
                    if not all(held):
                        bad = bad or (f"this rotation couples a spin with a logical qubit that holds none: "
                                      f"{i.blocks[0]}[{r}] turns about {_pauli_text(letters)} (logical qubits)", i.line)
                        continue
                    cps = {who[q][0] for q in letters}
                    on = {who[q][1]: p for q, p in letters.items()}
                    if len(cps) > 1:
                        bad = bad or (f"this rotation couples two copies of the Hamiltonian: spins {_pauli_text(on)}", i.line)
                        continue
                    while cur < len(expected) and all(v[2] for v in expected[cur][1].values()):
                        cur += 1
                        layers += 1
                    want = expected[cur][1].get(pl.string(letters).key()) if cur < len(expected) else None
                    angle = sign * theta
                    if want is None or want[2]:
                        nxt = expected[cur][0] if cur < len(expected) else None
                        hint = (f"the product formula's next layer is {nxt.letters} on sites "
                                + ", ".join("-".join(map(str, h.terms[t].sites)) for t in nxt.terms[:4])
                                + (", ..." if len(nxt.terms) > 4 else "")) if nxt else "the product formula is already complete"
                        bad = bad or (f"this instruction turns spins {_pauli_text(on)} by {show(angle)}, which is not "
                                      f"what comes next: {hint}", i.line)
                        continue
                    if abs(want[0] - angle) > 1e-12 * max(1.0, abs(angle)):
                        bad = bad or (f"spins {_pauli_text(on)} turn by {show(angle)}; the Hamiltonian's term needs "
                                      f"{show(want[0])} (2 x coefficient x step)", i.line)
                        continue
                    want[2] = True
                    rotations += 1
                    rz_terms.setdefault(bi, set()).add(want[1])
        while cur < len(expected) and all(v[2] for v in expected[cur][1].values()):
            cur += 1
            layers += 1
        first = body[0].line if body else top
        F(f"{tag}every rz is a rotation the Hamiltonian's {'merged ' if tag else ''}product formula asks for, in its order "
          f"({len(expected)} layers)",
          bad is None, bad[0] if bad else f"{rotations} rotations on spins, each read through the Cliffords and movements before it",
          bad[1] if bad else first)
        if bad is None:
            left = next(((L, v) for L, want in expected for v in want.values() if not v[2]), None)
            F(f"{tag}no rotation of its layers is left out" if tag else "no term of the Hamiltonian is left out", left is None,
              "" if left is None else f"the layer {left[0].letters} of group {left[0].group + 1} is not finished: e.g. term "
                                      f"{_pauli_text(dict(h.terms[left[1][1]].paulis))}",
              body[-1].line if body else top)
            F(f"{tag}at its end every logical qubit is back where it started, with no Clifford left over" if tag
              else "after a step every logical qubit is back where it started, with no Clifford left over", frame.is_identity(),
              f"the Cliffords and movements of the {'part' if tag else 'step'} multiply to the identity" if frame.is_identity()
              else "a basis change or a shift is not undone", body[-1].line if body else top)

        # links: an rz serves its terms; a Clifford or a shift serves the rz's it encloses
        for bi, terms in rz_terms.items():
            rep.links.setdefault(body[bi].line, set()).update(terms)
        for a, b in spans:
            inside = set()
            for bi, terms in rz_terms.items():
                if a < bi < b:
                    inside |= terms
            for bi in (a, b):
                rep.links.setdefault(body[bi].line, set()).update(inside)
        return {"counts": counts, "rotations": rotations, "spare": spare, "layers": layers, "spans": spans, "line": first}

    if merged:
        rep.parts["first"] = walk(prog.first, parts["first"], "first: ")
        got = walk(prog.body, parts["body"], "repeat: ")
        rep.parts["last"] = walk(prog.last, parts["last"], "last: ")
        for v in rep.parts.values():
            del v["line"]
    else:
        got = walk(prog.body, parts["body"], "")
    rep.counts, rep.rotations, rep.spare, rep.layers, spans = got["counts"], got["rotations"], got["spare"], got["layers"], got["spans"]
    if h.evolve:
        steps = h.steps
        n = prog.repeat or 1
        if merged:
            F(f"the circuit runs the {steps} steps the evolution asks for (t / δt): the first, {steps - 1} merged with "
              "the step before, and the last one's second half", n == steps - 1,
              f"first, repeat {n}, last", prog.lines.get("repeat", got["line"]))
        else:
            F(f"the circuit runs the {steps} steps the evolution asks for (t / δt)", n == steps,
              f"repeat {n}", prog.lines.get("repeat", got["line"]))

    rep.links = {ln: sorted(ts) for ln, ts in rep.links.items()}
    rep.spans = list(spans)
    return rep


def _match(stack, spans, bi, i, key, body, ins, qecp=None):
    """Pair an instruction with the earlier one it undoes (h with h, s with sdg, a shift with its
    inverse), looking past open instructions on other blocks."""
    inv = {"h": "h", "cx": "cx", "s": "sdg", "sdg": "s", "x": "x", "z": "z"}
    for d in range(len(stack) - 1, -1, -1):
        bj, kj = stack[d]
        same_blocks = set(kj[1]) & set(key[1])
        if not same_blocks:
            continue
        undone = False
        if key[0] == "perm" and kj[0] == "perm" and kj[1] == key[1]:
            fwd, back = dict(kj[2]), dict(key[2])
            undone = all(back.get(fwd[a], None) == a for a in fwd)
        elif key[0] != "perm" and kj[0] != "perm" and kj[1] == key[1]:
            undone = inv.get(kj[0]) == key[0]
        if undone:
            spans.append((bj, bi))
            del stack[d]
            return
        break
    stack.append((bi, key))
