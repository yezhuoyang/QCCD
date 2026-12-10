import json
from zipfile import ZipFile

import pytest

from qccd.distributed.circuit import compile_circuit
from qccd.site.distributed_accumulator import SOURCE, WIDTHS, check_parity, machine_for
from qccd.site.distributed_h_tree import ASSETS


def test_both_factories_replay_the_same_parity_circuit_on_six_floorplans():
    source = SOURCE.read_text(encoding="utf-8")
    histories = []
    for width in WIDTHS:
        machine = machine_for(width)
        with ZipFile(ASSETS / f"parity-accumulator-{width}.zip") as archive:
            assert archive.read("input.qasm").decode() == source
            assert json.loads(archive.read("machine.json")) == machine
            run = json.loads(archive.read("source-run.json"))
            assert len(json.loads(archive.read("native-programs.json"))["targets"]) == 6
        assert run == compile_circuit(source, machine, seed=2)
        assert check_parity(run) == 32768
        assert machine["slots"] == [5, 1, 1, 1, 1, 1]
        assert [len(set(row)) for row in machine["factoryLanes"]] == [width, 1, 1, 1, 1, 1]
        shapes = [e["architecture"] for e in machine["endpoints"]]
        assert len({s if isinstance(s, str) else s["name"] for s in shapes}) == 6
        jobs = [j for j in run["jobs"] if j["prep"]]
        histories.append([(j["gate"], j["prep"]["attempts"], j["m1"], j["m2"]) for j in jobs])
    assert len(histories[0]) == 5 and histories[0] == histories[1]


@pytest.mark.parametrize("width", [1, 3, 4])
def test_intermediate_widths_change_real_factory_reservations(width):
    run = compile_circuit(SOURCE.read_text(encoding="utf-8"), machine_for(width), seed=2)
    preparations = [j["prep"] for j in run["jobs"] if j["prep"]]
    assert max(sum(p["beginNs"] <= t < p["readyNs"] for p in preparations)
               for t in (p["beginNs"] for p in preparations)) == width
    assert check_parity(run) == 32768
