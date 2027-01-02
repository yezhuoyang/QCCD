"""The design tool's page: one HTML file, plus leaf data loaded when needed.  GADGETS.md §10.

The page carries the library, the GIR and the checks inline; each leaf master's device and
programs sit beside it in `leaf/<master>.js`, loaded with a plain `<script>` tag so the page
works from `file://` as well as over HTTP.  Nothing is fetched from a network.  The palette
is the studio's (`qccd.viz.theme`), so the two tools read as one.

`render_page` writes a page that holds the viewer itself.  A website has many, so it serves the
viewer once (`files`) and its pages hold their data alone (`link`), as its design pages do
(`qccd/viz/linked.py`).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from ..viz.theme import GEOMETRY, PALETTE, css_vars

__all__ = ["files", "link", "render_page"]

WEB = Path(__file__).parent / "web"
#: The viewer's scripts, in the order a page runs them.  THE FIRST IS THE SAME FILE THE STUDIO INLINES
#: (`qccd/viz/render.py::ENGINE_JS`).  Where an ion is drawn while the machine is moving it, and what it
#: does when another ion is in the way, is one rule for both canvases; this page had its own, and it drew
#: 41% of its sampled instants with two ions through each other.  `core.js` needs it loaded first.
SCRIPTS = (Path(__file__).resolve().parents[1] / "viz" / "js" / "transit.js",
           *(WEB / f"{name}.js" for name in ("core", "langs", "fold", "editor", "app")))
#: what a page's data stands in
DATA_OPEN = '<script id="gdata" type="application/json">'

#: The controls of the program columns and the folding panels, for agents (app.js, "the columns";
#: docs/agent-interface.md).
COLUMN_HINTS = {
    "cols:toggle": {"t": "Show or hide a program's column",
                    "d": "Each program of the run has a full-height column of its own beside the animation: "
                         "the logical program (.prog), its Pauli-product measurements (.qppm), its QEC "
                         "operations (.qec), the gadget program the machine runs, the TSIR module and the "
                         "hardware program. This button shows or hides one; the line running now is lit in each."},
    "cols:close": {"t": "Hide this column", "d": "Hides this program's column; its button above the columns brings it back."},
    "cols:wrap": {"t": "Wrap long lines",
                  "d": "Long lines wrap inside their column (on), or run on and scroll sideways (off)."},
    "cols:width": {"t": "Columns' width",
                   "d": "Drag sideways to make the program columns wider or narrower, each in proportion; "
                        "a double click puts them back as they were."},
    "cols:edge": {"t": "Boundary between two columns",
                  "d": "Drag sideways: the column on the left and the one on the right share their room differently "
                       "(widen a column whose lines are long). A double click shares it evenly."},
    "cols:rail": {"t": "Show the programs", "d": "Brings back the program columns."},
    "cols:hide": {"t": "Hide the programs", "d": "Folds every program column away, leaving the animation more room."},
    "panel:left": {"t": "Fold the left panel",
                   "d": "Folds the hierarchy, the checks and the traffic into a narrow bar, or opens them again."},
    "panel:right": {"t": "Fold the right panel",
                    "d": "Folds the verification and the inspector into a narrow bar, or opens them again."},
    "panel:width": {"t": "Side panel's edge",
                    "d": "Drag sideways to make this side panel wider or narrower; a double click puts it back."},
    "panel:height": {"t": "Boundary between two sections",
                     "d": "Drag up or down to give this section of the panel more or less of its height; "
                          "a double click puts it back."},
    "panel:timeline": {"t": "Timeline's edge", "d": "Drag up or down to make the timeline taller or shorter."},
    # THE PRESENT MODE (app.js): the machine alone on the whole screen, with the design pages' keys
    "present": {"t": "Present",
                "d": "The machine alone on the whole screen, for a talk (alt+Enter). W A S D or the arrows move the "
                     "view, a drag turns it, the wheel zooms, P brings the program back, ? lists every key, Esc leaves "
                     "and puts the view back."},
    "present:bar": {"t": "The Present mode's bar",
                    "d": "The transport and the mode's switches; it comes with the pointer and goes after it."},
    "present:play": {"t": "Play / pause", "d": "Plays the run, or pauses it (space)."},
    "present:prev": {"t": "Previous event", "d": "Back to the previous event on this level (the , key or PgUp)."},
    "present:next": {"t": "Next event", "d": "On to the next event on this level (the . key or PgDn)."},
    "present:seek": {"t": "Where the run is", "d": "Drag to any moment of the run."},
    "present:at": {"t": "The clock", "d": "The machine's time now, of the whole run."},
    "present:speed": {"t": "Speed", "d": "Simulated time per real second (the [ and ] keys)."},
    "present:program": {"t": "Program",
                        "d": "What of the program shows: nothing, what is running now, or the program columns "
                             "beside the machine (the P key)."},
    "present:up": {"t": "Up one level", "d": "Out of this gadget to the level that holds it (the U key)."},
    "present:keys": {"t": "Keys", "d": "Every key and mouse gesture of the Present mode (the ? key)."},
    "present:full": {"t": "Full screen", "d": "The whole screen, or back into the window (the F key)."},
    "present:exit": {"t": "Exit", "d": "Leaves the Present mode and puts the view back (Esc)."},
    # the columns of a program lowered from another language
    "fullstack-line": {"t": "A line of one layer of the full stack",
                       "d": "Jump the animation to the first instruction that carries this .prog, .qppm or .qec line."},
}


def _blob(obj) -> str:
    """JSON safe inside `<script type="application/json">`."""
    return (json.dumps(obj, separators=(",", ":"))
            .replace("</", "<\\/").replace("<!--", "<\\!--"))


def _source(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _styles() -> str:
    return _source(WEB / "page.css").replace("__CSSVARS__", css_vars())


def _hints() -> str:
    return f"window.QCCD_HINTS = Object.assign(window.QCCD_HINTS || {{}}, {json.dumps(COLUMN_HINTS)});"


def _page(title: str, styles: str, body: str) -> str:
    return ('<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
            '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
            f"<title>{title}</title>\n{styles}\n</head>\n<body>\n{body}</body>\n</html>\n")


def files() -> dict[str, str]:
    """The viewer as a website serves it: {file name: text}."""
    start = ("// The viewer of every gadget page of this website, written by qccd/gadget/page.py.\n"
             f"document.getElementById('gdata').insertAdjacentHTML('beforebegin', {json.dumps(_source(WEB / 'page.html'))});\n")
    return {"viewer.css": _styles(),
            "viewer.js": start + "".join(f"\n// ==== {p.name}\n{_source(p)}\n" for p in SCRIPTS) + _hints() + "\n"}


def link(page: str, base: str) -> str:
    """`page`, which `render_page` wrote, as a page that loads the viewer from the folder `base`."""
    title, data = re.search(r"<title>(.*?)</title>", page, re.S), page.find(DATA_OPEN)
    if not title or data < 0:
        raise ValueError("not a page `render_page` wrote")
    blob = page[data:page.index("</script>", data)]
    return _page(title.group(1), f'<link rel="stylesheet" href="{base}viewer.css">',
                 f'{blob}</script>\n<script src="{base}viewer.js"></script>\n')


def render_page(path, *, lib, gir, checks, leaf_files: dict, studio_pages: dict | None = None,
                rules: dict | None = None, title: str | None = None,
                inline_leaves: dict | None = None, signoff: dict | None = None,
                categories: dict | None = None, category_order: list | None = None,
                machine_rules: dict | None = None, compositional: dict | None = None,
                traffic: dict | None = None, floorplan: str | None = None,
                focus: str | None = None, stack: dict | None = None,
                macro_files: dict | None = None, leaf_text: bool = False) -> Path:
    if categories is None:
        from .categories import CATEGORIES, ORDER
        categories, category_order = CATEGORIES, ORDER
    data = {
        "library": lib.to_json(),
        "gir": gir,
        "checks": checks,
        "rules": rules or {},
        "leafFiles": leaf_files,
        "leafInline": inline_leaves or {},
        "studio": studio_pages or {},
        "signoff": signoff,
        # the machine level (docs/ARCHITECTURE.md): every rule of the floorplan and the
        # schedule as the rule language decided it, the compositional sign-off, the traffic,
        # and the floorplan as written
        "machineRules": machine_rules,
        "compositional": compositional,
        "traffic": traffic,
        "floorplan": floorplan,
        # where each place family belongs (rule F9): the editor writes regions with it
        "homeRegion": __import__("qccd.gadget.floorplan", fromlist=["HOME_REGION"]).HOME_REGION,
        # what the page shows first, unless its address says otherwise (`#f=`)
        "focus": focus,
        "categories": categories,
        "categoryOrder": category_order or list(categories),
        # the studio's own palette and shape ratios: a trapping site, a junction, a rail
        # and an ion are drawn here by the same numbers as on studio.html, so the two
        # tools cannot drift apart (qccd/viz/theme.py, qccd/viz/layout.py)
        "palette": dict(PALETTE),
        "geometry": dict(GEOMETRY),
    }
    if stack:
        # a program lowered from another language: the layers above it, linked
        data["stack"] = stack
    if macro_files:
        # a folded run (GIR 0.3, qccd/gadget/fold.py): each macro in a file of its own,
        # loaded when the time on screen needs it
        data["macroFiles"] = macro_files
    if leaf_text:
        # each leaf's TSIR as text beside the page (`hw/leaf/<master>.js`, build.py): the
        # Hardware column's program
        data["leafText"] = True
    scripts = "".join(f"<script>\n{_source(p)}\n</script>\n" for p in SCRIPTS)
    html = _page(title or f"{gir['program']['name']} — QCCD gadgets", f"<style>\n{_styles()}</style>",
                 f"{_source(WEB / 'page.html')}{DATA_OPEN}{_blob(data)}</script>\n{scripts}<script>{_hints()}</script>\n")
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    return out
