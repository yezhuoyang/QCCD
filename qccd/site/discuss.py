"""The Discuss page: discuss/ on the website.

Anybody starts a discussion here and anybody reads one.  A post is written in Markdown, in an
editor that shows it as it will be read, and may hold

  * equations, in TeX between dollar signs, drawn by KaTeX -- a copy this site serves itself
    (`vendor/katex/`), so the page asks no other server for anything;
  * a citation of any page of the site, found by its words in the site's own search index;
  * figures: an image the writer uploads, pastes or drops;
  * a design that plays: any page of the site that shows a programme on a machine, framed in
    the Studio's own embed mode, or a design of the writer's own -- the snapshot the Studio
    saves -- which the Design page opens through its own API (`EDITOR.restore`).  That file is
    a stranger's to whoever reads the post, so the Design page that opens it is framed
    sandboxed: an origin of its own, without the reader's session or storage, told the design
    in a message (`studio_block`).

The page is static like every other; the discussions live in the site's one service
(`comments_api.py`, /api/discuss), which also decides who may write (`--discuss`).  The
Markdown never becomes markup: `discuss_md.js` parses it to a tree and `discuss.js` builds
every element from the tree, so a post cannot carry a script, a style or a frame of another
site (tests/discuss_md.mjs holds the tree to that).

    page(PAGE, STYLE)     the page's HTML, for the site's `put`
    files()               what is served beside it: the two scripts, and KaTeX under static/
    studio_block()        what rides on the Design page so that it opens a post's design
    index_entries()       what the site's search finds here
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .comments_api import DISCUSS_CATEGORIES

__all__ = ["page", "files", "index_entries", "studio_block", "KATEX_DIR"]

HERE = Path(__file__).resolve().parent
VENDOR = HERE / "vendor" / "katex"
SCRIPTS = ("discuss_md.js", "discuss.js")


def katex_version() -> str:
    return (VENDOR / "VERSION").read_text(encoding="utf-8").strip()


#: where the build serves KaTeX, from the site root: one folder per version, so a page and the
#: files it asks for are always the same release
KATEX_DIR = f"static/katex/{katex_version()}/"


def _stamp(name: str) -> str:
    """A script's address changes when the script does, so no reader runs an old one."""
    return hashlib.sha256((HERE / name).read_bytes()).hexdigest()[:10]


def page(PAGE: str, STYLE: str) -> str:
    cfg = {"root": "../", "katex": "../" + KATEX_DIR,
           "categories": [{"key": k, "title": t, "about": a, "n": 0} for k, (t, a) in DISCUSS_CATEGORIES.items()]}
    body = (
        # what a reader without scripts, or a copy of the pages without the service, sees
        '<div id="dq"><h1>Discuss</h1>'
        '<p class="sub">Questions, designs, rules and bugs. A post is Markdown with equations, figures, '
        "citations of any page of the site, and designs that play.</p>"
        '<p class="note">Loading the discussions&hellip; This page needs scripts, and the site\'s own service.</p></div>'
        '<script>window.QCCD_DISCUSS = ' + json.dumps(cfg, ensure_ascii=False).replace("</", "<\\/") + ';</script>'
        + "".join(f'<script src="{name}?v={_stamp(name)}"></script>' for name in SCRIPTS))
    return PAGE.format(title="Discuss - QCCD studio", style=STYLE,
                       extra_css=(HERE / "discuss.css").read_text(encoding="utf-8"), body=body)


def files() -> list[tuple[str, bytes]]:
    """(path from the site root, bytes) of everything the page loads that is not the page: its two
    scripts, and KaTeX -- the script, the style sheet, the fonts the sheet names and the licence."""
    out = [(f"discuss/{name}", (HERE / name).read_bytes()) for name in SCRIPTS]
    for p in sorted(VENDOR.rglob("*")):
        if p.is_file() and p.name != "VERSION":
            out.append((KATEX_DIR + p.relative_to(VENDOR).as_posix(), p.read_bytes()))
    return out


#: The Design page as a post's frame.  Only in embed mode and only as a frame; only a page of
#: this site is listened to (the sender's origin is the address this page was served from), and
#: all it can ask for is what the Open button of the Studio does: `EDITOR.restore` of a snapshot.
STUDIO_JS = r"""
(function () {
  if (window.parent === window || !/(^#|&)embed(&|$)/.test(location.hash)) return;
  var site;
  try { site = new URL(location.href).origin; } catch (e) { return; }
  function say(d) { d.kind = 'qccd.discuss.design'; window.parent.postMessage(d, site); }
  window.addEventListener('message', function (ev) {
    var m = ev.data;
    if (ev.source !== window.parent || ev.origin !== site || !m || m.kind !== 'qccd.discuss.open') return;
    var tries = 0;
    (function go() {
      var E = window.EDITOR, r = null, s = null;
      if (!(E && E.ready && E.ready() && E.restore)) {
        if (++tries > 200) return say({ ok: false, why: 'the Studio did not start' });
        return setTimeout(go, 100);
      }
      try { r = E.restore(m.snap); } catch (e) { r = { ok: false, problems: [{ message: String(e && e.message || e) }] }; }
      if (!r || !r.ok) return say({ ok: false, why: String((r && r.problems && r.problems[0] && r.problems[0].message) || '') });
      try { if (typeof fit === 'function') fit(); } catch (e) { /* the page fits itself */ }
      try { s = E.snapshot(); } catch (e) { s = null; }
      say({ ok: true, machine: s ? (s.geom || []).length + (s.edits || []).length : 0, steps: s ? ((s.program || {}).calls || []).length : 0 });
    })();
  });
  say({ ready: true });
})();
"""


def studio_block() -> str:
    """What rides on the Design page (studio.html), beside the site's other blocks there: the
    listener through which the Discuss page hands a post's design to the Studio it has framed."""
    return f"<script>{STUDIO_JS}</script>\n"


def index_entries() -> list[dict]:
    rows = [{"t": "Start a discussion", "d": "ask a question or show a design: Markdown, equations, figures, "
             "pages cited, designs that play", "u": "discuss/?new=", "k": "discuss"}]
    rows += [{"t": f"Discuss: {t}", "d": a, "u": f"discuss/?category={k}", "k": "discuss"}
             for k, (t, a) in DISCUSS_CATEGORIES.items()]
    return rows
