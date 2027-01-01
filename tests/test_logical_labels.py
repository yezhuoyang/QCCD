"""LOGICAL LABELS (`render_html(parts=...)`, js/parts.js): the parts of a large machine, named.

A machine of thousands of ions is read part by part: this block holds these logical qubits, that
one prepares resource states, these ions are ancillas, those lanes only carry ions.  A page that
was given its parts has a "Logical labels" switch: every part in the colour of its role with its
name on it, and a dock under the stage where pointing at a part lights its statements of the
logical circuit, and pointing at a statement lights its parts.

What is held here: the names are CHECKED against the machine and the programme (a part cannot
name an ion the programme does not place, a site the machine does not have, or a statement
outside the listing, and nothing is claimed twice); a page without parts is byte for byte what it
was; the mode is given to a built page by `retemplate(page, parts=...)` exactly as `render_html`
gives it; and every control of the mode says what it does (the agent interface).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "qccd" / "viz" / "js"


def _read(p: Path) -> str:
    with p.open(encoding="utf-8", newline="") as f:      # read_text(newline=) needs Python 3.13
        return f.read()


def _machine():
    from qccd.api import Machine
    m = Machine.grid(3, 3, name="two_blocks")
    p = m.program("hop")
    sites = [n.id for n in m.arch.device.nodes.values() if n.kind != "junction"]
    p.init({"q0": sites[0], "q1": sites[1], "q2": sites[2], "q3": sites[3]})
    return m, p, sites


def _parts(sites):
    """Two blocks, an ancilla in the second, a lane, and a listing of three lines."""
    return {
        "listing": {"title": "Logical circuit", "lines": ["block B[2];", "cx B[0], B[1];  h B[1];", ""]},
        "parts": [
            {"id": "B0", "label": "B[0] · logical qubits", "short": "B[0]", "role": "data", "outline": "box",
             "ions": ["q0", "q1"], "nodes": sites[:2], "spans": [[2, 0, 14]]},
            {"id": "B1", "label": "B[1] · logical qubits", "short": "B[1]", "role": "data", "outline": "box",
             "ions": ["q2"], "nodes": sites[2:4], "groups": [{"role": "ancilla", "name": "its ancilla", "ions": ["q3"]}],
             "spans": [[2, 0, 14], [2, 16, 23]]},
            {"id": "L0", "label": "Lane 0", "role": "transport", "nodes": sites[4:6]},
        ]}


@pytest.fixture(scope="module")
def pages(tmp_path_factory):
    out = tmp_path_factory.mktemp("labels")
    m, p, sites = _machine()
    parts = _parts(sites)
    return {"plain": _read(m.render(p, out / "plain.html")),
            "named": _read(m.render(p, out / "named.html", parts=parts)),
            "parts": parts, "sites": sites}


def _data(page: str) -> dict:
    o = '<script id="data" type="application/json">'
    i = page.index(o) + len(o)
    return json.loads(page[i:page.index("</script>", i)])


def test_a_page_without_parts_carries_nothing_of_the_mode(pages):
    plain = pages["plain"]
    assert "qccd-page-parts" not in plain and "partsDock" not in plain and "Logical labels" not in plain
    assert "parts" not in _data(plain)


def test_a_page_with_parts_carries_them_checked_and_the_mode(pages):
    from qccd.viz import render
    named = pages["named"]
    assert f'<meta name="qccd-page-parts" content="{render.parts_stamp()}">' in named
    assert render._parts_block().startswith('<meta name="qccd-page-parts" content="')
    # after the 3-D stage and the Layers view: it draws on the one and reads the other
    assert named.index("// ==== js/parts.js") > named.index("// ==== js/editor.js")
    d = _data(named)["parts"]
    assert [p["id"] for p in d["parts"]] == ["B0", "B1", "L0"]
    assert d["named"] == {"ions": 4, "of": 4, "nodes": 6, "of_nodes": len(_data(named)["arch"]["nodes"])}
    assert d["listing"]["lines"][1] == "cx B[0], B[1];  h B[1];"
    # the mode's files are not the template's: a change to them moves their own stamp only
    assert named.count(render.page_stamp()) == pages["plain"].count(render.page_stamp())


def test_the_names_are_checked_against_the_machine_and_the_programme(pages):
    from qccd.viz import render
    view = _data(pages["plain"])
    sites = pages["sites"]
    good = _parts(sites)
    render.check_parts(good, view)

    def broken(change, match):
        bad = json.loads(json.dumps(good))
        change(bad)
        with pytest.raises(ValueError, match=match):
            render.check_parts(bad, view)

    broken(lambda b: b["parts"][0]["ions"].append("q99"), "places no ion")
    broken(lambda b: b["parts"][0]["nodes"].append("NOWHERE"), "no site")
    broken(lambda b: b["parts"][1]["ions"].append("q0"), "two parts")
    broken(lambda b: b["parts"][2]["nodes"].append(sites[0]), "two parts")
    broken(lambda b: b["parts"][2].update(role="magic"), "role")
    broken(lambda b: b["parts"][1]["groups"][0].update(role="magic"), "role")
    broken(lambda b: b["parts"][0]["spans"].append([9, 0, 3]), "not inside the listing")
    broken(lambda b: b["parts"][0]["spans"].append([2, 5, 99]), "not inside the listing")
    broken(lambda b: b["parts"][1].update(id="B0"), "id of its own")
    broken(lambda b: b["parts"][2].update(nodes=[]), "no place on the picture")
    broken(lambda b: b.update(listing={"layer": "lq"}), "does not carry")
    broken(lambda b: b.pop("listing"), "names no listing")
    broken(lambda b: b.update(parts=[]), "at least one part")
    # a role of the page's own is declared with a name and a colour
    own = json.loads(json.dumps(good))
    own["roles"] = [{"id": "magic", "name": "Magic-state factory", "color": "#aa3377"}]
    own["parts"][2]["role"] = "magic"
    assert render.check_parts(own, view)["roles"][0]["id"] == "magic"
    broken(lambda b: b.update(roles=[{"id": "magic", "name": "Magic", "color": "red"}]), "#rrggbb")


def test_a_built_page_is_given_its_parts_as_render_html_gives_them(pages):
    """`retemplate(page, parts=...)`: the names are data about a machine and a programme the page
    already holds, so a built page takes them without being compiled and replayed again."""
    from qccd.viz import render
    plain, named, parts = pages["plain"], pages["named"], pages["parts"]
    assert render.retemplate(plain, parts=parts) == named, "not the page render_html(parts=...) writes"
    assert render.retemplate(named) == named
    assert render.retemplate(named, parts=parts) == named
    assert render.retemplate(named, parts={}) == plain, "the names are taken away again"
    with pytest.raises(ValueError, match="places no ion"):
        render.retemplate(plain, parts={"parts": [{"id": "x", "role": "data", "ions": ["q99"], "nodes": pages["sites"][:1]}]})


def test_every_control_of_the_mode_says_what_it_does():
    """The agent interface: a control ships with its sentence or not at all.  Every `data-hint`
    js/parts.js writes is declared in the `QCCD_HINTS` it adds, and nothing is declared for a
    control that does not exist."""
    src = (JS / "parts.js").read_text(encoding="utf-8")
    block = src[src.index("window.QCCD_HINTS = Object.assign("):]
    block = block[:block.index("});") + 3]
    declared = set(re.findall(r"^\s*'([a-z:]+)': \{t: ", block, re.M))
    used = set(re.findall(r"data-hint(?:=\"|', '|': ')([a-z:]+)", src))
    assert used and used == declared, (sorted(used - declared), sorted(declared - used))
    for key in declared:
        entry = block[block.index(f"'{key}': {{t: "):]
        assert re.match(r"'[a-z:]+': \{t: '.+?',\s+d: '", entry, re.S), f"{key} needs a title and a sentence"


def test_the_stage_in_three_dimensions_offers_what_the_mode_uses():
    """js/parts.js draws on the 3-D stage through three hooks and nothing else of its inside."""
    stage = (JS / "stage3d.js").read_text(encoding="utf-8")
    parts = (JS / "parts.js").read_text(encoding="utf-8")
    assert "var EXT = { under: null, tags: null, point: null };" in stage and "ext: EXT," in stage
    for hook in ("under", "tags", "point"):
        assert f"STAGE3D.ext.{hook} = " in parts and f"EXT.{hook}" in stage, hook
    assert set(re.findall(r"STAGE3D\.(\w+)", parts)) <= {"ext", "isOn", "rebuild"}
