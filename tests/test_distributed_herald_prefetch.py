import json
from itertools import product
from random import Random
from zipfile import ZipFile

import pytest

from qccd.distributed.admission import HERALD_PREFETCH, certify, verification_session
from qccd.distributed.block_prefetch import witness
from qccd.distributed.herald_prefetch import check_observed_path, policy_input
from qccd.distributed.native_sequence import clock_at_services, selected_rows
from qccd.site.distributed_prefetch import ASSETS, MIN_SERVICE_NS, OBSERVATIONS, SLUG


def test_dispatch_waits_for_hardware_and_rejects_speculative_requests():
    with ZipFile(ASSETS / f"{SLUG}.zip") as archive:
        program = json.loads(archive.read("sequence.json"))
        receipt = json.loads(archive.read("receipt.json"))
    queries = json.loads(OBSERVATIONS.read_bytes())
    packet = policy_input(program, receipt, MIN_SERVICE_NS, 64, "000000", [1_950_000, 3_000_000_000], queries)
    rng = Random(17)
    packet["auditProfiles"] = [
        [rng.randrange(MIN_SERVICE_NS, 300_000_000) for _ in range(2)] for _ in packet["paths"]]
    with verification_session():
        policy = certify(packet, checker=HERALD_PREFETCH)
        first, waiting, second = policy["queries"]
        assert any(command["id"] == "0/pair/1" for command in first["commands"])
        assert waiting["commands"] == []
        assert any(command["id"] == "1/pair/0" for command in second["commands"])
        assert policy["pathsWithEarlyPreparation"] == policy["paths"] == 64
        assert policy["elapsedNs"] == 3_006_127_000
        assert policy["serialNs"] - policy["elapsedNs"] == policy["minimumSavingNs"] == 315_000
        for values, services, online in zip(product("01", repeat=6), packet["auditProfiles"],
                                            policy["audit"], strict=True):
            rows = selected_rows(program, receipt, "".join(values))
            clocks = []
            for (_, _, arm), ns in zip(rows, services, strict=True):
                jobs = {i: ns for i, job in enumerate(arm["circuit"]["jobs"]) if job["prep"]}
                clocks.append(clock_at_services(arm["clock"], jobs)[0])
            assert check_observed_path(clocks, online["starts"]) == (315_000, 1)
            assert online["starts"] == witness(clocks)["starts"]
        # Make a reservation on the second pair depend on the value of its own future herald.
        for arm in packet["banks"][1]:
            if arm["network"]["circuit"]["jobs"][0]["negative"]:
                for clock in (arm["floorClock"], arm["network"]["clock"]):
                    event = next(n for n in clock["nodes"] if n["kind"] == "factory")
                    event["locks"] = [*event["locks"], "future-sign"]
        with pytest.raises(ValueError, match="future readout"):
            certify(packet, checker=HERALD_PREFETCH)


def test_herald_wait_cannot_suspend_an_inflight_native_gate():
    with ZipFile(ASSETS / f"{SLUG}.zip") as archive:
        program = json.loads(archive.read("sequence.json"))
        receipt = json.loads(archive.read("receipt.json"))
    packet = policy_input(program, receipt, 1, 64, "000000", [1, 1])
    with verification_session(), pytest.raises(ValueError, match="crosses another request"):
        certify(packet, checker=HERALD_PREFETCH)


def test_empty_online_program_is_quiescent():
    request = {"source": "OPENQASM 2.0;\nqreg q[1];\n", "order": [], "banks": []}
    query = {"tickNs": 42, "completedServices": [], "observed": []}
    packet = policy_input(request, {"remoteCalls": 0, "signedBranches": 1}, 1, 1, "", [], [query])
    with verification_session():
        policy = certify(packet, checker=HERALD_PREFETCH)
    assert policy["elapsedNs"] == policy["serialNs"] == 0
    assert policy["paths"] == 1
    assert policy["queries"] == [{"tickNs": 42, "commands": []}]


def test_same_bell_circuit_dispatches_on_two_distinct_installations():
    times, sources, module_counts = [], [], []
    with verification_session():
        for name in ("bell-on-reserved-line", "bell-source-windows"):
            with ZipFile(ASSETS / f"{name}.zip") as archive:
                program = json.loads(archive.read("sequence.json"))
                receipt = json.loads(archive.read("receipt.json"))
            circuit = program["banks"][program["order"][0]][0]["circuit"]
            module_counts.append(len(circuit["machine"]["endpoints"]))
            sources.append(program["source"])
            packet = policy_input(program, receipt, MIN_SERVICE_NS, 8, "000", [MIN_SERVICE_NS])
            packet["auditProfiles"] = [[MIN_SERVICE_NS] for _ in packet["paths"]]
            result = certify(packet, checker=HERALD_PREFETCH)
            times.append([path["elapsedNs"] for path in result["audit"]])
    assert sources[0] == sources[1]
    assert module_counts == [3, 2]
    assert [a - b for a, b in zip(*times, strict=True)] == [200_000] * 8
