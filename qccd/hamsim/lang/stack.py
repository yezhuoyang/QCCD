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

so nothing on a page is linked by a comment or by hand.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from . import compile as comp, ham as hamlang, logical, qec as qeclang
from .lex import LangError

__all__ = ["Stack", "load", "align", "payload", "paint", "LAYERS", "PROGRAMS"]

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


def circuit_ops(qasm: str, lines: list[int] | None = None) -> list[tuple[str, tuple[int, ...]]]:
    """(name, qubits) of every operation of a flat OpenQASM 2 circuit on one register, in order.
    `lines`, when given, receives each operation's line number (from 1)."""
    out = []
    for no, line in enumerate(qasm.splitlines(), 1):
        m = _QASM_OP.match(line)
        if not m or m.group(1) in ("OPENQASM", "include", "qreg", "creg", "barrier"):
            continue
        out.append((m.group(1), tuple(int(x) for x in re.findall(r"q\[(\d+)\]", m.group(2).split("->")[0]))))
        if lines is not None:
            lines.append(no)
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
    return lines, [qeclang.Finding(protocol, f"the circuit the machine was compiled from is this protocol, operation by operation",
                                   ok, how, p.line)]


# --------------------------------------------------------------------------- colour and notes

_NOTES_HAM = {
    "\\lattice": "The sites and their bonds: ring{N}, chain{N}, torus{Lx}{Ly}, grid{Lx}{Ly} or graph{n}{edges}.",
    "\\qubits": "Sites with no lattice: every term is written out.",
    "\\sum": "A sum. \\sum_{\\langle i,j \\rangle} runs over the lattice's bonds, \\sum_i over its sites, \\sum_{i<j} over every pair. "
             "It takes the product that follows it.",
    "\\langle": "⟨i,j⟩: a bond of the lattice, each counted once.",
    "\\rangle": "⟨i,j⟩: a bond of the lattice, each counted once.",
    "\\evolve": "What to simulate: e^(-iHt), by a product formula of the given order with time step δt.",
    "\\frac": "A fraction of two numbers.",
    "X": "The Pauli X on the site in the subscript.", "Y": "The Pauli Y on the site in the subscript.",
    "Z": "The Pauli Z on the site in the subscript.", "H": "The Hamiltonian: a real sum of Pauli products.",
}
_NOTES_LQ = {
    "LOGICAL": "The language's version.", "use": "The protocol file: it defines which instructions exist and how each is performed.",
    "block": "Code blocks. An instruction acts on a whole block: one logical qubit cannot be addressed.",
    "spin": "The simulated spins: copies of the Hamiltonian x sites.",
    "place": "Where a spin starts: which logical qubit of which block holds it.",
    "at": "place SPIN at LOGICAL QUBIT.", "for": "Repeat the statement for every value of the index (a..b is a, ..., b-1).",
    "in": "for INDEX in a..b", "repeat": "The Trotter steps: the body, this many times.",
}
_NOTES_QEC = {
    "QEC": "The language's version.", "code": "The code, in LogicQ's `code NAME as FAMILY { ... }` form.",
    "as": "code NAME as FAMILY", "basis": "The logical basis the instructions are stated in. rows: logical qubit r is row r.",
    "protocol": "How one logical instruction is performed: its blocks, then after ; its numbers.",
    "implements": "What the protocol does to the logical qubits (r is every logical qubit of a block). It is checked, not trusted.",
    "transversal": "One physical gate on every data qubit. Checked: every check goes to a product of checks, and the logical operators move as the gate says.",
    "automorphism": "A symmetry of the code performed by moving qubits: transport, no gate. Checked: the moves keep the code; the logical permutation is computed.",
    "extraction": "A syndrome round. Checked: every measurement reads one check, all are read, nothing else is disturbed.",
    "star": "A small rotation with no magic-state factory: rotate groups of a resource block, post-select, teleport, repeat until success.",
    "for": "Repeat for every value: data (q), sites (b, i, j), cells (i, j), rows (b, i), or a range a..b.",
    "in": "for INDEX in SET", "data": "Every data qubit of a block.", "sites": "Every data qubit as (half, row, column).",
    "cells": "Every cell (row, column): one X check and one Z check each.", "rows": "Every logical row (half, row).",
    "cx": "CNOT: control, target.", "h": "Hadamard.", "s": "The phase gate S.", "sdg": "S-dagger.",
    "zrot": "exp(-i phi/2 Z...Z) on a few qubits: a small physical rotation.",
    "reset": "Prepare |0>.", "reset_x": "Prepare |+>.", "measure": "Measure in Z.", "measure_x": "Measure in X.",
    "move": "Transport: what stood at the first place stands at the second. No gate.",
    "ancilla": "This protocol's ancilla qubits, as a register.", "let": "A number, by arithmetic.",
    "postselect": "Keep the run only when these outcomes are all 0.",
    "retry": "Repeat until success: run the protocol again on the rows whose outcome was odd.",
    "permute": "implements permute A: the moves permute the logical qubits of A.", "checks": "implements measure checks A.",
}
_WORD = re.compile(r"(//.*$)|(\"[^\"]*\")|(\d+\.?\d*(?:[eE][-+]?\d+)?)|([A-Za-z_]\w*)|(\s+)|(.)")
_TEX = re.compile(r"(%.*$)|(\\[A-Za-z]+|\\[,;!{}\\])|(\d+\.?\d*)|([XYZ])(?=_)|([A-Za-z]+)|(\s+)|(.)")
_KW_LQ = {"LOGICAL", "use", "block", "spin", "place", "at", "for", "in", "repeat"}
_KW_QEC = {"QEC", "code", "as", "basis", "protocol", "implements", "for", "in", "let", "ancilla", "block", "postselect",
           "retry", "on", "odd", "rows", "of", "data", "sites", "cells", "permute", "checks"}
_GATES = {"cx", "h", "s", "sdg", "x", "z", "zrot", "reset", "reset_x", "measure", "measure_x", "move"}
_NOTES_QASM = {
    "OPENQASM": "The circuit language's version.", "include": "The standard gate library.",
    "qreg": "The qubits: the block's data qubits first, then one ancilla per check.",
    "creg": "The classical bits the measurements write.",
    "cx": "CNOT: control, target.", "h": "Hadamard.", "reset": "Prepare |0>.", "measure": "Measure in Z, into a classical bit.",
    "barrier": "A layer boundary: no operation.",
}
_KW_QASM = {"OPENQASM", "include", "qreg", "creg", "barrier"}


def paint(lang: str, line: str, instructions=()) -> list[list[str]]:
    """One line as [[class, text], ...]; class "" is plain.  The classes: com, kw, op (a logical
    instruction), gate (a physical step), kind, num, str, tex, pauli."""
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
    kw = {"lq": _KW_LQ, "qasm": _KW_QASM}.get(lang, _KW_QEC)
    prev = ""
    for m in _WORD.finditer(line):
        com, s, num, word, sp, other = m.groups()
        if com:
            add("com", com)
        elif s:
            add("str", s)
        elif num:
            add("num", num)
        elif word:
            if lang == "qec" and word in qeclang.KINDS:
                add("kind", word)
            elif word in instructions and (lang == "lq" or line[m.end():m.end() + 1] == "(" or prev in ("protocol", "retry", "implements")):
                add("op", word)             # in a protocol file: a protocol's name, where it is defined, named or called
            elif lang in ("qec", "qasm") and word in _GATES:
                add("gate", word)
            elif word in kw:
                add("kw", word)
            else:
                add("", word)
            prev = word
        else:
            add("", sp or other)
    return out


def notes(lang: str, st: Stack | None = None) -> dict[str, str]:
    """{word: note} for a layer's language; a logical instruction's note comes from its protocol."""
    if lang == "ham":
        return dict(_NOTES_HAM)
    if lang == "qec":
        return dict(_NOTES_QEC)
    if lang == "qasm":
        return dict(_NOTES_QASM)
    out = dict(_NOTES_LQ)
    if st is not None and st.qec is not None:
        said = {"transversal": "the logical gate {g} on every logical qubit of the block(s): one physical {g} on every data qubit",
                "automorphism": "cyclic movement: the code's own symmetry, by transport and no gate; the logical qubits are permuted",
                "extraction": "one round of error correction: every check of the block is measured once",
                "star": "a small rotation of every logical qubit of the block, with no magic-state factory: rotate groups of "
                        "a resource block, post-select, teleport; repeated until it succeeds"}
        for name, spec in st.qec.instructions().items():
            shape = name + (f"({', '.join(spec['params'])})" if spec["params"] else "") + " " + ", ".join("ABCD"[:spec["blocks"]])
            out[name] = f"{shape} · {spec['kind']}: " + said[spec["kind"]].format(g=spec["gate"] or "") + \
                        f". Protocol at line {spec['line']} of {st.qec_file}."
    return out


# --------------------------------------------------------------------------- what a page shows

def payload(st: Stack, circuit: list[tuple[str, tuple[int, ...]]] | None = None, *, compiled: str = "syndrome",
            machine: str = "", op_ids: list[int] | None = None, note: str = "", gates: str | None = None,
            gates_file: str = "syndrome.qasm") -> dict:
    """The layers of a design page (`render_html(layers=...)`) or of an entry's own page.

    `circuit` is the circuit the page's machine programme was compiled from, as (name, qubits)
    per operation: with it, each circuit operation is linked to its protocol line, and the
    instruction it lowers (`compiled`) is marked in the logical circuit.  `op_ids` are the
    operations' own numbers where they are not 0, 1, 2, ... (a certificate's `circuit_ops`);
    `note` is one line of HTML above the columns.  `gates` is a circuit's own text (OpenQASM):
    it then stands as a fourth layer, each operation linked to its protocol line -- for a page
    that has no circuit listing of its own."""
    ins = tuple(st.qec.instructions()) if st.qec is not None else ()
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
                              "how": "the lattice's bond colouring, split by Pauli letters", "line": h.lines.get("evolve", h.lines["H"])})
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
        for i in st.lq.body:
            p = st.qec.protocols.get(i.name)
            if p:
                lq_qec.setdefault(i.line, [])
                if p.line not in lq_qec[i.line]:
                    lq_qec[i.line].append(p.line)
                if i.name == compiled and i.line not in here:
                    here.append(i.line)
    op_qec: dict[str, int] = {}
    if circuit is not None and st.qec is not None and compiled in st.qec.protocols:
        at, found = align(st.qec, circuit, compiled)
        ids = op_ids if op_ids is not None else range(len(at))
        op_qec = {str(i): ln for i, ln in zip(ids, at) if ln}
        for f in found:
            checks["qec"].append({"ok": f.ok, "claim": f"{f.protocol}: {f.claim}", "how": f.how, "line": f.line})
    for key, title in LAYERS:
        text = texts[key]
        file = {"ham": st.ham_file, "lq": st.lq_file, "qec": st.qec_file}[key]
        layers.append({"id": key, "title": title, "file": file,
                       "lines": [paint(key, ln, ins) for ln in text.split("\n")],
                       "notes": notes(key, st), "checks": checks[key]})
    links = {"lq:ham": {str(k): v for k, v in lq_ham.items()},
             "lq:qec": {str(k): v for k, v in lq_qec.items()}}
    if gates is not None and st.qec is not None and compiled in st.qec.protocols:
        at_line: list[int] = []
        at, found = align(st.qec, circuit_ops(gates, at_line), compiled)
        links["gates:qec"] = {str(no): [ln] for no, ln in zip(at_line, at) if ln}
        layers.append({"id": "gates", "title": "Gates", "file": gates_file,
                       "lines": [paint("qasm", ln) for ln in gates.split("\n")], "notes": notes("qasm"),
                       "checks": [{"ok": f.ok, "claim": f.claim, "how": f.how, "line": 0} for f in found]})
    # a protocol's lines, so a logical line can light its whole protocol
    spans = {p.name: [p.line, p.end] for p in st.qec.protocols.values()} if st.qec is not None else {}
    return {"v": 1, "layers": layers, "links": links,
            "protocols": spans, "op_qec": op_qec, "compiled": compiled, "here": here, "machine": machine,
            **({"note": note} if note else {})}
