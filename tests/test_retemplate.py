"""RE-TEMPLATING (`qccd.viz.render.retemplate`, `python -m qccd.viz.retemplate`).

A change to the template moves the page stamp and every built page is stale.  A page is the
template around its own title and one block of data, so it can be given the current template
without compiling and replaying its programme again.  What is held here: the page that comes out
is BYTE FOR BYTE the page `render_html` writes (one function ends both), a page the website
wrapped and a file that is no page are refused, and a folder's manifest states its pages' sizes.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _read(p: Path) -> str:
    with p.open(encoding="utf-8", newline="") as f:      # read_text(newline=) needs Python 3.13
        return f.read()


def _machines():
    """(name, machine, programme, render arguments): a flat machine, the same with the 3-D stage,
    and a machine built in two layers (which carries the stage by itself)."""
    from qccd.api import Machine
    g = Machine.grid(3, 3, name="flat3")
    q = g.program("hop")
    names = [n.id for n in g.arch.device.nodes.values() if n.kind != "junction"]
    q.init({"q0": names[0], "q1": names[1]})
    a = Machine.grid(3, 3, name="a")
    b = Machine.ring(8, 2, name="b", site_zone="trap")
    m = Machine.layered([a, b], risers=[("A.J1_1", "B.S3")], name="grid_under_ring")
    p = m.program("up_and_round")
    p.init({"q0": "A.T0_1h", "q1": "A.T1_0v", "r0": "B.S0", "r1": "B.S5"})
    p.shuttle("q0", ["A.T0_1h", "A.J1_1", "B.S3"])
    p.rotate(+2, loop="B.L0")
    return [("flat", g, q, {}), ("flat_stage", g, q, {"stage3d": "always"}), ("layered", m, p, {})]


@pytest.fixture(scope="module")
def pages(tmp_path_factory):
    """For each machine: the page as this checkout writes it, and the same page as an EARLIER
    template wrote it (the template with one rule less and one more, so another stamp)."""
    from qccd.viz import render
    out = tmp_path_factory.mktemp("retemplate")
    made = {}
    for name, m, p, kw in _machines():
        made[name] = {"fresh": _read(m.render(p, out / f"{name}.html", **kw))}
    current = render._TEMPLATE
    assert "</style>" in current
    try:
        render._TEMPLATE = current.replace("</style>", "#an-older-rule{color:red}\n</style>", 1)
        assert render.page_stamp() != made["flat"]["fresh"].split('name="qccd-page" content="')[1][:16]
        for name, m, p, kw in _machines():
            made[name]["old"] = _read(m.render(p, out / f"{name}.old.html", **kw))
    finally:
        render._TEMPLATE = current
    return made


def test_a_page_of_an_earlier_template_comes_out_as_render_html_writes_it(pages):
    from qccd.viz import render
    for name, pg in pages.items():
        assert pg["old"] != pg["fresh"] and "#an-older-rule" in pg["old"], name
        assert render.retemplate(pg["old"]) == pg["fresh"], f"{name}: not the page render_html writes"
        assert render.retemplate(pg["old"].replace("\n", "\r\n")) == pg["fresh"], f"{name}: a CRLF checkout of it"


def test_a_current_page_comes_back_as_it_is(pages):
    from qccd.viz import render
    for name, pg in pages.items():
        assert render.retemplate(pg["fresh"]) == pg["fresh"], name


def test_a_page_of_a_very_large_machine_is_drawn_at_full_size(tmp_path, monkeypatch):
    """A page built before `layout.full_size` holds a drawing whose sites are a unit or two apart:
    it takes the larger drawing from its own data, and is then the page `render_html` writes."""
    from qccd.api import Machine
    from qccd.viz import layout, render
    m = Machine.ring(1200, 2, name="many", site_zone="trap")
    p = m.program("hop")
    p.init({"q0": "S0", "q1": "S5"})
    fresh = _read(m.render(p, tmp_path / "fresh.html"))
    monkeypatch.setattr(layout, "G_THIN", 0.0)
    old = _read(m.render(p, tmp_path / "old.html"))
    monkeypatch.undo()
    assert old != fresh
    assert render.retemplate(old) == fresh
    assert render.retemplate(fresh) == fresh


def test_full_size_keeps_a_small_drawing_and_gives_a_large_one_its_proportions():
    from qccd.viz import layout
    row = lambda n: [{"id": f"n{i}", "x": float(i), "y": (i % 2) * 0.5} for i in range(n)]
    small, big = layout.compute_layout(row(40)), layout.compute_layout(row(900))
    assert layout.G_THIN <= small["g"] and layout.full_size(small) is small
    assert big["g"] == layout.G_FULL and layout.full_size(big) is big
    # a rail against a trap, as on a machine whose sites are drawn that far apart anyway
    few = layout.compute_layout(row(12))
    for mark in ("sw_rail", "site_t", "r_rest", "r_junc", "pad_t"):
        assert abs(big[mark] / big["g"] - few[mark] / few["g"]) < 0.02, mark
    # and every site is inside the box
    assert big["ox"] + 899 * big["sx"] <= big["W"] and big["W"] > layout.W_MAX


def test_the_stage_and_the_layers_view_are_found_by_what_their_blocks_write(pages):
    """`retemplate` knows a page carries the 3-D stage or the Layers view by the tag each block
    begins with: the blocks must still begin with them."""
    from qccd.viz import render
    assert render._stage3d_block().startswith('<meta name="qccd-page-3d" content="')
    assert render._layers_block().startswith('<meta name="qccd-page-layers" content="')
    assert '<meta name="qccd-page-3d" content="' not in pages["flat"]["fresh"]
    assert '<meta name="qccd-page-3d" content="' in pages["flat_stage"]["fresh"]
    assert '<meta name="qccd-page-3d" content="' in pages["layered"]["fresh"]
    assert render._DATA_OPEN + "__DATA__</script>" in render._TEMPLATE
    assert "<title>__TITLE__</title>" in render._TEMPLATE


def test_render_html_and_retemplate_end_with_the_same_lines():
    """One function fills the template (`_fill`), so the two cannot write different pages."""
    src = (ROOT / "qccd" / "viz" / "render.py").read_text(encoding="utf-8")
    code = src[:src.index("_TEMPLATE = r'''")] + src[src.index("def _gate_set_of("):]
    assert len(re.findall(r"_TEMPLATE\.replace\(", code)) == 1, "the template is filled in one place"
    for fn in ("def render_html(", "def retemplate("):
        body = code[code.index(fn):]
        body = body[:body.index("\ndef ", 1)] if "\ndef " in body[1:] else body
        assert "_fill(" in body, fn


def test_a_wrapped_page_and_a_stranger_are_refused(pages):
    from qccd.site import build as B
    from qccd.site import debugpage
    from qccd.viz import render
    page = pages["flat"]["fresh"]            # a page without the stage: the website links it one
    for wrapped in (B.with_nav(page, 1, None, "[]", app=True), debugpage.with_loader(page),
                    render.link_stage3d(page, "static/3d/x/")):
        assert wrapped != page
        with pytest.raises(ValueError, match="wrapped"):
            render.retemplate(wrapped)
    with pytest.raises(ValueError, match="no page stamp"):
        render.retemplate("<!doctype html><title>hello</title>")
    gutted = page.replace(render._DATA_OPEN, '<script id="data">')
    with pytest.raises(ValueError, match="too old"):
        render.retemplate(gutted)


def test_a_folder_is_brought_up_to_date_with_its_manifest(pages, tmp_path):
    from qccd.viz import render
    from qccd.viz import retemplate as RT
    seed = tmp_path / "board"
    seed.mkdir()
    (seed / "01_flat.html").write_text(pages["flat"]["old"].replace("\n", "\r\n"), encoding="utf-8", newline="")
    (seed / "02_layered.html").write_text(pages["layered"]["old"], encoding="utf-8", newline="")
    (seed / "03_current.html").write_text(pages["flat_stage"]["fresh"], encoding="utf-8", newline="")
    (seed / "index.html").write_text("<!doctype html><title>the board</title>", encoding="utf-8")
    # an entry of an earlier ranking, left in the folder: the manifest does not list it
    (seed / "09_left_behind.html").write_text(pages["flat"]["old"], encoding="utf-8", newline="")
    rows = [{"page": "01_flat.html", "bytes": 1, "name": "flat"}, {"page": "02_layered.html", "bytes": 2},
            {"page": "03_current.html", "bytes": 3}, {"page": None, "bytes": 0}]
    (seed / "manifest.json").write_text(json.dumps(rows, indent=1).replace("\n", "\r\n"), encoding="utf-8", newline="")

    assert RT.main(["--check", str(seed)]) == 1                      # stale, and nothing written
    assert _read(seed / "02_layered.html") == pages["layered"]["old"]
    assert RT.main([str(seed)]) == 0
    assert _read(seed / "01_flat.html") == pages["flat"]["fresh"]
    assert _read(seed / "02_layered.html") == pages["layered"]["fresh"]
    assert _read(seed / "03_current.html") == pages["flat_stage"]["fresh"]
    assert "the board" in _read(seed / "index.html")
    raw = _read(seed / "manifest.json")
    got = json.loads(raw)
    assert "\r\n" in raw and raw.replace("\r\n", "\n") == json.dumps(got, indent=1)   # in its own form
    assert got[0] == {"page": "01_flat.html", "bytes": len(pages["flat"]["fresh"].encode("utf-8")), "name": "flat"}
    assert got[1]["bytes"] == len(pages["layered"]["fresh"].encode("utf-8"))
    # a manifest states the size of each page as it is: the page that was current already too
    assert got[2]["bytes"] == len(pages["flat_stage"]["fresh"].encode("utf-8")) and got[3] == {"page": None, "bytes": 0}
    assert RT.main(["--check", str(seed)]) == 0
    # a run cut short after its pages and before its manifest: the next run finishes it
    got[1]["bytes"] = 2
    (seed / "manifest.json").write_text(json.dumps(got, indent=1), encoding="utf-8", newline="")
    assert RT.main(["--check", str(seed)]) == 1
    assert json.loads(_read(seed / "manifest.json"))[1]["bytes"] == 2                # --check writes nothing
    assert RT.main(["--jobs=1", str(seed)]) == 0
    assert json.loads(_read(seed / "manifest.json"))[1]["bytes"] == len(pages["layered"]["fresh"].encode("utf-8"))
    stamps = {re.search(r'name="qccd-page" content="([^"]*)"', _read(p)).group(1) for p in seed.glob("0[123]*.html")}
    assert stamps == {render.page_stamp()}
    # the page the manifest does not list was left as it was; `--all`, or its own name, takes it
    assert _read(seed / "09_left_behind.html") == pages["flat"]["old"]
    assert RT.main(["--check", "--all", str(seed)]) == 1
    assert RT.main([str(seed / "09_left_behind.html")]) == 0
    assert _read(seed / "09_left_behind.html") == pages["flat"]["fresh"]
    # a folder without a manifest: every page in it is its own
    loose = tmp_path / "pages"
    loose.mkdir()
    (loose / "a.html").write_text(pages["layered"]["old"], encoding="utf-8", newline="")
    assert RT.main([str(loose)]) == 0 and _read(loose / "a.html") == pages["layered"]["fresh"]
