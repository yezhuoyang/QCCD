"""What does not depend on the page, or on the step, is computed once.

A website build draws hundreds of pages and replays each programme several times, so a second spent
again on every page is ten minutes of every pull request.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path

from qccd.arch import load
from qccd.arch import variants
from qccd.cost.models import CorrectedModel, DeckModel, corrected_model
from qccd.ir.tsir import TSIR
from qccd.verify import control
from qccd.verify.replay import replay
from qccd.viz import render

ROOT = Path(__file__).resolve().parents[1]


def _count(monkeypatch, owner, name: str) -> list:
    calls, real = [], getattr(owner, name)
    monkeypatch.setattr(owner, name, lambda *a, **k: calls.append(a) or real(*a, **k))
    return calls


def test_the_component_catalogue_is_made_once_and_every_page_has_its_own(monkeypatch):
    render._component_registry_text.cache_clear()
    calls = _count(monkeypatch, variants, "variant_block")
    one = render._component_registry()
    made = len(calls)
    one.clear()
    assert made > 0 and render._component_registry() and len(calls) == made


def test_the_courses_numbers_are_made_once_for_each_clock(monkeypatch):
    render._course_text.cache_clear()
    monkeypatch.setattr(render._course, "measured", lambda model: {"model": model.name})
    calls = _count(monkeypatch, render._course, "verdicts")
    first = render._course_numbers(corrected_model())
    first["tutorial_verdicts"].clear()
    assert render._course_numbers(corrected_model())["tutorial_verdicts"]
    assert len(calls) == 1
    render._course_numbers(DeckModel())
    assert len(calls) == 2
    render._course_text.cache_clear()


def test_a_model_that_can_change_is_asked_every_time(monkeypatch):
    @dataclasses.dataclass
    class Tuned(DeckModel.__base__):
        name: str = "tuned"
    monkeypatch.setattr(render._course, "measured", lambda model: {"model": model.name})
    monkeypatch.setattr(render._course, "verdicts", lambda model: {})
    model = Tuned()
    render._course_numbers(model)
    model.name = "tuned again"
    assert render._course_numbers(model)["tutorial_measured"] == {"model": "tuned again"}


def test_a_replay_prices_each_hop_once():
    asked = []

    class Counting(CorrectedModel):
        def move(self, arch, seg, src, dst, *, entails=()):
            asked.append((seg.id, src, dst, tuple(entails)))
            return super().move(arch, seg, src, dst, entails=entails)
    arch = load(ROOT / "arch" / "cyclone_base.arch.json")
    prog = TSIR.load(ROOT / "SmallCode/steane/cyclone_base_steane.cooled.tsir.json")
    res = replay(prog, arch, Counting())
    assert len(asked) == len(set(asked)) < sum(res.moves_per_ion.values())


def test_a_page_reads_its_metrics_and_its_control_view_off_one_replay(monkeypatch):
    arch, model = load(ROOT / "arch" / "cyclone_base.arch.json"), corrected_model()
    prog = TSIR.load(ROOT / "SmallCode/steane/cyclone_base_steane.cooled.tsir.json")
    alone = control.control_trace(prog, arch, model).to_json()
    calls = _count(monkeypatch, control, "replay")
    page = render.build_view_model(arch, prog, replay(prog, arch, model), model)
    assert page["evaluation"]["values"] and not calls
    assert {k: page["control"][k] for k in alone if k != "notes"} == {k: v for k, v in alone.items() if k != "notes"}
    # a page that is handed its metrics has no replay to share, and takes its own
    again = render.build_view_model(arch, prog, replay(prog, arch, model), model, evaluation=page["evaluation"])
    assert len(calls) == 1 and again["control"] == page["control"]
