#!/usr/bin/env python3
"""Run every shard of a Goal 3 batch on this computer.

    python run_all.py claims.json [--jobs J] [--out results] [-- run.py's options]

claims.json is what the Tasks page's "Claim every case" gave you (or `qccd task claim --all`): one claim
per case, each a seed and a number of shots.  For each claim this script downloads the case's kit from
the official server, checks its SHA-256, unzips it under kits/, and runs the kit's own run.py with the
claim's seed and shots.  Each result is written to results/<code>__<point>__<seed>.json, and run.py's
output for it to logs/.  Anything after `--` goes to every run.py, as in `-- --decoder bposd`.

Stopped?  Run it again: a shard whose result is there already is skipped, and a kit already
downloaded is not fetched again.

Then submit every result at once: on the Tasks page press "Submit results" and choose all the files in
results/, or run `qccd task submit results/`.

It needs Python 3.8 or later and nothing but its standard library; each kit's run.py needs stim, numpy and
its decoder (the kit's requirements.txt), and a kit whose noise model leaks (qccd-noise@8 and later) Clifft as well, on
Python 3.12 or later: its run.py samples on every core, so --jobs 1 is the way to run those.  No QCCD code.  Served by qccd.academy/board/goal3/tasks/
(qccd/site/goal3_run_all.py; docs/goal3-tasks.md).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

#: the official server, when claims.json does not say (a claims file from `qccd task claim --all`)
SERVER = "https://qccd.academy/official"
MAX_KIT = 512 * 1024 * 1024
SAY = threading.Lock()


def say(msg: str) -> None:
    with SAY:
        print(msg, flush=True)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def kit_url(claim: dict, server: str) -> str:
    kit = claim.get("kit") or {}
    if kit.get("download_url"):
        return kit["download_url"]
    if kit.get("download"):
        return server.rstrip("/") + kit["download"]
    raise RuntimeError("the claim names no kit download")


def unzip(zpath: Path, into: Path) -> None:
    """Unpack a kit, refusing any member that would land outside its folder."""
    into.mkdir(parents=True, exist_ok=True)
    root = into.resolve()
    with zipfile.ZipFile(zpath) as z:
        for m in z.infolist():
            to = (into / m.filename).resolve()
            if root != to and root not in to.parents:
                raise RuntimeError(f"{zpath.name}: {m.filename} would land outside the kit's folder")
        z.extractall(into)


def fetch(claim: dict, server: str, kits: Path) -> Path:
    """The claim's kit, downloaded once, its SHA-256 the claim's, unpacked."""
    kit = claim["kit"]
    code, point = claim["case"].split("/", 1)
    stem = f"{code}__{point}-{claim.get('gate_set') or 'ms'}"
    zpath, folder = kits / f"{stem}.zip", kits / stem
    marker = folder / ".kit-sha256"
    if marker.is_file() and marker.read_text().strip() == kit["sha256"]:
        return folder
    if not (zpath.is_file() and sha256(zpath) == kit["sha256"]):
        url = kit_url(claim, server)
        req = urllib.request.Request(url, headers={"Accept": "application/zip", "User-Agent": "qccd-run-all"})
        with urllib.request.urlopen(req, timeout=300) as r:
            data = r.read(MAX_KIT + 1)
        if len(data) > MAX_KIT:
            raise RuntimeError(f"{url} is larger than any kit")
        if hashlib.sha256(data).hexdigest() != kit["sha256"]:
            raise RuntimeError(f"{url}: its SHA-256 is not the claim's")
        kits.mkdir(parents=True, exist_ok=True)
        part = zpath.with_name(zpath.name + ".part")
        part.write_bytes(data)
        os.replace(part, zpath)
    unzip(zpath, folder)
    marker.write_text(kit["sha256"])
    return folder


def done_already(out: Path, claim: dict) -> bool:
    try:
        r = json.loads(out.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(r, dict) and r.get("seed") == claim["seed"] and r.get("case") == claim["case"]


def run_one(i: int, n: int, claim: dict, a, extra: list) -> str:
    """One shard: 'done', 'skipped' (its result is there) or 'failed'."""
    code, point = claim["case"].split("/", 1)
    tag = f"[{i}/{n}] {claim['case']} ({claim.get('gate_set') or 'ms'}, seed {claim['seed']})"
    out = a.out / f"{code}__{point}__{claim['seed']}.json"
    if done_already(out, claim):
        say(f"{tag}: done already")
        return "skipped"
    try:
        folder = fetch(claim, a.server, a.kits)
    except Exception as e:                       # a kit that will not come is reported; the rest go on
        say(f"{tag}: FAILED, no kit: {e}")
        return "failed"
    part = out.with_name(out.name + ".part")
    log = a.logs / f"{code}__{point}__{claim['seed']}.log"
    cmd = [a.python, "run.py", "--seed", str(claim["seed"]), "--shots", str(claim["shots"]),
           "--result", str(part.resolve())] + extra
    say(f"{tag}: running {claim['shots']:,} shots")
    t0 = time.time()
    with open(log, "w", encoding="utf-8") as f:
        p = subprocess.run(cmd, cwd=folder, stdout=f, stderr=subprocess.STDOUT)
    if p.returncode != 0 or not part.is_file():
        say(f"{tag}: FAILED (run.py exited {p.returncode}); see {log}")
        return "failed"
    os.replace(part, out)
    try:
        r = json.loads(out.read_text(encoding="utf-8"))
        what = f"{r.get('errors')} errors in {r.get('shots'):,} shots"
    except (OSError, ValueError, TypeError):
        what = "a result"
    say(f"{tag}: {what}, {time.time() - t0:.0f} s")
    return "done"


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    extra = []
    if "--" in argv:
        k = argv.index("--")
        argv, extra = argv[:k], argv[k + 1:]
    ap = argparse.ArgumentParser(prog="run_all.py", description="Run every shard of a Goal 3 batch (claims.json).",
                                 epilog="Anything after -- goes to every run.py, as in: -- --decoder bposd")
    ap.add_argument("claims", type=Path, help="the claims file the Tasks page gave you")
    ap.add_argument("--jobs", type=int, default=1, help="shards run at once (default 1; each takes one core)")
    ap.add_argument("--out", type=Path, default=Path("results"), help="where the results go (default results/)")
    ap.add_argument("--kits", type=Path, default=Path("kits"), help="where the kits are kept (default kits/)")
    ap.add_argument("--logs", type=Path, default=Path("logs"), help="where run.py's output goes (default logs/)")
    ap.add_argument("--server", default=None, help=f"the official server (default claims.json's, else {SERVER})")
    ap.add_argument("--python", default=sys.executable, help="the Python that runs each run.py (default this one)")
    a = ap.parse_args(argv)
    try:
        doc = json.loads(a.claims.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"run_all.py: cannot read {a.claims}: {e}", file=sys.stderr)
        return 2
    claims = doc.get("claims") if isinstance(doc, dict) else None
    if not isinstance(claims, list) or not claims:
        print(f"run_all.py: {a.claims} holds no claims (it should be the claims file the Tasks page gave you)",
              file=sys.stderr)
        return 2
    a.server = (a.server or doc.get("server") or SERVER).rstrip("/")
    for d in (a.out, a.kits, a.logs):
        d.mkdir(parents=True, exist_ok=True)
    n = len(claims)
    say(f"{n} shard(s) of {doc.get('campaign', 'the campaign')} in {doc.get('gate_set', 'ms')}; "
        f"{max(1, a.jobs)} at a time; results in {a.out}/")
    with ThreadPoolExecutor(max_workers=max(1, a.jobs)) as pool:
        got = list(pool.map(lambda ic: run_one(ic[0] + 1, n, ic[1], a, extra), enumerate(claims)))
    k = {s: got.count(s) for s in ("done", "skipped", "failed")}
    say(f"\n{k['done']} run now, {k['skipped']} done before, {k['failed']} failed, of {n}.")
    if k["done"] + k["skipped"]:
        say(f"Submit them all at once: on the Tasks page press Submit results and choose every file in {a.out}/, "
            f"or run: qccd task submit {a.out}")
    if k["failed"]:
        say("Run this script again to retry the shards that failed; the rest are kept.")
    return 1 if k["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
