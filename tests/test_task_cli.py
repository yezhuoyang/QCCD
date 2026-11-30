"""`qccd task ...` and the agent's qccd_task_* against a real official service on a loopback port.

The kit is a stub: its run.py writes a fixed result for the seed and shots it is given (no
sampling), so the test checks the plumbing -- claim, the kit's download and SHA-256, the command
line, the upload and the record -- not stim."""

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

STIM = "c" * 64
RUN_PY = '''import argparse, json
ap = argparse.ArgumentParser()
ap.add_argument("--seed", type=int)
ap.add_argument("--shots", type=int)
ap.add_argument("--result")
a = ap.parse_args()
exp = json.load(open("experiment.json"))
json.dump({"schema": "qccd.goal3_result.v1", "campaign": exp["campaign"], "case": exp["case"],
           "stim_sha256": exp["stim_sha256"], "seed": a.seed, "shots": a.shots, "errors": 3,
           "decoder": {"name": "pymatching", "config": {}}, "versions": {"python": "3"}, "seconds": 0.1,
           "platform": "stub"}, open(a.result, "w"))
'''


def kit_zip(cid, case) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("run.py", RUN_PY)
        z.writestr("experiment.json", json.dumps({"campaign": cid, "case": case, "stim_sha256": STIM}))
        z.writestr("README.md", "a stub kit")
    return buf.getvalue()


def manifest(cid, kits):
    cases = []
    for code, point in (("surface3", "grid4x4"), ("rep5", "chain")):
        cid_case = f"{code}/{point}"
        data = kit_zip(cid, cid_case)
        p = kits / cid / code / f"{point}.zip"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        cases.append({"id": cid_case, "code": code, "family": "Grid", "point": point, "release": "r@1", "rounds": 3,
                      "ions": 17, "T_round_ms": 1.0, "rule_set": "grid-deck", "rules_failed": [],
                      "decoder": {"name": "pymatching", "label": "MWPM", "config": {}}, "stim_sha256": STIM,
                      "kit": {"url": f"kits/{code}/{point}.zip", "sha256": hashlib.sha256(data).hexdigest(),
                              "bytes": len(data)},
                      "target": {"errors": 6, "max_shots": 1000, "shard_shots": 50, "min_contributors": 2}})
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
    one = world["svc"].case_record("stub@1", "surface3/grid4x4")
    assert one["shots"] == 50 and one["errors"] == 3 and one["contributors"] == ["Ada's box"]
    # the kit was checked and kept; a second shard of the same case does not download it again
    assert (world["tmp"] / "home" / "tasks" / "kits" / "stub@1" / "surface3" / "grid4x4" / "run.py").is_file()
    assert qccd(["task", "run", "surface3/grid4x4"]) == 0
    assert "seed 7000001" in capsys.readouterr().out
    assert qccd(["task", "list"]) == 0
    out = capsys.readouterr().out
    assert "stub@1" in out and "surface3/grid4x4" in out and "6/6 errors" in out and "unfinished" in out
    assert qccd(["task", "run", "nonsense"]) == 2


def test_task_submit_sends_a_result_run_by_hand_and_says_why_one_is_rejected(world, capsys):
    c = G.claim("stub@1", "rep5/chain")
    res = {"schema": "qccd.goal3_result.v1", "campaign": "stub@1", "case": "rep5/chain", "stim_sha256": STIM,
           "seed": c["seed"], "shots": c["shots"] + 1, "errors": 1, "decoder": {"name": "pymatching"}}
    f = world["tmp"] / "result.json"
    f.write_text(json.dumps(res))
    assert qccd(["task", "submit", str(f)]) == 1
    assert "rejected" in capsys.readouterr().out
    f.write_text(json.dumps({**res, "shots": c["shots"]}))
    assert qccd(["task", "submit", str(f)]) == 0
    assert "accepted" in capsys.readouterr().out


def test_a_kit_that_is_not_the_manifests_is_never_run(world, capsys):
    p = world["tmp"] / "kits" / "stub@1" / "surface3" / "grid4x4.zip"
    p.write_bytes(b"tampered")
    assert qccd(["task", "run", "surface3/grid4x4"]) == 1
    assert "could not be fetched with the manifest's SHA-256" in capsys.readouterr().err
    assert not (world["tmp"] / "home" / "tasks" / "kits" / "stub@1" / "surface3" / "grid4x4").exists()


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
                    return ws.goal3_task_submit({"kind": "agent", "id": "agent:test"}, body["path"])
                if path == "/api/jobs":
                    return ws.start_job({"kind": "agent", "id": "agent:test"}, body["kind"], body["params"])
                return ws.job(path.rsplit("/", 1)[1])
        be = Backend()
        lst = F.BY_NAME["qccd_task_list"].call(be, {})
        assert lst["campaign"] == "stub@1" and [c["case"] for c in lst["cases"]] == ["surface3/grid4x4", "rep5/chain"]
        out = F.BY_NAME["qccd_task_next"].call(be, {"case": "rep5/chain", "wait_s": 50})
        assert out["status"] == "succeeded", out
        assert out["records"][0]["status"] == "accepted" and out["records"][0]["case"] == "rep5/chain"
        c = G.claim("stub@1", "rep5/chain")
        (ws.root / "r.json").write_text(json.dumps({
            "schema": "qccd.goal3_result.v1", "campaign": "stub@1", "case": "rep5/chain", "stim_sha256": STIM,
            "seed": c["seed"], "shots": c["shots"], "errors": 2, "decoder": {"name": "pymatching"}}))
        got = F.BY_NAME["qccd_task_submit"].call(be, {"path": "r.json"})
        assert got["record"]["status"] == "accepted" and "accepted" in got["line"]
        with pytest.raises(Exception):
            F.BY_NAME["qccd_task_submit"].call(be, {"path": "../outside.json"})
    finally:
        ws.close()
