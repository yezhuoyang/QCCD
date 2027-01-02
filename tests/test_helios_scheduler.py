"""The dedicated Helios scheduler and what it needs (qccd/compile/helios_scheduler.py).

The Helios paper (arXiv:2511.05465, Sec. II.3; the slides' H8, H9) cools a batch of sixteen once, gates the
four pairs in two-qubit zones, shifts every pair one zone, re-cools briefly and gates the other four, and
takes ions through the junction one behind another.  Four pieces say so here, and each is tested:

* the machine option (`qccd.arch.helios.shift_machine`, a Goal 3 point's `scheduler`): zone rails that carry
  a pair, a re-cool, a following time; and a transport time scale that keeps each step's heat;
* the replay: a FOLLOWING step (`meta.train = "follow"`) overlaps the step it follows, and a RE-COOL (`cool`
  with `meta.recool`) takes the machine's re-cool time; only a machine that prices them plays them;
* the rule language: the words `recool` and `shifted_whole_since_cooled`, the catalogue's HS8 and the rule
  set `helios-shift`;
* the scheduler itself, reached as `background_cool` is: a flag of the router and of a Goal 3 point.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "goals" / "goal3"))

from qccd.arch.device import Architecture                      # noqa: E402
from qccd.cost.models import corrected_model                   # noqa: E402
from qccd.ir.tsir import TSIR, Instruction, Participant        # noqa: E402
from qccd.procs import python_module                           # noqa: E402

POINT = {"family": "Helios", "name": "helios98", "generator": "helios", "params": {}}
#: the validation's transport time scale (every transport time of qccd-physics@8 at 4 m/s, times this)
SCALE = 0.2576


def _point(**more) -> dict:
    import sweep
    return {**POINT, "speed_m_s": sweep.FINAL_SPEED, **more}


def _doc(**more) -> dict:
    import sweep
    return sweep.device_doc(_point(**more), None)


@pytest.fixture(scope="module")
def plain():
    """Goal 3's Helios as the campaign prices it, and its clock."""
    import sweep
    return Architecture.from_json(_doc()), corrected_model(sweep.TABLE)


def scheduler_machine():
    """Goal 3's Helios with the scheduler's steps declared (a point's `scheduler`), and its clock."""
    import sweep
    return Architecture.from_json(_doc(scheduler=True)), corrected_model(sweep.TABLE)


@pytest.fixture(scope="module")
def machine():
    return scheduler_machine()


def _rail_us(model, arch, seg: str, src: str, dst: str) -> float:
    return model.move(arch, arch.device.segments[seg], src, dst, entails=()).us


def _programme(build) -> TSIR:
    p = TSIR("t", "helios98")

    def add(**kw):
        return p.add(Instruction(id=p.next_id(), **kw))

    def hop(parts, **meta):
        add(type="simd", cls="helios_shuttle", mode="inter",
            participants=tuple(Participant(i, a, b, via=tuple(via)) for i, a, b, via in parts),
            **({"meta": meta} if meta else {}))
    build(add, hop)
    return p


# ------------------------------------------------------------------------------ the machine
def test_the_machine_option_declares_the_three_steps_and_changes_no_time():
    base, doc = _doc(), _doc(scheduler=True)
    prims = doc["primitives"]
    assert prims["recool"]["us"] == 300.0 and "2511.05465" in prims["recool"]["source"]
    # one ring pitch at the machine's speed, plus the junction's time
    ring = next(s for s in doc["geometry"]["segments"] if set(s["ends"]) == {"R0", "R1"})
    assert prims["train_follow"]["us"] == pytest.approx(ring["length"] / 4.0 + 1.0, rel=1e-12)
    assert prims["train_follow"]["us"] == pytest.approx(27.489, abs=1e-3)
    assert "not published" in prims["train_follow"]["source"]
    # a rail between two operation zones carries a pair; no other rail changes
    wide = {s["id"] for s in doc["geometry"]["segments"] if s.get("capacity") == 2}
    assert wide == {"EU9", "EU10", "EU11", "EL9", "EL10", "EL11"} == set(doc["provenance"]["shift"]["pair_rails"])
    assert all(s.get("capacity", 1) == 1 for s in base["geometry"]["segments"])
    # everything else is the campaign's machine: the same lengths, times and heat
    for d in (base, doc):
        for s in d["geometry"]["segments"]:
            s.pop("capacity", None)
    assert doc["geometry"] == base["geometry"] and doc["heating"] == base["heating"]
    assert {k: v for k, v in prims.items() if k not in ("recool", "train_follow")} == base["primitives"]
    assert doc["name"] == base["name"] == "helios98"


def test_a_transport_scale_multiplies_every_transport_time_and_keeps_each_step_s_heat():
    one, doc = _doc(scheduler=True), _doc(scheduler=True, transport_scale=SCALE)
    p1, p = one["primitives"], doc["primitives"]
    rate = doc["heating"]["anomalous_rate_quanta_per_ms"] / 1000.0
    assert p["shuttle_speed"]["speed_m_s"] == pytest.approx(4.0 / SCALE)       # a rail: its length over the speed
    assert doc["geometry"] == one["geometry"]
    points = lambda q: ([q[k]["curve"][0] for k in ("split", "merge", "ion_swap")]            # noqa: E731
                        + [c[0] for c in q["junction_cross"]["curve_by_degree"].values()])
    for a, b in zip(points(p1), points(p)):
        assert b["us"] == pytest.approx(a["us"] * SCALE)
        # the background heats an ion over a step's time, and the step adds its own: the sum is the table's
        assert b["quanta"] + rate * b["us"] == pytest.approx(a["quanta"] + rate * a["us"])
    assert p["train_follow"]["us"] == pytest.approx(p1["train_follow"]["us"] * SCALE)
    # what is not transport keeps its time: the gates, the readout, the cooling and the re-cool
    for k in ("ms_gate", "1q_gate", "measure", "reset", "cool", "recool"):
        assert p[k] == p1[k]
    assert doc["provenance"]["shift"]["transport_scale"] == SCALE
    # the replay's clock agrees: one rail, and one crossing with its split and merge, each times the scale
    import sweep
    model = corrected_model(sweep.TABLE)
    a1, a = Architecture.from_json(one), Architecture.from_json(doc)
    for seg, src, dst in (("ER5", "R4", "R5"), ("EU10", "UO1", "UO2")):
        assert _rail_us(model, a, seg, src, dst) == pytest.approx(_rail_us(model, a1, seg, src, dst) * SCALE)


def test_the_scale_composes_with_the_speed_study_s_speed():
    # the speed study prices a point at another speed by the same table (`pricing: paper`): the scale is on top
    doc = _doc(scheduler=True, speed_m_s=2.0, pricing="paper", transport_scale=0.5)
    assert doc["primitives"]["shuttle_speed"]["speed_m_s"] == pytest.approx(4.0)
    assert doc["primitives"]["split"]["curve"][0]["us"] == pytest.approx(40.0)
    slow = _doc(scheduler=True, speed_m_s=2.0, pricing="paper")
    assert slow["primitives"]["shuttle_speed"]["speed_m_s"] == pytest.approx(2.0)
    assert slow["primitives"]["train_follow"]["us"] > _doc(scheduler=True)["primitives"]["train_follow"]["us"]


def test_only_a_priced_helios_point_may_ask_for_it():
    import sweep
    with pytest.raises(ValueError, match="go together"):
        sweep.device_doc(_point(transport_scale=SCALE), None)                  # a scale without the scheduler
    with pytest.raises(ValueError, match="speed_m_s"):
        sweep.device_doc({**POINT, "scheduler": True}, None)                   # no speed: rails without lengths
    with pytest.raises(ValueError, match="Helios point"):
        sweep.device_doc({"family": "Cyclone", "name": "c", "generator": "cyclone", "params": {"x": 4, "n": 4},
                          "speed_m_s": 4.0, "scheduler": True}, None)
    from qccd.arch import helios
    with pytest.raises(ValueError, match="positive"):
        helios.shift_machine(_doc(), transport_scale=0.0)


# ------------------------------------------------------------------------------ the replay: a following step
def train(follow: bool = True, wrong: str | None = None) -> TSIR:
    """Ion a leaves the ring for the cache's second site; ion b, on the next ring site, goes to the first."""
    def build(add, hop):
        add(type="init", placement={"a": "R0", "b": "R1", "c": "R2"})
        if wrong != "no_leader":
            hop([("a", "R0", "UC1", ["ER0", "EU0", "EU1"])])
        if wrong == "other_route":
            hop([("b", "R1", "LC0", ["ER1", "ER0", "EL0"])], train="follow")
        elif wrong == "not_next":
            hop([("c", "R2", "UC0", ["ER2", "ER1", "ER0", "EU0"])], train="follow")
        elif wrong == "no_junction":
            hop([("b", "R1", "R0", ["ER1"])], train="follow")
        else:
            hop([("b", "R1", "UC0", ["ER1", "ER0", "EU0"])], **({"train": "follow"} if follow else {}))
    return _programme(build)


def train3() -> TSIR:
    """A train of three: a to the cache's third site, b behind it to the second, c behind b to the first."""
    def build(add, hop):
        add(type="init", placement={"a": "R0", "b": "R1", "c": "R2"})
        hop([("a", "R0", "UC2", ["ER0", "EU0", "EU1", "EU2"])])
        hop([("b", "R1", "UC1", ["ER1", "ER0", "EU0", "EU1"])], train="follow")
        hop([("c", "R2", "UC0", ["ER2", "ER1", "ER0", "EU0"])], train="follow")
    return _programme(build)


def test_a_follower_may_itself_be_followed(machine):
    """The third ion sets off one following time after the second did, which set off one after the first."""
    from qccd.verify.replay import replay
    arch, model = machine
    gap = arch.primitives.scalar("train_follow")["us"]
    cycles = replay(train3(), arch, model, check_rules=False).cycles[1:]
    alone = [c.t1 - c.t0 for c in replay(_programme(lambda add, hop: (
        add(type="init", placement={"a": "R0", "b": "R1", "c": "R2"}),
        hop([("a", "R0", "UC2", ["ER0", "EU0", "EU1", "EU2"])]),
        hop([("b", "R1", "UC1", ["ER1", "ER0", "EU0", "EU1"])]),
        hop([("c", "R2", "UC0", ["ER2", "ER1", "ER0", "EU0"])]))), arch, model, check_rules=False).cycles[1:]]
    ends = [alone[0], gap + alone[1], 2 * gap + alone[2]]                    # when each ion arrives
    assert cycles[0].t1 == pytest.approx(ends[0])
    assert cycles[1].t1 == pytest.approx(max(ends[:2]))
    assert cycles[2].t1 == pytest.approx(max(ends))


def test_a_following_step_sets_off_one_following_time_after_the_step_before(machine):
    from qccd.verify.replay import replay
    arch, model = machine
    alone = replay(train(False), arch, model, check_rules=False)
    led, own = (c.t1 - c.t0 for c in alone.cycles[1:])
    assert alone.total_us == pytest.approx(led + own)
    gap = arch.primitives.scalar("train_follow")["us"]
    assert gap > _rail_us(model, arch, "ER1", "R1", "R0")                    # the ion ahead has left the first rail
    both = replay(train(), arch, model, check_rules=False)
    first, second = both.cycles[1:]
    # the two are on the move together: the clock advances only by what the follower ends later
    assert first.t1 - first.t0 == pytest.approx(led)
    assert second.t1 == pytest.approx(max(led, gap + own))
    assert both.total_us == pytest.approx(max(led, gap + own)) and both.total_us < alone.total_us
    # the follower's own heat is its own step's, whether it follows or not
    assert both.total_cost == alone.total_cost and both.total_steps == alone.total_steps


@pytest.mark.parametrize("wrong, why", [
    ("no_leader", "directly after another ion's"),
    ("other_route", "along that ion's own route"),
    ("not_next", "from the next site"),
    ("no_junction", "crosses a junction"),
])
def test_a_following_step_follows_the_ion_before_it_or_is_refused(machine, wrong, why):
    from qccd.verify.replay import ReplayError, replay
    arch, model = machine
    with pytest.raises(ReplayError, match=why):
        replay(train(wrong=wrong), arch, model, check_rules=False)


def test_only_a_machine_that_prices_them_plays_a_following_step_or_a_re_cool(plain):
    from qccd.verify.replay import ReplayError, replay
    arch, model = plain
    with pytest.raises(ReplayError, match="primitives.train_follow"):
        replay(train(), arch, model, check_rules=False)
    with pytest.raises(ReplayError, match="primitives.recool"):
        replay(shift(rails=False), arch, model, check_rules=False)
    # without the two words the same steps are ordinary ones, on any machine
    assert replay(train(False), arch, model, check_rules=False).total_us > 0


# ------------------------------------------------------------------------------ the replay and the rule: a re-cool
def shift(recool: bool = True, plant: str | None = None, rails: bool = True) -> TSIR:
    """Two pairs are cooled in their legs' first zones, shift one zone as crystals, and are re-cooled and gated."""
    def build(add, hop):
        add(type="init", placement={"a": "UO0", "b": "UO0", "c": "UC7", "d": "LO0", "e": "LO0"})
        add(type="cool", ions=("a", "b", "d", "e"))
        if not rails:
            pass                                                   # (a machine whose zone rails carry one ion)
        elif plant == "split":
            hop([("a", "UO0", "UO1", ["EU9"])])
            hop([("b", "UO0", "UO1", ["EU9"])])
        else:
            hop([("a", "UO0", "UO1", ["EU9"]), ("b", "UO0", "UO1", ["EU9"]),
                 ("d", "LO0", "LO1", ["EL9"]), ("e", "LO0", "LO1", ["EL9"])])
        if plant == "two_zones":
            hop([("a", "UO1", "UO2", ["EU10"]), ("b", "UO1", "UO2", ["EU10"])])
            hop([("a", "UO2", "UO3", ["EU11"]), ("b", "UO2", "UO3", ["EU11"])])
        if plant == "from_cache":
            hop([("c", "UC7", "UO0", ["EU8"])])
            add(type="cool", ions=("c",), meta={"recool": True})
        if plant == "broadcast":
            add(type="cool", broadcast=True, meta={"recool": True})
        elif plant == "background":
            add(type="cool", ions=("a", "b"), background=True, meta={"recool": True})
            add(type="barrier")
        else:
            add(type="cool", ions=("a", "b") if plant in ("split", "two_zones") else ("a", "b", "d", "e"),
                **({"meta": {"recool": True}} if recool else {}))
        add(type="gate", gate="MS", mode="intra", pairs=(("a", "b"),),
            sites=("UO0" if not rails else "UO3" if plant == "two_zones" else "UO1",))
    return _programme(build)


def test_a_re_cool_takes_the_machine_s_re_cool_time_and_cools(machine):
    from qccd.verify.replay import replay
    arch, model = machine
    seen: dict[int, dict] = {}
    re = replay(shift(), arch, model, check_rules=False, probe=lambda ins, q: seen.__setitem__(ins.id, dict(q)))
    full = replay(shift(False), arch, model, check_rules=False)
    by = {c.instr_id: c for c in re.cycles}
    assert by[3].t1 - by[3].t0 == pytest.approx(300.0)                       # the re-cool
    assert by[1].t1 - by[1].t0 == pytest.approx(3000.0)                      # the ground-state cooling
    assert full.total_us - re.total_us == pytest.approx(3000.0 - 300.0)
    # the pair moved as one crystal over a rail that carries two: one step, a rail's time
    assert by[2].t1 - by[2].t0 == pytest.approx(_rail_us(model, arch, "EU9", "UO0", "UO1"))
    assert seen[3]["a"] > 0.0 and seen[4]["a"] == 0.0 and seen[4]["e"] == 0.0


@pytest.mark.parametrize("plant", ["broadcast", "background"])
def test_a_re_cool_names_its_ions_and_runs_in_the_foreground(machine, plant):
    from qccd.verify.replay import ReplayError, replay
    arch, model = machine
    with pytest.raises(ReplayError, match="a re-cool names its ions"):
        replay(shift(plant=plant), arch, model, check_rules=False)


def _failed(prog: TSIR, arch, model, rules: str = "helios-shift") -> list[str]:
    from qccd.ruleset import FAILS, check, legacy_config, load
    from qccd.ruleset.programme import programme_execution
    rs = load(rules)
    exe = programme_execution(prog, arch, model, rule_config=legacy_config(rs) or None, check_metrics=False)
    return sorted(x.id for x in check(rs, exe).results if x.verdict == FAILS)


def test_the_rule_set_is_helios_deck_and_hs8():
    from qccd.ruleset import catalogue, load
    from qccd.ruleset.vocabulary import TERMS
    deck, mine = load("helios-deck"), load("helios-shift")
    assert {r.id for r in mine.rules} - {r.id for r in deck.rules} == {"HS8"}
    assert {r.id for r in deck.rules} <= {r.id for r in mine.rules}
    hs8 = next(r for r in catalogue().rules if r.id == "HS8")
    assert "recool(c)" in hs8.text and "shifted_whole_since_cooled" in hs8.text
    assert "recool" in TERMS and "shifted_whole_since_cooled" in TERMS
    import families
    assert families.rule_set({"family": "Helios", "scheduler": True}) == "helios-shift"
    assert families.rule_set({"family": "Helios"}) == families.RULES["Helios"] == "helios-deck"
    assert families.rule_set({"family": "Helios", "scheduler": True, "ladder_off": ["x"]}) == "helios-heat-study"


def test_a_shifted_pair_may_be_gated_after_a_re_cool(machine):
    arch, model = machine
    assert _failed(shift(), arch, model) == []
    assert _failed(shift(False), arch, model) == []              # a ground-state cooling is as good, and slower


@pytest.mark.parametrize("plant, breaks", [
    ("split", {"HS8", "R42"}),       # the pair came one ion at a time: a split and a merge, not a shift
    ("two_zones", {"HS8"}),          # more than one zone since its ground-state cooling
    ("from_cache", {"HS8"}),         # an ion that came from the cache was never cooled in a zone
])
def test_no_other_ion_is_re_cooled(machine, plant, breaks):
    arch, model = machine
    assert set(_failed(shift(plant=plant), arch, model)) == breaks
    # helios-deck has no word for which ions a re-cool is for: only this set judges it
    assert "HS8" not in _failed(shift(plant=plant), arch, model, "helios-deck")


def test_the_line_form_keeps_both_words():
    from qccd.ir.tsir_text import parse_program, program_text
    for p in (train(), shift()):
        text = program_text(p)
        assert parse_program(text).instructions == p.instructions
    assert "train=follow" in program_text(train()) and "recool=true" in program_text(shift())


def test_the_statement_form_says_both_words_and_reads_them_back():
    """The Hardware view's statement of a following step and of a re-cool is the one the Write pane takes:
    the note is written `with <word>=<value>`, and parsed it is the call's own keyword."""
    from qccd.ir.target_text import instruction_text, parse_call
    follow = instruction_text(train().instructions[2])
    assert follow == "transport b:R1->UC0[helios_shuttle] along (ER1,ER0,EU0) with train=follow;"
    assert parse_call(follow) == ("simd", ["helios_shuttle", [["b", "R1", "UC0", ["ER1", "ER0", "EU0"]]]],
                                  {"train": "follow"})
    again = instruction_text(shift().instructions[3])
    assert again == "cool a,b,d,e with recool=true;"
    assert parse_call(again) == ("cool", [["a", "b", "d", "e"]], {"recool": True})
    # a step without the note is written as before
    assert instruction_text(train(False).instructions[2]).endswith("along (ER1,ER0,EU0);")
    assert instruction_text(shift(False).instructions[3]) == "cool a,b,d,e;"


def test_a_page_s_frames_and_the_debug_session_keep_both_words(machine):
    """A Studio page's frames carry the two notes (the browser's engine times the steps by them, and the Debug
    panel writes them back into the programme the rules judge), and the Debug session names them in a step."""
    from qccd.debug.session import _instr_text
    from qccd.verify.replay import replay
    from qccd.viz.render import build_view_model
    arch, model = machine
    for prog, word, value, at in ((train(), "train", "follow", 2), (shift(), "recool", True, 3)):
        res = replay(prog, arch, model, check_rules=False)
        frames = build_view_model(arch, prog, res, model, include_listing=False, include_control=False,
                                  provenance="off")["program"]["frames"]
        assert [k for k, f in enumerate(frames) if word in f] == [at] and frames[at][word] == value
        assert f"with {word}=" in _instr_text(prog.instructions[at])
        assert "with " not in _instr_text(prog.instructions[at - 1])


# ------------------------------------------------------------------------------ the scheduler
def _circuit(n: int = 16) -> str:
    """Eight gates in one layer (a batch of sixteen), then seven on the pairs between them, then readout."""
    lines = ["OPENQASM 2.0;", 'include "qelib1.inc";', f"qreg q[{n}];", f"creg c[{n}];"]
    lines += [f"h q[{q}];" for q in range(0, n, 2)]
    lines += [f"cx q[{q}],q[{q + 1}];" for q in range(0, n, 2)]
    lines += [f"cx q[{q}],q[{q + 1}];" for q in range(1, n - 1, 2)]
    lines += [f"measure q[{q}] -> c[{q}];" for q in range(n)]
    return "\n".join(lines) + "\n"


class _Exp:
    qasm = _circuit()
    rounds, code = 1, "circuit"


@pytest.fixture(scope="module")
def compiled(tmp_path_factory):
    return compile_circuit(tmp_path_factory.mktemp("helios_scheduler"))


def compile_circuit(work: Path) -> dict:
    """The circuit through a Goal 3 point that says `scheduler`: machine, compiler and rule set together."""
    import sweep
    from qccd.compile import helios_scheduler
    point = _point(scheduler=True)
    arch_p = work / "device.arch.json"
    arch_p.write_text(json.dumps(sweep.device_doc(point, _Exp)), encoding="utf-8")
    cooled, cert_p = sweep.compile_point(point, _Exp, arch_p, work)
    return {"work": work, "arch": arch_p, "prog": TSIR.load(str(cooled)), "cooled": cooled, "cert": cert_p,
            "stats": dict(helios_scheduler.STATS)}


def test_the_scheduler_cools_sixteen_once_shifts_and_re_cools(compiled):
    from qccd.compile import helios_scheduler
    prog, stats = compiled["prog"], compiled["stats"]
    assert prog.meta["compiler"] == helios_scheduler.COMPILER_NAME
    assert json.loads((compiled["work"] / "compile.json").read_text(encoding="utf-8"))["scheduler"] is True
    ins = prog.instructions
    background = [i for i in ins if i.type == "cool" and i.background]
    recools = [i for i in ins if i.type == "cool" and (i.meta or {}).get("recool")]
    follows = [i for i in ins if (i.meta or {}).get("train") == "follow"]
    # the first batch is the layer's eight gates: sixteen ions under one background cooling
    assert len(background[0].ions) == 16 and stats["batches"] == stats["bg_cools"] == len(background) == 2
    assert stats["shifts"] == stats["recools"] == len(recools) == 2
    assert all(not i.background and not i.broadcast and len(i.ions) == 8 for i in recools[:1])
    assert stats["followed_in"] + stats["followed_out"] == len(follows) > 0
    # a pair crosses from one zone to the next in one step, both ions together
    pairs = [i for i in ins if i.type == "simd" and (i.meta or {}).get("kind") == "helios_train"
             and len({(p.src, p.dst) for p in i.participants}) < len(i.participants)]
    assert pairs
    # every gate of the circuit ran, in a two-qubit zone
    gates = [i for i in ins if i.type == "gate" and i.pairs]
    assert sum(len(i.pairs) for i in gates) == 15
    assert {s for i in gates for s in i.sites} <= {"UO1", "UO3", "LO1", "LO3"}


def test_its_programme_holds_the_rule_set(compiled):
    import sweep
    cert = json.loads(compiled["cert"].read_text(encoding="utf-8"))
    out = sweep.replayed("Helios", _Exp, compiled["arch"], compiled["cooled"], cert, rules="helios-shift")
    assert out["rules_failed"] == [] and "HS8" not in out["rules_skipped"] and "HS7" not in out["rules_skipped"]
    assert out["instructions"] == len(compiled["prog"].instructions)


def test_the_certificate_checker_finds_the_circuit_s_order_kept(compiled):
    """The independent word on what the scheduler did: every operation in its place on every qubit."""
    pytest.importorskip("qiskit")           # the checker reads the source circuit with it
    import subprocess
    work = compiled["work"]
    done = subprocess.run(python_module("qccd.verify.check_cert", work / "prog", "--qasm", work / "circuit.qasm",
                                        "--arch", work / "device.arch.json", "--json"), capture_output=True, text=True, cwd=ROOT)
    got = json.loads(done.stdout)
    assert got["order"] == "ok" and got["transport"] == "ok", done.stdout[-400:]


def test_the_scheduler_refuses_a_machine_that_does_not_declare_its_steps(plain):
    from qccd.compile import helios_router
    from qccd.compile.c2lr_router import Refused
    arch, _ = plain
    with pytest.raises(Refused, match="primitives.recool"):
        helios_router.compile_helios(_circuit(), arch, scheduler=True)
    # the other two ways are untouched by the flag's absence
    prog, _ = helios_router.compile_helios(_circuit(4), arch)
    assert prog.meta["compiler"] == helios_router.COMPILER_NAME


def test_a_goal_3_row_names_the_scheduler_its_machine_option_and_its_rule_set(monkeypatch, tmp_path):
    import sweep
    seen = {}

    def stop(point, exp, arch_p, work):
        seen["doc"] = json.loads(Path(arch_p).read_text(encoding="utf-8"))
        raise sweep_refused("stop here: the row's own fields are what is tested")
    from qccd.compile.c2lr_router import Refused as sweep_refused
    monkeypatch.setattr(sweep, "compile_point", stop)
    row = sweep.grade("surface3", _point(scheduler=True, gate_set="ms", transport_scale=SCALE), str(tmp_path), prepare=True)
    assert row["status"] == "refused" and row["scheduler"] is True and row["transport_scale"] == SCALE
    assert row["rule_set"] == "helios-shift" and "helios_scheduler" in row["compiler"]
    assert "recool" in seen["doc"]["primitives"] and seen["doc"]["provenance"]["shift"]["transport_scale"] == SCALE
    # the rail the row names is the machine's real one, whatever the scale
    assert row["rail_um"] == pytest.approx(105.981, abs=1e-3) and row["rail_us"] == pytest.approx(105.981 / 4 * SCALE, abs=1e-3)
    plain_row = sweep.grade("surface3", _point(gate_set="ms"), str(tmp_path / "plain"), prepare=True)
    assert "scheduler" not in plain_row and plain_row["rule_set"] == "helios-deck"
