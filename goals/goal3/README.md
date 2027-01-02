# Goal 3: one code at a time, every architecture

**Question.** For each fixed QEC code, which trapped-ion architecture runs its memory experiment
fastest, and which with the lowest logical error rate, when every architecture may take any
size its rules allow?

Goal 1 asked for the best design over every code and every machine at once, which leaves too
many dimensions free to be a well-defined question. Goal 3 fixes the code and sweeps one axis,
the architecture. It is Fig. 3 of the QCCD Studio paper. (Goal 2, on the same Leaderboard, is the
verified resource estimate for Shor's algorithm.)

On qccd.academy it is the page `board/goal3/`, and each code is a board of the official server
(`goal3_<code>_mem@1`, BB72's `@2`, [boards.py](boards.py)), so anyone can submit a design for it. Those
boards still grade on the earlier physics; see "Open".

## The fixed codes

These are Alex's syndrome circuits, plus one HGP code of ours (Alex had none yet). A code's experiment is its Z memory for d rounds, read out
in the program, every ion reset, then its X memory for d rounds, read out by the grader: one
program, one submission, and a round fails when either memory does. The CNOT order is the
circuit's own; the compiler never reorders it. The checks and the two fixes are in
[CODES.md](CODES.md).

| code | [[n,k,d]] | ions | schedule |
|---|---|---|---|
| surface 3 / 5 / 7 | [[d²,1,d]] | 17 / 49 / 97 | N-Z, hook-safe (circuit distance d) |
| colour 3 / 5 / 7 | [[(3d²+1)/4,1,d]] | 10 / 28 / 55 | off-the-hook, one auxiliary per plaquette (distance d−⌊(d+3)/6⌋) |
| BB 72 / 108 / 144 | [[72,12,6]] / [[108,8,10]] / [[144,12,12]] | 144 / 216 / 288 | Bravyi et al., depth 8 (circuit distance 6 for BB72) |
| HGP 58 | [[58,16,3]], the Hamming [7,4,3] code's product with itself | 100 | Tremblay–Delfosse–Beverland coloration, X then Z, 7 layers each (circuit distance 3) |

Every code but BB108 and BB144 is a board. Those two are checked but neither released nor swept;
see "open".

## The architectures

Six. Three as the team's transport deck ("QCCD Transport Architectures", Ke, 2026-11-06) defines them:
their shuttling rules, hardware, parameters and cost models, with Ke's feedback on the first sweep
("QCCD Studio Feedback", 2026-11-07). [DECK.md](DECK.md) maps every item of both to what happens to it
here, and lists the readings taken where the documents leave a gap, each open or answered. The
definitions and the sizes tried are data in [families.py](families.py). The Goal 3 page's cost table
(feedback F1) lists every term each family pays. Two more came in as submitted architectures on the Rules
page (2026-11-19): Quantinuum's Helios floorplan and a conveyor.  The sixth is the default QCCD grid, Goal 3's baseline
before the deck, back at the team's request (2026-11-23).  The team's comments on the pages of 2026-11-20 and
11-23 changed three of them and added two rules; [DECK.md](DECK.md) lists each comment with what was done.

| family | machine | swept, per the deck | rule set | compiler |
|---|---|---|---|---|
| Grid | the default QCCD machine: a x b X-junctions with a trap on every rail between them, every ion shuttled by itself | a, b | `grid-deck` | qccdc (the released compiler), its general router, its laser steps split by chain position |
| C2LR | Cx x Cy cells, an X-junction and two legs each, one crystal per leg, moved by swap-or-stay steps (Yb-Ba, the demonstrated diagonals); two crystals trade legs by an enter, a `swap` instruction and an exit | Cx, Cy | `c2lr-deck` | the baseline C2LR router |
| WISE | Cx x Cy cells, a junction zone and h gate zones each, sorted by parallel switched swaps (a pair trades its ions by a merge half, a `swap` instruction and a split half), one kind of operation across the chip in a step | h, Cx, Cy | `wise` | the baseline WISE router |
| Cyclone | one ring of x traps of up to n ions, L-shaped junctions at its corners; data still, ancillas rotating in lockstep, each swapping its way to its trap's edge to leave; every trap holds the same number of ions (Y5), spare ions filling a trap that would be short; at least as many traps as ancillas (Y6) | x >= ancillas, n <= 30 | `cyclone-deck` | the baseline Cyclone router |
| Helios | Quantinuum Helios's published floorplan (arXiv:2511.05465), to scale since 2026-12-02 (Ke Sun's slides "Helios Rules and Layout", H19-H20): an 82-site storage ring 2.8 mm across that turns, one X junction, and on each of two legs a cache of 8 sites, four two-ion operation zones at 750 um (the 2nd and 4th run two-qubit gates, H6) and 49 sites of leg storage, 15.3 mm in all | fixed (one point; codes over its qubits get none) | `helios-deck` | the baseline Helios batch router |
| Conveyor | data traps that stand still beside one or two conveyor loops that carry the ancillas; a loop turns as one (R39) and turns its corners on bends, never on a trapping site (R40), and the ancillas hop into the traps they face to gate: gates run only in those traps (R41) | data traps (one data qubit each, or two), loops | `conveyor-deck` | the baseline conveyor router |

Every family heats and cools by the same rule (R7) and time (3 ms), and in every family a laser step
reaches one chain position (R34).

All six compilers keep the circuit's gate order. For Cyclone that departs from the deck's S6, which
assigns all X checks to one rotation and all Z checks to the next: Goal 3 runs one circuit per code on
every architecture (the project owner's decision, 2026-11-06). So Cyclone takes as many rotations a
round as the circuit's order needs, about 3 on surface d=3, and judges order by R25, not R26.

The earlier WISE, a grid with broadcast wiring, is retired; its rows and the earlier Grid's and Conveyor's are in
`results/pre_deck/`.  Three more folders hold rows the comments of 2026-11-20 and 11-23 superseded:
`results/loop_by_general_router/` (the first Conveyor: a loop with dock spurs that qccdc's general router compiled,
shuttling ions one at a time along the loop), `results/uneven_traps/` (Cyclone rings whose traps held different
numbers of ions) and `results/helios_fewest_crossings/` (Helios before its ring turned the quicker way). The first sweep on the deck, before the
feedback (Cyclone cooling free, its gate swap time only, WISE's swap in two halves, no R34), is in
`results/deck_r1/`.

## A point, and what it is scored by

A point is one (family, size), on the code's experiment from its release, with only the Lean
certificate step left out ([sweep.py](sweep.py)):

1. **the physics:** qccd-physics@3, the numbers of the team's Helios Nominal Noise Model (2026-11-05),
   with the deck's prices where the model has none: `qccd.arch.c2lr`, `qccd.arch.wise`, `qccd.arch.cyclone`;
2. **the compile**, by the family's own compiler, with the cooling pass on the `helios` table;
3. **the rules**, the family's own set, judged as the grader judges an entry's declared set. A program
   that breaks one is recorded and not sampled;
4. **time per round:** the replayed program divided by the 2d rounds of both memories;
5. **LER per round:** qccd-noise@3 sampled by stim with the release's budget and seed (matching for the
   surface code, BP-OSD otherwise), 1 - (1 - p_Z)(1 - p_X), with a 95% interval. BB72's Cyclone points
   sample in batches of 500 shots rather than the release's 10,000 (`--ler-batch 500`), with the same seed and
   the same stop at 200 failing shots: past threshold, every shot of a batch fails, and BP-OSD took up to 11 hours
   to decode one 10,000-shot batch of hgp58's (the grader stops a job at an hour). A row's `ler_budget` says
   which;
6. **the hardware census:** electrodes, DACs, switches, lasers and area, by the deck's formulas (`census` in each row).

A size a compiler refuses, or that breaks a rule, is recorded with its reason and counted under its family.

## Break-even

A design is beyond break-even when its logical error rate per round and per logical qubit,
p1 = 1 - (1 - p_L)^(1/k), is below the error of the physical two-qubit gate it is built from. p_L is the
LER per round above; k is the code's `qec.logical_qubits` in its release (1 for the surface and colour codes,
12 for BB [[72,12,6]], 16 for HGP [[58,16,3]]). The gate's error is read from the noise model's own settings,
`r_2q + leak_2q` of `qccd.qec.noise.describe(<model>)`: its depolarizing error and its leakage, for a gate on
cold ions (5.39e-4 + 2.4e-4 = 7.79e-4 under qccd-noise@9). So a later model moves the line with it.

The verdict is by the 95% interval: **beyond** when the interval's upper end is below the line, **not
beyond** when its lower end is above it, **open** in between. A design's margin is the gate's error over p1.
The study's page (`qccd/site/goal3.py`, `_break_even`) draws it three ways from the same rule: a first
section with the counts and every design of every code against the line, the line on each code's chart of
the logical error rate (there at the rate of the whole block, 1 - (1 - p)^k), and a margin beside each rate
in the tables. It is drawn under the full model only: a ladder rung with a factor switched off is not the
machine's gate.

The line is each code's own: the model of the campaign that holds its cases, or the model its archive rows
name. The eight codes stand under one model, and the first section's counts are drawn only then.

## Reproduced experiments

Two published experiments are run again beside the study, to show how close its model comes to a real
machine before it predicts anything: Quantinuum Helios's colour-code memories (arXiv:2610.24077) and IonQ's
eight codes on a 40-ion stationary chain (arXiv:2606.06455). They are not among the eight codes. They are a
campaign of their own kind, `reproduction` ([docs/goal3-tasks.md](../../docs/goal3-tasks.md)), whose manifest
carries the value each paper measured, and the study's page draws them as one group after the eight codes
while that campaign is open. A reproduced experiment may be under a noise model of its own, case by case: the
chain is sampled under its own model and under the study's unchanged. [repro.py](repro.py) holds every name
(the user's, 2026-12-25) and the chain model's settings as data.

**The chain** is campaign `goal3-repro@1`, and it is made of *recorded rows*, not cases (the user's choice,
2026-12-25: rows now, a machine page later). Its schedule is hand-built from the paper's Appendix C, so the
study's compiler did not write it, no rule set checked it, and the grader cannot grade it: the experiment
rejects shots with a leaked ion and estimates the rate with a fit over six circuits. So the rows are the
rates one computer sampled, kept as recorded, each with its circuits and the script that samples them as a
download; nobody claims them. [chain40/](chain40/) is all of it:

- `codes.py`, `schedule.py`, `pricing.py`: the eight codes, the hand-built schedule (its cycle times are the
  paper's within 0.8%) and its price under a noise model's published numbers;
- `ionq-chain-noise@1` (`qccd/evalset/library/`, registered in `qccd.qec.noise.MODELS`): the study's channels
  with the chain's own numbers and one fitted number, the two-qubit gate's error;
- `recorded.json`: the counts of the recorded runs (16,000 shots a circuit under the chain's model, 600,000
  under `qccd-noise@9`), and `circuits.sha256.json`: every circuit as those runs sampled it. The build writes
  the 192 circuits again and stops if one differs;
- `estimate.py`: the paper's Eq. (1), fitted, with a 95% bootstrap interval; `sample.py`: the script a zip
  carries.

```
python goals/goal3/chain40/build.py --out <dir> --created 2026-12-25
```

writes `<dir>/goal3-repro@1.json` (the manifest: eight tasks, four rows each, X and Z under both models) and
`<dir>/repro/goal3-repro@1/<task>.zip`. The zips go to the site's `board/goal3/repro/goal3-repro@1/`; the
manifest is loaded once with `add-campaign`. **Helios** comes later as a campaign beside it,
`goal3-repro-helios@1`, with real cases; the page draws every open reproduction campaign in the one group.

## Helios, compiled three other ways

The campaign's Helios rows are compiled by the baseline batch router, which sends every ion back to the storage ring
after each batch. They stay as they are (the project lead, 2026-12-27: "We don't replace, instead we show every
results on website, with animation (Must be debuggable) and necessary explanation"). Beside them the page shows the
same circuits on the same machine (`helios98`), under the same physics and noise model, compiled three other ways:

- **the campaign's router with leg storage and background cooling** (`compile_with_router(..., background_cool=True)`,
  `qccd/compile/helios_background.py`): a finished batch waits in leg storage, and the next batch is sorted into the
  cache while a region cools (rule HS5);
- **a dedicated scheduler**, another compiler, written for the reproduction of arXiv:2610.24077 and kept with that
  reproduction's files. Its programmes are judged by `helios-deck` like any other, and each is in its row's kit;
- **that scheduler as validated against Helios's experiments**, which is in this repository
  (`qccd/compile/helios_scheduler.py`; a point with `"scheduler": true`): sixteen ions a cooling, the crystal shift
  with its short re-cool, trains through the junction. Its machine is `helios98` with the re-cool and the train step
  declared (`qccd.arch.helios.shift_machine`), and its programmes are judged by `helios-shift`: `helios-deck` and the
  re-cool's rule, HS8.

These are **recorded rows**, in [helios_routers.json](helios_routers.json): each rate was sampled once, on one computer,
with the campaign's own kit, to the precision standard. They are in no campaign, nobody cross-checked them, and the
study's counts, charts and family bests do not count them. Every row has its own design page beside the campaign's
(`board/goal3/p/<code>/helios98_leg_storage.html`, `helios98_scheduler.html`, `helios98_validated.html`), listed by
the Debug page under its own rule set, and its kit
(`board/goal3/routers/<code>/<page name>.zip`). [helios_routers.py](helios_routers.py) makes them:

    python goals/goal3/helios_routers.py compile CODE [WAY] --work W # legs (the default) or validated: compile, judge, circuits
    python goals/goal3/helios_routers.py sample CODE WAY --work W    # shards of the row's kit, to 400 logical errors
    python goals/goal3/helios_routers.py pages --work W --out OUT    # each row's design page
    python goals/goal3/helios_routers.py zips --work W --out OUT     # each row's kit
    python goals/goal3/helios_routers.py collect --work W --campaign FILE   # helios_routers.json and pages.json

`collect --campaign` copies the campaign's own Helios row and every other family's best from the campaign as the
official service serves it, for a page that cannot reach the service; a page that can reads them live. A row whose
folder `--work` does not hold stays as the file has it.

### The scheduler with the shift, in the repository

A later version of that dedicated scheduler is in the repository: `qccd/compile/helios_scheduler.py`. It cools a
batch of **sixteen** once, gates the four pairs in two-qubit zones, shifts every pair one zone as a crystal, re-cools
them for 300 us and gates the other four, and it takes ions through the junction one behind another (arXiv:2511.05465,
Sec. II.3; slide rules H8, H9). Three things go together, and a Helios point that says `"scheduler": true` selects all
three (`sweep.py`: `device_doc`, `compile_point`, `families.rule_set`):

- the **compiler**: `helios_router.compile_with_router(..., scheduler=True)`;
- the **machine option** `qccd.arch.helios.shift_machine`: zone rails that carry a pair, `primitives.recool` (300 us,
  the paper's figure) and `primitives.train_follow` (a ring pitch at the machine's speed plus the junction's time:
  derived, not published). The replay refuses a re-cool or a following step on a machine that prices none;
- the **rule set** `helios-shift`: `helios-deck` and HS8 (a re-cool only for a pair that was ground-state cooled and
  then shifted whole one zone).

`"transport_scale": s` on such a point multiplies every transport time by `s` (the rails through their speed, the
split, merge, in-chain swap and junction crossing directly, each keeping its heat); without it the times are the
table's at the point's speed. No point of `families.points_for` asks for the scheduler, so the campaign and the
recorded rows above are compiled as they were.

## The shuttling speed

The main figure prices a rail at each family's own fixed time whatever its length: 5 us in the noise model's
example clock, 10 us for a Cyclone move, half of WISE's t0, 400 us for a C2LR swap.  [speed.py](speed.py) runs each
family's lowest-error point with every ion carried at one speed, from 1 to 35 m/s (`results/speed/<code>.jsonl`),
over its machine's REAL distances: the team's table of sizes (slide of 2026-11-30, `qccd.arch.sizes`) gives each
element's length, so a rail is 187.5 um from a C2LR or Grid trap to its junction, 150 um between WISE gate zones and
200 um to a junction zone, 250 / 350 / 450 um between Cyclone traps of up to 5 / 15 / 30 ions, 250 um between
Conveyor loop slots, 106 um a step round Helios's ring.  A rail takes its length over the speed and heats as the
speed's square (`qccd.arch.speed`, with its sources); a C2LR swap is 750 um of travel and a WISE swap two halves of
its path.  The rows priced at one 464 um pitch for every family are kept in `results/speed_one_pitch/`.  The Goal 3
page no longer draws these rows (2026-12-04): its speed charts are the noise ladder's, on the paper's table (below).  Which speed the main figure should take is with the team
([DECK.md](DECK.md), reading 18).

The point pages draw each machine at its real size with its real DC electrodes (`sizes.drawn`): 9 pairs on a C2LR
or Grid site at 37.5 um, 3 on a WISE gate zone, 5 / 7 / 9 on a Cyclone trap, 3 on a Conveyor site, and 5 x 5 on a
WISE, Cyclone or Conveyor junction.  Helios publishes no electrode layout; since 2026-12-02 it is drawn to scale at
50 um a unit from the slides' lengths (`qccd.arch.helios`), so its rails are priced as drawn: 106 um round the ring,
835 um from the junction to the first cache site, 237.5 um between cache sites, 750 um between operation zones,
1139 um across the gap to leg storage and 128.6 um between storage sites.

```
python goals/goal3/speed.py --code surface5            # after the sweep: each family's best point, 1 to 35 m/s
python goals/goal3/sweep.py --code surface5 --speed 4  # or a whole sweep at one speed (results/variants/speed4/)
```

## The final run: a campaign of shared tasks

The final run compiles every point once more on the paper's error model, exactly (qccd-physics@6,
qccd-noise@6: Table II, Eqs. 1-2 and App. B; 4 m/s for every family, priced on each machine's real
geometry by `qccd.arch.paper`, every operation its table time),
with Cyclone's Y6 and, on every machine since 2026-12-03, R42 (an ion leaves its trap from the end of its chain:
the in-chain swap, now a physical swap and an instruction of its own, `swap`) and R34 (a broadcast laser reaches one
chain position a step), and the sampling
is shared ([docs/goal3-tasks.md](../../docs/goal3-tasks.md)). Since 2026-12-04 Cyclone is swept over every even
ring from a trap an ancilla up to a trap a data qubit, six sizes at most, level or not (`cyclone.traps_for`): with
Y6, only rings whose traps divide the ancillas had left most codes one size; surface3, 5 and 7 now have two,
color7 and hgp58 six (campaign `goal3-paper@6`, which leaves out the Helios cases of color5, color7 and surface5:
their rows are prepared, but their kits were not built). The operator compiles, judges and fixes each
case's noisy stim circuit without sampling it (`results/final/<code>.jsonl`, folders in `work_final/`), then
builds one kit per case and the campaign's manifest ([campaign.py](campaign.py)):

```
python goals/goal3/sweep.py --code surface5 --prepare --workers 3              # 4 m/s (the paper's table) unless --speed
python goals/goal3/campaign.py build --campaign goal3-paper@2 --work goals/goal3/work_final --out out/goal3/campaign
```

A kit is the case's reproduce zip; `python run.py --seed S --shots N --result result.json` in it samples one shard.

A published campaign never changes. Cases of it compiled again (another compiler for one family) are a campaign
of their own, a revision (`kind: revision`, docs/goal3-tasks.md): `campaign.py build --of <campaign> --what
"<how they were compiled again>"` writes its manifest from the rows of those cases alone (`--results`, `--work`).
The study page draws a revision's case in the place of the case it revises once it has shots, and keeps the
revised case on the page. The rows of `goal3-paper-helios@1` (Helios's five points compiled by the dedicated
scheduler, 2026-12-30) are in `results/revised/goal3-paper-helios@1/`.

A revised case's noise runs are a noise campaign of their own, of the revision:

    python goals/goal3/ladder.py run --code CODE --points POINT --prepare-only --final goals/goal3/results/revised/<revision> --rows goals/goal3/results/ladder/revised/<revision> --work W
    python goals/goal3/ladder_campaign.py build --of <revision> --of-manifest <its manifest> --revises goals/goal3/results/ladder/campaign/index.json --rows goals/goal3/results/ladder/revised/<revision> --work W --gate-sets ms --campaign <id> --seed-base <unused> --out <dir>

The second writes the programs' runs alone (the logical circuit's are the published noise campaign's) and an
index.json that is the published one with these runs under `revised`; the study page then draws the revised
case's own runs in its noise sections (docs/goal3-tasks.md).

## The noise ladder: the gap a uniform model leaves

Resource estimates simulate a code's circuit under one probability p (1e-3 or 1e-4) on every location. [ladder.py](ladder.py)
takes each family's fastest case of the final run from that uniform model to the paper's full error model, one factor at a time
(`qccd.qec.noise_ladder`; the project lead, 2026-12-04: surface codes first, leakage folded as qccd-noise@6 folds it):

1. **the logical circuit**: uniform p = 1e-3 and 1e-4 (reference lines), uniform at the Helios 2Q gate's p everywhere, then each
   operation at its own table probability;
2. **the compiled program, fixed**: native gates and SPAM with free, cold transport, then + gate leakage, + crosstalk, + idle
   dephasing, + idle leakage, + background heating, and the shuttling factors last: shuttle time (rails at 4 m/s, junctions), split
   / merge time, swap time, cooling time, junction heat, split / merge heat, swap heat. The last step is qccd-noise@6 exactly, and
   `ladder.py` checks its SHA-256 against the campaign's. Noise channels are switched on `qccd-noise-ladder@1` (qccd-noise@6 with a
   switch a channel); time and heat on the priced machine (`noise_ladder.machine_variant`);
3. **leave one out**: the full model less each factor, the order-free view;
4. **compiled again** (`ladder_off` in `sweep.device_doc`): transport that leaves no heat, and no heat at all, so the cooling
   pass drops the coolings it no longer needs.

On the fixed program the heat steps change nothing: the compiler cools before any gate whose ions exceed n-bar 1, and a split
and a merge leave 2, so the heat a gate meets is about 1e-3 quanta and heat costs only the coolings (3 ms each). Compiled again
with cold transport, the program cools far less often but its gates meet the background's heat, up to 0.95 quanta at 9.5e-4 a
quantum, and on surface3 its rate rises.

These two runs are not the cost of heat alone. A cooling also repumps a leaked ion, and with no heat every program cools once in all
(24 to 2,855 times under the full model), so leaked ions stay leaked and most cases do worse than under the full model. Checked on
surface5 `c2lr7x7`: 8.8e-4 a shot without heat against 1.2e-4 under the full model, and 0.92e-4 against 1.0e-4 when every leak is folded
into depolarizing noise (4,000,000 shots each).

Helios's HS7 asks for a cooling after every move, whatever the heat, so under `helios-deck` these two runs are refused. Since 2026-12-24
they are judged by [helios-heat-study.rules](helios-heat-study.rules): `helios-deck` with the heat budget every other architecture has
(R7) in place of HS7's cooling. No other run uses it (`families.rule_set`). Their cases are the campaign `goal3-ladder-helios@1`, which
the study page reads together with `goal3-ladder@5` (`ladder_campaign.py build --add-to`).

`ladder.py speed` compiles each case again at each speed on the paper's table (`pricing: paper` in `sweep.device_doc`: every rail
its length over the speed, its heat the background's over its time) and samples the full model and free, cold transport.

```
python goals/goal3/ladder.py run   --code surface3 --max-errors 1000 --max-shots 50000000   # results/ladder/surface3.jsonl
python goals/goal3/ladder.py speed --code surface3 --max-errors 1000 --max-shots 50000000   # results/ladder/speed/
python goals/goal3/ladder.py topup --code surface7 --workers 10                             # the short circuits, pooled
```

**Every case, both gate sets, and as a campaign** (the user, 2026-12-05: every case of the leaderboard gets
the ladder, as an open task). `ladder.py run --pick all --gate-set ms rzz` takes every case of the final
run, at the release's budget (200 failing shots or 2e6 shots), on @6's own compiles where `--roots`
holds them (it checks their SHA-256), each distinct circuit sampled once and its rows written as copies:

```
python goals/goal3/ladder.py run --code surface5 --pick all --gate-set ms rzz --roots ../QCCD-chain/goals/goal3/work_final --workers 8
python goals/goal3/ladder_campaign.py build --of goal3-paper@6 --of-manifest goal3-paper@6.json     --campaign goal3-ladder@1 --seed-base 20261205 --out <dir>       # manifest.json, kits/ladder/..., index.json
```

surface3/5/7 and color3/5 are sampled here: every case, MS and RZZ, 32 steps each, the steps that do not
compile kept as `compile_failed`. color7, bb72 and hgp58 decode with BP-OSD, about 20 minutes a sample on
color7, so they run with `--prepare-only`: every step is compiled and recorded as a `prepared` row (its
circuit's SHA-256 and time per round, no rate), and the shared campaign samples them. Their archive view
stays sparse until the campaign's rates come in.

`ladder_campaign.py` makes the noise ladder campaign (`kind: noise_ladder`, docs/goal3-tasks.md): a case
for each distinct circuit of each case's steps, the logical circuit's steps once a code. Its
`index.json` is kept in `results/ladder/campaign/`, and the Goal 3 page's Noise model menu reads it.

`topup` samples each circuit still short of 1000 failing shots again, once per distinct circuit (a uniform step is one
circuit for every family), in shards of the first sample's size with the seeds base + 1, base + 2, ... (at most 30 shards a
circuit), and every row of the circuit carries the pooled estimate with its shards (`ler.shards`). On 2026-12-04 it brought
surface5's uniform 1e-4 from 87 to 1107 failing shots (6e8 shots), surface7's program and +gate_leakage rows past 1000,
and surface7's uniform 1e-4 from 4 to 124 (3e9 shots, the shard limit).

The Goal 3 page draws both under "The gap a uniform noise model leaves" (`qccd/site/goal3_ladder.py`): first every code at once, whatever tab is open (a summary table of every gap, the gap against uniform 1e-4 and 1e-3, all of shuttling and 1 against 16 m/s as bars a family, every factor's leave-one-out weight as a heatmap, and each code's gap split into its factors on one scale), then the open code step by step. These are not published
numbers: the published model is qccd-noise@6 and its campaign.

## The figure

For each code there are two panels: (a) time per round, (b) LER per round. The x axis is the
architecture family, with sizes smallest first; each family's best point is in colour and
labelled, and every other size is grey. Run [plot.py](plot.py) to get `figures/<code>.{png,pdf,svg}`,
`figures/overview.pdf` and `figures/summary.md` (the table behind the figure).

```
python -I goals/goal3/make_codes.py --builders <Alex's builders, patched>   # stim, qLDPC, igraph
python goals/goal3/boards.py                                                # the releases, once
python goals/goal3/sweep.py --code surface5 --workers 3                     # no qccdc: the routers are Python
python goals/goal3/rules.py --work goals/goal3/work                         # each point against its family's set
python goals/goal3/plot.py                                                  # matplotlib
```

The site page draws the same points live, with the official entries on each code
(`qccd/site/goal3.py`; the server's `GET /official/v1/goals/goal3`).

**Every point opens its own page.** A reference point opens its studio page: the ions moving on
its machine, the program against the circuit, the rules, and the noise model's stim program
block by block. An official entry opens its page on the server. A size whose program broke a
rule has a page too, listed under "The sizes that failed". [pages.py](pages.py) builds the
pages from the sweep's `work/` folders. Each page replays its program, and the replayed time
must equal the results row. The pages are served at `board/goal3/p/<code>/<point>.html`.
[pages.json](pages.json), their index, is committed; the pages themselves are not (up to 45 MB
each). They are stored on the server only as `.html.gz` and served with nginx's `gzip_static`
(`deploy/official/README.md`, "Goal 3's point pages"). With `--gzip` a page also loads the Studio from the
site, as every design page there does, so it opens on the site only; without it, a page stands alone.

```
python goals/goal3/pages.py --out <dir> --work goals/goal3/work [<other trees' work> ...] --gzip
```

## Who does what (10/26 plan)

- architectures and their rules: Ke
- codes: Alex
- CNOT order: Keyi
- ion shuttling: John
- noise model and decoding: Zhuangzhuang, Jaewon, Yuewen
- site and AI assistance: John, Bingran

## Open

- **The official boards are not on this model yet.** `goal3_<code>_mem` releases still fix qccd-physics@2 and
  qccd-noise@2, and their physics lock has no way to give each family its own prices. They hold no entries.
  This sweep uses their circuits, detectors, budgets and seeds. Moving them means new releases, and a lock
  that recomputes a family's prices from its parameters rather than trusting a machine's own.
- **[DECK.md](DECK.md), "Readings":** answered on 2026-11-07: the idle leakage rate (the report's), crosstalk
  under parallel readout (a simulation assumption, kept and labelled), the cooling (the same for every family),
  the GateSwap's error (3 x the two-qubit gate's) and C2LR's enter and exit (fine for now). Open: the values the
  feedback leaves to the noise-model team (F1), the chain-position frame R34 reads, and others. Each is one
  number here; changing one means sampling again.
- **Cooling decides much of the time comparison.** Every family pays 3 ms for each batch of gates that needs it,
  Cyclone after every rotation.
- **Chip-wide crosstalk decides the larger codes' error** (the noise ladder, 2026-12-04). qccd-noise@6 charges every measured ion's
  7.2e-5 on every ion outside the measured batch, with no spatial dependence (App. B), so it grows with the ion count: at surface7
  (97 ions) leaving it out lowers each family's rate 10 to 20 times, more than any other factor. The paper's table labels it a
  modelling assumption; the question is with the noise-model team before the paper leans on it.
  **Answered 2026-12-14 (Ke Sun): crosstalk by distance, qccd-noise@7.** After a measurement step every unmeasured ion is
  disturbed once: at the nearest-ion rate 2.1e-4 if a measured ion shares its trapping site, at the global rate 4.3e-5 otherwise
  (Helios' 4.8e-5 average is (3 x 2.1e-4 + 94 x 4.3e-5) / 97), whatever the number of ions the step reads out; in the circuit,
  DEPOLARIZE1 3.15e-4 and 6.45e-5. Releases 4 (BB72: 5) pin it ([boards.py](boards.py)); everything else is releases 3's, a
  measurement at 150 us and a reset at 20 us included (adopted values, `primitives.measure.us` and `primitives.reset.us` of
  qccd-physics@6). On the d = 3 surface code the crosstalk budget moves by +12% on Cyclone (which reads out one ion a step,
  in shared traps), -20% on Grid, -51% on Conveyor and -79% on WISE and C2LR (which read out in batches). The campaigns
  loaded before it, and the noise ladder (`qccd-noise-ladder@1`), are on qccd-noise@6 and stay there. The campaign
  `goal3-paper@8` (2026-12-15) samples releases 4: `goal3-paper@7`'s 231 programs with every circuit written again
  (`campaign.py renoise`; its rows, which carry no rate yet, are in [results/noise7/](results/noise7/)), and every
  point's page ([pages.py](pages.py)) is drawn under qccd-noise@7.
  **2026-12-15 (Ke Sun): a measurement takes 120 us and a reset 10 us, the paper's values.** They are qccd-physics@7, which
  releases 5 (BB72: 6) carry; qccd-physics@6 and the releases that carry it keep 150 us and 20 us. The programs are the
  same ones once more: `campaign.py renoise` prices each kit's machine by the new table, times and judges its program
  again and writes its circuit, and compiles nothing. The campaign `goal3-paper@9` (2026-12-16) samples them and
  `goal3-paper@8` is closed; the rows are in [results/physics7/](results/physics7/), every round 0.01% to 0.84%
  shorter than its row of results/noise7/, and every point's page is drawn again on the new table.
  **2026-12-16 (Yuewen Hou and John Ye): leakage is simulated, qccd-noise@8.** A leaked ion skips its gates and
  disturbs its gate partner, reads out at random and is repumped by the cooling before its next gate; Stim cannot
  hold it, so Clifft 0.14.0 samples each point's `circuit.clifft` and the decoder's prior (`circuit.stim`) folds
  every leak into depolarization as qccd-noise@7 did. Releases 6 (BB72: 7) pin it, on the same qccd-physics@7. The
  programs, machines and times are goal3-paper@9's: `campaign.py renoise` wrote every circuit again, compiling and
  timing nothing; the campaign `goal3-paper@10` samples them, `goal3-paper@9` is closed, the rows are in
  [results/noise8/](results/noise8/), and every point's page is drawn under qccd-noise@8. A shard of a leaking case
  counts 100 logical errors and is at most ten of its code's table shards (BP-OSD: five): Clifft draws a shot tens of
  times slower than Stim.
  **2026-12-17 (Ke Sun's comparison of the draft with qccd-noise@8): the paper's error model as its draft reads,
  qccd-noise@9 on qccd-physics@8.** No background heat over a split, merge, swap or junction crossing, whose own heat
  is the whole (each such row priced net of the background the replay accrues); a junction crossing adds its 1 us to
  the rails'; a C2LR crystal that stays pays what one that swaps does; a two-ion gate pays for the mean of its two
  ions' heat; a standalone reset disturbs nobody; and no program cools before its first gate (`drop_start_cool` in
  [sweep.py](sweep.py): every ion starts cooled; it stays only where it is the program's one cooling, as on the
  noise ladder's cold machines, which rule R7c would otherwise refuse). Releases 7 (BB72: 8) pin it. Every point is compiled again
  (`sweep.py --prepare`), its rows in [results/final/](results/final/); the compile behind goal3-paper@7 to @10 is
  kept in [results/final_paper7/](results/final_paper7/). The campaign `goal3-paper@11` samples them and
  `goal3-paper@10` is closed. The noise ladder is taken apart again on the same model (`qccd-noise-ladder@2`,
  leakage sampled): `goal3-ladder@5`. 3,553 cases, compiled on 2026-12-19 and 20 for every point in both gate
  sets and at 1, 2, 8 and 16 m/s in MS; the rows are in [results/ladder/](results/ladder/), the ones behind
  `goal3-ladder@1` to `@4` (qccd-noise@6) in [results/ladder_paper7/](results/ladder_paper7/). Nothing is sampled
  here: the campaign's pooled results are the page's numbers.
- **The gate swap decides Cyclone's error.** At 3 x the two-qubit gate's error on every hop where a data ion stands
  in the way, it is most of Cyclone's budget, and every ring larger than the most compressed is past threshold on
  the larger codes ([DECK.md](DECK.md), reading 4). The paper's logical error rates suggest it does not charge
  this; the question is with Ke.
- **The compilers are baselines.** WISE's router is greedy over the deck's step types and takes real steps rather
  than the paper's worst case. Cyclone's placement is annealed over one round. Neither is tuned, and C2LR's router
  still gives the same time on several sizes.
- **32 of the 217 pages animate only part of their program.** A page holds 20,000 frames, and most of WISE's
  programs on the larger codes are longer (BB72's reach 195,000 instructions). Such a page says "truncated", and its
  self-check covers the frames it animates. Its numbers are always the whole program's.
- **Certificates:** the sweep skips the Lean step. `qccd/verify/check_cert.py` accepts the certificates of all
  217 compiled points for transport and for each qubit's gate order (run by hand on 2026-11-19 to 11-22; `tests/test_goal3_deck.py`
  keeps one point of each family). A family's best point should go through the full grader before the paper quotes it.
- **The HGP code is ours, not Alex's.** Alex had no explicit HGP construction yet, so Goal 3 took the textbook one
  on 2026-10-30, with the published coloration schedule ([hgp_code.py](hgp_code.py), [CODES.md](CODES.md)). Alex may
  replace it.
- **Colour-code decoder:** the sweep decodes the colour code with generic BP-OSD. A colour-code decoder (e.g.
  Chromobius) would be fairer before the codes are compared with each other. Architectures are still compared
  fairly within a code.
- **BB108 and BB144** are checked but not swept.
