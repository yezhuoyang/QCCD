"""The website is a list of sections, each built alone (qccd/site/sections/).

`python -m qccd site --only NAME` builds one, and the pull-request check builds them side by side on
several machines; so a section must not need another one, and none may be left out.
"""

from __future__ import annotations

import json
from concurrent.futures import Future
from pathlib import Path

import pytest

from qccd.site import debugpage, sections
from qccd.site.sections import board, home
from qccd.site.sections.site import MARKER, Site

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "site.yml"


def _names(text: str) -> list[str]:
    return [line.split(":", 1)[1].strip().strip("'\"") for line in text.splitlines()
            if line.strip().startswith(("sections:", "- sections:"))]


def test_every_section_is_built_once_in_the_pull_request_check():
    """A section left out of the workflow would never be built there; `debug` lists the others'
    pages, so it is built where all of them have been brought together."""
    groups = [g.split(",") for g in _names(WORKFLOW.read_text(encoding="utf-8"))]
    built = [name for g in groups for name in g]
    assert sorted(built) == sorted(s.name for s in sections.SECTIONS if s.name != "debug")
    assert "--only debug" in WORKFLOW.read_text(encoding="utf-8")
    assert sections.SECTIONS[-1].name == "debug"


def test_sections_are_chosen_by_name_and_built_in_the_sites_order():
    assert sections.chosen(None) == sections.SECTIONS
    assert [s.name for s in sections.chosen(["crypto", "home"])] == ["home", "crypto"]
    for wrong in (["cryto"], []):
        with pytest.raises(SystemExit, match="no such section"):
            sections.chosen(wrong)


@pytest.fixture
def two(monkeypatch):
    """A site of two sections that write one file each."""
    def writes(name):
        return sections.Section(name, name, lambda site: site.write(f"{name}/index.html", name))
    monkeypatch.setattr(sections, "SECTIONS", (writes("a"), writes("b")))
    monkeypatch.setattr(Site, "index", [])


def test_one_section_is_written_over_a_site_and_the_whole_site_starts_empty(two, tmp_path):
    out = tmp_path / "site"
    sections.build(out)
    (out / "a" / "index.html").write_text("mine", encoding="utf-8")
    (out / "old.html").write_text("left over", encoding="utf-8")
    sections.build(out, ["b"])
    assert (out / "a" / "index.html").read_text(encoding="utf-8") == "mine" and (out / "old.html").exists()
    sections.build(out)
    assert (out / "a" / "index.html").read_text(encoding="utf-8") == "a" and not (out / "old.html").exists()


@pytest.mark.parametrize("only", [None, ["a"]])
def test_a_folder_the_build_did_not_write_is_left_alone(two, tmp_path, only):
    (tmp_path / "thesis.txt").write_text("years of work", encoding="utf-8")
    with pytest.raises(SystemExit, match="refusing"):
        sections.build(tmp_path, only)
    assert [p.name for p in tmp_path.iterdir()] == ["thesis.txt"] and not (tmp_path / MARKER).exists()


def test_the_debugger_offers_the_studio_pages_that_are_in_the_folder(tmp_path):
    """They are read from the folder, so it does not matter which machine or which day wrote them."""
    studio = "<html><head><title>{}</title></head><body>" + debugpage.STUDIO_MARK + "{{}}</script></body></html>"
    for rel, page in {"board/x/one.html": debugpage.with_loader(studio.format("One")),
                      "two.html": debugpage.with_loader(studio.format("Two")),
                      "people/index.html": "<html><head><title>People</title></head><body></body></html>",
                      "debug/index.html": debugpage.with_loader(studio.format("Debug")),
                      "battle/index.html": debugpage.with_loader(studio.format("Side by side"))}.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(page, encoding="utf-8")
    assert debugpage.studio_pages(tmp_path) == [("board/x/one.html", "One"), ("two.html", "Two")]


def test_a_board_is_published_with_its_zips_and_without_its_unpublished_entries(
        section_pages, monkeypatch, capsys, tmp_path):
    """The public board lists the published rows and links a zip for each, the disqualified ones too;
    the whole board goes only under the area its permission guards."""
    def rows(*keys):
        return [{"key": k, "status": "ok", "page": f"{k}.studio.html"} for k in keys]
    seed = tmp_path / "seed"
    seed.mkdir()
    t = {"id": "toy", "title": "Toy", "seed_dir": seed, "restricted": ["hamsim/m"], "rows": rows("fast", "slow"),
         "disqualified": rows("broken"), "all_rows": rows("fast", "slow", "broken", "secret")}
    drawn = {}
    for r in t["all_rows"]:
        drawn["toy", r["key"]] = page = Future()
        page.set_result(f"<html><head></head><body>{r['key']}</body></html>")
    zipped = {}

    def write_board(task, listed, folder, **kw):
        zipped[folder.relative_to(tmp_path).as_posix()] = [r["key"] for r in listed]
        return {"built": 1, "bytes": 0, "missing": ["lost-one"], "failed": []}
    monkeypatch.setattr(board.repro, "write_board", write_board)
    monkeypatch.setattr(board, "REPO", tmp_path)
    monkeypatch.setattr(board, "_chart", lambda task, listed: "<html><head></head><body>"
                        + " ".join(r["key"] for r in listed) + "</body></html>")
    public, whole = "board/toy", "hamsim/m/toy"
    shown = section_pages(lambda site: board.restricted_board(site, t, drawn))
    assert {p["active"] for p in shown.values()} == {"hamsim/m"} and f"{whole}/secret.studio.html" in shown
    assert "fast slow broken secret" in shown[f"{whole}/index.html"]["page"]
    shown = section_pages(lambda site: board.public_board(site, t, drawn))
    assert set(shown) == {f"{public}/{name}" for name in ("index.html", "fast.studio.html", "slow.studio.html",
                                                          "broken.studio.html")}
    assert "fast slow broken<" in shown[f"{public}/index.html"]["page"]
    assert zipped == {public: ["fast", "slow", "broken"], whole: ["fast", "slow", "broken", "secret"]}
    listed = [r["key"] for r in json.loads((tmp_path / public / "manifest.json").read_bytes())]
    assert listed == ["fast", "slow"]
    assert "NO ZIP for lost-one" in capsys.readouterr().out


def test_the_home_section_writes_every_single_page(section_pages):
    pages = section_pages(home.single_pages)
    assert {"index.html", "learn/index.html", "discuss/index.html", "people/index.html", "publications/index.html",
            "videos/index.html", "agentic/index.html", "connect/index.html", "docs/rules/index.html"} <= set(pages)
