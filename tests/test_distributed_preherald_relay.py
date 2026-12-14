import json
from copy import deepcopy
from pathlib import Path
from zipfile import ZipFile

import pytest

from qccd.distributed import circuit
from qccd.distributed.admission import PLANNED_RELAY_NATIVE, PLANNED_RELAY_ROUNDS, certify, verification_session
from qccd.distributed.circuit_clock import plan_circuit, relay_demand_input
from qccd.distributed.sequence_synthesis import plan_native_rounds, relay_run_inputs
from qccd.distributed.trace_cover import source_occurrences


ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples" / "distributed"


def inputs():
    return ((EXAMPLES / "independent-before-relay.qasm").read_text(),
            json.loads((EXAMPLES / "relay-and-independent-cnot.machine.json").read_bytes()))


def test_mean_service_reference_matches_circuit_without_drawing_heralds(monkeypatch):
    from qccd.distributed.circuit_replay import check_inputs, simulate_output

    source, machine = inputs()
    monkeypatch.setattr(circuit, "factory_draws", lambda *_: pytest.fail("reference sampled the factory"))
    reference = circuit.calibrate_circuit(source, machine)
    assert check_inputs(reference) == len(reference["machine"]["homes"])
    assert reference["factoryCalibration"] == "mean-service" and "seed" not in reference
    remote = [j["prep"]["attempts"] for j in reference["jobs"] if j["prep"]]
    assert len(remote) == 5
    assert all(len(rows) == 1 and abs(rows[0]["durationNs"] - circuit.MEAN_PAIR_NS) <= circuit.CYCLE_NS + 1
               for rows in remote)
    assert simulate_output(reference)[0] == pytest.approx(1)


def test_herald_independent_placement_and_rounds(tmp_path, monkeypatch):
    source, fixed = inputs()
    free = {k: v for k, v in fixed.items() if k != "homes"}
    free["relayPlacementObjective"] = "bell-pairs"

    def unexpected_draw(*args):
        pytest.fail("planning consumed a factory outcome")

    monkeypatch.setattr(circuit, "factory_draws", unexpected_draw)
    with verification_session():
        archive = tmp_path / "free.zip"
        a = plan_native_rounds(source, free, seed=0, proof_out=archive)
        b = plan_native_rounds(source, free, seed=981)
        assert a == b
        proof = a["preHeraldRelay"]
        assert proof["plannedPairs"] == proof["lowerBound"] == proof["allHomes"]["lowerBound"] == 2
        assert proof["allHomes"]["attained"] and proof["theorem"].endswith(".accepted_stream")
        with ZipFile(archive) as z:
            packet = json.loads(z.read("witness.json"))
            assert json.loads(z.read("relay-plan.json")) == packet["relayDemand"]["plan"]
            assert json.loads(z.read("input-machine.json")) == free == packet["inputMachine"]
        with pytest.raises(ValueError, match="differs from the submitted machine"):
            certify(dict(packet, inputMachine=dict(free, singleNs=17)), checker=PLANNED_RELAY_ROUNDS)
        assert "jobs" not in packet["relayDemand"]["plan"]
        bad = deepcopy(packet)
        bad["relayDemand"]["plan"]["machine"]["remoteCxNs"] += 1
        with pytest.raises(ValueError, match="different planned route or machine"):
            certify(bad, checker=PLANNED_RELAY_ROUNDS)
        plan = plan_circuit(source, fixed)
        result = plan_native_rounds(source, fixed, relay_run=plan)["preHeraldRelay"]
        assert result["plannedPairs"] == result["lowerBound"] == 5 and result["attained"]
        assert result["allHomes"]["lowerBound"] == 2 and not result["allHomes"]["attained"]
        with pytest.raises(ValueError, match="pre-herald optimizer"):
            relay_run_inputs(source, fixed, dict(plan, jobs=[]))
        with pytest.raises(ValueError, match="pre-herald optimizer"):
            relay_run_inputs(source, fixed, dict(plan, candidates=[]))


def test_planned_native_demand_checks_nonfirst_arms_and_gate_addresses():
    source, machine = inputs()
    machine = dict(machine, reservedWorkPorts=[[0] for _ in machine["slots"]])
    plan = plan_circuit(source, machine, relay_policy="reserved-ports")
    with ZipFile(ROOT / "qccd/site/compiled/distributed/relay-batch-order.zip") as z:
        program = json.loads(z.read("sequence.json"))
    banks = [[{k: arm[k] for k in ("circuit", "clock")} for arm in (rows[0], rows[-1])]
             for rows in program["banks"]]
    ids = source_occurrences(plan["sourceGates"], circuit.source_gates(program["issuedSource"])[1])
    packet = dict(relay_demand_input(plan), banks=banks, order=program["order"], relayJobOrder=ids)
    with verification_session():
        result = certify(packet, checker=PLANNED_RELAY_NATIVE)
        assert result["nativeTheorem"].endswith(".issue_plan")
        assert result["plannedPairs"] == result["scheduledPairs"] == 5
        assert result["reservedRelayPorts"]["scheduledPairs"] == 5
        with pytest.raises(ValueError, match="incomplete planned relay addresses"):
            certify(dict(packet, relayJobOrder=[0] * len(ids)), checker=PLANNED_RELAY_NATIVE)
        bad = deepcopy(packet)
        prep = next(j["prep"] for j in bad["banks"][0][-1]["circuit"]["jobs"] if j["prep"])
        prep["slots"][0] = 999
        with pytest.raises(ValueError, match="unreserved planned relay port"):
            certify(bad, checker=PLANNED_RELAY_NATIVE)
