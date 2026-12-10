import itertools
import json
from copy import deepcopy
from fractions import Fraction
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from qccd.distributed.circuit import compile_circuit
from qccd.distributed.circuit_replay import check_inputs
from qccd.cert.frames import Device
from qccd.cert.toolchain import available, find
from qccd.distributed.admission import NETWORK_RETIMING, PRE_PROTOCOL_TIMING_HASH, SHARED_CLOCK, certify, receipt_matches, verification_session
from qccd.distributed.continuous import feedback_runs, feedback_schedule, price_order
from qccd.distributed.factory import branches
from qccd.distributed.herald_budget import allocations
from qccd.distributed.heralds import factory_trials, history_runs, read_bank, timing_ranges
from qccd.site.distributed import CIRCUITS, chain_grid_run


@pytest.mark.parametrize("goods", [(1, 1), (0, 1), (1, 0), (0.75, 2/3), (0.2, 0.7)])
def test_calibrated_raw_projection_matches_distillation_for_every_sign(goods):
    for signs in itertools.product((-1, 1), repeat=2):
        outcomes, survivor = branches(signs, (0.3, 0.3), goods)
        expected = goods[0]*goods[1]/2
        assert sum(p for _,p in outcomes) == pytest.approx(1)
        assert dict(outcomes)[1, 1] == pytest.approx(expected)
        assert (survivor is None) == (expected == 0)


def test_attempt_budget_matches_brute_force_including_repeated_links_and_zero_demand():
    run = {"machine": {"homes": [1,0,2]}, "jobs": [
        {"prep": {}, "gate": {"wires": wires}} for wires in ([0,1],[1,0],[1,2])]}
    links = [{"a": 0, "b": 1, "goodFractions": [[3,4],[2,3]], "attempts": 3},
             {"a": 0, "b": 2, "goodFractions": [[2,3],[1,2]], "attempts": 4}]
    for budget in range(14):
        requests, selected, table = allocations(run, links, budget, 4)
        assert requests == [[0,[0,1]], [1,[0,1]], [2,[0,2]]]
        caps = [link["attempts"] for link in selected]
        def probability(x, y):
            return (1-Fraction(3,4)**x)**2 * (1-Fraction(5,6)**y)
        expected = max(probability(x,y) for x in range(4) for y in range(5) if 2*x+y <= budget)
        assert 2*caps[0]+caps[1] <= budget
        assert probability(*caps) == expected == Fraction(*table["rows"][0][-1])
    empty = {"machine": {"homes": []}, "jobs": []}
    requests, selected, table = allocations(empty, [], 99, 0)
    assert (requests,selected,table["rows"]) == ([],[],[[[1,1]]])


def test_conditioned_histories_cover_counts_and_signs_on_two_calls():
    base = compile_circuit("qreg q[3]; h q[0]; cx q[0],q[1]; cx q[1],q[2];",
                           {"homes": [0,1,2], "slots": [1]*3, "capacity": [1]*3, "singleNs": 10,
                            "localCxNs": 100, "remoteCxNs": 1000,
                            "links": [dict(a=0,b=1,channel=0),dict(a=1,b=2,channel=0)]})
    alphabet = list(itertools.product((1,2), (False,True)))
    histories = list(history_runs(base, 2, 12, 256))
    assert [key for key,_ in histories] == list(itertools.product(alphabet, repeat=2))
    for key, run in histories:
        assert check_inputs(run) == 3
        assert [(len(j["prep"]["attempts"]), j["negative"]) for j in run["jobs"] if j["prep"]] == list(key)
    with pytest.raises(ValueError, match="256 native schedules"):
        list(history_runs(base, 2, 12, 255))


def test_empty_factory_demand_and_empirical_timeouts():
    base = compile_circuit("qreg q[1]; h q[0];",
                           {"homes": [0],"slots": [0],"capacity": [1],"links": [],
                            "singleNs": 10,"localCxNs": 100,"remoteCxNs": 1000})
    assert list(history_runs(base, 7, 1, 1))[0][0] == ()
    assert factory_trials(0, 7, 20, 1)["completed"] == 20
    success = 1-(1-Fraction(160801,500000))**2
    samples = factory_trials(2, 2, 20_000, 2027)
    assert samples["completed"]/20_000 == pytest.approx(float(success**2), abs=.01)
    assert samples["completed"]+samples["timedOut"] == 20_000


def test_device_schedule_prices_the_same_native_program_at_its_declared_calibration():
    with ZipFile(CIRCUITS / "chain-grid-heralds.zip") as archive:
        bank = json.loads(archive.read("bank.json"))
    _, run = next(iter(history_runs(bank["sourceRun"], bank["attemptLimit"], bank["seed"], len(bank["branches"]))))
    _, branch = next(iter(feedback_runs(run)))
    targets = {m: bank["modulePrograms"][key] for m, key in bank["branches"][0].items()}
    _, _, studio, _, _ = feedback_schedule(branch, targets, bank["flightNs"])
    _, _, graph, starts, witness = feedback_schedule(branch, targets, bank["flightNs"], clock_model="device")
    prices = {e["key"]: e["ns"] for e in graph["nodes"]}
    assert witness["clock"]["starts"] == starts
    first_grid_move = "local/1/1"
    assert next(e["ns"] for e in studio["nodes"] if e["key"] == first_grid_move) == 10_000
    assert prices[first_grid_move] == 170_000
    for endpoint in witness["endpoints"]:
        device = Device(endpoint["hardware"])
        module = endpoint["hardware"]["module"]
        for i, ins in enumerate(endpoint["execution"]["instructions"], start=1):
            assert prices[f"local/{module}/{i}"] == 1000 * device.duration(ins)


def device_case(design="chain-grid", branch_number=0):
    with ZipFile(CIRCUITS / f"{design}-heralds.zip") as archive:
        bank = json.loads(archive.read("bank.json"))
    _, run = next(iter(history_runs(bank["sourceRun"], bank["attemptLimit"], bank["seed"], len(bank["branches"]))))
    _, branch = next(itertools.islice(feedback_runs(run), branch_number, None))
    targets = {m: bank["modulePrograms"][key] for m, key in bank["branches"][branch_number].items()}
    *_, witness = feedback_schedule(branch, targets, bank["flightNs"], clock_model="device")
    return witness


@pytest.mark.skipif(not available(), reason="requires QCCDCert")
def test_network_clock_binds_each_native_lane_even_if_nominal_starts_match():
    witness = device_case()
    unreserved = deepcopy(witness)
    clock = unreserved["clock"]
    # The predecessor still enforces this barrier's start. Its missing lane reservation
    # must be detected even when every numerical timestamp agrees with the archive.
    for node in clock["nodes"]:
        if node["module"] is None or node["kind"] in ("init", "cool"):
            continue
        lane = f"lane/{node['module']}"
        node["locks"].remove(lane)
        if price_order(clock["nodes"], estimate=False)[1] == clock["starts"]:
            break
        node["locks"].append(lane)
    else:
        pytest.fail("no native command with unchanged nominal start")
    transitive = deepcopy(witness)
    next(e for e in transitive["clock"]["nodes"] if e["key"] == "local/1/9")["parents"].remove("m1/2")
    ghz = device_case("ghz", 4)
    with verification_session():
        report = certify({"cases": [witness, transitive, ghz]}, checker=NETWORK_RETIMING)
        first, second, third = report["cases"]
        assert first == second == {"modules": [0, 1], "commands": len(clock["nodes"]), "factoryJobs": [2],
                                   "prerequisites": first["prerequisites"]}
        assert first["prerequisites"] > 0 and third["prerequisites"] > first["prerequisites"]
        assert report["protocolTheorem"] == "QCCD.Distributed.ProtocolTiming.admitted_order"
        prior = dict(report, checker_sha256="cb7380d2fc047a1b4765272da34230d7f96033d6f1d4f92b8383610234bee8c3")
        assert receipt_matches(prior, report, NETWORK_RETIMING)
        assert not receipt_matches(dict(prior, run_sha256="wrong"), report, NETWORK_RETIMING)
        legacy = {k:v for k,v in report.items() if k != "protocolTheorem"}
        legacy["checker_sha256"] = PRE_PROTOCOL_TIMING_HASH
        legacy["cases"] = [{k:v for k,v in case.items() if k != "prerequisites"} for case in report["cases"]]
        assert receipt_matches(legacy, report, NETWORK_RETIMING)
        legacy["cases"][0]["commands"] += 1
        assert not receipt_matches(legacy, report, NETWORK_RETIMING)
        with pytest.raises(ValueError, match="missing its lane lock"):
            certify({"cases": [unreserved]}, checker=NETWORK_RETIMING)
        next(e for e in ghz["clock"]["nodes"] if e["key"] == "local/0/19")["parents"].remove("m2/1")
        with pytest.raises(ValueError, match="missing causal path from m2/1 completion to local/0/19 start"):
            certify({"cases": [ghz]}, checker=NETWORK_RETIMING)


def test_factory_retiming_exposes_missing_ghz_feedback():
    clock = device_case("ghz", 4)["clock"]
    nodes = clock["nodes"]
    by_key = {e["key"]: i for i, e in enumerate(nodes)}
    correction = nodes[by_key["local/0/19"]]
    correction["parents"].remove("m2/1")
    assert price_order(nodes, estimate=False)[1] == clock["starts"]
    nodes[by_key["pair/1"]]["ns"] = 500_000
    nodes[by_key["pair/2"]]["ns"] = 5_000_000
    _, times = price_order(nodes, estimate=False)
    arrival = times[by_key["m2/1"]] + nodes[by_key["m2/1"]]["ns"]
    assert (times[by_key["local/0/19"]], arrival) == (3_055_000, 6_276_000)
    correction["parents"].append("m2/1")
    _, times = price_order(nodes, estimate=False)
    assert times[by_key["local/0/19"]] >= times[by_key["m2/1"]] + nodes[by_key["m2/1"]]["ns"]


@pytest.mark.skipif(not available(), reason="requires QCCDCert")
def test_two_preparations_cannot_claim_the_same_drive():
    from qccd.distributed.continuous import projections
    from qccd.distributed.shared_clock import endpoint_layout

    with ZipFile(CIRCUITS / "parallel-factory.zip") as archive:
        run = json.loads(archive.read("source-run.json"))
        clock = json.loads(archive.read("native-programs.json"))["endpointClock"]
    graph = dict(clock, circuit=run, layout=endpoint_layout(run, projections(run)))
    with verification_session():
        assert certify(graph, checker=SHARED_CLOCK)["leases"] == 4
        run["machine"]["factoryLanes"][1] = [0, 0]
        with pytest.raises(ValueError, match="resource reservation"):
            certify(run, circuit=True)
        with pytest.raises(ValueError, match="does not reserve its endpoint"):
            certify(graph, checker=SHARED_CLOCK)


@pytest.mark.skipif(not available(), reason="requires QCCDCert")
def test_factory_delay_can_land_in_a_single_forbidden_nanosecond():
    witness = device_case()

    def binary(op, a, b):
        return {op: {"lhs": a, "rhs": b}}

    def const(value):
        return {"base": {"expression": {"const": {"value": value}}}}

    start = {"base": {"expression": "start"}}
    c = const(123456)
    endpoint_index = next(i for i, ep in enumerate(witness["endpoints"]) if ep["hardware"]["module"] == 0)
    # With natural subtraction this identity changes its affine form at c.
    restored = binary("sub", binary("add", binary("sub", start, c), c), binary("sub", c, start))
    witness["endpoints"][endpoint_index]["hardware"]["rules"].append(binary("eq", start, restored))
    blackout = deepcopy(witness)
    readout = binary("le", const(1), "readoutCount")
    twice_start = binary("add", start, start)
    hole = 123456500
    blackout["endpoints"][endpoint_index]["hardware"]["rules"].append(
        {"implies": {"premise": readout, "conclusion": {"not": {"rule": binary("eq", twice_start, const(246913))}}}})

    def delayed(target):
        case = deepcopy(blackout)
        clock = case["clock"]
        readout_index = next(i for i, e in enumerate(clock["nodes"]) if e["key"] == "local/0/14")
        factory = next(e for e in clock["nodes"] if e["kind"] == "factory")
        factory["ns"] += target - clock["starts"][readout_index]
        _, clock["starts"] = price_order(clock["nodes"], estimate=False)
        assert clock["starts"][readout_index] == target
        return case

    compiler = find().fingerprint()
    cases = [witness, blackout, delayed(hole-1), delayed(hole+1)]
    with verification_session():
        evidence = timing_ranges(cases, compiler)
        assert all(lane["limitation"] is None for lane in evidence["cases"][0]["lanes"])
        for result in evidence["cases"][1:]:
            assert [(lane["module"], lane["limitation"]) for lane in result["lanes"] if lane["limitation"]] == [
                (0, f"instruction 14, enabled: rule fails at {hole} ns")]
        with pytest.raises(ValueError, match="case 1, module 0"):
            timing_ranges(cases, compiler, evidence, required=True)
        with pytest.raises(ValueError, match=f"violates its device rules at {hole} ns"):
            timing_ranges([delayed(hole)], compiler)


def test_public_retry_bank_matches_all_native_outputs_and_rejects_changed_probabilities(tmp_path):
    archive = CIRCUITS / "chain-grid-heralds.zip"
    with ZipFile(archive) as z:
        bank, saved = (json.loads(z.read(k)) for k in ("bank.json", "results.json"))
    compiler = saved["semantics"]["qccdcert"]
    _, result = read_bank(archive, compiler)
    assert bank["sourceRun"] == chain_grid_run()
    assert result["semantics"]["success"] == [134944038399,250000000000]
    assert len(result["branches"]) == 16
    assert all(r["replay"]["processFidelity"] == pytest.approx(1) for r in result["branches"])
    assert all(r["roundTrips"] == 2 for r in result["routes"]["cases"])
    forged = deepcopy(saved)
    forged["semantics"]["success"] = [1,1]
    path = tmp_path/"changed.zip"
    with ZipFile(path,"w",compression=ZIP_DEFLATED) as z:
        z.writestr("bank.json", json.dumps(bank))
        z.writestr("results.json", json.dumps(forged))
    with pytest.raises(ValueError, match="probabilities"):
        read_bank(path, compiler)


def test_published_ghz_budget_proof_prices_the_native_requests():
    study = json.loads((CIRCUITS / "ghz-link-proof.json").read_bytes())
    proof = study["certificate"]
    assert proof["theorem"] == "QCCD.Distributed.OptimalHeraldChannel.budgeted_channel"
    assert proof["requests"] == [[1, [0, 1]], [2, [1, 2]]]
    assert proof["allocation"] == [1, 2] and proof["attemptBudget"] == 3
    assert proof["success"] == [11, 144] and proof["timeout"] == [133, 144]
    assert study["simulatedSuccess"] == pytest.approx(11/144)
