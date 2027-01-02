"""The Debug page (`/debug/`): any program on the website, step by step, checked by rules.

The page hosts a Studio page -- a leaderboard entry, a Reproduce run, a compiled example,
the reader's own design, or a file from their computer -- in a frame, unchanged, and drives
it from beside it: forward and back one step, watched ions and places, breakpoints, and the
rule language's verdicts drawn on the picture as red crosses where they fail.

Nothing in the Studio is edited for it, so no page's stamp moves and every page already on
the site can be debugged as it is.  The rules are judged by the grader's own Python
(`qccd.debug`, `qccd.ruleset`), run in the browser by Pyodide, which this module copies onto
the site from a pinned release (checked by its digest) so the page never fetches code from
anywhere but the site itself.

    put(...)                    the page: the panel (`qccd/debug/panel/`) in a frame of its own (debug/debug.css)
    debug/worker.js             the Python worker (a module worker)
    debug/qccd-py.zip           the Python the worker runs: qccd's own packages
    debug/pyodide/*             the runtime, five files

`python -m qccd site --only debug -o SITE` builds the section alone, over the Studio pages of a
site that is there.  See docs/debug.md.
"""

from __future__ import annotations

import hashlib
import html
import io
import json
import re
import subprocess
import tarfile
import urllib.request
import zipfile
from pathlib import Path

from ..debug import panel
from ..repo_paths import PACKAGE, REPO as ROOT
from ..viz.linked import DATA_OPEN
from .shell import FRAME, document

HERE = Path(__file__).parent
SRC = HERE / "debug"

PYODIDE_VERSION = "314.0.7"
PYODIDE_URL = (f"https://github.com/pyodide/pyodide/releases/download/{PYODIDE_VERSION}/"
               f"pyodide-core-{PYODIDE_VERSION}.tar.bz2")
PYODIDE_SHA256 = "2abdcc2e35208af406e07724cffa85bc582ced97e9028383ecf5462541393f95"
#: what the worker loads; the rest of the release (a Node launcher, type files) stays out
PYODIDE_FILES = ("pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm", "python_stdlib.zip",
                 "pyodide-lock.json")
#: the panel's Python, as its settings name it: this runtime, in the page's own worker
PYTHON = {"version": PYODIDE_VERSION, "worker": "worker.js"}
CACHE = ROOT / "out" / "debug-cache"

#: qccd's packages the worker imports: the debugger, the rule language and what it reads,
#: and the Studio's renderer (an uploaded device and programme are drawn as the site draws them)
PY_PACKAGES = ("debug", "ruleset", "verify", "author", "arch", "ir", "cost", "viz", "evalset", "phys", "qec", "codes", "sim")
PY_MODULES = ("__init__.py", "api.py", "repo_paths.py")
#: the one device the renderer reads off disk (`qccd.arch.template.DEFAULT_TEMPLATE`)
PY_ARCH = ("ring144_24v",)


# ------------------------------------------------------------------ the runtime

def release(cache: Path = CACHE) -> Path:
    """Where the pinned release is kept once it has been downloaded."""
    return cache / f"pyodide-core-{PYODIDE_VERSION}.tar.bz2"


def pyodide_files(cache: Path = CACHE) -> dict[str, bytes]:
    """The runtime's five files, from the pinned release (downloaded once into `cache`,
    and refused if its digest is not the one pinned here)."""
    cache.mkdir(parents=True, exist_ok=True)
    tar = release(cache)
    if not tar.exists():
        with urllib.request.urlopen(PYODIDE_URL, timeout=120) as r:
            data = r.read()
        tar.write_bytes(data)
    data = tar.read_bytes()
    got = hashlib.sha256(data).hexdigest()
    if got != PYODIDE_SHA256:
        raise SystemExit(f"{tar} has digest {got}, not the pinned {PYODIDE_SHA256}; delete it to fetch again")
    out: dict[str, bytes] = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:bz2") as t:
        for m in t.getmembers():
            name = m.name.split("/")[-1]
            if name in PYODIDE_FILES and m.isfile():
                f = t.extractfile(m)
                if f is not None:
                    out[name] = f.read()
    missing = [n for n in PYODIDE_FILES if n not in out]
    if missing:
        raise SystemExit(f"the Pyodide release lacks {', '.join(missing)}")
    return served(out)


#: Edits that make the release work from any static server.  qccd.academy's nginx (1.18) maps
#: neither `.mjs` nor `.wasm`, and serves both as application/octet-stream: a module worker
#: refuses to import a `.mjs` served so, and Pyodide compiles its wasm with
#: `instantiateStreaming`, which refuses that type and then only logs a warning (the page would
#: wait forever).  So the modules are served as `.js`, and the wasm is compiled from its bytes,
#: whatever type it comes with.  Each edit must match exactly once in the pinned release.
SERVED = {"pyodide.mjs": "pyodide.esm.js", "pyodide.asm.mjs": "pyodide.asm.js"}
PATCHES = {
    "pyodide.mjs": (("pyodide.asm.mjs", "pyodide.asm.js"),
                    ("n?l=await WebAssembly.instantiateStreaming(n,s):l=await WebAssembly.instantiate(await t,s)",
                     "l=n?await WebAssembly.instantiate(await (await n).arrayBuffer(),s):await WebAssembly.instantiate(await t,s)")),
    "pyodide.asm.mjs": (("pyodide.asm.mjs", "pyodide.asm.js"),),
}


def served(files: dict[str, bytes]) -> dict[str, bytes]:
    """The release's files under the names, and with the edits, the page serves them with."""
    out = {}
    for name, data in files.items():
        for old, new in PATCHES.get(name, ()):
            text = data.decode("utf-8")
            if text.count(old) != 1:
                raise SystemExit(f"Pyodide {PYODIDE_VERSION}'s {name} holds {old[:50]!r} {text.count(old)} times, not once: "
                                 "the release changed; review debugpage.PATCHES")
            data = text.replace(old, new).encode("utf-8")
        out[SERVED.get(name, name)] = data
    return out


def _committed(rel: str) -> bytes | None:
    """A file as HEAD has it (the shared tree's arch/ carries other sessions' edits)."""
    try:
        return subprocess.run(["git", "show", f"HEAD:{rel}"], cwd=ROOT, capture_output=True,
                              check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None


def python_zip() -> bytes:
    """qccd's own Python, as the worker unpacks it: the packages in `PY_PACKAGES` (sources,
    rule sets, the Studio's scripts and schema), the top-level modules, and the template
    machine the renderer reads."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        def add(p: Path):
            rel = f"{PACKAGE.name}/{p.relative_to(PACKAGE).as_posix()}"
            info = zipfile.ZipInfo(rel, date_time=(2020, 1, 1, 0, 0, 0))   # same bytes every build
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, p.read_bytes())
        for m in PY_MODULES:
            if (PACKAGE / m).exists():
                add(PACKAGE / m)
        for name in PY_PACKAGES:
            for p in sorted((PACKAGE / name).rglob("*")):
                if panel.SRC in p.parents:                       # the panel is the page's, not the worker's
                    continue
                if p.is_file() and "__pycache__" not in p.parts and p.suffix in (".py", ".rules", ".eval", ".js", ".json"):
                    add(p)
        for stem in PY_ARCH:
            rel = f"arch/{stem}.arch.json"
            data = _committed(rel) or (ROOT / rel).read_bytes()
            info = zipfile.ZipInfo(rel, date_time=(2020, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, data)
    return buf.getvalue()


# ------------------------------------------------------------------ what the page offers

#: how a page of the site is grouped in the Open list, by where it lives
GROUPS = (("board/goal3/", "Goal 3"), ("board/", "Architecture designs"), ("reproduce/", "Reproduce"), ("compilation/", "Compilation"),
          ("gadgets/", "Gadgets"), ("rules/", "Rules examples"), ("language/", "Language examples"),
          ("book/", "Tutorial examples"), ("physics/", "Physics"), ("distributed/", "Distributed Computation"),
          ("", "Design and tutorial"))
#: what makes a page a Studio page (the Studio's own data block): a board index draws an <svg> too
STUDIO_MARK = DATA_OPEN


def catalogue(app_pages: list[tuple[str, str]], index: list[dict] | None = None) -> list[dict]:
    """Every Studio page the build wrote, as `{t: title, g: group, u: path}`, titled from the
    search index where it has the page and from the page's own <title> otherwise."""
    titles: dict[str, str] = {}
    for e in index or ():
        u = str(e.get("u", "")).split("#")[0]
        if u.endswith(".html") and u not in titles:
            titles[u] = str(e.get("t", ""))
    out, seen = [], set()
    for rel, title in app_pages:
        if rel in seen or rel.startswith(("debug/", "book/ex/")):     # itself, and the figures inside the Lean lessons
            continue
        seen.add(rel)
        g = next(name for prefix, name in GROUPS if rel.startswith(prefix))
        t = titles.get(rel) or title or rel
        if rel == "studio.html":
            t = "The Design page (a blank canvas, or your own design)"
        out.append({"t": t, "g": g, "u": rel})
    # a title several pages share (every compiled example's is "chain4 - circuit+cooling") says
    # which page it is by its file name too (by its folder's, for a page served as one)
    seen_t: dict[str, int] = {}
    for r in out:
        seen_t[r["t"]] = seen_t.get(r["t"], 0) + 1
    for r in out:
        if seen_t[r["t"]] > 1:
            r["t"] = f"{r['t']} · {r['u'].removesuffix('/index.html').rsplit('/', 1)[-1].removesuffix('.html')}"
    have = {r["u"]: r for r in out}
    for r in goal3_pages():                   # a Goal 3 page the build saw too keeps Goal 3's own words
        if r["u"] in have:
            have[r["u"]].update(r)
        else:
            out.append(r)
    order = {name: i for i, (_, name) in enumerate(GROUPS)}
    out.sort(key=lambda r: (order.get(r["g"], 99), r["u"]))
    return out


#: THE GUARDED PROGRAMS (the user, 2026-12-04).  The Debug page and its config.json are for every
#: visitor, so, like the search index (sections/search.py), they name no page a visitor may not open: no Goal 3
#: point (members only) and nothing under layers/ or hamsim/m/ (the readers granted `layers`, `hamsim`).  Each guard's rows go
#: to a file under a path the same guard covers (`qccd/site/access.py`); debug.js fetches the files and
#: adds what the web server lets out to the reader, so a member's Debug page still opens Goal 3 and
#: takes the tutorial, and a visitor's lists neither the names nor the addresses.
GUARDED = {"member": "board/goal3/debug-programs.json", "layers": "layers/debug-programs.json",
           "hamsim": "hamsim/m/debug-programs.json"}


def guard_of(u: str) -> str | None:
    """Who may open a page of the site (`access.guard_of`)."""
    from . import access
    return access.guard_of(u)


def split_guarded(cat: list[dict]) -> tuple[list[dict], dict[str, list[dict]]]:
    """The catalogue as the public page carries it, and each guard's rows, by the file they go to."""
    public: list[dict] = []
    guarded: dict[str, list[dict]] = {}
    for r in cat:
        g = guard_of(r["u"])
        if g is None:
            public.append(r)
        else:          # a guard with no file of its own would drop its rows: that is a build error
            guarded.setdefault(GUARDED[g], []).append(r)
    return public, guarded


#: Goal 3's codes, as its page names them
GOAL3_CODES = {"surface3": "surface code d=3", "surface5": "surface code d=5", "surface7": "surface code d=7",
               "color3": "colour code d=3", "color5": "colour code d=5", "color7": "colour code d=7",
               "hgp58": "hypergraph product code [[58,4]]", "bb72": "bivariate bicycle code [[72,12,6]]"}


def goal3_pages(manifest: Path | None = None) -> list[dict]:
    """The point pages of Goal 3's latest compile (board/goal3/p/<code>/<point>.html), from the Goal 3
    page manifest.  Those pages are written and deployed by goals/goal3/pages.py, not by the site build,
    so the build never sees them: without this the Debug page could not open a single Goal 3 circuit.

    THE LATEST COMPILE ONLY (the user, 2026-12-03).  The manifest keeps every page ever drawn: the
    archive's points ("ok") beside the final run's ("prepared").  The archive was compiled by older
    compilers and judged by older rules, so its programs fail rules the site holds today (Ke Sun found
    two Cyclone points that break Y6, and none of them knows the chain-order rules R34 and R42).  Once
    the final run is in the manifest, the archive is not offered; a manifest without it lists what it has."""
    path = manifest or ROOT / "goals" / "goal3" / "pages.json"
    if not path.is_file():
        return []
    doc = json.loads(path.read_text(encoding="utf-8"))
    sets: dict = {}
    judged = path.parent / "rules.json"
    if judged.is_file():                          # the rule set each family's points were judged by
        for code, fams in (json.loads(judged.read_text(encoding="utf-8")).get("codes") or {}).items():
            for fam, row in fams.items():
                if isinstance(row, dict) and row.get("set"):
                    sets[(code, fam)] = row["set"]
    rows = [(code, point, row) for code in sorted(doc) for point, row in sorted(doc[code].items())
            if isinstance(row, dict) and row.get("page")]
    # "prepared": compiled and judged, its rate left to the campaign (the final run's rows)
    latest = {"prepared"} if any(row.get("status") == "prepared" for _, _, row in rows) else {None, "ok"}
    out = []
    for code, point, row in rows:
        page = row["page"]
        if row.get("status") not in latest:
            continue
        fam = row.get("family") or ""
        r = {"t": f"Goal 3 · {GOAL3_CODES.get(code, code)} · {fam} {point}".replace("  ", " "),
             "g": "Goal 3", "u": f"board/goal3/p/{page}", "c": code, "f": fam, "p": point}
        if row.get("instructions"):
            r["n"] = int(row["instructions"])
        # the page's own rule set where it names one (a point compiled another way), else its family's
        if row.get("rule_set") or sets.get((code, fam)):
            r["s"] = row.get("rule_set") or sets[(code, fam)]
        out.append(r)
    return out


def page_title(page: str) -> str:
    m = re.search(r"<title>(.*?)</title>", page, re.S)
    return html.unescape(m.group(1)).strip() if m else ""


def studio_pages(site: Path) -> list[tuple[str, str]]:
    """Every page of a built site the debugger can open, as `(path, title)`: the Studio pages, which
    carry the loader.  Its own page is none of them, nor is Side by side, which plays two of them."""
    found = []
    for p in sorted(site.rglob("*.html")):
        rel = p.relative_to(site).as_posix()
        if not rel.startswith(("debug/", "battle/")):
            page = p.read_text(encoding="utf-8")
            if 'id="qdbg-loader"' in page:
                found.append((rel, page_title(page)))
    return found


#: the Debug page's frame; the toolbar, the panels and the timeline are debug.js's own (TOOLS_HTML,
#: SIDE_HTML, TIME_HTML), the same controls a Studio page's panel carries.  Until a program is open
#: only the bar's two buttons and the start show (body[data-qopen="0"], debug.css).
BODY = """<div id="dbg">
<header id="dbgBar">
  <button id="dOpen" type="button" data-hint="debug:open">Programs</button>
  <button id="dLearn" type="button" data-hint="debug:learn">Tutorial</button>
  <span id="dSrc" class="q-src" data-hint="debug:source">no program open</span>
  <span class="q-sep"></span>
  <span id="dTools" class="q-tools"></span>
</header>
<div id="dbgBody">
  <section id="dbgStage">
    <iframe id="dFrame" title="the program, in the Studio" allowfullscreen></iframe>
    <div id="dStart"></div>
    <div id="dMsg" role="status"></div>
  </section>
  <div id="dSplit" data-hint="debug:split" title="drag to resize"></div>
  <aside id="dbgSide"></aside>
</div>
<div id="dTime" data-hint="debug:timeline"></div>
</div>"""


#: What every Studio page of the site loads (`with_loader`; the site serves it once, as `debug.js` of
#: its frame): a Debug button beside the Studio's transport, and the bar's Debug link, both of which
#: open the debugger HERE, beside the program the reader is looking at -- no other page, no reload,
#: the reader's own unsaved design included.  The debugger itself (debug/inpage.js, inpage.css,
#: config.json) loads the first time it is opened.  An agent's `debug` verbs work on the page
#: before then: each opens the panel and runs.  Nothing happens inside a frame (the Debug page's
#: own, an embedded example) or on an embed.
LOADER = r"""
(function(){
  if(window.self !== window.top || /(^|[#&])embed(&|$)/.test(location.hash)) return;
  var nav = document.getElementById('sitenav'), brand = nav && nav.querySelector('.sn-brand');
  if(!brand || !document.getElementById('svg')) return;
  var ROOT = brand.getAttribute('href') || './', VERBS = __VERBS__, loading = null;
  function load(){
    if(window.QCCD_DEBUG_INPAGE) return Promise.resolve(window.QCCD_DEBUG_INPAGE);
    if(loading) return loading;
    loading = fetch(ROOT + 'debug/config.json').then(function(r){
      if(!r.ok) throw new Error('the debugger is not on this site');
      return r.json();
    }).then(function(cfg){
      cfg.host = 'inpage'; cfg.root = ROOT; cfg.python = cfg.python || {};
      cfg.python.worker = ROOT + 'debug/worker.js';
      window.QCCD_DEBUG_CONFIG = cfg;
      return new Promise(function(ok, no){
        var l = document.createElement('link'); l.rel = 'stylesheet'; l.href = ROOT + 'debug/inpage.css';
        document.head.appendChild(l);
        var s = document.createElement('script'); s.src = ROOT + 'debug/inpage.js';
        s.onload = function(){ ok(window.QCCD_DEBUG_INPAGE); };
        s.onerror = function(){ no(new Error('the debugger did not load')); };
        document.head.appendChild(s);
      });
    });
    loading.catch(function(){ loading = null; });
    return loading;
  }
  function toggle(e){
    if(e){ e.preventDefault(); e.stopPropagation(); }
    load().then(function(D){ return D.toggle(); }).catch(function(err){ if(window.console) console.warn(err); });
  }
__PRESENT_SWITCH__
  function start(){
__DEBUG_BUTTON__
    presentSwitch(function(){ return load().then(function(D){ return D.enter(); }); });
    var link = document.getElementById('sn-debug');
    if(link) link.addEventListener('click', toggle);
    if(/^#debug(&|$)/.test(location.hash)) load().then(function(D){ return D.enter(); }).catch(function(){});
  }
  window.QCCD_HINTS = Object.assign(window.QCCD_HINTS || {}, { 'debug:enter': { t: 'Debug',
    d: 'debug this program here, beside it: step forward and back, watch ions and places, check rules and your own assertions, see where they fail' },
    __PRESENT_HINT__ });
  if(!window.QCCD_DEBUG){
    var stub = {};
    VERBS.forEach(function(v){ stub[v] = function(a){ return load().then(function(D){
      return v === 'about' || v === 'sources' || v === 'open' || v === 'link' ? null : D.enter();
    }).then(function(){ return window.QCCD_DEBUG[v](a); }); }; });
    window.QCCD_DEBUG = stub;
  }
  if(document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();
"""
LOADER_TITLE = 'debug this program here: step it forward and back, watch ions and places, check rules (failures are crossed out in red)'


def loader() -> str:
    """The loader with the declared verbs written in (an agent's verbs work before the panel opens)."""
    api = json.loads((panel.SRC / "debug_api.json").read_text(encoding="utf-8"))
    script = panel.with_present(panel.with_button(LOADER, LOADER_TITLE))
    return script.replace("__VERBS__", json.dumps(sorted(api["verbs"])))


def page(cfg: dict) -> str:
    css = (SRC / "debug.css").read_text(encoding="utf-8") + (panel.SRC / "panel.css").read_text(encoding="utf-8")
    js = (panel.SRC / "debug.js").read_text(encoding="utf-8")
    blob = json.dumps({**cfg, "host": "frame"}, separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/")
    body = (BODY + "\n<script>window.QCCD_DEBUG_CONFIG=" + blob + ";</script>\n<script>\n" + js
            + "\n</script>")
    out = document("Debug", css=css, body=body)
    # the sheet is the whole viewport: no footer under an app
    return out.replace("__FOOTER__", "")


def write(out: Path, put, app_pages: list[tuple[str, str]],
          index: list[dict] | None = None) -> int:
    """The section: the page (through the site's `put`), what a Studio page loads when its Debug
    button is pressed (inpage.js, inpage.css, config.json), the worker, the Python and the runtime,
    and the guarded programs' lists (`GUARDED`), each under the path that guards it."""
    d = out / "debug"
    (d / "pyodide").mkdir(parents=True, exist_ok=True)
    cat = catalogue(app_pages, index)
    public, guarded = split_guarded(cat)
    cfg = panel.config(public, PYTHON)
    cfg["guarded"] = sorted(guarded)
    for rel, rows in guarded.items():
        (out / rel).parent.mkdir(parents=True, exist_ok=True)
        (out / rel).write_text(json.dumps(rows, ensure_ascii=False, separators=(",", ":")), encoding="utf-8",
                               newline="\n")
    put("debug/index.html", page(cfg), 1, "debug", app=True)
    text = lambda name: (panel.SRC / name).read_text(encoding="utf-8")
    (d / "inpage.js").write_text(text("debug.js"), encoding="utf-8", newline="\n")
    (d / "inpage.css").write_text(text("panel.css") + text("inpage.css"), encoding="utf-8", newline="\n")
    (d / "config.json").write_text(json.dumps({k: v for k, v in cfg.items() if k != "root"}, ensure_ascii=False,
                                              separators=(",", ":")), encoding="utf-8", newline="\n")
    (d / "worker.js").write_text((SRC / "worker.js").read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
    (d / "qccd-py.zip").write_bytes(python_zip())
    for name, data in pyodide_files().items():
        (d / "pyodide" / name).write_bytes(data)
    return len(cat)


def with_loader(page: str) -> str:
    """A Studio page with the loader, as the site build writes it (once; before </body>)."""
    if 'id="qdbg-loader"' in page or STUDIO_MARK not in page:
        return page
    j = page.rindex("</body>")
    return page[:j] + f'<script id="qdbg-loader" src="__SITEROOT__{FRAME}debug.js"></script>\n' + page[j:]


def index_entries() -> list[dict]:
    return [{"t": "Debug", "d": "any program step by step: watch ions and places, check rules and your own "
                                 "assertions, see where they fail", "u": "debug/", "k": "part"}]
