"""Goal 3's final run as a campaign: one kit per case and the campaign's manifest (docs/goal3-tasks.md).

    python goals/goal3/campaign.py build --campaign goal3-paper@2 --work <root> [<root> ...]
                                         --out out/goal3/campaign [--code surface3 ...]
                                         [--results goals/goal3/results/final] [--title ...]
                                         [--created 2026-12-01] [--seed-base 20261201] [--workers 1]
                                         [--rates rates.json]
    python goals/goal3/campaign.py retarget --from goal3-paper@6.json --campaign goal3-paper@7
                                         --kits <dir> --out out/goal3/campaign --seed-base 20261212
                                         [--rates rates.json | --rates-url URL] [--fetch URL]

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

THE TARGET IS A COUNT OF LOGICAL ERRORS (qccd/qec/precision.py).  A rate's 95% interval is as wide as
its logical errors are few, so a case is finished by its pooled errors: `target.errors` is
COMPARE_ERRORS (400: an interval within a tenth of the rate).  With `--rates` (the pooled rates of an
earlier campaign of the same cases, as `GET /official/v1/campaigns/<id>/rates` serves them) every
case's shard is sized to count about SHARD_ERRORS (200) logical errors at the case's own rate, and its
shot ceiling is HEADROOM times the shots 400 errors are expected to take, so the ceiling is a safety
stop and not the way a case finishes.  A shard is never more than SHARD_GROWTH of the table's shards
(100 for matching, 5 for BP-OSD), so it stays minutes of sampling: a case with a low rate takes more
shards, not longer ones.  A case with no rate yet keeps the table's shard and the release's ceiling.

`retarget` makes a new campaign from an EXISTING one without compiling anything: every kit is made
again with today's `run.py` (which samples with sinter), the new campaign's name and the new target,
and every other file byte for byte (`qccd.qec.reproduce.retarget`).  Each case keeps its circuit's
SHA-256, so the server pools its accepted results into the new campaign.  The kits are read from
`--kits` (`kits/<code>/<point>/<gate set>.zip`, each checked against the old manifest's SHA-256) and,
with `--fetch`, the missing ones are downloaded from the official server first.

`renoise` makes the rows and work folders of a campaign on a NEW NOISE MODEL from an existing
campaign's kits, without compiling anything (the noise model does not change a program; 2026-12-14,
qccd-noise@7 on releases 4):

    python goals/goal3/campaign.py renoise --from goal3-paper@7.json --kits <dir> --work <root>
                                           --results-out goals/goal3/results/noise7 [--code ...] [--workers 1]

For every case and gate set of the old manifest it checks the kit against the manifest's SHA-256,
unpacks the kit's circuit, machine, program and certificate into `<root>/<code>/<point>/<gate set>/`
under the sweep's file names, proves the folder is the compile the old campaign sampled (the old
noise model writes the kit's `circuit.stim` again, byte for byte: `--no-roundtrip` skips it), then
writes the circuit under the code's current release and its noise model (`sweep.release`,
`sweep.NOISE`) as `sweep.py --prepare` does, noiseless check included.  Each case's row is the old
row with its `release`, `noise`, `stim` and `budget` new and `renoised_from` naming the campaign and
circuit it came from; `build --results <results-out> --work <root>` then makes the kits and the
manifest.  A case's circuit is new, so its results do not pool with the old campaign's.

When the noise model leaks (2026-12-16: qccd-noise@8 on releases 6, rows in goals/goal3/results/noise8), the
work folder also gets `circuit.clifft`, the circuit Clifft samples, and the row its SHA-256 (`clifft`): the
kit carries it, the manifest names it per gate set (`clifft_sha256`), and the server takes a shard of
such a case only from Clifft (`qccd.official.campaigns`).  Its `circuit.stim` is the decoder's prior, every
leak folded into depolarization.  A leaking case's shard counts LEAK_SHARD_ERRORS logical errors.

When the release's physics table is not the old release's (2026-12-15: qccd-physics@7 on releases 5,
rows in goals/goal3/results/physics7), the kit's machine is priced again by it (`paper.machine`; a
machine that is not the old table's pricing of itself is refused), and the program is timed and judged
by its rules again as a compile does: the row's `physics`, `T_round_ms`, `T_ms` and `metrics` are new
too, and `renoised_from` names the old table and the round it gave.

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


#: a leaking case's shard counts half the logical errors (qccd-noise@8): Clifft draws a shot 50 to 100 times
#: more slowly than stim, so a shard stays minutes of sampling (a distance-7 surface shard about ten on 12 cores)
LEAK_SHARD_ERRORS = 100


def target(row: dict, rate: float | None = None) -> dict:
    """The case's sampling target: `COMPARE_ERRORS` pooled logical errors from at least two people.

    `rate` is the case's expected logical error rate per shot (an earlier campaign's pooled rate).
    With it a shard is the shots expected to count SHARD_ERRORS errors, and the ceiling HEADROOM times
    the shots COMPARE_ERRORS are expected to take (never under the release's own); without it the
    shard is the table's and the ceiling the release's."""
    from qccd.qec.reproduce import _sampling
    b = dict(row["ler_budget"])
    return sized_target(row["code"], int(b["max_shots"]), int(_sampling(b)["batch"]), str(b.get("decoder")), rate,
                        leaks=bool(row.get("clifft")))


def sized_target(code: str, max_shots: int, batch: int, decoder: str, rate: float | None,
                 leaks: bool = False) -> dict:
    """`target`'s numbers from a case's code, its release's shot ceiling and batch, and its rate; a case whose
    noise model `leaks` (sampled by Clifft) has shards of LEAK_SHARD_ERRORS errors, and at most LEAK_SHARD_GROWTH
    of the table's shards."""
    from qccd.qec.precision import COMPARE_ERRORS, HEADROOM, SHARD_ERRORS, shots_for
    out = {"errors": COMPARE_ERRORS, "min_contributors": MIN_CONTRIBUTORS}
    table = SHARD_SHOTS.get(code) or SHARD_SHOTS_BY_DECODER.get(decoder, 10_000)
    if rate and rate > 0:
        # a shard stays minutes of sampling: at most so many of the table's shards, which sinter's cores absorb
        grow = (LEAK_SHARD_GROWTH if leaks else SHARD_GROWTH).get(decoder, 5)
        most = max(batch, (table * grow // batch) * batch)
        per = LEAK_SHARD_ERRORS if leaks else SHARD_ERRORS
        out["shard_shots"] = min(shots_for(per, rate, batch), most)
        out["max_shots"] = max(max_shots, HEADROOM * shots_for(COMPARE_ERRORS, rate, batch))
        out["shard_errors"] = per
        out["rate_estimate"] = float(f"{rate:.4g}")
    else:
        n = max(batch, (table // batch) * batch)
        out["shard_shots"] = min(n, max_shots)
        out["max_shots"] = max_shots
    return out


#: how many of the table's shards a rate-sized shard may be, by decoder: matching decodes a million shots in
#: seconds, BP-OSD does not, and a case with a low rate then takes more shards, not longer ones
SHARD_GROWTH = {"pymatching": 100, "bposd": 5}
#: the same for a case whose noise model leaks: Clifft draws a shot 50 to 100 times slower than stim, so a matching
#: case's shard is at most ten of the table's (a surface code's a million shots, some 15 minutes on 12 cores at
#: distance 7), not a hundred; BP-OSD's decoding is the slow part either way
LEAK_SHARD_GROWTH = {"pymatching": 10, "bposd": 5}

#: an earlier campaign's pooled rate is taken as a case's expected rate from this many logical errors
RATE_MIN_ERRORS = 10


def load_rates(source) -> dict:
    """`{case id: {gate set: errors / shots}}` from a campaign's pooled rates: the JSON that
    `GET /official/v1/campaigns/<id>/rates` serves (`{"rates": {case: {gs: [shots, errors, ...]}}}`), from
    a file or a URL.  A case with under RATE_MIN_ERRORS errors has no rate here: too few to size by."""
    text = str(source)
    if text.startswith(("http://", "https://")):
        import urllib.request
        req = urllib.request.Request(text, headers={"Accept": "application/json", "User-Agent": "qccd-campaign"})
        with urllib.request.urlopen(req, timeout=120) as r:
            doc = json.loads(r.read().decode("utf-8"))
    else:
        doc = json.loads(Path(text).read_text(encoding="utf-8"))
    out: dict = {}
    for case, by in (doc.get("rates") or doc).items():
        for gs, r in (by or {}).items():
            if isinstance(r, list) and len(r) >= 2 and r[0] and r[1] >= RATE_MIN_ERRORS:
                out.setdefault(case, {})[gs] = r[1] / r[0]
    return out


def case_rate(rates: dict, case: str) -> float | None:
    """A case's expected rate per shot: its ms rate (the reference variant), else its lowest."""
    by = rates.get(case) or {}
    return by.get("ms") or (min(by.values()) if by else None)


def kit_note(campaign: str) -> str:
    return (f"This is a kit of the campaign `{campaign}`: the case's program, compiled once by the operator and "
            "judged by its family's rule set, and its noisy stim circuit, fixed. Its rate is pooled from the "
            "shards that people sample with `run.py --seed ... --shots ... --result result.json` and submit.")


def point_of(row: dict, work: Path, campaign: str, rate: float | None = None):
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
        note=kit_note(campaign),
        campaign={"campaign": campaign, "case": case, "target": target(row, rate)})


def build_kit(row: dict, roots: list[str], out: str, campaign: str, rate: float | None = None) -> dict:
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
    data, info = build(point_of(row, work, campaign, rate))
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        stim_bytes = z.read("circuit.stim")
        clifft_bytes = z.read("circuit.clifft") if "circuit.clifft" in z.namelist() else None
        exp = json.loads(z.read("experiment.json"))
    stim_sha = sha256_hex(stim_bytes)
    if stim_sha != row["stim"]["sha256"]:
        raise RuntimeError(f"{row['code']}/{row['point']}: the kit's circuit.stim ({stim_sha[:12]}) is not the "
                           f"prepared one ({row['stim']['sha256'][:12]})")
    # a leaking noise model: the circuit Clifft samples must be the prepared one too
    want_l = (row.get("clifft") or {}).get("sha256")
    clifft_sha = sha256_hex(clifft_bytes) if clifft_bytes is not None else None
    if clifft_sha != want_l:
        raise RuntimeError(f"{row['code']}/{row['point']}: the kit's circuit.clifft ({(clifft_sha or 'none')[:12]}) "
                           f"is not the prepared one ({(want_l or 'none')[:12]})")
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
        "gate_sets": {gs: {"stim_sha256": stim_sha, **({"clifft_sha256": clifft_sha} if clifft_sha else {}),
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
    if ms["gate_sets"]["ms"].get("clifft_sha256"):
        case["clifft_sha256"] = ms["gate_sets"]["ms"]["clifft_sha256"]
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
    from qccd.project import REPOSITORY
    from qccd.qec.reproduce import source_commit, source_dirty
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
    rates = load_rates(a.rates) if a.rates else {}
    if a.rates:
        n = sum(1 for key in {(r["code"], r["point"]) for r in todo} if case_rate(rates, f"{key[0]}/{key[1]}"))
        print(f"rates: {n} case(s) sized by their own rate; the others keep the table's shard", flush=True)
    parts: dict = {}
    one_each = {"max_tasks_per_child": 1} if sys.version_info >= (3, 11) else {}
    t0 = time.time()
    # a process per kit: a long programme's extraction takes gigabytes, and a worker that goes on keeps them
    with ProcessPoolExecutor(max_workers=a.workers, **one_each) as ex:
        futs = {ex.submit(build_kit, r, [str(w) for w in a.work], str(a.out), a.campaign,
                          case_rate(rates, f"{r['code']}/{r['point']}")): r for r in todo}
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
        "source": {"repository": REPOSITORY, "commit": source_commit()},
        "model": model, "seed_base": seed_base, "cases": cases,
    }
    if a.of:
        # cases of a published campaign compiled again (qccd/official/campaigns.py, REVISIONS)
        if not a.what:
            raise SystemExit("--of needs --what: how these cases were compiled again, in a sentence or two")
        manifest = {**manifest, "kind": "revision", "of": a.of, "what": a.what,
                    "title": a.title or f"Goal 3: cases of {a.of} compiled again"}
    out = Path(a.out) / f"{a.campaign}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"manifest {out.name}: {len(cases)} cases", flush=True)
    return 1 if failed else 0


def cmd_retarget(a) -> int:
    """A new campaign of an existing one's compile: every kit made again (run.py, the target), the manifest
    with the new targets.  Nothing is compiled; every circuit keeps its SHA-256."""
    import urllib.parse
    import urllib.request

    from qccd.project import REPOSITORY
    from qccd.qec.reproduce import retarget, source_commit, source_dirty
    old = json.loads(Path(a.source).read_text(encoding="utf-8"))
    if old.get("schema") != SCHEMA or old.get("kind", "goal3") != "goal3":
        raise SystemExit(f"{a.source} is not a Goal 3 campaign's manifest ({SCHEMA})")
    if a.campaign == old["id"]:
        raise SystemExit("the new campaign needs its own id: a manifest never changes once published")
    if a.seed_base == old.get("seed_base"):
        raise SystemExit(f"--seed-base {a.seed_base} is {old['id']}'s: every campaign has its own")
    rates = load_rates(a.rates or f"{a.rates_url.rstrip('/')}/v1/campaigns/{urllib.parse.quote(old['id'])}/rates"
                       ) if (a.rates or a.rates_url) else {}
    if source_dirty():
        print("warning: qccd/ has uncommitted changes; the kits name a commit that is not quite their run.py",
              flush=True)
    kits, out = Path(a.kits), Path(a.out)
    cases, sized, t0 = [], 0, time.time()
    for c in old["cases"]:
        rate = case_rate(rates, c["id"])
        sized += bool(rate)
        was = c["target"]
        # the release's own ceiling and batch are in the kit; the old target's ceiling stands in for both here
        gate_sets = {}
        tgt = None
        for gs, v in c["gate_sets"].items():
            f = kits / v["kit"]["url"]
            if not f.is_file() and a.fetch:
                url = (f"{a.fetch.rstrip('/')}/v1/campaigns/{urllib.parse.quote(old['id'])}/kits/"
                       f"{urllib.parse.quote(c['id'])}.zip?gate_set={gs}")
                req = urllib.request.Request(url, headers={"User-Agent": "qccd-campaign"})
                with urllib.request.urlopen(req, timeout=300) as r:
                    f.parent.mkdir(parents=True, exist_ok=True)
                    f.write_bytes(r.read())
            if not f.is_file():
                raise SystemExit(f"{c['id']} {gs}: no kit at {f} (give --fetch, or copy the campaign's kits there)")
            data = f.read_bytes()
            if sha256_hex(data) != v["kit"]["sha256"]:
                raise SystemExit(f"{c['id']} {gs}: {f} is not the kit {old['id']} names ({sha256_hex(data)[:12]})")
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                exp = json.loads(z.read("experiment.json"))
                if sha256_hex(z.read("circuit.stim")) != v["stim_sha256"]:
                    raise SystemExit(f"{c['id']} {gs}: the kit's circuit.stim is not the manifest's")
            if tgt is None:
                samp = exp["sampling"]
                tgt = sized_target(c["code"], int(samp["max_shots"]), int(samp["batch"]), exp["decoder"]["name"], rate,
                                   leaks=bool(v.get("clifft_sha256")))
            new, _rec = retarget(data, campaign=a.campaign, target=tgt, note=kit_note(a.campaign))
            with zipfile.ZipFile(io.BytesIO(new)) as z:
                if sha256_hex(z.read("circuit.stim")) != v["stim_sha256"]:
                    raise SystemExit(f"{c['id']} {gs}: the new kit's circuit.stim changed")
            dst = out / v["kit"]["url"]
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(new)
            gate_sets[gs] = {**v, "kit": {"url": v["kit"]["url"], "sha256": sha256_hex(new), "bytes": len(new)}}
        case = {**c, "target": tgt, "gate_sets": gate_sets, "kit": gate_sets["ms"]["kit"]}
        cases.append(case)
        print(f"{c['id']:34s} shard {was['shard_shots']:>9,} -> {tgt['shard_shots']:>11,}   errors "
              f"{was['errors']} -> {tgt['errors']}   ceiling {was['max_shots']:,} -> {tgt['max_shots']:,}"
              + ("" if rate else "   (no rate yet: the table's shard)"), flush=True)
    created = a.created or datetime.date.today().isoformat()
    manifest = {**old, "id": a.campaign, "created": created, "seed_base": a.seed_base,
                "title": a.title or old.get("title"),
                "source": {"repository": REPOSITORY, "commit": source_commit()},
                "retargeted": {"from": old["id"], "compiled_at": (old.get("source") or {}).get("commit"),
                               "note": "the same compile as the campaign named in `from`: every circuit keeps its "
                                       "SHA-256; run.py and the targets are new"},
                "cases": cases}
    f = out / f"{a.campaign}.json"
    f.write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"manifest {f.name}: {len(cases)} cases, {sized} sized by their own rate, in {time.time() - t0:.0f} s",
          flush=True)
    return 0


#: a kit's files, and the names the sweep gives them in a point's work folder
KIT_TO_WORK = {"circuit.qasm": "circuit.qasm", "machine.arch.json": "device.arch.json",
               "hardware_program.tsir.json": "prog.cooled.tsir.json", "certificate.qcert.json": "prog.qcert.json"}


def renoise_one(row: dict, part: dict, kit: str, work_root: str, campaign: str, roundtrip: bool,
                noise: str | None = None) -> dict:
    """One gate set of one case: its kit unpacked as a work folder, proved to be the old campaign's
    compile, and its circuit written under the noise model `noise` (default the current releases',
    `sweep.NOISE`) and the release that pins it.  Returns the new row.  When that release carries another
    physics document as well, the kit's machine is priced again under it and the program timed and judged by
    the rules again; nothing is compiled.  A physics that composes the table differently (its `composition`, or
    whether a junction crossing's time adds to its rails', as qccd-physics@8 does both) changes the heat the
    cooling pass reads, so the program it would compile is not the kit's: refused, to be compiled again."""
    import sweep
    from qccd.qec.reproduce import noisy_stim
    from qccd.workspace.tasks import find_release
    t0 = time.time()
    gs = row.get("gate_set") or "ms"
    who = f"{row['code']}/{row['point']} {gs}"
    data = Path(kit).read_bytes()
    if sha256_hex(data) != part["kit"]["sha256"]:
        raise RuntimeError(f"{who}: the kit is not the manifest's ({sha256_hex(data)[:12]} for {part['kit']['sha256'][:12]})")
    work = Path(work_root) / row["code"] / row["point"] / gs
    work.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = set(z.namelist())
        for src, dst in KIT_TO_WORK.items():
            if src in names:
                (work / dst).write_bytes(z.read(src))
            elif src != "certificate.qcert.json":
                raise RuntimeError(f"{who}: the kit has no {src}")
        old_stim = z.read("circuit.stim")
    if sha256_hex(old_stim) != part["stim_sha256"] or part["stim_sha256"] != row["stim"]["sha256"]:
        raise RuntimeError(f"{who}: the kit's circuit.stim is not the manifest's and the row's")
    cooled, arch_p, cert_p = work / "prog.cooled.tsir.json", work / "device.arch.json", work / "prog.qcert.json"
    cert = json.loads(cert_p.read_text(encoding="utf-8")) if cert_p.is_file() else None
    old_rel = find_release(row["release"])
    if roundtrip:
        text, _ex = noisy_stim(str(cooled), str(arch_p), old_rel.circuit_text(), old_rel.detectors(), row["noise"], cert)
        if text.encode("utf-8") != old_stim:
            raise RuntimeError(f"{who}: {row['noise']} does not write the kit's circuit.stim from its program again "
                               f"({sha256_hex(text.encode('utf-8'))[:12]} for {part['stim_sha256'][:12]})")
    noise = noise or sweep.NOISE
    rel = sweep.release(row["code"], noise)
    if rel.circuit_text() != old_rel.circuit_text() or rel.detectors() != old_rel.detectors():
        raise RuntimeError(f"{who}: {rel.id} is not {old_rel.id}'s experiment: the program must be compiled again")
    if (work / "circuit.qasm").read_text(encoding="utf-8") != rel.circuit_text():
        raise RuntimeError(f"{who}: the kit's circuit.qasm is not {rel.id}'s")
    new = {k: v for k, v in row.items() if k not in ("stim", "clifft", "budget", "seconds", "status", "why")}
    new.update(release=rel.id, noise=noise,
               renoised_from={"campaign": campaign, "release": row["release"], "noise": row["noise"],
                              "stim_sha256": part["stim_sha256"], "roundtrip": bool(roundtrip)})
    exp = sweep.load_exp(rel)
    if rel.physics() != old_rel.physics():
        # another physics document: the same program on the same machine, priced again.  The kit's
        # machine must be the old release's pricing of itself (so that pricing it is all that made it),
        # and the program is then timed and judged by the rules again, as a compile's is
        from qccd.arch import paper

        def composed(ph: dict) -> tuple:
            return (ph.get("composition") or {},
                    bool(((ph.get("primitives") or {}).get("shuttle_speed") or {}).get("junction_adds_time")))
        if composed(rel.physics()) != composed(old_rel.physics()):
            raise RuntimeError(f"{who}: {sweep.physics_id(rel)} composes the table otherwise than "
                               f"{sweep.physics_id(old_rel)} (the heat or time of a transport step): the cooling "
                               "pass would choose again, so the point must be compiled again (sweep.py --prepare)")
        if cert is None:
            raise RuntimeError(f"{who}: the kit has no certificate, so its program cannot be judged again")
        doc = json.loads(arch_p.read_text(encoding="utf-8"))
        if paper.machine(doc, physics_doc=old_rel.physics()) != doc:
            raise RuntimeError(f"{who}: the kit's machine is not {old_rel.id}'s pricing of itself: it cannot be "
                               f"priced again, the point must be compiled again")
        arch_p.write_text(json.dumps(paper.machine(doc, physics_doc=rel.physics()), indent=1), encoding="utf-8")
        new["renoised_from"]["physics"] = row.get("physics")
        new["renoised_from"]["T_round_ms"] = row.get("T_round_ms")
        new.update(physics=sweep.physics_id(rel), **sweep.replayed(row["family"], exp, arch_p, cooled, cert))
        if new["rules_failed"]:
            return {**new, "status": "rules_failed", "seconds": round(time.time() - t0, 1)}
    return sweep.prepare_stim(new, rel, exp, cooled, arch_p, cert, work, t0)


def cmd_renoise(a) -> int:
    """Rows and work folders for a campaign on the current releases, from an existing campaign's kits."""
    from concurrent.futures import ProcessPoolExecutor, as_completed
    old = json.loads(Path(a.source).read_text(encoding="utf-8"))
    if old.get("schema") != SCHEMA or old.get("kind", "goal3") != "goal3":
        raise SystemExit(f"{a.source} is not a Goal 3 campaign's manifest ({SCHEMA})")
    out = Path(a.results_out)
    out.mkdir(parents=True, exist_ok=True)
    codes = a.code or sorted({c["code"] for c in old["cases"]})
    todo, done = [], {}
    for code in codes:
        by = {(r["point"], r.get("gate_set") or "ms"): r for r in rows(a.results, code)}
        have = {(r["point"], r.get("gate_set") or "ms"): r for r in rows(out, code)}
        for c in old["cases"]:
            if c["code"] != code:
                continue
            for gs, part in c["gate_sets"].items():
                row = by.get((c["point"], gs))
                if row is None or (row.get("stim") or {}).get("sha256") != part["stim_sha256"]:
                    raise SystemExit(f"{c['id']} {gs}: {a.results} has no row of the circuit {part['stim_sha256'][:12]}")
                got = have.get((c["point"], gs))
                if got and (got.get("renoised_from") or {}).get("stim_sha256") == part["stim_sha256"] \
                        and got.get("status") == "prepared":
                    done[(code, c["point"], gs)] = got            # a resumed run: this one is written
                    continue
                kit = Path(a.kits) / part["kit"]["url"].removeprefix("kits/")
                todo.append((row, part, str(kit)))
    print(f"{len(done)} already written, {len(todo)} to do", flush=True)
    failed, t0 = [], time.time()
    one_each = {"max_tasks_per_child": 1} if sys.version_info >= (3, 11) else {}
    with ProcessPoolExecutor(max_workers=a.workers, **one_each) as ex:
        futs = {ex.submit(renoise_one, r, part, kit, str(a.work), old["id"], not a.no_roundtrip, a.noise): r
                for r, part, kit in todo}
        for f in as_completed(futs):
            r = futs[f]
            gs = r.get("gate_set") or "ms"
            try:
                new = f.result()
            except Exception as exc:  # noqa: BLE001 -- a case that cannot be written is reported
                failed.append(f"{r['code']}/{r['point']} {gs}")
                print(f"{r['code']:9s} {r['point']:24s} {gs:4s} NOT WRITTEN: {type(exc).__name__}: {exc}"[:500], flush=True)
                continue
            with (out / f"{r['code']}.jsonl").open("a", encoding="utf-8", newline="\n") as fh:
                fh.write(json.dumps(new, default=str) + "\n")
            if new.get("status") != "prepared":
                failed.append(f"{r['code']}/{r['point']} {gs} ({new.get('status')})")
            print(f"{r['code']:9s} {r['point']:24s} {gs:4s} {new.get('status'):9s} stim {new['stim']['sha256'][:12]} "
                  f"(was {r['stim']['sha256'][:12]})  {new['seconds']} s", flush=True)
    print(f"{len(todo) - len(failed)} of {len(todo)} written in {time.time() - t0:.0f} s"
          + (f"; FAILED: {'; '.join(failed)}" if failed else ""), flush=True)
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
    b.add_argument("--of", default=None, help="the published campaign whose cases these rows compile again: the "
                                              "manifest is a revision of it (the board draws each of these cases "
                                              "in the place of that campaign's)")
    b.add_argument("--what", default=None, help="with --of: how the cases were compiled again, in a sentence or two")
    b.add_argument("--rates", default=None, help="an earlier campaign's pooled rates (a file or a URL): each "
                   "case's shard is sized to count about 200 logical errors at its own rate")
    r = sub.add_parser("retarget", help="a new campaign from an existing one's kits: today's run.py and "
                                        "error-count targets, nothing compiled")
    r.add_argument("--from", dest="source", type=Path, required=True, help="the existing campaign's manifest")
    r.add_argument("--campaign", required=True, help="the new campaign's id")
    r.add_argument("--kits", type=Path, required=True, help="the existing campaign's kits: the folder holding kits/")
    r.add_argument("--out", type=Path, required=True)
    r.add_argument("--seed-base", type=int, required=True, help="the new campaign's own seed base")
    r.add_argument("--rates", default=None, help="the existing campaign's pooled rates: a file")
    r.add_argument("--rates-url", default=None, help="or the official server to read them from, e.g. "
                   "https://qccd.academy/official")
    r.add_argument("--fetch", default=None, help="the official server to download a missing kit from")
    r.add_argument("--title", default=None)
    r.add_argument("--created", default=None)
    n = sub.add_parser("renoise", help="rows and work folders for a campaign on the current releases' noise "
                                       "model, from an existing campaign's kits: nothing compiled")
    n.add_argument("--from", dest="source", type=Path, required=True, help="the existing campaign's manifest")
    n.add_argument("--kits", type=Path, required=True, help="the existing campaign's kits: the folder holding <code>/")
    n.add_argument("--work", type=Path, required=True, help="the work root to unpack into: <code>/<point>/<gate set>/")
    n.add_argument("--results", type=Path, default=HERE / "results" / "final", help="the existing campaign's rows")
    n.add_argument("--results-out", type=Path, required=True, help="where the new rows go: <code>.jsonl")
    n.add_argument("--code", nargs="*", default=[])
    n.add_argument("--workers", type=int, default=1)
    n.add_argument("--no-roundtrip", action="store_true",
                   help="do not prove each folder by writing the old campaign's circuit again")
    n.add_argument("--noise", default=None,
                   help="the noise model whose release to write the circuits for (default the current releases', "
                        "sweep.NOISE)")
    a = ap.parse_args(argv)
    return {"retarget": cmd_retarget, "renoise": cmd_renoise}.get(a.cmd, cmd_build)(a)


if __name__ == "__main__":
    raise SystemExit(main())
