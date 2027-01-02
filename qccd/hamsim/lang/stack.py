"""A co-design's four programs together: read, checked, and joined line to line.

    Hamiltonian (.ham)  ->  logical circuit (.lq)  ->  QEC protocols (.qec)  ->  gates  ->  machine

`load` reads the three texts a person writes and runs every check between them.  `payload` is
what a page shows: each layer's lines, coloured word by word with a note for every word of the
language, each check with the line it is about, and the links between neighbouring layers --

    Hamiltonian line  <->  logical lines     computed by `logical.verify`: the terms each rz performs,
                                             and the Cliffords and shifts that enclose it
    logical line      <->  protocol          the instruction's name
    protocol line     <->  circuit operation the protocol's expansion set against the circuit that was
                                             compiled, operation by operation (`align`)

so nothing on a page is linked by a comment or by hand.  Two more views are read from the same
programs: `concrete`, the Hamiltonian written out on its lattice, product by product, and `flow`,
the evolution circuit block by block.  `flow` reads the logical circuit and nothing else, so it
is the diagram of whatever compilation scheme wrote that circuit.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from . import compile as comp, ham as hamlang, logical, qec as qeclang
from .lex import LangError, show

__all__ = ["Stack", "load", "align", "payload", "paint", "concrete", "flow", "level", "LAYERS", "PROGRAMS"]

PROGRAMS = Path(__file__).resolve().parents[1] / "programs"
#: the layers a design page shows above the circuit and the machine programme, top first
LAYERS = (("ham", "Hamiltonian"), ("lq", "Logical circuit"), ("qec", "QEC protocols"))


@dataclass
class Stack:
    ham_file: str
    lq_file: str
    qec_file: str
    ham: hamlang.HamProgram
    lq: logical.LogicalProgram
    qec: qeclang.QecProgram
    report: logical.Report
    qec_findings: list
    errors: list = field(default_factory=list)          # (layer, line, col, reason): a text that does not parse

    @property
    def ok(self) -> bool:
        return not self.errors and self.report.ok and all(f.ok for f in self.qec_findings)

    def lowered(self):
        if not hasattr(self, "_lowered"):
            self._lowered = comp.gates(self.lq, self.qec)
        return self._lowered

    def level(self):
        """The logical circuit lowered to the code (`compile.qec_level`); None while a text does
        not let it be written."""
        if not hasattr(self, "_level"):
            self._level = None
            if self.lq is not None and self.qec is not None and not self.errors:
                try:
                    self._level = comp.qec_level(self.lq, self.qec)
                except (ValueError, KeyError, LangError):
                    self._level = None
        return self._level

    def gate_counts(self) -> dict[str, int]:
        """Physical operations of one step, by kind (one attempt of each rotation)."""
        out: dict[str, int] = {}
        for L in self.lowered():
            for k, v in L.counts().items():
                out[k] = out.get(k, 0) + v
        return out


def read(name: str, folder: Path | None = None) -> str:
    p = Path(name)
    if not p.is_absolute():
        p = (folder or PROGRAMS) / name
    return p.read_text(encoding="utf-8").replace("\r\n", "\n")


def load(ham_file: str, lq_file: str, qec_file: str, folder: Path | None = None, *, texts: dict | None = None) -> Stack:
    """Read and check the three programs.  `texts` overrides a file's text ({"ham": ..., "lq": ...,
    "qec": ...}), which is how an edited layer is checked without writing it anywhere."""
    texts = texts or {}
    src = {k: texts.get(k) if texts.get(k) is not None else read(f, folder)
           for k, f in (("ham", ham_file), ("lq", lq_file), ("qec", qec_file))}
    errors = []
    h = q = lq = None
    try:
        h = hamlang.parse(src["ham"])
    except hamlang.HamError as e:
        errors.append(("ham", e.line, e.col, e.reason))
    try:
        q = qeclang.parse(src["qec"])
    except LangError as e:
        errors.append(("qec", e.line, e.col, e.reason))
    findings = []
    if q is not None:
        try:
            findings = q.check()
        except LangError as e:
            errors.append(("qec", e.line, e.col, e.reason))
    try:
        lq = logical.parse(src["lq"], q.instructions() if q is not None else None)
    except LangError as e:
        errors.append(("lq", e.line, e.col, e.reason))
    rep = logical.Report()
    if h is not None and q is not None and lq is not None:
        try:
            rep = logical.verify(lq, q, h)
        except LangError as e:
            errors.append(("lq", e.line, e.col, e.reason))
    st = Stack(Path(ham_file).name, Path(lq_file).name, Path(qec_file).name, h, lq, q, rep, findings, errors)
    st.texts = src
    return st


# --------------------------------------------------------------------------- protocol <-> circuit

_QASM_OP = re.compile(r"^\s*(\w+)(?:\([^)]*\))?\s+(.*?);")


def circuit_ops(qasm: str) -> list[tuple[str, tuple[int, ...]]]:
    """(name, qubits) of every operation of a flat OpenQASM 2 circuit on one register, in order."""
    out = []
    for line in qasm.splitlines():
        m = _QASM_OP.match(line)
        if not m or m.group(1) in ("OPENQASM", "include", "qreg", "creg", "barrier"):
            continue
        out.append((m.group(1), tuple(int(x) for x in re.findall(r"q\[(\d+)\]", m.group(2).split("->")[0]))))
    return out


def align(q: qeclang.QecProgram, ops: list[tuple[str, tuple[int, ...]]], protocol: str = "syndrome") -> tuple[list[int], list]:
    """Set a compiled circuit against a protocol's expansion: the protocol line each circuit
    operation comes from (0: none), and the findings.

    The circuit is one syndrome round on one block: data are q[0..n-1], then one ancilla per
    register entry in the order the protocol declares them.  Its cx operations must be the
    protocol's, in order, on the same qubits.  A reset, measure or Hadamard on an ancilla belongs
    to that ancilla's `reset` or `measure` line (an X-basis ancilla is prepared and read through
    Hadamards)."""
    n = q.code.n
    exp = q.expand(protocol, ["A"])
    order: list = []
    for o in exp:
        for x in o.qubits:
            if x[0] == "a" and x not in order:
                order.append(x)
    wire = {x: n + i for i, x in enumerate(order)}
    num = lambda x: x[2] if x[0] == "d" else wire[x]
    want_cx = [o for o in exp if o.kind == "cx"]
    prep = {num(o.qubits[0]): o for o in exp if o.kind in ("reset", "reset_x")}
    read = {num(o.qubits[0]): o for o in exp if o.kind in ("measure", "measure_x")}
    lines, k, wrong = [], 0, None
    seen_cx = False
    measured: set = set()
    for name, qs in ops:
        ln = 0
        if name == "cx":
            seen_cx = True
            if k < len(want_cx) and tuple(num(x) for x in want_cx[k].qubits) == qs:
                ln = want_cx[k].line
            elif wrong is None:
                wrong = (k, name, qs)
            k += 1
        elif len(qs) == 1 and qs[0] >= n:
            a = qs[0]
            if name == "measure" and a in read:
                ln = read[a].line
                measured.add(a)
            elif name == "reset" and a in prep:
                ln = prep[a].line
            elif name == "h" and a in prep and prep[a].kind == "reset_x":
                ln = read[a].line if (seen_cx and a not in measured and a in read) else prep[a].line
            elif wrong is None:
                wrong = (k, name, qs)
        lines.append(ln)
    p = q.protocols[protocol]
    ok = wrong is None and k == len(want_cx)
    how = (f"{k} cx in the same order on the same qubits; {len(prep)} ancillas prepared and read in the protocol's bases"
           if ok else (f"the circuit has {k} cx, the protocol {len(want_cx)}" if wrong is None
                       else f"the circuit's operation {wrong[1]} on q{list(wrong[2])} is not the protocol's next"))
    return lines, [qeclang.Finding(protocol, "the circuit the machine was compiled from is this protocol, operation by operation",
                                   ok, how, p.line)]


def step_links(st: Stack, circuit: list, registers: list) -> dict:
    """Set a compiled circuit against one whole step of the logical circuit.

    `circuit` is the circuit a machine programme was compiled from, as (name, qubits) or (name,
    qubits, [angle]) per operation, and `registers` its registers in the order it declares them
    ([name, size]).  One step of these texts, written for that order (`compile.step_circuit`),
    must be that circuit, operation by operation.  When it is: `on` is True, `lq` gives each
    operation's logical line, and `set` its protocol lines as an index into `sets` (the call
    lines from the instruction's protocol down, then the line that wrote it).  When it is not --
    the texts were edited since the machine programme was compiled -- `on` is False and `why`
    says where the two part."""
    def off(why: str) -> dict:
        return {"on": False, "why": why}
    if not st.ok or st.lq is None or st.qec is None:
        return off("the texts do not pass their checks")
    try:
        sc = comp.step_circuit(st.lowered(), st.qec, [r for r, _ in registers])
    except (ValueError, KeyError, LangError) as e:
        return off(str(getattr(e, "reason", e)))
    if [(r, int(s)) for r, s in registers] != list(sc.registers):
        return off("the step needs other registers than the compiled circuit has")
    if len(sc.ops) != len(circuit):
        return off(f"one step of these texts is {len(sc.ops):,} operations, the compiled circuit {len(circuit):,}")
    for k, ((g, q, a), c) in enumerate(zip(sc.ops, circuit)):
        angle = c[2][0] if len(c) > 2 and c[2] else None
        if g != c[0] or q != tuple(c[1]) or (a is not None and angle is not None and abs(a - angle) > 1e-6):
            return off(f"operation {k + 1} of the step is {g} on {list(q)}, of the compiled circuit {c[0]} on {list(c[1])}")
    where: dict[tuple, int] = {}
    body = st.lq.body
    which = [where.setdefault(ls, len(where)) for _, ls in sc.owner]
    lvl = st.level()
    return {"on": True, "ops": len(sc.ops), "lq": [body[k].line for k, _ in sc.owner],
            "set": which, "sets": [list(ls) for ls in where],
            # the line of the QEC-level program each operation belongs to
            **({"low": [lvl.at[(k, t)] for (k, _), t in zip(sc.owner, sc.tops)]} if lvl is not None else {})}


# --------------------------------------------------------------------------- colour and notes
#
# Every layer is drawn one way (qccd/viz/js/layers.js), the way a design page draws a hardware
# instruction: the word that names a step is a coloured tag, a word of the language's grammar is
# coloured text, and each of them has a note -- (title, what it means, how it is written) -- on
# a card when the reader points at it.  A step of one kind has one colour in every layer, the
# hardware listing's where it has one: a gate, a rotation, a move, a preparation, a measurement,
# a round of error correction.

#: the kinds of step a tag can be; the stylesheet has a colour for each
TAGS = ("gate", "rot", "move", "prep", "meas", "ec")
_KIND_TAG = {"transversal": "gate", "automorphism": "move", "extraction": "ec", "star": "rot"}
_GATE_TAG = {"cx": "gate", "h": "gate", "s": "gate", "sdg": "gate", "x": "gate", "z": "gate", "zrot": "rot",
             "reset": "prep", "reset_x": "prep", "measure": "meas", "measure_x": "meas", "move": "move"}

_NOTES_HAM = {
    "\\lattice": ("lattice: the sites and their bonds",
                  "Names the sites the Hamiltonian acts on and which pairs of them are bonds: ring{N}, chain{N}, "
                  "torus{Lx}{Ly}, grid{Lx}{Ly} or graph{n}{edges}. A sum over ⟨i,j⟩ runs over these bonds.",
                  "\\lattice{ring}{6}"),
    "\\qubits": ("qubits: sites with no lattice", "Declares how many sites there are; every term is then written out.",
                 "\\qubits{4}"),
    "\\sum": ("Σ: a sum",
              "A sum over ⟨i,j⟩ runs over the lattice's bonds, over i its sites, over i<j every pair. It takes the "
              "product that follows it.", "\\sum_{\\langle i,j \\rangle} ( ... )"),
    "\\langle": ("⟨i,j⟩: a bond", "A bond of the lattice, each counted once.", "\\langle i,j \\rangle"),
    "\\rangle": ("⟨i,j⟩: a bond", "A bond of the lattice, each counted once.", "\\langle i,j \\rangle"),
    "\\evolve": ("evolve: what to simulate",
                 "The evolution exp(−iHt), by a product formula of the given order with time step δt. The logical "
                 "circuit repeats one step t/δt times.", "\\evolve{t = 1, \\delta t = 0.01, order = 1}"),
    "\\frac": ("a fraction", "A fraction of two numbers.", "\\frac{1}{2}"),
    "X": ("X: the Pauli X on a site", "Acts on the site in the subscript. Paulis side by side act together: X_i X_j is one "
          "two-body term on the bond (i, j).", "X_i X_j"),
    "Y": ("Y: the Pauli Y on a site", "Acts on the site in the subscript. Paulis side by side act together: Y_i Y_j is one "
          "two-body term on the bond (i, j).", "Y_i Y_j"),
    "Z": ("Z: the Pauli Z on a site", "Acts on the site in the subscript. Paulis side by side act together: Z_i Z_j is one "
          "two-body term on the bond (i, j).", "Z_i Z_j"),
    "H": ("H: the Hamiltonian", "A real sum of Pauli products. Each term is a line; click one to see the rotations of the "
          "logical circuit that perform it.", "H = J \\sum_{\\langle i,j \\rangle} ( X_i X_j + ... )"),
    "t": ("t: the evolution time", "How long the system is evolved.", "t = 1"),
    "\\delta t": ("δt: the time step", "The length of one step of the product formula; the circuit has t/δt steps.",
                  "\\delta t = 0.01"),
    "order": ("order: the product formula's order", "1 is the first-order (Lie–Trotter) formula: each layer once a step.",
              "order = 1"),
}
_NOTES_LQ = {
    "LOGICAL": ("LOGICAL: the language's version", "The first line of a logical circuit.", "LOGICAL 1.0;"),
    "use": ("use: the protocol file",
            "Names the QEC protocol file. It defines which instructions exist in this circuit and how each is performed; "
            "nothing else can be written.", 'use "bc42.qec";'),
    "block": ("block: the code blocks", "Declares the code blocks. An instruction acts on a whole block: one logical qubit "
              "cannot be addressed alone.", "block A, B;"),
    "spin": ("spin: the simulated spins", "The Hamiltonian's spins as a register: copies of the Hamiltonian × sites.",
             "spin s[2][6];"),
    "place": ("place: where a spin starts", "Puts a spin on a logical qubit of a block. The checker follows every spin "
              "from here through the shifts.", "place s[c][2*i] at A[3*c + i] for c in 0..2, i in 0..3;"),
    "at": ("at: the logical qubit", "place SPIN at LOGICAL QUBIT.", "place s[0][0] at A[0];"),
    "for": ("for: every value of an index", "Repeats the statement for every value of the index; a..b is a, ..., b−1.",
            "... for c in 0..2, i in 0..3;"),
    "in": ("in: the range of an index", "for INDEX in a..b", "for c in 0..2"),
    "repeat": ("repeat: the Trotter steps", "The body, this many times: one pass is one step of the product formula.",
               "repeat 100 { ... }"),
}
_NOTES_QEC = {
    "QEC": ("QEC: the language's version", "The first line of a protocol file.", "QEC 1.0;"),
    "code": ("code: the error-correcting code", "Declares the code every block is encoded in, in LogicQ's form: its name, "
             "its family and the family's parameters.", "code bc42 as BicycleChain { l = 3; m = 7; ... }"),
    "as": ("as: the code's family", "code NAME as FAMILY", "code bc42 as BicycleChain { ... }"),
    "basis": ("basis: the logical basis", "The logical basis the instructions are stated in. rows: logical qubit r is row r.",
              "basis bc42 : rows;"),
    "protocol": ("protocol: how one logical instruction is performed",
                 "Defines an instruction of the logical circuit: its blocks, then after ; its numbers, then its kind. "
                 "The body is the physical steps.", "protocol cx(A, B) : transversal implements cx A[r], B[r] { ... }"),
    "implements": ("implements: what the protocol claims", "What the body does to the logical qubits (r is every logical "
                   "qubit of a block). It is checked, not trusted.", "implements cx A[r], B[r]"),
    "transversal": ("transversal: one gate on every data qubit", "Checked: every check goes to a product of checks, and "
                    "the logical operators move as the gate says.", "protocol h(A) : transversal"),
    "automorphism": ("automorphism: a symmetry of the code, by movement", "Performed by transport and no gate. Checked: "
                     "the moves keep the code; the logical permutation is computed.", "protocol shift(A; dr, ds) : automorphism"),
    "extraction": ("extraction: a syndrome round", "Checked: every measurement reads one check, all checks are read, "
                   "nothing else is disturbed.", "protocol syndrome(A) : extraction"),
    "star": ("star: a small rotation with no magic-state factory", "Rotate groups of a resource block, post-select, "
             "teleport, repeat until success.", "protocol rz(A; theta) : star"),
    "for": ("for: every element of a set", "Repeats the body for every value: data (q), sites (b, i, j), cells (i, j), "
            "rows (b, i), or a range a..b.", "for q in data { h A.q; }"),
    "in": ("in: the set an index runs over", "for INDEX in SET", "for (i, j) in cells { ... }"),
    "data": ("data: every data qubit of a block", "One index, q.", "for q in data { ... }"),
    "sites": ("sites: every data qubit, by position", "Three indices: (half, row, column).", "for (b, i, j) in sites { ... }"),
    "cells": ("cells: every cell of the code", "Two indices (row, column); a cell has one X check and one Z check.",
              "for (i, j) in cells { ... }"),
    "rows": ("rows: every logical row", "Two indices (half, row); a logical qubit is a row.", "for (b, i) in rows { ... }"),
    "cx": ("cx: CNOT", "A physical CNOT: control, then target.", "cx A.q, B.q;"),
    "h": ("h: Hadamard", "A physical Hadamard.", "h A.q;"),
    "s": ("s: the phase gate S", "A physical S.", "s A.q;"),
    "sdg": ("sdg: S-dagger", "A physical S-dagger.", "sdg A.q;"),
    "x": ("x: Pauli X", "A physical X.", "x A.q;"),
    "z": ("z: Pauli Z", "A physical Z.", "z A.q;"),
    "zrot": ("zrot: a small physical rotation", "exp(−i φ/2 Z...Z) on the listed qubits.",
             "zrot(phi) R.(b, i, 0), R.(b, i, 1), R.(b, i, 2);"),
    "reset": ("reset: prepare |0⟩", "Prepares the qubit in |0⟩.", "reset Z[i, j];"),
    "reset_x": ("reset_x: prepare |+⟩", "Prepares the qubit in |+⟩.", "reset_x X[i, j];"),
    "measure": ("measure: read out in Z", "Measures the qubit in Z, into the named bit.", "measure Z[i, j] -> sz[i, j];"),
    "measure_x": ("measure_x: read out in X", "Measures the qubit in X, into the named bit.", "measure_x X[i, j] -> sx[i, j];"),
    "move": ("move: transport", "What stood at the first place stands at the second. No gate.",
             "move A.(b, i, j) -> A.(b, i + dr, j + ds);"),
    "ancilla": ("ancilla: this protocol's ancilla qubits", "Declares them as registers.", "ancilla X[l, m], Z[l, m];"),
    "block": ("block: a resource block", "A code block the protocol uses for itself and gives back.", "block R;"),
    "let": ("let: a number", "A number, by arithmetic.", "let phi = -2 * atan(root(tan(theta / 2), 3));"),
    "postselect": ("postselect: keep the good runs", "Keeps the run only when these outcomes are all 0.", "postselect sx, sz;"),
    "retry": ("retry: repeat until success", "Runs the protocol again on the rows whose outcome was odd.",
              "retry rz(A; 2 * theta) on odd rows of m;"),
    "on": ("on: which rows are retried", "retry PROTOCOL on odd rows of BITS", "retry rz(A; 2 * theta) on odd rows of m;"),
    "odd": ("odd: an outcome of parity 1", "The rows whose measured bits have odd parity.", "on odd rows of m"),
    "of": ("of: the bits that are read", "on odd rows of BITS", "on odd rows of m"),
    "permute": ("permute: a logical permutation", "implements permute A: the moves permute the logical qubits of A.",
                "implements permute A"),
    "checks": ("checks: the code's checks", "implements measure checks A: every check of A is measured.",
               "implements measure checks A"),
}
_WORD = re.compile(r"(//.*$)|(\"[^\"]*\")|(\d+\.?\d*(?:[eE][-+]?\d+)?)|([A-Za-z_]\w*)|(\s+)|(.)")
_TEX = re.compile(r"(%.*$)|(\\[A-Za-z]+|\\[,;!{}\\])|(\d+\.?\d*)|([XYZ])(?=_)|([A-Za-z]+)|(\s+)|(.)")
_KW_LQ = {"LOGICAL", "use", "block", "spin", "place", "at", "for", "in", "repeat"}
_KW_QEC = {"QEC", "code", "as", "basis", "protocol", "implements", "for", "in", "let", "ancilla", "block", "postselect",
           "retry", "on", "odd", "rows", "of", "data", "sites", "cells", "permute", "checks"}


def paint(lang: str, line: str, instructions=()) -> list[list[str]]:
    """One line as [[class, text], ...]; class "" is plain.  A step's word is a tag, `tg-<kind>`
    (`TAGS`): a logical instruction by its protocol's kind, a physical step by what it does.
    The other classes: com, kw, kind, num, str, tex, sym, pauli.  `instructions` is the logical
    instruction set, {name: protocol kind} (`QecProgram.instructions()` will do)."""
    out: list[list[str]] = []

    def add(cls: str, text: str):
        if out and out[-1][0] == cls and cls in ("", "com"):
            out[-1][1] += text
        else:
            out.append([cls, text])

    if lang == "ham":
        for m in _TEX.finditer(line):
            com, cmd, num, pauli, word, sp, other = m.groups()
            if com:
                add("com", com)
            elif cmd:
                add("tex" if cmd in _NOTES_HAM else "sym", cmd)
            elif num:
                add("num", num)
            elif pauli:
                add("pauli", pauli)
            else:
                add("", word or sp or other)
        return out
    kw = _KW_LQ if lang == "lq" else _KW_QEC
    tag_of = {}
    for name in instructions:
        spec = instructions[name] if isinstance(instructions, dict) else None
        kind = spec.get("kind") if isinstance(spec, dict) else spec
        tag_of[name] = _KIND_TAG.get(kind, "gate")
    # a step's word stands where a statement begins (or is named: `protocol cx`, `implements cx`,
    # `retry rz`); the same letters as a register (`spin s[2][6]`) or in arithmetic (`x*y^2`)
    # are a name, not a step
    prev, start = "", True
    for m in _WORD.finditer(line):
        com, s, num, word, sp, other = m.groups()
        if com:
            add("com", com)
        elif s:
            add("str", s)
            start = False
        elif num:
            add("num", num)
            start = False
        elif word:
            after = line[m.end():].lstrip()[:1]
            named = prev in ("protocol", "retry", "implements")
            step = (start or named) and after not in ("=", "[", "*", "^")
            if lang == "qec" and word in qeclang.KINDS:
                add("kind", word)
            elif word in tag_of and step and (lang == "lq" or after == "(" or named):
                add("tg-" + tag_of[word], word)     # in a protocol file: a protocol's name, where it is defined, named or called
            elif lang == "qec" and word in _GATE_TAG and step:
                add("tg-" + _GATE_TAG[word], word)
            elif word in kw:
                add("kw", word)
            else:
                add("", word)
            prev, start = word, False
        else:
            add("", sp or other)
            if other:
                start = other in "{};"
    return out


# --------------------------------------------------------------------------- the QEC-level program
#
# Between the logical circuit and the protocols stands what the circuit IS on the code: every
# instruction as the operations its protocol performs on whole blocks, the round of error
# correction that ends it written out (`compile.qec_level`).  It is written by the compiler, not
# by hand, in the manner of LogicQ's lowered form: every line leads with the kind of operation it
# is.  A design page shows it above the protocols that define its words, and the machine that
# runs the step is always on one of its lines.

#: the word a line of the QEC-level program leads with -> the tag it is drawn as (none: a word of the grammar)
_LOW_TAG = {**_KIND_TAG, "prepare": "prep", "rotate": "rot", "measure": "meas"}
_NOTES_LOW = {
    "repeat": ("repeat: the Trotter steps", "The lines between the braces are one step of the product formula; the "
               "program is that step, this many times.", "repeat 100 { ... }"),
    "transversal": ("transversal: a logical gate, one physical gate on every data qubit",
                    "The gate named after it, on every logical qubit of the block(s): one physical gate on each data "
                    "qubit, so an error stays where it is. The protocol of that name defines it.", "transversal cx A, B;"),
    "automorphism": ("automorphism: a symmetry of the code, by movement",
                     "The ions of the block move and no gate is applied: the code goes to itself and its logical "
                     "qubits are permuted. The protocol of that name defines the moves.", "automorphism shift(2, 0) A;"),
    "extraction": ("extraction: a round of error correction",
                   "Every check of the block is measured once, by the protocol named after it. A logical circuit never "
                   "writes this line: the protocol of every instruction ends with it, so here it stands after each one.",
                   "extraction syndrome A;"),
    "star": ("star: a small rotation with no magic-state factory",
             "Turns every logical qubit of the block by the angle. The braces hold its steps on the code: a resource "
             "block is prepared and corrected, groups of its qubits are rotated by a small angle, it is corrected "
             "again and post-selected, then teleported onto the block by a transversal cx and a readout; the rows "
             "that read 1 are tried again at twice the angle.", "star rz(0.02) B { ... }"),
    "prepare": ("prepare: a fresh block", "Every data qubit of the block is prepared in the state written: |+⟩ or |0⟩.",
                "prepare |+⟩ B_R;"),
    "rotate": ("rotate: the small physical rotations", "The physical rotation named after it, on groups of the block's "
               "data qubits: this is the one step that is not a Clifford gate. Its angle is computed by the protocol "
               "from the logical angle, and written here to six digits.", "rotate zrot(-0.424405) B_R;"),
    "measure": ("measure: read a whole block", "Every data qubit of the block is read in the basis written, into the "
                "named bits.", "measure Z B_R -> m;"),
    "physical": ("physical: operations the protocol writes out", "Physical operations written in the protocol itself, "
                 "counted by kind.", "physical cx x42 A, B;"),
    "postselect": ("postselect: keep the good runs", "A classical decision, no operation on the ions: the run is kept "
                   "only when these outcomes are all 0.", "postselect sx, sz;"),
    "retry": ("retry: repeat until success", "A classical decision: the protocol named after it runs again, at the "
              "angle written, on the rows whose outcome was odd. A machine programme holds one attempt.",
              "retry rz(0.04) B on odd rows of m;"),
}


def level(st: Stack) -> dict | None:
    """The QEC-level program as a layer of the page: its lines coloured, a note for each of its
    words, the lines where an instruction starts (`starts`), the rounds of error correction that
    end an instruction (`end`: line -> protocol), and its links -- `lq` (logical line -> lines)
    and `qec` (line -> protocol lines: where its protocol writes it, and what it performs)."""
    lvl = st.level()
    if lvl is None:
        return None
    lines, starts, end = [], [], {}
    lq: dict[int, list[int]] = {}
    qec: dict[int, list[int]] = {}
    body = st.lq.body
    last = None
    steps = 0
    for n, (k, depth, s) in enumerate(lvl.rows, 1):
        pad = [["", "  " * depth]] if depth else []
        if k < 0:
            rep = st.lq.lines.get("repeat")
            if rep:
                lq.setdefault(rep, []).append(n)
            lines.append([["kw", "repeat"], ["", " "], ["num", str(st.lq.repeat)], ["", " {"]] if s == "{" else [["", "}"]])
            continue
        lq.setdefault(body[k].line, []).append(n)
        if k != last:
            starts.append(n)
            last = k
        if isinstance(s, str):
            lines.append(pad + [["", s]])
            continue
        steps += 1
        qec[n] = list(s.lines)
        # a number as the circuit writes it; a computed angle to six digits
        said = lambda v: show(v) if len(show(v)) <= 8 else f"{v:.6g}"
        numbers = [x for v in s.numbers for x in (["num", said(v)], ["", ", "])][:-1]
        call = [["name", s.name]] + ([["", "("]] + numbers + [["", ")"]] if numbers else [])
        blocks = ", ".join(s.blocks)
        lead = [["tg-" + _LOW_TAG[s.kind] if s.kind in _LOW_TAG else "kw", s.kind], ["", " "]]
        if s.kind in qeclang.KINDS:
            row = lead + call + [["", f" {blocks}" + (" {" if s.body else ";")]]
            if depth == (1 if st.lq.repeat is not None else 0) and s.kind == "extraction" and len(s.lines) > 1:
                end[n] = s.name
        elif s.kind == "prepare":
            row = lead + [["", ("|+⟩" if s.arg == "+" else "|0⟩") + f" {blocks};"]]
        elif s.kind == "rotate":
            row = lead + call + [["", f" {blocks};"], ["com", f"  // {s.arg} rotations"]]
        elif s.kind == "measure":
            row = lead + [["", f"{s.arg[0]} {blocks} -> {s.arg[1]};"]]
        elif s.kind == "postselect":
            row = lead + [["", ", ".join(s.arg) + ";"]]
        elif s.kind == "retry":
            row = lead + call + [["", f" {blocks} on odd rows of {s.arg};"]]
        else:
            row = lead + [["", ", ".join(f"{g} x{c}" for g, c in s.arg) + f" {blocks};"]]
        lines.append(pad + row)
    words = {w: _note(*n, tag=_LOW_TAG.get(w, "")) for w, n in _NOTES_LOW.items()}
    for name, spec in st.qec.instructions().items():
        words.setdefault(name, _instruction_note(name, spec, st))
    for w in ("zrot",):
        words.setdefault(w, _note(*_NOTES_QEC[w], tag=_GATE_TAG.get(w, "")))
    return {"layer": {"id": "low", "over": "qec", "title": "QEC program", "file": f"{st.lq_file} on {st.qec.code_name}",
                      "sub": f"{steps} operations on the code a step: every instruction as its protocol performs it, "
                             "the round of error correction that ends it written out",
                      "under": "Protocols", "under_sub": f"{st.qec_file}: what each word of the program is, in "
                                                         "physical operations",
                      "lines": lines, "notes": words, "checks": [], "starts": starts,
                      "end": {str(n): name for n, name in end.items()}},
            "lq": lq, "qec": qec}


def _note(title: str, what: str, written: str = "", tag: str = "") -> dict:
    # a title is "word: what it is", shown as the hardware card shows one: "word — what it is"
    return {"t": title.replace(": ", " — ", 1), "d": what, **({"f": written} if written else {}), **({"k": tag} if tag else {})}


def notes(lang: str, st: Stack | None = None) -> dict[str, dict]:
    """{word: {t: title, d: what it means, f: how it is written, k: its tag's kind}} for a layer's
    language.  A logical instruction's note comes from its protocol, a Hamiltonian's parameter's
    from the program."""
    if lang == "ham":
        out = {w: _note(*n) for w, n in _NOTES_HAM.items()}
        if st is not None and st.ham is not None:
            for name, value in st.ham.params.items():
                out.setdefault(name, _note(f"{name.lstrip(chr(92))}: a parameter", "A number the Hamiltonian is written in; "
                                           "this program gives it a value.", f"{name} = {value:g}"))
        return out
    if lang == "qec":
        out = {w: _note(*n, tag=_GATE_TAG.get(w, "")) for w, n in _NOTES_QEC.items()}
        if st is not None and st.qec is not None:
            for name, spec in st.qec.instructions().items():
                # a protocol's own name, where it is defined or called (a physical gate of the same name keeps its note)
                out.setdefault(name, _instruction_note(name, spec, st))
        return out
    out = {w: _note(*n) for w, n in _NOTES_LQ.items()}
    if st is not None and st.qec is not None:
        for name, spec in st.qec.instructions().items():
            out[name] = _instruction_note(name, spec, st)
    return out


_SAID = {"transversal": ("a transversal gate", "The logical gate {g} on every logical qubit of the block(s): one physical "
                         "{g} on every data qubit."),
         "automorphism": ("cyclic movement", "The code's own symmetry, by transport and no gate: the logical qubits are "
                          "permuted."),
         "extraction": ("error correction", "One round of error correction: every check of the block is measured once."),
         "star": ("a small rotation, no magic-state factory", "Turns every logical qubit of the block: rotate groups of a "
                  "resource block, post-select, teleport; repeated until it succeeds.")}


def _instruction_note(name: str, spec: dict, st: Stack) -> dict:
    """A logical instruction's note, from the protocol that defines it."""
    blocks = ", ".join("ABCD"[:spec["blocks"]])
    title, what = _SAID[spec["kind"]]
    return _note(f"{name}: {title}", what.format(g=spec["gate"] or "") + f" Its protocol is at line {spec['line']} of "
                 f"{st.qec_file}: click the line to see it.",
                 name + (f"({', '.join(spec['params'])})" if spec["params"] else "") + f" {blocks};",
                 _KIND_TAG[spec["kind"]])


# --------------------------------------------------------------------------- the Hamiltonian as math

_MATH_DROP = {"\\left", "\\right", "\\bigl", "\\bigr", "\\Bigl", "\\Bigr", "\\big", "\\Big", "\\displaystyle", "\\limits",
              "\\!"}
_MATH_SYM = {"\\langle": "&#10216;", "\\rangle": "&#10217;", "\\cdot": "&middot;", "\\times": "&times;",
             "\\quad": "&emsp;", "\\qquad": "&emsp;&emsp;", "\\,": "&thinsp;", "\\;": "&thinsp;", "\\:": "&thinsp;",
             "\\{": "{", "\\}": "}", "\\\\": " "}
_MATH_TOK = re.compile(r"(\\[A-Za-z]+|\\.)|(\d+\.?\d*)|([A-Za-z]+)|(\s+)|(.)", re.S)


def math_line(line: str, known=()) -> str:
    """One line of a Hamiltonian program as math, in HTML: subscripts set low, Greek letters and
    the sum sign as themselves, a directive (\\lattice, \\evolve) as its name.  A word the page has
    a note for (`known`) carries it as `data-w`, as a painted word does.  The line's own text is
    kept: this is how the program is shown, never what is checked."""
    import html as _h
    from .ham import GREEK
    body, com = line, ""
    cut = re.search(r"(?<!\\)%", line)
    if cut:
        body, com = line[:cut.start()], line[cut.start() + 1:].strip()
    lead = len(body) - len(body.lstrip(" "))
    toks = [m for m in _MATH_TOK.finditer(body.strip())]
    evolve = "\\evolve" in body

    def word(key: str, shown: str, cls: str) -> str:
        w = f' data-w="{_h.escape(key, quote=True)}"' if key in known else ""
        return f'<span class="{cls}"{w}>{shown}</span>'

    def group(i: int) -> tuple[list, int]:
        """The tokens of the brace group that opens at token i, and the index after it."""
        depth, j = 0, i
        while j < len(toks):
            c = toks[j].group(5)
            depth += (c == "{") - (c == "}")
            j += 1
            if depth == 0:
                break
        return list(range(i + 1, j - 1)), j

    def atom(i: int) -> tuple[str, int]:
        """One token (or one brace group) as HTML, and the index after it."""
        m = toks[i]
        cmd, num, name, sp, other = m.groups()
        if sp:
            return " ", i + 1
        if num:
            return f'<span class="ly-t-num">{num}</span>', i + 1
        if other == "{":
            inner, j = group(i)
            return run(inner), j
        if other in ("_", "^") and i + 1 < len(toks):
            k = i + 1
            while k < len(toks) and toks[k].group(4):
                k += 1
            if k >= len(toks):
                return "", k
            h, j = atom(k)
            return ("<sub>" if other == "_" else "<sup>") + h + ("</sub>" if other == "_" else "</sup>"), j
        if other:
            return {"-": "&minus;", "}": ""}.get(other, _h.escape(other)), i + 1
        if cmd:
            if cmd in _MATH_DROP:
                return "", i + 1
            if cmd in ("\\lattice", "\\qubits", "\\evolve"):
                # a directive: its name, then its arguments without their braces
                parts, j = [], i + 1
                while j < len(toks) and (toks[j].group(5) == "{" or toks[j].group(4)):
                    if toks[j].group(4):
                        j += 1
                        continue
                    inner, j = group(j)
                    parts.append(run(inner).strip())
                nums = all(re.fullmatch(r'<span class="ly-t-num">[\d.]+</span>', p) for p in parts[1:]) and len(parts) > 2
                args = (parts[0] + " " + " &times; ".join(parts[1:])) if nums else " ".join(parts)
                return word(cmd, cmd[1:], "ly-t-kw") + " " + args, j
            if cmd == "\\sum":
                return word(cmd, "&Sigma;", "ly-m-sum"), i + 1
            if cmd == "\\frac":
                a, j = group(i + 1) if i + 1 < len(toks) and toks[i + 1].group(5) == "{" else ([], i + 1)
                b, j = group(j) if j < len(toks) and toks[j].group(5) == "{" else ([], j)
                return f"({run(a)})/({run(b)})", j
            if cmd in _MATH_SYM:
                return word(cmd, _MATH_SYM[cmd], "ly-m-sym") if cmd in known else _MATH_SYM[cmd], i + 1
            if cmd[1:] in GREEK:
                # \delta t, in an \evolve: one name
                if evolve and cmd == "\\delta":
                    k = i + 1
                    while k < len(toks) and toks[k].group(4):
                        k += 1
                    if k < len(toks) and toks[k].group(3) == "t":
                        return word("\\delta t", "&delta;<i>t</i>", "ly-m-var"), k + 1
                return word(cmd, f"&{cmd[1:]};", "ly-m-var"), i + 1
            return _h.escape(cmd), i + 1
        # a name: a Pauli, the Hamiltonian, a word of \evolve, a parameter or an index
        if name in ("X", "Y", "Z") and i + 1 < len(toks) and toks[i + 1].group(5) == "_":
            return word(name, name, "ly-t-pauli"), i + 1
        key = name if evolve or name not in ("t", "order") else ""      # t and order are \\evolve's words
        if len(name) > 1:
            return word(key, _h.escape(name), "ly-m-word"), i + 1
        return word(key, f"<i>{name}</i>", "ly-m-var"), i + 1

    def run(idx: list) -> str:
        out, k = [], 0
        idx = list(idx)
        while k < len(idx):
            h, j = atom(idx[k])
            out.append(h)
            k += 1
            while k < len(idx) and idx[k] < j:
                k += 1
        return re.sub(r" +", " ", "".join(out))

    html_ = run(range(len(toks))).strip()
    if com:
        html_ += ("&emsp;" if html_ else "") + f'<span class="ly-t-com">{_h.escape(com)}</span>'
    return ("&nbsp;" * lead) + html_


# --------------------------------------------------------------------------- written out, and as a flow

def _letter(p: str) -> str:
    """A Pauli letter, with the card the Hamiltonian's text gives it (`data-w`)."""
    return f'<span class="ly-t-pauli" data-w="{p}">{p}</span>'


def _product(t) -> str:
    """A Pauli product as math: X<sub>0</sub>X<sub>1</sub>."""
    return "".join(f"{_letter(p)}<sub>{q}</sub>" for q, p in t.paulis)


def _sum(terms) -> tuple[str, str]:
    """(sign, math) of a sum of Pauli products with their numbers: a number all of them share
    stands once, in front; a number 1 is not written."""
    def num(c: float) -> str:
        return "" if abs(abs(c) - 1) < 1e-12 else show(abs(c)) + "&#8239;"
    first = terms[0].coef
    if all(abs(x.coef - first) < 1e-12 for x in terms):
        body = " + ".join(_product(x) for x in terms)
        n = num(first)
        return ("&minus;" if first < 0 else "+"), (f"{n}({body})" if n and len(terms) > 1 else n + body)
    out = num(first) + _product(terms[0])
    for x in terms[1:]:
        out += (" &minus; " if x.coef < 0 else " + ") + num(x.coef) + _product(x)
    return ("&minus;" if first < 0 else "+"), out


def _performed(st: Stack) -> dict[int, list[int]]:
    """{line of a logical rotation: the Hamiltonian terms it performs}, as `logical.verify` found
    them: a rotation only, not the Cliffords and shifts around it."""
    if st.lq is None or st.qec is None:
        return {}
    ins = st.qec.instructions()
    out: dict[int, list[int]] = {}
    for i in st.lq.written():
        if ins.get(i.name, {}).get("kind") == "star" and i.line in st.report.links:
            out[i.line] = list(st.report.links[i.line])
    return out


def concrete(st: Stack) -> dict | None:
    """The Hamiltonian written out on its lattice: every Pauli product with its number.  A row
    is one layer of the product formula (products on disjoint spins with one Pauli pattern); `lq`
    is the line of the logical rotation that performs the row, where the circuit has one."""
    h = st.ham
    if h is None or not h.terms:
        return None
    performed = _performed(st)
    rows = []
    for L in h.layers():
        terms = [h.terms[k] for k in L.terms]
        sign, math = _sum(terms)
        line = next((ln for ln, ts in sorted(performed.items()) if set(ts) & set(L.terms)), None)
        rows.append({"sign": sign, "math": math, "terms": len(terms), "letters": L.letters, "group": L.group + 1,
                     "line": terms[0].line, **({"lq": line} if line else {})})
    return {"spins": h.n, "terms": len(h.terms), "rows": rows,
            **({"offset": show(h.offset)} if abs(h.offset) > 1e-12 else {})}


def _blocks_text(instances, declared: dict) -> str:
    """Block instances as a circuit writes them, an array's run folded: A[0], A[1], A[2] -> A[0..2]."""
    out = []
    for name, n in declared.items():
        if n is None:
            if name in instances:
                out.append(name)
            continue
        got = sorted(k for k in range(n) if f"{name}[{k}]" in instances)
        a = 0
        while a < len(got):
            b = a
            while b + 1 < len(got) and got[b + 1] == got[b] + 1:
                b += 1
            out.append(f"{name}[{got[a]}]" if a == b else f"{name}[{got[a]}..{got[b]}]")
            a = b + 1
    return ", ".join(out)


#: how many products of a block the diagram writes out; the row of the written-out Hamiltonian
#: that the block lights has all of them
FLOW_TERMS = 6


def flow(st: Stack, here=()) -> dict | None:
    """The evolution circuit, block by block: what the logical circuit does, in order.

    Read from the logical circuit alone, by the kind each instruction has in the protocol file.
    A block is a run of rotations with what stands around it: the Cliffords and shifts before
    it, and after it those that undo them (`logical.verify` pairs an instruction with the one
    that undoes it).  It is titled by the Hamiltonian terms `logical.verify` found it performs.
    What is left after the last rotation is a block of gates or of movement.  A `repeat` is a
    frame around its blocks.  So the diagram follows the circuit, whatever scheme compiled it.
    Error correction is not a block: it is not written in a logical circuit, every instruction
    ends with it (`correct` names the protocol when every instruction of the circuit does).

    A block is {tag, title, short, sub, lines, line, wires, steps} and for a rotation {math, more,
    angle, key}; `short` and `sub` are what its box in the circuit says (the Pauli pattern and the
    angle, an instruction's name and numbers), `title` the same in full;
    `tag` is one of `TAGS`, `lines` the logical lines it stands for, `line` the one a click goes
    to, `wires` the code blocks it acts on, `steps` its instructions in order as [tag, name], `ops`
    the same one by one as [tag, name, wires, how many in a row] for a block drawn gate by gate.
    A wire is a declared block; an array of blocks is one wire.  `key` are the lines of the
    rotations themselves: what a block is linked by (the Cliffords and shifts around a rotation
    are linked to every rotation they enclose, in this block or in a later one).
    `here` are the logical lines whose instructions hold what the page's machine programme executes."""
    lq, h = st.lq, st.ham
    if lq is None or st.qec is None or not lq.body:
        return None
    ins = st.qec.instructions()
    wires = list(lq.blocks)
    wire_of = lambda inst: inst.split("[")[0]
    performed = _performed(st)
    here = set(here)
    blocks: list[dict] = []
    run: list = []

    def text(i) -> str:
        return i.name + (f"({', '.join(show(x) for x in i.numbers)})" if i.numbers else "") + " " + _blocks_text(set(i.blocks), lq.blocks)

    def block(items: list, tag: str, title: str, **more) -> dict:
        steps: list[list[str]] = []
        for i in items:
            step = [_KIND_TAG.get(ins.get(i.name, {}).get("kind"), ""), i.name]
            if not steps or steps[-1] != step:
                steps.append(step)
        # the same, instruction by instruction, for a block drawn gate by gate: the wires each
        # acts on in the order it names them (a two-block gate: control, then target), and how
        # many in a row act on the same wires (cx A[1], A[2]; cx A[3], A[4]; ... is one, x3)
        ops: list[list] = []
        for i in items:
            op = [_KIND_TAG.get(ins.get(i.name, {}).get("kind"), ""), i.name,
                  list(dict.fromkeys(wire_of(b) for b in i.blocks if wire_of(b) in lq.blocks)), 1]
            if ops and ops[-1][:3] == op[:3]:
                ops[-1][3] += 1
            else:
                ops.append(op)
        lines = sorted({i.line for i in items})
        on = [w for w in wires if any(wire_of(b) == w for i in items for b in i.blocks)]
        return {"tag": tag, "title": title, "lines": lines, "line": more.pop("line", lines[0]), "wires": on,
                "steps": steps, "ops": ops, **({"here": True} if here & set(lines) else {}), **more}

    def close():
        if not run:
            return
        rots = [i for i in run if ins.get(i.name, {}).get("kind") == "star"]
        if rots:
            idx: list[int] = []
            for i in rots:
                idx += [k for k in performed.get(i.line, []) if k not in idx]
            terms = [h.terms[k] for k in idx] if h is not None else []
            letters = list(dict.fromkeys(x.letters for x in terms))
            more = {"line": rots[0].line, "key": sorted({i.line for i in rots}), "angle": ", ".join(dict.fromkeys(show(i.numbers[0]) for i in rots if i.numbers))}
            if terms:
                sign, math = _sum(terms[:FLOW_TERMS])
                more.update(math=("&minus;" if sign != "+" else "") + math, more=max(0, len(terms) - FLOW_TERMS), terms=len(terms))
            pattern = " ".join("".join(_letter(p) for p in x) for x in letters)
            blocks.append(block(run, "rot", (pattern + " rotations") if letters else "rotations",
                                short=pattern or rots[0].name, sub=more["angle"], **more))
        else:
            kinds = {ins.get(i.name, {}).get("kind") for i in run}
            tag = "move" if kinds == {"automorphism"} else "gate"
            title = "; ".join(text(i) for i in run[:2]) + (" &hellip;" if len(run) > 2 else "")
            blocks.append(block(run, tag, title, short=run[0].name + (" &hellip;" if len(run) > 1 else ""),
                                sub=f"({', '.join(show(x) for x in run[0].numbers)})" if run[0].numbers else ""))
        run.clear()

    def cut(body: list, spans: list) -> list[dict]:
        """A part of the circuit as blocks: a rotation layer with what is undone around it."""
        at = len(blocks)
        star = [ins.get(i.name, {}).get("kind") == "star" for i in body]
        undoes = {b: a for a, b in spans}                                # a closer -> the instruction it undoes
        start = 0
        while start < len(body):
            j = start
            while j < len(body) and not star[j]:
                j += 1
            if j < len(body):
                while j < len(body) and star[j]:
                    j += 1
                while j < len(body) and not star[j] and undoes.get(j, -1) >= start:
                    j += 1
            run.extend(body[start:j])
            close()
            start = j
        out = blocks[at:]
        del blocks[at:]
        return out

    # a merged formula (`first { } repeat N { } last { }`): the two ends are drawn once, around the repeat
    ends_of = getattr(st.report, "parts", {})
    before = cut(lq.first, ends_of.get("first", {}).get("spans", []))
    after = cut(lq.last, ends_of.get("last", {}).get("spans", []))
    blocks.extend(cut(lq.body, getattr(st.report, "spans", [])))

    nodes: list[dict] = []
    if lq.spins is not None and lq.places:
        name, copies, sites = lq.spins
        lines = sorted({pl[4] for pl in lq.places})
        nodes.append({"tag": "prep", "title": f"place {copies} &times; {sites} spins" if copies > 1 else f"place {sites} spins",
                      "short": "place", "sub": f"{copies}&times;{sites}" if copies > 1 else str(sites),
                      "note": "each spin on a logical qubit of its own", "lines": lines, "line": lines[0], "wires": wires, "steps": []})
    if lq.repeat:
        note = ""
        if h is not None and h.evolve:
            note = f"one step: &delta;t = {show(h.evolve['dt'])}, to t = {show(h.evolve['t'])}"
        nodes += before
        nodes.append({"tag": "repeat", "count": lq.repeat, "line": lq.lines.get("repeat", blocks[0]["line"]),
                      "note": note, "body": blocks})
        nodes += after
    else:
        nodes += blocks
    heads = [{"name": w, "label": w if lq.blocks[w] is None else f"{w}[0..{lq.blocks[w] - 1}]"} for w in wires]
    ends = [ins.get(i.name, {}).get("correct") or [] for i in lq.written()]
    return {"under": "ham", "wires": heads, "nodes": nodes, "blocks": len(blocks),
            **({"correct": ", ".join(sorted({n for e in ends for n in e}))} if all(ends) else {}),
            **({"order": h.evolve.get("order", 1)} if h is not None and h.evolve else {})}


# --------------------------------------------------------------------------- what a page shows

def payload(st: Stack, circuit: list | None = None, *, compiled: str = "syndrome",
            machine: str = "", op_ids: list[int] | None = None, note: str = "", step: dict | None = None) -> dict:
    """The layers of a design page (`render_html(layers=...)`).

    `circuit` is the circuit the page's machine programme was compiled from, as (name, qubits)
    per operation: with it, each circuit operation is linked to its protocol line, and the
    instructions that hold the protocol it was compiled from (`compiled`: the round of error
    correction that ends them) are `here`.  `op_ids` are the
    operations' own numbers where they are not 0, 1, 2, ... (a certificate's `circuit_ops`);
    `note` is one line of HTML above the columns.

    `step` says the machine programme is one whole step of the logical circuit, not a round:
    {"registers": [[name, size], ...]}, the compiled circuit's registers in its order.  Then every
    circuit operation is linked to its logical line and its protocol lines (`step_links`), every
    instruction of the step is `here`, and the answer's `step` holds the links.  Texts that are no
    longer what was compiled (edited since) keep their checks and lose the links: `step.on` is
    False and the page says the animation is not theirs."""
    ins = st.qec.instructions() if st.qec is not None else {}
    texts = st.texts
    layers = []
    checks: dict[str, list] = {"ham": [], "lq": [], "qec": []}
    for layer, line, col, reason in st.errors:
        checks[layer].append({"ok": False, "claim": "the text is read", "how": reason, "line": line})
    if st.ham is not None:
        h = st.ham
        checks["ham"].append({"ok": True, "claim": f"a real sum of {len(h.terms)} Pauli products on {h.n} spins",
                              "how": "every coefficient is real after the Paulis on one site are multiplied", "line": h.lines["H"]})
        Ls = h.layers()
        checks["ham"].append({"ok": True, "claim": f"the product formula has {len(Ls)} layers, each of terms on disjoint spins",
                              "how": (f"the {h.parts} parts of H in the order written, each split into layers by the spins its "
                                      "terms share and by Pauli letters" if h.parts
                                      else "the lattice's bond colouring, split by Pauli letters"),
                              "line": h.lines.get("evolve", h.lines["H"])})
    for f in st.report.findings:
        checks["lq"].append({"ok": f.ok, "claim": f.claim, "how": f.how, "line": f.line})
    for f in st.qec_findings:
        checks["qec"].append({"ok": f.ok, "claim": (f"{f.protocol}: " if f.protocol else "") + f.claim, "how": f.how, "line": f.line})

    # links between neighbouring layers, by line
    lq_ham: dict[int, list[int]] = {}
    if st.ham is not None:
        for ln, terms in st.report.links.items():
            lq_ham[ln] = sorted({st.ham.terms[t].line for t in terms})
    lq_qec: dict[int, list[int]] = {}
    here: list[int] = []
    if st.lq is not None and st.qec is not None:
        for i in st.lq.written():
            p = st.qec.protocols.get(i.name)
            if p:
                lq_qec.setdefault(i.line, [])
                if p.line not in lq_qec[i.line]:
                    lq_qec[i.line].append(p.line)
                if compiled in ins.get(i.name, {}).get("correct", ()) and i.line not in here:
                    here.append(i.line)
    op_qec: dict[str, int] = {}
    linked = None
    if step is not None:
        linked = step_links(st, circuit or [], step.get("registers") or [])
        linked["registers"] = [list(r) for r in step.get("registers") or []]
        if not linked["on"]:
            note = ("These texts are not the ones the machine's programme was compiled from (" + linked["why"]
                    + "): they are checked here, and the animation stays the published step's.")
        here = sorted({i.line for i in st.lq.body}) if linked["on"] else []
        if linked["on"]:
            checks["lq"].append({"ok": True, "claim": "the machine's programme was compiled from one step of this circuit",
                                 "how": f"{linked['ops']:,} operations, in the same order on the same ions",
                                 "line": st.lq.lines.get("repeat", st.lq.body[0].line)})
    elif circuit is not None and st.qec is not None and compiled in st.qec.protocols:
        at, found = align(st.qec, [(c[0], tuple(c[1])) for c in circuit], compiled)
        ids = op_ids if op_ids is not None else range(len(at))
        op_qec = {str(i): ln for i, ln in zip(ids, at) if ln}
        for f in found:
            checks["qec"].append({"ok": f.ok, "claim": f"{f.protocol}: {f.claim}", "how": f.how, "line": f.line})
    for key, title in LAYERS:
        text = texts[key]
        file = {"ham": st.ham_file, "lq": st.lq_file, "qec": st.qec_file}[key]
        words = notes(key, st)
        layers.append({"id": key, "title": title, "file": file,
                       "lines": [paint(key, ln, ins) for ln in text.split("\n")],
                       "notes": words, "checks": checks[key],
                       # the Hamiltonian is read as math; its text is what Edit shows
                       **({"math": [math_line(ln, words) for ln in text.split("\n")]} if key == "ham" else {})})
        if key == "ham":
            written = concrete(st)
            if written:
                layers[-1]["concrete"] = written
    links = {"lq:ham": {str(k): v for k, v in lq_ham.items()},
             "lq:qec": {str(k): v for k, v in lq_qec.items()}}
    # the logical circuit on the code: drawn over the protocols, linked to the circuit above it
    # and to the protocol lines below it
    low = level(st)
    if low is not None:
        layers.append(low["layer"])
        links["lq:low"] = {str(k): v for k, v in low["lq"].items()}
        links["low:qec"] = {str(k): v for k, v in low["qec"].items()}
    # a protocol's lines, so a logical line can light its whole protocol
    spans = {p.name: [p.line, p.end] for p in st.qec.protocols.values()} if st.qec is not None else {}
    diagram = flow(st, here)
    return {"v": 1, "layers": layers, "links": links, **({"flow": diagram} if diagram else {}),
            "protocols": spans, "op_qec": op_qec, "compiled": compiled, "here": here, "machine": machine,
            **({"step": linked} if linked is not None else {}), **({"note": note} if note else {})}
