"""Goal 3's noise ladder: how much logical error each factor of the paper's error model adds, case by case.

    python goals/goal3/ladder.py run   --code surface3 [--points c2lr5x5 ...] [--gate-set ms] [--workers 2]
    python goals/goal3/ladder.py speed --code surface3 [--points ...] [--speeds 1 2 4 8 16]
    python goals/goal3/ladder.py sets  --code surface3 [--points ...] [--gate-set ms rzz] [--workers 8]
    python goals/goal3/ladder.py list  --code surface3

`run` takes each case (by default every family's fastest point of the final run, `results/final/`) and
writes its ladder (`qccd.qec.noise_ladder`): the logical circuit under the uniform model of a resource
estimate (p = 1e-3 and 1e-4 everywhere, and the Helios two-qubit gate's p everywhere), under the table's
own probability per operation, then the case's compiled program on its machine with the paper's factors
switched on one at a time, ending at qccd-noise@6 exactly -- the campaign's circuit, whose SHA-256 is
checked against `results/final/` -- and the full model less each factor (leave one out).  Each step is
sampled with the release's decoder and seed, up to `--max-errors` failing shots or `--max-shots`.  One
row per (case, step) lands in `results/ladder/<code>.jsonl`.

`speed` is the shuttling speed's study: each case compiled again at each speed, the paper's table kept
(each rail its real length over the speed, its heat the background's over its time), and sampled under
the full model and under the full model with free, cold transport.  Rows land in
`results/ladder/speed/<code>.jsonl`.  The program changes with the speed (the cooling pass reads the
heat), so these are new compiles, unlike the ladder's steps.

`sets` is every set of factors, not only the ladder's: a case's program under each of the 4,096 sets
(`qccd.qec.noise_ladder.all_sets`: gates and SPAM on, each of the other twelve factors on or off), each
set its own circuit and its own sampled run, to the precision standard's count of logical errors.  A
set's rate cannot be had from other sets' rates, so none is derived: sets whose circuits are the same
text (a time nothing is charged for, a heat the compiler cooled away) share one run, and that is the
only sharing.  One line per (case, gate set) lands in `results/ladder/sets/<code>.jsonl`: every distinct
circuit with its SHA-256, its failing shots and its shots, and for each set the circuit it came to.
A case's sets are written and sampled on every worker at once, a case at a time.

The compile folders are `work_ladder/<code>/<point>/<gate_set>/` (the ladder's circuits in `ladder/`),
and `work_ladder/speed<v>/...` for the speed study.  Nothing here is a published number: the published
model is qccd-noise@6 and its campaign.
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


def final_rows(code: str, gate_set: str) -> list[dict]:
    f = HERE / "results" / "final" / f"{code}.jsonl"
    rows = [json.loads(ln) for ln in f.read_text(encoding="utf-8").splitlines() if ln.strip()]
    return [r for r in rows if r.get("status") == "prepared" and (r.get("gate_set") or "ms") == gate_set]


def cases(code: str, gate_set: str, points: list[str], pick: str) -> list[dict]:
    """The final run's rows to take: the points named, or every family's fastest (`pick` fastest), or all."""
    rows = final_rows(code, gate_set)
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


def point_of(row: dict) -> dict:
    """The sweep's point for a final-run row (families.points_for), at its speed and gate set."""
    from families import points_for
    meta = json.loads((HERE / "codes" / f"{row['code']}_z" / "meta.json").read_text(encoding="utf-8"))
    for p in points_for(row["family"], meta):
        if p["name"] == row["point"]:
            return {**p, "speed_m_s": row.get("speed_m_s", 4.0), "gate_set": row.get("gate_set") or "ms"}
    raise KeyError(f"{row['code']}: no point {row['point']} in family {row['family']}")


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


#: the files of a compile folder the ladder reads (`campaign.work_folder` finds one by its circuit)
COMPILE_FILES = ("circuit.qasm", "circuit.stim", "compile.json", "device.arch.json", "device.expanded.json",
                 "prog.cooled.tsir.json", "prog.qcert.json", "prog.tsir.json")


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
    if not (work / "circuit.stim").exists() or not meta.exists():
        row = sweep.grade(code, point, str(work_root), prepare=True)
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


def _emit(work: Path, exp, on, keep: dict | None = None) -> tuple[str, dict]:
    """A program step's circuit and what it reports: the time, the coolings, the heat the gates meet, and
    the first-order budget per channel.

    `keep` (a dict the caller holds for ONE case) makes many sets of one program cheap: the program, the
    machine and the certificate are read once, and the replay of the program on a machine variant is kept
    for the next set that has the same machine factors on, since the noise factors do not change it."""
    from qccd.qec import noise_ladder as L
    from qccd.qec.extract import extract, load_program
    keep = {} if keep is None else keep
    if keep.get("work") != str(work):
        keep.clear()
        keep.update(work=str(work), doc=json.loads((work / "device.arch.json").read_text(encoding="utf-8")),
                    cert=json.loads((work / "prog.qcert.json").read_text(encoding="utf-8")),
                    prog=load_program(str(work / "prog.cooled.tsir.json")))
    on = tuple(on)
    machine = tuple(f.key for f in L.FACTORS if f.kind == "machine" and f.key in on)
    ex = extract(keep["prog"], L.machine_variant(keep["doc"], on), exp, noise=L.noise_model(on), cert=keep["cert"],
                 replay=keep.get("replay") if keep.get("machine") == machine else None)
    keep["machine"], keep["replay"] = machine, ex.replay
    st = ex.stats
    info = {"t_us": st.get("t_us"), "n_cool": st.get("n_cool"), "nbar_mean_at_ms": st.get("nbar_mean_at_ms"),
            "nbar_max": st.get("nbar_max"), "budget": {k: round(float(v), 8) for k, v in ex.budget.items()}}
    return "\n".join(ex.lines) + "\n", info


def prepare_case(code: str, row: dict, work_root: str, roots: tuple = (), recompile: bool = True) -> list[dict]:
    """Phase 1, one process a case: compile (or find) the case and write every step's circuit to
    `ladder/<step>.stim`.  Returns one stub row a step, to be sampled."""
    import stim
    import sweep
    from qccd.qec import noise_ladder as L
    from qccd.qec import noiseless_check
    from qccd.qec.experiments import MemoryExperiment
    point = point_of(row)
    work, grade = _compiled(code, point, Path(work_root), (row.get("stim") or {}).get("sha256"), roots)
    rel = sweep.release(code)
    qasm, det = rel.circuit_text(), rel.detectors()
    exp = MemoryExperiment.from_spec(det, qasm)
    rounds = sweep.rounds_run(exp)
    lad = work / "ladder"
    lad.mkdir(exist_ok=True)
    base = {"code": code, "point": row["point"], "family": row["family"], "gate_set": point["gate_set"],
            "release": rel.id, "rounds": rounds, "T_round_ms_final": row.get("T_round_ms"),
            "campaign_stim_sha256": (row.get("stim") or {}).get("sha256")}
    out = []
    full_sha = None
    for s in L.steps() + L.leave_one_out() + L.recompiles():
        if s.track == "uniform":
            text, info = L.uniform_circuit(qasm, det, s.p), {"p": dict(s.p)}
        elif s.kind == "recompile" and not recompile:
            continue
        elif s.kind == "recompile":
            # compiled again on the machine with `off` switched off: the cooling pass sees it too
            p2 = {**point, "pricing": "paper", "ladder_off": list(s.off)}
            try:
                w2, g2 = _compiled(code, p2, Path(work_root) / f"re_{s.key}", None)
            except RuntimeError as exc:
                out.append({**base, "step": s.key, "label": s.label, "track": s.track, "kind": s.kind, "off": list(s.off),
                            "status": "compile_failed", "why": str(exc)[:400]})
                continue
            text, info = _emit(w2, exp, s.on)
            info["cools"] = g2.get("cools")
        else:
            text, info = _emit(work, exp, s.on)
            if info.get("t_us") is not None:
                info["T_round_ms"] = info["t_us"] / 1000.0 / rounds
        chk = noiseless_check(stim.Circuit(text))
        if not chk.ok:
            raise RuntimeError(f"{code}/{row['point']} step {s.key}: not the experiment: {chk.to_json()}")
        sha = _sha(text)
        if s.kind == "ladder" and s.track == "program" and len(s.on) == len(L.FACTORS):
            full_sha = sha
        f = lad / f"{s.key.replace('+', 'p').replace('-', 'm')}.stim"
        f.write_text(text, encoding="utf-8")
        out.append({**base, "step": s.key, "label": s.label, "track": s.track, "kind": s.kind,
                    "reference": s.reference, "on": list(s.on), "off": list(s.off), "stim_sha256": sha,
                    "stim_file": str(f), **info})
    if base["campaign_stim_sha256"] and full_sha != base["campaign_stim_sha256"]:
        raise RuntimeError(f"{code}/{row['point']}: the ladder's full step is not the campaign's circuit")
    return out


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
                           time_limit_s=budget.get("time_limit_s"))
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
    rel = sweep.release(code)
    b = dict(rel.manifest["qec"].get("ler") or {})
    b["max_shots"] = a.max_shots or b.get("max_shots", 2_000_000)
    b["max_errors"] = a.max_errors or b.get("max_errors", 200)
    if a.time_limit:
        b["time_limit_s"] = a.time_limit
    return b


def ordered_cases(code: str, gate_set: str, points: list[str], pick: str) -> list[dict]:
    """The cases to take, each family's fastest first (so the leaderboard's top fills first), then by time."""
    rows = cases(code, gate_set, points, pick)
    best = {r["point"] for r in cases(code, gate_set, [], "fastest")}
    return sorted(rows, key=lambda r: (r["point"] not in best, r["T_round_ms"], r["point"]))


def cmd_run(a) -> int:
    """Prepare each case (its circuits) and sample as they come: one process pool prepares, another
    samples.  A circuit already sampled -- in this file, or earlier in the run (the uniform steps are one
    circuit for every case; some steps coincide on a program) -- is sampled once, and every row of it
    carries that estimate.  With --prepare-only nothing is sampled: each step's circuit is written as a
    `prepared` row (its SHA-256 and timing, no rate), enough for ladder_campaign.py to make its kits; a
    later run without it samples those rows."""
    out = OUT / f"{a.code}.jsonl"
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
                    have.setdefault(r["stim_sha256"], r)
                elif r.get("status") == "compile_failed" or (r.get("status") == "prepared" and a.prepare_only):
                    done.add(key(r))
    budget = _budget(a.code, a)
    rows = [r for gs in a.gate_set for r in ordered_cases(a.code, gs, a.points, a.pick)]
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
        pf = {prep.submit(prepare_case, a.code, r, str(a.work), tuple(a.roots), not a.no_recompile):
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
                        sha = s["stim_sha256"]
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
    rel = sweep.release(code)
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
    rows = [r for gs in a.gate_set for r in cases(a.code, gs, a.points, a.pick)]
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


#: every set of factors of every case, a line per (case, gate set)
SETS = OUT / "sets"


def sets_rows(code: str) -> dict:
    """(point, gate set) -> its line of `results/ladder/sets/<code>.jsonl` (the last one written wins)."""
    out = {}
    f = SETS / f"{code}.jsonl"
    for ln in f.read_text(encoding="utf-8").splitlines() if f.exists() else []:
        if ln.strip():
            r = json.loads(ln)
            out[(r["point"], r.get("gate_set") or "ms")] = r
    return out


def set_circuit(code: str, row: dict, on, work_root: str, roots: tuple = ()) -> tuple[str, dict]:
    """One set's circuit on a case's program, and what it reports (its time, its coolings)."""
    import sweep
    from qccd.qec.experiments import MemoryExperiment
    point = point_of(row)
    work, _ = _compiled(code, point, Path(work_root), (row.get("stim") or {}).get("sha256"), roots)
    rel = sweep.release(code)
    return _emit(work, MemoryExperiment.from_spec(rel.detectors(), rel.circuit_text()), on)


def _sets_folder(work_root: str, code: str, row: dict) -> Path:
    return Path(work_root) / "sets" / code / f"{row['point']}.{row.get('gate_set') or 'ms'}"


def _sets_write(code: str, row: dict, work_root: str, roots: tuple, places: list) -> dict:
    """The circuits of the sets at `places` (of `noise_ladder.all_sets`) on one case's program.  Each
    distinct text is left in the case's folder under its SHA-256, for the sampler.  Returns the circuit of
    each place.  (A circuit has no time of its own: sets that charge nothing for a time come to one text.)"""
    import os
    import sweep
    from qccd.qec import noise_ladder as L
    from qccd.qec.experiments import MemoryExperiment
    work, _ = _compiled(code, point_of(row), Path(work_root), (row.get("stim") or {}).get("sha256"), roots)
    rel = sweep.release(code)
    exp = MemoryExperiment.from_spec(rel.detectors(), rel.circuit_text())
    every = L.all_sets()
    folder = _sets_folder(work_root, code, row)
    folder.mkdir(parents=True, exist_ok=True)
    keep: dict = {}
    where: dict = {}
    seen = set()
    for i in places:
        text, _ = _emit(work, exp, every[i], keep)
        sha = _sha(text)
        where[i] = sha
        if sha in seen:
            continue
        seen.add(sha)
        f = folder / f"{sha}.stim"
        if not f.exists():                      # another worker may write the same text: either copy is it
            tmp = folder / f"{sha}.{os.getpid()}.tmp"
            tmp.write_text(text, encoding="utf-8", newline="\n")
            try:
                os.replace(tmp, f)
            except OSError:
                tmp.unlink(missing_ok=True)
    return {"where": where}


def _sets_sample(stim_file: str, rounds: int, budget: dict) -> dict:
    """One distinct circuit, checked to be the experiment and sampled by its own run."""
    import stim
    from qccd.qec import noiseless_check
    from qccd.qec.decode import estimate_ler
    text = Path(stim_file).read_text(encoding="utf-8")
    c = stim.Circuit(text)
    chk = noiseless_check(c)
    if not chk.ok:
        raise RuntimeError(f"{stim_file}: not the experiment: {chk.to_json()}")
    est = estimate_ler(c, decoder=budget.get("decoder", "auto"), max_shots=int(budget["max_shots"]),
                       max_errors=int(budget["max_errors"]), batch=int(budget.get("batch", 10_000)),
                       seed=budget.get("seed"), rounds=rounds).to_json()
    return {"sha": _sha(text), "errors": int(est["errors"]), "shots": int(est["shots"]), "decoder": est.get("decoder"),
            "stopped": est.get("stopped")}


class _Inline:
    """An executor that runs each task where it is submitted (one process)."""

    def submit(self, fn, *args):
        from concurrent.futures import Future
        f: Future = Future()
        try:
            f.set_result(fn(*args))
        except Exception as exc:  # noqa: BLE001 -- the future carries it, as a pool's would
            f.set_exception(exc)
        return f


def sets_case(code: str, row: dict, work_root: str, roots: tuple, budget: dict, pool=None, chunks: int = 32) -> dict:
    """Every set of factors on one case's program: each set's circuit is written, and each DISTINCT
    circuit is checked to be the experiment and sampled once, by its own run.  With `pool` (a process
    pool) the sets are written in `chunks` parts and the circuits sampled side by side.  A run is kept as
    it finishes (`work_ladder/sets/<code>/<point>.<gate set>.jsonl`), so a job that stops goes on from there."""
    import shutil
    from concurrent.futures import FIRST_COMPLETED, wait
    import stim
    import sweep
    from qccd.qec import noise_ladder as L
    from qccd.qec.experiments import MemoryExperiment
    t0 = time.time()
    point = point_of(row)
    gs = point["gate_set"]
    want = (row.get("stim") or {}).get("sha256")
    _compiled(code, point, Path(work_root), want, roots)          # here, once: the writers only read it
    rel = sweep.release(code)
    rounds = sweep.rounds_run(MemoryExperiment.from_spec(rel.detectors(), rel.circuit_text()))
    folder = _sets_folder(work_root, code, {**row, "gate_set": gs})
    part = folder.with_name(folder.name + ".jsonl")
    part.parent.mkdir(parents=True, exist_ok=True)
    asked = {k: budget.get(k) for k in ("decoder", "max_errors", "max_shots", "seed")}
    recs: dict[str, dict] = {}
    for ln in part.read_text(encoding="utf-8").splitlines() if part.exists() else []:
        if ln.strip():
            r = json.loads(ln)
            if r.get("asked") == asked:                 # a run under another budget is not this one's
                recs[r["sha"]] = r
    every = L.all_sets()
    # the sets with the same machine factors on stand together: the program is replayed once for them
    machine = sorted(f.key for f in L.FACTORS if f.kind == "machine")
    order = sorted(range(len(every)), key=lambda i: (tuple(k in every[i] for k in machine), i))
    size = -(-len(order) // max(1, min(chunks, len(order))))
    ex = pool or _Inline()
    where: dict = {}
    seen: set = set()
    sampling: dict = {}
    new = 0
    pending = {ex.submit(_sets_write, code, {**row, "gate_set": gs}, work_root, roots, order[k:k + size])
               for k in range(0, len(order), size)}
    try:
        with part.open("a", encoding="utf-8") as fh:
            while pending:
                done, pending = wait(pending, return_when=FIRST_COMPLETED)
                for f in done:
                    r = f.result()
                    if f in sampling:
                        sha = sampling.pop(f)
                        if r["sha"] != sha:
                            raise RuntimeError(f"{code}/{row['point']}: the sampler read {r['sha'][:12]}, not {sha[:12]}")
                        recs[sha] = {**r, "asked": asked}
                        fh.write(json.dumps(recs[sha]) + "\n")
                        fh.flush()
                        new += 1
                        continue
                    where.update(r["where"])
                    for sha in sorted(set(r["where"].values()) - seen):
                        seen.add(sha)
                        if sha not in recs:
                            g = ex.submit(_sets_sample, str(folder / f"{sha}.stim"), rounds, budget)
                            sampling[g] = sha
                            pending.add(g)
    finally:
        for f in pending:
            f.cancel()
    # the distinct circuits in the order the sets come to them, whatever order they were written in
    circuits, at, place = [], {}, []
    for i in range(len(every)):
        sha = where[i]
        if sha not in at:
            at[sha] = len(circuits)
            rec = recs[sha]
            circuits.append([sha, rec["errors"], rec["shots"]])
        place.append(at[sha])
    if want and circuits[place[-1]][0] != want:
        raise RuntimeError(f"{code}/{row['point']}: the full set's circuit is not the campaign's")
    shutil.rmtree(folder, ignore_errors=True)                    # the texts: `sets --set` writes one again
    return {"code": code, "point": row["point"], "family": row["family"], "gate_set": gs, "release": rel.id,
            "rounds": rounds, "T_round_ms_final": row.get("T_round_ms"), "campaign_stim_sha256": want,
            "noise": L.LADDER_NOISE, "factors": [f.key for f in L.FACTORS], "free": list(L.FREE),
            "budget": {**asked, "batch": int(budget.get("batch", 10_000))},
            "decoder": next((recs[c[0]].get("decoder") for c in circuits), None),
            "tools": {"stim": stim.__version__},
            # [SHA-256, failing shots, shots] a distinct circuit
            "circuits": circuits,
            # the circuit of each set: place i is `noise_ladder.set_at(i)` (bit j of i: FREE[j] on)
            "set": place, "sampled_now": new, "seconds": round(time.time() - t0, 1)}


def cmd_sets(a) -> int:
    """Every set of factors of each case, a case at a time on every worker; or, with --set, one set's circuit."""
    from qccd.qec import noise_ladder as L
    from qccd.qec import precision
    rows = [r for gs in a.gate_set for r in ordered_cases(a.code, gs, a.points, a.pick)]
    if a.set:
        on = L.set_of(a.set)
        for r in rows:
            text, info = set_circuit(a.code, r, on, str(a.work), tuple(a.roots))
            sha = _sha(text)
            gs = r.get("gate_set") or "ms"
            line = sets_rows(a.code).get((r["point"], gs))
            run = next((c for c in (line or {}).get("circuits", []) if c[0] == sha), None)
            print(f"{a.code}/{r['point']} {gs} {a.set} ({L.set_label(on)}): circuit {sha}"
                  + (f", {run[1]} failing shots in {run[2]}" if run else ", no run recorded"), flush=True)
            if a.stim:
                f = a.stim if len(rows) == 1 else a.stim.with_name(f"{a.stim.stem}.{r['point']}.{gs}{a.stim.suffix}")
                f.write_text(text, encoding="utf-8", newline="\n")
                print(f"  written to {f}", flush=True)
        return 0
    budget = _budget(a.code, a)
    budget["max_errors"] = a.max_errors or precision.COMPARE_ERRORS
    budget["max_shots"] = a.max_shots or precision.HEADROOM * int(budget["max_shots"])
    out = SETS / f"{a.code}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    done = set() if a.again else set(sets_rows(a.code))
    todo = [r for r in rows if (r["point"], r.get("gate_set") or "ms") not in done]
    print(f"{a.code}: {len(rows)} case(s) in {', '.join(a.gate_set)}, {len(rows) - len(todo)} already done; "
          f"{1 << len(L.FREE)} sets each, to {budget['max_errors']} failing shots or {budget['max_shots']} shots", flush=True)
    bad = 0
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        for r in todo:                                  # a case at a time, the whole pool on it
            try:
                line = sets_case(a.code, r, str(a.work), tuple(a.roots), budget, ex)
            except Exception as exc:  # noqa: BLE001 -- one case's failure is reported; the others go on
                bad += 1
                print(f"  {r['point']} {r.get('gate_set') or 'ms'}: {type(exc).__name__}: {str(exc)[:300]}", flush=True)
                continue
            every = sets_rows(a.code)
            every[(line["point"], line["gate_set"])] = line
            tmp = out.with_suffix(".tmp")
            tmp.write_text("".join(json.dumps(v, separators=(",", ":")) + "\n" for _, v in sorted(every.items())),
                           encoding="utf-8", newline="\n")
            tmp.replace(out)
            short = sum(1 for c in line["circuits"] if c[1] < budget["max_errors"])
            print(f"  {line['point']:18s} {line['gate_set']:3s} {len(line['set'])} sets, {len(line['circuits'])} distinct "
                  f"circuits ({line['sampled_now']} sampled now, {short} short of {budget['max_errors']} failing shots) "
                  f"{line['seconds']:.0f} s", flush=True)
    return 1 if bad else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("topup", help="more shots for the circuits short of --max-errors failing shots")
    p.add_argument("--code", required=True)
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--work", type=Path, default=WORK)
    p.add_argument("--max-errors", type=int, default=1000)
    p.add_argument("--max-shards", type=int, default=30, help="shards a circuit may have in all, the first included")
    for name in ("run", "speed", "list", "sets"):
        p = sub.add_parser(name)
        p.add_argument("--code", required=True)
        p.add_argument("--points", nargs="*", default=[])
        p.add_argument("--pick", choices=("fastest", "all"), default="all" if name == "sets" else "fastest")
        p.add_argument("--gate-set", choices=("ms", "rzz"), nargs="+", default=["ms"])
        p.add_argument("--roots", type=Path, nargs="*", default=[],
                       help="work trees holding the final run's compiles (<code>/<point>/<gate set>/), copied in by circuit")
        p.add_argument("--prepare-workers", type=int, default=2)
        p.add_argument("--prepare-only", action="store_true",
                       help="run: compile every step and record its circuit, sample nothing (the campaign samples)")
        p.add_argument("--no-recompile", action="store_true", help="leave out the steps compiled again")
        p.add_argument("--workers", type=int, default=2)
        p.add_argument("--work", type=Path, default=WORK)
        p.add_argument("--max-shots", type=int, default=None)
        p.add_argument("--max-errors", type=int, default=None)
        p.add_argument("--time-limit", type=float, default=None, help="seconds a step may sample")
        if name == "speed":
            p.add_argument("--speeds", type=float, nargs="+", default=list(SPEEDS))
        if name == "sets":
            p.add_argument("--set", default=None, help="one set by its exact name (set:11011111111111): print its "
                           "circuit's SHA-256 and its recorded run, sample nothing")
            p.add_argument("--stim", type=Path, default=None, help="with --set: write the circuit here")
            p.add_argument("--again", action="store_true", help="take the cases already in the results again")
    a = ap.parse_args(argv)
    if a.cmd == "list":
        for r in [r for gs in a.gate_set for r in cases(a.code, gs, a.points, a.pick)]:
            print(f"{r['family']:9s} {r['point']:18s} T/round={r['T_round_ms']:.2f} ms")
        return 0
    if a.cmd == "topup":
        return cmd_topup(a)
    if a.cmd == "sets":
        return cmd_sets(a)
    return cmd_run(a) if a.cmd == "run" else cmd_speed(a)


if __name__ == "__main__":
    raise SystemExit(main())
