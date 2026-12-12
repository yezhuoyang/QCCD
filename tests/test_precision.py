"""The precision standard (qccd/qec/precision.py): one number of logical errors, everywhere.

A logical error rate is compared with another only once it rests on COMPARE_ERRORS logical errors.
The campaign's target, the Goal 3 page and a kit's `run.py` (which stands alone, so it has its own
copy) all use that number.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from qccd.qec import precision  # noqa: E402


def test_the_standard_is_an_interval_within_a_tenth_of_the_rate():
    assert precision.COMPARE_ERRORS == 400 and precision.SHARD_ERRORS == 200
    assert precision.half_width(precision.COMPARE_ERRORS) == pytest.approx(0.098, abs=5e-4)
    assert precision.half_width(0) is None
    assert precision.errors_for(0.1) == 385 <= precision.COMPARE_ERRORS
    assert "400 logical errors" in precision.words() and "10%" in precision.words()


def test_shots_for_is_whole_batches():
    assert precision.shots_for(200, 2e-4) == 1_000_000
    assert precision.shots_for(200, 3e-4, batch=10_000) == 670_000
    assert precision.shots_for(200, 0.5, batch=10_000) == 10_000
    with pytest.raises(ValueError):
        precision.shots_for(200, 0)


def test_run_py_has_the_same_standard_and_the_same_interval():
    """A kit's run.py stands alone: its COMPARE_ERRORS and its Wilson interval are this module's."""
    pytest.importorskip("stim")
    from qccd.qec import reproduce_run as run
    assert run.COMPARE_ERRORS == precision.COMPARE_ERRORS
    for errors, shots in ((400, 1_000_000), (200, 400_000), (37, 90_000)):
        assert run.precision(errors, shots) == pytest.approx(precision.half_width(errors), rel=0.03)
        lo, hi = run.wilson(errors, shots)
        assert (hi - lo) / 2 / (errors / shots) == pytest.approx(run.precision(errors, shots), rel=1e-9)
    assert run.precision(0, 1000) is None and math.isfinite(run.precision(1, 1000))


def test_the_goal_3_page_ranks_by_the_same_standard():
    from qccd.site import goal3
    assert goal3.COMPARE_ERRORS == precision.COMPARE_ERRORS
