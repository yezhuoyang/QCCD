"""qccd-noise@9 is qccd-noise@8 with two changes (Ke Sun's draft of the paper's error model, 2026-12-17):
the two-ion gate pays for the MEAN of its two ions' heat, and a standalone reset disturbs nobody."""

import gzip
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FX = ROOT / "tests" / "fixtures" / "noise"


def _fixture(key, cooled=True):
    from qccd.arch import Architecture
    from qccd.qec.extract import load_program
    a = json.loads(gzip.open(FX / f"{key}.arch.json.gz", "rt", encoding="utf-8").read())
    t = json.loads(gzip.open(FX / f"{key}.tsir.json.gz", "rt", encoding="utf-8").read())
    if not cooled:
        t["instructions"] = [i for i in t["instructions"] if i.get("type") != "cool"]
    return Architecture.from_json(a), load_program(t)


def _evaluated(model, arch, prog):
    from qccd.evalset.interp import noise_budget
    from qccd.qec.noise import evaluation, get
    ev = evaluation(get(model))
    run = ev.run(prog, arch, rules=False)
    e = ev.evaluator(run)
    return run, noise_budget(e, ev.channels)


def _slope(model):
    from qccd.evalset import load
    return float(load(model).param_text["slope"].split("#")[0])


@pytest.mark.parametrize("key", ["c2lr5x4", "cyclone8_n3"])
def test_the_gate_pays_for_the_mean_of_its_two_ions(key):
    """Without cooling the two ions of a gate meet unequal heat: @9 books slope x the mean of the two,
    gate by gate, where @8 booked slope x the hotter one."""
    arch, prog = _fixture(key, cooled=False)
    run9, b9 = _evaluated("qccd-noise@9", arch, prog)
    run8, b8 = _evaluated("qccd-noise@8", arch, prog)
    pairs = [(s.nbar0[o.ions[0]], s.nbar0[o.ions[1]]) for s in run9.all_steps for o in s.ops if o.kind == "gate2"]
    assert sum(abs(x - y) > 1e-9 for x, y in pairs) > len(pairs) / 2, "the case does not tell the mean from the max"
    slope = _slope("qccd-noise@9")
    assert b9["ms_heating"]["faults"] == pytest.approx(slope * sum((x + y) / 2 for x, y in pairs), rel=1e-9)
    assert b8["ms_heating"]["faults"] == pytest.approx(slope * sum(max(x, y) for x, y in pairs), rel=1e-9)
    assert b9["ms_heating"]["faults"] < b8["ms_heating"]["faults"]
    # the cooled gate's own error is the same in both
    assert b9["ms_base"]["faults"] == pytest.approx(b8["ms_base"]["faults"], rel=1e-12)


def test_a_standalone_reset_disturbs_nobody():
    """@8's reset_crosstalk is gone from @9, and with it its every line of the circuit: on a cooled Goal 3
    programme (whose gates meet two equally cold ions) the circuits differ by those lines and nothing else."""
    from qccd.qec.noise import get
    assert "reset_crosstalk" in get("qccd-noise@8").channel_names()
    assert "reset_crosstalk" not in get("qccd-noise@9").channel_names()
    arch, prog = _fixture("cyclone8_n3")
    _, b9 = _evaluated("qccd-noise@9", arch, prog)
    _, b8 = _evaluated("qccd-noise@8", arch, prog)
    assert b8["reset_crosstalk"]["faults"] > 0
    assert set(b8) - set(b9) == {"reset_crosstalk"}
    for k, v in b9.items():
        assert v["faults"] == pytest.approx(b8[k]["faults"], rel=1e-12, abs=1e-15), k


def test_every_other_line_is_noise_8s():
    """The text is @8's but for the header, the about line, the gate's heat and the reset crosstalk."""
    lib = ROOT / "qccd" / "evalset" / "library"
    t8 = (lib / "qccd-noise@8.eval").read_text(encoding="utf-8").replace("\r\n", "\n").splitlines()
    t9 = (lib / "qccd-noise@9.eval").read_text(encoding="utf-8").replace("\r\n", "\n").splitlines()
    code8 = [x for x in t8 if not x.startswith("#")]
    code9 = [x for x in t9 if not x.startswith("#")]
    only8 = [x for x in code8 if x not in code9]
    only9 = [x for x in code9 if x not in code8]
    assert all("reset_crosstalk" in x or "gate_nbar" in x or "hotter ion" in x or "standalone reset" in x.lower()
               or "the heat it meets" in x or "n_cal = 0.05" in x or x.startswith("evaluation ")
               or x.strip() == "" or "after k:steps where kind(k) = \"reset\"" in x
               or "outside the reset batch" in x for x in only8), only8
    assert all("pair_nbar" in x or "mean" in x or "on average" in x or x.startswith("evaluation ") for x in only9), only9
