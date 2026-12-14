from copy import deepcopy
from itertools import product
import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from qccd.distributed.admission import POLICY_COMPARISON, certify, verification_session
from qccd.distributed.continuous import price_order
from qccd.distributed.design_selection import replay_bounds
from qccd.distributed.policy_selection import branch_plan, policy_input


@verification_session()
def test_installed_clock_binds_readouts_resources_and_relay_job_names():
    from qccd.distributed.admission import CONTROLLER_CLOCK
    from qccd.distributed.policy_selection import clock_binding_input

    assets = Path(__file__).resolve().parents[1] / "qccd/site/compiled/distributed"
    result = json.loads((assets / "feedback-selection.json").read_bytes())
    design = result["designs"][0]
    with ZipFile(assets / design["archive"]) as bank:
        run = json.loads(bank.read("bank.json"))["run"]
    policy = result["comparisonInput"]["policies"][0]
    query = clock_binding_input(policy, result["requests"], 0, design["clockBinding"]["traces"], run)
    assert certify(query, checker=CONTROLLER_CLOCK) == design["clockBinding"]["agreement"]
    # A relay can have a different physical job index on each contender.
    query["policy"]["jobs"] = query["ids"] = [17]
    for plan in policy["plans"]:
        for node in plan:
            if node["kind"] == "factory":
                node["job"] = 17
    assert certify(query, checker=CONTROLLER_CLOCK)["jobs"] == [[2, 17]]
    swapped = deepcopy(query)
    swapped["traces"][0], swapped["traces"][1] = swapped["traces"][1], swapped["traces"][0]
    with pytest.raises(ValueError, match="feedback outcomes"):
        certify(swapped, checker=CONTROLLER_CLOCK)
    changed = deepcopy(query)
    changed["policy"]["plans"][0][0]["locks"].append("phantom-lock")
    with pytest.raises(ValueError, match="comparison clock differs"):
        certify(changed, checker=CONTROLLER_CLOCK)


def clock(job, work, cleanup=0):
    return [dict(key="pair", kind="factory", ns=1, job=job, parents=[], locks=[]),
            dict(key="ready", kind="done", ns=work, job=None, parents=["pair"], locks=[]),
            dict(key="clear", kind="reset", ns=cleanup, job=None, parents=["ready"], locks=[])]


@verification_session()
def test_precommitted_policy_matches_all_feedback_and_durations():
    # The first two machines each win four branches. The third can commit before feedback.
    options = [dict(jobs=[0], plans=[clock(0, a), clock(0, b)], branches=[0]*4 + [1]*4)
               for a, b in ((1, 9), (9, 1), (5, 5))]
    intervals = [dict(job=0, low=1, high=4)]
    result = certify(dict(policies=options, intervals=intervals), checker=POLICY_COMPARISON)
    assert result["dataReady"]["selected"] == 2
    assert [r["maxDelayNs"] for r in result["dataReady"]["rows"]] == [8, 8, 4]
    replay_bounds(options, intervals, result, branch_plan=branch_plan)
    # This controller observes a different request. Only shared logical outcomes are coupled.
    options.append(dict(jobs=[2], plans=[clock(2, 1, 5), clock(2, 8, 0)], branches=[0, 1]*4))
    intervals.append(dict(job=2, low=2, high=5))
    result = certify(dict(policies=options, intervals=intervals), checker=POLICY_COMPARISON)
    replay_bounds(options, intervals, result, branch_plan=branch_plan)
    bounds = [[[0] * len(options) for _ in options] for _ in range(2)]
    for flags in product((False, True), repeat=6):
        picks = [k for k, value in zip([0, 1, 2, 6, 7, 8], flags, strict=True) if value]
        for x, y in product(range(1, 5), range(2, 6)):
            costs = [price_order([dict(n, ns={0: x, 2: y}[n["job"]]) if n["kind"] == "factory" else n
                                  for n in branch_plan(o, picks)], estimate=False)[0] for o in options]
            for metric, times in enumerate(zip(*costs, strict=True)):
                for i, left in enumerate(times):
                    for j, right in enumerate(times):
                        bounds[metric][i][j] = max(bounds[metric][i][j], left-right)
    for metric, name in enumerate(("dataReady", "allReturned")):
        for i, row in enumerate(result[name]["rows"]):
            assert [max(0, w["leftNs"]-w["rightNs"]) for w in row["witnesses"]] == bounds[metric][i]
    broken = deepcopy(options)
    broken[0]["branches"].pop()
    with pytest.raises(ValueError, match="incomplete native controller family"):
        certify(dict(policies=broken, intervals=intervals), checker=POLICY_COMPARISON)


def test_clock_coverage_binds_herald_sign_and_both_readouts():
    src = 'OPENQASM 2.0; include "qelib1.inc"; qreg q[2]; cx q[0],q[1];'
    run = dict(source=src, jobs=[dict(gate=dict(name="CX", wires=[0, 1]), prep={}, negative=False, m1=False, m2=False)])
    ids = {(0, (0, 1), 0): 4}
    rows = [dict(trueKeys=[k for k in range(3) if i & (4 >> k)], plan=clock(0, i)) for i in range(8)]
    policy = policy_input(run, ids, rows)
    assert branch_plan(policy, [12, 14])[1]["ns"] == 5
    rows[0], rows[1] = rows[1], rows[0]
    with pytest.raises(ValueError, match="outcome differs"):
        policy_input(run, ids, rows)
