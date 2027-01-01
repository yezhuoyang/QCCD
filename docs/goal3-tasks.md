# Goal 3 as shared tasks

Goal 3's numbers used to come from one person's computer: every point compiled, sampled and decoded
in one sweep (`goals/goal3/sweep.py`), the slow part being the sampling. This document is the
contract for running it as **tasks** that every signed-in collaborator can take, run locally (by
hand or through their agent) and submit, with several submissions per case so that each published
number is cross-checked.

**Releases 7 (BB72: 8), 2026-12-17: the paper's error model as its draft reads (`qccd-noise@9` on
`qccd-physics@8`; Ke Sun's comparison of the draft with `qccd-noise@8`).** Five corrections, every one the
draft's: (1) no background heat while an ion is transported: a split, merge, in-chain swap or junction crossing
carries the table's heat and nothing besides (App. B), so its row is priced net of the background the replay
accrues over its time; a linear shuttle's heat is the background's over its time, kappa_lin d, as before; (2) a
junction crossing adds its 1 us to the rails' time, where it overlapped them; (3) a C2LR crystal that stays pays
what one that swaps does, the travel and one crossing ("both outcomes incur the same duration and heating");
(4) a two-ion gate pays for the mean of its two ions' heat, n_gate = (n_a + n_b) / 2 (Eq. 2), where it took the
hotter ion's; (5) a standalone reset disturbs nobody: the crosstalk is the measurement's alone, near and far,
once a measurement step. And every program starts without a cooling: every ion begins cooled, and the compiler
cools before a gate only when an ion of it is over n-bar 1 (`sweep.drop_start_cool`). The circuit, the
detectors and the LER budget are releases 6's; the programs are new, compiled again (`sweep.py --prepare`), so
nothing pools from `goal3-paper@10`. Leakage is sampled by Clifft as in releases 6.

**Releases 6 (BB72: 7), 2026-12-16: leakage is sampled (`qccd-noise@8`, Yuewen Hou and John Ye).** The
current Goal 3 releases pin `qccd-noise@8`: `qccd-noise@7` with its leakage simulated rather than folded into
depolarization. An ion that leaks leaves the qubit: a gate it takes part in is skipped and disturbs its
computational partner, its readout is 0 or 1 at random, and the cooling before its next gate repumps it (to |0>
with 0.78, to |1> with 0.10, otherwise it stays leaked). Stim cannot simulate a leaked ion, so every kit
carries two circuits: `circuit.clifft`, which **Clifft** 0.14.0 (`clifft.noncomp`, online execution) samples,
and `circuit.stim`, the decoder's prior, with every leak folded as before. `run.py` samples `circuit.clifft`
with Clifft on every core (`--workers W` for fewer), seeded with the shard's seed, so the same seed gives the
same shots on any number of threads; sinter never samples a leaking case, and the server refuses a shard of
one that Clifft did not draw or that names another `circuit.clifft` (`clifft_sha256`). A contributor needs
**Python 3.12 or newer** and `pip install clifft==0.14.0` (in the kit's `requirements.txt`). Clifft draws a
shot 50 to 100 times slower than Stim, so a leaking case's shard counts 100 logical errors, not 200. The
circuit, the detectors, the physics (`qccd-physics@7`) and the LER budget are releases 5's.

**Releases 5 (BB72: 6), 2026-12-15: a measurement takes 120 us, a reset 10 us.** The current Goal 3
releases carry `qccd-physics@7`: the paper's table with these two durations (Ke Sun, 2026-12-15: the
paper's values; `qccd-physics@6`, which releases 3 and 4 carry, had 150 us and 20 us, adopted a day
earlier). Nothing else changes: the circuit, the detectors, the noise model (`qccd-noise@7`) and the
LER budget are releases 4's. A shorter readout and reset shorten a round and every idle window that
holds one, so each case's noisy circuit is new and its results do not pool with a campaign on releases
4. The compiled programs stay: `campaign.py renoise` prices each kit's machine again by the new table
(only the `measure` and `reset` rows change on any of the six families: their `us` and their notes), then times
the program and judges it by its rules again, as a compile does, and writes the circuit; a kit whose
machine is not its release's pricing of itself is refused. The two durations are on the study page
(the cost table's "readout" and "preparation, reset" rows) and in every point's machine
(`machine.arch.json` of its kit, `primitives.measure.us` and `primitives.reset.us`). The Fault-tolerant
Hamiltonian Simulation section stays on `qccd-physics@6` (`qccd.hamsim.machine.PHYSICS_ID`), the table
its records were compiled on.

**Releases 4 (BB72: 5), 2026-12-14: measurement crosstalk by distance.** Goal 3's releases 4 and later
pin `qccd-noise@7`: the paper's error model below with one channel changed (Ke Sun, 2026-12-14). After
a measurement step every unmeasured ion is disturbed once, at the nearest-ion rate 2.1e-4 if a
measured ion shares its trapping site and at the global rate 4.3e-5 otherwise, whatever the number of
ions read out (qccd-noise@6 charged 7.2e-5 on every ion outside the batch for each ion read out).
On releases 4 a measurement takes 150 us and a reset 20 us, as before (adopted values). The circuit, the detectors,
the physics and the LER budget are releases 3's. Every campaign loaded before it ran on
`qccd-noise@6` and keeps its results; a case's noisy circuit changes with the model, so its results
do not pool into a campaign on releases 4. To see the channel at work, open a point's page, enter the
Noisy mode and go to a measurement: the ions beside a measured ion carry `crosstalk_near`, every
other unmeasured ion `crosstalk_far`.

Decisions (the project lead, 2026-11-30):

- **The final run** compiles every point once more on the paper's error model, exactly
  (`qccd-physics@6`, `qccd-noise@6`, `qccd.arch.paper`; Table II, Eqs. 1-2 and App. B as of
  2026-12-01; the user: "100% consistent with the paper"). Every operation takes the table's time
  on every architecture (no WISE shim or residual drive, no Cyclone chain-length gate law); a gate
  is preceded by a global cooling only if either ion's n-bar exceeds 1; an idle window runs from an
  ion's last gate, measurement or reset to its next, a virtual frame change leaving it intact; a
  standalone reset adds 3.5e-6 crosstalk on every ion outside its batch. A rail's
  shuttle time is its real length divided by **4 m/s** for every family (the lengths are the
  team's sizes slide, `qccd.arch.sizes`); every ion heats at the background's 29 quanta/s, at rest
  or moving, so a shuttle's heat is kappa_lin d = Gamma_bg d / v (7.25 quanta/m); a junction
  crossing adds 1 us and 4e-3 quanta; a split and a merge take 80 us and leave 1 quantum each;
  an in-chain swap is a physical swap, 200 us and 2 quanta, with no gate error. Each family's own
  steps are composed from those rows (a C2LR swap-or-stay is 750 um of travel and one crossing, a
  WISE swap a merge, an in-chain swap, a split and its path, a Cyclone hop an in-chain swap, a
  split, its rails and a merge), and the grader prices a design the same way. The run also has
  Ke's Cyclone rule (**Y6: a Cyclone ring has at least as many traps as the code has ancilla
  qubits**), Cyclone's in-chain swap judged (the deck's S7: added to `cyclone-deck` as Y7 on 2026-12-01, and since
  2026-12-03 the core rule **R42, an ion leaves its chain from its end**, on every machine; a swap is a physical
  swap, a `swap` instruction of its own, and a broadcast laser reaches one chain position a step, R34, on every
  machine) and the Goal 3 compilers' broadcast packing, WISE's odd-even reconfiguration and C2LR's
  one-axis gates (rule C11).
- **Compiling is central**: the operator compiles every case, checks its rules and fixes its noisy
  stim circuit. A case is published only when its program holds every rule of its family's set.
- **Sampling is shared**: a task is "sample this case's fixed stim circuit with these seeds and
  decode it with this decoder". It needs no QCCD code: stim, numpy and the decoder.
- **Trust is a fixed kit plus a cross-check**: the server checks every result against the kit (the
  stim circuit's SHA-256, the seed it issued, the decoder) and publishes a case only when at least
  two different people's results agree.

## Words

- **campaign**: one fixed set of cases, e.g. `goal3-paper@2`. Its manifest never changes once
  published; a new compile is a new campaign. A case it compiled to the same circuit as an earlier
  campaign keeps that circuit's results (below, "A result belongs to its circuit").
- **case**: one point of the sweep, `<code>/<point>`, e.g. `surface3/grid4x4`.
- **shard**: one piece of a case's sampling: `shots` shots drawn with one `seed`.
- **result**: what one shard's run produced, uploaded by one person.
- **variant**: a case run with one gate set and one decoder. Results are pooled and cross-checked
  only within a variant.

## Variants: the gate set and the decoder are the participant's choice, declared (2026-11-30)

The project lead: "The user should be able to set up their own decoder/basis gate set in the
simulation, but they need to fill in a form to specify the decoder/basis gate they use. They are
not allowed to change the circuit and noise model."

- **Fixed, always**: the case's logical circuit (the release's QASM), the machine, the speed, and
  the noise model (`qccd-noise@3` on `qccd-physics@3`). Nobody uploads a circuit or a noise model.
- **Gate set (`ms` or `rzz`)**: it changes the compiled programme, so the operator compiles every
  case in **both** sets and each case has one fixed stim circuit (and one kit) per gate set:
  `gate_sets: {"ms": {stim_sha256, kit}, "rzz": {stim_sha256, kit}}` in the manifest. A gate set a
  family cannot compile to is absent for that case (and said why: `gate_sets_refused`). A
  participant picks the gate set when claiming; the result's `stim_sha256` must be that gate
  set's circuit.
- **Decoder: any**, declared. `run.py --decoder pymatching|bposd|beam` runs the three the project
  ships (beam: IonQ's beam search, `QCCD_BEAM_DECODER`), each with settings on the command line;
  a participant may instead decode the kit's `circuit.stim` with their own decoder. Either way
  the result declares the decoder: `{name, version, config, description, url}` — `name` and
  `version` required; a decoder the project does not ship also needs `description` (what it is,
  one or two sentences) and `url` (code or paper). The website's submit form asks for these and
  fills them from `result.json` when `run.py` wrote it.
- **Variant key** = `(gate_set, decoder name, decoder version, canonical JSON of decoder config)`.
  Status (pooling, disagreement, finished) is per variant: a variant is finished when it reaches
  the target with at least two people agreeing.
- **The leaderboard**: a case's point on Goal 3 is its **reference variant**: `ms` with the case's
  default decoder (the manifest's `decoder`), as before. Every other variant is listed with the
  case (gate set, decoder, its own rate, status, contributors), and the Goal 3 page has a selector
  to draw the points of one gate set and one decoder instead. Nothing is ranked across variants
  without saying so.
- **Another version of the reference decoder** (2026-12-20, a colleague's question on PyMatching 2.3.1
  beside 2.4.0): the server marks every version of the case's own decoder `reference` and pools the
  one with the most shots. The pages label only that one reference; the others are folded under
  "Show N other versions of PyMatching, not counted" on the Tasks page and are not offered by the Goal 3
  page's selector. Their results stay on the server.
- **Claims** name the gate set (`{case, gate_set}`; default `ms`); the decoder is declared only
  when the result is submitted. Seeds stay one sequence per case, so no two shards of a case, in
  any variant, share a seed.

### Any decoder, reproducible by anyone (the project lead, 2026-11-30)

"The leaderboard will show all this information: who submitted this simulation, with what gate
set, what decoder. And our platform should also be able to produce the code (a zip file) with
that user-specified decoder/gate set for others to verify. Our platform should support all
different decoders, both gate sets."

- **A decoder others can run.** A result whose decoder the project does not ship must carry the
  decoder itself, in one of two forms, declared in `decoder.source`:
  - `{"kind": "pip", "requirement": "somedecoder==1.2.3", "entry": "somedecoder.qccd:make"}` — a
    published package and a factory in it; or
  - `{"kind": "file", "filename": "my_decoder.py", "entry": "my_decoder:make", "sha256": "...",
     "text": "<the file, at most 1 MB>"}` — one Python file, uploaded with the result.
  The factory takes the experiment's `stim.DetectorErrorModel` and returns a callable mapping a
  `numpy` bool array of detection events, shape `(shots, detectors)`, to the predicted
  observable flips, shape `(shots, observables)`. A decoder object with sinter's
  `compile_for_dem` interface is accepted too (`run.py` adapts it). The shipped decoders
  (pymatching, bposd, beam) need no source: `run.py` has them.
- **run.py** runs a custom decoder with `--decoder-module <file.py or module>:<factory>`
  (and `--decoder-name/--decoder-version` for the declaration); the result then carries
  `decoder.source` with the file's text (or the pip requirement) so the server can keep it.
- **The server keeps the source** (never runs it), deduplicated by sha256, and **builds a
  reproduction zip per variant**: `GET /v1/campaigns/<cid>/cases/<code>/<point>/variants/<vid>.zip`
  = that gate set's kit + (for a custom decoder) the decoder file or a requirements line + a
  `REPRODUCE.md` naming who submitted the variant's results and the exact command for each of
  their seeds, e.g. `python run.py --seed S --shots N --decoder-module my_decoder.py:make --result r.json`.
  `<vid>` is a short stable id of the variant key. The zip says, first line of REPRODUCE.md, that a
  custom decoder is code written by the named person: read it before running it.
- **The leaderboard shows, for every result**: who submitted it, when, the gate set, the decoder
  (name, version, settings; a custom one links its source and description), seed, shots, errors,
  and its verdict; and for every variant a **Download and reproduce** button for that variant's zip.

## The campaign manifest (`qccd.goal3_campaign.v1`)

Written by the operator after the final compile (`goals/goal3/campaign.py build`), served at
`GET /official/v1/campaigns/<cid>` and loaded into the server by
`python -m qccd.official.service add-campaign <manifest.json>`.

```json
{
  "schema": "qccd.goal3_campaign.v1",
  "id": "goal3-paper@2",
  "title": "Goal 3, final run: the paper's table, every family at 4 m/s",
  "created": "2026-12-01",
  "source": {"repository": "https://github.com/QCCDStudio/qccdstudio", "commit": "<sha>"},
  "model": {"noise": "qccd-noise@3", "physics": "qccd-physics@3", "speed_m_s": 4.0, "gate_set": "ms"},
  "seed_base": 20261201,
  "cases": [
    {"id": "surface3/grid4x4", "code": "surface3", "family": "Grid", "point": "grid4x4",
     "release": "goal3_surface3_mem@1", "rounds": 3, "ions": 17,
     "T_round_ms": 38.2, "rule_set": "grid-deck", "rules_failed": [],
     "decoder": {"name": "pymatching", "label": "Minimum-weight perfect matching (pymatching 2.4.0)", "config": {}},
     "stim_sha256": "<64 hex>", "kit": {"url": "kits/surface3/grid4x4.zip", "sha256": "<64 hex>", "bytes": 123456},
     "target": {"errors": 200, "max_shots": 2000000, "shard_shots": 100000, "min_contributors": 2}}
  ]
}
```

`kit.url` is relative to the Goal 3 page (`/board/goal3/`).

### The target is a count of logical errors (2026-12-12)

A rate's 95% interval is as wide as its logical errors are few, whatever the shots: about
1.96/sqrt(F) of the rate either way. So a rate is compared with another only once it rests on
`COMPARE_ERRORS` = 400 logical errors, where the interval is within 10% of the rate
(`qccd/qec/precision.py`, the one number the campaign builder, the Goal 3 page and `run.py` share).
Campaigns up to `goal3-paper@6` stopped at 200 (within 14%), which could not separate designs a
quarter apart.

`campaign.py build` therefore writes `target.errors` = 400. With `--rates` (the pooled rates of an
earlier campaign of the same cases, a file or `GET /v1/campaigns/<cid>/rates`) each case's shard is
sized by the case's own rate: `shard_shots` is the shots expected to count `SHARD_ERRORS` = 200
logical errors, so two people's shards finish a case, and `max_shots` is `HEADROOM` = 5 times the
shots 400 errors are expected to take (never under the release's own ceiling), so the ceiling is a
safety stop and not the way a case finishes. A shard is at most 100 of the table's shards for
matching and 5 for BP-OSD, so it stays minutes of sampling. The target then also records
`shard_errors` and `rate_estimate`. A case with no rate yet (under 10 pooled errors) keeps the table's shard and the
release's ceiling.

`campaign.py retarget --from <old manifest> --campaign <new id> --kits <dir> --out <dir>
--seed-base <its own>` makes such a campaign from an existing one without compiling: every kit is
made again with the current `run.py`, the new name and the new target, every other file byte for
byte (`qccd.qec.reproduce.retarget`; each kit is first checked against the old manifest's SHA-256,
and `--fetch <server>` downloads a missing one). Every circuit keeps its SHA-256, so the server
pools the results already accepted, and the manifest records `retargeted: {from, ...}`.

**On production since 2026-12-12** (the project lead: "we should set ±10% as the goal"): `goal3-paper@7`
is `goal3-paper@6` retargeted this way (seed base 20261212; 231 cases, each sized by its pooled rate), and
`goal3-paper@6` is closed. Of `@6`'s 134 finished cases, 62 held 400 pooled errors and stay finished; 72
(203 to 384 errors) are unfinished again until they hold 400. The noise ladder is `goal3-ladder@3`, of
`goal3-paper@7` (since 2026-12-13; seed base 20261214; 2,584 cases: the uniform baselines, the full model
with one factor off, and the two recompiles). It replaced `goal3-ladder@2` (3,997 cases, 1,413 of them
steps of the fixed order described under "Experiment 2" below), which like `goal3-ladder@1` before it
never had a claim and is closed. The Tasks page states the criterion above its cases (`#finished`): enough data, two
people, agreement, and the goal of 400 logical errors.

**On production since 2026-12-15**: `goal3-paper@8`, the same 231 cases and compiled programs under releases 4
(BB72: 5) and `qccd-noise@7` (seed base 20261216), and `goal3-paper@7` is closed. A new noise model writes a new
circuit for every case, so nothing pools from `@7`: every case starts with no shots, each shard sized by the
case's pooled rate in `@7`. The campaign was made from `@7`'s kits without compiling anything again:

```
python goals/goal3/campaign.py renoise --from <@7's manifest.json> --kits <the folder that holds its <code>/> \
    --work <work dir> --results-out <rows dir>
python goals/goal3/campaign.py build --campaign goal3-paper@8 --work <work dir> --out <out dir> --results <rows dir> \
    --rates <@7's pooled rates> --seed-base 20261216
```

`renoise` takes each kit's program, machine and detectors, first writes the old model's circuit again and requires
the kit's own bytes, then writes the circuit under the current releases' model; its rows are in
`goals/goal3/results/noise7/`. `goal3-paper@7` keeps its results, rates and kits, and the noise ladder
`goal3-ladder@4` (3,508 cases, `qccd-noise@6`) still takes `goal3-paper@7` apart: the study page draws the noise
runs and the speed runs beside `@7`'s cases and says which model each is under. A ladder under `qccd-noise@7`
has not been built.

**On production since 2026-12-16**: `goal3-paper@9`, the same 231 cases and compiled programs once more, under
releases 5 (BB72: 6): `qccd-noise@7` on `qccd-physics@7`, a measurement at 120 us and a reset at 10 us (seed base
20261217), and `goal3-paper@8` is closed. Every round is shorter, by 0.01% to 0.84%, so every circuit is new
and nothing pools from `@8`: every case starts with no shots (the shards are still sized by the case's pooled rate
in `@7`). `@8` was open for a day; the 60 of its cases that had shots keep them, with their rates, on record.
Made from `@8`'s kits by the same two commands (`renoise --from <@8's manifest.json>`, `build --campaign
goal3-paper@9 --seed-base 20261217`): `renoise` first writes each kit's circuit again from its own machine and
requires the kit's bytes, then prices the machine by the releases' table, times the program and judges it by its
rules again, and writes the new circuit. Its rows are in `goals/goal3/results/physics7/`, each beside the row
of `results/noise7/` it came from (`renoised_from` names the circuit, the table and the round it had). The noise
ladder `goal3-ladder@4` stays on `qccd-noise@6` and `qccd-physics@6`, and the study page says so above its runs.

**On production since 2026-12-17**: `goal3-paper@10`, the same 231 cases and compiled programs under releases 6
(BB72: 7): `qccd-noise@8`, the model of `@9` with leakage sampled by Clifft (Yuewen Hou's model, PR #54), on
`qccd-physics@7` (seed base 20261218), and `goal3-paper@9` is closed. Every circuit is new (the decoder's
`circuit.stim` folds a leak into a depolarization, and `circuit.clifft` is the circuit Clifft samples), so nothing
pools from `@9`: every case starts with no shots, each shard sized by the case's pooled rate in `@9` where it had
10 logical errors or more and in `@7` otherwise. Clifft takes a shot tens of times longer than Stim, so a
leaking case's shard grows at most 10 times the table's (BB-OSD: 5) and stops at 100 logical errors: a shard is a
million shots at most and minutes of work. Made from `@9`'s kits by the same two commands (`renoise --from <@9's
manifest.json>`, `build --campaign goal3-paper@10 --seed-base 20261218`); the rows are in
`goals/goal3/results/noise8/`, each naming the `@9` kit circuit it came from (`renoised_from`).

**On production since 2026-12-18**: `goal3-paper@11`, 234 cases (the 231 and the three Helios cases left out of `@6`
to `@10`), every point compiled again under releases 7 (BB72: 8): `qccd-noise@9` on `qccd-physics@8`, the paper's
error model as Ke Sun read it against `qccd-noise@8` (seed base 20261219), and `goal3-paper@10` is closed. Programs
and circuits are new, so every case started with no shots. Leakage is sampled by Clifft, as in `@10`.

**On production since 2026-12-20**: `goal3-ladder@5`, the noise campaign of `goal3-paper@11` (seed base 20261220;
3,553 cases: 2,133 with one factor off, 936 at another shuttling speed, 452 compiled again without heat
and 32 logical circuits). It takes the place of `goal3-ladder@4`, which was `qccd-noise@6`'s and closed on
2026-12-17. Every program is compiled for it under `qccd-physics@8` and every circuit written by
`qccd-noise-ladder@2`, `qccd-noise@9` with a switch on each channel, its leakage sampled by Clifft. Only the logical
circuits are `@4`'s (a uniform model has no machine in it), so only their results count in both. A case is sized by
its base case's pooled rate in `@11` times the share of it the same step had in `@4`
(`ladder_campaign.py build --of-rates --prior-rates --prior-of-rates`): before this a run with a factor off kept the
release's 2,000,000 shots, at which many cases of distance 5 and 7 would have counted as finished with some 50
logical errors. **When the error model changes, its noise campaign is part of the same rollout**: the study page
draws the two side by side.

**Beside it, `goal3-ladder-helios@1`** (made 2026-12-24, seed base 20261224): the ten Helios cases `goal3-ladder@5` left out,
its programs compiled again without transport heat and without any heat. Helios's rule HS7 asks a pair to be cooled
after every move, whatever its heat, and these two runs drop the coolings the heat budget does not need, so
every such program broke it. In these two runs alone Helios is judged by `goals/goal3/helios-heat-study.rules`: all of
its deck but that clause, with the heat budget every other machine has (R7). A published campaign cannot take new
cases, so they are a campaign of their own, and the study page reads the two together: `ladder_campaign.py build
--points helios98 --steps cold_transport no_heat --add-to <@5's published index.json>` writes the extra cases into that
index under `extra`.

### Kinds: the leaderboard's campaign and its noise ladder (2026-12-05)

A manifest's `kind` is `goal3` (the default: the leaderboard's own, each case at the graded noise model)
or `noise_ladder`, which names the campaign it takes apart in `of` and gives each case a `ladder`:
`{point, base_case, steps, labels, kind, on, off}`. A ladder case is a circuit of one of `of`'s cases
under a step of Goal 3's noise ladder (`qccd.qec.noise_ladder`: the uniform model, the native gates,
one factor added at a time, the full model without one factor, compiled again). Steps that come to the
same circuit in both gate sets are one case (`steps` lists them, the case's id is
`<code>/<point>@<first step>`); a step that IS the base case's circuit is no case at all, since `of`
samples it. The logical circuit's steps (uniform p, `circuit_helios`) are one case a code,
`<code>/logical@<step>`, MS only. `goals/goal3/ladder_campaign.py build` writes it from the ladder's
compiles, with lean kits (`kits/ladder/<code>/<point>@<step>/<gs>.zip`) and an index (code, point,
gate set, step -> case) that the Goal 3 page reads. Each case's target is the precision standard's (400
pooled logical errors, two people); its shard and ceiling are sized by the rate the ladder measured on
the case's MS circuit when that counted ten errors or more (`ladder_campaign.case_target`), and are the
table's and the release's otherwise. Since `goal3-ladder@5` the rate is the base campaign's pooled one, scaled as told above.

The default `GET /v1/campaigns` lists only `goal3`, so the board, the Tasks page and `qccd task` keep
taking the leaderboard's campaign: a ladder is taken only when named (`?campaign=goal3-ladder@1` on
the Tasks page; `qccd task next --campaign goal3-ladder@1`).
Its cases are claimed, sampled, submitted and judged as any campaign's.

### Kind `reproduction`: published experiments run again (2026-12-25)

A manifest of kind `reproduction` holds published experiments run again here, each beside the value its
paper measured. The default list leaves it out, as it does a ladder, so nothing that takes "the newest
campaign" takes it. It differs from the leaderboard's campaign in three fields:

- `codes`, required: `{<code>: {title, short, logical_qubits, published, about?, noise?}}`, exactly the codes
  of the cases. A case's `code` is its experiment (its task's name). `short` is the chart's label;
  `logical_qubits` is the code's k, since the page compares a rate per logical qubit.
- `published`: `{value, source, what, lo?, hi?, reported?, conversion?}`. `value` is a logical error rate per
  round and per logical qubit, the page's own metric, with `lo` and `hi` its interval where the paper gives
  one. `source` names the paper (`arXiv:2511.05465` or `doi:...`) and `what` says what was measured. Where the
  paper's own number is another metric, `reported` is that number as printed and `conversion` says how
  `value` follows from it; the two come together. A paper that measured several values of one experiment (a
  rate in each memory basis) gives a list of such records, each with a `label`, and each case of that
  experiment names in its own `label` the value it stands beside.
- a case may name its own `noise` model. An experiment may be sampled under its paper's noise as well as the
  study's, so one experiment may have a case under each. In every other kind a case's `noise`, if given, must
  be the campaign's `model.noise`: one campaign, one model.

**Recorded rows.** Some reproductions cannot be cases. A case is a release the grader compiles and prices,
and its shards are pooled from several people. A schedule built by hand, with an estimator and a
post-selection of its own, is none of that. Such a result is a **recorded row** of the manifest: a rate that
was sampled once, kept as recorded, which nobody claims and nothing pools. A reproduction manifest may hold
them in a top-level `recorded` list, with `cases` empty if it has nothing else:

- `recorded`: `[{code, point, noise, family, label?, value, lo, hi, ions, T_round_ms?, two_qubit_error?,
  schedule, schedule_about?, estimator, decoder, shots, circuits, computers, when, rejected?,
  rejected_measured?, notes?, files}]`. `value` is the rate per round and per logical qubit with its
  interval; `schedule` says in a few words what the schedule is ("hand-built schedule") and the page prints
  it on the row; `estimator` and `decoder` say how the rate was got; `shots` is a circuit's, `circuits` how
  many circuits the estimate uses, `computers` how many computers sampled it and `when` the day.
  `two_qubit_error` is the row's own break-even reference where its noise model gives every code its own
  gate. `files` is what to download to run it again, each a kit record (`url`, `sha256`, `bytes`) with a
  `what`. (`code`, `point`, `label`, `noise`) names a row once.
- `notes`, optional, at most twelve short texts: what a reader must know of the whole reproduction. The study
  page shows them in the group's fold and the Tasks page above the rows.

A recorded row has no status and no claim: `GET /v1/campaigns?kind=all` counts them apart (`recorded`), and
they are no data points of the study's progress. The study page draws one as a hollow mark with "recorded"
where a case has its status; its link opens its task's block on the Tasks page (`#rec-<code>`), which lists
the rows, what each rests on and the files, and has no claim button. The 40-ion chain's reproduction,
`goal3-repro@1`, is made of such rows alone (`goals/goal3/chain40/build.py`).

The study page reads every open campaign of kinds `goal3`, `revision` (below) and `reproduction` (`loadOpen` of the shared
reader, from `GET /v1/campaigns?kind=all`). The newest open `goal3` campaign is the board's; another open one
under the same noise model and physics adds the cases the newest does not have, each keeping its own campaign
for its task link and kit. The reproductions are a group of their own after the eight codes, drawn only while
one is open: a row a measured value, the paper's value as its own mark, the rates sampled here beside it, the
break-even line of each case's own noise model where the page's build can describe that model, and a table
that states the conversion. Several reproduction campaigns may be open at once (one opened later for another
paper joins the same group). With none open the page has no such heading, chart or contents link. The group's
heading and the Tasks page's card take one name, `goal3_tasks.EXPERIMENTS["reproduction"]`; it answers no
research question and carries no experiment number.

### Kind `revision`: cases of a campaign compiled again (2026-12-29)

A published campaign never changes. When some of its cases are compiled again (another compiler for one
family, say), those are a campaign of their own, of kind `revision`. Its manifest is a board campaign's with
three more fields: `kind`, `of` (the campaign it revises) and `what` (how its cases were compiled again, a
sentence or two that the pages print). `goals/goal3/campaign.py build --of <campaign> --what "..."` writes one
from the rows of the cases compiled again. Every case of it is a case of `of` under the same id: the same code,
point, family, memory and ions, under the same noise model and physics. The server checks this when the
campaign is loaded and refuses anything else, and it refuses a revision of anything but a board's campaign.

Because it is a kind of its own, `GET /v1/campaigns`, the Tasks page and `qccd task` keep taking the
leaderboard's campaign; a revision's cases are taken with `qccd task --campaign <id>` or from its card on the
Tasks page (`goal3_tasks.EXPERIMENTS["revision"]`, part of Experiment 1). Claims, results and pooling are
every campaign's.

The study page reads every open revision with the board's campaign. A revision's case stands in the place of
the case it revises on every chart, table and count once it has shots, and not before: a case nobody sampled
yet would take its family off the charts. It keeps its own campaign for its task link and its kit, and its
card says in the revision's words how it was compiled. The case it revises stays on the page: as the campaign's
own row in the group of its family's other compiles, in any variant (a gate set and decoder) nobody ran of the
revision yet, and in the noise ladder until the revision has noise runs of its own (below). A revised case opens
its own design page, found by its circuit: the recorded row of `goals/goal3/helios_routers.json` whose
`stim_sha256` is the case's.

**A revision's noise runs (2026-12-30).** The noise campaign takes the board's cases apart, so the runs of a case
compiled again are a noise campaign of their own, of the revision. `ladder.py run --final
goals/goal3/results/revised/<revision> --rows goals/goal3/results/ladder/revised/<revision>` writes the rows of the
revised programs, and `ladder_campaign.py build --of <revision> --of-manifest <its manifest> --revises <the
published index.json> --rows ... --work ... [--gate-sets ms]` writes the campaign and its index: the programs' runs
alone (the logical circuit's are the published campaign's), and the published index with them under `revised`
(the revision -> its noise campaign and its runs). A run that is the revised case's own circuit is `base`: its rate
is the revision's. The study page reads that campaign's rates with the noise campaign's (`ladRev` in
qccd/site/goal3.py). Once it draws a revised case and those rates are read, the case's noise runs, their times,
their heat and their kits are its own, gate set by gate set: in the noise menu, in "What a uniform noise model
misses" and in the shuttling speed. Until then, and in a gate set the revision's noise campaign was not made in,
they are the runs of the case it revises, whole, so a run with a factor off always stands beside the full run of
the same program.

**`goal3-paper-helios@1`** (made 2026-12-30, seed base 20261230) is the first revision: Helios's five points of
`goal3-paper@11` compiled by the dedicated Helios scheduler, the one validated against Helios's published
experiments (rule set `helios-shift`), in both gate sets: five cases, ten kits. Its rows are
`goals/goal3/results/revised/goal3-paper-helios@1/`. **`goal3-ladder-helios@2`** (seed base 20261231) is its noise
campaign: 65 cases in MS, thirteen a code (nine with one factor or all of shuttling off, four at another speed);
the two runs compiled again without heat need no case of their own, because the scheduler's program does not
change (without transport heat it is the revised case's circuit, without any heat the run without background
heating). Each case is sized by the rate one computer measured on its circuit (`--measured`).

### Experiments and levels on the Tasks page (2026-12-12)

The Tasks page is the study's joint-contribution page. Each open campaign is one experiment of the
study, named by the page from the campaign's kind (`goal3_tasks.EXPERIMENTS`), not by the campaign's
own title: Experiment 1 (`goal3`, the paper's RQ1) is every architecture under the full error model,
Experiment 2 (`noise_ladder`, RQ2) is what each part of the noise model does to each architecture.
Both are cards at the top of the page, each with its count of finished cases; closed campaigns are in
a list under them.

**The main progress bar** (the project lead, 2026-12-13: "A main progress bar at top: How many
percentage data points have been completed") is the first thing on this page and on the study page,
under the title: the finished cases of every open campaign over all their cases, as a percentage, a
count and a bar. A data point is one case: a code on an architecture point under one noise model. On
the study page a line an experiment follows, each a link to that experiment's cases; here the cards
are that breakdown. It is drawn by `overall()` of the shared reader (`SHARED_JS`) from
`GET /v1/campaigns?kind=all`, and on the study page it is read again whenever a campaign's numbers
change. With no open campaign there is no bar.

The bar also shows one person's work (the project lead, 2026-12-13: "you should also show the progress
change if only one person make submission"). A case whose pooled results reached the target from one
person is not finished, since a case needs two people who agree, but it is drawn after the finished
ones in a lighter shade, with its own line under the percentage ("+46% have reached their target from
one person and wait only for a second: 1,290"). The same count stands in each experiment's line and on
each experiment's card ("waiting for a second person"). It is the campaign's `reached` in
`GET /v1/campaigns`: its unfinished cases whose results reached the target. A page reading a server
without it draws the finished cases alone.

Experiment 2 is taken in levels, coarse to fine (`goal3_ladder.levels()`; every step of the
ladder is on exactly one):

| level | steps | what it answers |
|---|---|---|
| 1 Uniform baselines | the logical circuit's steps | the model a resource estimate takes, as the reference |
| 2 One factor at a time | the full model less one factor (`-gate_leakage` ... `-swap_heat`), and `-transport` | what each factor, and shuttling as a whole, costs each architecture |
| 3 Compiled again | `cold_transport`, `no_heat` | what a fixed program cannot show |
| 4 The shuttling speed | `speed_1`, `speed_2`, `speed_8`, `speed_16` | what the rails' speed does to each architecture's round and rate |

The full model itself (`full`) is the leaderboard's circuit, so it is a case of Experiment 1 and not
of this one; it is also the shuttling speed at the study's own 4 m/s. There is no level of factors switched on in a fixed order: that design (before
2026-12-12) is gone from `noise_ladder.steps()`, and `goal3-ladder@3` has none of its cases.

A case stands for every step that comes to its circuit, so its level is its lowest step's. A level
filters the page's cases. The levels are filled in order: **Take the next task** claims, by name, the
neediest unfinished case (fewest people, then fewest shots, one code after another) of the level shown,
or with every level shown of the lowest level that still has one; **Claim a level** names that level's
unfinished cases to `POST .../claims` (`cases`, 500 at most a request). The choice is the page's: the
server's own choice for a claim without a case, which `qccd task next` takes, goes by the manifest's order.
A level the campaign has no case of (a campaign built before the level existed) is not offered.

**The shuttling speed** (level 4; the project lead, 2026-12-13: the sweep through shuttling speeds,
for every code and architecture, "should also be part of joint contribution and progress bar. You
should also clearly show the Plot of the sweep"). Every case of Experiment 1 is compiled again with
its rails run at 1, 2, 8 and 16 m/s (`noise_ladder.speeds()`, `ladder.py run --steps speed_1 ...`),
each rail its own length over the speed, and judged by the full model on that machine. The program
changes with the speed because the cooling pass reads the heat, so each speed is a circuit of its own
and a case of the noise campaign, MS only (RZZ is refused with the reason). At 4 m/s the run is
Experiment 1's own case. The ladder compiles the speed cases but does not sample them, so their shards
are sized by the base case's pooled rate at 4 m/s (`ladder_campaign.py build --of-rates`, the base
campaign's `/rates`): the same program on the same machine, so a shard counts about `SHARD_ERRORS` and
a case takes a shard or two from each person, not dozens of small ones that the agreement test, run
after every shard, would sooner or later flag. A base case with no pooled rate keeps the table's shard. The study page draws the sweep in a section of its own, **The shuttling
speed** (`#speed`, `goal3_ladder.SPEED_SECTION`): every code's logical error rate per round, or its
time per round, against the speed, a line a family (its best case at 4 m/s); a code opened shows every
case it was compiled for and a table of every case at every speed. The rates are the noise
campaign's pooled ones (`/rates`) and, at 4 m/s, Experiment 1's; where nobody has sampled a case in the
campaign yet, a rate one computer sampled stands in (the ladder's own row, or the first speed study's,
`results/ladder/speed/<code>.jsonl`, when its circuit is the same byte for byte). The times per round
are each compile's own, in the page (`goal3_ladder.speed_data`). The noise panel offers each speed as
one more choice, with each case's own time per round at that speed. The first speed study (surface
codes only, each family's fastest point, 2026-12-04) is drawn there no more: Section 2's speed plot and
its "1 m/s against 16 m/s" bars are gone.

## The kit (a zip per case)

It is the case's **Download and reproduce** zip (`qccd/qec/reproduce.py`), built from the final
compile, plus the campaign's identity in `experiment.json` (`"campaign"`, `"case"`, `"target"`):
`README.md`, `circuit.qasm`, `machine.arch.json`, `hardware_program.tsir.json`, `circuit.stim`,
`detectors.json`, `experiment.json`, `run.py`, `regenerate.py`, `requirements.txt`. `run.py` gains:

```
python run.py --seed S --shots N --result result.json
```

which samples exactly `N` shots of `circuit.stim`, decodes them with the case's decoder and writes
a **result**. Without `--result` it runs the published budget and gives a verdict.

**The sampler is sinter** (2026-12-12): `run.py` samples and decodes on every core with
`sinter.collect` (`--workers W` for fewer), the shipped decoders and a participant's decoder file
alike. sinter draws from the operating system's entropy, so a shard is a fresh, independent sample
and its seed is the shard's number on the server, which keeps two people from being handed the same
shard; the result says so (`"sampler": {"name": "sinter", "seeded": false, ...}`). `--serial` draws
from the one sampler seeded with `S`, in one process, as every result before this date was drawn:
the same counts every time on one stim version and one kind of computer, and what runs when sinter
is not installed. Without `--result`, `--errors F` goes on until `F` logical errors (`--shots N` for
the room), `--serial` reproduces the published seed exactly, and a run that agrees with the published
rate on fewer than 400 logical errors is called INCONCLUSIVE, not reproduced.

**A leaking case is Clifft's** (2026-12-16, `qccd-noise@8`): when `experiment.json` has a `leakage` record,
`run.py` samples `circuit.clifft` with Clifft as that record says (its levels, repump matrices, classifier and
execution), XORs each shot with the noiseless circuit's parities so that it reads as Stim's detector sampler
reports, and decodes it with the case's decoder on `circuit.stim`. Every batch takes its own seed from
`numpy.random.default_rng(S)`, as `qccd.qec.leakage` does, so the counts are the project's for the same seed
and batches, on any number of threads. The result names the circuit it sampled (`"clifft_sha256"`) and the
sampler (`{"name": "clifft", "version": "0.14.0", "workers": 16, "seeded": true, "execution": "online"}`).

`run.py --sampler scalerqec` draws the same `circuit.clifft` with ScaLERQEC's leakage sampler
(`scalerqec.leakage`; `pip install scalerqec`), seeded and batched the same way, and its result names
`{"name": "scalerqec", ...}`. The server takes a leaking case's shard from either sampler
(`qccd.official.campaigns.LEAK_SAMPLERS`) and from no other. The two were compared on every case of
`goal3-paper@11`: their pooled counts agree.

## A result (`qccd.goal3_result.v1`)

```json
{
  "schema": "qccd.goal3_result.v1",
  "campaign": "goal3-paper@2", "case": "surface3/grid4x4",
  "stim_sha256": "<the sha256 of the circuit.stim it sampled>",
  "seed": 20261201000123, "shots": 100000, "errors": 9,
  "gate_set": "ms",
  "decoder": {"name": "pymatching", "version": "2.4.0", "config": {},
              "description": "(required when the project does not ship this decoder)",
              "url": "(required when the project does not ship this decoder)"},
  "versions": {"python": "3.14.0", "stim": "1.15.0", "numpy": "2.4.4", "pymatching": "2.4.0", "sinter": "1.15.0"},
  "sampler": {"name": "sinter", "version": "1.15.0", "workers": 16, "seeded": false},
  "seconds": 41.3, "platform": "Windows-11-AMD64"
}
```

`sampler` (from 2026-12-12; a result without it was drawn by the seeded sampler) is what drew the
shots: `sinter` on so many processes, `stim`, one process seeded with `seed`, or (a leaking case, with
`clifft_sha256` beside `stim_sha256`) `clifft` on so many threads, seeded with `seed`.

Errors are logical failures of the experiment (any observable flipped), counted per shot, exactly
as `qccd.qec.decode.estimate_ler` counts them.

## The server (`qccd/official`, new tables and endpoints)

Who may write: a person signed in on qccd.academy, either through a workspace key (the existing
`Authorization: Bearer <key>` of an account) or from the browser with a grant of purpose `tasks`
(`POST /api/leaderboard/grant {purpose: "tasks"}` on the site, sent as `{"grant": ...}`). Reading
is open like the leaderboards.

| endpoint | what |
|---|---|
| `GET /v1/campaigns` | the leaderboard's campaigns (`kind` `goal3`), with counts of finished / unfinished / disputed cases and `reached`, the unfinished cases whose results reached the target and wait only for more people; `?kind=noise_ladder` lists the noise ladders instead, `?kind=all` every campaign |
| `GET /v1/campaigns/<cid>/rates` | every case's pooled rate per gate set, the variant with the case's own decoder: `{case: {gs: [shots, errors, per_round, lo, hi, [contributors], status]}}` |
| `GET /v1/campaigns/<cid>` | the manifest, and every case's status (below) |
| `GET /v1/campaigns/<cid>/cases/<code>/<point>` | one case: its status and EVERY result, accepted or not, as the record |
| `POST /v1/campaigns/<cid>/claim` `{case?}` | a shard for the caller: `{case, seed, shots, kit, expires}`; without `case`, the unfinished case that most needs one (fewest contributors, then fewest shots), never one the caller already holds an open claim on |
| `POST /v1/campaigns/<cid>/results` `{result}` | upload one result; the answer is the stored record, `accepted` or `rejected` with the reason |
| `POST /v1/campaigns/<cid>/claims` `{gate_set?, cases?}` | one shard of every case in the gate set (default `ms`), or of the cases named: `{campaign, gate_set, claims: [...], skipped: [{case, code, reason}]}` |
| `POST /v1/campaigns/<cid>/results/batch` `{results, sources?}` | many results at once: `{results, accepted, rejected, error, not_submitted, records: [...]}` |

A **claim** reserves one seed for one person for 24 hours. Seeds are `seed_base * 1000000 + n`
for the case's `n`-th shard, so no two shards share a seed. Campaigns built on one day share a seed
base, so a claim passes over any seed another campaign already issued on the same circuit. A result
is **accepted** only when:
its campaign and case exist; its `stim_sha256` is the case's; its seed was claimed by the
uploader and is not already used, nor drawn on the same circuit by an accepted result of another
campaign; its `shots` equal the claim's; `0 <= errors <= shots`; its decoder name is the case's.
Everything else is **rejected** and still listed, with why.

**A result belongs to its circuit** (2026-12-04, after Jack's 21 surface3 results on
`goal3-paper@5` vanished from the board when `@6` replaced it, although `@6` compiled every surface3
case to the same circuits). A case's status in a campaign pools the accepted results of every
campaign whose same case has the same circuit in the result's gate set (the same `stim_sha256`);
each result names the campaign it was submitted to, and the case lists those campaigns
(`campaigns`). Closing or replacing a campaign therefore hides no result that still holds. A case
whose circuit changed starts again; its old results stay with their own campaign, readable there.
One circuit never pools one draw twice: a second accepted result with a seed already drawn on it
is not counted. A variant's reproduction zip comes with the kit of another campaign of the same
circuit when the operator has pruned the campaign's own kits.

**Many at once** (2026-12-05: "there are 231 cases for each gate set; it would be easier to submit all
results at once"). `claims` takes a campaign's every case in one request: without `cases`, each case
that has the gate set and on which the caller holds no open claim in it (the others are listed under
`skipped`, `gate_set_unavailable` or `already_claimed`); with `cases`, those named (at most 500). Each
claim is `claim`'s own, with its checks and limits. `results/batch` takes at most 500 results; each is
checked and kept as `results` checks and keeps one, and each record carries the result's `index`. A
result the server cannot take at all is listed as `error` with why, and the rest go on. A decoder of
the person's own travels once: `sources` maps a file's SHA-256 to its text, and a result whose
decoder source names that SHA-256 without a text takes it from there. A person may hold any number of
claims open (the project lead, 2026-12-22, after a cap of 500 stopped a contributor; it was 20 until
2026-12-05, then 500). Claims and results a day are not limited either (the project lead,
2026-12-12: "There shouldn't be such a limit"; until then 1,000 of each a day).

A case's **status** pools its accepted results: `shots`, `errors`, the rate per shot and per
round (`qccd.qec.decode.per_round`) with Wilson's 95% interval, the contributors (account names)
and each result's agreement with the rest. Agreement is **one test a case** (since 2026-12-17,
`campaigns.homogeneity`): Pearson's chi-square test of homogeneity over all its accepted results,
once they hold at least 50 errors or the case's `max_shots`/10 shots, each person's results binned
so that a bin expects 5 errors and 5 successes at the pooled rate, at a family-wise false-alarm rate
of 0.1% (`DISPUTE_ALPHA`). When the test rejects, the bins that differ from the rest (each tested
against the rest at 0.1% over the number of bins), or the one that differs most, are the results that
**disagree**; the status says the test's statistic, degrees of freedom and p (`homogeneity`). Until
then each result was tested against the rest at 95%: with dozens of shards a case, one fell outside
by chance alone, and `goal3-paper@10` had 54 cases disputed, every one by agreeing shards of one
contributor (none is under the one test). The case is:

- `finished` when pooled errors reach `target.errors` or pooled shots reach `target.max_shots`,
  at least `target.min_contributors` different people contributed, and the test does not reject;
- `disputed` when the test rejects (the operator looks; nothing is deleted);
- `unfinished` otherwise.

A case that has reached its target with a person's results among them waits only for another
person: the next task (`POST .../claim` with no case) and a batch (`POST .../claims`, of every case
or of the cases named) never give that person another shard of it (`reached_from_you` in a batch's
`skipped`); a claim naming the case alone still takes one (for another decoder, say).

## Doing a task

By hand, on the website (Goal 3 → Tasks): pick a case marked Unfinished (or press **Take the next
task**), press **Claim a shard**, download the kit, run the command the page shows
(`python run.py --seed ... --shots ... --result result.json`), then **Submit results** with
`result.json`. The page shows the record at once.

Many at once, on the website: choose a gate set and press **Claim every case**; the page asks first,
then claims one shard of every case in that gate set in one request. The batch stays on the page
(in this browser) with two downloads: its claims file and `run_all.py`
(`qccd/site/goal3_run_all.py`, Python's standard library only). In a folder holding both,
`python run_all.py claims-<gate set>-<time>.json [--jobs J] [-- run.py's options]` downloads each
case's kit from the official server, checks its SHA-256, runs every shard with its own seed and
writes each result into `results/`; run again, it skips the shards already done. **Submit results**
then takes every file at once: the page checks each (a file that is not a result, or a result of
another campaign, is refused there with why), fills in what run.py may leave out (the gate set of
the claim, a shipped decoder's version), asks once what a decoder of your own is and where it lives
when the results do not say, sends them together (`results/batch`, 500 to a request), and lists
what the server said of each, the ones not accepted first.

With the command line (signed in with `qccd login`):

```
qccd task list                       # the campaign's cases and their status
qccd task next [--repeat K]          # claim the case that most needs a shard, download, run, submit
qccd task run <code>/<point>         # one shard of that case
qccd task submit result.json         # a result run by hand
qccd task run --all [--gate-set rzz] # one shard of every case: claimed at once, each run, all submitted together
qccd task claim --all [--gate-set rzz]   # the claims alone, kept under ~/.qccd/tasks/claims
qccd task submit <files or folders>  # results run by hand, any number at once
```

With an agent in the workspace (`qccd_task_next`), you need not sign in first. The task runs as
a job. If this computer is not signed in, or qccd.academy no longer accepts its key, the job waits
for you (up to 15 minutes). Its card in the Studio's chat has **Sign in to qccd.academy**: it opens
the site, where you press **Allow**. The task then starts by itself, and the card follows it to the
record. The Leaderboard panel's Sign in and `qccd login` work the same way. Only you can sign in;
the agent cannot.

## The leaderboard

Goal 3's charts and tables read the newest open campaign, which pools every result of its
circuits, whichever campaign it was submitted to: every point's rate is the pooled rate, drawn solid
when `finished` and hollow (with its progress) otherwise; every point's card names its
contributors, its shots and errors, and links its record. The old single-computer numbers stay
on the page only as an archive.

**A rate is ranked once it is precise** (2026-12-12). A point with fewer than 400 logical errors is
preliminary: its interval is dashed, its table cell says how far it is ("preliminary: ±13%, 232 of
400 errors"), and it is not named its family's best while another point of the family meets the
standard. A line under the charts counts the points that do.

**The noise model is the reader's choice** (the user, 2026-12-05: "The user can choose what are the
realism of noise model in Leaderboard"), **one factor at a time, in no order** (the user, 2026-12-12:
"we only allow one feature at a time, instead of accumulating features. And then the most important
one is full feature. So no accumulated order now"). The Noise model panel has one choice: the full
model, qccd-noise@6, graded and shown by default; or the full model with exactly one factor switched
off (twelve choices in four groups: gates and readout, idling, shuttling time, shuttling heat; gate
errors and preparation, reset and readout are never off); or the full model with all of shuttling
off, the one group it offers, because that is the paper's own question. Every rate, ranking, chart
and table is redrawn under the choice. Each choice is a circuit of its own, sampled on its own, for
every case (`noise_ladder.leave_one_out()`), so none is without runs and no rate is worked out from
another run's.

Beside the full model, in the same list, is **Uniform noise** (the project lead, 2026-12-13: "Please
also add 1. Uniform noise"): the model a resource estimate takes, one error probability on every
operation of the code's logical circuit and no shuttling. Its card carries the probability as four
chips (0.001, 0.0001, the Helios two-qubit gate's, or each operation's own table probability), and
picking a chip picks the card. These are the uniform baselines of Experiment 2 (level 1), so the
model sees no machine and every architecture gets the same rate. The two cases compiled again without
heat are the list's last choices. Until this change the uniform models and the recompiles were behind
a second row of "kinds" above the list; that row is gone, and the panel is one choice.

Why a factor is switched off the full model and not on alone: time and heat are not error channels.
Time costs through idle dephasing, idle leakage and background heating, and heat at the two-ion
gate. So a program charged only its gate and readout errors plus one shuttling factor is the same
circuit as without that factor, byte for byte
(`tests/test_noise_ladder.py::test_a_shuttling_factor_alone_is_the_circuit_without_it`): seven of the
twelve factors would show nothing alone. Off the full model each factor shows where it acts, and the
view needs no order.

History, so nobody rebuilds it: the panel was a set of check boxes until 2026-12-12 (a ticked set
outside the sampled ones said "Not sampled"; the fourteen factors give 4,096 sets a program, each
needing its own run, about 50,000 runs of ten minutes to six hours for the BP-OSD codes alone); then,
for a few hours, the factors switched on in a fixed order, a step a factor (commit 828e96ab). Those
steps were then taken out everywhere (2026-12-13, the project lead: "Yes" to rebuilding the campaign
without them): `noise_ladder.steps()` ends at `full`, the results files keep the sample of every
circuit a remaining run has (the last step's row is now `full`), and `goal3-ladder@3` replaced
`goal3-ladder@2`. Section 2 has no chart of an order: its charts are the gap against the
uniform model, each factor's multiplier (the full model over the full model without it), and the
shuttling speed.

The models that are not the hardware model on the fixed program (a uniform model on the logical
circuit, a case compiled again without heat) are a second and third kind, chosen above. Beside a
campaign the rates are the noise campaign's (`/rates`), pooled from everyone's results, with its
status, contributors, kit and Submit link per point; a run that is a case's own circuit shows the
leaderboard campaign's number, and a case nobody has sampled in the noise campaign yet shows the same
circuit's rate as one computer sampled it. In the archive they are each case's runs as one computer
sampled them (`board/goal3/ladder/<code>.json`). Times per round stay the real ones: the panel
changes the noise, not the machine. Section 2's full-size view has a case picker, so the analysis
drawn for the fastest of each family can be drawn for any case.

**One person's results in a colour of their own** (the user, 2026-12-05: "Yuewen is using RZZ gate set
with Leakage error, please use different color to show his results"; by person, whatever is
submitted). `PEOPLE` in `qccd/site/goal3_tasks.py` names them by account name, with a colour and a
note. On Goal 3 a point whose pooled results are all that person's is drawn in the colour, and a point
pooled with other people's wears a ring of it; wherever contributors are listed (a point's card, the
tables, the Tasks page) a dot of the colour stands beside the name, which keeps the text's colour; a
key line says what the colour means.
