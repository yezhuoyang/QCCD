"""The Break Crypto section (qccd/crypto): the catalogue, its records, and the page.

A compiled row says what its record says; a projected row is a published count at a compiled
machine's rate and is refused on a machine it does not fit; a published row is quoted with its
source and opens its paper.  The compiler behind the compiled rows and the pages that played them
were removed on 2026-12-16: those rows open no page, and the page says so; every number says its kind and how it was made; every
control is declared for agents; the bar names the section and keeps the pages under it.  A second.
"""
from __future__ import annotations

import html
import json
import re
from pathlib import Path

import pytest

pytest.importorskip("numpy")

from qccd.crypto import catalogue as cg
from qccd.site import crypto as site, crypto_diagram as dg

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def cat():
    return cg.catalogue()


@pytest.fixture(scope="module")
def body(cat):
    return site.index_body(cat)


# --------------------------------------------------------------------------- the catalogue

def test_every_scheme_asked_for_is_there_and_lwe_is_the_future(cat):
    assert [s.id for s in cat["schemes"]] == ["rsa", "ecc", "bitcoin", "lwe"]
    future = [s.id for s in cat["schemes"] if s.future]
    assert future == ["lwe"]
    assert not any(k.scheme == "lwe" for k in cat["keys"])          # nothing ranked, nothing estimated
    for s in cat["schemes"]:
        if not s.future:
            assert any(k.scheme == s.id for k in cat["keys"]), s.id


def test_every_key_has_its_own_leaderboard(cat, body):
    for k in cat["keys"]:
        assert any(r.key == k.id for r in cat["rows"]), k.id
        assert body.count(f'<div class="hs-inst" id="{k.id}">') == 1


def test_every_number_says_its_kind_and_how(cat):
    for r in cat["rows"]:
        for n in r.numbers:
            assert n.kind in cg.KINDS
            if n.better:
                assert n.how, f"{r.id}: {n.id} ranks a board but does not say how it was made"


def test_a_row_is_no_more_concrete_than_how_it_was_made(cat):
    for r in cat["rows"]:
        kinds = {n.kind for n in r.numbers}
        if r.kind == "published":
            assert kinds <= {"quoted", "composed"} and r.page.startswith("https://arxiv.org/abs/"), r.id
            assert r.hardware != "QCCD"
        if r.kind == "projected":
            assert "concrete" not in kinds, r.id            # nothing of a projection was compiled
            assert r.number("t_break").shown.startswith("≤")   # an upper bound of the count, so of the time
            assert "projection" in r.number("t_break").how and r.page == ""
        if r.kind == "compiled":
            assert r.checks and r.page == ""
            assert r.number("t_break").kind in ("concrete", "composed")


def test_a_compiled_row_says_what_its_record_says(cat):
    rows = {r.id: r for r in cat["rows"]}
    for rid in ("rsa2048-tiles", "rsa2048-gidney"):
        rec, r = cg.record(rid), rows[rid]
        assert "page" not in rec and r.number("ions").value == rec["ions"]
        assert r.number("t_part").value == rec["prime_s"]
        assert r.number("toffoli").value == rec["t_per_prime"] // rec["t_per_ccz"] * rec["primes"]
        assert rec["t_per_prime"] % rec["t_per_ccz"] == 0
        assert rec["programs"]["pass"] == rec["programs"]["compiled"]     # every compiled program passes
    # the two compilations run the same program: the same magic states, the same logical qubits
    assert rows["rsa2048-tiles"].number("toffoli").value == rows["rsa2048-gidney"].number("toffoli").value
    assert rows["rsa2048-tiles"].number("lq").value == rows["rsa2048-gidney"].number("lq").value
    # the times are the ones the two pages print
    t = cg.record("rsa2048-tiles")
    assert rows["rsa2048-tiles"].number("t_run").value == t["primes"] * t["prime_s"] + t["rest_s"]
    assert rows["rsa2048-tiles"].number("t_run").shown == "21.56 years"
    assert rows["rsa2048-gidney"].number("t_run").value == cg.record("rsa2048-gidney")["program_s"]
    assert rows["rsa2048-gidney"].number("t_run").shown == "29.48 years"
    # one run is not one key: the paper expects 9.2 runs, and the ranked time says so
    for rid in ("rsa2048-tiles", "rsa2048-gidney"):
        r = rows[rid]
        assert r.number("runs").kind == "quoted" and r.number("runs").value == cg.RSA2048_RUNS == 9.2
        assert r.number("t_break").value == pytest.approx(9.2 * r.number("t_run").value)
        assert r.number("t_break").kind == "composed" and "9.2 runs" in r.number("t_break").how
        assert "6.5 billion" in r.number("toffoli").how          # the paper's count, and why ours differs
    assert rows["rsa2048-gidney"].number("t_break").shown == "271.21 years"
    for rid in ("shor15", "shor-formalrv"):
        rec, r = cg.record(rid), rows[rid]
        assert r.number("t_break").shown == rec["time"] and r.number("instructions").value == rec["instructions"]


def test_a_projection_is_the_count_over_the_machines_rate_and_must_fit(cat):
    tiles = cg.record("rsa2048-tiles")
    rate = (tiles["t_per_prime"] // tiles["t_per_ccz"]) / tiles["prime_s"]
    rows = {r.id: r for r in cat["rows"]}
    for rid, src in (("secp256k1-fast-tiles", cg.COUNTS["secp256k1-fast"]), ("secp256k1-narrow-tiles", cg.COUNTS["secp256k1-narrow"])):
        r = rows[rid]
        assert r.number("t_break").value == pytest.approx(src["toffoli"] / rate)
        assert r.number("blocks").value == pytest.approx(r.number("t_break").value / cg.BLOCK_S)
        assert src["lq"] <= tiles["logical_qubits"]
    with pytest.raises(ValueError, match="do not fit"):
        cg._projected("x", "secp256k1", "x", {"lq": tiles["logical_qubits"] + 1, "toffoli": 1, "cite": "x"}, tiles)


# --------------------------------------------------------------------------- the page

def test_the_headline_is_the_one_asked_for(body):
    assert f"<h1>{site.TITLE}</h1>" in body and site.TITLE == "Break Crypto"
    assert site.HEADLINE.startswith("Accurately assess the power and limitation of QCCD to break public-key encryption")
    assert f'<p class="bc-head">{site.HEADLINE}</p>' in body


def test_only_a_published_row_opens_a_page(cat, body):
    for r in cat["rows"]:
        row = body[body.index(f'<tr id="row-{r.id}"'):]
        row = row[:row.index("</tr>")]
        if r.kind == "published":
            assert f'href="{r.page}"' in row
        else:
            assert r.page == "" and "href=" not in row, r.id
    # the pages that played the attacks were removed: nothing links into them, and the page says so
    assert not re.search(r'href="[^"#]*(rsa2048/|fullstack/|algorithms/shor15|architecture/#layers)', body)
    assert html.escape(cg.RETIRED) in body


def test_the_board_ranks_by_every_rankable_number(cat, body):
    for r in cat["rows"]:
        for n in r.numbers:
            if n.better and n.value is not None:
                assert f'<option value="{n.id}"' in body
                assert f'data-{n.id}="{n.value!r}"' in body


def test_the_chart_marks_every_row_that_has_a_time_and_a_size(cat):
    pts = dg.points(cat, site.scale_point())
    both = [r for r in cat["rows"] if r.number("t_break") and r.number("ions")]
    assert {p["id"] for p in pts} == {r.id for r in both} | {"hamsim"}
    svg = dg.chart(pts)
    assert svg.count('class="bc-pt"') == len(pts)
    for p in pts:
        assert f'href="{p["href"]}"' in svg
    # a colour is its scheme's, whatever is plotted; three hues at most on a scatter
    assert set(dg.SCHEME_HEX) == {"rsa", "ecc", "bitcoin"} and len(set(dg.SCHEME_HEX.values())) == 3
    # no label leaves the plot or names a mark that is not there
    assert set(dg._LABEL) >= {p["id"] for p in pts}


def test_the_scale_is_read_from_the_hamiltonian_simulation_record():
    sc = site.scale_point()
    rec = json.loads((ROOT / "qccd" / "hamsim" / "points" / "cyclone126_n2.json").read_text(encoding="utf-8"))
    assert sc["ions"] == rec["ions"] and sc["s"] == rec["T_ms"] / 1000


def test_one_attack_is_drawn_layer_by_layer(cat, body):
    steps = dg.steps(cat)
    assert steps.count('class="bc-step"') == 6 and steps.count("<svg") == 6
    few = cg.summary(cat)["fewest"]
    assert few.id == "rsa2048-gidney" and f"{few.number('ions').value:,} ions" in steps and few.number("t_run").shown + " a run" in steps
    # a card goes to the key, to the row it draws, or to the places the machine is built from
    assert set(re.findall(r'class="bc-step" href="([^"]+)"', steps)) == {"#rsa-2048", "#row-rsa2048-gidney", "__ROOT__gadgets/places/"}


def test_no_repository_path_is_on_the_page(body):
    from qccd.site import prose
    assert prose.audit(body) == []
    assert not re.search(r"\b(docs|qccd|tests|tools|out)/[\w/.-]+\.(md|py|mjs|json)\b", re.sub(r"<[^>]+>", " ", body))


def test_every_control_is_declared(cat):
    page = site._page(site.index_body(cat))
    used = set(re.findall(r'data-hint="([\w:-]+)"', page))
    assert used and used <= set(site.HINTS)


def test_the_page_is_ranked_and_drawn_as_the_hamiltonian_simulation_page_is(cat):
    from qccd.site import hamsim as hs
    page = site._page(site.index_body(cat))
    assert hs.RANK_JS in page and hs.CSS in site.CSS          # one table, one ranking script, for both sections
    assert 'class="hs bc"' in page


def test_the_search_index_names_the_section_its_schemes_and_its_keys(cat):
    es = site.index_entries()
    assert es[0] == {**es[0], "t": "Break Crypto", "u": "crypto/", "k": "page"}
    urls = {e["u"] for e in es}
    assert {f"crypto/#{s.id}" for s in cat["schemes"]} <= urls and {f"crypto/#{k.id}" for k in cat["keys"]} <= urls
    assert all(u == "crypto/" or u.startswith("crypto/#") for u in urls)      # the one page, and places on it


# --------------------------------------------------------------------------- the bar and the pages under the section

def _bar():
    shell = ROOT / "qccd" / "site" / "shell"
    return "".join((shell / name).read_text(encoding="utf-8") for name in ("bar.html", "bar.js"))


def _menu(nav: str, hint: str) -> str:
    menu = nav[nav.index(f'data-hint="{hint}"'):]
    return menu[:menu.index("</span></span>")]


def test_the_bar_names_the_section_and_architecture_beside_it():
    """The user, 2026-12-12: the page that was under Break Crypto is Architecture, a page of its own
    (2026-12-14: named Architecture Design, and like Break Crypto a line of the Research menu)."""
    nav = _bar()
    # Break Crypto is a line of the Research menu (the user, 2026-12-14), still declared for agents
    assert '<a href="__ROOT__crypto/" data-part="crypto" role="menuitem" data-hint="site:crypto">Break Crypto<small>' \
        in _menu(nav, "site:research")
    assert ('<a href="__ROOT__architecture/" data-part="architecture" role="menuitem" data-hint="site:architecture">'
            'Architecture Design<small>') in _menu(nav, "site:research")
    # what was Gadgets, then The full stack, is in no menu and under no other place of the bar
    assert 'data-part="gadgets"' not in nav and ">Gadgets</a>" not in nav and "The full stack" not in nav
    assert nav.count('data-part="architecture"') == 1 and nav.count('data-part="crypto"') == 1
    assert "'site:crypto'" in nav and "'site:architecture'" in nav   # both are declared for agents
    # every menu of the bar is wired, not only the first
    assert "nav.querySelectorAll('.sn-menu')" in nav


def test_the_leaderboard_is_its_own_entry_of_the_bar():
    """The user, 2026-12-10: "Please don't put Leaderboard in Break Crypto"."""
    from qccd.site import homepage
    nav = _bar()
    # QEC (Co-Design Research until 2026-12-14) is for signed-in readers (the user, 2026-12-12), so the bar's
    # own text does not name it: the accounts service gives a signed-in reader the link, as a line of the
    # Research menu, or as a place of the bar of its own on a page whose bar has no such menu
    from qccd.site import comments_api as capi
    assert 'data-part="board"' not in nav and "Co-Design Research" not in nav and ">QEC<" not in nav
    link, = [x for x in capi.MEMBER_LINKS if x["href"] == "/board/"]
    assert link["title"] == "QEC" and link["part"] == "board"
    assert f'class="sn-mbtn" href="__ROOT__research/" data-part="{link["menu"]}"' in nav
    assert f'data-part="{link["bar"]}"' in nav and f'data-part="{link["bar"]}"' not in _menu(nav, "site:learn")
    assert any(key == "board" for key, *_ in homepage.PARTS)               # still a part of the site of its own
    src = (ROOT / "qccd" / "site" / "boardindex.py").read_text(encoding="utf-8")
    assert "Break Crypto</a> &rsaquo; the leaderboards" not in src       # no breadcrumb puts it under the section
    body = site.index_body(cg.catalogue())
    assert "board/" not in body, "Break Crypto lists or links the leaderboards"


def test_agentic_design_is_under_learn_and_distributed_computation_is_in_the_bar():
    """The user, 2026-12-10: Agentic Design moves into Learn; Distributed Computation is permanent
    (since 2026-12-14 as a line of the bar's Research menu)."""
    nav = _bar()
    assert 'data-part="agentic" role="menuitem">Agentic Design<small>' in _menu(nav, "site:learn")
    assert nav.count('data-part="agentic"') == 1
    assert '<a href="__ROOT__distributed/" data-part="distributed" role="menuitem">Distributed Computation<small>' \
        in _menu(nav, "site:research")


def test_shor_is_only_on_break_crypto():
    """The user, 2026-12-10: "delete anything relevant with Shor in any other page: we only keep
    that in the Break Crypto page".  No page of the gadget section lists or names an attack, its
    search rows do not find one, and the leaderboard index has no card for one."""
    import re
    from qccd.site import gadgets as gs
    from qccd.gadget.categories import CATEGORIES
    from qccd.site import boards
    word = re.compile(r"\bShor\b|shor15|RSA|rsa2048")
    rows = gs.index_entries()
    assert not [r for r in rows if word.search(r["t"] + r["d"] + r["u"])]
    src = Path(gs.__file__).read_text(encoding="utf-8")
    for fn in ("_landing", "_algorithms_page", "_places_page"):
        text = src[src.index(f"def {fn}("):]
        text = text[:text.index("\ndef ", 10)]
        assert not word.search(text), f"{fn} names an attack"
    assert not [c for c in CATEGORIES.values() if word.search(c["job"])]
    assert not [g for g in boards.GOALS if word.search(" ".join(g))]
    for doc in ("GADGETS.md", "tsir.md"):                               # the docs that are pages of the site
        assert not word.search((ROOT / "docs" / doc).read_text(encoding="utf-8")), doc
    found = {e["u"] for e in site.index_entries()}
    assert not [u for u in found if u.startswith("gadgets/")]


def test_architecture_does_not_say_it_is_under_break_crypto():
    from qccd.site import gadgets as gs
    # Architecture is a page of its own (the user, 2026-12-12)
    assert "Break Crypto" not in gs._landing({}, None, {}, {})
