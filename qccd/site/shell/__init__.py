"""The frame every page of the website stands in: its style sheet, the bar, the comment layer, the
footer, and the contents rail of a document page.

    site.css        the style sheet of a document page
    bar.*           the bar (html, css, js), with its menus and its search box
    agent.*         its Agent button
    comments.*      the comment layer: the Sign-in control, and the pins for a signed-in reader
    reading.*       the contents rail and the code blocks of a document page
    footer.html     who leads the project and who funds it, and footer.css

A page is `document(name, css=..., body=...)`; `Site.put` (`qccd/site/sections/site.py`) gives it the
bar, the comment layer and the footer.  Nothing here knows a page.

THE SITE SERVES ITS FRAME ONCE (`files`, under `FRAME`), and a page holds links to it: a new place in
the bar, a new page in the search index or a new control of the comment layer is then a change to
those files alone, and every page has it.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from ... import project
from ...repo_paths import REPO
from ...viz.linked import DATA_OPEN
from .. import learn

__all__ = ["FOOTER", "FOOTER_BLOCK", "FRAME", "FRAMED", "document", "favicon", "files", "reproduce_enabled",
           "site_root", "with_nav"]

HERE = Path(__file__).resolve().parent
#: where the site serves the frame of its pages
FRAME = "static/site/"
#: what says that a page has its frame (`with_nav`)
FRAMED = 'id="siteframe"'


def _asset(name: str) -> str:
    return (HERE / name).read_text(encoding="utf-8")


# the site's bar goes in embed mode too (the studio page's #embed, qccd/viz/render.py)
APP_CSS = ("<style>main{height:calc(100vh - 40px)!important}"
           "body[data-embed=\"1\"] #sitenav{display:none!important}</style>")

#: The footer on every document page, with the three marks.  The wordmarks are the public-domain
#: text logos; CIQC's is its own header image.  `__SITEROOT__` becomes the page's path back to the
#: site root.
FOOTER = _asset("footer.html").rstrip("\n")
FOOTER_CSS = "\n" + _asset("footer.css")
FOOTER_BLOCK = "<style>" + FOOTER_CSS + "</style>" + FOOTER


def document(name: str, *, body: str, css: str = "", wide: bool = False) -> str:
    """A document page: `body` in the site's frame, with `css` after the site's own style sheet.
    `name` is what the browser's tab shows before the site's; `wide` is for a page of wide tables."""
    own = f"<style>{css}</style>" if css else ""
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{name} - QCCD studio</title><link rel="stylesheet" href="__SITEROOT__{FRAME}page.css">{own}</head><body>
<main{' class="wide"' if wide else ''}>{body}</main>__FOOTER__</body></html>"""


def reproduce_enabled() -> bool:
    """The Reproduce section (qccd/site/reproduce.py; published 2026-10-08): built unless
    `QCCD_SITE_REPRODUCE=0`, and only where its checker (`qccd.repro`) and its data
    (`Reproduce/`) are present -- they live on the compiler branch, so a website-only
    checkout builds the bar exactly as it was before the section."""
    if os.environ.get("QCCD_SITE_REPRODUCE") == "0":
        return False
    import importlib.util
    return (importlib.util.find_spec("qccd.repro") is not None
            and (REPO / "Reproduce" / "README.md").exists())


def site_root(depth: int | None) -> str:
    """How a page at `depth` folders below the site root names the root.  `None` is a page
    the web server answers with at ANY address (the sign-in page is nginx's 401 answer at
    `/hamsim/m/...` as at `/layers/`), so its links cannot be relative: they start at `/`."""
    return "/" if depth is None else "../" * depth


def files(index: list[dict]) -> dict[str, str]:
    """The frame as the site serves it: {file name: text}.  `index` is the search index.

        page.css      the style sheet of a document page
        frame.css/.js the bar, its Agent button and the comment layer.  The script stands first in
                      `<body>` and puts the bar where it stands; its `data-root` is the way from
                      the page to the site's root and its `data-active` the page's part in the bar
        search.js     the search index
        reading.css/.js the contents rail, the code blocks and the glossary card of a document
                      page.  The script is the last thing in `<body>`, and nothing it adds stands
                      between the words, so a comment pinned to a paragraph still finds it
        progress.js   the account's stars, on a page that has the course

    The comment layer is the Sign-in control in the bar, and for a signed-in reader the pins and
    chat boxes anchored in the page.  It also carries the one way an account is made -- a page
    opened as `?invite=<token>` asks for a name and a password and makes it -- and, for the admin,
    the panel that sends those links.  It talks to `/api/` (`comments_api.py` behind nginx) and does
    nothing on a copy served without it."""
    from .. import progress
    bar, css = _asset("bar.html"), _asset("bar.css")
    if not reproduce_enabled():
        # exactly the bar as it was before the section: no link, the old link padding
        bar = "".join(ln for ln in bar.splitlines(keepends=True) if 'data-part="reproduce"' not in ln)
        css = css.replace("text-decoration:none;padding:0 6px;height:40px;",
                          "text-decoration:none;padding:0 9px;height:40px;")
    agent = (_asset("agent.js").replace("__CLONE__", project.CLONE.replace("\n", "\\n"))
             .replace("__WORKSPACE_DOC__", project.source("docs/workspace.md")))
    return {
        "page.css": _asset("site.css") + FOOTER_CSS + learn.CSS,
        "frame.css": css + _asset("agent.css") + _asset("comments.css"),
        "frame.js": _asset("bar.js").replace("__BAR__", json.dumps(bar)) + agent + _asset("comments.js"),
        "search.js": f"window.SITE_INDEX = {json.dumps(index, separators=(',', ':'), ensure_ascii=False)};\n",
        "reading.css": _asset("reading.css"),
        "reading.js": _asset("reading.js") + learn.JS,
        "progress.js": progress.SYNC_JS,
    }


def with_nav(page: str, depth: int | None, active: str | None, app: bool = False, extra: str = "") -> str:
    """The bar goes right after `<body>`, the comment layer right after the bar; an app
    page (the studio frame, one viewport high) also gets the 40 px taken off its `main`."""
    root = site_root(depth)
    at = root + FRAME
    bar = (APP_CSS if app else "") + (
        f'<link rel="stylesheet" href="{at}frame.css">'
        f'<script {FRAMED} src="{at}frame.js" data-root="{root}" data-active="{active or ""}"></script>\n')
    # the real tag, not the `<body data-explain>` a stylesheet comment in the studio quotes
    i = page.index("<body", page.index("</head>"))
    i = page.index(">", i) + 1
    # a document page also gets the contents rail and the code blocks; an app page is its
    # own thing and gets neither.  Every design page has the course (tutorial.js), so a
    # lesson can be done on any of them: each sends the stars it awards to a signed-in
    # reader's account (qccd/site/progress.py)
    tail = extra + ("" if app else f'<link rel="stylesheet" href="{at}reading.css"><script src="{at}reading.js"></script>\n')
    if app and DATA_OPEN in page:
        tail += f'<script src="{at}progress.js"></script>\n'
    if tail:
        j = page.rindex("</body>")
        page = page[:j] + tail + page[j:]
    return page[:i] + bar + page[i:]


def favicon(size: int = 32) -> bytes:
    """A 32 px PNG (browsers accept PNG bytes at /favicon.ico): the accent disc, one
    trapping-site pill across it.  Written here so the site needs no image file."""
    import struct
    import zlib
    r = size / 2
    rows = []
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            dx, dy = x + .5 - r, y + .5 - r
            inside = dx * dx + dy * dy <= (r - 1) ** 2
            pill = abs(dy) <= size * .12 and abs(dx) <= size * .3
            row += bytes((255, 255, 255, 255) if (inside and pill) else
                         (0x2a, 0x78, 0xd6, 255) if inside else (0, 0, 0, 0))
        rows.append(bytes(row))
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b""))
