import json
from zipfile import ZipFile

import pytest

from qccd.cert.toolchain import available
from qccd.distributed import shared_clock
from qccd.distributed.admission import CONTINUOUS_BRANCH, OPTIMAL_CLOCK, RAW_EXECUTION, RETRY_CLOCK, SHARED_CLOCK, certify
from qccd.distributed.continuous import PORTS, dispatch, physical_graph, replay_targets
from qccd.site.distributed import CIRCUITS, example


def prepared_ghz():
    run = example("ghz")
    targets = json.loads((CIRCUITS / "ghz-native.json").read_bytes())["targets"]
    modules, original = replay_targets(run, targets)
    return run, modules, original


@pytest.mark.skipif(not available(), reason="requires QCCDCert")
def test_retry_clock_changes_critical_path_with_factory_duration():
    plan = [{"kind": "factory", "key": "pair", "job": 2, "ns": 4, "parents": [], "locks": ["port"]},
            {"kind": "gate", "key": "gate", "job": 1, "ns": 10, "parents": [], "locks": ["zone"]},
            {"kind": "done", "key": "done", "ns": 0, "job": 2, "parents": ["pair", "gate"], "locks": []}]
    trials = [{"durations": [[2, delay]], "expected": [[max(10, delay)] * 2]} for delay in (3, 13)]
    witness = {"plans": [plan], "trials": trials}
    assert certify(witness, checker=RETRY_CLOCK)["trials"] == 2
    trials[1]["expected"] = [[10, 13]]
    with pytest.raises(ValueError, match="duration replay differs"):
        certify(witness, checker=RETRY_CLOCK)


@pytest.mark.skipif(not available(), reason="requires QCCDCert")
def test_earliest_clock_rejects_a_legal_but_delayed_gate():
    plan = [{"key": "pair", "ns": 8, "locks": ["port"], "parents": []},
            {"key": "local", "ns": 3, "locks": ["zone"], "parents": []},
            {"key": "remote", "ns": 5, "locks": ["zone"], "parents": ["pair"]}]
    policy = {"nodes": plan, "starts": [0, 0, 8]}
    assert certify({"policies": [policy]}, checker=OPTIMAL_CLOCK)["policies"] == 1
    policy["starts"][2] += 1
    with pytest.raises(ValueError, match="recorded starts differ"):
        certify({"policies": [policy]}, checker=OPTIMAL_CLOCK)


@pytest.mark.skipif(not available(), reason="requires QCCDCert")
def test_raw_target_rejects_an_angle_below_float_resolution():
    from qccd.cert.tsir import angle

    with ZipFile(CIRCUITS / "contention-shared-clock.zip") as archive:
        executions = json.loads(archive.read("raw-executions.json"))
        records = {p: json.loads(archive.read(p + ".json")) for p in ("on-demand", "route-aware")}
    instructions = executions["0"]["instructions"]
    r = next(i["pulse"]["operation"]["pulse"]["r"] for i in instructions
             if "pulse" in i and "r" in i["pulse"]["operation"]["pulse"])
    original = r["theta"]
    r["theta"] = {"add": {"left": original, "right": {"rational": {"numerator": 1, "denominator": 10**22}}}}
    assert angle(r["theta"]) == angle(original)
    with pytest.raises(ValueError, match="angle is outside the exact pi/4 grid"):
        certify(shared_clock.raw_witness(executions, records), checker=RAW_EXECUTION)


@pytest.mark.skipif(not available(), reason="requires QCCDCert")
@pytest.mark.parametrize("damage", ["wrong phase", "overlapping inversion", "dirty return"])
def test_pulse_checker_rejects_semantic_and_order_faults(damage):
    run, modules, original = prepared_ghz()
    graph, starts = dispatch(physical_graph(run, modules, original, prefetch=True, network_lookahead=True))
    graph["circuit"] = run
    witness = shared_clock.pulse_witness(run, modules, original, graph, starts)
    events = zip(graph["nodes"], witness["packets"], strict=True)
    if damage == "wrong phase":
        # Append a physical Z on the source H's data qubit. Relative phase must be visible.
        packet = [p for e, p in events if e["kind"] == "gate" and e["job"] == 0][-1]
        packet["ops"].append({"kind": "Z", "q": 0, "t": 0, "turn": 0, "axis": 0})
        error = "native columns disagree with source gate 0"
    elif damage == "overlapping inversion":
        # Bring a later job's use of the *same* data ion forward across the H.
        event, packet = next((e, p) for e, p in events if e["kind"] == "gate" and e["job"] == 0)
        event["job"] = 1
        error = "reverse two pulses on the same ion"
    else:
        event, packet = next((e, p) for e, p in events if e["kind"] == "reset" and p["ops"])
        packet["ops"].clear()
        error = f'native columns disagree with source gate {event["job"]}'
    with pytest.raises(ValueError, match=error):
        certify(witness, checker=CONTINUOUS_BRANCH)


def test_shared_clock_repairs_late_gate_after_wait(monkeypatch):
    run, modules, original = prepared_ghz()
    gate = next(i for i in original[0][0] if i.gate == "MS")
    key = f"local/0/{gate.id}"

    def late_gate(*args, **kwargs):
        nodes = physical_graph(*args, **kwargs)
        nodes["release"] = {"key": "release", "kind": "wait", "ns": 40_000_000,
                            "parents": set(), "locks": [], "job": None}
        nodes[key]["parents"].add("release")
        return nodes

    monkeypatch.setattr(shared_clock, "physical_graph", late_gate)
    graph, starts, prepared, audits, repairs = shared_clock.schedule(
        run, modules, original, prefetch=True, flight_ns=10_000)
    assert repairs == 1 and all(audit["check"]["ok"] for _, audit in audits.values())
    new_ids = {i.id for i in prepared[0][0]} - {i.id for i in original[0][0]}
    (cool,) = [i for i in prepared[0][0] if i.id in new_ids]
    times = {e["key"]: (t, t + e["ns"]) for e, t in zip(graph["nodes"], starts, strict=True)}
    begin, end = times[f"local/0/{cool.id}"]
    assert cool.type == "cool" and 40_000_000 <= begin < end == times[key][0]
    assert shared_clock.simulate(run, modules, prepared, graph, starts)["referenceStabilizers"] == 6


@pytest.mark.skipif(not available(), reason="requires QCCDCert")
def test_lean_clock_accepts_module_specific_port_and_gate_names():
    run, modules, original = prepared_ghz()
    graph, starts = dispatch(physical_graph(run, modules, original, prefetch=True, network_lookahead=True))
    layout = shared_clock.endpoint_layout(run, modules)
    layout[1].update(ports=["west", "east"], gateSites=["compute"])
    rename = dict(zip([*PORTS, shared_clock.GATE], ["west", "east", "compute"], strict=True))
    renamed = {f"site/1/{a}": f"site/1/{b}" for a, b in rename.items()}
    for step in graph["nodes"]:
        step["locks"] = [renamed.get(lock, lock) for lock in step["locks"]]
    receipt = certify(dict(graph, circuit=run, layout=layout), checker=SHARED_CLOCK)
    assert receipt["starts"] == starts and receipt["leases"] == 4


@pytest.mark.skipif(not available(), reason="requires QCCDCert")
def test_lean_rejects_reuse_while_the_first_half_is_away_from_its_port():
    run, modules, original = prepared_ghz()
    graph, _ = dispatch(physical_graph(run, modules, original, prefetch=True, network_lookahead=True))
    # Make the second factory and its reset agree on the first, still-live middle-module slot.
    run["jobs"][2]["prep"]["slots"][0] = 0
    for step in graph["nodes"]:
        if step["key"] == "pair/2" or (step["kind"], step.get("module"), step["job"]) == ("reset", 1, 2):
            step["locks"] = [f"site/1/{PORTS[0]}" if l == f"site/1/{PORTS[1]}" else l for l in step["locks"]]
    with pytest.raises(ValueError, match="reused before it is returned"):
        certify(dict(graph, circuit=run, layout=shared_clock.endpoint_layout(run, modules)), checker=SHARED_CLOCK)
