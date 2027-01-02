"""qccd.academy/architecture/: the section's theme is the architecture of a fault-tolerant QCCD
computer at scale (qccd/site/gadgets.py; the user, 2026-12-12).

* The front page is Architecture, a place of the bar of its own: the machine, what it is built
  from, what a designer decides, how a design is judged, and the designs measured; the places
  are a click away, on their own page, with every place the larger machines use.
* gadgets/, the address the front page had, sends the reader on; the pages below it keep theirs.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from qccd.site import gadgets as site
from qccd.gadget.categories import ORDER
from qccd.gadget.floorplan import FLOORPLANS_DIR, load_file
from qccd.gadget.library import LeafLibrary
from qccd.gadget.town import town

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "out" / "gadgets" / "cache"


@pytest.fixture(scope="module")
def leaves():
    return LeafLibrary(CACHE, log=None)


@pytest.fixture(scope="module")
def machines(leaves):
    return {n: load_file(FLOORPLANS_DIR / f"{n}.floor", leaves)[0] for n in ("fullstack", "fullstack_wide")}


def test_the_front_page_is_architecture(leaves, machines):
    page = site._landing(machines, town(leaves), {}, {})
    # a page of its own, under nothing: its title first, and no trail back to Break Crypto
    assert page.startswith("<h1>Architecture Design</h1>") and "Break Crypto" not in page
    for anchor in ("machine", "blocks", "decisions", "judged", "designs", "own"):
        assert page.count(f'id="{anchor}"') == 1, anchor
        assert f'href="#{anchor}"' in page, anchor
    # no run of the removed full stack is listed or linked
    assert "fullstack/" not in page and "FormalRV" not in page and 'id="layers"' not in page
    # the machine, counted off the floorplan itself
    assert "<b>21</b>places for ions" in page and "<b>63</b>junctions" in page and "<b>121</b>roads" in page
    assert "53 places (32 memories, 4 benches, 4 factories)" in page
    for href in ("../gadgets/places/", "../gadgets/algorithms/", "../gadgets/plan/", "../rules/#machine",
                 "../discuss/?new=architecture"):
        assert f'href="{href}"' in page, href
    # every kind of place is on the page once, and leads to its masters; the catalogue itself is not here
    for key in ORDER:
        assert page.count(f'href="../gadgets/places/#cat-{key}"') == 1, key
    assert 'id="cat-' not in page
    assert sorted(k for _, _, keys in site.GROUPS for k in keys) == sorted(ORDER)
    # what the page says is not judged stays said
    assert "Not judged here yet" in page and "no noise is" in page
    # the limit it quotes is the one the checks use
    from qccd.gadget.checks import ION_LOSS_QUANTA
    assert f"ion-loss limit of {ION_LOSS_QUANTA:g} quanta" in page
    # the design document's anchors it links to exist
    _, heads = site._render_plan()
    ids = {sid for _, sid, _ in heads}
    import re
    assert set(re.findall(r'gadgets/plan/#([^"]+)"', page)) <= ids


def test_the_page_names_no_path_into_the_repository(leaves, machines):
    from qccd.site import prose
    assert prose.audit(site._landing(machines, town(leaves), {}, {})) == []


def test_the_old_address_sends_the_reader_on():
    from qccd.site.shell import PAGE, STYLE
    page = site.moved_page(PAGE, STYLE)
    assert '<meta http-equiv="refresh" content="0; url=../architecture/">' in page
    assert '<a href="../architecture/">Architecture Design</a>' in page
    assert site.HOME == "architecture" and site.SECTION == "gadgets"


def test_the_places_page_has_every_place_the_larger_machines_use(leaves, machines, tmp_path):
    page = site._places_page(town(leaves), {}, {}, tmp_path, more=machines.values())
    # the page says where it is: under Architecture, and not under Break Crypto
    assert page.startswith('<p class="sub"><a href="../../architecture/">Architecture Design</a> &rsaquo; the places</p>')
    assert "Break Crypto" not in page
    for name in ("ppm_d3", "rot1", "mem_d3", "msf15", "se_d3"):
        assert f"<code>{name}</code>" in page, name
    # the rotation source distils nothing: the factory's T-error counts are the factory's alone
    rot = page[page.index("<code>rot1</code>"):page.index('id="cat-injection"')]
    assert "one ion, not encoded" in rot and "triples" not in rot
    fac = page[page.index("<code>msf15</code>"):page.index('id="cat-rotation"')]
    assert "35 triples" in fac


def test_search_finds_the_places_where_they_now_are():
    rows = site.index_entries()
    urls = {r["u"] for r in rows}
    assert "architecture/" in urls and "gadgets/places/" in urls and "gadgets/" not in urls
    # no row for a page of the removed full stack, or for an anchor the front page no longer has
    assert not [u for u in urls if "fullstack" in u or u.endswith("#layers")]
    assert not [u for u in urls if u.startswith("gadgets/#")], "an anchor the landing no longer has"
