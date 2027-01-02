"""A design page that links the Studio instead of carrying a copy of it.

`render.render_html` writes a page that stands alone: the Studio's markup, styles and scripts
(1.8 MB) around the page's own data.  That is what a person keeps, mails or opens without a
network.  A website has hundreds of design pages, so it serves the Studio once (`files`) and each
of its pages holds only what is its own, a title and one block of data (`link`).  A change to the
Studio is then a change to two files, and every page has it.

    studio.css    the template's styles
    studio.js     its markup, which it puts into the page, and every script the Studio runs: the
                  ones `render_html` inlines, in the same order, then the Layers view, the stim
                  circuit, the QEC cycle and the Logical labels (each asleep unless the page's data
                  has some)

The 3-D stage stays in files of its own, in the folder `3d/` beside the Studio's, because a site
may keep it from some readers.  `studio.js` asks for them when the page is up; where they are not
served the page simply has no 3D switch.
"""
from __future__ import annotations

import json
import re
from typing import NamedTuple

from . import render
from .theme import css_vars

__all__ = ["DATA_OPEN", "Page", "files", "link", "read"]

_TITLE = re.compile(r"<title>(.*?)</title>", re.S)
#: how the data of a design page begins, in a page that stands alone and in one that is linked
DATA_OPEN = '<script id="data" type="application/json">'


class Page(NamedTuple):
    """What a design page holds of its own, as it stands in the page (escaped)."""

    title: str
    blob: str


def read(page: str) -> Page:
    """The title and the data of a page `render_html` wrote, with this template or an earlier one."""
    if not render._PAGE_STAMP.search(page):
        raise ValueError("not a page `render_html` wrote: it carries no page stamp")
    title, at = _TITLE.search(page), page.find(DATA_OPEN)
    if title is None or at < 0:
        raise ValueError("a page of a template too old to read its data from: render it again")
    at += len(DATA_OPEN)
    return Page(title.group(1), page[at:page.index("</script>", at)])


def _template() -> tuple[str, str, str]:
    """The template's styles, its markup and its script."""
    head, rest = render._TEMPLATE.split("</style></head><body>", 1)
    markup, rest = rest.split(DATA_OPEN, 1)
    script = rest.split("__ENGINE__\n<script>\n", 1)[1].split("\n</script>\n__EDITOR__", 1)[0]
    return head.split("<style>\n", 1)[1].replace("__CSSVARS__", css_vars()), markup, script


def _source(name: str) -> str:
    return (render._JS_DIR / name).read_text(encoding="utf-8")


def _part(name: str, text: str) -> str:
    return f"\n// ==== {name} {'-' * max(3, 66 - len(name))}\n{text}\n"


def _optional(key: str, css: str, scripts) -> str:
    """A view only some pages have: its styles join the page where its data is there.  Its scripts
    look for the data themselves."""
    styles = json.dumps("<style>\n" + _source(css) + "</style>")
    return (_part(css, f"if (D.{key}) document.body.insertAdjacentHTML('beforeend', {styles});")
            + "".join(_part(name, _source(name)) for name in scripts))


#: the two files of the 3-D stage, one after the other, and then its switch
_STAGE = """(function () {
  var files = %s, base = new URL('../3d/', STUDIO_AT).href, last;
  files.forEach(function (name) {
    last = document.createElement('script');
    last.src = base + name; last.async = false;
    document.body.appendChild(last);
  });
  last.onload = function () {
    if (!globalThis.STAGE3D || !globalThis.QCCDTHREE) return;
    document.body.setAttribute('data-3d-ready', '1');
    STAGE3D.wire();
  };
})();"""


def files() -> dict[str, str]:
    """The Studio as a website serves it: {file name: text}."""
    styles, markup, script = _template()
    start = ("// The Studio of every design page of this website, written by qccd/viz/linked.py.\n"
             "var STUDIO_AT = document.currentScript.src;\n"
             f"document.getElementById('data').insertAdjacentHTML('beforebegin', {json.dumps(markup)});\n")
    return {
        "studio.css": styles,
        "studio.js": (start
                      + "".join(_part(name, _source(name)) for name in render.ENGINE_JS)
                      + _part("the page", script)
                      + "".join(_part(name, _source(name)) for name in render.EDITOR_JS)
                      + _optional("layers", render.LAYERS_CSS, render.LAYERS_JS)
                      + _optional("stim", render.STIM_CSS, render.STIM_JS)
                      + _optional("cycle", render.CYCLE_CSS, render.CYCLE_JS)
                      + _optional("parts", render.PARTS_CSS, render.PARTS_JS)
                      + _part("the 3-D stage", _STAGE % json.dumps(list(render.stage3d_files())))),
    }


def link(page: str, base: str) -> str:
    """`page`, which `render_html` wrote, as a page that loads the Studio from the folder `base`."""
    own = read(page)
    return (f'<!doctype html>\n<html lang="en"><head><meta charset="utf-8">\n'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">\n'
            f'<meta name="qccd-studio" content="linked">\n<title>{own.title}</title>\n'
            f'<link rel="stylesheet" href="{base}studio.css"></head><body>\n'
            f'{DATA_OPEN}{own.blob}</script>\n<script src="{base}studio.js"></script>\n</body></html>\n')
