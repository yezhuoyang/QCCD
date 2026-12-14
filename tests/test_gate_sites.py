"""A zone that runs single-qubit gates but no two-ion gate (`gate2`), and the page's "Highlight gate sites".

The user, 2026-12-02: a button that shows "which set of sites can do single-qubit and two-qubit gate
operations, in two different colours".  On every machine but Helios a zone that gates runs both kinds;
on Helios only two of each leg's four operation zones run a two-qubit gate (Ke Sun's slides, H6).  So a
zone type says `gate2: false` where a two-ion gate may not run (absent, it is the zone's `gate`), R6
refuses a two-ion gate there -- in Python and in the page's engine alike -- and the button colours the
two kinds of site apart.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests"
for p in (ROOT, TESTS):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from qccd import Machine  # noqa: E402
from qccd.arch import Architecture  # noqa: E402
from qccd.cost import corrected_model  # noqa: E402
from qccd.ir.tsir import TSIR, Instruction  # noqa: E402
from qccd.verify import verify  # noqa: E402
from qccd.viz import render_html  # noqa: E402

node = shutil.which("node")


def _machine(one_q_only: bool):
    """A 3x3 grid whose trapping sites are all one zone type; `one_q_only` makes it gate2=false."""
    doc = Machine.grid(3, 3, name="gate2").arch.to_json()
    for z in doc["zone_types"].values():
        if z.get("gate"):
            z["gate2"] = not one_q_only
    return Architecture.from_json(doc)


def _program(arch):
    site = [n.id for n in arch.device.sites()][0]
    ions = ("q0", "q1")
    return TSIR(name="gate2", arch_spec=arch.name, id_seq=3, instructions=[
        Instruction(type="init", id=0, placement={"q0": site, "q1": site}, quanta={k: 0.0 for k in ions}),
        Instruction(type="gate", id=1, gate="R", arity=1, mode="intra", ions=("q0",), sites=(site,),
                    params=((1.5707963, 0.0),)),
        Instruction(type="gate", id=2, gate="MS", mode="intra", pairs=(ions,), sites=(site,),
                    params=((1.5707963,),)),
    ]), site


def test_a_zone_says_whether_a_two_ion_gate_runs_there():
    both, one = _machine(False), _machine(True)
    site = [n.id for n in both.device.sites()][0]
    assert both.can(site, "gate") and both.can(site, "gate2")
    assert one.can(site, "gate") and not one.can(site, "gate2")
    # absent, `gate2` is the zone's `gate`: every machine written before it reads as it did
    plain = Machine.grid(3, 3, name="plain").arch
    assert all(plain.can(n.id, "gate2") == plain.can(n.id, "gate") for n in plain.device.sites())


def test_r6_refuses_a_two_ion_gate_where_only_one_qubit_gates_run():
    model = corrected_model()
    for one_q_only in (False, True):
        arch = _machine(one_q_only)
        prog, site = _program(arch)
        rep = verify(prog, arch, model, check_metrics=False)
        r6 = [v for v in rep.rules.violations if v.rule == "R6"]
        if one_q_only:
            # the MS gate is refused, the single-qubit R beside it is not
            assert [(v.instr_id, v.message) for v in r6] == [
                (2, f"two-ion gate at {site} whose zone type {arch.device.nodes[site].zone_type!r} has gate2=false")], r6
        else:
            assert not r6, r6


def _chrome():
    from chrome_path import find_chrome
    return find_chrome()


@pytest.mark.skipif(node is None, reason="node is not installed")
def test_the_page_agrees_and_colours_the_two_kinds_of_site(tmp_path):
    if not _chrome():
        pytest.skip("no Chrome")
    model = corrected_model()
    arch = _machine(True)
    prog, site = _program(arch)
    rep = verify(prog, arch, model, check_metrics=False)
    out = tmp_path / "gate2.html"
    render_html(arch, prog, rep.result, model, out, source=None)
    py = sorted((v.instr_id, v.message) for v in rep.rules.violations if v.rule == "R6")
    probe = (
        "(() => { const out = {};"
        " const r = EDITOR.rules(); out.r6 = r ? (r.messages || []).filter(v => v.rule === 'R6').map(v => [v.instr_id, v.message]) : null;"
        " out.off = document.querySelectorAll('#gateSites rect').length;"
        " out.on = EDITOR.gateSites(true);"
        " out.rects = [...document.querySelectorAll('#gateSites rect')].map(e => [e.getAttribute('data-node'), e.getAttribute('data-gate'), e.getAttribute('fill')]);"
        " out.legend = getComputedStyle(document.getElementById('gsLegend')).display;"
        " out.back = EDITOR.gateSites(false); out.after = document.querySelectorAll('#gateSites rect').length;"
        " return JSON.stringify(out); })()")
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({"chrome": _chrome(), "pages": {"a": out.resolve().as_uri()}, "steps": [
        {"page": "a", "wait": "!!window.EDITOR && EDITOR.ready && EDITOR.ready()", "timeout": 40000, "stopOnFail": True},
        {"sleep": 400},
        {"page": "a", "eval": probe}]}), encoding="utf-8")
    r = subprocess.run([node, str(TESTS / "workspace_browser.mjs"), str(spec)], capture_output=True, timeout=300, cwd=ROOT)
    got_all = json.loads(r.stdout.decode("utf-8") or "{}")
    st = got_all.get("steps", [])
    assert len(st) == 3 and st[0]["ok"] and st[2].get("value"), json.dumps(got_all)[:3000]
    got = json.loads(st[2]["value"])
    # the page's engine refuses the same gate with the same words
    assert got["r6"] is not None, "the page judged nothing"
    assert sorted(map(tuple, got["r6"])) == py and py, (got["r6"], py)
    # off by default; on, every trapping site is coloured single-qubit-only (blue), none two-qubit
    assert got["off"] == 0 and got["after"] == 0 and got["back"]["on"] is False
    sites = {n.id for n in arch.device.sites()}
    assert got["on"] == {"on": True, "two": 0, "one": len(sites)}, got["on"]
    assert {n for n, _k, _f in got["rects"]} == sites and all(k == "1" and f == "#2563eb" for _n, k, f in got["rects"])
    assert got["legend"] != "none"
    bad = [x for x in (got_all.get("logs") or {}).get("a", []) if x.startswith("EXC") or x.startswith("error")]
    assert not bad, bad
