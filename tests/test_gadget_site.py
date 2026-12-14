"""qccd.academy/architecture/: the section's theme is the architecture of a fault-tolerant QCCD
computer at scale (qccd/gadget/site.py; the user, 2026-12-12).

* The front page is Architecture, a place of the bar of its own: the machine, what it is built
  from, what a designer decides, how a design is judged, and the designs measured; the places
  are a click away, on their own page, with every place the full-stack machines use.
* gadgets/, the address the front page had, sends the reader on; the pages below it keep theirs.
* A run is shown as holding only when what it computes is the .prog's and every check holds.
* With the pinned FormalRV clone present, the smallest run is built through the section's own
  builder, page and all.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from qccd.gadget import site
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


def _run(**over) -> dict:
    res = {"linked": 62, "qec_statements": 62,
           "concrete": {"instructions": 27, "makespan_ms": 311.7, "ions": 171, "refused": 0},
           "contract": {"checked": True, "passed": True, "contract": "CX", "branches": 64},
           "checks": {"places": {"passed": 13, "failed": []},
                      "machine_rules": {"passed": 25, "failed": [], "total": 25}},
           "abstract": {"runtime_ns": 268_500_000}}
    res.update(over)
    return {**site.FULLSTACK[0], "result": res}


def test_the_front_page_is_architecture(leaves, machines):
    page = site._landing({"cnot": _run()}, machines, town(leaves), {}, {})
    # a page of its own, under nothing: its title first, and no trail back to Break Crypto
    assert page.startswith("<h1>Architecture Design</h1>") and "Break Crypto" not in page
    for anchor in ("machine", "blocks", "decisions", "judged", "designs", "layers", "own"):
        assert page.count(f'id="{anchor}"') == 1, anchor
        assert anchor == "layers" or f'href="#{anchor}"' in page, anchor
    # the machine, counted off the floorplan itself
    assert "<b>21</b>places for ions" in page and "<b>63</b>junctions" in page and "<b>121</b>roads" in page
    assert "53 places (32 memories, 4 benches, 4 factories)" in page
    # the runs are evidence for a design: their pages are where they have always been
    assert 'href="../gadgets/fullstack/cnot/"' in page and "exactly CX in all 64 branches" in page
    assert "268.5 ms on its abstract machine" in page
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
    assert prose.audit(site._landing({"cnot": _run()}, machines, town(leaves), {}, {})) == []


def test_the_old_address_sends_the_reader_on():
    from qccd.site.build import PAGE, STYLE
    page = site.moved_page(PAGE, STYLE)
    assert '<meta http-equiv="refresh" content="0; url=../architecture/">' in page
    assert '<a href="../architecture/">Architecture Design</a>' in page
    assert site.HOME == "architecture" and site.SECTION == "gadgets"
    assert [site.part_of(s) for s in ("gadgets", "crypto")] == ["architecture", "crypto"]


def test_a_run_holds_only_when_it_computes_the_prog_and_every_check_holds():
    assert site.stack_ok(_run()["result"])
    assert not site.stack_ok(_run(contract={"passed": False, "why": "a frame was dropped"})["result"])
    bad = _run()["result"]
    bad["checks"]["composition_problems"] = 1
    assert not site.stack_ok(bad)
    assert "not shown: a frame was dropped" in site._landing(
        {"cnot": _run(contract={"passed": False, "why": "a frame was dropped"})}, {}, None, {}, {})


def test_the_places_page_has_every_place_the_full_stack_uses(leaves, machines, tmp_path):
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


def test_search_finds_the_runs_and_the_places_where_they_now_are():
    rows = site.index_entries()
    urls = {r["u"] for r in rows}
    assert "architecture/" in urls and "gadgets/places/" in urls and "gadgets/" not in urls
    # the section's own runs; the attacks are found under Break Crypto (tests/test_crypto.py)
    assert {f"gadgets/fullstack/{r['key']}/" for r in site.FULLSTACK if r['key'] not in site.CRYPTO_RUNS} <= urls
    assert not {f"gadgets/fullstack/{k}/" for k in site.CRYPTO_RUNS} & urls
    assert not [u for u in urls if u.startswith("gadgets/#")], "an anchor the landing no longer has"


def test_the_smallest_run_is_built_by_the_section(leaves, tmp_path):
    from qccd.fullstack import formalrv
    try:
        formalrv.check_pin()
    except formalrv.ToolchainError as e:
        pytest.skip(f"no pinned FormalRV clone: {e}")
    written = {}

    def put(rel, page, depth, active, app=False, extra=""):
        written[rel] = (depth, app)

    old = site.FULLSTACK
    site.FULLSTACK = tuple(s for s in old if s["key"] == "cnot")
    try:
        runs = site._build_fullstack(tmp_path / "gadgets", put, leaves=leaves,
                                     studio=tmp_path / "gadgets" / "studio", cache_dir=str(CACHE),
                                     log=lambda *a, **k: None, which="small")
    finally:
        site.FULLSTACK = old
    res = runs["cnot"]["result"]
    assert site.stack_ok(res) and res["linked"] == res["qec_statements"]
    assert written == {"gadgets/fullstack/cnot/index.html": (3, True)}
    page = (tmp_path / "gadgets" / "fullstack" / "cnot" / "index.html").read_text(encoding="utf-8")
    assert "cnot.prog" in page and str(tmp_path) not in page
    # the stages' scratch files are not published beside the page
    assert not list((tmp_path / "gadgets" / "fullstack" / "cnot").glob("*.qec"))
    assert json.dumps(res)  # a run's result is plain data
    # every layer's program in a column of its own, the line running now lit in each
    # (tests/test_gadget_columns.py says what that means)
    from test_gadget_columns import CHROME, NODE, _probe, check_columns
    if NODE and CHROME:
        out = _probe(tmp_path / "gadgets" / "fullstack" / "cnot")
        # the layers and, under them, the hardware instructions -- not the gadget program (the
        # user, 2026-10-29: it "should be concrete, detailed hardware instruction")
        check_columns(out, ["prog", "qppm", "qec", "hw"])
        assert "noleft" in out["app"]["cls"], "a full-stack run gives its columns the hierarchy's room"
        assert "noright" in out["app"]["cls"], "a full-stack run opens without the right-hand panel"
        # QEC's long statements get the room the logical program's short lines do not need
        w = {c["key"]: c["w"] for c in out["cols"]}
        assert w["qec"] > w["prog"] + 60, w
        lit = {c["key"]: c["lit"] for c in out["cols"]}
        assert "CX(0, 1)" in lit["prog"]
        assert "measure" in lit["qppm"] and "merge" in lit["qec"]
