"""A whole Trotter step on its design pages: cut into parts, each a page, one run to its reader."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from qccd.compile.decode import insert_decodes
from qccd.hamsim import catalogue as cg
from qccd.hamsim import machine as mc
from qccd.verify import verify
from qccd.viz import linked

ROOT = Path(__file__).resolve().parents[1]
PART = 300


@pytest.fixture(scope="module")
def drawn(tmp_path_factory):
    """The published step, its programme ended after its first few hundred instructions, drawn in parts."""
    out = tmp_path_factory.mktemp("step")
    entry, instance = next((j.entry, j.instance) for j in cg.catalogue(private=False)["entries"] if j.entry.runs == "step")
    work = out / "work"
    assert mc.restore(entry.machine[1], False, work)

    def change(file, how):
        doc = json.loads((work / file).read_text(encoding="utf-8"))
        how(doc)
        (work / file).write_text(json.dumps(doc), encoding="utf-8")
        return doc

    def ended(doc):
        ins = doc["instructions"]
        del ins[max(n for n, i in enumerate(ins[:3 * PART - 50]) if i["type"] == "cool"):]

    there = {i["id"] for i in change("prog.cooled.tsir.json", ended)["instructions"]}
    change("prog.qcert.json", lambda doc: doc.update(gates=[g for g in doc["gates"] if g["instr"] in there]))
    arch, prog, _, model = mc._loaded(work)
    ms = verify(insert_decodes(prog), arch, model, check_metrics=False).result.total_us / 1000.0
    res = change("result.json", lambda doc: doc.update(T_ms=ms))
    made = mc.render_step(work, out / "e" / "step.studio.html", res, title="a step", index_href="../", size=PART,
                          stack=cg.stack_of(entry, instance))
    return made, res


def test_every_page_of_a_step_knows_the_whole_of_it(drawn):
    made, res = drawn
    pages = [Path(p) for p in made["pages"]]
    assert [p.name for p in pages] == ["step.studio.html", "step.p02.studio.html", "step.p03.studio.html"]
    views = [json.loads(linked.read(p.read_text(encoding="utf-8")).blob) for p in pages]
    parts = [v["layers"]["step"]["part"] for v in views]
    assert [p["k"] for p in parts] == [0, 1, 2]
    for p, v in zip(parts, views):
        assert {k: x for k, x in p.items() if k != "k"} == {k: x for k, x in parts[0].items() if k != "k"}
        assert p["pages"] == [x.name for x in pages] and p["total"] == made["instructions"]
        # the rules are the whole step's, on every page; the evaluation is that of the programme the page holds
        assert v["ruleset"] == views[0]["ruleset"] and len(v["ruleset"]["results"]) == res["rules"]
        assert v["evaluation"]["values"]
    ends = parts[0]["first"][1:] + [made["instructions"]]
    assert [len(v["program"]["frames"]) for v in views] == [b - a + (k > 0) for k, (a, b) in enumerate(zip(parts[0]["first"], ends))]


def test_a_step_that_replays_to_another_time_is_refused(drawn, tmp_path):
    _, res = drawn
    with pytest.raises(ValueError, match="3 parts, replays to"):
        mc._replay_agrees(tmp_path, res["T_ms"] + 0.001, res, "the step, in 3 parts,")


@pytest.mark.browser
def test_moving_through_a_step_opens_the_page_it_needs(drawn):
    """The bar, Play, Step, Reset, the keys and a line of the QEC program go anywhere in the step; the page
    that is left is replaced, so Back leaves the step."""
    pages = [Path(p) for p in drawn[0]["pages"]]
    r = subprocess.run(["node", str(ROOT / "tests" / "step_pages.mjs"), str(pages[0].parent), *(p.name for p in pages)],
                       capture_output=True, text=True, encoding="utf-8", timeout=240)
    assert r.returncode == 0, r.stderr
    did = json.loads(r.stdout)
    total, first = drawn[0]["instructions"], json.loads(linked.read(pages[0].read_text(encoding="utf-8")).blob)["layers"]["step"]["part"]["first"]
    assert did["opened"]["at"] == 1 and did["opened"]["of"] == total and did["opened"]["amber"]
    assert did["clicked_at_the_end"]["at"] >= 0.99 * total
    assert did["reset"]["at"] == 1
    assert did["stepped_over_the_edge"]["at"] == first[1] + 1 and not did["stepped_over_the_edge"]["playing"]
    assert did["key_back_over_the_edge"]["at"] == first[1] - 1 and did["key_on_over_the_edge"]["at"] == first[1] + 1
    assert did["played_over_the_edge"]["page"] == pages[1].name
    assert did["line"] and did["clicked_a_line"]["at"] == did["line"][1]
    assert len({s["history"] for s in did.values() if isinstance(s, dict)}) == 1
