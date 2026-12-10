"""The records the compiled rows are read from (`points/<id>.json`), and where each comes from.

A record is written from a build, never typed from a page: `python -m qccd.crypto record` reads the
data of the two RSA-2048 pages (the files their players fetch) and rewrites their records;
`agree` holds a full-stack run built with the site against its record, so a leaderboard cannot say
what the page it opens does not.

    rsa2048-tiles      gadgets/rsa2048/           meta.json, programs.json
    rsa2048-gidney     gadgets/rsa2048/gidney/    meta.json, programs.json, layout.json
    shor15             gadgets/fullstack/shor15/  the run the section's build returns
    shor-formalrv      gadgets/fullstack/shor/    the same
    shor15-town        gadgets/algorithms/shor15/ the algorithm the section's build returns
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .catalogue import POINTS

#: record id -> the key of the full-stack run it is the record of
RUNS = {"shor15": "shor15", "shor-formalrv": "shor"}
#: record id -> the algorithm (a program written as gadget instructions) it is the record of
ALGS = {"shor15-town": "shor15"}


def _load(d, name):
    return json.loads((Path(d) / name).read_text(encoding="utf-8"))


def _write(rid: str, rec: dict) -> Path:
    p = POINTS / f"{rid}.json"
    p.write_text(json.dumps(rec, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return p


def _old(rid: str) -> dict:
    p = POINTS / f"{rid}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def _t_states(programs: list[dict]) -> int:
    """T states a prime: the copies of the one program that makes a T state."""
    ts = [p for p in programs if p["kind"] == "|T>" or p.get("shape") == ["prep", "T"]]
    if len(ts) != 1:
        raise ValueError(f"expected one T-state program, found {len(ts)}")
    return ts[0]["uses"]


def from_tiles(data) -> dict:
    """gadgets/rsa2048/: our own compilation, 15-to-1 distillation and 8T-to-CCZ in 116 factories."""
    meta, progs = _load(data, "meta.json"), _load(data, "programs.json")
    use = meta["use"]
    compiled = [p for p in progs if p["d11"] in ("pass", "fail")]
    return {
        "id": "rsa2048-tiles", "page": "gadgets/rsa2048/",
        "source": "the data of gadgets/rsa2048/: meta.json, programs.json",
        "machine": f"stationary-tile QCCD machine, {use['tiles']:,} tiles", "d": 11,
        "prime_s": meta["prime_s"], "primes": meta["primes"], "rest_s": (meta.get("rest") or {}).get("s", 0.0),
        "ions": use["ions"],
        "ions_how": f"every trap of the {use['tiles']:,} tiles the program touches holds an ion, {meta['ions_per_tile']} a tile",
        "logical_qubits": use["homes"], "logical_how": "the registers' homes: a logical qubit each",
        "t_per_prime": _t_states(progs), "t_per_ccz": 120,
        "factories": meta["factories"], "factories_how": "CCZ factories: 15-to-1 distillation, then 8 T states to a CCZ",
        "gadgets": meta["gadgets"],
        "programs": {"compiled": len(compiled), "pass": sum(p["d11"] == "pass" for p in compiled)},
        "checks": (f"{sum(p['d11'] == 'pass' for p in compiled)} of {len(compiled)} programs pass every rule at d = 11; "
                   f"one prime scheduled and checked whole, {len(meta['steps'])} steps"),
    }


def from_gidney(data) -> dict:
    """gadgets/rsa2048/gidney/: FormalRV's listing as written; 8 cultivated T states to a CCZ."""
    meta, progs, layout = _load(data, "meta.json"), _load(data, "programs.json"), _load(data, "layout.json")
    hot, cold = meta["hot"], meta["cold_ions"]
    compiled = [p for p in progs if p["d11"] in ("pass", "fail")]
    wires = 1 + max(int(m.group(2)) for m in (re.fullmatch(r"wires (\d+)-(\d+)", v) for v in layout["names"].values()) if m)
    # the exponent's logical qubits are stated on the page, not in its data: kept from the record
    cold_lq = _old("rsa2048-gidney").get("cold_logical_qubits", 1280)
    return {
        "id": "rsa2048-gidney", "page": "gadgets/rsa2048/gidney/",
        "source": "the data of gadgets/rsa2048/gidney/: meta.json, programs.json, layout.json",
        "machine": f"stationary-tile QCCD machine, {hot['tiles']:,} hot tiles and yoked cold storage", "d": 11,
        "prime_s": meta["prime_s"], "program_s": meta["program_s"], "primes": meta["primes"],
        "ions": hot["ions"] + cold,
        "ions_how": (f"{hot['ions']:,} ions on {hot['tiles']:,} hot tiles ({hot['data']:,} data, {hot['faces']:,} measure) "
                     f"and {cold:,} in yoked cold storage"),
        "cold_logical_qubits": cold_lq, "logical_qubits": wires + cold_lq,
        "logical_how": f"{wires} hot wires, and the exponent's {cold_lq:,} logical qubits in yoked cold storage",
        "t_per_prime": _t_states(progs), "t_per_ccz": 8,
        "factories": meta["factories"], "factories_how": "factory slots: 8 cultivated T states turned into a CCZ state",
        "gadgets": meta["gadgets"],
        "programs": {"compiled": len(compiled), "pass": sum(p["d11"] == "pass" for p in compiled),
                     "note": "a cold access is composed and a transversal H is one pulse: neither is a program"},
        "checks": (f"{sum(p['d11'] == 'pass' for p in compiled)} of {len(compiled)} programs pass every rule at d = 11; "
                   f"one prime scheduled whole on one clock, {len(meta['steps'])} windows, no clash"),
    }


def _run_time(ms: float) -> str:
    from ..gadget.site import _fmt_time
    return _fmt_time(ms)


def from_run(rid: str, run: dict) -> dict:
    """A full-stack run of the gadgets section (`qccd.gadget.site.build_section`'s `fullstack`)."""
    r = run["result"]
    c, ck = r["concrete"], r["checks"]
    mr = ck.get("machine_rules")
    checks = (f"{ck['places']['passed']} place checks, {mr['passed']}/{mr['total']} machine rules" if mr else
              f"{ck['places']['passed']} place checks in each of {ck.get('views') or 0:,} views, and their composition")
    old = _old(rid)
    return {
        "id": rid, "page": f"gadgets/fullstack/{run['key']}/",
        "source": f"the full-stack run {run['key']} of the gadgets section's build",
        "title": run["title"], "about": run["about"], "machine": old.get("machine", ""), "d": 3,
        "makespan_s": round(c["makespan_ms"] / 1000, 3), "time": _run_time(c["makespan_ms"]),
        "instructions": c["instructions"], "linked": r["linked"], "qec_statements": r["qec_statements"],
        "checks": checks + "; what it computes checked against the algorithm's text",
    }


def from_algorithm(rid: str, key: str, res: dict) -> dict:
    """An algorithm of the gadgets section (`qccd.gadget.site.build_section`'s `algorithms`)."""
    alg, st, rules = res["algorithm"], res["stats"], res.get("rules") or {}
    parts = res["signoff"].get("passed") is None and bool((res.get("compositional") or {}).get("passed"))
    how = ("signed off in parts: every gate it calls is its contract in every branch" if parts else
           "signed off end to end against its ideal circuit" if res["signoff"].get("passed") else "not signed off")
    old = _old(rid)
    return {
        "id": rid, "page": f"gadgets/algorithms/{key}/",
        "source": f"the algorithm {key} of the gadgets section's build",
        "title": old.get("title") or alg.title, "machine": old.get("machine", ""), "d": 3,
        "makespan_s": round(st["makespan_ms"] / 1000, 2), "time": _run_time(st["makespan_ms"]),
        "written": len(alg.instructions), "magic": sum(1 for i in alg.instructions if i.kind == "inject"),
        "ops": st["events"], "blocks": st["blocks"],
        "checks": f"{how}; {len(rules.get('passed', []))}/{len(rules.get('rules', []))} machine rules",
    }


def agree(runs: dict, algs: dict | None = None) -> list[str]:
    """What the records say that these freshly built runs and algorithms do not: an empty list, or
    the build stops."""
    bad = []
    for rid, key in ALGS.items():
        if key not in (algs or {}):
            continue
        rec, new = _old(rid), from_algorithm(rid, key, algs[key])
        for f in ("time", "written", "magic", "ops", "blocks", "checks"):
            if rec.get(f) != new[f]:
                bad.append(f"{rid}.{f}: the record says {rec.get(f)!r}, the build {new[f]!r}")
    for rid, key in RUNS.items():
        if key not in (runs or {}):
            continue
        rec, new = _old(rid), from_run(rid, runs[key])
        for f in ("time", "instructions", "linked", "qec_statements", "checks"):
            if rec.get(f) != new[f]:
                bad.append(f"{rid}.{f}: the record says {rec.get(f)!r}, the build {new[f]!r}")
    return bad


def rewrite(tiles=None, gidney=None, runs=None) -> list[Path]:
    out = []
    if tiles:
        out.append(_write("rsa2048-tiles", from_tiles(tiles)))
    if gidney:
        out.append(_write("rsa2048-gidney", from_gidney(gidney)))
    for rid, key in RUNS.items():
        if runs and key in runs:
            out.append(_write(rid, from_run(rid, runs[key])))
    return out
