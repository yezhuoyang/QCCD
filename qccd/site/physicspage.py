"""The physics background: `physics.md` with its machines drawn and its programmes played."""

from __future__ import annotations

import html
import re
from pathlib import Path

from .. import project
from ..repo_paths import REPO
from . import learn, prose, videos
from .docspage import DOC_NAMES
from .examples import build_example
from .machinesvg import device_svg, poster, zone_legend
from .md import Renderer, hints
from .shell import PAGE, STYLE

HERE = Path(__file__).resolve().parent

#: Devices the physics page draws besides the examples' small ones: the leaderboard's
#: 24-site ring with 8 dock spurs and junction corners, the one the landing page's example runs on.
PHYS_DEVICES: dict[str, tuple[str, dict]] = {
    "ring24_8_j": ("ring", {"width": 14, "height": 2, "verticals": 8, "corners": "junction"}),
}

#: The programmes the physics page runs, in embed mode, beside the prose.  Each is written
#: in the language and rendered by the studio, like the Language page's examples.
PHYS_RUNS: dict[str, dict] = {
    "shuttle": {"device": "grid2x3", "model": "corrected", "headline": "A shuttle through a T-junction, then a cool",
                "lede": "the walk from T0_0v through J0_1 to T0_1h charges the junction crossing; the cool sets n-bar back to zero",
                "program": [("init", [{"d0": "T0_0v"}], {}), ("shuttle", ["d0", ["T0_0v", "J0_1", "T0_1h"]], {}), ("cool", [], {})]},
    "dock": {"device": "ring6d", "model": "corrected", "headline": "Docking: a split at the loop and a merge at the spur",
             "lede": "d0 walks the loop to S0 and is docked into the trap A0 where d1 waits; the dock entails a split and a merge, and the gate follows a cool",
             "program": [("init", [{"d0": "S2", "d1": "A0"}], {}), ("shuttle", ["d0", ["S2", "S1", "S0"]], {}),
                         ("move", ["d0", "S0", "A0"], {"cls": "dock"}), ("cool", [], {}), ("gate", ["CX", [["d0", "d1"]]], {})]},
    "rotate": {"device": "dual3", "model": "corrected", "headline": "One waveform turns a whole loop",
               "lede": "the outer trap loop is filled and rotated past the inner data loop: one instruction moves every ion on it",
               "program": [("init", [{"a0": "AT0", "a1": "AT1", "a2": "AT2", "a3": "AB2", "a4": "AB1", "a5": "AB0", "d0": "DT0", "d1": "DT2"}], {}),
                           ("rotate", [1], {"loop": "A"}), ("rotate", [1], {"loop": "A"}), ("rotate", [1], {"loop": "A"})]},
    "c2lr": {"device": "c2lr3x3", "model": "corrected", "headline": "Swap-or-stay: an enter, a gate in one leg, the exit",
             "lede": "d0 enters d1's leg under W-S while every other crystal stays; the two are gated there, and d0 leaves "
                     "the way it came. Every crystal is heated by every step",
             "program": [("init", [{"d0": "T0_1h", "d1": "T1_1v", "d2": "T0_0h", "d3": "T2_1v"}], {}),
                         ("swap_or_stay", ["WS", ["d0"]], {}), ("cool", [], {}), ("gate", ["CX", [["d0", "d1"]]], {}),
                         ("swap_or_stay", ["WS", ["d0"]], {})]},
    "budget": {"device": "chain4", "model": "corrected", "headline": "A walk, a cool, a gate: the report prices it",
               "lede": "d0 walks the register to d1; the Report pane lists the quanta by channel, the wall clock, and the gate error read off n-bar",
               "program": [("init", [{"d0": "C0", "d1": "C3"}], {}), ("shuttle", ["d0", ["C0", "C1", "C2", "C3"]], {}),
                           ("cool", [], {}), ("gate", ["CX", [["d0", "d1"]]], {}), ("measure", [["d0", "d1"]], {})]},
}


def _phys_link(target: str) -> str:
    """Links in `physics.md`: a reference doc by its file name (`adl.md`) goes to its page,
    a site path (`../rules/#R7`) is kept as written, anything else goes to the repository."""
    if re.match(r"^(https?:|#|mailto:|\.\./)", target):
        return target
    path, _, frag = target.partition("#")
    frag = f"#{frag}" if frag else ""
    stem = Path(path).name[:-3] if path.endswith(".md") else None
    if stem in DOC_NAMES:
        return f"../docs/{stem}/{frag}"
    return project.source(path) + frag


def arch_machine(name: str):
    """A machine by name: one of the examples' small machines, or `arch:<file>` from `arch/`."""
    from .examples import DEVICES as EX_DEVICES, machine as ex_machine
    from ..api import Machine
    if name.startswith("arch:"):
        return Machine.load(REPO / "arch" / f"{name[5:]}.arch.json")
    if name in PHYS_DEVICES:
        gen, params = PHYS_DEVICES[name]
        return getattr(Machine, gen)(**params, name=name)
    dev = next((d for d in EX_DEVICES if d["name"] == name), None)
    if dev is None:
        raise KeyError(f"physics.md names an unknown machine {name!r}")
    return ex_machine(dev)


def _about(name: str) -> str:
    from .examples import DEVICES as EX_DEVICES
    dev = next((d for d in EX_DEVICES if d["name"] == name), None)
    return dev["about"] if dev else ""


def build_phys_runs(out: Path, put) -> dict[str, dict]:
    """Render every PHYS_RUNS programme as a page under physics/ex/ and judge it."""
    from .examples import rec
    built = {}
    for rid, spec in PHYS_RUNS.items():
        m = arch_machine(spec["device"])
        rel = f"physics/ex/{rid}.html"
        recs = [rec(meth, *args, **kw) for meth, args, kw in spec["program"]]
        r = build_example({"program": recs}, m, spec.get("model", "corrected"), out / rel, kicker="PHYSICS",
                          headline=spec["headline"], lede=spec["lede"])
        put(rel, (out / rel).read_text(encoding="utf-8"), 2, "physics", app=True)
        built[rid] = {**r, "page": f"ex/{rid}.html", "device": spec["device"]}
    return built


def _figures(body: str, runs: dict[str, dict]) -> str:
    """Expand the markers physics.md carries, each on a line of its own:
         {{photo:file|alt|caption|credit}}      a photograph from static/
         {{device:name|caption}}                one machine, drawn from its data
         {{gallery:name,name,...}}              several machines side by side, captioned from the examples
         {{run:id|caption}}                     one of PHYS_RUNS, in embed mode
    """
    first_run = [True]

    def photo(args):
        f, alt, cap, credit = (args + ["", "", ""])[:4]
        alt = html.unescape(re.sub(r"<[^>]+>", "", alt))
        return (f'<figure class="fig photo"><img src="../static/{html.escape(f)}" alt="{html.escape(alt)}">'
                f'<figcaption>{cap} <span class="credit">{credit}</span></figcaption></figure>')

    def device(args):
        name, cap = args[0], (args[1] if len(args) > 1 else "")
        m = arch_machine(name)
        return (f'<figure class="fig"><div class="figsvg">{device_svg(m)}{zone_legend(m)}</div>'
                f'<figcaption>{cap}</figcaption></figure>')

    def gallery(args):
        # Two to a row, and every drawing fitted into the SAME box: a column's width (352 px
        # inside the frame on a desktop) by 280, so the figures come out one height with their
        # labels one size and the captions of a row start level.  Each device used to be drawn
        # at its own natural size, so the tall dual3 stood 500 px high beside a 100 px chain4
        # (reader comment, 2026-10-29).
        cells = []
        for name in args[0].split(","):
            name = name.strip()
            m = arch_machine(name)
            cells.append(f'<figure><div class="figsvg">{device_svg(m, fit=(352, 280))}</div>'
                         f'<figcaption><b>{html.escape(name)}</b>: {html.escape(_about(name))}</figcaption></figure>')
        return f'<div class="gallery">{"".join(cells)}</div>'

    def run(args):
        rid, cap = args[0], (args[1] if len(args) > 1 else "")
        r = runs[rid]
        first_run[0] = False
        still = poster(arch_machine(PHYS_RUNS[rid]["device"]), r.get("init"), fit=(640, 300))
        return (f'<figure class="fig run">{learn.runbox(r["page"], still, PHYS_RUNS[rid]["headline"])}'
                f'<figcaption>{cap} <a href="{r["page"]}#step=1">Open the page &rarr;</a></figcaption></figure>')

    kinds = {"photo": photo, "device": device, "gallery": gallery, "run": run}

    def sub(mm):
        # the captions went through the prose renderer already (links, bold, hover cards)
        # and stay HTML; file names and device names are plain
        kind, rest = mm.group(1), mm.group(2)
        return kinds[kind]([a.strip() for a in rest.split("|")])

    return re.sub(r"<p>\{\{(photo|device|gallery|run):(.*?)\}\}</p>", sub, body, flags=re.S)


def render_physics() -> dict:
    """`qccd/site/physics.md` through the docs renderer: the same hover vocabulary, the
    same anchors, one table of contents from its `##` headings."""
    r = Renderer(hints(), _phys_link)
    body = r.render(prose.strip((HERE / "physics.md").read_text(encoding="utf-8"), "physics"))
    title = html.unescape(re.sub(r"<[^>]+>", "", r.headings[0][2])) if r.headings else "Physics background"
    toc = "".join(f'<li><a href="#{sid}">{text}</a></li>' for lvl, sid, text in r.headings if lvl == 2)
    return {"title": title, "body": body, "toc": toc, "headings": r.headings}


def physics_page(d: dict, runs: dict[str, dict] | None = None) -> str:
    opening = (learn.strip("physics") + "<!--video-->"
               + learn.summary([
                   "<b>The trap and the qubit.</b> How an oscillating field holds a charged atom, which two states of "
                   "it are the qubit, and the one number that says how hot an ion is: n&#772;, the motional quanta.",
                   "<b>Gates, and why they need cold ions.</b> The two-qubit gate works through the ions' shared "
                   "motion, so the ions must be in one trap and that motion must be cold. Two rules follow.",
                   "<b>The QCCD idea.</b> Many small traps joined by rails, ions carried between them; the five words "
                   "the studio's map is drawn in; what each transport move costs in time and heat.",
                   "<b>The control system</b> and the price of wiring it at scale: one motion per cycle (R22).",
                   "<b>The noise</b>: the six things that go wrong, how a noisy machine is simulated in general, and "
                   "how this website does it, down to the logical error rate.",
               ], lead="This is the first of the six Learn pages. It is the hardware itself, read in the order you "
                       "need it to understand the studio: from one trapped ion to the noise model. Each section "
                       "says which rule it stands behind. The next page, <a href=\"../machine/\">Machine</a>, turns "
                       "the hardware into a text with a grammar, the object every later page is about.")
               + learn.swap_box(1, "A trap holds its ions in a line, and the line has an order. Changing it is a transport move of its own, with a real time and a real heat, and every later page keeps count of it.")
               + learn.ask("Why does a quantum computer built from trapped ions need to <i>move</i> anything at all?",
                           "Because its two-qubit gate works only on ions sharing one trap, and a trap holds only a "
                           "short chain well. So any pair of qubits that must interact has to be brought together, and "
                           "every move heats the ions a gate wants cold. Hold that tension in mind: it is the whole "
                           "design problem, and every later page is about it."))
    body = (f'<p class="sub"><a href="../learn/">Tutorial</a> &rsaquo; background</p>'
            f'<ul class="toc">{d["toc"]}</ul>{_figures(d["body"], runs or {})}')
    # the opening boxes go after the page's first paragraph (the h1 and the lede are the
    # document's own), before the first section
    cut = body.find("<h2 ")
    body = body[:cut] + opening + body[cut:] if cut > 0 else opening + body
    body += learn.recap([
        "An ion sits in a well of an oscillating field; its qubit is two internal states; its heat is counted in "
        "motional quanta, n&#772;. Every cost on this website comes back to n&#772;.",
        "The two-qubit gate needs both ions in one trap and cold (the Lamb&ndash;Dicke condition). That is why "
        "ions are moved (R6b) and why cooling is inserted before gates (R7).",
        "A QCCD is many small traps and the rails between them. A move is a shuttle, a split or merge, a junction "
        "crossing or a rotation, each with a measured time and heat; splits and junctions are the expensive ones.",
        "Broadcast wiring keeps the control small and allows one kind of motion per cycle (R22). Most of what the "
        "compiler does differently from a textbook router follows from that.",
        "Noise is simulated by replaying the programme, reading heat, time and chain length off the replay, and "
        "writing a Pauli error after each operation; the result is a stim circuit whose samples give the logical "
        "error rate.",
    ], "physics", more="The studio shows all of this as editable fields on the <a href=\"../studio.html#design\">Design "
                       "Studio</a> (the primitives, the heating rate, the species, the wiring), with a hover card on "
                       "each; the <a href=\"../docs/adl/\">architecture document</a> is the reference for how they are "
                       "declared, and every entry of <a href=\"../board/\">QEC</a> is a full replay you can "
                       "step through.")
    # the device gallery two to a row (its drawings share one box, see `_figures`), one to a
    # row on a phone; this page's own rule, so no other page changes
    css = (".gallery{grid-template-columns:repeat(2,minmax(0,1fr))}"
           "@media (max-width:640px){.gallery{grid-template-columns:minmax(0,1fr)}}"
           + videos.PHYSICS_CSS + learn.LAYOUT_CSS)
    return PAGE.format(title=f'{html.escape(d["title"])} - QCCD studio', style=STYLE, extra_css=css,
                       body=learn.apply(body, "physics/", 1).replace("<!--video-->", videos.physics_block())
                            + videos.JS)      # put in after the glossary pass, whose first mentions are the text's
