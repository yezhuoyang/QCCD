import json
from zipfile import ZipFile

import pytest

from qccd.distributed import circuit_replay
from qccd.site.distributed_wheel import ASSETS, DESIGNS, SOURCE, check_wheel_state, machine_for


def test_wheel_replays_same_state_on_five_geometries_and_different_factories():
    histories = []
    for slug in DESIGNS:
        machine = machine_for(slug)
        names = [e["architecture"] for e in machine["endpoints"]]
        assert len({a if isinstance(a, str) else a["name"] for a in names}) == 5
        with ZipFile(ASSETS / f"{slug}.zip") as archive:
            assert json.loads(archive.read("machine.json")) == machine
            run = json.loads(archive.read("source-run.json"))
            native = json.loads(archive.read("native-programs.json"))
            assert archive.read("input.qasm").decode() == SOURCE.read_text(encoding="utf-8")
        widths = [len(set(r)) for r in machine["factoryLanes"]]
        assert widths == ([4, 3, 2, 1, 2] if slug == "wheel-mixed" else [1] * 5)
        assert len(native["targets"]) == 5
        check_wheel_state(run)
        histories.append([(j["gate"], j["prep"]["attempts"], j["m1"], j["m2"]) for j in run["jobs"] if j["prep"]])
    assert len(histories[0]) == 8 and histories[0] == histories[1]


def test_symbolic_bell_signs_detect_an_omitted_correction(monkeypatch):
    with ZipFile(ASSETS / "wheel-mixed.zip") as archive:
        run = json.loads(archive.read("source-run.json"))
    for job in run["jobs"]:
        if job["prep"]:
            job["negative"] = False
            job["prep"]["attempts"][-1]["signs"] = [1, 1]
    assert circuit_replay.check_clifford(run, all_bell_signs=True) == dict(
        choiStabilizers=10, independentReadouts=16, independentBellSigns=8, signedBranches=8**8)
    protocol = circuit_replay.remote_cnot
    monkeypatch.setattr(circuit_replay, "remote_cnot",
                        lambda a, b: [op for op in protocol(a, b) if op[-1] != "negative"])
    assert circuit_replay.check_clifford(run)["independentReadouts"] == 16
    with pytest.raises(ValueError, match="source inversion failed"):
        circuit_replay.check_clifford(run, all_bell_signs=True)
