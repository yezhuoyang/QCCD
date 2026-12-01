"""The Noise mode of every design page (qccd/viz/js/noise.js, the user's request of 2026-12-01).

The mode lists every Pauli channel the page's noise model charges, where it charges it, with the
formula that gives its probability and the values that formula read.  None of it is a second noise
model: the channels come from the evaluation text the page carries, read by the page's own
interpreter (qccd/viz/js/evaluate.js), which tests/test_eval_parity.py already holds to the
grader's.  What this file adds:

* the channels the mode books, one by one, add up -- line by line, place by place -- to the
  grader's noise budget (`qccd.evalset.interp.noise_budget`), on every parity case, the five Goal 3
  families among them, and come in the programme's order;
* the formula the mode prints is the model's: every channel's, written back as source, parses to
  the very tree the text holds;
* on a rendered page (headless Chrome), the mode turns on and off, lists the channels beside the
  instructions, explains a two-ion gate's channel with the heat it read, draws the timeline, and
  gives back the view and the colours it took.
"""

from __future__ import annotations

import gzip
import json
import math
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests"
for p in (ROOT, TESTS):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
node = shutil.which("node")
pytestmark = pytest.mark.skipif(node is None, reason="node is not installed")


@pytest.fixture(scope="module")
def cases():
    import test_eval_parity as T
    return T._cases()


@pytest.fixture(scope="module")
def booked(cases, tmp_path_factory):
    from qccd.arch.schema import export_schema
    from test_engine_parity import DEFAULT_TEMPLATE, _template_cases
    path = tmp_path_factory.mktemp("noise") / "cases.json"
    path.write_text(json.dumps({"schema_blob": export_schema(), "templates": _template_cases(),
                                "template_default": DEFAULT_TEMPLATE, "cases": cases}, default=str), encoding="utf-8")
    run = subprocess.run([node, str(TESTS / "noise_mode.mjs"), str(path)], capture_output=True, text=True,
                         timeout=900, cwd=str(ROOT))
    assert run.returncode == 0, run.stdout[-2000:] + run.stderr[-3000:]
    return {r["name"]: r for r in json.loads(run.stdout.strip().splitlines()[-1])["results"]}


def _close(a, b):
    return a == b or abs(a - b) <= 1e-9 * max(abs(a), abs(b)) + 1e-14


def test_every_channel_the_mode_books_is_a_place_of_the_graders_budget(cases, booked):
    assert any(c["name"].startswith("goal3:") for c in cases), "no Goal 3 case"
    problems = []
    for c in cases:
        r = booked[c["name"]]
        if "error" in r:
            problems.append(f"{c['name']}: {r['error']} {r.get('stack', '')}")
            continue
        assert r["ordered"], f"{c['name']}: the bookings are not in the programme's order"
        assert not r["badStep"], f"{c['name']}: {r['badStep']} bookings name no step of the run"
        assert r["inputsOk"] == r["inputsTried"], f"{c['name']}: a formula's values could not be listed"
        for k, v in c["py"]["budget"].items():
            got = r["lines"].get(k, {"faults": 0.0, "places": 0})
            if got["places"] != v["places"] or not _close(v["faults"], got["faults"]):
                problems.append(f"{c['name']}: {k}: the grader {v}, the mode {got}")
        extra = set(r["lines"]) - set(c["py"]["budget"])
        if extra:
            problems.append(f"{c['name']}: the mode books lines the grader has not: {sorted(extra)}")
    assert not problems, "\n".join(problems[:30])


def test_the_formula_the_mode_prints_is_the_models(cases, booked):
    from qccd.evalset.ast_json import node as as_json
    from qccd.evalset.syntax import parse_term
    seen = 0
    for c in cases:
        r = booked[c["name"]]
        for ch in c["payload"]["channels"]:
            text = r["formulas"][ch["name"]]
            assert json.loads(json.dumps(as_json(parse_term(text)))) == ch["prob"], (c["name"], ch["name"], text)
            seen += 1
    assert seen >= 30


# ------------------------------------------------------------------ on a page, in Chrome

def _chrome():
    from chrome_path import find_chrome
    return find_chrome()


@pytest.fixture(scope="module")
def page(tmp_path_factory):
    from qccd.arch import Architecture
    from qccd.cost import corrected_model
    from qccd.evalset import for_page
    from qccd.evalset.interp import noise_budget
    from qccd.qec.extract import load_program
    from qccd.verify import replay
    from qccd.viz.render import render_html
    fx = TESTS / "fixtures" / "noise"
    arch = Architecture.from_json(json.loads(gzip.open(fx / "grid5x4.arch.json.gz", "rt", encoding="utf-8").read()))
    prog = load_program(json.loads(gzip.open(fx / "grid5x4.tsir.json.gz", "rt", encoding="utf-8").read()))
    model = corrected_model("helios")
    out = tmp_path_factory.mktemp("page") / "grid.html"
    # a Goal 3 point as its page shows it; no circuit ships with the fixture
    render_html(arch, prog, replay(prog, arch, model, check_rules=False), model, out, source=None)
    ev = for_page("helios")
    e = ev.evaluator(ev.run(prog, arch, cost_model=model))
    bud = noise_budget(e, ev.channels)
    # the grader's channels, one per binding that writes one (as `emit_circuit` writes them)
    n = 0
    for ch in ev.channels:
        for b in e.bindings(ch.binders, ch.where, {}):
            p = e.term(ch.prob, b)
            if p is None or p <= 0:
                continue
            tg = e.fresh(ch.targets, b)
            if [tg] if isinstance(tg, str) else list(tg or ()):
                n += 1
    return out, bud, n


def test_the_noise_mode_on_a_page(page, tmp_path):
    if not _chrome():
        pytest.skip("no Chrome")
    path, bud, n = page
    first_gate = ("(() => { for (let i = 0; i < P.frames.length; i++) { const f = P.frames[i];"
                  " if (f.type === 'gate' && (f.pairs || []).length) return i; } return -1; })()")
    probe = (
        "(() => { const out = {};"
        " out.before = {view: PROG_VIEW, mode: document.getElementById('mode').value, noise: document.body.getAttribute('data-noise'),"
        "   time: getComputedStyle(document.getElementById('nTime')).display};"
        " const s = EDITOR.noiseMode(true); out.state = s;"
        " out.on = {view: PROG_VIEW, mode: document.getElementById('mode').value, time: getComputedStyle(document.getElementById('nTime')).display,"
        "   seg: getComputedStyle(document.getElementById('pvnoise')).display};"
        " const g = " + first_gate + "; seek(g); out.gate = g;"
        " out.at = EDITOR.noiseAt();"
        " out.rows = [...document.querySelectorAll('#nWin .nln')].map(r => r.innerText).filter(t => /ERROR|DEPOLARIZE/.test(t)).length;"
        " out.why = document.getElementById('nWhy').innerText;"
        " out.lanes = [...document.querySelectorAll('#nTime .nzlane[data-ion]')].map(e => e.getAttribute('data-ion'));"
        " out.marks = document.querySelectorAll('#nTime .nzerr').length;"
        " out.rings = [...document.querySelectorAll('svg circle')].filter(c => c.getAttribute('fill') === 'none' && c.getAttribute('stroke-width') && !c.hasAttribute('display') && (c.getAttribute('r') || 0) > 0).length;"
        " out.head = (document.querySelector('#nTime .nzhead') || {}).innerText || '';"
        " const t = EDITOR.noiseMode(false);"
        " out.off = {on: t.on, view: PROG_VIEW, mode: document.getElementById('mode').value, time: getComputedStyle(document.getElementById('nTime')).display};"
        " return JSON.stringify(out); })()")
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({"chrome": _chrome(), "pages": {"a": path.resolve().as_uri()}, "steps": [
        {"page": "a", "wait": "!!window.EDITOR && !!window.NOISE && EDITOR.ready && EDITOR.ready()", "timeout": 40000, "stopOnFail": True},
        {"sleep": 400},
        {"page": "a", "eval": probe}]}), encoding="utf-8")
    r = subprocess.run([node, str(TESTS / "workspace_browser.mjs"), str(spec)], capture_output=True, timeout=300, cwd=ROOT)
    res = json.loads(r.stdout.decode("utf-8") or "{}")
    st = res.get("steps", [])
    assert len(st) == 3 and st[0]["ok"], json.dumps(res)[:3000]
    got = json.loads(st[2]["value"])
    # off until asked for: the page as it always was
    assert got["before"]["noise"] in (None, "0") and got["before"]["time"] == "none" and got["before"]["view"] != "noise"
    s = got["state"]
    assert s["on"] and not s["error"] and s["noise"] == "qccd-noise@3"
    # the same channels, and the same expected faults, as the grader's budget
    assert s["channels"] == n, (s["channels"], n)
    assert _close(s["expected_faults"], sum(v["faults"] for v in bud.values())), (s["expected_faults"], bud)
    assert got["on"]["view"] == "noise" and got["on"]["mode"] == "heat" and got["on"]["time"] == "block" and got["on"]["seg"] != "none"
    # a two-ion gate's own channel, with the heat it read
    ms = [b for b in got["at"] if b["op"] == "DEPOLARIZE2"]
    assert ms, got["at"]
    assert "gate_nbar(g)" in ms[0]["formula"] and any(k == "gate_nbar(g)" for k, _ in ms[0]["inputs"]), ms[0]
    assert math.isclose(ms[0]["p"], ms[0]["expected_faults"], rel_tol=1e-12)
    assert got["rows"] > 0 and "p =" in got["why"] and "source:" in got["why"]
    assert len(got["lanes"]) >= 2 and got["marks"] > 0 and got["rings"] >= 2
    assert "qccd-noise@3" in got["head"] and "expected faults" in got["head"]
    # and off again gives back what it took
    assert got["off"] == {"on": False, "view": got["before"]["view"], "mode": got["before"]["mode"], "time": "none"}
    bad = [x for x in (res.get("logs") or {}).get("a", []) if x.startswith("EXC") or x.startswith("error")]
    assert not bad, bad
