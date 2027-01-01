"""Goal 3's sweep: one fixed code, every architecture family, every size the deck allows.

    python goals/goal3/sweep.py --code surface5 [--family C2LR WISE ...] [--workers 3]
                                [--list] [--max-points N] [--cool-us 300] [--speed 4] [--gate-set rzz]
    python goals/goal3/sweep.py --code surface5 --prepare [--speed 6] [--gate-set ms|rzz] [--family ...] [--work DIR]

Each design point of each family (`families.py`) runs the code's experiment from its release
(`boards.py`: the Z memory then the X memory on the same ions), minus the certificate chain:

1. the device is the family's, on the Helios nominal physics (qccd-physics@3) with the transport
   deck's prices where the noise model has none (`device_doc`);
2. the family's compiler, with the cooling pass at the `helios` table: the C2LR, WISE or Cyclone
   router, each keeping the circuit's gate order;
3. the family's own rule set (`families.RULES`), judged as the grader judges an entry's declared set;
4. the metrics (`compute_metrics`: T, instructions, ...), and the deck's hardware census;
5. the logical error rate under qccd-noise@3 with the release's budget and seed (`evaluate_memory`).

The Lean certificate check (R10's second half) is not run here: it is what the full grader adds when
a point is submitted.  One JSON line per point lands in `results/<code>.jsonl`; the compile outputs
stay in `work/<code>/<point>/`, and a point already in the results file is not run again.

`--cool-us` is a sensitivity run: the same sweep with another cooling time, whose rows and compile
outputs go to `results/variants/cool<us>us/` and `work_cool<us>us/`.  The noise model's two cooling
figures, 3 ms and Studio's 300 us, "use different reset assumptions"; the main figure takes its 3 ms.
Every family cools by the same rule and time, Cyclone included (the team's feedback, Q2).

`--gate-set rzz` compiles to Quantinuum's native set (one-qubit pulses, frame changes, RZZ) where the
main figure uses the Molmer-Sorensen set (`qccd.ir.gate_sets`); its rows go to `results/variants/rzz/`.
A family compiled by the released qccdc is refused until a qccdc release carries the option.

`--speed` is the shuttling speed, in m/s: every rail then takes its real length (`qccd.arch.sizes`,
the team's slide of 2026-11-30) over that speed and heats as the speed's square (`qccd.arch.speed`),
as do a C2LR swap-or-stay and a WISE swap over their paths, where the main figure takes each
family's own fixed time per rail.  Its rows go to `results/variants/speed<v>/` (`speed.py` runs each family's
best point over a range of speeds).

`--prepare` is the final run's compile (docs/goal3-tasks.md): steps 1-4 exactly as above, then the
noisy stim circuit is written the way a reproduce zip writes it (`qccd.qec.reproduce.noisy_stim`,
under qccd-noise@3) and checked noiseless, and nothing is sampled: the sampling is the campaign's
shared tasks (`campaign.py`).  The speed is 4 m/s (FINAL_SPEED): there every machine is priced by the paper's table on its real geometry (`qccd.arch.paper.machine`); any other `--speed` keeps the speed law (`qccd.arch.speed`).  Every point is
compiled in BOTH native gate sets, ms and rzz (docs/goal3-tasks.md, "Variants"; `--gate-set` does one):
one row per (point, gate set), each naming its `gate_set`, and each `prepared` (with its circuit's
SHA-256), or `refused` (a set the family's compiler cannot lower to, with why), `rules_failed`,
`not_the_experiment` or `error`.  Rows go to `results/final/<code>.jsonl`, and each point's folder for
a gate set, `work_final/<code>/<point>/<gate_set>/`, keeps the compile and `circuit.stim`, from which
`campaign.py build` makes that gate set's kit.

A Helios point that says `scheduler` is compiled by the dedicated Helios scheduler
(`qccd.compile.helios_scheduler`) on the machine that declares its steps (`qccd.arch.helios.shift_machine`)
and judged by the rule set `helios-shift` (`families.SCHEDULER_RULES`): the three go together, and no
point of `families.points_for` asks for them.  With `transport_scale` such a point's every transport time
is multiplied by that factor (1: the table's times at the point's speed).
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

TABLE = "helios"
#: the noise model and physics of the current releases: the paper's error model (Table II, Eqs. 1-2, App. B;
#: 2026-12-01) with its measurement crosstalk by distance (qccd-noise@7, 2026-12-14; releases 3 ran on qccd-noise@6)
#: and its leakage sampled with Clifft (qccd-noise@8, 2026-12-16, releases 6; releases 4 and 5 ran on qccd-noise@7),
#: and the gate's heat the mean of its two ions', no standalone-reset crosstalk (qccd-noise@9, 2026-12-17, releases 7)
NOISE = "qccd-noise@9"
#: the final run's shuttling speed, in m/s (docs/goal3-tasks.md): every family's straight rails
FINAL_SPEED = 4.0
#: qccd-physics@8 (2026-12-17): qccd-physics@7 (a measurement of 120 us and a reset of 10 us) with the draft's
#: transport rules: no background heating over a split, merge, swap or junction crossing on top of its own heat,
#: a crossing's 1 us added to its rails', a staying C2LR crystal heated as a swapping one.  qccd-physics@6,
#: which releases 3 and 4 pin, had 150 us and 20 us
PHYSICS_ID = "qccd-physics@8"
PHYSICS = ROOT / "qccd" / "workspace" / "physics" / f"{PHYSICS_ID}.json"


def release(code: str, noise: str | None = None):
    """The code's current Goal 3 release (`boards.py`): its circuit, detectors and LER budget.

    With `noise`, the code's newest release that pins that noise model: a study of an earlier model
    (the noise ladder takes qccd-noise@6 apart, the model its campaign sampled) reads the release
    that campaign ran on, not today's."""
    from boards import release_id
    from qccd.workspace.tasks import ReleaseError, find_release
    rel = find_release(release_id(code))
    if noise is None or rel.manifest["qec"]["noise"] == noise:
        return rel
    task, n = rel.id.split("@")
    for k in range(int(n) - 1, 0, -1):
        try:
            older = find_release(f"{task}@{k}")
        except ReleaseError:
            continue
        if older.manifest["qec"]["noise"] == noise:
            return older
    raise ValueError(f"{code}: no Goal 3 release pins {noise}")


def load_exp(rel):
    from qccd.qec.experiments import MemoryExperiment
    return MemoryExperiment.from_spec(rel.detectors(), rel.circuit_text())


def rounds_run(exp) -> int:
    """The syndrome rounds the program runs: a Z-then-X memory runs its `rounds` twice."""
    return exp.rounds * (2 if exp.code.endswith("_seq") else 1)


def physics(physics_id: str | None = None) -> dict:
    """Today's physics document (PHYSICS_ID), or the published one of that id."""
    return json.loads(PHYSICS.with_name(f"{physics_id or PHYSICS_ID}.json").read_text(encoding="utf-8"))


def physics_id(rel) -> str:
    """Which physics document a release carries (`qccd/workspace/physics/`): a row names the document its
    machine was priced by, which is its release's and not always today's (the noise ladder's releases
    pin qccd-physics@6).  A release whose copy is no published document is named by its digest."""
    doc = rel.physics()
    files = sorted(PHYSICS.parent.glob("qccd-physics@*.json"), key=lambda f: -int(f.stem.split("@")[1]))
    for f in files:
        if json.loads(f.read_text(encoding="utf-8")) == doc:
            return f.stem
    return str(rel.manifest["physics"]["digest"])


def device_doc(point: dict, exp, phys: dict | None = None) -> dict:
    """The family's device at this size, on the Helios nominal physics with the deck's prices.

    `phys` is the physics document it is priced by: a release's own (`grade` passes its release's, so a
    point judged by an earlier release keeps that release's times), today's (PHYSICS_ID) by default."""
    from qccd.api import Machine
    from qccd.arch import c2lr, cyclone, wise
    phys = copy.deepcopy(phys) if phys is not None else physics()
    p = point["params"]
    heating = phys["heating"]
    scale = transport_scale(point)
    if point.get("scheduler") or scale != 1.0:
        if point["generator"] != "helios" or not point.get("scheduler"):
            raise ValueError("`scheduler` and `transport_scale` are a Helios point's, and go together")
        if point.get("speed_m_s") is None or point.get("cool_us") is not None:
            raise ValueError("the Helios scheduler's machine is priced by the paper's table on its real lengths: "
                             "the point needs `speed_m_s` and no `cool_us`")
        if scale != 1.0:
            # every transport time times the scale: a rail's is its length over the speed, so the table at
            # speed / scale (`pricing: paper`); the other steps' in `helios.shift_machine`
            point = {**point, "speed_m_s": float(point["speed_m_s"]) / scale, "pricing": "paper"}
    if point["generator"] == "grid":
        doc = Machine.grid(p["a"], p["b"], name=point["name"]).arch.to_json()
        doc["control"] = c2lr.c2lr_control(checkerboard=False, wiring=True)
        prims = {**phys["primitives"], **{k: dict(v) for k, v in c2lr.C2LR_DECK[point["species"]].items()}}
        species = {**phys["species"], "pair": point["species"], "pair_source": "arXiv:2403.00756 v2"}
    elif point["generator"] == "wise":
        doc = wise.device_doc(p["h"], p["cx"], p["cy"], name=point["name"])
        prims, species = wise.primitives(phys["primitives"]), phys["species"]
    elif point["generator"] == "cyclone":
        # Cyclone heats and cools as the other two do (feedback Q2: S10's free cooling is a paper
        # assumption, not hardware)
        doc = cyclone.device_doc(p["x"], p["n"], name=point["name"])
        prims, species = cyclone.primitives(phys["primitives"], p["n"]), phys["species"]
    elif point["generator"] == "helios":
        # the published floorplan as the Rules page draws it (qccd.arch.helios), on the same physics
        from qccd.arch import helios
        doc = helios.device_doc(point["name"])
        prims, species = phys["primitives"], phys["species"]
    elif point["generator"] == "conveyor":
        # data traps that stand still between one or two conveyor loops, drawn in one plane
        from qccd.arch.sandwich import conveyor_sandwich
        doc = json.loads(json.dumps(conveyor_sandwich(p["traps"], layers=1, loops=p["loops"], capacity=p["capacity"],
                                                      name=point["name"]).arch.to_json()))
        prims, species = phys["primitives"], phys["species"]
    elif point["generator"] == "lattice":
        # the default QCCD machine: the junction lattice as this website's boards draw it, every
        # ion shuttled by itself (Goal 3's baseline before the deck, results/pre_deck/)
        doc = Machine.grid(p["a"], p["b"], name=point["name"]).arch.to_json()
        prims, species = phys["primitives"], phys["species"]
    elif point["generator"] == "ring":
        # the general conveyor loop: a ring with dock spurs and junction corners, as Goal 3's
        # Conveyor family was before the deck (results/pre_deck/)
        doc = Machine.ring(p["width"], p["height"], verticals=p["verticals"], corners=p.get("corners", "site"),
                           name=point["name"]).arch.to_json()
        prims, species = phys["primitives"], phys["species"]
    else:
        raise KeyError(point["generator"])
    if point.get("cool_us") is not None:
        prims = {**prims, "cool": {**prims["cool"], "us": point["cool_us"]}}
    paper_speed = point.get("pricing") == "paper" and point.get("speed_m_s") is not None
    if point.get("speed_m_s") is not None and point.get("cool_us") is None and (
            abs(float(point["speed_m_s"]) - FINAL_SPEED) < 1e-9 or paper_speed):
        # the final run: the paper's table on the machine's real geometry, each family's steps
        # composed from its rows (qccd.arch.paper), as the grader prices a design.  `pricing: paper`
        # (the noise ladder's speed study, ladder.py) keeps the table at another speed: every rail its
        # length over that speed, its heat still the background's over its time (kappa_lin = Gamma_bg / v)
        from qccd.arch import paper
        if paper_speed:
            phys = {**phys, "primitives": {**phys["primitives"], "shuttle_speed": {
                **phys["primitives"]["shuttle_speed"], "speed_m_s": float(point["speed_m_s"])}}}
        if point["generator"] == "grid":
            doc["species"] = {"pair": point["species"]}
        doc = paper.machine(doc, point["family"], p, physics_doc=phys)
        if point.get("ladder_off"):
            # the noise ladder's recompiled counterfactuals (ladder.py): the machine with some of its time or
            # heat switched off before the compile, so the cooling pass sees it too
            from qccd.qec import noise_ladder
            doc = noise_ladder.machine_variant(
                doc, [f.key for f in noise_ladder.FACTORS if f.key not in set(point["ladder_off"])], phys)
        doc["description"] = point.get("about", "")
        if point.get("scheduler"):
            # the steps the dedicated scheduler writes, declared: zone rails that carry a pair, a re-cool,
            # a following time through the junction (qccd.arch.helios.shift_machine)
            from qccd.arch import helios
            doc = helios.shift_machine(doc, transport_scale=scale)
            doc["description"] += (". With the dedicated scheduler's steps declared: zone rails that carry a "
                                   "pair, a re-cool, trains through the junction"
                                   + (f"; every transport time x {scale:g}." if scale != 1.0 else "."))
        return doc
    # the table's `shuttle_speed` (1 um a unit) holds only for rails in um, which `paper.machine` writes;
    # the deck's own times and the speed law price rails their own way
    prims.pop("shuttle_speed", None)
    if point.get("speed_m_s") is not None:
        # each rail its real length (the team's slide, 2026-11-30), at one speed for every family
        from qccd.arch import sizes, speed
        doc, _ = sizes.with_lengths(doc, point["family"], p)
        # any speed but the final one: the speed law (time = length / speed, heat 0.36 (v / 35)^2)
        prims = speed.at_speed(prims, point["speed_m_s"], family=point["family"], params=p)
    doc.update(primitives=prims, heating=heating, species=species, budget=phys["budget"])
    doc["description"] = point.get("about", "")
    return doc


def transport_scale(point: dict) -> float:
    """The factor a point's transport times are multiplied by (`transport_scale`; 1 where it has none)."""
    scale = point.get("transport_scale")
    return 1.0 if scale is None else float(scale)


def census(point: dict, exp) -> dict:
    """The deck's hardware table for this point."""
    from qccd.arch import c2lr, cyclone, wise
    p = point["params"]
    if point["generator"] == "grid":
        return {**c2lr.deck_census(p["a"], p["b"]), "legs_drawn": 2 * p["a"] * p["b"] - p["a"] - p["b"]}
    if point["generator"] == "wise":
        return wise.census(p["h"], p["cx"], p["cy"])
    if point["generator"] == "helios":
        return {"ring_sites": 82, "x_junctions": 1, "caches": 2, "cache_sites": 16, "operation_zones": 8,
                "two_qubit_zones": 4, "leg_storage_sites": 98, "qubits": 98, "batch_qubits": 16,
                "length_mm": 15.3}
    if point["generator"] == "ring":
        w, v = p["width"] - 2, p["verticals"]
        return {"loop_slots": 2 * w, "docks": v, "corners": p.get("corners", "site")}
    if point["generator"] == "lattice":
        return {"junctions": p["a"] * p["b"], "traps": 2 * p["a"] * p["b"] - p["a"] - p["b"]}
    if point["generator"] == "conveyor":
        return {"data_traps": p["traps"], "loops": p["loops"], "loop_slots": p["traps"] * p["loops"],
                "trap_capacity": p["capacity"]}
    return cyclone.census(exp.n_data, exp.n_ancilla, p["x"], p["n"], ancillas=exp.n_ancilla)


def compile_point(point: dict, exp, arch_p: Path, work: Path) -> tuple[Path, Path]:
    from qccd.compile import c2lr_router, cyclone_router, helios_router, wise_router
    # the native gate set: left out, each compiler's default (Molmer-Sorensen)
    gs = {"gate_set": point["gate_set"]} if point.get("gate_set") else {}
    if point["generator"] == "helios":
        # a point may ask for the router's other way (helios_routers.py): finished batches wait in leg
        # storage and the next batch is sorted under a background cooling.  The campaign's points do not
        bg = {"background_cool": True} if point.get("background_cool") else {}
        # ... or for the dedicated scheduler (qccd/compile/helios_scheduler.py), on the machine that
        # declares its steps (`device_doc`)
        sched = {"scheduler": True} if point.get("scheduler") else {}
        return helios_router.compile_with_router(exp.qasm, arch_p, work, table=TABLE, **gs, **bg, **sched)
    if point["generator"] in ("ring", "lattice"):
        return conveyor_compile(exp, arch_p, work, **gs)
    if point["generator"] == "conveyor":
        from qccd.compile import conveyor_router
        # full docks (R43, Ke Sun, 2026-12-03): spares fill a short data trap, one visitor at a time
        return conveyor_router.compile_with_router(exp.qasm, arch_p, work, n_data=exp.n_data, table=TABLE,
                                                   lazy_cooling=True, pack=True, full_docks=True, **gs)
    if point["generator"] == "grid":
        return c2lr_router.compile_with_router(exp.qasm, arch_p, work, table=TABLE, reads_together=True,
                                               lazy_cooling=True, pack=True, one_axis=True, **gs)
    if point["generator"] == "wise":
        return wise_router.compile_with_router(exp.qasm, arch_p, work, table=TABLE, **gs)
    return cyclone_router.compile_with_router(exp.qasm, arch_p, work, n_data=exp.n_data, table=TABLE, **gs)


def conveyor_compile(exp, arch_p: Path, work: Path, gate_set: str | None = None) -> tuple[Path, Path]:
    """The conveyor loop, or the junction lattice, by the released qccdc (on a loop, rotation
    first; out of time, compile's last rung alone, `mode="pieces"`), cooled as the other
    families are (lazily: heat since the last inserted cool, `CoolingPolicy(lazy=True)`)."""
    from qccd.arch import load
    from qccd.compile.cooling import CoolingPolicy, insert_cooling
    from qccd.cost.models import corrected_model
    from qccd.ir.tsir import TSIR
    from qccd.compile.c2lr_router import Refused
    from qccd.qec import CompileFailed, compile_with_qccdc
    gs = {"gate_set": gate_set} if gate_set else {}
    before = None
    try:
        try:
            tsir, cert = compile_with_qccdc(exp.qasm, arch_p, work, cool=False, timeout=3600.0, table=TABLE, **gs)
        except CompileFailed as exc:
            # compile's last fallback routes a layer in pieces, after rungs that can spend the whole hour
            # refusing first (BB72 on the lattice, 2026-12-03): out of time, that rung alone, with an hour of
            # its own.  It is the call compile makes there, so the programme is the one compile would reach.
            if exc.kind != "timeout":
                raise
            try:
                tsir, cert = compile_with_qccdc(exp.qasm, arch_p, work, cool=False, timeout=3600.0, table=TABLE,
                                                mode="pieces", **gs)
            except CompileFailed as exc2:
                if exc2.kind == "pieces_unsupported":
                    raise exc from None       # a binary without the rung: the timeout stands
                raise
            before = f"qccdc compile: {exc}"
    except CompileFailed as exc:
        if exc.kind == "gate_set_unsupported":      # said without the binary's path: a row is published
            raise Refused(f"qccdc: the released compiler lowers to the Molmer-Sorensen set only; the {gate_set} "
                          "set needs a qccdc release that carries the option") from exc
        if exc.kind == "refused":         # qccdc declined the pair (fewer docks than qubits), as before the deck
            raise Refused(f"qccdc: {exc}") from exc
        raise
    arch = load(str(arch_p))
    # qccdc knows no chain order: `compile_with_qccdc` made it explicit (swaps before moves, one chain
    # position a laser step: R42, R34; `qccd.compile.chain_order`), and `compile.json` says what it added
    prog, cert_doc = TSIR.load(str(tsir)), json.loads(Path(cert).read_text(encoding="utf-8"))
    # then as few laser steps as the rules allow: same operation, same position, one step
    from qccd.compile.broadcast_pack import pack
    prog, cert_doc, packed = pack(prog, cert_doc, arch, model=corrected_model(TABLE))
    prog.save(str(tsir), indent=None)
    Path(cert).write_text(json.dumps(cert_doc), encoding="utf-8")
    info = json.loads((work / "compile.json").read_text(encoding="utf-8"))
    (work / "compile.json").write_text(json.dumps({**info, "packed": packed, **({"before": before} if before else {})},
                                                  indent=1), encoding="utf-8")
    cooled = insert_cooling(prog, arch, corrected_model(TABLE), policy=CoolingPolicy(lazy=True)).program
    cooled.meta.update(prog.meta)
    final = work / "prog.cooled.tsir.json"
    cooled.save(str(final), indent=None)
    return final, cert


def grade(code: str, point: dict, work_root: str, prepare: bool = False, noise: str | None = None) -> dict:
    """One point: compile, rules, metrics, LER.  Never raises: a failure is a row.

    `prepare` stops before the LER: the noisy stim circuit is written to the point's folder
    (`prepare_stim`) and the row is `prepared`.  `noise` is the model the point is judged by, and
    the release is the code's that pins it (`release`): NOISE and the current release by default."""
    noise = noise or NOISE
    from families import COMPILERS, SCHEDULER_COMPILER, rule_set
    from qccd.compile.c2lr_router import Refused
    from qccd.qec import evaluate_memory
    rel = release(code, noise)
    row = {"code": code, "release": rel.id, "noise": noise, "physics": physics_id(rel), "family": point["family"],
           "point": point["name"], "generator": point["generator"], "params": point["params"],
           "deck": point.get("deck") or {},
           "compiler": SCHEDULER_COMPILER if point.get("scheduler") else COMPILERS[point["family"]],
           "rule_set": rule_set(point),
           **({"cool_us": point["cool_us"]} if point.get("cool_us") is not None else {}),
           **({"speed_m_s": point["speed_m_s"]} if point.get("speed_m_s") is not None else {}),
           **({"gate_set": point["gate_set"]} if point.get("gate_set") else {}),
           **({"background_cool": True} if point.get("background_cool") else {}),
           **({"scheduler": True} if point.get("scheduler") else {}),
           **({"transport_scale": point["transport_scale"]} if point.get("transport_scale") is not None else {})}
    t0 = time.time()
    work = Path(work_root) / code / point["name"]
    if prepare:
        # the final run keeps each gate set's compile apart: <code>/<point>/<gate_set>/
        work = work / (point.get("gate_set") or "ms")
    work.mkdir(parents=True, exist_ok=True)
    try:
        exp = load_exp(rel)
        row["basis"] = exp.basis
        row["census"] = census(point, exp)
        arch_p = work / "device.arch.json"
        doc = device_doc(point, exp, rel.physics())
        if point.get("speed_m_s") is not None:
            # the rails the speed priced, each at its real length (qccd.arch.sizes): the family's most
            # common rail and its time, and every distinct length the machine has
            from qccd.arch import sizes
            us = float(doc["primitives"]["shuttle_segment"]["curve"][0]["us"])
            # 1 m/s is 1 um/us; a scaled point's rails run at speed / scale
            row["rail_um"] = round(us * float(point["speed_m_s"]) / transport_scale(point), 6)
            row["rail_us"] = round(us, 6)
            row["rails_um"] = sorted({round(v, 3) for v in
                                      sizes.segment_um(doc, point["family"], point.get("params")).values()})
        arch_p.write_text(json.dumps(doc, indent=1), encoding="utf-8")
        row["ions"] = exp.n_data + exp.n_ancilla
        try:
            cooled, cert_p = compile_point(point, exp, arch_p, work)
        except Refused as exc:
            return {**row, "status": "refused", "why": str(exc)[:400], "seconds": round(time.time() - t0, 1)}
        row["start_cool_dropped"] = drop_start_cool(cooled)
        row["compile_seconds"] = round(time.time() - t0, 1)
        row["compiler_mode"] = json.loads((work / "compile.json").read_text(encoding="utf-8")).get("mode")
        cert = json.loads(cert_p.read_text(encoding="utf-8"))
        row.update(replayed(point["family"], exp, arch_p, cooled, cert, rules=row["rule_set"]))
        if row["rules_failed"]:
            # a program that breaks a rule is not a design: the figure never plots it, so its
            # LER is not sampled
            return {**row, "status": "rules_failed", "seconds": round(time.time() - t0, 1)}
        if prepare:
            return prepare_stim(row, rel, exp, cooled, arch_p, cert, work, t0)
        budget = dict((rel.manifest["qec"].get("ler")) or {})
        if point.get("ler_batch"):
            # the same seed and stop; only the batch is smaller, so a rate near 1 stops after one small batch
            budget["batch"] = point["ler_batch"]
        lr = evaluate_memory(str(cooled), str(arch_p), exp, noise_id=noise, cert=cert,
                             ler_budget={k: v for k, v in budget.items() if k != "seed"},
                             seed=budget.get("seed"))
        (work / "ler_report.json").write_text(json.dumps(lr, indent=1), encoding="utf-8")
        chk = lr.get("check") or {}
        if not chk.get("ok"):
            return {**row, "status": "not_the_experiment", "why": str(chk.get("reason") or chk)[:400],
                    "seconds": round(time.time() - t0, 1)}
        row["ler"] = lr["ler"]
        row["ler_budget"] = budget
        row["budget"] = {k: round(v, 6) for k, v in (lr.get("budget") or {}).items()}
        row["status"] = "ok"
    except Exception as exc:  # noqa: BLE001 -- one point's failure is a row, not the end of the sweep
        # a row is published: its trace names files from the repository's root, not this machine's folders
        row.update(status="error", why=f"{type(exc).__name__}: {exc}"[:400],
                   trace=traceback.format_exc()[-1200:].replace(str(ROOT), "."))
    row["seconds"] = round(time.time() - t0, 1)
    return row


def drop_start_cool(cooled: Path) -> int:
    """Take out the cooling a compiler puts at the very start of a programme, before anything but the ions'
    placement: the paper cools before a two-ion gate only if either of its ions has n-bar > 1 (App. B,
    Fig. 3; the maintainer, 2026-12-17), and at the start every ion is at the cooled state.  Every compiler
    here (the C2LR, WISE, Cyclone, Helios and conveyor routers, and qccdc) writes one, its "state
    preparation", before the cooling pass inserts the ones a gate needs; the pass counts heat from the
    placement, so taking it out moves every later instruction 3 ms earlier and changes no ion's heat and
    no cooling the pass chose.  It stays where it is the programme's only cooling: rule R7c (cooling is
    mandatory under broadcast wiring) wants one, and only a machine with little or no heat (the noise
    ladder's programmes compiled again without it) gets that far; every Goal 3 programme keeps others.
    Returns how many were taken out (0 or 1); the file is rewritten only then."""
    from qccd.ir.tsir import TSIR
    prog = TSIR.load(str(cooled))
    lead = 0
    while lead < len(prog.instructions) and prog.instructions[lead].type in ("init", "barrier"):
        lead += 1
    if lead >= len(prog.instructions) or prog.instructions[lead].type != "cool" or not any(
            i.type == "init" for i in prog.instructions[:lead]) or not any(
            i.type == "cool" for i in prog.instructions[lead + 1:]):
        return 0
    del prog.instructions[lead]
    prog.save(str(cooled), indent=None)
    return 1


def replayed(family: str, exp, arch_p: Path, cooled: Path, cert: dict, rules: str | None = None) -> dict:
    """What a replay of a compiled program on its machine says of it, as a row's fields in a row's
    order: the rules it breaks (and why), its metrics, its time and its time per round, its counts.
    The machine file is the priced one (`device.arch.json`), so the same program on the same machine
    under another physics document is timed and judged again by this and nothing else
    (`campaign.py renoise`)."""
    from families import RULES, rule_spec
    from qccd.arch import load
    from qccd.cost.models import corrected_model
    from qccd.ir.tsir import TSIR
    from qccd.ruleset import FAILS, HOLDS, check, legacy_config
    from qccd.ruleset import load as load_rules
    from qccd.ruleset.compile import circuit_of_certificate
    from qccd.ruleset.programme import programme_execution
    from qccd.workspace.metrics import compute_metrics
    arch = load(str(arch_p))
    prog = TSIR.load(str(cooled))
    rs = load_rules(rule_spec(rules or RULES[family]))
    exe = programme_execution(prog, arch, corrected_model(TABLE), circuit=circuit_of_certificate(cert),
                              rule_config=legacy_config(rs) or None, check_metrics=False)
    rep = check(rs, exe)
    T = max(exe.instant_time) / 1000.0
    out: dict = {"rules_failed": sorted(x.id for x in rep.results if x.verdict == FAILS),
                 "rules_skipped": sorted(x.id for x in rep.results if x.verdict not in (HOLDS, FAILS))}
    if out["rules_failed"]:
        out["why"] = "; ".join(f"{x.id}: {x.count} times" for x in rep.results if x.verdict == FAILS)[:400]
    del exe, rep                        # gigabytes on a long programme, and sampling takes minutes
    values, _ = compute_metrics(arch, prog, {"rank_table": TABLE, "tables": [TABLE]})
    out["metrics"] = {k: v for k, v in values.items() if isinstance(v, (int, float, str, bool)) or v is None}
    out["T_ms"] = T
    out["T_round_ms"] = T / rounds_run(exp)
    out["cools"] = sum(i.type == "cool" for i in prog.instructions)
    out["instructions"] = len(prog.instructions)
    out["transport_steps"] = sum(i.type == "simd" for i in prog.instructions)
    return out


def prepare_stim(row: dict, rel, exp, cooled: Path, arch_p: Path, cert: dict, work: Path, t0: float) -> dict:
    """The point's noisy stim circuit as its kit will carry it, checked noiseless, and the row
    `prepared`: what `evaluate_memory` does before it samples, by the code a reproduce zip runs."""
    import hashlib

    from qccd.qec import noiseless_check
    from qccd.qec.reproduce import clifft_text, noisy_stim
    text, ex = noisy_stim(str(cooled), str(arch_p), rel.circuit_text(), rel.detectors(), row["noise"], cert)
    data = text.encode("utf-8")
    (work / "circuit.stim").write_bytes(data)
    # a noise model that leaks (qccd-noise@8): circuit.stim is the decoder's prior, circuit.clifft is sampled
    leak = clifft_text(ex)
    row.pop("clifft", None)
    if leak is not None:
        ldata = leak.encode("utf-8")
        (work / "circuit.clifft").write_bytes(ldata)
    else:
        (work / "circuit.clifft").unlink(missing_ok=True)
    chk = noiseless_check(ex.circuit)
    row["ler_budget"] = dict(rel.manifest["qec"].get("ler") or {})
    row["stim"] = {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data),
                   "detectors": ex.stats.get("detectors"), "observables": ex.stats.get("observables"),
                   "noise_digest": ex.evaluation.get("digest")}
    if leak is not None:
        row["clifft"] = {"sha256": hashlib.sha256(ldata).hexdigest(), "bytes": len(ldata)}
    row["budget"] = {k: round(float(v), 6) for k, v in ex.budget.items()}
    if not chk.ok:
        return {**row, "status": "not_the_experiment", "why": str(chk.to_json())[:400],
                "seconds": round(time.time() - t0, 1)}
    return {**row, "status": "prepared", "seconds": round(time.time() - t0, 1)}


def main() -> int:
    from families import FAMILIES, points_for
    ap = argparse.ArgumentParser()
    ap.add_argument("--code", required=True)
    ap.add_argument("--family", nargs="*", default=[])
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--max-points", type=int, default=0, help="per family, smallest first")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--work", default=None)
    ap.add_argument("--cool-us", type=float, default=None, help="a sensitivity run at this cooling time")
    ap.add_argument("--speed", type=float, default=None, help="the shuttling speed along a straight rail, in m/s")
    ap.add_argument("--gate-set", choices=("ms", "rzz"), default=None,
                    help="the native gate set to compile to (default: each compiler's own, Molmer-Sorensen)")
    ap.add_argument("--ler-batch", type=int, default=None,
                    help="sample in batches of this many shots, not the release's (a point past threshold "
                         "otherwise decodes a whole batch of failing shots, for hours under BP-OSD)")
    ap.add_argument("--prepare", action="store_true",
                    help="the final run's compile: rules, metrics and the noisy stim circuit, no sampling; rows to "
                         f"results/final/ (speed {FINAL_SPEED:g} m/s unless --speed)")
    a = ap.parse_args()
    if a.prepare:
        if a.cool_us is not None or a.ler_batch:
            ap.error("--prepare is the final run: no --cool-us or --ler-batch")
        if a.speed is None:
            a.speed = FINAL_SPEED
    tag = f"cool{a.cool_us:g}us" if a.cool_us is not None else None
    if a.speed is not None:
        tag = (tag + "_" if tag else "") + f"speed{a.speed:g}"
    if a.gate_set and a.gate_set != "ms" and not a.prepare:
        tag = (tag + "_" if tag else "") + a.gate_set
    a.work = a.work or str(HERE / ("work_final" if a.prepare else f"work_{tag}" if tag else "work"))
    meta = json.loads((HERE / "codes" / f"{a.code}_z" / "meta.json").read_text(encoding="utf-8"))
    pts = []
    for fam in FAMILIES:
        if a.family and fam not in a.family:
            continue
        ps = points_for(fam, meta)
        pts += ps[:a.max_points] if a.max_points else ps
    if a.cool_us is not None:
        pts = [{**p, "cool_us": a.cool_us} for p in pts]
    if a.speed is not None:
        pts = [{**p, "speed_m_s": a.speed} for p in pts]
    if a.prepare:
        # every point in both gate sets, each its own row and folder (--gate-set: one of them)
        pts = [{**p, "gate_set": g} for p in pts for g in ([a.gate_set] if a.gate_set else ["ms", "rzz"])]
    elif a.gate_set and a.gate_set != "ms":
        pts = [{**p, "gate_set": a.gate_set} for p in pts]
    if a.ler_batch:
        pts = [{**p, "ler_batch": a.ler_batch} for p in pts]
    if a.list:
        for p in pts:
            print(f"{p['family']:9s} {p['name']:24s} {p['generator']}({p['params']})")
        print(f"{len(pts)} points")
        return 0
    out = HERE / "results" / ("final" if a.prepare else "variants/" + tag if tag else "") / f"{a.code}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    done = set()
    if out.exists():
        for ln in out.read_text(encoding="utf-8").splitlines():
            if ln.strip():
                r = json.loads(ln)
                if r.get("status") != "error":
                    done.add((r["point"], r.get("gate_set")) if a.prepare else r["point"])
    todo = [p for p in pts if ((p["name"], p.get("gate_set")) if a.prepare else p["name"]) not in done]
    print(f"{a.code}: {len(todo)} to run ({len(done)} already done), {a.workers} workers", flush=True)
    # a process per point: a long programme's run takes gigabytes, and a worker that goes on to the next keeps them
    one_each = {"max_tasks_per_child": 1} if sys.version_info >= (3, 11) else {}
    with ProcessPoolExecutor(max_workers=a.workers, **one_each) as ex:
        futs = {ex.submit(grade, a.code, p, a.work, a.prepare): p["name"] for p in todo}
        for f in as_completed(futs):
            r = f.result()
            with out.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(r, default=str) + "\n")
            ler = (r.get("ler") or {}).get("per_round")
            print(f"{r['family']:9s} {r['point']:24s} {r.get('gate_set', ''):4s} {r['status']:13s} "
                  f"T/round={r.get('T_round_ms')} ler/round={ler} rules_failed={r.get('rules_failed')} "
                  f"{r.get('why', '')[:120]} ({r['seconds']} s)", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
