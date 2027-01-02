# TSIR — the control IR

Layer 2 of the stack (PLAN §4). A TSIR program is a list of instructions over an
architecture, plus the metrics it *claims*. Two backends emit it — the importer that
brings in the shipped schedule, and (later) the compiler — and the same verifier checks
both.

```
qccd/ir/tsir.py         Instruction, Participant, TSIR, round-trip
qccd/ir/import_deck.py  the INLINE_DATA importer (M1's external oracle)
qccd/verify/replay.py   executes a program under a cost model
```

## Two design decisions

### One instruction is one concurrent cycle

A `simd` instruction carries **many** participants and a `gate` instruction carries
**many** pairs, because a broadcast-wired machine really does drive them together — that
is the entire content of R4's *"a class fixes (type, direction); participation is
variadic"*. Cost sums across participants; depth and duration take the maximum. That is
also the deck's own rule (*"one rigid hop takes the maximum primitive edge depth used by
any moving ion in that hop"*), and it is what makes "9.1 % batch utilization" a number
the IR can express at all.

### Cost, duration and quanta are annotations, not content

An instruction says *what moves where*. `qccd.verify.replay` computes what it costs under
a given `qccd.cost` model. Any annotation already present is a **claim**, and R9 is
exactly the check that the claims equal the replay.

That separation is why M1 and M2 run the *identical program* — under `DeckModel` and
under `CorrectedModel` — and every difference is attributable to the model rather than to
the schedule. `tests/test_golden_24ancilla.py::test_corner_hops_is_the_only_geometry_change_between_the_models`
asserts it: same moves, same contacts, same junction transits; different cost.

Claims are **model-scoped**. `meta.metrics_model` records which cost model produced them;
replaying under a different one reports R9 as *skipped, with the reason*, rather than as a
red failure that means nothing.

## Instruction types

| type | carries | notes |
|---|---|---|
| `init` | `placement`, `quanta` | must be the first instruction |
| `simd` | `class`, `mode`, `template` or `participants`, `holds` | one transport cycle; with `meta.train` it follows the step before it (below) |
| `gate` | `gate`, `pairs`, `sites`, `at` | many co-located pairs driven together |
| `swap` | `pairs`, `at` | a physical swap: each pair, two neighbours of one chain, exchange places (below) |
| `measure` / `reset` | `ions`, `at` | |
| `cool` | `broadcast` or `ions`, `background` | global by default: one op cools every ion; with `background` it lasts while the instructions after it run (below); with `meta.recool` it is the machine's short re-cool (below) |
| `barrier` | — | explicit synchronization, costs nothing; closes an open background cooling, and waits there for the rest of its time |
| `decode` | `ions` | call the decoder on those ions' outcomes; classical, costs no machine time |

```jsonc
{ "type": "simd", "id": 1, "class": "rotate_cw", "mode": "inter",
  "template": { "kind": "loop_shift", "loop": "L0", "delta": 13 },
  "holds": ["L0", "E0", "E1", ...],
  "cost": 1924, "steps": 39,
  "meta": { "batch": 0, "kind": "rotate", "hops": 13, "direction": "cw" } }

{ "type": "simd", "id": 2, "class": "dock", "mode": "inter",
  "participants": [ { "ion": "d108", "from": "S120", "to": "A120", "via": ["V120"] } ] }

{ "type": "gate", "id": 3, "gate": "CX", "mode": "intra",
  "pairs": [["d108", "a120"]], "sites": ["A120"] }
```

### The order inside a chain

Where an ion stands in its trap is part of a programme's meaning (`qccd.verify.chains`, the one
definition the compilers, the replay, the rules, the noise model and the page all keep): a
broadcast laser reaches one chain position a step (R34), and an ion leaves its chain only from the
end that faces the rail it leaves by (R42).  Position 1 is the end of a trap toward the previous
node of the ring it is a slot of, or else the end with the smaller coordinate along its rails.  An
`init` lists each site's ions from position 1; a move leaves by the end its first rail meets and
arrives at the end its last rail meets, a train keeping its order; and only a **`swap`** changes the
order in place.  A swap is a physical swap, never three two-ion gates: each of its `pairs` is two
ions next to each other in one chain, and they exchange places, every pair at the same two
positions `at: [k, k+1]` (one waveform, priced by the machine's `ion_swap`: 200 us and 2 quanta on
each ion on the paper's table).  It is also the only way two ions trade places: no transport passes
one ion by another (R44, a core rule since 2026-12-03) -- not two ions on one rail the opposite ways
in a step, not a route through a trap where an ion stands.  Where the two stand in two wells of one
trap (a C2LR leg holding two crystals, a WISE pair merged into one zone) the swap is merge, swap,
split, so a WISE pair trades by a merge half, a swap and a split half, and two C2LR crystals by an
enter, a swap and an exit.

A programme states the positions it reaches, and R0 holds it to them: a pulse, readout or reset
says the position(s) each operand stands at (`at`, the same in every trap it plays in), and a
transport participant where it stood in the chain it leaves and where it stands in the one it
joins (`"at": [left, joined]`).  The compilers write them; `qccd.compile.chain_order.explicit`
writes them, and the swaps every leaving ion needs, into a programme from a compiler that keeps no
order (qccdc).

```jsonc
{ "type": "swap", "id": 7, "pairs": [["a3", "d4"], ["a9", "d10"]], "at": [2, 3] }
{ "type": "simd", "id": 8, "class": "rotate_cw", "mode": "inter",
  "participants": [ { "ion": "a3", "from": "T1", "to": "T2", "via": ["E1"], "at": [3, 1] } ] }
{ "type": "gate", "id": 9, "gate": "MS", "pairs": [["a3", "d12"]], "sites": ["T2"], "at": [1, 2] }
```

### Native pulses and the two gate sets

An authored program may name a whole gate (`CX`, as above); a compiled one holds only the
pulses the machine fires, and there are two sets of them (`qccd/ir/gate_sets.py`):

| gate set | pulses | the entangling pulse |
|---|---|---|
| `ms` (the default) | `R`, `VZ`, `MS` | `MS(θ) = exp(−iθ/2 X⊗X)` |
| `rzz` | `R`, `VZ`, `RZZ` | `RZZ(θ) = exp(−iθ/2 Z⊗Z)`: Quantinuum's native set (H-series and Helios; arXiv:2003.01293, arXiv:2511.05465) |

`R(θ, φ) = exp(−iθ/2 (cos φ X + sin φ Y))` is the one-qubit pulse (Quantinuum's U1q) and
`VZ(λ) = diag(1, e^{iλ})` the frame change, which fires no laser; both are the same in the two
sets. A one-qubit pulse and a frame change name `ions` (`arity: 1`, one `params` entry per ion:
`[θ, φ]` or `[λ]`); an entangling pulse names `pairs`, with `[θ]` for each.

```jsonc
{ "type": "gate", "id": 9, "gate": "RZZ", "mode": "intra",
  "pairs": [["q0", "q1"]], "params": [[1.5707963267948966]], "meta": { "kind": "rzz", "op": [4] } }
```

The gate set is a compiler option (`gate_set`), never a property a reader has to be told: the
replay, the rules, the noise texts and `check_cert.py` read every pulse by its own name, and
price and noise either entangling pulse as the machine's one two-qubit primitive (`ms_gate`,
the `ms*` noise channels). What changes with the set is the one-qubit dressing of a circuit gate:

| circuit gate | `ms` | `rzz` |
|---|---|---|
| `cx c,t` | `R c, MS c t, R c, R t, R c`: 1 MS + 4 R | `R(−π/2, π/2) t, RZZ(π/2) c t, R(π/2, π) t, VZ(−π/2) c, VZ(−π/2) t`: 1 RZZ + 2 R |
| `cz a,b` | `H b, cx a,b, H b`: 1 MS + 6 R | `RZZ(π/2) a b, VZ(−π/2) a, VZ(−π/2) b`: 1 RZZ, no R |
| `rzz(θ) a,b` | `R(π/2, π/2)` on both, `MS(θ) a b`, `R(−π/2, π/2)` on both: 1 MS + 4 R | `RZZ(θ) a b`: 1 RZZ, no R |

`rzz(θ)` takes its angle as a number in radians: a Trotter step's coupling, or the small rotation
of a state injection. The routers play it as the one entangling pulse above; `qccdc` writes it as
`cx`, `rz(θ)`, `cx`, so with two.

The `VZ` is priced by the machine's physics, as before: it takes no time where the machine
declares a free frame change (`z_gate` at 0 µs, as the Helios nominal physics qccd-physics@3
does), and three one-qubit pulses where it declares none (`CostModel.gate_1q`: on a machine
whose beams are shared a Z is turned by three pulses). So in one-qubit pulse times a `cx` is 4
in `ms`, and in `rzz` 2 with a free frame change but 8 without; a `cz` is 6 (12 without) in
`ms` against 0 (6 without) in `rzz`. The rzz set is the faster one for a CX only on a machine
with a free frame change, which is the machine it was built for.

A program compiled in `rzz` says so in its `meta` (`"gate_set": "rzz"`) and in its
certificate's `claims`; a program in the default set says nothing, and is byte for byte what it
was before the second set existed. Every compiler takes the option:

```python
from qccd.qec import compile_with_qccdc                       # qccdc: needs a binary that has the option
compile_with_qccdc(qasm, arch, workdir, gate_set="rzz")
from qccd.compile import c2lr_router, wise_router, cyclone_router, helios_router, conveyor_router
wise_router.compile_with_router(qasm, arch_path, workdir, gate_set="rzz")     # and the other routers alike
```

```bash
qccdc_cli compile circuit.qasm --arch device.expanded.json -o prog --gate-set rzz
qccdc_cli gate-sets                     # what this binary lowers to: "ms", "rzz"
python -m qccd.compile.c2lr_router --circuit C --device D --expanded E --out DIR --gate-set rzz
qccd compile --board surface --gate-set rzz        # in a workspace; also `qccd ler ... --gate-set rzz`
```

A `qccdc_cli` built before the option ignores `--gate-set` and would compile to MS, so the
Python side asks the binary first (`qccdc_cli gate-sets`) and refuses, naming the way out,
rather than run it: build `Compiler/ocaml` from this source, or install a toolchain release
that lists `rzz`. QCCDCert, the verified compiler, lowers to `ms` only; a workspace run that
asks for `rzz` under `compiler: auto` is compiled by qccdc (or the C2LR router) instead, and
its result says which compiler ran.

## Calling the decoder

`decode` is the instruction that says where a measurement's outcome goes: down the wire
from the site where each named ion was measured to the decoder, and the decoder's frame
update on to the classical memory. Before it existed a compiled error-correction programme
measured its ancillas and stopped, and the studio's QEC-cycle layer drew a decoder that
nothing in the programme ever used.

```jsonc
{ "type": "decode", "id": 5382, "ions": ["q144", "q149", ...],
  "meta": { "kind": "decode", "window": 0, "reads": [565, 580, ...] } }
```

It is **classical**: it moves no ion, heats none, holds no rail and takes **no machine
time** -- the replay records it at `t0 == t1` with zero cost, and no rule sees it, because
the decoder works alongside the ions and only something that reads its answer would wait.
Its latency is real and is budgeted by the QEC-cycle layer (`qccd.analysis.feedback`), not
charged to the ions. That is what lets `qccd.compile.decode.insert_decodes` add one to every
leaderboard programme without moving a single ranking: every board's replayed time is
identical to the microsecond, under both cost models, with and without it.

**Authoring:** `p.decode()` sends every ion measured since the last decode, in the order
they were last measured; `p.decode(["a0"])` names them; with nothing measured it refuses
("nothing to decode ..."). The browser's `engine.js` twin is pinned by the programme lane of
`tests/test_engine_parity.py`.

**The pass** (`qccd.compile.decode`) calls the decoder once per *window*: a window ends
where an ion would be measured a second time, or where the programme ends. That is a whole
syndrome round when every check has its own ancilla, and a slice of one when ancillas are
re-used -- `ring144_24v a24` measures 144 checks with 24 ancillas, so it decodes six windows
of 24. New decodes take ids above every existing one (`id_seq`), so the certificate and the
circuit join, which key on instruction id, are untouched.

**On the page**, a decode frame lights the wires from every site where one of its ions was
measured, down to the bus, along it to the decoder and on to the memory, with the outcomes
moving down them as the frame plays (`qccd/viz/js/cycle.js`; `tests/test_board_decode.py`
measures it in pixels). The stage frames the classical floor too (`fit()` reads
`STAGE_EXTENT`), so the outcomes are seen arriving rather than leaving the picture.

## The movement template

```jsonc
"template": { "kind": "loop_shift", "loop": "L0", "delta": 1 }
```

This is not a compression trick. PLAN §1's thesis is that rigid rotation needs *exactly
one* movement template where an odd–even sort needs many, so the IR has to be able to say
"one template" in one object — counting them is how M4 will measure the claim.

`TSIR.templates()` returns distinct templates → machine cycles issued. A shift by `k` is
**not** `k` templates; it is the same unit-hop template driven `k` times, which is exactly
the property that makes one broadcast waveform enough. So the key normalizes to
`(loop, direction)` and the value counts unit cycles:

```python
prog.templates()
# {'loop_shift:L0:+1': 1159, 'loop_shift:L0:-1': 1513,
#  'class:dock': 396, 'class:undock': 396}
```

Four templates for the whole shipped schedule, independent of code size. It is four rather
than three because the schedule rotates in both directions, which is not obviously free
under broadcast wiring — see `Knowledge: q_bidirectional_rotation_template_count`.

The replay decomposes `|delta| > 1` into `|delta|` unit sub-cycles, each a real machine
cycle with its own depth, duration and rule check.

## Execution model

Instructions execute in list order, each atomically; `t0` of the next is `t1` of the
previous. That is honest for an imported barrier-scheduled artifact, and `holds` plus
explicit `t0`/`t1` leave room for the event scheduler of PLAN §7 pass 7 to overlap them
later without an IR change.

The replay owns no cost knowledge and no schedule knowledge. It carries per-ion `n̄`
**by component** — `shuttle`, `junction`, `split_merge`, `gate`, `anomalous` — because a
single opaque total cannot be checked against a published budget, and PLAN §0.4's budget
is stated as three named components.

```python
from qccd.verify import replay
res = replay(prog, arch, corrected_model())
res.quanta_components         # {'shuttle': 38649.6, 'junction': 194976.0, ...}
res.per_ion_quanta["d17"]     # {'shuttle': 268.4, 'junction': 1354.0, ...}
res.junction_transits["d17"]  # 453
res.us_by_class               # {'rotate_cw': 115900.0, 'dock': 65340.0, ...}
```

A `probe(instruction, current_quanta)` callback fires before each instruction; the cooling
pass uses it to read the `n̄` a cool is about to remove without the replay storing a trace.

## Background cooling

Everywhere else a programme is a list of steps whose durations add. A machine that cools one
region while it shuttles in another does two things at once, and the one construct that says
so is a cooling with `"background": true`:

```jsonc
{ "type": "cool", "id": 1, "ions": ["a", "b"], "background": true }
...                                     // instructions that run while it lasts
{ "type": "barrier", "id": 7 }          // closes it
```

```
cool a,b in background;                 the Hardware view and the Write pane
1 cool a b ; .background=true           the line form (tsir_text)
p.cool(["a", "b"], background=True)     the Python call
```

**Meaning.** Let `D` be the machine's cooling time and `S` the sum of the durations of the
instructions between the cooling and the barrier that closes it.

- The cooling starts where it is written and **the clock does not wait**: it advances by 0.
- Each instruction under it advances the clock by its own duration, as always.
- The next `barrier` closes it and advances the clock by `max(0, D − S)`: the rest of the
  cooling's time, or nothing if what ran under it took longer.
- The cooling itself lasts `max(D, S)`, from where it is written to the end of that wait
  (its `CycleRecord`, and the operation the rules see, span exactly that).
- **It takes effect at the barrier, not before.** The n̄ of its ions is reset there, and the
  noise model places the cooling's operation (its repump, the end of a leak window, the n̄
  the next gate sees) on the barrier's step. Under the cooling the ions warm with everyone
  else; a rule or a channel that reads them before the barrier reads them warm.
- A programme that never closes it is refused (R0); for the totals, its end closes it.

A programme without the construct is replayed, priced, judged and drawn exactly as before.

**What it must keep to.** The construct is legal only where the machine says it can do it,
and nothing may reach what is being cooled:

- the ions it names stand in sites whose zone type declares `"background_cool": true`
  (docs: the architecture schema; today only Helios's operation zones do);
- it names its ions (a broadcast cooling has nothing to keep clear of);
- a barrier closes it before the programme ends and before any other cooling starts;
- until then no instruction touches an ion being cooled or moves through a site one of
  them stands in.

Each of these is the replay's own finding (`CycleView.background`, a
`qccd.verify.rules.Background`: `opens` on the cooling, `under` on every cycle that runs
while it lasts, `closes` on the barrier, each with what it does that is not allowed). In
the rule language the operation that breaks one is not `well_formed`, so **R0** fails at
that step and says why; the older checker reports them as R4b, and an undeclared site as
R6. What may run under a cooling on a particular machine is that machine's rule: on Helios
**HS5** allows only transport among the storage ring, the junction and the cache
(docs/rule-language.md).

**Who reads it.** One reading, everywhere: `qccd.verify.replay` (the clock, the reset, the
`Background` on each cycle; `background_spans(prog)` lists them), `qccd.ruleset` (R0, HS5,
the words `background(o)` and `cooling_under(o)`), `qccd.evalset` and every noise model
built on it (the cooling's operation on the barrier's step), `qccd.debug` (a step says
which cooling it opens, runs under or closes), `qccd/viz/engine.js` and the Studio page
(the same clock in the browser, the cooled ions lit until the barrier, the Noise mode's
lanes), and the listings. It cannot be combined with a recorded clock (`meta.clock =
"recorded"`: there the times are stated) or with a merging cool (`c2lr_merge`).

**Example** (Helios, `helios98` at 4 m/s; cooling 3000 µs): `a`, `b` are cooled in a
two-qubit zone while the ring turns and two ions cross into the cache.

```
0 init a@UO1 b@UO1 c@R0 d@R1 e@R2 f@UC7
1 cool a b ; .background=true kind=cool_batch
2 simd helios_shuttle c:R0->UC0[ER0,EU0] ; kind=cache_load
3 simd helios_shuttle c:UC0->UC1[EU1] ; kind=helios_route
4 simd helios_rotate_ccw d:R1->R0[ER1] e:R2->R1[ER2] ; kind=helios_rotate
5 simd helios_shuttle d:R0->UC0[ER0,EU0] ; kind=cache_load
6 simd helios_rotate_ccw e:R1->R0[ER1] ; kind=helios_rotate
7 barrier ; kind=cool_done
8 gate MS a:b @UO1
```

| step | clock (µs) |
|---|---|
| 1 `cool … in background` | 0 → 0 (the cooling itself: 0 → 3000) |
| 2–6 transport | 0 → 904.832 |
| 7 `barrier` | 904.832 → 3000 (waits 2095.168) |
| 8 `gate MS` | 3000 → 3070 |

3070 µs, against 3974.832 µs with an ordinary cooling in the same place.

## A step that follows, and a re-cool

Two more things a machine does that a list of steps whose durations add cannot say. Each is
a note on an ordinary instruction (`meta`), each is timed by the replay, and each is played
only on a machine that prices it: on any other the programme is refused.

```
transport b:R1->UC0[helios_shuttle] along (ER1,ER0,EU0) with train=follow;      the Hardware view and the Write pane
2 simd helios_shuttle b:R1->UC0[ER1,ER0,EU0] ; train=follow                     the line form (tsir_text)
p.simd("helios_shuttle", [["b", "R1", "UC0", ["ER1", "ER0", "EU0"]]], train="follow")

cool a,b with recool=true;
3 cool a b ; recool=true
p.cool(["a", "b"], recool=True)
```

**A following step** (`"meta": {"train": "follow"}` on a `simd` of one ion) is one ion's move
directly after another ion's: a train through a junction. Let the step before it start at
`s`, and let `F` be the machine's following time (`primitives.train_follow.us`), or this
ion's own first rail's time if that is longer.

- Its ion sets off at `s + F` and travels for its own time `d`, as it would alone.
- The two are on the move together, so the clock advances only by what this step ends later
  than the one before: by `max(0, s + F + d − now)`, which is often nothing.
- Its heat, its cost and its steps are its own move's, whether it follows or not; the
  background heating of every ion follows the clock, as always.
- A follower may itself be followed: the next one sets off `F` after this one did.

It is refused unless the step directly before it is one ion's move too (not a rotation, not a
C2LR step, not on a recorded clock), unless its ion sets off from the site next behind that
ion's and goes along that ion's own route and no further, and unless the route crosses a
junction. The steps are replayed and judged one after the other, the leader first: one ion in
the junction at a time (R2) is then a matter of the following time.

**A re-cool** (`"meta": {"recool": true}` on a `cool`) is the short cooling a machine gives a
crystal it has just moved: it takes `primitives.recool.us` in place of the machine's cooling
time and resets the n̄ of its ions as any cooling does. It names its ions, and is neither a
broadcast nor a background cooling. WHICH ions may be re-cooled is not the replay's business
but a rule's: on Helios **HS8** allows it only to a pair that was cooled and has since shifted,
whole, one zone (docs/rule-language.md; the rule set `helios-shift`).

**Who prices them.** Today only Helios with its scheduler's steps declared
(`qccd.arch.helios.shift_machine`; a Goal 3 point's `scheduler`): a re-cool of 300 µs
(arXiv:2511.05465, Sec. II.3) and a following time of one ring pitch at the machine's speed
plus the junction's time (derived, not published).

**Who reads them.** `qccd.verify.replay` (the clock), `qccd/viz/engine.js` and the Studio page
(the same clock in the browser; a page's frames keep both notes), the Debug panel (it writes
both back into the programme the rules judge), `qccd.ruleset` (the words `recool(c)` and
`shifted_whole_since_cooled(i, t)`, HS8), and the listings.

**Example** (Helios, `helios98` at 4 m/s, with the scheduler's steps declared; following time
27.489 µs, cooling 3000 µs, re-cool 300 µs).

```
0 init a@R0 b@R1 c@R2
1 simd helios_shuttle a:R0->UC1[ER0,EU0,EU1]
2 simd helios_shuttle b:R1->UC0[ER1,ER0,EU0] ; train=follow
```

| step | clock (µs) |
|---|---|
| 1 `a` into the cache | 0 → 455.614 |
| 2 `b` behind it | 455.614 → 455.614 (on the move from 27.489 to 450.217) |

455.614 µs, against 878.343 µs as two steps one after the other.

```
0 init a@UO0 b@UO0 c@UC7 d@LO0 e@LO0
1 cool a b d e
2 simd helios_shuttle a:UO0->UO1[EU9] b:UO0->UO1[EU9] d:LO0->LO1[EL9] e:LO0->LO1[EL9]
3 cool a b d e ; recool=true
4 gate MS a:b @UO1
```

| step | clock (µs) |
|---|---|
| 1 `cool` | 0 → 3000 |
| 2 both pairs shift one zone | 3000 → 3187.5 |
| 3 the re-cool | 3187.5 → 3487.5 |
| 4 `gate MS` | 3487.5 → 3557.5 |

3557.5 µs, against 6257.5 µs with a full cooling in the re-cool's place.

## The importer

`INLINE_DATA` is one JSON object on line 344 of
`visualizer_24_ancillas_24_junctions_standalone.html`. The importer locates it by prefix,
not by line number, so an edit above it cannot silently change what gets imported.

It does **not** trust the artifact. Ion positions are recomputed by the replay from the
initial order and the rotation history, and the replay raises if a docking participant is
not where its instruction says it is — so every one of the 864 contacts is an assertion.
Totals can agree by coincidence in two places; 864 recomputed positions cannot.

Before importing anything it cross-checks the artifact's geometry against the
architecture: capacity, dock slots, ancilla sites, and every slot's side label and
position. A mismatch is an error, not a warning.

`completeness_report(prog)` reports what the artifact **omits**: it carries no ancilla
measurement and no reset, so the imported program is a transport-and-contact schedule
rather than a complete ESM round. The missing SPAM is ~1.0 ms and moves none of the M1 or
M2 numbers, but it is named rather than papered over.

## Round-trip

```python
prog.save("out/deck24.tsir.json")
again = TSIR.load("out/deck24.tsir.json")
```

`validate_program(prog)` shape-checks ids, types and required fields without needing an
architecture.

## Text

The JSON is what passes read; the text (`qccd/ir/tsir_text.py`) is what a person reads, and
what the gadget page lights line by line. They are the same program:
`parse_program(program_text(p)) == p`, held for every leaf program of the gadget library
(`tests/test_tsir_text.py`).

```
tsir msf15.produce+cooling          the program's name
arch msf15                          its architecture
id_seq 412                          the identity allocator's high-water mark
meta {"derived_from": ...}          its own metadata (JSON), if any
0 init f0@S0 f1@S1 | f0=0.1 f1=0.1  placement | n̄
1 simd rotate_cw ~L0 +3             ; op=ring kind=rotate
2 simd dock f3:S1->A1               ; op=ring
3 gate CX f3:f12 @A1                ; src=rm15.circ:41
4 gate H f0 f1 @A0 @A1              ; src=rm15.circ:32
5 measure f4                        ; src=rm15.circ:131
6 cool                              (alone: the broadcast cool)
```

A line starts with the instruction's id (an identity, not a position). After ` ; ` come
`key=value` pairs: the instruction's metadata, and, with a leading dot, one of its own
fields where it differs from what the line implies (`.mode=inter`, `.t0=12.5`). A value is
a bare word or JSON. A simd line is either the rigid rotation `~LOOP ±k` or one
`ion:from->to[via,...]` per participant; a gate line is pairs `a:b` or a batch of
single-qubit gates on bare ions.

## Modules

A whole run is too large to be one TSIR program, and most of it repeats. **TSIR modules**
(`qccd/gadget/modules.py`) write it once, on the architecture it runs on. Every hardware
instruction is then in exactly one gadget:

```
tsir modules 1
architecture fullstack_d3                    the floor, instanced
  place bench1 ppm_d3 48.0 12.0 16           a place: its master, where it is, its first resident ion
  road /door_bench1_in_a j0_6.s -> bench1.in_a chan9
  wire /wire_bench1_syn bench1.syn -> decoder.syn 5.0

program NAME                                 the program's own body
  block q0 126..134 ; born=1265.0 born_at=prep code=surface_d3 n=9 k=1
  ins 3 17 "zzy q0 q1" ; kind=call op=call blocks=["q0","q1"] gate=zzy
    call c0 89875.0 m0 zzy q0 q1 ; gid=153 ...      a composite gadget, called

gadget m0 zzy                                a composite gadget: one gate in one context
  ins 1 3 "ppm Z arg0 Z arg1 Z zzy1_l0 -> zzy1_o1" ; kind=ppm op=ppm.ZZZ ...
    run 45 42135.0 102850.0 ppm_d3.ppm.ZZZ @bench1 d0:arg0.0 ... f0:126 ...
    carry 12 41105.0 chan9.carry /door_bench1_in_a j0_6.s arg0 ; dep=[...] ...
    msg 3 121035.0 121040.0 /wire_bench1_syn bench1.syn -> decoder.syn 3 syndrome
    hold 0 1300.0 413230.0 x4 mem_d3.refresh @mem13 arg1 aX0:18 ...

leaf ppm_d3.ppm.ZZZ                          a leaf gadget: one op of one master, its TSIR
  tsir ppm_d3.ppm.ZZZ+cooling
  89 measure p0 ; op=ppm round=0 checks=["P0"]
```

- A `run` row names a leaf gadget (`master.op`) and the place it runs at. Its instruction
  `#89` is line `89 ...` of `leaf ppm_d3.ppm.ZZZ`. A `carry` names its road's gadget, a
  `hold` the memory's `refresh`. Only the decoder's and the archive's rows are classical:
  a modeled latency, named, with no TSIR.
- Rows sit under the logical instruction they carry out (`ins`), in time order. A
  gadget's parameter blocks are its caller's, so their ions are symbols (`arg0.3`). A list
  that is exactly one block's ions is written as the block's name.
- **Modular:** a leaf gadget is written once per master op, a composite once per context
  (the folded schedule's macro), and a call is one line. **Scalable:** FormalRV's
  largest example, three hours on the machine, is 827 files.
- **The same program:** `read_modules(write_modules(g)) == g`, exactly (`tests/test_modules.py`;
  FormalRV's largest example too: 687,690 rows). `python -m qccd.gadget modules DIR` reads modules and
  checks what they say: every leaf module must be the library's characterized op, and the
  place checks must hold per view (and on the expansion when it is small).
- A folded page writes its run to `hw/` beside it. The Stack's **Module** row cites the
  row and the instruction, `file:line`, and two boxes show those lines lit.
