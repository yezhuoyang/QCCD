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
