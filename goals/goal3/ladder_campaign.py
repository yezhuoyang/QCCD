"""Goal 3's noise ladder as an open task: every case of a Goal 3 campaign taken apart by noise factor, as a
campaign of kind `noise_ladder` (qccd/official/campaigns.py) that anyone signed in can claim, sample and submit.

    python goals/goal3/ladder_campaign.py build --of goal3-paper@6 --of-manifest <@6 manifest.json>
        [--of-rates <@6 rates.json>] --campaign goal3-ladder@1 --seed-base 20261205 --out out/goal3/ladder-campaign
        [--codes surface3 ...]

It reads the ladder `ladder.py run` wrote for every case (`results/ladder/<code>.jsonl`, the circuits in
`work_ladder/`) and writes:

    manifest.json   the campaign: one case per DISTINCT circuit.  A program step's case is
                    `<code>/<point>@<step>` in both gate sets; steps whose circuits coincide in both
                    (the heat steps on a program the compiler cools first, say) are one case listing them
                    all; a step whose circuit IS the base campaign's case (the full model) is left out --
                    its rate is the base campaign's.  The uniform and per-operation steps are the logical
                    circuit's, one case a code: `<code>/logical@<step>`, MS only.
    index.json      for the Goal 3 page: (code, point, gate set, step) -> the case that samples it (or
                    "base": the base campaign's own case), and the uniform steps' cases.
    kits/ladder/<code>/<point>@<step>/<gate set>.zip
                    a lean kit: the circuit, its detectors, experiment.json, run.py (the same sampler every
                    campaign kit ships) and a README.  The program and the machine are the base case's (its
                    kit in the base campaign); the README says how to make the circuit again.

Each case's target is the precision standard's (`qccd.qec.precision`): COMPARE_ERRORS pooled logical errors
from two people.  A case the ladder sampled here (its MS row counted RATE_MIN_ERRORS errors or more) has its
shard and its ceiling sized by that rate, as `campaign.py` sizes a case by its pooled rate; one it did not
is sized by what it is expected to be (`expected_rate`): its base case's pooled rate (`--of-rates`), times the share
of the full model's rate the same run had in an earlier noise campaign (`--prior-rates`, `--prior-of-rates`).  Without
that a run whose rate is low would stop at the release's ceiling, finished with a fraction of the target's errors.

Under a noise model that leaks (qccd-noise-ladder@2 over qccd-noise@9, 2026-12-17) a program step's kit also
carries `circuit.clifft`, what Clifft samples, and experiment.json its `leakage` record; the manifest names it
per gate set (`clifft_sha256`), so the server takes only Clifft's shards of it, and the case's shard counts the
leaking case's errors (`campaign.sized_target(leaks=True)`).

A campaign never changes once it is published, so runs that were missing from one are a small campaign of their
own: `build --points <points> --steps <steps> --title "..." --add-to <the published index.json>` makes only those
cases, and an index.json that is the published one with them added (`extra`: the new campaign -> its cases), which
the Goal 3 page reads as one study.  Goal3-ladder-helios@1 (2026-12-24) is Helios's runs without transport heat and
without any heat, judged by helios-heat-study.rules (`families.rule_set`).

Cases of a campaign compiled again are a revision of it (`campaign.py build --of`), and their programs have noise
runs of their own: `build --of <the revision> --of-manifest <its manifest> --revises <the published index.json>
--rows results/ladder/revised/<the revision> --work <those runs' circuits> [--gate-sets ms]` makes a campaign of
the programs' runs alone (the logical circuit's are the published campaign's) and an index.json that is the published
one with them under `revised` (the revision -> its noise campaign and its runs).  The Goal 3 page draws a revised
case's runs in the place of the runs of the case it revises, once it draws the revised case.  The rows are
`ladder.py run --final results/revised/<the revision> --rows results/ladder/revised/<the revision>`'s.

Never sample this for a published number: the published model is the base campaign's.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
import time
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

from qccd.project import REPOSITORY  # noqa: E402

LADDER = HERE / "results" / "ladder"
WORK = HERE / "work_ladder"
GATE_SETS = ("ms", "rzz")
#: the steps of the logical circuit: no program, the same circuit for every case of a code
LOGICAL = "logical"


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def ladder_rows(code: str, folder: Path | None = None) -> dict:
    """(point, gate set, step) -> the ladder's row for it (the last one written wins); `folder`: the rows' (LADDER)."""
    out = {}
    f = Path(folder or LADDER) / f"{code}.jsonl"
    for ln in f.read_text(encoding="utf-8").splitlines() if f.exists() else []:
        if ln.strip():
            r = json.loads(ln)
            out[(r["point"], r.get("gate_set") or "ms", r["step"])] = r
    return out


def plan(code: str, base_cases: list[dict], rows: dict, only: tuple = (), gate_sets: tuple = GATE_SETS,
         work: Path | None = None, logical_too: bool = True) -> tuple[list[dict], dict]:
    """The code's ladder cases (without kits) and its part of the index.  Each case carries `_files`:
    gate set -> (the circuit's file, its row).  With `only` (step keys), just those steps; `gate_sets`: the gate
    sets the ladder was made in (a base case's others have no runs); `work`: the folder of the circuits (WORK);
    without `logical_too`, the programs' runs alone (the logical circuit's are another campaign's)."""
    from qccd.qec import noise_ladder as L
    from ladder import _stim_of
    from ladder import circuit_key
    work = Path(work or WORK)
    steps = [s for s in L.steps() + L.leave_one_out() + L.recompiles() + L.speeds() if not only or s.key in only]
    logical = [s for s in steps if s.track == "uniform" or s.key == "circuit_helios"]
    program = [s for s in steps if s not in logical]
    cases, index = [], {"uniform": {}, "points": {}}
    # the logical circuit's steps: one case a code (every row of a step has one circuit)
    for s in logical if logical_too else []:
        rs = [r for (p, g, k), r in rows.items() if k == s.key and r.get("stim_sha256")]
        shas = {r["stim_sha256"] for r in rs}
        if len(shas) != 1:
            raise SystemExit(f"{code} {s.key}: {len(shas)} circuits where the logical circuit has one")
        r = rs[0]
        f = _stim_of(work, r)
        if f is None:
            raise SystemExit(f"{code} {s.key}: the circuit file is gone (run ladder.py run again)")
        cid = f"{code}/{LOGICAL}@{s.key}"
        cases.append({"id": cid, "point": f"{LOGICAL}@{s.key}", "family": "Logical circuit",
                      "ladder": {"steps": [s.key], "labels": [s.label], "kind": "logical", "p": dict(s.p or {})},
                      "_files": {"ms": (f, r)}})
        index["uniform"][s.key] = cid
    # each base case's program steps, grouped by their circuits in both gate sets
    for b in base_cases:
        point, fam = b["point"], b["family"]
        # a step is the base case's own when both its circuits are (the stim prior, and Clifft's when it leaks)
        full = {g: circuit_key(v) for g, v in b["gate_sets"].items() if g in gate_sets}
        groups: dict = {}
        idx = index["points"].setdefault(point, {g: {} for g in full})
        for s in program:
            key, got = [], {}
            for g in gate_sets:
                r = rows.get((point, g, s.key))
                if g not in full:
                    key.append(None)
                    continue
                if r is None or r.get("status") == "compile_failed" or not r.get("stim_sha256"):
                    key.append(("missing", (r or {}).get("why") or "not run"))
                    continue
                key.append(circuit_key(r))
                got[g] = r
            if all(k == full.get(g) for k, g in zip(key, gate_sets) if g in full):
                for g in full:
                    idx[g][s.key] = "base"
                continue
            if "ms" not in got:                    # a case needs its MS circuit (the reference variant)
                continue
            groups.setdefault(tuple(k if isinstance(k, str) or k is None else "missing" for k in key),
                              []).append((s, got, key))
        for _, members in groups.items():
            s0, got, key = members[0]
            cid = f"{code}/{point}@{s0.key}"
            files, refused = {}, {}
            for g, k in zip(gate_sets, key):
                if g not in full:
                    continue
                if g in got:
                    f = _stim_of(work, got[g])
                    if f is None:
                        raise SystemExit(f"{code}/{point} {g} {s0.key}: the circuit file is gone")
                    files[g] = (f, got[g])
                elif s0.kind == "speed" and k == ("missing", "not run"):
                    refused[g] = (f"the shuttling-speed cases are compiled for MS only: no {g} circuit at "
                                  f"{s0.speed_m_s:g} m/s")
                else:
                    refused[g] = f"the ladder could not make this step in {g}: {k[1]}"[:2000]
            for s, _, _ in members:
                for g in files:
                    idx[g][s.key] = cid
            cases.append({"id": cid, "point": f"{point}@{s0.key}", "family": fam, "_base": b,
                          "ladder": {"point": point, "base_case": b["id"], "steps": [s.key for s, _, _ in members],
                                     "labels": [s.label for s, _, _ in members], "kind": s0.kind,
                                     "on": list(s0.on), "off": list(s0.off),
                                     **({"speed_m_s": s0.speed_m_s} if s0.speed_m_s else {})},
                          "_files": files, **({"gate_sets_refused": refused} if refused else {})})
    return cases, index


def expected_rate(case: dict, base: dict, of_rates: dict, prior: dict | None = None,
                  prior_of: dict | None = None) -> float | None:
    """The rate a case that the ladder did not sample is sized by: only its shard and its ceiling, never a result.

    Its base case's pooled rate (`campaign.load_rates`), the same machine under the full model.  With `prior`, an
    earlier noise campaign's pooled rates, and `prior_of`, those of the campaign it took apart, a run with a factor
    off takes the share of the full model's rate it had there (at most 1), so that a factor that carried most of the
    error leaves enough shots to count the target's errors.  A logical circuit has no base case: its own earlier rate.
    A shuttling speed keeps its base case's rate."""
    from campaign import case_rate
    prior, kind = prior or {}, case["ladder"]["kind"]
    if kind == "logical":
        return case_rate(prior, case["id"])
    rate = case_rate(of_rates, base["id"])
    if rate is None or kind == "speed":
        return rate
    then, full = case_rate(prior, case["id"]), case_rate(prior_of or {}, base["id"])
    return rate * min(1.0, then / full) if then and full else rate


def case_target(code: str, budget: dict, files: dict, expected: float | None = None) -> dict:
    """A ladder case's sampling target: the standard's count of logical errors, its shard and ceiling sized by
    the rate the ladder measured on the case's MS circuit (the reference variant) when it counted enough, else
    by `expected` (`expected_rate`)."""
    from campaign import RATE_MIN_ERRORS, sized_target
    from qccd.qec import reproduce as R
    ler = (files["ms"][1].get("ler") or {}) if "ms" in files else {}
    shots, errors = ler.get("shots"), ler.get("errors")
    rate = errors / shots if shots and isinstance(errors, int) and errors >= RATE_MIN_ERRORS else None
    leaks = any(row.get("clifft_sha256") for _, row in files.values())
    return sized_target(code, int(budget["max_shots"]), int(R._sampling(budget)["batch"]), str(budget.get("decoder")),
                        rate or expected, leaks=leaks)


def kit(code: str, case: dict, gs: str, f: Path, row: dict, *, campaign: str, of: str, target: dict,
        decoder: dict, rel, budget: dict, commit: str | None, revision: bool = False) -> tuple[bytes, dict]:
    """A lean kit and what it records.  `revision`: `of` is a revision, whose cases' rows are in
    results/revised/<of> (the README's recipe takes them from there)."""
    from qccd.ir import gate_sets as G
    from qccd.qec import precision
    from qccd.qec import reproduce as R
    from qccd.qec.experiments import MemoryExperiment
    stim_text = f.read_text(encoding="utf-8").replace("\r\n", "\n")
    sha = _sha(stim_text.encode("utf-8"))
    if sha != row["stim_sha256"]:
        raise SystemExit(f"{case['id']} {gs}: the circuit file is not the ladder's ({sha[:12]})")
    exp = MemoryExperiment.from_spec(rel.detectors(), rel.circuit_text())
    lad = case["ladder"]
    logical = lad["kind"] == "logical"
    from qccd.qec.noise_ladder import FULL_NOISE, LADDER_NOISE
    noise = ({"id": "uniform" if lad["steps"][0].startswith("uniform") else f"per-operation ({FULL_NOISE}'s table)",
              "p": lad.get("p") or None, "note": "the code's logical circuit, each operation scheduled as soon as "
              "its qubits are free, with no program and no machine (qccd.qec.noise_ladder.uniform_circuit)"}
             if logical else
             {"id": LADDER_NOISE, "factors_on": lad["on"], "factors_off": lad["off"],
              "note": f"{FULL_NOISE} with the factors off switched off: a noise channel in the noise text, a time or a "
                      "heat on the priced machine (qccd.qec.noise_ladder.noise_model and machine_variant)"})
    members = {"circuit.stim": stim_text, "detectors.json": json.dumps(rel.detectors(), indent=1, sort_keys=True) + "\n",
               "run.py": R._text("reproduce_run.py")}
    leak_rec = None
    if row.get("clifft_sha256"):
        # the model leaks: Clifft samples circuit.clifft, decoded against circuit.stim's prior
        ctext = f.with_suffix(".clifft").read_text(encoding="utf-8").replace("\r\n", "\n")
        if _sha(ctext.encode("utf-8")) != row["clifft_sha256"]:
            raise SystemExit(f"{case['id']} {gs}: the circuit.clifft file is not the ladder's")
        members["circuit.clifft"] = ctext
        leak_rec = json.loads(f.with_suffix(".leak.json").read_text(encoding="utf-8"))
    record = {
        "kind": "qccd.reproduce", "version": 1, "reproduces": "ler",
        "campaign": campaign, "case": case["id"], "target": dict(target),
        "board": {"id": rel.id, "title": f"The noise ladder: {code}", "url": "board/goal3/", "release": rel.id,
                  "release_digest": rel.digest, "ranked_by": None},
        "entry": {"key": case["point"], "title": (f"{code}, the logical circuit: {lad['labels'][0]}" if logical else
                                                  f"{case['family']} {lad['point']} ({gs}): {lad['labels'][0]}"),
                  "machine": None if logical else lad["point"], "family": case["family"], "compiler": None},
        "gate_set": ({"name": "ms", "note": "the logical circuit has no native gate set; it is offered as ms"}
                     if logical else {"name": gs, "pulses": list(G.NATIVE[gs]), "label": G.label(gs)}),
        "experiment": {**exp.summary(), "rounds_run": R._rounds_run(exp)},
        "noise": noise,
        "decoder": decoder,
        "sampling": R._sampling(budget),
        "ladder": {"of": of, **({"base_case": lad["base_case"]} if not logical else {}), "steps": lad["steps"],
                   "labels": lad["labels"], "gate_set": gs},
        "circuit": {"stim_sha256": sha, **({"clifft_sha256": row["clifft_sha256"]} if leak_rec else {})},
        "published": {"ler": None},
        "built": {"repository": REPOSITORY, "commit": commit, "builder": "goals/goal3/ladder_campaign.py"},
        "requirements": dict(R.TESTED),
    }
    if leak_rec is not None:
        record["leakage"] = leak_rec
        record["sampling"]["parallel"] = R._CLIFFT_PARALLEL
    members["requirements.txt"] = R._requirements(record)
    record["files"] = {n: {"sha256": _sha(t.encode("utf-8")), "bytes": len(t.encode("utf-8"))}
                       for n, t in sorted(members.items())}
    members["experiment.json"] = json.dumps(record, indent=1) + "\n"
    again = ("python goals/goal3/ladder.py run --code {code}{pts} --gate-set {gs}{rev}".format(
        code=code, pts="" if logical else f" --points {lad['point']}", gs=gs,
        rev=f" --final goals/goal3/results/revised/{of} --rows <a folder for the rows>" if revision else ""))
    members["README.md"] = "\n".join([
        f"# {record['entry']['title']}", "",
        f"One case of the campaign `{campaign}`: the noise ladder, every case of `{of}` taken apart by the "
        "paper's noise factors. This circuit stands for the ladder's step" + ("s " if len(lad["steps"]) > 1 else " ")
        + ", ".join(f"`{k}` ({lab})" for k, lab in zip(lad["steps"], lad["labels"])) + ".", "",
        "## Sample one shard", "",
        "```", "pip install -r requirements.txt", "python run.py --seed <your claim's seed> --shots <its shots> "
        "--result result.json", "```", "",
        "`run.py` samples and decodes on every core with sinter (`--workers W` for fewer); `--serial` draws from "
        "the one sampler seeded with the claim's seed, in one process.", "",
        "Then submit `result.json` on the Joint-contribution tasks page (https://qccd.academy/board/goal3/tasks/) "
        "or with `qccd task submit result.json`. "
        "`qccd task run --campaign " + campaign + "` claims, samples and submits for you.", "",
        f"The case is finished when everyone's pooled results hold {target['errors']} logical errors (a rate known "
        f"to within {round(100 * precision.half_width(target['errors']))}%) from at least "
        f"{target['min_contributors']} people, with no result that disagrees.", "",
        "## What the circuit is", "",
        (f"The code's logical circuit (`{rel.id}`), with no compiled program: {noise['note']}."
         if logical else
         f"The hardware program of `{lad['base_case']}` in `{of}` (its kit there holds the program and the machine), "
         f"with the factors {', '.join(lad['off']) or 'none'} switched off and {', '.join(lad['on'])} on."), "",
        *([f"This run is judged by the rule set `{row['rule_set']}` (`goals/goal3/{row['rule_set']}.rules`), which says "
           "what it changes and why.", ""] if row.get("rule_set") and (HERE / f"{row['rule_set']}.rules").exists() else []),
        "To make the circuit again, check out the repository at the commit in experiment.json and run", "",
        f"```\n{again}\n```", "",
        f"which writes the step's circuit under `goals/goal3/work_ladder/`; its SHA-256 is `{sha}`.",
        f"These are not published numbers: the published model is {FULL_NOISE}.", ""])
    for n, t in members.items():
        leak = R._LEAK.search(t)
        if leak:
            raise SystemExit(f"{case['id']} {gs}: {n} would carry {leak.group(0)!r}")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for n in ("README.md", "detectors.json", "circuit.stim", "circuit.clifft", "experiment.json", "run.py",
                  "requirements.txt"):
            if n not in members:
                continue
            info = zipfile.ZipInfo(n, date_time=R._ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = 0o644 << 16
            z.writestr(info, members[n].encode("utf-8"), compresslevel=9)
    return buf.getvalue(), record


def added(old: dict, new: dict, cases: list[str]) -> dict:
    """The published index `old` with the runs of a further campaign `new` in it, and which campaign samples
    them (`extra`).  Both take the same campaign apart under the same model, and no run is in both."""
    for k in ("of", "noise", "physics"):
        if old.get(k) != new[k]:
            raise SystemExit(f"--add-to: the published index is {k} {old.get(k)}, this campaign's {new[k]}")
    out = json.loads(json.dumps(old))
    for code, x in new["codes"].items():
        for point, gates in x["points"].items():
            for g, steps in gates.items():
                have = out["codes"][code]["points"][point][g]
                for s, cid in steps.items():
                    if have.get(s, cid) != cid:
                        raise SystemExit(f"--add-to: {code}/{point} {g} {s} is already {have[s]}")
                    have[s] = cid
    out.setdefault("extra", {})[new["campaign"]] = cases
    return out


def revised(old: dict, new: dict, base: dict) -> dict:
    """The published index `old` with the runs of `new`, the noise campaign of a REVISION of the campaign `old`
    takes apart (`base`: the revision's manifest), under `revised`: the revision -> {campaign, codes}.  The page
    draws these runs in the place of the runs of the cases the revision compiles again, once it draws the revised
    cases.  Same model; the programs' runs only (the logical circuit's are `old`'s); one noise campaign a revision."""
    if base.get("kind") != "revision" or base.get("of") != old.get("of"):
        raise SystemExit(f"--revises: {new['of']} is not a revision of {old.get('of')}, the campaign the published "
                         "index takes apart")
    for k in ("noise", "physics"):
        if old.get(k) != new[k]:
            raise SystemExit(f"--revises: the published index is {k} {old.get(k)}, this campaign's {new[k]}")
    out = json.loads(json.dumps(old))
    if new["of"] in (out.get("revised") or {}):
        raise SystemExit(f"--revises: {new['of']} already has the noise campaign {out['revised'][new['of']]['campaign']}")
    codes = {}
    for code, x in new["codes"].items():
        if x.get("uniform"):
            raise SystemExit(f"--revises: {code} has runs of the logical circuit, which are the published campaign's")
        for point in x["points"]:
            if point not in out["codes"].get(code, {}).get("points", {}):
                raise SystemExit(f"--revises: {code}/{point} is no case of the published index")
        codes[code] = {"points": x["points"]}
    out.setdefault("revised", {})[new["of"]] = {"campaign": new["campaign"], "codes": codes}
    return out


def build(a) -> int:
    import sweep
    from qccd.qec import reproduce as R
    base = json.loads(Path(a.of_manifest).read_text(encoding="utf-8"))
    base = base.get("manifest", base)
    if base["id"] != a.of:
        raise SystemExit(f"--of-manifest is {base['id']}, not {a.of}")
    commit = R.source_commit()
    from campaign import load_rates
    of_rates = load_rates(a.of_rates) if a.of_rates else {}
    prior = load_rates(a.prior_rates) if a.prior_rates else {}
    prior_of = load_rates(a.prior_of_rates) if a.prior_of_rates else {}
    measured = load_rates(a.measured) if a.measured else {}
    from campaign import case_rate
    out = Path(a.out)
    codes = a.codes or list(dict.fromkeys(c["code"] for c in base["cases"]))
    gate_sets = tuple(g for g in GATE_SETS if g in (a.gate_sets or GATE_SETS))
    if "ms" not in gate_sets:
        raise SystemExit("--gate-sets: a case needs its MS circuit (the reference variant)")
    if a.revises and a.add_to:
        raise SystemExit("--revises and --add-to: an index is published one way")
    manifest_cases, index, total, sized, rule_sets = [], {}, 0, 0, {}
    t0 = time.time()
    for code in codes:
        bcs = [c for c in base["cases"] if c["code"] == code and (not a.points or c["point"] in a.points)]
        if not bcs:
            continue
        rows = ladder_rows(code, a.rows)
        missing = [(c["point"], g) for c in bcs for g in c["gate_sets"]
                   if g in gate_sets and not any(k[0] == c["point"] and k[1] == g for k in rows)]
        if missing:
            raise SystemExit(f"{code}: no ladder yet for {len(missing)} case(s), e.g. {missing[:3]}: run ladder.py first")
        from qccd.qec.noise_ladder import FULL_NOISE
        rel = sweep.release(code, FULL_NOISE)
        budget = dict(rel.manifest["qec"].get("ler") or {})
        from qccd.qec.decode import _installed
        decoder = R.decoder_config({"tools": {d: _installed(d) for d in ("pymatching", "ldpc")}}, budget)
        if (decoder["name"] != bcs[0]["decoder"]["name"]
                or R.decoder_run_config(decoder) != (bcs[0]["decoder"].get("config") or {})):
            raise SystemExit(f"{code}: the release's decoder ({decoder['name']} {decoder.get('config')}) is not "
                             f"{a.of}'s ({bcs[0]['decoder']})")
        from qccd.qec.experiments import MemoryExperiment
        ions_logical = MemoryExperiment.from_spec(rel.detectors(), rel.circuit_text()).summary()["ions"]
        # a revision's noise campaign: the programs' runs alone
        cases, idx = plan(code, bcs, rows, tuple(a.steps), gate_sets, a.work, not a.revises)
        index[code] = idx
        b0 = bcs[0]
        for c in cases:
            b = c.pop("_base", None) or b0
            files = c.pop("_files")
            # the rate one computer measured on this very circuit sizes it first (its shard and its ceiling only)
            target = case_target(code, budget, files,
                                 case_rate(measured, c["id"]) or expected_rate(c, b, of_rates, prior, prior_of))
            sized += "rate_estimate" in target
            rule_sets[c["id"]] = files["ms"][1].get("rule_set")      # a run judged by a rule set of its own
            gsets = {}
            for gs, (f, row) in files.items():
                data, rec = kit(code, c, gs, f, row, campaign=a.campaign, of=a.of, target=target,
                                decoder=decoder, rel=rel, budget=budget, commit=commit, revision=bool(a.revises))
                url = f"kits/ladder/{code}/{c['point']}/{gs}.zip"
                dst = out / url
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(data)
                total += len(data)
                t_ms = row.get("T_round_ms")
                gsets[gs] = {"stim_sha256": rec["circuit"]["stim_sha256"],
                             **({"clifft_sha256": rec["circuit"]["clifft_sha256"]}
                                if rec["circuit"].get("clifft_sha256") else {}),
                             "kit": {"url": url, "sha256": _sha(data), "bytes": len(data)},
                             "T_round_ms": round(t_ms, 6) if isinstance(t_ms, (int, float)) else None}
            logical = c["ladder"]["kind"] == "logical"
            manifest_cases.append({
                "id": c["id"], "code": code, "family": c["family"], "point": c["point"], "release": rel.id,
                "rounds": b["rounds"], "ions": b["ions"] if not logical else int(ions_logical),
                "T_round_ms": gsets["ms"]["T_round_ms"], "rule_set": "the logical circuit" if logical else rule_sets.get(c["id"]) or b["rule_set"],
                "rules_failed": [], "decoder": {k: b["decoder"][k] for k in ("name", "label", "config") if k in b["decoder"]},
                "target": dict(target), "gate_sets": gsets,
                **({"gate_sets_refused": c["gate_sets_refused"]} if c.get("gate_sets_refused") else {}),
                "ladder": c["ladder"]})
        print(f"{code}: {len(cases)} case(s), {sum(1 for c in manifest_cases if c['code'] == code)} in the manifest "
              f"({time.time() - t0:.0f} s, {total / 1e6:.0f} MB of kits so far)", flush=True)
    from qccd.qec.noise_ladder import LADDER_NOISE
    m = {"schema": "qccd.goal3_campaign.v1", "id": a.campaign, "kind": "noise_ladder", "of": a.of,
         "title": a.title or f"Experiment 2, the noise ladder: every case of {a.of} taken apart by the paper's noise factors",
         "created": a.created, "source": {"repository": REPOSITORY, "commit": commit},
         "model": {"noise": LADDER_NOISE, "physics": base["model"].get("physics"),
                   "speed_m_s": base["model"].get("speed_m_s"), "gate_sets": list(gate_sets), "gate_set": "ms"},
         "seed_base": a.seed_base, "cases": manifest_cases}
    from qccd.official.campaigns import check_manifest
    check_manifest(m)
    (out / "manifest.json").write_text(json.dumps(m, indent=1) + "\n", encoding="utf-8")
    # the index names the model its runs are under, so the page says it of these runs and no others
    from qccd.qec.noise_ladder import FULL_NOISE
    idx = {"campaign": a.campaign, "of": a.of, "noise": FULL_NOISE, "physics": base["model"].get("physics"), "codes": index}
    if a.add_to:
        idx = added(json.loads(Path(a.add_to).read_text(encoding="utf-8")), idx, [c["id"] for c in manifest_cases])
    if a.revises:
        idx = revised(json.loads(Path(a.revises).read_text(encoding="utf-8")), idx, base)
    (out / "index.json").write_text(json.dumps(idx, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"{len(manifest_cases)} cases ({sized} sized by the rate the ladder measured), {total / 1e6:.0f} MB of kits: "
          f"{out / 'manifest.json'}", flush=True)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--of", required=True, help="the campaign whose cases the ladder takes apart")
    b.add_argument("--of-manifest", required=True, help="its manifest (GET /official/v1/campaigns/<of>, saved)")
    b.add_argument("--of-rates", default=None,
                   help="its pooled rates (GET /official/v1/campaigns/<of>/rates, saved or the URL): they size the "
                        "shards and ceilings of the cases the ladder did not sample")
    b.add_argument("--prior-rates", default=None,
                   help="an earlier noise campaign's pooled rates: what a factor was worth there sizes its cases here")
    b.add_argument("--prior-of-rates", default=None, help="the pooled rates of the campaign that one took apart")
    b.add_argument("--measured", default=None,
                   help="the rates one computer measured on these very circuits, in the same form "
                        "({\"rates\": {case: {gate set: [shots, errors]}}}): a case named there is sized by its own")
    b.add_argument("--campaign", required=True)
    b.add_argument("--seed-base", type=int, required=True, help="a seed base no other campaign has used")
    b.add_argument("--created", default=time.strftime("%Y-%m-%d"))
    b.add_argument("--out", type=Path, required=True)
    b.add_argument("--codes", nargs="*", default=[])
    b.add_argument("--points", nargs="*", default=[], help="only these architecture points")
    b.add_argument("--steps", nargs="*", default=[], help="only these runs (step keys)")
    b.add_argument("--title", default=None, help="the campaign's title (default: the whole study's)")
    b.add_argument("--add-to", default=None, help="a published noise campaign's index.json, to add these runs to")
    b.add_argument("--revises", default=None,
                   help="a published noise campaign's index.json, when --of is a revision of the campaign it takes "
                        "apart: the programs' runs alone, and index.json is the published one with them under `revised`")
    b.add_argument("--rows", type=Path, default=None,
                   help="the folder of the ladder's rows (default: results/ladder; a revision's: "
                        "results/ladder/revised/<the revision>)")
    b.add_argument("--work", type=Path, default=None, help="the folder of the circuits (default: work_ladder)")
    b.add_argument("--gate-sets", nargs="+", choices=GATE_SETS, default=None,
                   help="the gate sets the ladder was made in (default: both)")
    a = ap.parse_args(argv)
    return build(a)


if __name__ == "__main__":
    raise SystemExit(main())
