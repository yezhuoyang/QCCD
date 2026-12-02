"""Goal 3's final run as a campaign: one kit per case and the campaign's manifest (docs/goal3-tasks.md).

    python goals/goal3/campaign.py build --campaign goal3-paper@2 --work <root> [<root> ...]
                                         --out out/goal3/campaign [--code surface3 ...]
                                         [--results goals/goal3/results/final] [--title ...]
                                         [--created 2026-12-01] [--seed-base 20261201] [--workers 1]

The operator compiles every case first, in both gate sets (`sweep.py --code <code> --prepare`): its
rows land in `results/final/<code>.jsonl`, one per (point, gate set), its folders in
`work_final/<code>/<point>/<gate_set>/`.  This builds, for every row that is `prepared`,

* that gate set's **kit**, `<out>/kits/<code>/<point>/<gate_set>.zip`: the case's "Download and
  reproduce" zip (`qccd.qec.reproduce`, the builder every board uses) from its work folder, with
  `experiment.json` naming the campaign, the case and its target, and `run.py --seed S --shots N
  --result FILE`;
* the **manifest**, `<out>/<campaign>.json` (`qccd.goal3_campaign.v1`), which the server loads with
  `python -m qccd.official.service add-campaign <manifest.json>`: every case with its decoder, its
  target from the release's LER budget, and per gate set (`gate_sets`) its circuit's SHA-256 (of the
  `circuit.stim` bytes in its kit), its kit's SHA-256 and size, its time per round and its rail; a
  gate set the case has no program in is in `gate_sets_refused`, with why.  The case's own
  `stim_sha256`, `kit`, `T_round_ms`, `rail_um` and `rail_us` are its ms ones, the reference variant
  (the server reads them); a case without an ms program is left out.

A work folder is the case's only if its `circuit.stim` is the row's (the SHA-256 the sweep wrote),
and the kit's `circuit.stim`, written again from the program, must be the same bytes: a folder that
holds another compile of the point is passed over for the next root.  The manifest is written only
when every prepared case has its kit (`--allow-missing` writes it without the ones that failed).
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import io
import json
import sys
import time
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
for p in (ROOT, HERE):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

TABLE = "helios"
SCHEMA = "qccd.goal3_campaign.v1"
SITE = "https://qccd.academy/board/goal3/"
#: different people a case's pooled results need before it is finished
MIN_CONTRIBUTORS = 2
#: the shots of one shard, per code: chosen so one shard takes minutes on a laptop, not hours.
#: PyMatching decodes a surface code's shots a whole batch at a time; BP-OSD (30 iterations,
#: OSD-CS order 7) decodes every distinct non-trivial syndrome on its own, so the colour codes and
#: HGP take fewer shots a shard, and BB72, with the most detectors, fewest.  Each is a whole number
#: of the release's batches.
SHARD_SHOTS = {"surface3": 100_000, "surface5": 100_000, "surface7": 100_000,
               "color3": 20_000, "color5": 20_000, "color7": 20_000,
               "hgp58": 20_000, "bb72": 10_000}
#: a code not in the table: by its decoder
SHARD_SHOTS_BY_DECODER = {"pymatching": 100_000, "bposd": 10_000}


def rows(results: Path, code: str) -> list[dict]:
    """The code's final rows, the last line of a point winning (as the sweep's readers take them)."""
    f = results / f"{code}.jsonl"
    seen: dict = {}
    for ln in f.read_text(encoding="utf-8").splitlines() if f.is_file() else []:
        if ln.strip():
            r = json.loads(ln)
            seen[(r["family"], r["point"], r.get("gate_set") or "ms")] = r
    return list(seen.values())


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def work_folder(row: dict, roots: list[Path]) -> Path | None:
    """The first root's folder of this point and gate set whose circuit.stim is the row's."""
    want = (row.get("stim") or {}).get("sha256")
    for r in roots:
        w = Path(r) / row["code"] / row["point"] / (row.get("gate_set") or "ms")
        f = w / "circuit.stim"
        if want and f.is_file() and (w / "prog.cooled.tsir.json").is_file() and sha256_hex(f.read_bytes()) == want:
            return w
    return None


def shard_shots(code: str, budget: dict) -> int:
    """One shard's shots for a code: the table's, a whole number of batches, never past the budget."""
    from qccd.qec.reproduce import _sampling
    batch = int(_sampling(budget)["batch"])
    n = SHARD_SHOTS.get(code) or SHARD_SHOTS_BY_DECODER.get(str(budget.get("decoder")), 10_000)
    n = max(batch, (n // batch) * batch)
    return min(n, int(budget["max_shots"]))


def target(row: dict) -> dict:
    """The case's sampling target, from its release's LER budget."""
    b = dict(row["ler_budget"])
    return {"errors": int(b["max_errors"]), "max_shots": int(b["max_shots"]),
            "shard_shots": shard_shots(row["code"], b), "min_contributors": MIN_CONTRIBUTORS}


def point_of(row: dict, work: Path, campaign: str):
    """The row and its work folder as the reproduce builder's `Point`, with the campaign's identity."""
    from families import RULES
    from qccd.qec.reproduce import Point
    from qccd.workspace.tasks import find_release
    rel = find_release(row["release"])
    cert = work / "prog.qcert.json"
    case = f"{row['code']}/{row['point']}"
    return Point(
        board=f"goal3-{row['code']}", board_title=rel.title, entry=row["point"],
        title=f"{rel.title} on {row['point']} ({row['family']})",
        qasm=work / "circuit.qasm", machine=work / "device.arch.json",
        program=work / "prog.cooled.tsir.json", certificate=cert if cert.is_file() else None,
        table=TABLE, release=rel.id, noise=row.get("noise"), budget=row["ler_budget"], ler=None,
        time_ms=row["T_ms"], time_tol_ms=1e-6 * max(1.0, row["T_ms"]),
        rule_set=row.get("rule_set") or RULES[row["family"]], replay_rules=False,
        rules_failed=row.get("rules_failed") or [], machine_name=row["point"], family=row["family"],
        compiler=row.get("compiler", ""), gate_set=row.get("gate_set"), physics=row.get("physics", ""),
        url=f"{SITE}#{rel.manifest['task']}",
        numbers={k: row[k] for k in ("T_ms", "T_round_ms", "ions", "instructions", "cools", "transport_steps",
                                      "speed_m_s") if k in row},
        note=(f"This is a kit of the campaign `{campaign}`: the case's program, compiled once by the operator and "
              "judged by its family's rule set, and its noisy stim circuit, fixed. Its rate is pooled from the "
              "shards that people sample with `run.py --seed ... --shots ... --result result.json` and submit."),
        campaign={"campaign": campaign, "case": case, "target": target(row)})


def build_kit(row: dict, roots: list[str], out: str, campaign: str) -> dict:
    """One gate set's kit of a case, and the case's manifest entry with that gate set's part
    (`gate_sets[<gs>]`).  Raises when no folder holds the row's compile or the kit's circuit is not
    the prepared one."""
    from qccd.qec.reproduce import build, decoder_run_config
    t0 = time.time()
    work = work_folder(row, [Path(r) for r in roots])
    if work is None:
        raise RuntimeError(f"{row['code']}/{row['point']} {row.get('gate_set') or 'ms'}: no work folder holds the "
                           "prepared compile (circuit.stim "
                           f"{(row.get('stim') or {}).get('sha256', '?')[:12]})")
    data, info = build(point_of(row, work, campaign))
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        stim_bytes = z.read("circuit.stim")
        exp = json.loads(z.read("experiment.json"))
    stim_sha = sha256_hex(stim_bytes)
    if stim_sha != row["stim"]["sha256"]:
        raise RuntimeError(f"{row['code']}/{row['point']}: the kit's circuit.stim ({stim_sha[:12]}) is not the "
                           f"prepared one ({row['stim']['sha256'][:12]})")
    gs = row.get("gate_set") or "ms"
    if exp["gate_set"]["name"] != gs:
        raise RuntimeError(f"{row['code']}/{row['point']}: the {gs} row's program is in {exp['gate_set']['name']}")
    url = f"kits/{row['code']}/{row['point']}/{gs}.zip"
    dst = Path(out) / url
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(data)
    dec = exp["decoder"]
    return {
        "id": f"{row['code']}/{row['point']}", "code": row["code"], "family": row["family"], "point": row["point"],
        "release": row["release"], "rounds": int(exp["experiment"]["rounds"]), "ions": int(row["ions"]),
        "rule_set": row["rule_set"], "rules_failed": list(row.get("rules_failed") or []),
        "decoder": {"name": dec["name"], "label": dec["label"], "config": decoder_run_config(dec)},
        "target": exp["target"],
        "gate_sets": {gs: {"stim_sha256": stim_sha,
                           "kit": {"url": url, "sha256": sha256_hex(data), "bytes": len(data)},
                           "T_round_ms": row["T_round_ms"], "rail_um": row.get("rail_um"),
                           "rail_us": row.get("rail_us")}},
        "_seconds": round(time.time() - t0, 1),
    }


#: the gate sets every case is compiled in, the reference first (docs/goal3-tasks.md, "Variants")
GATE_SETS = ("ms", "rzz")


def case_entry(parts: list[dict], refused: dict) -> dict | None:
    """One case of the manifest from its gate sets' parts (`build_kit`): every part's gate set,
    the refused ones with why, and the ms one's circuit, kit, time and rail as the case's own (the
    reference variant).  None without an ms part."""
    by = {gs: part for part in parts for gs in part["gate_sets"]}
    if "ms" not in by:
        return None
    ms = by["ms"]
    case = {k: v for k, v in ms.items() if k != "gate_sets"}
    case.update({k: ms["gate_sets"]["ms"][k] for k in ("stim_sha256", "kit", "T_round_ms", "rail_um", "rail_us")})
    case["gate_sets"] = {gs: by[gs]["gate_sets"][gs] for gs in GATE_SETS if gs in by}
    if refused:
        case["gate_sets_refused"] = dict(sorted(refused.items()))
    return case


def _one(values: set, what: str):
    if len(values) != 1:
        raise SystemExit(f"the prepared rows do not share one {what}: {sorted(map(str, values))}")
    return next(iter(values))


def cmd_build(a) -> int:
    from concurrent.futures import ProcessPoolExecutor, as_completed

    from families import FAMILIES
    from qccd.qec.reproduce import REPO_URL, source_commit, source_dirty
    results = Path(a.results)
    codes = a.code or sorted(p.stem for p in results.glob("*.jsonl"))
    every = [r for c in codes for r in rows(results, c)]
    todo = [r for r in every if r.get("status") == "prepared"]
    if not todo:
        print(f"no prepared rows in {results}", flush=True)
        return 1
    speed = _one({r.get("speed_m_s") for r in todo}, "speed")
    model = {"noise": _one({r["noise"] for r in todo}, "noise model"),
             "physics": _one({r["physics"] for r in todo}, "physics"),
             "speed_m_s": float(speed) if speed is not None else None,
             # the reference gate set (a case's own circuit and kit), and every set a case may have
             "gate_set": "ms", "gate_sets": list(GATE_SETS)}
    # a case's gate sets that have no program, and why; a row in error is the operator's to fix
    refused: dict = {}
    failed: list = []
    seen = {(r["code"], r["point"], r.get("gate_set") or "ms") for r in every}
    for r in every:
        gs = r.get("gate_set") or "ms"
        if r.get("status") == "error":
            failed.append(f"{r['code']}/{r['point']} {gs} (error: {str(r.get('why', ''))[:80]})")
        elif r.get("status") != "prepared":
            refused.setdefault((r["code"], r["point"]), {})[gs] = f"{r.get('status')}: {r.get('why') or ''}".strip()[:400]
    for code, point in {(r["code"], r["point"]) for r in todo}:
        for gs in GATE_SETS:
            if (code, point, gs) not in seen:
                failed.append(f"{code}/{point} {gs} (not compiled)")
    created = a.created or datetime.date.today().isoformat()
    seed_base = a.seed_base if a.seed_base is not None else int(created.replace("-", ""))
    if source_dirty():
        print("warning: qccd/ has uncommitted changes; the kits name a commit that is not quite their code",
              flush=True)
    order = {c: i for i, c in enumerate(codes)}
    fam = {f: i for i, f in enumerate(FAMILIES)}
    parts: dict = {}
    one_each = {"max_tasks_per_child": 1} if sys.version_info >= (3, 11) else {}
    t0 = time.time()
    # a process per kit: a long programme's extraction takes gigabytes, and a worker that goes on keeps them
    with ProcessPoolExecutor(max_workers=a.workers, **one_each) as ex:
        futs = {ex.submit(build_kit, r, [str(w) for w in a.work], str(a.out), a.campaign): r for r in todo}
        for f in as_completed(futs):
            r = futs[f]
            gs = r.get("gate_set") or "ms"
            try:
                c = f.result()
            except Exception as exc:  # noqa: BLE001 -- a case that cannot be built is reported, not built
                failed.append(f"{r['code']}/{r['point']} {gs}")
                print(f"{r['code']:9s} {r['point']:24s} {gs:4s} NOT BUILT: {type(exc).__name__}: {exc}"[:400], flush=True)
                continue
            secs = c.pop("_seconds")
            parts.setdefault((r["code"], r["point"]), []).append(c)
            g = c["gate_sets"][gs]
            print(f"{c['code']:9s} {c['point']:24s} {gs:4s} kit {g['kit']['bytes'] / 1e3:9.1f} KB  stim "
                  f"{g['stim_sha256'][:12]}  shard {c['target']['shard_shots']:,}  ({secs} s)", flush=True)
    cases = []
    for key, ps in parts.items():
        case = case_entry(ps, refused.get(key, {}))
        if case is None:
            # its ms program broke a rule or was refused: a case is published by its reference variant
            print(f"{key[0]:9s} {key[1]:24s} left out: no ms program ({refused.get(key, {}).get('ms', '')[:120]})",
                  flush=True)
            continue
        cases.append(case)
    cases.sort(key=lambda c: (order.get(c["code"], 99), fam.get(c["family"], 99), c["point"]))
    print(f"{sum(len(p) for p in parts.values())} of {len(todo)} kits built in {time.time() - t0:.0f} s; "
          f"{len(cases)} cases", flush=True)
    if failed and not a.allow_missing:
        print(f"the manifest is not written: {len(failed)} kit(s) missing ({'; '.join(failed)}); "
              "--allow-missing writes it without them", flush=True)
        return 1
    v = model["speed_m_s"]
    manifest = {
        "schema": SCHEMA, "id": a.campaign,
        "title": a.title or (f"Goal 3, final run: the paper's table, every family at {v:g} m/s" if v else "Goal 3, final run"),
        "created": created,
        "source": {"repository": REPO_URL, "commit": source_commit()},
        "model": model, "seed_base": seed_base, "cases": cases,
    }
    out = Path(a.out) / f"{a.campaign}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"manifest {out.name}: {len(cases)} cases", flush=True)
    return 1 if failed else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="every prepared case's kit and the campaign's manifest")
    b.add_argument("--campaign", required=True, help="the campaign's id, e.g. goal3-paper@2")
    b.add_argument("--work", type=Path, nargs="+", required=True, help="work roots holding <code>/<point>/")
    b.add_argument("--out", type=Path, required=True)
    b.add_argument("--code", nargs="*", default=[])
    b.add_argument("--results", type=Path, default=HERE / "results" / "final")
    b.add_argument("--title", default=None)
    b.add_argument("--created", default=None, help="the campaign's date, YYYY-MM-DD (default: today)")
    b.add_argument("--seed-base", type=int, default=None, help="default: the created date as a number")
    b.add_argument("--workers", type=int, default=1)
    b.add_argument("--allow-missing", action="store_true")
    a = ap.parse_args(argv)
    return cmd_build(a)


if __name__ == "__main__":
    raise SystemExit(main())
