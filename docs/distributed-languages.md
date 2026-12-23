# The programs of a distributed machine

A distributed machine is several QCCD units joined by links. Each link has a factory that makes Bell
pairs, one attempt at a time, and most attempts fail. The units, the links and the factories are
given. The compiler takes a circuit, or the Hamiltonian of a simulation, down to ion movement on
that machine, one layer at a time. Every layer is a text you can read, change and check.

| layer | file | what it says | checked against the layer above |
|---|---|---|---|
| Hamiltonian | `.ham` | spins, couplings, how long to evolve them | (the start) |
| Circuit | `.qasm` | gates on qubits, no machine | the circuit's matrix is the product formula's |
| Distributed circuit | `.dqc` | the unit that does each gate, and every Bell pair | same gates as the circuit; operands at hand; ports free |
| Unit programs | `.net` | what each unit and each factory link does by itself | played together they do the distributed circuit and never deadlock |
| Hardware | machine instructions | moves, pulses, factory attempts | its pulses do the unit programs (Lean); the hardware rules hold |

A circuit given as `.qasm` starts at the second row. The two layers in the middle are new; they live
in `qccd/distributed/ir/`.

## Use them

```
python -m qccd.distributed compile examples/distributed/ising-4.ham examples/distributed/racetrack-grid.machine.json --seed 2 --out ising-4.zip --page ising-4.html
python -m qccd.distributed verify ising-4.zip
```

`compile` writes one file with every layer in it, and with `--page` the design page. It exits 1 when a
check fails, and says which. `--dqc my.dqc` compiles your own distributed circuit in the place of
the compiler's. `verify` believes nothing in the file: it runs every check again. Both need the Lean
version in `qccd/distributed/ir/lean/lean-toolchain`. `compile` also needs QCCDCert, which compiles each
unit's pulses (`QCCD_CERT`); `verify` does not.

The machine file fixes the units, their links and their factories. The compiler chooses the unit each
qubit lives in; `"homes": [0, 1, 1]` in the machine file fixes that too.

The Distributed Computation page has a leaderboard for each circuit, and each circuit runs on at least
two architectures. To add a design, put its circuit and machine in `examples/distributed`, list it in
`qccd/site/distributed_programs.py` and compile it with
`python -m qccd.site.distributed_programs <name>`. A new circuit also needs a board in
`qccd/site/distributed_boards.py`.

On a design page of the Distributed Computation section, **Layers** shows the texts beside the moving
ions. A click on a line lights what it comes from and what it becomes. **Edit** turns the texts into
text boxes, **Check** runs the checks of the texts in the page, and **Compile** writes the layers below the one
you changed. The page does not compile new ion movement: it says so when your programs do other steps
than the ones being animated.

## The distributed circuit (`.dqc`)

One listing for the whole machine:

```
machine "shared-control";
unit M0 race8 holds q[1], q[2];
unit M1 grid2x3 holds q[0], q[3];
link M0 -- M1 channel 0;

M1: h q[0];
share e0: q[0] from M1 to M0;
M0: cx q[0]@e0, q[1];
M0: cx q[0]@e0, q[2];
close e0;
M1: cx q[0], q[3];
```

| statement | meaning |
|---|---|
| `unit M0 race8 holds q[1], q[2];` | the unit's floorplan, and the qubits that live there |
| `link M0 -- M1 channel 0;` | a factory between two units, and its optical channel |
| `M1: h q[0];` | unit M1 does this gate |
| `share e0: q[0] from M1 to M0;` | Bell pair e0 lets M0 read `q[0]`, as `q[0]@e0` |
| `close e0;` | the copy is erased and the pair is spent |
| `share e1: q[0]@e0 from M0 to M2;` | a copy is shared on, past a unit in the middle |
| `relay cx q[0], q[4] through q[2];` | the next four gates are one `cx`, by way of a data qubit in between |

While a qubit is shared, only gates that read it may touch it: as a control, or with a diagonal gate
(`z`, `rz`, `cz`, `rzz`, …). So one pair serves every gate up to the next change of the qubit. The gates
keep the circuit's order, except that gates on different qubits and gates that only read a common one
may pass each other.

## The unit programs (`.net`)

One program per unit, and one per link. A unit's program names only its own ions. What it needs from
outside, it receives.

```
link M0 -- M1 {
  try e0 until heralded;
  deliver e0 to M1.T0_2h, M0.S2;
}

unit M0 {
  receive e0;
  x e0;
  await e0.a from M1;
  if (e0.a) x e0;
  cx e0, q[1];
  …
```

| statement | meaning |
|---|---|
| `try e0 until heralded;` | the factory attempts the pair until its detectors announce one |
| `deliver e0 to M1.T0_2h, M0.S2;` | the two halves go to these loading ports |
| `receive e0;` | the unit takes its half, or waits for it |
| `if (e0.sign) z e0;` | which Bell state the detectors announced |
| `e0.a = measure e0;` | read the half; `.a` is the sender's bit, `.b` the receiver's |
| `send e0.a to M0;` `await e0.a from M1;` | a classical bit between units |
| `if (e0.a) x e0;` | a correction that waits for its bit |
| `reset e0;` | the ion is clean again |

## What is proved, checked and simulated

**Proved in Lean, once, for every program** (`qccd/distributed/ir/lean/`):

- `lower_correct`: the unit programs written from a distributed circuit leave the data in the circuit's
  state, for every herald, every readout and any number of failed attempts, also when the data is
  entangled with something outside the machine.
- `units_correct`: this stays true when the units and factories run on their own clocks.
- `accept_sound`: if the checker accepts a run of the hardware, the run did what the circuit does.

The theorems use Lean's three standard axioms and nothing else.

**Checked for each compiled program**: every row of the first table; that no bit is used before it was read
and no pair before it was heralded; the hardware rules, on the whole machine. The hardware program is read
back from its pulses, so a wrong pulse is found even if the text beside it is right.

**Simulated for each program of up to 12 qubits**: the pulses on a random state, compared with the
circuit's result. This is a second opinion that does not use the Lean checker.

**Taken as given**:

- The step from pulses to events (`readback.py`) is Python and not proved. The simulation is there to
  catch a mistake in it.
- Gates, readouts and delivered pairs are ideal. A failed attempt is modelled as leaving the data alone.
  Noise is not part of these checks.
- The hardware program is one run: `--seed` draws the failed attempts and the readouts, so its time is the
  time of that run. The `.dqc` and the `.net` hold for every run.
- The rule set `distributed` counts the rail from a factory to a loading port only while an ion is on it.
  This assumes electrodes that hold the rail closed in between. While it is open, the port holds one ion.

## Runs recorded before these languages

The other designs of the section were compiled earlier, each for the outcomes of its own run. Their two
middle layers are read back from the recorded run and held to the same checks. A correction whose bit was 0
was left out when such a run was compiled, and the page says so.

Their compiler, QCCDCert, keeps no order inside a trap, so in some of these runs an ion left its trap past
another one, which rule R42 forbids. `qccd/distributed/chain_swaps.py` finds those moves on the whole machine,
writes the physical swaps they need (18 us each), and gives the run a new shared clock from the same
scheduler. It repeats this until the swaps no longer change. Such an archive holds two things:

| File | What it is |
|---|---|
| `native-programs.json` | the program as compiled, without swaps, with its Lean receipts and its clock |
| `with-swaps.json` | the programs with their swaps and the clock the page plays |

The factory histories in the archive and the comparisons between designs use the clock with the swaps. A few
numbers are for the programs as compiled, and the text beside them says so: the open-ended bounds for the
ladder and the dual loop, whose proof is about the compiled programs, the average over 128 runs of the two
resident-ion controllers, and the on-demand comparison for Grover search. `check-endpoints --design` adds the
same swaps to the page it draws.

A program linked from several blocks has no recorded run of its own: its page samples one. The swaps are added
when the page is made (`check-native-sequence --design`), and every event keeps its place in the order, so a
controller still acts on the heralds and readouts it had. The heat of every ion is then followed again up to each
two-ion gate. The page gives the finish with and without the swaps. The completion times that Lean proves over all
outcomes are for the blocks as compiled, without them. `--prefetch` and `--online-prefetch` let two blocks
overlap; there the clock is shown as Lean checked it, and the Rules panel reports any move that needs a swap.
