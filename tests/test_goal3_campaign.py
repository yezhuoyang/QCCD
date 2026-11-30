"""Goal 3's final run as a campaign (docs/goal3-tasks.md): the compile side.

* `sweep.py --prepare` compiles, judges and writes the noisy stim circuit, and samples nothing;
* `campaign.py build` makes one kit per prepared case (the case's reproduce zip, naming the
  campaign, the case and its target) and the manifest, `qccd.goal3_campaign.v1`, whose circuit
  digests are the kits' `circuit.stim` bytes;
* a kit's `run.py --seed S --shots N --result FILE` draws exactly N shots, counts what
  `estimate_ler` counts, writes `qccd.goal3_result.v1`, and gives the same counts twice.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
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
             "experiment.json", "run.py", "regenerate.py", "requirements.txt"]
CASE_KEYS = {"id", "code", "family", "point", "release", "rounds", "ions", "T_round_ms", "rail_um", "rail_us", "rule_set",
             "rules_failed", "decoder", "stim_sha256", "kit", "target"}
RESULT_KEYS = {"schema", "campaign", "case", "stim_sha256", "seed", "shots", "errors", "decoder", "versions",
               "seconds", "platform"}
POINT = {"family": "Cyclone", "name": "cyclone8_n3", "generator": "cyclone", "params": {"x": 8, "n": 3},
         "deck": {"x": 8, "n": 3}, "about": "Cyclone: a ring of 8 traps of up to 3 ions"}


def _run(script: Path, *args: str) -> subprocess.CompletedProcess:
    """A kit's script as a contributor runs it: in its folder, isolated, no QCCD code on the path."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    return subprocess.run([sys.executable, "-I", str(script), *args], cwd=str(script.parent), env=env,
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    import campaign
    import sweep
    tmp = tmp_path_factory.mktemp("campaign")
    work, results, out = tmp / "work", tmp / "results", tmp / "out"
    row = sweep.grade("surface3", {**POINT, "speed_m_s": sweep.FINAL_SPEED}, str(work), prepare=True)
    assert row["status"] == "prepared", row
    results.mkdir()
    (results / "surface3.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
    rc = campaign.main(["build", "--campaign", "goal3-4ms@1", "--work", str(tmp / "elsewhere"), str(work),
                        "--out", str(out), "--results", str(results), "--created", "2026-12-01"])
    assert rc == 0
    manifest = json.loads((out / "goal3-4ms@1.json").read_text(encoding="utf-8"))
    return row, work, out, manifest


def test_prepare_compiles_judges_and_samples_nothing(built):
    row, work, _out, _m = built
    assert row["speed_m_s"] == 4.0 and row["noise"] == "qccd-noise@3" and row["rules_failed"] == []
    assert "ler" not in row and not (work / "surface3" / "cyclone8_n3" / "ler_report.json").exists()
    assert row["T_round_ms"] == row["T_ms"] / 6          # a Z then an X memory of 3 rounds each
    stim = (work / "surface3" / "cyclone8_n3" / "circuit.stim").read_bytes()
    assert row["stim"]["sha256"] == hashlib.sha256(stim).hexdigest() and row["stim"]["bytes"] == len(stim)
    assert row["ler_budget"]["max_errors"] == 200 and row["ler_budget"]["max_shots"] == 2_000_000


def test_the_manifest_is_the_contract_s(built):
    row, _work, out, m = built
    assert set(m) == {"schema", "id", "title", "created", "source", "model", "seed_base", "cases"}
    assert m["schema"] == "qccd.goal3_campaign.v1" and m["id"] == "goal3-4ms@1"
    assert m["title"] == "Goal 3, final run: every family at 4 m/s"
    assert m["created"] == "2026-12-01" and m["seed_base"] == 20261201
    assert m["source"]["repository"] == "https://github.com/yezhuoyang/QCCD"
    assert m["model"] == {"noise": "qccd-noise@3", "physics": "qccd-physics@3", "speed_m_s": 4.0, "gate_set": "ms"}
    [c] = m["cases"]
    assert set(c) == CASE_KEYS
    assert (c["id"], c["code"], c["family"], c["point"]) == ("surface3/cyclone8_n3", "surface3", "Cyclone", "cyclone8_n3")
    assert c["release"] == "goal3_surface3_mem@1" and c["rounds"] == 3 and c["ions"] == 17
    assert c["T_round_ms"] == row["T_round_ms"] and c["rule_set"] == "cyclone-deck" and c["rules_failed"] == []
    assert c["decoder"]["name"] == "pymatching" and c["decoder"]["config"] == {}
    from importlib import metadata
    assert c["decoder"]["label"] == f"Minimum-weight perfect matching (pymatching {metadata.version('pymatching')})"
    assert (c["rail_um"], c["rail_us"]) == (row["rail_um"], row["rail_us"]) == (464.0, 116.0)
    assert c["target"] == {"errors": 200, "max_shots": 2_000_000, "shard_shots": 100_000, "min_contributors": 2}
    kit = out / c["kit"]["url"]
    data = kit.read_bytes()
    assert c["kit"]["url"] == "kits/surface3/cyclone8_n3.zip"
    assert c["kit"]["sha256"] == hashlib.sha256(data).hexdigest() and c["kit"]["bytes"] == len(data)
    # the circuit's digest is the kit's circuit.stim bytes, which are the prepared circuit's
    stim = zipfile.ZipFile(io.BytesIO(data)).read("circuit.stim")
    assert c["stim_sha256"] == hashlib.sha256(stim).hexdigest() == row["stim"]["sha256"]


def test_the_kit_is_the_reproduce_zip_with_the_campaign_s_identity(built):
    _row, _work, out, m = built
    [c] = m["cases"]
    z = zipfile.ZipFile(out / c["kit"]["url"])
    assert z.namelist() == KIT_FILES
    exp = json.loads(z.read("experiment.json"))
    assert (exp["campaign"], exp["case"], exp["target"]) == ("goal3-4ms@1", "surface3/cyclone8_n3", c["target"])
    assert exp["reproduces"] == "ler" and exp["published"]["ler"] is None
    assert exp["noise"]["id"] == "qccd-noise@3" and exp["decoder"]["name"] == "pymatching"
    assert exp["files"]["circuit.stim"]["sha256"] == "sha256:" + c["stim_sha256"]
    readme = z.read("README.md").decode("utf-8")
    assert "python run.py --seed SEED --shots SHOTS --result result.json" in readme and "goal3-4ms@1" in readme
    assert "pymatching==" in z.read("requirements.txt").decode("utf-8")


def test_a_rebuild_gives_the_same_kit(built, tmp_path):
    import campaign
    row, work, out, m = built
    again = campaign.build_kit(row, [str(work)], str(tmp_path), "goal3-4ms@1")
    again.pop("_seconds")
    assert again == m["cases"][0]
    assert (tmp_path / again["kit"]["url"]).read_bytes() == (out / again["kit"]["url"]).read_bytes()


def test_a_folder_with_another_compile_is_passed_over(built, tmp_path):
    import campaign
    row, work, _out, _m = built
    other = tmp_path / "surface3" / "cyclone8_n3"
    other.mkdir(parents=True)
    for f in (work / "surface3" / "cyclone8_n3").iterdir():
        other.joinpath(f.name).write_bytes(f.read_bytes())
    (other / "circuit.stim").write_bytes(b"# another compile\n")
    assert campaign.work_folder(row, [tmp_path, work]) == work / "surface3" / "cyclone8_n3"
    with pytest.raises(RuntimeError, match="no work folder holds the prepared compile"):
        campaign.build_kit(row, [str(tmp_path)], str(tmp_path / "out"), "goal3-4ms@1")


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
    _row, _work, out, m = built
    folder = tmp_path_factory.mktemp("kit")
    zipfile.ZipFile(out / m["cases"][0]["kit"]["url"]).extractall(folder)
    return folder, m["cases"][0]


def test_run_py_result_is_the_contract_s_and_deterministic(kit):
    folder, case = kit
    seed = 20261201 * 1_000_000 + 7
    got = []
    for name in ("a.json", "b.json"):
        r = _run(folder / "run.py", "--seed", str(seed), "--shots", "3000", "--result", name, "--quiet")
        assert r.returncode == 0, r.stdout + r.stderr
        got.append(json.loads((folder / name).read_text(encoding="utf-8")))
    a, b = got
    assert set(a) == RESULT_KEYS
    assert a["schema"] == "qccd.goal3_result.v1"
    assert (a["campaign"], a["case"], a["seed"], a["shots"]) == ("goal3-4ms@1", "surface3/cyclone8_n3", seed, 3000)
    assert a["stim_sha256"] == case["stim_sha256"]
    assert a["decoder"] == {"name": "pymatching", "config": {}}
    assert set(a["versions"]) == {"python", "stim", "numpy", "pymatching"} and all(a["versions"].values())
    assert 0 <= a["errors"] <= a["shots"] and a["seconds"] >= 0 and a["platform"]
    assert {k: a[k] for k in ("errors", "shots", "stim_sha256", "seed")} == {k: b[k] for k in ("errors", "shots",
                                                                                              "stim_sha256", "seed")}


def test_a_shard_counts_what_estimate_ler_counts(kit, tmp_path):
    """Exactly N shots in the kit's batches, no stop on errors: estimate_ler with no error cap."""
    import stim
    from qccd.qec.decode import estimate_ler
    folder, _case = kit
    spec = json.loads((folder / "experiment.json").read_text(encoding="utf-8"))
    out = tmp_path / "r.json"
    # more shots than one batch, and a number that is not a whole number of batches
    shots = spec["sampling"]["batch"] + 1234
    r = _run(folder / "run.py", "--seed", "11", "--shots", str(shots), "--result", str(out), "--quiet")
    assert r.returncode == 0, r.stdout + r.stderr
    got = json.loads(out.read_text(encoding="utf-8"))
    est = estimate_ler(stim.Circuit((folder / "circuit.stim").read_text(encoding="utf-8")), decoder="pymatching",
                       max_shots=shots, max_errors=shots + 1, batch=spec["sampling"]["batch"], seed=11)
    assert (got["shots"], got["errors"]) == (est.shots, est.errors) == (shots, est.errors)


def test_run_py_without_result_is_the_reproduce_run_and_result_needs_its_shard(kit, tmp_path):
    folder, _case = kit
    r = _run(folder / "run.py", "--shots", "2000", "--quiet", "--json", str(tmp_path / "j.json"))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "No published rate to compare with." in r.stdout
    j = json.loads((tmp_path / "j.json").read_text(encoding="utf-8"))
    assert j["shots"] == 2000 and j["verdict"] == "nothing published" and "schema" not in j
    bad = _run(folder / "run.py", "--shots", "100", "--result", str(tmp_path / "x.json"))
    assert bad.returncode != 0 and "--seed" in bad.stderr and not (tmp_path / "x.json").exists()


def test_a_rail_at_4_m_s_takes_its_own_length():
    """The shuttle price is one segment at the machine's drawn length over the speed: a junction
    lattice's segment (junction to trap) is half the 464 um pitch, 232 um / 4 m/s = 58 us, and a
    ring's a whole pitch, 464 um / 4 m/s = 116 us.  WISE's swap is two of its rails.  A machine
    whose segments differ in length is refused, never priced at one of them."""
    import boards
    import sweep
    from qccd.arch import speed
    exp = boards.experiment("surface3")
    us = lambda doc: doc["primitives"]["shuttle_segment"]["curve"][0]["us"]  # noqa: E731
    grid = sweep.device_doc({"family": "Grid", "name": "grid4x4", "generator": "lattice", "params": {"a": 4, "b": 4},
                             "speed_m_s": 4.0}, exp)
    ring = sweep.device_doc({**POINT, "speed_m_s": 4.0}, exp)
    wise = sweep.device_doc({"family": "WISE", "name": "wise_h3_3x3", "generator": "wise",
                             "params": {"h": 3, "cx": 3, "cy": 3}, "speed_m_s": 4.0}, exp)
    assert (speed.rail_um(grid), us(grid)) == (232.0, 58.0)
    assert (speed.rail_um(ring), us(ring)) == (464.0, 116.0)
    assert us(wise) == 116.0 and wise["primitives"]["wise_swap"]["us_by_kind"]["h"] == 232.0
    # the cost model charges the point once a segment: a grid's trap -> junction -> trap is two
    from qccd.arch import Architecture
    from qccd.cost.models import corrected_model
    arch = Architecture.from_json(grid)
    model = corrected_model(sweep.TABLE)
    seg = next(iter(arch.device.segments.values()))
    assert model.move(arch, seg, *seg.ends).us >= 58.0
    mixed = json.loads(json.dumps(grid))
    mixed["geometry"]["segments"][0]["length"] = 1.0
    with pytest.raises(speed.MixedRails, match="not all one length"):
        speed.rail_um(mixed)
