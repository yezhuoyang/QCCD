import json
from zipfile import ZipFile

import pytest

from qccd.distributed.admission import ARBITRATION_DISPATCH, certify, verification_session
from qccd.distributed.arbitration import certificate, replay_bound
from qccd.site.distributed_h_tree import ASSETS


def test_lock_order_can_improve_on_the_installed_order():
    # Serving b first overlaps a with c. Serving a first delays c by two ticks.
    nodes = [dict(key="a", ns=2, parents=[], locks=["port"], kind="gate"),
             dict(key="b", ns=4, parents=[], locks=["port"], kind="gate"),
             dict(key="c", ns=8, parents=["b"], locks=[], kind="gate")]
    assert replay_bound(certificate(nodes, 4), nodes) == 12
    # Moving c's dependency to a makes a-first optimal. Both orders still have
    # to be considered when the total port service is the critical path.
    nodes[2].update(parents=["a"], ns=1)
    assert replay_bound(certificate(nodes, 0), nodes) == 4
    assert replay_bound(certificate(nodes, 4), nodes) == 6


def test_timing_bounds_and_forged_edge_on_real_installation():
    with ZipFile(ASSETS / "bell-source-windows.zip") as archive:
        seq = json.loads(archive.read("sequence.json"))
    trees = [[certificate(row["clock"]["nodes"], 8) for row in bank] for bank in seq["banks"]]
    packet = dict(sequence=seq, source=seq["source"], flags=[False]*3, services=[725_000],
                  arbitration=trees, queries=[])
    with verification_session():
        result = certify(packet, checker=ARBITRATION_DISPATCH)
        cost = result["arbitration"]
        assert 0 < cost["lowerNs"] <= result["elapsedNs"]
        assert cost["gapNs"] == result["elapsedNs"] - cost["lowerNs"]
        # A repeated operation in a chain would charge for the same gate twice.
        trees[0][0] = {"leaf": {"paths": [[0, 0]]}}
        with pytest.raises((RuntimeError, ValueError), match="path uses an edge"):
            certify(packet, checker=ARBITRATION_DISPATCH)
