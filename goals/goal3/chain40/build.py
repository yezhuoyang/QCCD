"""Build the chain's reproduction campaign: one zip a task and the campaign's manifest.

    python goals/goal3/chain40/build.py --out <dir>

writes `<dir>/repro/<campaign>/<task>.zip` (the task's 24 circuits, the script that samples and decodes them,
the paper's estimator and the recorded counts) and `<dir>/<campaign>.json`, the manifest the operator loads
(`add-campaign`).  The zips go beside the study's page, at /board/goal3/repro/<campaign>/.

The campaign is of kind `reproduction` and holds RECORDED ROWS only, no case (qccd/official/campaigns.py): the
chain's schedule is hand-built, so no programme of it passed a rule set, and its rate is the paper's Eq. (1)
fitted over six circuits, which a claimed shard of one circuit cannot give.  Each task has four rows, a memory
basis under a noise model: the chain's own model, and the study's graded model with nothing changed.

Nothing here samples: the counts are the ones recorded on 2026-12-25 (recorded.json).  The circuits are written
again from the schedule and the published noise models, and `circuits.sha256.json` holds the SHA-256 of each as
the recorded run sampled it, so a build whose circuits differ stops.
"""

from __future__ import annotations

import argparse
import datetime
import functools
import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
for _p in (str(ROOT), str(HERE.parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import repro  # noqa: E402
from qccd.project import REPOSITORY  # noqa: E402

from chain40 import codes, estimate, pricing, schedule  # noqa: E402

__all__ = ["STUDY_NOISE", "POINT", "recorded", "circuit", "circuits", "task_zip", "rows", "campaign_notes",
           "hot_gate", "manifest", "main"]

#: the study's graded model, under which every task is priced a second time, nothing changed
STUDY_NOISE = "qccd-noise@9"
STUDY_PHYSICS = "qccd-physics@8"
#: the machine: one trap of 40 ions (the user's name, 2026-12-25)
POINT = "chain40"
LABELS = {"X": "X memory", "Z": "Z memory"}
SCHEDULE = "hand-built schedule"
SCHEDULE_ABOUT = ("Hand-built from the paper's Appendix C: not compiled by the study's compiler and not checked by "
                  "a rule set. One trap of 40 ions, no transport, one gate at a time.")
ESTIMATOR = ("The paper's Eq. (1), fitted to the share of wrong shots after one to six cycles: 1 - p(n) = "
             "A ((1 + exp(-n/tau))/2)^k, rate = (1 - exp(-1/tau))/2 per cycle and logical qubit, A and tau free. "
             "The interval is a 95% parametric bootstrap of the six counts. Shots with a leaked ion are rejected, "
             "as in the experiment.")
ZIP_WHAT = ("The task's 24 circuits (two noise models, two memory bases, one to six cycles), the script that "
            "samples and decodes them, the paper's estimator and the recorded counts.")


@functools.lru_cache(maxsize=None)
def recorded() -> dict:
    return json.loads((HERE / "recorded.json").read_text(encoding="utf-8"))


def circuit(task: str, noise: str, basis: str, cycles: int):
    """(stim circuit, the probability that a shot is rejected for leakage) of one memory experiment."""
    code = codes.Code(repro.CHAIN[task]["code"])
    c, rejected, _ = pricing.price(schedule.schedule(code, basis, cycles), pricing.settings(noise, task))
    return c, rejected


def circuits(task: str) -> dict:
    """{zip path: bytes} of a task's 24 circuits, each checked against the SHA-256 the recorded run sampled."""
    want = json.loads((HERE / "circuits.sha256.json").read_text(encoding="utf-8"))["circuits"][task]
    out = {}
    for noise in (repro.CHAIN_NOISE, STUDY_NOISE):
        for basis in "XZ":
            for n in recorded()["cycles"]:
                text = str(circuit(task, noise, basis, n)[0]).replace("\r\n", "\n").strip() + "\n"
                data = text.encode("utf-8")
                sha = hashlib.sha256(data).hexdigest()
                if sha != want[noise][f"{basis}_n{n}"]:
                    raise SystemExit(f"{task} {noise} {basis} memory, {n} cycles: this circuit is not the one the "
                                     f"recorded run sampled ({sha[:12]} against {want[noise][f'{basis}_n{n}'][:12]})")
                out[f"circuits/{noise}/{basis}_n{n}.stim"] = data
    return out


@functools.lru_cache(maxsize=None)
def _fit(task: str, noise: str, basis: str, boots: int) -> dict:
    R = recorded()
    T = R["tasks"][task]
    row = T["rows"][noise][basis]
    shots = R["runs"][noise]["shots"]
    e = estimate.estimate(R["cycles"], [shots] * len(R["cycles"]), row["errors"], T["logical_qubits"], boots=boots)
    return {**e, "shots": shots, "rejected": row["rejected"][-1], "nbar_mean": row.get("nbar_mean")}


def _task_recorded(task: str, boots: int) -> dict:
    """What a task's zip says of itself (its recorded.json): the counts, and each fit."""
    R = recorded()
    T = R["tasks"][task]
    rows_ = {}
    for noise in T["rows"]:
        rows_[noise] = {}
        for basis in "XZ":
            f = _fit(task, noise, basis, boots)
            m, err = T["measured"][basis]
            rows_[noise][basis] = {"errors": T["rows"][noise][basis]["errors"], "shots": f["shots"],
                                   "rejected": T["rows"][noise][basis]["rejected"],
                                   "p_L": f["p_L"], "lo": f["lo"], "hi": f["hi"], "A": f["A"], "tau": f["tau"],
                                   "measured": m, "measured_err": err}
    return {"task": task, "code": T["code"], "logical_qubits": T["logical_qubits"], "cycles": R["cycles"],
            "source": R["source"], "when": R["when"], "computers": R["computers"], "decoder": R["decoder"],
            "rejected_measured": T["rejected_measured"], "rows": rows_}


def _readme(task: str, mine: dict) -> str:
    code = mine["code"]
    lines = [
        f"# {code} on the 40-ion stationary chain: a reproduction of arXiv:2606.06455",
        "",
        f"Task `{task}` of the campaign `{repro.CAMPAIGN}` on qccd.academy (Goal 3, Reproduced experiments).",
        "",
        "## What is here",
        "",
        "- `circuits/<noise model>/<basis>_n<cycles>.stim`: the memory experiment in the X and in the Z basis, over",
        "  one to six cycles of syndrome extraction, under two noise models (24 circuits).",
        "- `sample.py`: samples each circuit with stim, decodes it with BP-OSD and fits the paper's estimator.",
        "- `estimate.py`: the paper's Eq. (1).",
        "- `recorded.json`: the counts recorded on " + mine["when"] + " on one computer, and what was fitted to them.",
        "",
        "## What it is, and what it is not",
        "",
        "The schedule is hand-built from the paper's Appendix C: bare ancillas, one gate at a time, X and Z checks",
        "interleaved, the ancillas read together in mid-circuit measurement rounds. It is NOT the output of the",
        "study's compiler and no rule set checked it. Times: a mid-circuit measurement round takes the fit the paper",
        "prints, (1 + 0.0218 n_a) x 6.84 ms; a controlled-Pauli takes one fitted duration, 0.4968 ms, which gives all",
        "eight cycle times of the paper's Table 6 within 0.8%.",
        "",
        "The two noise models:",
        "",
        f"- `{repro.CHAIN_NOISE}`: " + repro.CHAIN_NOISE_ABOUT,
        f"- `{STUDY_NOISE}`: the study's graded model with nothing changed (the Helios-based numbers), on the same",
        "  schedule. The chain heats at the background rate between measurement rounds, which cool it.",
        "",
        "The circuits hold no leakage. The experiment rejects a shot in which it detects leakage, so the accepted",
        "shots are these circuits' and the share of rejected shots is a number of its own (`rejected`).",
        "",
        "Other approximations: one two-qubit error a code in place of the measured error of each pair; only the",
        "all-plus (X) and all-zero (Z) states, where the experiment averages four; the decoder is BP-OSD on the",
        "detector error model projected onto the memory basis, where the paper uses a beam search on the full model"
        + (" (the order of the concatenated code's weight-8 checks and its block logical operators are a choice: "
           "the paper prints neither)." if code.startswith("Con") else "."),
        "",
        "## Recorded",
        "",
        "Logical error rate per cycle and logical qubit (the paper's p_L), with a 95% bootstrap interval:",
        "",
        "| noise model | basis | recorded | 95% interval | shots a circuit | the paper measured |",
        "|---|---|---|---|---|---|",
    ]
    for noise, by in mine["rows"].items():
        for basis in "XZ":
            r = by[basis]
            lines.append(f"| {noise} | {basis} | {r['p_L']:.3e} | {r['lo']:.3e} to {r['hi']:.3e} | {r['shots']:,} | "
                         f"{r['measured']:.2e} +- {r['measured_err']:.1e} |")
    lines += [
        "",
        "## Run it again",
        "",
        "    pip install stim ldpc numpy scipy",
        "    python sample.py                      # every circuit, 16,000 shots each",
        f"    python sample.py --noise {repro.CHAIN_NOISE} --basis Z --shots 4000",
        "",
        "A fresh sample does not repeat the recorded counts; it should agree with them within the intervals.",
        f"The code that wrote these circuits is goals/goal3/chain40 of {REPOSITORY}.",
        "",
    ]
    return "\n".join(lines)


def task_zip(task: str, boots: int = 1000) -> bytes:
    """A task's zip, the same bytes whenever it is built."""
    mine = _task_recorded(task, boots)
    files = dict(circuits(task))
    files["README.md"] = _readme(task, mine).encode("utf-8")
    files["recorded.json"] = (json.dumps(mine, indent=1) + "\n").encode("utf-8")
    for name in ("sample.py", "estimate.py"):
        files[name] = (HERE / name).read_bytes().replace(b"\r\n", b"\n")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for name in sorted(files):
            info = zipfile.ZipInfo(f"{task}/{name}", date_time=(2026, 12, 25, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, files[name])
    return buf.getvalue()


def hot_gate(noise: str, nbar_mean: float) -> float:
    """The mean error of the two-qubit gate on the chain under a model that prices heat: its average infidelity
    with the heat it meets (4/5 of the depolarizing probability's heat term), plus its leakage."""
    s = pricing.settings(noise)
    return s["r_2q"] + 0.8 * s["slope"] * nbar_mean + s["leak_2q"]


def _notes(noise: str, f: dict, task: str) -> list:
    """What is particular to one row (what holds for every row is the campaign's `notes`)."""
    if noise == repro.CHAIN_NOISE:
        one, k = "One fitted number: the two-qubit gate's error, fitted to ", repro.chain_scale(task)
        if task == "chain_bb18_repro":
            return [one + "this code's own Z memory."]
        if k is None:
            return [one + "BB[[18,4,3]]'s Z memory and used unchanged for this code: the paper's Fig. 12 has no "
                    "histogram for it."]
        return [one + f"BB[[18,4,3]]'s Z memory and scaled to this code by the paper's Fig. 12 (x {k:.3f})."]
    s = pricing.settings(noise)
    return [f"On this chain the gate meets the heat gathered between measurement rounds, so its mean error is "
            f"{hot_gate(noise, f['nbar_mean'] or 0.0):.2e}; the break-even line stands at the cooled gate's "
            f"{s['r_2q'] + s['leak_2q']:.2e}."]


def campaign_notes(boots: int = 1000) -> list:
    """What a reader must know of the whole reproduction; every number in it is computed from the recorded rows."""
    R = recorded()
    own, study = R["runs"][repro.CHAIN_NOISE], R["runs"][STUDY_NOISE]
    ratio = {n: {b: [_fit(t, n, b, boots)["p_L"] / R["tasks"][t]["measured"][b][0] for t in repro.CHAIN] for b in "XZ"}
             for n in (repro.CHAIN_NOISE, STUDY_NOISE)}
    x, z = ratio[repro.CHAIN_NOISE]["X"], ratio[repro.CHAIN_NOISE]["Z"]
    below = [1 / v for b in "XZ" for v in ratio[STUDY_NOISE][b]]
    rej = [(T["code"], _fit(t, repro.CHAIN_NOISE, "Z", boots)["rejected"], T["rejected_measured"])
           for t, T in R["tasks"].items() if T["rejected_measured"] is not None]
    assert all(mine < theirs for _, mine, theirs in rej)
    name, mine, theirs = rej[0]
    hot = [hot_gate(STUDY_NOISE, _fit(t, STUDY_NOISE, b, boots)["nbar_mean"]) for t in repro.CHAIN for b in "XZ"]
    s = pricing.settings(STUDY_NOISE)
    return [
        "These are recorded rows, not pooled campaign results. The schedule is hand-built from the paper's "
        "Appendix C (bare ancillas, one gate at a time, the ancillas read together in mid-circuit measurement "
        "rounds): the study's compiler did not write it and no rule set checked it, so the machine has no page. "
        f"Each rate was sampled once, on one computer, on {R['when']}: {own['shots']:,} shots a circuit under "
        f"{repro.CHAIN_NOISE} and {study['shots']:,} under {STUDY_NOISE}. Nobody can take these rows as tasks; each "
        "one's zip holds its circuits and the script that samples them.",
        "The rate is the paper's own, for the measured value and for the rate here alike: its Eq. (1) fitted over "
        "one to six cycles, per cycle and logical qubit. The eight codes above take one circuit and "
        f"1 - (1 - p)^(1/rounds), which reads {100 * (1 - estimate.per_round_of(2e-2, 6) / 2e-2):.0f}% lower at "
        f"2e-2 and {100 * (1 - estimate.per_round_of(1e-2, 6) / 1e-2):.1f}% lower at 1e-2. Shots with a leaked ion are "
        "rejected, as in the experiment.",
        f"Decoder here: {R['decoder']}. The paper: {R['decoder_paper']}.",
        f"{repro.CHAIN_NOISE} is the study's channels with the chain's own published numbers and one fitted "
        f"number: the two-qubit gate's error, {repro.CHAIN_P2:g} as a depolarizing probability, fitted to "
        "BB[[18,4,3]]'s measured Z-basis rate (the paper's benchmarks put that gate between 4.2e-3 and 9.2e-3); "
        "each code's gate is that number scaled by its qubit map's mean in the paper's Fig. 12 where the figure "
        "gives one (four codes); the two toric codes and the concatenated code use it unchanged. Reset "
        "error, the gates' leakage and heating are off, because the paper reports no number for them.",
        f"{repro.CHAIN_NOISE} "
        f"under-states the X basis: its X-memory rates are {min(x):.2f} to {max(x):.2f} of the measured ones (Z: "
        f"{min(z):.2f} to {max(z):.2f}). It also rejects fewer shots for leakage than the experiment: "
        f"{100 * mine:.0f}% against {100 * theirs:.0f}% for {name} over six cycles.",
        f"{STUDY_NOISE} is the study's graded model with nothing changed, the Helios-based numbers on this chain's "
        f"schedule: its rates are {min(below):.0f} to {max(below):.0f} times below the measured ones. Its break-even "
        f"line is the cooled gate's error, {s['r_2q'] + s['leak_2q']:.2e}; with the heat the chain gathers between "
        f"measurement rounds the gate's mean error is {min(hot):.2e} to {max(hot):.2e}.",
    ]


def rows(files: dict, boots: int = 1000) -> list:
    """The campaign's recorded rows: each task, each memory basis, under each noise model.  `files`: a task's
    zip as {url, sha256, bytes}."""
    R = recorded()
    out = []
    for task in repro.CHAIN:
        T = R["tasks"][task]
        code = codes.Code(T["code"])
        for basis in "XZ":
            for noise in (repro.CHAIN_NOISE, STUDY_NOISE):
                f = _fit(task, noise, basis, boots)
                row = {"code": task, "point": POINT, "label": LABELS[basis], "basis": basis,
                       "family": repro.CHAIN_FAMILY, "noise": noise,
                       "ions": code.n + code.ancillas, "T_round_ms": round(schedule.cycle_ms(code), 3),
                       "value": f["p_L"], "lo": f["lo"], "hi": f["hi"],
                       "schedule": SCHEDULE, "schedule_about": SCHEDULE_ABOUT, "estimator": ESTIMATOR,
                       "decoder": R["decoder"],
                       "shots": f["shots"], "circuits": len(R["cycles"]), "computers": R["computers"],
                       "when": R["when"], "rejected": f["rejected"],
                       "notes": _notes(noise, f, task),
                       "files": [{**files[task], "what": ZIP_WHAT}]}
                if T["rejected_measured"] is not None:
                    row["rejected_measured"] = T["rejected_measured"]
                if noise == repro.CHAIN_NOISE:
                    # this code's own gate: the model's fitted number times the code's Fig. 12 factor
                    row["two_qubit_error"] = repro.chain_r_2q(task)
                out.append(row)
    return out


def _codes() -> dict:
    R = recorded()
    out = {}
    for task, c in repro.CHAIN.items():
        T = R["tasks"][task]
        pub = []
        for basis in "XZ":
            m, err = T["measured"][basis]
            pub.append({"label": LABELS[basis], "value": m, "lo": round(m - err, 10), "hi": round(m + err, 10),
                        "source": R["source"],
                        "what": f"The logical error rate per cycle and logical qubit of the {basis} memory, measured "
                                "on the 40-ion chain: p_L of the paper's Eq. (1), fitted over one to six cycles "
                                "(Table 1). The interval is the value plus and minus its printed error. Shots "
                                "with detected leakage are rejected."})
        out[task] = {"title": f"{c['code']} on the 40-ion stationary chain", "short": c["code"],
                     "logical_qubits": c["logical_qubits"],
                     "about": f"The memory experiment of {c['code']} on one trap of 40 ions with no transport, as "
                              "arXiv:2606.06455 ran it, on a schedule hand-built from the paper's Appendix C.",
                     "published": pub}
    return out


def manifest(files: dict, created: str, boots: int = 1000) -> dict:
    from qccd.qec.reproduce import source_commit

    return {
        "schema": "qccd.goal3_campaign.v1", "id": repro.CAMPAIGN, "kind": repro.KIND,
        "title": "Reproduced experiments: eight codes on a 40-ion stationary chain (arXiv:2606.06455)",
        "created": created,
        "source": {"repository": REPOSITORY, "commit": source_commit()},
        "model": {"noise": STUDY_NOISE, "physics": STUDY_PHYSICS},
        "seed_base": int(created.replace("-", "")),
        "cases": [], "codes": _codes(), "notes": campaign_notes(boots), "recorded": rows(files, boots),
    }


def main(argv=None) -> int:
    from qccd.official.campaigns import check_manifest

    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", required=True, help="where the zips and the manifest go")
    ap.add_argument("--created", help="the campaign's day (default: today)")
    ap.add_argument("--boots", type=int, default=1000, help="bootstrap draws of an interval (default 1000)")
    a = ap.parse_args(argv)
    out = Path(a.out)
    files = {}
    for task in repro.CHAIN:
        data = task_zip(task, a.boots)
        url = f"repro/{repro.CAMPAIGN}/{task}.zip"
        (out / url).parent.mkdir(parents=True, exist_ok=True)
        (out / url).write_bytes(data)
        files[task] = {"url": url, "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
        print(f"{task}: {len(data) / 1e3:.1f} KB  {files[task]['sha256'][:12]}", flush=True)
    m = check_manifest(manifest(files, a.created or datetime.date.today().isoformat(), a.boots))
    path = out / f"{repro.CAMPAIGN}.json"
    path.write_text(json.dumps(m, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"manifest {path.name}: {len(m['recorded'])} recorded rows, {len(m['cases'])} cases", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
