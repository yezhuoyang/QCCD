from copy import deepcopy
from itertools import product
import json
from pathlib import Path

import pytest

from qccd.distributed import circuit_clock
from qccd.distributed.admission import PORT_DISPATCH, certify, verification_session
from qccd.distributed.circuit import MEAN_PAIR_NS, compile_circuit, describe, schedule, source_gates, validate_machine
from qccd.distributed.circuit_replay import simulate_output


EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "distributed"
SOURCE = (EXAMPLES / "returning-fanout.qasm").read_text()


def design():
    return json.loads((EXAMPLES / "figure-eight.machine.json").read_bytes())


def slots(run):
    return [j["prep"]["slots"][0] for j in run["jobs"] if j["prep"]]


def test_port_search_matches_all_assignments_before_heralds():
    machine = design()
    base = compile_circuit(SOURCE, machine, seed=2)
    config = dict(machine, factorySearchLimit=128)
    result = compile_circuit(SOURCE, config, seed=2)
    assert slots(base) == [0, 1, 2, 0] and slots(result) == [1, 0, 2, 1]
    assert slots(compile_circuit(SOURCE, config, seed=17)) == slots(result)
    gates = source_gates(SOURCE)[1]
    ops, _ = describe(machine, gates, validate_machine(machine, 4))
    d = {i: MEAN_PAIR_NS for i in range(1, 5)}
    costs = [schedule(machine, ops, range(5), True, d, {j: (p, 0) for j, p in zip(d, ports, strict=True)})[0]
             for ports in product(range(3), repeat=4)]
    assert result["comparison"][-1]["predictedNs"] == min(costs) < base["comparison"][-1]["predictedNs"]
    assert simulate_output(result)[0] == pytest.approx(1)
    limited = compile_circuit(SOURCE, dict(machine, factorySearchLimit=1), seed=2)
    assert slots(limited) == slots(base) and limited["comparison"] == base["comparison"]
    for limit in (0, -1, True, 1.5):
        with pytest.raises(ValueError, match="factorySearchLimit"):
            compile_circuit(SOURCE, dict(machine, factorySearchLimit=limit))


@verification_session()
def test_lean_prices_every_port_combination_and_rejects_suboptimal_assignment(monkeypatch):
    captured = {}
    def record(witness, **kwargs):
        captured.update(witness)
        return certify(witness, **kwargs)
    monkeypatch.setattr(circuit_clock, "certify", record)
    machine = dict(design(), factorySearchLimit=128)
    proof = circuit_clock.certify_dispatch(circuit_clock.plan_circuit(SOURCE, machine))["portSearch"]
    assert (proof["complete"], proof["assignments"], proof["referenceNs"], proof["selectedNs"]) == (
        True, 81, 10_784_862, 9_468_954)
    other = deepcopy(captured)
    for c, row in zip(other["candidates"][-1]["choices"], other["portDomains"], strict=True):
        c["slots"] = row["reference"]
    with pytest.raises(ValueError, match="another port assignment"):
        certify(other, checker=PORT_DISPATCH)
    smaller = deepcopy(captured)
    smaller["machine"]["factorySearchLimit"] = 3
    with pytest.raises(ValueError, match="domains exceed"):
        certify(smaller, checker=PORT_DISPATCH)
    counterfeit = deepcopy(captured)
    counterfeit["portDomains"][1]["ports"][0][0] = 23
    with pytest.raises(ValueError, match="invalid port search domain"):
        certify(counterfeit, checker=PORT_DISPATCH)
    bounded = circuit_clock.certify_dispatch(circuit_clock.plan_circuit(SOURCE, dict(machine, factorySearchLimit=16)))
    result = bounded["portSearch"]
    assert result["complete"] is False and result["assignments"] == 16 and result["selectedNs"] <= result["referenceNs"]


@verification_session()
def test_port_search_reservations_and_empty_local_registers():
    machine = dict(design(), reservedWorkPorts=[[2], [0], [0], [0]], factorySearchLimit=128)
    r = compile_circuit(SOURCE, machine, seed=8)
    assert slots(r) == [2]*4
    check = circuit_clock.certify_dispatch(r)["portSearch"]
    assert check["assignments"] == 1 and check["complete"]
    local = dict(capacity=[1], homes=[0], slots=[0], links=[], singleNs=8, localCxNs=20,
                 remoteCxNs=90, factorySearchLimit=2)
    proof = circuit_clock.certify_dispatch(circuit_clock.plan_circuit("qreg q[1]; h q[0];", local))
    assert proof["portSearch"]["selectedNs"] == 8 and proof["portSearch"]["assignments"] == 1
