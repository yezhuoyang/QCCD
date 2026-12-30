"""Goal 3's noise ladder (`qccd.qec.noise_ladder`, `goals/goal3/ladder.py`).

* every switch on is qccd-noise@9 exactly: the campaign's circuits (the stim prior and Clifft's), byte for byte;
* the ladder covers the whole model: every channel of qccd-noise@9 but the repump sits behind a factor's
  switch, and
  with every machine factor off no primitive of any family's priced machine takes transport time or
  leaves heat;
* each factor switches what it says and nothing else;
* the uniform circuits of track A are the experiment, with the noise they declare.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GOAL = ROOT / "goals" / "goal3"
for p in (ROOT, GOAL):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
stim = pytest.importorskip("stim")

from qccd.qec import noise_ladder as L  # noqa: E402
from qccd.qec import noiseless_check  # noqa: E402

#: the primitives a program's own operations are priced by: the ladder never zeroes these
OPERATIONS = {"1q_gate", "ms_gate", "measure", "reset", "z_gate"}


def _final_row(code: str, point: str, gate_set: str = "ms") -> dict:
    rows = [json.loads(ln) for ln in (GOAL / "results" / "final" / f"{code}.jsonl").read_text(encoding="utf-8").splitlines()
            if ln.strip()]
    return next(r for r in rows if r["point"] == point and (r.get("gate_set") or "ms") == gate_set)


@pytest.fixture(scope="module")
def c2lr_case(tmp_path_factory):
    import ladder
    row = _final_row("surface3", "c2lr5x5")
    work, _ = ladder._compiled("surface3", ladder.point_of(row), tmp_path_factory.mktemp("ladder"), row["stim"]["sha256"])
    return row, work


def test_every_switch_on_is_the_campaign_s_circuit(c2lr_case):
    import ladder
    import sweep
    from qccd.qec.experiments import MemoryExperiment
    row, work = c2lr_case
    rel = sweep.release("surface3")
    exp = MemoryExperiment.from_spec(rel.detectors(), rel.circuit_text())
    text, info = ladder._emit(work, exp, [f.key for f in L.FACTORS])
    assert ladder._sha(text) == row["stim"]["sha256"]
    # the model leaks: what Clifft samples is the campaign's circuit.clifft too
    assert info["clifft"]["sha256"] == row["clifft"]["sha256"]
    assert info["_clifft"][1]["sampler"] == "clifft" and info["_clifft"][1]["transitions"]


def test_a_shuttling_factor_alone_is_the_circuit_without_it(c2lr_case):
    """Why the noise panel switches one factor OFF the full model and never one factor on alone: time and
    heat are no error channels.  Over gate and readout errors only, a shuttling factor has nothing to be
    charged through (no idle channel reads the time, and the compiler cooled before each gate), so the
    circuit is the one without it, byte for byte.  Off the full model, the same factor changes the circuit."""
    import ladder
    import sweep
    from qccd.qec.experiments import MemoryExperiment
    _, work = c2lr_case
    rel = sweep.release("surface3")
    exp = MemoryExperiment.from_spec(rel.detectors(), rel.circuit_text())
    base = ("gates", "spam")
    alone = ladder._sha(ladder._emit(work, exp, base)[0])
    for k in L.TRANSPORT:
        assert ladder._sha(ladder._emit(work, exp, base + (k,))[0]) == alone, k
    every = [f.key for f in L.FACTORS]
    full = ladder._sha(ladder._emit(work, exp, every)[0])
    for k in ("shuttle_time", "split_merge_time", "cool_time"):
        assert ladder._sha(ladder._emit(work, exp, [x for x in every if x != k])[0]) != full, k


def test_the_program_s_runs_are_the_full_model_and_the_full_model_less_one_factor():
    """One factor at a time, in no order (the project lead, 2026-12-12): on the compiled program the ladder
    has the full model and, a run a factor, the full model with that factor off; and all of shuttling off.
    Nothing switches the factors on in an order, one more a step."""
    every = {f.key for f in L.FACTORS}
    prog = [s for s in L.steps() if s.track == "program"]
    assert [(s.key, s.kind) for s in prog] == [("full", "full")] and set(prog[0].on) == every
    loo = L.leave_one_out()
    assert [s.key for s in loo] == [f"-{f.key}" for f in L.FACTORS[2:]] + ["-transport"]
    for s in loo[:-1]:
        assert every - set(s.on) == {s.key[1:]} and s.kind == "loo"
    assert every - set(loo[-1].on) == set(L.TRANSPORT)
    keys = [s.key for s in L.steps() + loo + L.recompiles() + L.speeds()]
    assert len(keys) == len(set(keys)) and not any(k.startswith("+") or k == "program" for k in keys)
    # shuttling's factors are the model's last
    first_transport = min(i for i, f in enumerate(L.FACTORS) if f.transport)
    assert all(f.transport for f in L.FACTORS[first_transport:])


def test_the_shuttling_speeds_are_the_full_model_compiled_again():
    """The speed sweep (the project lead, 2026-12-13: it "should also be part of joint contribution and progress
    bar"): the full model, every factor on, on the case compiled again at each other speed; the study's own
    speed is the full model itself, so it is no step."""
    every = {f.key for f in L.FACTORS}
    sp = L.speeds()
    assert [s.key for s in sp] == ["speed_1", "speed_2", "speed_8", "speed_16"]
    assert [s.speed_m_s for s in sp] == list(L.SPEEDS) and L.STUDY_SPEED not in L.SPEEDS
    assert all(s.kind == "speed" and s.track == "program" and set(s.on) == every and not s.off for s in sp)
    from qccd.site import goal3_costs
    assert L.STUDY_SPEED == goal3_costs.SPEED_M_S


def test_every_channel_of_the_full_model_is_behind_a_factor_s_switch():
    """qccd-noise-ladder@2 is qccd-noise@9 channel by channel, in its order, each behind a switch; the repump
    alone has none (with no leakage on it has nothing to return)."""
    from qccd.evalset import load
    assert (L.FULL_NOISE, L.LADDER_NOISE) == ("qccd-noise@9", "qccd-noise-ladder@2")
    full, lad = load(L.FULL_NOISE), load(L.LADDER_NOISE)
    assert [c.name for c in full.channels] == [c.name for c in lad.channels]
    switches = {p for f in L.FACTORS for p in f.params}
    assert switches == {k for k in lad.params if k.startswith("on_")}
    for c in lad.channels:
        named = set(re.findall(r"\bon_\w+", c.text))
        if c.name == "repump":
            assert not named
            continue
        assert named and named <= switches, c.name
    # the leaks are sampled: the ladder's text writes LEAKAGE as the full model does
    assert any("LEAKAGE(" in c.text for c in lad.channels if c.name == "ms_leakage")


def test_a_noise_factor_off_sets_only_its_own_switches():
    m = L.noise_model([f.key for f in L.FACTORS if f.key != "crosstalk"])
    assert dict(m.switches) == {"on_crosstalk": False} and m.id == L.LADDER_NOISE
    assert L.noise_model([f.key for f in L.FACTORS]).switches == ()


def _priced_machines():
    """Every family's priced machine at surface3 (no compile: the sweep's device documents)."""
    import sweep
    from families import FAMILIES, points_for
    meta = json.loads((GOAL / "codes" / "surface3_z" / "meta.json").read_text(encoding="utf-8"))
    exp = sweep.load_exp(sweep.release("surface3"))
    out = {}
    for fam in FAMILIES:
        p = points_for(fam, meta)[0]
        out[fam] = sweep.device_doc({**p, "speed_m_s": 4.0}, exp)
    return out


@pytest.fixture(scope="module")
def machines():
    return _priced_machines()


def _costs(doc: dict) -> dict:
    """(primitive, field) -> value, for every time and heat a priced machine declares."""
    out = {}
    for k, v in doc["primitives"].items():
        if not isinstance(v, dict):
            continue
        pts = v.get("curve") or [pt for pts in (v.get("curve_by_degree") or {}).values() for pt in pts] or [v]
        for i, pt in enumerate(pts):
            for f, x in pt.items():
                if (f == "us" or f.startswith("quanta")) and isinstance(x, (int, float)):
                    out[(k, i, f)] = float(x)
    return out


def test_with_every_machine_factor_off_transport_is_free_and_cold_on_every_family(machines):
    on = [f.key for f in L.FACTORS if f.kind == "noise"]
    assert set(machines) == {"Grid", "C2LR", "WISE", "Cyclone", "Helios", "Conveyor"}
    for fam, doc in machines.items():
        off = L.machine_variant(doc, on)
        left = {k: v for k, v in _costs(off).items() if v and k[0] not in OPERATIONS}
        assert not left, (fam, left)
        assert off["heating"]["anomalous_rate_quanta_per_ms"] == 0
        assert off["primitives"]["shuttle_speed"]["speed_m_s"] >= 1e9
        # and the operations keep the table's times
        assert {k: v for k, v in _costs(off).items() if k[0] in OPERATIONS} == \
               {k: v for k, v in _costs(doc).items() if k[0] in OPERATIONS}


def test_every_machine_factor_on_leaves_the_machine_as_priced(machines):
    every = [f.key for f in L.FACTORS]
    for fam, doc in machines.items():
        assert L.machine_variant(doc, every) == doc, fam


@pytest.mark.parametrize("factor,changed", [
    ("shuttle_time", {"shuttle_segment", "junction_cross", "swap_or_stay"}),
    ("split_merge_time", {"split", "merge"}),
    ("swap_time", {"ion_swap", "reorder_or_not"}),
    ("cool_time", {"cool"}),
    ("junction_heat", {"junction_cross", "swap_or_stay"}),
    ("split_merge_heat", {"split", "merge"}),
    ("swap_heat", {"ion_swap", "reorder_or_not"}),
])
def test_each_machine_factor_switches_only_its_own_rows(machines, factor, changed):
    every = [f.key for f in L.FACTORS]
    doc = machines["C2LR"]
    off = L.machine_variant(doc, [k for k in every if k != factor])
    diff = {k[0] for k, v in _costs(doc).items() if _costs(off)[k] != v}
    assert diff and diff <= changed
    assert off["heating"] == doc["heating"]


@pytest.mark.parametrize("step", [s for s in L.steps() if s.track == "uniform"], ids=lambda s: s.key)
def test_the_uniform_circuits_are_the_experiment(step):
    import sweep
    rel = sweep.release("surface3")
    c = stim.Circuit(L.uniform_circuit(rel.circuit_text(), rel.detectors(), step.p))
    assert noiseless_check(c).ok
    assert c.num_detectors == len(rel.detectors()["detectors"]) and c.num_observables == 2
    probs = {round(i.gate_args_copy()[0], 12) for i in c.flattened()
             if i.name in ("DEPOLARIZE1", "DEPOLARIZE2", "X_ERROR", "Z_ERROR")}
    assert probs == {round(v, 12) for v in step.p.values() if v}
    if step.p.get("pidle"):
        # idle noise in every layer: a qubit untouched by a layer is depolarized in it
        assert any(i.name == "DEPOLARIZE1" and len(i.targets_copy()) > 2 for i in c.flattened())


def test_the_table_probabilities_are_the_full_model_s():
    tp = L.table_probabilities()
    assert tp["p1"] == pytest.approx(2.07e-5) and tp["p2"] == pytest.approx(6.7375e-4)
    assert tp["pm"] == 4.3e-4 and tp["pr"] == 5e-5


def _c2lr_point():
    from families import points_for
    meta = json.loads((GOAL / "codes" / "surface3_z" / "meta.json").read_text(encoding="utf-8"))
    return next(p for p in points_for("C2LR", meta) if p["name"] == "c2lr5x5")


def test_the_paper_s_table_at_another_speed_prices_every_rail_by_it():
    import sweep
    exp = sweep.load_exp(sweep.release("surface3"))
    p = _c2lr_point()
    at4 = sweep.device_doc({**p, "speed_m_s": 4.0}, exp)
    at8 = sweep.device_doc({**p, "speed_m_s": 8.0, "pricing": "paper"}, exp)
    assert sweep.device_doc({**p, "speed_m_s": 4.0, "pricing": "paper"}, exp) == at4
    assert at8["primitives"]["shuttle_speed"]["speed_m_s"] == 8.0
    # the travel halves; the junction crossing's 1 us is added to it at any speed (qccd-physics@8)
    j_us = at4["primitives"]["junction_cross"]["curve_by_degree"]["3"][0]["us"]
    assert at8["primitives"]["swap_or_stay"]["us"] == pytest.approx((at4["primitives"]["swap_or_stay"]["us"] - j_us) / 2
                                                                    + j_us)
    # everything else is the table's: split, merge, swap, cooling, heat
    for k in ("split", "merge", "ion_swap", "cool", "junction_cross"):
        assert at8["primitives"][k] == at4["primitives"][k], k
    assert at8["heating"] == at4["heating"]


def test_a_recompiled_counterfactual_prices_its_machine_with_the_factors_off():
    import sweep
    exp = sweep.load_exp(sweep.release("surface3"))
    p = {**_c2lr_point(), "speed_m_s": 4.0}
    cold = sweep.device_doc({**p, "pricing": "paper", "ladder_off": ["split_merge_heat", "junction_heat", "swap_heat"]}, exp)
    assert cold == L.machine_variant(sweep.device_doc(p, exp),
                                     [f.key for f in L.FACTORS if f.key not in ("split_merge_heat", "junction_heat", "swap_heat")])
    assert cold["primitives"]["split"]["curve"][0]["quanta"] == 0 and cold["heating"]["anomalous_rate_quanta_per_ms"] > 0
    assert {s.key: set(s.off) for s in L.recompiles()} == {
        "cold_transport": {"junction_heat", "split_merge_heat", "swap_heat"},
        "no_heat": {"junction_heat", "split_merge_heat", "swap_heat", "background_heat"}}


def test_the_goal3_page_draws_the_ladder_of_a_code_that_has_one(tmp_path, monkeypatch):
    from qccd.site import goal3, goal3_ladder
    rows = []
    for s in L.steps() + L.leave_one_out() + L.recompiles():
        rows.append({"code": "surface3", "point": "c2lr5x5", "family": "C2LR", "gate_set": "ms", "step": s.key,
                     "rounds": 6, "status": "ok", "T_round_ms": 16.0 if s.track == "program" else None,
                     "ler": {"per_round": 1e-4, "per_round_lo": 9e-5, "per_round_hi": 1.1e-4, "errors": 1000, "shots": 10 ** 6}})
    rows[-1] = {**rows[-1], "status": "compile_failed", "why": "surface3/c2lr5x5: rules_failed: R7: 3 times"}
    (tmp_path / "surface3.jsonl").write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    monkeypatch.setattr(goal3_ladder, "RESULTS", tmp_path)
    d = goal3_ladder.data("surface3", ["Grid", "C2LR"])
    assert list(d["fams"]) == ["C2LR"] and d["fams"]["C2LR"]["n"] == "c2lr5x5"
    # the page gets the logical circuit's models, the full model, the full model less one factor and the cases
    # compiled again: none of the steps that switch the factors on in an order (the user, 2026-12-12)
    shown = ([s.key for s in L.steps() if s.track != "program"] + ["full"]
             + [s.key for s in L.leave_one_out()] + [s.key for s in L.recompiles()])
    assert goal3_ladder.shown()[1] == d["full"] == "full"
    assert set(d["fams"]["C2LR"]["r"]) == set(shown) - {"no_heat"}
    assert d["fams"]["C2LR"]["x"] == {"no_heat": "rules_failed: R7: 3 times"}
    assert [s["k"] for s in d["steps"]] == shown
    assert [s["kind"] for s in d["steps"] if s["k"] == d["full"]] == ["full"]
    assert not any(s["k"].startswith("+") or s["k"] == "program" for s in d["steps"] if s["k"] != d["full"])
    assert goal3_ladder.data("surface9", ["C2LR"]) is None
    from qccd.site import build
    page = goal3.page(build.PAGE, build.STYLE)
    if page is not None:
        assert 'id="g3-ladbox"' in page and "function ladder(c)" in page and "__LADDER_JS__" not in page
        # every code's gaps, drawn once whatever tab is open, then one factor at a time: every code side by
        # side (the section's own choice of code, "All codes" first), or one code at full size
        for el in ("g3-lad-sum", "g3-lad-bars", "g3-lad-heat", "g3-lad-codes",
                   "g3-lad-multi", "g3-lad-code", "g3-lad-none"):
            assert f'id="{el}"' in page
        # the shuttling speed is a section of its own (goal3_ladder.SPEED_SECTION), not a plot inside this one
        for el in ("g3-speed", "g3-spd-st", "g3-spd-codes", "g3-spd-what", "g3-spd", "g3-spd-sum", "g3-spd-table"):
            assert f'id="{el}"' in page, el
        assert page.index('<h2 id="gap"') < page.index('<h2 id="speed" data-n="4">The shuttling speed</h2>') < page.index('id="g3-speed"')
        assert "function speed()" in page and "function spdPts(c)" in page and "var SPC = 'all', SPW = 'l'" in page
        for gone in ("g3-lad-plots", "g3-lad-speedbox", "LPLOT", "goal3:ladplot", "c.ladder.speed", "Lr.speed"):
            assert gone not in page, gone
        assert "function ladAll()" in page and "function gapHeat(host)" in page
        assert "var LSEL = 'all'" in page and "function ladMulti()" in page and "function ladOne(c)" in page
        assert ">Every code, one factor at a time</h3>" in page and "the code open above" not in page
        # nothing of the charts that added the factors in an order
        for gone in ("g3-lad-stacks", "GAP_GROUPS", "function gapStack", "step by step", "one factor switched on",
                     "The ladder: each step adds one factor"):
            assert gone not in page, gone
        for hint in ("goal3:ladcode", "goal3:ladopen", "goal3:spdcode", "goal3:spdplot", "goal3:spdopen", "goal3:spdtask"):
            assert f"'{hint}'" in page and hint in goal3.HINTS, hint
        assert 'data-hint="goal3:speed"' in page and "goal3:speed" in goal3.HINTS and "goal3:ladplot" not in goal3.HINTS


def test_the_ladder_compiles_a_case_the_way_its_final_row_says(tmp_path, monkeypatch):
    """A final row of the dedicated Helios scheduler says `scheduler` (sweep.py): the ladder's point for it
    carries the word, and so do the recompiled counterfactuals and the other speeds, which are built from
    that point.  A row's last line is the case; a folder compiled the other way is compiled again."""
    import ladder
    import sweep
    row = next(r for r in ladder.final_rows("surface3", "ms") if r["family"] == "Helios")
    assert "scheduler" not in ladder.point_of(row)                       # the campaign's router: as before
    sched = {**row, "scheduler": True, "rule_set": "helios-shift"}
    point = ladder.point_of(sched)
    assert point["scheduler"] is True and "transport_scale" not in point
    assert ladder.point_of({**sched, "transport_scale": 0.5})["transport_scale"] == 0.5
    # the recompiles and the speeds are `{**point, ...}`: machine, compiler and rule set go with the word
    for more in ({"pricing": "paper", "ladder_off": list(L.recompiles()[0].off)}, {"speed_m_s": 2.0, "pricing": "paper"}):
        doc = sweep.device_doc({**point, **more}, None)
        assert "recool" in doc["primitives"] and "train_follow" in doc["primitives"]
    # the factors switch the scheduler's two steps with the rest: a following time is shuttle time, a
    # re-cool's time is cooling time (the ladder's program steps read the machine the case was compiled on)
    doc = sweep.device_doc({**point, "pricing": "paper"}, None)
    every = [f.key for f in L.FACTORS]
    assert doc["primitives"]["train_follow"]["us"] > 0 and doc["primitives"]["recool"]["us"] == 300.0
    assert L.machine_variant(doc, every) == doc
    for factor, key in (("shuttle_time", "train_follow"), ("cool_time", "recool")):
        off = L.machine_variant(doc, [k for k in every if k != factor])["primitives"]
        other = "recool" if key == "train_follow" else "train_follow"
        assert off[key]["us"] == 0.0 and off[other] == doc["primitives"][other]
    # the last line of a point wins
    monkeypatch.setattr(ladder, "HERE", tmp_path)
    (tmp_path / "results" / "final").mkdir(parents=True)
    (tmp_path / "results" / "final" / "surface3.jsonl").write_text(
        json.dumps(row) + "\n" + json.dumps({**sched, "T_round_ms": 1.0}) + "\n", encoding="utf-8")
    assert [r.get("scheduler") for r in ladder.final_rows("surface3", "ms")] == [True]
    # a folder the campaign's router compiled is not the scheduler's case: it is compiled again
    seen = []

    def grade(code, pt, work_root, prepare=False, noise=None):
        seen.append(pt)
        return {"status": "refused", "why": "(the test compiles nothing)", "scheduler": pt.get("scheduler")}
    monkeypatch.setattr(sweep, "grade", grade)
    work = tmp_path / "w" / "surface3" / row["point"] / "ms"
    work.mkdir(parents=True)
    (work / "circuit.stim").write_text("", encoding="utf-8")
    (work / "grade.json").write_text(json.dumps({"status": "prepared"}), encoding="utf-8")
    with pytest.raises(RuntimeError, match="refused"):
        ladder._compiled("surface3", point, tmp_path / "w", None)
    assert [p.get("scheduler") for p in seen] == [True]
    # ... and one compiled the same way is taken as it is
    (work / "grade.json").write_text(json.dumps({"status": "prepared", "scheduler": True}), encoding="utf-8")
    ladder._compiled("surface3", point, tmp_path / "w", None)
    assert len(seen) == 1


def test_topup_pools_shards_by_their_counts():
    import ladder
    from qccd.qec.decode import per_round, wilson
    a = {"seed": 7, "shots": 1000, "errors": 3, "seconds": 1.0, "decode_seconds": 0.5, "unsolved": 0,
         "stopped": "max_shots", "decoder": "pymatching", "rounds": 7}
    b = {**a, "seed": 8, "errors": 5, "seconds": 2.0}
    est = ladder.pooled([a, b], 7)
    assert (est["shots"], est["errors"], est["seconds"]) == (2000, 8, 3.0)
    assert (est["lo"], est["hi"]) == wilson(8, 2000)
    assert est["per_round"] == per_round(8 / 2000, 7) and est["per_round_hi"] == per_round(wilson(8, 2000)[1], 7)
    assert [s["seed"] for s in est["shards"]] == [7, 8] and est["decoder"] == "pymatching"
    # pooled again with one more shard, from the kept shards alone
    again = ladder.pooled([{**est, **s} for s in est["shards"]] + [{**a, "seed": 9}], 7)
    assert (again["shots"], again["errors"], again["seconds"]) == (3000, 11, 4.0)


def test_a_ladder_case_is_sampled_to_the_precision_standard_at_its_own_rate():
    """ladder_campaign.case_target: every case's target is the standard's count of logical errors from two
    people; a case the ladder measured has its shard sized to count about SHARD_ERRORS and room for the
    standard, one it did not keeps the table's shard and the release's ceiling."""
    import ladder_campaign as LC
    from qccd.qec import precision as P
    budget = {"decoder": "pymatching", "max_shots": 2_000_000, "max_errors": 200, "seed": 1}
    row = lambda shots, errors: {"ms": (None, {"ler": {"shots": shots, "errors": errors}})}  # noqa: E731
    t = LC.case_target("surface3", budget, row(3_000_000, 1004))
    assert t["errors"] == P.COMPARE_ERRORS == 400 and t["min_contributors"] == 2
    rate = 1004 / 3_000_000
    assert abs(t["shard_shots"] * rate - P.SHARD_ERRORS) < 0.05 * P.SHARD_ERRORS
    assert t["max_shots"] >= P.HEADROOM * P.COMPARE_ERRORS / rate and t["max_shots"] > budget["max_shots"]
    for unmeasured in (row(1_000_000, 3), {"ms": (None, {})}):
        u = LC.case_target("surface3", budget, unmeasured)
        assert u["errors"] == 400 and u["max_shots"] == budget["max_shots"] and "rate_estimate" not in u
        # a shuttling-speed case the ladder only compiled: sized by the rate it is given (its base case's)
        e = LC.case_target("surface3", budget, unmeasured, 2e-4)
        assert e["rate_estimate"] == 2e-4 and abs(e["shard_shots"] * 2e-4 - P.SHARD_ERRORS) < 0.05 * P.SHARD_ERRORS
    # the ladder's own measurement wins over the rate it is given
    assert LC.case_target("surface3", budget, row(3_000_000, 1004), 2e-4)["rate_estimate"] == float(f"{rate:.4g}")


def test_the_speed_cases_are_sized_by_their_base_case_s_pooled_rate():
    """ladder_campaign build --of-rates: the shuttling-speed cases (compiled, never sampled by the ladder) take
    their base case's pooled rate as the expected rate."""
    import ladder_campaign as LC
    rates = {"surface3/grid4x4": {"ms": 1e-3, "rzz": 2e-3}, "surface3/c2lr5x4": {"rzz": 4e-3}}
    speed = {"ladder": {"kind": "speed"}}
    assert LC.expected_rate(speed, {"id": "surface3/grid4x4"}, rates) == 1e-3          # its MS rate
    assert LC.expected_rate(speed, {"id": "surface3/c2lr5x4"}, rates) == 4e-3          # else its lowest
    assert LC.expected_rate(speed, {"id": "surface3/wise_h3_3x3"}, rates) is None      # none pooled yet


def test_a_run_with_a_factor_off_is_sized_to_reach_the_target():
    """--prior-rates: a factor that carried most of the error leaves a low rate, and the release's ceiling would end
    such a case far short of the target's errors (2026-12-19: 550 cases of goal3-ladder@5, most of surface5 and 7)."""
    import ladder_campaign as LC
    base, cid = {"id": "surface7/c2lr9x9"}, "surface7/c2lr9x9@-crosstalk"
    of, prior, then = {base["id"]: {"ms": 1e-4}}, {cid: {"ms": 1e-5}}, {base["id"]: {"ms": 2e-4}}
    for kind in ("loo", "recompile"):
        case = {"id": cid, "ladder": {"kind": kind}}
        assert LC.expected_rate(case, base, of) == 1e-4                                   # no earlier campaign
        assert LC.expected_rate(case, base, of, prior, then) == pytest.approx(5e-6)       # the share it had there
        assert LC.expected_rate(case, base, of, {cid: {"ms": 9e-4}}, then) == 1e-4        # never above the full model
        assert LC.expected_rate(case, base, {}, prior, then) is None
    assert LC.expected_rate({"id": cid, "ladder": {"kind": "speed"}}, base, of, prior, then) == 1e-4
    logical = {"id": "surface7/logical@uniform_0.0001", "ladder": {"kind": "logical"}}
    assert LC.expected_rate(logical, base, of, {logical["id"]: {"ms": 3e-7}}) == 3e-7
    files = {"ms": (None, {"clifft_sha256": "x"})}
    t = LC.case_target("surface7", {"max_shots": 2_000_000, "decoder": "pymatching"}, files, 5e-6)
    assert t["max_shots"] * 5e-6 >= t["errors"]


def test_the_ladder_campaign_is_one_case_per_distinct_circuit(monkeypatch):
    """ladder_campaign.plan: steps that come to the same circuits in both gate sets are one case; a step that
    IS the base case's circuit is 'base' (the board's own campaign samples it); a step RZZ could not make
    refuses RZZ; a step without its MS circuit is left out (a case needs its reference variant)."""
    import ladder
    import ladder_campaign as LC
    monkeypatch.setattr(ladder, "_stim_of", lambda work, r: Path(r["stim_sha256"] + ".stim"))
    prog = [s for s in L.steps() + L.leave_one_out() + L.recompiles() + L.speeds() if s.track == "program"]
    logical = [s for s in L.steps() if s.track != "program"]
    shas = {s.key: (f"m{i}", f"r{i}") for i, s in enumerate(prog)}
    shas["full"] = shas["-swap_heat"] = ("A", "B")                           # the whole model: the case itself
    shas["-junction_heat"] = shas["-split_merge_heat"] = ("X", "Y")          # one circuit, two steps
    rows = {}
    for s in prog:
        m, z = shas[s.key]
        if s.key != "-crosstalk":                                            # MS could not make it: no case
            rows[("grid4x4", "ms", s.key)] = {"stim_sha256": m, "status": "ok"}
        if s.kind == "speed":                                                # the speeds are compiled for MS only
            continue
        rows[("grid4x4", "rzz", s.key)] = ({"status": "compile_failed", "why": "rules_failed: R7"} if s.key == "no_heat"
                                            else {"stim_sha256": z, "status": "ok"})
    for s in logical:
        rows[("grid4x4", "ms", s.key)] = {"stim_sha256": "u" + s.key, "status": "ok"}
    base = [{"id": "surface3/grid4x4", "point": "grid4x4", "family": "Grid",
             "gate_sets": {"ms": {"stim_sha256": "A"}, "rzz": {"stim_sha256": "B"}}}]
    cases, index = LC.plan("surface3", base, rows)
    by = {c["id"]: c for c in cases}
    assert [c["id"] for c in cases[:len(logical)]] == [f"surface3/logical@{s.key}" for s in logical]
    assert index["uniform"] == {s.key: f"surface3/logical@{s.key}" for s in logical}
    x = by["surface3/grid4x4@-junction_heat"]
    assert x["ladder"]["steps"] == ["-junction_heat", "-split_merge_heat"] and set(x["_files"]) == {"ms", "rzz"}
    assert x["ladder"]["kind"] == "loo" and "surface3/grid4x4@-split_merge_heat" not in by
    assert index["points"]["grid4x4"]["ms"]["-split_merge_heat"] == "surface3/grid4x4@-junction_heat"
    assert index["points"]["grid4x4"]["ms"]["full"] == index["points"]["grid4x4"]["rzz"]["-swap_heat"] == "base"
    assert not any(c["id"].endswith(("@full", "@-swap_heat", "@-crosstalk")) for c in cases)
    assert not any("@+" in c["id"] or c["id"].endswith("@program") for c in cases)
    assert "-crosstalk" not in index["points"]["grid4x4"]["ms"]
    nh = by["surface3/grid4x4@no_heat"]
    assert set(nh["_files"]) == {"ms"} and "R7" in nh["gate_sets_refused"]["rzz"]
    assert "no_heat" not in index["points"]["grid4x4"]["rzz"]
    # a speed is a case of its own, MS only: RZZ is refused with the reason, and the index names it under MS
    for s in L.speeds():
        v = by[f"surface3/grid4x4@{s.key}"]
        assert v["ladder"]["kind"] == "speed" and v["ladder"]["speed_m_s"] == s.speed_m_s and set(v["_files"]) == {"ms"}
        assert "compiled for MS only" in v["gate_sets_refused"]["rzz"]
        assert index["points"]["grid4x4"]["ms"][s.key] == v["id"] and s.key not in index["points"]["grid4x4"]["rzz"]
    # every program step but the two that are the case, the shared one and the one MS could not make
    assert len(cases) == len(logical) + len(prog) - 2 - 1 - 1


def test_helios_without_heat_is_held_to_the_budget_every_architecture_has():
    """The two runs compiled again without heat drop coolings, which Helios's HS7 forbids whatever the heat: in
    them only, Helios is judged by helios-heat-study, helios-deck with R7's budget in place of HS7's cooling."""
    import families
    from qccd.ruleset import load
    deck, study = load("helios-deck"), load(families.rule_spec("helios-heat-study"))
    assert set(study.ids) == set(deck.ids) - {"HS7"} | {"HS7a"} and "R7" in study.ids
    text = {r.id: r.text for r in deck.rules}
    assert all(r.text == text[r.id] for r in study.rules if r.id != "HS7a")
    for s in L.recompiles():
        assert families.rule_set({"family": "Helios", "ladder_off": list(s.off)}) == "helios-heat-study"
    for fam in families.FAMILIES:
        assert families.rule_set({"family": fam}) == families.rule_set({"family": fam, "speed_m_s": 8.0}) == families.RULES[fam]
        if fam != "Helios":
            assert families.rule_set({"family": fam, "ladder_off": ["junction_heat"]}) == families.RULES[fam]


def test_runs_added_to_a_published_noise_campaign():
    """ladder_campaign.added: the published index with a further campaign's runs in it, and who samples them; a
    run the published campaign has already, or one of another model, is refused."""
    import ladder_campaign as LC
    of = {"of": "p@1", "noise": "n@9", "physics": "q@8"}
    old = {"campaign": "l@5", **of, "codes": {"surface3": {"uniform": {}, "points": {"h": {"ms": {"full": "base"}}}}}}
    new = {"campaign": "l-h@1", **of, "codes": {"surface3": {"uniform": {}, "points": {"h": {"ms": {"no_heat": "surface3/h@no_heat"}}}}}}
    got = LC.added(old, new, ["surface3/h@no_heat"])
    assert got["codes"]["surface3"]["points"]["h"]["ms"] == {"full": "base", "no_heat": "surface3/h@no_heat"}
    assert got["campaign"] == "l@5" and got["extra"] == {"l-h@1": ["surface3/h@no_heat"]} and "extra" not in old
    with pytest.raises(SystemExit):
        LC.added({**old, "noise": "n@8"}, new, [])
    new["codes"]["surface3"]["points"]["h"]["ms"] = {"full": "surface3/h@full"}
    with pytest.raises(SystemExit):
        LC.added(old, new, [])


def test_the_speed_section_s_data(tmp_path, monkeypatch):
    """goal3_ladder.speed_data: every MS case of a code at each speed, its own compile's time per round, and a rate
    one computer sampled: the ladder's own row, or the first speed study's when its circuit is the same."""
    from qccd.site import goal3_ladder
    ax = goal3_ladder.speed_axis()
    assert ax == {"v": [1, 2, 4, 8, 16], "study": 4, "keys": ["speed_1", "speed_2", None, "speed_8", "speed_16"]}
    ler = {"per_round": 1e-4, "per_round_lo": 9e-5, "per_round_hi": 1.1e-4, "errors": 1000, "shots": 10 ** 6}
    row = lambda point, step, **k: {"code": "surface3", "point": point, "family": "Grid", "gate_set": "ms", "step": step,
                                    "rounds": 6, **k}
    rows = [row("grid4x4", "full", status="ok", T_round_ms=20.0, stim_sha256="f", ler=ler),
            row("grid4x4", "speed_1", status="prepared", T_round_ms=40.0, stim_sha256="s1"),
            row("grid4x4", "speed_2", status="prepared", T_round_ms=30.0, stim_sha256="old"),
            row("grid4x4", "speed_8", status="prepared", T_round_ms=99.0, stim_sha256="s8a"),
            row("grid4x4", "speed_8", status="ok", T_round_ms=15.0, stim_sha256="s8", ler={**ler, "errors": 500}),
            row("grid4x4", "speed_16", status="compile_failed", why="surface3/grid4x4: rules_failed: R7"),
            row("grid4x4", "-cool_time", status="ok", T_round_ms=1.0, stim_sha256="x", ler=ler),
            {**row("grid4x4", "speed_1", status="prepared", T_round_ms=41.0, stim_sha256="z"), "gate_set": "rzz"}]
    (tmp_path / "surface3.jsonl").write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    (tmp_path / "speed").mkdir()
    (tmp_path / "speed" / "surface3.jsonl").write_text(json.dumps(
        {**row("grid4x4", "full", speed_m_s=2.0), "status": "ok", "stim_sha256": "old", "ler": {**ler, "errors": 1234}}), encoding="utf-8")
    (tmp_path / "surface5.jsonl").write_text(json.dumps(rows[0]), encoding="utf-8")
    monkeypatch.setattr(goal3_ladder, "RESULTS", tmp_path)
    sp = goal3_ladder.speed_data("surface3")
    p = sp["pts"]["grid4x4"]
    assert list(sp["pts"]) == ["grid4x4"] and p["f"] == "Grid"
    # a rate is per round over the page's rounds (the code's d, as the campaigns count), not the row's (2d)
    ler6 = {"ler": 6e-4, "lo": 5e-4, "hi": 7e-4, "per_round": 1e-4, "errors": 1000, "shots": 10 ** 6}
    from qccd.qec.decode import per_round
    assert goal3_ladder._rate_at({"ler": ler6}, 3) == [per_round(6e-4, 3), per_round(5e-4, 3), per_round(7e-4, 3), 1000, 10 ** 6]
    assert goal3_ladder._rate_at({"ler": ler}, 3)[0] == 1e-4                      # no shot rate: the row's own
    # the study's speed is the full model's own row; a later row of a step wins; RZZ and the other steps are not drawn
    assert p["T"] == [40.0, 30.0, 20.0, 15.0, None]
    assert [r and r[3] for r in p["r"]] == [None, 1234, 1000, 500, None]
    assert p["x"] == {"4": "rules_failed: R7"}
    # a code with no speed compile has no speed data (the page says it is not compiled yet)
    assert goal3_ladder.speed_data("surface5") is None and goal3_ladder.speed_data("surface9") is None
    menu = goal3_ladder.menu()
    assert menu["speed"] == [[s.key, f"{s.speed_m_s:g} m/s"] for s in L.speeds()]


def test_the_noise_menu_and_the_case_files_the_page_fetches(tmp_path, monkeypatch):
    from qccd.site import goal3_ladder
    # the noise panel: the full model, and the full model with one factor off, a choice a factor, in no order;
    # the one group it offers is all of shuttling.  Nothing accumulated, nothing else to pick
    menu = goal3_ladder.menu()
    assert [f["k"] for f in menu["factors"]] == [f.key for f in L.FACTORS]
    assert {f["g"] for f in menu["factors"]} == {g for g, _ in menu["groups"]}
    assert [f["k"] for f in menu["factors"] if f["g"] in ("time", "heat")] == list(L.TRANSPORT)
    assert "models" not in menu and "always" not in menu and "steps" not in menu
    assert menu["full"]["k"] == "full" and menu["full"]["lab"].startswith("The full model")
    off = menu["off"]
    # gates and SPAM are never off; every other factor has its one run, the full model without it
    assert [m["f"] for m in off] == [f.key for f in L.FACTORS[2:]] and [m["k"] for m in off] == [f"-{m['f']}" for m in off]
    assert [m["name"] for m in off] == [f.label for f in L.FACTORS[2:]]
    assert {m["k"]: m["lab"] for m in off}["-cool_time"] == "Full model without cooling time"
    assert menu["shuttling"]["k"] == "-transport"
    loo = {s.key: s for s in L.leave_one_out()}
    every = {f.key for f in L.FACTORS}
    for m in off:
        assert every - set(loo[m["k"]].on) == {m["f"]}
    assert every - set(loo["-transport"].on) == set(L.TRANSPORT)
    keys = ["full", "-transport"] + [m["k"] for m in off] + [k for k, _ in menu["uniform"] + menu["recompile"] + menu["speed"]]
    assert len(keys) == len(set(keys)) and not any(k.startswith("+") or k == "program" for k in keys)
    rows = [{"code": "surface3", "point": "grid4x4", "family": "Grid", "gate_set": g, "step": s, "rounds": 3,
             "status": "ok", "T_round_ms_final": 1.8,
             "ler": {"per_round": 1e-4, "per_round_lo": 9e-5, "per_round_hi": 1.1e-4, "errors": 200, "shots": 10 ** 6}}
            for g in ("ms", "rzz") for s in ("program", "full", "-cool_time")]
    rows.append({**rows[0], "step": "no_heat", "status": "compile_failed", "why": "surface3/grid4x4: rules_failed: R7"})
    (tmp_path / "surface3.jsonl").write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    monkeypatch.setattr(goal3_ladder, "RESULTS", tmp_path)
    monkeypatch.setattr(goal3_ladder, "CAMPAIGN_INDEX", tmp_path / "campaign" / "index.json")
    assert goal3_ladder.campaign_id() is None
    out = tmp_path / "site"
    assert goal3_ladder.write_files(out, ["surface3", "surface9"]) == ["ladder/surface3.json"]
    cf = json.loads((out / "ladder" / "surface3.json").read_text(encoding="utf-8"))
    assert set(cf["cases"]) == {"grid4x4|ms", "grid4x4|rzz"} and cf["rounds"] == 3
    # the full model and the runs with one factor off; a row of a step the ladder does not have is left out
    assert set(cf["cases"]["grid4x4|ms"]["r"]) == {"full", "-cool_time"} and cf["full"] == "full"
    assert cf["cases"]["grid4x4|ms"]["x"] == {"no_heat": "rules_failed: R7"}
    (tmp_path / "campaign").mkdir()
    (tmp_path / "campaign" / "index.json").write_text(json.dumps({"campaign": "goal3-ladder@1", "codes": {}}), encoding="utf-8")
    assert goal3_ladder.campaign_id() == "goal3-ladder@1"
    assert goal3_ladder.write_files(out, ["surface3"])[-1] == "ladder/campaign.json"
    # a code compiled only (prepared rows, for the campaign to sample): its ladder has been run, but no case file
    prep = [{**rows[0], "code": "bb72", "status": "prepared", "stim_sha256": "ab" * 32, "ler": None}]
    (tmp_path / "bb72.jsonl").write_text(json.dumps(prep[0]), encoding="utf-8")
    assert goal3_ladder.sampled("surface3") and not goal3_ladder.sampled("bb72") and not goal3_ladder.sampled("surface9")
    assert goal3_ladder.case_file("bb72") is None and "ladder/bb72.json" not in goal3_ladder.write_files(out, ["bb72"])


# ---- a revision's noise runs (2026-12-30): cases of the base campaign compiled again have a ladder of their own


def test_the_ladder_takes_a_revision_s_cases_from_their_own_rows(tmp_path):
    """ladder.final_rows(final=): the rows of the cases to take apart are the final run's unless a folder is named
    (a revision's cases, `campaign.py build --of`, are rows of their own); the last line of a point wins."""
    import ladder
    row = {"code": "surface3", "family": "Helios", "point": "helios98", "gate_set": "ms", "status": "prepared",
           "T_round_ms": 92.4, "scheduler": True}
    (tmp_path / "surface3.jsonl").write_text("\n".join(json.dumps(r) for r in (
        {**row, "T_round_ms": 99.0}, row, {**row, "gate_set": "rzz", "T_round_ms": 92.3})), encoding="utf-8")
    got = ladder.final_rows("surface3", "ms", tmp_path)
    assert [(r["point"], r["T_round_ms"], r["scheduler"]) for r in got] == [("helios98", 92.4, True)]
    assert [r["T_round_ms"] for r in ladder.cases("surface3", "rzz", ["helios98"], "fastest", tmp_path)] == [92.3]
    assert ladder.final_rows("surface9", "ms", tmp_path) == []
    # the default is the final run's folder, and the options name the two folders
    assert {r["point"] for r in ladder.final_rows("surface3", "ms")} >= {"helios98"}
    src = (GOAL / "ladder.py").read_text(encoding="utf-8")
    assert 'p.add_argument("--final"' in src and 'p.add_argument("--rows"' in src


def test_a_revision_s_noise_campaign_is_its_programs_runs_in_the_gate_sets_it_was_made_in(monkeypatch):
    """ladder_campaign.plan(gate_sets, logical_too=False): the runs of a revised program, made in MS alone, are
    cases in MS alone (the base case's RZZ is not asked for and not refused); a run that IS the revised case's
    circuit is 'base'; the logical circuit's runs are left to the published campaign."""
    import ladder
    import ladder_campaign as LC
    monkeypatch.setattr(ladder, "_stim_of", lambda work, r: Path(work) / (r["stim_sha256"] + ".stim"))
    prog = [s for s in L.steps() + L.leave_one_out() + L.recompiles() + L.speeds() if s.track == "program"]
    logical = [s for s in L.steps() if s.track != "program"]
    shas = {s.key: f"m{i}" for i, s in enumerate(prog)}
    for k in ("full", "-swap_time", "cold_transport"):                       # the case's own circuit
        shas[k] = "A"
    shas["no_heat"] = shas["-background_heat"]                               # one circuit, two runs
    rows = {("helios98", "ms", s.key): {"stim_sha256": shas[s.key], "status": "prepared"} for s in prog}
    for s in logical:
        rows[("helios98", "ms", s.key)] = {"stim_sha256": "u" + s.key, "status": "prepared"}
    base = [{"id": "surface3/helios98", "point": "helios98", "family": "Helios",
             "gate_sets": {"ms": {"stim_sha256": "A"}, "rzz": {"stim_sha256": "B"}}}]
    cases, index = LC.plan("surface3", base, rows, (), ("ms",), Path("W"), False)
    assert index["uniform"] == {} and not any("logical" in c["id"] for c in cases)
    ix = index["points"]["helios98"]
    assert set(ix) == {"ms"} and {k for k, v in ix["ms"].items() if v == "base"} == {"full", "-swap_time", "cold_transport"}
    assert ix["ms"]["no_heat"] == ix["ms"]["-background_heat"] == "surface3/helios98@-background_heat"
    assert all(set(c["_files"]) == {"ms"} and "gate_sets_refused" not in c for c in cases)
    assert all(c["_files"]["ms"][0].parent == Path("W") for c in cases)       # the circuits' folder is the one named
    assert len(cases) == len(prog) - 3 - 1 and all(c["ladder"]["base_case"] == "surface3/helios98" for c in cases)
    # in both gate sets (the default) the same rows would refuse RZZ, run by run
    both, _ = LC.plan("surface3", base, rows)
    assert any("rzz" in (c.get("gate_sets_refused") or {}) for c in both)


def test_a_revision_s_noise_runs_in_the_published_index():
    """ladder_campaign.revised: the published index with the runs of a revision's noise campaign under `revised`
    (the revision -> its noise campaign and its runs); only of a revision of the campaign the index takes apart,
    under the same model, the programs' runs alone, and one noise campaign a revision."""
    import ladder_campaign as LC
    old = {"campaign": "l@5", "of": "p@1", "noise": "n@9", "physics": "q@8", "extra": {"l-h@1": ["surface3/h@no_heat"]},
           "codes": {"surface3": {"uniform": {"uniform_0.001": "surface3/logical@uniform_0.001"},
                                  "points": {"h": {"ms": {"full": "base", "-cool_time": "surface3/h@-cool_time"}}}}}}
    new = {"campaign": "l-r@1", "of": "p-r@1", "noise": "n@9", "physics": "q@8",
           "codes": {"surface3": {"uniform": {}, "points": {"h": {"ms": {"full": "base", "-cool_time": "surface3/h@-cool_time"}}}}}}
    base = {"id": "p-r@1", "kind": "revision", "of": "p@1"}
    got = LC.revised(old, new, base)
    assert got["revised"] == {"p-r@1": {"campaign": "l-r@1", "codes": {"surface3": {"points": new["codes"]["surface3"]["points"]}}}}
    # the published campaign's own runs, and the runs added to it, are as they were
    assert {k: v for k, v in got.items() if k != "revised"} == old and "revised" not in old
    for bad_base in ({**base, "kind": "goal3"}, {**base, "of": "p@0"}):
        with pytest.raises(SystemExit):
            LC.revised(old, new, bad_base)
    with pytest.raises(SystemExit):
        LC.revised({**old, "physics": "q@7"}, new, base)
    with pytest.raises(SystemExit):
        LC.revised(got, new, base)                                            # it has its noise campaign already
    with pytest.raises(SystemExit):                                           # a case the published index has not
        LC.revised(old, {**new, "codes": {"surface3": {"uniform": {}, "points": {"z": {"ms": {}}}}}}, base)
    with pytest.raises(SystemExit):                                           # the logical circuit's runs are not its own
        LC.revised(old, {**new, "codes": {"surface3": {"uniform": {"uniform_0.001": "x"}, "points": {}}}}, base)
    src = (GOAL / "ladder_campaign.py").read_text(encoding="utf-8")
    assert all(f'b.add_argument("--{o}"' in src for o in ("revises", "rows", "work", "gate-sets", "measured"))


def test_the_page_s_data_of_a_revised_case_s_noise_runs(tmp_path, monkeypatch):
    """goal3_ladder.data, case_file and speed_data: the runs of a case a revision compiled again are beside the
    campaign's own (`rev`: the revision -> the same family / case / point), for the revisions the index publishes
    (`revised`) whose rows are in results/ladder/revised/<revision>; nothing of them otherwise."""
    from qccd.site import goal3_ladder
    row = lambda point, step, **k: {"code": "surface3", "point": point, "family": "Helios", "gate_set": "ms", "step": step,
                                    "rounds": 6, "status": "prepared", "T_round_ms_final": 176.0, **k}
    own = [row("helios98", "full", T_round_ms=176.0, stim_sha256="f"), row("helios98", "-cool_time", T_round_ms=152.0),
           row("helios98", "speed_1", T_round_ms=570.0), {**row("helios98", "full", T_round_ms=176.5), "gate_set": "rzz"}]
    mine = [row("helios98", "full", T_round_ms=92.4, T_round_ms_final=92.4, stim_sha256="g", cools=48),
            row("helios98", "-cool_time", T_round_ms=79.2, T_round_ms_final=92.4),
            row("helios98", "speed_1", T_round_ms=281.0, T_round_ms_final=92.4),
            row("other98", "full", T_round_ms=1.0, T_round_ms_final=1.0)]      # no case of the campaign's ladder
    (tmp_path / "surface3.jsonl").write_text("\n".join(json.dumps(r) for r in own), encoding="utf-8")
    monkeypatch.setattr(goal3_ladder, "RESULTS", tmp_path)
    monkeypatch.setattr(goal3_ladder, "CAMPAIGN_INDEX", tmp_path / "campaign" / "index.json")
    (tmp_path / "campaign").mkdir()
    index = {"campaign": "l@5", "of": "p@1", "codes": {}}
    (tmp_path / "campaign" / "index.json").write_text(json.dumps(index), encoding="utf-8")
    rev = tmp_path / "revised" / "p-r@1"
    rev.mkdir(parents=True)
    (rev / "surface3.jsonl").write_text("\n".join(json.dumps(r) for r in mine), encoding="utf-8")
    # the index does not publish the revision's runs: nothing of them on the page
    assert goal3_ladder.revisions() == []
    assert "rev" not in goal3_ladder.data("surface3", ["Helios"]) and "rev" not in goal3_ladder.case_file("surface3")
    assert "rev" not in goal3_ladder.speed_data("surface3")
    (tmp_path / "campaign" / "index.json").write_text(json.dumps({**index, "revised": {
        "p-r@1": {"campaign": "l-r@1", "codes": {}}, "p-r@2": {"campaign": "l-r@2", "codes": {}}}}), encoding="utf-8")
    assert goal3_ladder.revisions() == ["p-r@1"]                             # the other has no rows here
    d = goal3_ladder.data("surface3", ["Helios"])
    assert d["pooled"] and d["fams"]["Helios"]["T"] == 176.0 and d["fams"]["Helios"]["r"]["-cool_time"][5] == 152.0
    x = d["rev"]["p-r@1"]["Helios"]
    assert (x["n"], x["gs"], x["T"]) == ("helios98", "ms", 92.4) and set(x["r"]) == {"full", "-cool_time"}
    assert x["r"]["-cool_time"][5] == 79.2 and x["r"]["full"][6] == 48 and x["r"]["full"][0] is None
    cf = goal3_ladder.case_file("surface3")
    assert set(cf["cases"]) == {"helios98|ms", "helios98|rzz"} and cf["cases"]["helios98|ms"]["T"] == 176.0
    assert set(cf["rev"]["p-r@1"]) == {"helios98|ms"} and cf["rev"]["p-r@1"]["helios98|ms"]["T"] == 92.4
    assert cf["rev"]["p-r@1"]["helios98|ms"]["r"]["-cool_time"][5] == 79.2
    sp = goal3_ladder.speed_data("surface3")
    assert sp["pts"]["helios98"]["T"] == [570.0, None, 176.0, None, None]
    assert set(sp["rev"]["p-r@1"]) == {"helios98"} and sp["rev"]["p-r@1"]["helios98"]["T"] == [281.0, None, 92.4, None, None]
    out = tmp_path / "site"
    goal3_ladder.write_files(out, ["surface3"])
    assert json.loads((out / "ladder" / "campaign.json").read_text(encoding="utf-8"))["revised"]["p-r@1"]["campaign"] == "l-r@1"
    assert "rev" in json.loads((out / "ladder" / "surface3.json").read_text(encoding="utf-8"))
