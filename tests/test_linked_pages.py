"""A website's design pages link one Studio (qccd/viz/linked.py).

Each page holds its title and its data; the Studio is two files the site serves once, so a change to
it reaches every page without writing one again.  The page must be the one that stands alone in
everything a reader sees, which a real Chrome decides (tests/linked_page.mjs).
"""

from __future__ import annotations

import gzip
import json
import re
import subprocess
from pathlib import Path

import pytest

from qccd.viz import linked, render

ROOT = Path(__file__).resolve().parents[1]
BASE = "../static/studio/"


def _pages(out: Path) -> dict[str, str]:
    """Pages that stand alone, one for each thing a page can have: a flat machine, a machine built
    in layers (which opens with the 3-D stage), named parts, and the layers above the circuit."""
    from qccd.api import Machine
    from qccd.hamsim.lang import stack
    flat = Machine.grid(3, 3, name="flat3")
    hop = flat.program("hop")
    sites = [n.id for n in flat.arch.device.nodes.values() if n.kind != "junction"]
    hop.init({"q0": sites[0], "q1": sites[1]})
    parts = {"listing": {"title": "Logical circuit", "lines": ["block B[2];", "h B[0];"]},
             "parts": [{"id": "B0", "label": "B[0]", "short": "B[0]", "role": "data", "outline": "box",
                        "ions": ["q0", "q1"], "nodes": sites[:2], "spans": [[2, 0, 7]]}]}
    circuit = {"name": "c.qasm", "lines": ["OPENQASM 2.0;"], "ops": [], "realises": {}, "toward": {}, "after": {}}
    layers = stack.payload(stack.load("xxx-ring-6.ham", "ring6-bc42-star.lq", "bc42.qec"), [])
    tall = Machine.layered([Machine.grid(3, 3, name="a"), Machine.ring(8, 2, name="b", site_zone="trap")],
                           risers=[("A.J1_1", "B.S3")], name="grid_under_ring")
    climb = tall.program("climb")
    climb.init({"q0": "A.T0_1h", "r0": "B.S0"})
    climb.shuttle("q0", ["A.T0_1h", "A.J1_1", "B.S3"])
    made = {"flat": (flat, hop, {"stage3d": "always"}), "tall": (tall, climb, {}),
            "named": (flat, hop, {"stage3d": "always", "parts": parts}),
            "layers": (flat, hop, {"stage3d": "always", "source": circuit, "layers": layers})}
    return {name: m.render(p, out / f"{name}.html", **{"source": None, **kw}).read_text(encoding="utf-8")
            for name, (m, p, kw) in made.items()}


@pytest.fixture(scope="module")
def pages(tmp_path_factory):
    return _pages(tmp_path_factory.mktemp("alone"))


def test_a_linked_page_holds_its_title_its_data_and_nothing_of_the_studio(pages):
    for name, page in pages.items():
        small, own = linked.link(page, BASE), linked.read(page)
        assert small.count(own.blob) == 1 and f"<title>{own.title}</title>" in small
        rest = small.replace(own.blob, "")
        assert len(rest) < 700, f"{name}: the page repeats something every page has"
        assert re.findall(r'(?:src|href)="([^"]+)"', rest) == [BASE + "studio.css", BASE + "studio.js"]
        assert json.loads(own.blob)["arch"]


def test_a_goal_3_point_s_page_is_served_with_the_sites_studio(pages, tmp_path, monkeypatch):
    """goals/goal3/pages.py --gzip writes the pages the site serves from board/goal3/p/<code>/: they link
    the one Studio as every other design page does, and hold the same title and data as the page alone."""
    monkeypatch.syspath_prepend(str(ROOT / "goals" / "goal3"))
    import pages as goal3_pages
    from qccd.site.sections import site
    alone = tmp_path / "board" / "goal3" / "p" / "surface3" / "grid4x4.html"
    alone.parent.mkdir(parents=True)
    alone.write_text(pages["flat"], encoding="utf-8")
    served = goal3_pages.serve(alone)
    assert [p.name for p in alone.parent.iterdir()] == ["grid4x4.html.gz"]
    page = gzip.decompress(served.read_bytes()).decode("utf-8")
    assert page == linked.link(pages["flat"], goal3_pages.STUDIO)
    assert (alone.parent / goal3_pages.STUDIO).resolve() == (tmp_path / site.STUDIO).resolve()


def test_the_studio_is_every_script_a_page_would_carry_in_the_same_order(pages):
    files = linked.files()
    assert set(files) == {"studio.css", "studio.js"}
    js, at = files["studio.js"], -1
    scripts = re.findall(r"<script>\n(.*?)\n</script>", pages["flat"], re.S)
    studio = [s for s in scripts if not any(f"// ==== {name} " in s[:200] for name in render.STAGE3D_JS)]
    assert len(studio) == len(render.ENGINE_JS) + 1 + len(render.EDITOR_JS)
    for script in studio:
        body = script.split("\n", 1)[1] if script.startswith("// ====") else script
        now = js.find(body, at + 1)
        assert now > at, f"missing or out of order: {script[:80]}"
        at = now
    for name in render.LAYERS_JS + render.PARTS_JS:
        assert (render._JS_DIR / name).read_text(encoding="utf-8") in js
    styles = pages["flat"].split("<style>\n", 1)[1].split("</style></head><body>", 1)[0]
    assert files["studio.css"] == styles


def test_a_change_to_the_studio_changes_no_linked_page(pages, monkeypatch):
    before, studio = {n: linked.link(p, BASE) for n, p in pages.items()}, linked.files()
    monkeypatch.setattr(render, "_TEMPLATE", render._TEMPLATE.replace("</style></head>", "#new{color:red}\n</style></head>"))
    assert {n: linked.link(p, BASE) for n, p in pages.items()} == before
    assert "#new{color:red}" in linked.files()["studio.css"] and linked.files()["studio.js"] == studio["studio.js"]


def test_what_is_not_a_design_page_is_refused(pages):
    for other in ("<!doctype html><title>hello</title>", linked.link(pages["flat"], BASE)):
        with pytest.raises(ValueError, match="no page stamp"):
            linked.link(other, BASE)


@pytest.mark.browser
def test_a_reader_sees_the_same_page(pages, tmp_path):
    for name, text in linked.files().items():
        _put(tmp_path / "static" / "studio" / name, text)
    for name, text in render.stage3d_files().items():
        _put(tmp_path / "static" / "3d" / name, text)
    for name, page in pages.items():
        _put(tmp_path / "alone" / f"{name}.html", page)
        _put(tmp_path / "linked" / f"{name}.html", linked.link(page, BASE))
    r = subprocess.run(["node", str(ROOT / "tests" / "linked_page.mjs"), str(tmp_path), *(f"{n}.html" for n in pages)],
                       capture_output=True, text=True, encoding="utf-8", timeout=240)
    rows = [json.loads(line) for line in r.stdout.splitlines() if line.startswith("{")]
    assert [row["page"] for row in rows] == [f"{n}.html" for n in pages], r.stderr
    assert not [(row["page"], row["wrong"]) for row in rows if row["wrong"]]
    assert all(row["elements"] > 1000 and row["can3d"] for row in rows), "the walk saw too little to mean anything"


def _put(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="")
