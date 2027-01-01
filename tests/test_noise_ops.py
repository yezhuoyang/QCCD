"""Noise operations that take several probabilities: stim's PAULI_CHANNEL_1 and PAULI_CHANNEL_2.

`qccd.evalset.syntax.NOISE_OPS` is the one table of what a channel may write: each operation's
probabilities, in stim's order, and whether it acts on a pair.  Held here:

* a wrong number of probabilities is refused, with the line and the number the operation takes;
* a PAULI_CHANNEL_1 or _2 channel writes its line with every probability, books their sum (per
  ion, per pair), and the circuit is one stim reads;
* an operation with one probability writes exactly the line it always has.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

stim = pytest.importorskip("stim")

from qccd.arch import Architecture
from qccd.evalset import EvalSyntaxError, load
from qccd.evalset.interp import EvalError
from qccd.evalset.syntax import NOISE_OPS
from qccd.ir.tsir import TSIR
from qccd.qec.experiments import MemoryExperiment

ROOT = Path(__file__).resolve().parents[1]
FROZEN = ROOT / "tests" / "fixtures" / "noise_at3"
PC2 = [round(0.0001 * (k + 1), 4) for k in range(15)]


@pytest.fixture(scope="module")
def surface3():
    row = json.loads((FROZEN / "surface3.json").read_text())
    arch = Architecture.from_json(json.loads((FROZEN / "device.json").read_text()))
    return (TSIR.from_json(row["program"]), arch,
            MemoryExperiment.from_spec(row["experiment"], row["qasm"]), row["certificate"])


def _circuit(surface3, channels: str, tmp_path):
    prog, arch, exp, cert = surface3
    # by path: `load` takes a long text for a file name first
    path = tmp_path / "x.eval"
    path.write_text('evaluation "x"\ninclude "qccd-noise@1"\n' + channels, encoding="utf-8")
    ev = load(str(path))
    return ev.circuit(ev.run(prog, arch, experiment=exp, cert=cert))


def _written(circ, name: str) -> list[str]:
    return [line for line, o in zip(circ.lines, circ.origin) if o == name]


@pytest.mark.parametrize("op,n", [("PAULI_CHANNEL_1", 1), ("PAULI_CHANNEL_2", 3), ("X_ERROR", 2), ("DEPOLARIZE2", 15)])
def test_a_wrong_number_of_probabilities_is_refused_with_the_line(op, n):
    k = len(NOISE_OPS[op].args)
    args = ", ".join(["0.01"] * n)
    with pytest.raises(EvalSyntaxError, match=rf"line 4, .*channel c: {op} takes {k} probabilit(y|ies), got {n}"):
        load(f'evaluation "x"\nchannel c "C"\n  after g:two_qubit_gates.\n    {op}({args}) on ions(g);\n')


def test_the_table_is_stims_and_cliffts():
    assert {k: (len(v.args), v.pair, v.conditional) for k, v in NOISE_OPS.items()} == {
        "X_ERROR": (1, False, False), "Y_ERROR": (1, False, False), "Z_ERROR": (1, False, False),
        "DEPOLARIZE1": (1, False, False), "DEPOLARIZE2": (1, True, False),
        "PAULI_CHANNEL_1": (3, False, False), "PAULI_CHANNEL_2": (15, True, False),
        "LEAKAGE": (1, False, False), "LEAKAGE_PARTNER": (3, True, True), "REPUMP": (2, False, True)}
    assert NOISE_OPS["PAULI_CHANNEL_2"].args[0] == "p_IX" and NOISE_OPS["PAULI_CHANNEL_2"].args[-1] == "p_ZZ"


def test_pauli_channels_are_written_and_booked_by_their_sum(surface3, tmp_path):
    circ = _circuit(surface3, (
        'channel pc1 "One-ion Pauli"\n  after g:single_qubit_gates.\n'
        '    PAULI_CHANNEL_1(0.001, 0.002, 0.003) on ions(g);\n'
        'channel pc2 "Two-ion Pauli"\n  after g:two_qubit_gates.\n'
        f'    PAULI_CHANNEL_2({", ".join(map(str, PC2))}) on ions(g);\n'), tmp_path)
    one, two = _written(circ, "pc1"), _written(circ, "pc2")
    assert one and two
    assert all(line.startswith("PAULI_CHANNEL_1(0.001, 0.002, 0.003) ") for line in one)
    args2 = ", ".join(repr(float(p)) for p in PC2)
    assert all(line.startswith(f"PAULI_CHANNEL_2({args2}) ") and len(line.split()) == 17 for line in two)
    ions1 = sum(len(line.split(") ", 1)[1].split()) for line in one)
    assert circ.budget["pc1"] == pytest.approx(0.006 * ions1, rel=1e-12)
    assert circ.budget["pc2"] == pytest.approx(sum(PC2) * len(two), rel=1e-12)
    folded = circ.stim()
    assert str(folded).count("PAULI_CHANNEL_2") >= 1
    assert folded.num_detectors > 0
    sampler = folded.compile_detector_sampler(seed=1)
    assert sampler.sample(64).shape[0] == 64


def test_a_one_probability_channel_writes_the_line_it_always_has(surface3, tmp_path):
    circ = _circuit(surface3, (
        'channel flip "A flip"\n  after r:resets.\n    X_ERROR(1 / 8) on ions(r);\n'
        'channel pc "The same flip"\n  after r:resets.\n    PAULI_CHANNEL_1(1 / 8, 0, 0) on ions(r);\n'), tmp_path)
    flips, pcs = _written(circ, "flip"), _written(circ, "pc")
    assert flips and len(flips) == len(pcs)
    for f, p in zip(flips, pcs):
        qs = f.removeprefix("X_ERROR(0.125) ")
        assert qs != f and qs.split() == sorted(qs.split(), key=int)
        assert p == f"PAULI_CHANNEL_1(0.125, 0.0, 0.0) {qs}"
    assert circ.budget["flip"] == circ.budget["pc"]


def test_none_or_zero_writes_nothing_and_a_negative_among_positives_is_refused(surface3, tmp_path):
    circ = _circuit(surface3, (
        'channel unknown "None"\n  after r:resets.\n    PAULI_CHANNEL_1(0.1, none, 0.1) on ions(r);\n'
        'channel off "All zero"\n  after r:resets.\n    PAULI_CHANNEL_1(0, 0, 0) on ions(r);\n'), tmp_path)
    assert not _written(circ, "unknown") and not _written(circ, "off")
    assert circ.budget["unknown"] == circ.budget["off"] == 0.0
    with pytest.raises(EvalError, match="channel bad: PAULI_CHANNEL_1 has a negative probability"):
        _circuit(surface3, 'channel bad "Bad"\n  after r:resets.\n    PAULI_CHANNEL_1(0.1, -0.05, 0) on ions(r);\n', tmp_path)


def test_the_pages_table_is_this_one():
    """The page's interpreter (qccd/viz/js/evaluate.js) keeps its own copy of the table."""
    js = (ROOT / "qccd" / "viz" / "js" / "evaluate.js").read_text(encoding="utf-8")
    block = re.search(r"var NOISE_OPS = \{(.*?)\n\};", js, re.S).group(1)
    page = {m[1]: (tuple(re.findall(r"'(\w+)'", m[2])), m[3] == "true", m[4] == "true")
            for m in re.finditer(r"(\w+): \{ args: \[([^\]]*)\], pair: (true|false)(?:, conditional: (true))? \}", block)}
    assert page == {k: (v.args, v.pair, v.conditional) for k, v in NOISE_OPS.items()}
