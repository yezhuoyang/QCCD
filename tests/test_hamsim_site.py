"""The Fault-tolerant Hamiltonian Simulation section (qccd/site/hamsim.py, docs/hamsim.md L7).

What a visitor reads holds only published co-designs; a form is shown only with a checked entry;
an entry whose check fails is refused, not listed; every number says its kind and how it was
made; every control the section adds is declared for agents.  A second or two."""
from __future__ import annotations

import dataclasses
import json
import re
import tarfile

import pytest

from qccd.hamsim import catalogue as cg, machine as mc
from qccd.site import hamsim as site
from qccd.site import access
from qccd.viz import linked
from qccd.viz.notes import publishable
from qccd.viz.render import evaluation_view

ROOT = cg.ROOT


@pytest.fixture(scope="module")
def public():
    return cg.catalogue(private=False)


def test_the_published_catalogue_has_no_unpublished_entry(public):
    assert public["entries"] and not public["refused"]
    assert all(j.entry.restricted is None for j in public["entries"])
    assert all(j.ok for j in public["entries"])


def test_every_form_shown_has_a_checked_entry(public):
    for f in public["forms"]:
        assert any(j.instance.form == f.id and j.ok for j in public["entries"]), f.id
    for i in public["instances"]:
        assert any(j.instance.id == i.id for j in public["entries"]), i.id


def test_an_entry_that_fails_a_check_is_refused_and_its_board_hidden(monkeypatch):
    """Put both spins of every bond in one block: no layer is transversal any more."""
    # (an entry without program texts is judged from its Python encoding, as before they existed)
    broken = dataclasses.replace(cg.ENTRIES[0], id="broken", instance="xxx-ring-6", lq=None, qec=None,
                                 encoding=lambda c, s: (0, 3 * c + s // 2))
    lonely = cg.Instance("lonely", "heisenberg", "only a broken entry", lambda: cg.hm.heisenberg_ring(4))
    lonely_entry = dataclasses.replace(broken, id="broken-lonely", instance="lonely")
    monkeypatch.setattr(cg, "ENTRIES", [*cg.ENTRIES, broken, lonely_entry])
    monkeypatch.setattr(cg, "INSTANCES", [*cg.INSTANCES, lonely])
    cat = cg.catalogue(private=False)
    refused = {j.entry.id: j for j in cat["refused"]}
    assert set(refused) == {"broken", "broken-lonely"}
    assert any(c.layer == "L2 logical program" and not c.ok for c in refused["broken"].checks)
    assert "lonely" not in {i.id for i in cat["instances"]}
    body = site.index_body(cat)
    assert "broken" not in body and "only a broken entry" not in body


def test_every_number_says_its_kind_and_how(public):
    for j in public["entries"]:
        for n in j.numbers:
            assert n.kind in cg.KINDS
            if n.better:
                assert n.how, f"{j.entry.id}: {n.id} ranks a board but does not say how it was made"
        assert any(n.kind == "quoted" for n in j.numbers)   # the STAR fit is the paper's, and says so


def test_the_visitor_index_links_only_published_pages(public):
    body = site.index_body(public)
    links = re.findall(r'href="([^"]+)"', body)
    assert links and all(not l.startswith(site.MEMBER_DIR + "/") for l in links)
    assert 'class="hs-tag">members<' not in body
    assert f"<h1>{site.TITLE}</h1>" in body
    # no repository path on a page (tests/site.mjs refuses one)
    assert not re.search(r"\b(docs|qccd|tests)/[\w/.-]+\.(md|py|mjs)\b", body)


def test_the_unpublished_pages_are_guarded():
    """The user, 2026-12-25: the unpublished co-designs are for a few named readers, so being a
    member is not enough.  Their pages ask for the permission `hamsim`, and so does the full
    index; a visitor and a member without it are both served the public index."""
    assert access.GRANTED["hamsim"] == (f"hamsim/{site.MEMBER_DIR}/",)
    assert access.guard_of(f"hamsim/{site.MEMBER_DIR}/x.studio.html") == "hamsim"
    assert not [p for p in access.MEMBERS if p.startswith("hamsim/")]
    conf = (ROOT / "qccd" / "site" / "deploy" / "nginx-access.conf").read_text(encoding="utf-8")
    for loc in ("location = /hamsim/ {", "location = /hamsim/index.html {"):
        block = conf[conf.index(loc):conf.index("}", conf.index(loc))]
        assert "auth_request /_authz_hamsim;" in block and "_authz_member" not in block
        assert "error_page 401 403 = /hamsim/index.public.html;" in block


def test_the_search_index_names_only_published_pages():
    for e in site.index_entries():
        assert not e["u"].startswith(f"hamsim/{site.MEMBER_DIR}/")


def test_the_top_menu_names_the_section_as_asked():
    nav = (ROOT / "qccd" / "site" / "shell" / "bar.html").read_text(encoding="utf-8")
    # the name as asked, as a line of the Research menu (the user, 2026-12-14)
    assert '<a href="__ROOT__hamsim/" data-part="hamsim" role="menuitem">Fault-tolerant Hamiltonian Simulation<small>' in nav


def test_every_control_is_declared(public):
    page = site._page(site.TITLE, site.index_body(public))
    used = set(re.findall(r'data-hint="([\w:-]+)"', page))
    assert used and used <= set(site.HINTS)


def test_the_board_ranks_by_every_rankable_number(public):
    """The reader picks the ranking: every number with a direction is offered, and every row
    carries it."""
    body = site.index_body(public)
    for j in public["entries"]:
        for n in j.numbers:
            if n.better:
                assert f'<option value="{n.id}"' in body
                if isinstance(n.value, (int, float)):
                    assert f'data-{n.id}="{n.value!r}"' in body


def test_every_listed_entry_runs_on_a_machine_with_its_page(public):
    """Every result opens its animation: a compiled record that passes its family's rules, and
    the board's link to its design page."""
    from qccd.hamsim import machine as mc
    body = site.index_body(public)
    for j in public["entries"]:
        fam, name = j.entry.machine
        rec = mc.record(name, private=False)
        assert rec and rec["family"] == fam and not rec["rules_failed"]
        assert any(c.layer == "L5 machine" and c.ok for c in j.checks)
        if j.entry.runs == "step":
            assert rec["what"] == "step" and j.number("t_step").value == rec["T_ms"] / 1000.0 and j.number("t_round") is None
        else:
            assert j.number("t_round").value == rec["T_ms"] / rec["rounds"]
        assert f'href="{site.PUBLIC_DIR}/{j.entry.id}.studio.html"' in body


def test_a_whole_step_is_kept_with_its_record(public):
    """Without it the website compiles the step again, for more than twenty minutes."""
    for j in public["entries"]:
        if j.entry.runs != "step":
            continue
        name = j.entry.machine[1]
        with tarfile.open(mc.kept(name, False)) as tar:
            first = tar.next()
            circuit = tar.extractfile(first).read().decode("utf-8")
        assert first.name == "circuit.qasm"
        assert mc.circuit_digest(circuit) == mc.record(name, False)["circuit_sha256"]


def test_a_page_carries_the_verdicts_and_the_evaluation_of_what_it_shows(public, tmp_path, monkeypatch):
    j = next(j for j in public["entries"] if not mc.kept(j.entry.machine[1], False).exists())
    name = j.entry.machine[1]
    record, work = mc.record(name, False), tmp_path / "work" / name
    monkeypatch.setattr(mc, "RECORDS", tmp_path / "points")
    monkeypatch.setattr(mc, "work_dir", lambda name, private: work)
    mc.save_record(record, False)
    ((_, text),) = site.studio_pages(j, tmp_path / "site")
    page = json.loads(linked.read(text).blob)
    arch, prog, _, model, _, judged, _ = mc._judged(work, record["family"], record.get("rule_set"))
    assert page["evaluation"] == json.loads(json.dumps(evaluation_view(publishable(arch), prog, model)))
    assert page["ruleset"]["results"] == json.loads(json.dumps(judged.to_json()["rules"]))


@pytest.mark.parametrize("kept_ms", [1.0, None])
def test_a_page_compiled_again_is_checked_against_the_committed_record(public, tmp_path, monkeypatch, kept_ms):
    """The website's own compile never replaces the record: one that disagrees is refused."""
    j = next(j for j in public["entries"] if not mc.kept(j.entry.machine[1], False).exists())
    name = j.entry.machine[1]
    record = mc.record(name, False)
    if kept_ms is not None:
        record["T_ms"] = kept_ms
    monkeypatch.setattr(mc, "RECORDS", tmp_path / "points")
    monkeypatch.setattr(mc, "work_dir", lambda name, private: tmp_path / "work" / name)
    before = mc.save_record(record, False).read_bytes()
    if kept_ms is not None:
        with pytest.raises(ValueError, match="disagrees with its record"):
            list(site.studio_pages(j, tmp_path / "site"))
    else:
        ((address, text),) = site.studio_pages(j, tmp_path / "site")
        assert address == site._studio(j) and "<title>" in text
    assert (tmp_path / "points" / f"{name}.json").read_bytes() == before


def test_a_programme_is_kept_and_restored_whole(tmp_path, monkeypatch):
    monkeypatch.setattr(mc, "RECORDS", tmp_path / "points")
    work = tmp_path / "work"
    work.mkdir()
    for file in mc.PROGRAMME:
        (work / file).write_text(json.dumps({"file": file}), encoding="utf-8")
    assert not mc.restore("p", False, tmp_path / "again")
    mc.save_record({"point": "p", "T_ms": 1.0}, False)
    first = mc.keep(work, "p", False).read_bytes()
    assert mc.restore("p", False, tmp_path / "again")
    assert {f.name: f.read_bytes() for f in (tmp_path / "again").iterdir() if f.name != "result.json"} == {
        f.name: f.read_bytes() for f in work.iterdir()}
    assert json.loads((tmp_path / "again" / "result.json").read_text(encoding="utf-8")) == {"point": "p", "T_ms": 1.0}
    (work / "prog.qcert.json").write_text(json.dumps(
        {"file": "prog.qcert.json", "meta": {"prov": {"root": "C:\\somebody\\QCCD", "sites": []}}}), encoding="utf-8")
    assert mc.keep(work, "p", False).read_bytes() != first
    mc.restore("p", False, tmp_path / "again")
    assert "somebody" not in (tmp_path / "again" / "prog.qcert.json").read_text(encoding="utf-8")


def test_an_entry_without_a_compiled_machine_is_not_listed(monkeypatch):
    unbuilt = dataclasses.replace(cg.ENTRIES[0], id="unbuilt", machine=("Cyclone", "no_such_point"))
    monkeypatch.setattr(cg, "ENTRIES", [*cg.ENTRIES, unbuilt])
    cat = cg.catalogue(private=False)
    assert "unbuilt" in {j.entry.id for j in cat["refused"]}


def test_every_row_that_opens_a_design_page_can_be_put_side_by_side(public):
    """Each such link names its page, its row and what the page plays, and the page ends with the picker."""
    page = site._page(site.TITLE, site.index_body(public))
    links = re.findall(r'<a href="([em]/[^"]+\.studio\.html)"([^>]*)>', page)
    assert links
    for href, rest in links:
        assert f'data-compare-page="{href}"' in rest and 'data-compare-name="' in rest and 'data-compare-group="' in rest, href
    assert page.count('<script src="../battle/pick.js"></script>') == 1
    assert site.offer_compare(page) == page                         # said once, however often it is asked


def test_a_round_and_a_piece_of_a_step_are_different_tasks():
    assert site._task("m/chain3x13-ring-18.studio.html") == site._task("e/torus6x6-bc42-star.studio.html")
    a, b, c = (site._task(f"m/{n}.studio.html") for n in ("x-seg-0000", "x-seg-0001", "y-seg-0000"))
    assert a == b != c and a != site._task("m/x.studio.html")
