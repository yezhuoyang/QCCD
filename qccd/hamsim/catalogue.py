"""The Fault-tolerant Hamiltonian Simulation catalogue: forms, concrete Hamiltonians, co-designs.

A **form** is a family of Hamiltonians (the Heisenberg/XXZ nearest-neighbour model).  A
**concrete Hamiltonian** fixes the form's lattice, size and couplings.  A **co-design** simulates
one concrete Hamiltonian: an algorithm (a product formula), an encoding of its spins into the
logical qubits of code blocks, the code, the logical operations the code realises the
algorithm with, and, once compiled, a machine.

A co-design is written as programs, one per layer (docs/hamsim-languages.md), kept as files in
`qccd/hamsim/programs/`:

    the Hamiltonian     <instance>.ham     LaTeX-style: the lattice, H, what to simulate
    the logical circuit <entry>.lq         QASM-style, in the instructions of the code
    the QEC protocols   <code>.qec         the code, and how each logical instruction is performed

and below them the gates (OpenQASM) and the machine programme the compiler writes.  `judge` reads
the texts and runs every check between them (`qccd.hamsim.lang`): nothing about an entry is
stated in Python that its texts do not say.

Every entry is judged layer by layer (docs/hamsim.md): each layer has checks that pass or fail,
and numbers, each tagged with its kind --

    concrete   computed here from the entry's own texts
    composed   computed from concrete numbers by the formula the entry states
    quoted     a published figure, with its source

An entry is listed only when every check passes.  Unpublished entries come from a private folder
that is never part of the repository (`PRIVATE`); they are marked `restricted` and published only
to members (qccd/site/access.py).
"""
from __future__ import annotations

import importlib.util
import math
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Callable

from . import hamiltonian as hm, star
from .bicycle import BicycleChain, code_42_6_6
from .lang import stack as lstack

ROOT = Path(__file__).resolve().parents[2]
#: unpublished entries: a folder kept out of the repository, read when it is there
PRIVATE = ROOT / "hamsim-private" / "catalogue.py"

KINDS = ("concrete", "composed", "quoted")
P_PHYS = 1e-3           # the physical error rate the composed error columns are stated at


# --------------------------------------------------------------------------- the data

@dataclass(frozen=True)
class Form:
    id: str
    title: str
    formula: str        # HTML
    about: str


@dataclass(frozen=True)
class Instance:
    """A concrete Hamiltonian: a form with its lattice and couplings fixed."""
    id: str
    form: str
    title: str
    build: Callable[[], hm.Hamiltonian] | None
    about: str = ""
    ham: str | None = None              # its program, a file of qccd/hamsim/programs/

    @cached_property
    def program(self):
        """The Hamiltonian's program, read (`qccd.hamsim.lang.ham`); None without one."""
        from .lang import ham as hamlang
        return hamlang.parse(lstack.read(self.ham)) if self.ham else None

    @cached_property
    def h(self) -> hm.Hamiltonian:
        return self.build() if self.build else bond_model(self.title, self.program)


def bond_model(name: str, prog) -> hm.Hamiltonian:
    """A program's Hamiltonian as the dense-matrix module holds one: its terms, and its two-site
    supports grouped as the product formula groups them."""
    groups: dict[int, list] = {}
    for L in prog.layers():
        for k in L.terms:
            b = prog.terms[k].sites
            if len(b) == 2 and b not in groups.setdefault(L.group, []):
                groups[L.group].append(b)
    gs = [groups[g] for g in sorted(groups)]
    coef = {t.letters: t.coef for t in reversed(prog.terms)}
    J = coef.get("XX", prog.terms[0].coef)
    h = hm.Hamiltonian(name, prog.n, [(t.coef, t.dense(prog.n)) for t in prog.terms], [b for g in gs for b in g], gs,
                       coef.get("ZZ", J) / J if J else 1.0, J)
    return h


@dataclass
class Number:
    id: str
    title: str
    value: float | int | str | None
    unit: str
    kind: str                       # concrete | composed | quoted
    better: str | None = None       # "low" | "high" | None (not a ranking column)
    how: str = ""                   # the formula or the source

    def __post_init__(self):
        if self.kind not in KINDS:
            raise ValueError(f"{self.id}: kind {self.kind!r} is not one of {KINDS}")


@dataclass
class Check:
    layer: str
    claim: str
    ok: bool
    how: str
    line: int = 0                   # the line of the layer's text the check is about, when it has one


@dataclass
class Entry:
    """One co-design.  `encoding(spin)` gives (instance copy, block, logical row) of a spin;
    `copies` independent copies of the Hamiltonian share the blocks."""
    id: str
    instance: str
    title: str
    by: str
    source: str                                  # HTML: where the design is published
    code: BicycleChain
    blocks: int
    copies: int
    encoding: Callable[[int, int], tuple[int, int]] | None = None   # (copy, spin) -> (block, logical index)
    dt: float = 1 / 100                          # Trotter step, in units of 1/J: small angles, where STAR's fits hold
    t: float = 1.0                               # evolution time
    order: int = 1
    star_sizes: tuple[int, ...] = (3, 2, 2)
    machine: tuple[str, str] | None = None       # (Goal 3 family, point): the machine it runs on
    runs: str = "round"                          # what is compiled there: "step", one whole Trotter step, or
                                                 # "round", the code's round of error correction on one block
    restricted: str | None = None                # "member": unpublished, for members only
    layers: dict = field(default_factory=dict)   # layer -> HTML: what this entry puts there
    extra_checks: Callable[["Entry"], list[Check]] | None = None
    extra_numbers: Callable[["Entry"], list[Number]] | None = None
    lq: str | None = None                        # its logical circuit and its code's protocols: files of
    qec: str | None = None                       # qccd/hamsim/programs/ (or of `folder`)
    folder: Path | None = None


_STACKS: dict = {}


def stack_of(entry: Entry, inst: Instance):
    """The entry's programs, read and checked (`lang.stack.load`); None for an entry that has
    not written them, which is then judged from its Python encoding as before."""
    if not (entry.lq and entry.qec and inst.ham):
        return None
    key = (inst.ham, entry.lq, entry.qec, str(entry.folder))
    if key not in _STACKS:
        texts = {"ham": lstack.read(inst.ham)}          # the Hamiltonian is the catalogue's; the rest the entry's
        _STACKS[key] = lstack.load(inst.ham, entry.lq, entry.qec, entry.folder, texts=texts)
    return _STACKS[key]


# --------------------------------------------------------------------------- judging

def transversal_layers(entry: Entry, h: hm.Hamiltonian) -> list[dict]:
    """Is every Trotter group one transversal layer between code blocks, after an automorphism?

    For each group: its bonds, mapped through the encoding, join pairs of distinct blocks; the
    block pairs form a matching (a block meets one partner per layer); and within one pair every
    bond joins logical i of one block to logical sigma(i) of the other, for one cyclic shift sigma
    that the code realises as an automorphism.  Returns one record per group, with `ok`."""
    code = entry.code
    action = code.logical_action(code.shift(1, 0))           # the generator: x, verified
    names = code.row_logicals()
    step = {names.index(a): names.index(b) for a, b in action.items()}

    def power(d: int, i: int) -> int:
        for _ in range(d):
            i = step[i]
        return i

    order = 1
    while any(power(order, i) != i for i in step):
        order += 1
    out = []
    for g, bonds in enumerate(h.groups):
        pairs: dict[tuple[int, int], set] = {}
        used: set = set()
        ok, why = True, ""
        for c in range(entry.copies):
            for u, v in bonds:
                (bu, lu), (bv, lv) = entry.encoding(c, u), entry.encoding(c, v)
                if bu == bv:
                    ok, why = False, f"bond {u}-{v} lies inside block {bu}"
                    break
                if (bu, lu) in used or (bv, lv) in used:
                    ok, why = False, f"a logical qubit is in two bonds of group {g}"
                    break
                used |= {(bu, lu), (bv, lv)}
                if bu > bv:
                    (bu, lu), (bv, lv) = (bv, lv), (bu, lu)
                shifts = {d for d in range(order) if power(d, lu) == lv}
                pairs.setdefault((bu, bv), set()).add(frozenset(shifts))
            if not ok:
                break
        partners = [b for p in pairs for b in p]
        if ok and len(partners) != len(set(partners)):
            ok, why = False, "a block meets two partners in one layer"
        chosen = {}
        if ok:
            for p, sets in pairs.items():
                common = frozenset.intersection(*sets)
                if not common:
                    ok, why = False, f"blocks {p} need two different shifts"
                    break
                chosen[p] = min(common)
        out.append({"group": g, "bonds": len(bonds), "block_pairs": len(pairs),
                    "shifts": sorted(set(chosen.values())), "ok": ok, "why": why})
    return out


def judge(entry: Entry, inst: Instance) -> tuple[list[Check], list[Number]]:
    """Every check and number of one entry, computed now."""
    h, code = inst.h, entry.code
    checks: list[Check] = []
    nums: list[Number] = []
    C = lambda *a: checks.append(Check(*a))
    N = lambda *a, **k: nums.append(Number(*a, **k))
    st = stack_of(entry, inst)

    # L0 -- the Hamiltonian and its groups
    covered = sorted(b for g in h.groups for b in g) == sorted(h.bonds)
    if st is not None:
        for layer, line, col, reason in st.errors:
            C({"ham": "L0 Hamiltonian", "lq": "L2 logical program", "qec": "L3 code"}[layer],
              f"the {layer} text is read", False, reason, line)
        if st.ham is not None:
            C("L0 Hamiltonian", f"the Hamiltonian is a real sum of {len(st.ham.terms)} Pauli products on {st.ham.n} spins",
              True, f"{st.ham_file}, read term by term", st.ham.lines["H"])
    C("L0 Hamiltonian", "the Trotter groups cover every bond once",
      covered and len({b for g in h.groups for b in g}) == len(h.bonds), "bonds of all groups = the bonds")
    C("L0 Hamiltonian", "within a group no two bonds share a spin, so a group is one parallel layer",
      all(hm.is_matching(g) for g in h.groups), "hamiltonian.is_matching")
    N("spins", "Spins", h.n, "", "concrete")
    N("bonds", "Bonds", len(h.bonds), "", "concrete")

    # L1 -- the algorithm
    steps = round(entry.t / entry.dt)
    rot = hm.rotations_per_step(h)
    layers = hm.rotation_layers_per_step(h)
    N("rot_step", "Logical rotations per Trotter step", rot * entry.copies, "", "concrete", "low",
      "3 per bond (XX, YY, ZZ), over every copy")
    N("layers_step", "Rotation layers per Trotter step", layers, "", "concrete", "low",
      "3 per group: the groups' bonds rotate in parallel")
    N("steps", "Trotter steps", steps, "", "concrete", None, f"t / dt = {entry.t:g} / {entry.dt:g}")
    if h.n <= 12:
        err = hm.trotter_error(h, entry.t, steps, entry.order)
        N("trotter_err", "Trotter error at t", err, "", "concrete", "low",
          f"‖e^(-iHt) − (product formula)^r‖, exact, order {entry.order}")
        C("L1 algorithm", "the product formula's error is computed exactly (dense, n ≤ 12)", True,
          "hamiltonian.trotter_error")
    else:
        N("trotter_err", "Trotter error at t", None, "", "concrete", "low",
          f"not computed: {h.n} spins is past exact simulation")

    # L2 -- the logical program: the circuit is the Hamiltonian's product formula, in the code's
    # instructions (read from its text); an entry without a text is judged from its encoding
    if st is not None:
        for f in st.report.findings:
            C("L2 logical program", f.claim, f.ok, f.how, f.line)
        if st.lq is not None:
            C("L2 logical program", f"the circuit uses the {entry.blocks} blocks and {entry.copies} copies the entry states",
              len(st.lq.instances()) == entry.blocks and (st.lq.spins or (0, 0))[1] == entry.copies,
              f"{len(st.lq.instances())} blocks, {(st.lq.spins or (0, 0))[1]} copies in {st.lq_file}", st.lq.lines.get("spin", 1))
    else:
        places = [entry.encoding(c, q) for c in range(entry.copies) for q in range(h.n)]
        C("L2 logical program", f"the encoding puts every spin of the {entry.copies} copies on a logical qubit of "
          f"its own, within the {entry.blocks} blocks",
          len(set(places)) == len(places) and all(0 <= b < entry.blocks and 0 <= i < code.k for b, i in places),
          "the encoding, one to one into blocks × k")
        tl = transversal_layers(entry, h)
        for r in tl:
            C("L2 logical program",
              f"group {r['group'] + 1} ({r['bonds']} bonds per copy) is one transversal layer on "
              f"{r['block_pairs']} block pairs" + (f", after shift x^{r['shifts'][-1]}" if r["shifts"] and r["shifts"][-1] else ""),
              r["ok"], r["why"] or "catalogue.transversal_layers")
    theta = 2 * h.J * entry.dt
    N("theta", "Logical rotation angle", theta, "rad", "concrete", None, "θ = 2 J dt (Δ J dt for ZZ)")

    # L3 -- the code and its operations: every protocol of the entry's protocol file does what it
    # says (read from its text), beside the code's own facts
    if st is not None and st.qec is not None:
        C("L3 code", "the protocol file declares the entry's code", st.qec.code == code,
          f"{st.qec_file}: l = {st.qec.code.l}, m = {st.qec.code.m}", st.qec.lines["code"])
        for f in st.qec_findings:
            if f.protocol:
                C("L3 code", f"protocol {f.protocol}: {f.claim}", f.ok, f.how, f.line)
        gc = st.gate_counts() if st.ok else {}
        if gc:
            N("instr_step", "Logical instructions per Trotter step", len(st.lq.body), "", "concrete", "low",
              f"the statements of {st.lq_file}, one block instruction each")
            if entry.runs != "step":            # a step on a machine counts the circuit it compiled (`_judge_step`)
                N("cx_step", "Physical CNOTs per Trotter step", gc.get("cx", 0), "", "concrete", "low",
                  "every instruction expanded through its protocol; one attempt of each rotation")
    css = code.css
    d = code.distance(6)
    C("L3 code", f"{css.name}: the X and Z checks commute", css.valid(), "CSSCode.valid")
    C("L3 code", f"[[{code.n},{code.k},{d}]]: k by GF(2) rank, d by search to weight 6",
      d is not None and code.k == len(code.row_logicals()), "BicycleChain.distance")
    act = code.logical_action(code.shift(1, 0))
    C("L3 code", "the shift x is a code automorphism that cycles the logical rows",
      all(a != b for a, b in act.items()), "CSSCode.permutation_preserves, logical_action")
    surv = [star.surviving_terms(code, entry.star_sizes, off) for off in range(code.m)]
    C("L3 code", f"parallel STAR ({'+'.join(map(str, entry.star_sizes))}): post-selection keeps exactly "
      f"the {code.k} whole-row rotations, at every partition offset",
      all(s["rows_span_kernel"] for s in surv), "star.surviving_terms")
    N("code", "Code", f"[[{code.n},{code.k},{d}]]", "", "concrete")
    N("blocks", "Code blocks", entry.blocks, "", "concrete", "low", "the blocks the encoding uses")
    N("data_ions", "Data qubits", entry.blocks * code.n, "", "concrete", "low", "blocks × n")
    N("logical", "Logical qubits", entry.blocks * code.k, "", "concrete", None, "blocks × k")
    per_layer = max(len(g) for g in h.groups) * entry.copies
    N("accept", "STAR acceptance per row", star.acceptance(theta, len(entry.star_sizes)), "",
      "concrete", "high", "c^(2M) + s^(2M), ideal")
    N("rus", "Expected STAR rounds per rotation layer", star.expected_rus_rounds(per_layer), "",
      "concrete", "low", f"repeat until all {per_layer} rotations of a layer succeed")
    eps = star.fit_error(P_PHYS, theta)
    N("eps_rot", "Logical error per rotation", eps, "", "quoted", "low",
      f"3.1 p |θ| at p = {P_PHYS:g} (Ismail et al. 2026, fit for one RUS rotation)")
    N("eps_step", "Expected logical faults per Trotter step", eps * rot * entry.copies, "", "composed", "low",
      "rotations per step × error per rotation")
    N("eps_run", "Expected logical faults to time t", eps * rot * entry.copies * steps, "", "composed", "low",
      "Trotter steps × faults per step; over 1, the run is expected to fail")

    # L5 -- the machine: one whole Trotter step, or the code's syndrome round, compiled on the
    # entry's machine point
    from . import machine as mc
    rec = mc.record(entry.machine[1], bool(entry.restricted)) if entry.machine else None
    if entry.runs == "step":
        _judge_step(entry, st, rec, steps, C, N)
        if entry.extra_checks:
            checks += entry.extra_checks(entry)
        if entry.extra_numbers:
            nums += entry.extra_numbers(entry)
        return checks, nums
    if st is not None and st.qec is not None and rec is not None and "syndrome" in st.qec.protocols:
        # L4 -- the circuit that was compiled is the protocol's expansion, operation by operation
        from . import syndrome
        exp = syndrome.memory_experiment(code, rounds=rec["rounds"], basis=rec["basis"])
        for f in lstack.align(st.qec, lstack.circuit_ops(exp.qasm))[1]:
            C("L4 syndrome circuit", f.claim, f.ok, f.how, f.line)
    if rec is None:
        C("L5 machine", "the code's syndrome round is compiled on a machine, with a page to watch it", False,
          "no compiled record: python -m qccd.hamsim compile")
    else:
        C("L5 machine", f"one syndrome round compiled on {rec['family']} {rec['point']}: every rule of "
          f"{rec['rule_set']} holds ({rec['rules']} rules)", not rec["rules_failed"],
          "replayed with qccd.verify, judged with qccd.ruleset; the Lean step (R10) is not run")
        N("t_round", "Time per syndrome round", rec["T_ms"] / rec["rounds"], "ms", "concrete", "low",
          f"replayed on the {rec['table']} table, {rec['family']} {rec['point']}")
        N("instructions", "Instructions per syndrome round", rec["instructions"] / rec["rounds"], "", "concrete",
          "low", "the compiled programme, one machine step each")
        N("block_ions", "Ions per block", rec["ions"], "", "concrete", None,
          f"{code.n} data + {rec['ions'] - code.n} ancillas")
        N("ions", "Ions (data + ancilla)", rec["ions"] * entry.blocks, "", "composed", "low",
          "blocks × ions per block")
    if entry.extra_checks:
        checks += entry.extra_checks(entry)
    if entry.extra_numbers:
        nums += entry.extra_numbers(entry)
    return checks, nums


def _judge_step(entry: Entry, st, rec: dict | None, steps: int, C, N) -> None:
    """L4 and L5 of an entry whose machine runs one whole Trotter step: the circuit that was
    compiled is one step of the entry's texts (its SHA-256 is the record's), and the record's
    numbers.  Nothing here is composed from a block's round: the time, the instructions and the
    ions are the step's own, on the one machine."""
    from . import machine as mc
    if st is None or not st.ok or rec is None or rec.get("what") != "step":
        C("L5 machine", "one whole Trotter step is compiled on a machine, with a page to watch it", False,
          "no compiled record of a step: python -m qccd.hamsim step " + entry.id)
        return
    try:
        sc = mc.step_circuit(st, [r for r, _ in rec["registers"]])
        same = mc.circuit_digest(sc.qasm) == rec["circuit_sha256"] and len(sc.ops) == rec["circuit_ops"]
        N("cx_step", "Physical CNOTs per Trotter step", sum(g == "cx" for g, _, _ in sc.ops), "", "concrete", "low",
          "the circuit the machine was compiled from: every instruction through its protocol, a small rotation "
          "as a CNOT from each of its qubits onto a helper; one attempt of each rotation")
        how = (f"{len(sc.ops):,} operations on {rec['ions']} ions, written again from the texts: "
               f"SHA-256 {rec['circuit_sha256'][:12]}")
    except Exception as e:  # noqa: BLE001 -- a step that cannot be written is a failed check, with why
        same, how = False, f"{type(e).__name__}: {e}"
    C("L4 step circuit", "the circuit the machine was compiled from is one step of the logical circuit, every "
      "instruction through its protocol, operation by operation", same, how, st.lq.lines.get("repeat", 0))
    C("L5 machine", f"one whole Trotter step compiled on {rec['family']} {rec['point']}: every rule of "
      f"{rec['rule_set']} holds ({rec['rules']} rules)", not rec["rules_failed"],
      "replayed with qccd.verify, judged with qccd.ruleset; the Lean step (R10) is not run")
    bad = rec.get("witness_problems", -1), rec.get("order_violations", -1)
    C("L5 machine", "every operation of the circuit has its instruction in the programme, on its own ions, and "
      "every qubit's operations run in the circuit's order", bad == (0, 0),
      "the certificate's witnesses and the programme's order, read off the compiled files (check_cert)"
      if bad == (0, 0) else rec.get("against_circuit_first") or "the record holds no such check: compile the step again")
    N("t_step", "Time per Trotter step", rec["T_ms"] / 1000.0, "s", "concrete", "low",
      f"the whole step replayed on the {rec['table']} table, {rec['family']} {rec['point']}; one attempt of each rotation")
    N("t_run", "Machine time to t", rec["T_ms"] / 1000.0 * steps / 3600.0, "h", "composed", "low",
      "Trotter steps × time per step; one attempt of each rotation")
    N("instructions", "Machine instructions per Trotter step", rec["instructions"], "", "concrete", "low",
      "the compiled programme, one machine step each")
    N("rounds_step", "Rounds of error correction per Trotter step", rec["rounds"], "", "concrete", "low",
      "one for every block in every call of the extraction protocol in the step")
    N("ions", "Ions", rec["ions"], "", "concrete", "low",
      "every ion of the machine: the code blocks, the resource block and their ancillas")


# --------------------------------------------------------------------------- the catalogue

FORMS = [
    Form("heisenberg", "Heisenberg and XXZ models",
         "H = J Σ<sub>⟨i,j⟩</sub> (X<sub>i</sub>X<sub>j</sub> + Y<sub>i</sub>Y<sub>j</sub> + "
         "Δ Z<sub>i</sub>Z<sub>j</sub>)",
         "Nearest-neighbour spin models on a periodic lattice; Δ = 1 is the isotropic (XXX) case. "
         "Translation symmetry is what a code automorphism can match."),
]

INSTANCES = [
    Instance("xxx-ring-6", "heisenberg", "Heisenberg XXX ring, N = 6", None,
             "Six spins on a ring. The two Trotter groups are the even and the odd bonds.",
             ham="xxx-ring-6.ham"),
    Instance("xxx-torus-6x6", "heisenberg", "Heisenberg XXX torus, 6 × 6", None,
             "A periodic square lattice. The four Trotter groups are the vertical bonds from even rows "
             "and from odd rows, and the horizontal bonds from even columns and from odd columns.",
             ham="xxx-torus-6x6.ham"),
]


def _ring_encoding(c: int, spin: int) -> tuple[int, int]:
    """Spin 2i -> block A, spin 2i+1 -> block B, row i of chain c (H rows for copy 0, V rows
    for copy 1): the two-block encoding of Ismail et al. 2026, Sec. II.1."""
    i, odd = divmod(spin, 2)
    return odd, 3 * c + i


def _torus_encoding(c: int, spin: int) -> tuple[int, int]:
    """Column x's even spins go to block A_x, its odd spins to B_x (blocks 2x, 2x+1); row i of
    chain c.  Vertical bonds meet A_x and B_x, horizontal bonds A_x and A_(x+1)."""
    x, y = divmod(spin, 6)
    i, odd = divmod(y, 2)
    return 2 * x + odd, 3 * c + i


ISMAIL = ('Ismail et al. 2026, Sec. II.1 and App. C (bicycle chain codes, parallel STAR); '
          'the code is Xu et al., <a href="https://arxiv.org/abs/2510.06159">arXiv:2510.06159</a>')

#: the published entries' machines, of Goal 3's Cyclone family: a ring of 42 traps of two ions for
#: one block's round, and of 126 traps of two ions for a whole step of two blocks and the resource
#: block (a trap for every ion that turns, rule Y6)
CYCLONE = ("Cyclone", "cyclone42_n2")
CYCLONE_STEP = ("Cyclone", "cyclone126_n2")

ENTRIES = [
    Entry("ring6-bc42-star", "xxx-ring-6", "Two-block encoding on [[42,6,6]], parallel STAR",
          "the published construction, recomputed", ISMAIL, code_42_6_6(), blocks=2, copies=2,
          encoding=_ring_encoding, machine=CYCLONE_STEP, runs="step", lq="ring6-bc42-star.lq", qec="bc42.qec",
          layers={"L2 logical program": "even bonds pair A<sub>i</sub> with B<sub>i</sub>; odd bonds pair "
                  "B<sub>i</sub> with A<sub>i+1</sub>, the same transversal layer after shifting block A by x",
                  "L5 machine": "one ring of 126 traps holds everything, a still ion and a turning ion in "
                  "every trap: block B stands still, block A turns with the ring so that its shift is a third "
                  "of a turn and no operation, the resource block turns too, and each block's ancillas are "
                  "the other kind than the block; a small rotation of STAR goes through one of those ancillas",
                  "L3 code": "each bond term is a transversal CNOT, a STAR R<sub>Z</sub> on every row, "
                  "and a CNOT back; XX and YY conjugate it by H and SH"}),
    Entry("torus6x6-bc42-star", "xxx-torus-6x6", "Column blocks on [[42,6,6]], parallel STAR",
          "the published construction, recomputed", ISMAIL, code_42_6_6(), blocks=12, copies=2,
          encoding=_torus_encoding, machine=CYCLONE, lq="torus6x6-bc42-star.lq", qec="bc42.qec",
          layers={"L2 logical program": "each column's even and odd spins live in blocks A<sub>x</sub>, "
                  "B<sub>x</sub>; vertical bonds are A–B layers (odd ones after a shift), horizontal "
                  "bonds pair whole blocks of neighbouring columns",
                  "L3 code": "only a one-dimensional cyclic shift is needed inside a block"}),
]


def _private():
    """(forms, instances, entries) from the private folder, if it is there; each entry is marked
    restricted."""
    if not PRIVATE.exists():
        return [], [], []
    spec = importlib.util.spec_from_file_location("hamsim_private_catalogue", PRIVATE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    entries = list(getattr(mod, "ENTRIES", []))
    for e in entries:
        e.restricted = e.restricted or "member"
    return list(getattr(mod, "FORMS", [])), list(getattr(mod, "INSTANCES", [])), entries


@dataclass
class Judged:
    entry: Entry
    instance: Instance
    checks: list[Check]
    numbers: list[Number]

    @property
    def ok(self) -> bool:
        return all(c.ok for c in self.checks)

    def number(self, nid: str) -> Number | None:
        return next((n for n in self.numbers if n.id == nid), None)


def catalogue(private: bool = True) -> dict:
    """Forms, instances and judged entries.  A form is kept only when one of its instances has
    an entry whose every check passes; so is an instance."""
    forms, insts, entries = list(FORMS), list(INSTANCES), list(ENTRIES)
    if private:
        pf, pi, pe = _private()
        forms += pf
        insts += pi
        entries += pe
    by_inst = {i.id: i for i in insts}
    judged = []
    for e in entries:
        checks, nums = judge(e, by_inst[e.instance])
        judged.append(Judged(e, by_inst[e.instance], checks, nums))
    shown = [j for j in judged if j.ok]
    live_insts = {j.instance.id for j in shown}
    return {"forms": [f for f in forms if any(i.form == f.id and i.id in live_insts for i in insts)],
            "instances": [i for i in insts if i.id in live_insts],
            "entries": shown, "refused": [j for j in judged if not j.ok]}
