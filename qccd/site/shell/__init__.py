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
"""

from __future__ import annotations

import os
from pathlib import Path

from ... import project
from ...repo_paths import REPO
from ...viz.linked import DATA_OPEN
from .. import learn

__all__ = ["FOOTER", "FOOTER_BLOCK", "STYLE", "comments_html", "document", "favicon", "nav_html",
           "reproduce_enabled", "site_root", "with_nav"]

HERE = Path(__file__).resolve().parent


def _asset(name: str) -> str:
    return (HERE / name).read_text(encoding="utf-8")


def _part(name: str, markup: str = "") -> str:
    """One part of the frame: its styles, its markup, its script."""
    return f"<style>\n{_asset(name + '.css')}</style>\n{markup}<script>\n{_asset(name + '.js')}</script>\n"


# the site's bar goes in embed mode too (the studio page's #embed, qccd/viz/render.py)
APP_CSS = ("<style>main{height:calc(100vh - 40px)!important}"
           "body[data-embed=\"1\"] #sitenav{display:none!important}</style>")

#: The footer on every document page, with the three marks.  The wordmarks are the public-domain
#: text logos; CIQC's is its own header image.  `__SITEROOT__` becomes the page's path back to the
#: site root.
FOOTER = _asset("footer.html").rstrip("\n")
FOOTER_CSS = "\n" + _asset("footer.css")
FOOTER_BLOCK = "<style>" + FOOTER_CSS + "</style>" + FOOTER

STYLE = "\n" + _asset("site.css") + FOOTER_CSS + learn.CSS

# The reading furniture every document page carries: the contents rail and the code
# blocks.  It is appended to `<body>`, never woven into the words, so a comment pinned to
# a paragraph still finds that paragraph after it runs.
READING_JS = "\n" + _part("reading").rstrip("\n") + learn.JS


def document(name: str, *, body: str, css: str = "", wide: bool = False) -> str:
    """A document page: `body` in the site's frame, with `css` after the site's own style sheet.
    `name` is what the browser's tab shows before the site's; `wide` is for a page of wide tables."""
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{name} - QCCD studio</title><style>{STYLE}{css}</style></head><body>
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


def nav_html(depth: int | None, active: str | None, index_json: str) -> str:
    root = site_root(depth)
    nav = _part("bar", _asset("bar.html")) + _part("agent")
    if not reproduce_enabled():
        # exactly the bar as it was before the section: no link, the old link padding
        nav = "".join(ln for ln in nav.splitlines(keepends=True) if 'data-part="reproduce"' not in ln)
        nav = nav.replace("text-decoration:none;padding:0 6px;height:40px;",
                          "text-decoration:none;padding:0 9px;height:40px;")
    return (nav.replace("__ROOT__", root).replace("__ACTIVE__", active or "")
            .replace("__CLONE__", project.CLONE.replace("\n", "\\n"))
            .replace("__WORKSPACE_DOC__", project.source("docs/workspace.md")).replace("__INDEX__", index_json))


def comments_html() -> str:
    """The comment layer (`comments.js`): the Sign-in control in the bar, and for a
    signed-in reader the pins and chat boxes anchored in the page.  It also carries the
    one way an account is made -- a page opened as `?invite=<token>` asks for a name and
    a password and makes it -- and, for the admin, the panel that sends those links.  It
    talks to `/api/` (`comments_api.py` behind nginx) and does nothing on a copy served
    without it."""
    return _part("comments")


def with_nav(page: str, depth: int | None, active: str | None, index_json: str,
             app: bool = False, extra: str = "") -> str:
    """The bar goes right after `<body>`, the comment layer right after the bar; an app
    page (the studio frame, one viewport high) also gets the 40 px taken off its `main`."""
    bar = (APP_CSS if app else "") + nav_html(depth, active, index_json) + comments_html()
    # the real tag, not the `<body data-explain>` a stylesheet comment in the studio quotes
    i = page.index("<body", page.index("</head>"))
    i = page.index(">", i) + 1
    # a document page also gets the contents rail and the code blocks; an app page is its
    # own thing and gets neither.  Every design page has the course (tutorial.js), so a
    # lesson can be done on any of them: each sends the stars it awards to a signed-in
    # reader's account (qccd/site/progress.py)
    tail = extra + ("" if app else READING_JS)
    if app and DATA_OPEN in page:
        from .. import progress
        tail += progress.sync_script()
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
