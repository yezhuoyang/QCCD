"""The 40-ion stationary chain's reproduction (arXiv:2606.06455), as recorded rows beside Goal 3.

The user's choice (2026-12-25): "rows now, machine page later".  The chain's schedule is hand-built, so its
results are RECORDED ROWS of a reproduction campaign (qccd/official/campaigns.py), not cases anyone claims:

* the eight codes are the paper's, with its n, k and d, and the hand-built schedule gives its cycle times;
* the circuits the repository writes are, byte for byte, the ones the recorded runs sampled;
* the recorded rate is the paper's own estimator on the recorded counts, with a 95% interval;
* each task has four rows, a memory basis under a noise model, X and Z apart; a row says that its schedule
  is hand-built, what estimated and decoded it, and where its circuits and script are;
* the break-even line of a row under the chain's model is its own code's gate (an average infidelity);
* what the campaign says of itself is computed from the rows, and agrees with the noise model's description;
* the server keeps such rows, lists them apart from cases, and has nothing to claim.
"""

from __future__ import annotations

import copy
import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GOAL = ROOT / "goals" / "goal3"
for p in (ROOT, GOAL):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

pytest.importorskip("stim")
pytest.importorskip("scipy")

#: a few bootstrap draws: these tests check what a row holds, not how tight its interval is
BOOTS = 20


#: what a row under the chain's model says of its gate: fitted on BB[[18,4,3]], scaled where the paper's Fig. 12
#: has a histogram of the code (the reproduction's factors), unchanged where it has none
_ONE = "One fitted number: the two-qubit gate's error, fitted to "
_SCALED = _ONE + "BB[[18,4,3]]'s Z memory and scaled to this code by the paper's Fig. 12 (x %s)."
_SAME = _ONE + "BB[[18,4,3]]'s Z memory and used unchanged for this code: the paper's Fig. 12 has no histogram for it."
FITTED = {"chain_bb18_repro": _ONE + "this code's own Z memory.",
          "chain_bb24_repro": _SCALED % "0.988", "chain_bb30_repro": _SCALED % "1.716",
          "chain_gb16_repro": _SCALED % "0.937", "chain_gb26_repro": _SCALED % "0.993",
          "chain_tor18_repro": _SAME, "chain_tor16_repro": _SAME, "chain_con16_repro": _SAME}


def _files():
    import repro
    return {t: {"url": f"repro/{repro.CAMPAIGN}/{t}.zip", "sha256": hashlib.sha256(t.encode()).hexdigest(), "bytes": 1000}
            for t in repro.CHAIN}


@pytest.fixture(scope="module")
def manifest():
    from chain40 import build
    return build.manifest(_files(), "2026-12-25", BOOTS)


def test_the_eight_codes_are_the_papers_and_the_schedule_gives_its_cycle_times():
    import repro
    from chain40 import codes, schedule
    built = []
    for task, c in repro.CHAIN.items():
        code = codes.Code(c["code"])
        built.append(code)
        assert (code.n, code.k) == (c["n"], c["logical_qubits"]), task
        # the distance, of both types, by exhaustive search
        assert codes.min_distance(code.HX, code.HZ, wmax=c["distance"]) == c["distance"], task
        assert codes.min_distance(code.HZ, code.HX, wmax=c["distance"]) == c["distance"], task
        # every ancilla of a measurement round fits the trap beside the data
        assert code.n + code.ancillas <= 40
        # the hand-built schedule's cycle time is the paper's Table 6 within 0.8%
        assert abs(schedule.cycle_ms(code) / code.cycle_ms - 1) < 0.008, (task, schedule.cycle_ms(code), code.cycle_ms)
    # the one fitted duration is the least-squares fit of those eight cycle times
    assert round(schedule.fit_t_cp(built) * 1e3, 4) == round(schedule.T_CP * 1e3, 4) == 0.4968


def test_a_schedule_without_noise_is_deterministic_and_the_models_numbers_are_the_published_ones():
    import repro
    from chain40 import build, codes, pricing, schedule
    from qccd.qec import noise
    own, study = pricing.settings(repro.CHAIN_NOISE, "chain_bb30_repro"), pricing.settings(build.STUDY_NOISE)
    # the chain's model: the published text's numbers, the gate this code's own, no heat and no exponential term
    assert own["r_2q"] == repro.chain_r_2q("chain_bb30_repro") and not own["heating"] and own["t_lin"] == float("inf")
    assert (own["r_1q"], own["p_readout"], own["leak_mcm"], own["t_g"]) == (3.2e-4, 9e-3, 1.7e-3, 1.28)
    # the study's model, nothing changed: every number its own text's, heated at its physics table's background rate
    pub = noise.describe(build.STUDY_NOISE)["settings"]
    assert all(study[k] == pub[k] for k in ("r_1q", "r_2q", "leak_2q", "p_readout", "t_lin", "t_g", "slope"))
    assert study["heating"] and study["gamma_bg_per_s"] == 29.0 and study["leak_mcm"] == 0.0
    quiet = dict(own, r_1q=0.0, r_2q=0.0, p_readout=0.0, r_crosstalk_near=0.0, t_g=float("inf"), leak_mcm=0.0)
    for name in ("GB[[16,2,4]]", "Con[[16,4,4]]"):
        code = codes.Code(name)
        for basis in "XZ":
            c, rejected, _ = pricing.price(schedule.schedule(code, basis, 3), quiet)
            det, obs = c.compile_detector_sampler(seed=1).sample(64, separate_observables=True)
            assert not det.any() and not obs.any() and rejected == 0.0, (name, basis)
            assert c.num_observables == code.k
    # leakage is a share of rejected shots, never an operation of the circuit
    c, rejected, _ = pricing.price(schedule.schedule(codes.Code("GB[[16,2,4]]"), "Z", 6), pricing.settings(repro.CHAIN_NOISE, "chain_gb16_repro"))
    assert 0.1 < rejected < 0.2 and "LEAK" not in str(c).upper()


def test_the_circuits_written_here_are_the_ones_the_recorded_runs_sampled():
    """Every circuit's SHA-256 as the recorded run sampled it is kept; the build stops on a circuit that differs
    (all 192 were written again and compared when the rows were recorded; a few are checked here)."""
    import repro
    from chain40 import build
    want = json.loads((GOAL / "chain40" / "circuits.sha256.json").read_text(encoding="utf-8"))["circuits"]
    assert list(want) == list(repro.CHAIN)
    assert all(set(by) == {repro.CHAIN_NOISE, build.STUDY_NOISE} and all(len(v) == 12 for v in by.values()) for by in want.values())
    assert len({h for by in want.values() for v in by.values() for h in v.values()}) == 192
    for task, noise, basis, n in (("chain_bb18_repro", repro.CHAIN_NOISE, "X", 1), ("chain_bb18_repro", build.STUDY_NOISE, "Z", 2),
                                  ("chain_gb26_repro", repro.CHAIN_NOISE, "Z", 2), ("chain_con16_repro", build.STUDY_NOISE, "X", 3)):
        text = str(build.circuit(task, noise, basis, n)[0]).replace("\r\n", "\n").strip() + "\n"
        assert hashlib.sha256(text.encode("utf-8")).hexdigest() == want[task][noise][f"{basis}_n{n}"], (task, noise, basis, n)


def test_the_recorded_rate_is_the_papers_estimator_on_the_recorded_counts():
    from chain40 import build, estimate
    R = build.recorded()
    assert R["computers"] == 1 and R["when"] == "2026-12-25" and R["cycles"] == [1, 2, 3, 4, 5, 6]
    assert {n: r["shots"] for n, r in R["runs"].items()} == {"ionq-chain-noise@1": 16000, "qccd-noise@9": 600000}
    for task, T in R["tasks"].items():
        for noise, by in T["rows"].items():
            shots = R["runs"][noise]["shots"]
            for basis, row in by.items():
                A, tau, pL = estimate.fit(R["cycles"], [shots] * 6, row["errors"], T["logical_qubits"])
                # the fit repeats the reproduction's own
                assert pL == pytest.approx(row["p_L"], rel=1e-6) and A == pytest.approx(row["A"], rel=1e-5), (task, noise, basis)
    # the interval is a 95% bootstrap of the counts, and holds the rate
    e = estimate.estimate(R["cycles"], [16000] * 6, R["tasks"]["chain_bb18_repro"]["rows"]["ionq-chain-noise@1"]["Z"]["errors"], 4, boots=200)
    assert e["lo"] < e["p_L"] < e["hi"] and e["p_L"] == pytest.approx(1.087e-2, rel=2e-3) and (e["hi"] - e["lo"]) / e["p_L"] < 0.12
    # what the eight codes' estimator would read off the same curve: a few percent lower at these rates
    assert estimate.per_round_of(2e-2, 6) == pytest.approx(1.898e-2, rel=1e-3) and estimate.per_round_of(1e-4, 6) == pytest.approx(1e-4, rel=1e-3)


def test_the_campaign_is_recorded_rows_alone_x_and_z_apart_under_both_models(manifest):
    import repro
    from chain40 import build, codes
    from qccd.official.campaigns import REPRODUCTION, check_manifest
    from qccd.site import goal3
    m = check_manifest(copy.deepcopy(manifest))
    assert (m["id"], m["kind"], m["cases"]) == (repro.CAMPAIGN, REPRODUCTION, [])
    assert m["model"] == {"noise": "qccd-noise@9", "physics": "qccd-physics@8"}
    assert list(m["codes"]) == list(repro.CHAIN) and len(m["recorded"]) == 32
    R = build.recorded()
    for task, c in repro.CHAIN.items():
        d = m["codes"][task]
        assert d["short"] == c["code"] and d["logical_qubits"] == c["logical_qubits"]
        # the measured values are the paper's Table 1 as recorded, each basis its own, plus and minus its printed error
        assert [p["label"] for p in d["published"]] == ["X memory", "Z memory"]
        for p, basis in zip(d["published"], "XZ"):
            v, err = R["tasks"][task]["measured"][basis]
            assert (p["value"], p["source"]) == (v, "arXiv:2606.06455") and p["lo"] == pytest.approx(v - err) and p["hi"] == pytest.approx(v + err)
            assert "reported" not in p and "Eq. (1)" in p["what"]
        mine = [r for r in m["recorded"] if r["code"] == task]
        # four rows a task: a basis under a noise model; the machine is one name, the basis and the model are fields
        assert [(r["label"], r["noise"]) for r in mine] == [("X memory", repro.CHAIN_NOISE), ("X memory", "qccd-noise@9"),
                                                            ("Z memory", repro.CHAIN_NOISE), ("Z memory", "qccd-noise@9")]
        code = codes.Code(c["code"])
        for r in mine:
            assert (r["point"], r["family"], r["basis"]) == ("chain40", "Chain", r["label"][0])
            assert r["ions"] == code.n + code.ancillas and r["T_round_ms"] == pytest.approx(code.cycle_ms, rel=0.008)
            # what the row is: hand-built, one computer, the estimator and the decoder named, its files
            assert r["schedule"] == "hand-built schedule" and "not compiled" in r["schedule_about"] and "rule set" in r["schedule_about"]
            assert (r["computers"], r["circuits"], r["when"]) == (1, 6, "2026-12-25")
            assert r["shots"] == (16000 if r["noise"] == repro.CHAIN_NOISE else 600000)
            assert "Eq. (1)" in r["estimator"] and "95%" in r["estimator"] and "rejected" in r["estimator"]
            assert r["decoder"].startswith("BP-OSD") and "projected" in r["decoder"]
            assert [f["url"] for f in r["files"]] == [f"repro/{repro.CAMPAIGN}/{task}.zip"] and "script" in r["files"][0]["what"]
            row = R["tasks"][task]["rows"][r["noise"]][r["basis"]]
            assert r["value"] == pytest.approx(row["p_L"], rel=1e-6) and r["lo"] < r["value"] < r["hi"]
            assert r["rejected"] == row["rejected"][-1]
            # the break-even line: under the chain's model the code's own gate, an average infidelity; under the
            # study's model the model's own line, so the row names none
            if r["noise"] == repro.CHAIN_NOISE:
                assert r["two_qubit_error"] == repro.chain_r_2q(task) and r["notes"] == [FITTED[task]], r["notes"]
            else:
                assert "two_qubit_error" not in r and "heat" in r["notes"][0] and "the cooled gate's 7.79e-04" in r["notes"][0]
    bb18 = [r for r in m["recorded"] if r["code"] == "chain_bb18_repro" and r["noise"] == repro.CHAIN_NOISE]
    # BB[[18,4,3]]'s gate is the model's fitted number: 6.26e-3 as an infidelity, not the 7.83e-3 depolarizing probability
    assert bb18[0]["two_qubit_error"] == goal3._break_even(repro.CHAIN_NOISE)["p"] == pytest.approx(6.264e-3)
    assert goal3._break_even("qccd-noise@9")["p"] == pytest.approx(7.79e-4)
    # the fitted point: its Z memory is the measured value within a few percent; its X memory is well below
    assert bb18[1]["value"] / 1.10e-2 == pytest.approx(0.988, abs=0.005) and bb18[0]["value"] / 1.95e-2 == pytest.approx(0.563, abs=0.005)
    assert bb18[0]["rejected"] == pytest.approx(0.142, abs=1e-3) and bb18[0]["rejected_measured"] == 0.437


def test_what_the_campaign_says_of_itself_is_computed_from_its_rows(manifest):
    """The campaign's notes carry what a reader must know: hand-built, recorded on one computer, the paper's
    estimator, the one fitted number, the X basis and the leakage rejection it under-states.  Their numbers are
    the rows', and the noise model's description quotes the same ones."""
    import repro
    from chain40 import build
    notes = manifest["notes"]
    assert len(notes) == 6 and all(len(t) <= 700 for t in notes)
    R = build.recorded()
    rows = manifest["recorded"]

    def ratios(noise, basis):
        return [r["value"] / R["tasks"][r["code"]]["measured"][basis][0] for r in rows if r["noise"] == noise and r["basis"] == basis]
    x = ratios(repro.CHAIN_NOISE, "X")
    assert f"{min(x):.2f} to {max(x):.2f}" == "0.38 to 0.89" and "0.38 to 0.89 of the measured ones" in notes[4]
    assert "0.38 to 0.89" in repro.CHAIN_NOISE_ABOUT
    assert "14% against 44% for BB[[18,4,3]] over six cycles" in notes[4] and "(14% against 44% for BB[[18,4,3]]" in repro.CHAIN_NOISE_ABOUT
    for word in ("recorded rows, not pooled campaign results", "hand-built from the paper's Appendix C", "no rule set checked it",
                 "on one computer, on 2026-12-25", "16,000 shots a circuit under ionq-chain-noise@1 and 600,000 under qccd-noise@9",
                 "Nobody can take these rows as tasks"):
        assert word in notes[0], word
    assert "Eq. (1)" in notes[1] and "5% lower at 2e-2" in notes[1] and "2.5% lower at 1e-2" in notes[1]
    assert "BP-OSD" in notes[2] and "beam search" in notes[2]
    assert "one fitted number" in notes[3] and "0.00783 as a depolarizing probability" in notes[3]
    assert "Reset error, the gates' leakage and heating are off, because the paper reports no number" in notes[3]
    said = "where the figure gives one (four codes); the two toric codes and the concatenated code use it unchanged"
    assert said in notes[3] and said in repro.CHAIN_NOISE_ABOUT
    assert [t for t in repro.CHAIN if repro.chain_scale(t) is None] == ["chain_tor18_repro", "chain_tor16_repro", "chain_con16_repro"]
    assert all(repro.chain_r_2q(t) == repro.chain_r_2q("chain_bb18_repro") for t in repro.CHAIN if repro.chain_scale(t) is None)
    # the study's model, unchanged: far below the measurement, and its line is the cooled gate's
    below = [1 / v for b in "XZ" for v in ratios("qccd-noise@9", b)]
    assert f"{min(below):.0f} to {max(below):.0f} times below" in notes[5] and min(below) > 5
    assert "7.79e-04" in notes[5] and "nothing changed" in notes[5]
    hot = [build.hot_gate("qccd-noise@9", R["tasks"][t]["rows"]["qccd-noise@9"][b]["nbar_mean"]) for t in repro.CHAIN for b in "XZ"]
    assert f"{min(hot):.2e} to {max(hot):.2e}" in notes[5] and 7.79e-4 < min(hot) < max(hot) < 1.3e-3


def test_a_tasks_zip_holds_its_circuits_the_script_and_the_recorded_counts(tmp_path):
    import repro
    from chain40 import build
    task = "chain_gb16_repro"
    data = build.task_zip(task, BOOTS)
    assert data == build.task_zip(task, BOOTS)                      # the same bytes whenever it is built
    z = zipfile.ZipFile(io.BytesIO(data))
    names = sorted(z.namelist())
    assert len(names) == 28 and all(n.startswith(task + "/") for n in names)
    assert {n.split("/", 1)[1] for n in names if "/circuits/" not in n} == {"README.md", "sample.py", "estimate.py", "recorded.json"}
    assert sum(1 for n in names if n.startswith(f"{task}/circuits/{repro.CHAIN_NOISE}/")) == 12
    mine = json.loads(z.read(f"{task}/recorded.json"))
    assert mine["code"] == "GB[[16,2,4]]" and set(mine["rows"]) == {repro.CHAIN_NOISE, "qccd-noise@9"}
    readme = z.read(f"{task}/README.md").decode("utf-8")
    for word in ("hand-built from the paper's Appendix C", "NOT the output of the", "no rule set checked it", "One number is fitted",
                 "python sample.py", "arXiv:2606.06455"):
        assert word in readme, word
    # the script runs on the zip alone: unpacked elsewhere, it samples a circuit, decodes it and fits
    pytest.importorskip("ldpc")
    import subprocess
    z.extractall(tmp_path)
    r = subprocess.run([sys.executable, "-I", "sample.py", "--noise", repro.CHAIN_NOISE, "--basis", "Z", "--shots", "300"],
                       cwd=tmp_path / task, capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stderr[-800:]
    assert r.stdout.count("shots wrong") == 6 and "p_L = " in r.stdout and "recorded: " in r.stdout, r.stdout[-600:]
    print(r.stdout)


def _bad(m, said):
    from qccd.official.campaigns import ManifestError, check_manifest
    with pytest.raises(ManifestError, match=said):
        check_manifest(m)


def test_a_recorded_row_must_say_what_it_is(manifest):
    from qccd.official.campaigns import check_manifest
    check_manifest(copy.deepcopy(manifest))
    m = copy.deepcopy(manifest)
    m["kind"] = "goal3"
    del m["codes"], m["notes"]
    _bad(m, "cases must be a non-empty list")
    m = copy.deepcopy(manifest)
    del m["recorded"]
    _bad(m, "cases must be a non-empty list")
    for key, said in (("schedule", "schedule must say in a few words"), ("estimator", "estimator must say"),
                      ("decoder", "decoder must say"), ("computers", "computers must be a positive integer"),
                      ("files", "files must list what to download"), ("when", "when must be the day"),
                      ("noise", "noise must be a short name")):
        m = copy.deepcopy(manifest)
        del m["recorded"][3][key]
        _bad(m, said)
    m = copy.deepcopy(manifest)
    m["recorded"][0]["lo"] = m["recorded"][0]["value"] * 2
    _bad(m, r"value must lie in \[lo, hi\]")
    m = copy.deepcopy(manifest)
    m["recorded"][0]["label"] = "Y memory"
    _bad(m, "label must be one of")
    m = copy.deepcopy(manifest)
    m["recorded"].append(copy.deepcopy(m["recorded"][0]))
    _bad(m, "appears twice")
    m = copy.deepcopy(manifest)
    m["recorded"][0]["files"][0]["url"] = "https://example.org/a.zip"
    _bad(m, "kit.url must be a relative path")
    m = copy.deepcopy(manifest)
    del m["codes"]["chain_con16_repro"]
    _bad(m, "codes must describe exactly the codes of the cases and the recorded rows")


def test_the_server_keeps_recorded_rows_and_has_nothing_to_claim(manifest, tmp_path):
    pytest.importorskip("fastapi")
    from qccd.official.errors import OfficialError
    from qccd.official.service import OfficialService
    from qccd.workspace.tasks import RELEASES_DIR
    board = json.loads((ROOT / "tests" / "fixtures" / "goal3_campaign.json").read_text(encoding="utf-8"))
    svc = OfficialService(f"sqlite:///{tmp_path / 'o.db'}", RELEASES_DIR, tmp_path / "artifacts", kits_dir=tmp_path / "kits")
    svc.add_campaign(copy.deepcopy(board))
    got = svc.add_campaign(copy.deepcopy(manifest))
    assert got["added"] and got["cases"] == 0
    assert not svc.add_campaign(copy.deepcopy(manifest))["added"]            # the same manifest again changes nothing
    # the board's list does not know it; the full list says how many rows it records, and counts no case
    assert [c["id"] for c in svc.campaigns("goal3")["campaigns"]] == [board["id"]]
    mine = [c for c in svc.campaigns("all")["campaigns"] if c["id"] == manifest["id"]][0]
    assert (mine["kind"], mine["cases"], mine["recorded"]) == ("reproduction", 0, 32)
    assert mine["counts"] == {"finished": 0, "unfinished": 0, "disputed": 0}
    assert "recorded" not in [c for c in svc.campaigns("all")["campaigns"] if c["id"] == board["id"]][0]
    # the manifest is served whole, rows and notes, and no case stands beside it
    full = svc.campaign(manifest["id"])
    assert full["cases"] == [] and full["manifest"]["recorded"] == manifest["recorded"] and full["manifest"]["notes"] == manifest["notes"]
    assert svc.rates(manifest["id"])["rates"] == {} and svc.missing_kits(manifest["id"]) == []
    # nothing to claim
    person = {"id": "u1", "name": "Ada Lovelace"}
    with pytest.raises(OfficialError):
        svc.claim_task(manifest["id"], person, "chain_bb18_repro/chain40")
    with pytest.raises(OfficialError):
        svc.claim_task(manifest["id"], person)
