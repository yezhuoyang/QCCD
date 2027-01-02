"""The official submission service, in a local development deployment (SQLite, inline
grader subprocess).  The PostgreSQL + container deployment runs the same code paths; see
deploy/official/ for what that adds and what was not exercised here."""

from __future__ import annotations

import io
import json
import time
import zipfile
from pathlib import Path

import pytest

from qccd.official.service import OfficialError, OfficialService, create_app
from qccd.official.worker import process_one
from qccd.workspace.app import Workspace
from qccd.workspace.bundle import archive_bundle, read_bundle
from qccd.toolchain import Toolchain
from qccd.workspace.evaluator import comparable
from qccd.workspace.publish import compare_reports
from qccd.releases import RELEASES_DIR

TC = Toolchain.discover()
HUMAN = {"kind": "human", "id": "cli"}


@pytest.fixture(scope="module")
def local(tmp_path_factory):
    """A graded local submission to upload (compiled with the real toolchain)."""
    if TC.qccdc is None or TC.qcheck is None:
        pytest.skip("toolchain not built")
    ws = Workspace.init(tmp_path_factory.mktemp("l") / "ws", "ghz4@1")

    def wait(jid):
        while ws.job(jid)["status"] not in ("succeeded", "failed", "internal_error", "cancelled", "timeout"):
            time.sleep(0.3)
        return ws.job(jid)
    j = wait(ws.start_job(HUMAN, "compile", {})["job_id"])
    ws.apply_change_set({"expected_revision": 0, "request_id": "a", "mode": "apply",
                         "operations": [j["result"]["adopt_with"]]}, HUMAN)
    s = ws.submit_local(HUMAN, profile="reference")
    wait(s["job_id"])
    sub = ws.submission(s["submission_id"])
    b = read_bundle(ws.root / sub["snapshot"]["dir"] / "bundle")
    yield {"ws": ws, "archive": archive_bundle(b), "report": sub["report"], "digest": b.digest}
    ws.close()


@pytest.fixture
def svc(tmp_path):
    return OfficialService(f"sqlite:///{tmp_path / 'o.db'}", RELEASES_DIR, tmp_path / "artifacts")


def test_uploads_fail_closed_without_configured_uploaders(svc, monkeypatch):
    monkeypatch.delenv("QCCD_OFFICIAL_DEV", raising=False)
    monkeypatch.setenv("QCCD_OFFICIAL_DEV_TOKEN", "dev-secret")
    for tok in (None, "", "dev-secret", "qccd_guess"):
        with pytest.raises(OfficialError) as e:
            svc.authenticate(tok, "127.0.0.1")
        assert e.value.status == 401


def test_the_development_token_is_explicit_and_loopback_only(svc, monkeypatch):
    monkeypatch.setenv("QCCD_OFFICIAL_DEV", "1")
    monkeypatch.setenv("QCCD_OFFICIAL_DEV_TOKEN", "dev-secret")
    assert svc.authenticate("dev-secret", "127.0.0.1")["name"] == "development"
    with pytest.raises(OfficialError):
        svc.authenticate("dev-secret", "10.0.0.7")


def test_tasks_come_from_the_servers_own_releases(svc):
    assert "ghz4@1" in svc.releases
    up = svc.authenticate(svc.create_uploader("t"), "10.0.0.1")
    with pytest.raises(OfficialError) as e:
        svc.submit(up, b"PK\x05\x06" + b"\0" * 18, task="bogus@9")
    assert e.value.code == "unknown_task"


def test_a_compiler_boards_leaderboard_names_no_gate_set(svc):
    """A compiler suite takes a compiler, not a program in a gate set: its leaderboard answers
    with an empty list where a design board names the gate sets it takes (/board/ asks for both)."""
    assert svc.is_suite("suite@1")
    board = svc.leaderboard("suite@1")
    assert board["track"] == "compiler" and board["gate_sets"] == []
    assert svc.leaderboard("ghz4@1")["gate_sets"]


@pytest.mark.compiler
@pytest.mark.checker
def test_upload_is_idempotent_and_graded_independently(svc, local, tmp_path):
    token = svc.create_uploader("alice")
    up = svc.authenticate(token, "10.0.0.1")
    a = svc.submit(up, local["archive"], task="ghz4@1", visibility="public", display_name="alice/ghz")
    assert a["status"] == "queued" and a["bundle_digest"] == local["digest"]
    b = svc.submit(up, local["archive"], task="ghz4@1")
    assert b["duplicate"] and b["submission_id"] == a["submission_id"]
    assert process_one(svc, tmp_path / "spool", inline=True, releases=RELEASES_DIR)
    s = svc.submission(a["submission_id"], None)
    assert s["status"] == "eligible" and s["report"]["eligible"]
    server = svc.report(a["submission_id"], None)
    parity = compare_reports(local["report"], server)
    assert parity["same_inputs"] and parity["eligibility_agrees"]
    assert parity["stage_differences"] == {} and parity["metric_differences"] == []
    assert comparable(local["report"])["metrics"] == comparable(server)["metrics"]
    board = svc.leaderboard("ghz4@1")
    assert [r["id"] for r in board["rows"]] == [a["submission_id"]]
    assert board["evaluator_policy"] == svc.evaluator_policy


@pytest.mark.compiler
@pytest.mark.checker
def test_a_leaderboard_entry_opens_its_animation_its_files_and_its_bundle(svc, local, tmp_path):
    """A public entry: the leaderboard carries every metric (a reader ranks by any of them), and
    the entry opens the studio page the grader drew from the graded bundle, each bundle file and
    the whole archive.  A private one opens nothing for anyone but its owner."""
    from starlette.testclient import TestClient
    up = svc.authenticate(svc.create_uploader("frank"), "10.0.0.1")
    a = svc.submit(up, local["archive"], task="ghz4@1", visibility="public", display_name="frank's chain")
    assert process_one(svc, tmp_path / "spool", inline=True, releases=RELEASES_DIR)
    board = svc.leaderboard("ghz4@1")
    row = board["rows"][0]
    assert row["by"] == "frank" and row["display_name"] == "frank's chain"
    assert set(row["metrics"]) >= {m["name"] for m in board["metrics"]} and row["metrics"][board["rank_by"]] == row["rank_value"]
    assert all({"name", "better", "unit"} <= set(m) for m in board["metrics"])
    sid = a["submission_id"]
    page = svc.artifacts / "pages" / f"{sid}.html"
    assert page.exists(), "the grader drew no page"
    c = TestClient(create_app(svc))
    r = c.get(f"/v1/submissions/{sid}/page")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html") and 'name="qccd-page"' in r.text
    for name in svc.READABLE[:5]:
        f = c.get(f"/v1/submissions/{sid}/files/{name}")
        assert f.status_code == 200 and json.loads(f.content), name
    assert c.get(f"/v1/submissions/{sid}/files/report.json").status_code == 404
    z = c.get(f"/v1/submissions/{sid}/bundle.zip")
    assert z.status_code == 200 and z.content == local["archive"]
    # the page is made from an uploaded bundle: it runs sandboxed, never as a page of the site
    csp = r.headers["content-security-policy"]
    assert csp.startswith("sandbox") and "allow-same-origin" not in csp
    assert z.headers["x-content-type-options"] == "nosniff"
    # an entry graded before pages existed has none until a regrade draws it; the service never draws
    page.unlink()
    g = c.get(f"/v1/submissions/{sid}/page")
    assert g.status_code == 404 and g.json()["error"]["code"] == "no_page"
    svc.regrade("ghz4@1")
    while process_one(svc, tmp_path / "spool", inline=True, releases=RELEASES_DIR):
        pass
    assert page.exists() and c.get(f"/v1/submissions/{sid}/page").status_code == 200
    # private: nothing opens for a stranger
    q = svc.submit(svc.authenticate(svc.create_uploader("gina"), "10.0.0.3"), local["archive"],
                   task="ghz4@1", visibility="private")
    process_one(svc, tmp_path / "spool", inline=True, releases=RELEASES_DIR)
    for path in ("page", "files/device.arch.json", "bundle.zip"):
        assert c.get(f"/v1/submissions/{q['submission_id']}/{path}").status_code == 404


@pytest.mark.compiler
@pytest.mark.checker
def test_a_page_drawn_from_a_bundle_escapes_the_names_in_it(local, tmp_path):
    """The page is drawn from an uploaded bundle: a name made to end the <title> early stays text.
    (A device's name is held to an identifier by its schema; a programme's name is free text.)"""
    from qccd.arch.device import Architecture
    from qccd.cost.models import corrected_model
    from qccd.ir.tsir import TSIR
    from qccd.verify import verify
    from qccd.viz.render import render_html
    from qccd.workspace.bundle import extract_archive
    extract_archive(local["archive"], tmp_path / "b")
    arch = Architecture.from_json(json.loads((tmp_path / "b" / "device.arch.json").read_text(encoding="utf-8")))
    doc = json.loads((tmp_path / "b" / "program.tsir.json").read_text(encoding="utf-8"))
    doc["name"] = "</title><script>alert(1)</script>"
    prog = TSIR.from_json(doc)
    model = corrected_model("qccdsim_jones")
    out = render_html(arch, prog, verify(prog, arch, model).result, model, tmp_path / "p.html")
    page = Path(out).read_text(encoding="utf-8")
    assert "<script>alert(1)" not in page and "&lt;/title&gt;&lt;script&gt;alert(1)" in page


@pytest.mark.compiler
@pytest.mark.checker
def test_an_entry_page_shows_the_rules_its_grade_judged(local, tmp_path):
    """The page's Rules pane carries the graded rule set rule by rule, as the grade judged it,
    with the rules only the rule language has (R0, R24, R25, R34, R42, R44): the legacy verifier
    the page also replays reports none of them.  On 2026-12-03 a regrade made 85 entries
    ineligible for R34 and R42 while their redrawn pages showed every rule holding."""
    import re
    from qccd.arch.device import Architecture
    from qccd.cost.models import corrected_model
    from qccd.ir.tsir import TSIR
    from qccd.official.pages import render_entry_page
    from qccd.verify import verify
    from qccd.workspace.bundle import extract_archive
    from qccd.workspace.evaluator import entry_rules
    from qccd.releases import TaskRelease
    release = TaskRelease.load(RELEASES_DIR / "ghz4@1")
    extract_archive(local["archive"], tmp_path / "b")
    html = render_entry_page(tmp_path / "b", release, tmp_path / "p.html").read_text(encoding="utf-8")
    view = json.loads(re.search(r'<script id="data"[^>]*>(.*?)</script>', html, re.S).group(1))["ruleset"]
    graded = next(s for s in local["report"]["stages"] if s["id"] == "rules")["detail"]
    assert view["ruleset"] == graded["ruleset"]
    assert {r["id"] for r in view["results"]} >= {"R0", "R24", "R25", "R34", "R42", "R44"}
    assert sorted(r["id"] for r in view["results"] if r["verdict"] == "fails") == sorted(graded["ruleset_fails"])

    # a programme that leaves out one of the circuit's two-qubit gates: R24 fails on the page,
    # where the legacy verifier, which has no R24, finds nothing to say about it
    arch = Architecture.from_json(json.loads((tmp_path / "b" / "device.arch.json").read_text(encoding="utf-8")))
    doc = json.loads((tmp_path / "b" / "program.tsir.json").read_text(encoding="utf-8"))
    cut = next(i for i, x in enumerate(doc["instructions"]) if x["type"] == "gate" and x.get("gate") in ("MS", "RZZ"))
    doc["instructions"].pop(cut)
    prog = TSIR.from_json(doc)
    model = corrected_model(release.manifest["physics"].get("rank_table", "qccdsim_jones"))
    cert = json.loads((tmp_path / "b" / "certificate.qcert.json").read_text(encoding="utf-8"))
    got = entry_rules(release, arch, prog, model, cert=cert)
    assert "R24" in {r["id"] for r in got["view"]["results"] if r["verdict"] == "fails"}
    assert "R24" not in (verify(prog, arch, model).rules.summary().get("failed") or [])


@pytest.mark.compiler
@pytest.mark.checker
def test_qccd_grade_reproduces_a_downloaded_entry(svc, local, tmp_path, capsys):
    """Reproduce: download an entry's bundle.zip and `qccd grade` it here; on the same machine
    the metrics are the server's (a logical error rate elsewhere is a sample of its own)."""
    from starlette.testclient import TestClient
    from qccd.workspace.cli import main
    up = svc.authenticate(svc.create_uploader("hana"), "10.0.0.1")
    sid = svc.submit(up, local["archive"], task="ghz4@1", visibility="public")["submission_id"]
    assert process_one(svc, tmp_path / "spool", inline=True, releases=RELEASES_DIR)
    z = tmp_path / "entry.zip"
    z.write_bytes(TestClient(create_app(svc)).get(f"/v1/submissions/{sid}/bundle.zip").content)
    capsys.readouterr()
    assert main(["grade", str(z), "--json"]) == 0
    mine = json.loads(capsys.readouterr().out)
    assert comparable(mine)["metrics"] == comparable(svc.report(sid, None))["metrics"]


@pytest.mark.compiler
@pytest.mark.checker
def test_a_new_template_redraws_every_entry_page_without_grading_again(svc, local, tmp_path):
    """`worker redraw`: every graded entry's page drawn again from its stored archive, and the
    reports untouched (a regrade would sample the logical error rate again)."""
    from qccd.official.worker import redraw
    up = svc.authenticate(svc.create_uploader("ivy"), "10.0.0.1")
    sid = svc.submit(up, local["archive"], task="ghz4@1", visibility="public")["submission_id"]
    assert process_one(svc, tmp_path / "spool", inline=True, releases=RELEASES_DIR)
    page = svc.artifacts / "pages" / f"{sid}.html"
    page.write_text("an old page", encoding="utf-8")
    reports = svc.db.all("SELECT id FROM reports WHERE submission=?", (sid,))
    r = redraw(svc, RELEASES_DIR)
    assert r["drawn"] == 1 and r["failed"] == []
    assert 'name="qccd-page"' in page.read_text(encoding="utf-8")
    assert svc.db.all("SELECT id FROM reports WHERE submission=?", (sid,)) == reports


@pytest.mark.compiler
@pytest.mark.checker
def test_stored_bundles_lose_the_submitters_checkout_path_and_are_graded_again(svc, local, tmp_path):
    """A bundle uploaded before c230f11 carried the submitter's checkout in its program's
    provenance (`meta.prov.root`), served to anyone.  `thin_stored_provenance` stores it thinned
    as a bundle is written today, under its new digest, deletes the old archive, and queues the
    submission so its report names the bundle the server keeps (the user, 2026-10-23)."""
    from starlette.testclient import TestClient
    from qccd.workspace.bundle import BUNDLE_FILES, canonical_bytes, extract_archive
    old = tmp_path / "old"
    extract_archive(local["archive"], old)
    prog = json.loads((old / BUNDLE_FILES["program"]).read_text(encoding="utf-8"))
    prog.setdefault("meta", {}).setdefault("prov", {})["root"] = "C:\\Users\\someone\\QCCD-wt\\integ"
    data = canonical_bytes(prog)
    (old / BUNDLE_FILES["program"]).write_bytes(data)
    man = json.loads((old / "manifest.json").read_text(encoding="utf-8"))
    man["files"]["program"].update(digest="sha256:" + __import__("hashlib").sha256(data).hexdigest(), bytes=len(data))
    (old / "manifest.json").write_bytes(canonical_bytes(man))
    old_archive = archive_bundle(read_bundle(old))
    up = svc.authenticate(svc.create_uploader("jo"), "10.0.0.1")
    sid = svc.submit(up, old_archive, task="ghz4@1", visibility="public")["submission_id"]
    assert process_one(svc, tmp_path / "spool", inline=True, releases=RELEASES_DIR)
    c = TestClient(create_app(svc))
    assert b"someone" in c.get(f"/v1/submissions/{sid}/files/program.tsir.json").content
    before = svc.db.one("SELECT bundle_digest, archive_sha256 FROM submissions WHERE id=?", (sid,))

    assert [x["id"] for x in svc.thin_stored_provenance()["changed"]] == [sid]          # a dry run lists it
    assert svc.db.one("SELECT bundle_digest FROM submissions WHERE id=?", (sid,))["bundle_digest"] == before["bundle_digest"]
    r = svc.thin_stored_provenance(apply=True)
    assert r["skipped"] == [] and [x["id"] for x in r["changed"]] == [sid]
    after = svc.db.one("SELECT bundle_digest, archive_sha256 FROM submissions WHERE id=?", (sid,))
    assert after["bundle_digest"] != before["bundle_digest"]
    assert not (svc.artifacts / f"{before['archive_sha256']}.zip").exists()
    assert b"someone" not in c.get(f"/v1/submissions/{sid}/files/program.tsir.json").content
    assert b"Users" not in c.get(f"/v1/submissions/{sid}/files/program.tsir.json").content
    # graded again: the current report is eligible and names the bundle the server keeps
    while process_one(svc, tmp_path / "spool", inline=True, releases=RELEASES_DIR):
        pass
    rep = svc.report(sid, None)
    assert rep["eligibility"]["eligible"] and rep["bundle"]["digest"] == after["bundle_digest"]
    assert svc.thin_stored_provenance()["changed"] == []                                  # nothing left to thin


@pytest.mark.compiler
@pytest.mark.checker
def test_wrong_task_and_tampered_archives_are_refused(svc, local):
    up = svc.authenticate(svc.create_uploader("bob"), "10.0.0.1")
    z = zipfile.ZipFile(io.BytesIO(local["archive"]))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as out:
        for info in z.infolist():
            data = z.read(info.filename)
            if info.filename == "device.arch.json":
                d = json.loads(data)
                d["name"] = "tampered"
                data = json.dumps(d).encode()
            out.writestr(info.filename, data)
    with pytest.raises(OfficialError) as e:
        svc.submit(up, buf.getvalue(), task="ghz4@1")
    assert e.value.code == "bundle_digest_mismatch"


@pytest.mark.compiler
@pytest.mark.checker
def test_private_submissions_are_hidden_and_regrades_keep_history(svc, local, tmp_path):
    t1, t2 = svc.create_uploader("carol"), svc.create_uploader("dave")
    carol, dave = svc.authenticate(t1, "10.0.0.1"), svc.authenticate(t2, "10.0.0.2")
    s = svc.submit(carol, local["archive"], task="ghz4@1", visibility="private")
    process_one(svc, tmp_path / "spool", inline=True, releases=RELEASES_DIR)
    assert svc.submission(s["submission_id"], carol)["status"] == "eligible"
    for who in (dave, None):
        with pytest.raises(OfficialError):
            svc.submission(s["submission_id"], who)
    assert svc.leaderboard("ghz4@1")["rows"] == []
    assert svc.regrade("ghz4@1") == 1
    process_one(svc, tmp_path / "spool", inline=True, releases=RELEASES_DIR)
    reps = svc.db.all("SELECT id, superseded_by FROM reports WHERE submission=?", (s["submission_id"],))
    assert len(reps) == 2 and sum(1 for r in reps if r["superseded_by"] is None) == 1


def test_http_api_requires_a_token_and_returns_an_id_at_once(svc, local):
    from starlette.testclient import TestClient
    c = TestClient(create_app(svc))
    assert c.get("/v1/health").json()["ok"]
    assert any(t["id"] == "ghz4@1" for t in c.get("/v1/tasks").json()["tasks"])
    assert c.post("/v1/submissions", content=b"x", headers={"X-QCCD-Task": "ghz4@1"}).status_code == 401
    tok = svc.create_uploader("erin")
    r = c.post("/v1/submissions", content=local["archive"],
               headers={"Authorization": f"Bearer {tok}", "X-QCCD-Task": "ghz4@1", "Content-Type": "application/zip"})
    assert r.status_code == 202 and r.json()["status"] == "queued"
    assert c.get(f"/v1/submissions/{r.json()['submission_id']}/report").status_code == 409   # not graded yet


def test_goal_1_ranks_every_noise_2_memory_together(svc):
    """Goal 1 is one ranking across releases: every curated memory on the shared noise model, by
    the logical error rate per round per logical qubit (the user's decisions, 2026-10-21)."""
    g = svc.goal_board("goal1")
    assert "surface5xz_mem@1" in [r["id"] for r in g["releases"]]
    assert all(svc.releases[r["id"]].manifest["qec"]["noise"] == "qccd-noise@2" for r in g["releases"])
    assert g["rank_by"] == "ler_per_round_per_logical" and g["metrics"][0]["name"] == g["rank_by"]
    assert g["max_ions"] == 200 and g["rows"] == []
    with pytest.raises(OfficialError) as e:
        svc.goal_board("goal9")
    assert e.value.status == 404


def test_goal_1_measures_what_a_code_buys_logical_qubits_and_their_ions(svc, monkeypatch):
    """Logical qubits and ions per logical qubit are figures of merit beside the logical error
    rate (the user, 2026-10-21: FTL's target is 60 logical qubits within 2000 ions)."""
    def rows(task):
        exp = ({"ions": 144, "k": 12} if task.startswith("surface5xz") else {"ions": 98, "k": 1})
        return ([{"id": f"os_{task[:4]}", "display_name": "d", "by": "x", "created_at": 0, "rank_value": None,
                  "metrics": {"ler_per_round": 1e-4 * exp["k"]}, "experiment": exp}], {})
    monkeypatch.setattr(svc, "_ranked_rows", rows)
    g = svc.goal_board("goal1")
    names = [m["name"] for m in g["metrics"]]
    assert names[:4] == ["ler_per_round_per_logical", "logical_qubits", "ions", "ions_per_logical_qubit"]
    better = {m["name"]: m["better"] for m in g["metrics"]}
    assert better["logical_qubits"] == "high" and better["ions_per_logical_qubit"] == "low"
    big = next(r for r in g["rows"] if r["experiment"]["k"] == 12)
    assert big["metrics"]["logical_qubits"] == 12 and big["metrics"]["ions_per_logical_qubit"] == 12.0
    assert g["ftl_target"] == {"logical_qubits": 60, "ions": 2000}
