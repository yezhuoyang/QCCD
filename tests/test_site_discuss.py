"""THE DISCUSS PAGE (`qccd/site/discuss.py`, `discuss.js`, `discuss_md.js` over `comments_api.py`).

Three things are held here.

The Markdown of a post becomes a tree and never markup: `tests/discuss_md.mjs` runs the parser
in node over ordinary posts and hostile ones.

The page the build writes: it loads its two scripts and no script of another site, it names
the categories the service knows, and the build serves KaTeX beside it.

The page in a real browser: `tests/discuss.mjs` serves a small site -- the Discuss page, the
Studio page and one page that plays a design, each through the `with_nav` every site page
passes through -- with `/api/` proxied to the real service on a temporary database, and drives
headless Chrome through the story.  A visitor starts a discussion with an equation, a page
cited from the search index, a figure uploaded, a design of the site playing and a design of
their own; it is read back as written, the equations drawn, the designs playing in their
frames (the visitor's own in a sandboxed one, apart from the site); a post that tries to carry markup stays text; the visitor edits and deletes what is
theirs and nobody else's; an admin pins it.  Where only members write, a visitor is asked to
sign in.  Skipped without node or Chrome.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import struct
import subprocess
import sys
import zlib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
CHROME = os.environ.get("CHROME") or next((p for p in (
    "C:/Program Files/Google/Chrome/Application/chrome.exe", "/usr/bin/google-chrome",
    "/usr/bin/chromium-browser", "/usr/bin/chromium") if Path(p).exists()), None)
node = shutil.which("node")
needs_node = pytest.mark.skipif(node is None, reason="node is not on PATH")
needs_chrome = pytest.mark.skipif(CHROME is None, reason="no Chrome; set CHROME")


# ---------------------------------------------------------------- the parser

@needs_node
def test_markdown_becomes_a_tree_and_never_markup():
    r = subprocess.run([node, str(ROOT / "tests" / "discuss_md.mjs")], capture_output=True, text=True, timeout=120, cwd=str(ROOT))
    lines = [json.loads(l) for l in r.stdout.splitlines() if l.startswith("{")]
    assert lines, r.stderr
    assert r.returncode == 0 and lines[-1]["failed"] == 0 and lines[-1]["checks"] > 100, r.stdout[-3000:] + r.stderr


# ---------------------------------------------------------------- the page the build writes

def test_the_page_loads_its_own_scripts_and_nobody_elses():
    from qccd.site import discuss, prose
    from qccd.site.build import PAGE, STYLE
    from qccd.site.comments_api import DISCUSS_CATEGORIES
    page = discuss.page(PAGE, STYLE)
    assert prose.audit(page) == []
    srcs = re.findall(r'<script[^>]*\bsrc="([^"]+)"', page)
    assert [s.split("?")[0] for s in srcs] == ["discuss_md.js", "discuss.js"]
    assert all(re.search(r"\?v=[0-9a-f]{10}$", s) for s in srcs)        # a changed script is a new address
    assert "//" not in "".join(srcs) and "giscus" not in page and "github.com" not in page
    cfg = json.loads(re.search(r"window\.QCCD_DISCUSS = (\{.*?\});</script>", page, re.S).group(1))
    assert [c["key"] for c in cfg["categories"]] == list(DISCUSS_CATEGORIES)
    assert cfg["root"] == "../" and cfg["katex"] == "../" + discuss.KATEX_DIR
    # a reader without scripts is told what the page is
    assert '<div id="dq"><h1>Discuss</h1>' in page


def test_the_build_serves_katex_beside_the_page():
    from qccd.site import discuss
    files = dict(discuss.files())
    assert {"discuss/discuss.js", "discuss/discuss_md.js"} <= set(files)
    k = discuss.KATEX_DIR
    assert re.fullmatch(r"static/katex/\d+\.\d+\.\d+/", k)
    assert files[k + "katex.min.js"][:200].find(b"katex") >= 0 and k + "LICENSE" in files
    # every font the style sheet names is served (the sheet offers woff2 first; a browser asks for no other)
    css = files[k + "katex.min.css"].decode("utf-8")
    fonts = set(re.findall(r"url\((fonts/[^)]+\.woff2)\)", css))
    assert fonts and all(k + f in files for f in fonts)
    assert not [u for u in re.findall(r"url\(([^)]+)\)", css) if re.match(r"(https?:)?//", u)]


def test_the_scripts_ask_no_other_site_for_anything():
    """The page's scripts hold no address of another site, and build no markup from text."""
    for name in ("discuss.js", "discuss_md.js"):
        src = (ROOT / "qccd" / "site" / name).read_text(encoding="utf-8")
        assert not re.search(r"""['"](https?:)?//[a-z]""", src.replace("](https://)", "")), name
        for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"):
            assert banned not in src, f"{name} uses {banned}"


def test_a_strangers_design_is_opened_apart_from_the_site():
    """A design in a post is a file somebody else wrote.  The Studio that opens it is framed
    sandboxed (an origin of its own: no session, no storage, no way to the page around it), and
    the listener on the Design page takes a design only from a page of this site, as its frame."""
    from qccd.site import discuss
    page_js = (ROOT / "qccd" / "site" / "discuss.js").read_text(encoding="utf-8")
    assert "f.setAttribute('sandbox', 'allow-scripts')" in page_js
    assert "allow-same-origin" not in page_js and "contentWindow.EDITOR" not in page_js
    assert "ev.source !== f.contentWindow" in page_js
    block = discuss.studio_block()
    assert block.startswith("<script>") and block.rstrip().endswith("</script>")
    for must in ("window.parent === window", "ev.source !== window.parent", "ev.origin !== site",
                 "new URL(location.href).origin", "E.restore(m.snap)"):
        assert must in block, must
    # it names nothing of the template's layout: it only calls the Studio's own API
    assert not re.search(r"getElementById|querySelector|innerHTML|style\.", block)


def test_the_build_writes_the_page_and_drops_what_it_replaced():
    src = (ROOT / "qccd" / "site" / "build.py").read_text(encoding="utf-8")
    assert 'put("discuss/index.html", discuss.page(PAGE, STYLE), 1, "discuss")' in src and "discuss.files()" in src
    # the Design page carries the listener that opens a post's design
    assert "cowork.studio_block() + discuss_studio_block())" in src
    assert "giscus" not in src and not (ROOT / "qccd" / "site" / "giscus.json").exists()
    from qccd.site import discuss
    rows = discuss.index_entries()
    assert rows[0]["u"] == "discuss/?new=" and all(r["u"].startswith("discuss/") for r in rows)


# ---------------------------------------------------------------- the page in a browser

def _png(w: int = 240, h: int = 120) -> bytes:
    """A real PNG: a two-colour gradient, so the figure has something to show."""
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + b"".join(bytes((42 + x * 200 // w, 120, 214 - y * 150 // h)) for x in range(w)) for y in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def build_fixture(out: Path) -> Path:
    """A small site: the Discuss page, the Studio page, a page that plays a design, a page to cite."""
    from qccd.__main__ import main as qccd_main
    from qccd.site import discuss
    from qccd.site.build import PAGE, STYLE, with_nav
    out.mkdir(parents=True, exist_ok=True)
    index = [{"t": "The rules of a QCCD machine", "d": "every rule a programme is checked against", "u": "rules/", "k": "docs"},
             {"t": "Physics background", "d": "heating, cooling and the gate", "u": "physics/", "k": "docs"},
             {"t": "A ring that plays", "d": "an example design", "u": "examples/ring.html", "k": "entry"}]
    idx = json.dumps(index)

    def put(rel: str, page: str, depth: int, active: str | None, app: bool = False, extra: str = "") -> None:
        page = with_nav(page, depth, active, idx, app=app, extra=extra).replace("__FOOTER__", "").replace("__SITEROOT__", "../" * depth)
        (out / rel).parent.mkdir(parents=True, exist_ok=True)
        (out / rel).write_text(page, encoding="utf-8", newline="")

    put("discuss/index.html", discuss.page(PAGE, STYLE), 1, "discuss")
    for rel, blob in discuss.files():
        (out / rel).parent.mkdir(parents=True, exist_ok=True)
        (out / rel).write_bytes(blob)
    for name in ("rules", "physics"):
        put(f"{name}/index.html", PAGE.format(title=name, style=STYLE, extra_css="", body=f"<h1>{name}</h1><p>A page to cite.</p>"), 1, None)
    studio = out / "_studio.html"
    qccd_main(["studio", "-o", str(studio)])
    text = studio.read_text(encoding="utf-8")
    studio.unlink()
    put("studio.html", text, 0, None, app=True, extra=discuss.studio_block())      # as the site build does
    put("examples/ring.html", text, 1, None, app=True)
    (out / "debug").mkdir(exist_ok=True)
    (out / "debug" / "config.json").write_text(json.dumps({"catalogue": [
        {"t": "Design", "g": "The Studio", "u": "studio.html"},
        {"t": "A ring that plays", "g": "Examples", "u": "examples/ring.html"}]}), encoding="utf-8")
    (out / "figure.png").write_bytes(_png())
    return out


def _story(tmp_path: Path, policy: str) -> tuple[list[dict], dict, subprocess.CompletedProcess]:
    site = build_fixture(tmp_path / "site")
    cmd = [node, str(ROOT / "tests" / "discuss.mjs"), str(site), "--policy", policy, "--python", sys.executable,
           "--figure", str(site / "figure.png")]
    if os.environ.get("QCCD_SHOTS"):
        cmd += ["--shots", os.environ["QCCD_SHOTS"]]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=420, cwd=str(ROOT))
    lines = [json.loads(l) for l in r.stdout.splitlines() if l.startswith("{")]
    assert lines, r.stderr
    return [l for l in lines if "step" in l], lines[-1], r


@needs_node
@needs_chrome
def test_anybody_starts_a_discussion_with_everything_in_it(tmp_path: Path):
    steps, summary, r = _story(tmp_path, "anyone")
    failed = [s for s in steps if not s["ok"]]
    assert summary.get("ok") and not failed and r.returncode == 0, json.dumps(failed, indent=1) + "\n" + r.stderr
    names = [s["step"] for s in steps]
    # the story's load-bearing steps ran, not just an early exit
    for want in ("a visitor: the list is empty and offers a new discussion",
                 "the toolbar wrote an equation and the preview drew it with KaTeX",
                 "Cite a page: the search found the page and wrote a link to it",
                 "Figure: the image was uploaded and shows in the preview",
                 "Animation: a design of the site was added from the list of designs",
                 "My design: the design in this browser's Studio was uploaded",
                 "posted: the discussion opens at its own address",
                 "read back: the equations are drawn, in the line and on their own",
                 "the cited page is a link into the site",
                 "the figure is served by the site and shows",
                 "Play: the site's design plays in its frame, in embed mode",
                 "Play: the visitor's own design opens in the Studio's frame as it was saved",
                 "the reader's own unsaved design is still theirs",
                 "the Studio that opens a stranger's design is sandboxed",
                 "a reply that carries markup is read as the text it is",
                 "the visitor edits their reply, and it says so",
                 "after a reload the visitor still owns what they wrote",
                 "another visitor is offered no Edit or Delete",
                 "the admin pins the discussion and it leads the list",
                 "the list finds it by a word and by its category",
                 "the visitor deletes their discussion"):
        assert want in names, f"the story did not reach: {want}\n" + json.dumps(steps[-3:], indent=1)


@needs_node
@needs_chrome
def test_where_only_members_write_a_visitor_reads_and_is_asked_to_sign_in(tmp_path: Path):
    steps, summary, r = _story(tmp_path, "members")
    failed = [s for s in steps if not s["ok"]]
    assert summary.get("ok") and not failed and r.returncode == 0, json.dumps(failed, indent=1) + "\n" + r.stderr
    names = [s["step"] for s in steps]
    for want in ("a visitor reads the discussion a member started",
                 "a visitor is asked to sign in before writing",
                 "signed in, the member replies under their own name"):
        assert want in names, f"the story did not reach: {want}"
