import json
import random
from itertools import permutations
from zipfile import ZipFile

import pytest

from qccd.distributed import trace_cover
from qccd.distributed.admission import verification_session
from qccd.distributed.circuit import gates_qasm
from qccd.distributed.native_sequence import plan_archived_cover, placement_cover, sample_clock, sequence_draws
from qccd.site.distributed_h_tree import ASSETS


def test_paired_native_blocks_improve_the_matched_physical_replays():
    with ZipFile(ASSETS / "paired-cnot-order.zip") as archive:
        request = json.loads(archive.read("sequence.json"))
        receipt = json.loads(archive.read("receipt.json"))
        assert archive.read("input.qasm").decode() == request["sourceOrder"]["source"]
        assert archive.read("issued.qasm").decode() == request["source"]
    proof = receipt["sourceOrder"]
    baseline = proof["sourceOrderCover"]
    assert proof["costNs"] == 14_802_000 < baseline["cost"] == 21_522_000
    assert proof["order"] == request["order"] and proof["reordered"]
    for seed in range(32):
        bits, histories = sequence_draws(request, seed)
        before = trace_cover.matched_source_order_time(request, baseline["order"], bits, histories)
        after = sample_clock(request, receipt, seed)
        assert before > after["elapsedNs"] and after["peakBellPairs"] == 2


def test_default_link_selects_the_parallel_cover_and_literal_order_is_reproducible(monkeypatch):
    from qccd.distributed import native_sequence

    with ZipFile(ASSETS / "paired-cnot-order.zip") as archive:
        source = archive.read("input.qasm").decode()
        request = json.loads(archive.read("sequence.json"))
        proof = json.loads(archive.read("receipt.json"))["sourceOrder"]
    # Isolate the choice of source word here. The native verifier and actual
    # signed blocks are exercised separately by the real archive tests.
    monkeypatch.setattr(native_sequence, "native_request", lambda src, banks, cap: {"source": src})
    kwargs = dict(controllers=request["controllers"])
    args = (source, request["banks"], request["bellBoundNs"])
    linked, route = native_sequence.link_installed_source(*args, **kwargs)
    assert route is None and linked["sourceOrder"]["source"] == source
    assert linked["source"] == request["source"]
    assert proof["costNs"] < proof["sourceOrderCover"]["cost"]
    literal, route = native_sequence.link_installed_source(*args, **kwargs, commute_independent=False)
    assert route is None and literal == {"source": source}


def test_zero_cost_shuttles_can_enable_a_cheaper_placement(monkeypatch):
    a = dict(name="H", wires=[0])
    b = dict(name="T", wires=[1])
    # A starts at 0 and leaves the ions at 1. A zero-cost return lets B use
    # its cheap entry at 0. The last block can idle at 1 forever.
    terms = (2, [a,b], [[a], [b], [], [b], []], [1, 2, 0, 8, 0],
             [(0,{1}), (0,{2}), (1,{0}), (1,{2}), (1,{1})])
    monkeypatch.setattr(trace_cover, "bank_terms", lambda *args: terms)
    result = trace_cover.propose("", [], None)
    assert result["order"] == [0,2,1]
    assert next(v for s,v in result["states"] if s["previous"] is None) == 3


def test_minimum_matches_enumerating_every_wire_valid_order(monkeypatch):
    a, b = (dict(name="H", wires=[q]) for q in (0, 1))
    c = dict(name="CX", wires=[1, 2])
    source = [a, b, c, a]
    words = [[a], [b], [c], [b,a], [a,c]]
    costs = [4, 5, 6, 7, 8]
    interfaces = [(0,{0})] * len(words)
    monkeypatch.setattr(trace_cover, "bank_terms", lambda *args: (3,source,words,costs,interfaces))
    possible = []
    for order in permutations(range(len(source))):
        if order.index(1) > order.index(2) or order.index(0) > order.index(3):
            continue
        path, _ = placement_cover([source[i] for i in order], words, costs, interfaces)
        possible.append(sum(costs[k] for k in path))
    result = trace_cover.propose("", [], None)
    assert sum(costs[k] for k in result["order"]) == min(possible) == 15


def test_additive_cover_is_compact_for_many_independent_wires(monkeypatch):
    gates = [dict(name="H", wires=[q]) for q in range(48)]
    # Every possible subset of the 48 gates is ready in some legal prefix.
    words = [[g] for g in reversed(gates)]
    costs = list(range(1, 49))
    monkeypatch.setattr(trace_cover, "bank_terms", lambda *args:
                        (48, gates, words, costs, [(0, {0})] * len(words)))
    plan = trace_cover.propose("", [], None, compact=True)
    assert len(plan["gatePrices"]["weights"]) == 48 and "states" not in plan
    assert plan["order"] == list(reversed(range(48)))
    assert sum(row[1] for row in plan["gatePrices"]["weights"]) == sum(costs)


def test_fractional_gate_charges_and_exact_fallback(monkeypatch):
    g = dict(name="H", wires=[0])
    words, costs = [[g, g], [g]], [5, 3]
    monkeypatch.setattr(trace_cover, "bank_terms", lambda *args: (1, [g, g], words, costs,
                        [(0, {0}), (0, {0})]))
    compact = trace_cover.propose("", [], None, compact=True)
    assert compact["gatePrices"] == {"scale": 2, "weights": [[0, 5]]}
    assert compact["order"] == [0]
    # The cheap double is inaccessible after the first block and cannot
    # cover an odd total. The complete graph must then prove the true price.
    monkeypatch.setattr(trace_cover, "bank_terms", lambda *args: (1, [g, g, g], words, costs,
                        [(0, {1}), (1, {1})]))
    full = trace_cover.propose("", [], None, compact=True)
    assert "states" in full and full["order"] == [0, 1]


def test_compact_plans_match_full_placement_search_across_small_libraries(monkeypatch):
    rng = random.Random(91)
    alphabet = [dict(name="H", wires=[q]) for q in range(3)] + [dict(name="CX", wires=[0, 1])]
    compact_count = 0
    for _ in range(120):
        source = rng.choices(alphabet, k=6)
        words = [[g] for g in alphabet] + [rng.choices(alphabet, k=rng.randrange(3)) for _ in range(3)]
        costs = [rng.randrange(8) for _ in words]
        joins = [(0, {0})] * len(alphabet) + [(rng.randrange(2), {rng.randrange(2)}) for _ in range(3)]
        monkeypatch.setattr(trace_cover, "bank_terms", lambda *args: (3, source, words, costs, joins))
        compact = trace_cover.propose("", [], None, compact=True)
        full = trace_cover.propose("", [], None)
        assert sum(costs[k] for k in compact["order"]) == sum(costs[k] for k in full["order"])
        compact_count += "gatePrices" in compact
    assert 0 < compact_count < 120


@verification_session()
def test_lean_rejects_overpriced_gates_and_unattained_bounds():
    with ZipFile(ASSETS / "bell-on-reserved-line.zip") as z:
        request = json.loads(z.read("sequence.json"))
    banks, controllers = request["banks"], request["controllers"]
    cap = request["bellBoundNs"]
    proposal = trace_cover.propose(request["source"], banks, cap, compact=True)
    price = proposal["gatePrices"]["weights"][0][1]
    proof, _ = trace_cover.check(proposal, banks, controllers, cap)
    assert proof["costNs"] == price and proof["theorem"].endswith("GatePriceCover.optimal_channel")
    for forged, message in ((price + 1, "exceed an installed"), (price - 1, "does not attain")):
        bad = dict(proposal, gatePrices={"scale": 1, "weights": [[0, forged]]})
        with pytest.raises(ValueError, match=message):
            trace_cover.check(bad, banks, controllers, cap)
    with pytest.raises(ValueError, match="scale must be positive"):
        trace_cover.check(dict(proposal, gatePrices={"scale": 0, "weights": []}), banks, controllers, cap)


def test_reversing_gates_on_a_shared_wire_is_certifiably_unavailable():
    with ZipFile(ASSETS / "bell-on-reserved-line.zip") as z:
        n = json.loads(z.read("sequence.json"))
    homes = n["banks"][0][0]["circuit"]["machine"]["homes"]
    gates = [dict(name="CX", wires=[0,1]), dict(name="H", wires=[0])]
    proposal = trace_cover.propose(gates_qasm(len(homes), gates), n["banks"], n["bellBoundNs"])
    assert proposal["order"] is None
    with verification_session():
        def check(p):
            return trace_cover.check(p, n["banks"], n["controllers"], n["bellBoundNs"])[0]

        assert check(proposal)["theorem"] == "QCCD.Distributed.TraceCover.unavailable"
        with pytest.raises(ValueError, match="incompatible native block"):
            check(dict(proposal, order=[0], issuedSource=gates_qasm(len(homes), list(reversed(gates)))))
        valid = trace_cover.propose(gates_qasm(len(homes), list(reversed(gates))),
                                    n["banks"], n["bellBoundNs"])
        forged = [[s, None if s["previous"] is None else v] for s,v in valid["states"]]
        with pytest.raises(ValueError, match="invalid source order cost bounds"):
            check(dict(valid, states=forged, order=None))


def test_standalone_search_rejects_a_replaced_controller_archive(tmp_path):
    corrupted = tmp_path / "changed.zip"
    with ZipFile(ASSETS / "bell-on-reserved-line.zip") as src, ZipFile(corrupted, "w") as dst:
        for name in src.namelist():
            dst.writestr(name, b"other controller" if name == "controllers/0.zip" else src.read(name))
    with pytest.raises(ValueError, match="installed archive differs"):
        plan_archived_cover(corrupted, commute_independent=True)
