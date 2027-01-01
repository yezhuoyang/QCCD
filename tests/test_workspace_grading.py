"""Compilation, immutable local submissions and the evaluator's integrity.

Uses the REAL toolchain (qccdc_cli, insert_cooling, the Lean qcheck, check_cert); skipped
when it is not built.  One workspace is compiled and graded once per module; each tamper
test copies the frozen bundle, changes one thing, re-seals it with fresh digests (so the
bundle stage passes and the check under test is the one that must catch it), and grades.
"""

from __future__ import annotations

import copy
import io
import json
import os
import shutil
import stat
import sys
import time
import zipfile
from pathlib import Path

import pytest

from qccd.workspace.app import Workspace, WorkspaceError
from qccd.workspace.bundle import BundleError, archive_bundle, extract_archive, read_bundle, write_bundle
from qccd.workspace.evaluator import Toolchain, grade
from qccd.workspace.tasks import find_release

TC = Toolchain.discover()
HUMAN = {"kind": "human", "id": "cli"}
AGENT = {"kind": "agent", "id": "agent:t"}


def _wait(ws, jid, timeout=900):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = ws.job(jid)
        if j["status"] in ("succeeded", "failed", "cancelled", "timeout", "internal_error"):
            return j
        time.sleep(0.3)
    raise AssertionError(f"job {jid} did not finish")


@pytest.fixture(scope="module")
def graded(tmp_path_factory):
    if TC.qccdc is None or TC.qcheck is None:
        pytest.skip("toolchain not built")
    ws = Workspace.init(tmp_path_factory.mktemp("g") / "ws", "ghz4@1")
    j = _wait(ws, ws.start_job(AGENT, "compile", {})["job_id"])
    assert j["status"] == "succeeded", j
    ws.apply_change_set({"expected_revision": ws.head().revision, "request_id": "adopt", "mode": "apply",
                         "operations": [j["result"]["adopt_with"]]}, AGENT)
    sub = ws.submit_local(HUMAN, profile="reference", request_id="s1")
    _wait(ws, sub["job_id"])
    yield ws, sub
    ws.close()


@pytest.mark.compiler
@pytest.mark.checker
def test_the_starter_design_is_eligible_under_the_reference_profile(graded):
    ws, sub = graded
    s = ws.submission(sub["submission_id"])
    rep = s["report"]
    assert rep["eligibility"]["eligible"], rep["eligibility"]
    assert {st["id"]: st["status"] for st in rep["stages"]} == {k: "passed" for k in (
        "bundle", "device", "physics_lock", "program", "rules", "correspondence", "certificate_binding",
        "lean_certificate", "semantics", "metrics")}
    assert rep["metrics"]["T_jones"]["unit"] == "ms" and rep["metrics"]["T_jones"]["ranked"]
    assert rep["task"]["digest"] == ws.release.digest and rep["bundle"]["digest"] == sub["bundle_digest"]
    assert rep["evaluator"]["toolchain"]["qcheck"].startswith("sha256:")
    assert s["label"] == "Local result - not published"
    # a retried submit is the same submission
    assert ws.submit_local(HUMAN, profile="reference", request_id="s1")["duplicate"]


@pytest.mark.compiler
@pytest.mark.checker
def test_a_local_result_is_immutable_and_goes_stale(graded):
    ws, sub = graded
    s0 = ws.submission(sub["submission_id"])
    bdir = ws.root / s0["snapshot"]["dir"] / "bundle"
    before = {p.name: p.read_bytes() for p in bdir.iterdir()}
    assert not os.access(bdir / "device.arch.json", os.W_OK)          # frozen read-only
    ws.apply_change_set({"expected_revision": ws.head().revision, "request_id": "later", "mode": "apply",
                         "operations": [{"type": "move_site", "id": "C0", "pos": [0, 1]}]}, HUMAN)
    s1 = ws.submission(sub["submission_id"])
    assert s1["stale"] and s1["report"] == s0["report"]
    assert {p.name: p.read_bytes() for p in bdir.iterdir()} == before
    lb = ws.leaderboard()
    assert lb["label"] == "Local results - not published" and lb["rows"][0]["stale"]
    ws.undo_change_set(ws.history()[0]["change_set_id"], HUMAN)


def _reseal(src: Path, dest: Path, mutate) -> Path:
    b = read_bundle(src)
    docs = copy.deepcopy(b.docs)
    man = b.manifest
    mutate(docs, man)
    write_bundle(dest, task_id=man["task"]["id"], task_digest=man["task"]["digest"], device=docs["device"],
                 program=docs["program"], certified_program=docs.get("certified_program"),
                 certificate=docs.get("certificate"), presentation=docs.get("presentation"),
                 provenance=man.get("provenance"))
    return dest


def _stages(rep):
    return {st["id"]: st["status"] for st in rep["stages"]}


@pytest.fixture
def frozen(graded):
    ws, sub = graded
    return ws.root / ws.submission(sub["submission_id"])["snapshot"]["dir"] / "bundle"


@pytest.mark.compiler
@pytest.mark.checker
def test_changed_physics_buys_nothing(graded, frozen, tmp_path):
    """A number the task has is the task's (the user's decision of 2026-10-29): a design that
    declares a 1000x faster shuttle is scored with the task's shuttle, exactly as if it had not,
    and the grade lists what it ignored.  (Until then such a design was refused as exploratory.)"""
    ws, sub = graded
    def faster(docs, man):
        for pt in docs["device"]["primitives"]["shuttle_segment"]["curve"]:
            pt["us"] = 0.001
    b = _reseal(frozen, tmp_path / "b", faster)
    rep = grade(find_release("ghz4@1"), b, "reference", workdir=tmp_path / "w")
    assert _stages(rep)["physics_lock"] == "passed" and rep["eligibility"]["eligible"], rep["eligibility"]
    assert any(d["id"] == "TASK.PHYSICS_IGNORED" for d in rep["diagnostics"])
    assert rep["conformance"]["board"] is True
    assert rep["conformance"]["physics"]["ignored"] == ["primitives.shuttle_segment.curve"]
    base = ws.submission(sub["submission_id"])["report"]
    assert {k: v["value"] for k, v in rep["metrics"].items()} == {k: v["value"] for k, v in base["metrics"].items()}


def _direct_wiring(per_trap: int):
    def mutate(docs, man):
        c = docs["device"].setdefault("control", {})
        c.pop("channels", None)
        c["wiring"] = {"scheme": "direct", "electrodes_per_trap": per_trap}
    return mutate


@pytest.mark.compiler
@pytest.mark.checker
def test_an_over_budget_device_is_graded_but_never_eligible(frozen, tmp_path):
    # #15: the budget (128 DACs) is the task's; `over_budget` was computed and never read
    rep = grade(find_release("ghz4@1"), _reseal(frozen, tmp_path / "b", _direct_wiring(40)), "reference",
                workdir=tmp_path / "w")
    assert _stages(rep)["device"] == "failed" and not rep["eligibility"]["eligible"]
    assert "device: failed" in rep["eligibility"]["reasons"]
    assert any(d["id"] == "DEVICE.OVER_BUDGET" and "max_dacs 128" in d["message"] for d in rep["diagnostics"])
    assert rep["metrics"]["T_jones"]["value"] > 0          # still graded: listed, with its numbers


@pytest.mark.compiler
@pytest.mark.checker
def test_declaring_cheap_wiring_buys_nothing(frozen, tmp_path):
    rep = grade(find_release("ghz4@1"), _reseal(frozen, tmp_path / "b", _direct_wiring(1)), "reference",
                workdir=tmp_path / "w")
    dev = next(st for st in rep["stages"] if st["id"] == "device")
    traps = sum(1 for n in read_bundle(frozen).docs["device"]["geometry"]["nodes"] if n.get("kind") == "site")
    assert dev["detail"]["dacs"] == 24 * traps == rep["metrics"]["dacs"]["value"]
    assert any("declares 1; counted at the physics' 24" in n for n in dev["detail"]["wiring_notes"])


@pytest.mark.compiler
@pytest.mark.checker
def test_a_certificate_for_another_circuit_is_not_bound(frozen, tmp_path):
    def other(docs, man):
        docs["certificate"]["circuit_ops"][1]["qubits"] = [0, 2]
    rep = grade(find_release("ghz4@1"), _reseal(frozen, tmp_path / "b", other), "reference", workdir=tmp_path / "w")
    st = _stages(rep)
    assert st["certificate_binding"] == "failed" and st["lean_certificate"] == "skipped"
    assert not rep["eligibility"]["eligible"]


@pytest.mark.compiler
@pytest.mark.checker
def test_an_altered_final_program_breaks_correspondence(frozen, tmp_path):
    def swap(docs, man):
        gates = [i for i in docs["program"]["instructions"] if i.get("type") == "gate"]
        gates[0].setdefault("meta", {})["op"] = 99
    rep = grade(find_release("ghz4@1"), _reseal(frozen, tmp_path / "b", swap), "reference", workdir=tmp_path / "w")
    assert _stages(rep)["correspondence"] == "failed" and not rep["eligibility"]["eligible"]


@pytest.mark.compiler
@pytest.mark.checker
def test_a_foreign_instruction_type_is_not_an_allowed_insertion(frozen, tmp_path):
    def add(docs, man):
        ins = docs["program"]["instructions"]
        extra = copy.deepcopy(next(i for i in ins if i["type"] == "gate"))
        extra["id"] = 10 ** 6
        docs["program"]["id_seq"] = 10 ** 6 + 1        # a well-formed program, so the check under test runs
        ins.insert(3, extra)
    rep = grade(find_release("ghz4@1"), _reseal(frozen, tmp_path / "b", add), "reference", workdir=tmp_path / "w")
    assert _stages(rep)["correspondence"] == "failed"


@pytest.mark.compiler
@pytest.mark.checker
def test_digests_and_task_binding_are_checked(frozen, tmp_path):
    b = tmp_path / "b"
    shutil.copytree(frozen, b)
    for p in b.iterdir():
        os.chmod(p, stat.S_IWRITE | stat.S_IREAD)
    doc = json.loads((b / "device.arch.json").read_text())
    doc["name"] = "tampered"
    (b / "device.arch.json").write_text(json.dumps(doc))
    rep = grade(find_release("ghz4@1"), b, "reference", workdir=tmp_path / "w")
    assert _stages(rep)["bundle"] == "failed" and any(d["id"] == "BUNDLE.DIGEST_MISMATCH" for d in rep["diagnostics"])

    def wrong_task(docs, man):
        man["task"] = {"id": "ghz4@1", "digest": "sha256:" + "0" * 64}
    rep = grade(find_release("ghz4@1"), _reseal(frozen, tmp_path / "c", wrong_task), "reference", workdir=tmp_path / "w2")
    assert _stages(rep)["bundle"] == "failed"


@pytest.mark.compiler
@pytest.mark.checker
def test_skipped_or_unsupported_required_checks_are_never_eligible(frozen, tmp_path):
    rep = grade(find_release("ghz4@1"), frozen, "draft", workdir=tmp_path / "d")
    assert not rep["eligibility"]["eligible"] and _stages(rep)["lean_certificate"] == "skipped"
    no_lean = Toolchain(qccdc=TC.qccdc, qcheck=None, python=TC.python, bridge=TC.bridge)
    rep = grade(find_release("ghz4@1"), frozen, "reference", workdir=tmp_path / "n", toolchain=no_lean)
    assert _stages(rep)["lean_certificate"] == "unsupported" and not rep["eligibility"]["eligible"]


@pytest.mark.compiler
@pytest.mark.checker
def test_publication_needs_a_person_and_binds_the_digest_and_parameters(graded, tmp_path):
    ws, sub = graded
    rv = ws.prepare_publish(AGENT, sub["submission_id"], visibility="public")
    assert rv["bundle_digest"] == sub["bundle_digest"] and "credentials" in rv["excluded"]
    with pytest.raises(WorkspaceError):
        ws.approve_publish(AGENT, sub["submission_id"], rv["bundle_digest"], {"visibility": "public"})
    with pytest.raises(WorkspaceError):
        ws.approve_publish(HUMAN, sub["submission_id"], "sha256:" + "1" * 64, {"visibility": "public"})
    ap = ws.approve_publish(HUMAN, sub["submission_id"], rv["bundle_digest"], {"visibility": "unlisted"})
    sent = []
    out = ws.publish(ap["approval_id"], lambda data, meta: sent.append((data, meta)) or {"submission_id": "os_x"})
    assert sent[0][1]["visibility"] == "unlisted" and sent[0][1]["bundle_digest"] == rv["bundle_digest"]
    b = extract_archive(sent[0][0], tmp_path / "x")
    assert b.digest == rv["bundle_digest"]                       # exactly the reviewed snapshot
    with pytest.raises(WorkspaceError) as e:                     # an approval is used once
        ws.publish(ap["approval_id"], lambda d, m: {})
    assert e.value.code == "approval_used"


def _zip(entries) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data, mode in entries:
            info = zipfile.ZipInfo(name)
            info.compress_type = zipfile.ZIP_DEFLATED
            if mode:
                info.external_attr = mode << 16
            z.writestr(info, data)
    return buf.getvalue()


@pytest.mark.parametrize("entries,code", [
    ([("../evil.json", b"{}", 0)], "unsafe_path"),
    ([("/abs.json", b"{}", 0)], "unsafe_path"),
    ([("sub/manifest.json", b"{}", 0)], "unsafe_path"),
    ([("manifest.json", b"{}", 0o120777)], "unsafe_path"),       # a symlink
    ([("notes.txt", b"hi", 0)], "unsafe_path"),
    ([("manifest.json", b"{}", 0), ("manifest.json", b"{}", 0)], "bad_archive"),
    ([("manifest.json", b"0" * 5_000_000, 0)], "bad_archive"),    # compression bomb ratio
])
def test_unsafe_archives_are_refused_before_extraction(tmp_path, entries, code):
    with pytest.raises(BundleError) as e:
        extract_archive(_zip(entries), tmp_path / "x")
    assert e.value.code == code
    assert not (tmp_path / "evil.json").exists()


@pytest.mark.compiler
@pytest.mark.checker
def test_archives_are_deterministic(frozen):
    b = read_bundle(frozen)
    assert archive_bundle(b) == archive_bundle(b)


NESTED_LIMIT = """
import resource, sys
sys.path.insert(0, sys.argv[1])
outer = 2048 * 1024 * 1024
resource.setrlimit(resource.RLIMIT_AS, (outer, outer))
from qccd.workspace.procs import run_limited
probe = "import resource; print(resource.getrlimit(resource.RLIMIT_AS)[1])"
r = run_limited([sys.executable, "-c", probe], timeout=60, mem_mb=12288)
print(r.status, r.stdout.strip(), outer)
"""


@pytest.mark.skipif(not sys.platform.startswith("linux"),
                    reason="RLIMIT_AS is Linux's; Windows uses job objects and macOS a footprint watchdog")
def test_a_stage_under_an_inherited_memory_limit_still_starts(tmp_path):
    """The official grader runs each job under an address-space limit, and the Lean stage
    then asks for a larger one.  A limit can only be lowered, so the stage must start
    clamped to the inherited limit rather than fail in preexec_fn (found in the first
    container run)."""
    import subprocess
    script = tmp_path / "nested.py"
    script.write_text(NESTED_LIMIT, encoding="utf-8")
    r = subprocess.run([sys.executable, str(script), str(Path(__file__).resolve().parents[1])],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    status, child_limit, outer = r.stdout.split()
    assert status == "ok" and int(child_limit) == int(outer)


def test_a_stage_that_outgrows_its_memory_limit_is_stopped_and_one_within_it_is_not():
    """The ceiling holds on every platform: a job object on Windows, RLIMIT_AS on Linux, the
    footprint watchdog on macOS -- where a preexec_fn setting RLIMIT_AS once made every
    stage fail to start."""
    from qccd.workspace.procs import run_limited
    ok = run_limited([sys.executable, "-c", "print('small')"], timeout=60, mem_mb=4096)
    assert ok.status == "ok" and ok.stdout.strip() == "small", ok.stderr
    hog = "import time; b = b'x' * (800 << 20); time.sleep(20)"
    t0 = time.time()
    r = run_limited([sys.executable, "-c", hog], timeout=60, mem_mb=300)
    assert r.status != "ok", r
    assert time.time() - t0 < 15, "the limit was only noticed by the timeout"


def test_every_board_judges_the_circuit_rules_with_the_certificate():
    """The rules stage judges the board's set in the rule language too, with the circuit the
    certificate names, so R0, R24 and R25 -- which the legacy verifier does not have -- are judged
    on every board (user, 2026-11-07), as they already were for an entry that declares its set."""
    from qccd.arch.device import Architecture
    from qccd.ir.tsir import TSIR
    from qccd.workspace.evaluator import _Stage, _rules_stage
    c = Path(__file__).resolve().parents[1] / "qccd" / "site" / "compiled"
    arch = Architecture.from_json(json.loads((c / "chain4.arch.json").read_text(encoding="utf-8")))
    prog = TSIR.from_json(json.loads((c / "bell" / "prog.tsir.json").read_text(encoding="utf-8")))
    cert = json.loads((c / "bell" / "prog.qcert.json").read_text(encoding="utf-8"))
    rel = find_release("ghz4@1")                          # a board that names no rule set: `standard`
    assert not rel.manifest.get("rules")

    def stage(certificate):
        st = _Stage("rules", True)
        _rules_stage(st, rel, arch, prog, cert=certificate)
        return st
    ok = stage(cert)
    assert ok.detail["ruleset"] == "standard" and {"R0", "R24", "R25"} <= set(ok.detail["ruleset_holds"])
    assert "R24" not in ok.detail["failed"]
    bare = stage(None)                                    # no circuit: R24 and R25 do not apply
    assert "R24" not in bare.detail["ruleset_holds"] and "R24" not in bare.detail["failed"]
    # a certificate whose circuit lists q0's gates in another order: the programme's gate no longer
    # performs the circuit's cx, and the stage says so
    bad = copy.deepcopy(cert)
    ops = bad["circuit_ops"]
    ops[0], ops[1] = ops[1], ops[0]
    for i, o in enumerate(ops):
        o["i"] = i
    st = stage(bad)
    assert st.status == "failed" and "R24" in st.detail["failed"]
    assert any(d["id"] == "RULE.R24" and "gate_count" in d["message"] for d in st.diagnostics)
