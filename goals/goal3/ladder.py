"""Goal 3's noise ladder: how much logical error each factor of the paper's error model adds, case by case.

    python goals/goal3/ladder.py run   --code surface3 [--points c2lr5x5 ...] [--gate-set ms] [--workers 2]
    python goals/goal3/ladder.py speed --code surface3 [--points ...] [--speeds 1 2 4 8 16]
    python goals/goal3/ladder.py list  --code surface3

`run` takes each case (by default every family's fastest point of the final run, `results/final/`) and
writes its ladder (`qccd.qec.noise_ladder`): the logical circuit under the uniform model of a resource
estimate (p = 1e-3 and 1e-4 everywhere, and the Helios two-qubit gate's p everywhere), under the table's
own probability per operation, then the case's compiled program on its machine under the full model,
qccd-noise@9 exactly (qccd-noise@6 until 2026-12-17) -- the campaign's circuit, whose SHA-256 is checked
against `results/final/` --
and under the full model less one factor at a time (leave one out), then compiled again (with transport that
leaves no heat, with no heat, and at each other shuttling speed, `noise_ladder.speeds()`, in the speed study's
folders `work_ladder/speed<v>/`).  Each step is
sampled with the release's decoder and seed, up to `--max-errors` failing shots or `--max-shots`.  One
row per (case, step) lands in `results/ladder/<code>.jsonl`.

`speed` is the shuttling speed's study: each case compiled again at each speed, the paper's table kept
(each rail its real length over the speed, its heat the background's over its time), and sampled under
the full model and under the full model with free, cold transport.  Rows land in
`results/ladder/speed/<code>.jsonl`.  The program changes with the speed (the cooling pass reads the
heat), so these are new compiles, unlike the ladder's runs.

The compile folders are `work_ladder/<code>/<point>/<gate_set>/` (the ladder's circuits in `ladder/`),
and `work_ladder/speed<v>/...` for the speed study.  Under a noise model that leaks (qccd-noise@9) a step
writes two circuits, `<step>.stim` (the decoder's prior) and `<step>.clifft` (what Clifft samples, its row's
`clifft_sha256`), with `<step>.leak.json`, what a kit's run.py needs to sample it (`leakage.kit_record`).
Nothing here is a published number: the published model is qccd-noise@9 and its campaign.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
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

OUT = HERE / "results" / "ladder"
WORK = HERE / "work_ladder"
SPEEDS = (1.0, 2.0, 4.0, 8.0, 16.0)


def final_rows(code: str, gate_set: str, final: Path | None = None) -> list[dict]:
    """The code's prepared final rows in one gate set, the last line of a point winning (as the campaign
    and the pages take them): a point compiled again another way, e.g. by the dedicated Helios scheduler,
    is the case its last row says.  `final`: the folder of the rows; the final run's (results/final) unless
    named.  A revision's cases (the campaign's compiled again, `campaign.py build --of`) are rows of their own,
    taken with `--final` and their ladder written with `--rows`."""
    f = Path(final or HERE / "results" / "final") / f"{code}.jsonl"
    seen: dict = {}
    for ln in f.read_text(encoding="utf-8").splitlines() if f.is_file() else []:
        if ln.strip():
            r = json.loads(ln)
            seen[(r["family"], r["point"], r.get("gate_set") or "ms")] = r
    return [r for r in seen.values() if r.get("status") == "prepared" and (r.get("gate_set") or "ms") == gate_set]


def cases(code: str, gate_set: str, points: list[str], pick: str, final: Path | None = None) -> list[dict]:
    """The final run's rows to take: the points named, or every family's fastest (`pick` fastest), or all."""
    rows = final_rows(code, gate_set, final)
    if points:
        out = [r for r in rows if r["point"] in points]
        missing = sorted(set(points) - {r["point"] for r in out})
        if missing:
            raise SystemExit(f"{code}: no prepared {gate_set} row for {missing}")
        return out
    if pick == "all":
        return rows
    best: dict[str, dict] = {}
    for r in rows:
        if r["family"] not in best or r["T_round_ms"] < best[r["family"]]["T_round_ms"]:
            best[r["family"]] = r
    return list(best.values())


#: what a final row says about HOW its point was compiled (sweep.py's point flags): every compile of the
#: case is that way, the recompiled counterfactuals and the other speeds included
COMPILED_BY = ("scheduler", "transport_scale")


def point_of(row: dict) -> dict:
    """The sweep's point for a final-run row (families.points_for), at its speed and gate set, compiled
    the way the row says (`COMPILED_BY`: a Helios row of the dedicated scheduler says `scheduler`)."""
    from families import points_for
    meta = json.loads((HERE / "codes" / f"{row['code']}_z" / "meta.json").read_text(encoding="utf-8"))
    for p in points_for(row["family"], meta):
        if p["name"] == row["point"]:
            return {**p, "speed_m_s": row.get("speed_m_s", 4.0), "gate_set": row.get("gate_set") or "ms",
                    **{k: row[k] for k in COMPILED_BY if row.get(k) is not None}}
    raise KeyError(f"{row['code']}: no point {row['point']} in family {row['family']}")


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


#: the files of a compile folder the ladder reads (`campaign.work_folder` finds one by its circuit)
COMPILE_FILES = ("circuit.qasm", "circuit.stim", "compile.json", "device.arch.json", "device.expanded.json",
                 "prog.cooled.tsir.json", "prog.qcert.json", "prog.tsir.json")


def _full_noise() -> str:
    """The published model the ladder takes apart (`noise_ladder.FULL_NOISE`, qccd-noise@9): its compiles, its
    release and its campaign are that model's."""
    from qccd.qec.noise_ladder import FULL_NOISE
    return FULL_NOISE


def _compiled(code: str, point: dict, work_root: Path, want_sha: str | None,
              roots: tuple = ()) -> tuple[Path, dict]:
    """The case's compile folder, compiled by the sweep if it is not there yet, and its grade row.  With
    `want_sha`, the circuit must be the campaign's: the ladder takes apart the program that was sampled.
    With `roots` (other work trees, e.g. the final run's `work_final/`), a folder there whose circuit is
    `want_sha` is copied in instead of compiling the case again."""
    import shutil
    import sweep
    work = work_root / code / point["name"] / point["gate_set"]
    meta = work / "grade.json"
    if want_sha and roots and not ((work / "circuit.stim").exists() and meta.exists()):
        from campaign import work_folder
        src = work_folder({"code": code, "point": point["name"], "gate_set": point["gate_set"],
                           "stim": {"sha256": want_sha}}, [Path(r) for r in roots])
        if src is not None:
            work.mkdir(parents=True, exist_ok=True)
            for name in COMPILE_FILES:
                if (src / name).is_file():
                    shutil.copy2(src / name, work / name)
            meta.write_text(json.dumps({"status": "prepared", "copied_from": str(src)}, indent=1), encoding="utf-8")
    from families import rule_set
    if meta.exists():
        # a program refused by a rule set this point is no longer judged by is judged again
        old = json.loads(meta.read_text(encoding="utf-8"))
        if old.get("status") == "rules_failed" and old.get("rule_set") != rule_set(point):
            meta.unlink()
        # a folder compiled another way than the point asks (the campaign's router where the row now says
        # the scheduler, or the reverse) is another program: compiled again.  A folder copied in by its
        # circuit carries no such word and is held to the circuit below.
        elif "copied_from" not in old and any(old.get(k) != point.get(k) for k in COMPILED_BY):
            meta.unlink()
    if not (work / "circuit.stim").exists() or not meta.exists():
        row = sweep.grade(code, point, str(work_root), prepare=True, noise=_full_noise())
        meta.parent.mkdir(parents=True, exist_ok=True)
        meta.write_text(json.dumps(row, indent=1, default=str), encoding="utf-8")
    row = json.loads(meta.read_text(encoding="utf-8"))
    if row.get("status") != "prepared":
        raise RuntimeError(f"{code}/{point['name']}: {row.get('status')}: {row.get('why')}")
    got = _sha((work / "circuit.stim").read_text(encoding="utf-8"))
    if want_sha and got != want_sha:
        raise RuntimeError(f"{code}/{point['name']}: the compile gives circuit {got[:12]}, the campaign sampled "
                           f"{want_sha[:12]}: the program is not the campaign's")
    return work, row


def _emit(work: Path, exp, on, physics: dict | None = None) -> tuple[str, dict]:
    """A program step's circuit and what it reports: the time, the coolings, the heat the gates meet, and
    the first-order budget per channel.  `physics` is the document the machine was priced by (default
    today's, `sweep.physics()`): `noise_ladder.machine_variant` reads its composition.  When the model leaks,
    `info["_clifft"]` holds (Clifft's circuit, its kit record) and `info["clifft"]` its SHA-256 and size."""
    import sweep
    from qccd.qec import noise_ladder as L
    from qccd.qec.extract import extract
    from qccd.qec.reproduce import clifft_text
    doc = json.loads((work / "device.arch.json").read_text(encoding="utf-8"))
    cert = json.loads((work / "prog.qcert.json").read_text(encoding="utf-8"))
    ex = extract(str(work / "prog.cooled.tsir.json"), L.machine_variant(doc, on, physics or sweep.physics()), exp,
                 noise=L.noise_model(on), cert=cert)
    st = ex.stats
    info = {"t_us": st.get("t_us"), "n_cool": st.get("n_cool"), "nbar_mean_at_ms": st.get("nbar_mean_at_ms"),
            "nbar_max": st.get("nbar_max"), "budget": {k: round(float(v), 8) for k, v in ex.budget.items()}}
    leak = clifft_text(ex)
    if leak is not None:
        from qccd.qec.leakage import kit_record
        info["clifft"] = {"sha256": _sha(leak), "bytes": len(leak.encode("utf-8"))}
        info["_clifft"] = (leak, kit_record(ex.leakage))
    # the stim text is the decoder's prior, every leak folded (`reproduce.noisy_stim`; as written when nothing leaks)
    from qccd.qec.leakage import fold
    return fold(ex.lines) + "\n", info


def prepare_case(code: str, row: dict, work_root: str, roots: tuple = (), recompile: bool = True,
                 only: tuple = ()) -> list[dict]:
    """Phase 1, one process a case: compile (or find) the case and write every step's circuit to
    `ladder/<step>.stim`.  Returns one stub row a step, to be sampled.  With `only` (step keys), just those
    steps: the others' circuits are not written again."""
    import stim
    import sweep
    from qccd.qec import noise_ladder as L
    from qccd.qec import noiseless_check
    from qccd.qec.experiments import MemoryExperiment
    point = point_of(row)
    work, grade = _compiled(code, point, Path(work_root), (row.get("stim") or {}).get("sha256"), roots)
    rel = sweep.release(code, _full_noise())
    qasm, det = rel.circuit_text(), rel.detectors()
    phys = rel.physics()
    exp = MemoryExperiment.from_spec(det, qasm)
    rounds = sweep.rounds_run(exp)
    lad = work / "ladder"
    lad.mkdir(exist_ok=True)
    base = {"code": code, "point": row["point"], "family": row["family"], "gate_set": point["gate_set"],
            "release": rel.id, "rounds": rounds, "T_round_ms_final": row.get("T_round_ms"),
            "campaign_stim_sha256": (row.get("stim") or {}).get("sha256")}
    out = []
    full_sha = full_clifft = None
    for s in L.steps() + L.leave_one_out() + L.recompiles() + L.speeds():
        if only and s.key not in only:
            continue
        if s.track == "uniform":
            text, info = L.uniform_circuit(qasm, det, s.p), {"p": dict(s.p)}
        elif s.kind in ("recompile", "speed") and not recompile:
            continue
        elif s.kind == "speed":
            # compiled again with its rails at another speed, in the speed study's folders (`speed_case`)
            p2 = {**point, "speed_m_s": float(s.speed_m_s), "pricing": "paper"}
            try:
                w2, g2 = _compiled(code, p2, Path(work_root) / f"speed{s.speed_m_s:g}", None)
            except RuntimeError as exc:
                out.append({**base, "step": s.key, "label": s.label, "track": s.track, "kind": s.kind,
                            "speed_m_s": s.speed_m_s, "status": "compile_failed", "why": str(exc)[:400]})
                continue
            text, info = _emit(w2, exp, s.on, phys)
            info["cools"] = g2.get("cools")
            info["speed_m_s"] = s.speed_m_s
            if info.get("t_us") is not None:
                info["T_round_ms"] = info["t_us"] / 1000.0 / rounds
        elif s.kind == "recompile":
            # compiled again on the machine with `off` switched off: the cooling pass sees it too
            p2 = {**point, "pricing": "paper", "ladder_off": list(s.off)}
            try:
                w2, g2 = _compiled(code, p2, Path(work_root) / f"re_{s.key}", None)
            except RuntimeError as exc:
                out.append({**base, "step": s.key, "label": s.label, "track": s.track, "kind": s.kind, "off": list(s.off),
                            "status": "compile_failed", "why": str(exc)[:400]})
                continue
            text, info = _emit(w2, exp, s.on, phys)
            info["cools"] = g2.get("cools")
            info["rule_set"] = g2.get("rule_set")
        else:
            text, info = _emit(work, exp, s.on, phys)
            if info.get("t_us") is not None:
                info["T_round_ms"] = info["t_us"] / 1000.0 / rounds
        chk = noiseless_check(stim.Circuit(text))
        if not chk.ok:
            raise RuntimeError(f"{code}/{row['point']} step {s.key}: not the experiment: {chk.to_json()}")
        sha = _sha(text)
        if s.kind == "full":
            full_sha = sha
        f = lad / f"{s.key.replace('+', 'p').replace('-', 'm')}.stim"
        f.write_text(text, encoding="utf-8")
        leak = info.pop("_clifft", None)
        if leak is not None:
            # the model leaks: what Clifft samples, and what a kit's run.py needs to sample it
            f.with_suffix(".clifft").write_text(leak[0], encoding="utf-8")
            f.with_suffix(".leak.json").write_text(json.dumps(leak[1], indent=1) + "\n", encoding="utf-8")
        else:
            f.with_suffix(".clifft").unlink(missing_ok=True)
            f.with_suffix(".leak.json").unlink(missing_ok=True)
        if s.kind == "full":
            full_clifft = (info.get("clifft") or {}).get("sha256")
        out.append({**base, "step": s.key, "label": s.label, "track": s.track, "kind": s.kind,
                    "reference": s.reference, "on": list(s.on), "off": list(s.off), "stim_sha256": sha,
                    "stim_file": str(f), **({"clifft_sha256": info["clifft"]["sha256"]} if info.get("clifft") else {}),
                    **info})
    if base["campaign_stim_sha256"] and (not only or "full" in only) and full_sha != base["campaign_stim_sha256"]:
        raise RuntimeError(f"{code}/{row['point']}: the ladder's full step is not the campaign's circuit")
    want_clifft = (row.get("clifft") or {}).get("sha256")
    if want_clifft and (not only or "full" in only) and full_clifft != want_clifft:
        raise RuntimeError(f"{code}/{row['point']}: the ladder's full step is not the campaign's circuit.clifft")
    return out


def _leakage_of(stub: dict):
    """The step's Clifft circuit (`qccd.qec.leakage.LeakageCircuit`) when its model leaks, else None: the
    shots are then Clifft's, decoded against circuit.stim's prior."""
    if not stub.get("clifft_sha256"):
        return None
    from qccd.qec.leakage import LeakageCircuit
    f = Path(stub["stim_file"])
    text = f.with_suffix(".clifft").read_text(encoding="utf-8")
    if _sha(text) != stub["clifft_sha256"]:
        raise RuntimeError(f"{f.with_suffix('.clifft')} is not the step's circuit.clifft")
    rec = json.loads(f.with_suffix(".leak.json").read_text(encoding="utf-8"))
    return LeakageCircuit(text=text.rstrip("\n"), transitions={k: tuple(tuple(r) for r in m)
                                                               for k, m in rec["transitions"].items()})


def circuit_key(r: dict) -> str:
    """What one sampled circuit is: its stim text, and under a leaking model its Clifft text as well (two
    steps can share the decoder's prior and differ in what is sampled)."""
    return r["stim_sha256"] + (f"+{r['clifft_sha256']}" if r.get("clifft_sha256") else "")


def sample(stub: dict, budget: dict) -> dict:
    """Phase 2: one step sampled.  A step with no failing shot reports its 95% upper bound (`ler.hi`)."""
    import stim
    from qccd.qec.decode import estimate_ler
    t0 = time.time()
    try:
        c = stim.Circuit(Path(stub["stim_file"]).read_text(encoding="utf-8"))
        est = estimate_ler(c, decoder=budget.get("decoder", "auto"), max_shots=int(budget["max_shots"]),
                           max_errors=int(budget["max_errors"]), batch=int(budget.get("batch", 10_000)),
                           seed=budget.get("seed"), rounds=int(stub["rounds"]),
                           time_limit_s=budget.get("time_limit_s"), leakage=_leakage_of(stub), threads=1)
        ler = est.to_json()
        row = {**stub, "status": "ok", "ler": ler}
    except Exception as exc:  # noqa: BLE001 -- one step's failure is a row
        row = {**stub, "status": "error", "why": f"{type(exc).__name__}: {exc}"[:400],
               "trace": traceback.format_exc()[-1200:].replace(str(ROOT), ".")}
    row.pop("stim_file", None)
    row["ladder_budget"] = budget
    row["seconds"] = round(time.time() - t0, 1)
    return row


def _done(path: Path, key) -> set:
    if not path.exists():
        return set()
    out = set()
    for ln in path.read_text(encoding="utf-8").splitlines():
        if ln.strip():
            r = json.loads(ln)
            if r.get("status") == "ok":
                out.add(key(r))
    return out


def _budget(code: str, a) -> dict:
    import sweep
    rel = sweep.release(code, _full_noise())
    b = dict(rel.manifest["qec"].get("ler") or {})
    b["max_shots"] = a.max_shots or b.get("max_shots", 2_000_000)
    b["max_errors"] = a.max_errors or b.get("max_errors", 200)
    if a.time_limit:
        b["time_limit_s"] = a.time_limit
    return b


def ordered_cases(code: str, gate_set: str, points: list[str], pick: str, final: Path | None = None) -> list[dict]:
    """The cases to take, each family's fastest first (so the leaderboard's top fills first), then by time."""
    rows = cases(code, gate_set, points, pick, final)
    best = {r["point"] for r in cases(code, gate_set, [], "fastest", final)}
    return sorted(rows, key=lambda r: (r["point"] not in best, r["T_round_ms"], r["point"]))


def cmd_run(a) -> int:
    """Prepare each case (its circuits) and sample as they come: one process pool prepares, another
    samples.  A circuit already sampled -- in this file, or earlier in the run (the uniform steps are one
    circuit for every case; some steps coincide on a program) -- is sampled once, and every row of it
    carries that estimate.  With --prepare-only nothing is sampled: each step's circuit is written as a
    `prepared` row (its SHA-256 and timing, no rate), enough for ladder_campaign.py to make its kits; a
    later run without it samples those rows."""
    out = Path(a.rows or OUT) / f"{a.code}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    key = lambda r: (r["point"], r["gate_set"], r["step"])            # noqa: E731
    have: dict[str, dict] = {}                                          # stim_sha256 -> a sampled row
    done = set()
    if out.exists():
        for ln in out.read_text(encoding="utf-8").splitlines():
            if ln.strip():
                r = json.loads(ln)
                if r.get("status") == "ok":
                    done.add(key(r))
                    have.setdefault(circuit_key(r), r)
                elif r.get("status") == "compile_failed" or (r.get("status") == "prepared" and a.prepare_only):
                    done.add(key(r))
    budget = _budget(a.code, a)
    rows = [r for gs in a.gate_set for r in ordered_cases(a.code, gs, a.points, a.pick, a.final)]
    print(f"{a.code}: {len(rows)} case(s) in {', '.join(a.gate_set)}; {len(done)} row(s) already done", flush=True)
    one_each = {"max_tasks_per_child": 1} if sys.version_info >= (3, 11) else {}
    waiting: dict[str, list[dict]] = {}                                 # sha -> stubs waiting for its sample

    def write(r):
        with out.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(r, default=str) + "\n")

    def copy_of(stub, got):
        r = {**stub, "status": got["status"], "ler": got.get("ler"), "ladder_budget": got.get("ladder_budget"),
             "seconds": 0.0, "sampled_as": [got["point"], got["gate_set"], got["step"]]}
        r.pop("stim_file", None)
        return r

    with ProcessPoolExecutor(max_workers=a.prepare_workers, **one_each) as prep, \
            ProcessPoolExecutor(max_workers=a.workers) as samp:
        pf = {prep.submit(prepare_case, a.code, r, str(a.work), tuple(a.roots), not a.no_recompile, tuple(a.steps)):
              (r["point"], r.get("gate_set") or "ms") for r in rows}
        sf = {}
        pending = set(pf)
        while pending or sf:
            ready = [f for f in list(pf) if f.done()] + [f for f in list(sf) if f.done()]
            if not ready:
                time.sleep(0.5)
                continue
            for f in ready:
                if f in pf:
                    who = pf.pop(f)
                    pending.discard(f)
                    try:
                        got = f.result()
                    except Exception as exc:  # noqa: BLE001
                        print(f"  {who}: {type(exc).__name__}: {str(exc)[:300]}", flush=True)
                        continue
                    n_new = 0
                    for s in got:
                        if key(s) in done:
                            continue
                        if s.get("status") == "compile_failed":
                            write(s)
                            done.add(key(s))
                            continue
                        sha = circuit_key(s)
                        if sha in have:
                            write(copy_of(s, have[sha]))
                            done.add(key(s))
                        elif a.prepare_only:
                            r = {**s, "status": "prepared"}
                            r.pop("stim_file", None)
                            write(r)
                            done.add(key(s))
                        elif sha in waiting:
                            waiting[sha].append(s)
                        else:
                            waiting[sha] = []
                            sf[samp.submit(sample, s, budget)] = sha
                            n_new += 1
                    print(f"  {who[0]} {who[1]}: {len(got)} steps" + (" prepared" if a.prepare_only else
                          f", {n_new} new circuit(s) to sample"), flush=True)
                else:
                    sha = sf.pop(f)
                    r = f.result()
                    write(r)
                    done.add(key(r))
                    if r.get("status") == "ok":
                        have[sha] = r
                    for s in waiting.pop(sha, []):
                        write(copy_of(s, r))
                        done.add(key(s))
                    ler = r.get("ler") or {}
                    print(f"  {r['point']:16s} {r['gate_set']:3s} {r['step']:18s} {r['status']:5s} "
                          f"ler/round={ler.get('per_round') or 0:.3e} ({ler.get('errors')}/{ler.get('shots')}) "
                          f"{r.get('why', '')[:100]} ({r['seconds']} s)", flush=True)
    return 0


def speed_case(code: str, row: dict, v: float, work_root: str) -> list[dict]:
    """The case compiled at speed `v` on the paper's table, and its full and transport-free circuits."""
    import stim
    import sweep
    from qccd.qec import noise_ladder as L
    from qccd.qec import noiseless_check
    from qccd.qec.experiments import MemoryExperiment
    point = {**point_of(row), "speed_m_s": float(v), "pricing": "paper"}
    base = {"code": code, "point": row["point"], "family": row["family"], "gate_set": point["gate_set"],
            "speed_m_s": float(v)}
    root = Path(work_root) / f"speed{v:g}"
    try:
        work, grade = _compiled(code, point, root, row["stim"]["sha256"] if abs(v - 4.0) < 1e-9 else None)
    except RuntimeError as exc:
        return [{**base, "step": "full", "status": "compile_failed", "why": str(exc)[:400]}]
    rel = sweep.release(code, _full_noise())
    exp = MemoryExperiment.from_spec(rel.detectors(), rel.circuit_text())
    rounds = sweep.rounds_run(exp)
    base.update(release=rel.id, rounds=rounds, T_round_ms=grade.get("T_round_ms"), cools=grade.get("cools"),
                transport_steps=grade.get("transport_steps"))
    out = []
    every = [f.key for f in L.FACTORS]
    for key_, on in (("full", every), ("-transport", [k for k in every if k not in L.TRANSPORT])):
        text, info = _emit(work, exp, on)
        if not noiseless_check(stim.Circuit(text)).ok:
            raise RuntimeError(f"{code}/{row['point']} at {v:g} m/s, {key_}: not the experiment")
        f = work / "ladder" / f"speed_{key_.replace('-', 'm')}.stim"
        f.parent.mkdir(exist_ok=True)
        f.write_text(text, encoding="utf-8")
        out.append({**base, "step": key_, "on": on, "stim_sha256": _sha(text), "stim_file": str(f), **info})
    return out


def cmd_speed(a) -> int:
    rows = [r for gs in a.gate_set for r in cases(a.code, gs, a.points, a.pick, a.final)]
    out = OUT / "speed" / f"{a.code}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    key = lambda r: (r["point"], r["gate_set"], float(r["speed_m_s"]), r["step"])   # noqa: E731
    done = _done(out, key)
    budget = _budget(a.code, a)
    one_each = {"max_tasks_per_child": 1} if sys.version_info >= (3, 11) else {}
    stubs: list[dict] = []
    with ProcessPoolExecutor(max_workers=a.workers, **one_each) as ex:
        futs = {ex.submit(speed_case, a.code, r, v, str(a.work)): (r["point"], v) for r in rows for v in a.speeds}
        for f in as_completed(futs):
            try:
                got = f.result()
            except Exception as exc:  # noqa: BLE001
                print(f"  {futs[f]}: {type(exc).__name__}: {exc}", flush=True)
                continue
            for s in got:
                if s.get("status") == "compile_failed":
                    with out.open("a", encoding="utf-8") as fh:
                        fh.write(json.dumps(s) + "\n")
                    print(f"  {s['point']} at {s['speed_m_s']:g} m/s: {s['why'][:160]}", flush=True)
                else:
                    stubs.append(s)
    todo = [s for s in stubs if key(s) not in done]
    print(f"{len(todo)} circuit(s) to sample", flush=True)
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        for f in as_completed([ex.submit(sample, s, budget) for s in todo]):
            r = f.result()
            with out.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(r, default=str) + "\n")
            ler = r.get("ler") or {}
            print(f"  {r['point']:16s} {r['speed_m_s']:5g} m/s {r['step']:11s} T/round={r.get('T_round_ms')} "
                  f"ler/round={ler.get('per_round', 0):.3e} {r.get('why', '')[:100]}", flush=True)
    return 0


def _stim_of(work_root: Path, r: dict) -> Path | None:
    """The step's circuit as `prepare_case` wrote it, found by its SHA-256 (None when it is gone)."""
    name = r["step"].replace("+", "p").replace("-", "m") + ".stim"
    for f in sorted(Path(work_root, r["code"]).glob(f"*/{r.get('gate_set') or 'ms'}/ladder/{name}")):
        if _sha(f.read_text(encoding="utf-8")) == r["stim_sha256"]:
            return f
    return None


def shard(stim_file: str, rounds: int, shots: int, seed: int, decoder: str) -> dict:
    """One more sample of a circuit: `shots` shots with its own seed, no stop on the error count."""
    import stim
    from qccd.qec.decode import estimate_ler
    c = stim.Circuit(Path(stim_file).read_text(encoding="utf-8"))
    est = estimate_ler(c, decoder=decoder, max_shots=shots, max_errors=shots + 1, seed=seed, rounds=rounds)
    return est.to_json()


def pooled(shards: list[dict], rounds: int) -> dict:
    """Shards of one circuit (distinct seeds) as one estimate: the counts add, the intervals are the pool's."""
    from qccd.qec.decode import per_round, wilson
    shots = sum(int(s["shots"]) for s in shards)
    errors = sum(int(s["errors"]) for s in shards)
    rate = errors / shots
    lo, hi = wilson(errors, shots)
    first = shards[0]
    return {**first, "ler": rate, "lo": lo, "hi": hi, "shots": shots, "errors": errors,
            "per_round": per_round(rate, rounds), "per_round_lo": per_round(lo, rounds),
            "per_round_hi": per_round(hi, rounds), "seed": None,
            "seconds": round(sum(float(s.get("seconds") or 0) for s in shards), 1),
            "decode_seconds": round(sum(float(s.get("decode_seconds") or 0) for s in shards), 1),
            "unsolved": sum(int(s.get("unsolved") or 0) for s in shards),
            "stopped": "pooled", "shards": [{k: s.get(k) for k in _SHARD} for s in shards]}


#: what a pooled estimate keeps of each shard
_SHARD = ("seed", "shots", "errors", "seconds", "decode_seconds", "unsolved", "stopped")


def cmd_topup(a) -> int:
    """More shots for the circuits still short of `--max-errors` failing shots, each DISTINCT circuit
    once (a uniform step is one circuit for every family), in shards of the first sample's size with
    the seeds base + 1, base + 2, ..., up to `--max-shards` shards in all.  Every row of the circuit
    then carries the pooled estimate and its shards."""
    out = OUT / f"{a.code}.jsonl"
    rows = [json.loads(ln) for ln in out.read_text(encoding="utf-8").splitlines() if ln.strip()]
    target = a.max_errors or 1000
    by_sha: dict[str, list[dict]] = {}
    for r in rows:
        if r.get("status") == "ok" and r.get("ler"):
            by_sha.setdefault(r["stim_sha256"], []).append(r)
    jobs = []
    for sha, rs in by_sha.items():
        r = rs[0]
        ler = r["ler"]
        shards = ler.get("shards") or [{"seed": ler["seed"], "shots": ler["shots"], "errors": ler["errors"]}]
        if ler["errors"] >= target:
            continue
        size = int(shards[0]["shots"])
        need = math.ceil(max(0, target - ler["errors"]) * ler["shots"] / max(ler["errors"], 1) / size)
        n = min(need, a.max_shards - len(shards))
        f = _stim_of(a.work, r)
        if n <= 0 or f is None:
            print(f"  {r['family']} {r['step']}: {'no circuit file' if f is None else 'at the shard limit'}", flush=True)
            continue
        base, used = int(shards[0]["seed"]), {int(s["seed"]) for s in shards}
        seeds = [base + k for k in range(1, 10 * a.max_shards) if base + k not in used][:n]
        print(f"  {sha[:10]} {r['step']:16s} ({len(rs)} row(s)) {ler['errors']}/{ler['shots']}: {n} shard(s) "
              f"of {size}", flush=True)
        jobs += [(sha, str(f), int(r["rounds"]), size, s, (ler.get("decoder") or "auto")) for s in seeds]
    print(f"{len(jobs)} shard(s) to sample", flush=True)
    got: dict[str, list[dict]] = {}
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        futs = {ex.submit(shard, *j[1:]): j[0] for j in jobs}
        for f in as_completed(futs):
            s = f.result()
            got.setdefault(futs[f], []).append(s)
            print(f"  {futs[f][:10]} seed {s['seed']}: {s['errors']}/{s['shots']} ({s['seconds']:.0f} s)", flush=True)
    for sha, new in got.items():
        rs = by_sha[sha]
        first = rs[0]["ler"]
        earlier = [{**first, **s} for s in first["shards"]] if first.get("shards") else [first]
        est = pooled(earlier + sorted(new, key=lambda s: s["seed"]), int(rs[0]["rounds"]))
        for r in rs:
            r["ler"] = est
            r["status"] = "ok"
    out.write_text("".join(json.dumps(r, default=str) + "\n" for r in rows), encoding="utf-8")
    for sha in got:
        r = by_sha[sha][0]
        print(f"  {r['step']:16s} now {r['ler']['errors']}/{r['ler']['shots']} "
              f"ler/round={r['ler']['per_round']:.3e}", flush=True)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("topup", help="more shots for the circuits short of --max-errors failing shots")
    p.add_argument("--code", required=True)
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--work", type=Path, default=WORK)
    p.add_argument("--max-errors", type=int, default=1000)
    p.add_argument("--max-shards", type=int, default=30, help="shards a circuit may have in all, the first included")
    for name in ("run", "speed", "list"):
        p = sub.add_parser(name)
        p.add_argument("--code", required=True)
        p.add_argument("--points", nargs="*", default=[])
        p.add_argument("--pick", choices=("fastest", "all"), default="fastest")
        p.add_argument("--gate-set", choices=("ms", "rzz"), nargs="+", default=["ms"])
        p.add_argument("--roots", type=Path, nargs="*", default=[],
                       help="work trees holding the final run's compiles (<code>/<point>/<gate set>/), copied in by circuit")
        p.add_argument("--prepare-workers", type=int, default=2)
        p.add_argument("--prepare-only", action="store_true",
                       help="run: compile every step and record its circuit, sample nothing (the campaign samples)")
        p.add_argument("--no-recompile", action="store_true", help="leave out the steps compiled again")
        p.add_argument("--steps", nargs="*", default=[],
                       help="run: only these steps (keys, e.g. speed_1 speed_2 speed_8 speed_16)")
        p.add_argument("--workers", type=int, default=2)
        p.add_argument("--work", type=Path, default=WORK)
        p.add_argument("--final", type=Path, default=None,
                       help="the folder of the rows of the cases to take apart (default: the final run's, "
                            "results/final); a revision's cases are in results/revised/<revision>")
        p.add_argument("--rows", type=Path, default=None,
                       help="run: the folder the ladder's rows go to (default: results/ladder); a revision's are "
                            "in results/ladder/revised/<revision>")
        p.add_argument("--max-shots", type=int, default=None)
        p.add_argument("--max-errors", type=int, default=None)
        p.add_argument("--time-limit", type=float, default=None, help="seconds a step may sample")
        if name == "speed":
            p.add_argument("--speeds", type=float, nargs="+", default=list(SPEEDS))
    a = ap.parse_args(argv)
    if a.cmd == "list":
        for r in [r for gs in a.gate_set for r in cases(a.code, gs, a.points, a.pick, a.final)]:
            print(f"{r['family']:9s} {r['point']:18s} T/round={r['T_round_ms']:.2f} ms")
        return 0
    if a.cmd == "topup":
        return cmd_topup(a)
    return cmd_run(a) if a.cmd == "run" else cmd_speed(a)


if __name__ == "__main__":
    raise SystemExit(main())
