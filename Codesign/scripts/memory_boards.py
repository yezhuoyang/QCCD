"""The memory boards as real leaderboards: every architecture, ranked by logical error rate.

    rep5_mem       repetition code, distance 5, five rounds
    surface3_mem   rotated surface code, distance 3, three rounds
    surface5xz_mem two rotated surface-code patches, distance 5, a Z and an X memory in lockstep
                   (98 ions), under qccd-noise@2 and its cited physics: Goal 1's board

A board with physics of its own (`qccd-physics@2`) is entered by every design with that physics
(`qccd.workspace.tasks.board_device`), and its times come from the release's own tables.

Each board's memory experiment (the release's own circuit and detectors) is compiled onto
every shipped device and onto small members of the study's families with the REFERENCE
compile (`qccd.qec.compile_with_qccdc`: what the grader's reference does), cooled, replayed
against the rules, and graded exactly as a submission is: the compiled hardware program is
turned into a noisy stim circuit under the board's noise model, checked noiselessly, sampled
and decoded with the release's budget and seed (`qccd.qec.evaluate_memory`).

Pages land in `MemoryBoard/<board>/`: one studio page per design -- the ion animation, the
circuit, and the stim program shown instruction by instruction, with the numbers each noise
line was priced from -- and an index that ranks them by LER per round.

    python Codesign/scripts/memory_boards.py                 # everything
    python Codesign/scripts/memory_boards.py --board surface3_mem --pages-only

Set QCCD_QCCDC to the published compiler: a compiler built in the tree may be someone's
unfinished work, and the board must show what the official reference gives.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "Codesign" / "scripts"))

import bb_studio as B  # noqa: E402
import small_codes as SC  # noqa: E402
from q06_campaign import broadcast_use, buildability, score  # noqa: E402
from qccd.arch import load  # noqa: E402
from qccd.ir.tsir import TSIR  # noqa: E402
from qccd.repo_paths import resolve, to_repo  # noqa: E402

OUT = ROOT / "MemoryBoard"
TASKS = ROOT / "tasks"
BOARDS = {"rep5_mem": {"order": 6, "short": "rep-5 memory"},
          "surface3_mem": {"order": 7, "short": "surface-3 memory"},
          "surface5xz_mem": {"order": 8, "short": "surface-5 X+Z memory"},
          "surface3xz_mem": {"order": 9, "short": "surface-3 X+Z memory"},
          "surface7xz_mem": {"order": 10, "short": "surface-7 X+Z memory"}}
#: a release table -> the tag its time is reported under (`T_<tag>`)
TABLE_TAGS = {"qccdsim_jones": "jones", "transport_excitation": "transport"}


def entered(doc: dict, release) -> dict:
    """A device as this board grades it.  A design takes the board's physics unless it set its own
    (`board_device`); the study's devices are the board's entries, so on a board with physics of
    its own (qccd-physics@2) they carry it even where a generator wrote slightly different
    blocks (random16's).  On a board whose physics is the template's, as before."""
    from qccd.api import _template_doc
    from qccd.workspace.tasks import FIXED_BLOCKS, board_device, physics_mismatch
    out = board_device(doc, release)
    ref = release.physics()
    own = physics_mismatch({b: _template_doc(None).get(b) for b in FIXED_BLOCKS}, release)
    if own and physics_mismatch(out, release):
        out = {**out, **{b: ref[b] for b in FIXED_BLOCKS if b in ref}}
    return out


def board_release(board: str):
    """The release a board is built from: its task's (tasks/<board>/task.json `release`), so a
    board follows its task to a new release; a board with no task yet starts at `@1`."""
    from qccd.workspace.tasks import find_release
    tj = TASKS / board / "task.json"
    rid = json.loads(tj.read_text(encoding="utf-8")).get("release") if tj.is_file() else None
    return find_release(rid or board + "@1")


def time_key(release) -> str:
    """The number a board's round time is reported under: its rank table's."""
    table = release.manifest["physics"].get("rank_table", "qccdsim_jones")
    return "T_" + TABLE_TAGS.get(table, table)
SCALE = 1e4          # the index shows rates in units of 1e-4
WORK_NEW = "work.new"  # where a run grades; it replaces `work` only when the run is kept


def _keep_work(out: Path, rows: list[dict], only: str | None) -> list[dict]:
    """Move a kept run's folders from `work.new` into `work` (one device, or all of them)
    and point the rows at where the files now are."""
    new, cur = out / WORK_NEW, out / "work"
    cur.mkdir(exist_ok=True)
    for d in sorted(p for p in new.iterdir() if p.is_dir()):
        if (cur / d.name).exists():
            shutil.rmtree(cur / d.name)
        d.rename(cur / d.name)
    shutil.rmtree(new, ignore_errors=True)
    a, b = str(new), str(cur)
    return json.loads(json.dumps(rows, default=str).replace(json.dumps(a)[1:-1], json.dumps(b)[1:-1]))


def devices(release) -> list[dict]:
    """The shipped devices, the board's own starter, and small members of the families."""
    from qccd.api import Machine
    st = release.manifest.get("starter") or {}
    out = []
    if st.get("generator"):
        m = getattr(Machine, st["generator"])(**st.get("params", {}), name=st.get("name") or "starter")
        p = ", ".join(f"{k} {v}" for k, v in sorted(st.get("params", {}).items()))
        family = {"ring": "ring + docks", "grid": "lattice", "ladder": "rails + highways", "chain": "line",
                  "racetrack": "junction-free loop", "dual_loop": "two loops"}.get(st["generator"], st["generator"])
        out.append({"key": st.get("name") or "starter", "family": family,
                    "title": f"{st.get('name') or 'starter'} — the board's starter ({st['generator']}: {p})",
                    "claim": "the design a new workspace starts from on this board",
                    "doc": m.arch.to_json()})
    # The ring family is entered with JUNCTION CORNERS, the square trap as it is built (Ke Sun,
    # 2026-10): the four corners of each loop are junctions the rotation passes, the traps
    # stand only on the sides.  Each is the corner-trap design's twin with the same slots and
    # docks (`ring(W + 2, ..., corners="junction")`, `dual_loop(w + 2, ...)`); the shipped
    # arch/*.arch.json files stay as they are, the deck's own drawings.
    out += [
        {"key": "ring144_24v_j", "family": "ring + docks",
         "title": "ring144_24v_j — the shipped ring with junction corners: ring(74, 2, 24), 144 slots, 24 docks",
         "claim": "the study's shipped conveyor, rigid rotation with dock spurs, with a junction at each of the loop's four corners",
         "doc": SC.gen_doc(SC.ARCH / "ring144_24v.arch.json", "ring144_24v_j", "ring",
                           {"width": 74, "height": 2, "verticals": 24, "corners": "junction"},
                           "the shipped ring144_24v with junction corners: 144 slots, 24 docks")},
        {"key": "cyclone_base_j", "family": "loop, no spurs",
         "title": "cyclone_base_j — Cyclone's base loop with junction corners: ring(38, 2, 0), 72 slots, no docks",
         "claim": "Cyclone's base, rotation on a loop without spurs; its only junctions are the four corners, which the rotation passes",
         "doc": SC.gen_doc(SC.ARCH / "cyclone_base.arch.json", "cyclone_base_j", "ring",
                           {"width": 38, "height": 2, "verticals": 0, "site_zone": "trap", "corners": "junction"},
                           "Cyclone's base loop with junction corners: 72 slots, no docks")},
        {"key": "cyclone_dual_loop_j", "family": "two loops",
         "title": "cyclone_dual_loop_j — data loop and ancilla loop with junction corners: dual_loop(38), two loops of 72 slots",
         "claim": "two loops, the ancilla loop rotating; each loop's four corners are junctions",
         "doc": SC.gen_doc(SC.ARCH / "cyclone_dual_loop.arch.json", "cyclone_dual_loop_j", "dual_loop",
                           {"width": 38, "corners": "junction"},
                           "Cyclone's data loop and ancilla loop with junction corners: two loops of 72 slots")},
    ]
    shipped = [
        ("h2_racetrack", "junction-free loop", "h2_racetrack — Quantinuum's H2 loop", "one continuous racetrack, no junctions"),
        ("ladder_2x72", "rails + highways", "ladder_2x72 — rails and highways", "two rails joined by rungs"),
        ("grid9x9", "lattice", "grid9x9 — the baseline lattice", "traps on the wires of a 9x9 junction grid"),
        ("deck_unit_cell", "lattice", "deck_unit_cell — the same lattice, broadcast-wired", "grid9x9 with the 32-channel WISE control block"),
        ("chain", "line", "chain — a line of traps", "one linear trap"),
        ("stationary_chain", "line", "stationary_chain — two traps, one rail", "two traps joined by one rail: little heating from transport, long chains"),
    ]
    out += [{"key": k, "family": f, "title": t, "claim": c, "arch": SC.ARCH / f"{k}.arch.json"} for k, f, t, c in shipped]
    out += [
        {"key": "ring24_8_j", "family": "ring + docks",
         "title": "ring24_8_j — a small ring with junction corners: ring(14, 2, 8), 24 slots, 8 docks",
         "claim": "24 slots, 8 dock spurs, a junction at each of the loop's four corners",
         "doc": SC.gen_doc(SC.RING_TEMPLATE, "ring24_8_j", "ring", {"width": 14, "height": 2, "verticals": 8, "corners": "junction"},
                           "a 24-slot ring with 8 docks and junction corners")},
        {"key": "torus4x4", "family": "torus", "title": "torus 4x4 — a periodic lattice",
         "claim": "every row and column a closed loop, 32 traps",
         "doc": SC.gen_doc(SC.GRID_TEMPLATE, "torus4x4", "grid", {"a": 4, "b": 4, "periodic": True}, "a 4x4 torus")},
        {"key": "cylinder6x4", "family": "torus", "title": "cylinder 6x4 — four concentric rings with spokes",
         "claim": "the torus drawn as a chip: 42 traps, no crossings",
         "doc": SC.gen_doc(SC.GRID_TEMPLATE, "cylinder6x4", "cylinder", {"a": 6, "b": 4}, "four concentric rings joined by six spokes")},
        {"key": "grid5x5", "family": "lattice", "title": "grid5x5 — a small planar lattice",
         "claim": "40 traps on the wires of a 5x5 junction grid",
         "doc": SC.gen_doc(SC.GRID_TEMPLATE, "grid5x5", "grid", {"a": 5, "b": 5}, "a 5x5 planar lattice")},
        {"key": "random16", "family": "random graph", "title": "random 4-regular graph, 16 junctions",
         "claim": "32 traps on a random expander: short paths, no drawing",
         "doc": SC.random_doc("random16", 16, 7)},
    ]
    # a starter named like a shipped device (surface5xz_mem's grid9x9) is that device: one row
    seen: set = set()
    out = [d for d in out if not (d["key"] in seen or seen.add(d["key"]))]
    # a device this code cannot load (a generator that is not committed: cylinder6x4's) is no
    # entry of a board built from it
    from qccd.arch.device import Architecture
    keep = []
    for d in out:
        try:
            Architecture.from_json(d["doc"] if "doc" in d else json.loads(Path(d["arch"]).read_text(encoding="utf-8")))
        except Exception as exc:  # noqa: BLE001
            print(f"   {d['key']:18s} left out: this code cannot load it ({type(exc).__name__})", flush=True)
            continue
        keep.append(d)
    return keep


def grade_point(out: Path, release, exp, dev: dict, compile=None) -> dict:
    """Compile, replay, and grade one design as the evaluator's `ler` stage does.  `compile` is
    the board's reference compile, `compile_with_qccdc` unless the board names its own (the
    C2LR boards' router, c2lr_boards.py), called the same way and returning the same files."""
    from qccd.qec import CompileFailed, compile_with_qccdc, evaluate_memory
    compile = compile or compile_with_qccdc
    row = {"key": dev["key"], "device": dev["key"], "family": dev["family"], "title": dev["title"], "claim": dev["claim"]}
    # graded in a FRESH folder: the compile clears its previous outputs before it starts, so
    # a run that fails in the old folder would take the last good program with it
    work = out / WORK_NEW / dev["key"]
    work.mkdir(parents=True, exist_ok=True)
    # every design is entered on the board, so it carries the board's physics (unchanged on a
    # board whose physics is the template's, as every board before qccd-physics@2)
    if "doc" in dev:
        arch_p = out / f"{dev['key']}.arch.json"
        arch_p.write_text(json.dumps(entered(dev["doc"], release), indent=1), encoding="utf-8")
    else:
        src = json.loads(Path(dev["arch"]).read_text(encoding="utf-8"))
        doc = entered(src, release)
        if doc == src:
            arch_p = Path(dev["arch"])
        else:
            arch_p = out / f"{dev['key']}.arch.json"
            arch_p.write_text(json.dumps(doc, indent=1), encoding="utf-8")
    row["arch"] = str(arch_p)
    t0 = time.time()
    try:
        # a board's own compile limit when it allows more (surface7xz_mem: a 194-ion compile)
        timeout = max(900, int((release.manifest.get("limits") or {}).get("compile_timeout_s", 0)))
        cooled, cert_p = compile(release.circuit_text(), arch_p, work, timeout=timeout,
                                 table=release.manifest["physics"].get("rank_table", "qccdsim_jones"))
    except CompileFailed as exc:
        return {**row, "status": "refused", "reason": f"{exc}"[:300]}
    except Exception as exc:  # noqa: BLE001 -- a device the tools cannot load is a refusal too
        return {**row, "status": "refused", "reason": f"{type(exc).__name__}: {exc}"[:300]}
    row["compile_seconds"] = round(time.time() - t0, 1)
    # a programme the board keeps (and commits) names no checkout: its provenance root blanked
    from qccd.ir.provenance import blank_root_file
    blank_root_file(cooled)
    row["compiler_mode"] = json.loads((work / "compile.json").read_text(encoding="utf-8")).get("mode")
    cert = json.loads(cert_p.read_text(encoding="utf-8"))
    q = release.manifest["qec"]
    rep = evaluate_memory(str(cooled), str(arch_p), exp, noise_id=q["noise"], cert=cert,
                          ler_budget={k: v for k, v in (q.get("ler") or {}).items() if k != "seed"},
                          seed=(q.get("ler") or {}).get("seed"))
    (work / "ler_report.json").write_text(json.dumps(rep, indent=1), encoding="utf-8")
    chk = rep.get("check") or {}
    stats = rep.get("stats") or {}
    arch = load(str(arch_p)); prog = TSIR.load(str(cooled))
    numbers: dict = {}
    transport_us = 0.0
    rank_table = release.manifest["physics"].get("rank_table", "qccdsim_jones")
    for table in release.manifest["physics"].get("tables") or [rank_table]:
        try:
            s = score(arch, prog, table=table)
        except Exception:  # noqa: BLE001
            # the campaign's scorer needs code that is not committed; the round's time is then the
            # grader's own metric (`compute_metrics` -> `replay_time`), the number a submission gets
            try:
                from qccd.workspace.metrics import replay_time
                ms, res = replay_time(arch, prog, table)
            except Exception:  # noqa: BLE001
                continue
            numbers[f"T_{TABLE_TAGS.get(table, table)}"] = round(ms, 3)
            if table == rank_table:
                transport_us = sum(us for k, us in (getattr(res, "us_by_class", {}) or {}).items()
                                   if k not in ("gate", "measure", "reset", "cool"))
            continue
        numbers[f"T_{TABLE_TAGS.get(table, table)}"] = round(s["T_round_ms"], 3)
        if table == rank_table:
            numbers["p_eff_vs_threshold"] = round(s["p_eff_vs_threshold"], 3)
            transport_us = sum(us for k, us in s["us_by_class"].items() if k not in ("gate", "measure", "reset", "cool"))
    bc = broadcast_use(arch, prog)
    numbers.update(ions_per_instruction=round(bc["ions_per_instruction"], 2), transport_instructions=bc["transport_instructions"],
                   us_per_ion=round(transport_us / bc["ion_moves"], 2) if bc["ion_moves"] else None)
    try:
        b = buildability(arch_p)
        numbers.update(dacs=b["dacs"], area_mm2=b["area_mm2"], pads_per_trap=b["pads_per_trap"], buildable=b["buildable"], drc_clean=b["drc_clean"], drc=b["drc"])
    except Exception as exc:  # noqa: BLE001
        numbers["build_error"] = type(exc).__name__
    row["rules_failed_replay"] = list(stats.get("rules_failed") or [])
    if not chk.get("ok"):
        return {**row, "status": "refused", "reason": "the compiled program does not run the memory experiment: "
                + str(chk.get("reason") or chk)[:240]}
    est = rep["ler"]
    bud = rep.get("budget") or {}
    numbers.update(
        ler_round_1e4=round(est["per_round"] * SCALE, 4), ler_round_lo_1e4=round(est["per_round_lo"] * SCALE, 4),
        ler_round_hi_1e4=round(est["per_round_hi"] * SCALE, 4), ler_shot_1e4=round(est["ler"] * SCALE, 4),
        ler_per_round=est["per_round"], ler=est["ler"], shots=est["shots"], errors=est["errors"],
        noise_total=round(bud.get("total", 0.0), 5),
        noise_ms=round(bud.get("ms_base", 0.0) + bud.get("ms_heating", 0.0) + bud.get("ms_chain", 0.0), 5),
        noise_heating=round(bud.get("ms_heating", 0.0), 5), noise_chain=round(bud.get("ms_chain", 0.0), 5),
        noise_idle=round(sum(bud.get(k, 0.0) for k in waiting_lines(q["noise"])), 5), nbar_max=round(float(stats.get("nbar_max", 0.0)), 3),
        chain_max=stats.get("chain_max"), two_qubit_gates=stats.get("n_ms"))
    # R10: the semantic checker and the proved Lean checker, on the certificate (small: seconds)
    prefix = work / "prog"
    # the tree's own build, or the published checker QCCD_QCHECK names (check_cert.py reads it too)
    if SC.QCHECK.exists() or os.environ.get("QCCD_QCHECK"):
        qc = Path(str(prefix) + ".qcheck.json")
        SC.sh([sys.executable, SC.BRIDGE / "mk_qcheck_input.py", prefix, "--arch", work / "device.expanded.json", "-o", qc])
        try:
            _, clog, lsecs = SC.sh([sys.executable, SC.BRIDGE / "check_cert.py", prefix, "--qasm", work / "circuit.qasm",
                                    "--arch", arch_p, "--qcheck", qc], timeout=1800)
            numbers["r10"] = "R10 passed" in clog
            row["r10_verdict"] = next((ln.strip() for ln in clog.splitlines() if "-> R10" in ln), "")[:160]
            row["lean_seconds"] = round(lsecs, 1)
        except subprocess.TimeoutExpired:
            numbers["r10"] = False
    row.update(status="ok", numbers=numbers, instructions=len(prog), prefix=str(prefix),
               qasm=str(work / "circuit.qasm"), cooled=str(cooled), ler=est,
               budget=bud, stats={k: v for k, v in stats.items() if k != "rule_violations"})
    return row


def waiting_lines(noise_id: str) -> list[str]:
    """The budget lines whose channels the noise model's text prices by elapsed time -- its
    clause reads `duration(` or `waited(`: qccd-noise@1's `idle`, qccd-noise@2's `memory` and
    `memory_coherent`.  Read off the text, so a model with other names is summed right."""
    from qccd.qec import describe_noise
    out: list[str] = []
    for c in describe_noise(noise_id)["clauses"]:
        if "duration(" in c["clause"] or "waited(" in c["clause"]:
            out += [k for k in c["budget"] if k not in out]
    return out


def stim_data(row: dict, release, exp, *, links: dict) -> dict:
    """What an entry's page shows of the stim circuit its logical error rate was sampled from
    (`render_html(stim=...)`).  The circuit is written from the row's own program again."""
    from qccd.qec import extract
    from qccd.qec.stim_view import view
    q = release.manifest["qec"]
    cert = json.loads(Path(row["prefix"] + ".qcert.json").read_text(encoding="utf-8"))
    program = TSIR.load(row["cooled"])
    return view(extract(program, row["arch"], exp, noise=q["noise"], cert=cert), program, name=row["key"],
                noise=q["noise"], estimate=row["ler"], sampling=q.get("ler"), links=links)


#: where a board's entry page (board/<task>/<page>) finds the two pages its stim view names
STIM_LINKS = {"noise": "../noise/", "evaluation": "../../evaluation/"}


# --------------------------------------------------------------------------- pages

LER_METRICS = (
    " {k:'ler_round_1e4', name:'Logical error rate per round (×10⁻⁴)', unit:'', better:'low', nd:3},\n"
    " {k:'ler_round_lo_1e4', name:'Logical error rate per round — 95% low (×10⁻⁴)', unit:'', better:'low', nd:3},\n"
    " {k:'ler_round_hi_1e4', name:'Logical error rate per round — 95% high (×10⁻⁴)', unit:'', better:'low', nd:3},\n"
    " {k:'ler_shot_1e4', name:'Logical error rate per shot (×10⁻⁴)', unit:'', better:'low', nd:3},\n"
    " {k:'noise_total', name:'Noise — expected errors in the circuit', unit:'', better:'low', nd:4},\n"
    " {k:'noise_ms', name:'Noise — from two-qubit gates', unit:'', better:'low', nd:4},\n"
    " {k:'noise_heating', name:'Noise — from transport heating', unit:'', better:'low', nd:4},\n"
    " {k:'noise_chain', name:'Noise — from chain length', unit:'', better:'low', nd:4},\n"
    " {k:'noise_idle', name:'Noise — from waiting (the lines priced by elapsed time)', unit:'', better:'low', nd:4},\n"
    " {k:'nbar_max', name:'Heating — highest n̄ at a gate', unit:'quanta', better:'low', nd:3},\n")


def pages(board: str, release, exp, rows: list[dict], out: Path, *,
          compiled_by: str = "the reference compiler") -> None:
    """The board's studio pages and its index; `compiled_by` names, in the index's words, what
    compiled every design (a C2LR board's is the baseline C2LR router, not qccdc)."""
    ok = [r for r in rows if r["status"] == "ok"]
    # the waiting column is the noise text's time-priced lines, summed from the row's own
    # budget: rows saved before it was read off the text summed a line @2 does not have
    waiting = waiting_lines(release.manifest["qec"]["noise"])
    for r in ok:
        if r.get("budget") is not None and "numbers" in r:
            r["numbers"]["noise_idle"] = round(sum(r["budget"].get(k, 0.0) for k in waiting), 5)
    sound = [r for r in ok if not r.get("rules_failed_replay")]
    # ties are real on a board whose code is too good for its shot budget (zero errors in
    # every shot): they break on the interval's upper end, then on the round's time
    tk = time_key(release)

    def rank(r):
        n = r.get("numbers", {})
        return (n.get("ler_per_round", 1e9), n.get("ler_round_hi_1e4", 1e9), n.get(tk, 1e9))
    # no design is singled out when the leaders are statistically tied
    few = bool(sound) and max(r["ler"]["errors"] for r in sound) < 20
    best = min(sound, key=rank) if (sound and not few) else None
    order = sorted(rows, key=lambda r: (r["status"] != "ok", bool(r.get("rules_failed_replay")), rank(r)))
    manifest = []
    for i, r in enumerate(order):
        e = {"key": f"{i + 1:02d}_{r['device']}", "family": r["family"], "title": f"{release.title} on {r['title']}",
             "arch": Path(r["arch"]), "claim": r["claim"], "kicker": BOARDS[board]["short"].upper() + " · LOGICAL ERROR RATE",
             "short": r["device"], "answer": best is not None and r is best,
             # priced on the board's clock, so the page evaluates by the board's evaluation
             "table": release.manifest["physics"].get("rank_table", "qccdsim_jones")}
        if r["status"] == "ok":
            n = r["numbers"]
            e.update(prefix=Path(r["prefix"]), qasm=Path(r["qasm"]), numbers=dict(n), r10=n.get("r10", False),
                     claim=f"{r['claim']}. LER per round {n['ler_per_round']:.2e}, 95% interval "
                           f"{r['ler']['per_round_lo']:.1e} to {r['ler']['per_round_hi']:.1e} "
                           f"({r['ler']['errors']} errors in {r['ler']['shots']:,} shots)")
        else:
            e["refusal"] = r.get("reason", "refused")
        stim = stim_data({**r, "key": e["key"]}, release, exp, links=STIM_LINKS) if r["status"] == "ok" else None
        m = B.build_one(e, out, max_frames=20000, stim=stim)
        m["short"] = e["short"]; m["answer"] = e["answer"]
        if r["status"] == "ok" and m.get("status") == "ok":
            m["ler"] = r["ler"]; m["budget"] = r["budget"]
        manifest.append(m)
        print(f"   page {m['key']:26s} {m['status']}", flush=True)
    # repo-relative: a committed manifest must not spell out the disk it was built on
    (out / "manifest.json").write_text(json.dumps(to_repo(manifest), indent=1, default=str), encoding="utf-8")
    q = release.manifest["qec"]["ler"]
    from qccd.qec.reproduce import decoder_label
    title = f"{release.title} on QCCD — every design, ranked"
    from qccd.api import _template_doc
    from qccd.workspace.tasks import FIXED_BLOCKS, physics_mismatch
    own = physics_mismatch({b: _template_doc(None).get(b) for b in FIXED_BLOCKS}, release)
    physics = ("the board's own physics, which every design is entered with" if own
               else "each machine's own physics")
    idx = B.write_index(
        manifest, out, title=title,
        subtitle=f"{release.manifest.get('description', '')} Every design ran the same experiment, compiled by "
                 f"{compiled_by}; its hardware program was turned into a noisy stim circuit by the noise model "
                 f"{release.manifest['qec']['noise']} (a text, on the Evaluation page) read over {physics}, and sampled "
                 f"(up to {int(q['max_shots']):,} shots or {int(q['max_errors'])} logical "
                 f"errors, fixed seed) and decoded by {decoder_label(None, q)}. Ranked by the logical error rate "
                 f"per round, lower is better; click a dot to watch the ions and read the stim program that was "
                 f"sampled, and Download and reproduce for the files and scripts behind its number."
                 + (" At this budget the designs give at most a few logical errors each, so their 95% intervals "
                    "overlap: the order among them is not significant." if few else ""))
    s = idx.read_text(encoding="utf-8")
    # a board timed on another table (qccd-physics@2: "quantinuum") names that time too
    extra = ("" if tk in ("T_jones", "T_transport") else
             f" {{k:'{tk}', name:'Total running time — {tk[2:]} table', unit:'ms', better:'low', log:true}},\n")
    for a, b in (("var METRICS = [\n", "var METRICS = [\n" + LER_METRICS + extra),
                 (": 'T_jones'; xsel.value", ": 'ler_round_1e4'; xsel.value"),
                 ("var cols=['T_jones',", "var cols=['ler_round_1e4','ler_round_lo_1e4','ler_round_hi_1e4','noise_heating','nbar_max',"
                                         f"'{tk}',")):
        assert s.count(a) == 1, a
        s = s.replace(a, b)
    idx.write_text(s, encoding="utf-8")


def write_task(board: str, release, exp) -> None:
    d = TASKS / board
    d.mkdir(parents=True, exist_ok=True)
    (d / "circuit.qasm").write_text(release.circuit_text(), encoding="utf-8", newline="\n")
    q = release.manifest["qec"]
    doc = {"kind": "qccd.task", "version": 1, "id": board, "order": BOARDS[board]["order"],
           "title": release.title, "short": BOARDS[board]["short"],
           "description": release.manifest.get("description", ""), "circuit": "circuit.qasm",
           "n_data": exp.summary()["n_data"],
           "physics": ({"model": "corrected", "tables": ["qccdsim_jones", "transport_excitation"]}
                       if time_key(release) == "T_jones" else
                       {"model": "corrected", "tables": list(release.manifest["physics"].get("tables") or [])}),
           "metrics": ["ler_per_round", "ler", time_key(release), "ions_per_instruction", "dacs", "area_mm2", "buildable"],
           "rank_by": "ler_per_round", "release": release.id,
           "qec": {"experiment": q.get("experiment"), "noise": q["noise"], "ler": q["ler"]},
           "seed": f"MemoryBoard/{board}"}
    (d / "task.json").write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8", newline="\n")


def main(argv=None) -> int:
    from qccd.qec import MemoryExperiment
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--board", default=None)
    ap.add_argument("--device", default=None)
    ap.add_argument("--pages-only", action="store_true", help="rebuild pages from rows.json")
    ap.add_argument("--force", action="store_true",
                    help="write a board even if no design compiled, replacing saved results")
    a = ap.parse_args(argv)
    if not a.pages_only:
        # The compiler is found BEFORE anything is graded.  A bad QCCD_QCCDC used to turn every
        # design into "refused: the compiler is not installed", and those rows replaced a
        # board's saved results and pages: a typo in a path erased a leaderboard.
        from qccd.qec import _toolchain
        qccdc = _toolchain()[0]
        if qccdc is None:
            want = os.environ.get("QCCD_QCCDC")
            print("memory_boards: no compiler to grade with"
                  + (f": QCCD_QCCDC={want!r} is not a file" if want else
                     ": set QCCD_QCCDC to the published compiler, or run `qccd toolchain install`")
                  + ". Nothing was written.", file=sys.stderr)
            return 2
        try:
            from qccd.workspace.toolchain import retired
            why = retired(qccdc)
        except Exception:  # noqa: BLE001 -- the workspace package is optional here
            why = None
        if why:
            print(f"memory_boards: {why}. Nothing was written.", file=sys.stderr)
            return 2
        print(f"compiler: {qccdc}", flush=True)
    failed = []
    for board in BOARDS:
        if a.board and board != a.board:
            continue
        release = board_release(board)
        exp = MemoryExperiment.from_spec(release.detectors(), release.circuit_text())
        out = OUT / board
        rj = out / "rows.json"
        if a.pages_only and not rj.exists():
            # --pages-only redraws saved results; a board never run has none, and running it here
            # (surface7xz: hours of compiles) is not what a page rebuild asked for
            print(f"== {board}: no rows.json, so no pages to rebuild (run it without --pages-only)", flush=True)
            continue
        out.mkdir(parents=True, exist_ok=True)
        if a.pages_only:
            rows = resolve(json.loads(rj.read_text(encoding="utf-8")))
        else:
            rows = []
            shutil.rmtree(out / WORK_NEW, ignore_errors=True)
            print(f"== {board}: {release.title}", flush=True)
            for dev in devices(release):
                if a.device and dev["key"] != a.device:
                    continue
                r = grade_point(out, release, exp, dev)
                rows.append(r)
                if r["status"] == "ok":
                    n = r["numbers"]
                    print(f"   {dev['key']:18s} LER/round {n['ler_per_round']:.2e}  n-bar max {n['nbar_max']:6.3f}  "
                          f"{n.get(time_key(release), 0):8.2f} ms  rules {'ok' if not r['rules_failed_replay'] else 'FAIL ' + str(r['rules_failed_replay'])}"
                          f"  R10 {n.get('r10')}  ({r['compile_seconds']:.0f}s, {r['compiler_mode']})", flush=True)
                else:
                    print(f"   {dev['key']:18s} refused: {r.get('reason', '')[:110]}", flush=True)
            ran = list(rows)
            if a.device and rj.exists():
                rows = [r for r in resolve(json.loads(rj.read_text(encoding="utf-8"))) if r["device"] != a.device] + rows
            # A run in which NOTHING compiled is a broken run, not a result: every design
            # cannot have become unroutable at once.  The saved results and pages stay.
            if not any(r["status"] == "ok" for r in ran) and not a.force:
                why = sorted({str(r.get("reason", ""))[:120] for r in ran})[:3]
                print(f"memory_boards: no design of {board} compiled ({'; '.join(why)}). Its saved results "
                      f"and pages were left as they are; --force writes this run anyway.", file=sys.stderr)
                failed.append(board)
                shutil.rmtree(out / WORK_NEW, ignore_errors=True)
                continue
            rows = _keep_work(out, rows, a.device)
            rj.write_text(json.dumps(to_repo(rows), indent=1, default=str), encoding="utf-8")
        # the task first: the pages read it (bb_studio.release_of decides which release's budget
        # judges a device, through tasks/*/task.json)
        write_task(board, release, exp)
        pages(board, release, exp, rows, out)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
