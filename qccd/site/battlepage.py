"""Side by side (`/battle/`): two programmes of the site, each on its own machine, on one clock.

A reader picks two rows on a board (or pastes two paths) and the page plays both Studio pages
beside each other under ONE transport, on the programmes' own physical time, so the faster one
finishes first and it shows where the other spends its time: the same memory on two machines, the
same logical operation on two machines, two compilers on one machine.

Nothing in the Studio is edited for it (as for the Debug page), so no page's stamp moves and any
Studio page already on the site can be put beside any other.

    put("battle/index.html")    the page, from qccd/site/battle/{battle.css,battle.js}
    battle/pick.js              the picker a board page includes: `picker(depth)` is the tag

A board adopts it in two steps: its rows' links carry `data-compare-page` (the href) and
`data-compare-name`, and the page ends with `battlepage.picker(depth)`.  The address the picker
opens is `battle/?a=<page>&b=<page>&an=<name>&bn=<name>`, each page a path on the site.
See docs/side-by-side.md.
"""

from __future__ import annotations

import html
import json
from pathlib import Path

HERE = Path(__file__).parent
SRC = HERE / "battle"
#: the host's half of the Studio's present mode (a page that frames design pages).  It comes with
#: the template's present mode; a tree without it builds the page without the Present button's
#: other half, and the button stays hidden.
PRESENT_HOST = HERE.parent / "viz" / "js" / "present_host.js"
ROOT = HERE.parents[1]

TITLE = "Side by side"

#: what each control of the page does: the hover card's sentence and the agent's (data-hint)
HINTS = {
    "battle:play": {"t": "Play", "d": "Run both programmes on one clock, or pause them. At the end it starts over."},
    "battle:restart": {"t": "Restart", "d": "Put both programmes back at their start."},
    "battle:prev": {"t": "Back", "d": "Go back one event: on the shared clock, to the last moment either programme "
                                      "finished a step; step by step, one step back on both."},
    "battle:next": {"t": "On", "d": "Go on one event: on the shared clock, to the next moment either programme "
                                    "finishes a step; step by step, one step on for both."},
    "battle:clock": {"t": "The shared clock", "d": "Where both programmes are, on one scale: the programmes' own time "
                                                   "from the start to the end of the longer one, or the number of "
                                                   "steps done when they are shown step by step. Drag to go anywhere."},
    "battle:speed": {"t": "Speed", "d": "How fast the shared clock runs on screen. At 1x the longer programme takes "
                                        "about forty seconds."},
    "battle:mode": {"t": "Same clock or step by step",
                    "d": "Same clock: each side is where its programme is at the same physical time, so the faster "
                         "one finishes first. Step by step: both advance one instruction at a time, whatever each "
                         "takes, to read the two programmes against each other."},
    "battle:view": {"t": "Side by side or with programs",
                    "d": "Side by side: the two machines next to each other. With programs: one above the other at "
                         "full width, where each page also shows its program against the circuit."},
    "battle:swap": {"t": "Swap", "d": "Exchange the two sides."},
    "battle:present": {"t": "Present", "d": "The whole screen for the two machines, the shared clock and the VS, for "
                                            "a talk. Space plays and pauses both; Esc leaves. Offered when a page "
                                            "here was built with the present mode."},
    "battle:open": {"t": "Open this page", "d": "The side's own page in a new tab: its rules, its noise and the whole Studio."},
    "battle:change": {"t": "Change", "d": "Put another page of this site on this side, by its path."},
    "battle:path": {"t": "A page of this site", "d": "The path of a page that shows a programme on a machine, as in "
                                                     "board/goal3/p/surface3/c2lr5x4.html. Only this site's pages load."},
    "battle:load": {"t": "Load", "d": "Load the page whose path is in the field."},
    "battle:strip": {"t": "The run, by what each step is",
                     "d": "This side's whole programme from left to right on the shared scale, so the shorter "
                          "programme has the shorter strip: moving ions, swapping ions in a trap, cooling, gates, readout "
                          "and reset. The line "
                          "is now; what is not played yet is pale. The totals of each kind are written under it."},
    "battle:versus": {"t": "Versus",
                      "d": "The two sides against each other. On the shared clock it leans toward the programme "
                           "that is further through its run; when one finishes first it points to that side and "
                           "says by how much, and equal times are a draw. Step by step it stays still. The same "
                           "result is written in the line at the top of the page."},
    "battle:result": {"t": "The result", "d": "Each programme's whole time and which finishes sooner, or why the two "
                                              "have no shared clock."},
}

#: the picker's controls, on any board that includes it
PICK_HINTS = {
    "compare:pick": {"t": "Compare", "d": "Choose this row to play side by side with another. Two rows are kept; a "
                                          "third takes the place of the first."},
    "compare:remove": {"t": "Remove", "d": "Take this row out of the comparison."},
    "compare:go": {"t": "Compare side by side", "d": "Open the two chosen rows next to each other, played on one clock."},
    "compare:clear": {"t": "Clear", "d": "Forget the rows chosen for a comparison."},
}


def _side(key: str) -> str:
    tag = key.upper()
    return f"""<section class="sb-side" data-side="{key}" aria-label="side {tag}">
  <div class="sb-head"><span class="sb-tag">{tag}</span><span class="sb-name"></span><span class="sb-at" role="status"></span>
    <a class="sb-open" target="_blank" rel="noopener" data-hint="battle:open" hidden>Open this page</a>
    <button type="button" class="sb-change" data-hint="battle:change" data-always>Change</button></div>
  <form class="sb-form" hidden><input class="sb-path" type="text" spellcheck="false" autocomplete="off" data-hint="battle:path"
    aria-label="the path of a page of this site, for side {tag}" placeholder="board/goal3/p/surface3/c2lr5x4.html">
    <button type="submit" data-hint="battle:load">Load</button><p class="sb-note" role="alert" hidden></p></form>
  <canvas class="sb-strip" data-hint="battle:strip" role="img" aria-label="side {tag}: its run from start to end, by what each step is"></canvas>
  <p class="sb-kinds"></p>
  <div class="sb-frame"><p class="sb-msg" role="status" hidden></p></div>
</section>"""


def _sword(side: str) -> str:
    """One cartoon sword, drawn upright (tip up) about the emblem's centre; the style sheet turns it."""
    return (f'<g class="vs-sword vs-s{side}"><g class="vs-turn">'
            '<path class="vs-blade" d="M40 5 L45.5 14 V56 H34.5 V14 Z"/><path class="vs-fuller" d="M40 14.5 V53"/>'
            '<rect class="vs-guard" x="27" y="55.5" width="26" height="6.5" rx="3"/>'
            '<rect class="vs-grip" x="36.8" y="62" width="6.4" height="8" rx="1.5"/>'
            '<circle class="vs-guard" cx="40" cy="72.5" r="3.6"/></g></g>')


#: The emblem between the two sides: "VS" on two crossed swords, each in its side's colour.  Drawn
#: here (no image is fetched).  It is a picture of what the page already says in words: the
#: result line and `QCCD_BATTLE.state().versus` carry the same result as text and data.
VERSUS = f"""<div id="sbVs" data-hint="battle:versus" data-shown="">
  <svg class="sb-vs-art" viewBox="0 0 80 80" role="img" aria-label="A versus B" focusable="false"><g class="vs-all">
    {_sword("a")}{_sword("b")}
    <path class="vs-spark" d="M40 6 L42.6 13.6 L50 11 L45.4 17.5 L52 22 L44 22.4 L43.5 30 L40 23.5 L36.5 30 L36 22.4 L28 22 L34.6 17.5 L30 11 L37.4 13.6 Z"/>
    <g class="vs-badge"><circle class="vs-disc" cx="40" cy="40" r="13.5"/><circle class="vs-ring" cx="40" cy="40" r="10.3"/>
      <text x="40" y="44.9" text-anchor="middle">VS</text></g>
  </g></svg>
  <span class="sb-vs-say" aria-hidden="true"></span>
</div>"""


def body(examples: list[dict] | None = None) -> str:
    ex = "".join(f'<li><a href="?a={html.escape(e["a"], quote=True)}&amp;b={html.escape(e["b"], quote=True)}'
                 f'&amp;an={html.escape(e["an"], quote=True)}&amp;bn={html.escape(e["bn"], quote=True)}">'
                 f'{html.escape(e["title"])}</a></li>' for e in examples or [])
    return f"""<div id="sbs">
<header id="sbsHead"><h1>{TITLE}</h1><p id="sbResult" role="status" data-hint="battle:result"></p></header>
<div id="sbStart">
  <p>Two programmes, each on its own machine, played on one clock: the faster one finishes first, and you see where
  the other spends its time. Choose two rows on a board with their <b>compare</b> buttons, or give two pages here.</p>
  <form id="sbStartForm"><input id="sbStartA" type="text" spellcheck="false" autocomplete="off" data-hint="battle:path"
    aria-label="the path of the first page" placeholder="board/goal3/p/surface3/c2lr5x4.html">
    <input id="sbStartB" type="text" spellcheck="false" autocomplete="off" data-hint="battle:path"
    aria-label="the path of the second page" placeholder="board/goal3/p/surface3/cyclone8_n3.html">
    <button type="submit" data-hint="battle:load" data-always>Load</button></form>
  <p class="sb-note" id="sbStartNote" role="alert" hidden></p>
  {'<ul>' + ex + '</ul>' if ex else ''}
</div>
<div id="sbsBar">
  <button type="button" id="sbPlay" data-hint="battle:play" aria-pressed="false">Play</button>
  <button type="button" id="sbRestart" data-hint="battle:restart">Restart</button>
  <button type="button" id="sbPrev" data-hint="battle:prev">&#9664; Event</button>
  <button type="button" id="sbNext" data-hint="battle:next">Event &#9654;</button>
  <input type="range" id="sbClock" min="0" max="10000" value="0" step="1" data-hint="battle:clock" aria-label="the shared clock">
  <output id="sbNow" for="sbClock"></output>
  <select id="sbSpeed" data-hint="battle:speed" aria-label="speed">
    <option value="0.25">0.25x</option><option value="0.5">0.5x</option><option value="1" selected>1x</option>
    <option value="2">2x</option><option value="4">4x</option><option value="10">10x</option></select>
  <span class="sb-gap"></span>
  <span class="sb-seg" id="sbMode" data-hint="battle:mode" role="group" aria-label="how the two are kept together">
    <button type="button" data-mode="clock" aria-pressed="true">Same clock</button><button type="button" data-mode="step" aria-pressed="false">Step by step</button></span>
  <span class="sb-seg" id="sbView" data-hint="battle:view" role="group" aria-label="layout">
    <button type="button" data-view="cols" aria-pressed="true" data-always>Side by side</button><button type="button" data-view="rows" aria-pressed="false" data-always>With programs</button></span>
  <button type="button" id="sbSwap" data-hint="battle:swap" data-always>Swap</button>
  <button type="button" id="sbPresent" data-hint="battle:present" aria-pressed="false" data-always hidden>Present</button>
</div>
<div id="sbsStage">
{_side("a")}
{VERSUS}
{_side("b")}
</div>
<details id="sbsHow"><summary>How the two are compared</summary><ul>
  <li>Each side is the page itself, unchanged, in its view-only mode. Its own controls still work while the shared
  clock is paused.</li>
  <li>The clock is each programme's own time: the time its page prices every step at, under the physics that page
  declares. The totals above are the pages' own totals. Two pages under different physics are compared as they are.</li>
  <li>The time is the whole programme's (preparation, every round, readout), not a time per round.</li>
  <li>A step that takes no time (a frame change, a virtual Z) is passed at once on the clock; step by step shows it.</li>
  <li>A page that gives no time per step is shown step by step, and no time is compared. A page that animates only the
  first part of a long programme says so: the time compared is the whole run's, as that page gives it, and
  the clock and the strip cover the part that is animated.</li>
  <li><b>Present</b> (the whole screen) is offered when at least one of the two pages was built with the present
  mode; a page built before it stays as it is beside the other.</li>
</ul></details>
</div>"""


def page(PAGE: str, STYLE: str, examples: list[dict] | None = None, root: str = "../") -> str:
    css = (SRC / "battle.css").read_text(encoding="utf-8")
    js = (SRC / "battle.js").read_text(encoding="utf-8").replace("__HINTS__", json.dumps(HINTS))
    cfg = json.dumps({"root": root}, separators=(",", ":"))
    host = f"\n<script>\n{PRESENT_HOST.read_text(encoding='utf-8')}\n</script>" if PRESENT_HOST.exists() else ""
    out = PAGE.format(title=f"{TITLE} - QCCD studio", style=STYLE, extra_css=css,
                      body=body(examples) + f"\n<script>window.QCCD_BATTLE_CONFIG={cfg};</script>{host}\n<script>\n{js}\n</script>")
    # an app, one viewport high: no footer under it
    return out.replace("__FOOTER__", "")


def pick_js() -> str:
    """`battle/pick.js` as the site serves it."""
    return (SRC / "pick.js").read_text(encoding="utf-8").replace("__HINTS__", json.dumps(PICK_HINTS))


def picker(depth: int) -> str:
    """The tag a board page at `depth` folders below the site's root ends with, to offer "compare" on
    every row that names its page (`data-compare-page`)."""
    return f'<script src="{"../" * depth}battle/pick.js"></script>'


def examples() -> list[dict]:
    """One pair to start from, where this build has Goal 3's point pages: the first code's first
    two families.  None when there are no pages (the page then shows the two fields only)."""
    f = ROOT / "goals" / "goal3" / "pages.json"
    if not f.exists():
        return []
    pages = json.loads(f.read_text(encoding="utf-8"))
    for code in ("surface3", *sorted(pages)):
        rows = [r for r in pages.get(code, {}).values()
                if r.get("status") in ("ok", "prepared") and not r.get("rules_failed")]
        first: dict[str, dict] = {}
        for r in sorted(rows, key=lambda r: (r["family"], r["point"])):
            first.setdefault(r["family"], r)
        if len(first) >= 2:
            a, b = list(first.values())[:2]
            return [{"title": f"{code}: {a['family']} {a['point']} against {b['family']} {b['point']}",
                     "a": f"board/goal3/p/{a['page']}", "b": f"board/goal3/p/{b['page']}",
                     "an": f"{a['family']} {a['point']}", "bn": f"{b['family']} {b['point']}"}]
    return []


def write(out: Path, put, PAGE: str, STYLE: str) -> None:
    """The section: the page (through the site's `put`) and the picker's script."""
    put("battle/index.html", page(PAGE, STYLE, examples()), 1, None, app=True)
    (out / "battle").mkdir(parents=True, exist_ok=True)
    (out / "battle" / "pick.js").write_text(pick_js(), encoding="utf-8", newline="\n")


def index_entries() -> list[dict]:
    return [{"t": TITLE, "d": "two programmes, each on its own machine, played on one clock: which is faster, and "
                              "where the other spends its time", "u": "battle/", "k": "page"}]


def main(argv=None) -> int:
    """`python -m qccd.site.battlepage -o DIR`: the section alone, without the site's bar, for a look
    beside the pages of an existing build."""
    import argparse
    from . import build
    ap = argparse.ArgumentParser()
    ap.add_argument("-o", "--out", type=Path, required=True)
    a = ap.parse_args(argv)

    def put(rel, pg, depth, active, app=False, extra=""):
        p = a.out / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(pg.replace("__SITEROOT__", build.site_root(depth)), encoding="utf-8", newline="")

    write(a.out, put, build.PAGE, build.STYLE)
    print(f"wrote {a.out / 'battle' / 'index.html'} and pick.js")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
