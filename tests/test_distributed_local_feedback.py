import json
from copy import deepcopy
from pathlib import Path
from zipfile import ZipFile

import pytest

from qccd.cert.toolchain import available
from qccd.distributed.admission import (
    CAUSAL_FEEDBACK, FEEDBACK_DISPATCH, FEEDBACK_POLICY, LOCAL_FEEDBACK, NATIVE_LOCAL_FEEDBACK, RETIMED_DISPATCH, SCHEDULED_FEEDBACK,
    NETWORK_BATCH, RETIMED_CHANNEL, certify, verification_session,
)
from qccd.distributed.circuit import compile_circuit
from qccd.distributed.continuous import check_declared_devices, feedback_schedule, projections
from qccd.distributed.handoff import DEFAULT_FLIGHT_NS
from qccd.distributed.local_feedback import (
    compile_local_bank, installed_branch, native_witness, observed_branch, outcome_keys, selected, verify_native_coverage,
)
from qccd.distributed.online import scenario_template, scenarios


def parallel_pairs(count):
    machine_path = Path(__file__).resolve().parents[1]/"examples/distributed/resident-routing.machine.json"
    machine = json.loads(machine_path.read_bytes())
    n = 2*count
    machine.update(homes=list(range(n)), capacity=[1]*n, slots=[1]*n, endpoints=machine["endpoints"]*count,
                   links=[dict(a=2*i,b=2*i+1,channel=i) for i in range(count)])
    source = ['OPENQASM 2.0;', 'include "qelib1.inc";', f'qreg q[{n}];', 't q[0];']
    source += [f'cx q[{2*i}],q[{2*i+1}];' for i in range(count)]
    return compile_circuit("\n".join(source), machine, seed=2)


@pytest.mark.skipif(not available(), reason="requires QCCDCert")
def test_local_selector_agrees_with_every_joint_source_and_scales():
    with verification_session():
        for count in (2, 16):
            run = parallel_pairs(count)
            template, remote = scenario_template(run)
            request = dict(machine=template["machine"], jobs=template["jobs"], limit=4)
            proof = certify(request, checker=LOCAL_FEEDBACK)
            assert proof["selectionTheorem"] == "QCCD.Distributed.LocalFeedback.select_source"
            assert sum(len(t["rows"]) for t in proof["modules"]) == 6*count
            if count == 16:
                assert 8**len(remote) == 281474976710656
                with pytest.raises(ValueError, match="4 local outcomes"):
                    certify(dict(request, limit=2), checker=LOCAL_FEEDBACK)
                continue
            seen = {t["module"]: set() for t in proof["modules"]}
            for branch, _ in scenarios(run, 64):
                observed = outcome_keys(branch)
                modules = projections(branch)
                for t in proof["modules"]:
                    keys = observed.intersection(t["keys"])
                    row, = [r for r in t["rows"] if set(r["trueKeys"]) == keys]
                    assert row["source"] == modules[t["module"]]["source"]
                    seen[t["module"]].add(row["source"])
            for t in proof["modules"]:
                assert seen[t["module"]] == {r["source"] for r in t["rows"]}


def test_selected_ignores_remote_observations_and_rejects_missing_variants():
    table = dict(module=1, keys=[1], rows=[dict(trueKeys=[1], target="yes"), dict(trueKeys=[], target="no")])
    bank = dict(modules=[table], pool={"yes":"X", "no":"I"})
    assert selected(bank, {0, 2, 5}) == {"1":"I"}
    assert selected(bank, {0, 1, 2, 5}) == {"1":"X"}
    table["rows"].pop()
    with pytest.raises(ValueError, match="missing native feedback variant"):
        selected(bank, set())


def test_replay_preserves_sampled_attempt_times_when_readouts_change():
    run = parallel_pairs(2)
    template, _ = scenario_template(run)
    branch, remote = observed_branch(run, "101010")
    assert len(remote) == 2
    assert template["jobs"][remote[0]]["startNs"] != run["jobs"][remote[0]]["startNs"]
    for j in remote:
        prep = branch["jobs"][j]["prep"]
        assert prep["readyNs"] - prep["beginNs"] == sum(a["durationNs"] for a in prep["attempts"])
        assert branch["jobs"][j]["startNs"] == run["jobs"][j]["startNs"]
    assert observed_branch(run, None)[0] == run
    with pytest.raises(ValueError, match="6 binary outcomes"):
        observed_branch(run, "10")


def test_feedback_dependency_moves_only_the_first_divergent_command():
    from qccd.distributed.dispatch_order import observation_order

    # A short factory makes m2 visible before either command on the recorded clock.
    # A longer retry can delay m2 independently of the endpoint's first command.
    jobs = [dict(prep={"pair": 0}, negative=False, m1=False, m2=True)]
    nodes = [
        dict(key="pair/0", kind="factory", job=0, ns=3, parents=[], locks=["optical"]),
        dict(key="local/0/1", kind="pulse", module=0, instruction=1, ns=20, parents=[], locks=["lane/0"]),
        dict(key="m2/0", kind="m2", job=0, ns=1, parents=["pair/0"], locks=[]),
        dict(key="local/0/2", kind="pulse", module=0, instruction=2, ns=1, parents=[], locks=["lane/0"]),
        dict(key="local/0/3", kind="pulse", module=0, instruction=3, ns=1, parents=[], locks=["lane/0"]),
    ]
    clock = dict(nodes=nodes, starts=[0, 0, 3, 20, 21])
    programs = [dict(execution=dict(instructions=code)) for code in (["H", "X", "Z"], ["H", "Z", "X"])]
    table = dict(owner=0, keys=[2], rows=[dict(target=0, trueKeys=[]), dict(target=1, trueKeys=[2])])
    bank = dict(programs=programs, tables=[table])
    guarded, edges = observation_order(clock, dict(jobs=jobs), bank, {"0": programs[1]})
    assert edges == [("m2/0", "local/0/2")]
    assert clock["nodes"][3]["parents"] == []
    assert guarded["starts"] == clock["starts"]
    assert observation_order(guarded, dict(jobs=jobs), bank, {"0": programs[1]}) == (guarded, [])
    from qccd.distributed.continuous import price_order
    delayed = [dict(n, ns=100) if n["kind"] == "factory" else n for n in guarded["nodes"]]
    assert price_order(delayed, estimate=False)[1] == [0, 0, 100, 101, 102]
    # The detector can also appear later in the proposed order. Wait for it
    # without moving any instruction past another user of the same native lane.
    late = [delayed[i] for i in (0, 1, 3, 4, 2)]
    late[2] = dict(late[2], parents=[])
    proposed = dict(nodes=late, starts=price_order(late, estimate=False)[1])
    corrected, edges = observation_order(proposed, dict(jobs=jobs), bank, {"0": programs[1]})
    assert edges == [("m2/0", "local/0/2")]
    assert [n["key"] for n in corrected["nodes"]] == [n["key"] for n in nodes]
    assert corrected["starts"] == [0, 0, 100, 101, 102]
    # A detector dependent on the divergent instruction cannot be moved before it.
    late[-1] = dict(late[-1], parents=["local/0/2"])
    with pytest.raises(ValueError, match="unavailable outcome"):
        observation_order(dict(nodes=late, starts=price_order(late, estimate=False)[1]),
                          dict(jobs=jobs), bank, {"0": programs[1]})


@pytest.mark.skipif(not available(), reason="requires QCCDCert")
def test_timing_sweep_reports_exhaustion_separately_from_completion():
    from statistics import median

    from qccd.distributed.dispatch_order import timing_sweep

    circuit = parallel_pairs(1)
    job, = [i for i, j in enumerate(circuit["jobs"]) if j["prep"]]
    pair = dict(key=f"pair/{job}", kind="factory", job=job, parents=[], locks=["optical"], ns=1)
    done = dict(key="done", kind="done", parents=[pair["key"]], locks=[], ns=0)
    def audit(_clock, starts):
        # Supply a known failing audit to test how completed optical histories are counted.
        passed = starts[-1] <= 1_000_000
        return {"0": (None, {"check": {"ok": passed}, "violations": [] if passed else ["gate heat"]})}

    report = timing_sweep(dict(nodes=[pair, done]), 16, 1, heat_replay=audit)
    assert timing_sweep(dict(nodes=[pair, done]), 16, 1, heat_replay=audit,
                        cached_proof=report["timingProof"]) == report
    with pytest.raises(ValueError, match="Lean timing replay"):
        timing_sweep(dict(nodes=[pair, dict(done, locks=["module/0"])]), 16, 1,
                     cached_proof=report["timingProof"])
    observed = {r["seed"]: r["dataReadyNs"] for r in report["completed"]}
    timeouts = {r["seed"] for r in report["timeouts"]}
    overheated = {r["seed"]: r for r in report["thermalFailures"]}
    assert observed and timeouts and overheated and report["heatChecked"]
    assert len(observed) + len(overheated) + len(timeouts) == 16
    assert report["timingProof"]["trials"] == len(observed) + len(overheated)
    assert report["medianDataReadyNs"] == median(observed.values())
    for seed in range(16):
        sampled = compile_circuit(circuit["source"], circuit["machine"], seed=seed, attempt_limit=1)
        if sampled["status"] == "timeout":
            assert seed in timeouts
        else:
            ns = sum(a["durationNs"] for a in sampled["jobs"][job]["prep"]["attempts"])
            if ns > 1_000_000:
                assert overheated[seed]["dataReadyNs"] == ns
                assert overheated[seed]["violations"] == {"0": ["gate heat"]}
            else:
                assert observed[seed] == ns


@pytest.mark.skipif(not available(), reason="requires QCCDCert")
def test_policy_rejects_an_early_branch_specific_cooling_reservation(tmp_path):
    from itertools import product
    from qccd.distributed.continuous import price_order
    from qccd.distributed.local_feedback import physical_branch, recorded_queries

    run = parallel_pairs(1)
    with verification_session():
        bank = compile_local_bank(run, tmp_path, 4)
        table = native_witness(bank)
        networks = []
        for bits in product("01", repeat=3):
            branch, _ = observed_branch(run, "".join(bits))
            networks.append(physical_branch(bank, branch, table)[4])
        requests, issues = recorded_queries(networks[-1])
        payload = dict(bank=table, networks=networks, queries=requests)
        proof = certify(payload, checker=FEEDBACK_POLICY)
        assert (proof["branches"], proof["branchPairs"]) == (8, 28)
        assert proof["dispatchTheorem"] == "QCCD.Distributed.BranchAgreement.dispatch_exact"
        assert proof["onlineTheorem"] == "QCCD.Distributed.FeedbackPolicy.Controller.issue_exact"
        assert proof["totalityTheorem"] == "QCCD.Distributed.ObservedPolicy.choose_complete"
        for request, response in zip(requests, proof["queries"], strict=True):
            assert sorted(c["id"] for c in response["commands"]) == sorted(issues.get(request["tickNs"], []))
        altered = deepcopy(networks[-1])
        clock = altered["clock"]
        first, second = [n for n in clock["nodes"] if n["kind"] == "cool"][:2]
        assert first["module"] != second["module"]
        second["parents"].append(first["key"])
        _, clock["starts"] = price_order(clock["nodes"], estimate=False)
        # The single branch admits this serialization. The choice of serialization leaks
        # the future outcome when this branch is compared with the other seven.
        assert certify(dict(bank=table, network=altered), checker=RETIMED_DISPATCH)["issued"] > 0
        with pytest.raises(ValueError, match="future readout"):
            certify(dict(bank=table, networks=[*networks[:-1], altered]), checker=FEEDBACK_POLICY)
        with pytest.raises(ValueError, match="incomplete readout coverage"):
            certify(dict(bank=table, networks=networks[:-1]), checker=FEEDBACK_POLICY)


@pytest.mark.skipif(not available(), reason="requires QCCDCert")
def test_retimed_channel_rejects_a_timer_in_place_of_a_bell_delivery(tmp_path):
    from itertools import product
    from qccd.distributed.continuous import price_order
    from qccd.distributed.local_feedback import physical_branch

    run = parallel_pairs(1)
    with verification_session():
        bank = compile_local_bank(run, tmp_path, 4)
        table = native_witness(bank)
        cases = []
        for bits in product("01", repeat=2):
            branch, _ = observed_branch(run, "0" + "".join(bits))
            cases.append(physical_branch(bank, branch, table)[4])
        payload = dict(sourceRun=cases[0]["circuit"], cases=cases)
        proof = certify(payload, checker=RETIMED_CHANNEL)
        assert proof["channelTheorem"] == "QCCD.Distributed.RetimedChannel.complete_channel"
        assert all(case["retimedEffects"] > 0 for case in proof["cases"])

        # Replay the same nominal clock, but let the consumers rely on a fixed timer.
        clock = cases[0]["clock"]
        nodes = clock["nodes"]
        starts = {n["key"]: tick for n, tick in zip(nodes, clock["starts"], strict=True)}
        idx = next(i for i, n in enumerate(nodes) if n["kind"] == "factory")
        pair = nodes[idx]
        sites = [lock for lock in pair["locks"] if lock.startswith("site/")]
        prior = [n["key"] for n in nodes[:idx] if set(sites).intersection(n["locks"])]
        pair["parents"] = sorted(set(pair["parents"] + prior))
        pair["locks"] = [lock for lock in pair["locks"] if lock not in sites]
        timer = dict(key="nominal-wait", kind="done", ns=pair["ns"], locks=sites,
                     parents=pair["parents"], job=None, module=None, instruction=None)
        for n in nodes:
            n["parents"] = [timer["key"] if k == pair["key"] else k for k in n["parents"]]
        nodes.insert(idx, timer)
        _, clock["starts"] = price_order(nodes, estimate=False)
        assert all(starts[n["key"]] == t for n, t in zip(nodes, clock["starts"], strict=True) if n is not timer)
        assert certify(payload, checker=NETWORK_BATCH)["channelTheorem"].endswith("complete_channel")
        with pytest.raises(ValueError, match="reorder dependent native"):
            certify(payload, checker=RETIMED_CHANNEL)


@pytest.mark.skipif(not available(), reason="requires QCCDCert")
def test_native_feedback_rejects_a_legal_program_selected_for_the_wrong_readout(tmp_path):
    with verification_session():
        bank = compile_local_bank(parallel_pairs(1), tmp_path, 4)
        proof = verify_native_coverage(bank)
        assert proof["rows"] == 6 and proof["scheduleTheorem"] == "QCCD.Distributed.ScheduledFeedback.all_schedules"
        witness = native_witness(bank)
        mistimed = deepcopy(witness)
        remote = next(j for j in mistimed["jobs"] if j["prep"])
        remote["prep"]["readyNs"] -= 1
        with pytest.raises(ValueError, match="logical schedule is not admitted"):
            certify(mistimed, checker=SCHEDULED_FEEDBACK)
        first, second, *_ = witness["tables"][0]["rows"]
        assert first["target"] != second["target"]
        first["target"] = second["target"]
        with pytest.raises(ValueError, match="differs from the selected branch"):
            certify(witness, checker=NATIVE_LOCAL_FEEDBACK)

        run, _ = observed_branch(bank["run"], "101")
        truth = outcome_keys(run)
        targets, sources = installed_branch(bank, truth)
        _, _, _, _, network = feedback_schedule(run, targets, DEFAULT_FLIGHT_NS, clock_model="device",
                                                 shared_placement=True, calibration_sources=sources)
        network["clock"]["clockModel"] = "device"
        cfg = native_witness(bank)
        retimed = certify(dict(bank=cfg, network=network), checker=RETIMED_DISPATCH)
        assert retimed["traceTheorem"] == "QCCD.Distributed.RetimedDispatch.retimed_trace_exact"
        causal = retimed["causalDispatch"]
        assert causal["traceTheorem"] == "QCCD.Distributed.CausalFeedback.trace_exact"
        assert causal["issued"] == sum(len(t["execution"]["instructions"]) for t in targets.values())
        tab = cfg["tables"][0]
        progs = [cfg["programs"][r["target"]]["execution"]["instructions"] for r in tab["rows"]]
        split = next(i for i in range(min(map(len, progs))) if any(p[i] != progs[0][i] for p in progs))
        query = dict(bank=cfg, owner=tab["owner"], issued=split, seen=[])
        assert certify(query, checker=FEEDBACK_DISPATCH)["status"] == "wait"
        query["seen"] = [[k, k in tab["rows"][0]["trueKeys"]] for k in tab["keys"]]
        ready = certify(query, checker=FEEDBACK_DISPATCH)
        assert ready["status"] == "ready" and ready["instruction"] == progs[0][split]
        query["issued"] = len(progs[0])
        assert certify(query, checker=FEEDBACK_DISPATCH)["status"] == "halt"
        # An idle on another surviving branch preserves its source but requires the controller
        # to distinguish the two programs before the first detector result arrives.
        alt = next(r for r in tab["rows"] if set(r["trueKeys"]) != truth.intersection(tab["keys"]))
        other = deepcopy(cfg["programs"][alt["target"]])
        other["execution"]["instructions"].insert(0, {"idle": {"duration": 1}})
        alt["target"] = len(cfg["programs"])
        cfg["programs"].append(other)
        assert certify(cfg, checker=SCHEDULED_FEEDBACK)["rows"] == 6
        with pytest.raises(ValueError, match="requires an unavailable outcome"):
            certify(dict(bank=cfg, network=network), checker=CAUSAL_FEEDBACK)


@pytest.mark.skipif(not available(), reason="requires QCCDCert")
def test_installed_clock_uses_shared_calibrations_and_rejects_an_extra_waveform():
    from qccd.site.distributed import CIRCUITS

    with ZipFile(CIRCUITS / "ghz-online.zip") as archive:
        run = json.loads(archive.read("run.json"))
        bank = json.loads(archive.read("bank.json"))
    pool, bindings = bank["pool"], bank["bindings"]
    index, row = next((i, b) for i, b in enumerate(bindings) if any(
        pool[ref]["execution"] != pool[ref]["controllerExecution"] for ref in b.values()))
    run, _ = observed_branch(run, format(index, "06b"))
    sources = {m: list(dict.fromkeys(pool[b[m]]["source"] for b in bindings)) for m in row}
    targets = {m: dict(pool[ref], design=pool[ref]["controllerDesign"], execution=pool[ref]["controllerExecution"])
               for m, ref in row.items()}
    _, _, _, _, witness = feedback_schedule(run, targets, DEFAULT_FLIGHT_NS, clock_model="device",
                                             shared_placement=True, calibration_sources=sources)
    for ep in witness["endpoints"]:
        m = str(ep["hardware"]["module"])
        assert ep["execution"] == pool[row[m]]["controllerExecution"]
        assert ep["hardware"]["device"] == pool[row[m]]["controllerDesign"]["device"]
    check_declared_devices(run, [witness])
    modified = deepcopy(witness)
    cals = modified["endpoints"][0]["hardware"]["device"]["base"]["calibrations"]
    cals.append(dict(cals[0], duration=cals[0]["duration"] + 1))
    with pytest.raises(ValueError, match="disagrees with its declared device"):
        check_declared_devices(run, [modified])
