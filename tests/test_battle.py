"""SIDE BY SIDE (`/battle/`, qccd/site/battlepage.py): two Studio pages on one clock.

The page drives two Studio pages from outside, so what is checked here is what can be checked
without a browser: every control is declared for the hover card and the agent, the page reaches
into a frame in one place only and names none of the template's layout, the picker a board
includes is served with its declarations, and the Goal 3 page adopts it.  The behaviour in a
browser (both sides on one clock, the totals equal to the pages' own) is docs/side-by-side.md's
checklist.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "qccd" / "site" / "battle"


def _page() -> str:
    from qccd.site import battlepage, build
    return battlepage.page(build.PAGE, build.STYLE, [])


def test_every_control_of_the_page_is_described():
    """`data-hint` on every control, and a QCCD_HINTS entry for every key: the hover card's
    sentence and the agent's (docs/agent-interface.md).  No entry for a control that is gone."""
    from qccd.site import battlepage
    page = _page()
    used = set(re.findall(r'data-hint="([\w:-]+)"', battlepage.body([]) + (SRC / "battle.js").read_text(encoding="utf-8")))
    assert used and used == set(battlepage.HINTS), (sorted(used - set(battlepage.HINTS)), sorted(set(battlepage.HINTS) - used))
    assert "window.QCCD_HINTS = Object.assign(window.QCCD_HINTS || {}, " + json.dumps(battlepage.HINTS) in page
    # every button, field and select carries one, itself or through its group
    body = battlepage.body([])
    for tag in re.findall(r"<(?:button|input|select|canvas)\b[^>]*>", body):
        if "data-hint=" in tag:
            continue
        assert re.search(r'data-(?:mode|view)="', tag), f"an undeclared control: {tag}"   # a choice of a declared group
    for group in ('id="sbMode" data-hint="battle:mode"', 'id="sbView" data-hint="battle:view"'):
        assert group in body


def test_the_picker_is_served_with_its_declarations():
    from qccd.site import battlepage
    js = battlepage.pick_js()
    used = set(re.findall(r"setAttribute\('data-hint', '([\w:-]+)'\)", js))
    assert used == set(battlepage.PICK_HINTS), (used, set(battlepage.PICK_HINTS))
    assert "__HINTS__" not in js and json.dumps(battlepage.PICK_HINTS) in js
    assert battlepage.picker(2) == '<script src="../../battle/pick.js"></script>'
    assert battlepage.picker(0) == '<script src="battle/pick.js"></script>'


def test_one_adapter_reaches_into_a_frame():
    """Everything that touches a Studio page from here is the bridge and `stepTimes`: the page
    names no element of the template (tests/test_one_template.py holds that for every file), and
    asks the Studio for its own price, never a second cost model."""
    js = (SRC / "battle.js").read_text(encoding="utf-8")
    assert js.count("contentWindow") == 1 and js.count("BRIDGE_SRC") == 2
    assert "EDITOR" in js and "E.price()" in js and "perFrame" in js
    # the frames open in the Studio's own view-only mode, and nothing is written into a page's style
    assert "path + '#embed'" in js
    assert "createElement('style')" not in js and ".style." not in js.split("// ------------------------------------------------------------------ the two sides")[0]
    from qccd.viz.render import _TEMPLATE
    for name in ("function seek(", "function draw(", "function embedMode("):
        assert name in _TEMPLATE, f"the template no longer has `{name}`: the page's adapter must follow"
    api = json.loads((ROOT / "qccd" / "viz" / "js" / "editor_api.json").read_text(encoding="utf-8"))
    assert api["verbs"]["price"]["use"] == "agent" and api["verbs"]["price"]["kind"] == "read"


def test_only_pages_of_this_site_are_loaded():
    """`sitePath`, run in Node on the page's own source: another site, a script address and the
    page itself are refused; a path from the site's root, from the server's root, and a whole
    address of this site are taken."""
    node = pytest.importorskip("shutil").which("node")
    if not node:
        pytest.skip("no node")
    js = (SRC / "battle.js").read_text(encoding="utf-8").replace("__HINTS__", "{}")
    harness = r"""
const out = [];
globalThis.location = new URL('https://site.example/sub/battle/?x=1');
globalThis.window = { QCCD_BATTLE_CONFIG: { root: '../' } };
globalThis.document = { readyState: 'loading', addEventListener() {} };
""" + js + r"""
const f = window.QCCD_BATTLE.sitePath;
for (const raw of ['board/goal3/p/surface3/c2lr5x4.html', '/sub/board/x.html?v=2', 'https://site.example/sub/board/y.html#step=3',
                   'https://other.example/z.html', '//other.example/z.html', '\\\\other.example\\z.html', 'javascript:alert(1)',
                   'data:text/html,hi', '', '   ', 'battle/', '/sub/battle/index.html', 'http://site.example/sub/board/x.html'])
  out.push([raw, f(raw)]);
console.log(JSON.stringify(out));
"""
    got = dict(json.loads(subprocess.run([node, "-"], input=harness, capture_output=True, text=True, encoding="utf-8", check=True).stdout))
    assert got["board/goal3/p/surface3/c2lr5x4.html"] == "/sub/board/goal3/p/surface3/c2lr5x4.html"
    assert got["/sub/board/x.html?v=2"] == "/sub/board/x.html?v=2"
    assert got["https://site.example/sub/board/y.html#step=3"] == "/sub/board/y.html"
    for refused in ("https://other.example/z.html", "//other.example/z.html", "\\\\other.example\\z.html", "javascript:alert(1)",
                    "data:text/html,hi", "", "   ", "battle/", "/sub/battle/index.html", "http://site.example/sub/board/x.html"):
        assert got[refused] is None, refused


def test_the_versus_emblem_is_drawn_here_and_never_the_only_place_the_result_is():
    """The VS between the two sides: a drawing made in the page (nothing is fetched, no emoji), with
    a text alternative, out of the tab order, described like every control, still for a reader who
    asked for no motion, and its result in the page's words and data."""
    from qccd.site import battlepage
    vs = battlepage.VERSUS
    assert vs.count("<svg") == 1 and 'role="img"' in vs and 'aria-label="A versus B"' in vs
    assert not re.search(r"<img|<image|<use|href|url\(|tabindex|<a\b|<button", vs), "the emblem fetches nothing and takes no focus"
    assert vs.isascii(), "drawn, not typed: no emoji or symbol characters"
    assert 'data-hint="battle:versus"' in vs and "battle:versus" in battlepage.HINTS
    # in the stage, between the two sides: a grid track of its own
    body = battlepage.body()
    assert body.index('data-side="a"') < body.index('id="sbVs"') < body.index('data-side="b"')
    css = (SRC / "battle.css").read_text(encoding="utf-8")
    assert "#sbVs{" in css and "position:absolute" not in css[css.index("#sbVs{"):css.index("/* with the programmes")]
    quiet = css[css.index("@media (prefers-reduced-motion:reduce)"):]
    quiet = quiet[:quiet.index("}\n}") + 3]
    assert "animation:none!important" in quiet and "transition:none!important" in quiet and "transform:none!important" in quiet
    assert "url(" not in css and "@import" not in css
    # the result as words (the result line, the emblem's label) and as data (state().versus)
    js = (SRC / "battle.js").read_text(encoding="utf-8")
    assert "versus: { winner:" in js and "setAttribute('aria-label', label)" in js and "' versus '" in js
    assert "S.mode === 'clock'" in js[js.index("function versus()"):js.index("function clash()")], "step by step it stays still"


def test_present_is_offered_only_where_the_build_has_the_studios_half(tmp_path, monkeypatch):
    """The Present button is the Studio's present mode for a page that frames design pages
    (qccd/viz/js/present_host.js).  The page is built with that file when the tree has it and
    without it otherwise; either way the button starts hidden and the page's script shows it only
    when the host half is there and a side's page can present."""
    from qccd.site import battlepage, build
    assert '<button type="button" id="sbPresent" data-hint="battle:present" aria-pressed="false" data-always hidden>' in battlepage.body()
    js = (SRC / "battle.js").read_text(encoding="utf-8")
    assert "return !!window.QCCD_PRESENT_HOST && SIDES.some(" in js and "b.hidden = !presentable() && !on;" in js
    # the transport the mode is handed is this page's own, one clock for both frames
    for verb in ("'toggle-play'", "'seek-next'", "'seek-prev'", "'seek-first'", "'seek-last'", "'faster'", "'slower'"):
        assert verb in js, verb
    assert "f.setAttribute('allowfullscreen', '')" in js
    fake = tmp_path / "present_host.js"
    fake.write_text("window.QCCD_PRESENT_HOST = {on: function () { return false; }};", encoding="utf-8")
    monkeypatch.setattr(battlepage, "PRESENT_HOST", tmp_path / "absent.js")
    assert "window.QCCD_PRESENT_HOST = {" not in battlepage.page(build.PAGE, build.STYLE, [])
    monkeypatch.setattr(battlepage, "PRESENT_HOST", fake)
    page = battlepage.page(build.PAGE, build.STYLE, [])
    assert page.index("window.QCCD_PRESENT_HOST = {") < page.index("THE ADAPTER"), "the host half comes before the page's script"


def test_a_page_with_the_player_is_driven_through_it_alone():
    """`adapt` takes `window.QCCD_PLAYER` where the page has it and the injected bridge
    otherwise; run in Node on the page's own source, a player's times become the clock, and its
    `ready()` decides between waiting and giving up."""
    node = pytest.importorskip("shutil").which("node")
    if not node:
        pytest.skip("no node")
    js = (SRC / "battle.js").read_text(encoding="utf-8")
    assert "function adapt(win) { return player(win) || bridge(win); }" in js
    a, b = js.index("var NO_TIME"), js.index("function adapt(win)")
    harness = js[a:b] + r"""
function mk(o) { return Object.assign({ steps: () => 3, show() {}, title: 'T - site', truncated: false, whole: 60 }, o); }
const out = {};
out.none = player({}) === null && player({ QCCD_PLAYER: { steps() {} } }) === null;
let p = player({ QCCD_PLAYER: mk({ ready: () => ({ ready: true, priced: true, steps: 3 }), times: () => [10, 0, 50] }) });
let t = p.times(3); out.clock = [Array.from(t.ends), t.total, p.declared, p.title(), p.whole(), p.truncated(), p.presents()];
out.pending = player({ QCCD_PLAYER: mk({ ready: () => ({ ready: true, priced: false, steps: 3 }), times: () => null }) }).times(3);
out.blocked = player({ QCCD_PLAYER: mk({ ready: () => ({ ready: true, priced: false, steps: 3, why: 'blocked' }), times: () => null }) }).times(3);
out.short = player({ QCCD_PLAYER: mk({ ready: () => ({ ready: true, priced: true, steps: 3 }), times: () => [10, 20] }) }).times(3);
out.bad = player({ QCCD_PLAYER: mk({ ready: () => ({ ready: true, priced: true, steps: 3 }), times: () => [10, -1, 5] }) }).times(3);
out.presents = player({ PRESENT: {}, QCCD_PLAYER: mk({ ready: () => ({}), times: () => null }) }).presents();
console.log(JSON.stringify(out));
"""
    got = json.loads(subprocess.run([node, "-"], input=harness, capture_output=True, text=True, encoding="utf-8", check=True).stdout)
    assert got["none"] is True
    assert got["clock"] == [[10, 10, 60], 60, True, "T - site", 60, False, False]
    assert got["pending"].get("wait") is True and "ends" not in got["pending"]
    assert "wait" not in got["blocked"] and got["blocked"]["why"] == "its page could not price the programme"
    assert got["short"] == {"why": "its price does not cover every step"} and got["bad"] == {"why": "its steps carry no time"}
    assert got["presents"] is True


def test_the_goal3_page_offers_compare_on_every_row_that_opens_a_page():
    from qccd.site import build, goal3
    page = goal3.page(build.PAGE, build.STYLE)
    if page is None:
        pytest.skip("this tree has no Goal 3 release")
    assert page.count('<script src="../../battle/pick.js"></script>') == 1
    assert "a.setAttribute('data-compare-page', to)" in page and "'data-compare-group'" in page


def test_the_site_build_writes_the_section(section_pages, monkeypatch):
    from qccd.site import battlepage, debugpage
    from qccd.site.sections import play
    monkeypatch.setattr(debugpage, "write", lambda *a: 0)               # the debugger's own files: tests/test_debug.py
    site = section_pages(play.build, whole=True)
    assert "battle/index.html" in site.put_pages and (site.out / "battle" / "pick.js").exists()
    assert battlepage.index_entries()[0] in site.index
