# The programs of a distributed machine

A distributed machine is several QCCD units joined by links. Each link has a factory that makes Bell
pairs, one attempt at a time, and most attempts fail. The units, the links and the factories are
given. The compiler takes a circuit, or the Hamiltonian of a simulation, down to ion movement on
that machine, one layer at a time. Every layer is a text you can read, change and check.

| layer | file | what it says | checked against the layer above |
|---|---|---|---|
| Hamiltonian | `.ham` | spins, couplings, how long to evolve them | (the start) |
| Circuit | `.qasm` | gates on qubits, no machine | its rotations are the product formula's, for any number of spins |
| Distributed circuit | `.dqc` | the unit that does each gate, and every Bell pair | same gates as the circuit; operands at hand; ports free |
| Unit programs | `.net` | what each unit and each factory link does by itself | every run of them finishes, with the circuit's result (Lean) |
| Hardware | machine instructions | moves, pulses, factory attempts | it is one of these runs (Lean); the hardware rules hold |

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
M1: cx q[0], q[3];
M0: rzz(0.3) q[1], q[2];
close e0;
M0: rx(0.4) q[1];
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
keep the circuit's order, except that gates on different qubits may pass each other. Two gates on one
qubit never do, even when they commute.

### Many pairs at once

A heralded pair takes about 3 ms and a gate 0.2 ms, so the finish depends on how many factories work at the
same time. `schedule.py` plans that. It plays the circuit on the whole machine with typical durations: every
link starts a pair as soon as its ports are free, and every unit takes the next step that is ready. A step that
more work waits for goes first only where that finishes sooner, because another order costs extra shuttling.

| circuit | machine | pairs | alive at the same moment | finish |
|---|---|---|---|---|
| Ising model, 64 spins on a square lattice, 1 step | 16 pentagons in a 4 x 4 grid | 48 | 31 | 27.9 ms |
| the same | 16 H-trees in a 4 x 4 grid | 48 | 27 | 31.5 ms |
| Ising chain, 64 spins, 2 steps | 32 racetracks in a line | 62 | 20 | 24.5 ms |
| Heisenberg chain, 32 spins, 1 step | 16 racetracks in a line | 45 | 13 | 29.0 ms |

These are the published runs, so failed attempts are in the times. On a machine with one link, or with units
that have one loading port, the pairs still come one after another: there the machine is the limit.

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
| `reset e0;` | the ion is clean again, and its port is free for the next pair |

## What is proved, checked and simulated

The units and the links run at the same time, each at its own speed, and a factory may fail any number of
times. So the programs are a concurrent program, and they are specified and proved the way Leslie Lamport
does it: as a state machine in the temporal logic of actions (TLA).

**The machine** (`lean/Machine.lean`) is `Init ∧ □[Next]_vars ∧ WF(Next)`. Every unit and every link is a process.
A step does the next statement of one process, or is a failed attempt of a factory. Its state holds the
programs' positions, what was heralded and sent, and the quantum state of all ions.

**Proved in Lean, once, for every program that the checker accepts** (`accept_sound`). Whatever the heralds and
readouts say, whatever state the data is in (also entangled with something outside the machine), and however
fast each unit is:

- No loading port is ever kept by two pairs, and no correction comes before the readout it depends on.
- The machine never gets stuck: at every moment it has finished or some process can go on.
- If no process is held up for ever, the machine finishes. For a factory this means that one of its attempts
  is heralded one day.
- When it has finished, the data is in the state the circuit gives, and every communication ion is clean.

What is taken from Lamport, and where it is:

| idea | here |
|---|---|
| Behaviours that may stutter, `□`, `◇`, `WF`, and the rules INV1 and WF1 (*The Temporal Logic of Actions*, 1994) | `Tla.lean` |
| An inductive invariant, with a history variable for the steps taken | `Always.lean`, `invariant` |
| Tickets: pairs queue for a port or a line, and the lowest number goes first (the bakery algorithm, 1974) | `one_ion` in `Runs.lean` |
| Happened-before and the clock condition (*Time, Clocks, and the Ordering of Events*, 1978) | `clock_condition` in `Check.lean`: the recorded time is one clock that every unit agrees with |
| Refinement: the machine implements the circuit | `one_result`; as a refinement mapping in `tla/Circuit.tla` |

Lean does not search all interleavings. It needs one complete run, and the hardware's is one: the steps of
other processes never take back what a process waited for, so if one run gets to the end, every run does
(`goes_on`), and all of them do the same to the ions (`same_result`).

**The same programs for TLC**, Lamport's model checker, which does search all interleavings:

```
python -m qccd.distributed tla ising-4.zip --out ising-4
java -cp tla2tools.jar tlc2.TLC -config ising-4/Case.cfg ising-4/Case.tla
```

TLC finds the same properties by other means, for small cases: four spins on two units have 201 states, six
spins on three units 7,482. The number of states grows fast with the units. Lean's check does not search, and
the largest published case takes it a few seconds.

The theorems use Lean's three standard axioms and nothing else.

**Checked for each compiled program**: every row of the first table, and the hardware rules on the whole
machine. The hardware program is read back from its pulses, so a wrong pulse is found even if the text beside
it is right.

**The Hamiltonian**: the circuit's gates are read as rotations about Pauli products and compared with the product
formula's. That is exact, for 4 spins as for 100. The distance from the formula to exp(-iHt) is computed
from the matrices up to 10 spins. For more it is the commutator bound of Childs et al., Phys. Rev. X 11, 011020.

**Simulated for each program of up to 12 qubits**: the pulses on a random state, compared with the
circuit's result. This is a second opinion that does not use the Lean checker.

**Taken as given**:

- The step from pulses to events (`readback.py`) is Python and not proved. The simulation is there to
  catch a mistake in it.
- Gates, readouts and delivered pairs are ideal. A failed attempt is modelled as leaving the data alone.
  Noise is not part of these checks.
- The hardware program is one run: `--seed` draws the failed attempts and the readouts, so its time is the
  time of that run. The `.dqc` and the `.net` hold for every run.
- A factory attempt takes the time of the optical model (`circuit.py`), about 1 ms with the delivery of the ion.
  The length of the rails between the factory and the port does not add to it.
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
