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

    put(...)                    the page, from qccd/site/debug/{debug.css,debug.js}
    debug/worker.js             the Python worker (a module worker)
    debug/qccd-py.zip           the Python the worker runs: qccd's own packages
    debug/pyodide/*             the runtime, five files

`python -m qccd.site.debugpage -o DIR --pages SITE` builds the section alone, over the Studio
pages of an existing site build, for a quick look.  See docs/debug.md.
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

from ..viz.linked import DATA_OPEN

HERE = Path(__file__).parent
SRC = HERE / "debug"
ROOT = HERE.parents[1]

PYODIDE_VERSION = "314.0.7"
PYODIDE_URL = (f"https://github.com/pyodide/pyodide/releases/download/{PYODIDE_VERSION}/"
               f"pyodide-core-{PYODIDE_VERSION}.tar.bz2")
PYODIDE_SHA256 = "2abdcc2e35208af406e07724cffa85bc582ced97e9028383ecf5462541393f95"
#: what the worker loads; the rest of the release (a Node launcher, type files) stays out
PYODIDE_FILES = ("pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm", "python_stdlib.zip",
                 "pyodide-lock.json")
CACHE = ROOT / "out" / "debug-cache"

#: qccd's packages the worker imports: the debugger, the rule language and what it reads,
#: and the Studio's renderer (an uploaded device and programme are drawn as the site draws them)
PY_PACKAGES = ("debug", "ruleset", "verify", "arch", "ir", "cost", "viz", "evalset", "phys", "qec", "codes")
PY_MODULES = ("__init__.py", "api.py", "repo_paths.py")
#: the one device the renderer reads off disk (`qccd.arch.template.DEFAULT_TEMPLATE`)
PY_ARCH = ("ring144_24v",)


# ------------------------------------------------------------------ the runtime

def pyodide_files(cache: Path = CACHE) -> dict[str, bytes]:
    """The runtime's five files, from the pinned release (downloaded once into `cache`,
    and refused if its digest is not the one pinned here)."""
    cache.mkdir(parents=True, exist_ok=True)
    tar = cache / f"pyodide-core-{PYODIDE_VERSION}.tar.bz2"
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
    pkg = ROOT / "qccd"
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        def add(p: Path):
            rel = p.relative_to(ROOT).as_posix()
            info = zipfile.ZipInfo(rel, date_time=(2020, 1, 1, 0, 0, 0))   # same bytes every build
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, p.read_bytes())
        for m in PY_MODULES:
            if (pkg / m).exists():
                add(pkg / m)
        for name in PY_PACKAGES:
            for p in sorted((pkg / name).rglob("*")):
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
        if rel in seen or rel.startswith("debug/"):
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
#: visitor, so, like the search index (build.py), they name no page a visitor may not open: no Goal 3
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


def rulesets() -> list[dict]:
    """Every rule set the website ships, written out whole, for the Rules tab."""
    from ..ruleset import load, names
    out = []
    for n in names():
        rs = load(n)
        out.append({"name": n, "title": rs.title, "rules": rs.ids, "text": rs.text()})
    out.sort(key=lambda r: (r["name"] != "standard", r["name"]))
    return out


#: The cookbook: worked examples that teach the rule language one pattern at a time, offered in the
#: Rules tab's "Learn to write a rule" view.  Each is (group, title, what it shows, the text).  Every
#: one of them is parsed and run on a programme by tests/test_debug_rules_library.py.
COOKBOOK = (
    ("Start here: one quantity, everywhere, always",
     "Every site holds at most one ion",
     "`forall s:sites, t:instants.` reads \"for every site s and every instant t\". After the full stop "
     "comes what must be true for each of them. `occupancy(s, t)` is a word of the language (see Words). "
     "A rule ends with `;`.",
     'assert "one ion per site":\nforall s:sites, t:instants. occupancy(s, t) <= 1;'),
    ("Start here: one quantity, everywhere, always",
     "A named site is never over its capacity",
     "Put a name in double quotes to mean the site, ion or rail of that name: \"C0\" is the site C0. "
     "Pick a name off the picture or the Watch tab.",
     'assert "C0 within capacity":\nforall t:instants. occupancy("C0", t) <= capacity("C0");'),
    ("Start here: one quantity, everywhere, always",
     "A named ion never visits a named site",
     "`!=` is \"is not\". `position(i, t)` is where ion i stands at instant t.",
     'assert "q0 stays out of C3":\nforall t:instants. position("q0", t) != "C3";'),
    ("Start here: one quantity, everywhere, always",
     "No ion ever stops in a junction",
     "`in` asks whether something belongs to a set; `not (...)` turns true into false.",
     'assert "no ion rests in a junction":\nforall i:ions, t:instants. not (position(i, t) in junctions);'),
    ("Things that happen at the same time (broadcast)",
     "Ions that move together all move the same way",
     "Two variables over the same set compare every pair. `where` keeps only the pairs you mean: here, "
     "transport operations in the same step. `motion(a)` names the waveform a needs, so equal motions "
     "mean one broadcast waveform. This is R22 without its exceptions.",
     'assert "one waveform a step":\nforall a, b:transport where simultaneous(a, b).\n  motion(a) = motion(b);'),
    ("Things that happen at the same time (broadcast)",
     "...except a C2LR step, whose routes are the machine's",
     "Add conditions to `where` with `and`. `exchange(a)` is true inside a C2LR swap-or-stay step, whose "
     "crystals take the machine's own routes and may move in different directions by design.",
     'assert "one waveform a step, C2LR steps apart":\nforall a, b:transport where simultaneous(a, b) and not exchange(a).\n  motion(a) = motion(b);'),
    ("Things that happen at the same time (broadcast)",
     "On a C2LR lattice, each axis moves as one",
     "`when` makes a rule apply only to some machines: on any other it \"does not apply\". "
     "`axis(a)` is \"horizontal\" or \"vertical\". This is C11.",
     'assert "each axis one waveform"\n  when c2lr_device():\nforall a, b:transport where simultaneous(a, b) and exchange(a) and exchange(b) and axis(a) = axis(b).\n  motion(a) = motion(b);'),
    ("Things that happen at the same time (broadcast)",
     "No ion does two things at once",
     "`a != b` leaves out an operation paired with itself; `disjoint(A, B)` says two sets share nothing. This is R8.",
     'assert "one thing at a time":\nforall a, b:operations where a != b and simultaneous(a, b).\n  disjoint(ions(a), ions(b));'),
    ("Things that happen at the same time (broadcast)",
     "One gate at a time in a trap",
     "`gates` is every laser gate; `site(a)` is where it happens. This is R12.",
     'assert "one gate per trap":\nforall a, b:gates where a != b and simultaneous(a, b).\n  site(a) != site(b);'),
    ("Things that happen at the same time (broadcast)",
     "A laser step reaches one chain position",
     "`laser(a)` is true of pulses, readouts and resets; `pattern(a)` is the chain position the laser "
     "must reach. Equal patterns can share one step. This is R34.",
     'assert "one position a step":\nforall a, b:operations where a != b and laser(a) and laser(b) and simultaneous(a, b).\n  pattern(a) = pattern(b);'),
    ("Things that happen at the same time (broadcast)",
     "Every step that moves ions moves them between traps",
     "A variable can range over steps too: `steps` is every instruction of the programme. `mode(k)` says "
     "whether a transport step works inside traps or between them.",
     'assert "only inter-trap transport":\nforall k:steps where is_transport(k). mode(k) = "inter";'),
    ("Only where it applies: when, implies",
     "Only on a machine with broadcast control",
     "`when` comes before the colon: if it is false for the machine, the rule does not apply rather than fail.",
     'assert "broadcast machines move one way"\n  when control() != "direct":\nforall a, b:transport where simultaneous(a, b) and not exchange(a).\n  motion(a) = motion(b);'),
    ("Only where it applies: when, implies",
     "A storage zone holds at most two ions",
     "`A implies B` is false only when A is true and B false: the bound is checked on storage zones alone.",
     'assert "storage holds two":\nforall s:sites, t:instants. zone(s) = "storage" implies occupancy(s, t) <= 2;'),
    ("Only where it applies: when, implies",
     "Two-ion gates happen only where a laser can gate",
     "`can(s, \"gate\")` asks whether site s is equipped for a gate.",
     'assert "gates where lasers are":\nforall g:two_qubit_gates. can(site(g), "gate");'),
    ("Heat and cooling",
     "Every two-ion gate starts cool",
     "A variable can range over a set that depends on another: `i:ions(g)` is each ion of gate g. "
     "`heat(i, start(g))` is its energy when the gate begins. This is R7.",
     'assert "cool gates":\nforall g:two_qubit_gates, i:ions(g).\n  heat(i, start(g)) <= heat_budget();'),
    ("Heat and cooling",
     "Every two-ion gate starts under half a quantum",
     "Your own limit in place of the machine's budget. The replay knows an ion's heat where a gate "
     "starts, so ask it there. Numbers are written plainly; comparisons are `<`, `<=`, `=`, `!=`, `>=`, `>`.",
     'assert "colder gates":\nforall g:two_qubit_gates, i:ions(g).\n  heat(i, start(g)) <= 0.5;'),
    ("Counting and existence",
     "The programme uses at most 20 ions",
     "`count(S)` is how many things set S holds. A rule need not have a `forall` at all.",
     'assert "twenty ions at most":\ncount(ions) <= 20;'),
    ("Counting and existence",
     "The programme cools at least once",
     "`coolings` is every cooling operation.",
     'assert "it cools":\ncount(coolings) >= 1;'),
    ("Counting and existence",
     "q3 is measured at some point",
     "`exists x:S. P` is true when P holds for at least one x in S.",
     'assert "q3 is read out":\nexists m:measurements. "q3" in ions(m);'),
    ("Counting and existence",
     "No junction joins more than four rails",
     "Rules about the machine itself need no instant: `degree(j)` is how many rails meet at j.",
     'assert "X junctions at most":\nforall j:junctions. degree(j) <= 4;'),
    ("Order and the circuit",
     "Each qubit's operations keep the circuit's order",
     "`circuit_ops` is the input circuit's operations; `first(c)` and `last(c)` the operations of the "
     "programme that carry c out. This is R25.",
     'assert "circuit order":\nforall c1, c2:circuit_ops where next_on_qubit(c1, c2) and performed(c1) and performed(c2).\n  end(last(c1)) <= start(first(c2));'),
    ("Order and the circuit",
     "Every two-qubit gate of the circuit runs exactly once",
     "`needs_gate(c)` is true of the circuit's two-qubit gates; `gate_count(c)` counts how many gates of the programme carry c out.",
     'assert "each gate once":\nforall c:circuit_ops where needs_gate(c). gate_count(c) = 1;'),
    ("Your own rule, named",
     "A rule with an id, a title and a note",
     "Give a rule an id and a title, and say why in `about`: the id names it in the results and on the picture.",
     'assert MINE1 "No ion stops in a junction"\n  about "Ions cross junctions; they never park there.":\nforall i:ions, t:instants. not (position(i, t) in junctions);'),
)

#: THE TUTORIAL (the user, 2026-12-01): how to write a rule, load rules, and check whether each rule is
#: right -- on real Goal 3 programs, one architecture at a time, with a good and a bad example of each
#: thing taught.  A rule is tested twice: on the program as compiled (a right rule holds there) and on
#: a copy broken on purpose in the one way the rule is there to catch (a right rule fails there, at the
#: step that was broken).  The broken copies come from `qccd.debug.faults`.
#:
#: A lesson opens a Goal 3 program of its `family` (the `point` named, else the family's first on the
#: code), judged by `set`.  Each step says something (`say`, a little Markdown), may show a rule
#: (`rule`, tagged good or bad), may point at a control (`point`, a CSS selector), may offer to do the
#: step (`do`), and moves on by itself once what it asks for is true (`expect`):
#:
#:   do      open: "good" | "broken" (+ fault)   check: "all" | "mine"   write: rule text (Your rules)
#:           tab: rules | step | ...   rview: check | find | learn | words (+ q: a search)   go: "failure" | n
#:           open_rule: an id in the results
#:   expect  open: "good" | "broken"   checked: true   fails / holds / na: [ids] (at least these)
#:           at_failure: true   step: n   tab, rview, opened: an id   wrote: text in Your rules
#:
#: A lesson never quotes a count the program decides: `{n:ID}` and `{at:ID}` in `say` are filled in
#: from the last check (how many cases of ID fail, and its first failing step), so a lesson reads
#: right on whichever Goal 3 program the site carries.
#:
#: tests/test_debug.py opens every lesson's program (where the Goal 3 inputs are on disk), makes every
#: broken copy, writes every rule and checks that every `expect` is what the checker says.
def _a(rid: str, title: str, body: str, when: str = "") -> str:
    return f'assert {rid} "{title}"' + (f"\n  when {when}" if when else "") + ":\n" + body


_BCAST = _a("BCAST", "Ions moving together move the same way",
            "forall a, b:transport where simultaneous(a, b).\n  motion(a) = motion(b);")

LESSONS = (
    {"id": "T1", "title": "Find your way around", "family": "C2LR", "code": "surface3", "point": "c2lr5x4",
     "set": "c2lr-deck",
     "blurb": "Open a Goal 3 program, step through it, and check it against its rule set.",
     "steps": [
         {"say": "This lesson opens a real Goal 3 program: the distance-3 surface code, compiled for a **C2LR** "
                 "lattice (crystals on the legs of a grid, swapped across its junctions).",
          "do": {"open": "good"}, "button": "Open the program", "expect": {"open": "good"}},
         {"say": "On the left is the machine, drawn as the Studio draws it but **view only**: nothing can be edited "
                 "here. Beside it, the **Program** column lists every instruction, and the one at this step is "
                 "highlighted.", "point": "#dbgStage"},
         {"say": "The **step bar** moves through the program: the arrows step once (so do the arrow keys), or type "
                 "a step number. Go to step 5.", "point": ".q-tp", "do": {"go": 5}, "expect": {"step": 5}},
         {"say": "The **Rules** tab is what this page is for. It has chosen the rule set this program was judged by "
                 "on the leaderboard: `c2lr-deck`, C2LR's own rules plus the rules every machine keeps. Press "
                 "**Check all**.", "point": "#rCheck", "do": {"tab": "rules", "check": "all"},
          "expect": {"checked": True}},
         {"say": "Every rule has a verdict: **holds**, **fails**, or **does not apply** (a rule about another kind "
                 "of machine). Open **C11** to read it: what it means, then the formula the checker runs, its words "
                 "coloured.", "point": "#pRules .q-rl", "do": {"open_rule": "C11"}, "expect": {"opened": "C11"}},
         {"say": "Where a rule fails, its failures are crossed out in red on the picture at the step they happen, "
                 "the timeline under the picture turns red there, and **failure ▶** jumps to the next one. This "
                 "program keeps every rule; the next lessons break copies of programs on purpose. **This step** "
                 "tells you everything about the step you are on.", "point": "[data-tab=step]",
          "do": {"tab": "step"}, "expect": {"tab": "step"}},
     ]},
    {"id": "T2", "title": "Your first rule, and how to test a rule", "family": "C2LR", "code": "surface3",
     "point": "c2lr5x4", "set": "c2lr-deck",
     "blurb": "Write a rule, see it fail on a good program, and find out why the rule was wrong.",
     "steps": [
         {"say": "Open the C2LR program again (or keep it open).", "do": {"open": "good"}, "expect": {"open": "good"}},
         {"say": "A rule is one statement that must be true of the whole program. A natural first one: *a site "
                 "never holds more than one ion*. `forall s:sites, t:instants.` reads \"for every site s and every "
                 "instant t\"; after the full stop comes what must be true. Put it in **Your rules** and check it.",
          "rule": _a("ONE", "A site holds one crystal at most",
                     "forall s:sites, t:instants. occupancy(s, t) <= 1;"), "tag": "a rule to test",
          "do": {"write": "rule", "check": "mine"}, "expect": {"fails": ["ONE"]}},
         {"say": "It **fails**: {n:ONE} times, first at step {at:ONE}. Is the program wrong, or the rule? Press "
                 "**failure ▶** to see the first one.", "point": "#dNextFail", "do": {"go": "failure"},
          "expect": {"at_failure": True}},
         {"say": "A leg holds two crystals here, on purpose: in a swap-or-stay step a crystal enters its partner's "
                 "leg, and leaves again by the same kind of step (rule **C1**). The program is right and **the rule "
                 "is wrong**: it promises more than the machine does. That is the first test of any rule: on a good "
                 "program, it must hold.", "tag": "a bad rule"},
         {"say": "Fix it with the word `entered(s, t)`: true while a leg holds a crystal that entered it by a "
                 "swap-or-stay step. `or` joins the two cases.",
          "rule": _a("ONE", "A site holds one crystal, or two between an enter and its exit",
                     "forall s:sites, t:instants. occupancy(s, t) <= 1 or entered(s, t);"),
          "tag": "a good rule", "do": {"write": "rule", "check": "mine"}, "expect": {"holds": ["ONE"]}},
         {"say": "Mistakes in a rule's words are caught as you type: a word the language does not have is "
                 "underlined in red. Try writing `ocupancy` in the editor. **Words** lists every word there is, "
                 "with what it means.", "point": "#rAs", "do": {"rview": "words", "q": "occupancy"},
          "expect": {"rview": "words"}},
     ]},
    {"id": "T3", "title": "Broadcasting: one waveform for every ion that moves", "family": "Grid", "code": "surface3",
     "point": "grid5x4", "set": "grid-deck",
     "blurb": "Write the broadcasting rule, and watch it catch two transport steps run as one.",
     "steps": [
         {"say": "Most QCCD machines are driven by **broadcast** control: a few waveforms are wired to many "
                 "electrodes, so every ion that moves in a step must make the same motion. This lesson opens the "
                 "surface code compiled for the QCCD **Grid**.", "do": {"open": "good"}, "expect": {"open": "good"}},
         {"say": "Write the rule yourself: for every two transport operations `a` and `b` in the same step, their "
                 "motions are equal. Two variables over one set compare every pair; `where` keeps only the pairs "
                 "you mean.", "rule": _BCAST, "tag": "a rule to test", "do": {"write": "rule", "check": "mine"},
          "expect": {"holds": ["BCAST"]}},
         {"say": "It holds. But a rule that holds proves little until you have seen it **fail on a program that "
                 "breaks it**. Make a broken copy: this program with two transport steps run as one, the mistake a "
                 "compiler makes when it parallelizes too eagerly.", "do": {"open": "broken", "fault": "broadcast"},
          "button": "Make the broken copy", "expect": {"open": "broken"}},
         {"say": "The broken copy is open (its name says so at the top). Check your rule on it.",
          "do": {"check": "mine"}, "expect": {"fails": ["BCAST"]}, "tag": "a bad program"},
         {"say": "It fails once, at the step that was merged. Jump there with **failure ▶**: the red crosses mark "
                 "the ions whose motions differ, and **This step** says what each did.", "do": {"go": "failure"},
          "expect": {"at_failure": True}},
         {"say": "Your rule is the website's **R22**. Check the whole rule set: R22 fails too, at the same step. "
                 "The broken copy differs from the good program in this one way, so this is the rule that catches it.",
          "do": {"check": "all"}, "expect": {"fails": ["R22", "BCAST"]}},
         {"say": "R22 as the website writes it has two more conditions: `same_broadcast(a, b)` (a machine built in "
                 "layers has a broadcast per layer) and `not exchange(a)`, which the next lesson explains. Read it "
                 "in the **Library**.", "do": {"rview": "find", "q": "R22"}, "expect": {"rview": "find"}},
     ]},
    {"id": "T4", "title": "Broadcasting on C2LR: one waveform per axis, and laser positions", "family": "C2LR",
     "code": "surface3", "point": "c2lr5x4", "set": "c2lr-deck",
     "blurb": "Why R22 leaves swap-or-stay steps out, the rule that judges them instead, and a broken copy for R34.",
     "steps": [
         {"say": "Open the C2LR program.", "do": {"open": "good"}, "expect": {"open": "good"}},
         {"say": "Read **R22** in the Library. It judges every pair of moving ions `where ... and not exchange(a)`: "
                 "it leaves out the **swap-or-stay** steps, in which crystals cross their junctions into partner legs and "
                 "may move in different directions by design, all played by one shared junction waveform. A rule "
                 "with no such exception would be wrong for C2LR: it would refuse what the machine is built to do.",
          "do": {"rview": "find", "q": "R22"}, "expect": {"rview": "find"}},
         {"say": "Left out by R22 does not mean unjudged. On C2LR the horizontal legs share one set of waveforms and "
                 "the vertical legs another, so within each **axis** the motion is one. That is **C11**; write it "
                 "with the word `axis(a)`, and check it.",
          "rule": _a("AXIS", "Each axis moves as one",
                     "forall a, b:transport where simultaneous(a, b) and exchange(a) and exchange(b)\n"
                     "    and axis(a) = axis(b).\n  motion(a) = motion(b);"),
          "tag": "a good rule", "do": {"write": "rule", "check": "mine"}, "expect": {"holds": ["AXIS"]}},
         {"say": "R22 and C11 together judge every transport step of a C2LR program: the plain ones and the "
                 "exchanges. Lasers broadcast too: a laser step reaches one **position in a chain** at a time "
                 "(**R34**). Make a broken copy where two pulse steps at different chain positions run as one.",
          "do": {"open": "broken", "fault": "positions"}, "button": "Make the broken copy",
          "expect": {"open": "broken"}},
         {"say": "Check the deck on it: **R34** fails, at step {at:R34}, the merged step.", "do": {"check": "all"},
          "expect": {"fails": ["R34"]}, "tag": "a bad program"},
         {"say": "Press **failure ▶** and look at the crystals pulsed together: two positions of their chains in "
                 "one laser step.", "do": {"go": "failure"}, "expect": {"at_failure": True}},
     ]},
    {"id": "T5", "title": "WISE: odd-even swaps", "family": "WISE", "code": "surface3", "point": "wise_h3_3x3",
     "set": "wise",
     "blurb": "The parity rule W2: a rule that says too much, the right one, and the broken copy it catches.",
     "steps": [
         {"say": "WISE sorts its ions by **odd-even transposition**: along a row, neighbouring gate zones swap their "
                 "ions. All odd zones share one set of DACs and all even zones another, so a sorting step uses **one "
                 "parity across the chip**: every (0,1), (2,3), ... pair, or every (1,2), (3,4), ... pair, never a "
                 "mix. That is rule **W2**.", "do": {"open": "good"}, "expect": {"open": "good"}},
         {"say": "Find it in the **Library**: search *odd even*.", "point": "#rQ",
          "do": {"rview": "find", "q": "odd even"}, "expect": {"rview": "find"}},
         {"say": "W2 is written with the word `one_parity(k)`: whether step `k` plays one kind of pair at one "
                 "parity. Here is how it is usually first written:",
          "rule": _a("PAR", "Every step is one parity", "forall k:steps. one_parity(k);"), "tag": "a rule to test",
          "do": {"write": "rule", "check": "mine"}, "expect": {"fails": ["PAR"]}},
         {"say": "It fails {n:PAR} times, first at step {at:PAR}. Go there: that step moves no ion (a gate, a "
                 "cooling or a readout), and a step that moves no ion has no parity. The rule must say where it "
                 "applies.", "do": {"go": "failure"},
          "expect": {"at_failure": True}, "tag": "a bad rule"},
         {"say": "Add `where is_transport(k)`: only the steps that move ions.",
          "rule": _a("PAR", "A step that moves ions is one parity",
                     "forall k:steps where is_transport(k). one_parity(k);"),
          "tag": "a good rule", "do": {"write": "rule", "check": "mine"}, "expect": {"holds": ["PAR"]}},
         {"say": "Now test it the other way: a broken copy where a step of even pairs and a step of odd pairs "
                 "run as one.", "do": {"open": "broken", "fault": "parity"}, "button": "Make the broken copy",
          "expect": {"open": "broken"}},
         {"say": "Check your rule and the whole WISE set together.", "do": {"check": "all"},
          "expect": {"fails": ["W2", "PAR"]}, "tag": "a bad program"},
         {"say": "Both fail, at step {at:W2}, the merged step. Jump there: some of its pairs start at an even zone "
                 "and some at an odd one.", "do": {"go": "failure"}, "expect": {"at_failure": True}},
         {"say": "No step lets two ions trade zones: they would pass each other. A pair trades by a merge half, a "
                 "**swap instruction** (a physical swap, 200 µs and 2 quanta on each ion) and a split half, each a "
                 "line of the program. **R44**, in every rule set, refuses any step that carries one ion past another. "
                 "Read R44 in the Library.",
          "do": {"rview": "find", "q": "R44"}, "expect": {"rview": "find"}},
     ]},
    {"id": "T6", "title": "WISE: one gate, one angle, a layer", "family": "WISE", "code": "surface3",
     "point": "wise_h3_3x3", "set": "wise",
     "blurb": "A rule that holds on a broken program is not testing what you think.",
     "steps": [
         {"say": "Lasers are broadcast too: on WISE a gate layer plays **one gate at one angle** across the chip "
                 "(**W10**), the word `one_kind(k)`. Open the WISE program.", "do": {"open": "good"},
          "expect": {"open": "good"}},
         {"say": "Suppose you copy the `where` from the last lesson without thinking:",
          "rule": _a("ANGLE", "One gate, one angle, a step",
                     "forall k:steps where is_transport(k). one_kind(k);"),
          "tag": "a rule to test", "do": {"write": "rule", "check": "mine"}, "expect": {"holds": ["ANGLE"]}},
         {"say": "It holds. Now break the program: one pulse of a rotation layer at another angle (the next "
                 "layer's), as if part of two layers had been run as one.",
          "do": {"open": "broken", "fault": "angles"}, "button": "Make the broken copy", "expect": {"open": "broken"}},
         {"say": "Check your rule on the broken copy.", "do": {"check": "mine"}, "expect": {"holds": ["ANGLE"]}},
         {"say": "It **still holds**, on a program that breaks it. A rule that cannot fail on the broken copy is not "
                 "testing what you think: this one looks only at transport steps, and the fault is in a gate step.",
          "tag": "a bad rule"},
         {"say": "Judge every step:",
          "rule": _a("ANGLE", "One gate, one angle, a step", "forall k:steps. one_kind(k);"),
          "tag": "a good rule", "do": {"write": "rule", "check": "all"}, "expect": {"fails": ["ANGLE", "W10"]}},
         {"say": "Now your rule and **W10** both fail, at step {at:W10}, the layer that was broken. Jump there.",
          "do": {"go": "failure"},
          "expect": {"at_failure": True}},
     ]},
    {"id": "T7", "title": "Cyclone: the in-chain swap", "family": "Cyclone", "code": "surface3",
     "point": "cyclone8_n3", "set": "cyclone-deck",
     "blurb": "Ion swapping, the subtlest rule: a rule that never judges anything, and one that does.",
     "steps": [
         {"say": "A **Cyclone** machine is one ring of traps: the data ions stay and the ancillas rotate round the "
                 "ring in lockstep (**Y2**, **Y3**). An ion can leave a chain only from its end, so an ancilla that "
                 "stands *inside* its trap's chain is first brought to the end it leaves by, one neighbour at a "
                 "time: the **in-chain swap**, a physical swap of two ions (200 µs and 2 quanta in Goal 3's table). "
                 "The program says each one: a `swap` instruction, with the two chain positions it exchanges.",
          "do": {"open": "good"}, "expect": {"open": "good"}},
         {"say": "An old rule of the website seems to say just this: **R14**, *a split takes the ion at the end of "
                 "its chain, or pays to reorder*. Write it and check it.",
          "rule": _a("ENDS", "A split takes the ion at the end of its chain, or pays to reorder",
                     "forall m:splits. at_chain_end(m) or swap_paid(m);"),
          "tag": "a rule to test", "do": {"write": "rule", "check": "mine"}, "expect": {"holds": ["ENDS"]}},
         {"say": "It holds. Now break the program: leave out one of its swaps, so an ancilla leaves from the middle "
                 "of its chain.", "do": {"open": "broken", "fault": "unpaid"},
          "button": "Make the broken copy", "expect": {"open": "broken"}},
         {"say": "Check the rule on the broken copy.", "do": {"check": "mine"}, "expect": {"holds": ["ENDS"]}},
         {"say": "It **still holds**. It ranges over `splits`, and on Cyclone a rotation is never a split: the set is "
                 "empty, and a rule about every member of an empty set holds without looking at anything. Confirm "
                 "it:", "rule": _a("NOSPLIT", "Cyclone has no splits", "count(splits) = 0;"), "tag": "a bad rule",
          "do": {"write": "rule", "check": "mine"}, "expect": {"holds": ["NOSPLIT"]}},
         {"say": "The word that sees the chain is `from_inside(o)`: whether a transport operation carries its ion out "
                 "of its chain past an ion that stays.",
          "rule": _a("INSIDE", "An ancilla leaves from the end of its chain",
                     "forall o:transport. not from_inside(o);"),
          "tag": "a good rule", "do": {"write": "rule", "check": "mine"}, "expect": {"fails": ["INSIDE"]}},
         {"say": "{n:INSIDE} ancilla moves leave from inside their chains, at step {at:INSIDE}: the rotation whose "
                 "swap was left out. Jump there.",
          "do": {"go": "failure"}, "expect": {"at_failure": True}, "tag": "a bad program"},
         {"say": "Every rule set carries your rule as **R42**, a core rule of every machine since 2026-12-03 (before "
                 "that, only Cyclone's set had it, as Y7, and only for rotations). Check the whole set on the broken "
                 "copy: R42 fails beside your rule. A rule set can have gaps; your own rules find them.",
          "do": {"check": "all"}, "expect": {"fails": ["INSIDE", "R42"]}},
         {"say": "Last, the good program: your rule holds there, because the compiler wrote every swap an ancilla "
                 "needs before it leaves.", "do": {"open": "good", "check": "mine"},
          "button": "Open the good program and check", "expect": {"open": "good", "holds": ["INSIDE"]}},
     ]},
    {"id": "T8", "title": "Conveyor and Helios: loops that turn as one", "family": "Conveyor", "code": "surface3",
     "point": "conveyor10_2L", "set": "conveyor-deck",
     "blurb": "Loop rules, and why one rule is never the whole check.",
     "steps": [
         {"say": "A **conveyor** is a loop of slots driven as one waveform: when a step carries an ion along a loop, "
                 "every ion on that loop is carried the same way (**R39**). Along any loop, ions moving in one step "
                 "move in one direction (**R11**).", "do": {"open": "good"}, "expect": {"open": "good"}},
         {"say": "Write R11 with the words for hops: `loop(a)` is the loop a hop runs along (or `none`), `shift(a)` "
                 "how many slots it moves, with a sign for the direction.",
          "rule": _a("LOOP", "Along a loop, one direction a step",
                     "forall a, b:hops where simultaneous(a, b) and loop(a) = loop(b) and loop(a) != none.\n"
                     "  shift(a) = shift(b);"),
          "tag": "a good rule", "do": {"write": "rule", "check": "mine"}, "expect": {"holds": ["LOOP"]}},
         {"say": "Break the program: two transport steps run as one.", "do": {"open": "broken", "fault": "broadcast"},
          "button": "Make the broken copy", "expect": {"open": "broken"}},
         {"say": "Check the whole set and your rule.", "do": {"check": "all"}, "expect": {"fails": ["R22"]},
          "tag": "a bad program"},
         {"say": "**R22** catches it, at step {at:R22}. Your loop rule judges only hops along a loop, and the merged "
                 "steps carried ions between the loop and its docks: every rule covers its own part of the machine, "
                 "so check the whole set, never one rule alone.", "do": {"go": "failure"},
          "expect": {"at_failure": True}},
         {"say": "One of this set's rules came from a reader of this page. **R43** (Ke Sun, 2026-12-03): a dock's "
                 "lasers are fixed, and the ions line up with them only when the dock is full, so a gate plays only "
                 "in a *full* dock. The compiler sizes each dock for what it holds when a gate runs, a data trap's "
                 "data and the one ancilla visiting it, and fills a short dock with spare ions that take part in no "
                 "gate. Open the good program and check the set: R43 holds.",
          "do": {"open": "good", "check": "all"}, "button": "Open the good program and check",
          "expect": {"open": "good", "holds": ["R43"]}},
         {"say": "**Helios** has a storage ring that rotates the same way under broadcast control (**HL4**). Its "
                 "Goal 3 programs are long, thousands of steps: open one from **Programs** (Goal 3, Helios) and check "
                 "`helios-deck`; the first check there takes a minute or two.",
          "do": {"rview": "find", "q": "HL4"}, "expect": {"rview": "find"}},
     ]},
    {"id": "T9", "title": "Load a rule file, and check many rules at once", "family": "WISE", "code": "surface3",
     "point": "wise_h3_3x3", "set": "wise",
     "blurb": "Keep your rules in a file, load them, give each a `when`, and read every verdict.",
     "steps": [
         {"say": "Rules can live in a file (`.rules`, plain text): every rule an `assert`, one after another. Open the "
                 "WISE program.", "do": {"open": "good"}, "expect": {"open": "good"}},
         {"say": "**Load…** in Your rules reads a file from your computer. Or let this lesson put in every rule the "
                 "tutorial wrote. A rule about one kind of machine carries `when`: on any other machine it *does "
                 "not apply* instead of failing for the wrong reason.",
          "rule": "\n\n".join([
              _a("ONE", "A site holds one crystal, or two between an enter and its exit",
                 "forall s:sites, t:instants. occupancy(s, t) <= 1 or entered(s, t);", "c2lr_device()"),
              _a("AXIS", "Each axis moves as one",
                 "forall a, b:transport where simultaneous(a, b) and exchange(a) and exchange(b)\n"
                 "    and axis(a) = axis(b).\n  motion(a) = motion(b);", "c2lr_device()"),
              _a("PAR", "A step that moves ions is one parity",
                 "forall k:steps where is_transport(k). one_parity(k);", "wise_device()"),
              _a("ANGLE", "One gate, one angle, a step", "forall k:steps. one_kind(k);", "wise_device()"),
              _a("INSIDE", "An ancilla leaves from the end of its chain",
                 "forall o:transport. not from_inside(o);", "cyclone_device()"),
              _a("LOOP", "Along a loop, one direction a step",
                 "forall a, b:hops where simultaneous(a, b) and loop(a) = loop(b) and loop(a) != none.\n"
                 "  shift(a) = shift(b);")]),
          "tag": "a rule file", "do": {"write": "rule"}, "button": "Put them in Your rules",
          "expect": {"wrote": "INSIDE"}},
         {"say": "Press **Check all**: the program's own rule set and every rule of yours, each with its own verdict. "
                 "Here PAR, ANGLE and LOOP hold, and the C2LR and Cyclone rules do not apply.",
          "do": {"check": "all"}, "expect": {"holds": ["PAR", "ANGLE", "LOOP"], "na": ["ONE", "AXIS", "INSIDE"]}},
         {"say": "The chips above the results show only the rules that fail, hold or do not apply; the box beside "
                 "them filters by words. **Save** keeps your rules as a file, and a link from **Report** reopens "
                 "this page with them.", "point": "#rSave"},
     ]},
)


#: what a reader might type for what the rules call something else (the search reads these too)
SYNONYMS = {
    "direction": ["motion", "way", "waveform", "broadcast"],
    "parallel": ["simultaneous", "broadcast", "together", "same time"],
    "broadcast": ["waveform", "simultaneous"],
    "collision": ["occupancy", "capacity", "pass"], "crash": ["occupancy", "capacity"],
    "temperature": ["heat", "cool", "quanta"], "hot": ["heat"], "cold": ["cool", "heat"],
    "laser": ["pulse", "gate", "position", "chain"], "swap": ["exchange", "swap-or-stay", "switched"],
    "order": ["circuit", "next_on_qubit"], "trap": ["site", "zone"], "zone": ["site", "trap"],
    "ring": ["loop", "cyclone"], "loop": ["ring", "conveyor"], "junction": ["crossing"],
    "speed": ["time", "duration"], "time": ["duration", "instant", "clock"],
}


#: what people call a rule when they look for it, beyond its own words (the search reads these first)
ALIASES = {
    "R22": "broadcast broadcasting same direction parallel ions move together one waveform same way",
    "C11": "broadcast broadcasting same direction parallel axis horizontal vertical",
    "R11": "loop ring rotate one way",
    "R4d": "broadcast channel dac switch",
    "R8": "parallel at once two things",
    "R12": "parallel two gates one trap",
    "R34": "broadcast laser chain position same position parallel pulses",
    "W2": "odd even odd-even parity transposition sort broadcast",
    "W10": "broadcast one angle gate layer",
    "Y3": "broadcast lockstep same direction ring",
    "R39": "broadcast conveyor loop same direction",
    "R40": "conveyor ring loop corner bend turn trapping zone site",
    "R41": "conveyor gate dock ring loop laser where gates run",
    "R5": "pass overtake cross collision",
    "R2": "junction collision two ions",
    "R1": "capacity collision too many ions",
    "R7": "cool cooling temperature hot",
    "R25": "order reorder sequence",
}


def library() -> dict:
    """Every rule the website knows, for the Rules tab: grouped as the Rules page groups them
    (qccd/workspace/web/rules.js), each with its words, its formula as written, and the rule sets
    that use it."""
    from ..ruleset import catalogue as _catalogue, load, names
    js = (ROOT / "qccd" / "workspace" / "web" / "rules.js").read_text(encoding="utf-8")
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
    for r in _catalogue().rules:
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
    from ..ruleset.vocabulary import TERMS
    order = {"hardware": 0, "time": 1, "execution": 2, "circuit": 3, "model": 4}
    out = [{"w": t.name, "sig": t.signature, "ret": t.returns, "m": t.meaning, "g": t.group, "set": bool(t.domain)}
           for t in TERMS.values() if t.group in order]
    out.sort(key=lambda x: (order[x["g"]], x["w"]))
    return out


def faults() -> dict:
    """What each broken copy the tutorial can make is, for the page to say."""
    from ..debug.faults import FAULTS
    return {f.id: {"rule": f.rule, "title": f.title, "families": list(f.families)} for f in FAULTS.values()}


def config(cat: list[dict], root: str = "../") -> dict:
    from ..debug.guide import guide
    api = json.loads((SRC / "debug_api.json").read_text(encoding="utf-8"))
    from ..ruleset.syntax import KEYWORDS
    return {"root": root, "catalogue": cat, "rulesets": rulesets(),
            "examples": [{"g": g, "t": t, "d": d, "text": x} for g, t, d, x in COOKBOOK],
            "lessons": list(LESSONS), "faults": faults(),
            "library": library(), "words": words(), "keywords": sorted(KEYWORDS), "synonyms": SYNONYMS,
            "guide": guide(),
            "python": {"version": PYODIDE_VERSION, "worker": "worker.js"},
            "verbs": sorted(api["verbs"])}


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


#: What every Studio page of the site carries (the site build appends it, as it does the hash
#: router): a Debug button beside the Studio's transport, and the bar's Debug link, both of which
#: open the debugger HERE, beside the program the reader is looking at -- no other page, no reload,
#: the reader's own unsaved design included.  The debugger itself (debug/inpage.js, inpage.css,
#: config.json) loads the first time it is opened.  An agent's `debug` verbs work on the page
#: before then: each opens the panel and runs.  Nothing happens inside a frame (the Debug page's
#: own, an embedded example) or on an embed.
LOADER = r"""<script id="qdbg-loader">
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
    var bar = document.querySelector('#stagebar .ctrl');
    if(bar && !document.getElementById('qdbgBtn')){
      var b = document.createElement('button');
      b.id = 'qdbgBtn'; b.type = 'button'; b.className = 'tgl'; b.setAttribute('aria-pressed', 'false');
      b.setAttribute('data-hint', 'debug:enter'); b.textContent = 'Debug';
      b.title = 'debug this program here: step it forward and back, watch ions and places, check rules (failures are crossed out in red)';
      b.addEventListener('click', toggle);
      var after = document.getElementById('tLabels');
      if(after && after.parentNode === bar) bar.insertBefore(b, after.nextSibling); else bar.appendChild(b);
    }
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
</script>"""


def loader() -> str:
    """The loader with the declared verbs written in (an agent's verbs work before the panel opens)."""
    api = json.loads((SRC / "debug_api.json").read_text(encoding="utf-8"))
    return _with_present(LOADER).replace("__VERBS__", json.dumps(sorted(api["verbs"])))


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


def _with_present(script: str) -> str:
    return script.replace("__PRESENT_SWITCH__", PRESENT_SWITCH).replace("__PRESENT_HINT__", PRESENT_HINT)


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
    var bar = document.querySelector('#stagebar .ctrl');
    if(bar && !document.getElementById('qdbgBtn')){
      var b = document.createElement('button');
      b.id = 'qdbgBtn'; b.type = 'button'; b.className = 'tgl'; b.setAttribute('aria-pressed', 'false');
      b.setAttribute('data-hint', 'debug:enter'); b.textContent = 'Debug';
      b.title = 'debug this program here: step it forward and back, see each rule at work at every step, ask your agent to review it';
      b.addEventListener('click', toggle);
      var after = document.getElementById('tLabels');
      if(after && after.parentNode === bar) bar.insertBefore(b, after.nextSibling); else bar.appendChild(b);
    }
    presentSwitch(function(){ return window.QCCD_DEBUG_INPAGE.enter(); });
    if(/^#debug(&|$)/.test(location.hash)) window.QCCD_DEBUG_INPAGE.enter().catch(function(){});
  }
  window.QCCD_HINTS = Object.assign(window.QCCD_HINTS || {}, { 'debug:enter': { t: 'Debug',
    d: 'debug this program here, beside it: step forward and back, see each rule at work at every step, check your own assertions, have your agent review it' },
    __PRESENT_HINT__ });
  if(document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();
</script>"""


def workspace_inject(endpoint: str = "/api/debug/web") -> str:
    """The debugger in a page of the person's workspace (its Studio, a run's page): the panel's code
    on the page itself (the workspace's pages load nothing from elsewhere), and its rule language
    the workspace's own Python, behind `endpoint` -- the same module the site's pages run in the
    browser, so the answers are the same, with nothing to download."""
    cfg = config([], root="/")
    cfg.update(host="inpage", python={"backend": "service", "endpoint": endpoint})
    css = ((SRC / "panel.css").read_text(encoding="utf-8") + (SRC / "inpage.css").read_text(encoding="utf-8")
           + "\n:root{--qdbg-top:0px}\n")
    blob = json.dumps(cfg, separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/")
    js = (SRC / "debug.js").read_text(encoding="utf-8").replace("</script", "<\\/script")
    return ("<style id=\"qdbg-css\">\n" + css + "</style>\n<script>window.QCCD_DEBUG_CONFIG=" + blob + ";</script>\n"
            "<script>\n" + js + "\n</script>\n" + _with_present(WORKSPACE_BUTTON) + "\n")


def page(PAGE: str, STYLE: str, cfg: dict) -> str:
    css = (SRC / "debug.css").read_text(encoding="utf-8") + (SRC / "panel.css").read_text(encoding="utf-8")
    js = (SRC / "debug.js").read_text(encoding="utf-8")
    blob = json.dumps({**cfg, "host": "frame"}, separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/")
    body = (BODY + "\n<script>window.QCCD_DEBUG_CONFIG=" + blob + ";</script>\n<script>\n" + js
            + "\n</script>")
    out = PAGE.format(title="Debug - QCCD studio", style=STYLE, extra_css=css, body=body)
    # the sheet is the whole viewport: no footer under an app
    return out.replace("__FOOTER__", "")


def write(out: Path, put, PAGE: str, STYLE: str, app_pages: list[tuple[str, str]],
          index: list[dict] | None = None) -> int:
    """The section: the page (through the site's `put`), what a Studio page loads when its Debug
    button is pressed (inpage.js, inpage.css, config.json), the worker, the Python and the runtime,
    and the guarded programs' lists (`GUARDED`), each under the path that guards it."""
    d = out / "debug"
    (d / "pyodide").mkdir(parents=True, exist_ok=True)
    cat = catalogue(app_pages, index)
    public, guarded = split_guarded(cat)
    cfg = config(public)
    cfg["guarded"] = sorted(guarded)
    for rel, rows in guarded.items():
        (out / rel).parent.mkdir(parents=True, exist_ok=True)
        (out / rel).write_text(json.dumps(rows, ensure_ascii=False, separators=(",", ":")), encoding="utf-8",
                               newline="\n")
    put("debug/index.html", page(PAGE, STYLE, cfg), 1, "debug", app=True)
    text = lambda name: (SRC / name).read_text(encoding="utf-8")
    (d / "inpage.js").write_text(text("debug.js"), encoding="utf-8", newline="\n")
    (d / "inpage.css").write_text(text("panel.css") + text("inpage.css"), encoding="utf-8", newline="\n")
    (d / "config.json").write_text(json.dumps({k: v for k, v in cfg.items() if k != "root"}, ensure_ascii=False,
                                              separators=(",", ":")), encoding="utf-8", newline="\n")
    (d / "worker.js").write_text(text("worker.js"), encoding="utf-8", newline="\n")
    (d / "qccd-py.zip").write_bytes(python_zip())
    for name, data in pyodide_files().items():
        (d / "pyodide" / name).write_bytes(data)
    return len(cat)


def with_loader(page: str) -> str:
    """A Studio page with the loader, as the site build writes it (once; before </body>)."""
    if 'id="qdbg-loader"' in page or STUDIO_MARK not in page:
        return page
    j = page.rindex("</body>")
    return page[:j] + loader() + page[j:]


def index_entries() -> list[dict]:
    return [{"t": "Debug", "d": "any program step by step: watch ions and places, check rules and your own "
                                 "assertions, see where they fail", "u": "debug/", "k": "part"}]


def main(argv=None) -> int:
    """Build the section alone over an existing site build (`--pages`), for a quick look."""
    import argparse
    from . import build as B
    ap = argparse.ArgumentParser(description=main.__doc__)
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--pages", help="a built site whose Studio pages the Open list offers (copied in)")
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    app_pages: list[tuple[str, str]] = []
    idx_json, index = "[]", None
    if a.pages:
        src = Path(a.pages)
        home = src / "index.html"
        m = re.search(r"INDEX = (\[.*?\]);\n", home.read_text(encoding="utf-8")) if home.exists() else None
        if m:                                      # the site's own search index, so the bar searches it
            idx_json, index = m.group(1), json.loads(m.group(1))
        for p in sorted(src.rglob("*.html")):
            rel = p.relative_to(src).as_posix()
            if rel.startswith("debug/"):
                continue
            text = p.read_text(encoding="utf-8", errors="replace")
            if STUDIO_MARK in text:
                dst = out / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_text(with_loader(text), encoding="utf-8", newline="")
                app_pages.append((rel, page_title(text)))

    def put(rel, pg, depth, active, app=False, extra=""):
        p = out / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        pg = B.with_nav(pg, depth, active, idx_json, app=app, extra=extra)
        p.write_text(pg.replace("__FOOTER__", "").replace("__SITEROOT__", "../" * depth), encoding="utf-8", newline="")
    n = write(out, put, B.PAGE, B.STYLE, app_pages, index)
    print(f"wrote {out / 'debug'} ({n} programs offered)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
