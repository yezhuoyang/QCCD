"""Native successful channels for bounded, signed Bell-factory retries."""
from __future__ import annotations

import hashlib
import itertools
import json
import math
import random
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from .admission import (DEVICE_RETIMING, DEVICE_SCHEDULE, HERALD_BUDGET, HERALD_CHANNEL, HERALD_DESIGN, LAYOUT_NETWORK, NATIVE_CLOCK, OPTIMAL_HERALD,
                        NETWORK_RETIMING, PRE_PROTOCOL_TIMING_HASH, PRIOR_CLOCK_ROWS, certify, checker_hash, receipt_matches,
                        run_bytes, verification_session)
from .boundary_replay import simulate_network
from .circuit import describe, natural, plan, scheduled_jobs, timed_attempt, validate_machine
from .circuit_replay import check_inputs
from .continuous import (MAX_REFERENCE_DATA, check_declared_devices, feedback_runs,
                         feedback_schedule, validate_instrument)
from .feedback_placement import compile_branch_programs, verify_branch_placements
from .factory import EXCITATION, branches as factory_branches, sample_attempt
from .handoff import DEFAULT_FLIGHT_NS
from .herald_budget import allocations


def digest(value):
    return hashlib.sha256(run_bytes(value)).hexdigest()


def history_runs(base, cap, seed, limit):
    width = check_inputs(base)
    if not natural(cap) or cap == 0:
        raise ValueError("the attempt budget must be positive")
    machine, gates = base["machine"], base["sourceGates"]
    ops, critical = describe(machine, gates, validate_machine(machine, width, gates=gates))
    remote = [i for i, (_, channel, _, _) in enumerate(ops) if channel is not None]
    if (8*cap)**len(remote) > limit:
        raise ValueError(f"retry bank needs {(8*cap)**len(remote)} native schedules, above limit {limit}")
    planning = plan(machine, ops, critical)
    draws = {}
    for job in remote:
        rng = random.Random(f"qccd-herald-bank/{seed}/{job}")
        failures = []
        for number in range(1, cap+1):
            # Conditional samples retain the raw simulator's joint sign, outcome and duration law.
            by_sign = {}
            rejection = None
            while len(by_sign) < 2 or rejection is None:
                trial = timed_attempt(rng)
                if trial["targets"] == [1, 1]:
                    sign = trial["signs"][0] != trial["signs"][1]
                    by_sign.setdefault(sign, trial)
                elif rejection is None:
                    rejection = trial
            for sign, trial in by_sign.items():
                draws[job, number, sign] = [*failures, trial]
            failures.append(rejection)
    alphabet = list(itertools.product(range(1, cap+1), (False, True))) if remote else []
    for key in itertools.product(alphabet, repeat=len(remote)):
        histories = {job: draws[job, k, s] for job, (k,s) in zip(remote, key, strict=True)}
        durations = {job: sum(a["durationNs"] for a in trials) for job, trials in histories.items()}
        flags = {job: (s, False, False) for job, (_,s) in zip(remote, key, strict=True)}
        yield key, dict(base, **scheduled_jobs(machine, gates, ops, planning, histories, durations, flags))


def factory_trials(remote, cap, count, seed):
    """Draw actual bilateral readouts independently of the analytic retry calculation."""
    if not natural(count) or not natural(remote) or not natural(cap) or cap == 0:
        raise ValueError("invalid trial count, remote count or attempt limit")
    rng = random.Random(seed)
    complete = 0
    for _ in range(count):
        if all(any(sample_attempt(rng)["targets"] == [1, 1] for _ in range(cap)) for _ in range(remote)):
            complete += 1
    return {"trials": count, "completed": complete, "timedOut": count-complete}


def _receipt(payload, checker, saved, compiler):
    proof = certify(payload, checker=checker) if saved is None else saved
    data = run_bytes(payload)
    if (proof["checker_sha256"] != checker_hash(checker, data) or proof["run_sha256"] != hashlib.sha256(data).hexdigest()
            or proof["qccdcert"] != compiler):
        raise ValueError(f"stale {checker.stem} retry certificate")
    return proof


def design_study(inputs, links, rows, trials, seed, compiler, saved=None, budget=None):
    """Recheck the native bank with link-specific raw mixtures and retry allowances."""
    allocation = None
    if budget is not None:
        run = inputs["histories"][0][0]["circuit"]
        requests, selected, table = allocations(run, links, budget, inputs["attemptLimit"])
        allocation = _receipt(table, HERALD_BUDGET, saved["budgetProof"] if saved else None, compiler)
        if (allocation["theorem"] != "QCCD.Distributed.HeraldBudget.optimal" or
                allocation["allocation"] != table["allocation"]):
            raise ValueError("budget proof selects another retry allocation")
        payload = {"witness": inputs, "links": links, "attemptBudget": budget,
                   "rows": table["rows"], "allocation": table["allocation"]}
        proof = _receipt(payload, OPTIMAL_HERALD, saved["certificate"] if saved else None, compiler)
        if (proof["theorem"] != "QCCD.Distributed.OptimalHeraldChannel.budgeted_channel"
                or proof["attemptBudget"] != budget or proof["usableBudget"] != table["budget"]
                or proof["allocation"] != table["allocation"]):
            raise ValueError("native channel bound differs from the requested allocation")
        links = selected
    else:
        proof = _receipt({"witness": inputs, "links": links}, HERALD_DESIGN,
                         saved["certificate"] if saved else None, compiler)
    result = replay_design(proof, links, rows, trials, seed)
    if allocation is not None:
        if proof["requests"] != requests or proof["success"] != allocation["success"]:
            raise ValueError("budget optimum differs from the calibrated native channel")
        result.update(budgetProof=allocation, attemptBudget=budget, selectedLinks=links)
    return result


def replay_design(proof, links, rows, trials, seed):
    """Compare a calibrated proof to native pulse weights and four-ion sampling."""
    if not natural(trials):
        raise ValueError("trial count must be a nonnegative integer")
    if proof["theorem"] not in ("QCCD.Distributed.HeraldDesign.native_channel",
                                "QCCD.Distributed.OptimalHeraldChannel.budgeted_channel"):
        raise ValueError("missing calibrated native channel")
    by_edge = {(link["a"], link["b"]): link for link in links}
    requests = [by_edge[tuple(edge)] for _, edge in proof["requests"]]
    chances = []
    # Replay the projected four-ion state for each pair of raw herald signs.
    signs = list(itertools.product((-1, 1), repeat=2))
    optical = []
    for link in requests:
        a, b = (Fraction(*pair) for pair in link["goodFractions"])
        chances.append(a*b/2)
        probabilities = []
        for sign in signs:
            outcomes, _ = factory_branches(sign, good_fractions=(float(a), float(b)))
            probabilities.append(dict(outcomes)[1, 1])
        optical.append(probabilities)
    expected = math.prod((1-(1-p)**link["attempts"] for p, link in zip(chances, requests)), start=Fraction(1))
    if expected != Fraction(*proof["success"]) or 1-expected != Fraction(*proof["timeout"]):
        raise ValueError("calibrated probabilities differ from the native proof")
    result = {"certificate": proof}
    if rows and "replay" in rows[0]:
        masses = []
        for row in rows:
            weight = Fraction(1)
            for (count, _), link, prob in zip(row["history"], requests, chances, strict=True):
                if count > link["attempts"]:
                    weight = Fraction(0)
                    break
                weight *= (1-prob)**(count-1)*prob/2
            masses.append(float(weight)*row["replay"]["branchProbability"])
        result["simulatedSuccess"] = math.fsum(masses)
        if not math.isclose(result["simulatedSuccess"], float(expected), rel_tol=1e-10):
            raise ValueError("calibrated native pulse replay differs from the proven channel")
    if trials:
        rng = random.Random(seed)
        completed = 0
        for _ in range(trials):
            for link, probs in zip(requests, optical, strict=True):
                if not any(rng.random() < rng.choice(probs) for _ in range(link["attempts"])):
                    break
            else:
                completed += 1
        result["simulation"] = {"trials": trials, "seed": seed, "completed": completed, "timedOut": trials-completed}
    return result


def timing_ranges(witnesses, compiler, saved=None, *, required=False):
    proof = _receipt({"cases": witnesses}, DEVICE_RETIMING, saved, compiler)
    if proof["theorem"] != "QCCD.Distributed.DeviceRetiming.scheduled_of_retiming":
        raise ValueError("missing device retiming theorem")
    for case, (witness, result) in enumerate(zip(witnesses, proof["cases"], strict=True)):
        expected = [(ep["hardware"]["module"], len(ep["execution"]["instructions"])) for ep in witness["endpoints"]]
        if ([(lane["module"], lane["instructions"]) for lane in result["lanes"]] != expected or
                result["instructions"] != sum(n for _, n in expected)):
            raise ValueError("retiming proof does not cover the compiled device lanes")
        for lane in result["lanes"]:
            if required and lane["limitation"] is not None:
                raise ValueError(f"case {case}, module {lane['module']}: {lane['limitation']}")
    return proof


def evaluate(bank, compiler, *, cached=None, links=None, trials=0, seed=1, saved_design=None, budget=None,
             require_retiming=False):
    base, cap = bank["sourceRun"], bank["attemptLimit"]
    clock_model = bank.get("clockModel", "studio")
    if (require_retiming or bank.get("checkRetiming") or bank.get("checkNetworkRetiming")) and clock_model != "device":
        raise ValueError("device retiming requires --clock device")
    pool = bank["modulePrograms"]
    if any(key != digest(v) or v["compiler"] != compiler for key, v in pool.items()):
        raise ValueError("native program or compiler differs from the retry manifest")
    refs = bank["branches"]
    shared = "feedbackPlacement" in bank
    programs = {"pool": pool, "bindings": refs}
    if shared:
        programs["feedbackPlacement"] = bank["feedbackPlacement"]
    histories = history_runs(base, cap, bank["seed"], len(refs))
    verify_branch_placements(programs, (branch for _, run in histories for _, branch in feedback_runs(run)),
                             base["machine"].get("endpointRouting"), linked=False)
    cases, clocks, starts, rows, weights = [], [], [], [], []
    good = 1-Fraction(str(EXCITATION))
    rate = good**2/2
    for key, run in history_runs(base, cap, bank["seed"], len(refs)):
        group = []
        weight = math.prod((1-rate)**(k-1)*rate/2 for k, _ in key)
        for flags, branch in feedback_runs(run):
            targets = {m: pool[h] for m,h in refs[len(rows)].items()}
            _, _, clock, times, witness = feedback_schedule(branch, targets, bank["flightNs"], clock_model=clock_model,
                                                           shared_placement=shared)
            group.append(witness)
            clocks.append(clock)
            starts.append(times)
            weights.append(weight)
            ends = [t+e["ns"] for e,t in zip(clock["nodes"], times, strict=True) if e["kind"] == "done"]
            rows.append({"history": [[k,s] for k,s in key], "bits": list(flags), "dataReadyNs": max(ends, default=0)})
        cases.append(group)
    if len(rows) != len(refs) or set(pool) != {h for ref in refs for h in ref.values()}:
        raise ValueError("unused native programs or branches in retry bank")
    timing = _receipt({"cases": clocks}, NATIVE_CLOCK, cached["timing"] if cached is not None else None, compiler)
    if [x["starts"] for x in timing["cases"]] != starts:
        raise ValueError("retry bank has an invalid physical clock")
    inputs = {"attemptLimit": cap, "goodFractions": [list(good.as_integer_ratio())]*2, "histories": cases}
    proofs = _receipt(inputs, HERALD_CHANNEL, cached["semantics"] if cached is not None else None, compiler)
    if proofs["theorem"] != "QCCD.Distributed.HeraldChannel.successful_channel":
        raise ValueError("missing successful-channel theorem")
    outcome = {"semantics": proofs, "timing": timing, "branches": rows}
    witnesses = [w for group in cases for w in group]
    if clock_model == "device":
        calibrated = _receipt({"cases": witnesses}, DEVICE_SCHEDULE,
                              cached["deviceSchedule"] if cached is not None else None, compiler)
        counts = [sum(len(e["execution"]["instructions"]) for e in w["endpoints"]) for w in witnesses]
        if (calibrated["predicate"] != "QCCD.Distributed.DeviceSchedule.Scheduled" or
                calibrated["instructions"] != counts):
            raise ValueError("device schedule does not cover every native instruction")
        outcome["deviceSchedule"] = calibrated
        if bank.get("checkRetiming") or bank.get("checkNetworkRetiming") or require_retiming:
            outcome["deviceRetiming"] = timing_ranges(witnesses, compiler,
                cached.get("deviceRetiming") if cached else None, required=require_retiming)
        if bank.get("checkNetworkRetiming") or require_retiming:
            network = _receipt({"cases": witnesses}, NETWORK_RETIMING,
                               cached.get("networkRetiming") if cached else None, compiler)
            expected = [{"modules": [ep["hardware"]["module"] for ep in w["endpoints"]],
                         "factoryJobs": [e["job"] for e in w["clock"]["nodes"] if e["kind"] == "factory"],
                         "commands": len(w["clock"]["nodes"])} for w in witnesses]
            if (network["theorem"] != "QCCD.Distributed.NetworkRetiming.compiled_clock" or
                    network.get("protocolTheorem") != "QCCD.Distributed.ProtocolTiming.admitted_order" or
                    len(network["cases"]) != len(expected)):
                raise ValueError("the network retiming proof differs from the scheduled endpoints")
            for case, binding in zip(network["cases"], expected, strict=True):
                count = case.get("prerequisites")
                if (not natural(count) or bool(count) != bool(binding["factoryJobs"]) or
                        case != dict(binding, prerequisites=count)):
                    raise ValueError("the network retiming proof differs from the scheduled endpoints")
            outcome["networkRetiming"] = network
    if (cached is None or require_retiming) and (clock_model == "device" or "endpoints" in base["machine"]):
        check_declared_devices(base, witnesses)
    if "endpoints" in base["machine"]:
        routes = _receipt({"sourceRun": base, "cases": witnesses}, LAYOUT_NETWORK,
                          cached["routes"] if cached is not None else None, compiler)
        if (routes["theorem"] != "QCCD.Distributed.RoutedHandoff.routed_delivery_sound" or
                [r["roundTrips"] for r in routes["cases"]] != [2*proofs["remoteCalls"]]*len(rows)):
            raise ValueError("retry schedules lack complete physical round trips")
        outcome["routes"] = routes
    remote = sum(job["prep"] is not None for job in base["jobs"])
    success = (1-(1-rate)**cap)**remote
    if (proofs["remoteCalls"] != remote or Fraction(*proofs["success"]) != success
            or Fraction(*proofs["timeout"]) != 1-success or proofs["histories"] != len(cases)):
        raise ValueError("native law disagrees with independent bounded-retry probabilities")
    if len(base["machine"]["homes"]) <= MAX_REFERENCE_DATA:
        masses = []
        for row, w, cert, weight in zip(rows, witnesses, proofs["cases"], weights, strict=True):
            validate_instrument(w["circuit"], cert)
            replay = simulate_network(w["circuit"], cert)
            row["replay"] = replay
            masses.append(float(weight)*replay["branchProbability"])
        outcome["simulatedSuccess"] = math.fsum(masses)
        if not math.isclose(outcome["simulatedSuccess"], float(success), rel_tol=1e-10):
            raise ValueError("weighted pulse simulation disagrees with the successful channel")
    else:
        for w, cert in zip(witnesses, proofs["cases"], strict=True):
            validate_instrument(w["circuit"], cert)
    if links is not None:
        outcome["design"] = design_study(inputs, links, rows, trials, seed, compiler, saved_design, budget)
    return outcome


def assemble_bank(base, folder, *, cap, seed=1, limit=256, flight_ns=DEFAULT_FLIGHT_NS):
    cases = [branch for _, run in history_runs(base, cap, seed, limit) for _, branch in feedback_runs(run)]
    programs = compile_branch_programs(cases, folder, base["machine"].get("endpointRouting", "greedy-first"))
    bank = {"sourceRun": base, "attemptLimit": cap, "seed": seed, "flightNs": flight_ns,
            "modulePrograms": programs["pool"], "branches": programs["bindings"]}
    if "feedbackPlacement" in programs:
        bank["feedbackPlacement"] = programs["feedbackPlacement"]
    return bank


def compile_bank(base, destination, *, cap, seed=1, limit=256, flight_ns=DEFAULT_FLIGHT_NS, clock_model="studio",
                 require_retiming=False):
    from ..cert.toolchain import find

    destination = Path(destination)
    if require_retiming and clock_model != "device":
        raise ValueError("device retiming requires --clock device")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as scratch:
        bank = assemble_bank(base, scratch, cap=cap, seed=seed, limit=limit, flight_ns=flight_ns)
        if clock_model != "studio":
            bank["clockModel"] = clock_model
        if clock_model == "device":
            bank["checkRetiming"] = True
            bank["checkNetworkRetiming"] = True
        with verification_session():
            result = evaluate(bank, find().fingerprint(), require_retiming=require_retiming)
        stage = Path(scratch)/"bank.zip"
        with ZipFile(stage, "w", compression=ZIP_DEFLATED) as z:
            z.writestr("bank.json", run_bytes(bank))
            z.writestr("results.json", run_bytes(result))
        stage.replace(destination)
    return result


def read_bank(path, compiler, *, recheck=False, links=None, trials=0, seed=1, saved_design=None, budget=None,
              require_retiming=False):
    with ZipFile(path) as z:
        bank, saved = (json.loads(z.read(k)) for k in ("bank.json", "results.json"))
    cached = None if recheck else saved
    legacy_network = saved.get("networkRetiming", {}).get("checker_sha256") in {PRE_PROTOCOL_TIMING_HASH, *PRIOR_CLOCK_ROWS}
    if legacy_network and cached is not None:
        cached = {k: v for k, v in cached.items() if k != "networkRetiming"}
    if require_retiming and cached is not None:
        # Rebuild the universal proof even for an archive containing a claimed success.
        cached = {k: v for k, v in cached.items() if k not in ("deviceRetiming", "networkRetiming")}
    with verification_session():
        result = evaluate(bank, compiler, cached=cached, links=links, trials=trials,
                          seed=seed, saved_design=None if recheck else saved_design, budget=budget,
                          require_retiming=require_retiming)
    # Device programs and receipts are exact. Statevector overlaps may differ by
    # rounding across BLAS implementations and Python builds.
    def exact_fields(doc):
        return {**doc, "branches": [{k:v for k,v in row.items() if k != "replay"} for row in doc["branches"]],
                "simulatedSuccess": "simulatedSuccess" in doc}

    extra = {"design"}
    if legacy_network:
        fresh = result.get("networkRetiming")
        if fresh is None or not receipt_matches(saved["networkRetiming"], fresh, NETWORK_RETIMING):
            raise ValueError("legacy network retiming receipt differs from replay")
        saved = dict(saved, networkRetiming=fresh)
    if require_retiming and not bank.get("checkRetiming") and "deviceRetiming" not in saved:
        extra.add("deviceRetiming")  # A newly requested proof on a pre-retiming archive.
    if require_retiming and not bank.get("checkNetworkRetiming") and "networkRetiming" not in saved:
        extra.add("networkRetiming")
    if exact_fields({k:v for k,v in result.items() if k not in extra}) != exact_fields(saved):
        raise ValueError("retry bank disagrees with replay")
    for a,b in zip(result["branches"], saved["branches"], strict=True):
        left, right = a.get("replay", {}), b.get("replay", {})
        if (left.keys() != right.keys() or left.get("readouts") != right.get("readouts")
                or any(not math.isclose(left[k], right[k], rel_tol=1e-10)
                       for k in left if k != "readouts")):
            raise ValueError("retry branch simulation differs from the native record")
    if "simulatedSuccess" in result and not math.isclose(result["simulatedSuccess"], saved["simulatedSuccess"], rel_tol=1e-10):
        raise ValueError("successful output probability differs from pulse simulation")
    return bank, result
