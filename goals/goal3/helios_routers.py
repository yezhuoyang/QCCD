"""Helios, compiled other ways: the campaign's Helios points again, by another router.

The campaign's Helios rows (helios98 on each code that fits its ring) are compiled by the baseline batch
router, which brings every ion back to the storage ring after each batch.  The user, 2026-12-27: "We don't
replace, instead we show every results on website, with animation (Must be debuggable) and necessary
explanation."  So the campaign's rows stay as they are, and the same circuits on the same machine, under the
same physics and noise model, stand beside them compiled other ways (`WAYS`):

    legs        the campaign's router with `background_cool=True` (qccd/compile/helios_background.py): a
                finished batch waits in leg storage, and the next batch is sorted while a region cools
                (rule HS5).  Compiled here: `compile`.
    scheduler   a dedicated Helios scheduler written for the reproduction of arXiv:2610.24077.  It is kept
                with that reproduction's files, not in this repository: its programmes are judged like any
                other (a programme is judged by the rules whoever wrote it), and each one is in its row's
                zip.  Nothing here compiles them: `--work` must hold them.
    validated   that scheduler as it stood once it reproduced Helios's experiments, now in this repository
                (qccd/compile/helios_scheduler.py): sixteen ions a cooling, the crystal shift and its
                re-cool, trains through the junction.  Its programmes are judged by `helios-shift`, Helios's
                rule set with the re-cool's rule (HS8).  Compiled here: `compile CODE validated`.

These are RECORDED ROWS: each rate was sampled once, on one computer, with the campaign's own kit
(campaign.build_kit: the same run.py, sampler and decoder; seeds `SEED0` + shard number), to the campaign's
400 logical errors.  Nobody cross-checked them, they are in no campaign, and the study's counts and family
bests do not count them.  `goals/goal3/helios_routers.json` holds them, and the Goal 3 page reads it
(qccd/site/goal3.py, `routers`).

A way that names a `sampler` is drawn with it (`run.py --sampler`): the `validated` rows by ScaLERQEC's leakage
sampler, which draws the kit's circuit.clifft many times faster than Clifft, so they rest on far more than 400
logical errors (`sample --errors N --shard-shots S --max-shots M --jobs J`).  A row's shards are one sampler's.

    python goals/goal3/helios_routers.py compile CODE [WAY] --work W    legs (or validated): compile, judge, write the circuits
    python goals/goal3/helios_routers.py sample CODE WAY --work W       shards of the row's kit, to 400 errors
    python goals/goal3/helios_routers.py pages --work W --out OUT       each row's design page (pages.build)
    python goals/goal3/helios_routers.py zips --work W --out OUT        each row's kit, as its page links it
    python goals/goal3/helios_routers.py collect --work W [--campaign FILE]    helios_routers.json, pages.json

A row's folder is `<W>/<way>/<code>/` (`row.json`, `shards/`, `kit/`, and the compile in `helios98/ms/`).
`--campaign` is the board's campaign as the official service serves it (`/v1/campaigns/<id>`): the Helios
row and every other family's best are copied from it, for a page that cannot reach the service.
`collect` keeps the file's row of a (code, way) that `--work` does not hold.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
for p in (ROOT, ROOT / "Codesign" / "scripts", HERE):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

#: the campaign's Helios point, and the codes it is a case of
POINT = "helios98"
CODES = ("surface3", "surface5", "color3", "color5", "color7")
#: the first shard's seed: shard i is drawn with SEED0 + i
SEED0 = 20261226000
OUT = HERE / "helios_routers.json"

#: the other ways.  `name` is what a row is called, `stem` its page's file under board/goal3/p/<code>/,
#: `compiler` what its page and its kit say compiled it.  (Names of 2026-12-27 and, `validated`, 2026-12-30: the
#: user's to change.)
WAYS = {
    "legs": {
        "name": "the campaign's router, with leg storage and background cooling",
        "stem": POINT + "_leg_storage",
        "compiler": "the baseline Helios batch router with leg storage and background cooling "
                    "(qccd/compile/helios_background.py)",
        "in_repository": True,
    },
    "scheduler": {
        "name": "a dedicated scheduler (another compiler)",
        "stem": POINT + "_scheduler",
        "compiler": "a dedicated Helios scheduler, written for the reproduction of arXiv:2610.24077 and kept "
                    "with that reproduction's files (not in this repository)",
        "in_repository": False,
    },
    "validated": {
        "name": "the dedicated scheduler, as validated against Helios's experiments",
        "stem": POINT + "_validated",
        "compiler": "the dedicated Helios scheduler (qccd/compile/helios_scheduler.py): sixteen a cooling, the "
                    "crystal shift, trains through the junction",
        "in_repository": True,
        # what draws its shards (the kit's `run.py --sampler`); the other ways are drawn by the kit's default, Clifft
        "sampler": "scalerqec",
    },
}

#: what a way that is compiled here asks of the campaign's point (goals/goal3/sweep.py reads the flag)
ASKS = {"legs": {"background_cool": True}, "validated": {"scheduler": True}}


def folder(work: Path, way: str, code: str) -> Path:
    return work / way / code


def compiled(work: Path, way: str, code: str) -> Path:
    return folder(work, way, code) / POINT / "ms"


def load_row(work: Path, way: str, code: str) -> dict | None:
    f = folder(work, way, code) / "row.json"
    if not f.is_file():
        return None
    row = json.loads(f.read_text(encoding="utf-8"))
    # the row says which way it is, and who compiled it (a scheduler's row was written through the router's hook)
    return {**row, "way": way, "compiler": WAYS[way]["compiler"]}


def point(code: str, way: str = "legs") -> dict:
    """The campaign's Helios point of this code, asked for one of the ways compiled here (`ASKS`)."""
    import sweep
    from families import points_for
    meta = json.loads((HERE / "codes" / f"{code}_z" / "meta.json").read_text(encoding="utf-8"))
    p = next(p for p in points_for("Helios", meta) if p["name"] == POINT)
    return {**p, "speed_m_s": sweep.FINAL_SPEED, "gate_set": "ms", **ASKS[way]}


def cmd_compile(a) -> int:
    import sweep
    way = a.way
    if way not in ASKS:
        raise SystemExit(f"{way}: nothing here compiles it; --work must hold its programmes")
    root = a.work / way
    row = sweep.grade(a.code, point(a.code, way), str(root), prepare=True)
    if row.get("status") == "prepared" and way == "legs":
        from qccd.ir.tsir import TSIR
        from qccd.verify.replay import background_spans
        spans = background_spans(TSIR.load(str(compiled(a.work, "legs", a.code) / "prog.cooled.tsir.json")))
        row["background_coolings"] = len(spans)
        row["background_with_nothing_under"] = sum(1 for _, _, under in spans.values() if not under)
    folder(a.work, way, a.code).mkdir(parents=True, exist_ok=True)
    (folder(a.work, way, a.code) / "row.json").write_text(json.dumps(row, indent=1, default=str), encoding="utf-8")
    print(json.dumps({k: row.get(k) for k in ("code", "status", "why", "T_round_ms", "cools", "rules_failed",
                                              "background_coolings", "background_with_nothing_under",
                                              "instructions", "seconds")}, default=str))
    return 0 if row.get("status") == "prepared" else 1


def pooled(shards: Path) -> tuple[int, int, list[int]]:
    k = n = 0
    seeds = []
    for f in sorted(shards.glob("r_*.json")):
        j = json.loads(f.read_text(encoding="utf-8"))
        k += int(j["errors"])
        n += int(j["shots"])
        if j.get("seed") is not None:
            seeds.append(int(j["seed"]))
    return k, n, seeds


def kit_point(row: dict, work: Path, rate: float | None):
    """The row as the reproduce builder's `Point`: the campaign's kit of it, saying what it is."""
    import dataclasses
    import campaign
    way = WAYS[row["way"]]
    pt = campaign.point_of(row, work, "none (a recorded row of goals/goal3/helios_routers.json)", rate)
    how = f"--sampler {way['sampler']} " if way.get("sampler") else ""
    return dataclasses.replace(pt, note=(
        f"This is a kit of no campaign. It is the Helios point of the study's campaign compiled another way, by "
        f"{way['compiler']}, and judged by the rule set `{row['rule_set']}`, with its noisy circuit fixed. Its "
        f"rate on the Goal 3 page was sampled once, on one computer, with this kit: `run.py {how}--seed {SEED0}+i "
        f"--shots <shard> --result r_i.json` for shard i = 0, 1, ... until the logical errors its row states were "
        f"pooled (400 at least)."))


def kit_zip(row: dict, work: Path, rate: float | None) -> bytes:
    """The row's kit, checked to hold the circuits the row's shards were sampled from."""
    import hashlib
    import io
    from qccd.qec.reproduce import build
    data, _ = build(kit_point(row, work, rate))
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for name, key in (("circuit.stim", "stim"), ("circuit.clifft", "clifft")):
            want = (row.get(key) or {}).get("sha256")
            got = hashlib.sha256(z.read(name)).hexdigest() if name in z.namelist() else None
            if got != want:
                raise RuntimeError(f"{row['code']} {row['way']}: the kit's {name} is not the row's")
    return data


def rate_estimate(code: str, here: Path | None = None) -> float | None:
    """The rate a kit's shard is sized by: the one the row's shards were drawn with, where its kit is there
    (`here`/kit), else the campaign's Helios row of this code."""
    kit = here / "kit" / "experiment.json" if here else None
    if kit and kit.is_file():
        return json.loads(kit.read_text(encoding="utf-8"))["target"].get("rate_estimate")
    f = OUT
    if f.is_file():
        c = (json.loads(f.read_text(encoding="utf-8")).get("campaign_rows") or {}).get(code) or {}
        if c.get("errors") and c.get("shots"):
            return c["errors"] / c["shots"]
    return None


def cmd_sample(a) -> int:
    row = load_row(a.work, a.way, a.code)
    if row is None or row.get("status") != "prepared":
        raise SystemExit(f"{a.code} {a.way}: no prepared row")
    here = folder(a.work, a.way, a.code)
    kit = here / "kit"
    if not (kit / "run.py").is_file():
        import io
        with zipfile.ZipFile(io.BytesIO(kit_zip(row, compiled(a.work, a.way, a.code), rate_estimate(a.code)))) as z:
            z.extractall(kit)
    tgt = json.loads((kit / "experiment.json").read_text(encoding="utf-8"))["target"]
    shards = here / "shards"
    shards.mkdir(exist_ok=True)
    # the way's sampler (run.py's own, Clifft for a leaking circuit, unless the way names another)
    sampler = WAYS[a.way].get("sampler")
    drawn = {(json.loads(f.read_text(encoding="utf-8")).get("sampler") or {}).get("name") for f in shards.glob("r_*.json")}
    if drawn - {sampler or "clifft"}:
        raise SystemExit(f"{a.code} {a.way}: {shards} holds shards drawn by {sorted(map(str, drawn))}, not by "
                         f"{sampler or 'clifft'}: a row's shards are one sampler's")
    size = a.shard_shots or int(tgt["shard_shots"])
    ceiling = a.max_shots or int(tgt["max_shots"])
    i = len(list(shards.glob("r_*.json")))
    while pooled(shards)[0] < a.errors and pooled(shards)[1] < ceiling:
        # `--jobs` shards at once, each with its own seed: a slow decoder's shards run side by side
        procs = [subprocess.Popen([sys.executable, "-I", "run.py", "--seed", str(SEED0 + j), "--shots", str(size),
                                   "--result", str(shards / f"r_{j:03d}.json"), "--workers", str(a.workers),
                                   *(["--sampler", sampler] if sampler else [])],
                                  cwd=str(kit), stdout=subprocess.DEVNULL) for j in range(i, i + a.jobs)]
        if any(p.wait() for p in procs):
            raise SystemExit(f"{a.code} {a.way}: a shard of {i}..{i + a.jobs - 1} failed")
        i += a.jobs
        k, n, _ = pooled(shards)
        print(f"{a.code} {a.way} shard {i}: pooled {k}/{n}", flush=True)
    return 0


def rate(code: str, way: str, work: Path) -> dict | None:
    """The row's pooled rate per round, as the campaign states a case's (qccd/official/campaigns.py)."""
    from qccd.qec.decode import per_round, wilson
    here = folder(work, way, code)
    k, n, seeds = pooled(here / "shards") if (here / "shards").is_dir() else (0, 0, [])
    if not n:
        return None
    exp = json.loads((here / "kit" / "experiment.json").read_text(encoding="utf-8"))
    rounds = int(exp["experiment"]["rounds"])
    lo, hi = wilson(k, n)
    first = json.loads(sorted((here / "shards").glob("r_*.json"))[0].read_text(encoding="utf-8"))
    return {"errors": k, "shots": n, "rounds": rounds, "per_round": per_round(k / n, rounds),
            "per_round_lo": per_round(lo, rounds), "per_round_hi": per_round(hi, rounds),
            "decoder": exp["decoder"].get("label") or exp["decoder"]["name"], "sampler": first.get("sampler"),
            "shards": len(seeds) or len(list((here / "shards").glob("r_*.json"))),
            **({"seeds": [min(seeds), max(seeds)]} if seeds else {})}


def claim(row: dict, r: dict | None, rounds: int) -> str:
    """What the row's page says of it (the Study notes pill and the lede)."""
    t = row["T_ms"]
    s = (f"Helios {POINT}, compiled another way ({WAYS[row['way']]['name']}): {t / rounds:.1f} ms per round over "
         f"{rounds} rounds ({t:.1f} ms in all, {row.get('physics')}); judged by {row['noise']}. ")
    if r:
        s += (f"LER per round {r['per_round']:.2e}, 95% interval {r['per_round_lo']:.1e} to {r['per_round_hi']:.1e} "
              f"({r['errors']} logical errors in {r['shots']:,} shots), sampled once on one computer with the "
              f"campaign's kit"
              + (" and ScaLERQEC's leakage sampler" if (r.get("sampler") or {}).get("name") == "scalerqec" else "")
              + ": a recorded row, in no campaign")
    else:
        s += "Its logical error rate is not sampled yet"
    return s


def rows_at(work: Path, codes=(), ways=()) -> list[tuple[str, str, dict]]:
    out = []
    for code in CODES:
        for way in WAYS:
            if (codes and code not in codes) or (ways and way not in ways):
                continue
            row = load_row(work, way, code)
            if row is not None and row.get("status") == "prepared":
                out.append((code, way, row))
    return out


def cmd_pages(a) -> int:
    import pages
    import sweep
    index_p = a.out / "pages.json"
    index = json.loads(index_p.read_text(encoding="utf-8")) if index_p.exists() else {}
    for code, way, row in rows_at(a.work, a.code, a.way):
        rel = sweep.release(code)
        exp = sweep.load_exp(rel)
        stem = WAYS[way]["stem"]
        if a.missing and any((a.out / code / f"{stem}.html{x}").is_file() for x in ("", ".gz")):
            continue
        m = pages.build(row, compiled(a.work, way, code), rel, exp, a.out, gz=a.gzip, stem=stem,
                        label=WAYS[way]["name"], claim=claim(row, rate(code, way, a.work), 2 * exp.rounds),
                        # the kit is served as board/goal3/routers/<code>/<stem>.zip: two folders up and down
                        reproduce={"href": f"../../routers/{code}/{stem}.zip", "name": f"{code}_{stem}.zip"})
        index.setdefault(code, {})[stem] = {**m, "way": way}
        index_p.write_text(json.dumps(index, indent=1, sort_keys=True), encoding="utf-8")
        print(f"{code:9s} {stem:22s} {m['bytes'] / 1e6:6.1f} MB  rules failed {m['rules_failed']}", flush=True)
    return 0


def cmd_zips(a) -> int:
    for code, way, row in rows_at(a.work, a.code, a.way):
        dst = a.out / code / f"{WAYS[way]['stem']}.zip"
        if a.missing and dst.is_file():
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(kit_zip(row, compiled(a.work, way, code), rate_estimate(code, folder(a.work, way, code))))
        print(f"{code:9s} {way:10s} {dst.stat().st_size / 1e6:6.2f} MB", flush=True)
    return 0


def campaign_rows(doc: dict) -> tuple[dict, dict]:
    """From the board's campaign as served: each code's Helios row, and every other family's fastest round
    and lowest rate (a rate counts once it rests on the precision standard's errors, as on the page)."""
    from qccd.qec.precision import COMPARE_ERRORS
    mine: dict = {}
    others: dict = {}
    for k in doc["cases"]:
        code, _, name = k["id"].partition("/")
        if code not in CODES:
            continue
        case = next((c for c in doc["manifest"]["cases"] if c["id"] == k["id"]), {})
        fam, t = case.get("family"), case.get("T_round_ms")
        r = k.get("rate") or {}
        if fam == "Helios" and name == POINT:
            mine[code] = {"T_round_ms": t, "errors": k.get("errors"), "shots": k.get("shots"),
                          "per_round": r.get("per_round"), "per_round_lo": r.get("per_round_lo"),
                          "per_round_hi": r.get("per_round_hi"), "contributors": len(k.get("contributors") or [])}
            continue
        o = others.setdefault(code, {}).setdefault(fam, {"t": None, "l": None})
        if t is not None and (o["t"] is None or t < o["t"]["T_round_ms"]):
            o["t"] = {"point": name, "T_round_ms": t}
        if r.get("per_round") and (k.get("errors") or 0) >= COMPARE_ERRORS and (
                o["l"] is None or r["per_round"] < o["l"]["per_round"]):
            o["l"] = {"point": name, "per_round": r["per_round"]}
    return mine, others


def cmd_collect(a) -> int:
    import sweep
    old = json.loads(OUT.read_text(encoding="utf-8")) if OUT.is_file() else {}
    doc = {"point": POINT, "ways": {w: {k: v for k, v in d.items()} for w, d in WAYS.items()},
           "seed0": SEED0, "campaign": old.get("campaign"), "campaign_read": old.get("campaign_read"),
           "campaign_rows": old.get("campaign_rows") or {}, "others": old.get("others") or {}, "rows": []}
    if a.campaign:
        served = json.loads(a.campaign.read_text(encoding="utf-8"))
        doc["campaign"] = served["campaign"]["id"] if isinstance(served.get("campaign"), dict) else served["campaign"]
        doc["campaign_read"] = a.read
        doc["campaign_rows"], doc["others"] = campaign_rows(served)
    pages_p = HERE / "pages.json"
    site_pages = json.loads(pages_p.read_text(encoding="utf-8"))
    built = json.loads((a.pages / "pages.json").read_text(encoding="utf-8")) if a.pages else {}
    kept = {(r["code"], r["way"]): r for r in old.get("rows") or []}
    for code in CODES:
        rel = sweep.release(code)
        for way, w in WAYS.items():
            row = load_row(a.work, way, code)
            if row is None or row.get("status") != "prepared":
                if (code, way) in kept:             # made from another work folder: the file's row stays
                    doc["rows"].append(kept[(code, way)])
                continue
            r = rate(code, way, a.work)
            page = (built.get(code) or {}).get(w["stem"]) or (site_pages.get(code) or {}).get(w["stem"])
            if page:
                site_pages.setdefault(code, {})[w["stem"]] = page
            doc["rows"].append({
                "code": code, "way": way, "release": rel.id, "noise": row["noise"], "physics": row["physics"],
                "rule_set": row["rule_set"], "rules_failed": row.get("rules_failed") or [],
                "T_ms": row["T_ms"], "T_round_ms": row["T_round_ms"], "instructions": row.get("instructions"),
                "cools": row.get("cools"),
                **{k: row[k] for k in ("background_coolings", "background_with_nothing_under") if k in row},
                "stim_sha256": (row.get("stim") or {}).get("sha256"),
                "clifft_sha256": (row.get("clifft") or {}).get("sha256"),
                **({"page": page["page"]} if page else {}),
                "zip": f"routers/{code}/{w['stem']}.zip",
                **({"ler": r} if r else {})})
    OUT.write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    pages_p.write_text(json.dumps(site_pages, indent=1, sort_keys=True), encoding="utf-8")
    for r in doc["rows"]:
        print(f"{r['code']:9s} {r['way']:10s} {r['T_round_ms']:8.1f} ms  "
              + (f"{r['ler']['per_round']:.2e} ({r['ler']['errors']}/{r['ler']['shots']})" if r.get("ler") else "no rate")
              + ("" if r.get("page") else "  NO PAGE"))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (("compile", cmd_compile), ("sample", cmd_sample), ("pages", cmd_pages), ("zips", cmd_zips),
                     ("collect", cmd_collect)):
        s = sub.add_parser(name)
        s.set_defaults(fn=fn)
        s.add_argument("--work", type=Path, required=True)
        if name in ("compile", "sample"):
            s.add_argument("code", choices=CODES)
        if name == "compile":
            s.add_argument("way", nargs="?", choices=sorted(ASKS), default="legs")
        if name == "sample":
            s.add_argument("way", choices=sorted(WAYS))
            s.add_argument("--workers", type=int, default=3)
            s.add_argument("--errors", type=int, default=400)
            s.add_argument("--shard-shots", type=int, default=None, help="a shard's shots (default: the kit's)")
            s.add_argument("--max-shots", type=int, default=None, help="the ceiling on pooled shots (default: the kit's)")
            s.add_argument("--jobs", type=int, default=1, help="shards drawn at once")
        if name in ("pages", "zips"):
            s.add_argument("--out", type=Path, required=True)
            s.add_argument("--code", nargs="*", default=[])
            s.add_argument("--way", nargs="*", default=[])
            s.add_argument("--missing", action="store_true", help="only the rows that have none in --out yet")
        if name == "pages":
            s.add_argument("--gzip", action="store_true", help="keep only <page>.html.gz, as the site serves them: they load the site's Studio")
        if name == "collect":
            s.add_argument("--campaign", type=Path, default=None,
                           help="the board's campaign as the official service serves it (/v1/campaigns/<id>)")
            s.add_argument("--read", default=None, help="the day that file was read, e.g. 2026-12-27")
            s.add_argument("--pages", type=Path, default=None, help="the folder `pages` wrote (its pages.json)")
    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
