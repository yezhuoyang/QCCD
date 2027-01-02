"""The Debug panel: the debugger beside a program, in any page that shows one.

`debug.js` with `panel.css` and `inpage.css` is the panel; `debug_api.json` declares the verbs an
agent may call on it, and `lessons.py` holds what it teaches.  The website loads it when the Debug
button of a page is pressed (`qccd/site/debugpage.py`), with its own Python in the browser.  A page of
the person's workspace carries it from the start (`workspace_inject`), with the workspace's Python.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from ..faults import FAULTS
from ..guide import guide
from ...repo_paths import REPO
from ...ruleset import catalogue, load, names
from ...ruleset.syntax import KEYWORDS
from ...ruleset.vocabulary import TERMS
from .lessons import ALIASES, COOKBOOK, LESSONS, SYNONYMS

SRC = Path(__file__).parent


# ------------------------------------------------------------------ what it knows

def rulesets() -> list[dict]:
    """Every rule set the website ships, written out whole, for the Rules tab."""
    out = []
    for n in names():
        rs = load(n)
        out.append({"name": n, "title": rs.title, "rules": rs.ids, "text": rs.text()})
    out.sort(key=lambda r: (r["name"] != "standard", r["name"]))
    return out


def library() -> dict:
    """Every rule the website knows, for the Rules tab: grouped as the Rules page groups them
    (qccd/workspace/web/rules.js), each with its words, its formula as written, and the rule sets
    that use it."""
    js = (REPO / "qccd" / "workspace" / "web" / "rules.js").read_text(encoding="utf-8")
    groups = []

    def dec(t: str) -> str:
        return json.loads('"' + t.replace("\\'", "'").replace('"', '\\"') + '"')

    for m in re.finditer(r"\{\s*id:\s*'([^']+)',\s*title:\s*'((?:[^'\\]|\\.)*)',\s*blurb:\s*'((?:[^'\\]|\\.)*)',"
                         r"\s*rules:\s*\[([^\]]*)\]", js):
        groups.append({"id": m.group(1), "title": dec(m.group(2)), "blurb": dec(m.group(3)),
                       "rules": re.findall(r"'([^']+)'", m.group(4))})
    sets: dict[str, list[str]] = {}
    for n in names():
        try:
            for rid in load(n).ids:
                sets.setdefault(rid, []).append(n)
        except Exception:                    # a set that does not load is not offered either
            continue
    rules = []
    for r in catalogue().rules:
        rules.append({"id": r.id, "title": r.title, "about": r.about, "source": r.source, "core": r.core,
                      "when": r.when_text or "", "text": r.text, "sets": sorted(sets.get(r.id, [])),
                      "aka": ALIASES.get(r.id, "")})
    known = {r["id"] for r in rules}
    for g in groups:
        g["rules"] = [x for x in g["rules"] if x in known]
    grouped = {x for g in groups for x in g["rules"]}
    rest = [r["id"] for r in rules if r["id"] not in grouped]
    if rest:
        groups.append({"id": "rules-other", "title": "Other rules",
                       "blurb": "Rules about a paper's own model, the machine's drawing and the programme's own claims.",
                       "rules": rest})
    return {"groups": groups, "rules": rules}


def words() -> list[dict]:
    """Every word of the rule language about a device and its programme: how it is written, what it
    gives, what it means."""
    order = {"hardware": 0, "time": 1, "execution": 2, "circuit": 3, "model": 4}
    out = [{"w": t.name, "sig": t.signature, "ret": t.returns, "m": t.meaning, "g": t.group, "set": bool(t.domain)}
           for t in TERMS.values() if t.group in order]
    out.sort(key=lambda x: (order[x["g"]], x["w"]))
    return out


def faults() -> dict:
    """What each broken copy the tutorial can make is, for the page to say."""
    return {f.id: {"rule": f.rule, "title": f.title, "families": list(f.families)} for f in FAULTS.values()}


def config(cat: list[dict], python: dict, root: str = "../") -> dict:
    """What the panel reads when it starts.  `cat` is the programs it offers to open, and `python` who
    judges the rules: the browser's own Python, or a service."""
    api = json.loads((SRC / "debug_api.json").read_text(encoding="utf-8"))
    return {"root": root, "catalogue": cat, "rulesets": rulesets(),
            "examples": [{"g": g, "t": t, "d": d, "text": x} for g, t, d, x in COOKBOOK],
            "lessons": list(LESSONS), "faults": faults(),
            "library": library(), "words": words(), "keywords": sorted(KEYWORDS), "synonyms": SYNONYMS,
            "guide": guide(),
            "python": python,
            "verbs": sorted(api["verbs"])}


# ------------------------------------------------------------------ its button

#: the Debug button, beside the Studio's transport, in a script that has a function `toggle`
BUTTON = r"""    var bar = document.querySelector('#stagebar .ctrl');
    if(bar && !document.getElementById('qdbgBtn')){
      var b = document.createElement('button');
      b.id = 'qdbgBtn'; b.type = 'button'; b.className = 'tgl'; b.setAttribute('aria-pressed', 'false');
      b.setAttribute('data-hint', 'debug:enter'); b.textContent = 'Debug';
      b.title = '__TITLE__';
      b.addEventListener('click', toggle);
      var after = document.getElementById('tLabels');
      if(after && after.parentNode === bar) bar.insertBefore(b, after.nextSibling); else bar.appendChild(b);
    }"""


def with_button(script: str, title: str) -> str:
    """`script` with the button where it says `__DEBUG_BUTTON__`; `title` is the button's tooltip."""
    return script.replace("__DEBUG_BUTTON__", BUTTON.replace("__TITLE__", title))


#: THE DEBUGGER WHILE A PAGE IS PRESENTED (the Studio's Present mode, `qccd/viz/js/present.js`).
#: The mode puts everything but the machine away, the panel with it (`inpage.css`).  This asks the
#: mode for a switch in its bar and a key (`PRESENT.addon`), which bring the panel back beside the
#: machine; `open` opens the debugger on the page, loading it first where it is not there yet.
#: Both hosts of the Debug button below carry it.
PRESENT_SWITCH = r"""  function presentSwitch(open){
    if(!window.PRESENT || !PRESENT.addon) return;
    var mark = function(on){
      if(on) document.body.setAttribute('data-present-debug', '1'); else document.body.removeAttribute('data-present-debug');
    };
    PRESENT.addon({ id: 'debug', keys: ['b', 'B'], label: 'B', text: 'Debug', hint: 'debug:present',
      doc: 'the debugger beside the machine, or put away again',
      on: function(){ return document.body.getAttribute('data-present-debug') === '1'; },
      set: function(on){
        if(!on){ mark(false); return null; }
        return open().then(function(){ mark(true); window.dispatchEvent(new Event('resize')); });
      },
      present: function(on){ if(!on) mark(false); } });
  }"""
PRESENT_HINT = ("'debug:present': { t: 'Debug, while presenting', "
                "d: 'show the debugger beside the presented machine, or put it away again (the B key)' }")


def with_present(script: str) -> str:
    return script.replace("__PRESENT_SWITCH__", PRESENT_SWITCH).replace("__PRESENT_HINT__", PRESENT_HINT)


# ------------------------------------------------------------------ in the person's workspace

#: The Debug button in a page of the person's workspace (its Studio, a run's page), where the
#: debugger itself is already on the page (`workspace_inject`): the same button the site's loader
#: puts beside the Studio's transport, and `#debug` in the address opens the panel.
WORKSPACE_BUTTON = r"""<script id="qdbg-workspace">
(function(){
  if(window.self !== window.top) return;                 // a run framed side by side: no panel
  function toggle(e){
    if(e){ e.preventDefault(); e.stopPropagation(); }
    window.QCCD_DEBUG_INPAGE.toggle().catch(function(err){ if(window.console) console.warn(err); });
  }
__PRESENT_SWITCH__
  function start(){
    // debug.js boots on DOMContentLoaded too, and was there first
    if(!window.QCCD_DEBUG_INPAGE || !document.getElementById('svg')) return;
__DEBUG_BUTTON__
    presentSwitch(function(){ return window.QCCD_DEBUG_INPAGE.enter(); });
    if(/^#debug(&|$)/.test(location.hash)) window.QCCD_DEBUG_INPAGE.enter().catch(function(){});
  }
  window.QCCD_HINTS = Object.assign(window.QCCD_HINTS || {}, { 'debug:enter': { t: 'Debug',
    d: 'debug this program here, beside it: step forward and back, see each rule at work at every step, check your own assertions, have your agent review it' },
    __PRESENT_HINT__ });
  if(document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();
</script>"""
WORKSPACE_TITLE = 'debug this program here: step it forward and back, see each rule at work at every step, ask your agent to review it'


def workspace_inject(endpoint: str = "/api/debug/web") -> str:
    """The debugger in a page of the person's workspace (its Studio, a run's page): the panel's code
    on the page itself (the workspace's pages load nothing from elsewhere), and its rule language
    the workspace's own Python, behind `endpoint` -- the same module the site's pages run in the
    browser, so the answers are the same, with nothing to download."""
    cfg = config([], {"backend": "service", "endpoint": endpoint}, root="/")
    cfg["host"] = "inpage"
    css = ((SRC / "panel.css").read_text(encoding="utf-8") + (SRC / "inpage.css").read_text(encoding="utf-8")
           + "\n:root{--qdbg-top:0px}\n")
    blob = json.dumps(cfg, separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/")
    js = (SRC / "debug.js").read_text(encoding="utf-8").replace("</script", "<\\/script")
    return ("<style id=\"qdbg-css\">\n" + css + "</style>\n<script>window.QCCD_DEBUG_CONFIG=" + blob + ";</script>\n"
            "<script>\n" + js + "\n</script>\n" + with_present(with_button(WORKSPACE_BUTTON, WORKSPACE_TITLE)) + "\n")
