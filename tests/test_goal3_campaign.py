"""Goal 3's final run as a campaign (docs/goal3-tasks.md): the compile side.

* `sweep.py --prepare` compiles every point in both gate sets (ms and rzz), judges it and writes
  the noisy stim circuit, and samples nothing;
* `campaign.py build` makes one kit per (case, gate set) (the case's reproduce zip, naming the
  campaign, the case and its target) and the manifest, `qccd.goal3_campaign.v1`, whose circuit
  digests are the kits' `circuit.stim` bytes, per gate set;
* a kit's `run.py --seed S --shots N --result FILE` draws exactly N shots, counts what
  `estimate_ler` counts, writes `qccd.goal3_result.v1` with the gate set and the decoder declared,
  and gives the same counts twice with `--serial` (one seeded sampler), with the case's decoder,
  another shipped one with its settings, or the participant's own (`--decoder-module`); without
  `--serial` sinter draws the same number of shots on several processes, and the result says so;
* a case's target is a count of logical errors (`qccd.qec.precision`), its shard sized by the case's
  own rate when one is known, and `campaign.py retarget` makes a new campaign of an existing one's
  kits without compiling.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import subprocess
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
pytest.importorskip("pymatching")

KIT_FILES = ["README.md", "circuit.qasm", "machine.arch.json", "hardware_program.tsir.json",
             "hardware_program.txt", "certificate.qcert.json", "detectors.json", "circuit.stim",
             "circuit.clifft", "experiment.json", "run.py", "regenerate.py", "requirements.txt"]
CASE_KEYS = {"id", "code", "family", "point", "release", "rounds", "ions", "T_round_ms", "rail_um", "rail_us",
             "rule_set", "rules_failed", "decoder", "stim_sha256", "clifft_sha256", "kit", "target", "gate_sets"}
GATE_SET_KEYS = {"stim_sha256", "clifft_sha256", "kit", "T_round_ms", "rail_um", "rail_us"}
RESULT_KEYS = {"schema", "campaign", "case", "stim_sha256", "seed", "shots", "errors", "gate_set", "decoder",
               "versions", "seconds", "platform", "sampler"}
#: a leaking case's shard (qccd-noise@8) names the circuit Clifft sampled as well
LEAK_RESULT_KEYS = RESULT_KEYS | {"clifft_sha256"}
POINT = {"family": "Cyclone", "name": "cyclone8_n3", "generator": "cyclone", "params": {"x": 8, "n": 3},
         "deck": {"x": 8, "n": 3}, "about": "Cyclone: a ring of 8 traps of up to 3 ions"}
CUSTOM = '''"""A custom decoder for the test: PyMatching, wrapped, as a factory and as a sinter-style object."""
import numpy as np
import pymatching


def make(dem):
    m = pymatching.Matching.from_detector_error_model(dem)
    return lambda det: m.decode_batch(det)


class _Sinter:
    def compile_for_dem(self, *, dem):
        m = pymatching.Matching.from_detector_error_model(dem)

        class Compiled:
            def decode_shots_bit_packed(self, *, bit_packed_detection_event_data):
                det = np.unpackbits(bit_packed_detection_event_data, axis=1, bitorder="little",
                                    count=dem.num_detectors).astype(bool)
                return np.packbits(np.asarray(m.decode_batch(det), dtype=bool), axis=1, bitorder="little")
        return Compiled()


sinter_style = _Sinter()
'''


def _run(script: Path, *args: str) -> subprocess.CompletedProcess:
    """A kit's script as a contributor runs it: in its folder, isolated, no QCCD code on the path."""
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "QCCD_BEAM_DECODER")}
    return subprocess.run([sys.executable, "-I", str(script), *args], cwd=str(script.parent), env=env,
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    import campaign
    import sweep
    tmp = tmp_path_factory.mktemp("campaign")
    work, results, out = tmp / "work", tmp / "results", tmp / "out"
    rows = {g: sweep.grade("surface3", {**POINT, "speed_m_s": sweep.FINAL_SPEED, "gate_set": g}, str(work),
                           prepare=True) for g in ("ms", "rzz")}
    assert all(r["status"] == "prepared" for r in rows.values()), rows
    results.mkdir()
    (results / "surface3.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows.values()), encoding="utf-8")
    rc = campaign.main(["build", "--campaign", "goal3-paper@2", "--work", str(tmp / "elsewhere"), str(work),
                        "--out", str(out), "--results", str(results), "--created", "2026-12-01"])
    assert rc == 0
    manifest = json.loads((out / "goal3-paper@2.json").read_text(encoding="utf-8"))
    return rows, work, out, manifest


def test_prepare_compiles_both_gate_sets_judges_and_samples_nothing(built):
    rows, work, _out, _m = built
    for g, row in rows.items():
        assert row["gate_set"] == g and row["speed_m_s"] == 4.0 and row["noise"] == "qccd-noise@9"
        assert row["physics"] == "qccd-physics@8"
        # every ion starts cooled: the compiler's first cooling, before any gate, is taken out
        assert row["start_cool_dropped"] == 1
        assert row["rules_failed"] == [] and "ler" not in row
        folder = work / "surface3" / "cyclone8_n3" / g
        assert not (folder / "ler_report.json").exists()
        assert row["T_round_ms"] == row["T_ms"] / 6          # a Z then an X memory of 3 rounds each
        stim = (folder / "circuit.stim").read_bytes()
        assert row["stim"]["sha256"] == hashlib.sha256(stim).hexdigest() and row["stim"]["bytes"] == len(stim)
        # qccd-noise@8 leaks: circuit.stim is the decoder's prior, circuit.clifft the circuit Clifft samples
        leak = (folder / "circuit.clifft").read_bytes()
        assert row["clifft"] == {"sha256": hashlib.sha256(leak).hexdigest(), "bytes": len(leak)}
        assert b"LEAKAGE" in leak and b"LEAKAGE" not in stim
        assert row["ler_budget"]["max_errors"] == 200 and row["ler_budget"]["max_shots"] == 2_000_000
    assert rows["ms"]["stim"]["sha256"] != rows["rzz"]["stim"]["sha256"]


def test_the_manifest_is_the_contract_s(built):
    from qccd.official.campaigns import check_manifest
    from qccd.project import REPOSITORY
    rows, _work, out, m = built
    check_manifest(json.loads(json.dumps(m)))           # what the server loads
    assert set(m) == {"schema", "id", "title", "created", "source", "model", "seed_base", "cases"}
    assert m["schema"] == "qccd.goal3_campaign.v1" and m["id"] == "goal3-paper@2"
    assert m["title"] == "Goal 3, final run: the paper's table, every family at 4 m/s"
    assert m["created"] == "2026-12-01" and m["seed_base"] == 20261201
    assert m["source"]["repository"] == REPOSITORY
    assert m["model"] == {"noise": "qccd-noise@9", "physics": "qccd-physics@8", "speed_m_s": 4.0, "gate_set": "ms",
                          "gate_sets": ["ms", "rzz"]}
    [c] = m["cases"]
    assert set(c) == CASE_KEYS and "gate_sets_refused" not in c
    assert (c["id"], c["code"], c["family"], c["point"]) == ("surface3/cyclone8_n3", "surface3", "Cyclone", "cyclone8_n3")
    assert c["release"] == "goal3_surface3_mem@7" and c["rounds"] == 3 and c["ions"] == 17
    assert c["rule_set"] == "cyclone-deck" and c["rules_failed"] == []
    from importlib import metadata
    assert c["decoder"] == {"name": "pymatching", "config": {},
                            "label": f"Minimum-weight perfect matching (pymatching {metadata.version('pymatching')})"}
    assert c["target"] == {"errors": 400, "max_shots": 2_000_000, "shard_shots": 100_000, "min_contributors": 2}
    assert sorted(c["gate_sets"]) == ["ms", "rzz"]
    for g, part in c["gate_sets"].items():
        assert set(part) == GATE_SET_KEYS
        assert part["kit"]["url"] == f"kits/surface3/cyclone8_n3/{g}.zip"
        data = (out / part["kit"]["url"]).read_bytes()
        assert part["kit"]["sha256"] == hashlib.sha256(data).hexdigest() and part["kit"]["bytes"] == len(data)
        # the circuit's digest is the kit's circuit.stim bytes, which are the prepared circuit's
        stim = zipfile.ZipFile(io.BytesIO(data)).read("circuit.stim")
        assert part["stim_sha256"] == hashlib.sha256(stim).hexdigest() == rows[g]["stim"]["sha256"]
        leak = zipfile.ZipFile(io.BytesIO(data)).read("circuit.clifft")
        assert part["clifft_sha256"] == hashlib.sha256(leak).hexdigest() == rows[g]["clifft"]["sha256"]
        # a Cyclone trap of up to 5 ions is 250 um (the sizes slide): 62.5 us at 4 m/s
        assert (part["T_round_ms"], part["rail_um"], part["rail_us"]) == (rows[g]["T_round_ms"], 250.0, pytest.approx(250.0 / 4.0, abs=1e-6))
    # the case's own circuit and kit are the reference variant's, ms
    assert {k: c[k] for k in GATE_SET_KEYS} == c["gate_sets"]["ms"]
    assert c["gate_sets"]["ms"]["stim_sha256"] != c["gate_sets"]["rzz"]["stim_sha256"]
    assert c["gate_sets"]["ms"]["clifft_sha256"] != c["gate_sets"]["rzz"]["clifft_sha256"]


def test_the_kits_are_the_reproduce_zips_with_the_campaign_s_identity(built):
    _rows, _work, out, m = built
    [c] = m["cases"]
    for g, part in c["gate_sets"].items():
        z = zipfile.ZipFile(out / part["kit"]["url"])
        assert z.namelist() == KIT_FILES
        exp = json.loads(z.read("experiment.json"))
        assert (exp["campaign"], exp["case"], exp["target"]) == ("goal3-paper@2", "surface3/cyclone8_n3", c["target"])
        assert exp["gate_set"]["name"] == g
        assert exp["reproduces"] == "ler" and exp["published"]["ler"] is None
        assert exp["noise"]["id"] == "qccd-noise@9" and exp["decoder"]["name"] == "pymatching"
        assert exp["files"]["circuit.stim"]["sha256"] == "sha256:" + part["stim_sha256"]
        assert exp["files"]["circuit.clifft"]["sha256"] == "sha256:" + part["clifft_sha256"]
        assert exp["leakage"]["sampler"] == "clifft" and exp["leakage"]["execution"] == "online"
        readme = z.read("README.md").decode("utf-8")
        assert "python run.py --seed SEED --shots SHOTS --result result.json" in readme and "goal3-paper@2" in readme


def test_the_rzz_kit_has_no_molmer_sorensen_gate(built):
    """The rzz program pulses RZZ, which the noise model writes as SQRT_ZZ; the ms program's MS is
    SQRT_XX.  Neither kit holds the other's entangler."""
    _rows, _work, out, m = built
    kits = {g: zipfile.ZipFile(out / p["kit"]["url"]) for g, p in m["cases"][0]["gate_sets"].items()}
    prog = {g: z.read("hardware_program.txt").decode("utf-8") for g, z in kits.items()}
    stim = {g: z.read("circuit.stim").decode("utf-8") for g, z in kits.items()}
    assert re.search(r"\bMS\b", prog["ms"]) and not re.search(r"\bRZZ\b", prog["ms"])
    assert re.search(r"\bRZZ\b", prog["rzz"]) and not re.search(r"\bMS\b", prog["rzz"])
    assert "SQRT_XX" in stim["ms"] and "SQRT_ZZ" not in stim["ms"]
    assert "SQRT_ZZ" in stim["rzz"] and "SQRT_XX" not in stim["rzz"]


def test_a_rebuild_gives_the_same_kit(built, tmp_path):
    import campaign
    rows, work, out, m = built
    for g in ("ms", "rzz"):
        again = campaign.build_kit(rows[g], [str(work)], str(tmp_path), "goal3-paper@2")
        part = again["gate_sets"][g]
        assert part == m["cases"][0]["gate_sets"][g]
        assert (tmp_path / part["kit"]["url"]).read_bytes() == (out / part["kit"]["url"]).read_bytes()


def test_a_folder_with_another_compile_is_passed_over(built, tmp_path):
    import campaign
    rows, work, _out, _m = built
    row = rows["ms"]
    mine = work / "surface3" / "cyclone8_n3" / "ms"
    other = tmp_path / "surface3" / "cyclone8_n3" / "ms"
    other.mkdir(parents=True)
    for f in mine.iterdir():
        other.joinpath(f.name).write_bytes(f.read_bytes())
    (other / "circuit.stim").write_bytes(b"# another compile\n")
    assert campaign.work_folder(row, [tmp_path, work]) == mine
    with pytest.raises(RuntimeError, match="no work folder holds"):
        campaign.build_kit(row, [str(tmp_path)], str(tmp_path / "out"), "goal3-paper@2")


def test_a_gate_set_without_a_program_is_refused_with_why():
    import campaign
    part = {"id": "c/p", "code": "c", "point": "p", "x": 1,
            "gate_sets": {"ms": {"stim_sha256": "a" * 64, "kit": {"url": "k", "sha256": "b" * 64, "bytes": 1},
                                 "T_round_ms": 1.0, "rail_um": 464.0, "rail_us": 116.0}}}
    case = campaign.case_entry([part], {"rzz": "refused: qccdc lowers to ms only"})
    assert case["gate_sets_refused"] == {"rzz": "refused: qccdc lowers to ms only"} and list(case["gate_sets"]) == ["ms"]
    assert case["stim_sha256"] == "a" * 64 and case["x"] == 1
    rzz_only = {**part, "gate_sets": {"rzz": part["gate_sets"]["ms"]}}
    assert campaign.case_entry([rzz_only], {"ms": "rules_failed"}) is None


def test_shard_shots_are_whole_batches_within_the_budget():
    import campaign
    match = {"decoder": "pymatching", "max_errors": 200, "max_shots": 2_000_000}
    bposd = {"decoder": "bposd", "max_errors": 200, "max_shots": 2_000_000, "batch": 10_000}
    assert campaign.shard_shots("surface5", match) == 100_000
    assert campaign.shard_shots("color5", bposd) == 20_000 and campaign.shard_shots("hgp58", bposd) == 20_000
    assert campaign.shard_shots("bb72", bposd) == 10_000
    assert campaign.shard_shots("bb144", bposd) == 10_000                       # by its decoder
    assert campaign.shard_shots("surface3", {**match, "max_shots": 50_000}) == 50_000


@pytest.fixture(scope="module")
def kit(built, tmp_path_factory):
    _rows, _work, out, m = built
    folder = tmp_path_factory.mktemp("kit")
    case = m["cases"][0]
    zipfile.ZipFile(out / case["gate_sets"]["rzz"]["kit"]["url"]).extractall(folder)
    return folder, case


@pytest.fixture(scope="module")
def kit7(tmp_path_factory):
    """A kit of the same point under qccd-noise@7 (release 5), which does not leak: its circuit.stim is what
    is sampled, by sinter or by stim's seeded sampler."""
    import campaign
    import sweep
    tmp = tmp_path_factory.mktemp("campaign7")
    work, results, out = tmp / "work", tmp / "results", tmp / "out"
    row = sweep.grade("surface3", {**POINT, "speed_m_s": sweep.FINAL_SPEED, "gate_set": "ms"}, str(work),
                      prepare=True, noise="qccd-noise@7")
    assert row["status"] == "prepared" and "clifft" not in row, row
    results.mkdir()
    (results / "surface3.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
    # its rzz program is not compiled here: the manifest is written without it
    campaign.main(["build", "--campaign", "goal3-paper@2", "--work", str(work), "--out", str(out),
                   "--results", str(results), "--created", "2026-12-01", "--allow-missing"])
    m = json.loads((out / "goal3-paper@2.json").read_text(encoding="utf-8"))
    [case] = m["cases"]
    assert "clifft_sha256" not in case and "clifft_sha256" not in case["gate_sets"]["ms"]
    folder = tmp / "kit"
    with zipfile.ZipFile(out / case["kit"]["url"]) as z:
        assert z.namelist() == [f for f in KIT_FILES if f != "circuit.clifft"]
        z.extractall(folder)
    return folder, case


def _shard(folder: Path, name: str, *args: str, seed: int = 20261201000007, shots: int = 3000,
           serial: bool = True) -> dict:
    """One shard: from the one seeded sampler (`--serial`, the same counts every time), or by sinter."""
    r = _run(folder / "run.py", "--seed", str(seed), "--shots", str(shots), "--result", name, "--quiet",
             *(("--serial",) if serial else ("--workers", "2")), *args)
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads((folder / name).read_text(encoding="utf-8"))


def _counts(r: dict) -> tuple:
    return r["errors"], r["shots"], r["stim_sha256"], r["seed"], r["gate_set"]


def test_run_py_result_is_the_contract_s_and_deterministic(kit):
    folder, case = kit
    a, b = _shard(folder, "a.json"), _shard(folder, "b.json")
    assert set(a) == LEAK_RESULT_KEYS
    assert a["schema"] == "qccd.goal3_result.v1"
    assert (a["campaign"], a["case"], a["seed"], a["shots"]) == ("goal3-paper@2", "surface3/cyclone8_n3",
                                                                 20261201000007, 3000)
    assert a["gate_set"] == "rzz" and a["stim_sha256"] == case["gate_sets"]["rzz"]["stim_sha256"]
    from importlib import metadata
    assert a["decoder"] == {"name": "pymatching", "version": metadata.version("pymatching"), "config": {}}
    assert set(a["versions"]) == {"python", "stim", "numpy", "pymatching", "clifft"} and all(a["versions"].values())
    # qccd-noise@8 leaks: Clifft samples the kit's circuit.clifft, seeded, on threads that do not change a shot
    assert a["clifft_sha256"] == case["gate_sets"]["rzz"]["clifft_sha256"]
    drew = dict(a["sampler"])
    assert drew.pop("workers") >= 1
    assert drew == {"name": "clifft", "version": metadata.version("clifft"), "seeded": True, "execution": "online"}
    assert 0 <= a["errors"] <= a["shots"] and a["seconds"] >= 0 and a["platform"]
    assert _counts(a) == _counts(b)
    # naming the case's own decoder is the same run
    assert _counts(_shard(folder, "c.json", "--decoder", "pymatching")) == _counts(a)
    # without --serial a leaking kit is still Clifft's, never sinter's, and the threads do not change the shots
    one = _shard(folder, "d.json", "--workers", "1")
    par = _shard(folder, "e.json", serial=False)
    assert (one["sampler"]["name"], one["sampler"]["workers"], par["sampler"]["name"]) == ("clifft", 1, "clifft")
    assert _counts(one) == _counts(par) == _counts(a)


def test_a_leaking_shard_counts_what_the_project_s_clifft_sampler_counts(kit, tmp_path):
    """run.py samples circuit.clifft with no QCCD code; on the same seed and batches its shots are
    `qccd.qec.leakage`'s, which `estimate_ler(..., leakage=)` draws: the same logical errors."""
    import stim
    from qccd.qec.decode import estimate_ler
    from qccd.qec.leakage import LeakageCircuit
    folder, _case = kit
    spec = json.loads((folder / "experiment.json").read_text(encoding="utf-8"))
    lc = LeakageCircuit(text=(folder / "circuit.clifft").read_text(encoding="utf-8"),
                        transitions={k: tuple(map(tuple, m)) for k, m in spec["leakage"]["transitions"].items()})
    shots = spec["sampling"]["batch"] + 1234
    got = _shard(folder, str(tmp_path / "r.json"), seed=11, shots=shots)
    est = estimate_ler(stim.Circuit((folder / "circuit.stim").read_text(encoding="utf-8")), decoder="pymatching",
                       max_shots=shots, max_errors=shots + 1, batch=spec["sampling"]["batch"], seed=11, leakage=lc)
    assert (got["shots"], got["errors"]) == (est.shots, est.errors) == (shots, est.errors)



def test_a_leaking_shard_may_be_drawn_by_scalerqec_and_says_so(kit, tmp_path):
    """`run.py --sampler scalerqec` draws circuit.clifft with ScaLERQEC's leakage sampler: exactly the shots asked
    for, the same counts from the same seed on any number of threads, a result that names the sampler, and a count
    that agrees with Clifft's within their intervals.  A kit that does not leak has no such choice."""
    pytest.importorskip("scalerqec")
    from importlib import metadata
    from qccd.qec import reproduce_run as RR
    folder, _case = kit
    spec = json.loads((folder / "experiment.json").read_text(encoding="utf-8"))
    shots = 4 * spec["sampling"]["batch"]
    a = RR.shard(folder, seed=11, shots=shots, serial=True, workers=1, sampler="scalerqec")
    b = RR.shard(folder, seed=11, shots=shots, serial=True, workers=2, sampler="scalerqec")
    assert set(a) == LEAK_RESULT_KEYS and (a["shots"], a["errors"]) == (shots, b["errors"])
    assert a["sampler"] == {"name": "scalerqec", "version": metadata.version("scalerqec"), "workers": 1, "seeded": True}
    assert a["versions"]["scalerqec"] == metadata.version("scalerqec") and "clifft" not in a["versions"]
    assert a["clifft_sha256"] == hashlib.sha256((folder / "circuit.clifft").read_bytes()).hexdigest()
    ref = RR.shard(folder, seed=11, shots=shots, serial=True, workers=1)
    assert ref["sampler"]["name"] == "clifft"
    (lo, hi), (rlo, rhi) = RR.wilson(a["errors"], shots, z=3.3), RR.wilson(ref["errors"], shots, z=3.3)
    assert lo <= rhi and rlo <= hi, (a["errors"], ref["errors"], shots)
    with pytest.raises(SystemExit, match="--sampler is one of"):
        RR.shard(folder, seed=11, shots=10, sampler="stim")


def test_a_kit_that_does_not_leak_has_no_sampler_to_choose(kit7, tmp_path):
    from qccd.qec import reproduce_run as RR
    folder, _case = kit7
    with pytest.raises(SystemExit, match="whose noise model leaks"):
        RR.shard(folder, seed=11, shots=10, sampler="scalerqec")


def test_sinter_draws_the_shard_s_shots_on_several_processes(kit7, tmp_path):
    """Without --serial the shard is sinter's: exactly the shots asked for, on the worker processes, a
    fresh sample (the seed is the shard's number), the result naming sinter; its count agrees with the
    seeded one within their intervals.  A participant's decoder file goes to the workers as well."""
    pytest.importorskip("sinter")
    from importlib import metadata
    from qccd.qec.reproduce_run import wilson
    folder, case = kit7
    ref = _shard(folder, str(tmp_path / "ref.json"), shots=40_000)
    assert ref["sampler"]["name"] == "stim" and "clifft_sha256" not in ref
    got = _shard(folder, str(tmp_path / "s.json"), shots=40_000, serial=False)
    assert set(got) == RESULT_KEYS and got["shots"] == 40_000 and got["seed"] == ref["seed"]
    assert got["sampler"] == {"name": "sinter", "version": metadata.version("sinter"), "workers": 2, "seeded": False}
    assert got["versions"]["sinter"] == metadata.version("sinter")
    assert got["stim_sha256"] == case["gate_sets"]["ms"]["stim_sha256"]
    (lo, hi), (rlo, rhi) = wilson(got["errors"], got["shots"]), wilson(ref["errors"], ref["shots"])
    assert lo <= rhi and rlo <= hi, (got["errors"], ref["errors"])
    f = tmp_path / "my_decoder.py"
    f.write_text(CUSTOM, encoding="utf-8", newline="\n")
    own = _shard(folder, str(tmp_path / "own.json"), "--decoder-module", f"{f}:make", "--decoder-name", "wrapped",
                 "--decoder-version", "0.1", shots=40_000, serial=False)
    assert own["sampler"]["name"] == "sinter" and own["shots"] == 40_000
    olo, ohi = wilson(own["errors"], own["shots"])
    assert olo <= rhi and rlo <= ohi, (own["errors"], ref["errors"])


def test_a_shard_counts_what_estimate_ler_counts(kit7, tmp_path):
    """Exactly N shots in the kit's batches, no stop on errors: estimate_ler with no error cap."""
    import stim
    from qccd.qec.decode import estimate_ler
    folder, _case = kit7
    spec = json.loads((folder / "experiment.json").read_text(encoding="utf-8"))
    # more shots than one batch, and a number that is not a whole number of batches
    shots = spec["sampling"]["batch"] + 1234
    got = _shard(folder, str(tmp_path / "r.json"), seed=11, shots=shots)
    est = estimate_ler(stim.Circuit((folder / "circuit.stim").read_text(encoding="utf-8")), decoder="pymatching",
                       max_shots=shots, max_errors=shots + 1, batch=spec["sampling"]["batch"], seed=11)
    assert (got["shots"], got["errors"]) == (est.shots, est.errors) == (shots, est.errors)


def test_another_shipped_decoder_declares_exactly_what_it_ran(kit, tmp_path):
    """--decoder bposd with its settings: the result names them, and BP-OSD counts what estimate_ler
    with the same settings counts; twice, the same."""
    pytest.importorskip("ldpc")
    import stim
    from importlib import metadata
    from qccd.qec.decode import estimate_ler
    folder, _case = kit
    args = ("--decoder", "bposd", "--bp-max-iter", "20", "--osd-order", "7")
    a = _shard(folder, str(tmp_path / "a.json"), *args, shots=2000)
    b = _shard(folder, str(tmp_path / "b.json"), *args, shots=2000)
    assert a["decoder"] == {"name": "bposd", "version": metadata.version("ldpc"),
                            "config": {"bp_method": "product_sum", "osd_method": "osd_cs", "osd_order": 7,
                                       "bp_max_iter": 20}}
    assert set(a["versions"]) == {"python", "stim", "numpy", "ldpc", "scipy", "clifft"}
    assert _counts(a) == _counts(b)
    spec = json.loads((folder / "experiment.json").read_text(encoding="utf-8"))
    from qccd.qec.leakage import LeakageCircuit
    lc = LeakageCircuit(text=(folder / "circuit.clifft").read_text(encoding="utf-8"),
                        transitions={k: tuple(map(tuple, m)) for k, m in spec["leakage"]["transitions"].items()})
    est = estimate_ler(stim.Circuit((folder / "circuit.stim").read_text(encoding="utf-8")), decoder="bposd",
                       bp_max_iter=20, max_shots=2000, max_errors=2001, batch=spec["sampling"]["batch"],
                       seed=20261201000007, leakage=lc)
    assert a["errors"] == est.errors
    other = _shard(folder, str(tmp_path / "o.json"), "--decoder", "bposd", "--osd-order", "2", "--bp-method",
                   "minimum_sum", shots=2000)
    cfg = dict(other["decoder"]["config"])
    assert cfg.pop("bp_max_iter") >= 100              # none given: the detector count, at least 100, as used
    assert cfg == {"bp_method": "minimum_sum", "osd_method": "osd_cs", "osd_order": 2}


def test_a_participant_s_own_decoder_is_run_and_carried(kit, tmp_path):
    """A decoder file wrapping PyMatching, as a factory and as a sinter-style object, counts what
    --decoder pymatching counts on the same seed, and the result carries the file itself."""
    folder, _case = kit
    f = tmp_path / "my_decoder.py"
    f.write_text(CUSTOM, encoding="utf-8", newline="\n")
    ref = _shard(folder, str(tmp_path / "ref.json"), "--decoder", "pymatching")
    own = _shard(folder, str(tmp_path / "own.json"), "--decoder-module", f"{f}:make", "--decoder-name", "wrapped",
                 "--decoder-version", "0.1", "--decoder-config", '{"note": "pymatching inside"}',
                 "--decoder-description", "PyMatching, wrapped", "--decoder-url", "https://example.org/wrapped")
    sinter = _shard(folder, str(tmp_path / "sinter.json"), "--decoder-module", f"{f}:sinter_style",
                    "--decoder-name", "wrapped-sinter", "--decoder-version", "0.1")
    assert own["errors"] == sinter["errors"] == ref["errors"] and own["shots"] == ref["shots"]
    d = own["decoder"]
    assert (d["name"], d["version"], d["config"]) == ("wrapped", "0.1", {"note": "pymatching inside"})
    assert (d["description"], d["url"]) == ("PyMatching, wrapped", "https://example.org/wrapped")
    data = f.read_bytes()
    assert d["source"] == {"kind": "file", "filename": "my_decoder.py", "entry": "my_decoder:make",
                           "sha256": hashlib.sha256(data).hexdigest(), "text": data.decode("utf-8")}
    assert sinter["decoder"]["source"]["entry"] == "my_decoder:sinter_style"


def test_regenerate_py_rebuilds_both_circuits_of_a_leaking_kit(kit, tmp_path):
    """regenerate.py writes circuit.stim (the decoder's prior) and circuit.clifft (what Clifft samples) from the
    program again and requires both; a changed circuit.clifft is NOT REPRODUCED."""
    import shutil
    folder, _case = kit
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = str(ROOT)

    def regen(f: Path) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(f / "regenerate.py")], cwd=str(f), env=env, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=900)
    r = regen(folder)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "identical to circuit.stim" in r.stdout and "identical to circuit.clifft" in r.stdout, r.stdout
    odd = tmp_path / "odd"
    shutil.copytree(folder, odd)
    text = (odd / "circuit.clifft").read_text(encoding="utf-8")
    (odd / "circuit.clifft").write_text(text + "TICK\n", encoding="utf-8")       # one line more
    r = regen(odd)
    assert r.returncode == 1 and "DIFFERENT from circuit.clifft" in r.stdout and "NOT REPRODUCED" in r.stdout, r.stdout


def test_run_py_says_what_is_wrong_with_a_decoder(kit, tmp_path):
    folder, _case = kit
    out = str(tmp_path / "x.json")
    for args, said in ((("--decoder", "beam"), "QCCD_BEAM_DECODER"),
                       (("--osd-order", "3"), "--decoder bposd"),
                       (("--decoder-module", "json:loads"), "--decoder-requirement"),
                       (("--decoder-module", "x.py:make", "--decoder-name", "pymatching", "--decoder-version", "1"),
                        "ships")):
        r = _run(folder / "run.py", "--seed", "1", "--shots", "100", "--result", out, *args)
        if args[1] == "beam" and r.returncode == 0:
            continue                                          # the beam decoder is built on this machine
        assert r.returncode != 0 and said in r.stdout + r.stderr, (args, r.stdout + r.stderr)
    assert not Path(out).exists()
    r = _run(folder / "run.py", "--shots", "100", "--decoder", "bposd")
    assert r.returncode != 0 and "--result" in r.stderr


def test_run_py_without_result_is_the_reproduce_run_and_result_needs_its_shard(kit, tmp_path):
    folder, _case = kit
    r = _run(folder / "run.py", "--shots", "2000", "--quiet", "--json", str(tmp_path / "j.json"))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "No published rate to compare with." in r.stdout
    j = json.loads((tmp_path / "j.json").read_text(encoding="utf-8"))
    assert j["shots"] == 2000 and j["verdict"] == "nothing published" and "schema" not in j
    # a rate is comparable from COMPARE_ERRORS logical errors; --errors samples until then
    from qccd.qec.precision import COMPARE_ERRORS, half_width
    assert j["compare_errors"] == COMPARE_ERRORS and j["comparable"] == (j["errors"] >= COMPARE_ERRORS)
    r = _run(folder / "run.py", "--errors", "60", "--serial", "--quiet", "--json", str(tmp_path / "e.json"))
    assert r.returncode == 0, r.stdout + r.stderr
    e = json.loads((tmp_path / "e.json").read_text(encoding="utf-8"))
    assert e["errors"] >= 60 and not e["comparable"] and e["sampler"]["name"] == "clifft"
    assert e["precision"] == pytest.approx(half_width(e["errors"]), rel=0.05)
    both = _run(folder / "run.py", "--seed", "1", "--shots", "100", "--errors", "5", "--result", str(tmp_path / "x.json"))
    assert both.returncode != 0 and "--errors" in both.stderr and not (tmp_path / "x.json").exists()
    bad = _run(folder / "run.py", "--shots", "100", "--result", str(tmp_path / "x.json"))
    assert bad.returncode != 0 and "--seed" in bad.stderr and not (tmp_path / "x.json").exists()


def test_a_target_is_a_count_of_logical_errors_and_a_shard_is_sized_by_the_case_s_rate(built, tmp_path):
    """400 pooled logical errors finish a case.  With the case's rate from an earlier campaign a shard is
    the shots expected to count 200, and the ceiling five times the shots 400 are expected to take."""
    import campaign
    from qccd.official.campaigns import check_manifest
    from qccd.qec.precision import COMPARE_ERRORS, HEADROOM, SHARD_ERRORS
    rows, _work, _out, m = built
    assert (COMPARE_ERRORS, SHARD_ERRORS, HEADROOM) == (400, 200, 5)
    assert campaign.target(rows["ms"]) == m["cases"][0]["target"]
    stim_row = {k: v for k, v in rows["ms"].items() if k != "clifft"}
    t = campaign.target(stim_row, rate=2e-4)
    assert t == {"errors": 400, "min_contributors": 2, "shard_shots": 1_000_000, "max_shots": 10_000_000,
                 "shard_errors": 200, "rate_estimate": 2e-4}
    # a leaking case (qccd-noise@8, sampled by Clifft) has shards of half the errors, so that a shard stays minutes
    assert campaign.LEAK_SHARD_ERRORS == 100
    assert campaign.target(rows["ms"], rate=2e-4) == {**t, "shard_shots": 500_000, "shard_errors": 100}
    # ... and at most ten of the table's shards, not a hundred: a rare error does not make an hours-long shard
    assert campaign.target(stim_row, rate=1e-5)["shard_shots"] == 10_000_000
    assert campaign.target(rows["ms"], rate=1e-5)["shard_shots"] == 1_000_000 == 10 * campaign.SHARD_SHOTS["surface3"]
    # a rate high enough that the release's ceiling is more than enough: the ceiling stays the release's
    hot = campaign.target(stim_row, rate=0.02)
    assert (hot["shard_shots"], hot["max_shots"]) == (10_000, 2_000_000)
    # the server takes a target with the two extra keys
    doc = json.loads(json.dumps(m))
    doc["cases"][0]["target"] = t
    check_manifest(doc)
    # the rates as the server serves them; a case with too few errors to size by has none
    f = tmp_path / "rates.json"
    f.write_text(json.dumps({"rates": {"surface3/cyclone8_n3": {"ms": [1_000_000, 200, 0, 0, 0, [], "open"],
                                                                 "rzz": [1_000_000, 500, 0, 0, 0, [], "open"]},
                                       "surface3/other": {"ms": [2_000_000, 3, 0, 0, 0, [], "open"]}}}),
                 encoding="utf-8")
    rates = campaign.load_rates(f)
    assert rates == {"surface3/cyclone8_n3": {"ms": 2e-4, "rzz": 5e-4}}
    assert campaign.case_rate(rates, "surface3/cyclone8_n3") == 2e-4 and campaign.case_rate(rates, "surface3/other") is None


def test_retarget_makes_a_new_campaign_of_the_same_compile(built, tmp_path):
    """`campaign.py retarget`: every kit again with the new campaign's name and target and today's run.py,
    every other file byte for byte; the manifest's circuits unchanged, so the server pools the old results."""
    import campaign
    from qccd.official.campaigns import check_manifest
    _rows, _work, out, m = built
    src = out / "goal3-paper@2.json"
    rates = tmp_path / "rates.json"
    rates.write_text(json.dumps({"rates": {"surface3/cyclone8_n3": {"ms": [1_000_000, 200, 0, 0, 0, [], "open"]}}}),
                     encoding="utf-8")
    new = tmp_path / "new"
    args = ["retarget", "--from", str(src), "--campaign", "goal3-paper@3", "--kits", str(out), "--out", str(new),
            "--rates", str(rates), "--created", "2026-12-12"]
    with pytest.raises(SystemExit, match="seed"):
        campaign.main([*args, "--seed-base", str(m["seed_base"])])
    assert campaign.main([*args, "--seed-base", "20261212"]) == 0
    got = json.loads((new / "goal3-paper@3.json").read_text(encoding="utf-8"))
    check_manifest(json.loads(json.dumps(got)))
    assert (got["id"], got["seed_base"], got["created"]) == ("goal3-paper@3", 20261212, "2026-12-12")
    assert got["retargeted"]["from"] == "goal3-paper@2" and got["model"] == m["model"]
    [c], [was] = got["cases"], m["cases"]
    # the case leaks (qccd-noise@8): its shard counts LEAK_SHARD_ERRORS, as `build` sizes it
    assert c["target"] == {"errors": 400, "min_contributors": 2, "shard_shots": 500_000, "max_shots": 10_000_000,
                           "shard_errors": 100, "rate_estimate": 2e-4}
    assert {k: v for k, v in c.items() if k not in ("target", "gate_sets", "kit")} == \
           {k: v for k, v in was.items() if k not in ("target", "gate_sets", "kit")}
    for g, part in c["gate_sets"].items():
        old = zipfile.ZipFile(out / was["gate_sets"][g]["kit"]["url"])
        data = (new / part["kit"]["url"]).read_bytes()
        assert part["kit"] == {"url": was["gate_sets"][g]["kit"]["url"], "sha256": hashlib.sha256(data).hexdigest(),
                               "bytes": len(data)}
        assert part["stim_sha256"] == was["gate_sets"][g]["stim_sha256"]
        z = zipfile.ZipFile(io.BytesIO(data))
        assert z.namelist() == KIT_FILES
        changed = {n for n in KIT_FILES if z.read(n) != old.read(n)}
        assert changed <= {"README.md", "experiment.json", "run.py", "requirements.txt"} and "experiment.json" in changed
        exp, before = json.loads(z.read("experiment.json")), json.loads(old.read("experiment.json"))
        assert (exp["campaign"], exp["case"], exp["target"]) == ("goal3-paper@3", "surface3/cyclone8_n3", c["target"])
        assert exp["rekit"]["from"] == "goal3-paper@2" and exp["built"] == before["built"]
        assert exp["files"] == before["files"] and exp["noise"] == before["noise"]
        readme = z.read("README.md").decode("utf-8")
        assert "goal3-paper@3" in readme and "goal3-paper@2" not in readme and "400" in readme
    assert c["kit"] == c["gate_sets"]["ms"]["kit"]
    # a kit that is not the old manifest's is refused
    bad = tmp_path / "bad"
    for g, part in was["gate_sets"].items():
        f = bad / part["kit"]["url"]
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes((out / part["kit"]["url"]).read_bytes() + (b"x" if g == "rzz" else b""))
    with pytest.raises(SystemExit, match="is not the kit"):
        campaign.main(["retarget", "--from", str(src), "--campaign", "goal3-paper@3", "--kits", str(bad),
                       "--out", str(tmp_path / "n2"), "--seed-base", "20261212"])


def test_renoise_writes_the_new_model_s_circuit_from_the_old_campaign_s_kits(built, tmp_path):
    """`campaign.py renoise --noise qccd-noise@8`: a campaign compiled under qccd-noise@6 on qccd-physics@6 gives,
    from its kits alone, the rows and work folders of the same programs under releases 6' model and physics
    (qccd-physics@7: two durations changed): the machine is priced again by the new table, the program timed and
    judged again on it, and each circuit is the one a fresh compile under that release writes; a campaign builds
    from them.  To the current releases (qccd-physics@8, which composes transport heat and time otherwise) it
    refuses: the cooling pass would choose again, so the points are compiled again."""
    import campaign
    import sweep
    old_noise, target = "qccd-noise@6", "qccd-noise@8"
    rows7 = {g: sweep.grade("surface3", {**POINT, "speed_m_s": sweep.FINAL_SPEED, "gate_set": g},
                            str(tmp_path / "work8"), prepare=True, noise=target) for g in ("ms", "rzz")}
    assert all(r["status"] == "prepared" and r["physics"] == "qccd-physics@7" for r in rows7.values()), rows7
    assert sweep.NOISE != old_noise
    work6, res6, out6 = tmp_path / "work6", tmp_path / "res6", tmp_path / "out6"
    rows6 = {g: sweep.grade("surface3", {**POINT, "speed_m_s": sweep.FINAL_SPEED, "gate_set": g}, str(work6),
                            prepare=True, noise=old_noise) for g in ("ms", "rzz")}
    assert all(r["status"] == "prepared" and r["noise"] == old_noise for r in rows6.values()), rows6
    assert {r["release"] for r in rows6.values()} == {sweep.release("surface3", old_noise).id}
    # a point judged by an earlier release is priced by that release's physics, and says so
    old_physics = "qccd-physics@6"
    assert {r["physics"] for r in rows6.values()} == {old_physics} != {sweep.PHYSICS_ID}
    res6.mkdir()
    (res6 / "surface3.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows6.values()), encoding="utf-8")
    assert campaign.main(["build", "--campaign", "goal3-old@1", "--work", str(work6), "--out", str(out6),
                          "--results", str(res6), "--created", "2026-12-12"]) == 0
    old = json.loads((out6 / "goal3-old@1.json").read_text(encoding="utf-8"))
    assert old["model"]["noise"] == old_noise

    # to the current releases: refused, case by case, with why
    cur = campaign.main(["renoise", "--from", str(out6 / "goal3-old@1.json"), "--kits", str(out6 / "kits"), "--work",
                         str(tmp_path / "wcur"), "--results", str(res6), "--results-out", str(tmp_path / "rcur"),
                         "--workers", "1"])
    assert cur != 0
    with pytest.raises(RuntimeError, match="must be compiled again"):
        c6 = old["cases"][0]
        campaign.renoise_one(rows6["ms"], c6["gate_sets"]["ms"], str(out6 / c6["gate_sets"]["ms"]["kit"]["url"]),
                             str(tmp_path / "wcur2"), "goal3-old@1", False)
    work, res = tmp_path / "work", tmp_path / "rows"
    args = ["renoise", "--from", str(out6 / "goal3-old@1.json"), "--kits", str(out6 / "kits"), "--work", str(work),
            "--results", str(res6), "--results-out", str(res), "--workers", "1", "--noise", target]
    assert campaign.main(args) == 0
    got = {r["gate_set"]: r for r in campaign.rows(res, "surface3")}
    assert set(got) == {"ms", "rzz"}
    for g, r in got.items():
        was, fresh = rows6[g], rows7[g]
        assert (r["status"], r["noise"], r["release"]) == ("prepared", target, sweep.release("surface3", target).id)
        assert r["renoised_from"] == {"campaign": "goal3-old@1", "release": was["release"], "noise": old_noise,
                                      "stim_sha256": was["stim"]["sha256"], "roundtrip": True,
                                      "physics": old_physics, "T_round_ms": was["T_round_ms"]}
        # the circuit a compile under the new release writes, and not the old campaign's
        assert r["stim"]["sha256"] == fresh["stim"]["sha256"] != was["stim"]["sha256"]
        assert r["budget"] == fresh["budget"] and r["physics"] == "qccd-physics@7"
        # nothing about the program changed
        same = ("code", "family", "point", "gate_set", "ions", "rules_failed", "decoder", "rounds", "instructions",
                "transport_steps", "cools")
        assert {k: r.get(k) for k in same} == {k: was.get(k) for k in same}
        # its times are the new table's: every number a fresh compile reports, in the same order of fields
        timed = ("T_ms", "T_round_ms", "metrics", "rules_skipped")
        assert {k: r.get(k) for k in timed} == {k: fresh.get(k) for k in timed}
        assert r["T_round_ms"] < was["T_round_ms"]              # a shorter readout and reset
        assert [k for k in r if k != "renoised_from"] == [k for k in fresh]
        folder = work / "surface3" / POINT["name"] / g
        assert hashlib.sha256((folder / "circuit.stim").read_bytes()).hexdigest() == r["stim"]["sha256"]
    # a second run has nothing to do, and the rows stand
    before = (res / "surface3.jsonl").read_bytes()
    assert campaign.main(args) == 0 and (res / "surface3.jsonl").read_bytes() == before

    # the new campaign builds from the re-noised folders, on the new model
    out = tmp_path / "out"
    assert campaign.main(["build", "--campaign", "goal3-new@1", "--work", str(work), "--out", str(out),
                          "--results", str(res), "--created", "2026-12-14"]) == 0
    m = json.loads((out / "goal3-new@1.json").read_text(encoding="utf-8"))
    assert m["model"]["noise"] == target and m["model"] != old["model"]
    [c], [c6] = m["cases"], old["cases"]
    assert c["release"] == sweep.release("surface3", target).id
    for g, part in c["gate_sets"].items():
        assert part["stim_sha256"] == got[g]["stim"]["sha256"] != c6["gate_sets"][g]["stim_sha256"]
        z, z6 = (zipfile.ZipFile(o / p["kit"]["url"]) for o, p in ((out, part), (out6, c6["gate_sets"][g])))
        for name in ("circuit.qasm", "hardware_program.tsir.json", "certificate.qcert.json", "detectors.json"):
            assert z.read(name) == z6.read(name), name
        # the machine is the old kit's with the new table's two durations and nothing else
        mach, mach6 = (json.loads(k.read("machine.arch.json")) for k in (z, z6))
        assert (mach6["primitives"]["measure"]["us"], mach6["primitives"]["reset"]["us"]) == (150, 20)
        assert (mach["primitives"]["measure"]["us"], mach["primitives"]["reset"]["us"]) == (120, 10)
        for k in ("measure", "reset"):
            mach6["primitives"][k] = mach["primitives"][k]
        assert mach == mach6
        assert json.loads(z.read("experiment.json"))["noise"]["id"] == target

    # a kit that is not the old manifest's is refused, and so is a row of another circuit
    bad = tmp_path / "bad"
    for g, part in c6["gate_sets"].items():
        f = bad / part["kit"]["url"]
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes((out6 / part["kit"]["url"]).read_bytes() + b"x")
    assert campaign.main(["renoise", "--from", str(out6 / "goal3-old@1.json"), "--kits", str(bad / "kits"), "--work",
                          str(tmp_path / "w2"), "--results", str(res6), "--results-out", str(tmp_path / "r2"),
                          "--workers", "1", "--noise", target]) != 0
    with pytest.raises(SystemExit, match="has no row of the circuit"):
        campaign.main(["renoise", "--from", str(out6 / "goal3-old@1.json"), "--kits", str(out6 / "kits"), "--work",
                       str(tmp_path / "w3"), "--results", str(res), "--results-out", str(tmp_path / "r3"),
                       "--workers", "1", "--noise", target])

    # a kit whose machine is not its release's pricing of itself (here a cooling of 1 us more) cannot be priced
    # again under the new physics: refused, to be compiled again
    import io
    part = c6["gate_sets"]["ms"]
    buf = io.BytesIO()
    with zipfile.ZipFile(out6 / part["kit"]["url"]) as src, zipfile.ZipFile(buf, "w") as odd:
        for name in src.namelist():
            data = src.read(name)
            if name == "machine.arch.json":
                doc = json.loads(data)
                doc["primitives"]["cool"]["us"] += 1
                data = json.dumps(doc).encode("utf-8")
            odd.writestr(name, data)
    kit = tmp_path / "odd.zip"
    kit.write_bytes(buf.getvalue())
    part = {**part, "kit": {**part["kit"], "sha256": hashlib.sha256(buf.getvalue()).hexdigest()}}
    with pytest.raises(RuntimeError, match="pricing of itself"):
        campaign.renoise_one(rows6["ms"], part, str(kit), str(tmp_path / "w4"), "goal3-old@1", False, target)


def test_the_noise7_rows_are_the_final_run_s_programs_under_the_new_model():
    """`results/noise7/` (goal3-paper@8, 2026-12-14): every row is a row of `results/final/` (goal3-paper@7) with
    its release, noise model, circuit and budget new and its program untouched, and says which circuit it was
    proved against.  Its release is the one that put qccd-noise@7 on qccd-physics@6 (releases 4; BB72's 5)."""
    import campaign
    import sweep
    from qccd.workspace.tasks import find_release
    new_dir, old_dir = GOAL / "results" / "noise7", GOAL / "results" / "final_paper7"
    codes = sorted(f.stem for f in new_dir.glob("*.jsonl"))
    assert codes == ["bb72", "color3", "color5", "color7", "hgp58", "surface3", "surface5", "surface7"]
    n, seen = 0, {}
    for code in codes:
        old = {(r["point"], r.get("gate_set") or "ms"): r for r in campaign.rows(old_dir, code)}
        [rel_id] = {r["release"] for r in campaign.rows(new_dir, code)}
        rel = find_release(rel_id)
        assert (rel.manifest["qec"]["noise"], sweep.physics_id(rel)) == ("qccd-noise@7", "qccd-physics@6")
        for r in campaign.rows(new_dir, code):
            was = old[(r["point"], r.get("gate_set") or "ms")]
            n += 1
            assert (r["status"], r["noise"], r["physics"]) == ("prepared", "qccd-noise@7", "qccd-physics@6"), r["point"]
            assert r["renoised_from"] == {"campaign": "goal3-paper@7", "release": was["release"], "noise": "qccd-noise@6",
                                          "stim_sha256": was["stim"]["sha256"], "roundtrip": True}
            assert r["stim"]["sha256"] != was["stim"]["sha256"]
            # cases that shared a circuit still share one, and no others do
            assert seen.setdefault(was["stim"]["sha256"], r["stim"]["sha256"]) == r["stim"]["sha256"], r["point"]
            assert (r["stim"]["detectors"], r["stim"]["observables"]) == (was["stim"]["detectors"], was["stim"]["observables"])
            # the program: nothing compiled again
            keep = set(was) - {"release", "noise", "stim", "budget", "seconds", "status", "why"}
            assert {k: r.get(k) for k in keep} == {k: was[k] for k in keep}, r["point"]
    assert n == 462 and len(set(seen.values())) == len(seen)


def test_the_physics7_rows_are_the_same_programs_timed_by_the_new_table():
    """`results/physics7/` (goal3-paper@9, 2026-12-15): every row is a row of `results/noise7/` (goal3-paper@8) with
    its program untouched and its machine priced by qccd-physics@7 (a measurement 120 us, a reset 10 us, where
    qccd-physics@6 had 150 us and 20 us): the round is shorter, by under 1%, so the idle budget and the circuit are
    new, and the row says which circuit, table and round it came from.  The noise model is the same qccd-noise@7."""
    import campaign
    import sweep
    from qccd.workspace.tasks import find_release
    new_dir, old_dir = GOAL / "results" / "physics7", GOAL / "results" / "noise7"
    codes = sorted(f.stem for f in new_dir.glob("*.jsonl"))
    assert codes == ["bb72", "color3", "color5", "color7", "hgp58", "surface3", "surface5", "surface7"]
    n, seen, cut = 0, {}, []
    for code in codes:
        old = {(r["point"], r.get("gate_set") or "ms"): r for r in campaign.rows(old_dir, code)}
        [rel_id] = {r["release"] for r in campaign.rows(new_dir, code)}
        rel = find_release(rel_id)
        assert (rel.manifest["qec"]["noise"], sweep.physics_id(rel)) == ("qccd-noise@7", "qccd-physics@7")
        prim = rel.physics()["primitives"]
        assert (prim["measure"]["us"], prim["reset"]["us"]) == (120, 10)
        assert [(r["point"], r.get("gate_set") or "ms") for r in campaign.rows(new_dir, code)] == list(old)
        for r in campaign.rows(new_dir, code):
            was = old[(r["point"], r.get("gate_set") or "ms")]
            n += 1
            assert (r["status"], r["noise"], r["physics"]) == ("prepared", "qccd-noise@7", "qccd-physics@7"), r["point"]
            assert r["renoised_from"] == {"campaign": "goal3-paper@8", "release": was["release"], "noise": "qccd-noise@7",
                                          "stim_sha256": was["stim"]["sha256"], "roundtrip": True,
                                          "physics": "qccd-physics@6", "T_round_ms": was["T_round_ms"]}
            assert not r["rules_failed"] and r["stim"]["sha256"] != was["stim"]["sha256"]
            # cases that shared a circuit still share one, and no others do
            assert seen.setdefault(was["stim"]["sha256"], r["stim"]["sha256"]) == r["stim"]["sha256"], r["point"]
            assert (r["stim"]["detectors"], r["stim"]["observables"]) == (was["stim"]["detectors"], was["stim"]["observables"])
            # the round: shorter, and by what the measurements and resets on its critical path save
            assert 0.99 * was["T_round_ms"] < r["T_round_ms"] < was["T_round_ms"], r["point"]
            assert r["T_ms"] < was["T_ms"] and r["metrics"]["T_helios"] < was["metrics"]["T_helios"]
            cut.append(1 - r["T_round_ms"] / was["T_round_ms"])
            # what a readout or a reset costs in error is the same; only what waits on them idles less
            assert {k: r["budget"][k] for k in ("measure", "reset", "ms_base")} == \
                   {k: was["budget"][k] for k in ("measure", "reset", "ms_base")}
            assert r["budget"]["idle_dephasing"] < was["budget"]["idle_dephasing"]
            # the program: nothing compiled again
            keep = set(was) - {"release", "physics", "stim", "budget", "seconds", "renoised_from", "T_round_ms", "T_ms"}
            assert {k: r.get(k) for k in keep - {"metrics"}} == {k: was[k] for k in keep - {"metrics"}}, r["point"]
            assert {k: v for k, v in r["metrics"].items() if k != "T_helios"} == \
                   {k: v for k, v in was["metrics"].items() if k != "T_helios"}
    assert n == 462 and len(set(seen.values())) == len(seen) == 456
    assert 0.00005 < min(cut) and max(cut) < 0.009


def test_the_noise8_rows_are_the_same_programs_under_leakage_sampled():
    """`results/noise8/` (goal3-paper@10, 2026-12-16, Yuewen Hou and John Ye): every row is a row of
    `results/physics7/` (goal3-paper@9) with its program, machine and times untouched, written under qccd-noise@8 on
    releases 6 (BB72: 7): a new circuit.stim (the decoder's prior) and a circuit.clifft beside it, which Clifft
    samples; the row says which circuit it came from.  The physics is the same qccd-physics@7."""
    import campaign
    from qccd.workspace.tasks import find_release
    new_dir, old_dir = GOAL / "results" / "noise8", GOAL / "results" / "physics7"
    codes = sorted(f.stem for f in new_dir.glob("*.jsonl"))
    assert codes == ["bb72", "color3", "color5", "color7", "hgp58", "surface3", "surface5", "surface7"]
    n, seen, leaks = 0, {}, set()
    for code in codes:
        old = {(r["point"], r.get("gate_set") or "ms"): r for r in campaign.rows(old_dir, code)}
        [rel_id] = {r["release"] for r in campaign.rows(new_dir, code)}
        assert rel_id == f"goal3_{code}_mem@{7 if code == 'bb72' else 6}"
        assert find_release(rel_id).manifest["qec"]["noise"] == "qccd-noise@8"
        assert sorted((r["point"], r.get("gate_set") or "ms") for r in campaign.rows(new_dir, code)) == sorted(old)
        for r in campaign.rows(new_dir, code):
            was = old[(r["point"], r.get("gate_set") or "ms")]
            n += 1
            assert (r["status"], r["noise"], r["physics"]) == ("prepared", "qccd-noise@8", "qccd-physics@7"), r["point"]
            assert r["renoised_from"] == {"campaign": "goal3-paper@9", "release": was["release"], "noise": "qccd-noise@7",
                                          "stim_sha256": was["stim"]["sha256"], "roundtrip": True}
            assert r["stim"]["sha256"] != was["stim"]["sha256"] and r["clifft"]["bytes"] > r["stim"]["bytes"] // 2
            leaks.add(r["clifft"]["sha256"])
            # cases that shared a circuit still share one, and no others do
            assert seen.setdefault(was["stim"]["sha256"], r["stim"]["sha256"]) == r["stim"]["sha256"], r["point"]
            assert (r["stim"]["detectors"], r["stim"]["observables"]) == (was["stim"]["detectors"], was["stim"]["observables"])
            # the program, the machine and its times: nothing compiled, priced or timed again
            keep = set(was) - {"release", "noise", "stim", "clifft", "budget", "seconds", "renoised_from"}
            assert {k: r.get(k) for k in keep} == {k: was[k] for k in keep}, r["point"]
    assert n == 462 and len(set(seen.values())) == len(seen) == len(leaks) == 456


def test_a_rail_at_4_m_s_takes_its_own_length():
    """Every rail at 4 m/s takes its real length (the team's sizes slide, `qccd.arch.sizes`): a Grid
    trap to its junction is half a 375 um cell, 187.5 um / 4 m/s = 46.875 us; a Cyclone trap of up to
    5 ions is 250 um, 62.5 us; WISE's gate zones are 150 um apart, and a swap between neighbours is
    a merge, an in-chain swap and a split along that path.  The cost model prices each segment at its own length, so a machine of
    mixed lengths (WISE: 150 um between zones, 200 um to a junction zone) needs no single price.
    `rail_um` stays the drawn reading of a plain machine and refuses mixed lengths."""
    import boards
    import sweep
    from qccd.arch import Architecture, sizes, speed
    from qccd.cost.models import corrected_model
    exp = boards.experiment("surface3")
    us = lambda doc: doc["primitives"]["shuttle_segment"]["curve"][0]["us"]  # noqa: E731
    gp = {"family": "Grid", "name": "grid4x4", "generator": "lattice", "params": {"a": 4, "b": 4}}
    wp = {"family": "WISE", "name": "wise_h3_3x3", "generator": "wise", "params": {"h": 3, "cx": 3, "cy": 3}}
    grid = sweep.device_doc({**gp, "speed_m_s": 4.0}, exp)
    ring = sweep.device_doc({**POINT, "speed_m_s": 4.0}, exp)
    wise = sweep.device_doc({**wp, "speed_m_s": 4.0}, exp)
    assert us(grid) == pytest.approx(46.875) and us(ring) == pytest.approx(62.5) and us(wise) == pytest.approx(37.5)
    model = corrected_model(sweep.TABLE)
    # a WISE pair between neighbours trades its ions by a merge half (its 150 um rail, the merge), a
    # physical swap and a split half (the split, the rail back): 37.5 + 80 + 200 + 80 + 37.5 us (R44)
    from qccd.arch.wise import Zones
    from qccd.compile.wise_router import exchange_us
    warch = Architecture.from_json(wise)
    assert exchange_us(Zones(warch), warch, model)["h0"] == pytest.approx(37.5 + 80 + 200 + 80 + 37.5)
    for doc, point in ((grid, gp), (ring, POINT), (wise, wp)):
        arch = Architecture.from_json(doc)
        um = sizes.segment_um(doc, point["family"], point["params"])
        for sid, seg in arch.device.segments.items():
            assert model.move(arch, seg, *seg.ends).us >= um[sid] / 4.0 - 1e-9
    assert len(set(round(v, 6) for v in sizes.segment_um(wise, "WISE", wp["params"]).values())) > 1
    # the drawn reading of a plain machine (no speed): one segment at the default pitch
    plain = sweep.device_doc(gp, exp)
    assert speed.rail_um(plain) == 232.0
    mixed = json.loads(json.dumps(plain))
    mixed["geometry"]["segments"][0]["length"] = 1.0
    with pytest.raises(speed.MixedRails, match="not all one length"):
        speed.rail_um(mixed)
