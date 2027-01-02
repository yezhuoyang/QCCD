"""The stim circuit behind a logical error rate, on the page that shows the programme.

A memory board ranks by a sampled number, and its pages show the circuit that number was sampled
from (`render_html(stim=...)`, qccd/qec/stim_view.py, qccd/viz/js/stim.js).  It used to be HTML
pasted into a finished page.  A tool that keeps a page's title and data and renews the rest
(`render.retemplate`, 2026-12-26) therefore dropped it from every board, and nothing noticed.  Now
it is the page's data, and these tests hold it there.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from qccd.viz import linked, render

ROOT = Path(__file__).resolve().parents[1]

STIM = {
    "v": 1, "name": "one", "noise": "qccd-noise@1", "decoder": "Minimum-weight perfect matching",
    "ler": {"per_round": 4.764e-4, "per_round_lo": 4.148e-4, "per_round_hi": 5.47e-12, "errors": 200, "shots": 140000,
            "rounds": 3, "seed": 7},
    "stats": {"detectors": 24, "ions": 2, "nbar_max": 0.12345, "chain_max": 2},
    "budget": [{"line": "reset", "errors": 0.03, "titles": ["Reset <error>"], "ops": ["X_ERROR"], "clauses": ["x: X_ERROR(p)"]},
               {"line": "new", "errors": 0.01, "titles": [], "ops": [], "clauses": []}],
    "total": 0.04, "links": {"noise": "../noise/"},
    "blocks": [{"step": None, "head": "prepare", "why": [], "stim": ["R 0 1"], "noise": []},
               {"step": 0, "head": "load", "why": ["p = 0.001"], "stim": ["X_ERROR(0.001) 0"], "noise": [0]},
               {"step": 1, "head": "transport · 1 ion(s) move", "why": [], "stim": [], "noise": []}],
}


@pytest.fixture(scope="module")
def page(tmp_path_factory) -> str:
    from qccd.api import Machine
    m = Machine.grid(3, 3, name="rated")
    p = m.program("hop")
    sites = [n.id for n in m.arch.device.nodes.values() if n.kind != "junction"]
    p.init({"q0": sites[0], "q1": sites[1]})
    p.measure(["q0"])
    return m.render(p, tmp_path_factory.mktemp("rated") / "p.html", source=None, stim=STIM).read_text(encoding="utf-8")


def _data(page: str) -> dict:
    return json.loads(linked.read(page).blob)


def test_the_circuit_is_the_pages_data_and_only_such_a_page_carries_the_view(page, tmp_path):
    from qccd.api import Machine
    assert _data(page)["stim"] == STIM and "js/stim.js" in page
    m = Machine.grid(3, 3, name="bare")
    bare = m.render(m.program("nothing"), tmp_path / "b.html", source=None).read_text(encoding="utf-8")
    assert "stim" not in _data(bare) and "js/stim.js" not in bare


def test_no_tool_that_keeps_a_pages_data_can_drop_it(page):
    again = render.retemplate(page)
    assert again == page
    assert _data(linked_as_page(page))["stim"] == STIM
    studio = linked.files()["studio.js"]
    assert all((render._JS_DIR / name).read_text(encoding="utf-8") in studio for name in render.STIM_JS)


def linked_as_page(page: str) -> str:
    """The linked page, with the stamp `linked.read` asks of a page."""
    small = linked.link(page, "static/studio/")
    return small.replace("<title>", '<meta name="qccd-page" content="x">\n<title>', 1)


@pytest.mark.browser
def test_a_reader_opens_it_steps_it_and_saves_it(page, tmp_path):
    for name, text in linked.files().items():
        (tmp_path / "static" / "studio").mkdir(parents=True, exist_ok=True)
        (tmp_path / "static" / "studio" / name).write_text(text, encoding="utf-8", newline="")
    (tmp_path / "alone.html").write_text(page, encoding="utf-8", newline="")
    (tmp_path / "linked.html").write_text(linked.link(page, "static/studio/"), encoding="utf-8", newline="")
    r = subprocess.run(["node", str(ROOT / "tests" / "stim_view.mjs"), str(tmp_path / "alone.html"), str(tmp_path / "linked.html")],
                       capture_output=True, text=True, encoding="utf-8", timeout=120)
    rows = [json.loads(line) for line in r.stdout.splitlines() if line.startswith("{")]
    assert len(rows) == 2, r.stderr
    alone, link = ({k: v for k, v in row.items() if k != "page"} for row in rows)
    assert alone == link, "the linked page shows another panel"
    assert alone["errors"] == [] and alone["closedFirst"] and alone["shown"] and alone["closedLast"]
    for words in ("LER per round 4.76e-04 (95%: 4.15e-04 to 5.47e-12)", "200 logical errors in 140,000 shots of 3 rounds",
                  "two-qubit gate: 0.123", "Reset <error>", "75%", "0.0400"):
        assert words in alone["summary"], words
    assert alone["links"] == ["../noise/"], "a page that names no Evaluation page links none"
    assert alone["noise"] == ["X_ERROR(0.001) 0"]
    assert "no stim line: it changes no qubit and takes no time" in alone["text"]
    assert alone["clicked"] == {"wanted": 1, "frame": 1, "marked": True} and alone["stepped"] == {"marked": True, "inView": True}
    assert alone["saved"] == {"name": "one.stim", "text": "# prepare\nR 0 1\n# load\nX_ERROR(0.001) 0\n# transport · 1 ion(s) move\n"}


@pytest.mark.extras
def test_a_boards_entry_shows_the_circuit_its_row_was_graded_on():
    """Every block is one instruction of the page's programme, in order, and together they are the
    whole circuit; what is marked as noise is every line the noise text wrote."""
    from qccd.ir.tsir import TSIR
    from qccd.qec import extract
    from qccd.qec.experiments import MemoryExperiment
    from qccd.qec.stim_view import view
    from qccd.workspace.tasks import find_release
    row = next(r for r in json.loads((ROOT / "MemoryBoard/rep5_mem/rows.json").read_text(encoding="utf-8")) if r["status"] == "ok")
    rel = find_release("rep5_mem@1")
    q = rel.manifest["qec"]
    cert = json.loads((ROOT / (row["prefix"] + ".qcert.json")).read_text(encoding="utf-8"))
    program = TSIR.load(str(ROOT / row["cooled"]))
    ex = extract(program, str(ROOT / row["arch"]), MemoryExperiment.from_spec(rel.detectors(), rel.circuit_text()),
                 noise=q["noise"], cert=cert)
    got = view(ex, program, name="x", noise=q["noise"], estimate=row["ler"], sampling=q.get("ler"))
    assert [line for b in got["blocks"] for line in b["stim"]] == ex.lines
    steps = [b["step"] for b in got["blocks"] if b["step"] is not None]
    assert steps == sorted(steps) and len(steps) == len(set(steps)) > 50
    noise = {b["stim"][i].split("(")[0] for b in got["blocks"] for i in b["noise"]}
    rest = {line.split("(")[0].split()[0] for b in got["blocks"] for i, line in enumerate(b["stim"]) if i not in b["noise"]}
    assert {"DEPOLARIZE1", "DEPOLARIZE2"} <= noise and not {n for n in rest if n.endswith("_ERROR") or "DEPOL" in n or "CHANNEL" in n}
    recorded = {k: v for k, v in row["budget"].items() if k != "total"}
    assert {b["line"]: b["errors"] for b in got["budget"]} == pytest.approx(recorded), "not the circuit the row was graded on"
    assert got["total"] == pytest.approx(row["budget"]["total"]) and got["stats"]["detectors"] == row["stats"]["detectors"]
    assert all(b["titles"] and b["clauses"] for b in got["budget"]), "a budget line the noise text does not name"
