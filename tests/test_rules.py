"""Negative tests for the rules.  A check that cannot fail is not a check.

Every rule the verifier reports as *passing* on the shipped schedule is exercised here
against a program built to break it, so that a green R-something means the check ran and
found nothing rather than that it was never able to fire.

The programs are tiny and hand-written on purpose: a rule violation should be obvious
from reading the fixture.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from qccd.arch import Architecture, SCHEMA_VERSION  # noqa: E402
from qccd.cost import corrected_model, deck_model  # noqa: E402
from qccd.ir import TSIR, Instruction, Participant, loop_shift, validate_program  # noqa: E402
from qccd.verify import ReplayError, replay, rule_statements, verify  # noqa: E402

# --------------------------------------------------------------------------- fixture

PRIMS = {
    "shuttle_segment": {"curve": [{"us": 5, "quanta": 0.1, "table": "qccdsim_jones"}]},
    "junction_cross": {
        "curve_by_degree": {
            "3": [{"us": 100, "quanta": 3.0, "table": "qccdsim_jones"}],
            "4": [{"us": 120, "quanta": 3.0, "table": "qccdsim_jones"}],
        }
    },
    "split": {"curve": [{"us": 80, "quanta": 6.0, "table": "qccdsim_jones"}]},
    "merge": {"curve": [{"us": 80, "quanta": 6.0, "table": "qccdsim_jones"}]},
    "ms_gate": {"us": 25, "fidelity_at_n0": 0.998, "error_vs_quanta": "linear:2.0e-3",
                "max_quanta": 1.0},
    "gate_swap": {"gates": 3},
    "ion_swap": {"curve": [{"us": 200, "quanta": 2.0, "table": "qccdsim_jones"}]},
    "measure": {"us": 120},
    "reset": {"us": 50},
    "cool": {"us": 300, "removes_quanta": "all", "broadcastable": True},
}

ZONES = {
    "gatezone": {"capacity": 2, "gate": True, "spam": True, "cool": True},
    "quiet": {"capacity": 2, "gate": False, "spam": False, "cool": True},
    "big": {"capacity": 32, "gate": True, "spam": True, "cool": True},
}


def tiny_ring(verticals: int = 2, zone: str = "gatezone") -> Architecture:
    """An 8-slot ring with `verticals` dock spurs.  Docks are S0 and S4."""
    return Architecture.from_json(
        {
            "name": "tiny_ring",
            "schema_version": SCHEMA_VERSION,
            "geometry": {
                "generator": "ring",
                "params": {"width": 4, "height": 2, "verticals": verticals,
                           "site_zone": zone, "ancilla_zone": "gatezone"},
            },
            "zone_types": ZONES,
            "primitives": PRIMS,
            "control": {
                "model": "simd_classes",
                "max_simd_classes_per_cycle": 1,
                "classes": {
                    "generator": "x_junction_grid",
                    "count": 18,
                    "extra": [
                        {"id": "rotate_cw", "type": "shift", "orbit": "L0", "delta": 1},
                        {"id": "rotate_ccw", "type": "shift", "orbit": "L0", "delta": -1},
                        {"id": "dock", "type": "shift", "orbit": "spurs",
                         "entails": ["split", "merge"]},
                        {"id": "undock", "type": "shift", "orbit": "spurs",
                         "entails": ["split", "merge"]},
                        {"id": "nudge", "type": "shift", "orbit": "L0"},
                    ],
                },
            },
            "heating": {"anomalous_rate_quanta_per_ms": 0.0},
            "species": {"T_coh_s": 600},
        }
    )


def prog_of(*instrs: Instruction, name: str = "t") -> TSIR:
    return TSIR(name=name, arch_spec="inline", instructions=list(instrs))


def init(**placement) -> Instruction:
    return Instruction(type="init", id=0, placement=placement,
                       quanta={k: 0.0 for k in placement})


def fired(report, rule: str) -> list[str]:
    return [str(v) for v in report.rules.violations if v.rule == rule]


def run(prog, arch, model=None):
    return verify(prog, arch, model or deck_model(), check_metrics=False)


# --------------------------------------------------------------------------- sanity


def test_a_legal_program_fires_nothing():
    arch = tiny_ring()
    prog = prog_of(
        init(d0="S1", d1="S2"),
        Instruction(type="simd", id=1, cls="rotate_cw", mode="inter",
                    template=loop_shift("L0", 1)),
    )
    report = run(prog, arch)
    assert report.rules.ok(), report.rules.summary()


def test_every_rule_the_verifier_claims_has_a_statement_and_a_source():
    stmts = rule_statements()
    for rule in ("R1", "R2", "R3", "R4", "R4b", "R5", "R6", "R6b", "R7", "R7b",
                 "R7c", "R8", "R9", "R10", "R11", "R12", "R13", "R14", "R15",
                 "R16", "R17", "R18", "R19", "R20", "R21", "R22"):
        assert stmts[rule]["statement"]
        assert stmts[rule]["sources"]


# --------------------------------------------------------------------------- R1


def test_r1_fires_when_a_site_overflows():
    arch = tiny_ring()
    prog = prog_of(
        init(d0="S1", d1="S2", d2="S3"),
        # three ions converge on S2: capacity is 2
        Instruction(
            type="simd", id=1, cls="nudge", mode="inter",
            participants=(
                Participant("d0", "S1", "S2"),
                Participant("d2", "S3", "S2"),
            ),
        ),
    )
    report = run(prog, arch)
    assert fired(report, "R1")


# --------------------------------------------------------------------------- R2


def test_r2_fires_when_two_ions_share_a_junction():
    arch = tiny_ring()
    assert arch.device.degree("S0") == 3
    prog = prog_of(
        init(d0="S0", d1="S1"),
        Instruction(type="simd", id=1, cls="nudge", mode="inter",
                    participants=(Participant("d1", "S1", "S0"),)),
    )
    report = run(prog, arch)
    assert fired(report, "R2")


def test_r2_fires_when_two_ions_cross_one_junction_in_a_cycle():
    arch = tiny_ring()
    prog = prog_of(
        init(d0="S1", d1="A0"),
        Instruction(
            type="simd", id=1, cls="nudge", mode="inter",
            participants=(
                Participant("d0", "S1", "S0"),
                Participant("d1", "A0", "S0"),
            ),
        ),
    )
    report = run(prog, arch)
    assert fired(report, "R2")


# --------------------------------------------------------------------------- R3


def test_r3_fires_when_a_segment_carries_two_ions():
    arch = tiny_ring()
    prog = prog_of(
        init(d0="S1", d1="S2"),
        Instruction(
            type="simd", id=1, cls="nudge", mode="inter",
            participants=(
                Participant("d0", "S1", "S2"),
                Participant("d1", "S2", "S1"),
            ),
        ),
    )
    report = run(prog, arch)
    assert fired(report, "R3")


# --------------------------------------------------------------------------- R4


def test_r4_fires_on_an_undeclared_movement_class():
    arch = tiny_ring()
    prog = prog_of(
        init(d0="S1"),
        Instruction(type="simd", id=1, cls="teleport", mode="inter",
                    participants=(Participant("d0", "S1", "S2"),)),
    )
    report = run(prog, arch)
    assert fired(report, "R4")


# --------------------------------------------------------------------------- R4b


def test_r4b_fires_when_a_cycle_mixes_transport_and_gates():
    arch = tiny_ring()
    prog = prog_of(
        init(d0="S1", d1="S2"),
        Instruction(type="simd", id=1, cls="nudge", mode="inter", gate="CX",
                    pairs=(("d0", "d1"),),
                    participants=(Participant("d0", "S1", "S0"),)),
    )
    report = run(prog, arch)
    assert fired(report, "R4b")


def test_r4b_fires_on_a_missing_mode():
    arch = tiny_ring()
    prog = prog_of(
        init(d0="S1"),
        Instruction(type="simd", id=1, cls="nudge",
                    participants=(Participant("d0", "S1", "S2"),)),
    )
    report = run(prog, arch)
    assert fired(report, "R4b")


# --------------------------------------------------------------------------- R5


def test_r5_fires_when_two_ions_exchange_across_one_segment():
    arch = tiny_ring()
    prog = prog_of(
        init(d0="S1", d1="S2"),
        Instruction(
            type="simd", id=1, cls="nudge", mode="inter",
            participants=(
                Participant("d0", "S1", "S2"),
                Participant("d1", "S2", "S1"),
            ),
        ),
    )
    report = run(prog, arch)
    assert fired(report, "R5")


# --------------------------------------------------------------------------- R6


def test_r6_fires_on_a_gate_in_a_zone_that_cannot_gate():
    arch = tiny_ring(zone="quiet")
    prog = prog_of(
        init(d0="S1", d1="S1"),
        Instruction(type="gate", id=1, gate="CX", mode="intra",
                    pairs=(("d0", "d1"),), sites=("S1",)),
    )
    report = run(prog, arch)
    assert fired(report, "R6")


# --------------------------------------------------------------------------- R6b


def test_r6b_fires_when_the_pair_is_not_co_located():
    arch = tiny_ring()
    prog = prog_of(
        init(d0="S1", d1="S2"),
        Instruction(type="gate", id=1, gate="CX", mode="intra",
                    pairs=(("d0", "d1"),), sites=("S1",)),
    )
    report = run(prog, arch)
    assert fired(report, "R6b")


# --------------------------------------------------------------------------- R7


def test_r7_fires_when_a_gate_is_too_hot_and_cooling_clears_it():
    arch = tiny_ring()
    model = corrected_model()
    hot = prog_of(
        init(d0="S1", d1="S2"),
        # one junction crossing is 3.0 quanta against a 1.0 budget
        Instruction(type="simd", id=1, cls="nudge", mode="inter",
                    participants=(Participant("d0", "S1", "S0"),)),
        Instruction(type="simd", id=2, cls="nudge", mode="inter",
                    participants=(Participant("d1", "S2", "S1"),)),
        Instruction(type="simd", id=3, cls="nudge", mode="inter",
                    participants=(Participant("d0", "S0", "S1"),)),
        Instruction(type="gate", id=4, gate="CX", mode="intra",
                    pairs=(("d0", "d1"),), sites=("S1",)),
    )
    report = verify(hot, arch, model, check_metrics=False)
    assert fired(report, "R7")

    cooled = prog_of(*hot.instructions[:-1],
                     Instruction(type="cool", id=90, broadcast=True),
                     hot.instructions[-1])
    report2 = verify(cooled, arch, model, check_metrics=False)
    assert not fired(report2, "R7")


def test_r7_does_not_fire_under_a_model_that_tracks_no_heating():
    arch = tiny_ring()
    prog = prog_of(
        init(d0="S1", d1="S2"),
        Instruction(type="simd", id=1, cls="nudge", mode="inter",
                    participants=(Participant("d0", "S1", "S0"),)),
        Instruction(type="simd", id=2, cls="nudge", mode="inter",
                    participants=(Participant("d0", "S0", "S1"),)),
        Instruction(type="gate", id=3, gate="CX", mode="intra",
                    pairs=(("d0", "d1"),), sites=("S1",)),
    )
    report = run(prog, arch)
    assert not fired(report, "R7")
    assert "R7" in report.rules.passed()


# --------------------------------------------------------------------------- R8


def test_r8_fires_when_one_ion_participates_twice_in_a_cycle():
    arch = tiny_ring()
    prog = prog_of(
        init(d0="S1"),
        Instruction(
            type="simd", id=1, cls="nudge", mode="inter",
            participants=(
                Participant("d0", "S1", "S2"),
                Participant("d0", "S1", "S0"),
            ),
        ),
    )
    report = run(prog, arch)
    assert fired(report, "R8")
    # and the state stays coherent while the rule reports it: no ion is lost, no
    # occupancy counter goes negative
    res = replay(prog, arch, deck_model(), check_rules=False)
    assert set(res.final_positions) == {"d0"}


# --------------------------------------------------------------------------- R9


def test_r9_fires_on_a_false_claim():
    arch = tiny_ring()
    prog = prog_of(
        init(d0="S1"),
        Instruction(type="simd", id=1, cls="rotate_cw", mode="inter",
                    template=loop_shift("L0", 1), cost=999.0, steps=42),
    )
    prog.metrics = {"total_cost": 12345, "total_steps": 7}
    report = verify(prog, arch, deck_model())
    msgs = fired(report, "R9")
    assert any("total_cost" in m for m in msgs)
    assert any("total_steps" in m for m in msgs)
    assert any("cost: claimed 999" in m for m in msgs)


def test_r9_is_skipped_rather_than_failed_under_a_different_model():
    arch = tiny_ring()
    prog = prog_of(
        init(d0="S1"),
        Instruction(type="simd", id=1, cls="rotate_cw", mode="inter",
                    template=loop_shift("L0", 1)),
    )
    prog.metrics = {"total_cost": 1.0}
    prog.meta = {"metrics_model": "deck"}
    assert verify(prog, arch, deck_model()).rules.ok()
    corrected = verify(prog, arch, corrected_model())
    assert not fired(corrected, "R9")
    assert "R9" in corrected.rules.skipped


# --------------------------------------------------------------------------- R11


def test_r11_fires_when_a_cycle_moves_both_ways_along_one_loop():
    arch = tiny_ring()
    prog = prog_of(
        init(d0="S1", d1="S5"),
        Instruction(
            type="simd", id=1, cls="nudge", mode="inter",
            participants=(
                Participant("d0", "S1", "S2"),
                Participant("d1", "S5", "S4"),
            ),
        ),
    )
    report = run(prog, arch)
    assert fired(report, "R11")


def test_r11_fires_when_the_architecture_cannot_price_a_degree():
    """A degree-4 node with no degree-4 junction curve is an unpriceable junction."""
    prims = {k: v for k, v in PRIMS.items()}
    prims["junction_cross"] = {
        "curve_by_degree": {"3": [{"us": 100, "quanta": 3.0, "table": "qccdsim_jones"}]}
    }
    doc = {
        "name": "unpriced",
        "schema_version": SCHEMA_VERSION,
        "geometry": {"generator": "grid", "params": {"a": 3, "b": 3, "site_zone": "gatezone"}},
        "zone_types": ZONES,
        "primitives": prims,
    }
    arch = Architecture.from_json(doc)
    assert 4 in {arch.device.degree(n) for n in arch.device.junction_nodes}
    prog = prog_of(init(d0="T0_0h"))
    report = run(prog, arch)
    assert any("degree 4" in m for m in fired(report, "R11"))


# --------------------------------------------------------------------------- R12


def test_r12_fires_on_two_gates_in_one_trap():
    arch = tiny_ring(zone="big")
    prog = prog_of(
        init(d0="S1", d1="S1", d2="S1", d3="S1"),
        Instruction(type="gate", id=1, gate="CX", mode="intra",
                    pairs=(("d0", "d1"), ("d2", "d3")), sites=("S1",)),
    )
    report = run(prog, arch)
    assert fired(report, "R12")


# --------------------------------------------------------------------------- R13


def test_r13_fires_on_a_gate_in_a_long_chain():
    arch = tiny_ring(zone="big")
    ions = {f"d{i}": "S1" for i in range(17)}
    prog = prog_of(
        init(**ions),
        Instruction(type="gate", id=1, gate="CX", mode="intra",
                    pairs=(("d0", "d1"),), sites=("S1",)),
    )
    report = run(prog, arch)
    assert fired(report, "R13")


# --------------------------------------------------------------------------- R14


def test_r14_fires_when_an_ion_splits_out_of_a_crowded_trap():
    arch = tiny_ring(zone="big")
    prog = prog_of(
        init(d0="S0", d1="S0", d2="S0"),
        Instruction(type="simd", id=1, cls="dock", mode="inter",
                    participants=(Participant("d0", "S0", "A0", via=("V0",)),)),
    )
    report = run(prog, arch)
    assert fired(report, "R14")


def _chain_rules(prog, arch) -> dict[str, int]:
    """The rule-set language's verdict on the chain-order rules (R0, R34, R42 are core, and judged
    only there): rule id -> failures."""
    from qccd.ruleset import FAILS, check, load
    from qccd.ruleset.programme import programme_execution
    return {r.id: r.count for r in check(load("standard"), programme_execution(prog, arch, deck_model())).results
            if r.verdict == FAILS and r.id in ("R0", "R34", "R42")}


def _dock_d0(id_: int) -> Instruction:
    return Instruction(type="simd", id=id_, cls="dock", mode="inter",
                       participants=(Participant("d0", "S0", "A0", via=("V0",)),))


def test_physical_swaps_walk_an_ion_to_its_end_and_then_it_may_leave():
    """Swap means a physical swap (2026-12-03): two neighbours of one chain exchange places.  d0
    stands at position 1 of S0 and leaves by the far end, so two swaps bring it there first."""
    from qccd.verify.chains import Chains
    arch = tiny_ring(zone="big")
    ch = Chains(arch.device)
    ch.start({"d0": "S0", "d1": "S0", "d2": "S0"})
    need = ch.exits([("d0", "S0", "A0", "V0", "V0")])["S0"]
    assert need == [("d0", "d1", 1), ("d0", "d2", 2)]
    swaps = [Instruction(type="swap", id=k + 1, pairs=((a, b),), at=(j, j + 1)) for k, (a, b, j) in enumerate(need)]
    bare = prog_of(init(d0="S0", d1="S0", d2="S0"), _dock_d0(1))
    assert fired(run(bare, arch), "R14") and _chain_rules(bare, arch) == {"R42": 1}
    paid = prog_of(init(d0="S0", d1="S0", d2="S0"), *swaps, _dock_d0(3))
    report = run(paid, arch)
    assert not fired(report, "R14") and _chain_rules(paid, arch) == {}
    # one waveform a step: each swap lasts the machine's ion_swap and heats both of its ions
    res = replay(paid, arch, corrected_model(), check_rules=False, keep_cycles=True)
    assert [round(c.t1 - c.t0, 6) for c in res.cycles if c.type == "swap"] == [200.0, 200.0]


def test_r0_holds_a_swap_to_two_neighbours_at_the_positions_it_states():
    arch = tiny_ring(zone="big")
    start = init(d0="S0", d1="S0", d2="S0")
    far = prog_of(start, Instruction(type="swap", id=1, pairs=(("d0", "d2"),), at=(1, 2)))
    assert _chain_rules(far, arch) == {"R0": 1}
    wrong = prog_of(start, Instruction(type="swap", id=1, pairs=(("d0", "d1"),), at=(2, 3)))
    assert _chain_rules(wrong, arch) == {"R0": 1}
    apart = prog_of(init(d0="S0", d1="S1"), Instruction(type="swap", id=1, pairs=(("d0", "d1"),), at=(1, 2)))
    assert "R0" in _chain_rules(apart, arch), "two ions in two sites are no pair of neighbours"
    ok = prog_of(start, Instruction(type="swap", id=1, pairs=(("d1", "d2"),), at=(2, 3)))
    assert _chain_rules(ok, arch) == {}


def _r44(prog, arch) -> list[str]:
    """R44's failures under the rule language (a core rule, judged only there): its examples."""
    from qccd.ruleset import FAILS, check, load
    from qccd.ruleset.programme import programme_execution
    got = {r.id: r for r in check(load("standard"), programme_execution(prog, arch, deck_model())).results}
    return list(got["R44"].examples) if got["R44"].verdict == FAILS else []


def _nudge(*parts: Participant) -> Instruction:
    return Instruction(type="simd", id=1, cls="nudge", mode="inter", participants=parts)


def test_r44_ions_never_pass_each_other():
    """R44, a core rule (the project lead, 2026-12-03): no transport carries one ion past another --
    not two ions on one rail the opposite ways in a step, not one through a trap where another stands.
    Two ions trade places only by a physical swap, which the programme writes and pays for."""
    arch = tiny_ring(zone="big")
    from qccd.verify.chains import passing
    crossing = prog_of(init(d0="S1", d1="S2"), _nudge(Participant("d0", "S1", "S2"), Participant("d1", "S2", "S1")))
    got = _r44(crossing, arch)
    assert len(got) == 2 and "move d0 S1" in got[0] and "move d1 S2" in got[1], got
    why = passing([("d0", [("E1", "S1", "S2")]), ("d1", [("E1", "S2", "S1")])], {}, {"S1", "S2"})
    assert why == {"d0": "d1 on rail E1, travelling the other way in the same step",
                   "d1": "d0 on rail E1, travelling the other way in the same step"}
    through = prog_of(init(d0="S1", d1="S2"), _nudge(Participant("d0", "S1", "S3", via=("E1", "E2"))))
    got = _r44(through, arch)
    assert len(got) == 1 and "move d0 S1" in got[0], got
    why = passing([("d0", [("E1", "S1", "S2"), ("E2", "S2", "S3")])], {"S2": ["d1"]}, {"S1", "S2", "S3"})
    assert why == {"d0": "d1 standing in S2, which its route runs through"}
    # a train one way passes nobody, and nor does the same route through an empty trap
    train = prog_of(init(d0="S1", d1="S2"), _nudge(Participant("d0", "S1", "S2"), Participant("d1", "S2", "S3")))
    assert _r44(train, arch) == []
    assert _r44(prog_of(init(d0="S1", d1="S5"), _nudge(Participant("d0", "S1", "S3", via=("E1", "E2")))), arch) == []
    # the trade the crossing meant: the two merged into one trap, a physical swap, and a split
    merged = prog_of(init(d0="S1", d1="S2"), _nudge(Participant("d0", "S1", "S2")),
                     Instruction(type="swap", id=2, pairs=(("d0", "d1"),), at=(1, 2)),
                     Instruction(type="simd", id=3, cls="nudge", mode="inter",
                                 participants=(Participant("d1", "S2", "S1"),)))
    assert _r44(merged, arch) == [] and _chain_rules(merged, arch) == {}


def test_r34_a_broadcast_pulse_reaches_one_chain_position():
    """Every machine (Ke Sun, 2026-12-03): a laser step reaches the ions at one position of chains of
    one length; at position 1 of S1 and position 2 of S2 it is two steps.  (`arity=1`: the ions are a
    batch of one-ion pulses, not one gate on two.)"""
    arch = tiny_ring(zone="big")
    start = init(a="S1", b="S1", c="S2", d="S2")
    one = prog_of(start, Instruction(type="gate", id=1, gate="R", mode="intra", ions=("a", "c"), arity=1, at=(1,)))
    assert _chain_rules(one, arch) == {}
    two = prog_of(start, Instruction(type="gate", id=1, gate="R", mode="intra", ions=("a", "d"), arity=1))
    assert _chain_rules(two, arch) == {"R34": 1}
    # a stated position the order does not have is R0's: both pulses miss it
    said = prog_of(start, Instruction(type="gate", id=1, gate="R", mode="intra", ions=("a", "c"), arity=1, at=(2,)))
    assert _chain_rules(said, arch) == {"R0": 2}


def test_the_chain_order_pass_is_checked_as_the_verified_pipeline_records_it():
    """`chain_order.explicit` writes the swaps and splits a programme from a compiler that keeps no
    order needs; `chain_order.check` (recorded by `qccd.compile.driver` as a transport-synthesis
    stage) passes it, and refuses a copy that changed an angle, lost a swap or dropped an op."""
    import copy
    from qccd.compile.chain_order import check, explicit
    arch = tiny_ring(zone="big")
    native = prog_of(init(d0="S0", d1="S0", d2="S0", c="S1", e="S1"),
                     Instruction(type="gate", id=1, gate="R", mode="intra", ions=("d0", "e"), arity=1,
                                 params=((0.5,), (0.25,))),
                     _dock_d0(2))
    assert _chain_rules(native, arch) == {"R34": 1, "R42": 1}
    ordered, _cert, report = explicit(native, None, arch, model=deck_model())
    assert report == {"swaps": 2, "swapped": 2, "splits": 1, "unswappable": 0}
    assert check(native, ordered, arch, model=deck_model()) == (True, [])
    assert _chain_rules(ordered, arch) == {}

    def tampered(edit):
        p = copy.deepcopy(ordered)
        edit(p)
        return check(native, p, arch, model=deck_model())
    def angle(p):
        g = next(i for i in p.instructions if i.type == "gate")
        p.instructions[p.instructions.index(g)] = Instruction.from_json({**g.to_json(), "params": [[0.75]]})
    ok, msgs = tampered(angle)
    assert not ok and "operands or angles changed" in msgs[0]
    # the last swap left out: d0 leaves from position 2 of 3 (R42); the first left out, the second
    # names two ions that are no neighbours (R0)
    ok, msgs = tampered(lambda p: p.instructions.remove([i for i in p.instructions if i.type == "swap"][-1]))
    assert not ok and any(m.startswith("R42") for m in msgs)
    ok, msgs = tampered(lambda p: p.instructions.remove([i for i in p.instructions if i.type == "swap"][0]))
    assert not ok and any(m.startswith("R0") for m in msgs)
    ok, msgs = tampered(lambda p: p.instructions.remove(next(i for i in p.instructions if i.type == "simd")))
    assert not ok and "not all there" in msgs[0]


def test_a_split_by_position_keeps_every_witness_on_a_part_stamped_with_its_op():
    """A laser instruction split by position keeps its certificate's joins: the circuit ops it is
    stamped with are no list per operand (here op 7 is e's and op 3 is d0's, stamped [7, 3]), so
    each op goes with the ions of its qubits (the certificate's map), and every witness names a part
    that claims its op -- R10's order check reads the stamps the same way -- the
    cross-check every page's circuit pane makes (`qccd.ir.source_map`)."""
    from qccd.compile.chain_order import explicit
    from qccd.ir.source_map import _cross_check
    arch = tiny_ring(zone="big")
    native = prog_of(init(d0="S0", d1="S0", d2="S0", c="S1", e="S1"),
                     Instruction(type="gate", id=1, gate="R", mode="intra", ions=("d0", "e"), arity=1,
                                 params=((0.5,), (0.25,)), meta={"op": [7, 3]}))
    cert = {"map": {"0": "d0", "1": "e"}, "circuit_ops": [{"i": 3, "qubits": [0]}, {"i": 7, "qubits": [1]}],
            "gates": [{"dag": 3, "instr": 1, "ions": ["d0"]}, {"dag": 7, "instr": 1, "ions": ["e"]}]}
    ordered, c, report = explicit(native, cert, arch, model=deck_model())
    assert report["splits"] == 1
    stamped = {i.id: i.meta["op"] for i in ordered.instructions if i.type == "gate"}
    assert sorted(stamped.values()) == [[3], [7]]
    _cross_check(c, {str(k): v for k, v in stamped.items()})
    assert {g["dag"]: stamped[g["instr"]] for g in c["gates"]} == {3: [3], 7: [7]}


def test_r14_is_silent_at_capacity_two_where_every_ion_is_at_an_edge():
    arch = tiny_ring()
    prog = prog_of(
        init(d0="S0", a0="A0"),
        Instruction(type="simd", id=1, cls="dock", mode="inter",
                    participants=(Participant("d0", "S0", "A0", via=("V0",)),)),
    )
    report = run(prog, arch)
    assert not fired(report, "R14")


# --------------------------------------------------------------------------- misc


def test_replay_rejects_an_ion_that_is_not_where_the_instruction_says():
    arch = tiny_ring()
    prog = prog_of(
        init(d0="S1"),
        Instruction(type="simd", id=1, cls="nudge", mode="inter",
                    participants=(Participant("d0", "S3", "S4"),)),
    )
    with pytest.raises(ReplayError, match="declared at"):
        replay(prog, arch, deck_model())


def test_replay_rejects_a_via_that_does_not_reach_the_declared_destination():
    arch = tiny_ring()
    prog = prog_of(
        init(d0="S0"),
        Instruction(type="simd", id=1, cls="dock", mode="inter",
                    participants=(Participant("d0", "S0", "S1", via=("V0",)),)),
    )
    with pytest.raises(ReplayError, match="via"):
        replay(prog, arch, deck_model())


def test_program_validation_catches_shape_errors():
    prog = prog_of(
        Instruction(type="simd", id=0, participants=()),
        # three ions is neither a pair nor a single-qubit gate
        Instruction(type="gate", id=0, ions=("a", "b", "c")),
    )
    errors = validate_program(prog)
    assert any("must open with `init`" in e for e in errors)
    assert any("duplicate instruction id" in e for e in errors)
    assert any("carries no class" in e for e in errors)
    assert any("neither participants nor a template" in e for e in errors)
    assert any("two `ions`, or one `ion`" in e for e in errors)


def test_a_gate_may_carry_one_ion_for_a_single_qubit_operation():
    """A one-operand `gate` is legal: it is a single-qubit rotation.

    Before a compiler from a general circuit existed, every gate in the system was an
    entangling contact and the IR said so.  A QASM front end has to be able to emit
    "rotate this ion", and without the one-operand form the IR could express an ESM
    schedule and nothing else.
    """
    prog = prog_of(
        init(d0="S0"),
        Instruction(type="gate", id=1, gate="R", mode="intra", ions=("d0",)),
    )
    # `prog_of` does not advance the id allocator, so ignore that unrelated complaint
    errors = [e for e in validate_program(prog) if "id_seq" not in e]
    assert errors == []


def test_unknown_template_kind_is_rejected():
    arch = tiny_ring()
    prog = prog_of(
        init(d0="S1"),
        Instruction(type="simd", id=1, cls="rotate_cw", mode="inter",
                    template={"kind": "wiggle", "loop": "L0", "delta": 1}),
    )
    with pytest.raises(ReplayError, match="template kind"):
        replay(prog, arch, deck_model())


def test_multi_hop_template_decomposes_into_unit_cycles():
    arch = tiny_ring()
    prog = prog_of(
        init(d0="S0"),
        Instruction(type="simd", id=1, cls="rotate_cw", mode="inter",
                    template=loop_shift("L0", 3)),
    )
    res = replay(prog, arch, deck_model(), check_rules=False)
    assert res.final_positions["d0"] == "S3"
    assert res.hops_by_class["rotate_cw"] == 3
    assert len([c for c in res.cycles if c.type == "simd"]) == 3
