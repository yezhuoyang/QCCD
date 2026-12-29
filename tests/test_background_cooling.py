"""A background cooling (`Instruction.background`, docs/tsir.md): `cool a,b in background;` starts a
cooling the clock does not wait for, the steps after it run while it lasts, and the next `barrier;`
closes it -- there the clock waits for what is left of the cooling's time and the cooling takes effect.

The example is Helios's (the slides' H5, rule HS5): a pair cools in a two-qubit zone while the next
ions are sorted -- the ring turns and two ions cross the junction into the cache."""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "goals" / "goal3"))

from qccd.arch.device import Architecture                      # noqa: E402
from qccd.cost.models import corrected_model                   # noqa: E402
from qccd.ir.tsir import TSIR, Instruction, Participant        # noqa: E402

#: the sorting of the example, on qccd-physics@8 at 4 m/s: two crossings, a cache step, two ring turns
SORT_US = 904.832


def _doc(cool_us: float | None = None) -> dict:
    import sweep
    point = {"family": "Helios", "name": "helios98", "generator": "helios", "params": {},
             "speed_m_s": sweep.FINAL_SPEED}
    doc = sweep.device_doc(point, None)
    if cool_us is not None:
        doc["primitives"]["cool"] = {**doc["primitives"]["cool"], "us": cool_us}
    return doc


def helios_machine():
    """Goal 3's Helios (`helios98` at its final speed) and its clock."""
    import sweep
    return Architecture.from_json(_doc()), corrected_model(sweep.TABLE)


@pytest.fixture(scope="module")
def machine():
    return helios_machine()


def programme(background: bool = True, plant: str | None = None, *, cooled=("a", "b")) -> TSIR:
    p = TSIR("background_cool" if background else "foreground_cool", "helios98")

    def add(**kw):
        return p.add(Instruction(id=p.next_id(), **kw))

    def hop(ion, a, b, via, cls="helios_shuttle"):
        add(type="simd", cls=cls, mode="inter", participants=(Participant(ion, a, b, via=tuple(via)),))

    add(type="init", placement={"a": "UO1", "b": "UO1", "c": "R0", "d": "R1", "e": "R2", "f": "UC7"})
    add(type="cool", ions=tuple(cooled), background=background)
    hop("c", "R0", "UC0", ["ER0", "EU0"])
    hop("c", "UC0", "UC1", ["EU1"])
    add(type="simd", cls="helios_rotate_ccw", mode="inter",
        participants=(Participant("d", "R1", "R0", via=("ER1",)), Participant("e", "R2", "R1", via=("ER2",))))
    hop("d", "R0", "UC0", ["ER0", "EU0"])
    add(type="simd", cls="helios_rotate_ccw", mode="inter", participants=(Participant("e", "R1", "R0", via=("ER1",)),))
    if plant == "gate":
        add(type="gate", gate="MS", mode="intra", pairs=(("a", "b"),), sites=("UO1",))
    elif plant == "cooled_ion":
        hop("b", "UO1", "UO2", ["EU10"])
    elif plant == "into_zone":
        hop("f", "UC7", "UO0", ["EU8"])
    elif plant == "second_cool":
        add(type="cool", ions=("c",))
    if background and plant != "no_barrier":
        add(type="barrier")
    add(type="gate", gate="MS", mode="intra", pairs=(("a", "b"),), sites=("UO1",))
    return p


# ------------------------------------------------------------------------------ the syntax
def test_both_texts_and_the_document_round_trip():
    from qccd.ir import target_text
    from qccd.ir.tsir_text import parse_program, program_text
    p = programme()
    cool = p.instructions[1]
    assert cool.background and cool.to_json()["background"] is True
    assert Instruction.from_json(cool.to_json()) == cool
    text = program_text(p)
    assert "1 cool a b ; .background=true" in text.splitlines()
    assert parse_program(text).instructions == p.instructions
    # the statement language of the Hardware view and the Write tab
    assert target_text.instruction_text(cool) == "cool a,b in background;"
    assert target_text.parse_call("cool a,b in background;") == ("cool", [["a", "b"]], {"background": True})
    assert target_text.call_text("cool", [["a", "b"]], {"background": True}) == "cool a,b in background;"
    assert target_text.parse_call("cool a,b;") == ("cool", [["a", "b"]], {})
    # an ordinary cooling says nothing new, in any form
    plain = programme(False).instructions[1]
    assert "background" not in plain.to_json() and "background" not in program_text(programme(False))


def test_the_authoring_call_writes_it_and_a_broadcast_one_is_refused():
    from qccd.api import Program
    sig = __import__("inspect").signature(Program.cool)
    assert "background" in sig.parameters
    with pytest.raises(ValueError, match="names its ions"):
        Program.cool.__wrapped__(None, None, background=True)


# ------------------------------------------------------------------------------ the clock
@pytest.mark.parametrize("cool_us, wait, lasted", [
    (3000.0, 3000.0 - SORT_US, 3000.0),       # the sorting fits under the cooling: the barrier waits
    (SORT_US, 0.0, SORT_US),                   # exactly as long
    (500.0, 0.0, SORT_US),                     # the sorting takes longer: no wait, the cooling lasts until the barrier
])
def test_the_clock_waits_at_the_barrier_for_what_is_left(cool_us, wait, lasted):
    import sweep
    from qccd.verify.replay import replay
    arch, model = Architecture.from_json(_doc(cool_us)), corrected_model(sweep.TABLE)
    bg = replay(programme(True), arch, model, check_rules=False)
    fg = replay(programme(False), arch, model, check_rules=False)
    by = {c.instr_id: c for c in bg.cycles}
    cool, barrier, gate = by[1], by[7], by[8]
    assert cool.t0 == 0.0 and cool.t1 == pytest.approx(lasted, abs=1e-3)
    assert by[2].t0 == 0.0, "the first step under the cooling starts with it"
    assert by[6].t1 == pytest.approx(SORT_US, abs=1e-3)
    assert barrier.t1 - barrier.t0 == pytest.approx(wait, abs=1e-3)
    assert gate.t0 == pytest.approx(max(cool_us, SORT_US), abs=1e-3)
    assert bg.total_us == pytest.approx(max(cool_us, SORT_US) + 70.0, abs=1e-3)
    assert fg.total_us == pytest.approx(cool_us + SORT_US + 70.0, abs=1e-3)
    assert bg.total_cost == fg.total_cost and bg.total_steps == fg.total_steps


def test_the_cooling_takes_effect_at_the_barrier(machine):
    from qccd.verify.replay import replay
    arch, model = machine
    seen: dict[int, dict] = {}
    views: list = []
    replay(programme(True), arch, model, check_rules=False,
           probe=lambda ins, q: seen.__setitem__(ins.id, dict(q)), on_cycle=views.append)
    gamma = model.anomalous_per_us(arch)
    assert gamma > 0
    # under the cooling the ions are not cooled yet: they warm with everyone else
    assert seen[7]["a"] == pytest.approx(gamma * SORT_US, rel=1e-6)
    # after the barrier's wait they are cold, and the others have warmed through the whole 3 ms
    assert seen[8]["a"] == 0.0 and seen[8]["b"] == 0.0
    assert seen[8]["f"] == pytest.approx(gamma * 3000.0, rel=1e-9)
    roles = [(v.instr.id, v.background.role) for v in views if v.background is not None]
    assert roles == [(1, "opens"), (2, "under"), (3, "under"), (4, "under"), (5, "under"), (6, "under"), (7, "closes")]
    closing = views[-2].background
    assert (closing.cool, closing.closed_by) == (1, 7)
    assert closing.waited_us == pytest.approx(3000.0 - SORT_US, abs=1e-3) and closing.lasted_us == pytest.approx(3000.0)
    assert views[0].background.closed_by == 7 and views[0].duration_us == 0.0


def test_a_programme_without_one_is_read_as_before(machine):
    """No view carries anything, a barrier is no cycle, and nothing is written into a document."""
    from qccd.verify.replay import background_spans, replay
    arch, model = machine
    p = programme(False)
    p.add(Instruction(type="barrier", id=p.next_id()))
    assert background_spans(p) == {}
    views: list = []
    res = replay(p, arch, model, check_rules=False, on_cycle=views.append)
    assert all(v.background is None for v in views) and all(v.instr.type != "barrier" for v in views)
    assert [c for c in res.cycles if c.type == "barrier"][0].t1 == res.total_us
    assert "background" not in json.dumps(p.to_json() if hasattr(p, "to_json") else [i.to_json() for i in p.instructions])


# ------------------------------------------------------------------------------ the rules
def _judged(prog, machine, ruleset="helios-deck"):
    import qccd.ruleset as rs
    arch, model = machine
    return {r["id"]: r for r in rs.check_programme(ruleset, prog, arch, model).to_json()["rules"]}


def test_helios_deck_holds_of_the_example_and_judges_hs5(machine):
    rules = _judged(programme(True), machine)
    assert rules["HS5"]["verdict"] == "holds" and rules["R0"]["verdict"] == "holds"
    assert [r for r, v in rules.items() if v["verdict"] == "fails"] == []
    # and of the same programme with an ordinary cooling, where HS5 has nothing to judge
    assert _judged(programme(False), machine)["HS5"]["verdict"] == "holds"


@pytest.mark.parametrize("plant, fails, step, says", [
    ("gate", {"R0", "HS5"}, 6, "which cooling #1 is still cooling in the background"),
    ("cooled_ion", {"R0", "HS5"}, 6, "which cooling #1 is still cooling in the background"),
    ("second_cool", {"R0", "HS5"}, 6, "a cooling starts before a barrier has closed the background cooling #1"),
    ("no_barrier", {"R0"}, 0, "no barrier closes before the programme ends"),
])
def test_what_a_background_cooling_does_not_allow_fails_r0_at_its_step(machine, plant, fails, step, says):
    rules = _judged(programme(True, plant), machine)
    assert fails <= {r for r, v in rules.items() if v["verdict"] == "fails"}
    said = " | ".join(rules["R0"]["examples"])
    assert f"step {step}" in said and says in said and "well_formed(o) is false" in said


def test_hs5_refuses_transport_into_an_operation_zone(machine):
    rules = _judged(programme(True, "into_zone"), machine)
    assert rules["HS5"]["verdict"] == "fails" and rules["R0"]["verdict"] == "holds"
    assert "UO0" in " ".join(rules["HS5"]["examples"])


def test_a_machine_that_does_not_declare_it_refuses_it(machine):
    """The ring declares no background cooling (only the operation zones do), and a machine whose zones
    declare none refuses every one: R0, and the legacy verifier under R6."""
    from qccd.verify import verify
    arch, model = machine
    on_ring = programme(True, cooled=("e",))
    on_ring.instructions.pop()                       # the gate on a, b is not what is tested
    rules = _judged(on_ring, machine)
    assert rules["R0"]["verdict"] == "fails" and "declares no background cooling" in " ".join(rules["R0"]["examples"])
    assert rules["HS5"]["verdict"] == "fails"        # a background cooling outside the operation zones
    doc = _doc()
    for z in doc["zone_types"].values():
        z.pop("background_cool", None)
    bare = Architecture.from_json(doc)
    rules = _judged(programme(True), (bare, model))
    assert rules["R0"]["verdict"] == "fails"
    legacy = verify(programme(True), bare, model)
    assert "R6" in legacy.rules.failed()
    assert verify(programme(True), arch, model).rules.ok()
    assert "R4b" in verify(programme(True, "gate"), arch, model).rules.failed()


def test_only_helios_declares_it():
    from qccd.arch.helios import device_doc
    zones = device_doc()["zone_types"]
    assert {z for z, d in zones.items() if d.get("background_cool")} == {"operation_1q", "operation_2q"}


# ------------------------------------------------------------------------------ the noise
def test_the_noise_reads_the_cooling_at_its_barrier(machine):
    """Idle windows are wall-clock time, and the repump and the reset come at the barrier."""
    from qccd.evalset.interp import noise_budget
    from qccd.qec.noise import evaluation, get
    arch, _ = machine
    ev = evaluation(get("qccd-noise@9"))
    out = {}
    for name, prog in (("bg", programme(True)), ("fg", programme(False))):
        run = ev.run(prog, arch, rules=False)
        e = ev.evaluator(run)
        cool = [o for s in run.all_steps for o in s.ops if o.kind == "cool"][0]
        gate = [o for s in run.all_steps for o in s.ops if o.kind == "gate2"][0]
        out[name] = (run, e, cool, gate, noise_budget(e, ev.channels))
    run, e, cool, gate, budget = out["bg"]
    assert cool.step.kind == "barrier" and cool.ions == ("a", "b")
    assert [s.kind for s in run.all_steps if s.in_programme][1] == "cool"
    assert run.all_steps[[s.kind for s in run.all_steps].index("cool")].ops == []
    assert gate.step.t0 == pytest.approx(3000.0, abs=1e-3)
    assert gate.step.nbar0["a"] == 0.0
    words = e.words if hasattr(e, "words") else None
    frun, fe, fcool, fgate, fbudget = out["fg"]
    assert fgate.step.t0 == pytest.approx(3000.0 + SORT_US, abs=1e-3)
    assert fgate.step.nbar0["a"] > 0.0
    # less idle time, so less idle noise; the same gates, so the same gate noise
    for ch in budget:
        if ch.startswith("idle") and fbudget[ch]["faults"]:
            assert budget[ch]["faults"] < fbudget[ch]["faults"], ch
    assert budget["ms_base"]["faults"] == pytest.approx(fbudget["ms_base"]["faults"], rel=1e-12)
    assert budget["ms_heating"]["faults"] <= fbudget["ms_heating"]["faults"]


# ------------------------------------------------------------------------------ a page that shows a part

def test_a_page_cut_short_stops_before_a_background_cooling_it_cannot_close():
    """A page past its frame limit shows the programme's first instructions.  A cut between a background
    cooling and its barrier would show a cooling "that no barrier closes" (R0) of a programme whose whole
    holds every rule, so the cut moves back to just before that cooling."""
    from qccd.viz.render import shown_prefix
    p = programme()
    n = len(p.instructions)
    cool = next(k for k, i in enumerate(p.instructions) if i.type == "cool")
    barrier = next(k for k, i in enumerate(p.instructions) if i.type == "barrier")
    assert shown_prefix(p, n) == n and shown_prefix(p, n + 5) == n + 5      # the whole programme: as asked
    assert shown_prefix(p, cool) == cool                                    # before it opens
    for cut in range(cool + 1, barrier + 1):                                # the cooling without its barrier
        assert shown_prefix(p, cut) == cool
    assert shown_prefix(p, barrier + 1) == barrier + 1                      # its barrier is shown
    q = programme(background=False)                                         # an ordinary cooling moves no cut
    assert all(shown_prefix(q, cut) == cut for cut in range(1, len(q.instructions)))
