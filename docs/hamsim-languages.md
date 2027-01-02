# The four programs of a fault-tolerant Hamiltonian simulation

A co-design on the Fault-tolerant Hamiltonian Simulation pages is four programs, one per layer.
Each is a text a person writes or a compiler writes for them. Each is read, checked against the
layer above it, and lowered to the layer below.

| layer | file | language | written by | checked against |
|---|---|---|---|---|
| Hamiltonian | `.ham` | LaTeX-style | a person | itself: a real sum of Pauli products |
| Logical circuit | `.lq` | QASM-style, whole code blocks only | `lower`, or a person | the Hamiltonian's product formula |
| QEC protocols | `.qec` | protocols over a code | a person, once per code | the code: each protocol does what it says it implements |
| Gates | `.qasm` | OpenQASM 2 | `gates`, or the syndrome schedule | the protocol's expansion, operation by operation |
| Hardware | machine instructions | QCCDCert | the machine compiler (`qccdc`) | the machine's rules |

The first three are new and live in `qccd/hamsim/lang/`. The last two are the ones the platform
already had. The published programs are in `qccd/hamsim/programs/`.

These are the website's own languages for now. The aim is to move the logical circuit and the
protocols to [LogicQ](https://github.com/yezhuoyang/LogicQ); the section "Toward LogicQ" below
says what already agrees and what does not.

## Use them

```
python -m qccd.hamsim check xxx-ring-6.ham ring6-bc42-star.lq bc42.qec
python -m qccd.hamsim lower xxx-ring-6.ham ring6-bc42-star.lq bc42.qec -o again.lq
python -m qccd.hamsim gates xxx-ring-6.ham ring6-bc42-star.lq bc42.qec -o step.qasm
python -m qccd.hamsim show  xxx-torus-6x6.ham
python -m qccd.hamsim step  ring6-bc42-star
```

`check` runs every check of every layer and exits 1 when one fails; a failure names its line.
`lower` writes the logical circuit again from the Hamiltonian, keeping the design the `.lq`
states (its blocks and where each spin starts). `gates` writes one step as OpenQASM, every
instruction expanded through its protocol. `step` takes a catalogue entry: it designs a ring for
one whole Trotter step, compiles and judges it, and writes its record (about half an hour). A file
name with no folder is looked for in `qccd/hamsim/programs/` when it is not in the current folder.

On the website the section has two kinds of page: the leaderboard, and a co-design's design
page. Every link of the leaderboard opens the design page. Its Layers view shows the texts side
by side, beside the gates and the hardware programme, with the animation. A click on a line
lights what it comes from and what it becomes. **Edit** turns the three written layers into text
boxes, **Check** runs the same checks in the page, and **Compile** runs `lower`.

## The Hamiltonian (`.ham`)

```latex
% Heisenberg XXX ring, N = 6
\lattice{ring}{6}
J = 1, \quad \Delta = 1
H = J \sum_{\langle i,j \rangle} \bigl(
        X_i X_j
      + Y_i Y_j
      + \Delta\, Z_i Z_j \bigr)
\evolve{t = 1, \delta t = 0.01, order = 1}
```

| statement | meaning |
|---|---|
| `\lattice{kind}{...}` | the sites and bonds: `ring{N}`, `chain{N}`, `torus{Lx}{Ly}`, `grid{Lx}{Ly}`, `graph{n}{edges}` |
| `\qubits{n}` | sites with no lattice; every term is written out |
| `name = value` | a coupling; several on a line, separated by `,` or `\quad` |
| `H = ...` | the Hamiltonian; it may run over several lines |
| `H_1 = ...`, `H_2 = ...` | the Hamiltonian in parts: their sum, simulated part by part in the order written |
| `\evolve{t = .., \delta t = .., order = ..}` | what to simulate: `exp(-iHt)` by a product formula |

Inside `H`: numbers, couplings, `\frac{a}{b}`, the Paulis `X_i`, `Y_i`, `Z_i` (or
`\sigma^x_i`), products by juxtaposition, and sums. `\sum_{\langle i,j \rangle}` runs over the
lattice's bonds, `\sum_i` over its sites, `\sum_{i<j}` over every pair, `\sum_{i=a}^{b}` over a
range. A subscript may be a number, an index, index arithmetic (`i+1`), or a coordinate pair
(`Z_{x,y}`).

Write one summand per line. A term remembers the line that wrote it, and that line is what a
logical rotation is linked to on the page.

**Checks.** Every coefficient is real after the Paulis on one site are multiplied. The product
formula's layers each hold terms on disjoint spins (the lattice's bond colouring, split by
Pauli letters).

**Parts.** Written whole, a Hamiltonian's terms are grouped by the lattice. To say the groups
yourself, write it in parts:

```latex
\qubits{4}
H_1 = Z_0 Z_1 + Z_2 Z_3
H_2 = Z_1 Z_2
H_3 = X_0 + X_1 + X_2 + X_3
\evolve{t = 1, \delta t = 0.1, order = 2}
```

The parts are the groups of the product formula, in the order written; with `order = 2` the
step runs through them and back. The terms of one part are done together, so they must commute:
two that do not are refused at the second one's line. A term is written in one part. Inside a
part the terms are still split into layers on disjoint spins, and its one-site terms come last.

## The logical circuit (`.lq`)

```
LOGICAL 1.0;
use "bc42.qec";

block A, B;
spin s[2][6];
place s[c][2*i]   at A[3*c + i]  for c in 0..2, i in 0..3;
place s[c][2*i+1] at B[3*c + i]  for c in 0..2, i in 0..3;

repeat 100 {
    h A;  h B;
    cx A, B;
    rz(0.02) B;
    cx A, B;
    h A;  h B;
    ...
    shift(1, 0) B;
}
```

The syntax follows OpenQASM. The instruction set does not: **an instruction is one the protocol
file defines, and it acts on a whole code block.**

- `use` names the protocol file. Its protocols are the instruction set. `t A;` is refused with
  the list of instructions the code has.
- `block A, B;` declares code blocks. `block A[6];` declares an array; an instruction on arrays
  acts on them pairwise.
- `spin s[copies][sites];` and `place ... at ... for ...;` say which logical qubit of which
  block holds each simulated spin at the start. This is the design.
- A single logical qubit cannot be addressed. `rz(0.02) B[0];` on a block is refused.
- **Error correction is not written.** Every instruction ends with a round of it, by its protocol
  (below), so a logical circuit has no syndrome instruction. `syndrome A;` is refused: "error
  correction, which a logical circuit does not write: the protocol of every instruction ends with
  it".
- **A merged formula is written in three parts.** A second-order step plays every layer at half
  the angle and then every layer again in reverse, so the last layer of the first half is
  followed by itself, and the last layer of a step by the first layer of the next. Rotations that
  commute may change places, so such a pair is one rotation at the whole angle. The steps are
  then not all alike, and the circuit says so:

  ```
  first { ... }        // once: the first half of step 1 and the middle layer
  repeat 99 { ... }    // the second half of a step with the first half of the next, merged
  last { ... }         // once: the second half of the last step
  ```

  `first`, `repeat N` and `last` are N + 1 steps. `python -m qccd.hamsim lower ... --merge`
  writes it (`lower(h, q, head, merge=True)`); the default is the formula as written, every step
  alike. The checker works out the merged layers from the Hamiltonian by itself
  (`logical.formula(h, merged=True)`: a layer is merged only when all its terms commute with
  every term between its two halves) and holds each of the three parts to them, so a circuit that
  merges what does not commute, leaves an end out or repeats once too often is refused. For the
  transverse-field Ising chain a merged step is every layer once: half the rotations.
- There is no T gate and no magic-state factory. A small rotation is the `rz` instruction, which
  the protocol file performs by STAR injection. Moving logical qubits inside a block is `shift`,
  cyclic movement by the code's own symmetry.

**Checks** (`logical.verify`). Each `rz` is read as the Pauli rotation it performs on the
simulated spins, by following the Cliffords and shifts around it backward. The rotations must be
the product formula's, in its order, with its angles. No term is left out. Every basis change
and shift is undone. The step count is `t / δt`. The same pass computes the links the page
lights: which Hamiltonian lines each `rz` performs.

## The QEC protocols (`.qec`)

```
QEC 1.0;
code bc42 as BicycleChain { l = 3; m = 7; a = 1 + y^3 + x*y^2 + x*y^4; params = (42, 6, 6); }
basis bc42 : rows;

protocol cx(A, B) : transversal
    implements cx A[r], B[r]
{
    for q in data { cx A.q, B.q; }
    syndrome(A);  syndrome(B);
}

protocol shift(A; dr, ds) : automorphism
    implements permute A
{
    for (b, i, j) in sites { move A.(b, i, j) -> A.(b, i + dr, j + ds); }
}

protocol rz(A; theta) : star
    implements rz(theta) A[r]
{
    block R;
    for q in data { reset_x R.q; }
    syndrome(R);
    let phi = -2 * atan(root(tan(theta / 2), 3));
    for (b, i) in rows { zrot(phi) R.(b, i, 0), R.(b, i, 1), R.(b, i, 2); ... }
    syndrome(R);
    postselect sx, sz;
    cx(A, R);
    for q in data { measure R.q -> m[q]; }
    retry rz(A; 2 * theta) on odd rows of m;
    syndrome(A);
}
```

A protocol says how one logical instruction is lowered to physical steps and what it claims to
implement. The claim is checked, not trusted. There are four kinds.

**A logical instruction ends with error correction.** The last steps of every protocol that is
not itself an `extraction` perform one on every block the protocol acts on (`syndrome(A);`). The
steps before them are the operation, which is what the kind's checks are about; one more check
on each protocol is that the round is there, on every block: "no round on B: end the protocol
with syndrome(B);". A protocol performed inside another (`cx(A, R)` in `rz`) gives its operation
alone, and the round is the caller's to end with. This is why the logical circuit never writes a
syndrome round, and why adding or removing error correction is an edit of the protocol file.

| kind | what it is | what is checked |
|---|---|---|
| `transversal` | one physical gate on every data qubit | every check goes to a product of checks; each logical X and Z goes where the claimed gate sends it, sign included |
| `automorphism` | qubits are moved, no gate | the moves keep the code; the permutation of logical qubits is computed |
| `extraction` | a syndrome round | every measurement reads exactly one check; all checks are read; the data is otherwise untouched |
| `star` | a small rotation with no factory | the resource state, the group angle `tan(θ/2) = tan(φ/2)^3`, post-selection, teleportation onto the data for both outcomes, the retry at `2θ` |

Body statements: `for q in data | sites | cells | rows | a..b { }`, the gates `cx h s sdg x z`,
`zrot(phi) a, b, c`, `reset`, `reset_x`, `measure a -> m[q]`, `measure_x`, `move a -> b`,
`ancilla X[l, m]`, `block R`, `let`, a call to another protocol, `postselect`, `retry`.

Today the only code family is `BicycleChain` (a self-dual bivariate bicycle code) and the only
basis is `rows`; another family is refused by name. Adding one means teaching `qec.py` to read
its declaration and to give the sets its protocols range over (`data`, `sites`, `cells`,
`rows`). The statements above do not change, but that work is not done.

## Between the layers

`lower` (Hamiltonian to logical circuit). For each layer of the product formula it finds, for
every pair of blocks, the one cyclic shift that brings the two ends of every bond face to face.
It changes basis on whole blocks and writes `cx; rz; cx`. A term on three or more spins, each in a
block of its own, takes one `cx` from every block but the last onto the last, the `rz` there, and
the same `cx` in reverse. It writes no error correction: each of these instructions ends with its
own round.
What it writes is then verified against the Hamiltonian, so a wrong lowering is an error and
never an output.

It refuses what the code cannot do, at the Hamiltonian's line. A field on one spin would turn
one logical qubit of a block, and `rz` turns them all: "the Z field is not the same on every
spin of block A". The same field on every spin compiles.

`gates` (logical circuit to OpenQASM). Each instruction is expanded through its protocol, its
round of error correction included. Wires
are ions. A `shift` is a relabelling of which ion stands where, since it is transport and no
gate.

`qec_level` (logical circuit to operations on the code). The logical circuit says `cx A, B;`
and leaves the rest to the protocol. This pass writes out what that instruction is on the code,
in order and in full, one operation on whole blocks a line, each line led by the kind of
operation it is, as LogicQ's lowered form does:

```
repeat 100 {
  transversal cx A, B;
  extraction syndrome A;
  extraction syndrome B;
  star rz(0.02) B {
    prepare |+⟩ B_R;
    extraction syndrome B_R;
    rotate zrot(-0.424405) B_R;  // 18 rotations
    extraction syndrome B_R;
    postselect sx, sz;
    transversal cx B, B_R;
    measure Z B_R -> m;
    retry rz(0.04) B on odd rows of m;
  }
  extraction syndrome B;
  automorphism shift(2, 0) A;
  extraction syndrome A;
  ...
}
```

A protocol of one piece (a transversal gate, an automorphism, an extraction) is one line. A
protocol that is not (the small rotation) holds its steps between braces, one for each
top-level statement of its protocol that does something. The round of error correction that
ends every instruction, which a logical circuit never writes, is a line here. Nobody writes
this program: it is computed from the two texts (`QecProgram.outline` gives one instruction's
steps), and every physical operation of the step belongs to exactly one of its lines (by the
top-level statement that wrote it, `Op.top`). So a machine that runs the step is always on one
line of it. The code has no lattice surgery today; a protocol that used it would be a line
here in the same way.

`align` (protocol to compiled circuit). The syndrome protocol's expansion is set against the
circuit the machine was compiled from. Its CNOTs must be the protocol's, in order, on the same
qubits. This is the L4 check, and it gives each circuit operation the protocol line it comes
from.

`step_circuit` (logical circuit to the circuit a machine compiles). One step again, in the gates
a router reads: one statement a line, each under a comment naming its logical instruction, and
each knowing its logical line and its protocol lines. Two things differ from `gates`. An X-basis
preparation or readout is the Z-basis one and a Hadamard. And a small Z-product rotation (`zrot`)
goes through a helper, one of the block's own ancillas: the helper is reset, takes a CNOT from
each qubit of the product, is turned by the angle (`rz`) and read in the X basis. Reading 1 is a Z
on every qubit of the product, kept in the Pauli frame. So no two qubits of one block ever gate
each other, which a machine that moves a block as a whole could not do. `postselect` and `retry`
are classical decisions and write no gate: the circuit is one attempt of each rotation.

## What is compiled to a machine today

An entry's machine runs one of two things (`Entry.runs`).

**One whole Trotter step** (the ring entry). `python -m qccd.hamsim step ring6-bc42-star` writes
the step with `step_circuit`, designs one Cyclone ring for it, compiles it with the Cyclone
router, judges it, and writes the record `qccd/hamsim/points/cyclone126_n2.json`, with the
compiled programme beside it (`cyclone126_n2.tar.xz`, 450 MB unpacked), so that the website does
not compile it again. The ring
(`qccd/hamsim/step.py`) has 126 traps, a still ion and a turning ion in each, 252 ions and no
spare:

- block A, which the circuit shifts, turns with the ring. Its rows start a third of the ring
  apart, so the shift is a third of a turn and no operation;
- block B stands still in the traps A starts in: the transversal CNOT is one ring step when the
  ring is aligned;
- STAR's resource block turns, and each block's ancillas are the other kind than the block;
- a small rotation's qubits start just behind their helper and pass it one after another.

Where each column of the code, each ancilla and each rotation stands is searched for the fewest
ring steps (`step.anneal`); the record keeps the plan, so the page is built again without the
search. The Cyclone router takes the plan (`compile_with_router(plan=)`) and reads `rz(angle)`,
which is one frame change. The record holds, for the whole step: the replayed time, every rule of
the family's set (29, all pass), and two checks of the programme against its circuit
(`machine.against_circuit`): every operation has its instruction on its own ions, and every
qubit's operations run in the circuit's order. The Lean step is not run, so R10 is not claimed.
The catalogue refuses the entry when the circuit written again from the texts is not the one the
record was compiled from (its SHA-256).

**One round of error correction of one block** (the torus entry, whose twelve blocks no single
ring holds). The `syndrome` protocol is compiled and animated; the instructions' own gates are
lowered, checked and counted, and their machine programme is not compiled.

## On a page

`stack.payload` is what a page shows: each layer's lines coloured word by word, a note for every
word of its language, every check with the line it is about, and the links between layers. A
design page takes it as `render_html(layers=...)` and gets a Layers view in its Program pane
(`qccd/viz/js/layers.js`). Nothing on a page is linked by a comment or by hand.

Every layer is drawn one way, the way a design page draws a hardware instruction. The word that
names a step is a coloured tag, and a kind of step has one colour in every layer: a gate, a
rotation, a move, a preparation, a measurement, a round of error correction (`stack.TAGS`). A
logical instruction takes the kind of its protocol. A word of the grammar is coloured text.
Pointing at a highlighted word opens its card (what it is, what it means, how it is written), and
a click keeps the card open. A test fails when a highlighted word has no card. The Hamiltonian is
shown as math (`stack.math_line`); **Edit** shows its text.

The QEC column holds two texts. The **QEC program** stands first: the logical circuit lowered
to the code (`qec_level`, drawn by `stack.level`), every line led by its kind as a tag in that
kind's colour. Under it, under a head that folds, are the **protocols** that define its words.
A line of the program is linked up to the logical line it comes from and down to the protocol
lines that write it and that it performs; a click lights both. On a page whose machine runs a
whole step, the amber lines are the operations on the code that the machine is executing, and
the text follows them; a click on a line takes the animation to the first machine instruction
that performs it. On a page whose machine runs one round, the amber lines are the rounds that
end the instructions of the block the circuit is at.

Under the Hamiltonian's text stand two views read from the same programs, each of which folds:

- **Written out** (`stack.concrete`): the Hamiltonian on its lattice, every Pauli product with its
  number. A row is one layer of the product formula, and is linked to the logical rotation that
  performs it.
- **Evolution circuit** (`stack.flow`): the logical circuit as a circuit diagram, time running
  left to right, a horizontal wire for each code block, the `repeat` as a pair of brackets with
  its count. A block is a run of rotations with what stands around it: the Cliffords and shifts
  before it, and after it the instructions that undo them (`logical.verify` pairs an instruction
  with the one that undoes it). It is titled by the Hamiltonian terms `logical.verify` found it
  performs. What is left after the last rotation is a block of gates or of movement. Error
  correction is not drawn: the logical circuit does not write it, and the circuit's heading says
  that every instruction ends with a round.
  - **As much as there is room for.** A block is drawn gate by gate when the column has room: a
    frame on its wires with its instructions in columns (a two-block gate as a dot, a line and
    its tag; gates in a row on one wire as one tag with a count), its Pauli pattern and angle
    above, the terms it performs below. Otherwise it is a small box with its name. The circuit
    goes on in rows only in a column wide enough for a row to read as a circuit; in a narrow
    column it is one line that scrolls sideways, the wire names staying in view. The circuit's
    column asks for twice the room of the others; drag its edge for more.
  - **Where the circuit is.** On a page whose machine runs a whole step (`payload(step=)`,
    `stack.step_links`), every circuit operation has its logical line and its protocol lines, so
    every frame of the animation has them. The amber block is the one the machine is executing,
    with its lines in the logical circuit and in the protocols; nothing is walked. Play runs the
    step. A click on a block, or on a line of the logical circuit, takes the animation to its
    first instruction. Texts edited in the page are checked there; when they are no longer the
    circuit that was compiled, the links go and a note says so.
  - **A long step, a stretch at a time.** A design page keeps where every ion is at every
    instruction it animates, so a step of some hundred and forty thousand instructions does not
    fit one page. It is cut into parts of at most `machine.STEP_PART` instructions
    (`machine.step_parts`, `part_programmes`, `render_step`), a page each: the first is the one
    the leaderboard opens, the others stand beside it (`NAME.p02.studio.html`, ...). A part is
    cut where every ion is cooled, and is a programme of its own: an `init` that puts every ion
    in the trap, and at the place in its chain, where the step has it there, then the step's
    instructions. So each replays as the step does from there on, and no instruction is left out
    or shown twice; a build whose parts do not add up to the step's time stops.
    **None of this is the reader's to manage**, and no control names a part. Above the columns
    the step is one bar, first instruction to last, with the stretch that is loaded and where the
    animation is; a click or a drag on it goes anywhere in the step. Play runs on from the end of
    a stretch into the next, and so do Step, Glide and Phase; Reset goes back to the step's first
    instruction; a click on a line or a block that is executed elsewhere goes there. Each loads
    the page it needs by itself, with the speed and the colouring the reader had. The page that is
    left is replaced (`location.replace`), so it stays neither behind Back nor in the browser's
    memory. A block of the circuit that is executed in a stretch that is not loaded is faded; one
    with a dashed edge runs across the edge of the loaded stretch. The counts and the time at the
    top of a page are those of the stretch it holds; the rules are the verdicts on the whole step.
  - On a page whose machine runs one round of error correction, the round stands for no single
    place of the circuit. The page keeps the circuit's position: Play passes every block in turn
    and plays the round for each block whose instructions end with it; a block that has none
    (the placement of the spins) is shown for a moment. It stops at the end of one pass of the
    repeat. A click on a block moves the circuit there.
  - What the block pointed at, clicked or current does is written under the circuit.

`flow` reads the logical circuit and nothing else. It is not written for one compilation scheme:
compile the same Hamiltonian with `order = 2` and the same reader draws the symmetric formula. A
new scheme gets its diagram by writing its `.lq`.

A column is never squeezed: it has a least width, and a row with no room for its columns scrolls
sideways. Every boundary drags. While the Layers view shows, the panel that holds it (the column
beside the animation, or the panels) is as wide as the view asks, and the panel's left edge is
the view's grip. The width the reader gave that panel for a single listing is put aside and comes
back with the listing.

The page's checker is the same Python, run in the browser. The layers carry its address
(`check`), and the page sends it the edited texts with the page's own circuit, so an edited
protocol is set against the circuit the machine runs. `web.bundle()` is every source file it
needs, and `tests/test_hamsim_lang.py` fails when a language module imports something outside
that list.

## Toward LogicQ

Taken from LogicQ already: the code declaration `code NAME as Family { ...; params = (n, k, d); }`,
logical qubits as `A[r]`, the vocabulary of its mixed IR for what a protocol is
(`transversal`, `automorphism`, a magic-free rotation), and the form of its lowered program:
the logical circuit as a list of operations on the code, each led by its kind (`qec_level`).

Not yet LogicQ:

- The logical circuit is block-level by construction. LogicQ addresses logical qubits and lets
  a later pass decide what is transversal. Here the restriction is in the grammar.
- Protocols are a closed list of four kinds with a fixed check each. LogicQ's lowering rules and
  FormalRV's contracts are more general; a protocol's `implements` line is the place a contract
  would go.
- The Hamiltonian language has no counterpart in LogicQ.

## Where the code is

| file | holds |
|---|---|
| `qccd/hamsim/lang/ham.py` | the Hamiltonian language, lattices, product-formula layers |
| `qccd/hamsim/lang/logical.py` | the logical circuit language and `verify` |
| `qccd/hamsim/lang/qec.py` | the protocol language and the four kinds' checks |
| `qccd/hamsim/lang/compile.py` | `lower`, `head_of`, `gates`, `qasm` |
| `qccd/hamsim/lang/stack.py` | the three texts together, `align`, `payload` |
| `qccd/hamsim/lang/web.py` | the checker as a page calls it |
| `qccd/hamsim/__main__.py` | the command line |
| `qccd/viz/js/layers.js`, `layers.css` | the Layers view of a design page |
| `tests/test_hamsim_lang.py` | the published programs pass; the wrong program is refused at its line |
