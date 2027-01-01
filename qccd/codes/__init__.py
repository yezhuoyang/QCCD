"""Layer 0 -- the code layer.  PLAN §7.

Supplies the interaction multiset a compiler has to realize.  It stops there: which
ancilla serves which check, and in what order, is a scheduling decision, not a property
of the code.

    bb        bivariate-bicycle codes as the compiler reads them: checks and their data ions
    css       any CSS code: n, k, the logical operators, what a transversal layer does
    surface   rotated surface-code patches, their merges, and their four-layer schedule
    gf2       the GF(2) linear algebra under `css`, step for step as LogicQ does it

Nothing here imports another part of `qccd`.
"""

from __future__ import annotations

from .bb import BBCode, Check, gross_code

__all__ = ["BBCode", "Check", "gross_code"]
