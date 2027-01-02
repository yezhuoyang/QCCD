"""Rules as an input: the assertion language, the rule sets, and what they decide.

The language is the authority on what a rule says, so it is held to the verifier it
restates: on the compiled examples and on programmes built to break a rule, the two agree
rule by rule.  A paper's rule set is held to the timed checker the same way
(`scratchpad`-free: both run here on schedules built in the test).
"""

from __future__ import annotations

import json
import gzip
from copy import deepcopy
from dataclasses import replace
from pathlib import Path

import pytest

from qccd.api import Machine
from qccd.cost.models import corrected_model
from qccd.ruleset import (FAILS, HOLDS, NOT_APPLICABLE, UNCHECKED, RuleSyntaxError, TERMS, check, load,
                          names, problems)
from qccd.ruleset.programme import programme_execution
from qccd.ruleset.syntax import parse, parse_formula, rule_text, show
from qccd.verify import verify

ROOT = Path(__file__).resolve().parents[1]


def _wise_schedule(d=3, kind="wise"):
    from qccd.verify.timed import TimedSchedule
    from qccd.repro.sched_jones import stim_program
    base = ROOT / "Reproduce/jones2025"
    with gzip.open(base / f"ours/grid_rot_d{d}_c2_{kind}.schedule.json.gz", "rt") as f:
        sched = TimedSchedule.from_json(json.load(f))
    return sched, stim_program(base / f"circuits/rotated_memory_z_d{d}_r1.stim")[0]


def _wise_rules(sched, circuit):
    from qccd.repro.models import jones_duration
    from qccd.ruleset import keeping_order
    from qccd.ruleset.schedule import schedule_execution
    exe = schedule_execution(sched, chain_order="physical", duration=jones_duration,
                             strict_clock=True, circuit=circuit)
    return {r.id: r for r in check(keeping_order(load("jones-wise")), exe).results}, exe


@pytest.mark.parametrize("d", [2, 3, 6, 12])
def test_jones_wise_rules_and_timed_applicability(d):
    res, _ = _wise_rules(*_wise_schedule(d))
    assert res["R4b"].verdict == res["R4d"].verdict == NOT_APPLICABLE
    assert "steps" in res["R4d"].reason
    assert all(r.verdict == HOLDS for key, r in res.items() if key not in ("R4b", "R4d"))
    assert res["R2"].verdict == res["R22"].verdict == HOLDS


def test_jones_wise_rejects_direct_wiring_schedule():
    res, exe = _wise_rules(*_wise_schedule(kind="ours"))
    assert res["R35"].verdict == FAILS
    assert not any("idle_sites" in o.facts for o in exe.ops)
    assert res["R37"].verdict == FAILS


def test_jones_wise_rejects_five_us_delayed_move():
    sched, circuit = _wise_schedule()
    move = next(e for e in sched.events if e.kind == "transit")
    bad = replace(move, t0=move.t0 + 5, t1=move.t1 + 5)
    sched = replace(sched, events=[bad if e.id == bad.id else e for e in sched.events])
    res, _ = _wise_rules(sched, circuit)
    assert res["R35"].verdict == FAILS


def test_jones_wise_geometry_rejects_uniform_false_cycle_without_changing_motion():
    sched, circuit = _wise_schedule()
    cycle = next(e for e in sched.events if e.kind == "split").t0
    sched = replace(sched, events=[replace(e, meta={**e.meta, "class": "split:S"})
                                   if e.kind == "split" and e.t0 == cycle else e for e in sched.events])
    res, exe = _wise_rules(sched, circuit)
    split = next(o for o in exe.ops if o.kind == "split")
    assert split.facts["motion"] == "split:S"  # the recorded label is kept as it was.
    assert split.facts["displacement"] == "split:N"
    assert res["R22"].verdict == HOLDS  # uniform strings alone do not detect this.
    assert res["R35"].verdict == FAILS


def test_jones_wise_opt_out_requires_each_idle_site_switch():
    sched, circuit = _wise_schedule()
    dev = deepcopy(sched.device)
    idle = next(t for t, ch in sched.chains.items() if not ch)
    dev.sites[idle].pop("broadcast_switch")
    res, _ = _wise_rules(replace(sched, device=dev), circuit)
    assert res["R37"].verdict == FAILS
    assert res["R35"].verdict == HOLDS


def test_jones_wise_transport_excludes_gates_on_idle_traps():
    from qccd.verify.timed import Event
    sched, circuit = _wise_schedule()
    ion = sched.qubits["1"]  # idle data qubit during the first layer
    trap = next(t for t, ch in sched.chains.items() if ion in ch)
    gate = Event(100000, "gate1", 60, 65, (ion,), at=trap,
                 meta={"op": "XRotation", "locks": [f"ion:{ion}", f"trap:{trap[1:]}"]})
    res, _ = _wise_rules(replace(sched, events=sched.events + [gate]), circuit)
    assert res["R36"].verdict == FAILS


def test_jones_wise_r2_still_rejects_two_ions_in_a_junction():
    sched, circuit = _wise_schedule()
    ion = next(e.ions[0] for e in sched.events if e.kind == "split")
    chains = deepcopy(sched.chains)
    next(ch for ch in chains.values() if ion in ch).append("probe")
    duplicated = [replace(e, id=e.id + 100000, ions=("probe",)) for e in sched.events
                  if e.kind in ("split", "transit", "j_enter", "j_exit", "merge")
                  and e.ions == (ion,) and e.meta["step"] == 1 and not e.meta["returning"]]
    res, _ = _wise_rules(replace(sched, chains=chains, events=sched.events + duplicated), circuit)
    assert res["R2"].verdict == FAILS


def judge(rs, m, prog, **kw):
    rs = load(rs) if isinstance(rs, str) else rs
    return {r.id: r for r in check(rs, programme_execution(prog, m.arch, corrected_model(), **kw)).results}


# ------------------------------------------------------------------------- the language

def test_a_rule_reads_as_written_and_prints_back():
    """A rule is written as QCCDCert writes an assertion, extended with a title and prose."""
    src = ('ruleset "t";\nparam k = 2;\n'
           'assert X1 "a site holds k"\n'
           '  about "words":\n'
           '  forall s:sites, t:instants.\n'
           '    occupancy(s, t) <= k;   // a comment\n')
    rs = parse(src)
    r = rs.rules[0]
    assert r.id == "X1" and r.about == "words"
    assert r.text == "forall s:sites, t:instants.\n  occupancy(s, t) <= k"
    assert show(r.formula) == "forall s:sites, t:instants. occupancy(s, t) <= k"
    assert show(r.formula, math=True) == "∀ s ∈ sites, t ∈ instants. occupancy(s, t) ≤ k"
    assert rule_text(r) == ('assert X1 "a site holds k"\n  about "words":\n'
                            '  forall s:sites, t:instants.\n    occupancy(s, t) <= k;')


def test_the_earlier_form_is_still_read_and_means_the_same():
    old = parse('ruleset "t"\nparam k = 2\nrule X1 "a site holds k"\n  about "words"\n'
                '  for all s in sites, t in instants:\n    occupancy(s, t) <= k   # a comment\n'
                'rule X2 "y"\n  when k > 1:\n  for some i in ions: i in ions implies true\n')
    new = parse('ruleset "t";\nparam k = 2;\nassert X1 "a site holds k"\n  about "words":\n'
                '  forall s:sites, t:instants. occupancy(s, t) <= k;\n'
                'assert X2 "y"\n  when k > 1:\n  exists i:ions. i in ions => true;\n')
    for a, b in zip(old.rules, new.rules):
        assert (a.id, a.title, a.about) == (b.id, b.title, b.about)
        assert show(a.formula) == show(b.formula)
        assert (a.when is None) == (b.when is None)
    assert show(new.rules[1].formula) == "exists i:ions. i in ions => true"


def test_an_assertion_needs_its_colon_and_semicolon():
    with pytest.raises(RuleSyntaxError, match="expected ':'"):
        parse('assert X1 "t" forall s:sites. true;\n')
    with pytest.raises(RuleSyntaxError, match="expected ';'"):
        parse('assert X1 "t": forall s:sites. true\nassert X2: true;\n')


@pytest.mark.parametrize("text, where", [
    ("forall s:sites occupancy(s, t)", "expected '.'"),
    ("for all s in sites occupancy(s, t)", "expected ':'"),
    ("for all s in : true", "expected a value"),
    ("count(x in ions where )", "expected a value"),
])
def test_a_mistake_names_its_place(text, where):
    with pytest.raises(RuleSyntaxError, match=where):
        parse_formula(text)


def test_an_unknown_word_or_name_is_refused_when_the_rule_set_is_read():
    with pytest.raises(RuleSyntaxError, match="capcity"):
        load('ruleset "x"\nrule X1 "t"\n  for all s in sites: capcity(s) > 0\n')
    with pytest.raises(RuleSyntaxError, match="'t'"):
        load('ruleset "x"\nrule X1 "t"\n  for all s in sites: occupancy(s, t) <= 2\n')


def test_core_rules_hold_in_every_rule_set_and_cannot_be_dropped():
    for n in names():
        assert {"R0", "R1", "R8", "R24"} <= set(load(n).ids), n
    with pytest.raises(RuleSyntaxError, match="core"):
        load('ruleset "x"\ninclude "standard"\ndrop R1\n')


def test_every_shipped_rule_set_uses_only_words_the_vocabulary_has():
    for n in names():
        assert problems(load(n)) == [], n


def test_a_resolved_rule_set_reads_back_as_itself():
    for n in names():
        rs = load(n)
        again = load(rs.text())
        assert again.ids == rs.ids and again.param_text == rs.param_text, n


def test_every_word_says_what_it_means():
    for t in TERMS.values():
        assert t.meaning and t.signature and t.group in ("hardware", "execution", "time",
                                                          "circuit", "model", "floorplan",
                                                          "machine"), t.name


# ------------------------------------------------------------------------- programmes

def test_the_compiled_examples_get_the_verifiers_verdicts():
    """The site's compiled examples: every rule both decide, decided the same way."""
    from qccd.arch import load as load_arch
    from qccd.ir.tsir import TSIR
    std = load("standard")
    base = ROOT / "qccd" / "site" / "compiled"
    if not base.exists():
        pytest.skip("the compiled examples are built with the site")
    n = 0
    for d in sorted(p for p in base.iterdir() if (p / "prog.cooled.tsir.json").exists()):
        meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        prog = TSIR.load(d / "prog.cooled.tsir.json")
        arch = load_arch(base / f"{meta['device']}.arch.json")
        old = set(verify(prog, arch, corrected_model()).rules.failed())
        new = check(std, programme_execution(prog, arch, corrected_model()))
        assert set(new.failed()) == old, d.name
        n += 1
    assert n >= 10


def _c2lr_matrix():
    """C2LR programmes on a 3 x 3 lattice (docs/c2lr.md): a swap step, the same trade by an enter, a
    `swap` instruction and an exit, an enter + gate + exit, the swap as plain moves, an exit by
    another diagonal, a bit on an edge leg, and a checkerboard step -- each judged under `c2lr` and
    `c2lr-demonstrated`."""
    from qccd.ir.tsir import TSIR, Instruction, Participant, swap_or_stay
    place = {"q0": "T0_1h", "q1": "T1_1v", "q4": "T0_0v"}

    def sos(d=None, toward=(), **kw):
        return dict(type="simd", cls="swap_or_stay", mode="inter",
                    template=swap_or_stay(d, toward, **kw))
    plain = dict(type="simd", cls="swap_or_stay", mode="inter", participants=(
        Participant("q0", "T0_1h", "T1_1v", ("T0_1h.b", "T1_1v.a")),
        Participant("q1", "T1_1v", "T0_1h", ("T1_1v.a", "T0_1h.b"))))
    gate = dict(type="gate", gate="MS", mode="intra", pairs=(("q0", "q1"),))
    cases = {
        "swap": [sos("WS", ["q0", "q1"])],
        "trade": [sos("WS", ["q0"]), dict(type="swap", pairs=(("q0", "q1"),), at=(1, 2)), sos("WS", ["q1"])],
        "enter gate exit": [sos("WS", ["q0"]), gate, sos("WS", ["q0"]), dict(type="cool", broadcast=True)],
        "plain swap": [plain],
        "exit by another diagonal": [sos("WS", ["q0"]), sos("WN", ["q0"])],
        "edge leg": [sos("WS", ["q4"])],
        "checkerboard": [sos(checkerboard={"parity": 0, "pairing": "P1"}, toward=["q0"])],
    }
    for name, steps in cases.items():
        prog = TSIR(name, "c2lr3x3")
        prog.add(Instruction(type="init", id=prog.next_id(), placement=dict(place)))
        for s in steps:
            prog.add(Instruction(id=prog.next_id(), **s))
        yield name, prog


@pytest.mark.parametrize("rs, forms", [("c2lr", None), ("c2lr-demonstrated", ("diagonal",))])
def test_c2lr_programmes_get_the_verifiers_verdicts(rs, forms):
    m = Machine.c2lr_grid(3, 3)
    cfg = {"c2lr_forms": forms} if forms else None
    seen = set()
    for name, prog in _c2lr_matrix():
        old = set(verify(prog, m.arch, corrected_model(), rule_config=cfg).rules.failed())
        new = set(check(load(rs), programme_execution(prog, m.arch, corrected_model(),
                                                     rule_config=cfg)).failed())
        # R44 (ions never pass each other, a core rule) is the rule language's alone, as R34 and
        # R42 are: the two crystals of a swap step, or of the same swap as plain moves, pass
        assert new - {"R44"} == old and ("R44" in new) == (name in ("swap", "plain swap")), (name, old, new)
        seen |= new
    assert {"R2", "R3", "R5", "R22", "R44", "C1", "C2", "C6"} <= seen


def test_capacity_and_its_counterexample():
    m = Machine.ring(3, 2, 2, name="ring6d")
    p = m.program("crowd", provenance="off")
    p.init({"d0": "S1", "d1": "S0", "d2": "S5"})
    p.move("d0", "S1", "S0")                   # S0 holds two, its capacity
    p.move("d2", "S5", "S0")                   # and now three
    res = judge("standard", m, p.build())
    assert res["R1"].verdict == FAILS and res["R1"].count >= 1
    assert "S0" in res["R1"].examples[0] and "3" in res["R1"].examples[0]


def test_an_ion_twice_in_a_step_is_found_in_every_step_and_one_step_is_indexed_at_a_time():
    """R8 pairs the operations of a step that share an ion.  The index it looks them up in holds
    the step being judged and no other: for every step at once it was 3 GB of a long programme."""
    from qccd.ruleset.evaluate import Evaluator
    m = Machine.ring(3, 2, 2, name="ring6d")
    p = m.program("twice", provenance="off")
    p.init({"d0": "S1", "d1": "S3"})
    for a, b in (("S1", "S0"), ("S0", "S1"), ("S1", "S0")):
        p.move("d0", a, b)
    prog = p.build()
    twice = [k for k, ins in enumerate(prog.instructions) if ins.type == "simd"][::2]
    for k in twice:
        ins = prog.instructions[k]
        prog.instructions[k] = replace(ins, participants=ins.participants * 2)
    exe = programme_execution(prog, m.arch, corrected_model())
    rules = load("standard")
    ev = Evaluator(exe, rules.params)
    res = ev.run(next(r for r in rules.rules if r.id == "R8"))
    assert res.verdict == FAILS and res.count == 4           # each pair, read both ways
    assert [s for s in range(3) if len(exe.ops_of(step=s)) == 2] == [0, 2]
    assert [[s for s in range(3) if f"step {s}" in said] for said in res.examples] == [[0], [0], [2], [2]]
    held = [v for key, v in ev._index.items() if key[0] == "ksim"]
    assert held
    for step, groups in held:
        assert {o.step for group in groups.values() for o in group} <= {step}


def test_operations_that_say_the_same_share_what_they_say():
    """A programme of 140,000 steps has five million operations on a few thousand routes: what one
    says is kept once, and nobody can change it for the others."""
    m = Machine.ring(3, 2, 2, name="ring6d")
    p = m.program("there and back", provenance="off")
    p.init({"d0": "S1"})
    for a, b in (("S1", "S0"), ("S0", "S1"), ("S1", "S0")):
        p.move("d0", a, b)
    exe = programme_execution(p.build(), m.arch, corrected_model())
    there, back, again = [o for o in exe.ops if o.kind == "move"]
    assert (there.path, there.rails, there.ions, there.text) == (again.path, again.rails, again.ions, again.text)
    for what in ("facts", "path", "rails", "ions", "text"):
        assert getattr(there, what) is getattr(again, what), what
    assert back.path == there.path[::-1] and back.rails is not there.rails
    assert exe.hops[0].src is exe.hops[2].src is there.path[0]
    with pytest.raises(TypeError):
        there.facts["malformed"] = True


def test_a_rule_written_by_hand_is_checked_with_no_code():
    """A rule this website has never seen, about a named site: the language alone decides."""
    m = Machine.ring(3, 2, 2, name="ring6d")
    p = m.program("visit", provenance="off")
    p.init({"d0": "S1"})
    p.move("d0", "S1", "S2")
    rs = load('ruleset "mine"\n'
              'rule X1 "No ion ever stands in S2"\n'
              '  for all i in ions, t in instants: position(i, t) != "S2"\n')
    res = judge(rs, m, p.build())
    assert res["X1"].verdict == FAILS and "S2" in res["X1"].examples[0]
    assert res["R1"].verdict == HOLDS        # the core rules come with every rule set


def test_a_quoted_name_given_to_a_word_is_that_thing():
    """`occupancy("S0", t)` is the occupancy of site S0 (it read 0, the string's, until
    2026-11-02); a name that names nothing is refused rather than read as an empty place; a word
    that is no thing's name (`can(s, "gate")`) stays a word."""
    m = Machine.ring(3, 2, 2, name="ring6d")
    p = m.program("crowd", provenance="off")
    p.init({"d0": "S1", "d1": "S0"})
    p.move("d0", "S1", "S0")
    rs = load('ruleset "named"\n'
              'rule N1 "S0 never holds two"\n'
              '  for all t in instants: occupancy("S0", t) <= 1\n'
              'rule N2 "d0 never stands in S0"\n'
              '  for all t in instants: position("d0", t) != "S0"\n'
              'rule N3 "S0 is equipped for gates"\n'
              '  can("S0", "gate") or not can("S0", "gate")\n'
              'rule N4 "a site that is not there"\n'
              '  for all t in instants: occupancy("S99", t) <= 1\n')
    res = judge(rs, m, p.build())
    assert res["N1"].verdict == FAILS and "2" in res["N1"].examples[0]
    assert res["N2"].verdict == FAILS
    assert res["N3"].verdict == HOLDS
    assert res["N4"].verdict == UNCHECKED and "nothing here is named 'S99'" in res["N4"].reason


def test_a_rule_that_needs_what_an_execution_lacks_does_not_apply():
    m = Machine.ring(3, 2, 2, name="ring6d")
    p = m.program("one", provenance="off")
    p.init({"d0": "S1"})
    p.move("d0", "S1", "S2")
    res = judge("standard", m, p.build())
    # no circuit was given: the circuit's rules do not apply, and say why
    assert res["R25"].verdict == NOT_APPLICABLE and "circuit" in res["R25"].reason
    assert res["R10"].verdict == NOT_APPLICABLE


# ------------------------------------------------------------------------- schedules

def _line_schedule(gates_on_one_trap_overlap: bool):
    from qccd.verify.timed import Event, PortGraph, TimedSchedule
    dev = PortGraph(sites={"T0": {"capacity": 3, "ports": {"s0": "R"}},
                           "T1": {"capacity": 3, "ports": {"s0": "L"}}},
                    segments={"s0": ("T0", "T1")})
    t = 50.0 if gates_on_one_trap_overlap else 100.0
    ev = [Event(0, "gate", 0.0, 100.0, ("a", "b"), at="T0"),
          Event(1, "gate", t, t + 100.0, ("a", "c"), at="T0")]
    return TimedSchedule("line", dev, {"T0": ["a", "b", "c"], "T1": []}, ev)


@pytest.mark.parametrize("overlap", [False, True])
def test_a_papers_rule_set_agrees_with_the_timed_checker(overlap):
    from qccd.repro import models
    from qccd.verify.timed import check as timed_check
    from qccd.ruleset import check_schedule
    sched = _line_schedule(overlap)
    circ = [("a", "b"), ("a", "c")]
    old = timed_check(sched, models.QCCDSIM, circuit=circ)
    new = {r.id: r for r in check_schedule("qccdsim", sched, circuit=circ).results}
    assert (old.checks["ion_serial"] == "failed") == (new["R8"].verdict == FAILS) == overlap
    assert (old.checks["trap_serial"] == "failed") == (new["R27"].verdict == FAILS) == overlap
    assert new["R24"].verdict == HOLDS
    # a gate that starts before the previous one on its qubit is over is out of order too
    assert (new["R25"].verdict == FAILS) == overlap
    assert new["R29"].verdict == NOT_APPLICABLE      # no clock was given


@pytest.mark.parametrize("reordered", [False, True])
def test_transport_stamped_with_a_gate_does_not_carry_it_out(reordered):
    """R25 and R26 order a qubit's operations by the instructions that act on its state.  The
    race-track pass stamps the split after a gate layer with the whole layer, so the split can end
    after a qubit's next operation begins: that is no reorder (the user's decision, 2026-11-02).
    The next operation starting before the gate itself is one."""
    from qccd.ruleset.model import CircuitOpData
    m = Machine.ring(3, 2, 2, name="ring6d")
    p = m.program("layer", provenance="off")
    p.init({"d0": "S0", "d1": "S0"})
    if reordered:
        p.measure(["d0"], op=1)
    p.gate("cx", [["d0", "d1"]], op=0)
    if not reordered:
        p.measure(["d0"], op=1)
    p.move("d1", "S0", "S1", op=0)              # the split, stamped with the cx
    circ = [CircuitOpData(0, "cx", ("d0", "d1"), ("control", "target")), CircuitOpData(1, "measure", ("d0",))]
    rs = load('ruleset "order"\nuse R0, R1, R8, R24, R25, R26\n')
    res = judge(rs, m, p.build(), circuit=circ)
    assert res["R25"].verdict == res["R26"].verdict == (FAILS if reordered else HOLDS)


def test_two_ions_moving_opposite_ways_along_a_loop_in_one_step_break_r11():
    """R11 is decided once per step and loop (a shortcut for `for all a, b ... : shift(a) =
    shift(b)`); it must still see two ions on one loop going opposite ways."""
    m = Machine.ring(3, 2, 2, name="ring6d")
    p = m.program("both ways", provenance="off")
    p.init({"d0": "S1", "d1": "S4"})
    p.simd("shuttle", [["d0", "S1", "S2"], ["d1", "S4", "S3"]])
    res = judge("standard", m, p.build())
    old = set(verify(p.build(), m.arch, corrected_model()).rules.failed())
    assert res["R11"].verdict == FAILS and "R11" in old
