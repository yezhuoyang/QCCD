"""Goal 3 tasks on this computer: claim a shard, fetch the case's kit, sample it, submit the result.

docs/goal3-tasks.md is the contract.  The official service (qccd/official/campaigns.py) hands a
signed-in person one seed of one case; the case's KIT (a zip the operator built from the final
compile) samples its fixed stim circuit with that seed and decodes it:

    python run.py --seed S --shots N --result result.json

and the result goes back to the server, which checks it against the kit and the claim and keeps
it either way.  Nothing here needs the QCCD compiler -- the kit needs stim, numpy and its decoder.

The kit is fetched from the official service (`/v1/campaigns/<c>/kits/<code>/<point>.zip`), or
failing that from the manifest's `kit.url` on the Goal 3 page, and is used only when its SHA-256
is the manifest's.  Kits and results are kept under `~/.qccd/tasks` (`QCCD_TASKS_DIR` moves it),
so a result that could not be uploaded can be sent later with `qccd task submit <file>`.

Many at once (2026-12-05: "there are 231 cases for each gate set; it would be easier to submit all
results at once"): `claim_all` claims one shard of every case in a gate set in one request (the
claims are kept under `~/.qccd/tasks/claims`, for a run by hand), `do_all` samples each and submits
them together, and `submit_files` sends any number of result files, or every result in a folder, in
batches the server checks one by one (`qccd task claim --all`, `qccd task run --all`,
`qccd task submit <files or folders>`).

Each case has a circuit (and a kit) per gate set: a claim names one (`ms`, the default, or
`rzz`).  The decoder is the person's choice, declared in the result: one run.py ships
(`--decoder pymatching|bposd|beam`, settings with `--decoder-config JSON`), or their own
(`--decoder-module my_decoder.py:make --decoder-name N --decoder-version V`), whose result must
also say what it is and where it comes from (`--decoder-description`, `--decoder-url`: written
into the result before it is uploaded; run.py puts the file's text in `decoder.source`).

Signing in is the person's (account.py): `qccd login`, or Sign in in the Studio, gives this
computer the key that submits designs, claims and submits tasks, credited to them.  The CLI
(`qccd task ...`) and the workspace's agent tools (qccd_task_list / qccd_task_next /
qccd_task_submit, features.py) both call this module.  The CLI refuses a task while nobody is
signed in; the workspace's task job WAITS for the person instead (`wait_for_signin`, at most
SIGNIN_WAIT_S): its card in the chat offers Sign in, and the job goes on by itself once the key
arrives, so an agent asked to do Goal 3 does not stop at the sign-in.  An agent never signs in.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Callable

from .account import OfficialHTTPError, credential, official_call, server_url

__all__ = ["TaskError", "tasks_dir", "campaigns", "resolve_campaign", "campaign_status", "claim", "fetch_kit",
           "run_shard", "submit", "submit_file", "do_one", "record_line", "status_lines", "TasksMixin",
           "decoder_flags", "complete_result", "SHIPPED", "wait_for_signin", "SIGNIN_WAIT_S", "claim_all",
           "submit_many", "submit_files", "result_files", "do_all", "BATCH", "RESULT_SCHEMA"]

#: the decoders run.py ships (qccd/official/campaigns.py SHIPPED_DECODERS), and the package whose
#: version a result names when run.py did not
SHIPPED = {"pymatching": "pymatching", "bposd": "ldpc", "beam": "beam"}

MAX_KIT = 512 * 1024 * 1024
#: the most cases or results the server takes in one batch (qccd/official/campaigns.py MAX_BATCH)
BATCH = 500
RESULT_SCHEMA = "qccd.goal3_result.v1"
MAX_UNPACKED = 2 * 1024 * 1024 * 1024

#: how long the workspace's task job waits for the person to sign in before it gives up
SIGNIN_WAIT_S = 15 * 60
#: what the waiting job says, to the person on its card and to the agent that started it
SIGNIN_WAITING = ("waiting for you to sign in to qccd.academy (Sign in on this card, or in the Studio's "
                  "Leaderboard panel, or `qccd login` in a terminal): the task starts by itself once you do")
SIGNIN_AGAIN = ("qccd.academy no longer accepts this computer's key (signed out, or revoked on the site): "
                + SIGNIN_WAITING.replace("to sign in", "to sign in again", 1))


class TaskError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def tasks_dir() -> Path:
    p = os.environ.get("QCCD_TASKS_DIR")
    return Path(p) if p else Path.home() / ".qccd" / "tasks"


def _server(server: str | None) -> str:
    return (server or server_url()).rstrip("/")


def _site(server: str) -> str:
    """The website the Goal 3 page is on: QCCD_SITE_URL, else the official server's host."""
    s = os.environ.get("QCCD_SITE_URL")
    if s:
        return s.rstrip("/")
    return server[: -len("/official")] if server.endswith("/official") else server


def _q(v: str) -> str:
    return urllib.parse.quote(str(v), safe="@/")


def _call(method: str, path: str, body=None, *, server: str, token: str | None = None):
    try:
        return official_call(method, path, body, token=token, server=server, timeout=60)
    except OfficialHTTPError as e:
        raise TaskError(e.code, str(e)) from None


def _token(server: str) -> str:
    c = credential(server)
    if not c:
        raise TaskError("not_signed_in", "this computer is not signed in to qccd.academy: run `qccd login` first "
                        "(a task is credited to the person who runs it)")
    return c["token"]


def wait_for_signin(server: str | None = None, *, cancel: threading.Event | None = None,
                    refused: str | None = None, wait_s: float | None = None,
                    on_wait: Callable[[], None] = lambda: None) -> str:
    """'signed_in' once this computer holds a key for `server` other than `refused` (one the server
    turned away) -- at once if it already does --, 'cancelled', or 'timeout' after `wait_s`
    (default SIGNIN_WAIT_S).  It only watches the credentials file: the sign-in itself is the
    person's (the Studio's Sign in, or `qccd login`, in any process).  `on_wait` runs once, when
    it starts to wait."""
    srv = _server(server)
    deadline = time.time() + (SIGNIN_WAIT_S if wait_s is None else wait_s)
    waiting = False
    while True:
        c = credential(srv)
        if c and c["token"] != refused:
            return "signed_in"
        if cancel is not None and cancel.is_set():
            return "cancelled"
        if time.time() >= deadline:
            return "timeout"
        if not waiting:
            waiting = True
            on_wait()
        if cancel is not None:
            cancel.wait(1.0)
        else:
            time.sleep(1.0)


def _span(s: float) -> str:
    return f"{round(s / 60)} minutes" if s >= 120 else f"{round(s)} seconds"


# ---------------------------------------------------------------------- reading

def campaigns(server: str | None = None) -> list:
    return _call("GET", "/v1/campaigns", server=_server(server)).get("campaigns") or []


def resolve_campaign(cid: str | None, server: str | None = None) -> str:
    """The campaign named, else the newest open one with unfinished cases, else the newest open one;
    a closed campaign (no new claims) only when it is named."""
    if cid:
        return cid
    cs = [c for c in campaigns(server) if not c.get("closed")]
    if not cs:
        raise TaskError("no_campaign", "the official server has no open Goal 3 campaign")
    open_ = [c for c in cs if (c.get("counts") or {}).get("unfinished")]
    return (open_ or cs)[0]["id"]


def campaign_status(cid: str | None = None, server: str | None = None) -> dict:
    srv = _server(server)
    cid = resolve_campaign(cid, srv)
    return _call("GET", f"/v1/campaigns/{_q(cid)}", server=srv)


def _variant_name(v: dict) -> str:
    d = v.get("decoder") or {}
    cfg = json.dumps(d.get("config"), sort_keys=True, separators=(",", ":")) if d.get("config") else ""
    return f"{v.get('gate_set')} {d.get('name')} {d.get('version')}" + (f" {cfg}" if cfg else "")


def _brief(case: dict) -> dict:
    r = case.get("rate") or {}
    return {"case": case["id"], "status": case["status"], "shots": case["shots"], "errors": case["errors"],
            "per_round": r.get("per_round"), "per_round_lo": r.get("per_round_lo"),
            "per_round_hi": r.get("per_round_hi"), "contributors": case.get("contributors") or [],
            "target": case.get("target"), "disagreeing": len(case.get("disagreeing") or []),
            "gate_sets": case.get("gate_sets"), "gate_sets_refused": case.get("gate_sets_refused"),
            "variants": [{"vid": v["vid"], "variant": _variant_name(v), "reference": v["reference"],
                          "status": v["status"], "shots": v["shots"], "errors": v["errors"],
                          "per_round": (v.get("rate") or {}).get("per_round"), "contributors": v["contributors"],
                          "zip": v.get("zip")} for v in case.get("variants") or []]}


def _sci(x) -> str:
    return "-" if x is None else f"{x:.2e}"


def status_lines(st: dict) -> list[str]:
    m = st.get("manifest") or {}
    counts: dict = {}
    for c in st["cases"]:
        counts[c["status"]] = counts.get(c["status"], 0) + 1
    out = [f"{st['campaign']}: {m.get('title', '')}  ("
           + ", ".join(f"{counts.get(k, 0)} {k}" for k in ("finished", "unfinished", "disputed")) + ")"]
    for c in st["cases"]:
        t = c.get("target") or {}
        r = c.get("rate") or {}
        out.append(f"  {c['status']:10s} {c['id']:28s} {c['errors']:>6}/{t.get('errors', '?')} errors "
                   f"{c['shots']:>10}/{t.get('max_shots', '?')} shots  per round {_sci(r.get('per_round'))} "
                   f"[{_sci(r.get('per_round_lo'))}, {_sci(r.get('per_round_hi'))}]  "
                   f"by {', '.join(c.get('contributors') or []) or '-'}"
                   + (f"  (gate sets {', '.join(c['gate_sets'])})" if c.get("gate_sets") else ""))
        for v in c.get("variants") or []:
            if v.get("reference") and v.get("vid") == c.get("reference_vid"):
                continue
            vr = v.get("rate") or {}
            out.append(f"      {v['status']:10s} {_variant_name(v)}: {v['errors']} errors in {v['shots']} shots, "
                       f"per round {_sci(vr.get('per_round'))}, by {', '.join(v.get('contributors') or [])}")
    return out


# ---------------------------------------------------------------------- one shard

def claim(cid: str | None = None, case: str | None = None, server: str | None = None,
          gate_set: str | None = None) -> dict:
    srv = _server(server)
    tok = _token(srv)
    cid = resolve_campaign(cid, srv)
    body = {"case": case} if case else {}
    if gate_set:
        body["gate_set"] = gate_set
    try:
        return _call("POST", f"/v1/campaigns/{_q(cid)}/claim", body, server=srv, token=tok)
    except TaskError as e:
        if e.code == "unauthorized":         # a key signed out or revoked on the site
            raise TaskError("signed_out", "qccd.academy no longer accepts this computer's key (signed out, or "
                            "revoked on the site): sign in again (`qccd login`)") from None
        raise


def claim_all(cid: str | None = None, server: str | None = None, gate_set: str | None = None,
              cases: list | None = None) -> dict:
    """One shard of every case in a gate set (or of the cases named), in one request.  The answer --
    every claim (seed, shots, kit, command) and every case passed over with why -- is also written to
    tasks_dir()/claims, so a person running the kits by hand keeps their seeds (`file`)."""
    srv = _server(server)
    tok = _token(srv)
    cid = resolve_campaign(cid, srv)
    body: dict = {}
    if gate_set:
        body["gate_set"] = gate_set
    if cases:
        body["cases"] = list(cases)
    try:
        out = _call("POST", f"/v1/campaigns/{_q(cid)}/claims", body, server=srv, token=tok)
    except TaskError as e:
        if e.code == "unauthorized":
            raise TaskError("signed_out", "qccd.academy no longer accepts this computer's key (signed out, or "
                            "revoked on the site): sign in again (`qccd login`)") from None
        raise
    f = tasks_dir() / "claims" / f"{cid.replace('@', '_')}__{out['gate_set']}__{time.strftime('%Y%m%d-%H%M%S')}.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    return {**out, "file": str(f)}


def decoder_flags(decoder: str | None = None, config: str | None = None, module: str | None = None,
                  name: str | None = None, version: str | None = None, extra: str | None = None) -> list:
    """run.py's decoder options: one it ships (with its settings), or a module of the person's own.
    A module given as a file is made absolute, since run.py runs inside the kit's folder."""
    import shlex
    out: list = []
    if module:
        if decoder:
            raise TaskError("bad_request", "--decoder names one run.py ships; --decoder-module is your own: one, not "
                            "both")
        path, sep, factory = module.rpartition(":")
        if not sep or not factory or not path:
            raise TaskError("bad_request", "--decoder-module is <file.py or module>:<factory>, e.g. my_decoder.py:make")
        if path.endswith(".py"):
            p = Path(path).expanduser().resolve()
            if not p.is_file():
                raise TaskError("bad_request", f"--decoder-module: no file {path}")
            path = str(p)
        out += ["--decoder-module", f"{path}:{factory}"]
        if name:
            out += ["--decoder-name", name]
        if version:
            out += ["--decoder-version", version]
    elif decoder:
        if decoder not in SHIPPED:
            raise TaskError("bad_request", f"--decoder is one run.py ships ({', '.join(SHIPPED)}); a decoder of your "
                            "own is --decoder-module")
        out += ["--decoder", decoder]
    if config:
        try:
            json.loads(config)
        except ValueError:
            raise TaskError("bad_request", "--decoder-config must be JSON, e.g. '{\"osd_order\": 7}'") from None
        out += ["--decoder-config", config]
    if extra:
        out += shlex.split(extra)
    return out


def complete_result(res: dict, gate_set: str | None = None, description: str | None = None,
                    url: str | None = None) -> dict:
    """What the person declares that run.py could not know: the gate set it was claimed in, a
    shipped decoder's version (from the versions run.py recorded), and a decoder of their own's
    description and URL."""
    if gate_set and not res.get("gate_set"):
        res["gate_set"] = gate_set
    dec = res.get("decoder")
    if isinstance(dec, dict):
        if not dec.get("version") and dec.get("name") in SHIPPED:
            v = (res.get("versions") or {}).get(SHIPPED[dec["name"]])
            if v:
                dec["version"] = v
        if description:
            dec["description"] = description
        if url:
            dec["url"] = url
        dec.setdefault("config", {})
    return res


def _download(url: str, token: str | None, limit: int) -> bytes:
    req = urllib.request.Request(url, headers={"Accept": "application/zip"})
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=120) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise TaskError("kit_too_large", f"{url} is larger than the manifest says")
    return data


def _safe_unzip(data_path: Path, dest: Path) -> None:
    """Extract a kit: no absolute paths, no `..`, no links, bounded size."""
    tmp = dest.with_name(dest.name + ".unpacking")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    total = 0
    with zipfile.ZipFile(data_path) as z:
        for info in z.infolist():
            name = info.filename.replace("\\", "/")
            parts = [p for p in name.split("/") if p not in ("", ".")]
            if name.startswith("/") or ":" in name or ".." in parts:
                raise TaskError("kit_unsafe", f"the kit has an unsafe path: {info.filename!r}")
            if stat.S_ISLNK(info.external_attr >> 16):
                raise TaskError("kit_unsafe", f"the kit has a link: {info.filename!r}")
            total += info.file_size
            if total > MAX_UNPACKED:
                raise TaskError("kit_unsafe", "the kit unpacks to more than 2 GB")
            if info.is_dir() or not parts:
                continue
            out = tmp.joinpath(*parts)
            out.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as src, open(out, "wb") as dst:
                shutil.copyfileobj(src, dst)
    shutil.rmtree(dest, ignore_errors=True)
    os.replace(tmp, dest)


def fetch_kit(c: dict, server: str | None = None, log: Callable[[str], None] = lambda m: None) -> Path:
    """The claimed case's kit, unpacked, its SHA-256 the manifest's.  Kept between shards."""
    srv = _server(server)
    kit = c["kit"]
    code, point = c["case"].split("/", 1)
    home = tasks_dir() / "kits" / c["campaign"] / code
    home.mkdir(parents=True, exist_ok=True)
    stem = f"{point}-{c.get('gate_set') or 'ms'}"
    zpath, unpacked = home / f"{stem}.zip", home / stem
    marker = unpacked / ".qccd-kit-sha256"
    if unpacked.is_dir() and marker.is_file() and marker.read_text().strip() == kit["sha256"]:
        return unpacked
    have = zpath.is_file() and hashlib.sha256(zpath.read_bytes()).hexdigest() == kit["sha256"]
    if not have:
        tried = []
        sources = [(srv + kit["download"], _token(srv)) if kit.get("download") else None,
                   (_site(srv) + "/board/goal3/" + kit["url"].lstrip("/"), None)]
        data = None
        for src in [s for s in sources if s]:
            try:
                log(f"downloading the kit from {src[0]}")
                got = _download(src[0], src[1], min(int(kit.get("bytes") or MAX_KIT), MAX_KIT))
            except (urllib.error.URLError, OSError, TaskError) as e:
                tried.append(f"{src[0]}: {e}")
                continue
            if hashlib.sha256(got).hexdigest() != kit["sha256"]:
                tried.append(f"{src[0]}: its SHA-256 is not the manifest's")
                continue
            data = got
            break
        if data is None:
            raise TaskError("no_kit", "the kit could not be fetched with the manifest's SHA-256:\n  " + "\n  ".join(tried))
        tmp = zpath.with_suffix(".part")
        tmp.write_bytes(data)
        os.replace(tmp, zpath)
    _safe_unzip(zpath, unpacked)
    marker.write_text(kit["sha256"])
    return unpacked


def run_shard(kit_dir: Path, c: dict, out: Path, *, cancel: threading.Event | None = None,
              log: Callable[[str], None] = lambda m: None, decoder_args: list | None = None) -> dict:
    """`python run.py --seed S --shots N --result out [decoder options]` in the kit; the result it wrote."""
    py = os.environ.get("QCCD_TASK_PYTHON") or sys.executable
    out.parent.mkdir(parents=True, exist_ok=True)
    out.unlink(missing_ok=True)
    cmd = [py, "run.py", "--seed", str(c["seed"]), "--shots", str(c["shots"]), "--result", str(out),
           *(decoder_args or [])]
    log(f"sampling {c['case']} ({c.get('gate_set') or 'ms'}): python run.py --seed {c['seed']} --shots {c['shots']} "
        f"--result {out.name}" + (" " + " ".join(decoder_args) if decoder_args else ""))
    logf = out.with_suffix(".log")
    with open(logf, "wb") as lf:
        p = subprocess.Popen(cmd, cwd=str(kit_dir), stdout=lf, stderr=subprocess.STDOUT)
        while p.poll() is None:
            if cancel is not None and cancel.wait(0.5):
                p.kill()
                p.wait()
                raise TaskError("cancelled", "cancelled while sampling (the claim stays yours for 24 hours)")
            if cancel is None:
                try:
                    p.wait(timeout=0.5)
                except subprocess.TimeoutExpired:
                    pass
    if p.returncode != 0 or not out.is_file():
        tail = logf.read_text(encoding="utf-8", errors="replace")[-1500:]
        raise TaskError("kit_failed", f"run.py exited with {p.returncode} and wrote no result; its output ends:\n{tail}")
    try:
        return json.loads(out.read_text(encoding="utf-8"))
    except ValueError:
        raise TaskError("kit_failed", f"run.py wrote {out}, which is not JSON") from None


def submit(result: dict, server: str | None = None) -> dict:
    srv = _server(server)
    if not isinstance(result, dict) or not isinstance(result.get("campaign"), str):
        raise TaskError("bad_result", "a result is a JSON object naming its campaign (qccd.goal3_result.v1)")
    return _call("POST", f"/v1/campaigns/{_q(result['campaign'])}/results", {"result": result}, server=srv,
                 token=_token(srv))


def submit_file(path: Path, server: str | None = None, *, description: str | None = None,
                url: str | None = None) -> dict:
    """A result run by hand.  It declares itself; a decoder of your own's description and URL may be
    added here, and are written into the file too, so the file is what was sent."""
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise TaskError("bad_result", f"{path} is not a readable JSON file ({e})") from None
    if description or url:
        if not isinstance(doc.get("decoder"), dict):
            raise TaskError("bad_result", f"{path} declares no decoder to describe")
        complete_result(doc, description=description, url=url)
        Path(path).write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    return submit(doc, server)


def _lean(results: list) -> tuple[list, dict]:
    """The results with each decoder file's text moved into one map by SHA-256, so a file every result
    names travels once.  A text whose SHA-256 is not the one declared stays where it is (the server
    then refuses that result, as it would alone)."""
    sources: dict = {}
    out = []
    for r in results:
        dec = r.get("decoder") if isinstance(r, dict) else None
        src = dec.get("source") if isinstance(dec, dict) else None
        if (isinstance(src, dict) and src.get("kind") == "file" and isinstance(src.get("text"), str)
                and src.get("sha256") == hashlib.sha256(src["text"].encode("utf-8")).hexdigest()):
            sources[src["sha256"]] = src["text"]
            r = {**r, "decoder": {**dec, "source": {k: v for k, v in src.items() if k != "text"}}}
        out.append(r)
    return out, sources


def submit_many(results: list, server: str | None = None, log: Callable[[str], None] = lambda m: None) -> dict:
    """Many results at once: per campaign, in batches of at most BATCH, each result checked and kept on
    its own by the server.  `records` follows the order of `results` (`index`); a result that names no
    campaign is listed as an error here, without a request."""
    srv = _server(server)
    tok = _token(srv)
    records: list = [None] * len(results)
    groups: dict = {}
    for i, r in enumerate(results):
        if isinstance(r, dict) and isinstance(r.get("campaign"), str):
            groups.setdefault(r["campaign"], []).append(i)
        else:
            records[i] = {"index": i, "status": "error", "code": "bad_result",
                          "reason": "a result is a JSON object naming its campaign (qccd.goal3_result.v1)",
                          "case": r.get("case") if isinstance(r, dict) else None}
    for cid, idx in groups.items():
        for k in range(0, len(idx), BATCH):
            part = idx[k:k + BATCH]
            lean, sources = _lean([results[i] for i in part])
            log(f"submitting {len(part)} result(s) to {cid}")
            out = _call("POST", f"/v1/campaigns/{_q(cid)}/results/batch",
                        {"results": lean, **({"sources": sources} if sources else {})}, server=srv, token=tok)
            for rec in out["records"]:
                records[part[rec["index"]]] = {**rec, "index": part[rec["index"]]}
    n = {k: sum(1 for r in records if r and r["status"] == k) for k in ("accepted", "rejected", "error", "not_submitted")}
    return {"results": len(results), **n, "records": records}


def result_files(paths: list) -> list[Path]:
    """The files named, and in each folder named every JSON file (at any depth) that is a Goal 3
    result -- not the claims, logs or kits beside them -- in name order."""
    out: list = []
    for p in map(Path, paths):
        if p.is_dir():
            for f in sorted(p.rglob("*.json")):
                try:
                    if json.loads(f.read_text(encoding="utf-8")).get("schema") == RESULT_SCHEMA:
                        out.append(f)
                except (OSError, ValueError, AttributeError):
                    continue
        else:
            out.append(p)
    return list(dict.fromkeys(out))


def submit_files(paths: list, server: str | None = None, *, description: str | None = None,
                 url: str | None = None, log: Callable[[str], None] = lambda m: None) -> dict:
    """Results run by hand, any number at once (files, or folders holding them).  A decoder of your own's
    description and URL are written into each file first, as submit_file does; each record names its
    `file`."""
    files = result_files(paths)
    if not files:
        raise TaskError("bad_result", "no result files there (a result is the JSON run.py wrote, "
                        f"schema {RESULT_SCHEMA})")
    docs, bad = [], {}
    for i, f in enumerate(files):
        try:
            doc = json.loads(Path(f).read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            bad[i] = f"{f} is not a readable JSON file ({e})"
            doc = None
        if isinstance(doc, dict) and (description or url) and isinstance(doc.get("decoder"), dict):
            complete_result(doc, description=description, url=url)
            Path(f).write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
        docs.append(doc)
    out = submit_many(docs, server, log)
    for i, rec in enumerate(out["records"]):
        rec["file"] = str(files[i])
        if i in bad:
            rec["reason"] = bad[i]
    return out


def do_all(cid: str | None = None, server: str | None = None, *, gate_set: str | None = None,
           cases: list | None = None, decoder_args: list | None = None, description: str | None = None,
           url: str | None = None, log: Callable[[str], None] = print,
           cancel: threading.Event | None = None) -> dict:
    """One shard of every case in a gate set (or of the cases named): claim them in one request, fetch
    and sample each, then submit every result in one batch.  A kit that fails is reported and the
    rest go on.  Every result file stays under tasks_dir()/results/<campaign>, so `qccd task submit`
    of that folder sends what a stopped run left."""
    srv = _server(server)
    batch = claim_all(cid, srv, gate_set, cases)
    cs = batch["claims"]
    log(f"claimed {len(cs)} shard(s) in {batch['gate_set']} of {batch['campaign']}"
        + (f"; {len(batch['skipped'])} case(s) passed over" if batch["skipped"] else "") + f" (seeds in {batch['file']})")
    results, files, failed = [], [], []
    for i, c in enumerate(cs):
        if cancel is not None and cancel.is_set():
            break
        step = (lambda m, i=i: log(f"[{i + 1}/{len(cs)}] {m}"))
        code, point = c["case"].split("/", 1)
        out = tasks_dir() / "results" / c["campaign"] / f"{code}__{point}__{c['seed']}.json"
        try:
            res = run_shard(fetch_kit(c, srv, step), c, out, cancel=cancel, log=step, decoder_args=decoder_args)
        except TaskError as e:
            if e.code == "cancelled":
                raise
            failed.append({"case": c["case"], "seed": c["seed"], "reason": str(e)})
            step(f"failed: {str(e).splitlines()[0]}")
            continue
        complete_result(res, c.get("gate_set"), description, url)
        out.write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")
        results.append(res)
        files.append(str(out))
    if not results:
        return {"claims": batch, "files": [], "failed": failed, "submitted": None}
    try:
        sub = submit_many(results, srv, log)
    except TaskError as e:
        folder = tasks_dir() / "results" / batch["campaign"]
        raise TaskError(e.code, f"{e} -- the {len(results)} result(s) are kept: `qccd task submit {folder}` sends "
                        "them later") from None
    for rec, f in zip(sub["records"], files):
        rec["file"] = f
    return {"claims": batch, "files": files, "failed": failed, "submitted": sub}


def record_line(rec: dict) -> str:
    st = rec.get("case_status") or {}
    r = st.get("rate") or {}
    d = rec.get("decoder") or {}
    head = (f"{rec['status']:8s} {rec.get('case') or '?'}  {rec.get('gate_set') or '?'}  {d.get('name')} "
            f"{d.get('version')}  seed {rec.get('seed')}  {rec.get('errors')} errors / "
            f"{rec.get('shots')} shots  by {rec.get('by')}  [{rec.get('id')}]")
    if rec["status"] != "accepted":
        return head + f"\n         why: {rec.get('reason') or '; '.join(rec.get('reasons') or [])}"
    vs = rec.get("variant_status") or {}
    if vs:
        head += (f"\n         this variant{' (the reference)' if vs.get('reference') else ''}: {vs['status']}, "
                 f"{vs['errors']} errors in {vs['shots']} shots, by {', '.join(vs.get('contributors') or [])}; "
                 f"reproduce: {vs.get('zip')}")
    if st:
        head += (f"\n         the case: {st['status']}, {st['errors']} errors in {st['shots']} shots, per round "
                 f"{_sci(r.get('per_round'))} [{_sci(r.get('per_round_lo'))}, {_sci(r.get('per_round_hi'))}], "
                 f"by {', '.join(st.get('contributors') or [])}"
                 + (f"; this result {rec['agreement']}" if rec.get("agreement") else ""))
    return head


def do_one(cid: str | None = None, case: str | None = None, server: str | None = None, *,
           log: Callable[[str], None] = print, cancel: threading.Event | None = None,
           gate_set: str | None = None, decoder_args: list | None = None, description: str | None = None,
           url: str | None = None) -> dict:
    """Claim, fetch, sample, submit: one shard.  The result file stays under tasks_dir()/results."""
    srv = _server(server)
    c = claim(cid, case, srv, gate_set)
    log(f"claimed {c['case']} ({c.get('gate_set') or 'ms'}) of {c['campaign']}: seed {c['seed']}, {c['shots']} "
        f"shots (yours until {time.strftime('%Y-%m-%d %H:%M', time.localtime(c['expires']))})")
    kit_dir = fetch_kit(c, srv, log)
    code, point = c["case"].split("/", 1)
    out = tasks_dir() / "results" / c["campaign"] / f"{code}__{point}__{c['seed']}.json"
    t0 = time.time()
    res = run_shard(kit_dir, c, out, cancel=cancel, log=log, decoder_args=decoder_args)
    complete_result(res, c.get("gate_set"), description, url)
    out.write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")
    log(f"sampled in {time.time() - t0:.0f} s: {res.get('errors')} errors in {res.get('shots')} shots; submitting")
    try:
        rec = submit(res, srv)
    except TaskError as e:
        raise TaskError(e.code, f"{e} -- the result is kept: `qccd task submit {out}` sends it later") from None
    return {"claim": c, "result_file": str(out), "record": rec}


# ---------------------------------------------------------------------- the workspace's side (agent tools)

class TasksMixin:
    """`Workspace` methods behind qccd_task_list / qccd_task_next / qccd_task_submit."""

    def goal3_tasks(self, campaign: str | None = None) -> dict:
        from .core import WorkspaceError
        try:
            st = campaign_status(campaign)
        except TaskError as e:
            raise WorkspaceError(e.code, str(e), status=502 if e.code == "official_unreachable" else 422) from None
        from .account import Accounts
        acct = Accounts().status()
        return {"campaign": st["campaign"], "title": (st.get("manifest") or {}).get("title"),
                "signed_in_as": acct.get("name"), "cases": [_brief(c) for c in st["cases"]]}

    def goal3_task_submit(self, actor, path: str, description: str | None = None, url: str | None = None) -> dict:
        from .core import WorkspaceError
        p = (self.root / str(path or "")).resolve()
        if not p.is_relative_to(self.root.resolve()) or not p.is_file():
            raise WorkspaceError("bad_request", "path must name a result file inside this workspace", status=422)
        try:
            rec = submit_file(p, description=description, url=url)
        except TaskError as e:
            raise WorkspaceError(e.code, str(e), status=422) from None
        return {"record": rec, "line": record_line(rec)}

    def _job_task(self, jid, params, actor, origin_prompt_id, cancel) -> dict:
        repeat = max(1, min(int(params.get("repeat") or 1), 20))
        records, lines = [], []
        module = params.get("decoder_module")
        if module and ".py:" in module and not Path(module.rpartition(":")[0]).is_absolute():
            module = str(self.root / module)                  # a file of the workspace's, as the agent names it
        try:
            dargs = decoder_flags(params.get("decoder"), params.get("decoder_config"), module,
                                  params.get("decoder_name"), params.get("decoder_version"))
        except TaskError as e:
            return {"_status": "failed", "summary": str(e), "records": [], "lines": [], "refusal": e.code}
        srv = _server(None)
        for i in range(repeat):
            if cancel.is_set():
                break
            # nobody signed in (or the key was refused): wait for the person, then go on by itself
            refused, retried = None, False
            while True:
                waited: list = []
                got = wait_for_signin(srv, cancel=cancel, refused=refused, wait_s=SIGNIN_WAIT_S,
                                      on_wait=lambda r=refused: (waited.append(1), self._progress(
                                          jid, "signin", SIGNIN_AGAIN if r else SIGNIN_WAITING)))
                if got != "signed_in":
                    why = ("cancelled while waiting for you to sign in" if got == "cancelled" else
                           f"nobody signed in to qccd.academy within {_span(SIGNIN_WAIT_S)}, so no shard was taken: "
                           "sign in (Sign in in the Studio's Leaderboard panel, or `qccd login`) and ask again")
                    return {"_status": "cancelled" if got == "cancelled" else "failed",
                            "summary": f"shard {i + 1} of {repeat}: {why}", "records": records, "lines": lines,
                            "refusal": "cancelled" if got == "cancelled" else "not_signed_in"}
                if waited:
                    self._progress(jid, "task", f"[{i + 1}/{repeat}] signed in: claiming a shard")
                try:
                    out = do_one(params.get("campaign"), params.get("case"),
                                 log=lambda m, i=i: self._progress(jid, "task", f"[{i + 1}/{repeat}] {m}"),
                                 cancel=cancel, gate_set=params.get("task_gate_set"), decoder_args=dargs,
                                 description=params.get("decoder_description"), url=params.get("decoder_url"))
                    break
                except TaskError as e:
                    if e.code == "signed_out" and not retried:
                        retried, refused = True, (credential(srv) or {}).get("token")
                        continue
                    status = "cancelled" if e.code == "cancelled" else "failed"
                    return {"_status": status, "summary": f"shard {i + 1} of {repeat}: {e}", "records": records,
                            "lines": lines, "refusal": e.code}
            records.append({k: out["record"].get(k) for k in ("id", "case", "status", "reason", "gate_set", "decoder",
                                                              "variant", "seed", "shots", "errors", "by", "agreement",
                                                              "variant_status", "case_status")})
            lines.append(record_line(out["record"]))
        ok = sum(1 for r in records if r["status"] == "accepted")
        return {"_status": "succeeded" if ok == len(records) else "failed",
                "summary": f"{ok} of {len(records)} shard(s) accepted", "records": records, "lines": lines}
