"""The Break Crypto section (qccd/crypto): the catalogue, its records, and the page.

A compiled row says what its record says and opens a page the site writes; a projected row is a
published count at a compiled machine's rate and is refused on a machine it does not fit; a
published row is quoted with its source; every number says its kind and how it was made; every
control is declared for agents; the bar names the section and keeps the pages under it.  A second.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from qccd.crypto import catalogue as cg, diagram as dg, records, site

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
            assert "projection" in r.number("t_break").how
        if r.kind == "compiled":
            assert r.checks and not r.page.startswith("http")
            assert r.number("t_break").kind in ("concrete", "composed")


def test_a_compiled_row_says_what_its_record_says(cat):
    rows = {r.id: r for r in cat["rows"]}
    for rid in ("rsa2048-tiles", "rsa2048-gidney"):
        rec, r = cg.record(rid), rows[rid]
        assert r.page == rec["page"] and r.number("ions").value == rec["ions"]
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
    for rid in records.RUNS:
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
        assert r.page == tiles["page"]                       # it opens the machine it borrows
    with pytest.raises(ValueError, match="do not fit"):
        cg._projected("x", "secp256k1", "x", {"lq": tiles["logical_qubits"] + 1, "toffoli": 1, "cite": "x"}, tiles, rows["rsa2048-tiles"])


def test_the_run_records_are_the_runs_the_gadgets_section_builds():
    from qccd.gadget.site import FULLSTACK
    specs = {s["key"]: s for s in FULLSTACK}
    for rid, key in records.RUNS.items():
        rec = cg.record(rid)
        assert rec["title"] == specs[key]["title"] and rec["about"] == specs[key]["about"]
        assert rec["page"] == f"crypto/fullstack/{key}/"


def _run(key, **over):
    rec = cg.record({v: k for k, v in records.RUNS.items()}[key])
    views = re.search(r"each of ([\d,]+) views", rec["checks"])
    checks = {"places": {"passed": 13}}
    if views:
        checks["views"] = int(views.group(1).replace(",", ""))
    else:
        checks["machine_rules"] = {"passed": 25, "total": 25}
    res = {"concrete": {"makespan_ms": rec["makespan_s"] * 1000, "instructions": rec["instructions"]},
           "linked": rec["linked"], "qec_statements": rec["qec_statements"], "checks": checks}
    res["concrete"].update(over)
    return {"key": key, "title": rec["title"], "about": rec["about"], "result": res}


def test_a_build_whose_run_disagrees_with_its_record_stops():
    runs = {k: _run(k) for k in records.RUNS.values()}
    assert records.agree(runs) == []
    runs["shor15"] = _run("shor15", instructions=852)
    bad = records.agree(runs)
    assert len(bad) == 1 and "shor15.instructions" in bad[0]
    with pytest.raises(ValueError, match="no longer says what its page does"):
        site.build_section("unused", lambda *a, **k: None, runs=runs)


# --------------------------------------------------------------------------- the page

def test_the_headline_is_the_one_asked_for(body):
    assert f"<h1>{site.TITLE}</h1>" in body and site.TITLE == "Break Crypto"
    assert site.HEADLINE.startswith("Accurately assess the power and limitation of QCCD to break public-key encryption")
    assert f'<p class="bc-head">{site.HEADLINE}</p>' in body


def test_every_row_opens_a_page(cat, body):
    from qccd.gadget import rsa, rsa_gidney
    from qccd.gadget.site import CRYPTO, FULLSTACK, _algorithm_titles, section_of
    made = ({f"{CRYPTO}/{rsa.KEY}/", f"{CRYPTO}/{rsa_gidney.KEY}/"}
            | {f"{section_of('fullstack', s['key'])}/fullstack/{s['key']}/" for s in FULLSTACK}
            | {f"{section_of('algorithms', stem)}/algorithms/{stem}/" for stem, _ in _algorithm_titles()})
    for r in cat["rows"]:
        if r.kind == "published":
            assert f'<tr id="row-{r.id}"' in body and f'href="{r.page}"' in body
        else:
            assert r.page in made, r.page
            assert f'href="../{r.page}"' in body
            if r.kind == "compiled":                                    # an attack that is played: a page of this section
                assert r.page.startswith("crypto/"), r.page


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


def test_no_repository_path_is_on_the_page(body):
    from qccd.site import prose
    assert prose.audit(body) == []
    assert not re.search(r"\b(docs|qccd|tests|tools|out)/[\w/.-]+\.(md|py|mjs|json)\b", re.sub(r"<[^>]+>", " ", body))


def test_every_control_is_declared(cat):
    page = site._page("{body}", "", site.index_body(cat))
    used = set(re.findall(r'data-hint="([\w:-]+)"', page))
    assert used and used <= set(site.HINTS)


def test_the_page_is_ranked_and_drawn_as_the_hamiltonian_simulation_page_is(cat):
    from qccd.hamsim import site as hs
    page = site._page("{body}", "", site.index_body(cat))
    assert hs.RANK_JS in page and hs.CSS in site.CSS          # one table, one ranking script, for both sections
    assert 'class="hs bc"' in page


def test_the_search_index_names_the_section_its_schemes_and_its_keys(cat):
    es = site.index_entries()
    assert es[0] == {**es[0], "t": "Break Crypto", "u": "crypto/", "k": "page"}
    urls = {e["u"] for e in es}
    assert {f"crypto/#{s.id}" for s in cat["schemes"]} <= urls and {f"crypto/#{k.id}" for k in cat["keys"]} <= urls


# --------------------------------------------------------------------------- the bar and the pages under the section

def _bar():
    return (ROOT / "qccd" / "site" / "nav.html").read_text(encoding="utf-8")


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
    from qccd.site import build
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
    assert any(key == "board" for key, *_ in build.PARTS)               # still a part of the site of its own
    src = (ROOT / "qccd" / "site" / "build.py").read_text(encoding="utf-8")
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
    that in the Break Crypto page".  The attack pages are built by the gadget section, but none of
    its own pages lists or names them, its search rows do not find them, the leaderboard index has
    no card for them, and the bar marks them as Break Crypto's."""
    import re
    from qccd.gadget import site as gs
    from qccd.gadget.categories import CATEGORIES
    from qccd.site import boards
    word = re.compile(r"\bShor\b|shor15|RSA|rsa2048")
    assert {"shor15", "shor"} == set(gs.CRYPTO_RUNS) <= {r["key"] for r in gs.FULLSTACK}
    rows = gs.index_entries()
    assert not [r for r in rows if word.search(r["t"] + r["d"] + r["u"])]
    src = (ROOT / "qccd" / "gadget" / "site.py").read_text(encoding="utf-8")
    for fn in ("_landing", "_algorithms_page", "_places_page"):
        text = src[src.index(f"def {fn}("):]
        text = text[:text.index("\ndef ", 10)]
        assert not word.search(text), f"{fn} names an attack"
    assert not [c for c in CATEGORIES.values() if word.search(c["job"])]
    assert not [g for g in boards.GOALS if word.search(" ".join(g))]
    for doc in ("GADGETS.md", "tsir.md"):                               # the docs that are pages of the site
        assert not word.search((ROOT / "docs" / doc).read_text(encoding="utf-8")), doc
    # the attack pages are Break Crypto's: written under crypto/, marked so in the bar, opened by its rows and search rows
    assert [gs.section_of("fullstack", k) for k in ("shor15", "shor", "cnot")] == ["crypto", "crypto", "gadgets"]
    assert [gs.section_of("algorithms", k) for k in ("shor15", "ghz3")] == ["crypto", "gadgets"]
    assert 'put(f"{sect}/fullstack/{spec[\'key\']}/index.html", page, 3, part_of(sect), app=True)' in src
    assert 'put(f"{sect}/algorithms/{f.stem}/index.html", page, 3, part_of(sect), app=True)' in src
    assert [gs.part_of(s) for s in ("crypto", "gadgets")] == ["crypto", "architecture"]
    for mod in ("rsa", "rsa_gidney"):
        text = (ROOT / "qccd" / "gadget" / f"{mod}.py").read_text(encoding="utf-8")
        assert 'put(f"{CRYPTO}/{KEY}/index.html"' in text and "SECTION" not in text and "def index_entry" not in text
    found = {e["u"] for e in site.index_entries()}
    assert {"crypto/fullstack/shor15/", "crypto/fullstack/shor/", "crypto/algorithms/shor15/",
            "crypto/rsa2048/", "crypto/rsa2048/gidney/"} <= found
    assert not [u for u in found if u.startswith("gadgets/")]


def test_the_town_program_has_its_record_and_a_build_that_disagrees_stops():
    rec = cg.record("shor15-town")
    row = next(r for r in cg.catalogue()["rows"] if r.id == "shor15-town")
    assert row.key == "factor-15" and row.page == rec["page"] == "crypto/algorithms/shor15/"
    assert row.number("t_break").shown == rec["time"] and row.number("ops").value == rec["ops"]
    assert records.ALGS == {"shor15-town": "shor15"}

    class Ins:
        def __init__(self, kind):
            self.kind = kind

    class Alg:
        title = "x"
        instructions = [Ins("inject")] * rec["magic"] + [Ins("cx")] * (rec["written"] - rec["magic"])

    res = {"algorithm": Alg, "stats": {"makespan_ms": rec["makespan_s"] * 1000, "events": rec["ops"], "blocks": rec["blocks"]},
           "rules": {"passed": list(range(25)), "rules": list(range(25))},
           "signoff": {"passed": None}, "compositional": {"passed": True}}
    assert records.agree({}, {"shor15": res}) == []
    res["stats"]["events"] += 1
    assert any("shor15-town.ops" in b for b in records.agree({}, {"shor15": res}))


def test_the_attack_pages_say_they_are_break_cryptos():
    from qccd.gadget import site as gs
    # Architecture is a page of its own (the user, 2026-12-12): it does not say it is under Break Crypto
    assert "Break Crypto" not in gs._landing({}, {}, None, {}, {})
    for mod, up in (("rsa", "../"), ("rsa_gidney", "../../")):       # crypto/rsa2048/ and crypto/rsa2048/gidney/
        text = (ROOT / "qccd" / "gadget" / f"{mod}.py").read_text(encoding="utf-8")
        assert f'<a href="{up}#rsa-2048">Break Crypto</a>' in text
    # a place that an attack uses is watched at work on the attack's own page
    assert 'home = "../" if stem not in CRYPTO_ALGS else f"../../{CRYPTO}/"' in (ROOT / "qccd" / "gadget" / "site.py").read_text(encoding="utf-8")
