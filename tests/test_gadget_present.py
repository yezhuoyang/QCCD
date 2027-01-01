"""The gadget viewer's Present mode (qccd/gadget/web/app.js; the design pages' is
tests/test_present_mode.py).

The same mode with the same keys on the viewer's own canvas: the stage alone, the keys move it,
a turn is the whole drawing about the middle of the stage with a pointer read back through it,
the program comes back as the stage's heading and then as the program columns, and leaving
gives the view and the speed back.  Driven through `GADGETS.present` (functions, no timer).
"""

from __future__ import annotations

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
WEB = ROOT / "qccd" / "gadget" / "web"
node = shutil.which("node")


def test_the_keys_are_one_table_with_a_line_of_help_each():
    src = (WEB / "app.js").read_text(encoding="utf-8")
    table = src[src.index("const PR_KEYS = ["):src.index("const PR_POINTER")]
    rows = [r for r in table.splitlines() if r.strip().startswith("{ keys:")]
    keys = []
    for r in rows:
        keys += re.findall(r'"((?:\\"|[^"])*)"', r[r.index("["):r.index("]")])
        assert re.search(r'(hold|verb): "', r) and "label:" in r and "doc:" in r, r
    assert len(rows) >= 20 and len(keys) == len(set(keys)), sorted(k for k in keys if keys.count(k) > 1)
    # the keys the design pages share mean the same here
    studio = (ROOT / "qccd" / "viz" / "js" / "present.js").read_text(encoding="utf-8")
    for key, what in (("w", "move"), ("q", "turn"), ("+", "zoom"), (" ", "toggle-play"), (".", "seek-next"),
                      ("p", "program"), ("f", "full"), ("Escape", "exit"), ("0", "fit")):
        here = next(r for r in rows if f'"{key}"' in r[:r.index("]")])
        there = next(r for r in studio.splitlines() if r.strip().startswith("{ keys:") and f"'{key}'" in r[:r.index("]")])
        assert f'"{what}"' in here and f"'{what}'" in there, (key, what)


PROBE = r"""(() => { const out = {}, G = GADGETS, P = G.present, B = document.body;
  const view = () => { const v = P.state().view; return [v.x, v.y, v.s, v.turn]; };
  const attrs = () => ['data-present', 'data-present-prog', 'data-present-bar'].map(a => B.getAttribute(a));
  const hold = (k, ms, mods) => { P.press(k, mods || {}); for (let t = 0; t < ms; t += 50) P.step(50); P.release(k); };
  out.before = [view(), document.getElementById('rate').value, P.state().path];
  out.enter = [P.enter({link: true}), attrs(), getComputedStyle(document.getElementById('presentBar')).display];
  out.shut = ['left', 'right', 'tlWrap', 'stageTools', 'cols', 'hud'].map(i => getComputedStyle(document.getElementById(i)).display);
  out.app = (r => [r.left, r.top, Math.round(r.width), Math.round(r.height), innerWidth, innerHeight])(document.getElementById('app').getBoundingClientRect());
  const v0 = view(); hold('d', 200); const v1 = view(); out.right = [v0[0], v1[0]];
  hold('w', 200); out.up = [v1[1], view()[1]];
  hold('e', 500); out.turn = view()[3];
  const s0 = view()[2]; hold('=', 300); out.zoom = [s0, view()[2]];
  // a pointer is read back through the turn: a gadget found at a point of the unturned drawing
  // is found again at the point of the screen it is drawn at
  G.drawStage();
  const r = G.stage.getBoundingClientRect(), a = G.S.cam.a, cx = r.width / 2, cy = r.height / 2;
  out.hit = null;
  G.S.cam.a = 0; const flat = [];
  for (let x = 20; x < r.width && flat.length < 1; x += 17) for (let y = 20; y < r.height; y += 17) { const h = P.hitAt(x, y); if (h && h[4] === 'inst') { flat.push([x, y, h[5].path]); break; } }
  G.S.cam.a = a;
  if (flat.length) { const [x, y, path] = flat[0];
    const sx = cx + (x - cx) * Math.cos(a) - (y - cy) * Math.sin(a), sy = cy + (x - cx) * Math.sin(a) + (y - cy) * Math.cos(a);
    const h = P.hitAt(sx, sy); out.hit = [path, h && h[5].path]; }
  out.fit = (P.press('0', {}), view()[3]);
  out.prog = [P.press('p', {}).result, attrs()[1], getComputedStyle(document.getElementById('hud')).display, P.press('p', {}).result, attrs()[1]];
  out.rate = [P.press(']', {}).result, document.getElementById('pbRate') ? 1 : 0];
  out.t = [G.S.t, (P.press('.', {}), G.S.t), (P.press('Home', {}), G.S.t)];
  out.card = (P.press('?', {}), [document.getElementById('presentKeys').hidden, document.querySelectorAll('#presentKeys .pkrow').length, P.keys().length]);
  out.esc = [P.press('Escape', {}).verb, P.state().on, document.getElementById('presentKeys').hidden, P.press('Escape', {}).verb, P.state().on, attrs()];
  out.rateAfter = document.getElementById('rate').value;
  return JSON.stringify(out); })()"""
COLS = "JSON.stringify([getComputedStyle(document.getElementById('cols')).display, document.getElementById('cols').getBoundingClientRect().width > 100])"
AFTER = "JSON.stringify([(v => [v.x, v.y, v.s, v.turn])(GADGETS.present.state().view), document.getElementById('rate').value, GADGETS.present.state().path])"


@pytest.fixture(scope="module")
def seen(tmp_path_factory):
    from chrome_path import find_chrome
    if node is None or not find_chrome():
        pytest.skip("node or Chrome is missing")
    from qccd.gadget.build import build
    from qccd.gadget.logicq import parse
    from qccd.gadget.programs import showcase
    out = tmp_path_factory.mktemp("gadget_present")
    build(parse(showcase(4), name="showcase4"), out_dir=out, rows=1, pairs=2,
          cache_dir=tmp_path_factory.getbasetemp() / "gadget_cache", log=None)
    spec = out / "spec.json"
    spec.write_text(json.dumps({"chrome": find_chrome(), "pages": {"a": (out / "index.html").resolve().as_uri()}, "steps": [
        {"page": "a", "wait": "!!window.GADGETS && GADGETS.ready() && !!GADGETS.present", "timeout": 120000, "stopOnFail": True},
        {"sleep": 400},
        {"page": "a", "eval": "GADGETS.present.program('col')"},
        {"page": "a", "eval": "GADGETS.present.enter({link: true})"},
        {"sleep": 500},
        {"page": "a", "eval": COLS},
        {"page": "a", "eval": "[GADGETS.present.leave(), GADGETS.present.program('off')].join()"},
        {"sleep": 700},
        {"page": "a", "eval": PROBE},
        {"sleep": 700},
        {"page": "a", "eval": AFTER}]}), encoding="utf-8")
    r = subprocess.run([node, str(TESTS / "workspace_browser.mjs"), str(spec)], capture_output=True, timeout=600, cwd=ROOT)
    res = json.loads(r.stdout.decode("utf-8") or "{}")
    st = res.get("steps", [])
    assert len(st) == 11 and all(s.get("ok", True) for s in st) and "value" in st[8], json.dumps(res)[:3000]
    bad = [x for x in (res.get("logs") or {}).get("a", []) if x.startswith("EXC") or x.startswith("error")]
    assert not bad, bad
    return {"cols": json.loads(st[5]["value"]), "probe": json.loads(st[8]["value"]), "after": json.loads(st[10]["value"])}


def test_the_stage_alone_and_the_view_given_back(seen):
    g = seen["probe"]
    entered, attrs, bar = g["enter"]
    assert entered is True and attrs == ["1", "off", "1"] and bar != "none"
    assert g["shut"] == ["none"] * 6, g["shut"]
    left, top, w, h, iw, ih = g["app"]
    assert (left, top) == (0, 0) and abs(w - iw) <= 1 and abs(h - ih) <= 1
    assert g["esc"] == ["exit", True, True, "exit", False, [None, None, None]], "Esc closes the card, then leaves"
    view, rate, path = seen["after"]
    assert path == g["before"][2] and rate == g["before"][1] == g["rateAfter"]
    assert all(abs(a - b) < 1e-6 for a, b in zip(view, g["before"][0])), (view, g["before"][0])


def test_the_keys_move_turn_and_zoom_and_a_pointer_is_read_through_the_turn(seen):
    g = seen["probe"]
    assert g["right"][1] < g["right"][0] and g["up"][1] > g["up"][0], "the eye moves right and up, so the drawing goes left and down"
    assert abs(g["turn"] - 40) < 1e-6 and g["zoom"][1] > g["zoom"][0] and g["fit"] == 0
    assert g["hit"] and g["hit"][0] == g["hit"][1], g["hit"]


def test_the_program_and_the_transport(seen):
    g = seen["probe"]
    assert g["prog"][:2] == ["now", "now"] and g["prog"][2] != "none" and g["prog"][3:] == ["col", "col"]
    assert seen["cols"] == ["flex", True], "the program columns stand beside the machine"
    t0, t1, t2 = g["t"]
    assert t1 > t0 and t2 == 0
    hidden, rows, keys = g["card"]
    assert hidden is False and rows == keys + 5
    assert g["rate"][0] != g["before"][1], "] plays faster"
