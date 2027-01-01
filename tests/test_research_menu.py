"""Research, and QEC under it (the user, 2026-12-14).

The bar has one Research menu whose lines are Architecture Design, Break Crypto, Fault-tolerant
Hamiltonian Simulation and Distributed Computation; QEC (which was Co-Design Research) is its fourth line for a signed-in
reader, given by the accounts service.  The Research page lists the same places, in two forms.
QEC's index shows the codes as pictures drawn from the circuits the studies compile; the studies
and the memory boards are on its QEC Memory page.  A second.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from qccd.site import access, boards, comments_api as capi, qec_art as art, qecpage, research

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "qccd" / "site"
NAV = "".join((SITE / "shell" / name).read_text(encoding="utf-8") for name in ("bar.html", "bar.js"))
SNIPPET = (SITE / "deploy" / "nginx-access.conf").read_text(encoding="utf-8")


# --------------------------------------------------------------------------- the bar

def _research_menu() -> str:
    menu = NAV[NAV.index('data-hint="site:research"'):]
    return menu[:menu.index("</span></span>")]


def test_the_bar_has_one_research_menu_with_the_open_sections():
    head = re.search(r'<span class="sn-menu" data-open="0"><a class="sn-mbtn" href="__ROOT__research/" data-part="research"', NAV)
    assert head, "the Research menu's head is a link to the Research page"
    lines = re.findall(r'<a href="__ROOT__([\w/]+)" data-part="(\w+)" role="menuitem"[^>]*>([^<]+)<small>', _research_menu())
    assert lines == [("architecture/", "architecture", "Architecture Design"),
                     ("crypto/", "crypto", "Break Crypto"),
                     ("hamsim/", "hamsim", "Fault-tolerant Hamiltonian Simulation"),
                     ("distributed/", "distributed", "Distributed Computation")]
    # each is in the bar once: none is also a place of its own
    for part in ("research", "architecture", "crypto", "hamsim", "distributed"):
        assert NAV.count(f'data-part="{part}"') == 1, part
    assert ">Architecture</a>" not in NAV                             # no place of the bar of its own any more
    # the studio's place of the bar says what it is (the user, 2026-12-14)
    assert '<a href="__ROOT__studio.html#design" data-part="design">Design Studio</a>' in NAV and ">Design</a>" not in NAV
    assert "'site:research'" in NAV                                   # declared for agents
    assert "mbtn.tagName === 'BUTTON'" in NAV                         # a head that is a link is followed on a press


def test_qec_joins_the_research_menu_for_a_signed_in_reader():
    link = next(l for l in capi.MEMBER_LINKS if l["href"] == "/board/")      # (Update History is one too)
    assert (link["title"], link["href"], link["menu"]) == ("QEC", "/board/", "research")
    assert access.guard_of(link["href"].lstrip("/")) == "member"
    assert "/board/" not in NAV and ">QEC<" not in NAV                # the bar itself names no members' page
    bar = (SITE / "shell" / "comments.js").read_text(encoding="utf-8")
    assert "links[i].menu" in bar and "'.sn-menu > .sn-mbtn[data-part=\"'" in bar
    assert "setAttribute('data-current', '1')" in bar                 # on a QEC page the menu is marked as the place


# --------------------------------------------------------------------------- the Research page

def test_the_research_page_lists_five_sections_for_a_member_and_four_for_a_visitor():
    member, visitor = research.sections(True), research.sections(False)
    assert [s["href"] for s in member] == ["architecture/", "crypto/", "hamsim/", "distributed/", "board/"]
    assert [s["title"] for s in member] == ["Architecture Design", "Break Crypto", "Fault-tolerant Hamiltonian Simulation",
                                            "Distributed Computation", "QEC"]
    assert [s["href"] for s in visitor] == ["architecture/", "crypto/", "hamsim/", "distributed/"]
    page = research.body(False)
    assert 'href="../board/' not in page and ">QEC<" not in page
    assert 'href="../board/"' in research.body(True)
    for s in member:
        assert s["pic"].startswith("<svg") and s["about"]


def test_the_research_page_is_written_in_two_forms_and_the_web_server_chooses(tmp_path):
    written = {}
    research.build_section(tmp_path, lambda rel, page, depth, active, **kw: written.__setitem__(rel, (page, depth, active)))
    assert set(written) == {"research/index.html", "research/index.public.html"}
    assert all(depth == 1 and active == "research" for _, depth, active in written.values())
    assert 'href="../board/"' in written["research/index.html"][0]
    assert "../board/" not in written["research/index.public.html"][0]
    assert access.guard_of("research/") is None                       # a visitor is served the public form
    for at in ("/research/", "/research/index.html"):
        block = re.search(r"location = %s \{(.*?)\n\}" % re.escape(at), SNIPPET, re.S).group(1)
        assert "auth_request /_authz_member;" in block and "error_page 401 = /research/index.public.html;" in block


def test_research_is_a_part_of_the_site_that_search_finds(section_pages):
    from qccd.site import homepage
    keys = [key for key, *_ in homepage.PARTS]
    labels = dict((k, label) for k, label, *_ in homepage.PARTS)
    assert "research" in keys and labels["board"] == "QEC"
    assert labels["design"] == "Design Studio" and labels["architecture"] == "Architecture Design"
    from qccd.site.sections import board, research
    assert {"research/index.html", "research/index.public.html"} <= set(section_pages(research.index))
    assert section_pages(board.indexes, tasks=[])["board/memory/index.html"]["active"] == "board"


# --------------------------------------------------------------------------- QEC and QEC Memory

def test_the_section_is_named_qec_and_has_a_memory_page():
    assert boards.INDEX_TITLE == "QEC" and boards.MEMORY_TITLE == "QEC Memory" and boards.MEMORY_DIR == "memory/"
    assert access.guard_of("board/" + boards.MEMORY_DIR) == "member"
    tiles = qecpage.lines(2, 6, 12)
    assert f'href="{boards.MEMORY_DIR}"' in tiles and ">QEC Memory<" in tiles and ">QEC Logic Operations<" in tiles
    # nothing of the site's sources still prints the old name on a page
    for name in ("goal3.py", "goal3_tasks.py", "learn.py", "boards.py", "boardindex.py", "tutorialpage.py", "qecpage.py"):
        text = (SITE / name).read_text(encoding="utf-8")
        assert ">Co-Design Research<" not in text and '"Co-Design Research"' not in text, name


def test_the_studies_are_on_the_memory_page_and_old_addresses_follow_them():
    src = (SITE / "boardindex.py").read_text(encoding="utf-8")
    index, memory = src[src.index("def board_index("):src.index("def memory_index(")], src[src.index("def memory_index("):]
    assert "boards.goals_section(" in memory and "boards.memory_section(" in memory and "boards.c2lr_section(" in memory
    assert "boards.goals_section(" not in index and "boards.memory_section(" not in index
    assert "qecpage.moved_script(ts)" in index
    moved = qecpage.moved_ids([])
    assert {"studies", "goal3", "goal1", "memory", "c2lr"} <= set(moved)
    assert {b.manifest["task"] for b in boards.memory_boards()} <= set(moved)
    assert "location.replace" in qecpage.moved_script([]) and '"memory/"' in qecpage.moved_script([])
    # the study's own page says where it is
    g3 = (SITE / "goal3.py").read_text(encoding="utf-8")
    assert '<a href="../">QEC</a> &rsaquo; <a href="../memory/#studies">QEC Memory</a> &middot; Study' in g3


def test_a_board_is_linked_where_it_now_is():
    for b in boards.memory_boards():
        href = boards.board_href(b)
        assert href.startswith(("goal3/#", "goal1/?code=", boards.MEMORY_DIR + "#")), href


# --------------------------------------------------------------------------- the pictures

CODES = {"surface3": ([9, 1, 3], 8), "surface5": ([25, 1, 5], 24), "surface7": ([49, 1, 7], 48),
         "color3": ([7, 1, 3], 6), "color5": ([19, 1, 5], 18), "color7": ([37, 1, 7], 36),
         "hgp58": ([58, 16, 3], 42)}


@pytest.mark.parametrize("key", sorted(CODES))
def test_a_picture_is_read_from_the_circuit_the_study_compiles(key):
    """`stored` raises unless the circuit's data qubits, checks and logical qubits are the code's own:
    the counts match the stored parameters, the checks commute, and n - rank = k."""
    nkd, checks = CODES[key]
    st = art.stored(key)
    assert list(st.nkd) == nkd and len(st.data) == nkd[0]
    assert len(st.checks) == checks and st.ions == nkd[0] + len({c[1] for c in st.checks})


def test_the_pictures_draw_every_check_of_their_code():
    surface = art.art_surface(3)
    assert surface.startswith("<svg") and "[[9,1,3]]" in surface
    colour = art.art_colour(3)
    assert "[[7,1,3]]" in colour
    bb = art.art_bb("bb72")
    assert "[[72,12,6]]" in bb
    hgp = art.art_hgp("hgp58")
    assert "[[58,16,3]]" in hgp
    assert art.art_repetition(5).startswith("<svg")
    for svg in (surface, colour, bb, hgp):
        assert 'role="img"' in svg and "aria-label=" in svg           # a picture says what it shows


def test_a_circuit_that_is_not_its_code_is_refused(tmp_path, monkeypatch):
    """The check is real: the same circuit under another code's parameters is not drawn."""
    import json
    import shutil
    src = art.CODES / "surface3_z"
    dst = tmp_path / "surface3_z"
    shutil.copytree(src, dst)
    meta = json.loads((dst / "meta.json").read_text(encoding="utf-8"))
    assert meta["nkd"] == [9, 1, 3]
    meta["nkd"] = [9, 2, 3]
    (dst / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    monkeypatch.setattr(art, "CODES", tmp_path)
    art.stored.cache_clear()
    try:
        with pytest.raises(ValueError, match=r"\[\[9,1\]\], not \[\[9,2\]\]"):
            art.stored("surface3")
    finally:
        art.stored.cache_clear()
