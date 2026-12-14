import json
from zipfile import ZipFile

import pytest

from qccd.distributed.admission import BLOCK_PREFETCH, PREFETCH_SOLVER, certify, verification_session
from qccd.distributed.block_prefetch import witness
from qccd.site.distributed_partial import ASSETS


def test_cross_block_clock_requires_physical_releases_and_a_tight_lower_bound():
    with ZipFile(ASSETS / "toffoli-triangle.zip") as z:
        banks = json.loads(z.read("sequence.json"))["banks"]
    clocks = [banks[k][0]["clock"] for k in (18, 9)]
    packet = witness(clocks)
    with verification_session():
        result = certify(packet, checker=BLOCK_PREFETCH)
        assert result["earlyFactoryStarts"] == 1
        assert result["serialNs"] - result["elapsedNs"] == 315_000
        assert result["starts"] == packet["starts"]
        reference = certify({"clocks": clocks}, checker=PREFETCH_SOLVER)
        assert reference["theorem"] == "QCCD.Distributed.PrefetchSolver.solve_earliest"
        assert reference["starts"] == packet["starts"]
        # A uniform delay is feasible, but fails the claimed earliest-start certificate.
        delayed = [[v + 1 for v in times] for times in packet["starts"]]
        with pytest.raises(ValueError, match="earliest starts"):
            certify(dict(packet, starts=delayed), checker=BLOCK_PREFETCH)
        too_soon = [list(ts) for ts in packet["starts"]]
        factory = next(i for i, n in enumerate(clocks[1]["nodes"]) if n["kind"] == "factory")
        too_soon[1][factory] = 0
        with pytest.raises(ValueError, match="precedence"):
            certify(dict(packet, starts=too_soon), checker=BLOCK_PREFETCH)
        empty = certify(witness([]), checker=BLOCK_PREFETCH)
        assert empty["events"] == empty["earlyFactoryStarts"] == empty["elapsedNs"] == 0
        assert certify({"clocks": []}, checker=PREFETCH_SOLVER)["starts"] == []
