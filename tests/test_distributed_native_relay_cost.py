from copy import deepcopy
import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from qccd.distributed.admission import NATIVE_RELAY_COST, certify, verification_session
from qccd.distributed.bridge import optical_levels
from qccd.distributed.circuit import compile_circuit, source_gates
from qccd.distributed.native_sequence import native_relay_cost
from qccd.distributed.sequence_synthesis import relay_run_inputs


ROOT = Path(__file__).resolve().parents[1]
CASE = "relay-and-independent-cnot"


@verification_session()
def test_reordered_relay_requests_recover_the_original_job_addresses():
    from qccd.distributed.admission import ORDERED_RELAY_COST
    from qccd.distributed.trace_cover import propose, source_occurrences

    inputs = ROOT / "examples/distributed"
    source = (inputs / "independent-before-relay.qasm").read_text(encoding="utf-8")
    machine = json.loads((inputs / f"{CASE}.machine.json").read_bytes())
    run = compile_circuit(source, machine, seed=2)
    with ZipFile(ROOT / f"qccd/site/compiled/distributed/{CASE}.zip") as z:
        library = json.loads(z.read("sequence.json"))["banks"]
    proposal = propose(run["source"], library, 5_000_000, compact=True)
    banks = [[{k: arm[k] for k in ("clock", "circuit")} for arm in (library[i][0], library[i][-1])]
             for i in proposal["order"]]
    indices = source_occurrences([j["gate"] for j in run["jobs"]], source_gates(proposal["issuedSource"])[1])
    assert indices == [1, 2, 3, 4, 0]
    packet = dict(source=source, run=run, banks=banks, order=list(range(len(banks))), relayJobOrder=indices,
                  levels=optical_levels(run["machine"], source_gates(source)[1], all_homes=True))
    receipt = certify(packet, checker=ORDERED_RELAY_COST)
    assert receipt["nativeTheorem"] == "QCCD.Distributed.OrderedRelayCost.original_requests"
    assert receipt["originalRequestJobs"] == list(range(5))
    for wrong in ([1, 2, 3, 4, 1], [0, 2, 3, 4, 1]):
        with pytest.raises(ValueError, match="addresses"):
            certify(dict(packet, relayJobOrder=wrong), checker=ORDERED_RELAY_COST)


@pytest.fixture
def circuit():
    inputs = ROOT / "examples/distributed"
    source = (inputs / f"{CASE}.qasm").read_text(encoding="utf-8")
    machine = json.loads((inputs / f"{CASE}.machine.json").read_bytes())
    return source, machine, compile_circuit(source, machine, seed=2)


def test_native_relay_run_keeps_original_machine_and_appended_residents(circuit):
    source, machine, run = circuit
    declared, route = relay_run_inputs(source, machine, run)
    assert declared["homes"] == [0,2,3,4] and run["machine"]["homes"] == [0,2,3,4,1]
    assert route["source"] == run["source"] and route["routing"]["source"] == source
    with pytest.raises(ValueError, match="different original"):
        relay_run_inputs(source + "\nx q[0];", machine, run)
    with pytest.raises(ValueError, match="hardware or initial homes"):
        relay_run_inputs(source, dict(machine, singleNs=machine["singleNs"]+1), run)


@verification_session()
def test_signed_factory_clocks_bind_each_global_relay_job(circuit):
    source, _, run = circuit
    with ZipFile(ROOT / f"qccd/site/compiled/distributed/{CASE}.zip") as z:
        request = json.loads(z.read("sequence.json"))
    # Exercise two signed arms from each selected block. Full archive replay separately
    # verifies complete sign/readout tables and the quantum channel.
    banks = [[{k: arm[k] for k in ("clock","circuit")} for arm in (rows[0],rows[-1])]
             for rows in (request["banks"][i] for i in request["order"])]
    packet = dict(run=run, levels=optical_levels(run["machine"],source_gates(source)[1],all_homes=True),
                  source=source, banks=banks, order=list(range(len(banks))))
    proof = certify(packet, checker=NATIVE_RELAY_COST)
    assert proof["nativeRequestJobs"] == [i for i,j in enumerate(run["jobs"]) if j["prep"]]
    assert proof["scheduledPairs"] == 5 and proof["allHomes"]["lowerBound"] == 2
    assert proof["checkedNativeArms"] == 6
    # Same total number of preparations, but a non-first signed arm targets a local gate.
    forged = deepcopy(banks)
    node = next(n for n in forged[0][-1]["clock"]["nodes"] if n["kind"] == "factory")
    node["job"] = 0
    with pytest.raises(ValueError, match="misaddressed Bell requests"):
        certify(dict(packet, banks=forged), checker=NATIVE_RELAY_COST)
    with pytest.raises(ValueError, match="differ from the installed"):
        native_relay_cost(dict(request,banks=banks), forged, run, 5)
    with pytest.raises(ValueError, match="block cover"):
        certify(dict(packet,order=[0,2,1]),checker=NATIVE_RELAY_COST)
    changed = deepcopy(banks)
    changed[-1][-1]["circuit"]["machine"]["homes"][-1] = 3
    with pytest.raises(ValueError, match="relay homes or hardware"):
        certify(dict(packet,banks=changed),checker=NATIVE_RELAY_COST)
