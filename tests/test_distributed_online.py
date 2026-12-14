import json
from zipfile import ZipFile

import pytest

from qccd.cert.toolchain import available
from qccd.distributed.admission import ADAPTIVE, TIMEOUT, certify
from qccd.distributed.online import (
    Exhausted,
    FactoryStop,
    ONLINE,
    controller,
    execute,
    execution_inputs,
    read_study,
    sample_online,
    scenarios,
    synthesize,
    target_bank,
)
from qccd.site.distributed import CIRCUITS, example


def test_multiple_residents_preserve_gate_operands_and_factory_bits():
    from qccd.distributed.continuous import projections, register_layout

    r = example("resident-ghz")
    modules = projections(r)
    assert modules[0]["residents"] == [0, 2] and modules[0]["ions"] == {0: 2}
    assert "cx q[0],q[1];" in modules[0]["source"] and "cx q[1],q[2];" in modules[0]["source"]
    assert "measure q[2] -> c[0];" in modules[0]["source"]
    _, wires = register_layout(r, modules, references=False)
    assert wires[0]["q1"] == 2 and wires[0]["q2"] >= 3
    _, paths, proofs = read_study(CIRCUITS / "resident-ghz.zip", r)
    assert len(paths) == proofs["adaptive"]["paths"] == proofs["factoryOrder"]["guardedPaths"] == 8
    assert all(p["processFidelity"] == pytest.approx(1) for p in paths)


@pytest.mark.skipif(not available(), reason="requires the QCCDCert artifact")
@pytest.mark.parametrize("defect", ["other resident", "data capacity", "work slots"])
def test_lean_checks_resident_addresses_and_capacity(defect):
    from qccd.distributed.admission import RAW_EXECUTION

    with ZipFile(CIRCUITS / "resident-ghz.zip") as archive:
        witness = json.loads(archive.read("adaptive-input.json"))
    case = witness["cases"][0]
    ends = [{"module": m, "execution": witness["programs"][ref]} for m, ref in case["bindings"]]
    if defect == "other resident":
        raw = next(e["execution"] for e in ends if e["module"] == 0)
        rotation = next(op["pulse"]["operation"]["pulse"]["r"] for op in raw["instructions"]
                        if op.get("pulse", {}).get("operation", {}).get("pulse", {}).get("r", {}).get("ion") == 1)
        rotation["ion"] = 0
        error = "raw target and observations disagree with packets"
    else:
        machine = case["branch"]["clock"]["circuit"]["machine"]
        if defect == "data capacity":
            machine["capacity"][0] = 1
        else:
            machine["slots"][1] = 0
        error = "resident or work register exceeds the configured module capacity"
    with pytest.raises(ValueError, match=error):
        certify({"executions": ends, "branches": [case["branch"]]}, checker=RAW_EXECUTION)


def read(name):
    with ZipFile(CIRCUITS / "ghz-online.zip") as archive:
        return json.loads(archive.read(name + ".json"))


@pytest.mark.skipif(not available(), reason="requires the QCCDCert artifact")
def test_online_reliability_includes_early_exhaustion_and_both_successors():
    from qccd.distributed.admission import ONLINE_RELIABILITY, verification_session
    from qccd.distributed.reliability import request_profiles

    source = read("run")
    links, _ = request_profiles(source, 1, None)
    keys = ["pair/1", "pair/2"]
    commands = [dict(key=k, kind="factory", parents=[], locks=[k]) for k in keys]
    stages = [dict(issue=[0, 1], watch=0, zero=1, one=2),
              dict(issue=[], watch=None), dict(issue=[], watch=None)]
    probes = [dict(durations=list(zip(keys, ns)), failed=failed, bits=[])
              for ns, failed in [((15, 3), keys[1:]), ((3, 15), keys[1:]), ((5, 5), keys),
                                 ((5, 5), []), ((3, 15), keys[:1])]]
    witness = dict(run=source, policy=dict(commands=commands, stages=stages),
                   attemptLimit=1, links=links, probes=probes)
    with verification_session():
        cert = certify(witness, checker=ONLINE_RELIABILITY)
        assert cert["cutNs"] == [3, 15, 5, None, 3]
        assert cert["completion"] == [str(160801**2), str(500000**2)]
        stages[0]["issue"] = [0]
        stages[1]["issue"] = [1]
        with pytest.raises(ValueError, match="successors request different factories"):
            certify(witness, checker=ONLINE_RELIABILITY)


def test_all_feedback_branches_use_fixed_physical_calibrations():
    bank = read("bank")
    for m in bank["bindings"][0]:
        targets = [bank["pool"][ref] for ref in {b[m] for b in bank["bindings"]}]
        device = targets[0]["controllerDesign"]["device"]
        for target in targets:
            assert target["controllerDesign"]["device"] == device
            original = target["design"]["device"]["base"]["calibrations"]
            for before, after in zip(target["execution"]["instructions"], target["controllerExecution"]["instructions"],
                                     strict=True):
                if "pulse" in before:
                    assert before["pulse"]["operation"] == after["pulse"]["operation"]
                    linked = device["base"]["calibrations"][after["pulse"]["calibration"]]
                    assert original[before["pulse"]["calibration"]] == linked


def test_wide_controller_simulates_and_certifies_every_outcome():
    _, paths, proofs = read_study(CIRCUITS / "wide-online.zip")
    assert len(paths) == proofs["adaptive"]["paths"] == 8
    assert proofs["adaptive"]["devices"] == 16
    assert proofs["factoryOrder"]["guardedPaths"] == 8 and proofs["factoryOrder"]["guardedRawAccesses"] > 0
    assert all(p["referenceStabilizers"] == 32 and p["cleanReturns"] == 2 for p in paths)
    assert "exact" not in proofs
    assert proofs["adaptive"]["completionTheorem"] == "QCCD.Distributed.AdaptiveExecution.terminates_for_all"


def test_in_memory_module_order_reproduces_the_archived_adaptive_witness():
    with ZipFile(CIRCUITS / "wide-online.zip") as archive:
        bank = json.loads(archive.read("bank.json"))
        run = json.loads(archive.read("run.json"))
        expected = json.loads(archive.read("adaptive-input.json"))
        flight = json.loads(archive.read("flight-ns.json"))
    bank["bindings"] = [dict(reversed(row.items())) for row in bank["bindings"]]
    assert execution_inputs(run, bank, 8, flight)[2]["adaptive"] == expected


def test_empty_circuit_has_a_single_adaptive_terminal_path(tmp_path):
    from qccd.distributed.circuit import compile_circuit

    run = compile_circuit('OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[3];\n', example("ghz")["machine"])
    bank = target_bank(run, tmp_path, 1)
    _, _, inputs = execution_inputs(run, bank, 1, 1000)
    witness = inputs["adaptive"]
    assert witness["source"] == [] and witness["commands"] == [] and len(witness["cases"]) == 1
    assert witness["cases"][0]["run"] == {"events": [], "replies": []}


@pytest.mark.skipif(not available(), reason="requires the QCCDCert artifact")
def test_adaptive_checker_rejects_an_issued_pulse_on_another_calibration():
    with ZipFile(CIRCUITS / "remote-cx-block.zip") as archive:
        witness = json.loads(archive.read("adaptive-input.json"))
    pulse = next(c["hardware"]["pulse"] for c in witness["commands"] if "pulse" in c.get("hardware", {}))
    pulse["calibration"] += 1
    with pytest.raises(ValueError, match="posted hardware operation differs"):
        certify(witness, checker=ADAPTIVE)


def test_controller_waits_for_the_tag_and_actual_delivery():
    policy = read("policy")
    driver = controller(policy)
    _, tag = next(driver)
    with pytest.raises(ValueError, match="delivered Boolean"):
        driver.send(("wrong-tag", False))
    bits = read("branches")[0]["bits"]

    def check_delay(delta):
        observed = {}

        def receive(key, t):
            observed[key] = t
            return bits[key]

        issued, events, _ = execute(policy, lambda key: delta + 1, receive)
        for (_, guards), event in zip(issued, events, strict=True):
            assert all(observed[key] <= event["start"] for key in guards)
        assert observed[tag] >= delta

    check_delay(0)
    check_delay(4_000_000)


def test_controller_is_independent_of_factory_history():
    bank = read("bank")
    from qccd.distributed.online import public_graph
    policy = read("policy")
    cases = list(scenarios(example("ghz", 17), 64))
    graphs = [public_graph(run, {m: bank["pool"][k] for m, k in refs.items()}, 1000)[0]
              for (run, _), refs in zip(cases, bank["bindings"], strict=True)]
    assert synthesize(graphs, [bits for _, bits in cases]) == policy
    trial = sample_online(policy, 1)
    assert trial["attempts"] == {"pair/1": 6, "pair/2": 1}
    assert trial["factoryIntervals"]["pair/2"]["acceptedNs"] < trial["gateReadyNs"]["done/1"]
    assert (trial["dataReadyNs"], trial["allReturnedNs"]) == (9541301, 9885301)
    assert sample_online(policy, 1, attempt_limit=1)["status"] == "timeout"
    assert len({r["dataReadyNs"] for r in read("branches")}) > 1


def test_detects_a_branch_that_needs_an_unavailable_result():
    def command(angle):
        return {"key": "pulse", "kind": "gate", "locks": ["laser"], "parents": [], "ns": 5,
                "instruction": {"angle": angle}}
    graphs = [{"pulse": command(angle)} for angle in (-1, 1)]
    with pytest.raises(ValueError, match="before a distinguishing observation"):
        synthesize(graphs, [{"m1/0": b} for b in (False, True)])
    with pytest.raises(ValueError, match="64 outcome assignments"):
        list(scenarios(example("ghz"), 63))


def test_physical_failure_preempts_feedback_and_collects_simultaneous_failures():
    commands = [{"key": key, "kind": "factory", "locks": [], "parents": []}
                for key in ("later", "first", "alsoFirst", "observer")]
    policy = {"commands": commands, "stages": [{"issue": list(range(4)), "watch": 3}]}
    delays = {"later": Exhausted(30), "first": Exhausted(20), "alsoFirst": Exhausted(20), "observer": 20}
    with pytest.raises(FactoryStop) as stopped:
        execute(policy, delays.__getitem__, lambda *_: pytest.fail("reply delivered at stop"))
    assert stopped.value.time == 20 and stopped.value.failed == ["first", "alsoFirst"]
    assert len(stopped.value.rows) == 4 and stopped.value.observations == []


def test_other_factory_keeps_only_readouts_completed_by_the_stop():
    commands = [{"key": f"pair/{i}", "kind": "factory", "locks": [], "parents": []} for i in (1, 2)]
    policy = {"commands": commands, "stages": [{"issue": [0, 1], "watch": None}]}
    report = sample_online(policy, 2, attempt_limit=1)
    assert report["failedFactories"] == ["pair/2"]
    assert report["stoppedNs"] == 856301 and report["events"][0]["state"] == "inFlight"
    assert report["factoryReadouts"]["pair/1"] == []
    assert report["replies"] == []


def test_timeout_preserves_independent_work_and_hides_pending_readouts():
    from collections import Counter

    p = read("policy")
    report = sample_online(p, 2, attempt_limit=1)
    assert report["stoppedNs"] == 2249889 and report["failedFactories"] == ["pair/2"]
    assert report["gateReadyNs"] == {"done/0": 315000}
    assert report["replies"] == [{"key": "pair/1", "bit": True}, {"key": "m1/1", "bit": False}]
    states = Counter(e["state"] for e in report["events"])
    assert states == {"completed": 34, "inFlight": 1, "queued": 28, "failed": 1}
    assert all("finishNs" not in e for e in report["events"] if e["state"] in ("inFlight", "queued"))
    assert all("startNs" not in e for e in report["events"] if e["state"] == "queued")
    early = sample_online(p, 1, attempt_limit=1)
    assert early["factoryReadouts"].keys() == {"pair/1"} and early["replies"] == []


@pytest.mark.skipif(not available(), reason="requires the QCCDCert artifact")
def test_timeout_checker_rejects_converting_a_failed_readout_into_an_accepted_pair():
    with ZipFile(CIRCUITS / "remote-cx-block.zip") as archive:
        adaptive = json.loads(archive.read("adaptive-input.json"))
        policy = json.loads(archive.read("policy.json"))
    stopped = next(r for seed in range(32) if (r := sample_online(policy, seed, attempt_limit=1))["status"] == "timeout")
    stopped["factoryReadouts"][stopped["factory"]][-1]["targets"] = [1, 1]
    with pytest.raises(ValueError, match="wrong failed factory"):
        certify({"adaptive": adaptive, "stop": stopped}, checker=TIMEOUT)


@pytest.mark.skipif(not available(), reason="requires the QCCDCert artifact")
def test_retiming_proof_rejects_an_unguarded_native_transport():
    with ZipFile(CIRCUITS / "remote-cx-block.zip") as archive:
        adaptive = json.loads(archive.read("adaptive-input.json"))
    move = next(cmd for cmd in adaptive["commands"] if "transport" in cmd.get("hardware", {})
                and any(p.startswith("pair/") for p in cmd["parents"]))
    move["parents"] = [p for p in move["parents"] if not p.startswith("pair/")]
    with pytest.raises(ValueError, match="raw work-ion command can issue without its owner"):
        certify({"adaptive": adaptive}, checker=TIMEOUT)


@pytest.mark.skipif(not available(), reason="requires the QCCDCert artifact")
@pytest.mark.parametrize("defect", ["early pulse", "missing branch"])
def test_lean_rejects_premature_action_and_incomplete_coverage(defect):
    payload = read("controller-input")
    if defect == "early pulse":
        stages = payload["stages"]
        path = payload["runs"][0]
        idx, offset = 0, 0
        for reply in path["replies"]:
            stage = stages[idx]
            offset += len(stage["issue"])
            idx = stage["one" if reply["bit"] else "zero"]
            if stages[idx]["issue"]:
                path["events"][offset]["start"] = 0
                break
        message = "early or wrong command"
    else:
        payload["runs"].pop()
        message = "missing or duplicate outcome path"
    with pytest.raises(ValueError, match=message):
        certify(payload, checker=ONLINE)
