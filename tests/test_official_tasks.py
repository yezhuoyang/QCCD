"""Goal 3 as shared tasks on the official service (docs/goal3-tasks.md, qccd/official/campaigns.py).

A campaign of two small fake cases: claims hand out seeds, results are checked against the kit
and the claim and kept either way, accepted results pool into rates with Wilson intervals, and a
case is finished only with two contributors and its target -- or disputed when one disagrees.
Grants are signed with the site's own scheme (`sign_grant`), keys come from the real sign-in flow."""

from __future__ import annotations

import copy
import hashlib
import json
import time

import pytest

pytest.importorskip("fastapi")

from qccd.official import campaigns as C  # noqa: E402
from qccd.official.accounts import sign_grant  # noqa: E402
from qccd.official.service import OfficialError, OfficialService, create_app  # noqa: E402
from qccd.qec.decode import per_round, wilson  # noqa: E402
from qccd.workspace.tasks import RELEASES_DIR  # noqa: E402

SECRET = "t" * 40
STIM_A, STIM_B = "a" * 64, "b" * 64
KIT_BYTES = b"PK-not-really-a-zip: the server only hashes and serves it"


def case(code, point, stim, *, shard=100, max_shots=1000, errors=100, decoder="pymatching", rounds=3):
    return {"id": f"{code}/{point}", "code": code, "family": "Grid", "point": point,
            "release": f"goal3_{code}_mem@1", "rounds": rounds, "ions": 17, "T_round_ms": 38.2,
            "rule_set": "grid-deck", "rules_failed": [],
            "decoder": {"name": decoder, "label": "test decoder", "config": {}},
            "stim_sha256": stim,
            "kit": {"url": f"kits/{code}/{point}.zip", "sha256": hashlib.sha256(KIT_BYTES).hexdigest(),
                    "bytes": len(KIT_BYTES)},
            "target": {"errors": errors, "max_shots": max_shots, "shard_shots": shard, "min_contributors": 2}}


MANIFEST = {"schema": "qccd.goal3_campaign.v1", "id": "goal3-test@1", "title": "Goal 3, a test run",
            "created": "2026-11-30", "source": {"repository": "https://example.org/qccd", "commit": "0" * 40},
            "model": {"noise": "qccd-noise@3", "physics": "qccd-physics@3", "speed_m_s": 4.0, "gate_set": "ms"},
            "seed_base": 20261130,
            "cases": [case("surface3", "grid4x4", STIM_A),
                      case("bb72", "ring6", STIM_B, shard=1000, max_shots=10000, decoder="bposd")]}
BASE = 20261130 * 1_000_000


def grant(purpose="tasks", sub="7", name="Ada Lovelace"):
    now = time.time()
    return sign_grant({"v": 1, "aud": "qccd-official", "sub": sub, "name": name, "purpose": purpose,
                       "code": None, "iat": now, "exp": now + 300, "jti": "x"}, SECRET.encode())


@pytest.fixture
def svc(tmp_path, monkeypatch):
    monkeypatch.setenv("QCCD_ACCOUNT_SECRET", SECRET)
    s = OfficialService(f"sqlite:///{tmp_path / 'o.db'}", RELEASES_DIR, tmp_path / "artifacts",
                        kits_dir=tmp_path / "kits")
    s.add_campaign(copy.deepcopy(MANIFEST))
    return s


@pytest.fixture
def client(svc):
    from starlette.testclient import TestClient
    return TestClient(create_app(svc))


def key(svc, sub="7", name="Ada Lovelace") -> dict:
    """An account key, through the real sign-in flow (accounts.py): the Authorization header."""
    from qccd.official.accounts import sign_grant as sg
    link = svc.start_link("QCCD workspace on test-box", "10.0.0.1")
    now = time.time()
    svc.approve_link(link["code"], sg({"v": 1, "aud": "qccd-official", "sub": sub, "name": name, "purpose": "link",
                                       "code": link["code"], "iat": now, "exp": now + 300, "jti": "y"},
                                      SECRET.encode()))
    tok = svc.collect_link(link["code"], link["poll_secret"])["token"]
    return {"Authorization": f"Bearer {tok}"}


def result(claim, *, errors=9, **over):
    r = {"schema": "qccd.goal3_result.v1", "campaign": claim["campaign"], "case": claim["case"],
         "stim_sha256": claim["stim_sha256"], "seed": claim["seed"], "shots": claim["shots"], "errors": errors,
         "decoder": {"name": claim["decoder"]["name"], "config": {}},
         "versions": {"python": "3.14.0", "stim": "1.15.0"}, "seconds": 1.0, "platform": "test"}
    r.update(over)
    return r


def claim(client, hdr, case=None, **body):
    r = client.post("/v1/campaigns/goal3-test@1/claim", headers=hdr, json={**({"case": case} if case else {}), **body})
    assert r.status_code == 200, r.text
    return r.json()


def submit(client, hdr, res, **body):
    r = client.post("/v1/campaigns/goal3-test@1/results", headers=hdr, json={"result": res, **body})
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------------------------------------------- the operator

def test_a_campaign_is_checked_loaded_once_and_never_changed(svc, tmp_path):
    again = svc.add_campaign(copy.deepcopy(MANIFEST))
    assert again["added"] is False and again["cases"] == 2
    changed = copy.deepcopy(MANIFEST)
    changed["cases"][0]["target"]["errors"] = 50
    with pytest.raises(OfficialError) as e:
        svc.add_campaign(changed)
    assert e.value.code == "campaign_exists"
    bad = [({"schema": "x"}, "schema"),
           ({"seed_base": -1}, "seed_base"),
           ({"cases": []}, "cases"),
           ({"cases": [{**MANIFEST["cases"][0], "rules_failed": ["R22"]}]}, "holds every rule"),
           ({"cases": [{**MANIFEST["cases"][0], "id": "x/y"}]}, "<code>/<point>"),
           ({"cases": [MANIFEST["cases"][0], MANIFEST["cases"][0]]}, "twice"),
           ({"cases": [{**MANIFEST["cases"][0], "stim_sha256": "nothex"}]}, "stim_sha256"),
           ({"cases": [{**MANIFEST["cases"][0], "kit": {**MANIFEST["cases"][0]["kit"], "url": "../../etc/x.zip"}}]},
            "relative"),
           ({"cases": [{**MANIFEST["cases"][0],
                        "target": {**MANIFEST["cases"][0]["target"], "min_contributors": 1}}]}, "at least 2")]
    for patch, words in bad:
        with pytest.raises(OfficialError) as e:
            svc.add_campaign({**copy.deepcopy(MANIFEST), "id": "other@1", **patch})
        assert e.value.code == "bad_manifest" and words in str(e.value), (patch, str(e.value))
    # the operator's command: the same refusal, and a new campaign loads
    from qccd.official.service import main
    db = svc.db.url
    p = tmp_path / "m.json"
    p.write_text(json.dumps(changed))
    args = ["--db", db, "--artifacts", str(tmp_path / "artifacts"), "--kits", str(tmp_path / "kits")]
    assert main(["add-campaign", str(p), *args]) == 1
    p.write_text(json.dumps({**changed, "id": "goal3-test@2"}))
    assert main(["add-campaign", str(p), *args]) == 0
    assert {c["id"] for c in svc.campaigns()["campaigns"]} == {"goal3-test@1", "goal3-test@2"}


# ---------------------------------------------------------------------- reading is open

def test_every_get_route_is_open(client):
    r = client.get("/v1/campaigns").json()["campaigns"]
    assert r[0]["id"] == "goal3-test@1" and r[0]["counts"] == {"finished": 0, "unfinished": 2, "disputed": 0}
    c = client.get("/v1/campaigns/goal3-test@1").json()
    assert c["manifest"] == MANIFEST and [x["status"] for x in c["cases"]] == ["unfinished", "unfinished"]
    one = client.get("/v1/campaigns/goal3-test@1/cases/surface3/grid4x4").json()
    assert one["case"]["id"] == "surface3/grid4x4" and one["results"] == [] and one["shots"] == 0
    assert client.get("/v1/campaigns/goal3-test@1/cases/surface3/nope").status_code == 404
    assert client.get("/v1/campaigns/nope").status_code == 404
    assert client.get("/v1/campaigns/goal3-test@1/results").json()["total"] == 0


def test_writing_needs_a_key_an_operator_token_or_a_tasks_grant(svc, client):
    assert client.post("/v1/campaigns/goal3-test@1/claim", json={}).status_code == 401
    for purpose in ("link", "manage"):
        r = client.post("/v1/campaigns/goal3-test@1/claim", json={"grant": grant(purpose)})
        assert r.status_code == 403 and r.json()["error"]["code"] == "bad_grant"
    c = claim(client, {}, grant=grant())                                   # the browser
    assert c["by"] == "Ada Lovelace" and c["seed"] == BASE + 0
    rec = submit(client, {}, result(c), grant=grant())
    assert rec["status"] == "accepted" and rec["by"] == "Ada Lovelace"
    # the same person through a workspace key: the claim is theirs whichever door they use
    hdr = key(svc)
    c2 = claim(client, hdr, "surface3/grid4x4")
    assert submit(client, {}, result(c2), grant=grant())["status"] == "accepted"
    # an operator's token claims and submits too, credited to its own name
    tok = svc.create_uploader("operator-box")
    c3 = claim(client, {"Authorization": f"Bearer {tok}"}, "surface3/grid4x4")
    rec = submit(client, {"Authorization": f"Bearer {tok}"}, result(c3))
    assert rec["status"] == "accepted" and rec["by"] == "operator-box"
    assert client.post("/v1/campaigns/goal3-test@1/claim", headers={"Authorization": "Bearer nope"},
                       json={}).status_code == 401


# ---------------------------------------------------------------------- acceptance

def test_a_result_is_accepted_only_against_its_kit_and_its_claim_and_every_one_is_kept(svc, client):
    ada, bob = key(svc), key(svc, sub="8", name="Bob Babbage")
    c = claim(client, ada, "surface3/grid4x4")
    assert (c["seed"], c["shots"]) == (BASE + 0, 100) and c["expires"] - time.time() > 23.9 * 3600
    assert c["kit"]["download"] == "/v1/campaigns/goal3-test@1/kits/surface3/grid4x4.zip"
    assert c["command"] == f"python run.py --seed {BASE} --shots 100 --result result.json"
    wrong = [(result(c, stim_sha256="c" * 64), "another circuit"),
             (result(c, shots=99), "not the claim's"),
             (result(c, decoder={"name": "bposd"}), "not the case's"),
             (result(c, errors=101), "between 0 and"),
             (result(c, seed=BASE + 999), "not claimed by you"),
             (result(c, schema="qccd.goal3_result.v0"), "schema")]
    for res, why in wrong:
        rec = submit(client, ada, res)
        assert rec["status"] == "rejected" and why in rec["reason"], (why, rec)
    # someone else cannot use Ada's seed
    rec = submit(client, bob, result(c))
    assert rec["status"] == "rejected" and "not claimed by you" in rec["reason"] and rec["by"] == "Bob Babbage"
    # a rejection does not spend the seed; the right result is accepted, once
    assert submit(client, ada, result(c))["status"] == "accepted"
    rec = submit(client, ada, result(c))
    assert rec["status"] == "rejected" and "already used" in rec["reason"]
    # the record: every result, in order, with why
    one = client.get("/v1/campaigns/goal3-test@1/cases/surface3/grid4x4").json()
    st = [(r["status"], r["by"]) for r in one["results"]]
    assert len(st) == 9 and st.count(("accepted", "Ada Lovelace")) == 1
    assert all(r["reasons"] for r in one["results"] if r["status"] == "rejected")
    assert one["shots"] == 100 and one["errors"] == 9 and one["accepted"] == 1
    # a result naming another campaign or a case it does not have is kept too, in the campaign's list
    rec = submit(client, ada, result(c, case="surface3/elsewhere"))
    assert rec["status"] == "rejected" and "no case" in rec["reason"]
    assert client.get("/v1/campaigns/goal3-test@1/results").json()["total"] == 10


def test_pooled_rates_are_wilsons_and_finished_needs_two_people_and_the_target(svc, client):
    ada, bob = key(svc), key(svc, sub="8", name="Bob Babbage")
    url = "/v1/campaigns/goal3-test@1/cases/surface3/grid4x4"
    errs = [30, 28, 35, 31]                       # target 100 errors: Ada alone reaches 124
    for e in errs:
        submit(client, ada, result(claim(client, ada, "surface3/grid4x4"), errors=e))
    one = client.get(url).json()
    assert one["errors"] == 124 and one["shots"] == 400 and one["progress"]["target_reached"]
    assert one["status"] == "unfinished" and one["contributors"] == ["Ada Lovelace"]   # one person is not enough
    rec = submit(client, bob, result(claim(client, bob, "surface3/grid4x4"), errors=29))
    assert rec["case_status"]["status"] == "finished"
    one = client.get(url).json()
    E, S = 153, 500
    lo, hi = wilson(E, S)
    assert (one["errors"], one["shots"]) == (E, S) and one["status"] == "finished"
    assert one["rate"]["per_shot"] == pytest.approx(E / S)
    assert (one["rate"]["lo"], one["rate"]["hi"]) == pytest.approx((lo, hi))
    assert one["rate"]["per_round"] == pytest.approx(per_round(E / S, 3))
    assert (one["rate"]["per_round_lo"], one["rate"]["per_round_hi"]) == pytest.approx((per_round(lo, 3),
                                                                                       per_round(hi, 3)))
    assert one["contributors"] == ["Ada Lovelace", "Bob Babbage"]
    assert {r["agreement"] for r in one["results"]} == {"agrees"}
    # a finished case takes no more claims
    r = client.post("/v1/campaigns/goal3-test@1/claim", headers=bob, json={"case": "surface3/grid4x4"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "case_finished"
    camp = client.get("/v1/campaigns").json()["campaigns"][0]
    assert camp["counts"] == {"finished": 1, "unfinished": 1, "disputed": 0}


def test_a_result_that_disagrees_makes_the_case_disputed_and_nothing_is_deleted(svc, client):
    ada, bob = key(svc), key(svc, sub="8", name="Bob Babbage")
    a = submit(client, ada, result(claim(client, ada, "bb72/ring6"), errors=100))      # 100 errors in 1000
    assert a["status"] == "accepted" and a["agreement"] == "untested"                 # nothing to compare with
    b = submit(client, bob, result(claim(client, bob, "bb72/ring6"), errors=0))        # 0 in 1000: impossible
    assert b["status"] == "accepted" and b["agreement"] == "disagrees"
    one = client.get("/v1/campaigns/goal3-test@1/cases/bb72/ring6").json()
    assert one["status"] == "disputed" and set(one["disagreeing"]) == {a["id"], b["id"]}
    assert len(one["results"]) == 2 and one["errors"] == 100
    assert client.get("/v1/campaigns").json()["campaigns"][0]["counts"]["disputed"] == 1


# ---------------------------------------------------------------------- claims

def test_seeds_are_the_cases_nth_shard_and_the_next_task_spreads_the_work(svc, client, monkeypatch):
    ada, bob = key(svc), key(svc, sub="8", name="Bob Babbage")
    first = claim(client, ada)                    # both cases are empty: the first in the manifest
    assert first["case"] == "surface3/grid4x4" and first["seed"] == BASE + 0
    second = claim(client, ada)                   # never one Ada holds an open claim on
    assert second["case"] == "bb72/ring6" and second["seed"] == BASE + 0
    r = client.post("/v1/campaigns/goal3-test@1/claim", headers=ada, json={})
    assert r.status_code == 409 and r.json()["error"]["code"] == "nothing_to_claim"
    # Bob is sent where fewest people are working: both cases have Ada; then the fewest shots
    submit(client, ada, result(first, errors=1))
    b = claim(client, bob)
    assert b["case"] == "surface3/grid4x4" and b["seed"] == BASE + 1
    # limits per person
    monkeypatch.setattr(C, "MAX_OPEN_CLAIMS", 2)
    claim(client, bob, "bb72/ring6")
    r = client.post("/v1/campaigns/goal3-test@1/claim", headers=bob, json={"case": "bb72/ring6"})
    assert r.status_code == 429


def test_the_kit_is_served_only_when_it_is_the_manifests(svc, client, tmp_path):
    url = "/v1/campaigns/goal3-test@1/kits/surface3/grid4x4.zip"
    assert client.get(url).json()["error"]["code"] == "no_kit"
    p = tmp_path / "kits" / "goal3-test@1" / "surface3" / "grid4x4.zip"
    p.parent.mkdir(parents=True)
    p.write_bytes(b"something else")
    assert client.get(url).status_code == 409
    p.write_bytes(KIT_BYTES)
    r = client.get(url)
    assert r.status_code == 200 and r.content == KIT_BYTES
    assert client.get("/v1/campaigns/goal3-test@1/kits/surface3/other.zip").status_code == 404
