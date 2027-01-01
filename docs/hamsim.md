# Fault-tolerant Hamiltonian Simulation: the co-design stack

The website's Fault-tolerant Hamiltonian Simulation section ranks **co-designs**. A co-design
simulates one concrete Hamiltonian with an algorithm, a code, the logical operations the code
needs, and a QCCD machine that runs them. This document says how such a design is held,
checked and measured, and why each piece is one the platform already has rather than a new
one.

The aim is wider than the first design. The section has to take any QEC code, logical
operation, Hamiltonian and machine, and judge them by the same rules. So each layer below is a
**text the platform reads, a check that decides it, and the numbers it gives**. Each number
says whether it is *concrete* (computed from this design), *composed* (computed from concrete
parts by a stated formula) or *quoted* (a published figure, with its source) — see
[the everything-concrete rule](evaluation-language.md).

## The layers

Since 2026-12-09 an entry writes its Hamiltonian, its logical circuit and its code's protocols as
program texts, and is judged from them: [the four programs](hamsim-languages.md) is the reference
for the languages, their checks and the command line. An entry that has not written them is
judged from its Python encoding, as the table below describes.

| layer | what it holds | held by | checked by | gives |
|---|---|---|---|---|
| L0 Hamiltonian | terms, lattice, symmetry | `qccd/hamsim/hamiltonian.py` `Hamiltonian` | exact matrix for small n (`matrix`) | n, bonds, groups |
| L1 algorithm | a product formula: groups of commuting terms, order, steps | `hamiltonian.trotter_unitary` | `trotter_error` against `expm` (small n), each group a matching | rotations and rotation layers per step, error at t |
| L2 logical program | rotations, automorphisms, Clifford layers on named logical qubits | LogicQ `.lq` (`qccd/gadget/logicq.py`), extended below | the logic flows and statevector (`qccd/gadget/logic/`) | logical depth by kind |
| L3 code and logical operations | a CSS code; each operation as a gadget with a contract | `qccd/gadget/codes.py` `CSSCode`; leaves in `qccd/gadget/leaves/` | `CSSCode.valid`, `transversal_preserves`, `permutation_preserves`, `logical_action`; `logic/contract.py` | n, k, d; which logical map each operation is |
| L4 syndrome circuit | an extraction schedule for the code | stim circuits (`qccd/qec/`) | noiseless determinism; `logic/experiment.py` fault distance | circuit-level distance, LER per round |
| L5 machine and compile | the machine and the compiled programme | `qccd/arch/`, qccdc / QCCDCert | the rules (`qccd/verify/rules.py`, R1–R39); R10 (`check_cert`, Lean) | time per round, per step; ions |
| L6 evaluation | the metrics as text | `qccd/evalset/library/hamsim.eval` (to come) | the evaluation interpreter, Python and browser | the board's columns |
| L7 site | forms → Hamiltonians → boards | `qccd/hamsim/catalogue.py`, `qccd/hamsim/site.py` | `tests/test_hamsim_site.py` | the pages |
| L8 submissions | a bundle with `codesign.json` | `qccd/evalset/bundle.py`, the official service | the evaluator stage | an official row |

## Each layer's contract

**L0.** A `Hamiltonian` is data: qubits, terms (Pauli strings and coefficients), and the bonds
those terms live on. A form, such as the Heisenberg/XXZ form `Σ⟨ij⟩ J(XᵢXⱼ + YᵢYⱼ + Δ ZᵢZⱼ)`,
is a constructor. A concrete Hamiltonian is a form with its parameters fixed: lattice, size,
couplings.

**L1.** An algorithm partitions the bonds into groups. Within a group the terms act on
disjoint qubits (`is_matching`), so one group is one layer of parallel rotations. The
algorithm's error is computed exactly while 2ⁿ fits (`trotter_error`). Past that it is a
composed bound, and the page says which.

**L2.** The logical program is the bridge between the algorithm and the code. Three new kinds
of statement are needed, beside what LogicQ has:

* `rotate θ on P` — a small-angle rotation exp(−iθP/2) of a logical Pauli product. It is
  realised by an injection gadget (STAR); its success is probabilistic and repeated until it
  succeeds, which `qec2alg.rotation` already models for FormalRV's programs.
* `automorphism σ on block` — a qubit permutation of one block, realised by moving ions
  (on QCCD, a cyclic shift of a ring of traps is transport, not gates). Its logical meaning is
  `CSSCode.logical_action(σ)`, so the checker knows which logical permutation it is.
* `parallel { … }` — statements on disjoint logical qubits that run together. One STAR round
  on a bicycle chain injects k rotations at once.

The flows checker already tracks Pauli frames through Cliffords. A rotation is checked by the
statevector path while the logical count is small. An automorphism is checked by its matrix.

**L3.** One code object for the whole platform: `CSSCode`, which mirrors LogicQ's
`ChainQ/Core` (`k` from GF(2) rank, `deriveLogicalBasis?`). Families are constructors:
`bivariate_bicycle` (Bravyi et al.) and `bicycle_chain` (Xu et al., the self-dual case
B = Aᵀ). Code automorphisms are first-class:

* `permutation_preserves(perm)` — every moved check stays in its row space;
* `logical_action(perm, basis)` — the k×k matrices of the induced logical map, in LogicQ's basis
  or in any basis `is_logical_basis` accepts. `row_logical_basis` is the bicycle chain's
  readable one: one logical per row;
* `bb_translation(code, dr, ds, blocks)` — the translations, for any BB code.

An operation is a gadget leaf with a contract (`logic/contract.py`). Transversal gates,
automorphisms, injections and lattice surgery are leaves of one kind, so a co-design swaps one
for another without a new checker.

**L4.** A syndrome schedule is checked three ways, as the gadget library already checks places:
it measures exactly the code's checks (collision-free layers, exact supports); it is
deterministic without noise; and its circuit-level fault distance is searched, so a schedule
that loses distance is caught.

**L5.** The machine is a QCCD design like any other: `qccd/arch` writes it, qccdc compiles to
it, the rules judge the programme, and R10 checks that it implements the circuit. A machine
whose docks sit between two loops needs R22 to treat such a trap
as a dock from either loop, so that both loops dock in one broadcast. That change is in branch
`r22-two-loop-docks` (rules.py, engine.js, route.ml, with parity plants).

**L6.** A hamsim board's columns are metrics in the evaluation language, so readers rank by
the metric they choose (the chart's own metric picker, `CHART_SCRIPT`):

| metric | kind |
|---|---|
| logical qubits, physical qubits (data + ancilla ions) | concrete |
| rotations per Trotter step, rotation layers per step | concrete |
| Trotter error at time t | concrete (exact, small n) or composed (bound) |
| STAR acceptance, expected repeat-until-success rounds | concrete (exact formulas) |
| logical error per rotation | quoted (published fit) until a noise simulation replaces it |
| time per Trotter step | concrete where the entry's machine runs the whole step (L5, `runs="step"`) |
| time per syndrome round | concrete where the entry's machine runs one block's round |
| logical error per step | composed |

**L7.** The section is a catalogue: forms, then concrete Hamiltonians, then entries. A form
is shown only when it has at least one checked entry. An entry's numbers are recomputed when
the site is built (`tests/test_hamsim_site.py` recomputes them too). The section has two kinds
of page and no other: the leaderboard, and each entry's design page, written by `render_html`
with `source=`, as every design page is. Every link of the leaderboard opens the design page;
the entry's programs are read, edited and checked there (its Layers view).

**Unpublished work.** An unpublished design is shown to a few named readers: an account
must have been given the permission `hamsim`. Everybody else, signed in or not, gets
`hamsim/index.public.html`, which lists only published co-designs. An unpublished design is
built from a private folder that is never committed, and served under a path that permission
guards (`qccd/site/access.py`, `deploy/nginx-access.conf`).

**L8 (later).** A submission is a bundle with `codesign.json`: the Hamiltonian, the
algorithm, the code, the operations and the machine, each as a reference to an L0–L5 text.
The official service grades it as it grades a board entry.

## Formalization

Each check above is meant to have a proved twin, as the rules do (`rules.py` ↔ the Lean
checker):

* L3: `CSSCode` is already LogicQ's object, so `permutation_preserves` and `logical_action` go
  to ChainQ as lemmas about `CSSCode.valid` under a permutation.
* L2: the new statements extend LogicQ's typed program language. An automorphism is typed by
  its logical action.
* L5: QCCDCert's R10 already proves that a compiled programme implements its circuit.

## Where the code is

`qccd/hamsim/`: `hamiltonian.py` (L0–L1), `bicycle.py` (the bicycle-chain layout over
`CSSCode`), `star.py` (STAR's exact formulas and the quoted fits). The code layer is
`qccd/gadget/codes.py`. Tests are `tests/test_hamsim.py`.
