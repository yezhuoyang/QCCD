import json
from collections import Counter, defaultdict
from zipfile import ZipFile

import pytest

from qccd.distributed.admission import PARALLEL_DISPATCH, certify, verification_session
from qccd.distributed.native_sequence import check_sequence, clock_at_services, selected_rows
from qccd.site.distributed_parallel_dispatch import ASSETS, SLUG


def test_native_batches_match_both_herald_orders_and_sparse_block_boundaries():
    with ZipFile(ASSETS / f"{SLUG}.zip") as archive:
        seq = json.loads(archive.read("sequence.json"))
        receipt = json.loads(archive.read("receipt.json"))
    bits = "001110110001" * 6
    waits = [725_000, 20_000_000, 20_000_000, 725_000] * 6
    expected, signals, ticks = defaultdict(set), [], set()
    origin = 0
    for block, (_, _, arm) in enumerate(selected_rows(seq, receipt, bits)):
        jobs = [i for i, job in enumerate(arm["circuit"]["jobs"]) if job["prep"]]
        durations = dict(zip(jobs, waits[2*block:2*block+2], strict=True))
        clock, finish = clock_at_services(arm["clock"], durations)
        cools = Counter()
        for node, start in zip(clock["nodes"], clock["starts"], strict=True):
            tick = origin + start
            key, kind, mod = node["key"], node["kind"], node.get("module")
            if kind == "cool":
                key = f"cool/{mod}/{cools[mod]}"
                cools[mod] += 1
            expected[tick].add((f"{block}/{key}", kind, mod))
            if block < 2:
                ticks.add(tick)
            if kind in ("factory", "m1", "m2"):
                request = 2*block + jobs.index(node["job"])
                offset = ("factory", "m1", "m2").index(kind)
                bit = bits[3*request + offset] == "1"
                name = "herald" if offset == 0 else kind
                signals.append((tick+node["ns"], f"{name}/{request}", bit, request,
                                node["ns"] if offset == 0 else None))
        origin += finish
        ticks.add(origin)
    ticks.add(origin+1)
    queries = []
    for tick in sorted(ticks):
        observed = [s for s in signals if s[0] <= tick]
        queries.append(dict(tickNs=tick, observed=[(s[1], s[2]) for s in observed],
                            completedServices=[(s[3], s[4]) for s in observed if s[4] is not None]))
    packet = dict(sequence=seq, source=seq["source"], flags=[b == "1" for b in bits],
                  services=waits, queries=queries)
    with verification_session():
        proof = certify(packet, checker=PARALLEL_DISPATCH)
    assert proof["elapsedNs"] == origin
    assert proof["installedArms"] == 64 and proof["signedPaths"] == 8**24
    assert [r["tickNs"] for r in proof["queries"]] == sorted(ticks)
    for row in proof["queries"]:
        commands = [(c["id"], c["kind"], c["module"]) for c in row["commands"]]
        assert len(commands) == len(set(commands))
        assert set(commands) == expected[row["tickNs"]]


def test_controller_proof_binds_the_input_qasm():
    with verification_session(), pytest.raises(ValueError, match="input differs from the linked source"):
        certify(dict(sequence=dict(source="OPENQASM 2.0;\nqreg q[1];\n"), source=""), checker=PARALLEL_DISPATCH)


def test_empty_machine_run_issues_no_commands_and_rejects_unknown_readouts():
    source = "OPENQASM 2.0;\nqreg q[1];\n"
    seq = dict(source=source, controllers=[], banks=[], order=[], boundsNs=[0])
    observation = dict(tickNs=123, completedServices=[], observed=[])
    packet = dict(source=source, sequence=seq, flags=[], services=[], queries=[observation])
    with verification_session():
        proof = certify(packet, checker=PARALLEL_DISPATCH)
        assert (proof["signedPaths"], proof["installedArms"], proof["elapsedNs"]) == (1, 0, 0)
        assert proof["queries"] == [dict(tickNs=123, commands=[])]
        observation["observed"] = [["herald/0", True]]
        with pytest.raises(ValueError, match="unknown global readout"):
            certify(packet, checker=PARALLEL_DISPATCH)


def test_a_future_block_cannot_report_a_herald_before_its_first_instruction():
    with ZipFile(ASSETS / "overlap-triangle.zip") as archive:
        seq = json.loads(archive.read("sequence.json"))
    query = dict(tickNs=0, completedServices=[[1, 0]], observed=[["herald/1", True]])
    packet = dict(sequence=seq, source=seq["source"], flags=[False]*6, services=[0, 0], queries=[query])
    with verification_session(), pytest.raises(ValueError, match="unstarted block"):
        certify(packet, checker=PARALLEL_DISPATCH)


def test_same_source_replays_through_routed_and_direct_installations():
    sources, elapsed = [], []
    with verification_session():
        for name in ("bell-on-reserved-line", "bell-source-windows"):
            with ZipFile(ASSETS / f"{name}.zip") as archive:
                seq = json.loads(archive.read("sequence.json"))
                receipt = json.loads(archive.read("receipt.json"))
            sources.append(seq["source"])
            packet = dict(sequence=seq, source=seq["source"], flags=[False]*3, services=[725_000],
                          queries=[dict(tickNs=0, observed=[], completedServices=[])])
            proof = certify(packet, checker=PARALLEL_DISPATCH)
            assert proof["sourceTheorem"] == receipt["theorem"]
            assert proof["signedPaths"] == 8
            assert proof["queries"][0]["commands"]
            elapsed.append(proof["elapsedNs"])
    assert sources[0] == sources[1]
    assert elapsed[0] - elapsed[1] == 200_000


def test_register_only_run_is_independent_of_reference_simulator(monkeypatch):
    def unexpected_statevector(*_):
        pytest.fail("register-only dispatch allocated a reference statevector")

    monkeypatch.setattr("qccd.distributed.boundary_replay.simulate_network_sequence", unexpected_statevector)
    with verification_session():
        result = check_sequence(ASSETS / "bell-on-reserved-line.zip", online_blocks=True,
                                queries=[dict(tickNs=0, completedServices=[], observed=[])])
    assert result["replay"]["statevector"] == "not requested"
    assert result["heatReplay"]
    assert result["blockDispatch"]["queries"][0]["commands"]
