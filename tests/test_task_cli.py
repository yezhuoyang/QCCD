"""`qccd task ...` and the agent's qccd_task_* against a real official service on a loopback port.

The kit is a stub: its run.py takes the options the real one does (seed, shots, result, a decoder
it ships or a module of the person's own) and writes a fixed result (no sampling), so the test
checks the plumbing -- claim in a gate set, the kit's download and SHA-256, the command line, what
the client adds to the result, the upload and the record -- not stim."""

from __future__ import annotations

import hashlib
import io
import json
import socket
import threading
import time
import zipfile

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("uvicorn")

from qccd.official.service import OfficialService, create_app  # noqa: E402
from qccd.workspace import goal3tasks as G  # noqa: E402
from qccd.workspace.account import write_credential  # noqa: E402
from qccd.workspace.cli import main as qccd  # noqa: E402
from qccd.workspace.tasks import RELEASES_DIR  # noqa: E402

RUN_PY = '''import argparse, hashlib, json, os
ap = argparse.ArgumentParser()
ap.add_argument("--seed", type=int)
ap.add_argument("--shots", type=int)
ap.add_argument("--result")
ap.add_argument("--decoder")
ap.add_argument("--decoder-config")
ap.add_argument("--decoder-module")
ap.add_argument("--decoder-name")
ap.add_argument("--decoder-version")
a = ap.parse_args()
exp = json.load(open("experiment.json"))
dec = {"name": a.decoder or "pymatching", "config": json.loads(a.decoder_config or "{}")}
if a.decoder_module:
    path, _, factory = a.decoder_module.rpartition(":")
    text = open(path, encoding="utf-8").read()
    fn = os.path.basename(path)
    dec = {"name": a.decoder_name, "version": a.decoder_version, "config": dec["config"],
           "source": {"kind": "file", "filename": fn, "entry": fn[:-3] + ":" + factory,
                      "sha256": hashlib.sha256(text.encode()).hexdigest(), "text": text}}
json.dump({"schema": "qccd.goal3_result.v1", "campaign": exp["campaign"], "case": exp["case"],
           "stim_sha256": exp["stim_sha256"], "seed": a.seed, "shots": a.shots, "errors": 3,
           "decoder": dec, "versions": {"python": "3", "pymatching": "2.4.0", "ldpc": "2.4.1"}, "seconds": 0.1,
           "platform": "stub"}, open(a.result, "w"))
'''


def kit_zip(cid, case, stim) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("run.py", RUN_PY)
        z.writestr("experiment.json", json.dumps({"campaign": cid, "case": case, "stim_sha256": stim}))
        z.writestr("README.md", "a stub kit")
    return buf.getvalue()


def manifest(cid, kits):
    cases = []
    for code, point, gsets in (("surface3", "grid4x4", ("ms", "rzz")), ("rep5", "chain", ("ms",))):
        cid_case = f"{code}/{point}"
        c = {"id": cid_case, "code": code, "family": "Grid", "point": point, "release": "r@1", "rounds": 3,
             "ions": 17, "T_round_ms": 1.0, "rule_set": "grid-deck", "rules_failed": [],
             "decoder": {"name": "pymatching", "label": "MWPM", "config": {}},
             "target": {"errors": 6, "max_shots": 1000, "shard_shots": 50, "min_contributors": 2}, "gate_sets": {}}
        for gs in gsets:
            stim = hashlib.sha256(f"{cid_case} {gs}".encode()).hexdigest()
            data = kit_zip(cid, cid_case, stim)
            url = f"kits/{code}/{point}" + ("" if gs == "ms" else f"-{gs}") + ".zip"
            p = kits / cid / url[len("kits/"):]
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
            c["gate_sets"][gs] = {"stim_sha256": stim, "kit": {"url": url, "sha256": hashlib.sha256(data).hexdigest(),
                                                               "bytes": len(data)}}
        if gsets == ("ms",):
            c["gate_sets_refused"] = {"rzz": "a stub that has no rzz circuit"}
        cases.append(c)
    return {"schema": "qccd.goal3_campaign.v1", "id": cid, "title": "stub campaign", "created": "2026-11-30",
            "source": {}, "model": {}, "seed_base": 7, "cases": cases}


@pytest.fixture
def world(tmp_path, monkeypatch):
    import uvicorn
    monkeypatch.setenv("QCCD_CREDENTIALS", str(tmp_path / "home" / "credentials.json"))
    monkeypatch.setenv("QCCD_TASKS_DIR", str(tmp_path / "home" / "tasks"))
    svc = OfficialService(f"sqlite:///{tmp_path / 'o.db'}", RELEASES_DIR, tmp_path / "artifacts",
                          kits_dir=tmp_path / "kits")
    svc.add_campaign(manifest("stub@1", tmp_path / "kits"))
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    server = uvicorn.Server(uvicorn.Config(create_app(svc), host="127.0.0.1", port=port, log_level="warning"))
    th = threading.Thread(target=server.run, daemon=True)
    th.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    url = f"http://127.0.0.1:{port}"
    monkeypatch.setenv("QCCD_OFFICIAL_URL", url)
    # a person's key would come from `qccd login`; an operator's token is stored the same way
    write_credential(url, {"token": svc.create_uploader("Ada's box")})
    yield {"svc": svc, "url": url, "tmp": tmp_path}
    server.should_exit = True
    th.join(timeout=10)


def test_task_next_claims_fetches_runs_and_submits(world, capsys):
    assert qccd(["task", "next", "--repeat", "2"]) == 0
    out = capsys.readouterr().out
    assert out.count("accepted") == 2 and "surface3/grid4x4" in out and "rep5/chain" in out
    assert "seed 7000000" in out and "3 errors / 50 shots" in out and "by Ada's box" in out
    assert "ms  pymatching 2.4.0" in out                  # the gate set and the version the client filled in
    one = world["svc"].case_record("stub@1", "surface3/grid4x4")
    assert one["shots"] == 50 and one["errors"] == 3 and one["contributors"] == ["Ada's box"]
    # the kit was checked and kept; a second shard of the same case does not download it again
    assert (world["tmp"] / "home" / "tasks" / "kits" / "stub@1" / "surface3" / "grid4x4-ms" / "run.py").is_file()
    assert qccd(["task", "run", "surface3/grid4x4"]) == 0
    assert "seed 7000001" in capsys.readouterr().out
    assert qccd(["task", "list"]) == 0
    out = capsys.readouterr().out
    assert "stub@1" in out and "surface3/grid4x4" in out and "6/6 errors" in out and "unfinished" in out
    assert qccd(["task", "run", "nonsense"]) == 2


def test_the_gate_set_and_the_decoder_are_chosen_on_the_command_line(world, capsys, tmp_path):
    # rzz: that gate set's kit, its circuit, its seed in the case's one sequence
    assert qccd(["task", "run", "surface3/grid4x4", "--gate-set", "rzz", "--decoder", "bposd",
                 "--decoder-config", '{"osd_order": 7}']) == 0
    out = capsys.readouterr().out
    assert "accepted" in out and "rzz  bposd 2.4.1" in out and "seed 7000000" in out
    rec = world["svc"].case_record("stub@1", "surface3/grid4x4")
    v = rec["variants"][0]
    assert (v["gate_set"], v["decoder"], v["reference"]) == ("rzz", {"name": "bposd", "version": "2.4.1",
                                                                     "config": {"osd_order": 7}}, False)
    assert rec["status"] == "unfinished" and rec["reference_vid"] is None
    assert qccd(["task", "run", "rep5/chain", "--gate-set", "rzz"]) == 1
    assert "has no rzz circuit: a stub that has no rzz circuit" in capsys.readouterr().err
    # a decoder of one's own: the module passes through, the description and URL are written into the result
    mod = tmp_path / "zero_decoder.py"
    mod.write_text("def make(dem):\n    return None\n")
    assert qccd(["task", "run", "surface3/grid4x4", "--decoder-module", f"{mod}:make", "--decoder-name", "zero",
                 "--decoder-version", "0.1", "--decoder-description", "Predicts no flip.",
                 "--decoder-url", "https://example.org/zero"]) == 0
    out = capsys.readouterr().out
    assert "accepted" in out and "zero 0.1" in out
    rec = world["svc"].case_record("stub@1", "surface3/grid4x4")
    mine = [r for r in rec["results"] if r["decoder"]["name"] == "zero"][0]
    sha = hashlib.sha256(mod.read_text().encode()).hexdigest()       # the text as run.py read it
    assert mine["decoder"]["source"]["sha256"] == sha and mine["decoder"]["description"] == "Predicts no flip."
    assert world["svc"].decoder_source(sha)["text"] == mod.read_text()
    # without the description the server says why
    assert qccd(["task", "run", "surface3/grid4x4", "--decoder-module", f"{mod}:make", "--decoder-name", "zero",
                 "--decoder-version", "0.1"]) == 1
    assert "needs a description" in capsys.readouterr().out
    assert qccd(["task", "run", "surface3/grid4x4", "--decoder", "bposd", "--decoder-module", f"{mod}:make"]) == 1


def test_task_submit_sends_a_result_run_by_hand_and_says_why_one_is_rejected(world, capsys):
    c = G.claim("stub@1", "rep5/chain")
    res = {"schema": "qccd.goal3_result.v1", "campaign": "stub@1", "case": "rep5/chain",
           "stim_sha256": c["stim_sha256"], "gate_set": "ms", "seed": c["seed"], "shots": c["shots"] + 1,
           "errors": 1, "decoder": {"name": "pymatching", "version": "2.4.0", "config": {}}}
    f = world["tmp"] / "result.json"
    f.write_text(json.dumps(res))
    assert qccd(["task", "submit", str(f)]) == 1
    assert "rejected" in capsys.readouterr().out
    # a decoder of one's own, decoded by hand: the description and URL are added at submit time
    text = "def make(dem):\n    return None\n"
    f.write_text(json.dumps({**res, "shots": c["shots"], "decoder": {
        "name": "mine", "version": "1", "config": {},
        "source": {"kind": "file", "filename": "mine.py", "entry": "mine:make",
                   "sha256": hashlib.sha256(text.encode()).hexdigest(), "text": text}}}))
    assert qccd(["task", "submit", str(f), "--decoder-description", "Mine.", "--decoder-url",
                 "https://example.org/mine"]) == 0
    assert "accepted" in capsys.readouterr().out
    assert json.loads(f.read_text())["decoder"]["url"] == "https://example.org/mine"      # the file is what was sent


def test_a_kit_that_is_not_the_manifests_is_never_run(world, capsys):
    p = world["tmp"] / "kits" / "stub@1" / "surface3" / "grid4x4.zip"
    p.write_bytes(b"tampered")
    assert qccd(["task", "run", "surface3/grid4x4"]) == 1
    assert "could not be fetched with the manifest's SHA-256" in capsys.readouterr().err
    assert not (world["tmp"] / "home" / "tasks" / "kits" / "stub@1" / "surface3" / "grid4x4-ms").exists()


def test_the_agents_tools_take_list_and_submit_through_the_workspace(world, tmp_path):
    from qccd.workspace import features as F
    from qccd.workspace.app import Workspace
    ws = Workspace.init(tmp_path / "ws", "ghz4@1")
    try:
        class Backend:          # what the MCP adapter does: the tool's service call, in process
            def call(self, method, path, body=None, timeout=None):
                if path.startswith("/api/tasks?") or path == "/api/tasks":
                    return ws.goal3_tasks(None)
                if path == "/api/tasks/submit":
                    return ws.goal3_task_submit({"kind": "agent", "id": "agent:test"}, body["path"],
                                                body.get("decoder_description"), body.get("decoder_url"))
                if path == "/api/jobs":
                    return ws.start_job({"kind": "agent", "id": "agent:test"}, body["kind"], body["params"])
                return ws.job(path.rsplit("/", 1)[1])
        be = Backend()
        lst = F.BY_NAME["qccd_task_list"].call(be, {})
        assert lst["campaign"] == "stub@1" and [c["case"] for c in lst["cases"]] == ["surface3/grid4x4", "rep5/chain"]
        assert lst["cases"][0]["gate_sets"] == ["ms", "rzz"]
        out = F.BY_NAME["qccd_task_next"].call(be, {"case": "rep5/chain", "wait_s": 50})
        assert out["status"] == "succeeded", out
        assert out["records"][0]["status"] == "accepted" and out["records"][0]["case"] == "rep5/chain"
        # the agent picks the gate set and a decoder of the person's own, a file in the workspace
        (ws.root / "zero_decoder.py").write_text("def make(dem):\n    return None\n")
        out = F.BY_NAME["qccd_task_next"].call(be, {"case": "surface3/grid4x4", "gate_set": "rzz", "wait_s": 50,
                                                    "decoder_module": "zero_decoder.py:make", "decoder_name": "zero",
                                                    "decoder_version": "0.1", "decoder_description": "No flips.",
                                                    "decoder_url": "https://example.org/zero"})
        assert out["status"] == "succeeded", out
        r = out["records"][0]
        assert (r["gate_set"], r["decoder"]["name"], r["decoder"]["source"]["filename"]) == ("rzz", "zero",
                                                                                            "zero_decoder.py")
        lst = F.BY_NAME["qccd_task_list"].call(be, {})
        assert any(v["variant"].startswith("rzz zero 0.1") for v in lst["cases"][0]["variants"])
        c = G.claim("stub@1", "rep5/chain")
        (ws.root / "r.json").write_text(json.dumps({
            "schema": "qccd.goal3_result.v1", "campaign": "stub@1", "case": "rep5/chain",
            "stim_sha256": c["stim_sha256"], "gate_set": "ms", "seed": c["seed"], "shots": c["shots"], "errors": 2,
            "decoder": {"name": "pymatching", "version": "2.4.0", "config": {}}}))
        got = F.BY_NAME["qccd_task_submit"].call(be, {"path": "r.json"})
        assert got["record"]["status"] == "accepted" and "accepted" in got["line"]
        with pytest.raises(Exception):
            F.BY_NAME["qccd_task_submit"].call(be, {"path": "../outside.json"})
    finally:
        ws.close()


# ---------------------------------------------------------------------- nobody signed in: the job waits

def _tool_backend(ws):
    class Backend:              # what the MCP adapter does: the tool's service call, in process
        def call(self, method, path, body=None, timeout=None):
            if path == "/api/jobs":
                return ws.start_job({"kind": "agent", "id": "agent:test"}, body["kind"], body["params"])
            return ws.job(path.rsplit("/", 1)[1])
    return Backend()


def _until(pred, what, timeout=30):
    t0 = time.time()
    while time.time() - t0 < timeout:
        v = pred()
        if v:
            return v
        time.sleep(0.1)
    raise AssertionError(f"timed out waiting for {what}")


def test_a_task_job_waits_for_the_person_to_sign_in_and_then_goes_on_by_itself(world, tmp_path):
    """An agent asked to do Goal 3 on a computer nobody signed in on: the job does not fail. It
    waits, its card offers Sign in, the agent is told to say so (not to ask for a go-ahead), and
    the person's sign-in -- here, the key appearing in the credentials file, as `qccd login` or the
    Studio leaves it -- lets the same job claim, sample and submit."""
    from qccd.workspace import features as F
    from qccd.workspace.app import Workspace
    from qccd.workspace.account import credential
    tok = credential(world["url"])["token"]
    write_credential(world["url"], None)                 # nobody is signed in here
    ws = Workspace.init(tmp_path / "ws", "ghz4@1")
    try:
        out = F.BY_NAME["qccd_task_next"].call(_tool_backend(ws), {"case": "rep5/chain", "wait_s": 3})
        assert out["status"] == "running" and out["progress"]["stage"] == "signin", out
        assert "Sign in" in out["next"] and "go ahead" in out["next"]
        jid = out["job_id"]
        card = ws._task_card(0, jid, ws.job(jid))
        assert card["type"] == "task" and card["signin"]["signed_in"] is False and card["signin"]["pending"] is None
        assert "sign in" in card["progress"] and "token" not in json.dumps(card)
        assert world["svc"].db.one("SELECT COUNT(*) AS n FROM task_claims")["n"] == 0    # nothing claimed yet
        write_credential(world["url"], {"token": tok})                                  # the person signed in
        j = _until(lambda: (lambda x: x if x["status"] not in ("queued", "running") else None)(ws.job(jid)), "the job")
        assert j["status"] == "succeeded", j
        assert j["result"]["records"][0]["status"] == "accepted" and j["result"]["records"][0]["case"] == "rep5/chain"
        card = ws._task_card(0, jid, j)
        assert "signin" not in card and card["lines"] and "accepted" in card["lines"][0]
    finally:
        ws.close()


def test_a_task_job_nobody_signs_in_for_gives_up_and_one_can_be_cancelled(world, tmp_path, monkeypatch):
    from qccd.workspace.app import Workspace
    write_credential(world["url"], None)
    monkeypatch.setattr(G, "SIGNIN_WAIT_S", 1.5)
    ws = Workspace.init(tmp_path / "ws", "ghz4@1")
    try:
        jid = ws.start_job({"kind": "agent", "id": "agent:test"}, "task", {"case": "rep5/chain"})["job_id"]
        j = _until(lambda: (lambda x: x if x["status"] not in ("queued", "running") else None)(ws.job(jid)), "the job")
        assert j["status"] == "failed" and j["result"]["refusal"] == "not_signed_in", j
        assert "nobody signed in" in j["result"]["summary"]
        monkeypatch.setattr(G, "SIGNIN_WAIT_S", 60)
        jid = ws.start_job({"kind": "agent", "id": "agent:test"}, "task", {"case": "rep5/chain"})["job_id"]
        _until(lambda: (ws.job(jid).get("progress") or {}).get("stage") == "signin", "the wait")
        ws.cancel_job({"kind": "human", "id": "view:test"}, jid)
        j = _until(lambda: (lambda x: x if x["status"] not in ("queued", "running") else None)(ws.job(jid)), "the job",
                   timeout=15)
        assert j["status"] == "cancelled", j
        assert world["svc"].db.one("SELECT COUNT(*) AS n FROM task_claims")["n"] == 0
    finally:
        ws.close()


def test_a_key_the_server_refuses_waits_for_a_new_sign_in(world, tmp_path):
    """A key signed out or revoked on the site: the claim is refused (401), and the job waits for
    the person to sign in again instead of failing; the CLI says to sign in again."""
    from qccd.workspace.app import Workspace
    from qccd.workspace.account import credential
    tok = credential(world["url"])["token"]
    write_credential(world["url"], {"token": "revoked-key", "account": {"id": "a1", "name": "Ada"}})
    with pytest.raises(G.TaskError) as e:
        G.claim("stub@1", "rep5/chain")
    assert e.value.code == "signed_out" and "sign in again" in str(e.value)
    ws = Workspace.init(tmp_path / "ws", "ghz4@1")
    try:
        jid = ws.start_job({"kind": "agent", "id": "agent:test"}, "task", {"case": "rep5/chain"})["job_id"]
        p = _until(lambda: (lambda x: x if x.get("stage") == "signin" else None)(ws.job(jid).get("progress") or {}),
                   "the wait")
        assert "no longer accepts" in p["message"] and "sign in again" in p["message"]
        write_credential(world["url"], {"token": tok})
        j = _until(lambda: (lambda x: x if x["status"] not in ("queued", "running") else None)(ws.job(jid)), "the job")
        assert j["status"] == "succeeded" and j["result"]["records"][0]["status"] == "accepted", j
    finally:
        ws.close()
