import json
from copy import deepcopy
from itertools import product
from zipfile import ZipFile

import pytest

from qccd.distributed.admission import NATIVE_OPEN_SERVICE, OPEN_SERVICE, certify, verification_session
from qccd.distributed.continuous import price_order
from qccd.distributed.open_service import replay_open_service


def event(key, kind, ns=0, parents=(), job=None):
    return dict(key=key, kind=kind, ns=ns, parents=list(parents), locks=[], job=job)


@verification_session()
def test_unbounded_waits_return_signed_extrema_and_constructive_rays():
    parallel = [event("a", "factory", job=13), event("b", "factory", job=2),
                event("out", "done", 7, ("a", "b")), event("reset", "reset", 4, ("out",))]
    serial = [event("a", "factory", job=13), event("b", "factory", parents=("a",), job=2),
              event("out", "done", 1, ("b",))]
    packet = dict(plans=[parallel, serial], floors=[dict(job=13, minimumNs=8), dict(job=2, minimumNs=9)],
                  probeNs=10**18)
    receipt = certify(packet, checker=OPEN_SERVICE)
    replay_open_service(packet, receipt)
    for m, objective in enumerate(("dataReady", "allReturned")):
        fwd, rev = (receipt[objective][k] for k in ("firstMinusSecond", "secondMinusFirst"))
        assert fwd["maximumDifferenceNs"] == (-2, 2)[m]
        assert rev["status"] == "unbounded" and rev["leftNs"] - rev["rightNs"] > packet["probeNs"]
        differences = []
        for a, b in product(range(8, 20), range(9, 23)):
            d = {13: a, 2: b}
            finishes = [price_order([dict(e, ns=d[e["job"]]) if e["kind"] == "factory" else e
                                     for e in plan], estimate=False)[0][m] for plan in packet["plans"]]
            differences.append(finishes[0] - finishes[1])
        assert max(differences) == fwd["maximumDifferenceNs"]
    altered = deepcopy(receipt)
    altered["dataReady"]["firstMinusSecond"]["maximumDifferenceNs"] = 0
    with pytest.raises(ValueError, match="signed timing bound"):
        replay_open_service(packet, altered)
    altered = deepcopy(receipt)
    altered["allReturned"]["secondMinusFirst"]["raisedJobs"].pop()
    with pytest.raises(ValueError, match="unbounded ray"):
        replay_open_service(packet, altered)


@verification_session()
def test_empty_request_sets_and_unused_floors():
    packet = dict(plans=[[], [event("f", "done", 12)]], floors=[], probeNs=0)
    result = certify(packet, checker=OPEN_SERVICE)
    replay_open_service(packet, result)
    assert result["dataReady"]["firstMinusSecond"]["maximumDifferenceNs"] == -12
    assert result["dataReady"]["secondMinusFirst"]["maximumDifferenceNs"] == 12
    with pytest.raises(ValueError, match="service floors"):
        certify(dict(packet, floors=[dict(job=0, minimumNs=0)]), checker=OPEN_SERVICE)


@verification_session()
def test_different_lowerings_can_both_have_unbounded_loss():
    plans = [[event("pair", "factory", job=j), event("out", "done", parents=("pair",))] for j in (19, 41)]
    packet = dict(plans=plans, floors=[dict(job=19, minimumNs=0), dict(job=41, minimumNs=200)], probeNs=5000)
    receipt = certify(packet, checker=OPEN_SERVICE)
    replay_open_service(packet, receipt)
    for direction, job in (("firstMinusSecond", 19), ("secondMinusFirst", 41)):
        row = receipt["dataReady"][direction]
        assert row["status"] == "unbounded" and row["raisedJobs"] == [job]


@verification_session()
def test_ladder_bound_is_bound_to_native_code_and_matching_requests():
    from qccd.distributed.controller_bundle import check_open_service_archive
    from qccd.site.distributed_dual_loop import ASSETS, LADDER_PROOF

    with ZipFile(ASSETS / LADDER_PROOF) as archive:
        packet, receipt, samples = (json.loads(archive.read(name)) for name in
                                    ("witness.json", "receipt.json", "simulations.json"))
        with pytest.raises(ValueError, match="archive differs"):
            check_open_service_archive(packet, 0, archive.read("designs/1.zip"))
    assert certify(packet, checker=NATIVE_OPEN_SERVICE) == receipt
    loss = receipt["dataReady"]["firstMinusSecond"]
    assert (loss["maximumDifferenceNs"], loss["leftNs"], loss["rightNs"]) == (370000, 18650001, 18280001)
    assert receipt["dataReady"]["secondMinusFirst"]["status"] == "unbounded"
    assert [sample[0]["dataReadyNs"] for sample in samples] == [loss["leftNs"], loss["rightNs"]]
    assert all(s["processFidelity"] > 1 - 1e-10 for rows in samples for s in rows)
    changed = deepcopy(packet)
    gate = next(n for n in changed["plans"][0] if n["kind"] != "factory" and n["ns"] > 0)
    gate["ns"] += 1
    with pytest.raises(ValueError, match="installed controller"):
        certify(changed, checker=NATIVE_OPEN_SERVICE)
    wrong = deepcopy(packet)
    first, second = wrong["mappings"][0][:2]
    first[1], second[1] = second[1], first[1]
    with pytest.raises(ValueError, match="source gate"):
        certify(wrong, checker=NATIVE_OPEN_SERVICE)
