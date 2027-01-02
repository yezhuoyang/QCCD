"""The one pulse table, `qccd.sim.pulses`, which the certificate's check and the noisy circuit both read.

Each Clifford it writes IS the rotation the TSIR names, compared with the unitary written from its
definition: all 16 `(quarter turns, axis)` cases of `R`, all 4 of the frame change and of each entangling
pulse, `MS` and `RZZ` (the two gate sets', `qccd.ir.gate_sets`).
"""

from __future__ import annotations

import cmath
import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

stim = pytest.importorskip("stim")
np = pytest.importorskip("numpy")

from qccd.sim import pulses  # noqa: E402
from qccd.verify import check_cert  # noqa: E402

PI = math.pi


def _circ(fn, *args) -> str:
    c = stim.Circuit()
    fn(c, *args)
    return str(c)


def _tableau(fn, n, *args):
    c = stim.Circuit()
    c.append("I", list(range(n)))
    fn(c, *args)
    return stim.Tableau.from_circuit(c)


X = np.array([[0, 1], [1, 0]], dtype=complex)
Y = np.array([[0, -1j], [1j, 0]], dtype=complex)
Z = np.array([[1, 0], [0, -1]], dtype=complex)
I2 = np.eye(2, dtype=complex)


def _expm_pauli(theta: float, P) -> np.ndarray:
    """exp(-i θ/2 P) for a Pauli (P² = 1)."""
    return math.cos(theta / 2) * np.eye(P.shape[0]) - 1j * math.sin(theta / 2) * P


@pytest.mark.parametrize("k", range(4))
@pytest.mark.parametrize("axis", range(4))
def test_r_is_the_rotation_it_names(k, axis):
    th, ph = k * PI / 2, axis * PI / 2
    U = _expm_pauli(th, math.cos(ph) * X + math.sin(ph) * Y)
    want = stim.Tableau.from_unitary_matrix(U, endian="little")
    assert _tableau(pulses.emit_r, 1, 0, th, ph) == want
    assert _circ(pulses.emit_r, 0, th - 2 * PI, ph - 2 * PI) == _circ(pulses.emit_r, 0, th, ph)   # the same angles


@pytest.mark.parametrize("k", range(4))
def test_ms_is_the_rotation_it_names(k):
    th = k * PI / 2
    assert _circ(pulses.emit_ms, 0, 1, th - 2 * PI) == _circ(pulses.emit_ms, 0, 1, th)
    U = _expm_pauli(th, np.kron(X, X))
    assert _tableau(pulses.emit_ms, 2, 0, 1, th) == \
        stim.Tableau.from_unitary_matrix(U, endian="little")


@pytest.mark.parametrize("k", range(4))
def test_rzz_is_the_rotation_it_names(k):
    th = k * PI / 2
    assert _circ(pulses.emit_rzz, 0, 1, th - 2 * PI) == _circ(pulses.emit_rzz, 0, 1, th)
    U = _expm_pauli(th, np.kron(Z, Z))
    assert _tableau(pulses.emit_rzz, 2, 0, 1, th) == \
        stim.Tableau.from_unitary_matrix(U, endian="little")


def test_the_entangling_pulses_are_the_gate_sets():
    """The same two names in the gate sets, in this table and in the certificate's check."""
    from qccd.ir import gate_sets

    assert tuple(pulses.ENTANGLING) == gate_sets.ENTANGLERS == tuple(check_cert.ENTANGLING) == ("MS", "RZZ")
    assert check_cert.NATIVE == gate_sets.ALL_NATIVE == ("R", "VZ", "MS", "RZZ")
    assert gate_sets.NATIVE == {"ms": ("R", "VZ", "MS"), "rzz": ("R", "VZ", "RZZ")}
    for gate, fn in pulses.ENTANGLING.items():
        assert _circ(pulses.emit_entangler, gate, 0, 1, PI / 2) == _circ(fn, 0, 1, PI / 2)
    # the two pulses are different Cliffords: neither table may stand in for the other
    assert _tableau(pulses.emit_ms, 2, 0, 1, PI / 2) != _tableau(pulses.emit_rzz, 2, 0, 1, PI / 2)


@pytest.mark.parametrize("k", range(4))
def test_vz_is_the_phase_it_names(k):
    lam = k * PI / 2
    U = np.diag([1, cmath.exp(1j * lam)])
    assert _tableau(pulses.emit_vz, 1, 0, lam) == \
        stim.Tableau.from_unitary_matrix(U, endian="little")


def test_a_right_angle_is_a_multiple_of_a_quarter_turn():
    assert all(map(pulses.is_right_angle, (0.0, PI / 2, -PI, 3 * PI / 2 + 1e-12)))
    assert not any(map(pulses.is_right_angle, (0.3, PI / 4)))


def test_non_clifford_is_refused_not_rounded():
    c = stim.Circuit()
    with pytest.raises(pulses.NotClifford):
        pulses.emit_r(c, 0, PI / 4, 0.0)
    with pytest.raises(pulses.NotClifford):
        pulses.emit_ms(c, 0, 1, 0.3)
    with pytest.raises(pulses.NotClifford):
        pulses.emit_rzz(c, 0, 1, 0.3)
    with pytest.raises(pulses.NotClifford):
        pulses.canonical_abstract("T")


def test_abstract_names_and_aliases():
    c = stim.Circuit()
    assert pulses.emit_abstract(c, "cnot", [0, 1]) == 2
    assert pulses.emit_abstract(c, "sdg", [0]) == 1
    assert pulses.emit_abstract(c, "I", [1]) == 1          # an explicit idle is no gate
    assert str(c) == "CX 0 1\nS_DAG 0"
