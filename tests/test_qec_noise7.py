"""qccd-noise@7: the paper's error model with measurement crosstalk by distance.

The rule (Ke Sun, 2026-12-14): after a measurement, every ion that was not measured is asked one
question -- is an ion in my trapping site measured?  Yes: the nearest-ion rate p_n = 2.1e-4.  No:
the global rate p_f = 4.3e-5, which is what Helios' average 4.8e-5 leaves once its three
neighbours are taken out, (3 p_n + 94 p_f) / 97 = 4.8e-5.  An unmeasured ion gets one channel a
measurement step, however many ions the step measures, written as DEPOLARIZE1(3r/2) like every
other one-qubit infidelity of the table.

Held here:

* the text is qccd-noise@6 word for word but for that channel, and so is the circuit it writes;
* the crosstalk lines are the rule, recomputed from the replay without the evaluation language;
* a measurement and a reset take the physics document's times on Goal 3's machines (120 us and 10 us
  since qccd-physics@7, 2026-12-15; 150 us and 20 us before), and one document says so.
"""

from __future__ import annotations

import gzip
import json
import re
from pathlib import Path

import pytest

from qccd.arch import Architecture
from qccd.evalset import load
from qccd.ir.tsir import TSIR
from qccd.qec.experiments import MemoryExperiment
from qccd.qec.extract import extract, load_program
from qccd.qec.noise import MODELS, describe, evaluation

ROOT = Path(__file__).resolve().parents[1]
FROZEN = ROOT / "tests" / "fixtures" / "noise_at3"
GOAL3 = ROOT / "tests" / "fixtures" / "noise"
SIX, SEVEN = "qccd-noise@6", "qccd-noise@7"
P_NEAR, P_FAR = 2.1e-4, 4.3e-5
#: what the circuit carries: Stim's DEPOLARIZE1 argument for an average infidelity r is 3r/2
D_NEAR, D_FAR = 1.5 * P_NEAR, 1.5 * P_FAR
CROSSTALK = ("crosstalk", "crosstalk_near", "crosstalk_far")


def _rule(run) -> list[tuple[frozenset, frozenset, frozenset]]:
    """(measured, near, far) of every measurement step, straight from the replay: `near` are the
    unmeasured ions standing in a trap where an ion is measured, `far` every other unmeasured ion."""
    out = []
    for st in run.steps:
        if st.kind != "measure":
            continue
        measured = frozenset(i for o in st.ops if o.kind == "measure" for i in o.ions)
        sites = {st.pos0[i] for i in measured}
        rest = frozenset(run.ions) - measured
        near = frozenset(i for i in rest if st.pos0.get(i) in sites)
        out.append((measured, near, rest - near))
    return out


@pytest.fixture(scope="module", params=["surface3", "steane"])
def frozen(request):
    row = json.loads((FROZEN / f"{request.param}.json").read_text())
    arch = Architecture.from_json(json.loads((FROZEN / "device.json").read_text()))
    prog = TSIR.from_json(row["program"])
    exp = MemoryExperiment.from_spec(row["experiment"], row["qasm"])
    cert = row["certificate"]
    ex = {n: extract(prog, arch, exp, noise=n, cert=cert) for n in (SIX, SEVEN)}
    run = evaluation(SEVEN).run(prog, arch, experiment=exp, cert=cert)
    return request.param, ex, run


def _goal3(key: str):
    """A Goal 3 program on its machine, priced as the releases price it (`qccd.arch.paper`, the
    current physics document): the stored WISE machine is an older one, 384 us of shim on a layer."""
    from qccd.arch import paper

    a = json.loads(gzip.open(GOAL3 / f"{key}.arch.json.gz", "rt", encoding="utf-8").read())
    t = json.loads(gzip.open(GOAL3 / f"{key}.tsir.json.gz", "rt", encoding="utf-8").read())
    return Architecture.from_json(paper.machine(a)), load_program(t)


# ------------------------------------------------------------------ the text


def test_the_numbers_are_the_ones_given():
    ev = load(SEVEN)
    assert float(ev.param_text["r_crosstalk_near"]) == P_NEAR
    assert float(ev.param_text["r_crosstalk_far"]) == P_FAR
    # Helios: one measured ion, its three neighbours in the site, 94 ions elsewhere, 4.8e-5 on average
    assert (3 * P_NEAR + 94 * P_FAR) / 97 == pytest.approx(4.8e-5, rel=5e-3)
    assert (D_NEAR, D_FAR) == pytest.approx((3.15e-4, 6.45e-5), rel=1e-12)
    d = describe(SEVEN)
    assert d["id"] == SEVEN and d["settings"]["r_crosstalk_near"] == P_NEAR and d["settings"]["r_crosstalk_far"] == P_FAR
    assert SEVEN in MODELS and MODELS[SEVEN].table == MODELS[SIX].table == "helios"


def test_the_text_is_noise6_but_for_measurement_crosstalk():
    six, seven = load(SIX), load(SEVEN)
    assert seven.clock == six.clock
    a = {c.name: c for c in six.channels}
    b = {c.name: c for c in seven.channels}
    assert set(a) - set(b) == {"crosstalk"} and set(b) - set(a) == {"crosstalk_near", "crosstalk_far"}
    # the same channels in the same order around the one that changed ...
    assert [n for n in a if n != "crosstalk"] == [n for n in b if n not in CROSSTALK]
    assert list(b).index("crosstalk_near") == list(a).index("crosstalk")
    # ... each as noise@6 writes it
    for name in set(a) & set(b):
        assert (b[name].text, b[name].title, b[name].about, b[name].source) == \
               (a[name].text, a[name].title, a[name].about, a[name].source), name
    # and the same parameters, but for the rate that became two
    assert set(six.params) - set(seven.params) == {"p_crosstalk"}
    assert set(seven.params) - set(six.params) == {"r_crosstalk_near", "r_crosstalk_far"}
    for k in set(six.params) & set(seven.params):
        assert seven.param_text[k] == six.param_text[k], k
    # noise@6 itself is what it was: the campaign's model is never edited
    assert float(six.param_text["p_crosstalk"]) == 7.2e-5


# ------------------------------------------------------------------ the circuit


def _crosstalk_lines(ex) -> list[tuple[str, float, tuple[int, ...]]]:
    out = []
    for o, line in zip(ex.origin, ex.lines):
        if o in CROSSTALK:
            m = re.fullmatch(r"DEPOLARIZE1\(([^)]+)\)((?: \d+)+)", line.strip())
            assert m, line
            out.append((o, float(m.group(1)), tuple(int(x) for x in m.group(2).split())))
    return out


def test_everything_but_crosstalk_is_noise6s_circuit(frozen):
    _name, ex, _run = frozen
    six, seven = ex[SIX], ex[SEVEN]
    rest6 = [(o, line) for o, line in zip(six.origin, six.lines) if o not in CROSSTALK]
    rest7 = [(o, line) for o, line in zip(seven.origin, seven.lines) if o not in CROSSTALK]
    assert rest6 == rest7
    assert {k: v for k, v in six.budget.items() if k not in CROSSTALK} == \
           {k: v for k, v in seven.budget.items() if k not in CROSSTALK}
    assert "crosstalk" not in seven.budget and seven.stats["rules_failed"] == []
    assert seven.circuit.num_detectors == six.circuit.num_detectors
    assert seven.circuit.num_observables == six.circuit.num_observables


def test_the_crosstalk_lines_are_the_rule(frozen):
    _name, ex, run = frozen
    qubit = {ion: q for q, ion in run.qubit_map.items()}
    want = []
    for _measured, near, far in _rule(run):
        for name, p, ions in (("crosstalk_near", D_NEAR, near), ("crosstalk_far", D_FAR, far)):
            targets = tuple(sorted(qubit[i] for i in ions if i in qubit))
            if targets:
                want.append((name, p, targets))
    got = [(o, p, tuple(sorted(t))) for o, p, t in _crosstalk_lines(ex[SEVEN])]
    assert [(o, t) for o, _p, t in got] == [(o, t) for o, _p, t in want]
    assert [p for _o, p, _t in got] == pytest.approx([p for _o, p, _t in want], rel=1e-12)
    assert any(o == "crosstalk_near" for o, _p, _t in got), "the fixture never measures in a shared trap"
    b = ex[SEVEN].budget
    assert b["crosstalk_near"] == pytest.approx(sum(p * len(t) for o, p, t in want if o == "crosstalk_near"))
    assert b["crosstalk_far"] == pytest.approx(sum(p * len(t) for o, p, t in want if o == "crosstalk_far"))


def test_one_channel_for_each_unmeasured_ion_whatever_the_batch(frozen):
    """Once a step: a step that measures four ions disturbs a spectator as a step that measures one
    does.  (noise@6 added a term for every measured ion.)"""
    _name, ex, run = frozen
    rule = _rule(run)
    assert max(len(m) for m, _n, _f in rule) > 1, "the fixture has no batched measurement"
    qubit = {ion: q for q, ion in run.qubit_map.items()}
    lines = _crosstalk_lines(ex[SEVEN])
    # two probabilities in the whole circuit, whatever the size of a batch
    for o, p, _t in lines:
        assert p == pytest.approx(D_NEAR if o == "crosstalk_near" else D_FAR, rel=1e-12)
    k = 0
    for measured, near, far in rule:
        hit: list[int] = []
        for name, ions in (("crosstalk_near", near), ("crosstalk_far", far)):
            if any(i in qubit for i in ions):
                assert lines[k][0] == name
                hit += lines[k][2]
                k += 1
        # every unmeasured ion once, no measured ion at all
        assert sorted(hit) == sorted(qubit[i] for i in (near | far) if i in qubit)
        assert not set(hit) & {qubit[i] for i in measured if i in qubit}
    assert k == len(lines)
    # noise@6 on the same steps: one line a step, its probability the measured ions' count times 7.2e-5
    old = _crosstalk_lines(ex[SIX])
    assert [p for _o, p, _t in old] == pytest.approx([7.2e-5 * len(m) for m, n, f in rule if (n | f)], rel=1e-12)


def test_the_circuit_says_why_each_ion_is_near(frozen):
    """Debugging the model: the line the noisy circuit carries for a measurement names, for every
    ion charged the nearest-ion rate, the trap it stands in and the measured ion it shares it with."""
    _name, ex, run = frozen
    by_id = {st.instr.id: st for st in run.steps if st.kind == "measure"}
    rule = {st.index: r for st, r in zip([st for st in run.steps if st.kind == "measure"], _rule(run))}
    seen = 0
    for tr in ex[SEVEN].trace:
        if tr["type"] != "measure":
            continue
        st = by_id[tr["id"]]
        measured, near, far = rule[st.index]
        said_near = [w for w in tr["why"] if "nearest-ion crosstalk" in w]
        said_far = [w for w in tr["why"] if "global crosstalk" in w]
        assert len(said_near) == (1 if near else 0) and len(said_far) == (1 if far else 0), tr["why"]
        if far:
            assert f"the {len(far)} unmeasured ion(s) in traps where no ion is measured" in said_far[0]
            assert "p = 6.45e-05" in said_far[0]
        if near:
            seen += 1
            assert "p = 0.000315" in said_near[0]
            for i in near:
                # the measured ions of its trap, in the order the step reads them out
                order = [j for o in st.ops if o.kind == "measure" for j in o.ions]
                beside = [j for j in order if st.pos0[j] == st.pos0[i]]
                assert beside and set(beside) <= measured
                assert f"{i} shares {st.pos0[i]} with {' '.join(beside)}" in said_near[0], (i, said_near[0])
    assert seen, "the fixture never measures in a shared trap"


# ------------------------------------------------------------------ Goal 3's machines


@pytest.mark.parametrize("key", ["cyclone8_n3", "wise_h3_3x3", "c2lr5x4", "conveyor10_2L", "grid5x4"])
def test_goal3_programs_pay_the_rule_and_the_adopted_times(key):
    from qccd.cost import corrected_model
    from qccd.evalset import for_page
    from qccd.evalset.interp import noise_budget

    arch, prog = _goal3(key)
    ev = for_page("helios", SEVEN)
    run = ev.run(prog, arch, cost_model=corrected_model("helios"))
    # a measurement takes 120 us and a reset 10 us, however many ions the step takes at once
    assert {round(st.duration, 9) for st in run.steps if st.kind == "measure"} == {120.0}
    assert {round(st.duration, 9) for st in run.steps if st.kind == "reset"} == {10.0}
    rule = _rule(run)
    b = noise_budget(ev.evaluator(run), ev.channels)
    assert b["crosstalk_near"]["faults"] == pytest.approx(D_NEAR * sum(len(n) for _m, n, _f in rule), abs=1e-15)
    assert b["crosstalk_far"]["faults"] == pytest.approx(D_FAR * sum(len(f) for _m, _n, f in rule), rel=1e-12)
    assert "crosstalk" not in b


def test_one_document_holds_the_two_durations():
    """Where to change them: `measure.us` and `reset.us` of the physics document Goal 3's machines
    are composed from (a published document is never edited: a change is its next version)."""
    from qccd.arch import paper

    doc = json.loads((ROOT / "qccd" / "workspace" / "physics" / f"{paper.PHYSICS_ID}.json").read_text(encoding="utf-8"))
    prim = doc["primitives"]
    # qccd-physics@7 set them; qccd-physics@8 (2026-12-17) keeps them
    assert (paper.PHYSICS_ID, prim["measure"]["us"], prim["reset"]["us"]) == ("qccd-physics@8", 120, 10)
    # every family's machine takes the two as they are: no architecture adds to them
    for family in ("WISE", "Cyclone", "C2LR", "Grid", "Conveyor", "Helios"):
        got = paper.primitives(prim, family, {"n": 3}, doc.get("composition"))
        assert (got["measure"]["us"], got["reset"]["us"]) == (120, 10), family
