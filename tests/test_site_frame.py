"""The website serves its frame once (qccd/site/shell, `Site.shared`), and its pages link it.

Each page used to hold its own copy of the bar, the search index, the comment layer and the style
sheet, 190 kB of it.  A change to the bar then reached only the pages that were built again.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from qccd.site import shell
from small_site import small_site

BLOCK = re.compile(r"<(script|style)\b[^>]*>(.*?)</\1>", re.S)
LINK = re.compile(r'<(?:script|link)\b[^>]*?(?:src|href)="([^"]+)"')


@pytest.fixture(scope="module")
def built(tmp_path_factory) -> tuple[Path, dict[str, str]]:
    """A site of two document pages and two design pages: its folder, and {address: page}."""
    from qccd.api import Machine
    from qccd.viz import linked
    out = tmp_path_factory.mktemp("site")
    site = small_site(out, [{"t": "The first page", "d": "", "u": "first/", "k": "docs"}])
    for name in ("first", "second"):
        site.put(f"{name}/index.html", shell.document(name, body=f"<h1>{name}</h1>"), 1, "learn")
    for n in (3, 4):
        m = Machine.grid(n, n, name=f"grid{n}")
        page = m.render(m.program("empty"), out / "alone.html", source=None).read_text(encoding="utf-8")
        assert linked.DATA_OPEN in page
        site.put(f"play/grid{n}.html", page, 1, "board", app=True)
    (out / "alone.html").unlink()
    return out, {p.relative_to(out).as_posix(): p.read_text(encoding="utf-8") for p in out.rglob("*.html")}


def test_no_two_pages_hold_the_same_script_or_style(built):
    """What two pages have in common is in a file they both link.  The one line that takes the bar's
    40 px off a design page is the exception."""
    _, pages = built
    assert len(pages) == 4
    seen: dict[str, str] = {}
    for rel, page in pages.items():
        for _, text in BLOCK.findall(page):
            if len(text) > 200:
                assert text not in seen, f"{rel} and {seen[text]} both hold: {text[:80]!r}"
                seen[text] = rel


def test_every_file_a_page_links_is_written(built):
    out, pages = built
    for rel, page in pages.items():
        links = LINK.findall(page)
        assert any(shell.FRAME in link for link in links), rel
        for link in links:
            assert ((out / rel).parent / link).resolve().is_file(), f"{rel} links {link}, which is not there"


def test_the_bar_and_the_search_index_are_not_in_a_page(built):
    out, pages = built
    bar, index = ((out / shell.FRAME / name).read_text(encoding="utf-8") for name in ("frame.js", "search.js"))
    assert 'id=\\"sitenav\\"' in bar and "The first page" in index
    for rel, page in pages.items():
        assert 'id="sitenav"' not in page and "The first page" not in page, rel
        assert page.count(shell.FRAMED) == 1, rel
