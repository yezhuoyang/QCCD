"""How many logical errors a logical error rate must rest on before it is compared with another.

The width of a rate's interval is set by the logical errors counted, not by the shots: with F
errors in N shots Wilson's 95% interval is about 1.96 / sqrt(F) of the rate either way.

    errors    95% interval, as a fraction of the rate
        30    about a third
       100    a fifth
       200    a seventh
       400    a tenth        <- COMPARE_ERRORS
      1000    a sixteenth

Two designs whose rates differ by a quarter are told apart only when each interval is about a
tenth of its rate.  So a rate is COMPARABLE once it rests on `COMPARE_ERRORS` logical errors, and
until then it is PRELIMINARY: drawn, with its interval, but not ranked and not named a family's
best.  One number, used by everything that samples or shows a rate:

    goals/goal3/campaign.py     a campaign's target (`errors`) and the size of one shard
    qccd/site/goal3.py          which points Goal 3 ranks, and which it marks preliminary
    qccd/qec/reproduce_run.py   a kit's `run.py`: its own copy (the script stands alone), kept
                                equal by tests/test_precision.py
"""

from __future__ import annotations

import math

__all__ = ["COMPARE_ERRORS", "SHARD_ERRORS", "HEADROOM", "half_width", "errors_for", "shots_for", "words"]

#: the logical errors a comparable rate rests on: a 95% interval within a tenth of the rate
COMPARE_ERRORS = 400
#: the logical errors one shard is sized to count at a case's expected rate: two people's shards
#: reach COMPARE_ERRORS, and each alone is within a seventh of the rate, enough to test one against the other
SHARD_ERRORS = COMPARE_ERRORS // 2
#: a case's shot ceiling, as a multiple of the shots COMPARE_ERRORS is expected to take: room for a
#: rate a few times lower than the estimate the sizes were made from
HEADROOM = 5

Z95 = 1.959963984540054


def half_width(errors: int) -> float | None:
    """Half the width of the 95% interval as a fraction of the rate, for a rate far below 1
    (1.96 / sqrt(errors)); None with no error, where there is only an upper bound."""
    return Z95 / math.sqrt(errors) if errors > 0 else None


def errors_for(fraction: float) -> int:
    """The logical errors that bring the 95% interval within `fraction` of the rate."""
    if not 0 < fraction < 1:
        raise ValueError("fraction is between 0 and 1")
    return math.ceil((Z95 / fraction) ** 2)


def shots_for(errors: int, rate_per_shot: float, batch: int = 1) -> int:
    """The shots expected to count `errors` logical errors at `rate_per_shot`, a whole number of
    `batch`es (at least one)."""
    if not rate_per_shot > 0:
        raise ValueError("the rate per shot must be positive")
    n = math.ceil(errors / min(1.0, rate_per_shot))
    return max(batch, math.ceil(n / batch) * batch)


def words(errors: int = COMPARE_ERRORS) -> str:
    """The standard in a sentence, for a page or a README."""
    pct = round(100 * half_width(errors))
    return (f"A rate is compared with another only once it rests on at least {errors} logical errors, where "
            f"its 95% interval is within {pct}% of the rate")
