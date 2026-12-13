"""Goal 3's noise ladder (`qccd.qec.noise_ladder`, `goals/goal3/ladder.py`).

* every switch on is qccd-noise@6 exactly: the campaign's circuit, byte for byte;
* the ladder covers the whole model: every channel of qccd-noise@6 sits behind a factor's switch, and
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
    text, _ = ladder._emit(work, exp, [f.key for f in L.FACTORS])
    assert ladder._sha(text) == row["stim"]["sha256"]


def test_the_last_step_is_the_whole_model_and_steps_add_one_factor_each():
    prog = [s for s in L.steps() if s.track == "program"]
    assert set(prog[-1].on) == {f.key for f in L.FACTORS}
    assert prog[0].on == ("gates", "spam")
    for a, b in zip(prog, prog[1:]):
        assert len(set(b.on) - set(a.on)) == 1 and set(a.on) <= set(b.on)
    # transport comes last: every step before it is the machine with free, cold transport
    first_transport = min(i for i, f in enumerate(L.FACTORS) if f.transport)
    assert all(f.transport for f in L.FACTORS[first_transport:])


def test_every_channel_of_noise6_is_behind_a_factor_s_switch():
    from qccd.evalset import load
    six, lad = load("qccd-noise@6"), load(L.LADDER_NOISE)
    assert [c.name for c in six.channels] == [c.name for c in lad.channels]
    switches = {p for f in L.FACTORS for p in f.params}
    assert switches == {k for k in lad.params if k.startswith("on_")}
    for c in lad.channels:
        named = set(re.findall(r"\bon_\w+", c.text))
        assert named and named <= switches, c.name


def test_a_noise_factor_off_sets_only_its_own_switches():
    m = L.noise_model([f.key for f in L.FACTORS if f.key != "crosstalk"])
    assert dict(m.switches) == {"on_crosstalk": False, "on_reset_crosstalk": False}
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


def test_the_table_probabilities_are_noise6_s():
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
    assert at8["primitives"]["swap_or_stay"]["us"] == pytest.approx(at4["primitives"]["swap_or_stay"]["us"] / 2)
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
    assert set(d["fams"]["C2LR"]["r"]) == {s.key for s in L.steps() + L.leave_one_out() + L.recompiles()} - {"no_heat"}
    assert d["fams"]["C2LR"]["x"] == {"no_heat": "rules_failed: R7: 3 times"}
    assert [s["k"] for s in d["steps"]] == [s.key for s in L.steps() + L.leave_one_out() + L.recompiles()]
    assert goal3_ladder.data("surface9", ["C2LR"]) is None
    from qccd.site import build
    page = goal3.page(build.PAGE, build.STYLE)
    if page is not None:
        assert 'id="g3-ladbox"' in page and "function ladder(c)" in page and "__LADDER_JS__" not in page
        # every code's gaps, drawn once whatever tab is open, then the ladder step by step: every code side by
        # side (the section's own choice of code, "All codes" first), or one code at full size
        for el in ("g3-lad-sum", "g3-lad-bars", "g3-lad-heat", "g3-lad-stacks", "g3-lad-codes", "g3-lad-plots",
                   "g3-lad-multi", "g3-lad-code", "g3-lad-none"):
            assert f'id="{el}"' in page
        assert "function ladAll()" in page and "function gapHeat(host)" in page
        assert "var LSEL = 'all'" in page and "function ladMulti()" in page and "function ladOne(c)" in page
        assert ">Every code, step by step</h3>" in page and "the code open above" not in page
        for hint in ("goal3:ladcode", "goal3:ladplot", "goal3:ladopen"):
            assert f"'{hint}'" in page and hint in goal3.HINTS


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


def test_the_ladder_campaign_is_one_case_per_distinct_circuit(monkeypatch):
    """ladder_campaign.plan: steps that come to the same circuits in both gate sets are one case; a step that
    IS the base case's circuit is 'base' (the board's own campaign samples it); a step RZZ could not make
    refuses RZZ; a step without its MS circuit is left out (a case needs its reference variant)."""
    import ladder
    import ladder_campaign as LC
    monkeypatch.setattr(ladder, "_stim_of", lambda work, r: Path(r["stim_sha256"] + ".stim"))
    prog = [s for s in L.steps() + L.leave_one_out() + L.recompiles() if s.track == "program"]
    logical = [s for s in L.steps() if s.track != "program"]
    shas = {s.key: (f"m{i}", f"r{i}") for i, s in enumerate(prog)}
    shas["+swap_heat"] = shas["-swap_heat"] = ("A", "B")                     # the whole model: the case itself
    shas["+background_heat"] = shas["-transport"] = ("X", "Y")               # one circuit, two steps
    rows = {}
    for s in prog:
        m, z = shas[s.key]
        if s.key != "-crosstalk":                                            # MS could not make it: no case
            rows[("grid4x4", "ms", s.key)] = {"stim_sha256": m, "status": "ok"}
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
    x = by["surface3/grid4x4@+background_heat"]
    assert x["ladder"]["steps"] == ["+background_heat", "-transport"] and set(x["_files"]) == {"ms", "rzz"}
    assert "surface3/grid4x4@-transport" not in by
    assert index["points"]["grid4x4"]["ms"]["-transport"] == "surface3/grid4x4@+background_heat"
    assert index["points"]["grid4x4"]["ms"]["+swap_heat"] == index["points"]["grid4x4"]["rzz"]["-swap_heat"] == "base"
    assert not any(c["id"].endswith(("@+swap_heat", "@-swap_heat", "@-crosstalk")) for c in cases)
    assert "-crosstalk" not in index["points"]["grid4x4"]["ms"]
    nh = by["surface3/grid4x4@no_heat"]
    assert set(nh["_files"]) == {"ms"} and "R7" in nh["gate_sets_refused"]["rzz"]
    assert "no_heat" not in index["points"]["grid4x4"]["rzz"]
    # every program step but the two that are the case, the shared one and the one MS could not make
    assert len(cases) == len(logical) + len(prog) - 2 - 1 - 1


def test_the_noise_menu_and_the_case_files_the_page_fetches(tmp_path, monkeypatch):
    from qccd.site import goal3_ladder
    # the noise panel: a check box a factor, and every sampled model by the set of factors it has on
    menu = goal3_ladder.menu()
    assert [f["k"] for f in menu["factors"]] == [f.key for f in L.FACTORS]
    assert {f["g"] for f in menu["factors"]} == {g for g, _ in menu["groups"]}
    assert [f["k"] for f in menu["factors"] if f["g"] in ("time", "heat")] == list(L.TRANSPORT)
    assert menu["always"] == ["gates", "spam"] and all(set(menu["always"]) <= set(m["on"]) for m in menu["models"])
    keys = [m["k"] for m in menu["models"]] + [k for k, _ in menu["uniform"] + menu["recompile"]]
    assert keys[0] == "full" and len(keys) == len(set(keys))
    assert set(menu["models"][0]["on"]) == {f.key for f in L.FACTORS}
    # one model a distinct set: the last ladder step is `full`; the full model without all of shuttling
    # is the ladder's step that ends with background heating, and without its last factor the step before
    # the last.  Each is one model, under the ladder's key, named for what it leaves out
    assert set(keys) - {"full"} == ({s.key for s in L.steps() + L.leave_one_out() + L.recompiles()}
                                    - {"+swap_heat", "-transport", "-swap_heat"})
    sets = [frozenset(m["on"]) for m in menu["models"]]
    assert len(sets) == len(set(sets))
    by = {s.key: frozenset(s.on) for s in L.steps() + L.leave_one_out()}
    assert by["-transport"] == by["+background_heat"] and by["-swap_heat"] == by["+split_merge_heat"]
    assert by["+swap_heat"] == sets[0]
    assert all(by[m["k"]] == frozenset(m["on"]) for m in menu["models"][1:])
    lab = {m["k"]: m["lab"] for m in menu["models"]}
    assert lab["+background_heat"] == "Full model with free, cold transport"
    assert lab["+split_merge_heat"] == "Full model without in-chain swap heating"
    assert lab["+crosstalk"] == "The noise ladder up to readout and reset crosstalk"
    # every set of ticked boxes that is a ladder step, the full model, or the full model less one factor is a model
    full = [f.key for f in L.FACTORS]
    for i in range(2, len(full) + 1):
        assert frozenset(full[:i]) in sets
    for k in full[2:]:
        assert frozenset(full) - {k} in sets
    rows = [{"code": "surface3", "point": "grid4x4", "family": "Grid", "gate_set": g, "step": s, "rounds": 3,
             "status": "ok", "T_round_ms_final": 1.8,
             "ler": {"per_round": 1e-4, "per_round_lo": 9e-5, "per_round_hi": 1.1e-4, "errors": 200, "shots": 10 ** 6}}
            for g in ("ms", "rzz") for s in ("program", "+swap_heat")]
    rows.append({**rows[0], "step": "no_heat", "status": "compile_failed", "why": "surface3/grid4x4: rules_failed: R7"})
    (tmp_path / "surface3.jsonl").write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    monkeypatch.setattr(goal3_ladder, "RESULTS", tmp_path)
    monkeypatch.setattr(goal3_ladder, "CAMPAIGN_INDEX", tmp_path / "campaign" / "index.json")
    assert goal3_ladder.campaign_id() is None
    out = tmp_path / "site"
    assert goal3_ladder.write_files(out, ["surface3", "surface9"]) == ["ladder/surface3.json"]
    cf = json.loads((out / "ladder" / "surface3.json").read_text(encoding="utf-8"))
    assert set(cf["cases"]) == {"grid4x4|ms", "grid4x4|rzz"} and cf["rounds"] == 3
    assert set(cf["cases"]["grid4x4|ms"]["r"]) == {"program", "+swap_heat"}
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


def test_every_set_of_factors_has_an_exact_name():
    """The ladder's 25 sets are a few of the 4,096 a program can be charged with: each has one name, one place."""
    every = L.all_sets()
    assert len(every) == 2 ** len(L.FREE) == 4096 and len(set(every)) == len(every)
    assert L.ALWAYS_ON == ("gates", "spam") and L.FREE == tuple(f.key for f in L.FACTORS)[2:]
    assert all(set(L.ALWAYS_ON) <= set(on) for on in every)
    assert every[0] == L.ALWAYS_ON and every[-1] == tuple(f.key for f in L.FACTORS)
    keys = [L.set_key(on) for on in every]
    assert len(set(keys)) == len(keys) and keys[-1] == "set:" + "1" * 14 and keys[0] == "set:11" + "0" * 12
    for i in (0, 1, 77, 2048, 4095):
        assert L.set_index(every[i]) == i and L.set_at(i) == every[i] and L.set_of(keys[i]) == every[i]
    # the order the factors are given in does not matter; the name is in the ladder's order
    assert L.set_key(reversed(every[77])) == keys[77]
    # every step of the ladder on the program, and every leave-one-out, is one of the sets
    for s in L.steps() + L.leave_one_out():
        if s.track == "program":
            assert every[L.set_index(s.on)] == tuple(f.key for f in L.FACTORS if f.key in s.on)
    for bad in ("set:1", "11111111111111", "set:1111111111111x", "set:01111111111111", "set:10111111111111"):
        with pytest.raises(ValueError):
            L.set_of(bad)
    with pytest.raises(KeyError):
        L.set_key(("gates", "spam", "gravity"))
    assert L.set_label(every[-1]) == "The full model: every factor"
    assert L.set_label(every[0]) == "Gates, preparation and readout only"
    assert L.set_label(L.set_of("set:11011111111011")) == "Full model without gate leakage, junction heating"
    assert L.set_label(L.set_of("set:11100010000000")) == "Gates, preparation and readout with gate leakage, background heating"


def test_every_set_of_a_case_is_sampled_by_its_own_run(c2lr_case, monkeypatch):
    """`ladder.py sets`: each set's circuit is written, each distinct circuit is sampled once, and a set's
    numbers are its own circuit's: none is derived from another set's run."""
    import ladder
    row, work = c2lr_case
    every = L.all_sets()
    # the gates alone, two sets that differ by a noise factor, two by a time, and the full model
    pick = [every[0], every[1], every[3], every[1 << 5 | 1 << 6], every[1 << 5 | 1 << 6 | 1 << 7], every[-1]]
    monkeypatch.setattr(L, "all_sets", lambda: pick)
    budget = {"decoder": "pymatching", "max_errors": 3, "max_shots": 20_000, "seed": 7}
    root = work.parents[2]
    line = ladder.sets_case("surface3", row, str(root), (), budget)
    assert line["point"] == "c2lr5x5" and line["gate_set"] == "ms" and line["noise"] == L.LADDER_NOISE
    assert line["free"] == list(L.FREE) and line["factors"] == [f.key for f in L.FACTORS]
    assert len(line["set"]) == len(pick) and line["sampled_now"] == len(line["circuits"]) <= len(pick)
    shas = [c[0] for c in line["circuits"]]
    assert len(set(shas)) == len(shas) and all(re.fullmatch(r"[0-9a-f]{64}", s) for s in shas)
    # the full set is the campaign's circuit; sets that charge different noise are different circuits
    assert line["circuits"][line["set"][-1]][0] == row["stim"]["sha256"] == line["campaign_stim_sha256"]
    assert len({line["set"][i] for i in (0, 1, 2, 5)}) == 4
    for sha, errors, shots in line["circuits"]:
        assert 0 <= errors <= shots <= budget["max_shots"] and shots > 0
    # each set's circuit is the one `set_circuit` writes for it
    for on, at in zip(pick, line["set"]):
        text, _ = ladder.set_circuit("surface3", row, on, str(root))
        assert ladder._sha(text) == line["circuits"][at][0]
    # a job that stopped goes on: nothing is sampled twice, and the line is the same
    again = ladder.sets_case("surface3", row, str(root), (), budget)
    assert again["sampled_now"] == 0 and again["circuits"] == line["circuits"] and again["set"] == line["set"]
    # another budget is another run
    assert ladder.sets_case("surface3", row, str(root), (), {**budget, "max_errors": 2})["sampled_now"] == len(shas)


def test_the_page_shows_a_ticked_set_by_its_own_run(tmp_path, monkeypatch):
    from qccd.site import goal3, goal3_ladder
    monkeypatch.setattr(goal3_ladder, "RESULTS", tmp_path)
    monkeypatch.setattr(goal3_ladder, "CAMPAIGN_INDEX", tmp_path / "campaign" / "index.json")
    assert not goal3_ladder.has_sets("surface3") and goal3_ladder.sets_file("surface3") is None
    n = 2 ** len(L.FREE)
    line = {"code": "surface3", "point": "grid4x4", "family": "Grid", "gate_set": "ms", "rounds": 3, "T_round_ms_final": 1.8,
            "noise": L.LADDER_NOISE, "free": list(L.FREE), "budget": {"max_errors": 400}, "decoder": "pymatching",
            "circuits": [["ab" * 32, 400, 10 ** 6], ["cd" * 32, 401, 5 * 10 ** 5]],
            "set": [i % 2 for i in range(n)]}
    (tmp_path / "sets").mkdir()
    (tmp_path / "sets" / "surface3.jsonl").write_text(json.dumps(line) + "\n" + json.dumps({**line, "gate_set": "rzz"}) + "\n",
                                                      encoding="utf-8")
    assert goal3_ladder.has_sets("surface3") and not goal3_ladder.has_sets("surface5")
    # a code whose sets are still being run (a case of its ladder has no line yet) is not shown in part
    lad = {"code": "surface3", "point": "grid5x5", "family": "Grid", "gate_set": "ms", "step": "program", "status": "ok"}
    (tmp_path / "surface3.jsonl").write_text(json.dumps(lad), encoding="utf-8")
    assert not goal3_ladder.has_sets("surface3") and goal3_ladder.sets_file("surface3") is None
    (tmp_path / "surface3.jsonl").write_text(json.dumps({**lad, "point": "grid4x4"}), encoding="utf-8")
    assert goal3_ladder.has_sets("surface3")
    out = tmp_path / "site"
    assert goal3_ladder.write_files(out, ["surface3", "surface5"])[-1] == "ladder/sets/surface3.json"
    sf = json.loads((out / "ladder" / "sets" / "surface3.json").read_text(encoding="utf-8"))
    assert sf["free"] == list(L.FREE) and sf["rounds"] == 3 and sf["errors"] == 400 and sf["decoder"] == "pymatching"
    assert set(sf["cases"]) == {"grid4x4|ms", "grid4x4|rzz"}
    case = sf["cases"]["grid4x4|ms"]
    assert case["c"] == [["ab" * 6, 400, 10 ** 6], ["cd" * 6, 401, 5 * 10 ** 5]] and len(case["s"]) == n
    # the full model is the last set, as `set_index` places it
    assert case["s"][L.set_index([f.key for f in L.FACTORS])] == 1
    # a line that does not hold every set is refused, not shown in part
    (tmp_path / "sets" / "surface5.jsonl").write_text(json.dumps({**line, "code": "surface5", "set": [0, 1]}), encoding="utf-8")
    with pytest.raises(ValueError):
        goal3_ladder.sets_file("surface5")
    assert goal3_ladder.menu()["free"] == list(L.FREE)
    from qccd.site import build
    page = goal3.page(build.PAGE, build.STYLE)
    if page is not None:
        for js in ("function setPts(c)", "function nSetKey(on)", "function nHas(c)", "'ladder/sets/' + c.code + '.json'",
                   "Noise model of these numbers: ", "needs its own sampled run"):
            assert js in page, js
        # no set is called "not sampled" without saying for which code, and none is derived from another's run
        assert "'none'" not in page.split("function nSync()")[1].split("\n")[0] and "Not sampled. " not in page
