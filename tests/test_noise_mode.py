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


# ------------------------------------------------------------------ the program and the machine, side by side

def test_the_noise_mode_ties_the_listings_to_the_machine(tmp_path):
    """The user (2026-12-01): "the user cannot find correspondence between the program and the
    QCCD animation".  So, on a page with a circuit: every channel is listed in the Source circuit
    under the statement its step carries out; the ions are coloured by the n-bar the noise model
    reads; with the transport bar's "n̄" and "noise events" ticked, that n-bar and the step's
    channels are written over the ions; unticked, nothing is -- except a channel picked in a list,
    written over the ion it hits."""
    if not _chrome():
        pytest.skip("no Chrome")
    import test_source_pane as SP
    path, _source = SP._page(tmp_path, noise="qccd-noise@6")
    probe = (
        "(() => { const out = {};"
        " const s = EDITOR.noiseMode(true); out.state = s;"
        " out.labels0 = EDITOR.noiseLabels({nbar: true, events: true});"
        # every channel row sits under the statement its step realises (when it realises one)
        " let line = 0, checked = 0; const wrong = [];"
        " for (let i = 0; i < QROWS.length; i++) { const v = QROWS[i];"
        "   if (v < 0) { line = -v; continue; }"
        "   const bk = NZ_BOOK(v); if (!bk || bk.step < 0) continue;"
        "   const ids = (circuitOf().realises[P.frames[bk.step].id] || []);"
        "   if (ids.length === 1) { checked++; if (QOP[ids[0]].line !== line) wrong.push([v, bk.step, line, QOP[ids[0]].line]); } }"
        " out.src = {rows: QROWS.length, checked: checked, wrong: wrong, lines: QROWS.filter(v => v < 0).length};"
        # the first two-ion gate, on screen
        " let g = -1; for (let i = 0; i < P.frames.length; i++) if (P.frames[i].type === 'gate' && (P.frames[i].pairs || []).length) { g = i; break; }"
        " seek(g); draw(); out.gate = g;"
        " const vis = () => [...document.querySelectorAll('#nzLabels text')].filter(t => t.getAttribute('display') !== 'none' && getComputedStyle(document.getElementById('nzLabels')).display !== 'none' && !document.getElementById('nzLabels').hasAttribute('display'));"
        " out.on = vis().map(t => t.textContent);"
        " out.colour = Object.keys(IONP).filter(i => IONP[i].c.getAttribute('display') !== 'none').map(i => [i, IONP[i].c.getAttribute('fill'), heat(NOISE.nbar(i))]);"
        " EDITOR.noiseLabels({nbar: false, events: false}); out.off = vis().map(t => t.textContent);"
        " const here = EDITOR.noiseAt(g); const big = here.reduce((a, b) => b.p > a.p ? b : a);"
        " let pickRow = -1; for (let i = 0; i < QROWS.length; i++) { const v = QROWS[i]; if (v >= 0) { const bk = NZ_BOOK(v); if (bk.step === g && bk.p === big.p && bk.channel === big.channel) { pickRow = i; break; } } }"
        " pickSrc(pickRow); out.picked = {frame: frame, want: g, labels: vis().map(t => t.innerHTML), channel: big.channel, op: big.op,"
        "   sel: document.querySelectorAll('#nWin .nln.sel').length};"
        " out.key = (document.querySelector('#nTime .nzkey') || {}).innerText || '';"
        " EDITOR.noiseLabels({nbar: true, events: true}); EDITOR.noiseMode(false);"
        " out.after = {rows: QROWS, count: QLIST.rows()};"
        " return JSON.stringify(out); })()")
    # a booking by its index, as the lists hold it (the mode's own data, through its read verbs)
    helper = "window.NZ_BOOK = function (v) { return NOISE.booking(v); }; true"
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({"chrome": _chrome(), "pages": {"a": path.resolve().as_uri()}, "steps": [
        {"page": "a", "wait": "!!window.EDITOR && !!window.NOISE && EDITOR.ready && EDITOR.ready()", "timeout": 40000, "stopOnFail": True},
        {"sleep": 400},
        {"page": "a", "eval": helper},
        {"page": "a", "eval": probe}]}), encoding="utf-8")
    r = subprocess.run([node, str(TESTS / "workspace_browser.mjs"), str(spec)], capture_output=True, timeout=300, cwd=ROOT)
    res = json.loads(r.stdout.decode("utf-8") or "{}")
    st = res.get("steps", [])
    assert len(st) == 4 and st[0]["ok"] and st[3].get("value"), json.dumps(res)[:3000]
    got = json.loads(st[3]["value"])
    s = got["state"]
    assert s["on"] and not s["error"] and s["noise"] == "qccd-noise@6" and s["channels"] > 0
    assert got["labels0"] == {"nbar": True, "events": True}
    # the Source circuit: every line, every channel, each under the statement its step carries out
    src = got["src"]
    assert src["lines"] == len(SP.QASM.splitlines()) and src["rows"] == src["lines"] + s["channels"], src
    assert s["source_rows"] == src["rows"]
    assert src["checked"] > 0 and not src["wrong"], src
    # the stage: coloured by the noise model's n-bar, and both labels written
    assert got["colour"] and all(f == h for _i, f, h in got["colour"]), got["colour"]
    assert any("n̄" in t for t in got["on"]) and any(("DEPOLARIZE" in t or "ERROR" in t) for t in got["on"]), got["on"]
    # unticked: nothing; a channel picked in the Source circuit: that one, on its ion, and selected
    assert got["off"] == [], got["off"]
    pk = got["picked"]
    assert pk["frame"] == pk["want"] and pk["sel"] == 1, pk
    assert len(pk["labels"]) >= 1 and all('class="nz-' in h and " sel" in h for h in pk["labels"]), pk
    assert any(pk["op"] in h and pk["channel"] in h for h in pk["labels"]), pk
    # the marks explained where they are drawn
    assert "ring" in got["key"] and "✖" in got["key"] and "n̄" in got["key"], got["key"]
    # off: the Source circuit is the circuit again
    assert got["after"]["rows"] is None and got["after"]["count"] == src["lines"]
    bad = [x for x in (res.get("logs") or {}).get("a", []) if x.startswith("EXC") or x.startswith("error")]
    assert not bad, bad


def test_every_label_follows_the_zoom_and_the_readers_size(tmp_path):
    """The user (2026-12-01): the size of the qubit, noise and site/junction labels "should be
    adjustable, and by default always fit with the current view size" -- one size for all of them,
    the drawing's own (a zoom scales it as it scales the machine), times the reader's A- / A+."""
    if not _chrome():
        pytest.skip("no Chrome")
    import test_source_pane as SP
    path, _source = SP._page(tmp_path, noise="qccd-noise@6")
    m = ("(() => { const h = sel => { const e = [...document.querySelectorAll(sel)].find(x => x.getAttribute('display') !== 'none'"
         " && x.getBoundingClientRect().height > 0); return e ? e.getBoundingClientRect().height : null; };"
         " return {px: HWL_PX, q: h('#qLabels text'), noise: h('#nzLabels tspan'), btn: document.getElementById('tTxtFit').textContent}; })()")
    probe = (
        "(async () => { const out = {}; const wait = t => new Promise(r => setTimeout(r, t));"
        " localStorage.setItem('qccd.studio.qlabels', '1'); EDITOR.labelSize('fit'); EDITOR.noiseMode(true);"
        " let g = -1; for (let i = 0; i < P.frames.length; i++) if (P.frames[i].type === 'gate' && (P.frames[i].pairs || []).length) { g = i; break; }"
        " seek(g); draw(); await wait(300); out.fit = " + m + ";"
        " for (let i = 0; i < 2; i++) { document.getElementById('zIn').click(); await wait(250); } draw(); await wait(300);"
        " out.zoomed = " + m + ";"
        " document.getElementById('tTxtUp').click(); await wait(200); out.up = " + m + ";"
        " out.verb = EDITOR.labelSize('-'); out.verb2 = EDITOR.labelSize('-'); out.down = " + m + ";"
        " document.getElementById('tTxtFit').click(); await wait(200); out.back = " + m + ";"
        " out.stored = localStorage.getItem('qccd.studio.textsize');"
        " EDITOR.noiseMode(false); return JSON.stringify(out); })()")
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({"chrome": _chrome(), "pages": {"a": path.resolve().as_uri()}, "steps": [
        {"page": "a", "wait": "!!window.EDITOR && !!window.NOISE && EDITOR.ready && EDITOR.ready()", "timeout": 40000, "stopOnFail": True},
        {"sleep": 400},
        {"page": "a", "eval": probe}]}), encoding="utf-8")
    r = subprocess.run([node, str(TESTS / "workspace_browser.mjs"), str(spec)], capture_output=True, timeout=300, cwd=ROOT)
    res = json.loads(r.stdout.decode("utf-8") or "{}")
    st = res.get("steps", [])
    assert len(st) == 3 and st[0]["ok"] and st[2].get("value"), json.dumps(res)[:3000]
    got = json.loads(st[2]["value"])
    f, z = got["fit"], got["zoomed"]
    assert f["btn"] == "100%" and f["q"] and f["noise"], got
    # a zoom in scales every label with the machine
    assert z["px"] > 1.5 * f["px"] and z["q"] > 1.5 * f["q"] and z["noise"] > 1.5 * f["noise"], got
    # the reader's size: a step up, two down, and back to fit
    assert got["up"]["btn"] == "125%" and got["up"]["px"] > z["px"] * 1.2 and got["up"]["q"] > z["q"], got
    assert got["verb"]["scale"] == 1 and got["verb2"]["scale"] == 0.8 and got["down"]["btn"] == "80%", got
    assert got["down"]["px"] < z["px"] and got["down"]["noise"] < z["noise"], got
    assert got["back"]["btn"] == "100%" and abs(got["back"]["px"] - z["px"]) < 0.1 and got["stored"] == "1", got
    bad = [x for x in (res.get("logs") or {}).get("a", []) if x.startswith("EXC") or x.startswith("error")]
    assert not bad, bad
