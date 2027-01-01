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
        # the chance each ion is leaked: followed exactly where the model leaks, and nowhere else
        lk = r.get("leak")
        leaks = any(ch["op"] == "LEAKAGE" for ch in c["payload"]["channels"])
        if leaks != (lk is not None):
            problems.append(f"{c['name']}: the model {'leaks' if leaks else 'does not leak'}, the mode's track is {lk}")
        elif lk is not None:
            # a programme with no cooling has no repump (the parity cases' uncooled one, qccd-noise@9),
            # and one of moves alone has no gate to leak at either
            moves_only = ":train-of-three:" in c["name"]
            repumps_due = ":uncooled:" not in c["name"] and not moves_only
            if lk["unmarked"] or lk["outside"] or lk["mismatch"] or bool(lk["repumps"]) != repumps_due \
                    or (lk["total"] > 0) == moves_only:
                problems.append(f"{c['name']}: leak track {dict((k, v) for k, v in lk.items() if k != 'snaps')}")
    assert not problems, "\n".join(problems[:30])
    assert any(r.get("leak") for r in booked.values()), "no case leaks"


def test_the_leak_the_mode_follows_is_the_sampled_circuits():
    """A noise model that leaks (qccd-noise@8, the user, 2026-12-17: "make sure leakage error is
    debuggable in Noise mode"): the chance the Noise mode gives for each ion being leaked is the
    chance the circuit Clifft samples gives.  On a kit of goal3-paper@10 (surface-3 on c2lr5x4: its
    machine, program, certificate, circuit and detectors, and the circuit.clifft it shipped), the
    grader writes circuit.clifft again, byte for byte; read line by line -- LEAKAGE(p) adds
    (1 - L) p, a repump's LEVEL_TRANSITION keeps 1 - p_0 - p_1 of L, a reset clears it -- it gives
    every ion's chance after every repump, and the page's interpreter gives the same numbers,
    repump by repump (the kit's run also appends the readout, so the end is not compared)."""
    import re
    import zipfile
    import test_eval_parity as T
    from qccd.arch import Architecture
    from qccd.arch.schema import export_schema
    from qccd.qec import reproduce
    from qccd.qec.extract import load_program
    from test_engine_parity import DEFAULT_TEMPLATE, _template_cases

    with zipfile.ZipFile(TESTS / "fixtures" / "noise" / "leak_surface3_c2lr5x4.zip") as z:
        kit = {n: z.read(n).decode("utf-8") for n in z.namelist()}
    machine, program = json.loads(kit["machine.arch.json"]), json.loads(kit["hardware_program.tsir.json"])
    _, ex = reproduce.noisy_stim(program, machine, kit["circuit.qasm"], json.loads(kit["detectors.json"]),
                                 "qccd-noise@8", json.loads(kit["certificate.qcert.json"]))
    text = reproduce.clifft_text(ex)
    assert text == kit["circuit.clifft"], "the grader no longer writes the kit's circuit.clifft"

    L: dict[int, float] = {}
    snaps = []
    for ln in text.splitlines():
        if not ln.strip():
            continue
        head, *rest = ln.split()
        m = re.match(r"([A-Z_0-9]+)(?:\[([^\]]*)\])?(?:\(([^)]*)\))?", head)
        op, tag, args = m.group(1), m.group(2), m.group(3)
        qs = [int(x) for x in rest if x.isdigit()]
        if op == "LEAKAGE":
            for q in qs:
                L[q] = L.get(q, 0.0) + (1 - L.get(q, 0.0)) * float(args)
        elif op == "LEVEL_TRANSITION":
            T_ = ex.leakage.transitions[tag]
            for q in qs:
                L[q] = L.get(q, 0.0) * (1 - T_[0][2] - T_[1][2])
            snaps.append({ex.qubit_map[q]: v for q, v in L.items()})
        elif op in ("R", "RX", "RY", "MR", "MRX", "MRY"):
            for q in qs:
                L[q] = 0.0
    assert len(snaps) > 10 and max(max(s.values()) for s in snaps) > 1e-5

    case = T._case("kit", Architecture.from_json(machine), load_program(program), "helios", noise="qccd-noise@8")
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "cases.json"
        f.write_text(json.dumps({"schema_blob": export_schema(), "templates": _template_cases(),
                                 "template_default": DEFAULT_TEMPLATE, "cases": [case]}, default=str), encoding="utf-8")
        run = subprocess.run([node, str(TESTS / "noise_mode.mjs"), str(f)], capture_output=True, text=True,
                             timeout=600, cwd=str(ROOT))
    assert run.returncode == 0, run.stdout[-2000:] + run.stderr[-3000:]
    r = json.loads(run.stdout.strip().splitlines()[-1])["results"][0]
    assert "error" not in r, r
    lk = r["leak"]
    assert lk and not lk["unmarked"] and not lk["outside"] and not lk["mismatch"], {k: v for k, v in lk.items() if k != "snaps"}
    assert len(lk["snaps"]) == len(snaps), (len(lk["snaps"]), len(snaps))
    for i, (py, js) in enumerate(zip(snaps, lk["snaps"])):
        for ion in set(py) | set(js):
            a, b = py.get(ion, 0.0), js.get(ion, 0.0)
            assert _close(a, b), f"repump {i}, {ion}: the circuit gives {a}, the mode {b}"


def test_the_formula_the_mode_prints_is_the_models(cases, booked):
    from qccd.evalset.ast_json import node as as_json
    from qccd.evalset.syntax import parse_term
    seen = 0
    for c in cases:
        r = booked[c["name"]]
        for ch in c["payload"]["channels"]:
            texts = r["formulas"][ch["name"]]
            assert json.loads(json.dumps([as_json(parse_term(t)) for t in texts])) == ch["probs"], (c["name"], ch["name"], texts)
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
    from qccd.evalset.interp import _placed, noise_budget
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
            if _placed(e, ch, b) is not None:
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
        " out.leakBox = getComputedStyle(document.getElementById('tNzLk').parentNode).display;"
        " out.on = {view: PROG_VIEW, mode: document.getElementById('mode').value, time: getComputedStyle(document.getElementById('nTime')).display,"
        "   seg: getComputedStyle(document.getElementById('pvnoise')).display};"
        " const g = " + first_gate + "; seek(g); out.gate = g;"
        " out.at = EDITOR.noiseAt();"
        " out.rows = [...document.querySelectorAll('#nWin .nln')].map(r => r.innerText).filter(t => /ERROR|DEPOLARIZE/.test(t)).length;"
        " out.why = document.getElementById('nWhy').innerText;"
        " out.lanes = [...document.querySelectorAll('#nTime .nzlane[data-ion]')].map(e => e.getAttribute('data-ion'));"
        # by default the hottest ion's lane; one of the gate's ions, chosen, and its partner's below
        " out.hot = Object.keys(IONP).reduce((a, k) => NOISE.nbar(k) !== null && (a === null || NOISE.nbar(k) > NOISE.nbar(a)) ? k : a, null);"
        " out.hotv = [NOISE.nbar(out.lanes[0]), NOISE.nbar(out.hot)];"
        " NOISE.focus(P.frames[g].pairs[0][0]); out.pinned = [P.frames[g].pairs[0], [...document.querySelectorAll('#nTime .nzlane[data-ion]')].map(e => e.getAttribute('data-ion'))];"
        " NOISE.focus('hottest');"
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
    # a model that does not leak: no leak to follow, and no "leaked" box
    assert s["leak"] is None and got["leakBox"] == "none", (s["leak"], got["leakBox"])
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
    assert got["lanes"] and got["hotv"][0] == got["hotv"][1] and got["marks"] > 0 and got["rings"] >= 2, got
    pair, lanes = got["pinned"]
    assert lanes[:2] == pair, got["pinned"]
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
    # every label on by default (the leak chance too, written only where the model leaks)
    assert got["labels0"] == {"nbar": True, "events": True, "leak": True}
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
    # the noise labels: the tallest n-bar (one where its neighbours leave it the full size)
    m = ("(() => { const h = sel => { const e = [...document.querySelectorAll(sel)].find(x => x.getAttribute('display') !== 'none'"
         " && x.getBoundingClientRect().height > 0); return e ? e.getBoundingClientRect().height : null; };"
         " const hm = sel => Math.max(0, ...[...document.querySelectorAll(sel)].filter(x => x.getAttribute('display') !== 'none').map(x => x.getBoundingClientRect().height)) || null;"
         " return {px: HWL_PX, q: h('#qLabels text'), noise: hm('#nzLabels text.nb'), btn: document.getElementById('tTxtFit').textContent}; })()")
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



# ------------------------------------------------------------------ n-bar on every head, at every zoom

# every n-bar label on screen, with the ion it names, in css px
_NB = r"""(() => { const L = [], ions = {};
  for (const k in IONP) { const c = IONP[k].c; if (!c || c.getAttribute('display') === 'none' || NOISE.nbar(k) === null) continue;
    const b = c.getBoundingClientRect(); ions[k] = [b.left, b.top, b.right, b.bottom]; }
  for (const t of document.querySelectorAll('#nzLabels text.nb[data-ion]')) {
    if (t.getAttribute('display') === 'none') continue; const b = t.getBoundingClientRect();
    L.push({ion: t.getAttribute('data-ion'), side: t.getAttribute('text-anchor') === 'end', text: t.textContent, box: [b.left, b.top, b.right, b.bottom]}); }
  return JSON.stringify({ions, labels: L}); })()"""


def _overlap(a, b):
    # the glyphs, not the line box: a text's box is taller than its letters by a few pixels
    ia, ib = 0.12 * (a[3] - a[1]), 0.12 * (b[3] - b[1])
    return (a[0] < b[2] - 0.5 and b[0] < a[2] - 0.5 and a[1] + ia < b[3] - ib - 0.3 and b[1] + ib < a[3] - ia - 0.3)


def test_each_ions_nbar_sits_on_its_head_at_every_zoom(page, tmp_path):
    """The user (2026-12-04): "the n label must appear exactly on top of the head of each ion, no
    matter how we scale the window (zoom in / zoom out)".  One label an ion, centred over it, its
    foot above the head (beside it, on the left, where another ion stands right on its head), at
    fit, after the zoom buttons, after a wheel zoom (which redraws nothing else), in a narrow window
    and at a browser zoom; never two labels over each other.  On an ordinary stage every ion with
    an n-bar has its label; a cramped one leaves out the coolest rather than overlap."""
    if not _chrome():
        pytest.skip("no Chrome")
    path, _bud, _n = page
    setup = ("(async () => { EDITOR.noiseMode(true); EDITOR.noiseLabels({nbar: true, events: true});"
             " let g = -1, n = 0; for (let i = 0; i < P.frames.length; i++) if (P.frames[i].type === 'gate' && (P.frames[i].pairs || []).length) { g = i; if (++n > 6) break; }"
             " seek(g); draw(); await new Promise(r => setTimeout(r, 400)); return g; })()")
    zin = "(async () => { for (let i = 0; i < 2; i++) { document.getElementById('zIn').click(); await new Promise(r => setTimeout(r, 250)); } return 1; })()"
    zout = "(async () => { for (let i = 0; i < 5; i++) { document.getElementById('zOut').click(); await new Promise(r => setTimeout(r, 250)); } return 1; })()"
    wheel = ("(async () => { document.getElementById('fit').click(); await new Promise(r => setTimeout(r, 250));"
             " const s = document.getElementById('svg').getBoundingClientRect();"
             " for (let i = 0; i < 3; i++) { zoomAt(s.left + s.width * 0.3, s.top + s.height * 0.4, -240); await new Promise(r => setTimeout(r, 200)); } return 1; })()")
    views = [("fit", None, True), ("zoomed in", {"eval": zin}, True), ("zoomed out", {"eval": zout}, False),
             ("wheel", {"eval": wheel}, True), ("narrow", {"viewport": [900, 800], "settle": 900}, False),
             ("browser zoom 67%", {"viewport": [1500, 950, 0.67], "settle": 900}, True)]
    steps = [{"page": "a", "wait": "!!window.EDITOR && !!window.NOISE && EDITOR.ready && EDITOR.ready()", "timeout": 40000, "stopOnFail": True},
             {"sleep": 400}, {"page": "a", "eval": setup}]
    for _name, act, _all in views:
        if act:
            steps += [dict(page="a", **act), {"sleep": 500}]
        steps.append({"page": "a", "eval": _NB})
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({"chrome": _chrome(), "pages": {"a": path.resolve().as_uri()}, "steps": steps}), encoding="utf-8")
    r = subprocess.run([node, str(TESTS / "workspace_browser.mjs"), str(spec)], capture_output=True, timeout=300, cwd=ROOT)
    res = json.loads(r.stdout.decode("utf-8") or "{}")
    got = [json.loads(s["value"]) for s in res.get("steps", []) if isinstance(s.get("value"), str) and s["value"].startswith('{"ions"')]
    assert len(got) == len(views), json.dumps(res)[:3000]
    for (name, _act, every), v in zip(views, got):
        ions, labels = v["ions"], v["labels"]
        assert labels, (name, v)
        if every:
            assert sorted(x["ion"] for x in labels) == sorted(ions), (name, sorted(ions), [x["ion"] for x in labels])
        for x in labels:
            b, c = x["box"], ions[x["ion"]]
            h = b[3] - b[1]
            if x["side"]:
                # beside the head: on its left, at its height
                assert b[2] <= c[0] + 1 and abs((b[1] + b[3]) / 2 - (c[1] + c[3]) / 2) <= (c[3] - c[1]), (name, x, c)
            else:
                # on the head: centred over the ion, its foot above it, under the names and ring
                assert abs((b[0] + b[2]) / 2 - (c[0] + c[2]) / 2) <= 1, (name, x, c)
                assert b[3] <= c[1] + 1 and c[1] - b[3] <= 5 * h + 2, (name, x, c)
        over = [(p["ion"], q["ion"]) for i, p in enumerate(labels) for q in labels[i + 1:] if _overlap(p["box"], q["box"])]
        assert not over, (name, over)
    bad = [x for x in (res.get("logs") or {}).get("a", []) if x.startswith("EXC") or x.startswith("error")]
    assert not bad, bad


# ------------------------------------------------------------------ the timeline follows the hottest ion

def test_the_timeline_follows_the_hottest_ion_or_the_one_chosen(page, tmp_path):
    """The user (2026-12-04): "user should be able to choose which qubit they want to follow.  By
    default, we shall always follow the hottest (noisiest) one".  At every step the timeline's
    first lane and its n-bar curve are the ion with the highest n-bar there (a tie keeps the one
    already followed), and the Follow menu says so; an ion chosen in the menu, by its lane's name or
    on the stage stays followed whatever step plays; "the hottest ion" goes back."""
    if not _chrome():
        pytest.skip("no Chrome")
    path, _bud, _n = page
    hot = "(() => { let b = null, t = -Infinity; for (const k in IONP) { const v = NOISE.nbar(k); if (v !== null && v > t) { t = v; b = k; } } return [b, t]; })()"
    walk = ("(() => { const bad = []; const N = P.frames.length; let n = 0;"
            " for (let f = 0; f < N; f += Math.max(1, Math.floor(N / 150))) { seek(f); NOISE.cursor(); n++;"
            "  const s = NOISE.state(), h = " + hot + ";"
            "  if (s.follow !== WANT) bad.push([f, 'follow', s.follow]);"
            "  if (WANT === 'hottest' ? NOISE.nbar(s.focus) < h[1] : s.focus !== WANT) bad.push([f, s.focus, NOISE.nbar(s.focus), h]);"
            "  if (s.timeline.ions[0] !== s.focus) bad.push([f, 'lane', s.timeline.ions]); }"
            " return JSON.stringify({n, bad: bad.slice(0, 5)}); })()")
    menu = "(() => { const s = document.getElementById('nzFollow'); return JSON.stringify({value: s.value, options: [...s.options].map(o => o.value), who: document.querySelector('#nTime [data-nz=who]').textContent}); })()"
    choose = "(v => { const s = document.getElementById('nzFollow'); s.value = v; s.dispatchEvent(new Event('change')); return NOISE.state().follow; })"
    steps = [{"page": "a", "wait": "!!window.EDITOR && !!window.NOISE && EDITOR.ready && EDITOR.ready()", "timeout": 40000, "stopOnFail": True},
             {"sleep": 400},
             {"page": "a", "eval": "EDITOR.noiseMode(true); window.WANT = 'hottest'; NOISE.state().follow"},
             {"page": "a", "eval": menu},
             {"page": "a", "eval": walk},
             # the menu: a cold ion, by name
             {"page": "a", "eval": "(() => { const h = " + hot + "[0]; const o = [...document.getElementById('nzFollow').options].map(o => o.value).filter(v => v && v !== h);"
                                   " window.WANT = o[o.length - 1]; return " + choose + "(WANT); })()"},
             {"page": "a", "eval": menu},
             {"page": "a", "eval": walk},
             # back to the hottest
             {"page": "a", "eval": "window.WANT = 'hottest'; " + choose + "('')"},
             {"page": "a", "eval": walk},
             # an ion clicked on the stage; a lane's name
             {"page": "a", "eval": "(() => { const ion = Object.keys(IONP).find(k => k !== NOISE.state().focus); selectRef('ion', ion);"
                                   " return JSON.stringify([ion, NOISE.state().follow, document.getElementById('nzFollow').value]); })()"},
             {"page": "a", "eval": "(() => { for (let f = 0; f < P.frames.length; f++) { seek(f); NOISE.cursor();"
                                   "  const e = [...document.querySelectorAll('#nTime .nzlane[data-ion]')].find(e => e.getAttribute('data-ion') !== NOISE.state().focus);"
                                   "  if (e) { const ion = e.getAttribute('data-ion'); e.dispatchEvent(new MouseEvent('click', {bubbles: true}));"
                                   "   return JSON.stringify([ion, NOISE.state().follow, document.getElementById('nzFollow').value]); } } return 'null'; })()"},
             # the agent's verb
             {"page": "a", "eval": "JSON.stringify([EDITOR.noiseFocus('q0'), EDITOR.noiseFocus('hottest'), EDITOR.noiseFocus(), NOISE.state().follow])"}]
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({"chrome": _chrome(), "pages": {"a": path.resolve().as_uri()}, "steps": steps}), encoding="utf-8")
    r = subprocess.run([node, str(TESTS / "workspace_browser.mjs"), str(spec)], capture_output=True, timeout=300, cwd=ROOT)
    res = json.loads(r.stdout.decode("utf-8") or "{}")
    st = res.get("steps", [])
    assert len(st) == len(steps) and st[0]["ok"] and all("error" not in s for s in st), json.dumps(res)[:3000]
    v = [s.get("value") for s in st]
    assert v[2] == "hottest"
    m0 = json.loads(v[3])
    assert m0["value"] == "" and m0["options"][0] == "" and len(m0["options"]) > 2 and m0["who"].startswith(tuple(m0["options"][1:])), m0
    for i in (4, 7, 9):
        w = json.loads(v[i])
        assert w["n"] > 10 and not w["bad"], (i, w)
    picked = v[5]
    assert picked and picked != "hottest"
    m1 = json.loads(v[6])
    assert m1["value"] == picked and m1["who"].startswith("n̄"), m1
    stage = json.loads(v[10])
    assert stage[1] == stage[0] and stage[2] == stage[0], stage
    lane = json.loads(v[11])
    assert lane and lane[1] == lane[0] and lane[2] == lane[0], lane
    verb = json.loads(v[12])
    assert verb[0] == {"follow": "q0", "ion": "q0"} and verb[1]["follow"] == "hottest" and verb[2]["follow"] == "hottest" and verb[3] == "hottest", verb
    bad = [x for x in (res.get("logs") or {}).get("a", []) if x.startswith("EXC") or x.startswith("error")]
    assert not bad, bad


def test_the_noisy_mode_answers_the_crosstalk_question_ion_by_ion(tmp_path):
    """qccd-noise@7 can be debugged on the page (the user, 2026-12-14): on a real Goal 3 program, at
    every measurement step the mode books the nearest-ion channel on exactly the unmeasured ions that
    stand in a measured ion's trap and the global one on every other unmeasured ion -- the rule,
    recomputed here from the replay -- writes each over its ion, and explains the one picked."""
    if not _chrome():
        pytest.skip("no Chrome")
    from qccd.arch import Architecture, paper
    from qccd.cost import corrected_model
    from qccd.evalset import for_page
    from qccd.qec.extract import load_program
    from qccd.verify import replay
    from qccd.viz.render import render_html

    fx = TESTS / "fixtures" / "noise"
    a = json.loads(gzip.open(fx / "grid5x4.arch.json.gz", "rt", encoding="utf-8").read())
    t = json.loads(gzip.open(fx / "grid5x4.tsir.json.gz", "rt", encoding="utf-8").read())
    arch, prog, model = Architecture.from_json(paper.machine(a)), load_program(t), corrected_model("helios")
    path = tmp_path / "grid5x4.html"
    # the fixture is the compiled program alone: no circuit comes with it
    render_html(arch, prog, replay(prog, arch, model, check_rules=False), model, path, source=None,
                noise="qccd-noise@7", headline="grid5x4 under qccd-noise@7")

    # the rule, from the replay: step -> (measured, near, far)
    run = for_page("helios", "qccd-noise@7").run(prog, arch, cost_model=model)
    want = {}
    for st in run.steps:
        if st.kind != "measure":
            continue
        measured = {i for o in st.ops if o.kind == "measure" for i in o.ions}
        sites = {st.pos0[i] for i in measured}
        rest = set(run.ions) - measured
        near = {i for i in rest if st.pos0.get(i) in sites}
        want[st.index] = (sorted(measured), sorted(near), sorted(rest - near))
    assert sum(1 for _m, n, _f in want.values() if n) >= 5, "the fixture rarely measures in a shared trap"

    probe = (
        "(async () => { const out = {}; const wait = t => new Promise(r => setTimeout(r, t));"
        " const s = EDITOR.noiseMode(true); out.state = {on: s.on, error: s.error, noise: s.noise, lines: Object.keys(s.lines)};"
        " out.steps = {};"
        " for (let f = 0; f < P.frames.length; f++) { if (P.frames[f].type !== 'measure') continue;"
        "   const x = {near: [], far: [], pn: null, pf: null, other: 0};"
        "   for (const b of EDITOR.noiseAt(f)) {"
        "     if (b.channel === 'crosstalk_near') { x.near = x.near.concat(b.targets); x.pn = b.p; x.formula = b.formula; x.inputs = b.inputs; }"
        "     else if (b.channel === 'crosstalk_far') { x.far = x.far.concat(b.targets); x.pf = b.p; }"
        "     else if (/crosstalk/.test(b.channel)) x.other++; }"
        "   out.steps[f] = x; }"
        # a step with an ion beside a measured one, on screen, its channels written over the ions
        " let g = -1; for (const f in out.steps) if (out.steps[f].near.length) { g = +f; break; }"
        " out.g = g; seek(g); draw(); EDITOR.noiseLabels({nbar: false, events: true}); await wait(300);"
        " out.labels = [...document.querySelectorAll('#nzLabels text')].filter(t => t.getAttribute('display') !== 'none').map(t => t.textContent).join(' | ');"
        # the near channel picked, as a click on its row picks it: the box explains it
        " let v = -1; for (let i = 0; ; i++) { const b = NOISE.booking(i); if (!b) break; if (b.step === g && b.channel === 'crosstalk_near') { v = i; break; } }"
        " out.v = v; NOISE.pickChannel(v); await wait(200);"
        " out.why = document.getElementById('nWhy').innerText;"
        " EDITOR.noiseMode(false); return JSON.stringify(out); })()")
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({"chrome": _chrome(), "pages": {"a": path.resolve().as_uri()}, "steps": [
        {"page": "a", "wait": "!!window.EDITOR && !!window.NOISE && EDITOR.ready && EDITOR.ready()", "timeout": 60000, "stopOnFail": True},
        {"sleep": 400},
        {"page": "a", "eval": probe}]}), encoding="utf-8")
    r = subprocess.run([node, str(TESTS / "workspace_browser.mjs"), str(spec)], capture_output=True, timeout=400, cwd=ROOT)
    res = json.loads(r.stdout.decode("utf-8") or "{}")
    st = res.get("steps", [])
    assert len(st) == 3 and st[0]["ok"] and st[2].get("value"), json.dumps(res)[:3000]
    got = json.loads(st[2]["value"])
    s = got["state"]
    assert s["on"] and not s["error"] and s["noise"] == "qccd-noise@7"
    assert {"crosstalk_near", "crosstalk_far", "reset_crosstalk"} <= set(s["lines"]) and "crosstalk" not in s["lines"]

    # every measurement step: the page's bookings are the rule's ions, at the rule's two probabilities
    nat = lambda xs: sorted(xs, key=lambda i: (len(i), i))                  # noqa: E731
    assert sorted(int(f) for f in got["steps"]) == sorted(want)
    for f, x in got["steps"].items():
        _measured, near, far = want[int(f)]
        assert nat(x["near"]) == nat(near) and nat(x["far"]) == nat(far), (f, x, want[int(f)])
        assert not x["other"], f"step {f}: a crosstalk channel that is not the rule's"
        assert x["pf"] == pytest.approx(6.45e-5, rel=1e-12)
        if near:
            assert x["pn"] == pytest.approx(3.15e-4, rel=1e-12)

    # on the stage: the near channel over each ion beside a measured one, the far one over the others
    measured, near, far = want[got["g"]]
    for i in near:
        assert f"{i}: DEPOLARIZE1(3.15e-4) crosstalk_near" in got["labels"], (i, got["labels"])
    for i in measured:
        assert f"{i}: DEPOLARIZE1(3.15e-4)" not in got["labels"] and f"{i}: DEPOLARIZE1(6.45e-5)" not in got["labels"]
    assert "crosstalk_far" in got["labels"]

    # the box: the channel, its line, the formula with the values it read, and the rule in words
    why = got["why"]
    assert got["v"] >= 0 and why.startswith("crosstalk_near") and f"step {got['g'] + 1}" in why
    assert "DEPOLARIZE1(3.15e-4) " + " ".join(nat(near)) in why
    assert "r_crosstalk_near" in why and "2.10e-4" in why and "shares its trapping site with a measured ion" in why
    step = got["steps"][str(got["g"])]
    assert "r_crosstalk_near" in step["formula"] and ["r_crosstalk_near", "2.10e-4"] in step["inputs"]
    bad = [x for x in (res.get("logs") or {}).get("a", []) if x.startswith("EXC") or x.startswith("error")]
    assert not bad, bad


def test_the_noisy_mode_follows_each_ions_leak(tmp_path):
    """qccd-noise@8 can be debugged on the page (the user, 2026-12-17: "make sure leakage error is
    debuggable in Noise mode"), on the goal3-paper@10 kit of the test above: the transport bar's
    "leaked" box appears, each ion's label carries L, the chance it is leaked after the step on
    screen; at a cooling that repumps, the repump is listed (↺) and explained with each ion's chance
    before and after it (0.12 of it stays), weighed by the chance it acts at all, and books no fault;
    a leak is explained as Clifft samples it and as the decoder's prior folds it; the timeline draws
    the followed ion's L under its n-bar, and the head the ions expected leaked."""
    if not _chrome():
        pytest.skip("no Chrome")
    import zipfile
    from qccd.arch import Architecture
    from qccd.cost import corrected_model
    from qccd.qec.extract import load_program
    from qccd.verify import replay
    from qccd.viz.render import render_html

    with zipfile.ZipFile(TESTS / "fixtures" / "noise" / "leak_surface3_c2lr5x4.zip") as z:
        arch = Architecture.from_json(json.loads(z.read("machine.arch.json")))
        prog = load_program(json.loads(z.read("hardware_program.tsir.json")))
    model = corrected_model("helios")
    path = tmp_path / "c2lr5x4.html"
    render_html(arch, prog, replay(prog, arch, model, check_rules=False), model, path, source=None,
                noise="qccd-noise@8", headline="c2lr5x4 under qccd-noise@8")
    probe = r"""(() => { const out = {};
     out.boxOff = getComputedStyle(document.getElementById('tNzLk').parentNode).display;
     out.state = EDITOR.noiseMode(true);
     out.boxOn = getComputedStyle(document.getElementById('tNzLk').parentNode).display;
     let rp = [];
     for (let i = 0; i < P.frames.length && rp.length < 3; i++) if (EDITOR.noiseAt(i).some(x => x.op === 'REPUMP')) rp.push(i);
     seek(rp[2]); out.step = rp[2];
     out.at = EDITOR.noiseAt();
     out.leak = EDITOR.noiseState().leak;
     out.labels = [...document.querySelectorAll('#nzLabels text')].filter(t => t.getAttribute('display') !== 'none').map(t => t.textContent);
     out.head = (document.querySelector('#nTime .nzhead') || {}).innerText || '';
     out.key = (document.querySelector('#nTime .nzkey') || {}).innerText || '';
     out.lane = [...document.querySelectorAll('#nTime .nzleakt')].length;
     const r = [...document.querySelectorAll('#nWin .nln')].find(x => /REPUMP/.test(x.innerText));
     out.repRow = r ? r.innerText : ''; if (r) r.click();
     out.whyRepump = document.getElementById('nWhy').innerText;
     const k = [...document.querySelectorAll('#nWin .nln')].find(x => /LEAKAGE\(/.test(x.innerText));
     if (k) k.click();
     out.whyLeak = document.getElementById('nWhy').innerText;
     EDITOR.noiseLabels({leak: false}); out.labelsOff = [...document.querySelectorAll('#nzLabels text')].filter(t => t.getAttribute('display') !== 'none').map(t => t.textContent);
     EDITOR.noiseLabels({leak: true});
     return JSON.stringify(out); })()"""
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({"chrome": _chrome(), "pages": {"a": path.resolve().as_uri()}, "steps": [
        {"page": "a", "wait": "!!window.EDITOR && !!window.NOISE && EDITOR.ready && EDITOR.ready()", "timeout": 60000, "stopOnFail": True},
        {"sleep": 400},
        {"page": "a", "eval": probe}]}), encoding="utf-8")
    r = subprocess.run([node, str(TESTS / "workspace_browser.mjs"), str(spec)], capture_output=True, timeout=300, cwd=ROOT)
    res = json.loads(r.stdout.decode("utf-8") or "{}")
    st = res.get("steps", [])
    assert len(st) == 3 and st[0]["ok"] and st[2].get("value"), json.dumps(res)[:3000]
    got = json.loads(st[2]["value"])
    assert got["boxOff"] == "none" and got["boxOn"] != "none", got
    assert got["state"]["noise"] == "qccd-noise@8" and got["state"]["labels"]["leak"] is True
    # after the step on screen: some ions may be leaked, the likeliest first, the expectation their sum
    lk = got["leak"]
    assert lk and lk["expected_leaked"] > 1e-5 and lk["likeliest"], lk
    ps = [v for _, v in lk["likeliest"]]
    assert ps == sorted(ps, reverse=True) and ps[0] <= lk["expected_leaked"]
    # each ion's own label (its n-bar first), not the channels written above it
    own = lambda ts: [t for t in ts if t.startswith("n\u0304")]
    assert any(" L " in t for t in own(got["labels"])) and not any(" L " in t for t in own(got["labelsOff"])), (got["labels"], got["labelsOff"])
    # the repump: each ion's chance before it, the chance it acts (0.88 of it), and no fault booked
    rep = [b for b in got["at"] if b["op"] == "REPUMP"]
    assert rep, got["at"]
    for b in rep:
        assert b["expected_faults"] == 0 and len(b["leaked_before"]) == len(b["targets"])
        assert _close(b["acts"], sum(b["leaked_before"]) * (b["probs"][0] + b["probs"][1]))
    leaks = [b for b in got["at"] if b["op"] == "LEAKAGE"]
    assert leaks and all(b["leaked_before"] and b["acts"] == b["p"] for b in leaks), leaks[:2]
    assert got["repRow"].startswith("↺") and "acts on a leaked ion only" in got["whyRepump"] and "→" in got["whyRepump"]
    assert "stays leaked with 0.12" in got["whyRepump"], got["whyRepump"]
    assert "Sampled by Clifft" in got["whyLeak"] and "DEPOLARIZE1(" in got["whyLeak"] and "before → after" in got["whyLeak"], got["whyLeak"]
    assert got["lane"] == 1 and "leaked now" in got["head"] and "a repump" in got["key"], (got["lane"], got["head"], got["key"])
    bad = [x for x in (res.get("logs") or {}).get("a", []) if x.startswith("EXC") or x.startswith("error")]
    assert not bad, bad
