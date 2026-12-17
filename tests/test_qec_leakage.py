"""Leakage sampled with Clifft (qccd-noise@8), decoded against Stim's prior of the folded circuit.

The physics, as decided with the paper's authors (2026-12-16): a leaked ion takes no gate and no
noise and reads out at random; the healthy partner of a two-ion gate it skips gets X, Y and Z each
with 4 p2Q / 15; a cooling repumps the ions it prepares for a gate, to |0> with 0.78, to |1> with
0.10, leaving 0.12 leaked.  The decoder's prior folds LEAKAGE(p) into DEPOLARIZE1(3p/4).
"""

from __future__ import annotations

import pytest

stim = pytest.importorskip("stim")
noncomp = pytest.importorskip("clifft.noncomp")

from qccd.qec.leakage import LeakageCircuit, fold, has_leakage, noiseless, repump_matrix  # noqa: E402

SHOTS = 4000
#: four standard deviations of a rate near 0.5 over SHOTS shots
TOL = 4 * (0.25 / SHOTS) ** 0.5
REPUMP = {"repump_0": repump_matrix(0.78, 0.10)}


def _rate(text: str, transitions=None) -> float:
    det, _obs = LeakageCircuit(text, transitions or {}).sampler(seed=7)(SHOTS)
    return float(det[:, 0].mean())


# ------------------------------------------------------------------ the texts


def test_fold_prices_a_leak_as_the_earlier_models_did_and_drops_what_follows_one():
    text = ["R 0 1", "LEAKAGE(0.5) 0 1", "CZ 0 1", "DEPOLARIZE2(0.001) 0 1",
            "LEAKAGE_INTERACTION(0.0002, 0.0002, 0.0002, 0) 0 1 1 0",
            "LEVEL_TRANSITION[repump_0] 1", "LEAKAGE(2) 0", "M 0 1", "DETECTOR rec[-1]"]
    assert fold(text).splitlines() == ["R 0 1", "DEPOLARIZE1(0.375) 0 1", "CZ 0 1",
                                       "DEPOLARIZE2(0.001) 0 1", "DEPOLARIZE1(0.75) 0", "M 0 1",
                                       "DETECTOR rec[-1]"]
    assert noiseless(text).splitlines() == ["R 0 1", "CZ 0 1", "M 0 1", "DETECTOR rec[-1]"]
    stim.Circuit(fold(text))
    assert has_leakage(text) and not has_leakage(fold(text))
    assert not has_leakage(["LEAKAGE(0) 3", "LEAKAGE_INTERACTION(0.1, 0.1, 0.1, 0) 0 1 1 0"])
    # a text with no leakage folds to itself
    plain = ["R 0", "X_ERROR(0.01) 0", "M 0", "DETECTOR rec[-1]"]
    assert fold(plain) == "\n".join(plain)


def test_the_repump_is_one_matrix_of_the_measured_split():
    # T[to][from]; what a column leaves below 1 is the chance of no jump at all
    m = REPUMP["repump_0"]
    for leaked in (2, 3):
        col = [m[r][leaked] for r in range(5)]
        assert (col[0], col[1], 1 - sum(col)) == pytest.approx((0.78, 0.10, 0.12), abs=1e-15)
    for healthy in (0, 1, 4):
        assert [m[r][healthy] for r in range(5)] == [0.0] * 5


# ------------------------------------------------------------------ Clifft's samples


def test_samples_are_reported_against_the_noiseless_reference():
    # the detector's raw parity is 1 without noise; Stim reports it as 0, and so must this
    det, obs = LeakageCircuit("X 0\nLEAKAGE(1e-12) 1\nM 0\nDETECTOR rec[-1]\nOBSERVABLE_INCLUDE(0) rec[-1]",
                              {}).sampler(seed=1)(64)
    assert det.dtype == bool and det.shape == (64, 1) and obs.shape == (64, 1)
    assert not det.any() and not obs.any()


def test_a_leaked_ion_reads_out_at_random_in_any_basis():
    assert _rate("H 0\nLEAKAGE(1) 0\nMX 0\nDETECTOR rec[-1]") == pytest.approx(0.5, abs=TOL)
    assert _rate("LEAKAGE(1) 0\nM 0\nDETECTOR rec[-1]") == pytest.approx(0.5, abs=TOL)


def test_the_partner_of_a_skipped_gate_gets_its_own_pauli_noise_and_nothing_else():
    # ion 0 leaked: the CZ and the whole DEPOLARIZE2 are skipped, and ion 1 gets X, Y, Z with
    # 0.2 each, of which X and Y flip its readout.  Either side may be the leaked one.
    for leaked, read in ((0, 1), (1, 0)):
        text = (f"LEAKAGE(1) {leaked}\nCZ 0 1\nDEPOLARIZE2(0.9) 0 1\n"
                f"LEAKAGE_INTERACTION(0.2, 0.2, 0.2, 0) 0 1 1 0\nM {read}\nDETECTOR rec[-1]")
        assert _rate(text) == pytest.approx(0.4, abs=TOL)
    # no ion leaked: the interaction does nothing
    assert _rate("LEAKAGE(1e-12) 0\nLEAKAGE_INTERACTION(1, 0, 0, 0) 0 1 1 0\nM 1\nDETECTOR rec[-1]") == 0.0


def test_a_repump_returns_a_leaked_ion_to_0_or_1_and_leaves_some_leaked():
    # P(read 1) = 0.10 to |1> + 0.12 still leaked x 1/2
    text = "LEAKAGE(1) 0\nLEVEL_TRANSITION[repump_0] 0\nM 0\nDETECTOR rec[-1]"
    assert _rate(text, REPUMP) == pytest.approx(0.16, abs=TOL)
    # a healthy ion is untouched, in |1> or in a superposition, which a repump must not measure
    assert _rate("X 0\nLEAKAGE(1e-12) 1\nLEVEL_TRANSITION[repump_0] 0\nM 0\nDETECTOR rec[-1]",
                 REPUMP) == 0.0
    assert _rate("H 0\nLEAKAGE(1e-12) 1\nLEVEL_TRANSITION[repump_0] 0\nH 0\nM 0\nDETECTOR rec[-1]",
                 REPUMP) == 0.0


def test_a_reset_restores_a_leaked_ion():
    assert _rate("LEAKAGE(1) 0\nR 0\nM 0\nDETECTOR rec[-1]") == 0.0


def test_threads_are_counted_never_auto():
    c = LeakageCircuit("LEAKAGE(0.5) 0\nM 0\nDETECTOR rec[-1]", {})
    for bad in ("auto", 0, True):
        with pytest.raises(ValueError, match="threads"):
            c.sampler(threads=bad)
    a = c.sampler(seed=3, threads=1)
    b = c.sampler(seed=3, threads=2)
    assert (a(200)[0] == b(200)[0]).all()


def test_an_estimate_samples_on_every_core_it_may_use_by_default_and_gets_the_same_shots():
    from qccd.qec.decode import estimate_ler
    from qccd.qec.leakage import cores

    assert cores() >= 1
    text = ("R 0 1 2\nLEAKAGE(0.05) 0 2\nX_ERROR(0.02) 1\nCX 0 1 2 1\nM 0 1 2\n"
            "DETECTOR rec[-3] rec[-2]\nDETECTOR rec[-2] rec[-1]\nOBSERVABLE_INCLUDE(0) rec[-3]")
    leak, prior = LeakageCircuit(text, {}), stim.Circuit(fold(text))
    budget = {"max_shots": 3000, "batch": 1000, "max_errors": 10 ** 6, "seed": 11}
    one = estimate_ler(prior, leakage=leak, threads=1, **budget)
    every = estimate_ler(prior, leakage=leak, **budget)
    assert (one.shots, one.errors) == (every.shots, every.errors) and one.errors > 0


def test_the_noiseless_reference_takes_out_every_noise_operation_a_channel_can_write():
    from qccd.evalset.syntax import NOISE_OPS, NoiseOp
    from qccd.qec.leakage import NOISE

    assert {op.name for op in NOISE_OPS.values() if type(op) is NoiseOp} <= NOISE
    text = "R 0 1\nPAULI_CHANNEL_1(0.1, 0.1, 0.1) 0\nPAULI_CHANNEL_2(" + ", ".join(["0.01"] * 15) + \
           ") 0 1\nM 0 1"
    assert noiseless(text) == "R 0 1\nM 0 1"


# ------------------------------------------------------------------ qccd-noise@8 on a programme

import json  # noqa: E402
import re  # noqa: E402
from dataclasses import replace  # noqa: E402
from pathlib import Path  # noqa: E402

SEVEN, EIGHT = "qccd-noise@7", "qccd-noise@8"
FROZEN = Path(__file__).resolve().parent / "fixtures" / "noise_at3"
#: @8's channels that leak, partner or repump; the rest are @7's
LEAKY = {"idle_leakage", "idle_leakage_repump", "ms_partner", "ms_leakage", "gate_1q_leakage", "repump"}
FOLDED = {"idle_leakage", "ms_leakage", "gate_1q_leakage"}


@pytest.fixture(scope="module")
def surface3():
    from qccd.arch import Architecture
    from qccd.ir.tsir import TSIR
    from qccd.qec.experiments import MemoryExperiment
    from qccd.qec.noise import evaluation

    row = json.loads((FROZEN / "surface3.json").read_text())
    arch = Architecture.from_json(json.loads((FROZEN / "device.json").read_text()))
    prog = TSIR.from_json(row["program"])
    exp = MemoryExperiment.from_spec(row["experiment"], row["qasm"])
    out = {}
    for n in (SEVEN, EIGHT):
        ev = evaluation(n)
        run = ev.run(prog, arch, experiment=exp, cert=row["certificate"])
        out[n] = (ev, run, ev.circuit(run))
    out["inputs"] = (prog, arch, exp, row["certificate"])
    return out


def _pulse(o) -> bool:
    return o.kind == "gate2" or (o.kind == "gate1" and o.gate not in ("VZ", "I"))


def _physical(o) -> bool:
    return o.kind in ("gate1", "gate2", "measure", "reset") and not (o.kind == "gate1" and o.gate == "VZ")


def test_a_cooling_repumps_exactly_the_ions_it_prepares_for_a_gate(surface3):
    ev, run, _c = surface3[EIGHT]
    e = ev.evaluator(run)
    ops = [o for st in run.all_steps for o in st.ops]
    coolings = [o for o in ops if o.kind == "cool"]
    assert coolings, "the fixture never cools"
    seen = 0
    for k, c in enumerate(ops):
        if c.kind != "cool":
            continue
        want = []
        for i in c.ions:
            nxt = next((o for o in ops[k + 1:] if i in o.ions and (_pulse(o) or o.kind == "cool")), None)
            if nxt is not None and nxt.kind != "cool":
                want.append(i)
        assert list(e.term_call("repumped", c)) == want
        seen += bool(want)
    assert seen, "no cooling of the fixture repumps an ion"


def test_a_repump_splits_the_leak_window_and_the_pieces_add_up_to_the_idle_window(surface3):
    ev, run, _c = surface3[EIGHT]
    e = ev.evaluator(run)
    repumps_of = {c.index: set(e.term_call("repumped", c)) for st in run.all_steps for c in st.ops
                  if c.kind == "cool"}
    since: dict[str, list] = {i: [] for i in run.ions}     # the repumps since i's last physical op
    split = whole = 0
    for st in run.all_steps:
        for o in st.ops:
            if o.kind == "cool":
                for i in repumps_of[o.index]:
                    since[i].append(o)
            if not _physical(o):
                continue
            for i in o.ions:
                pieces = e.term_call("leak_window", i, o) + sum(e.term_call("leak_window", i, c)
                                                                 for c in since[i])
                assert pieces == pytest.approx(e.term_call("idle", i, o), rel=1e-12, abs=1e-9)
                if since[i]:
                    split += 1
                else:
                    whole += 1
                    assert e.term_call("leak_window", i, o) == e.term_call("idle", i, o)
        if st.kind != "readout":
            for o in st.ops:
                if _physical(o):
                    for i in o.ions:
                        since[i] = []
    assert split and whole


def _lines(c, keep):
    return [(o, ln) for o, ln in zip(c.origin, c.lines) if keep(o)]


def test_every_channel_but_leakage_writes_noise7s_lines(surface3):
    c7, c8 = surface3[SEVEN][2], surface3[EIGHT][2]
    assert _lines(c8, lambda o: o not in LEAKY) == _lines(c7, lambda o: o not in FOLDED)
    assert {k: v for k, v in c8.budget.items() if k not in LEAKY} == \
           {k: v for k, v in c7.budget.items() if k not in FOLDED}
    # a leak is booked as itself, where @7 booked its depolarizing 3/4 of it; the repump's split
    # is booked under the idle window's own line, so the totals are @7's
    for k in FOLDED:
        assert c8.budget[k] == pytest.approx(c7.budget[k] * 4 / 3, rel=1e-12), k
    assert c8.budget["ms_partner"] == c8.budget["repump"] == 0.0


def test_folded_it_is_noise7s_circuit_but_for_the_split_windows(surface3):
    c7, c8 = surface3[SEVEN][2], surface3[EIGHT][2]
    s7, s8 = c7.stim(), c8.stim()
    assert (s8.num_detectors, s8.num_observables) == (s7.num_detectors, s7.num_observables)
    num = re.compile(r"\(([^)]*)\)")

    def shape(text):
        return [num.sub("()", ln) for ln in text]

    def probs(text):
        return [float(x) for ln in text for x in (num.search(ln).group(1).split(",") if "(" in ln else ())]

    keep8 = [ln for o, ln in zip(c8.origin, c8.lines) if o not in ("idle_leakage", "idle_leakage_repump")]
    keep7 = [ln for o, ln in zip(c7.origin, c7.lines) if o != "idle_leakage"]
    f8, f7 = fold(keep8).splitlines(), fold(keep7).splitlines()
    assert shape(f8) == shape(f7)
    assert probs(f8) == pytest.approx(probs(f7), rel=1e-12)
    # and the idle windows' leakage, folded, is @7's in total
    idle8 = sum(probs(fold([ln for o, ln in zip(c8.origin, c8.lines)
                            if o in ("idle_leakage", "idle_leakage_repump")]).splitlines()))
    idle7 = sum(probs([ln for o, ln in zip(c7.origin, c7.lines) if o == "idle_leakage"]))
    assert idle8 == pytest.approx(idle7, rel=1e-9)


def test_the_partner_gets_four_fifteenths_of_the_gates_own_probability_per_pauli(surface3):
    c8 = surface3[EIGHT][2]
    pairs = 0
    for k, (o, ln) in enumerate(zip(c8.origin, c8.lines)):
        if o != "ms_partner":
            continue
        gate = c8.lines[k - 1]
        assert c8.origin[k - 1] == "ms" and gate.startswith("DEPOLARIZE2(")
        p = float(gate[gate.index("(") + 1:gate.index(")")])
        a, b = gate.split(")")[1].split()
        m = re.fullmatch(r"LEAKAGE_INTERACTION\(([^,]+), ([^,]+), ([^,]+), 0\.0\) (\d+) (\d+) (\d+) (\d+)", ln)
        assert m, ln
        assert [float(m.group(j)) for j in (1, 2, 3)] == pytest.approx([4 * p / 15] * 3, rel=1e-12)
        assert m.group(4, 5, 6, 7) == (a, b, b, a)
        assert c8.origin[k + 1] == "ms_leakage", "the gate's own leak comes after its partner noise"
        pairs += 1
    assert pairs == sum(1 for o in c8.origin if o == "ms")


def test_a_repump_comes_after_the_leak_it_clears_and_reaches_the_ions_the_cooling_repumps(surface3):
    ev, run, c8 = surface3[EIGHT]
    e = ev.evaluator(run)
    qubit = c8.qubit_of_ion
    cools = [o for st in run.all_steps for o in st.ops if o.kind == "cool"]
    want = [sorted(qubit[i] for i in e.term_call("repumped", c)) for c in cools]
    got = [ln for o, ln in zip(c8.origin, c8.lines) if o == "repump"]
    assert [[int(x) for x in ln.split()[1:]] for ln in got] == [w for w in want if w]
    # one matrix, both branches of the repump
    assert {ln.split()[0] for ln in got} == {"LEVEL_TRANSITION[repump_0]"}
    assert c8.transitions == REPUMP
    # the window's leak is charged first, then the repump
    for k, o in enumerate(c8.origin):
        if o == "idle_leakage_repump":
            assert c8.origin[k + 1] in ("idle_leakage_repump", "repump")
    lc = c8.leakage()
    assert lc is not None and lc.transitions == c8.transitions


def test_noise8_at_scale_0_leaks_nothing(surface3):
    from qccd.qec.noise import MODELS, evaluation

    prog, arch, exp, cert = surface3["inputs"]
    ev = evaluation(replace(MODELS[EIGHT], scale=0.0))
    c = ev.circuit(ev.run(prog, arch, experiment=exp, cert=cert))
    assert c.leakage() is None and not any(ln.startswith("LEAKAGE") for ln in c.lines)
    assert sum(c.budget.values()) == 0.0


# ------------------------------------------------------------------ extraction and the LER


def test_the_extraction_carries_clifft_text_the_decoders_prior_and_what_to_sample(surface3):
    from qccd.qec.extract import extract

    prog, arch, exp, cert = surface3["inputs"]
    ex7 = extract(prog, arch, exp, noise=SEVEN, cert=cert)
    ex8 = extract(prog, arch, exp, noise=EIGHT, cert=cert)
    assert ex7.leakage is None
    assert ex8.leakage is not None and ex8.leakage.text == "\n".join(ex8.lines)
    assert str(ex8.circuit) == str(stim.Circuit(fold(ex8.lines)))
    assert (ex8.circuit.num_detectors, ex8.circuit.num_observables) == \
           (ex7.circuit.num_detectors, ex7.circuit.num_observables)
    # the trace still points into the written lines
    tr = next(t for t in ex8.trace if t["type"] == "cool" and any(
        o == "repump" for o in ex8.origin[t["a"]:t["b"]]))
    assert any(ln.startswith("LEVEL_TRANSITION[") for ln in ex8.lines[tr["a"]:tr["b"]])


def test_a_leaking_model_is_sampled_by_clifft_and_decoded_against_the_folded_prior(surface3):
    from qccd.qec import evaluate_memory
    from qccd.qec.leakage import version

    prog, arch, exp, cert = surface3["inputs"]
    budget = {"max_shots": 300, "batch": 100, "max_errors": 10_000, "threads": 1}
    rep8 = evaluate_memory(prog, arch, exp, noise_id=EIGHT, cert=cert, ler_budget=budget, seed=5)
    assert rep8["check"]["ok"], rep8["check"]
    ler = rep8["ler"]
    assert ler["shots"] == 300 and ler["clifft_version"] == version() == "0.14.0"
    assert rep8["tools"]["clifft"] == "0.14.0"
    assert 0.0 <= ler["ler"] < 0.2
    again = evaluate_memory(prog, arch, exp, noise_id=EIGHT, cert=cert, ler_budget=budget, seed=5)
    assert again["ler"]["errors"] == ler["errors"], "one seed, one sample"
    # a model that does not leak is sampled by stim, and its report reads as before
    rep7 = evaluate_memory(prog, arch, exp, noise_id=SEVEN, cert=cert, ler_budget=budget, seed=5)
    assert "clifft_version" not in rep7["ler"] and "clifft" not in rep7["tools"]
