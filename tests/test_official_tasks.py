"""Goal 3 as shared tasks on the official service (docs/goal3-tasks.md, qccd/official/campaigns.py).

A campaign of two small fake cases, one with an ms and an rzz circuit, one from before gate sets:
claims hand out seeds (one sequence per case), results are checked against the gate set's circuit,
the claim and the declared decoder, and kept either way; accepted results pool PER VARIANT (gate
set, decoder, version, config) into rates with Wilson intervals; a variant is finished only with
two contributors and its target, or disputed when one disagrees.  A decoder the project does not
ship carries its source, which is kept (never run) and packed into the variant's reproduction zip.
Grants are signed with the site's own scheme (`sign_grant`), keys come from the real sign-in flow."""

from __future__ import annotations

import copy
import hashlib
import io
import json
import time
import zipfile

import pytest

pytest.importorskip("fastapi")

from qccd.official import campaigns as C  # noqa: E402
from qccd.official.accounts import sign_grant  # noqa: E402
from qccd.official.service import OfficialError, OfficialService, create_app  # noqa: E402
from qccd.qec.decode import per_round, wilson  # noqa: E402
from qccd.workspace.tasks import RELEASES_DIR  # noqa: E402

SECRET = "t" * 40
STIM_A, STIM_A_RZZ, STIM_B = "a" * 64, "d" * 64, "b" * 64


def kit_bytes(tag: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("run.py", "print('the kit')\n")
        z.writestr("circuit.stim", f"# {tag}\n")
        z.writestr("requirements.txt", "stim==1.15.0\n")
    return buf.getvalue()


KITS = {"kits/surface3/grid4x4.zip": kit_bytes("a ms"), "kits/surface3/grid4x4-rzz.zip": kit_bytes("a rzz"),
        "kits/bb72/ring6.zip": kit_bytes("b")}


def kit(url):
    return {"url": url, "sha256": hashlib.sha256(KITS[url]).hexdigest(), "bytes": len(KITS[url])}


def case(code, point, *, shard=100, max_shots=1000, errors=100, decoder="pymatching", rounds=3):
    return {"id": f"{code}/{point}", "code": code, "family": "Grid", "point": point,
            "release": f"goal3_{code}_mem@1", "rounds": rounds, "ions": 17, "T_round_ms": 38.2,
            "rule_set": "grid-deck", "rules_failed": [],
            "decoder": {"name": decoder, "label": "test decoder", "config": {}},
            "target": {"errors": errors, "max_shots": max_shots, "shard_shots": shard, "min_contributors": 2}}


A = {**case("surface3", "grid4x4"),
     "gate_sets": {"ms": {"stim_sha256": STIM_A, "kit": kit("kits/surface3/grid4x4.zip")},
                   "rzz": {"stim_sha256": STIM_A_RZZ, "kit": kit("kits/surface3/grid4x4-rzz.zip")}}}
B = {**case("bb72", "ring6", shard=1000, max_shots=10000, decoder="bposd"),       # written before gate sets
     "stim_sha256": STIM_B, "kit": kit("kits/bb72/ring6.zip"),
     "gate_sets_refused": {"rzz": "the ring's junctions are compiled for MS only"}}
MANIFEST = {"schema": "qccd.goal3_campaign.v1", "id": "goal3-test@1", "title": "Goal 3, a test run",
            "created": "2026-11-30", "source": {"repository": "https://example.org/qccd", "commit": "0" * 40},
            "model": {"noise": "qccd-noise@3", "physics": "qccd-physics@3", "speed_m_s": 4.0, "gate_set": "ms"},
            "seed_base": 20261130, "cases": [A, B]}
BASE = 20261130 * 1_000_000
MY_DECODER = "import numpy as np\n\ndef make(dem):\n    return lambda det: np.zeros((len(det), 1), dtype=bool)\n"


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


def put_kits(tmp_path):
    for url, data in KITS.items():
        p = tmp_path / "kits" / "goal3-test@1" / url[len("kits/"):]
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)


def key(svc, sub="7", name="Ada Lovelace") -> dict:
    """An account key, through the real sign-in flow (accounts.py): the Authorization header."""
    link = svc.start_link("QCCD workspace on test-box", "10.0.0.1")
    now = time.time()
    svc.approve_link(link["code"], sign_grant({"v": 1, "aud": "qccd-official", "sub": sub, "name": name,
                                               "purpose": "link", "code": link["code"], "iat": now, "exp": now + 300,
                                               "jti": "y"}, SECRET.encode()))
    tok = svc.collect_link(link["code"], link["poll_secret"])["token"]
    return {"Authorization": f"Bearer {tok}"}


def result(claim, *, errors=9, decoder=None, **over):
    r = {"schema": "qccd.goal3_result.v1", "campaign": claim["campaign"], "case": claim["case"],
         "stim_sha256": claim["stim_sha256"], "seed": claim["seed"], "shots": claim["shots"], "errors": errors,
         "gate_set": claim["gate_set"],
         "decoder": decoder or {"name": claim["decoder"]["name"], "version": "2.4.0", "config": {}},
         "versions": {"python": "3.14.0", "stim": "1.15.0"}, "seconds": 1.0, "platform": "test"}
    r.update(over)
    return r


def custom(text=MY_DECODER, **over):
    d = {"name": "zero-decoder", "version": "0.1", "config": {"threshold": 3},
         "description": "Predicts no flip, ever: a test of the plumbing.", "url": "https://example.org/zero",
         "source": {"kind": "file", "filename": "zero_decoder.py", "entry": "zero_decoder:make",
                    "sha256": hashlib.sha256(text.encode()).hexdigest(), "text": text}}
    d.update(over)
    return d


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
    a = copy.deepcopy(A)
    bad = [({"schema": "x"}, "schema"),
           ({"seed_base": -1}, "seed_base"),
           ({"cases": []}, "cases"),
           ({"cases": [{**a, "rules_failed": ["R22"]}]}, "holds every rule"),
           ({"cases": [{**a, "id": "x/y"}]}, "<code>/<point>"),
           ({"cases": [a, a]}, "twice"),
           ({"cases": [{**B, "stim_sha256": "nothex"}]}, "stim_sha256"),
           ({"cases": [{**B, "kit": {**B["kit"], "url": "../../etc/x.zip"}}]}, "relative"),
           ({"cases": [{**a, "target": {**a["target"], "min_contributors": 1}}]}, "at least 2"),
           # gate sets: known ones, ms always, each with its circuit and kit, none both offered and refused
           ({"cases": [{**a, "gate_sets": {**a["gate_sets"], "cz": a["gate_sets"]["ms"]}}]}, "the gate sets are"),
           ({"cases": [{**a, "gate_sets": {"rzz": a["gate_sets"]["rzz"]}}]}, "must have ms"),
           ({"cases": [{**a, "gate_sets": {**a["gate_sets"], "rzz": {"kit": a["gate_sets"]["rzz"]["kit"]}}}]},
            "gate set rzz: stim_sha256"),
           ({"cases": [{**a, "gate_sets": {**a["gate_sets"], "rzz": {**a["gate_sets"]["rzz"],
                                                                    "kit": a["gate_sets"]["ms"]["kit"]}}}]},
            "is also"),
           ({"cases": [{**a, "gate_sets_refused": {"rzz": "no"}}]}, "both offered and refused"),
           ({"cases": [{**a, "gate_sets_refused": {"rzz": ""}}]}, "gate_sets_refused"),
           ({"cases": [{**a, "stim_sha256": STIM_B}]}, "must be gate_sets.ms's")]
    for patch, words in bad:
        with pytest.raises(OfficialError) as e:
            svc.add_campaign({**copy.deepcopy(MANIFEST), "id": "other@1", **patch})
        assert e.value.code == "bad_manifest" and words in str(e.value), (patch, str(e.value))
    # the operator's command: the same refusal, and a new campaign loads, naming the kits it lacks
    from qccd.official.service import main
    p = tmp_path / "m.json"
    p.write_text(json.dumps(changed))
    args = ["--db", svc.db.url, "--artifacts", str(tmp_path / "artifacts"), "--kits", str(tmp_path / "kits")]
    assert main(["add-campaign", str(p), *args]) == 1
    p.write_text(json.dumps({**changed, "id": "goal3-test@2"}))
    assert main(["add-campaign", str(p), *args]) == 0
    assert {c["id"] for c in svc.campaigns()["campaigns"]} == {"goal3-test@1", "goal3-test@2"}
    assert svc.missing_kits("goal3-test@2") == ["surface3/grid4x4 ms", "surface3/grid4x4 rzz", "bb72/ring6 ms"]


# ---------------------------------------------------------------------- reading is open

def test_every_get_route_is_open(client):
    r = client.get("/v1/campaigns").json()["campaigns"]
    assert r[0]["id"] == "goal3-test@1" and r[0]["counts"] == {"finished": 0, "unfinished": 2, "disputed": 0}
    assert r[0]["reached"] == 0
    c = client.get("/v1/campaigns/goal3-test@1").json()
    assert c["manifest"] == MANIFEST and [x["status"] for x in c["cases"]] == ["unfinished", "unfinished"]
    assert [x["gate_sets"] for x in c["cases"]] == [["ms", "rzz"], ["ms"]]
    assert c["cases"][1]["gate_sets_refused"] == {"rzz": "the ring's junctions are compiled for MS only"}
    one = client.get("/v1/campaigns/goal3-test@1/cases/surface3/grid4x4").json()
    assert one["case"]["id"] == "surface3/grid4x4" and one["results"] == [] and one["shots"] == 0
    assert one["variants"] == [] and one["reference_vid"] is None
    assert one["reference"] == {"gate_set": "ms", "decoder": {"name": "pymatching", "config": {}, "version": "any"}}
    assert client.get("/v1/campaigns/goal3-test@1/cases/surface3/nope").status_code == 404
    assert client.get("/v1/campaigns/nope").status_code == 404
    assert client.get("/v1/campaigns/goal3-test@1/results").json()["total"] == 0
    assert client.get("/v1/decoder-sources/" + "0" * 64).status_code == 404


def test_writing_needs_a_key_an_operator_token_or_a_tasks_grant(svc, client):
    assert client.post("/v1/campaigns/goal3-test@1/claim", json={}).status_code == 401
    for purpose in ("link", "manage"):
        r = client.post("/v1/campaigns/goal3-test@1/claim", json={"grant": grant(purpose)})
        assert r.status_code == 403 and r.json()["error"]["code"] == "bad_grant"
    c = claim(client, {}, grant=grant())                                   # the browser
    assert c["by"] == "Ada Lovelace" and c["seed"] == BASE + 0 and c["gate_set"] == "ms"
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

def test_a_result_is_accepted_only_against_its_circuit_its_claim_and_its_declared_decoder(svc, client):
    ada, bob = key(svc), key(svc, sub="8", name="Bob Babbage")
    c = claim(client, ada, "surface3/grid4x4")
    assert (c["seed"], c["shots"], c["gate_set"]) == (BASE + 0, 100, "ms") and c["expires"] - time.time() > 23.9 * 3600
    assert c["kit"]["download"] == "/v1/campaigns/goal3-test@1/kits/surface3/grid4x4.zip?gate_set=ms"
    assert c["command"] == f"python run.py --seed {BASE} --shots 100 --result result.json"
    wrong = [(result(c, stim_sha256="c" * 64), "another circuit"),
             (result(c, stim_sha256=STIM_A_RZZ), "not the case's ms circuit"),
             (result(c, shots=99), "not the claim's"),
             (result(c, errors=101), "between 0 and"),
             (result(c, seed=BASE + 999), "not claimed by you"),
             (result(c, schema="qccd.goal3_result.v0"), "schema"),
             (result(c, gate_set=None), "must name its gate_set"),
             (result(c, gate_set="rzz", stim_sha256=STIM_A_RZZ), "claimed for the ms circuit, not rzz"),
             (result(c, decoder={"name": "pymatching", "config": {}}), "version is missing"),
             (result(c, decoder="pymatching"), "declares no decoder"),
             (result(c, decoder={"name": "pymatching", "version": "2.4.0", "config": [1]}), "config must be"),
             (result(c, decoder={**custom(), "source": None}), "must carry its source"),
             (result(c, decoder={**custom(), "description": ""}), "needs a description"),
             (result(c, decoder={**custom(), "url": "javascript:alert(1)"}), "needs a url"),
             (result(c, decoder={**custom(), "source": {**custom()["source"], "sha256": "0" * 64}}),
              "not the SHA-256 of its text"),
             (result(c, decoder={**custom(), "source": {**custom()["source"], "filename": "run.py",
                                                         "entry": "run:make"}}), "kit's own"),
             (result(c, decoder={**custom(), "source": {**custom()["source"], "entry": "other:make"}}),
              "entry must be zero_decoder:<factory>"),
             (result(c, decoder=custom("x" * (C.MAX_SOURCE + 1))), "larger than 1 MB"),
             (result(c, decoder={**custom(), "source": {"kind": "pip", "requirement": "--index-url http://evil x",
                                                         "entry": "x:make"}}), "one pip requirement"),
             (result(c, decoder={**custom(), "source": {"kind": "svn"}}), "pip or file"),
             (result(c, decoder={"name": "pymatching", "version": "2.4.0", "config": {},
                                 "source": custom()["source"]}), "takes no source")]
    for res, why in wrong:
        rec = submit(client, ada, res)
        assert rec["status"] == "rejected" and why in rec["reason"], (why, rec["reason"])
    # someone else cannot use Ada's seed
    rec = submit(client, bob, result(c))
    assert rec["status"] == "rejected" and "not claimed by you" in rec["reason"] and rec["by"] == "Bob Babbage"
    # a rejection does not spend the seed; the right result is accepted, once
    assert submit(client, ada, result(c))["status"] == "accepted"
    rec = submit(client, ada, result(c))
    assert rec["status"] == "rejected" and "already used" in rec["reason"]
    # the record: every result, in order, with who, when, the gate set, the decoder and why
    one = client.get("/v1/campaigns/goal3-test@1/cases/surface3/grid4x4").json()
    st = [(r["status"], r["by"]) for r in one["results"]]
    assert len(st) == len(wrong) + 3 and st.count(("accepted", "Ada Lovelace")) == 1
    assert all(r["reasons"] for r in one["results"] if r["status"] == "rejected")
    ok = next(r for r in one["results"] if r["status"] == "accepted")
    assert ok["gate_set"] == "ms" and ok["decoder"] == {"name": "pymatching", "version": "2.4.0", "config": {}}
    assert ok["at"] > 0 and ok["variant"] == one["reference_vid"]
    big = next(r for r in one["results"] if "larger than 1 MB" in r["reason"] if r["reasons"])
    assert "text" not in json.dumps(big["result"]["decoder"]["source"])       # a file's text is never in a record
    assert one["shots"] == 100 and one["errors"] == 9 and one["accepted"] == 1
    # a result naming a case the campaign does not have is kept too, in the campaign's list
    rec = submit(client, ada, result(c, case="surface3/elsewhere"))
    assert rec["status"] == "rejected" and "no case" in rec["reason"]
    assert client.get("/v1/campaigns/goal3-test@1/results").json()["total"] == len(wrong) + 4


# ---------------------------------------------------------------------- gate sets

def test_a_claim_names_its_gate_set_and_seeds_are_one_sequence_per_case(svc, client, tmp_path):
    put_kits(tmp_path)
    ada = key(svc)
    m = claim(client, ada, "surface3/grid4x4")
    z = claim(client, ada, "surface3/grid4x4", gate_set="rzz")
    assert (m["seed"], z["seed"]) == (BASE, BASE + 1)                       # one sequence across gate sets
    assert z["gate_set"] == "rzz" and z["stim_sha256"] == STIM_A_RZZ
    assert z["kit"]["url"] == "kits/surface3/grid4x4-rzz.zip"
    assert client.get(z["kit"]["download"]).content == KITS["kits/surface3/grid4x4-rzz.zip"]
    assert client.get(m["kit"]["download"]).content == KITS["kits/surface3/grid4x4.zip"]
    r = client.post("/v1/campaigns/goal3-test@1/claim", headers=ada, json={"case": "bb72/ring6", "gate_set": "rzz"})
    assert r.status_code == 409 and "compiled for MS only" in r.json()["error"]["message"]
    r = client.post("/v1/campaigns/goal3-test@1/claim", headers=ada, json={"gate_set": "cz"})
    assert r.status_code == 400
    # the rzz result: its own circuit, its own claim
    rec = submit(client, ada, result(z, stim_sha256=STIM_A))
    assert rec["status"] == "rejected" and "not the case's rzz circuit" in rec["reason"]
    rec = submit(client, ada, result(z))
    assert rec["status"] == "accepted" and rec["gate_set"] == "rzz"
    # without a case, an rzz claim goes only to a case that has an rzz circuit
    bob = key(svc, sub="8", name="Bob Babbage")
    assert claim(client, bob, gate_set="rzz")["case"] == "surface3/grid4x4"


def test_pooling_is_per_variant_and_the_reference_is_ms_with_the_cases_decoder(svc, client):
    ada, bob = key(svc), key(svc, sub="8", name="Bob Babbage")
    url = "/v1/campaigns/goal3-test@1/cases/surface3/grid4x4"
    for e in [30, 28, 35, 31]:                           # target 100 errors: Ada alone reaches 124
        submit(client, ada, result(claim(client, ada, "surface3/grid4x4"), errors=e))
    one = client.get(url).json()
    assert one["errors"] == 124 and one["shots"] == 400 and one["progress"]["target_reached"]
    assert one["status"] == "unfinished" and one["contributors"] == ["Ada Lovelace"]   # one person is not enough
    # but the campaign's list counts it as reached, so a study's bar can show one person's work (the project
    # lead, 2026-12-13: "you should also show the progress change if only one person make submission")
    camp = client.get("/v1/campaigns").json()["campaigns"][0]
    assert camp["counts"] == {"finished": 0, "unfinished": 2, "disputed": 0} and camp["reached"] == 1
    # Bob decodes with BP-OSD: another variant, which does not finish Ada's
    other = {"name": "bposd", "version": "2.4.1", "config": {"osd_order": 7}}
    rec = submit(client, bob, result(claim(client, bob, "surface3/grid4x4"), errors=29, decoder=other))
    assert rec["status"] == "accepted" and rec["variant_status"]["reference"] is False
    assert rec["case_status"]["status"] == "unfinished"
    rec = submit(client, bob, result(claim(client, bob, "surface3/grid4x4"), errors=29))
    assert rec["case_status"]["status"] == "finished" and rec["variant_status"]["reference"] is True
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
    ref, bp = one["variants"]
    assert ref["vid"] == one["reference_vid"] and ref["reference"] and ref["status"] == "finished"
    assert ref["vid"] == C.variant_id(C.variant_key("ms", "pymatching", "2.4.0", {}))
    assert bp == {**bp, "gate_set": "ms", "decoder": other, "reference": False, "status": "unfinished",
                  "shots": 100, "errors": 29, "contributors": ["Bob Babbage"],
                  "zip": f"/v1/campaigns/goal3-test@1/cases/surface3/grid4x4/variants/{bp['vid']}.zip"}
    assert {r["agreement"] for r in one["results"]} == {"agrees", "untested"}
    # another pymatching version is a variant of its own, and still the reference: the case shows the bigger
    rec = submit(client, bob, result(claim(client, bob, "surface3/grid4x4"), errors=3,
                                     decoder={"name": "pymatching", "version": "2.5.0", "config": {}}))
    assert rec["variant_status"]["reference"] is True and rec["case_status"]["shots"] == 500
    # a finished case still takes claims by name (for another decoder); the next task goes elsewhere
    assert claim(client, bob, "surface3/grid4x4")["case"] == "surface3/grid4x4"
    assert claim(client, ada)["case"] == "bb72/ring6"
    camp = client.get("/v1/campaigns").json()["campaigns"][0]
    assert camp["counts"] == {"finished": 1, "unfinished": 1, "disputed": 0} and camp["reached"] == 0   # finished now


def test_a_result_that_disagrees_makes_its_variant_disputed_and_nothing_is_deleted(svc, client):
    ada, bob = key(svc), key(svc, sub="8", name="Bob Babbage")
    a = submit(client, ada, result(claim(client, ada, "bb72/ring6"), errors=100))      # 100 errors in 1000
    assert a["status"] == "accepted" and a["agreement"] == "untested"                 # nothing to compare with
    b = submit(client, bob, result(claim(client, bob, "bb72/ring6"), errors=0))        # 0 in 1000: impossible
    assert b["status"] == "accepted" and b["agreement"] == "disagrees"
    one = client.get("/v1/campaigns/goal3-test@1/cases/bb72/ring6").json()
    assert one["status"] == "disputed" and set(one["disagreeing"]) == {a["id"], b["id"]}
    assert len(one["results"]) == 2 and one["errors"] == 100
    camp = client.get("/v1/campaigns").json()["campaigns"][0]
    assert camp["counts"]["disputed"] == 1 and camp["reached"] == 0          # a disputed case is never "reached"
    # a result in another variant is judged only against its own variant
    c = submit(client, bob, result(claim(client, bob, "bb72/ring6"), errors=0,
                                   decoder={"name": "beam", "version": "1", "config": {"beam_width": 8}}))
    assert c["status"] == "accepted" and c["agreement"] == "untested"


# ---------------------------------------------------------------------- any decoder, reproducible by anyone

def test_a_custom_decoders_source_is_kept_once_and_packed_into_its_variants_zip(svc, client, tmp_path):
    put_kits(tmp_path)
    ada, bob = key(svc), key(svc, sub="8", name="Bob Babbage")
    c1 = claim(client, ada, "surface3/grid4x4", gate_set="rzz")
    r1 = submit(client, ada, result(c1, errors=4, decoder=custom()))
    assert r1["status"] == "accepted"
    src = r1["decoder"]["source"]
    sha = hashlib.sha256(MY_DECODER.encode()).hexdigest()
    assert src == {"kind": "file", "filename": "zero_decoder.py", "entry": "zero_decoder:make", "sha256": sha,
                   "url": f"/v1/decoder-sources/{sha}"}
    assert r1["decoder"]["description"].startswith("Predicts no flip") and r1["decoder"]["url"].startswith("https://")
    got = client.get(src["url"]).json()
    assert got["text"] == MY_DECODER and got["first_by"] == "Ada Lovelace" and "never run" in got["note"]
    # the same file again (Bob's): one row, one variant
    r2 = submit(client, bob, result(claim(client, bob, "surface3/grid4x4", gate_set="rzz"), errors=5,
                                    decoder=custom()))
    assert r2["variant"] == r1["variant"] and r2["variant_status"]["contributors"] == ["Ada Lovelace", "Bob Babbage"]
    assert svc.db.one("SELECT COUNT(*) AS n FROM decoder_sources")["n"] == 1
    # another program under the same name and version is another variant
    r3 = submit(client, bob, result(claim(client, bob, "surface3/grid4x4", gate_set="rzz"), errors=5,
                                    decoder=custom(MY_DECODER + "# v2\n")))
    assert r3["status"] == "accepted" and r3["variant"] != r1["variant"]
    assert r1["variant"] == C.variant_id(C.variant_key("rzz", "zero-decoder", "0.1", {"threshold": 3}, sha))
    # the zip: the rzz kit, the decoder file, and REPRODUCE.md saying whose code it is and how to rerun each seed
    r = client.get(r1["variant_status"]["zip"])
    assert r.status_code == 200
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert sorted(z.namelist()) == ["REPRODUCE.md", "circuit.stim", "requirements.txt", "run.py", "zero_decoder.py"]
    assert z.read("circuit.stim") == b"# a rzz\n" and z.read("zero_decoder.py").decode() == MY_DECODER
    md = z.read("REPRODUCE.md").decode()
    assert md.splitlines()[0].startswith("**A custom decoder is code written by Ada Lovelace, Bob Babbage: read it "
                                         "before running it.**")
    for c, who in ((c1, "Ada Lovelace"), (None, "Bob Babbage")):
        assert who in md
    assert (f"`python run.py --seed {c1['seed']} --shots 100 --decoder-module zero_decoder.py:make --decoder-name "
            "zero-decoder --decoder-version '0.1' --decoder-config '{\"threshold\":3}' --result "
            f"result-{c1['seed']}.json`") in md
    assert client.get(r1["variant_status"]["zip"]).content == r.content                     # kept, not rebuilt
    # a pip decoder: a requirements line, no file
    pip = {**custom(), "name": "pipdec", "source": {"kind": "pip", "requirement": "somedecoder==1.2.3",
                                                    "entry": "somedecoder.qccd:make"}}
    r4 = submit(client, ada, result(claim(client, ada, "surface3/grid4x4"), errors=1, decoder=pip))
    assert r4["status"] == "accepted" and r4["decoder"]["source"]["requirement"] == "somedecoder==1.2.3"
    z = zipfile.ZipFile(io.BytesIO(client.get(r4["variant_status"]["zip"]).content))
    assert z.read("decoder-requirements.txt") == b"somedecoder==1.2.3\n" and "zero_decoder.py" not in z.namelist()
    assert "--decoder-module somedecoder.qccd:make" in z.read("REPRODUCE.md").decode()
    # a shipped decoder's zip says nothing in it was written by a participant
    r5 = submit(client, ada, result(claim(client, ada, "surface3/grid4x4"), errors=1))
    md = zipfile.ZipFile(io.BytesIO(client.get(r5["variant_status"]["zip"]).content)).read("REPRODUCE.md").decode()
    assert md.startswith("The decoder is pymatching 2.4.0, which run.py ships")
    assert client.get("/v1/campaigns/goal3-test@1/cases/surface3/grid4x4/variants/000000000000.zip").status_code == 404


# ---------------------------------------------------------------------- claims

def test_the_next_task_spreads_the_work_and_no_cap_on_open_claims(svc, client):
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
    # no cap on the claims a person holds open (the maintainer, 2026-12-22: a cap of 500 stopped a contributor)
    assert not hasattr(C, "MAX_OPEN_CLAIMS")
    for _ in range(5):
        claim(client, bob, "bb72/ring6")
    r = client.post("/v1/campaigns/goal3-test@1/claim", headers=bob, json={"case": "bb72/ring6"})
    assert r.status_code == 200, r.json()


def test_the_kit_is_served_only_when_it_is_the_manifests(svc, client, tmp_path):
    url = "/v1/campaigns/goal3-test@1/kits/surface3/grid4x4.zip"
    assert client.get(url).json()["error"]["code"] == "no_kit"
    p = tmp_path / "kits" / "goal3-test@1" / "surface3" / "grid4x4.zip"
    p.parent.mkdir(parents=True)
    p.write_bytes(b"something else")
    assert client.get(url).status_code == 409
    p.write_bytes(KITS["kits/surface3/grid4x4.zip"])
    r = client.get(url)
    assert r.status_code == 200 and r.content == KITS["kits/surface3/grid4x4.zip"]
    assert client.get(url + "?gate_set=rzz").json()["error"]["code"] == "no_kit"
    assert client.get("/v1/campaigns/goal3-test@1/kits/bb72/ring6.zip?gate_set=rzz").status_code == 404
    assert client.get("/v1/campaigns/goal3-test@1/kits/surface3/other.zip").status_code == 404


def test_a_closed_campaign_takes_no_claims_and_keeps_its_record(svc, client, tmp_path):
    """The operator closes a campaign whose model is replaced (2026-12-01): no new claims, a seed
    already claimed still takes its result, and every reader sees that it is closed and why."""
    put_kits(tmp_path)
    ada = key(svc)
    before = claim(client, ada, "surface3/grid4x4")
    out = svc.close_campaign("goal3-test@1", "its shuttle model is replaced by the paper's table")
    assert out["closed"] and out["changed"]
    assert not svc.close_campaign("goal3-test@1", "again")["changed"]              # closing again changes nothing
    with pytest.raises(Exception):
        svc.close_campaign("goal3-test@1", "")
    r = client.post("/v1/campaigns/goal3-test@1/claim", headers=ada, json={"case": "surface3/grid4x4"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "campaign_closed"
    assert "paper's table" in r.json()["error"]["message"]
    assert submit(client, ada, result(before))["status"] == "accepted"
    [c] = client.get("/v1/campaigns").json()["campaigns"]
    assert c["closed"] and c["closed_reason"].startswith("its shuttle model")
    d = client.get("/v1/campaigns/goal3-test@1").json()
    assert d["closed"] and d["cases"] and client.get("/v1/campaigns/goal3-test@1/results").status_code == 200


# ---------------------------------------------------------------------- a result belongs to its circuit

#: the next compile, built the same day (the same seed base): surface3/grid4x4's ms circuit is the same,
#: its rzz circuit and bb72/ring6's changed.  Its kits are its own files (a kit names its campaign).
KITS2 = {"kits/surface3/grid4x4.zip": kit_bytes("a ms, @2"), "kits/surface3/grid4x4-rzz.zip": kit_bytes("a rzz, @2"),
         "kits/bb72/ring6.zip": kit_bytes("b, @2")}


def kit2(url):
    return {"url": url, "sha256": hashlib.sha256(KITS2[url]).hexdigest(), "bytes": len(KITS2[url])}


MANIFEST2 = {**copy.deepcopy(MANIFEST), "id": "goal3-test@2", "title": "Goal 3, the next compile",
             "cases": [{**copy.deepcopy(A), "gate_sets": {
                 "ms": {"stim_sha256": STIM_A, "kit": kit2("kits/surface3/grid4x4.zip")},
                 "rzz": {"stim_sha256": "e" * 64, "kit": kit2("kits/surface3/grid4x4-rzz.zip")}}},
                       {**copy.deepcopy(B), "stim_sha256": "f" * 64, "kit": kit2("kits/bb72/ring6.zip")}]}


def claim_in(client, cid, hdr, case, **body):
    r = client.post(f"/v1/campaigns/{cid}/claim", headers=hdr, json={"case": case, **body})
    assert r.status_code == 200, r.text
    return r.json()


def submit_to(client, cid, hdr, res):
    r = client.post(f"/v1/campaigns/{cid}/results", headers=hdr, json={"result": res})
    assert r.status_code == 200, r.text
    return r.json()


def test_a_result_shows_in_every_campaign_that_compiled_its_circuit(svc, client, tmp_path):
    """2026-12-04: Jack's 21 surface3 results were on goal3-paper@5. The board shows the newest open
    campaign, so they vanished when @6 replaced @5, although @6 compiled every surface3 case to the
    same circuit. A result belongs to its circuit: the next campaign pools it, naming where it was
    submitted; a case whose circuit changed starts again, and nothing is deleted."""
    ada, bob = key(svc), key(svc, sub="8", name="Bob Babbage")
    a_ms = submit(client, ada, result(claim(client, ada, "surface3/grid4x4"), errors=60))
    a_rzz = submit(client, ada, result(claim(client, ada, "surface3/grid4x4", gate_set="rzz"), errors=7))
    a_b = submit(client, ada, result(claim(client, ada, "bb72/ring6"), errors=50))
    assert {a_ms["status"], a_rzz["status"], a_b["status"]} == {"accepted"}
    svc.add_campaign(copy.deepcopy(MANIFEST2))
    svc.close_campaign("goal3-test@1", "replaced by the next compile")
    url2 = "/v1/campaigns/goal3-test@2/cases/surface3/grid4x4"
    one = client.get(url2).json()
    assert (one["shots"], one["errors"], one["contributors"]) == (100, 60, ["Ada Lovelace"])
    assert one["campaigns"] == ["goal3-test@1"]
    assert [(r["id"], r["campaign"]) for r in one["results"]] == [(a_ms["id"], "goal3-test@1")]   # rzz changed
    assert [v["gate_set"] for v in one["variants"]] == ["ms"]
    ring = client.get("/v1/campaigns/goal3-test@2/cases/bb72/ring6").json()
    assert (ring["shots"], ring["results"], ring["campaigns"]) == (0, [], [])                    # starts again
    old = client.get("/v1/campaigns/goal3-test@1/cases/bb72/ring6").json()
    assert [r["id"] for r in old["results"]] == [a_b["id"]] and old["shots"] == 1000            # kept with @1
    # what the board reads: the newest campaign, its case pooled
    camps = client.get("/v1/campaigns").json()["campaigns"]
    assert [c["id"] for c in camps] == ["goal3-test@2", "goal3-test@1"] and not camps[0]["closed"]
    case2 = {c["id"]: c for c in client.get("/v1/campaigns/goal3-test@2").json()["cases"]}
    assert case2["surface3/grid4x4"]["shots"] == 100 and case2["bb72/ring6"]["shots"] == 0
    # Bob's shard on @2 pools with Ada's from @1, and finishes the case
    b = claim_in(client, "goal3-test@2", bob, "surface3/grid4x4")
    rec = submit_to(client, "goal3-test@2", bob, result(b, errors=45))
    assert rec["status"] == "accepted" and rec["case_status"]["status"] == "finished"
    assert rec["case_status"]["contributors"] == ["Ada Lovelace", "Bob Babbage"]
    one = client.get(url2).json()
    assert one["campaigns"] == ["goal3-test@1", "goal3-test@2"] and one["errors"] == 105
    assert client.get("/v1/campaigns/goal3-test@1/cases/surface3/grid4x4").json()["errors"] == 105   # one circuit
    # its reproduction zip: @1's kits were pruned, so it is built from @2's kit of the same circuit
    for u, data in KITS2.items():
        p = tmp_path / "kits" / "goal3-test@2" / u[len("kits/"):]
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    for cid in ("goal3-test@1", "goal3-test@2"):
        z = client.get(f"/v1/campaigns/{cid}/cases/surface3/grid4x4/variants/{one['reference_vid']}.zip")
        assert z.status_code == 200, z.text
        with zipfile.ZipFile(io.BytesIO(z.content)) as zf:
            md = zf.read("REPRODUCE.md").decode()
            assert zf.read("circuit.stim") == b"# a ms, @2\n"
        assert "| Ada Lovelace | goal3-test@1 |" in md and "| Bob Babbage | goal3-test@2 |" in md
        assert ("campaign `goal3-test@2`'s" in md) == (cid == "goal3-test@1")


def test_the_list_of_campaigns_computes_a_case_again_only_when_its_results_changed(svc, client, monkeypatch):
    """2026-12-15: the study's progress bar is drawn from GET /v1/campaigns?kind=all, which computed every
    case of every campaign from every accepted result on each request: 24 s on production with 240,000
    results, and the bar stayed hidden while a page waited.  The list now keeps each case's status with
    the number and the newest time of its case id's accepted results, and computes it again only when
    they changed.  At every step here it must say what a computation from nothing says."""
    ada, bob = key(svc), key(svc, sub="8", name="Bob Babbage")
    svc.add_campaign(copy.deepcopy(MANIFEST2))          # shares surface3/grid4x4's MS circuit with goal3-test@1

    def from_nothing():
        out = {}
        for c in svc.db.all("SELECT id FROM campaigns"):
            st = [real(c["id"], spec, svc._accepted(c["id"], spec["id"]), n) for spec, n in svc._specs(c["id"])]
            counts = {"finished": 0, "unfinished": 0, "disputed": 0}
            for x in st:
                counts[x["status"]] += 1
            out[c["id"]] = (len(st), counts,
                            sum(x["status"] == "unfinished" and bool(x["progress"]["target_reached"]) for x in st))
        return out

    computed = []
    real = svc._case_status
    monkeypatch.setattr(svc, "_case_status", lambda cid, spec, *a: (computed.append((cid, spec["id"])), real(cid, spec, *a))[1])

    def listed():
        del computed[:]
        got = {c["id"]: (c["cases"], c["counts"], c["reached"])
               for c in client.get("/v1/campaigns?kind=all").json()["campaigns"]}
        mine = sorted(computed)
        assert got == from_nothing(), got
        return got, mine

    got, mine = listed()                                                    # the first reading computes every case
    assert len(mine) == 4 and got["goal3-test@1"][1] == {"finished": 0, "unfinished": 2, "disputed": 0}
    assert listed()[1] == []                                                # nothing changed: nothing computed
    # Ada reaches the target alone on the shared circuit: both campaigns' case, and no other, is computed again
    for e in [30, 28, 35, 31]:
        submit(client, ada, result(claim(client, ada, "surface3/grid4x4"), errors=e))
    got, mine = listed()
    assert mine == [("goal3-test@1", "surface3/grid4x4"), ("goal3-test@2", "surface3/grid4x4")]
    assert got["goal3-test@1"][2] == 1 and got["goal3-test@2"][2] == 1      # reached, waiting for a second person
    assert listed()[1] == []
    # a result submitted to the other campaign counts in both
    submit_to(client, "goal3-test@2", bob, result(claim_in(client, "goal3-test@2", bob, "surface3/grid4x4"), errors=30))
    got, mine = listed()
    assert len(mine) == 2 and got["goal3-test@1"][1]["finished"] == 1 and got["goal3-test@2"][1]["finished"] == 1
    # a case of one campaign only (its circuit differs in the other), disputed by a result that cannot be
    a = submit(client, ada, result(claim(client, ada, "bb72/ring6"), errors=100))
    b = submit(client, bob, result(claim(client, bob, "bb72/ring6"), errors=0))
    assert (a["status"], b["agreement"]) == ("accepted", "disagrees")
    got, mine = listed()
    assert got["goal3-test@1"][1] == {"finished": 1, "unfinished": 0, "disputed": 1}
    assert got["goal3-test@2"][1] == {"finished": 1, "unfinished": 1, "disputed": 0}
    assert ("goal3-test@1", "bb72/ring6") in mine and ("goal3-test@1", "surface3/grid4x4") not in mine
    # a rejected result changes nothing, and nothing is computed
    bad = submit(client, ada, result(claim(client, ada, "surface3/grid4x4"), stim_sha256="0" * 64))
    assert bad["status"] == "rejected" and listed()[1] == []
    # another gate set's result changes its case, and that case alone is computed
    submit(client, ada, result(claim(client, ada, "surface3/grid4x4", gate_set="rzz"), errors=3))
    got, mine = listed()
    assert {i for _, i in mine} == {"surface3/grid4x4"}
    # a service started on the same database (a restart) says the same from nothing
    again = OfficialService(svc.db.url, RELEASES_DIR, svc.artifacts, kits_dir=svc.kits_dir)
    assert {c["id"]: (c["cases"], c["counts"], c["reached"]) for c in again.campaigns("all")["campaigns"]} == got


def test_one_circuit_never_draws_one_seed_twice_across_campaigns(svc, client):
    """Campaigns built on one day share a seed base (goal3-paper@4, @5 and @6 all have 20261204), and
    each campaign's shard count starts at 0: the first @6 claim on a surface3 case would have handed
    out a seed of Jack's, on the same circuit -- his draw again.  A claim skips such seeds; a result
    from a claim issued before that is refused; and the pool counts one draw once."""
    ada, bob = key(svc), key(svc, sub="8", name="Bob Babbage")
    a = claim(client, ada, "surface3/grid4x4")                         # BASE, on STIM_A
    z = claim(client, ada, "surface3/grid4x4", gate_set="rzz")         # BASE + 1, on @1's rzz circuit
    assert (a["seed"], z["seed"]) == (BASE, BASE + 1)
    svc.add_campaign(copy.deepcopy(MANIFEST2))
    assert submit(client, ada, result(a, errors=30))["status"] == "accepted"
    b = claim_in(client, "goal3-test@2", bob, "surface3/grid4x4")
    assert b["seed"] == BASE + 1               # BASE was drawn on this circuit; BASE + 1 only on another one
    c = claim_in(client, "goal3-test@2", bob, "surface3/grid4x4")
    assert c["seed"] == BASE + 2
    r = claim_in(client, "goal3-test@2", bob, "bb72/ring6")            # a changed circuit skips nothing
    assert r["seed"] == BASE
    # a claim issued before claims skipped such seeds: the server handed Bob BASE on @2 as well
    bob_id = svc.db.one("SELECT person FROM task_claims WHERE id=?", (b["claim"],))["person"]
    now = time.time()
    svc.db.execute("INSERT INTO task_claims(id, campaign, case_id, shard, seed, shots, person, person_name, "
                   "created_at, expires_at, gate_set) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                   ("tc_legacy", "goal3-test@2", "surface3/grid4x4", 99, BASE, 100, bob_id, "Bob Babbage",
                    now, now + 3600, "ms"))
    rec = submit_to(client, "goal3-test@2", bob, result({**b, "seed": BASE}, errors=31))
    assert rec["status"] == "rejected" and "already drawn on this circuit" in rec["reason"]
    assert "goal3-test@1" in rec["reason"]
    # and were such a draw ever accepted, the pool counts it once: the record lists it, unpooled
    row = svc.db.one("SELECT * FROM task_results WHERE campaign='goal3-test@1' AND seed=?", (BASE,))
    dup = {**row, "id": "tr_duplicate", "campaign": "goal3-test@2", "created_at": row["created_at"] + 1}
    svc.db.execute(f"INSERT INTO task_results({', '.join(dup)}) VALUES({', '.join('?' * len(dup))})",
                   tuple(dup.values()))
    one = client.get("/v1/campaigns/goal3-test@2/cases/surface3/grid4x4").json()
    assert (one["shots"], one["errors"], one["accepted"]) == (100, 30, 1)
    listed = {x["id"]: x for x in one["results"]}
    assert listed[row["id"]]["agreement"] == "untested" and listed["tr_duplicate"].get("agreement") is None


def test_refusals_keep_their_codes_when_the_service_runs_as_main(tmp_path, monkeypatch):
    """Production starts the api as `python -m qccd.official.service serve`: the handlers live in a
    SECOND copy of service.py.  A refusal raised by the campaign code must still be caught there and
    answered with its own code -- before 2026-12-01 each one was a bare 500 (two OfficialError classes)."""
    import runpy
    from starlette.testclient import TestClient
    g = runpy.run_module("qccd.official.service", run_name="qccd_official_service_as_main")
    assert g["OfficialService"] is not OfficialService                    # really a second copy
    monkeypatch.setenv("QCCD_ACCOUNT_SECRET", SECRET)
    s = g["OfficialService"](f"sqlite:///{tmp_path / 'm.db'}", RELEASES_DIR, tmp_path / "artifacts",
                             kits_dir=tmp_path / "kits")
    s.add_campaign(copy.deepcopy(MANIFEST))
    c = TestClient(g["create_app"](s), raise_server_exceptions=False)
    r = c.post("/v1/campaigns/goal3-test@1/claim", json={})
    assert r.status_code == 401 and r.json()["error"]["code"] == "unauthorized"
    assert c.get("/v1/campaigns/no-such@1").status_code == 404
    s.close_campaign("goal3-test@1", "replaced")
    r = c.post("/v1/campaigns/goal3-test@1/claim", headers=key(s), json={"case": "surface3/grid4x4"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "campaign_closed"


# ---------------------------------------------------------------------- batches (2026-12-05)

def test_a_campaign_s_kept_answer_is_never_an_old_one(svc, client, tmp_path):
    """2026-12-22: a campaign and its rates are sent from each case's kept JSON, made again only when the case
    changed.  After every claim and result, in this campaign or in one that shares a circuit, the answer is
    the one a server that has just started gives."""
    from qccd.official.service import OfficialService
    ada, bob = key(svc), key(svc, sub="8", name="Bob Babbage")
    svc.add_campaign(copy.deepcopy(MANIFEST2))

    def fresh_agrees():
        new = OfficialService(svc.db.url, svc.releases_dir, svc.artifacts, kits_dir=svc.kits_dir)
        try:
            for cid in ("goal3-test@1", "goal3-test@2"):
                for u, want in ((f"/v1/campaigns/{cid}", new.campaign(cid)), (f"/v1/campaigns/{cid}/rates", new.rates(cid))):
                    r = client.get(u)
                    assert r.status_code == 200 and r.json() == want, u
                    assert r.headers["content-type"] == "application/json" and int(r.headers["content-length"]) == len(r.content)
        finally:
            new.db.conn.close()
    fresh_agrees()
    m = client.get("/v1/campaigns/goal3-test@1").json()
    assert m["manifest"] == json.loads(svc._manifest_text("goal3-test@1")) and len(m["cases"]) == 2
    c = claim(client, ada, "surface3/grid4x4")
    fresh_agrees()                                              # a claim changes shards_issued
    submit(client, ada, result(c, errors=30))
    fresh_agrees()
    submit_to(client, "goal3-test@2", bob, result(claim_in(client, "goal3-test@2", bob, "surface3/grid4x4"), errors=31))
    fresh_agrees()
    submit(client, ada, result(claim(client, ada, "bb72/ring6"), errors=5))
    fresh_agrees()
    assert client.get("/v1/campaigns/nope@1").status_code == client.get("/v1/campaigns/nope@1/rates").status_code == 404


def test_a_request_about_one_case_reads_that_case_alone(svc, client):
    """2026-12-22: every kit download and claim parsed the campaign's whole manifest (5 MB), and a claim of one
    case read every result of the campaign, until the api was killed at its memory limit.  What a request
    about one case reads is that case."""
    ada = key(svc)
    submit(client, ada, result(claim(client, ada, "surface3/grid4x4"), errors=3))        # the seed base is read once
    client.get("/v1/campaigns/goal3-test@1/cases/surface3/grid4x4")
    ran = []
    svc.db.conn.set_trace_callback(ran.append)
    c = claims(client, ada, cases=["bb72/ring6"])["claims"][0]
    submit(client, ada, result(c, errors=4))
    client.get("/v1/campaigns/goal3-test@1/cases/bb72/ring6")
    client.get("/v1/campaigns/goal3-test@1/kits/bb72/ring6.zip")
    svc.db.conn.set_trace_callback(None)
    reads = [q for q in ran if q.startswith("SELECT")]
    assert any("FROM task_results" in q for q in reads)
    for q in reads:
        assert "manifest FROM campaigns" not in q and "* FROM campaigns" not in q, q
        if "FROM task_results" in q:
            assert "case_id='bb72/ring6'" in q or "WHERE id=" in q, q


def claims(client, hdr, **body):
    r = client.post("/v1/campaigns/goal3-test@1/claims", headers=hdr, json=body)
    assert r.status_code == 200, r.text
    return r.json()


def test_a_batch_claims_one_shard_of_every_case_in_a_gate_set(svc, client, monkeypatch):
    """"There are 231 cases for each gate set": one request claims a shard of each, each claim
    claim_task's own (one seed sequence per case), and says why a case was passed over."""
    ada = key(svc)
    r = client.post("/v1/campaigns/goal3-test@1/claims", json={"gate_set": "rzz"})
    assert r.status_code == 401                                             # writing needs a person
    rz = claims(client, ada, gate_set="rzz")
    assert [(c["case"], c["gate_set"], c["seed"]) for c in rz["claims"]] == [("surface3/grid4x4", "rzz", BASE + 0)]
    assert [(s["case"], s["code"]) for s in rz["skipped"]] == [("bb72/ring6", "gate_set_unavailable")]
    assert "MS only" in rz["skipped"][0]["reason"]
    # again: nothing new where Ada already holds a claim in that gate set
    again = claims(client, ada, gate_set="rzz")
    assert again["claims"] == [] and {s["code"] for s in again["skipped"]} == {"already_claimed", "gate_set_unavailable"}
    # ms (the default): both cases, the first case's seed continuing its one sequence
    m = claims(client, ada)
    assert [(c["case"], c["gate_set"], c["seed"]) for c in m["claims"]] == [
        ("surface3/grid4x4", "ms", BASE + 1), ("bb72/ring6", "ms", BASE + 0)]
    assert all(c["command"].startswith("python run.py --seed ") and c["kit"]["download"] for c in m["claims"])
    # named cases: each once, an unknown one listed with why
    bob = key(svc, sub="8", name="Bob Babbage")
    n = claims(client, bob, cases=["bb72/ring6", "bb72/ring6", "nope/x"])
    assert [c["case"] for c in n["claims"]] == ["bb72/ring6"] and n["skipped"][0]["code"] == "unknown_case"
    for bad, code in (({"cases": "bb72/ring6"}, 400), ({"cases": []}, 400), ({"gate_set": "cz"}, 400)):
        assert client.post("/v1/campaigns/goal3-test@1/claims", headers=bob, json=bad).status_code == code
    monkeypatch.setattr(C, "MAX_BATCH", 1)
    assert client.post("/v1/campaigns/goal3-test@1/claims", headers=bob,
                       json={"cases": ["bb72/ring6", "surface3/grid4x4"]}).status_code == 413
    monkeypatch.setattr(C, "MAX_BATCH", 500)
    # no cap stops a batch: a person holding many claims open still gets one of every case
    cat = key(svc, sub="9", name="Cat Hopper")
    for _ in range(3):
        claim(client, cat, "bb72/ring6")
    got = claims(client, cat, cases=["bb72/ring6", "surface3/grid4x4"])
    assert sorted(c["case"] for c in got["claims"]) == ["bb72/ring6", "surface3/grid4x4"] and got["skipped"] == [], got
    # a closed campaign takes no batch either
    svc.close_campaign("goal3-test@1", "replaced")
    r = client.post("/v1/campaigns/goal3-test@1/claims", headers=ada, json={})
    assert r.status_code == 409 and r.json()["error"]["code"] == "campaign_closed"


def test_a_batch_of_results_is_each_checked_and_kept_and_a_decoder_file_rides_once(svc, client):
    """Many results in one request, each submit_result's own (accepted or rejected, and kept); one that
    is not a result at all is listed with its error and the rest go on.  A decoder file named by
    SHA-256 is carried once for every result that uses it, and still checked against that SHA-256."""
    ada = key(svc)
    ms = {c["case"]: c for c in claims(client, ada)["claims"]}
    [rz] = claims(client, ada, gate_set="rzz")["claims"]
    sha = hashlib.sha256(MY_DECODER.encode()).hexdigest()
    lean = custom()
    lean["source"] = {k: v for k, v in lean["source"].items() if k != "text"}           # its text rides in sources
    batch = [result(ms["surface3/grid4x4"], errors=3),
             result(ms["bb72/ring6"], errors=2),
             "not a result",
             result(ms["surface3/grid4x4"], stim_sha256=STIM_B),                       # the seed's already used, too
             result(rz, errors=4, decoder=lean)]
    r = client.post("/v1/campaigns/goal3-test@1/results/batch", headers=ada, json={"results": batch,
                                                                                  "sources": {sha: MY_DECODER}})
    assert r.status_code == 200, r.text
    out = r.json()
    assert (out["results"], out["accepted"], out["rejected"], out["error"], out["not_submitted"]) == (5, 3, 1, 1, 0)
    recs = out["records"]
    assert [x["index"] for x in recs] == [0, 1, 2, 3, 4]
    assert [x["status"] for x in recs] == ["accepted", "accepted", "error", "rejected", "accepted"]
    assert recs[2]["code"] == "bad_request" and recs[0]["case_status"]["contributors"] == ["Ada Lovelace"]
    assert "another circuit" in recs[3]["reason"]
    assert recs[4]["decoder"]["source"]["sha256"] == sha and recs[4]["variant_status"]["contributors"] == ["Ada Lovelace"]
    assert svc.db.one("SELECT COUNT(*) AS n FROM task_results")["n"] == 4            # every result kept, the error not
    assert client.get(f"/v1/decoder-sources/{sha}").json()["text"] == MY_DECODER
    # a file whose text is not its SHA-256's is refused as ever
    bob = key(svc, sub="8", name="Bob Babbage")
    [b] = claims(client, bob, gate_set="rzz")["claims"]
    out = client.post("/v1/campaigns/goal3-test@1/results/batch", headers=bob,
                      json={"results": [result(b, decoder=lean)], "sources": {sha: MY_DECODER + "# changed\n"}}).json()
    assert out["rejected"] == 1 and "sha256 is not the SHA-256" in out["records"][0]["reason"]
    # the shape of a batch
    for body, code in (({"results": []}, 400), ({"results": {}}, 400),
                       ({"results": [result(b)], "sources": {"x": "y"}}, 400)):
        assert client.post("/v1/campaigns/goal3-test@1/results/batch", headers=bob, json=body).status_code == code
    # no daily limit (the project lead, 2026-12-12: "There shouldn't be such a limit"): a person who claimed
    # and submitted 1,000 shards in the last hour still claims, and every result of a batch is taken
    cat = key(svc, sub="9", name="Cat Hopper")
    cs = claims(client, cat)["claims"]
    who = svc.db.one("SELECT person, person_name FROM task_claims WHERE person_name=?", ("Cat Hopper",))
    t = time.time() - 3600 + 60
    with svc.db.tx() as db:
        for i in range(1000):
            db.execute("INSERT INTO task_claims (id, campaign, case_id, shard, seed, shots, person, person_name, "
                       "created_at, expires_at, used_at) VALUES (?, 'goal3-old@1', 'surface3/grid4x4', ?, ?, 1, ?, "
                       "?, ?, ?, ?)", (f"tc_old{i}", i, i, who["person"], who["person_name"], t, t + 86400, t))
            db.execute("INSERT INTO task_results (id, campaign, case_id, seed, shots, errors, person, person_name, "
                       "status, reasons, result, created_at) VALUES (?, 'goal3-old@1', 'surface3/grid4x4', ?, 1, 0, "
                       "?, ?, 'rejected', '[]', '{}', ?)", (f"tr_old{i}", i, who["person"], who["person_name"], t))
    out = client.post("/v1/campaigns/goal3-test@1/results/batch", headers=cat,
                      json={"results": [result(c) for c in cs]}).json()
    assert [x["status"] for x in out["records"]] == ["accepted", "accepted"] and out["not_submitted"] == 0
    assert claim(client, cat, "surface3/grid4x4")["case"] == "surface3/grid4x4"
    assert not hasattr(C, "CLAIMS_PER_DAY") and not hasattr(C, "RESULTS_PER_DAY")


# ---------------------------------------------------------------------- kinds: the noise ladder beside the board's campaign

LADDER = {**copy.deepcopy(MANIFEST), "id": "goal3-ladder-test@1", "title": "Goal 3's noise ladder, a test",
          "kind": "noise_ladder", "of": "goal3-test@1", "seed_base": 20261205,
          "cases": [{**case("surface3", "grid4x4@+crosstalk"), "ladder": {"point": "grid4x4", "steps": ["+crosstalk"]},
                     "gate_sets": {"ms": {"stim_sha256": "1" * 64, "kit": kit("kits/surface3/grid4x4.zip")},
                                   "rzz": {"stim_sha256": "2" * 64, "kit": kit("kits/surface3/grid4x4-rzz.zip")}}},
                    {**case("surface3", "logical@uniform_0.001"), "ladder": {"steps": ["uniform_0.001"]},
                     "gate_sets": {"ms": {"stim_sha256": "3" * 64, "kit": kit("kits/bb72/ring6.zip")}}}]}


def test_a_ladder_campaign_is_listed_only_when_asked_so_the_board_keeps_its_own(svc, client):
    # opened after the board's campaign, so it is the newest: a client before kinds must still not see it
    time.sleep(0.01)
    svc.add_campaign(copy.deepcopy(LADDER))
    ids = lambda q="": [c["id"] for c in client.get("/v1/campaigns" + q).json()["campaigns"]]   # noqa: E731
    assert ids() == ["goal3-test@1"]
    assert ids("?kind=noise_ladder") == ["goal3-ladder-test@1"]
    assert ids("?kind=all") == ["goal3-ladder-test@1", "goal3-test@1"]
    lad = client.get("/v1/campaigns?kind=noise_ladder").json()["campaigns"][0]
    assert (lad["kind"], lad["of"], lad["cases"]) == ("noise_ladder", "goal3-test@1", 2)
    assert client.get("/v1/campaigns?kind=nope").status_code == 400
    # its cases are claimed and pooled as any campaign's
    hdr = key(svc)
    c = claim_in(client, "goal3-ladder-test@1", hdr, "surface3/grid4x4@+crosstalk", gate_set="rzz")
    assert c["seed"] == 20261205 * 1_000_000
    assert submit_to(client, "goal3-ladder-test@1", hdr, result(c, errors=7))["status"] == "accepted"
    r = client.get("/v1/campaigns/goal3-ladder-test@1/rates").json()
    assert r["kind"] == "noise_ladder"
    shots, errors, pr, lo, hi, people, status = r["rates"]["surface3/grid4x4@+crosstalk"]["rzz"]
    assert (shots, errors, people, status) == (100, 7, ["Ada Lovelace"], "unfinished")
    assert pr == per_round(7 / 100, 3) and (lo, hi) == (per_round(wilson(7, 100)[0], 3), per_round(wilson(7, 100)[1], 3))
    assert r["rates"]["surface3/grid4x4@+crosstalk"]["ms"][:2] == [0, 0]
    assert list(r["rates"]["surface3/logical@uniform_0.001"]) == ["ms"]


def test_a_ladder_manifest_names_what_it_takes_apart_and_each_case_its_steps():
    bad = {**copy.deepcopy(LADDER)}
    bad.pop("of")
    with pytest.raises(C.ManifestError, match="of"):
        C.check_manifest(bad)
    with pytest.raises(C.ManifestError, match="kind"):
        C.check_manifest({**copy.deepcopy(MANIFEST), "kind": "other"})
    bad = copy.deepcopy(LADDER)
    bad["cases"][0]["ladder"] = {"steps": []}
    with pytest.raises(C.ManifestError, match="ladder"):
        C.check_manifest(bad)
    assert C.check_manifest(copy.deepcopy(MANIFEST)).get("kind", "goal3") == "goal3"


# ---------------------------------------------------------------------- a noise model that leaks (qccd-noise@8)

LEAK = "c" * 64
MANIFEST3 = {**copy.deepcopy(MANIFEST), "id": "goal3-test@3", "title": "Goal 3, leakage sampled",
             "model": {**MANIFEST["model"], "noise": "qccd-noise@8"},
             "cases": [{**copy.deepcopy(A), "clifft_sha256": LEAK, "gate_sets": {
                 "ms": {"stim_sha256": STIM_A, "clifft_sha256": LEAK, "kit": kit("kits/surface3/grid4x4.zip")}}}]}


def test_a_leaking_case_takes_only_clifft_s_shards_of_its_circuit_clifft_and_pools_apart(svc, client):
    """qccd-noise@8 (2026-12-16): a case whose kit carries circuit.clifft is sampled by Clifft, and its
    circuit.stim is only the decoder's prior.  The claim says so; a result must name the circuit.clifft it
    sampled and Clifft as its sampler; and a case is a circuit by both files, so a Stim-sampled shard of the
    same circuit.stim never pools into it."""
    ada = key(svc)
    assert submit(client, ada, result(claim(client, ada, "surface3/grid4x4"), errors=60))["status"] == "accepted"
    bad = copy.deepcopy(MANIFEST3)
    bad["cases"][0]["gate_sets"]["ms"]["clifft_sha256"] = "C" * 64
    with pytest.raises(C.ManifestError, match="clifft_sha256"):
        C.check_manifest(bad)
    svc.add_campaign(copy.deepcopy(MANIFEST3))
    url = "/v1/campaigns/goal3-test@3/cases/surface3/grid4x4"
    assert client.get(url).json()["shots"] == 0                     # the same circuit.stim, another circuit
    c = claim_in(client, "goal3-test@3", ada, "surface3/grid4x4")
    assert (c["stim_sha256"], c["clifft_sha256"], c["sampler"]) == (STIM_A, LEAK, "clifft")
    clifft = {"name": "clifft", "version": "0.14.0", "workers": 4, "seeded": True, "execution": "online"}
    wrong = [(result(c), "clifft_sha256"),
             (result(c, clifft_sha256="d" * 64, sampler=clifft), "clifft_sha256"),
             (result(c, clifft_sha256=LEAK, sampler={"name": "sinter", "version": "1.15.0", "workers": 4,
                                                      "seeded": False}), "not sampled by Clifft or ScaLERQEC"),
             (result(c, clifft_sha256=LEAK), "not sampled by Clifft or ScaLERQEC")]
    for res, why in wrong:
        rec = submit_to(client, "goal3-test@3", ada, res)
        assert rec["status"] == "rejected" and why in rec["reason"], (why, rec["reason"])
    rec = submit_to(client, "goal3-test@3", ada, result(c, clifft_sha256=LEAK, sampler=clifft, errors=7))
    assert rec["status"] == "accepted", rec
    one = client.get(url).json()
    assert (one["shots"], one["errors"], one["campaigns"]) == (100, 7, ["goal3-test@3"])
    # ScaLERQEC's leakage sampler draws the same circuit.clifft (run.py --sampler scalerqec): its shard pools too
    assert C.LEAK_SAMPLERS == ("clifft", "scalerqec")
    c2 = claim_in(client, "goal3-test@3", ada, "surface3/grid4x4")
    scaler = {"name": "scalerqec", "version": "1.5.0", "workers": 4, "seeded": True}
    rec = submit_to(client, "goal3-test@3", ada, result(c2, clifft_sha256=LEAK, sampler=scaler, errors=5))
    assert rec["status"] == "accepted", rec
    one = client.get(url).json()
    assert (one["shots"], one["errors"]) == (200, 12)
    # and the Stim-sampled case keeps its own
    assert client.get("/v1/campaigns/goal3-test@1/cases/surface3/grid4x4").json()["errors"] == 60


# ---------------------------------------------------------------------- one test a case (2026-12-17)

def test_many_agreeing_shards_of_one_case_are_one_test_and_not_disputed_by_chance():
    """goal3-paper@10 disputed 54 of 231 cases, all one contributor's: up to 33 shards of a case, each tested
    against the rest at 95%, so some shard of an agreeing case "disagreed" by chance alone.  One test a case
    (Pearson's chi-square over binned results, family-wise 0.1%) disputes a case of agreeing shards about
    once in a thousand, and still finds the one shard that does not agree."""
    import random
    rnd = random.Random(20261217)
    target = {"errors": 200, "max_shots": 2_000_000, "shard_shots": 10_000, "min_contributors": 2}
    spec = {"target": target, "rounds": 3}

    def shard(i, rate, person="keyi"):
        return {"id": f"r{i}", "person": person, "by": person, "shots": 10_000,
                "errors": sum(rnd.random() < rate for _ in range(10_000))}
    agreeing = [shard(i, 2e-3) for i in range(33)]
    st = C.pool(spec, agreeing)
    assert st["status"] != "disputed" and st["disagreeing"] == []
    h = st["homogeneity"]
    assert h["alpha"] == C.DISPUTE_ALPHA == 1e-3 and h["p"] > C.DISPUTE_ALPHA and h["df"] == h["bins"] - 1
    assert set(st["agreement"].values()) == {"agrees"}
    # one shard sampled at three times the rate is found, and only it
    bad = agreeing[:32] + [{**shard(32, 6e-3), "id": "bad"}]
    st = C.pool(spec, bad)
    assert st["status"] == "disputed" and st["disagreeing"] == ["bad"]
    assert st["agreement"]["bad"] == "disagrees" and st["agreement"]["r0"] == "agrees"
    # the statistic is the textbook one, and its tail the chi-square's
    assert C.chi2_sf(10.828, 1) == pytest.approx(1e-3, rel=1e-3)
    assert C.chi2_sf(3.841, 1) == pytest.approx(0.05, rel=1e-3)
    assert C.chi2_sf(43.773, 30) == pytest.approx(0.05, rel=1e-3)


def test_a_batch_of_every_case_passes_over_one_that_waits_for_another_person(svc, client):
    """A case that has reached its target with a person's results waits only for another person: a batch, or
    the next task, gives that person no more of its shards (one contributor had claimed every case again and
    again, 33 shards of one).  Named alone, the case still takes the claim (another decoder)."""
    ada, bob = key(svc), key(svc, sub="8", name="Bob Babbage")
    for e in [30, 28, 35, 31]:                                   # target 100 errors: Ada alone reaches 124
        submit(client, ada, result(claim(client, ada, "surface3/grid4x4"), errors=e))
    got = claims(client, ada)
    assert [c["case"] for c in got["claims"]] == ["bb72/ring6"]
    assert [(s["case"], s["code"]) for s in got["skipped"]] == [("surface3/grid4x4", "reached_from_you")]
    # holding bb72/ring6 already, the next task has nothing for Ada; for Bob it is the case that waits for him
    r = client.post("/v1/campaigns/goal3-test@1/claim", headers=ada, json={})
    assert r.status_code == 409 and r.json()["error"]["code"] == "nothing_to_claim"
    assert [c["case"] for c in claims(client, bob)["claims"]] == ["surface3/grid4x4", "bb72/ring6"]
    # a batch naming it passes over it too; named alone, it is Ada's to claim (for another decoder, say)
    got = claims(client, ada, cases=["surface3/grid4x4"])
    assert got["claims"] == [] and got["skipped"][0]["code"] == "reached_from_you"
    assert claim(client, ada, "surface3/grid4x4")["case"] == "surface3/grid4x4"
