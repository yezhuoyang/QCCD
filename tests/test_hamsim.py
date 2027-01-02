"""qccd/hamsim: every fact the Fault-tolerant Hamiltonian Simulation section states about a code,
an injection or a Trotter grouping, recomputed.  Fast (a few seconds)."""
from __future__ import annotations

import math

import pytest

pytest.importorskip("numpy")

from qccd.codes import css as codes, gf2
from qccd.hamsim import bicycle, hamiltonian as hm, star


@pytest.fixture(scope="module")
def code():
    return bicycle.code_42_6_6()


# -- the [[42,6,6]] self-dual bicycle chain code (Xu et al., arXiv:2510.06159) -----------------
def test_parameters(code):
    assert (code.n, code.k) == (42, 6)
    assert code.rank == 18                 # 21 X checks and 21 Z checks, 18 independent of each
    assert {gf2.weight(c) for c in code.checks} == {8}  # every check the same weight-8 pattern
    assert code.commutes()


def test_distance_is_six(code):
    assert code.distance(6) == 6


def test_every_row_is_a_logical_qubit(code):
    for b, i in code.row_logicals():
        assert code.is_logical(code.row(b, i))


def test_shifting_both_blocks_is_a_logical_cycle_of_three(code):
    act = code.logical_action(code.shift(1, 0))
    assert code.preserves_code(code.shift(1, 0))
    assert act == {(b, i): (b, (i + 1) % 3) for b, i in code.row_logicals()}
    # a column shift is an automorphism too, and fixes every row logical
    assert code.preserves_code(code.shift(0, 1))
    assert all(k == v for k, v in code.logical_action(code.shift(0, 1)).items())


def test_one_block_alone_cannot_shift(code):
    assert not code.preserves_code(code.shift(1, 0, blocks=(0,)))
    assert not code.preserves_code(code.shift(1, 0, blocks=(1,)))


def test_one_code_object(code):
    """The simulation view and the gadget layer hold the same code: `bicycle_chain` is
    `bivariate_bicycle` with b = a(x^-1, y^-1), and its X and Z checks are equal."""
    css = code.css
    assert css.family == "bicycle_chain" and css.hx == css.hz
    same = codes.bivariate_bicycle("x", 3, 7, bicycle.A_42_6_6,
                                   [((-i) % 3, (-j) % 7) for i, j in bicycle.A_42_6_6])
    assert (same.hx, same.hz) == (css.hx, css.hz)
    assert css.summary()["k"] == 6


def test_row_basis_and_logicq_basis_are_both_symplectic(code):
    """LogicQ's derived basis and the readable row basis are two bases of one logical space;
    the shift's action is a permutation in the second and an invertible matrix in the first."""
    css = code.css
    assert css.is_logical_basis(*css.logical_basis)
    assert css.is_logical_basis(*code.row_basis)
    mx, _ = css.logical_action(code.shift(1, 0))                 # in LogicQ's basis
    assert gf2.gf2_inv(list(mx), css.k) is not None
    mx3 = css.logical_action([code.shift(1, 0)[code.shift(1, 0)[q]] for q in range(css.n)])[0]
    assert mx3 != tuple(1 << i for i in range(6))                # x^2 is not the identity ...
    cube = list(range(css.n))
    for _ in range(3):
        cube = [code.shift(1, 0)[q] for q in cube]
    assert cube == list(range(css.n))                            # ... x^3 is (l = 3)


def test_logical_action_refuses_what_is_not_an_automorphism(code):
    with pytest.raises(ValueError):
        code.css.logical_action(code.shift(1, 0, blocks=(0,)))
    with pytest.raises(ValueError):
        code.css.logical_action([0] * code.n)


def test_bb_translations_keep_bravyis_codes():
    """The translation automorphisms are not special to chains: both-block shifts keep bb72."""
    l, m, a, b, _ = codes.TUTORIAL_BB["bb72"]
    bb72 = codes.bivariate_bicycle(None, l, m, codes.parse_poly(a, l, m), codes.parse_poly(b, l, m))
    assert bb72.permutation_preserves(codes.bb_translation(bb72, 1, 0))
    assert bb72.permutation_preserves(codes.bb_translation(bb72, 0, 1))
    assert not bb72.permutation_preserves(codes.bb_translation(bb72, 1, 0, blocks=(0,)))
    with pytest.raises(ValueError):
        codes.row_logical_basis(bb72)


# -- parallel STAR (Ismail et al. 2026) ---------------------------------------------------------
def test_angles():
    phi = star.physical_angle(1e-3)
    assert phi == pytest.approx(0.15841, abs=1e-5)
    assert star.logical_angle(phi) == pytest.approx(1e-3, rel=1e-12)
    assert phi ** 3 / 4 == pytest.approx(1e-3, rel=1e-2)   # small-angle law theta ~ phi^3 / 4
    assert star.acceptance(1e-3) == pytest.approx(0.98134, abs=1e-5)


@pytest.mark.parametrize("offset", range(7))
def test_only_whole_rows_survive_post_selection(code, offset):
    r = star.surviving_terms(code, (3, 2, 2), offset)
    assert (r["groups"], r["rank"], r["kernel_dim"]) == (18, 12, 6)
    assert r["rows_span_kernel"]   # 2^6 of the 2^18 terms survive: six independent rotations


def test_rus_rounds():
    want = {1: 2.00, 2: 2.67, 4: 3.50, 6: 4.03, 8: 4.42, 16: 5.38, 32: 6.36}
    for k, v in want.items():
        assert round(star.expected_rus_rounds(k), 2) == v


def test_quoted_fits_arithmetic():
    assert star.fit_error(1e-3, 0.01, star.FIT_STATE) == pytest.approx(1.47e-6, rel=1e-2)
    assert star.fit_error(1e-3, 0.001) == pytest.approx(3.1e-6)


# -- Hamiltonians and their parallel Trotter groups ---------------------------------------------
def test_ring_groups():
    h = hm.heisenberg_ring(6)
    assert [len(g) for g in h.groups] == [3, 3]
    assert all(hm.is_matching(g) for g in h.groups)
    assert sorted(b for g in h.groups for b in g) == sorted(h.bonds)
    assert hm.rotations_per_step(h) == 18


def test_ring_on_two_blocks_needs_only_the_cycle_of_three():
    """A_i = spin 2i, B_i = spin 2i+1: even bonds pair A_i with B_i, odd bonds pair B_i with
    A_(i+1) -- the same gadget after shifting block A by one, the code's order-3 automorphism."""
    h = hm.heisenberg_ring(6)
    A = {2 * i: i for i in range(3)}
    B = {2 * i + 1: i for i in range(3)}
    pairs = lambda g: sorted((A[a] if a in A else A[b], B[b] if b in B else B[a]) for a, b in g)
    assert pairs(h.groups[0]) == [(i, i) for i in range(3)]
    assert pairs(h.groups[1]) == sorted(((i + 1) % 3, i) for i in range(3))


def test_torus_groups():
    h = hm.xxz_torus(6, 6)
    assert (h.n, len(h.bonds)) == (36, 72)
    assert [len(g) for g in h.groups] == [18] * 4
    assert all(hm.is_matching(g) for g in h.groups)
    assert (hm.rotations_per_step(h), hm.rotation_layers_per_step(h)) == (216, 12)


def test_bond_terms_commute():
    import numpy as np
    h = hm.heisenberg_ring(4)
    xx, yy, zz = (hm.matrix([t]) for t in h.bond_terms((0, 1)))
    for a, b in ((xx, yy), (yy, zz), (xx, zz)):
        assert np.allclose(a @ b, b @ a)


def test_trotter_error_converges():
    h = hm.heisenberg_ring(6)
    e = [hm.trotter_error(h, 1.0, r) for r in (8, 16, 32)]
    assert e[0] > e[1] > e[2]
    assert e[1] / e[2] == pytest.approx(2, rel=0.15)         # first order: error ~ 1 / steps
    e2 = [hm.trotter_error(h, 1.0, r, order=2) for r in (8, 16)]
    assert e2[0] / e2[1] == pytest.approx(4, rel=0.15)       # second order: ~ 1 / steps^2


# -- the syndrome round every entry's machine runs (qccd/hamsim/syndrome.py) --------------------
def test_the_published_schedule_is_a_syndrome_round(code):
    from qccd.hamsim import syndrome as sy
    assert all(sy.check_schedule(code, sy.SCHEDULE_B2).values())
    # every monomial is a term of [A | A^T]
    terms = {(0, r, s) for r, s in code.a} | {(1, (-r) % code.l, (-s) % code.m) for r, s in code.a}
    assert {m for layer in sy.SCHEDULE_B2 for m in layer} <= terms


@pytest.mark.parametrize("basis", ["Z", "X"])
def test_the_memory_circuit_is_deterministic_and_imports_unchanged(code, basis):
    from qccd.hamsim import syndrome as sy
    from qccd.qec.stim_import import check_equivalent
    circ = sy.memory_circuit(code, rounds=2, basis=basis)
    dets, obs = circ.compile_detector_sampler().sample(32, separate_observables=True)
    assert not dets.any() and not obs.any()
    assert circ.num_observables == code.k
    exp = sy.memory_experiment(code, rounds=2, basis=basis)
    assert (exp.n_data, exp.n_ancilla) == (42, 42)
    assert not check_equivalent(circ, exp)
