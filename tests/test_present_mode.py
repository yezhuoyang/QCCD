"""The Present mode of every design page (qccd/viz/js/present.js, the user's request of 2026-12-26).

The machine alone on the whole screen, for a talk: the keys move the view, the mouse turns it,
the wheel zooms, the program comes back for whoever wants it, and leaving puts the page back as
it was.  The flat stage and the 3-D stage answer the same verbs.  What this file holds:

* the mode is the template's own (inlined, so stamped), its keys are one table, every control it
  adds is described, and every `EDITOR` function it adds is declared;
* on a rendered page (headless Chrome): entering and leaving give back the view, the panels, the
  speed and whether the page could be edited; a held key moves, turns and zooms; the flat
  picture turns with its text upright and a pointer is still read through the turn; the program
  shows as nothing, a card, the column; a framed page hands its verbs to its host; an add-on gets
  its switch; `QCCD_PLAYER` drives the page for a host;
* on a machine built in layers, the same keys drive the 3-D stage;
* a page that frames two design pages presents both (qccd/viz/js/present_host.js).

Everything is driven through functions (`PRESENT.press`, `PRESENT.step`), never a timer, so a
held key lasts exactly as long as the test says.
"""

from __future__ import annotations

import html
import json
import re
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
JS = ROOT / "qccd" / "viz" / "js"


def _chrome():
    from chrome_path import find_chrome
    return find_chrome()


# ------------------------------------------------------------------ the mode is the template's

def test_the_mode_is_inlined_and_the_hosts_half_is_not():
    from qccd.viz import render
    assert "js/present.js" in render.EDITOR_JS, "present.js is not inlined: no page has the mode"
    assert not any("present_host" in f for f in render.EDITOR_JS), "the host's half is a host page's, not a design page's"
    t = render._TEMPLATE
    for needle in ('id="tPresent"', 'id="presentBar"', 'id="presentKeys"', 'id="pbExtra"', "function showAt(",
                   'body[data-present="1"] main{position:fixed'):
        assert needle in t, needle


def test_the_keys_are_one_table_and_every_control_is_described():
    src = (JS / "present.js").read_text(encoding="utf-8")
    table = src[src.index("var KEYS = ["):src.index("var POINTER")]
    keys = []
    for row in re.findall(r"\{ keys: \[([^\]]*)\]", table):
        keys += re.findall(r"'((?:\\'|[^'])*)'", row)
    assert len(keys) > 30 and len(keys) == len(set(keys)), sorted(k for k in keys if keys.count(k) > 1)
    assert all(re.search(r"(hold|verb): '", r) and "label:" in r and "doc:" in r
               for r in table.strip().splitlines()[1:-1]), "a key without its line of help"
    # every control the mode adds to the page has its entry in the Studio's hint table
    from qccd.viz import render
    used = set(re.findall(r'data-hint="(present[\w:-]*)"', render._TEMPLATE))
    hints = (JS / "editor.js").read_text(encoding="utf-8")
    described = set(re.findall(r"'(present[\w:-]*)':\s*\{", hints))
    assert used and used <= described, sorted(used - described)
    assert not described - used, f"hints for controls the mode no longer has: {sorted(described - used)}"
    api = json.loads((JS / "editor_api.json").read_text(encoding="utf-8"))
    api = next(v for v in api.values() if isinstance(v, dict) and "present" in v)
    for fn in ("present", "presentState", "presentProgram", "viewMove", "viewTurn", "viewZoom"):
        assert fn in api and api[fn].get("use") == "agent" and api[fn].get("does"), fn


# ------------------------------------------------------------------ in Chrome

def _pages(out: Path):
    from qccd.api import Machine
    g = Machine.grid(3, 3, name="flat")
    names = [n.id for n in g.arch.device.nodes.values() if n.kind != "junction"]
    q = g.program("hop")
    q.init({"q0": names[0], "q1": names[1]})
    g.render(q, out / "flat.html")
    a = Machine.grid(3, 3, name="a")
    b = Machine.ring(8, 2, name="b", site_zone="trap")
    m = Machine.layered([a, b], risers=[("A.J1_1", "B.S3")], name="grid_under_ring")
    p = m.program("up_and_round")
    p.init({"q0": "A.T0_1h", "q1": "A.T1_0v", "r0": "B.S0", "r1": "B.S5"})
    p.shuttle("q0", ["A.T0_1h", "A.J1_1", "B.S3"])
    p.rotate(+2, loop="B.L0")
    p.rotate(-2, loop="B.L0")
    p.shuttle("q0", ["B.S3", "A.J1_1", "A.T1_1h"])
    m.render(p, out / "layered.html")
    # a host of two frames.  `srcdoc` frames share the host's origin even from file://
    host_js = (JS / "present_host.js").read_text(encoding="utf-8")
    frames = "".join(f'<iframe id="f{k}" srcdoc="{html.escape((out / n).read_text(encoding="utf-8"), quote=True)}"></iframe>'
                     for k, n in (("a", "layered.html"), ("b", "flat.html")))
    (out / "host.html").write_text(
        '<!DOCTYPE html><html><head><meta charset="utf-8"><title>host</title>'
        "<style>body{margin:0}#pair{display:flex;height:80vh}#pair iframe{flex:1 1 0;min-width:0;border:0}</style></head>"
        f'<body><div id="pair">{frames}</div><script>{host_js}</script></body></html>', encoding="utf-8")
    return out


# booted: with its programme, or having said why it has none to replay (as the debugger waits)
READY = "!!window.EDITOR && !!window.PRESENT && !!((EDITOR.ready && EDITOR.ready()) || (EDITOR.why && EDITOR.why()))"

FLAT = r"""(() => { const out = {}, V = window.VIEW, B = document.body;
  const snap = () => ({pose: V.pose(), panels: PANELS.state(), viewOnly: EDITOR.viewOnly(), speed: document.getElementById('speed').value,
                       turned: svg.hasAttribute('data-turn'), kids: [...svg.children].filter(g => g.hasAttribute('transform') && g._turn).length});
  const attrs = () => ['data-present','data-present-prog','data-present-bar','data-present-framed'].map(a => B.getAttribute(a));
  const hold = (k, ms, mods) => { PRESENT.press(k, mods || {}); for (let t = 0; t < ms; t += 50) PRESENT.step(50); PRESENT.release(k); };
  out.before = snap();
  out.enter = EDITOR.present(true); out.state = EDITOR.presentState(); out.attrs = attrs();
  out.main = (r => [r.left, r.top, Math.round(r.width), Math.round(r.height), innerWidth, innerHeight])(document.querySelector('main').getBoundingClientRect());
  out.bar = getComputedStyle(document.getElementById('presentBar')).display;
  out.hidden = ['rail','dock'].map(i => getComputedStyle(document.getElementById(i)).display).concat([getComputedStyle(document.querySelector('.head')).display, getComputedStyle(document.getElementById('progcol')).display]);
  const p0 = V.pose();
  hold('d', 200); const p1 = V.pose(); out.right = [p0.x, p1.x];
  hold('w', 200); const p2 = V.pose(); out.up = [p1.y, p2.y];
  hold('d', 200, {shift: true}); out.fast = [p2.x, V.pose().x];
  PRESENT.press('a', {}); PRESENT.press('d', {}); const pa = V.pose().x; PRESENT.step(100); out.cancel = [pa, V.pose().x]; PRESENT.release('a'); PRESENT.release('d');
  hold('e', 500); out.turn = V.turn();
  const t = svg.querySelector('text');
  out.text = t ? getComputedStyle(t).transform : null; out.unturn = svg.style.getPropertyValue('--unturn');
  // a pointer is read through the turn: the middle of the stage is the middle of the view, and a
  // point 100 px to its right is 100 px of model along the turned x axis
  const r = svg.getBoundingClientRect(), ps = V.pose(), k = r.width / ps.w, ang = -V.turn() * Math.PI / 180;
  const mid = EDITOR.toModel(r.left + r.width / 2, r.top + r.height / 2), off = EDITOR.toModel(r.left + r.width / 2 + 100, r.top + r.height / 2);
  out.through = [[mid.x, mid.y], [ps.x + ps.w / 2, ps.y + ps.h / 2], [off.x - mid.x, off.y - mid.y], [100 / k * Math.cos(ang), 100 / k * Math.sin(ang)]];
  const w0 = V.pose().w; hold('=', 300); out.zoom = [w0, V.pose().w];
  out.fit = (PRESENT.press('0', {}), V.pose());
  out.prog = [EDITOR.presentProgram(), attrs()[1], getComputedStyle(document.getElementById('stageNow')).display,
              EDITOR.presentProgram(), attrs()[1], getComputedStyle(document.getElementById('progcol')).display,
              EDITOR.presentProgram(), getComputedStyle(document.getElementById('progcol')).display];
  out.speed = [document.getElementById('speed').value, PRESENT.press(']', {}).result, PRESENT.press('[', {}).result, PRESENT.press('[', {}).result];
  out.card = (PRESENT.press('?', {}), [getComputedStyle(document.getElementById('presentKeys')).display, document.querySelectorAll('#presentKeys .pkrow').length, PRESENT.keys().length, PRESENT.help().pointer.length]);
  out.esc1 = [PRESENT.press('Escape', {}).verb, PRESENT.on(), getComputedStyle(document.getElementById('presentKeys')).display];
  // the page for a host
  out.player = {v: QCCD_PLAYER.v, total: QCCD_PLAYER.total(), same: QCCD_PLAYER.times() === QCCD_PLAYER.times(), sum: (QCCD_PLAYER.times() || []).reduce((a, b) => a + b, 0),
                ready: QCCD_PLAYER.ready(), steps: QCCD_PLAYER.steps(), n: (QCCD_PLAYER.times() || []).length, show: QCCD_PLAYER.show(0, 0.5), at: QCCD_PLAYER.at(),
                over: QCCD_PLAYER.show(99, 2), at2: QCCD_PLAYER.at(), busy: QCCD_PLAYER.busy(), types: QCCD_PLAYER.types().length};
  // an add-on's switch
  let shown = false, told = [];
  out.addon = [PRESENT.addon({id: 'x', keys: ['b', 'd'], text: 'Extra', hint: 'x:present', doc: 'an add-on', on: () => shown, set: v => { shown = v; }, present: v => told.push(v)}),
               PRESENT.addon({id: 'x', set: () => 0}), !!document.getElementById('pbAddon-x'), PRESENT.press('b', {}).verb, shown,
               document.getElementById('pbAddon-x').getAttribute('aria-pressed'), PRESENT.keys().filter(k => k.verb === 'addon:x')[0].keys];
  hold('e', 300); hold('d', 100);
  out.leave = [PRESENT.press('Escape', {}).verb, PRESENT.on(), attrs()];
  out.told = told;
  out.after = snap();
  // framed: a host presents this page
  out.framed = [PRESENT.enter({framed: true, program: 'now'}), PRESENT.state().framed, getComputedStyle(document.getElementById('presentBar')).display,
                PRESENT.press(' ', {}).result, PRESENT.press('d', {}).result, (PRESENT.release('d'), PRESENT.act('seek-first')), PRESENT.leave()];
  out.after2 = snap();
  return JSON.stringify(out); })()"""

LAYERED_ON = "(() => { PRESENT.enter({link: true}); return PRESENT.stage(true); })()"
LAYERED = r"""(() => { const out = {}, T = STAGE3D;
  const hold = (k, ms) => { PRESENT.press(k, {}); for (let t = 0; t < ms; t += 50) PRESENT.step(50); PRESENT.release(k); };
  const d = c => Math.hypot(c.p[0] - c.t[0], c.p[1] - c.t[1], c.p[2] - c.t[2]);
  out.state = PRESENT.state(); const c0 = T.camera();
  hold('w', 200); const c1 = T.camera(); out.forward = [c0.t, c1.t];
  hold('e', 300); const c2 = T.camera(); out.orbit = [c1.p, c2.p, c1.t, c2.t];
  hold('=', 300); const c3 = T.camera(); out.dolly = [d(c2), d(c3)];
  out.views = [PRESENT.press('2', {}).result, PRESENT.press('1', {}).result];
  return JSON.stringify(out); })()"""
# T goes back to the flat stage (the 3-D stage closes over a few frames), and the mode is left there
LAYERED_FLAT = "JSON.stringify([PRESENT.state().stage, PRESENT.on(), PRESENT.leave(), PRESENT.on(), document.body.getAttribute('data-present')])"

HOST_READY = ("(() => { try { return ['fa', 'fb'].every(i => { const w = document.getElementById(i).contentWindow;"
              " return !!(w && w.PRESENT && w.EDITOR && (w.EDITOR.ready() || w.EDITOR.why())); }); } catch (e) { return false; } })()")
HOST = r"""(() => { const out = {}, H = QCCD_PRESENT_HOST, W = ['fa', 'fb'].map(i => document.getElementById(i).contentWindow), calls = [];
  const s = H.enter({root: document.getElementById('pair'), frames: [fa, fb], program: 'off', screen: false,
                     verbs: {'toggle-play': f => calls.push(['play', f]), 'seek-next': f => calls.push(['next', f])},
                     onEnter: () => calls.push(['enter']), onLeave: () => calls.push(['leave'])});
  out.enter = [s.on, s.frames.map(f => [f.on, f.framed]), document.body.getAttribute('data-present'), document.getElementById('pair').getAttribute('data-present-root')];
  const x0 = W.map(w => w.VIEW.pose().x);
  H.press('d', {}); W.forEach(w => { w.PRESENT.step(100); }); H.release('d');
  out.both = [x0, W.map(w => w.VIEW.pose().x)];
  const t0 = W.map(w => w.VIEW.turn());
  H.press('e', {}, 1); W.forEach(w => { w.PRESENT.step(100); }); H.release('e');
  out.one = [t0, W.map(w => w.VIEW.turn())];
  out.verbs = [H.press(' ', {}).verb, H.press('.', {}, 1).verb, H.press('p', {}).result, W.map(w => w.PRESENT.prog()), H.press('x', {}).verb];
  // a key pressed inside a frame comes to the host as its verb
  out.inside = W[0].PRESENT.press(' ', {}).result;
  out.calls = calls.slice();
  return JSON.stringify(out); })()"""
HOST_LEFT = r"""(() => { const H = QCCD_PRESENT_HOST, W = ['fa', 'fb'].map(i => document.getElementById(i).contentWindow);
  const r = [H.press('Escape', {}).verb, H.on(), W.map(w => w.PRESENT.on()), document.body.getAttribute('data-present')];
  return JSON.stringify(r); })()"""


def _drive(out: Path, name: str, steps: list) -> list:
    """One page in one browser of its own: a page in a tab that is not in front is throttled by
    the browser (no animation frame), and the 3-D stage and a frame's boot wait on those."""
    spec = out / f"{name}.spec.json"
    spec.write_text(json.dumps({"chrome": _chrome(), "pages": {"a": (out / f"{name}.html").resolve().as_uri()},
                                "steps": [dict(s, page="a") if "sleep" not in s else s for s in steps]}), encoding="utf-8")
    r = subprocess.run([node, str(TESTS / "workspace_browser.mjs"), str(spec)], capture_output=True, timeout=600, cwd=ROOT)
    res = json.loads(r.stdout.decode("utf-8") or "{}")
    st = res.get("steps", [])
    assert len(st) == len(steps) and all(x.get("ok", True) for x in st), (name, json.dumps(res)[:3000])
    bad = [x for x in (res.get("logs") or {}).get("a", []) if x.startswith("EXC") or x.startswith("error")]
    assert not bad, (name, bad)
    return st


@pytest.fixture(scope="module")
def seen(tmp_path_factory):
    if node is None or not _chrome():
        pytest.skip("node or Chrome is missing")
    out = _pages(tmp_path_factory.mktemp("present"))
    flat = _drive(out, "flat", [{"wait": READY, "timeout": 120000, "stopOnFail": True}, {"sleep": 300}, {"eval": FLAT}])
    lay = _drive(out, "layered", [
        {"wait": READY + " && document.body.getAttribute('data-3d-ready') === '1'", "timeout": 120000, "stopOnFail": True},
        {"eval": LAYERED_ON},
        {"wait": "STAGE3D.isOn() && !!STAGE3D.camera() && STAGE3D.move(0, 0) !== null", "timeout": 120000, "stopOnFail": True},
        {"eval": LAYERED},
        {"wait": "STAGE3D.move(0, 0) !== null", "timeout": 60000, "stopOnFail": True},
        {"eval": "PRESENT.press('t', {}).verb"},
        {"wait": "!STAGE3D.isOn()", "timeout": 60000, "stopOnFail": True},
        {"eval": LAYERED_FLAT}])
    host = _drive(out, "host", [{"wait": HOST_READY, "timeout": 180000, "stopOnFail": True}, {"eval": HOST}, {"sleep": 200},
                                {"eval": HOST_LEFT}])
    return {"flat": json.loads(flat[2]["value"]), "on3d": lay[1]["value"], "layered": json.loads(lay[3]["value"]),
            "t": lay[5]["value"], "flat_again": json.loads(lay[7]["value"]),
            "host": json.loads(host[1]["value"]), "left": json.loads(host[3]["value"])}


def test_entering_leaves_only_the_machine_and_leaving_gives_the_page_back(seen):
    f = seen["flat"]
    assert f["enter"] is True and f["state"]["on"] and f["state"]["stage"] == "flat" and not f["state"]["framed"]
    assert f["attrs"] == ["1", "off", "1", None]
    left, top, w, h, iw, ih = f["main"]
    assert (left, top) == (0, 0) and abs(w - iw) <= 1 and abs(h - ih) <= 1, f["main"]
    assert f["bar"] != "none" and f["hidden"] == ["none"] * 4, f["hidden"]
    assert f["leave"][0] == "exit" and f["leave"][1] is False and f["leave"][2] == [None] * 4
    # the view, the panels, the speed, whether it could be edited: exactly as before, and upright
    assert f["after"] == f["before"], (f["before"], f["after"])
    assert f["after"]["turned"] is False and f["after"]["kids"] == 0 and f["before"]["viewOnly"] is False


def test_the_keys_move_turn_and_zoom_the_flat_stage(seen):
    f = seen["flat"]
    assert f["right"][1] > f["right"][0] and f["up"][1] < f["up"][0], (f["right"], f["up"])
    # shift is three times as fast; opposite keys cancel
    slow, fast = f["right"][1] - f["right"][0], f["fast"][1] - f["fast"][0]
    assert abs(fast / slow - 3) < 0.05, (slow, fast)
    assert f["cancel"][0] == f["cancel"][1]
    assert abs(f["turn"] - 40) < 0.5, f["turn"]                  # 80 degrees a second, held half a second
    assert f["zoom"][1] < f["zoom"][0]
    assert f["fit"]["turn"] == 0


def test_the_flat_picture_turns_with_its_text_upright_and_the_pointer_follows(seen):
    f = seen["flat"]
    assert abs(float(f["unturn"].strip().removesuffix("deg")) + 40) < 0.01 and f["text"] and f["text"].startswith("matrix("), (f["unturn"], f["text"])
    mid, centre, off, want = f["through"]
    assert all(abs(a - b) < 1e-6 for a, b in zip(mid, centre)), (mid, centre)
    assert all(abs(a - b) < 1e-6 for a, b in zip(off, want)) and abs(off[1]) > 1, (off, want)


def test_the_program_shows_three_ways_and_the_card_is_the_key_table(seen):
    f = seen["flat"]
    a, a_attr, card, b, b_attr, col, c, col_off = f["prog"]
    assert (a, a_attr, b, b_attr, c) == ("now", "now", "col", "col", "off")
    assert card == "block" and col != "none" and col_off == "none"
    shown, rows, keys, pointer = f["card"]
    assert shown != "none" and rows == keys + pointer
    assert f["esc1"][0] == "exit" and f["esc1"][1] is True and f["esc1"][2] == "none", "Esc closes the card before it leaves"
    s0, up, down, down2 = f["speed"]
    assert down == s0 and up != s0 and down2 != up


def test_a_host_drives_the_page_and_an_addon_gets_its_switch(seen):
    f = seen["flat"]
    p = f["player"]
    assert p["v"] == 1 and p["ready"]["ready"] and p["steps"] >= 1 and p["types"] == p["steps"]
    # every step has its time, or the page says why not; the times are one array for one price
    if p["ready"]["priced"]:
        assert p["ready"]["why"] is None and p["n"] == p["steps"] and p["same"] and abs(p["total"] - p["sum"]) < 1e-6
    else:
        assert p["ready"]["why"] in ("pending", "blocked", "partial", "untimed", "total") and p["n"] == 0 and p["total"] is None
    assert p["at"] == [0, 0.5] and p["at2"] == [p["steps"] - 1, 1] and p["busy"] is False
    made, again, button, verb, shown, pressed, keys = f["addon"]
    assert made is True and again is False and button and verb == "addon:x" and shown is True and pressed == "true"
    assert keys == ["b"], "a key the table already has is not the add-on's"
    assert f["told"] == [True, False, True, False], "told on every entering and leaving (the page is presented twice)"
    entered, framed, bar, verb_to_host, held, first, left = f["framed"]
    assert entered and framed and bar == "none" and verb_to_host == "host" and held is True and left is False
    assert f["after2"] == f["before"]


def test_the_same_keys_drive_the_3d_stage(seen):
    assert seen["on3d"] is True
    g = seen["layered"]
    assert g["state"]["stage"] == "3d" and g["state"]["has3d"]
    t0, t1 = g["forward"]
    assert t0 != t1
    p1, p2, ta, tb = g["orbit"]
    assert p1 != p2 and ta == tb, "a turn moves the eye round the place it looks at"
    assert g["dolly"][1] < g["dolly"][0]
    assert g["views"] == ["top", "corner"]
    assert seen["t"] == "stage" and seen["flat_again"] == ["flat", True, False, False, None]


def test_a_page_of_two_frames_presents_both(seen):
    h = seen["host"]
    on, frames, body, root = h["enter"]
    assert on and frames == [[True, True], [True, True]] and body == "1" and root == "1"
    (a0, b0), (a1, b1) = h["both"]
    assert a1 != a0 and b1 != b0, "a held key with the pointer over no frame moves both"
    (ta0, tb0), (ta1, tb1) = h["one"]
    assert ta1 == ta0 and tb1 != tb0, "a key for one frame turns that frame alone"
    play, nxt, prog, progs, unknown = h["verbs"]
    assert (play, nxt, prog, progs, unknown) == ("toggle-play", "seek-next", "now", ["now", "now"], None)
    assert h["inside"] == "host"
    assert h["calls"][:3] == [["enter"], ["play", -1], ["next", 1]], h["calls"]
    verb, on, frames, body = seen["left"]
    assert verb == "exit" and on is False and frames == [False, False] and body is None


# ------------------------------------------------------------------ the debugger beside a presented page

DEBUG_OPEN = "window.QCCD_DEBUG_INPAGE.enter().then(() => JSON.stringify([window.QCCD_DEBUG_INPAGE.active, document.body.getAttribute('data-qdbg')]))"
DEBUG_PRESENT = r"""(() => { const B = document.body, w = () => Math.round(document.querySelector('main').getBoundingClientRect().width),
    panel = () => getComputedStyle(document.getElementById('dbg')).display;
  const out = {addons: PRESENT.addons(), hint: !!(window.QCCD_HINTS || {})['debug:present'], w0: w(), p0: panel()};
  PRESENT.enter({link: true});
  out.away = [panel(), w(), innerWidth, B.getAttribute('data-present-debug')];
  out.b = PRESENT.press('b', {}).verb;
  return JSON.stringify(out); })()"""
DEBUG_BESIDE = r"""(() => { const B = document.body, r = document.getElementById('dbg').getBoundingClientRect(), m = document.querySelector('main').getBoundingClientRect();
  const out = {beside: [getComputedStyle(document.getElementById('dbg')).display, Math.round(r.left), r.top, Math.round(m.width), innerWidth, innerHeight, Math.round(r.height)],
               pressed: document.getElementById('pbAddon-debug').getAttribute('aria-pressed')};
  out.left = [PRESENT.leave(), B.getAttribute('data-present-debug'), getComputedStyle(document.getElementById('dbg')).display, window.QCCD_DEBUG_INPAGE.active];
  return JSON.stringify(out); })()"""


def test_the_debugger_is_put_away_and_comes_back_beside_the_machine(tmp_path):
    """The site's debugger in a presented page (`PRESENT.addon`, qccd/site/debugpage.py): put
    away with the rest, back beside the machine with the B key, and as it was after leaving."""
    if node is None or not _chrome():
        pytest.skip("node or Chrome is missing")
    from qccd.api import Machine
    from qccd.site import debugpage
    g = Machine.grid(3, 3, name="flat")
    names = [n.id for n in g.arch.device.nodes.values() if n.kind != "junction"]
    q = g.program("hop")
    q.init({"q0": names[0], "q1": names[1]})
    g.render(q, tmp_path / "plain.html")
    page = (tmp_path / "plain.html").read_text(encoding="utf-8")
    j = page.rindex("</body>")
    (tmp_path / "debug.html").write_text(page[:j] + debugpage.workspace_inject() + page[j:], encoding="utf-8")
    st = _drive(tmp_path, "debug", [
        {"wait": READY + " && !!window.QCCD_DEBUG_INPAGE", "timeout": 120000, "stopOnFail": True},
        {"eval": DEBUG_OPEN},
        {"eval": DEBUG_PRESENT},
        {"wait": "document.body.getAttribute('data-present-debug') === '1'", "timeout": 60000, "stopOnFail": True},
        {"eval": DEBUG_BESIDE}])
    assert json.loads(st[1]["value"]) == [True, "1"]
    a, b = json.loads(st[2]["value"]), json.loads(st[4]["value"])
    assert a["addons"] == [{"id": "debug", "on": False}] and a["hint"] and a["p0"] != "none"
    panel, w, iw, mark = a["away"]
    assert panel == "none" and abs(w - iw) <= 1 and mark is None and w > a["w0"], "the machine has the whole window"
    assert a["b"] == "addon:debug"
    shown, left, top, main_w, iw, ih, height = b["beside"]
    assert shown != "none" and top == 0 and abs(height - ih) <= 1 and abs(left - main_w) <= 1 and main_w < iw, b["beside"]
    assert b["pressed"] == "true"
    assert b["left"] == [False, None, a["p0"], True], "leaving leaves the debugger open, as it was"


# ------------------------------------------------------------------ a very large machine built in layers

DENSE = r"""JSON.stringify({g: L.g, far: isFar(), painted: STAGE3D.state().painted, layers: L.panels ? L.panels.length : null,
  near: farCss(4), afar: farCss(0.05), rail: L.sw_rail, trap: L.site_t,
  widths: (farCss(0.05).match(/stroke-width:([0-9.]+)/g) || []).map(t => +t.split(':')[1])})"""


def test_a_very_large_layered_machine_is_the_flat_stages_drawing_in_3d_too(tmp_path):
    """Its layers are the flat stage's own picture (never the plain bars drawn when there is none), at
    the proportions of a small machine, and its rails keep a least width on the screen from afar."""
    if node is None or not _chrome():
        pytest.skip("node or Chrome is missing")
    from qccd.api import Machine
    rings = [Machine.ring(700, 2, name=f"r{i}", site_zone="trap") for i in range(5)]
    names = "ABCDE"
    m = Machine.layered(rings, risers=[(f"{a}.S0", f"{b}.S0") for a, b in zip(names, names[1:])], name="tower")
    p = m.program("still")
    p.init({"q0": "A.S0", "q1": "E.S5"})
    m.render(p, tmp_path / "tower.html")
    st = _drive(tmp_path, "tower", [
        {"wait": READY + " && document.body.getAttribute('data-3d-ready') === '1'", "timeout": 120000, "stopOnFail": True},
        {"eval": "document.getElementById('t3d').click(); 1"},
        {"wait": "STAGE3D.isOn() && STAGE3D.state().painted === 5", "timeout": 180000, "stopOnFail": True},
        {"eval": DENSE}])
    d = json.loads(st[3]["value"])
    assert d["g"] == 40 and d["far"] and d["painted"] == 5, d
    assert d["rail"] < d["trap"], d                       # a rail is a wire, a trap a bar
    assert d["widths"] and min(d["widths"]) * 0.05 >= 0.5, d      # half a pixel at least, seen from afar
