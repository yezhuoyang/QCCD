"""THE PARITY GUARANTEE for `qccd/viz/engine.js`.

`qccd/viz/layout.py` + `qccd/arch/generators.py` + `qccd/cost/hardware.py` + the `Machine`
setters on one side, and `qccd/viz/engine.js` on the other, are two implementations of one
truth.  Layout was deliberately moved OUT of JS into Python so it could be tested; putting
a mirror back is only defensible with a mechanical guarantee that fails loudly when the two
drift, because this codebase has already been bitten hard by exactly that shape of bug --
a JS operand renderer and a Python one that disagreed, and a filter that searched text the
user could not see, giving 3,830 of 3,830 rows wrong.

THE GUARANTEE IS A DIFFERENTIAL RUN, NOT A GOLDEN FILE.  Every reference number below is
recomputed by live Python at test time and handed to node in the same process; nothing is
stored between runs, so there is nothing to refresh and no way for the corpus to go stale.

TOLERANCE IS ZERO.  Not 1e-9 -- zero, on both the quantized scalars the page ships and,
under `raw`, the unquantized intermediates.  The justification is structural rather than
empirical luck: after the portable-arithmetic patch (`layout.py`'s `_hyp` / `_fsum` / `_q`)
`compute_layout` uses only `+ - * /`, `sqrt`, `min`, `max`, `floor`, `ceil`, comparisons
and a total-order sort.  Every one of those is correctly rounded and identically specified
by IEEE-754 binary64 in CPython and V8, and neither runtime contracts to FMA nor uses x87
extended precision on x86-64, so the set of reachable answers is a single bit pattern.  Any
epsilon would hide a defect rather than absorb noise, and NEEDING one is itself the alarm
that a non-portable idiom crept back in.

WHY BOTH MODES.  Quantization is a very effective mask: rounding to 3-4 decimals hides the
overwhelming majority of real divergences, so a round-only harness would shrug at drift
that is one edit away from becoming visible.  `--raw` diffs the unrounded intermediates.

WHY ORDERED STRUCTURES.  Generator parity is exact equality over the ORDERED node/segment/
loop lists, field by field, not counts and not sets.  Order is load-bearing: `_bows`'s
centroid is an order-dependent float sum whose winner is "the first strict minimum in
declaration order", and `Device.to_json` emits dict-insertion order into a byte-compared
file.  A set comparison would pass a device that then lays out differently.

WHY A MUTATION GUARD.  A parity test with no mutation guard is a golden vector wearing a
disguise -- it can rot into a no-op and nobody notices.  `test_the_parity_harness_catches_*`
publishes deliberately broken engines and asserts the harness reports a mismatch for each,
following the discipline `test_the_harness_actually_catches_an_oversized_ion` and
`test_the_panel_harness_catches_a_listing_that_stops_following` already set here.

Fuzz size and seed come from `QCCD_FUZZ` / `QCCD_SEED`.  The seed defaults to 0 so a local
run reproduces exactly; CI can rotate it, because a golden vector goes stale silently but a
seeded fuzz whose seed moves does not.
"""

from __future__ import annotations

import ast
import copy
import functools
import json
import math
import os
import random
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from qccd.arch import GENERATORS, TABLES, load
from qccd.arch.device import ExpansionError
from qccd.arch.edit import BUILD as BUILD_METHODS
from qccd.arch.edit import SEED as SEED_METHODS
from qccd.arch.edit import (EditError, apply_program, arch_fingerprint, canonical,
                            statement_vocabulary)
from qccd.arch.generators import expand_generator
from qccd.arch.listing import (architecture_diff, architecture_listing,
                              class_participants, template_records)
from qccd.api import DEFAULT_TEMPLATE, PROGRAM_METHODS
from qccd.arch.schema import SCHEMA_VERSION, export_schema, validate_document
from qccd.cost.hardware import hardware_report
from qccd.cost.models import corrected_model, deck_model
from qccd.verify import replay, verify
from qccd.viz.layout import G_FULL, compute_layout, pad_tiling, site_length
from qccd.viz.render import BROWSER_C2LR_SET, BROWSER_SET, build_view_model

ROOT = Path(__file__).resolve().parent.parent
ARCH_DIR = ROOT / "arch"
ENGINE = ROOT / "qccd" / "viz" / "engine.js"
EDIT_JS = ROOT / "qccd" / "viz" / "js" / "edit.js"
OUT_DIR = ROOT / "out"
RUNNER = Path(__file__).resolve().parent / "parity.mjs"

SEED = int(os.environ.get("QCCD_SEED", "0"))
N_FUZZ = int(os.environ.get("QCCD_FUZZ", "220"))
N_DRAG = int(os.environ.get("QCCD_DRAG", "60"))

node = shutil.which("node")
requires_node = pytest.mark.skipif(node is None, reason="node is not on PATH")

ARCH_FILES = sorted(ARCH_DIR.glob("*.arch.json"))

#: `build(arch, "deck")` imports the shipped schedule from a standalone visualizer HTML that
#: is THIRD-PARTY SOURCE MATERIAL and deliberately not tracked (see test_golden_24ancilla.py).
#: Without it the deck cases leave the pricing and rule buckets -- every other case still
#: runs -- and `test_the_deck_cases_are_in_the_corpus` skips by name, so the gap shows in
#: the summary instead of one missing file failing all forty buckets.
DECK_HTML = ROOT / "visualizer_24_ancillas_24_junctions_standalone.html"
HAVE_DECK = DECK_HTML.exists()
NO_DECK = f"{DECK_HTML.name} is not present; it is third-party material and untracked"


# --------------------------------------------------------------------------- helpers

#: The Python half of a bucket is made ONCE in a process.  Nothing in it depends on the engine
#: under test: a guard changes only the `engine` path.  Made again for every planted mistake it
#: was nearly all of this file's running time (50 minutes a mistake on a busy machine).
once = functools.lru_cache(maxsize=None)


def _wire(dev) -> dict:
    """The engine's device shape, straight off a Python `Device`."""
    from qccd.arch.edit import device_to_wire
    return device_to_wire(dev)


def _draw_shape(dev):
    """Exactly what `render.py` hands `compute_layout`: no adapter, nothing to get wrong."""
    nodes = [{"id": nid, "x": float(n.pos[0]), "y": float(n.pos[1])}
             for nid, n in dev.nodes.items()]
    segments = [{"id": sid, "a": s.ends[0], "b": s.ends[1]}
                for sid, s in dev.segments.items()]
    return nodes, segments


def _fuzz_params(rng) -> list[tuple[str, dict]]:
    """Seeded random parameter sets over ALL SEVEN generators, legal and illegal.

    Illegal ones matter as much as legal ones: a browser that silently accepts what the
    toolchain refuses would price an architecture that cannot be built.

    EVERY OPTIONAL PARAMETER IS DRAWN, not just the positional ones.  A fuzzer that builds
    ring from (width, height, verticals) and grid from (a, b) cannot see `dock_offset`,
    `spacing` or `periodic` at all, and that is not hypothetical: all three went unmirrored
    in `engine.js`, together with the whole of `cylinder`, and this corpus stayed green
    while the browser threw `got an unexpected keyword argument` on two architecture
    documents the SITE SHIPS (`grid2x3`, `ring6d`).  The same argument as the build
    bucket's mutation guard, one step further out: a corpus that never PASSES an optional
    argument cannot test it, just as one that never omits it cannot test its default.
    """
    out: list[tuple[str, dict]] = []
    for _ in range(N_FUZZ):
        which = rng.choice(["ring", "grid", "chain", "ladder", "racetrack", "dual_loop",
                            "cylinder"])
        if which == "ring":
            w = rng.randint(2, 60)
            h = rng.randint(2, 12)
            # `corners` in BOTH values and sometimes omitted, so the default stays covered:
            # a junction-cornered ring has four slots fewer, and the dock spacing below is
            # drawn against the slots it really has (or it would almost always refuse)
            corners = rng.choice([None, None, "site", "junction", "junction"])
            cap = 2 * w + 2 * h - (8 if corners == "junction" else 4)
            divisors = [d for d in range(1, cap + 1) if cap % d == 0]
            v = rng.choice(divisors + [0, 0, rng.randint(0, 40)])
            kw: dict = {"width": w, "height": h, "verticals": v}
            if corners is not None:
                kw["corners"] = corners
            # `dock_offset` is validated against ONE DOCK SPACING, so the legal range
            # depends on the draw above -- and the illegal draws are the point as much as
            # the legal ones.  Sometimes omit it, to keep its default covered too.
            spacing = cap // v if v else 0
            off = rng.choice([None, 0, 0, rng.randint(0, max(1, spacing)), -1,
                              spacing, spacing + 1])
            if off is not None:
                kw["dock_offset"] = off
            out.append(("ring", kw))
        elif which == "grid":
            kw = {"a": rng.randint(1, 12), "b": rng.randint(1, 12)}
            sp = rng.choice([None, 1, 1, 2, 3, rng.randint(1, 6), 0, -2])
            if sp is not None:
                kw["spacing"] = sp
            per = rng.choice([None, False, True, True])
            if per is not None:
                kw["periodic"] = per
            out.append(("grid", kw))
        elif which == "cylinder":
            kw = {"a": rng.randint(2, 14), "b": rng.randint(1, 7)}
            for key, choices in (("wrap_spokes", [None, False, True, True]),
                                 ("declare_loops", [None, False, True, True]),
                                 ("r0", [None, 2.0, 1.0, 3.25, 0.5]),
                                 ("pitch", [None, 1.0, 0.75, 2.5])):
                drawn = rng.choice(choices)
                if drawn is not None:
                    kw[key] = drawn
            out.append(("cylinder", kw))
        elif which == "chain":
            out.append(("chain", {"n": rng.randint(0, 300)}))
        elif which == "ladder":
            rungs = rng.choice([None, rng.randint(1, 6),
                                sorted({rng.randint(0, 20) for _ in range(4)})])
            out.append(("ladder", {"width": rng.randint(2, 80), "rungs": rungs,
                                   "highways": rng.choice([0, 1, 2, 3])}))
        elif which == "racetrack":
            out.append(("racetrack", {"straight": rng.randint(2, 90)}))
        else:
            kw = {"width": rng.randint(2, 60),
                  "couplings": rng.choice([None, 0, rng.randint(1, 8)])}
            corners = rng.choice([None, "site", "junction", "junction"])
            if corners is not None:
                kw["corners"] = corners
                # a coupling may not land on a junction corner: an interior list, legal
                # as often as not, alongside the int spellings that always hit x = 0
                if corners == "junction" and rng.random() < 0.5:
                    kw["couplings"] = sorted({rng.randint(1, max(1, kw["width"] - 2))
                                              for _ in range(3)})
            out.append(("dual_loop", kw))
    # Adversarial: `isinstance(True, int)` is True in Python but `typeof true` is
    # 'boolean' in JS, so these two take DIFFERENT branches unless the port says so.
    out.append(("ladder", {"width": 8, "rungs": True, "highways": 1}))
    out.append(("dual_loop", {"width": 8, "couplings": True}))
    out.append(("ladder", {"width": 8, "rungs": False, "highways": 0}))
    # every precondition failure, by name
    out += [("ring", {"width": 1}), ("ring", {"width": 5, "height": 1}),
            ("ring", {"width": 6, "verticals": -1}), ("ring", {"width": 80, "verticals": 24}),
            ("grid", {"a": 1, "b": 4}), ("chain", {"n": 0}),
            ("ladder", {"width": 1}), ("ladder", {"width": 6, "highways": 3}),
            ("ladder", {"width": 6, "rungs": 0}), ("ladder", {"width": 4, "rungs": [9]}),
            ("dual_loop", {"width": 1}), ("nope", {"width": 4}),
            ("ring", {"width": 6, "nosuch": 1}),
            # the three parameters and the generator that went unmirrored, by hand as well
            # as by fuzz: the refusal wording quotes the COMPUTED spacing, so a mirror that
            # validated against `verticals` instead would pass every legal case
            ("ring", {"width": 5, "height": 3, "verticals": 4, "dock_offset": 3}),
            ("ring", {"width": 5, "height": 3, "verticals": 4, "dock_offset": -1}),
            ("ring", {"width": 6, "height": 4, "verticals": 0, "dock_offset": 7}),
            ("grid", {"a": 3, "b": 4, "spacing": 0}),
            ("grid", {"a": 9, "b": 9, "spacing": 2}),
            ("grid", {"a": 2, "b": 2, "spacing": 5, "periodic": True}),
            ("cylinder", {"a": 2, "b": 3}), ("cylinder", {"a": 3, "b": 1}),
            ("cylinder", {"a": 4, "b": 2, "wrap_spokes": True, "declare_loops": True}),
            ("cylinder", {"a": 3, "b": 2, "nosuch": 1}), ("cylinder", {"a": 3}),
            # THE TWO THE SITE SHIPS, verbatim from qccd/site/compiled/*.arch.json
            ("grid", {"a": 2, "b": 3, "site_zone": "trap", "segment_capacity": 1,
                      "spacing": 1, "periodic": False}),
            ("ring", {"width": 3, "height": 2, "verticals": 2, "site_zone": "data",
                      "ancilla_zone": "trap", "segment_capacity": 1, "loop_id": "L0",
                      "dock_offset": 0}),
            # JUNCTION CORNERS (reader report T30), by hand: the three devices the change
            # is proved on, the adjacent-bend racetrack (height 2: J1 -> J2 with no trap
            # between), docks on a junction-cornered loop, and every refusal by name
            ("ring", {"width": 6, "height": 3, "verticals": 2, "corners": "junction"}),
            ("ring", {"width": 4, "height": 3, "corners": "junction"}),
            ("ring", {"width": 4, "height": 2, "corners": "junction"}),
            ("ring", {"width": 5, "height": 4, "verticals": 5, "dock_offset": 1,
                      "corners": "junction"}),
            ("ring", {"width": 4, "height": 3, "corners": "site"}),
            ("ring", {"width": 2, "height": 3, "corners": "junction"}),
            ("ring", {"width": 1, "corners": "junction"}),
            ("ring", {"width": 4, "corners": "round"}),
            ("ring", {"width": 6, "height": 3, "verticals": 4, "corners": "junction"}),
            ("dual_loop", {"width": 6, "corners": "junction"}),
            ("dual_loop", {"width": 6, "couplings": [2, 3], "corners": "junction"}),
            ("dual_loop", {"width": 6, "couplings": [0, 3], "corners": "junction"}),
            ("dual_loop", {"width": 6, "couplings": 2, "corners": "junction"}),
            ("dual_loop", {"width": 2, "corners": "junction"}),
            ("dual_loop", {"width": 6, "corners": "site"}),
            ("dual_loop", {"width": 6, "corners": "nope"})]
    return out


def _assert_generator_corpus_is_not_vacuous(params: list[tuple[str, dict]]) -> None:
    """Every generator and every optional parameter must actually appear.

    Without this the fuzz above is one careless edit from silently dropping a whole
    parameter again, and nothing would go red.
    """
    names = {n for n, _ in params}
    assert names >= set(GENERATORS), (
        f"the corpus never builds {sorted(set(GENERATORS) - names)}")
    seen: set[str] = set()
    for _, kw in params:
        seen |= set(kw)
    for key in ("dock_offset", "spacing", "periodic", "wrap_spokes", "declare_loops",
                "r0", "pitch", "rungs", "highways", "couplings", "corners"):
        assert key in seen, f"no case in the corpus passes {key!r}; it is untested"
    # `corners` is a two-valued switch: a corpus that only ever passed one value would
    # leave the other branch of both generators untested, for each generator separately
    for gen in ("ring", "dual_loop"):
        drawn = {kw.get("corners") for n, kw in params if n == gen}
        assert {"site", "junction", None} <= drawn, (
            f"{gen}: the corpus draws corners from {sorted(map(str, drawn))}; both values "
            f"and the omitted default must appear")


def _adversarial_layouts(rng) -> list[dict]:
    """Devices designed to reach the branches a mirror silently diverges in.

    Dyadic lattices `i * 2**-e` force exact decimal ties, which is where Python's
    half-to-even `round()` and JS's half-away-from-zero `toFixed` part company.
    """
    out = []
    for e in range(4, 14):
        step = 2.0 ** -e
        nodes = [{"id": f"N{i}", "x": i * step, "y": (i % 3) * step} for i in range(24)]
        segs = [{"id": f"E{i}", "a": f"N{i}", "b": f"N{i+1}"} for i in range(23)]
        out.append({"name": f"adv:dyadic:2^-{e}", "nodes": nodes, "segments": segs})
    # single node; two coincident nodes; a diagonal (the isotropic fallback); exactly at
    # ISO_ASPECT; a degenerate y axis (the chain(n) bug); the PITCH_CAP binding
    out.append({"name": "adv:one", "nodes": [{"id": "A", "x": 0.0, "y": 0.0}], "segments": []})
    out.append({"name": "adv:coincident",
                "nodes": [{"id": "A", "x": 0.0, "y": 0.0}, {"id": "B", "x": 0.0, "y": 0.0},
                          {"id": "C", "x": 3.0, "y": 0.0}],
                "segments": [{"id": "E", "a": "A", "b": "C"}]})
    out.append({"name": "adv:diagonal",
                "nodes": [{"id": "A", "x": 0.0, "y": 0.0}, {"id": "B", "x": 4.0, "y": 1.0}],
                "segments": [{"id": "E", "a": "A", "b": "B"}]})
    out.append({"name": "adv:iso_aspect_exact",
                "nodes": [{"id": "A", "x": 0.0, "y": 0.0}, {"id": "B", "x": 2.0, "y": 0.0},
                          {"id": "C", "x": 0.0, "y": 1.0}, {"id": "D", "x": 2.0, "y": 1.0}],
                "segments": [{"id": "E0", "a": "A", "b": "B"}, {"id": "E1", "a": "C", "b": "D"}]})
    out.append({"name": "adv:flat_y",
                "nodes": [{"id": f"C{i}", "x": float(i), "y": 0.0} for i in range(9)],
                "segments": [{"id": f"E{i}", "a": f"C{i}", "b": f"C{i+1}"} for i in range(8)]})
    # a bow: a node sitting exactly ON a segment it does not touch, which is the
    # collinear branch whose tie-break a naive `sum()` port flipped the sign of
    out.append({"name": "adv:collinear_bow",
                "nodes": [{"id": "A", "x": 0.0, "y": 0.0}, {"id": "B", "x": 4.0, "y": 0.0},
                          {"id": "M", "x": 2.0, "y": 0.0}, {"id": "Z", "x": 2.0, "y": 4.0}],
                "segments": [{"id": "AB", "a": "A", "b": "B"}, {"id": "MZ", "a": "M", "b": "Z"}]})
    # over the 6,000-point `_sample` cap, where `g` becomes an approximation whose
    # reproducibility depends entirely on node order matching.  Keep this permanently.
    big = [{"id": f"B{i}", "x": (i % 97) + rng.random() * 0.4,
            "y": (i // 97) + rng.random() * 0.4} for i in range(6001)]
    out.append({"name": "adv:sample_cap:6001", "nodes": big, "segments": []})
    return out


def _true_scale_layouts(rng) -> list[dict]:
    """The same lattices again, with `compute_layout`'s TRUE SCALE option on.

    True scale forces `sx:sy` to the technology's `nm_per_unit_x : nm_per_unit_y`, so one
    screen pixel is the same number of nanometres on both axes and an angle read off the
    drawing is the angle the metal makes.  It is a second branch inside `_fit` -- the one
    that returns before the `iso` / `K_ANISO` clamps -- and a mirror that diverged there
    would draw a device to scale in Python and stretched in the browser, which is exactly
    the class of defect this file exists to make impossible.

    The ratios are not decoration.  `surface_default` is isotropic (464:464) and therefore
    cannot tell a correct mirror from one that quietly took the isotropic path;
    `eth_junction_2201.12579` is 225:355; and two extreme pairs push the ratio far past
    `K_ANISO` in both directions, where `min(sx/nx, sy/ny)` has to pick the other axis.
    """
    out: list[dict] = []
    ratios = [(464000.0, 464000.0), (225000.0, 355000.0), (1.0, 7.0), (1000000.0, 3.0)]
    archs = [load(f) for f in ARCH_FILES]
    for i, arch in enumerate(archs):
        nodes, segments = _draw_shape(arch.device)
        for nx, ny in ratios:
            out.append({"name": f"ts:{arch.name}:{nx:g}x{ny:g}",
                        "nodes": nodes, "segments": segments,
                        "opts": {"true_scale": True, "unit_nm": [nx, ny]}})
    # and arbitrary doubles at arbitrary ratios: a drag under true scale
    for k in range(24):
        n = rng.randint(1, 30)
        nodes = [{"id": f"n{j}", "x": rng.uniform(-50.0, 50.0),
                  "y": rng.uniform(-50.0, 50.0)} for j in range(n)]
        segs = [{"id": f"e{j}", "a": f"n{j}", "b": f"n{j+1}"} for j in range(n - 1)]
        nx = float(rng.randint(1, 10 ** 6))
        ny = float(rng.randint(1, 10 ** 6))
        out.append({"name": f"ts:rnd{k}:{nx:g}x{ny:g}", "nodes": nodes, "segments": segs,
                    "opts": {"true_scale": True, "unit_nm": [nx, ny]}})
    # THE REFUSALS, which must mirror too: an option with nothing usable in it has to
    # leave the fit alone on BOTH sides rather than one side falling back and the other
    # dividing by zero.
    base = {"nodes": [{"id": "A", "x": 0.0, "y": 0.0}, {"id": "B", "x": 6.0, "y": 1.0}],
            "segments": [{"id": "E", "a": "A", "b": "B"}]}
    for label, opts in [("off", {"true_scale": False, "unit_nm": [464000.0, 464000.0]}),
                        ("no_unit", {"true_scale": True}),
                        ("zero_x", {"true_scale": True, "unit_nm": [0.0, 464000.0]}),
                        ("neg_y", {"true_scale": True, "unit_nm": [464000.0, -1.0]})]:
        out.append({"name": f"ts:refuse:{label}", "nodes": base["nodes"],
                    "segments": base["segments"], "opts": opts})
    return out


def _dense_layouts(rng) -> list[dict]:
    """Machines of thousands of sites: fitted into the page their sites are a few units apart,
    and `full_size` makes the drawing larger (`engine.js::_fullSize`).  A ring, a lattice, and
    pairs just above and just below the threshold, with and without true scale."""
    out: list[dict] = []
    def add(name, n, at, **opts):
        nodes = [{"id": f"D{i}", "x": at(i)[0], "y": at(i)[1], "kind": "trap", "cap": 2} for i in range(n)]
        segments = [{"id": f"E{i}", "a": f"D{i}", "b": f"D{i + 1}"} for i in range(n - 1)]
        rec = {"name": f"dense:{name}", "nodes": nodes, "segments": segments}
        if opts:
            rec["opts"] = opts
        out.append(rec)
    add("ring", 900, lambda i: (90 * math.cos(i * math.tau / 900), 60 * math.sin(i * math.tau / 900)))
    add("lattice", 1600, lambda i: (i % 80, i // 80))
    add("row", 700, lambda i: (i * 1.37, 0.0))
    add("ring+ts", 600, lambda i: (90 * math.cos(i * math.tau / 600), 60 * math.sin(i * math.tau / 600)),
        true_scale=True, unit_nm=[225000.0, 355000.0])
    for _ in range(4):
        n = rng.randrange(150, 400)
        add(f"row{n}", n, lambda i: (float(i), (i % 2) * 0.5))
    return out


def _hold_layouts(rng) -> list[dict]:
    """The same lattices again, with the view HELD: `compute_layout`'s `hold` option on.

    `hold` is `(sx, sy, ox, oy)` the caller insists on, and it is what an EDIT passes so
    that placing something does not re-fit the drawing and move the next click somewhere
    else.  It is a second bypass of `_fit` -- and of the centring that follows it -- so a
    mirror that diverged here would keep the browser's picture still while Python's moved,
    or the other way round, and every position the page reports would be about a drawing
    the other side never drew.

    Every case holds a scale the device was ACTUALLY laid out at (the fit of a subset of
    its own nodes), because that is what the editor holds: a scale from the previous
    rebuild, already quantized, applied to a device that has since grown.  The refusals
    are here for the same reason the true-scale ones are: a hold with nothing usable in it
    has to leave the fit alone on both sides.
    """
    out: list[dict] = []
    archs = [load(f) for f in ARCH_FILES]
    for arch in archs:
        nodes, segments = _draw_shape(arch.device)
        if len(nodes) < 3:
            continue
        # the scale the device had when it was half drawn, held while the rest arrives
        half = compute_layout(nodes[: max(2, len(nodes) // 2)], [])
        out.append({"name": f"hold:{arch.name}",
                    "nodes": nodes, "segments": segments,
                    "opts": {"hold": [half["sx"], half["sy"], half["ox"], half["oy"]]}})
        # held AND true-scale: the two bypasses of `_fit` in one call, hold winning
        out.append({"name": f"hold+ts:{arch.name}",
                    "nodes": nodes, "segments": segments,
                    "opts": {"hold": [half["sx"], half["sy"], half["ox"], half["oy"]],
                             "true_scale": True, "unit_nm": [225000.0, 355000.0]}})
    # arbitrary doubles: a drag under a held view
    for k in range(24):
        n = rng.randint(1, 30)
        nodes = [{"id": f"n{j}", "x": rng.uniform(-50.0, 50.0),
                  "y": rng.uniform(-50.0, 50.0)} for j in range(n)]
        segs = [{"id": f"e{j}", "a": f"n{j}", "b": f"n{j+1}"} for j in range(n - 1)]
        hold = [rng.uniform(0.01, 200.0), rng.uniform(0.01, 200.0),
                rng.uniform(-400.0, 400.0), rng.uniform(-400.0, 400.0)]
        out.append({"name": f"hold:rnd{k}", "nodes": nodes, "segments": segs,
                    "opts": {"hold": hold}})
    base = {"nodes": [{"id": "A", "x": 0.0, "y": 0.0}, {"id": "B", "x": 6.0, "y": 1.0}],
            "segments": [{"id": "E", "a": "A", "b": "B"}]}
    for label, hold in [("zero_sx", [0.0, 12.0, 3.0, 4.0]),
                        ("neg_sy", [12.0, -1.0, 3.0, 4.0]),
                        ("short", [12.0, 12.0, 3.0]),
                        ("empty", [])]:
        out.append({"name": f"hold:refuse:{label}", "nodes": base["nodes"],
                    "segments": base["segments"], "opts": {"hold": hold}})
    return out


def _drag_layouts(rng) -> list[dict]:
    """A shipped device with some nodes displaced by arbitrary doubles.

    This is what a DRAG actually produces -- not lattice points.  It is also the bucket
    that exercises `_bows`, which returns {} for seven of the nine shipped devices and is
    therefore barely covered by the shipped corpus alone.  Do not trim it.
    """
    out = []
    archs = [load(f) for f in ARCH_FILES]
    for k in range(N_DRAG):
        arch = archs[k % len(archs)]
        nodes, segments = _draw_shape(arch.device)
        nodes = [dict(n) for n in nodes]
        howmany = rng.randint(1, max(1, len(nodes) // 4))
        for _ in range(howmany):
            n = nodes[rng.randrange(len(nodes))]
            n["x"] = n["x"] + rng.uniform(-1.5, 1.5)
            n["y"] = n["y"] + rng.uniform(-1.5, 1.5)
        out.append({"name": f"drag:{arch.name}:{k}", "nodes": nodes, "segments": segments})
    return out


def _repr_cases(rng) -> list[dict]:
    """Random BIT PATTERNS, not pretty numbers.

    `String(v)` disagrees with `repr(v)` on about a tenth of all doubles, always in the
    framing rather than the digits.  Testing on round numbers would find none of it.
    """
    vals = [0.0, -0.0, 1.0, -1.0, 0.1, 0.1 + 0.2, 1e-7, 1e-5, 1e16, 1e17, 1e21, 1e-323,
            5e-324, 1.7976931348623157e308, 2.2250738585072014e-308, 1 / 3, 2 / 3,
            123456789012345.6, 1234567890123456.0, 0.0001, 0.00001, -2.5, 2.5, 1e15]
    for _ in range(4000):
        which = rng.randrange(4)
        if which == 0:
            v = rng.uniform(-1e3, 1e3)
        elif which == 1:
            v = rng.uniform(-1.5, 1.5) * 10 ** rng.randint(-20, 20)
        elif which == 2:
            v = float(rng.randint(-10 ** 6, 10 ** 6))
        else:
            import struct
            b = rng.getrandbits(64)
            v = struct.unpack("<d", struct.pack("<Q", b))[0]
            if not math.isfinite(v):
                v = rng.uniform(-1, 1)
        vals.append(v)
    return [{"v": v, "repr": repr(v)} for v in vals]


def _mark_cases(rng) -> list[dict]:
    """`site_length` and `pad_tiling` -- the two mirrors that were ALREADY in `render.py`
    and were covered by nothing.  The page computed `siteLen` inline with no `int()` where
    `site_length` does `int(cap or 0)`, and it tiled pads at `0.34*g` while `pad_tiling`
    derives `k` from `0.50*g`.  Folding them in is what makes this harness cover the parts
    that had already drifted."""
    out = []
    caps = [0, 1, 2, 3, 6, 7, 12, -1, None, 2.5, 1.9, 5.999, -0.5, 6.5, 3.0]
    for i in range(90):
        g = rng.choice([21.9155, 72.0, 5.5, 0.0, 1e-12, rng.uniform(0.5, 90.0)])
        cap = caps[i % len(caps)]
        length = rng.choice([0.0, 1e-12, g * 0.5, g, g * 7.5, rng.uniform(0, 400)])
        out.append({"name": f"marks:{i}", "cap": cap, "g": g, "length": length,
                    "site_length": site_length(cap, g),
                    "pad_tiling": list(pad_tiling(length, g))})
    return out


def _hardware_cases(rng) -> list[dict]:
    """The DAC / electrode / switch recount, on every shipped device and under every
    grouping.  Integer arithmetic, so this is exact equality with no float question."""
    out = []
    for f in ARCH_FILES:
        arch = load(f)
        rep = hardware_report(arch).as_dict()
        rep.pop("notes", None)
        rep.pop("name", None)
        out.append({"name": f"hw:{arch.name}", "device": _wire(arch.device),
                    "control": json.loads(json.dumps(arch.control)),
                    "budget": json.loads(json.dumps(arch.budget)), "report": rep})
        # and the same device re-wired every way, because `set_wiring` /`set_control` are
        # editable and the whole point of the WISE argument is the contrast between them
        from qccd.api import Machine
        for grouping in ("broadcast", "direct", "row", "column", "row_column"):
            m = Machine.load(f)
            if not m.arch.control.get("channels"):
                continue
            m.set_control(channels={"grouping": grouping})
            r2 = hardware_report(m.arch).as_dict()
            r2.pop("notes", None)
            r2.pop("name", None)
            out.append({"name": f"hw:{arch.name}:{grouping}", "device": _wire(m.arch.device),
                        "control": json.loads(json.dumps(m.arch.control)),
                        "budget": json.loads(json.dumps(m.arch.budget)), "report": r2})
    return out


#: The FOUR shapes `architecture_listing` emits, not the one.  `_program_cases` and
#: `_source_cases` used to build only `(mode="auto", template=None)`, which is the single
#: shape that already worked -- so `from_template`, `from_device` and the `d.build()` seal
#: were emitted by Python, replayed by Python, and never once handed to the JS.  Measured
#: on the shipped engine: 45 of 72 comparisons over these four shapes failed.
_LISTING_SHAPES = (
    ("full", {"mode": "full"}),
    ("template", {"mode": "auto"}),                  # `template` filled in per arch
    ("explicit", {"mode": "explicit"}),
    ("explicit+template", {"mode": "explicit"}),     # ditto
)


def _listing_shapes(arch, stem: str):
    """`(label, ArchListing)` for each of the four shapes, for one architecture."""
    for label, kw in _LISTING_SHAPES:
        opts = dict(kw)
        if "template" in label:
            opts["template"] = stem
        yield label, architecture_listing(arch, verify=False, **opts)


@once
def _template_cases() -> dict:
    """`{stem: [call records]}` -- what `render.py` puts in the page's `D.templates`.

    A template is expressed as the PROGRAM that declares it, so the browser replays the
    identical records `apply_program` does rather than deserializing a second document
    format it would then have to be tested against.
    """
    out = {}
    for f in ARCH_FILES:
        stem = f.stem.replace(".arch", "")
        out[stem] = [json.loads(json.dumps(dict(r)))
                     for r in template_records(load(f))]
    return out


@once
def _program_cases() -> list[dict]:
    """Layer L2: replay each shipped listing's `call` records through BOTH interpreters.

    Harvested from `ArchLine.call` ALONE, never reading `target` -- which is exactly the
    assertion that catches a geometry statement whose generator name lives only in
    `target`, the defect this editor was built on top of.
    """
    out = []
    for f in ARCH_FILES:
        arch = load(f)
        stem = f.stem.replace(".arch", "")
        for label, listing in _listing_shapes(arch, stem):
            calls = [json.loads(json.dumps(dict(l.call)))
                     for l in listing.lines if l.kind == "call" and l.call]
            machine = apply_program(calls)
            out.append({"name": f"prog:{arch.name}:{label}", "calls": calls,
                        "doc": json.loads(json.dumps(machine.arch.to_json(expanded=True)))})
    return out


@once
def _source_cases() -> list[dict]:
    """Layer L4: `render(parse(x)) == x`, byte for byte, on every shipped listing.

    One assertion, and the editor's language can never drift from `_lit` / `_kwd`.
    """
    out = []
    for f in ARCH_FILES:
        arch = load(f)
        stem = f.stem.replace(".arch", "")
        for label, listing in _listing_shapes(arch, stem):
            out.append({"name": f"src:{arch.name}:{label}", "src": listing.source()})
    # every escape `_lit` can emit, through a real `describe()` on a real architecture, so
    # the COMPOSITION is covered and not only the two halves -- the writer and the reader
    # named different escape sets and `render(parse(x)) === x` was the assertion that
    # would have caught it
    arch = load(ARCH_FILES[0])
    for ch, tag in _ESCAPE_CHARS:
        from qccd.api import Machine

        m = Machine(load(ARCH_FILES[0]))
        m.describe(f"A{ch}B", note=f"x{ch}y")
        out.append({"name": f"src:esc:{tag}",
                    "src": architecture_listing(m.arch, verify=False).source()})
    return out


#: Every character `json.dumps` treats specially, plus the corpus's real non-ASCII and an
#: astral pair.  `\b` and `\f` are the two the JS writer had no short form for and the JS
#: reader silently mistranslated; `\x00`-`\x1f` cover the `\uXXXX` fallback either side.
_ESCAPE_CHARS = tuple(
    [(chr(c), f"u{c:04x}") for c in range(0x00, 0x21)]
    + [("\x7f", "u007f"), ('"', "quote"), ("'", "apos"), ("\\", "backslash"),
       ("/", "solidus"), ("§", "section"), ("–", "endash"),
       ("é", "eacute"), ("\U0001F300", "astral")]
)


@once
def _string_cases() -> list[dict]:
    """Bucket 12: the writer IS `json.dumps`, the reader undoes the writer, and the
    re-emission is byte-exact.  All three edges, which is what makes it a round trip
    rather than two independent checks that can agree on a wrong answer."""
    out = []
    for ch, tag in _ESCAPE_CHARS:
        for pos, tmpl in (("mid", "A%sB"), ("only", "%s"), ("spaced", "x %s y")):
            s = tmpl % ch
            out.append({"name": f"str:{tag}:{pos}", "s": s,
                        "lit": json.dumps(s, ensure_ascii=False)})
    return out


@once
def _class_cases() -> list[dict]:
    """Bucket 11: `class_participants`, compared ELEMENT BY ELEMENT IN ORDER.

    The existing `lint` bucket cannot cover this: it diffs `architectureViolations`
    (R11 only), and `lint()` itself reads only `classParticipants(...).length`, so the
    ORDER is compared nowhere and `Q.classParticipants` was exported and never called.

    The shipped corpus only reaches three of the five orbit branches (loop, "any", a
    segment label), so the probe classes are what make the bucket non-vacuous -- and two
    of the four defects here were CARDINALITY, not order, which means `lint()` already
    disagreed with Python's `Machine._orbit_warnings`.
    """
    out = []
    # the junction-cornered devices too: a class whose orbit is a loop through bends has
    # that loop's SLOTS as its participants, never its corners (`class_participants`)
    corner_archs = [seed().arch for name, seed, _ in _junction_corner_programmes()
                    if name.endswith("-packed") or name.startswith("dual6")]
    for f in ARCH_FILES + corner_archs:
        arch = f if not isinstance(f, Path) else load(f)
        calls = _calls_of(arch)
        for cid in sorted(arch.simd_classes):
            out.append({"name": f"cls:{arch.name}:{cid}", "calls": calls, "cls": cid,
                        "participants": list(class_participants(arch, cid))})
        dev = arch.device
        seg_labels = sorted({l for s in dev.segments.values() for l in s.labels})
        node_labels = sorted({l for n in dev.nodes.values() for l in n.labels})
        probes: list[tuple[str, dict]] = [("any", {"orbit": "any"})]
        if dev.loops:
            probes.append(("loop", {"orbit": sorted(dev.loops)[0]}))
        if seg_labels:
            probes.append(("seg", {"orbit": seg_labels[0]}))
            probes.append(("seg_plural", {"orbit": seg_labels[0] + "s"}))
        if node_labels:
            probes.append(("node", {"orbit": node_labels[0]}))
            probes.append(("node_plural", {"orbit": node_labels[0] + "s"}))
        probes.append(("nonsense", {"orbit": "zzz_no_such_label"}))
        probes.append(("none", {"orbit": None}))     # str(None) == "None": matches nothing
        probes.append(("missing", {}))               # spec.get("orbit", "any") == every site
        for tag, kw in probes:
            extra = calls + [{"method": "declare_class", "args": ["probe"],
                              "kwargs": dict(kw, type="shift")}]
            machine = apply_program(extra)
            out.append({"name": f"cls:{arch.name}:probe:{tag}", "calls": extra,
                        "cls": "probe",
                        "participants": list(class_participants(machine.arch, "probe"))})
    return out



def _calls_of(arch) -> list[dict]:
    """The architecture as the `{method, args, kwargs}` records both interpreters replay."""
    listing = architecture_listing(arch, verify=False)
    return [json.loads(json.dumps(dict(l.call)))
            for l in listing.lines if l.kind == "call" and l.call]


def _pricing_cases() -> list[dict]:
    """Layer L5: THE RE-PRICER.

    Coverage showed the whole pricing mirror -- `priceFrames`, `makeModel`, `pickPoint`
    and sixteen helpers -- was never executed by this harness, and two real defects had
    already shipped through that hole: steps 5,048 against Python's 5,444 (composition
    flattened from two levels to one) and peak n-bar 1,805 against 55.17 (lifetime deposit
    reported where the running accumulator was meant).  BOTH totals looked plausible.

    So compare every total, every quanta component, the transit count, the peak, and the
    PER-ION deposit -- the last because an error that cancels across ions is invisible in
    any sum.
    """
    from qccd.compile.programs import build as build_prog
    from qccd.cost import corrected_model, deck_model
    from qccd.verify import replay

    out = []
    combos = [
        ("ring144_24v", "rotate", corrected_model()),
        ("ring144_24v", "deck", deck_model()),
        # The corrected model over a programme WITH GATES. Coverage showed `scalar` was
        # called 0 times while `nonTransport` was called 792: every case took the
        # `kind === 'deck'` early return, so the corrected model's gate / cool / measure /
        # reset pricing had NEVER been checked against Python despite the comment saying
        # it was. The deck programme carries 396 gates, so this is the case that reaches it.
        ("ring144_24v", "deck", corrected_model()),
        ("cyclone_base", "oddeven", corrected_model()),
        ("ladder_2x72", "walk", corrected_model()),
        ("grid9x9", "walk", corrected_model()),
        ("h2_racetrack", "rotate", corrected_model()),
        ("deck_unit_cell", "walk", corrected_model()),
        # qccd-physics@8's `junction_adds_time` (the paper's table: a crossing adds its 1 us to the rail's):
        # a grid walk crosses a junction at every rail, its speed declared, so each move is priced both ways
        ("grid9x9", "walk", corrected_model(), {"speed_m_s": 4.0, "um_per_length": 100.0}),
        ("grid9x9", "walk", corrected_model(), {"speed_m_s": 4.0, "um_per_length": 100.0,
                                                 "junction_adds_time": True}),
    ]
    for device, kind, model, *speed in combos:
        if kind == "deck" and not HAVE_DECK:
            continue
        arch = load(ARCH_DIR / f"{device}.arch.json")
        if speed:
            doc = json.loads((ARCH_DIR / f"{device}.arch.json").read_text(encoding="utf-8"))
            doc["primitives"]["shuttle_speed"] = dict(speed[0])
            from qccd.arch import Architecture
            arch = Architecture.from_json(doc)
        prog = build_prog(arch, kind, 4) if kind == "walk" else build_prog(arch, kind)
        res = replay(prog, arch, model, check_rules=False)
        vm = build_view_model(arch, prog, res, model)
        out.append({
            "name": f"price:{device}:{kind}:{model.name}"
                    + ("".join(f":{k}" for k in sorted(speed[0]) if k == "junction_adds_time") + ":speed"
                       if speed else ""),
            "calls": _calls_of(arch),
            "frames": vm["program"]["frames"],
            "loops": vm["arch"]["loops"],
            "classes": vm.get("classes") or {},
            "model": {"kind": model.name,
                      "corner_hops": int(getattr(model, "corner_hops", 1)),
                      "junction_min_degree": int(getattr(model, "junction_min_degree", 3)),
                      "length_scaling": bool(getattr(model, "length_scaling", False)),
                      "pitch": float(getattr(model, "pitch", 1.0)),
                      # the anomalous-heating term the editor passes and this harness
                      # first omitted -- without it the mirror scored 0 where Python
                      # scored 25.92, which looked like mirror drift and was harness drift
                      "include_anomalous": bool(getattr(model, "include_anomalous", True)),
                      "anomalous_per_ms": float(vm["physics"].get("anomalous_per_ms", 0.0)),
                      "policy": {"table": getattr(getattr(model, "policy", None), "table",
                                                  "qccdsim_jones"),
                                 "objective": getattr(getattr(model, "policy", None),
                                                      "objective", "fastest")}},
            "totals": {"cost": res.total_cost, "steps": res.total_steps,
                       "us": res.total_us},
            "transits": sum(res.junction_transits.values()),
            "peak": res.peak_quanta,
            "comp": {k: float(v) for k, v in res.quanta_components.items()},
            # per ion, summed over components: the JS side tracks one lifetime
            # deposit per ion, Python keeps it split by component
            "per_ion": {k: float(sum(v.values()))
                        for k, v in res.per_ion_quanta.items()},
        })
    return (out + _junction_corner_pricing_cases() + _c2lr_pricing_cases()
            + _start_heat_pricing_cases() + _background_cool_pricing_cases()
            + _scheduler_pricing_cases())


def _background_cool_programmes():
    """A BACKGROUND COOLING (docs/tsir.md): `(name, build)` on a small ring whose cooling takes
    300 us and whose hop takes 5.  What runs under the cooling is shorter than it (the barrier
    waits for the rest), longer than it (the barrier waits for nothing), and the cooling is never
    closed (the programme's end closes it).  Rotations of several slots, so the time under the
    cooling is summed cycle by cycle; an ordinary cooling and a gate after it, so the reset is
    seen to land at the barrier and not at the cooling."""
    def shorter(p):
        p.init({"d0": "S0", "d1": "S2", "d2": "S5"}, {"d0": 0.5}).rotate(1)
        p.cool(["d0", "d1"], background=True).rotate(3).rotate(-1).barrier().rotate(2).cool().rotate(1)

    def longer(p):
        p.init({"d0": "S0", "d1": "S2", "d2": "S5"}).rotate(2)
        p.cool(["d2"], background=True).rotate(70).measure(["d0"]).rotate(-4).barrier().rotate(1)

    def unclosed(p):
        p.init({"d0": "S0", "d1": "S2", "d2": "S5"}).rotate(1)
        p.cool(["d1"], background=True).rotate(2)

    def twice(p):
        # a second one under the first is an ordinary cooling; a barrier closes only the first
        p.init({"d0": "S0", "d1": "S2", "d2": "S5"}).rotate(1)
        p.cool(["d0"], background=True).rotate(1).cool(["d1"], background=True).rotate(1).barrier()
        p.rotate(1).barrier().cool(["d2"], background=True).barrier()

    return [("shorter", shorter), ("longer", longer), ("unclosed", unclosed), ("twice", twice)]


def _background_cool_pricing_cases() -> list[dict]:
    from qccd.api import Machine
    out = []
    for name, build in _background_cool_programmes():
        for model in (corrected_model(), deck_model()):
            m = Machine.ring(6, 2, 0, name="bg", template=DEFAULT_TEMPLATE)
            p = m.program("bg", provenance="off")
            build(p)
            out.append(_price_case(f"price:background-cool:{name}:{model.name}", m.arch, p.build(), model))
    return out


def test_the_background_cool_cases_wait_and_do_not_wait():
    """The background-cooling cases are not vacuous: under the corrected clock the shorter one
    waits at its barrier, the longer one does not, and the unclosed one is closed by the
    programme's end -- and each is shorter than the same programme with an ordinary cooling."""
    from qccd.api import Machine
    from qccd.ir.tsir import TSIR
    waits = {}
    for name, build in _background_cool_programmes():
        m = Machine.ring(6, 2, 0, name="bg", template=DEFAULT_TEMPLATE)
        p = m.program("bg", provenance="off")
        build(p)
        prog = p.build()
        views = []
        res = replay(prog, m.arch, corrected_model(), check_rules=False, on_cycle=views.append)
        waits[name] = [v.background.waited_us for v in views
                       if v.background is not None and v.background.role == "closes"]
        doc = prog.to_json()
        for i in doc["instructions"]:
            i.pop("background", None)
        plain = replay(TSIR.from_json(doc), m.arch, corrected_model(), check_rules=False)
        assert res.total_us < plain.total_us, name
    assert waits["shorter"] == [300.0 - 4 * 5.0]
    assert waits["longer"] == [0.0]
    assert waits["unclosed"] == []
    assert len(waits["twice"]) == 2


def _junction_corner_programmes() -> list[tuple[str, object, object]]:
    """JUNCTION CORNERS (reader report T30): `(name, machine, build)` on the three devices the
    change is proved on.  No shipped architecture has a bend on a loop, so without these
    the pricing and rule buckets could not see the one code path the change adds -- an ion
    carried round a corner, slot -> bend -> slot, priced and judged rail by rail.  Both
    directions, several slots at once, ions starting beside a corner, a dock, and the two
    loops of a dual loop turned separately.
    """
    from qccd.api import Machine

    def ring6():
        return Machine.ring(4, 3, 0, corners="junction", name="jring6",
                            template=DEFAULT_TEMPLATE)

    def ring10d():
        return Machine.ring(6, 3, 2, corners="junction", name="jring10d",
                            template=DEFAULT_TEMPLATE)

    def dual6():
        return Machine.dual_loop(6, corners="junction", name="jdual6",
                                 template=DEFAULT_TEMPLATE)

    def packed(p):
        p.fill()
        for d in (1, 3, -2, -5, 1):
            p.rotate(d)

    def beside_corners(p):
        # S1 is the slot before J1 and S2 the slot after it: one rides the corner each way
        p.init({"d0": "S1", "d1": "S2", "d2": "S5"})
        p.rotate(1)
        p.rotate(-2)
        p.rotate(4)

    def docked(p):
        p.init({"d0": "S0", "d1": "S4", "d2": "S5", "a0": "A5"})
        p.simd("dock", [["d0", "S0", "A0", ["V0"]]])
        p.rotate(3)
        p.rotate(-7)
        p.simd("undock", [["d0", "A0", "S0", ["V0"]]])

    def two_loops(p):
        p.fill("A", prefix="a")
        p.fill("D", prefix="d")
        p.rotate(2, "A")
        p.rotate(-3, "D")
        p.rotate(-1, "A")

    return [("ring6-packed", ring6, packed), ("ring6-beside-corners", ring6, beside_corners),
            ("ring10d-packed", ring10d, packed), ("ring10d-docked", ring10d, docked),
            ("dual6-two-loops", dual6, two_loops)]


def _price_case(name: str, arch, prog, model) -> dict:
    """One programme priced by Python: every total, every channel and every ion."""
    res = replay(prog, arch, model, check_rules=False)
    vm = build_view_model(arch, prog, res, model, include_listing=False,
                          include_control=False, provenance="off")
    return {
        "name": name,
        "calls": _calls_of(arch),
        "frames": vm["program"]["frames"],
        "loops": vm["arch"]["loops"],
        "classes": vm.get("classes") or {},
        "model": {"kind": model.name,
                  "corner_hops": int(getattr(model, "corner_hops", 1)),
                  "junction_min_degree": int(getattr(model, "junction_min_degree", 3)),
                  "length_scaling": bool(getattr(model, "length_scaling", False)),
                  "pitch": float(getattr(model, "pitch", 1.0)),
                  "include_anomalous": bool(getattr(model, "include_anomalous", True)),
                  "anomalous_per_ms": float(vm["physics"].get("anomalous_per_ms", 0.0)),
                  "policy": {"table": getattr(getattr(model, "policy", None), "table",
                                              "qccdsim_jones"),
                             "objective": getattr(getattr(model, "policy", None),
                                                  "objective", "fastest")}},
        "totals": {"cost": res.total_cost, "steps": res.total_steps, "us": res.total_us},
        "transits": sum(res.junction_transits.values()),
        "peak": res.peak_quanta,
        "comp": {k: float(v) for k, v in res.quanta_components.items()},
        "per_ion": {k: float(sum(v.values())) for k, v in res.per_ion_quanta.items()},
    }


@once
def _scheduler_programmes() -> list[tuple[str, object, object, object]]:
    """A STEP THAT FOLLOWS and A RE-COOL (docs/tsir.md): `(name, arch, prog, model)` on Goal 3's Helios with
    the dedicated scheduler's steps declared.  A train of two and of three (the clock moves only by what a
    follower ends later), the same moves one after the other, a pair shifted and re-cooled, the same with a
    full cooling, and a circuit the scheduler compiled: background coolings, trains and re-cools together."""
    import tempfile
    from test_helios_scheduler import compile_circuit, scheduler_machine, shift, train, train3
    arch, model = scheduler_machine()
    out = [(name, arch, prog, model) for name, prog in (
        ("train", train()), ("train-alone", train(False)), ("train-of-three", train3()),
        ("re-cool", shift()), ("full-cool", shift(False)))]
    with tempfile.TemporaryDirectory() as d:
        out.append(("compiled", arch, compile_circuit(Path(d))["prog"], model))
    return out


def _scheduler_pricing_cases() -> list[dict]:
    return [_price_case(f"price:scheduler:{name}", arch, prog, model)
            for name, arch, prog, model in _scheduler_programmes()]


def _scheduler_prog_cases() -> list[dict]:
    """The same two notes WRITTEN in the browser (`... with train=follow;`, `cool a,b with recool=true;`): the
    frame a statement lowers to keeps the note, as the page's frame of the Python call does."""
    from qccd.api import Machine
    from test_helios_scheduler import scheduler_machine
    arch, model = scheduler_machine()
    records = [
        _P("init", {"a": "R0", "b": "R1", "p": "UO0", "q": "UO0"}),
        _P("simd", "helios_shuttle", [["a", "R0", "UC1", ["ER0", "EU0", "EU1"]]]),
        _P("simd", "helios_shuttle", [["b", "R1", "UC0", ["ER1", "ER0", "EU0"]]], train="follow"),
        _P("cool", ["p", "q"]),
        _P("simd", "helios_shuttle", [["p", "UO0", "UO1", ["EU9"]], ["q", "UO0", "UO1", ["EU9"]]]),
        _P("cool", ["p", "q"], recool=True),
    ]
    p = Machine(arch).program("bucket", provenance="off")
    p.apply_calls(records)
    prog = p.build()
    res = replay(prog, arch, model, check_rules=False)
    vm = build_view_model(arch, prog, res, model, include_listing=False, include_control=False,
                          provenance="off")
    return [{
        "name": "prog:helios98:train-and-re-cool",
        "calls": _calls_of(arch), "records": records,
        "loops": {lid: list(lp.nodes) for lid, lp in arch.device.loops.items()},
        "classes": {cid: dict(arch.simd_class(cid) or {}) for cid in arch.simd_classes},
        "arch_name": arch.name,
        "frames": [{k: fr[k] for k in PROG_FRAME_FIELDS if k in fr} for fr in vm["program"]["frames"]],
        "tsir": [i.to_json() for i in prog.instructions],
        "error": None,
    }]


def scheduler_only_cases(engine: Path = ENGINE, edit_js: Path = EDIT_JS) -> dict:
    """The following-step and re-cool cases of buckets 8 and 15, so their guard costs one small corpus."""
    return {
        "engine": str(engine),
        "edit_js": str(edit_js),
        "schema_blob": export_schema(),
        "schema_version": SCHEMA_VERSION,
        "templates": _template_cases(),
        "template_default": DEFAULT_TEMPLATE,
        "pricing": _scheduler_pricing_cases(),
        "prog": _scheduler_prog_cases(),
        "prog_frame_fields": list(PROG_FRAME_FIELDS),
    }


@requires_node
def test_the_following_step_and_re_cool_cases_are_bit_identical_and_not_vacuous(tmp_path):
    """The browser's clock for a step that follows the one before it and for a re-cool, against the replay's.

    NOT VACUOUS: the train is shorter than its moves one after the other and the re-cool than a full
    cooling, the compiled circuit holds both and a background cooling, and the frames carry the two notes
    the browser times them by."""
    cases = scheduler_only_cases()
    us = {c["name"].rsplit(":", 1)[1]: c["totals"]["us"] for c in cases["pricing"]}
    assert us["train"] < us["train-alone"] and us["re-cool"] < us["full-cool"]
    frames = next(c for c in cases["pricing"] if c["name"].endswith(":compiled"))["frames"]
    assert sum(1 for f in frames if f.get("train") == "follow") > 4
    assert sum(1 for f in frames if f.get("recool")) >= 2 and any(f.get("background") for f in frames)
    written = cases["prog"][0]["frames"]
    assert [f.get("train") for f in written].count("follow") == 1 and written[-1]["recool"] is True
    r = run_parity(cases, tmp_path, "scheduler")
    assert r.get("mismatched") == 0, _report(r)
    assert r["compared"] > 40, r


#: One plausible slip per half of the twin.  Each must be caught by the scheduler's cases alone.
_SCHEDULER_MUTATIONS = [
    ("    return Math.max(0, setsOff + ownUs - totals.us);",
     "    return ownUs;",
     "a following step timed as a step of its own"),
    ("    led = { start: setsOff, nodes: nodes };",
     "    led = { start: totals.us, nodes: nodes };",
     "when a follower that is itself followed set off"),
    ("        ch0 = _charge(0, 1, num(rc.us), {});",
     "",
     "a re-cool timed as a full cooling"),
    ("  if (own(kw, 'train')) f.train = unbox(kw.train);",
     "",
     "the note of a following step written in the browser"),
]


@pytest.mark.parametrize("anchor,replacement,why", _SCHEDULER_MUTATIONS)
@requires_node
def test_the_following_step_and_re_cool_cases_catch_a_planted_drift(tmp_path, anchor, replacement, why):
    src = ENGINE.read_text(encoding="utf-8")
    assert src.count(anchor) == 1, f"the mutation anchor moved: {why}"
    hacked = tmp_path / "engine_broken.js"
    hacked.write_text(src.replace(anchor, replacement, 1), encoding="utf-8")
    r = run_parity(scheduler_only_cases(engine=hacked), tmp_path, "schedmut")
    assert r.get("mismatched", 0) > 0, (
        f"the scheduler's cases did not notice a planted change to {why}; they guard nothing")


def _start_heat_pricing_cases() -> list[dict]:
    """The heat `init` gives an ion (`init d0@S0 | d0=0.5;`).  It counts in the n-bar the ion
    carries, so in the peak, and not in what the programme deposits.  A second `init` places an
    ion again and keeps what it had been given before."""
    from qccd.api import Machine
    out = []
    for again in (False, True):
        m = Machine.ring(6, 2, 0, name="warm", template=DEFAULT_TEMPLATE)
        p = m.program("warm", provenance="off")
        p.init({"d0": "S0", "d1": "S2", "d2": "S5"}, {"d0": 0.5, "d1": 7.25}).rotate(1)
        if again:
            p.init({"d1": "S8"}, {"d1": 0.125}).rotate(2).cool().rotate(-1)
        for model in (corrected_model(), deck_model()):
            out.append(_price_case(f"price:start-heat:{'again' if again else 'once'}:{model.name}",
                                   m.arch, p.build(), model))
    return out


def _junction_corner_pricing_cases() -> list[dict]:
    from qccd.cost import corrected_model, deck_model
    out = []
    for name, seed, build in _junction_corner_programmes():
        for model in (corrected_model(), deck_model()):
            m = seed()
            p = m.program(name, provenance="off")
            build(p)
            prog, arch = p.build(), m.arch
            out.append(_price_case(f"price:corners:{name}:{model.name}", arch, prog, model))
    return out


def test_the_junction_corner_cases_carry_ions_round_corners():
    """The junction-corner cases are not vacuous: in every one some ion's resolved route
    passes a bend (a multi-rail move inside a rotation), and no ion ever stands on one."""
    from qccd.cost import corrected_model
    for name, seed, build in _junction_corner_programmes():
        m = seed()
        p = m.program(name, provenance="off")
        build(p)
        dev = m.arch.device
        bends = {n for lp in dev.loops.values() for n in lp.nodes if dev.is_bend(n)}
        assert bends, name
        views = []
        replay(p.build(), m.arch, corrected_model(), check_rules=False, on_cycle=views.append)
        rounded = [mv for v in views for mv in v.moves if mv.dst in bends]
        assert rounded, f"{name}: no ion was carried round a corner"
        stood = [(v.instr.id, ion, n) for v in views for ion, n in v.pos_after.items()
                 if n in bends]
        assert not stood, f"{name}: ions left standing on a bend: {stood[:5]}"


#: The (architecture, program) pairs the pricing bucket already covers, reused so the rule
#: bucket judges the same replays the price bucket prices.
_RULE_COMBOS = [
    ("ring144_24v", "corrected", "rotate"),
    ("ring144_24v", "deck", "deck"),
    ("cyclone_base", "corrected", "oddeven"),
    ("ladder_2x72", "corrected", "walk"),
    ("grid9x9", "corrected", "walk"),
    ("h2_racetrack", "corrected", "rotate"),
    ("deck_unit_cell", "corrected", "walk"),
]


@pytest.mark.skipif(not HAVE_DECK, reason=NO_DECK + "; the deck price and rule cases did not run")
def test_the_deck_cases_are_in_the_corpus():
    """The deck programme is the case that carries gates (396), so it is the only one that
    reaches the corrected model's gate / cool / measure / reset pricing.  Without the
    visualizer it leaves the pricing and rule buckets, and this skip is what says so."""
    assert program_for_arch(load(ARCH_DIR / "ring144_24v.arch.json"), "deck") is not None


def program_for_arch(arch, builder):
    from qccd.compile.programs import build as build_prog
    return build_prog(arch, builder, 4) if builder == "walk" else build_prog(arch, builder)


def _mutate_cases(rng) -> list[dict]:
    """Layer L6: THE DRAG, and the two retunes beside it.

    `move_site` is literally the drag operation; `set_site_capacity` and
    `set_segment_length` are what an editor offers next to it.  All three were unexecuted.
    Diff the whole document, the layout (a drag exists to move geometry, and `g` sets every
    drawn mark) and the hardware recount.
    """
    out = []
    for f in ARCH_FILES:
        arch = load(f)
        calls = _calls_of(arch)
        sites = [n.id for n in arch.device.nodes.values() if n.kind == "site"]
        segs = [s.id for s in arch.device.segments.values()]
        if not sites or not segs:
            continue
        a, b = sites[0], sites[min(len(sites) - 1, 3)]
        seg = segs[0]
        # a drag lands on an arbitrary double, never a lattice point
        dx = round(rng.uniform(-1.5, 1.5), 12)
        dy = round(rng.uniform(-1.5, 1.5), 12)
        pos = arch.device.nodes[a].pos
        edits = [
            {"method": "move_site", "args": [a, float(pos[0]) + dx,
                                             float(pos[1] if len(pos) > 1 else 0.0) + dy],
             "kwargs": {}},
            {"method": "set_site_capacity", "args": [b, 5], "kwargs": {}},
            {"method": "set_segment_length", "args": [seg, 2.5], "kwargs": {}},
        ]
        rec = {"name": f"mut:{arch.name}", "calls": calls, "edits": edits}
        try:
            m = _replay(calls, edits)
        except Exception as exc:                       # noqa: BLE001
            rec["error"] = {"index": 0, "message": str(exc)}
            out.append(rec)
            continue
        rec["doc"] = json.loads(json.dumps(m.arch.to_json(expanded=True)))
        nodes, segments = _draw_shape(m.arch.device)
        rec["layout"] = compute_layout(nodes, segments)
        rec["hardware"] = _hw_dict(hardware_report(m.arch))
        out.append(rec)

        # and the refusals: an editor that accepts an illegal edit is worse than one that
        # cannot edit at all, so the two implementations must refuse the SAME things
        zone_b = arch.device.nodes[b].zone_type
        for bad, why in ((
            {"method": "set_site_capacity", "args": [b, 0], "kwargs": {}}, "capacity 0"),
            ({"method": "set_zone", "args": [zone_b], "kwargs": {"capacity": 0}}, "zone capacity 0"),
            ({"method": "move_site", "args": ["NO_SUCH_NODE", 1.0, 1.0], "kwargs": {}},
             "unknown node"),
        ):
            try:
                _replay(calls, [bad])
            except Exception as exc:                   # noqa: BLE001
                out.append({"name": f"mut:{arch.name}:refuse:{why}", "calls": calls,
                            "edits": [bad],
                            "error": {"index": 0, "message": str(exc)}})
            else:
                # Python ACCEPTED it. That is itself a fact the mirror must match, so the
                # case still ships -- with no `error`, meaning both must accept.
                m2 = _replay(calls, [bad])
                out.append({"name": f"mut:{arch.name}:allows:{why}", "calls": calls,
                            "edits": [bad],
                            "doc": json.loads(json.dumps(
                                m2.arch.to_json(expanded=True)))})
    return out


def _replay(calls, edits=()):
    """Replay a command list and then some edits, returning the Machine.

    `apply_call` threads a `(machine, builder)` PAIR, not a Machine -- so the edits have
    to continue the same state the setup produced, or a `set_site_capacity` arrives with
    no geometry behind it.
    """
    from qccd.arch.edit import apply_call

    state = None
    for c in list(calls) + list(edits):
        state = apply_call(state, c)
    machine, _ = state
    return machine


def _hw_dict(rep) -> dict:
    return {"dacs": rep.dacs, "electrodes": rep.electrodes, "switches": rep.switches,
            "n_traps": rep.n_traps, "n_junctions": rep.n_junctions,
            "total_capacity": rep.total_capacity}


def _geom(arch) -> list[dict]:
    from qccd.verify.rules import geometry_violations
    return [{"rule": v.rule, "message": v.message} for v in geometry_violations(arch)]


def _geometry_shapes() -> list[tuple[str, list]]:
    """Hand-drawn devices that break R19/R20/R21 AT THE DEFAULT BUDGET.

    The shipped corpus is clean geometry -- that is what shipping it means -- so without
    these the geometry half of the lint bucket would compare two empty lists on every
    case and call that agreement, which is exactly the failure mode this whole file
    exists to refuse.  A generator cannot produce any of them: a seventh rail at one node,
    two rails that cross in open space, and a fork at 10 degrees are all things only a
    hand-drawn device (or a drag) can create.
    """
    import math

    star = [_C("DeviceBuilder", "explicit"), _C("d.site", "S0", 0.0, 0.0, zone="data")]
    for i in range(7):
        a = 2 * math.pi * i / 7
        star.append(_C("d.site", f"L{i}", round(math.cos(a), 6), round(math.sin(a), 6),
                       zone="data"))
    for i in range(7):
        star.append(_C("d.segment", f"R{i}", "S0", f"L{i}"))
    star.append(_C("blank_device", name="star7", zones=["data"]))

    # an X with no shared node (R21) and a 10.3-degree fork (R20), in one document
    cross = [_C("DeviceBuilder", "explicit"),
             _C("d.site", "A", 0.0, 0.0, zone="data"),
             _C("d.site", "Bb", 2.0, 2.0, zone="data"),
             _C("d.site", "Cc", 0.0, 2.0, zone="data"),
             _C("d.site", "Dd", 2.0, 0.0, zone="data"),
             _C("d.site", "Ee", 4.0, 0.0, zone="data"),
             _C("d.site", "Ff", 4.2, 0.4, zone="data"),
             _C("d.segment", "X0", "A", "Bb"),
             _C("d.segment", "X1", "Cc", "Dd"),
             _C("d.segment", "F0", "Dd", "Ee"),
             _C("d.segment", "F1", "Dd", "Ff"),
             _C("blank_device", name="cross", zones=["data"])]

    # a node sitting ON a rail it does not end at -- the R21 half a bounding box alone
    # would never reject, because the point is inside the box of every rail near it
    on_rail = [_C("DeviceBuilder", "explicit"),
               _C("d.site", "P0", 0.0, 0.0, zone="data"),
               _C("d.site", "P1", 4.0, 0.0, zone="data"),
               _C("d.site", "P2", 1.5, 0.0, zone="data"),
               _C("d.site", "P3", 1.5, 1.0, zone="data"),
               _C("d.segment", "S0", "P0", "P1"),
               _C("d.segment", "S1", "P2", "P3"),
               _C("blank_device", name="onrail", zones=["data"])]
    # six rails at 60 degrees: clean geometry at the default budget, and its crossing is priced
    # only by the X-junction fallback (curves.FALLBACK_DEGREE), which both sides must apply
    hex6 = [_C("DeviceBuilder", "explicit"), _C("d.site", "H", 0.0, 0.0, zone="data")]
    for i in range(6):
        a = 2 * math.pi * i / 6
        hex6.append(_C("d.site", f"Q{i}", round(math.cos(a), 6), round(math.sin(a), 6), zone="data"))
    for i in range(6):
        hex6.append(_C("d.segment", f"H{i}", "H", f"Q{i}"))
    hex6.append(_C("blank_device", name="hex6", zones=["data"]))
    hex6.append(_C("set_degree_curve", "junction_cross", 4,
                   [{"us": 120.0, "quanta": 3.0, "table": "qccdsim_jones", "source": "2004.04706",
                     "label": "four-way junction crossing"}]))
    # MACHINES BUILT IN LAYERS.  R21 reads "rails lie in layers" on these: a riser stands
    # vertical between adjacent layers, and the planar tests are made layer by layer.
    def lay(tag, x, y, z):
        return _C("d.site", tag, float(x), float(y), float(z), zone="data")

    # an X-junction with a riser up and one down: six rails, clean at the default budget
    stack6 = [_C("DeviceBuilder", "explicit"),
              _C("d.junction", "M", 0.0, 0.0, 1.0),
              lay("Me", 1, 0, 1), lay("Mw", -1, 0, 1), lay("Mn", 0, 1, 1), lay("Ms", 0, -1, 1),
              _C("d.junction", "U", 0.0, 0.0, 2.0), lay("Ue", 1, 0, 2),
              _C("d.junction", "Dn", 0.0, 0.0, 0.0), lay("De", 1, 0, 0)]
    for i, far in enumerate(("Me", "Mw", "Mn", "Ms")):
        stack6.append(_C("d.segment", f"m{i}", "M", far))
    stack6 += [_C("d.segment", "u0", "U", "Ue"), _C("d.segment", "d0", "Dn", "De"),
               _C("d.segment", "R0", "Dn", "M"), _C("d.segment", "R1", "M", "U"),
               _C("blank_device", name="stack6", zones=["data"]),
               _C("set_degree_curve", "junction_cross", 4,
                  [{"us": 120.0, "quanta": 3.0, "table": "qccdsim_jones", "source": "2004.04706",
                    "label": "four-way junction crossing"}])]

    # a riser that leans, and one that skips a layer: both break R21, each in its own words
    lean = [_C("DeviceBuilder", "explicit"),
            lay("a0", 0, 0, 0), lay("a1", 1, 0, 0), lay("b0", 0.5, 0, 1), lay("b1", 1.5, 0, 1),
            lay("c0", 0, 0, 2), lay("c1", 1, 0, 2),
            _C("d.segment", "ea", "a0", "a1"), _C("d.segment", "eb", "b0", "b1"),
            _C("d.segment", "ec", "c0", "c1"),
            _C("d.segment", "lean", "a0", "b0"), _C("d.segment", "skip", "a1", "c1"),
            _C("blank_device", name="lean", zones=["data"])]

    # one layer over another: a node of the upper layer stands over the MIDDLE of a rail of
    # the lower, and a rail of the upper runs across a rail of the lower -- neither is a
    # fault, because they are in different planes; the crossing INSIDE the upper layer is
    over = [_C("DeviceBuilder", "explicit"),
            lay("p0", 0, 0, 0), lay("p1", 4, 0, 0),
            lay("q0", 2, 0, 1), lay("q1", 2, 2, 1), lay("q2", 1, 1, 1), lay("q3", 3, 1, 1),
            lay("q4", 2, -2, 1),
            _C("d.segment", "low", "p0", "p1"),
            _C("d.segment", "up0", "q0", "q1"), _C("d.segment", "up1", "q2", "q3"),
            _C("d.segment", "up2", "q0", "q4"),
            _C("blank_device", name="over", zones=["data"])]
    return [("star7", star), ("cross", cross), ("onrail", on_rail), ("hex6", hex6),
            ("stack6", stack6), ("lean", lean), ("over", over)]


def _lint_cases() -> list[dict]:
    """Layer L7: the editor's only state-free legality checks.

    Compare the whole ENUMERATION, not the verdict.  Reporting one violation where Python
    reports 28 still says "illegal", so a verdict-only comparison calls that agreement --
    and that exact drift is live today (R11 is emitted per junction NODE by Python and
    deduped by DEGREE in the mirror).

    TWO ORACLES PER CASE, because there are now two state-free families: R11's structural
    half (`architecture_violations`) and the geometry rules R19/R20/R21
    (`geometry_violations`).  They are kept apart on both sides -- one function each, one
    enumeration each -- so a mirror that folded the second into the first would fail here
    rather than silently double-count R11.
    """
    from qccd.verify.rules import architecture_violations

    out = []
    for f in ARCH_FILES:
        arch = load(f)
        base = _calls_of(arch)
        viol = architecture_violations(arch)
        out.append({
            "name": f"lint:{arch.name}",
            "calls": base,
            "violations": [{"rule": v.rule, "message": v.message} for v in viol],
            "geometry": _geom(arch),
        })

        # THE GEOMETRY HALF NEEDS A BROKEN DRAWING, and a drag is how the editor makes
        # one: two sites moved off the lattice produce sub-60 forks, crossed rails and
        # nodes sitting on rails they do not end at, all at the default budget.  A budget
        # edit breaks the same rules from the other direction -- the limits, not the
        # drawing -- and is the only way R19 fires on a shipped architecture at all.
        sites = [n.id for n in arch.device.nodes.values() if n.kind == "site"]
        geom_edits = {
            "budget": [_P("set_budget", max_junction_degree=2, min_rail_angle_deg=100.5)],
            "drag": ([_P("move_site", sites[3], 1.5, 3.25),
                      _P("move_site", sites[5], -2.0, 0.5)] if len(sites) > 6 else []),
        }
        for kind, edits in geom_edits.items():
            if not edits:
                continue
            try:
                m = _replay(base, edits)
            except Exception:                          # noqa: BLE001
                continue
            out.append({
                "name": f"lint:{arch.name}:{kind}",
                "calls": base + edits,
                "violations": [{"rule": v.rule, "message": v.message}
                               for v in architecture_violations(m.arch)],
                "geometry": _geom(m.arch),
            })

        # A HEALTHY architecture lints clean on both sides, so comparing only those is
        # vacuous agreement -- two empty lists.  The drift this bucket exists to catch
        # only appears once something is actually WRONG, so break each architecture in a
        # way the editor can genuinely produce and compare the full enumeration there.
        # Dropping the junction_cross degree curve makes every junction unpriceable, which
        # is exactly the R11 structural check.
        broken = [c for c in base
                  if not (c.get("method") == "set_degree_curve"
                          and c.get("args", [None])[0] == "junction_cross")]
        if len(broken) != len(base):
            try:
                m = _replay(broken)
            except Exception:                          # noqa: BLE001
                continue
            bviol = architecture_violations(m.arch)
            out.append({
                "name": f"lint:{arch.name}:no-junction-curve",
                "calls": broken,
                "violations": [{"rule": v.rule, "message": v.message} for v in bviol],
                "geometry": _geom(m.arch),
            })

    for name, calls in _geometry_shapes():
        m = _replay(calls)
        out.append({
            "name": f"lint:hand:{name}",
            "calls": calls,
            "violations": [{"rule": v.rule, "message": v.message}
                           for v in architecture_violations(m.arch)],
            "geometry": _geom(m.arch),
        })
    return out


# --------------------------------------------------------------------- build cases


#: The six named generators, so `DeviceBuilder("<gen>")` is exercised with a REAL name and
#: not only with the "explicit" default.  Measured: with only the fuzz corpus, planting
#: `args[0] === undefined ? 'explicit' : String(args[0])` -> `'explicit'` scored ZERO
#: divergences, because the fuzzer always named "explicit".  A corpus that never varies an
#: argument cannot test what reading it is for.
_GEN_NAMES = ("ring", "grid", "chain", "ladder", "racetrack", "dual_loop")

#: The zone types `DEFAULT_TEMPLATE` declares.  A device sealed with `from_device` takes
#: the template's zone types wholesale -- there is no `zones=` parameter -- so a fuzz
#: device that invents a zone name would be refused for a reason the fuzzer did not intend.
_TMPL_ZONES = ("data", "trap", "load")

N_BUILD_FUZZ = int(os.environ.get("QCCD_BUILD_FUZZ", "400"))

#: The twenty one-gesture mistakes a design tool actually produces.  Every one of these was
#: measured to be ACCEPTED by the browser and REFUSED by Python before the seal guard
#: landed; this is the only family that can ever see a missing refusal.
_BAD_FAMILIES = (
    "bad_node_id", "bad_seg_id", "dup_node_id", "dup_seg_id", "dangling_end",
    "loop_shuffle", "loop_unknown_node", "loop_kind", "self_loop", "parallel_seg",
    "neg_capacity", "zero_seg_capacity", "junction_zone", "junction_capacity",
    "no_zone_no_capacity", "bad_generator", "bad_name", "one_node_loop",
    "unknown_loop_ref", "loop_repeat",
)


def _C(m, *a, **k):
    return {"method": m, "args": list(a), "kwargs": dict(k)}


def _B(gen="explicit", **p):
    return _C("DeviceBuilder", gen, **p)


def _hand_build_shapes() -> list[tuple[str, list]]:
    """One named shape per STRUCTURAL IDEA, plus every default an optional argument has.

    The default-argument family is not decoration.  On the fuzz corpus alone, planting
    `d.loop`'s `closed` default and `DeviceBuilder`'s generator both scored 0 divergences,
    because the fuzzer always passed `closed=` explicitly and always named "explicit".
    Nine hand cases took them to 1 and 6.
    """
    out: list[tuple[str, list]] = []

    def case(name, calls):
        out.append((name, calls))

    case("one-site", [_B(), _C("d.site", "S0", 0.0, 0.0, zone="data"),
                      _C("blank_device", name="one", zones=["data"])])
    case("one-junction", [_B(), _C("d.junction", "J0", 0.0, 0.0),
                          _C("blank_device", name="onej")])
    case("two-site-path", [_B(), _C("d.site", "S0", 0.0, 0.0, zone="data"),
                           _C("d.site", "S1", 1.0, 0.0, zone="data"),
                           _C("d.segment", "E0", "S0", "S1", loop="L0", length=1.0),
                           _C("d.loop", "L0", ["S0", "S1"], closed=False, kind="path"),
                           _C("blank_device", name="chain2",
                              zones={"data": {"capacity": 2}})])
    case("three-site-path", [_B(), _C("d.site", "S0", 0.0, 0.0, zone="data"),
                             _C("d.site", "S1", 1.0, 0.0, zone="data"),
                             _C("d.site", "S2", 2.0, 0.0, zone="data"),
                             _C("d.segment", "E0", "S0", "S1", loop="L0"),
                             _C("d.segment", "E1", "S1", "S2", loop="L0"),
                             _C("d.loop", "L0", ["S0", "S1", "S2"], closed=False,
                                kind="path"),
                             _C("blank_device", name="chain3", zones=["data"])])
    tri = [_B(), _C("d.site", "A", 0.0, 0.0, zone="data"),
           _C("d.site", "Bb", 1.0, 0.0, zone="data"),
           _C("d.site", "Cc", 0.5, 1.0, zone="data"),
           _C("d.segment", "E0", "A", "Bb", loop="L0"),
           _C("d.segment", "E1", "Bb", "Cc", loop="L0"),
           _C("d.segment", "E2", "Cc", "A", loop="L0")]
    case("triangle-ring", tri + [_C("d.loop", "L0", ["A", "Bb", "Cc"], closed=True,
                                    kind="ring"),
                                 _C("blank_device", name="tri", zones=["data"])])
    # `closed` and `kind` OMITTED: the defaults are True and "ring" and nothing else in
    # the corpus leaves them out.
    case("default-closed-triangle", tri + [_C("d.loop", "L0", ["A", "Bb", "Cc"]),
                                           _C("blank_device", name="tridef",
                                              zones=["data"])])
    case("default-kind-two-node",
         [_B(), _C("d.site", "A", 0.0, 0.0, zone="data"),
          _C("d.site", "Bb", 1.0, 0.0, zone="data"),
          _C("d.segment", "E0", "A", "Bb", loop="L0"),
          _C("d.loop", "L0", ["A", "Bb"], closed=False),
          _C("blank_device", name="kdef", zones=["data"])])

    sq = [_B()]
    for i, (x, y) in enumerate([(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]):
        sq.append(_C("d.site", "S%d" % i, x, y, zone="data"))
    for i in range(4):
        sq.append(_C("d.segment", "E%d" % i, "S%d" % i, "S%d" % ((i + 1) % 4), loop="L0"))
    sq.append(_C("d.loop", "L0", ["S0", "S1", "S2", "S3"], closed=True, kind="ring"))
    case("square-ring", sq + [_C("blank_device", name="sq", zones=["data"])])
    case("square-ring-inferred-zones", sq + [_C("blank_device", name="sqi")])

    case("ring-with-junction",
         [_B(), _C("d.junction", "J0", 0.0, 0.0),
          _C("d.site", "S1", 1.0, 0.0, zone="data"),
          _C("d.site", "S2", 1.0, 1.0, zone="data"),
          _C("d.site", "S3", 0.0, 1.0, zone="data"),
          _C("d.segment", "E0", "J0", "S1", loop="L0"),
          _C("d.segment", "E1", "S1", "S2", loop="L0"),
          _C("d.segment", "E2", "S2", "S3", loop="L0"),
          _C("d.segment", "E3", "S3", "J0", loop="L0"),
          _C("d.loop", "L0", ["J0", "S1", "S2", "S3"], closed=True, kind="ring"),
          _C("blank_device", name="ringj", zones=["data"])])
    case("two-islands",
         [_B(), _C("d.site", "A", 0.0, 0.0, zone="data"),
          _C("d.site", "Bb", 1.0, 0.0, zone="data"),
          _C("d.site", "Cc", 5.0, 0.0, zone="data"),
          _C("d.site", "Dd", 6.0, 0.0, zone="data"),
          _C("d.segment", "E0", "A", "Bb"), _C("d.segment", "E1", "Cc", "Dd"),
          _C("blank_device", name="islands", zones=["data"])])
    case("spur-off-ring",
         sq + [_C("d.site", "SP", 2.0, 0.5, zone="ancilla"),
               _C("d.segment", "SPUR", "S1", "SP", labels=["spur"]),
               _C("blank_device", name="spur",
                  zones={"data": {"capacity": 1}, "ancilla": {"capacity": 4}})])
    case("figure-eight-shared-node",
         [_B(),
          _C("d.site", "A", 0.0, 0.0, zone="data"),
          _C("d.site", "Bb", 1.0, 0.0, zone="data"),
          _C("d.site", "Cc", 2.0, 0.0, zone="data"),
          _C("d.site", "Dd", 1.0, 1.0, zone="data"),
          _C("d.site", "Ee", 1.0, -1.0, zone="data"),
          _C("d.segment", "E0", "A", "Bb", loop="L0"),
          _C("d.segment", "E1", "Bb", "Dd", loop="L0"),
          _C("d.segment", "E2", "Dd", "A", loop="L0"),
          _C("d.segment", "E3", "Bb", "Cc", loop="L1"),
          _C("d.segment", "E4", "Cc", "Ee", loop="L1"),
          _C("d.segment", "E5", "Ee", "Bb", loop="L1"),
          _C("d.loop", "L0", ["A", "Bb", "Dd"], closed=True, kind="ring"),
          _C("d.loop", "L1", ["Bb", "Cc", "Ee"], closed=True, kind="ring"),
          _C("blank_device", name="fig8", zones=["data"])])

    lad = [_B()]
    for i in range(3):
        lad.append(_C("d.site", "T%d" % i, float(i), 0.0, zone="data"))
    for i in range(3):
        lad.append(_C("d.site", "Bo%d" % i, float(i), 1.0, zone="data"))
    for i in range(2):
        lad.append(_C("d.segment", "TE%d" % i, "T%d" % i, "T%d" % (i + 1), loop="LT"))
        lad.append(_C("d.segment", "BE%d" % i, "Bo%d" % i, "Bo%d" % (i + 1), loop="LB"))
    for i in range(3):
        lad.append(_C("d.segment", "R%d" % i, "T%d" % i, "Bo%d" % i, labels=["rung"]))
    lad.append(_C("d.loop", "LT", ["T0", "T1", "T2"], closed=False, kind="path"))
    lad.append(_C("d.loop", "LB", ["Bo0", "Bo1", "Bo2"], closed=False, kind="path"))
    case("ladder-2x3", lad + [_C("blank_device", name="lad", zones=["data"])])

    case("explicit-capacities",
         [_B(), _C("d.site", "S0", 0.0, 0.0, zone="data", capacity=8),
          _C("d.site", "S1", 1.0, 0.0, zone="data"),
          _C("d.segment", "E0", "S0", "S1"),
          _C("blank_device", name="caps", zones={"data": {"capacity": 2}})])
    # capacity=0 means INHERIT, not "explicitly zero" -- `capacity_explicit=bool(capacity)`
    case("capacity-zero-explicit-kw",
         [_B(), _C("d.site", "S0", 0.0, 0.0, zone="data", capacity=0),
          _C("d.site", "S1", 1.0, 0.0, zone="data"),
          _C("d.segment", "E0", "S0", "S1"),
          _C("blank_device", name="capz", zones={"data": {"capacity": 3}})])
    # capacity OMITTED entirely -- the default is 0, i.e. inherit
    case("capacity-omitted",
         [_B(), _C("d.site", "S0", 0.0, 0.0, zone="data"),
          _C("d.site", "S1", 1.0, 0.0, zone="data"),
          _C("d.segment", "E0", "S0", "S1"),
          _C("blank_device", name="capo", zones={"data": {"capacity": 7}})])
    case("labels-and-lengths",
         [_B(), _C("d.site", "S0", 0.0, 0.0, zone="data", labels=["rail", "hot"]),
          _C("d.site", "S1", 3.5, 0.0, zone="data"),
          _C("d.segment", "E0", "S0", "S1", length=3.5, capacity=2, labels=["long"]),
          _C("blank_device", name="lab", zones=["data"])])
    case("loop-note",
         [_B(), _C("d.site", "A", 0.0, 0.0, zone="data"),
          _C("d.site", "Bb", 1.0, 0.0, zone="data"),
          _C("d.segment", "E0", "A", "Bb", loop="L0"),
          _C("d.loop", "L0", ["A", "Bb"], closed=False, kind="path", note="the only rail"),
          _C("blank_device", name="ln", zones=["data"])])
    case("builder-params-provenance",
         [_B("explicit", straight=20, note="hand"),
          _C("d.site", "S0", 0.0, 0.0, zone="data"),
          _C("blank_device", name="prov", zones=["data"])])
    for g in _GEN_NAMES:
        case("named-generator-" + g,
             [_B(g), _C("d.site", "S0", 0.0, 0.0, zone="data"),
              _C("d.site", "S1", 1.0, 0.0, zone="data"),
              _C("d.segment", "E0", "S0", "S1"),
              _C("blank_device", name="gen_" + g, zones=["data"])])
    case("multi-zone",
         [_B(), _C("d.site", "D0", 0.0, 0.0, zone="data"),
          _C("d.site", "A0", 1.0, 0.0, zone="ancilla"),
          _C("d.site", "L0s", 2.0, 0.0, zone="load"),
          _C("d.segment", "E0", "D0", "A0"), _C("d.segment", "E1", "A0", "L0s"),
          _C("blank_device", name="mz",
             zones={"data": {"capacity": 1}, "ancilla": {"capacity": 2},
                    "load": {"capacity": 16}})])
    case("negative-and-float-positions",
         [_B(), _C("d.site", "S0", -1.5, -2.25, zone="data"),
          _C("d.site", "S1", 0.0, -0.0, zone="data"),
          _C("d.segment", "E0", "S0", "S1", length=2.75),
          _C("blank_device", name="neg", zones=["data"])])
    case("zones-as-list",
         [_B(), _C("d.site", "S0", 0.0, 0.0, zone="data"),
          _C("blank_device", name="zl", zones=["data", "ancilla"])])
    case("build-then-retune",
         [_B(), _C("d.site", "S0", 0.0, 0.0, zone="data"),
          _C("d.site", "S1", 1.0, 0.0, zone="data"),
          _C("d.segment", "E0", "S0", "S1", loop="L0"),
          _C("d.loop", "L0", ["S0", "S1"], closed=False, kind="path"),
          _C("blank_device", name="rt", zones=["data"]),
          _C("set_zone", "data", capacity=4),
          _C("set_site_capacity", "S0", 9),
          _C("set_segment_length", "E0", 2.5),
          _C("move_site", "S1", 3.0, 0.5),
          _C("describe", "a hand built rail", source="test")])
    case("from_device-template",
         [_B(), _C("d.site", "S0", 0.0, 0.0, zone="data"),
          _C("d.site", "S1", 1.0, 0.0, zone="data"),
          _C("d.segment", "E0", "S0", "S1", loop="L0"),
          _C("d.loop", "L0", ["S0", "S1"], closed=False, kind="path"),
          _C("from_device", name="fd", template=DEFAULT_TEMPLATE)])
    case("from_device-default-template",
         [_B(), _C("d.site", "S0", 0.0, 0.0, zone="data"),
          _C("from_device", name="fdd")])
    case("rebuild-builder-twice",
         [_B(), _C("d.site", "S0", 0.0, 0.0, zone="data"),
          _B(), _C("d.site", "T0", 5.0, 5.0, zone="data"),
          _C("blank_device", name="second", zones=["data"])])
    case("seed-then-more-builder-then-seed-again",
         [_B(), _C("d.site", "S0", 0.0, 0.0, zone="data"),
          _C("blank_device", name="first", zones=["data"]),
          _C("d.site", "S1", 1.0, 0.0, zone="data"), _C("d.segment", "E0", "S0", "S1"),
          _C("blank_device", name="secnd", zones=["data"])])

    # -- the refusals a user WILL hit, by hand ------------------------------------
    case("FAIL-empty-device", [_B(), _C("blank_device", name="empty")])
    case("FAIL-blank_device-with-no-builder", [_C("blank_device", name="nobuilder")])
    case("FAIL-d.site-with-no-builder", [_C("d.site", "S0", 0.0, 0.0, zone="data")])
    case("FAIL-dup-node-id",
         [_B(), _C("d.site", "S0", 0.0, 0.0, zone="data"),
          _C("d.site", "S0", 5.0, 5.0, zone="data"),
          _C("d.segment", "E0", "S0", "S1"),
          _C("blank_device", name="dup", zones=["data"])])
    case("FAIL-dup-segment-id",
         [_B(), _C("d.site", "A", 0.0, 0.0, zone="data"),
          _C("d.site", "Bb", 1.0, 0.0, zone="data"),
          _C("d.site", "Cc", 2.0, 0.0, zone="data"),
          _C("d.segment", "E0", "A", "Bb"), _C("d.segment", "E0", "Bb", "Cc"),
          _C("d.loop", "L0", ["A", "Bb", "Cc"], closed=False, kind="path"),
          _C("blank_device", name="dups", zones=["data"])])
    case("FAIL-segment-unknown-node",
         [_B(), _C("d.site", "S0", 0.0, 0.0, zone="data"),
          _C("d.segment", "E0", "S0", "NOPE"),
          _C("blank_device", name="dangle", zones=["data"])])
    case("FAIL-loop-out-of-adjacency-order",
         [_B(), _C("d.site", "A", 0.0, 0.0, zone="data"),
          _C("d.site", "Bb", 1.0, 0.0, zone="data"),
          _C("d.site", "Cc", 2.0, 0.0, zone="data"),
          _C("d.segment", "E0", "A", "Bb"), _C("d.segment", "E1", "Bb", "Cc"),
          _C("d.loop", "L0", ["A", "Cc", "Bb"], closed=False, kind="path"),
          _C("blank_device", name="ord2", zones=["data"])])
    case("FAIL-unclosed-ring",
         [_B(), _C("d.site", "A", 0.0, 0.0, zone="data"),
          _C("d.site", "Bb", 1.0, 0.0, zone="data"),
          _C("d.site", "Cc", 2.0, 0.0, zone="data"),
          _C("d.segment", "E0", "A", "Bb"), _C("d.segment", "E1", "Bb", "Cc"),
          _C("d.loop", "L0", ["A", "Bb", "Cc"], closed=True, kind="ring"),
          _C("blank_device", name="unc", zones=["data"])])
    case("FAIL-loop-unknown-node",
         [_B(), _C("d.site", "A", 0.0, 0.0, zone="data"),
          _C("d.site", "Bb", 1.0, 0.0, zone="data"),
          _C("d.segment", "E0", "A", "Bb"),
          _C("d.loop", "L0", ["A", "Bb", "ZZ"], closed=False, kind="path"),
          _C("blank_device", name="lun", zones=["data"])])
    case("FAIL-one-node-loop",
         [_B(), _C("d.site", "A", 0.0, 0.0, zone="data"),
          _C("d.loop", "L0", ["A"], closed=False, kind="path"),
          _C("blank_device", name="l1", zones=["data"])])
    case("FAIL-loop-kind-chain",
         [_B(), _C("d.site", "A", 0.0, 0.0, zone="data"),
          _C("d.site", "Bb", 1.0, 0.0, zone="data"),
          _C("d.segment", "E0", "A", "Bb", loop="L0"),
          _C("d.loop", "L0", ["A", "Bb"], closed=False, kind="chain"),
          _C("blank_device", name="lk", zones=["data"])])
    case("FAIL-loop-repeats-node",
         [_B(), _C("d.site", "A", 0.0, 0.0, zone="data"),
          _C("d.site", "Bb", 1.0, 0.0, zone="data"),
          _C("d.segment", "E0", "A", "Bb", loop="L0"),
          _C("d.loop", "L0", ["A", "Bb", "A"], closed=False, kind="path"),
          _C("blank_device", name="lr", zones=["data"])])
    case("FAIL-segment-unknown-loop",
         [_B(), _C("d.site", "A", 0.0, 0.0, zone="data"),
          _C("d.site", "Bb", 1.0, 0.0, zone="data"),
          _C("d.segment", "E0", "A", "Bb", loop="LX"),
          _C("blank_device", name="sl", zones=["data"])])
    case("FAIL-parallel-segments",
         [_B(), _C("d.site", "A", 0.0, 0.0, zone="data"),
          _C("d.site", "Bb", 1.0, 0.0, zone="data"),
          _C("d.segment", "E0", "A", "Bb"), _C("d.segment", "E1", "Bb", "A"),
          _C("blank_device", name="par", zones=["data"])])
    case("FAIL-self-loop-segment",
         [_B(), _C("d.site", "A", 0.0, 0.0, zone="data"),
          _C("d.segment", "E0", "A", "A"),
          _C("blank_device", name="self", zones=["data"])])
    case("FAIL-site-no-zone-no-capacity",
         [_B(), _C("d.site", "S0", 0.0, 0.0), _C("blank_device", name="nz")])
    case("FAIL-zone-not-declared",
         [_B(), _C("d.site", "S0", 0.0, 0.0, zone="data", capacity=2),
          _C("blank_device", name="zn", zones=["ancilla"])])
    case("FAIL-zone-not-declared-from_device",
         [_B(), _C("d.site", "S0", 0.0, 0.0, zone="qubit_farm", capacity=2),
          _C("from_device", name="zf", template=DEFAULT_TEMPLATE)])
    case("FAIL-bad-node-id",
         [_B(), _C("d.site", "0S", 0.0, 0.0, zone="data"),
          _C("blank_device", name="bid", zones=["data"])])
    case("FAIL-bad-segment-id",
         [_B(), _C("d.site", "A", 0.0, 0.0, zone="data"),
          _C("d.site", "Bb", 1.0, 0.0, zone="data"),
          _C("d.segment", "E0+x", "A", "Bb"),
          _C("blank_device", name="bsid", zones=["data"])])
    case("FAIL-bad-machine-name",
         [_B(), _C("d.site", "A", 0.0, 0.0, zone="data"),
          _C("blank_device", name="my device", zones=["data"])])
    case("FAIL-junction-with-capacity",
         [_B(), _C("d.junction", "J0", 0.0, 0.0, capacity=4),
          _C("blank_device", name="jc")])
    case("FAIL-junction-with-zone",
         [_B(), _C("d.junction", "J0", 0.0, 0.0, zone="data"),
          _C("blank_device", name="jz", zones=["data"])])
    case("FAIL-generator-not-in-enum",
         [_B("mygen"), _C("d.site", "S0", 0.0, 0.0, zone="data"),
          _C("blank_device", name="gen", zones=["data"])])
    # A THIRD COORDINATE IS A LAYER (docs/PLAN-3d.md).  It used to be refused on both
    # sides, in the same words; it is now accepted on both, and what is refused is a
    # fourth coordinate, a machine that mixes two and three, and a loop through two layers.
    case("layered-position",
         [_B(), _C("d.site", "S0", 0.0, 0.0, 3.0, zone="data"),
          _C("blank_device", name="d3", zones=["data"])])
    case("layered-two-layers-and-a-riser",
         [_B(), _C("d.site", "A0", 0.0, 0.0, 0.0, zone="data"),
          _C("d.junction", "AJ", 1.0, 0.0, 0.0),
          _C("d.site", "A1", 2.0, 0.0, 0.0, zone="data"),
          _C("d.junction", "BJ", 1.0, 0.0, 1.0),
          _C("d.site", "B0", 1.0, 1.0, 1.0, zone="data"),
          _C("d.segment", "E0", "A0", "AJ"), _C("d.segment", "E1", "AJ", "A1"),
          _C("d.segment", "E2", "BJ", "B0"), _C("d.segment", "R0", "AJ", "BJ", labels=["riser"]),
          _C("blank_device", name="two", zones=["data"])])
    case("FAIL-4d-position",
         [_B(), _C("d.site", "S0", 0.0, 0.0, 3.0, 4.0, zone="data"),
          _C("blank_device", name="d4", zones=["data"])])
    case("FAIL-mixed-dimensions",
         [_B(), _C("d.site", "S0", 0.0, 0.0, 1.0, zone="data"),
          _C("d.site", "S1", 1.0, 0.0, zone="data"),
          _C("d.segment", "E0", "S0", "S1"),
          _C("blank_device", name="mix", zones=["data"])])
    case("FAIL-loop-through-two-layers",
         [_B(), _C("d.site", "A", 0.0, 0.0, 0.0, zone="data"),
          _C("d.site", "Bb", 1.0, 0.0, 0.0, zone="data"),
          _C("d.site", "Cc", 1.0, 0.0, 1.0, zone="data"),
          _C("d.segment", "E0", "A", "Bb"), _C("d.segment", "E1", "Bb", "Cc"),
          _C("d.loop", "L0", ["A", "Bb", "Cc"], closed=False, kind="path"),
          _C("blank_device", name="lz", zones=["data"])])
    case("FAIL-1d-position",
         [_B(), _C("d.site", "S0", 0.0, zone="data"),
          _C("blank_device", name="d1", zones=["data"])])
    case("FAIL-negative-capacity",
         [_B(), _C("d.site", "S0", 0.0, 0.0, zone="data", capacity=-2),
          _C("blank_device", name="negc", zones=["data"])])
    case("FAIL-zero-capacity-segment",
         [_B(), _C("d.site", "A", 0.0, 0.0, zone="data"),
          _C("d.site", "Bb", 1.0, 0.0, zone="data"),
          _C("d.segment", "E0", "A", "Bb", capacity=0),
          _C("blank_device", name="zcap", zones=["data"])])
    case("FAIL-mutate-before-seed",
         [_B(), _C("d.site", "S0", 0.0, 0.0, zone="data"),
          _C("set_zone", "data", capacity=4)])
    case("FAIL-unknown-method", [_B(), _C("d.rail", "R0", 0.0, 0.0)])
    # accepted by BOTH, and worth pinning: the schema's segment length minimum is 0.0
    case("zero-length-segment",
         [_B(), _C("d.site", "A", 0.0, 0.0, zone="data"),
          _C("d.site", "Bb", 1.0, 0.0, zone="data"),
          _C("d.segment", "E0", "A", "Bb", length=0.0),
          _C("blank_device", name="zlen", zones=["data"])])
    return out


def _fuzz_build_shape(rng, i: int) -> list:
    """One random VALID device: a spanning tree, some chords, and a loop that is a walk.

    Valid BY CONSTRUCTION -- the loop is read off the tree so every consecutive pair has a
    real segment -- which is what makes the `bad:` family, which plants exactly one
    mutation into one of these, mean something.
    """
    n = rng.randint(1, 14)
    seal = rng.choice(("blank_device", "from_device"))
    zones = list(_TMPL_ZONES) if seal == "from_device" else \
        rng.sample(list(_TMPL_ZONES) + ["spine", "farm"], rng.randint(1, 3))
    calls = [_B(rng.choice(("explicit",) * 5 + _GEN_NAMES))]
    kinds, ids = [], []
    for k in range(n):
        nid = "N%d" % k
        ids.append(nid)
        junction = k > 0 and rng.random() < 0.20
        kinds.append("junction" if junction else "site")
        x = float(rng.randint(-6, 6))
        y = float(rng.randint(-6, 6)) + (0.5 if rng.random() < 0.3 else 0.0)
        kw: dict = {}
        if junction:
            if rng.random() < 0.3:
                kw["labels"] = ["j"]
            calls.append(_C("d.junction", nid, x + k * 0.001, y, **kw))
            continue
        kw["zone"] = rng.choice(zones)
        if rng.random() < 0.35:
            kw["capacity"] = rng.randint(1, 9)
        if rng.random() < 0.25:
            kw["labels"] = ["z%d" % rng.randint(0, 3)]
        calls.append(_C("d.site", nid, x + k * 0.001, y, **kw))
    # a spanning tree: node k attaches to a uniformly chosen earlier node
    parent = {}
    edges = []
    for k in range(1, n):
        j = rng.randrange(k)
        parent[ids[k]] = ids[j]
        edges.append((ids[k], ids[j]))
    pairs = {frozenset(e) for e in edges}
    for _ in range(rng.randint(0, 3)):
        if n < 3:
            break
        a, b = rng.sample(ids, 2)
        if frozenset((a, b)) in pairs:
            continue
        pairs.add(frozenset((a, b)))
        edges.append((a, b))
    # the loop: the tree path from the deepest node up to the root, which is a real walk
    loop_nodes: list[str] = []
    if n >= 2:
        cur = ids[n - 1]
        while cur is not None:
            loop_nodes.append(cur)
            cur = parent.get(cur)
        loop_nodes = loop_nodes[:rng.randint(2, len(loop_nodes))]
    loop_id = "L0" if loop_nodes else None
    on_loop = set()
    if loop_id:
        for a, b in zip(loop_nodes, loop_nodes[1:]):
            on_loop.add(frozenset((a, b)))
    for e, (a, b) in enumerate(edges):
        kw = {}
        if loop_id and frozenset((a, b)) in on_loop:
            kw["loop"] = loop_id
        if rng.random() < 0.4:
            kw["length"] = round(rng.uniform(0.25, 4.0), 6)
        if rng.random() < 0.2:
            kw["capacity"] = rng.randint(1, 4)
        if rng.random() < 0.2:
            kw["labels"] = ["e"]
        calls.append(_C("d.segment", "X%d" % e, a, b, **kw))
    if loop_id:
        kw = {"closed": False, "kind": "path"}
        if rng.random() < 0.25:
            kw["note"] = "fuzz %d" % i
        calls.append(_C("d.loop", loop_id, loop_nodes, **kw))
    if seal == "from_device":
        calls.append(_C("from_device", name="fz%d" % i, template=DEFAULT_TEMPLATE))
    else:
        zb = {z: {"capacity": rng.randint(1, 6)} for z in zones}
        calls.append(_C("blank_device", name="fz%d" % i,
                        **({"zones": zb} if rng.random() < 0.7 else {})))
    return calls


def _plant_bad(rng, calls: list, family: str) -> list | None:
    """Exactly one mutation, of one named family, into an otherwise valid shape."""
    out = [copy.deepcopy(c) for c in calls]
    nodes = [c for c in out if c["method"] in ("d.site", "d.junction")]
    sites = [c for c in out if c["method"] == "d.site"]
    juncs = [c for c in out if c["method"] == "d.junction"]
    segs = [c for c in out if c["method"] == "d.segment"]
    loops = [c for c in out if c["method"] == "d.loop"]
    seed = out[-1]

    if family == "bad_node_id" and nodes:
        rng.choice(nodes)["args"][0] = "0" + str(rng.randint(0, 9))
    elif family == "bad_seg_id" and segs:
        rng.choice(segs)["args"][0] = "E+" + str(rng.randint(0, 9))
    elif family == "dup_node_id" and len(nodes) >= 2:
        a, b = rng.sample(nodes, 2)
        b["args"][0] = a["args"][0]
    elif family == "dup_seg_id" and len(segs) >= 2:
        a, b = rng.sample(segs, 2)
        b["args"][0] = a["args"][0]
    elif family == "dangling_end" and segs:
        rng.choice(segs)["args"][rng.choice((1, 2))] = "NOPE"
    elif family == "loop_shuffle" and loops and len(loops[0]["args"][1]) >= 3:
        ns = loops[0]["args"][1]
        ns[0], ns[-1] = ns[-1], ns[0]
    elif family == "loop_unknown_node" and loops:
        loops[0]["args"][1].append("ZZ")
    elif family == "loop_kind" and loops:
        loops[0]["kwargs"]["kind"] = "chain"
    elif family == "self_loop" and segs:
        s = rng.choice(segs)
        s["args"][2] = s["args"][1]
    elif family == "parallel_seg" and segs:
        s = rng.choice(segs)
        out.insert(out.index(seed), _C("d.segment", "PAR", s["args"][2], s["args"][1]))
    elif family == "neg_capacity" and sites:
        rng.choice(sites)["kwargs"]["capacity"] = -rng.randint(1, 4)
    elif family == "zero_seg_capacity" and segs:
        rng.choice(segs)["kwargs"]["capacity"] = 0
    elif family == "junction_zone" and juncs:
        rng.choice(juncs)["kwargs"]["zone"] = "data"
    elif family == "junction_capacity" and juncs:
        rng.choice(juncs)["kwargs"]["capacity"] = 3
    elif family == "no_zone_no_capacity" and sites:
        s = rng.choice(sites)
        s["kwargs"].pop("zone", None)
        s["kwargs"].pop("capacity", None)
    elif family == "bad_generator":
        out[0]["args"] = ["mygen"]
    elif family == "bad_name":
        seed["kwargs"]["name"] = "my device"
    elif family == "one_node_loop" and loops:
        loops[0]["args"][1] = loops[0]["args"][1][:1]
    elif family == "unknown_loop_ref" and segs:
        rng.choice(segs)["kwargs"]["loop"] = "LX"
    elif family == "loop_repeat" and loops and loops[0]["args"][1]:
        loops[0]["args"][1].append(loops[0]["args"][1][0])
    else:
        return None
    return out


def _build_cases(rng) -> list[dict]:
    """Layer L8: the eight from-scratch builder verbs, under parity for the first time.

    Three families, and the third is the point.  `hand:` and `fuzz:` are devices Python
    ACCEPTS, and the browser already reproduced all 409 of them byte for byte -- so on
    their own this bucket would read as a clean pass over a surface with no checks in it
    at all.  `bad:` is 400 devices Python REFUSES, of which the browser built 400 before
    the seal guard landed.  A bucket that only compared accepted documents cannot see a
    missing refusal, and a missing refusal is how an unloadable file leaves the page.
    """
    cases: list[dict] = []
    for name, calls in _hand_build_shapes():
        cases.append({"name": "hand:" + name, "calls": calls})
    valid: list[list] = []
    for i in range(N_BUILD_FUZZ):
        calls = _fuzz_build_shape(rng, i)
        cases.append({"name": "fuzz:%d" % i, "calls": calls})
        valid.append(calls)
    per = max(1, N_BUILD_FUZZ // len(_BAD_FAMILIES))
    k = 0
    for family in _BAD_FAMILIES:
        made = 0
        tries = 0
        while made < per and tries < per * 12:
            tries += 1
            # rename BEFORE planting: the `bad_name` family plants an illegal machine
            # name, and renaming afterwards would silently repair it -- which is exactly
            # how a mutation family goes quietly vacuous.
            base = copy.deepcopy(valid[rng.randrange(len(valid))])
            base[-1]["kwargs"]["name"] = "bd%d" % k
            planted = _plant_bad(rng, base, family)
            if planted is None:
                continue
            cases.append({"name": "bad:%s:%d" % (family, made), "calls": planted})
            made += 1
            k += 1

    out = []
    for c in cases:
        rec = {"name": c["name"],
               "calls": json.loads(json.dumps(c["calls"]))}
        try:
            m = apply_program(rec["calls"])
            rec["doc"] = json.loads(json.dumps(m.arch.to_json(expanded=True)))
            rec["error"] = None
        except EditError as exc:
            rec["doc"] = None
            rec["error"] = {"code": exc.code, "method": exc.method,
                            "index": exc.index, "message": str(exc)}
        except Exception as exc:                       # noqa: BLE001
            rec["doc"] = None
            rec["error"] = {"code": type(exc).__name__, "method": "?",
                            "index": None, "message": str(exc)}
        out.append(rec)
    return out


# ---------------------------------------------------------------------- rule cases


#: Single-field architecture edits a designer makes in the existing forms, and the rule
#: each one is supposed to trip.  MEASURED yields on ring144_24v x deck:
#:   cap1     -> R1 = 1728        nogate  -> R6 = 864
#:   nocool   -> 0                segcap1 -> 0            bigchain -> 0
#: The zero rows are not filler: they are what proves the mirror does not INVENT a
#: violation, which is the other half of the same honesty claim.
_RULE_MUTATIONS = ("clean", "cap1", "nogate", "nocool", "segcap1", "bigchain")


def _mutate_arch(arch, kind):
    """Return call records that rebuild `arch` with one field changed."""
    calls = _calls_of(arch)
    if kind == "clean":
        return calls
    zones = sorted(arch.zone_types)
    sites = [n.id for n in arch.device.nodes.values() if n.kind == "site"]
    segs = [s.id for s in arch.device.segments.values()]
    extra = []
    if kind == "cap1":
        extra += [{"method": "set_zone", "args": [z], "kwargs": {"capacity": 1}}
                  for z in zones]
        extra += [{"method": "set_site_capacity", "args": [s, 1], "kwargs": {}}
                  for s in sites]
    elif kind == "nogate":
        extra += [{"method": "set_zone", "args": [z], "kwargs": {"gate": False}}
                  for z in zones]
    elif kind == "nocool":
        extra += [{"method": "set_zone", "args": [z], "kwargs": {"cool": False}}
                  for z in zones]
    elif kind == "segcap1":
        extra += [{"method": "set_segment_length", "args": [s, 1.0], "kwargs": {}}
                  for s in segs[:1]]
    elif kind == "bigchain":
        extra += [{"method": "set_zone", "args": [z], "kwargs": {"capacity": 40}}
                  for z in zones]
        extra += [{"method": "set_site_capacity", "args": [s, 40], "kwargs": {}}
                  for s in sites]
    return calls + extra


def _rule_hand_cases() -> list[dict]:
    """Four programmes written to FAIL, so the bucket cannot pass by comparing two empty
    lists.

    The shipped corpus trips R1 and R6 under an architecture edit and nothing else, so
    without these R7's quanta phase -- the one place a mirror can be wrong by exactly one
    cycle's background heating and stay invisible in every total -- would have no case at
    all.  Each is a real refusal with a real number: the worked example reaches a 2Q gate
    at n-bar 15.414 against a 1.0 budget.
    """
    from qccd.api import Machine

    out = []

    def case(name, mutate, build, seed=None):
        m = seed() if seed else Machine.ring(width=12, height=2, verticals=2,
                                             name="mini_ring", template=DEFAULT_TEMPLATE)
        calls = _calls_of(m.arch) + list(mutate)
        arch = _replay(calls).arch
        mm = Machine(arch)
        p = mm.program("hand", provenance="off")
        build(p)
        model = corrected_model("qccdsim_jones")
        rep = verify(p.build(), arch, model)
        vm = build_view_model(arch, p.build(), rep.result, model, include_listing=False,
                              include_control=False, provenance="off")
        out.append({
            "name": f"rules:hand:{name}",
            "calls": calls,
            "frames": vm["program"]["frames"],
            "loops": vm["arch"]["loops"],
            "classes": vm["classes"],
            "physics": vm["physics"],
            "model": vm["model"],
            "zone_types": vm["arch"]["zone_types"],
            "max_simd": vm["program"]["max_simd_classes"],
            "models_heating": bool(model.models_heating),
            "browser_set": list(BROWSER_SET),
            "python": {r: n for r, n in rep.rules.by_rule().items() if r in BROWSER_SET},
            "messages": sorted(v.message for v in rep.rules.violations
                               if v.rule in BROWSER_SET),
        })

    # R7: a gate reached at n-bar 15.414 against ms_gate.max_quanta = 1.0
    def r7(p):
        p.init({"d0": "S3", "d1": "S6", "a0": "A0"})
        p.rotate(-3)
        p.simd("dock", [["d0", "S0", "A0", ["V0"]]])
        p.gate("MS", [["d0", "a0"]], sites=["A0"])
        p.cool()
        p.measure(["d0", "a0"])
    case("r7-hot-gate", [], r7)

    # the same programme with a cool BEFORE the gate: R7 must go silent, which is what
    # proves the rule is reading state and not the shape of the programme
    def r7ok(p):
        p.init({"d0": "S3", "d1": "S6", "a0": "A0"})
        p.rotate(-3)
        p.simd("dock", [["d0", "S0", "A0", ["V0"]]])
        p.cool()
        p.gate("MS", [["d0", "a0"]], sites=["A0"])
        p.measure(["d0", "a0"])
    case("r7-cooled-gate", [], r7ok)

    # R6: a gate on a zone whose `gate` flag is off
    def r6(p):
        p.init({"d0": "S0", "d1": "S1"})
        p.gate("MS", [["d0", "d1"]], sites=["S0"])
    case("r6-gate-off",
         [{"method": "set_zone", "args": ["data"], "kwargs": {"gate": False}},
          {"method": "set_zone", "args": ["ancilla"], "kwargs": {"gate": False}}], r6)

    # R6b + R12: two pairs in one trap, and a pair that is not co-located
    def r6b(p):
        p.init({"d0": "S0", "d1": "S1", "a0": "A0"})
        p.gate("MS", [["d0", "d1"]], sites=["S0"])
    case("r6b-not-colocated", [], r6b)

    # A BACKGROUND COOLING (docs/tsir.md) on a machine that declares none: R6 on the cooling,
    # and R4b on the step that enters the site being cooled and on the gate that reaches the
    # ion being cooled -- the three sentences the replay's account of the cooling carries
    def bg(p):
        p.init({"d0": "S3", "d1": "S6", "a0": "A0"})
        p.cool(["a0"], background=True)
        p.rotate(-3)
        p.simd("dock", [["d0", "S0", "A0", ["V0"]]])
        p.gate("MS", [["d0", "a0"]], sites=["A0"])
        p.cool(["d1"])
        p.barrier()
        p.measure(["d0", "a0"])
    case("background-cool-undeclared-and-reached", [], bg)

    # ...the same on a machine whose traps declare it: R6 goes silent, R4b stays
    case("background-cool-declared-and-reached",
         [{"method": "set_zone", "args": ["trap"], "kwargs": {"background_cool": True}},
          {"method": "set_zone", "args": ["data"], "kwargs": {"background_cool": True}}], bg)

    # ...kept clear of, and closed: nothing to say; and one no barrier closes: R4b says so
    def bg_clean(p):
        p.init({"d0": "S3", "d1": "S6", "a0": "A0"})
        p.cool(["a0"], background=True)
        p.rotate(-2)
        p.barrier()
        p.rotate(-1)
        p.simd("dock", [["d0", "S0", "A0", ["V0"]]])
        p.gate("MS", [["d0", "a0"]], sites=["A0"])
        p.cool()
    case("background-cool-kept-clear",
         [{"method": "set_zone", "args": ["trap"], "kwargs": {"background_cool": True}}], bg_clean)

    def bg_unclosed(p):
        p.init({"d0": "S3", "d1": "S6", "a0": "A0"})
        p.cool(["a0"], background=True)
        p.rotate(-2)
    case("background-cool-never-closed",
         [{"method": "set_zone", "args": ["trap"], "kwargs": {"background_cool": True}}], bg_unclosed)

    # R7c: gates and no cooling anywhere
    def r7c(p):
        p.init({"d0": "A0", "a0": "A0"})
        p.gate("MS", [["d0", "a0"]], sites=["A0"])
    case("r7c-no-cooling", [], r7c)

    # R22: TWO IONS DOING DIFFERENT THINGS IN ONE CYCLE, which under broadcast control is
    # two waveforms and therefore two cycles.  Two spellings of the signature, because the
    # label is what the message prints and `hop_label`'s branches are separate code: one
    # ion travelling twice as far along the same named path, and a path hop beside a spur
    # hop.  (The lab-frame branch and a NEGATIVE path delta are already covered -- the
    # grid9x9 / deck_unit_cell walks produce `shuttle -x,-y` and ladder_2x72 `HB:-1`.)
    #
    # Deliberately NOT two ions driven in opposite directions on one loop: that also trips
    # `r4_drivable`, whose violations Python files under R4 and which the browser lists as
    # skipped rather than mirroring, so the case would fail on the R4 count for a reason
    # that has nothing to do with R22.
    def r22_farther(p):
        p.init({"d0": "S1", "d1": "S4"})
        p.simd("shuttle", [["d0", "S1", "S2", ["E1"]], ["d1", "S4", "S6", ["E4", "E5"]]])
    case("r22-one-ion-goes-twice-as-far", [], r22_farther)

    # BOTH spur directions, because `spur:inward` and `spur:outward` are two branches of
    # one ternary and a mirror that collapsed them would still print a plausible message
    def r22_spur(p):
        p.init({"d0": "S1", "a0": "S0"})
        p.simd("shuttle", [["d0", "S1", "S2", ["E1"]], ["a0", "S0", "A0", ["V0"]]])
        p.simd("shuttle", [["d0", "S2", "S3", ["E2"]], ["a0", "A0", "S0", ["V0"]]])
    case("r22-loop-beside-spur", [], r22_spur)

    # ...and the SAME programme under `control.model = "direct"`, where R22 does not apply
    # at all: a directly-addressed plane has one waveform per site, so Python goes silent
    # and a mirror that ignored the control model would report a violation nobody made.
    case("r22-direct-control-opts-out",
         [{"method": "set_control", "args": [], "kwargs": {"model": "direct"}}], r22_farther)

    # R22's LAB-FRAME LABEL off the axes, and its SPUR TEST, on a drawn device: five slanted
    # rails, and a closed loop with two chords across it and two docks.  `direction_label`
    # and `rails_to_loop` are new code on both sides, and a generated device exercises
    # neither -- every shipped one is axis-aligned and has no chord -- so these are the only
    # cases that can tell the two mirrors' angle arithmetic and spur test apart.
    #
    #   * 30 against 60 degrees (issue #19): `+x+y` on both under the old label;
    #   * 330 against 300: the angle normalised into [0, 360), not atan2's (-180, 180];
    #   * two 60-degree rails stored 1e-6 apart in angle: ONE waveform, so no violation;
    #   * two ions leaving two chords in opposite directions (issue #18): both read
    #     `spur:outward` while a chord was taken for a spur;
    #   * a dock above the rail and a two-trap spur below it: still one waveform.
    def slanted():
        from qccd.arch.builder import DeviceBuilder

        b = DeviceBuilder("explicit")
        for k, (sid, dx, dy) in enumerate((("R30", 1.732051, 1.0), ("R60", 1.0, 1.732051),
                                           ("R60b", 0.5, 0.866025), ("R330", 1.732051, -1.0),
                                           ("R300", 1.0, -1.732051))):
            b.site(sid + "o", 5.0 * k, 0.0, zone="trap")
            b.site(sid + "e", 5.0 * k + dx, dy, zone="trap")
            b.segment(sid, sid + "o", sid + "e")
        ring = [("C1", 0, 10), ("J1", 0, 11), ("J3", 0, 13), ("C2", 0, 14), ("M", 2, 14),
                ("C3", 4, 14), ("J4", 4, 13), ("J2", 4, 11), ("C4", 4, 10), ("B", 2, 10)]
        for nid, x, y in ring + [("T1", 2, 11), ("T3", 2, 13), ("D", 2, 15), ("E", 2, 9),
                                 ("E2", 2, 8)]:
            b.site(nid, float(x), float(y), zone="trap")
        for i, (nid, _, _) in enumerate(ring):
            b.segment(f"L{i}", nid, ring[(i + 1) % len(ring)][0], loop="L0")
        b.loop("L0", [nid for nid, _, _ in ring], closed=True)
        for sid, u, v in (("c1a", "J1", "T1"), ("c1b", "T1", "J2"), ("c3a", "J3", "T3"),
                          ("c3b", "T3", "J4"), ("dk", "M", "D"), ("sp", "B", "E"),
                          ("sp2", "E", "E2")):
            b.segment(sid, u, v)
        return Machine.from_device(b.build(), name="slanted", template=DEFAULT_TEMPLATE)

    def one_cycle(*moves):
        def build(p):
            p.init({ion: src for ion, src, _, _ in moves})
            p.simd("shuttle", [list(mv) for mv in moves])
        return build

    case("r22-hops-at-30-and-60-degrees", [],
         one_cycle(("a", "R30o", "R30e", ["R30"]), ("b", "R60o", "R60e", ["R60"])), slanted)
    case("r22-hops-at-330-and-300-degrees", [],
         one_cycle(("a", "R330o", "R330e", ["R330"]), ("b", "R300o", "R300e", ["R300"])),
         slanted)
    case("r22-parallel-slanted-hops-share-a-waveform", [],
         one_cycle(("a", "R60o", "R60e", ["R60"]), ("b", "R60bo", "R60be", ["R60b"])), slanted)
    case("r22-opposite-moves-off-two-chords", [],
         one_cycle(("a", "T1", "J2", ["c1b"]), ("b", "T3", "J3", ["c3a"])), slanted)
    case("r22-docks-above-and-below-the-rail", [],
         one_cycle(("a", "M", "D", ["dk"]), ("b", "B", "E", ["sp"])), slanted)

    # JUNCTION CORNERS: rotations that carry ions round a bend, slot -> corner -> slot, are
    # ONE waveform with the straight hops beside them (`enters_bend`), and a corner hop
    # written by hand beside a straight one is one waveform too -- while one that goes on
    # past the next slot is not.  Every device before junction corners has no bend, so
    # these are the only cases where R22's bend clause and the slot walk are judged.
    for jname, jseed, jbuild in _junction_corner_programmes():
        case(f"corners-{jname}", [], jbuild, jseed)
    jring = _junction_corner_programmes()[0][1]
    case("corners-hand-corner-beside-straight", [],
         one_cycle(("a", "S1", "S2", ["E1", "E2"]), ("b", "S3", "S4", ["E5"])), jring)
    case("corners-hand-corner-and-on", [],
         one_cycle(("a", "S1", "S3", ["E1", "E2", "E3", "E4"]), ("b", "S4", "S5", ["E6", "E7"])),
         jring)

    # AN ION LEFT ON A CORNER is an ion on a node of capacity 0 (R1, every cycle it stays),
    # and a rotation does not carry it -- a bend is no slot -- so it is still there after
    def left_on_corner(p):
        p.init({"a": "S1", "b": "S4"})
        p.simd("shuttle", [["a", "S1", "J1", ["E1"]]])
        p.rotate(2)
    case("corners-ion-left-on-a-corner", [], left_on_corner, jring)

    def placed_on_corner(p):
        p.init({"a": "J2", "b": "S0"})
        p.rotate(-3)
    case("corners-ion-placed-on-a-corner", [], placed_on_corner, jring)

    # R19/R20/R21: THE DRAWING.  A shipped architecture is clean geometry by construction,
    # so these break it the two ways a user can: retune the limits the document declares,
    # or drag a site.  The dragged cases are the ones that matter -- they fire at the
    # DEFAULT budget, and `{min_ang:g}` has to print 60.0 as "60" while the retuned one
    # prints "90.5" -- a formatting difference `String(x)` gets wrong in one direction and
    # `toFixed` in the other.  90.5 against a 90-degree corner also puts the violation
    # WITHIN a degree of the threshold, which is what makes the 1e-9 tolerance testable.
    def rot(p):
        p.init({"d0": "S1", "d1": "S3"})
        p.rotate(1)
    case("r19-degree-over-budget",
         [{"method": "set_budget", "args": [], "kwargs": {"max_junction_degree": 2}}], rot)
    case("r20-angle-under-budget",
         [{"method": "set_budget", "args": [], "kwargs": {"min_rail_angle_deg": 90.5}}], rot)
    # dragging S6 off the rail leaves a 28.1-degree fork AND two rails crossing the far
    # row in open space
    case("r21-crossed-rails",
         [{"method": "move_site", "args": ["S6", 6.0, 4.0], "kwargs": {}}], rot)
    # ...and dropping the dock trap onto the rail its spur leaves is the other half of R21
    case("r21-node-on-a-rail",
         [{"method": "move_site", "args": ["A0", 0.5, 0.0], "kwargs": {}}], rot)
    return out


@once
def _rule_cases() -> list[dict]:
    """Layer L9: THE VERDICTS.

    `priceFrames` already replays the programme; this bucket asserts that the rule pass
    riding on that walk agrees with `qccd/verify/rules.py` -- not on the VERDICT but on
    the COUNT per rule AND the sorted multiset of message strings.

    Verdict-only comparison is exactly how `architectureViolations` shipped reporting 2
    where Python reported 77: both said "illegal", so a verdict comparison called it
    agreement.  Two independent prototypes of this mirror reported 864 where Python
    reported 1,728, both with the verdict identical -- once by checking only transport
    cycles, once by enumerating only the nodes an ion arrived at.  Counts see both.
    """
    from qccd.verify.rules import CYCLE_RULES

    out = []
    for f, kind, builder in _RULE_COMBOS:
        if builder == "deck" and not HAVE_DECK:
            continue
        arch0 = load(ARCH_DIR / f"{f}.arch.json")
        for mut in _RULE_MUTATIONS:
            calls = _mutate_arch(arch0, mut)
            try:
                arch = _replay(calls).arch
            except Exception:                          # noqa: BLE001
                continue
            prog = program_for_arch(arch, builder)
            model = corrected_model("qccdsim_jones") if kind == "corrected" else deck_model()
            try:
                rep = verify(prog, arch, model)
            except Exception:                          # noqa: BLE001
                continue
            vm = build_view_model(arch, prog, rep.result, model, include_listing=False,
                                  include_control=False, provenance="off")
            want = {r: n for r, n in rep.rules.by_rule().items() if r in BROWSER_SET}
            msgs = sorted(v.message for v in rep.rules.violations if v.rule in BROWSER_SET)
            out.append({
                "name": f"rules:{arch0.name}:{builder}:{mut}",
                "calls": calls,
                "frames": vm["program"]["frames"],
                "loops": vm["arch"]["loops"],
                "classes": vm["classes"],
                "physics": vm["physics"],
                "model": vm["model"],
                "zone_types": vm["arch"]["zone_types"],
                "max_simd": vm["program"]["max_simd_classes"],
                "models_heating": bool(model.models_heating),
                "browser_set": list(BROWSER_SET),
                "python": want,
                "messages": msgs,
            })
    return out + _rule_hand_cases() + _c2lr_rule_cases()

# ---------------------------------------------------------------------- program cases


def _P(m, *a, **k):
    return {"method": m, "args": list(a), "kwargs": dict(k)}


def _prog_scripts(arch):
    """One record list per structural idea, over whatever this device actually has.

    Every one of `qccd.api.PROGRAM_METHODS` appears at least once across the set, and
    `test_every_program_verb_is_exercised` asserts exactly that -- a verb the corpus never
    reaches is a verb whose mirror is untested however green the bucket looks.
    """
    dev = arch.device
    sites = [n.id for n in dev.nodes.values() if n.kind == "site"]
    loops = list(dev.loops)
    closed = [lid for lid, lp in dev.loops.items() if lp.closed]
    out: list[tuple[str, list]] = []
    if not sites:
        return out
    a, b = sites[0], sites[min(1, len(sites) - 1)]

    # A PHYSICAL SWAP, positional and by keyword: two neighbours of one chain exchange places at
    # the two positions they hold, and the frame carries both the pairs and the positions
    out.append(("swap", [
        _P("init", {"d0": a, "d1": a}),
        _P("swap", [["d0", "d1"]], [1, 2]),
        _P("swap", pairs=[["d1", "d0"]], at=[1, 2]),
        _P("gate", "MS", [["d0", "d1"]], sites=[a]),
    ]))
    out.append(("init-gate-cool", [
        _P("init", {"d0": a, "d1": b}),
        _P("gate", "MS", [["d0", "d1"]], sites=[a]),
        _P("cool"),
        _P("measure", ["d0"]),
        _P("reset", ["d0"]),
        _P("barrier"),
        _P("claim", cost=0, steps=0),
    ]))
    # THE HEAT AN ION STARTS WITH, by position and by keyword; an ion without any starts at 0
    out.append(("start-heat", [
        _P("init", {"d0": a, "d1": b}, {"d0": 0.5}),
        _P("init", placement={"d2": b}, quanta={"d2": 1.25}),
        _P("cool"),
    ]))
    # A BACKGROUND COOLING (docs/tsir.md), positional and by keyword: the frame says so, the
    # statement reads `cool d0 in background;`, and `background=False` is an ordinary cooling
    out.append(("cool-in-background", [
        _P("init", {"d0": a, "d1": b}),
        _P("cool", ["d0"], background=True),
        _P("measure", ["d1"]),
        _P("barrier"),
        _P("cool", ions=["d1", "d0"], background=True),
        _P("barrier"),
        _P("cool", ["d0"], background=False),
    ]))
    # THE DECODER, in every form a mirror can get wrong: the DEFAULT (every ion measured
    # since the last decode, in the order they were LAST measured -- `d1` is measured twice
    # here, so a mirror that ordered by first measurement names them the other way round),
    # a default that must STOP at the previous decode, a list, and the keyword
    out.append(("measure-decode", [
        _P("init", {"d0": a, "d1": b}),
        _P("measure", ["d1"]),
        _P("measure", ["d0", "d1"]),
        _P("decode"),
        _P("measure", ["d0"]),
        _P("decode"),
        _P("decode", ["d1"]),
        _P("decode", ions=["d0", "d1"]),
    ]))
    if closed:
        lid = closed[0]
        out.append(("fill-rotate", [
            _P("fill", lid),
            _P("rotate", 1),
            _P("rotate", -2, lid),
            _P("rotate", 0, lid),
            _P("cool"),
        ]))
        out.append(("fill-prefix-and-named-class", [
            _P("fill", lid, "q"),
            _P("rotate", 3, lid, "rotate_cw"),
            _P("barrier"),
        ]))
        # the KEYWORD forms, so their defaults are testable: a corpus that always passes
        # an optional argument positionally cannot test the keyword branch, exactly as a
        # corpus that never omits one cannot test its default
        out.append(("fill-keyword-prefix", [
            _P("fill", loop=lid, prefix="anc"),
            _P("rotate", delta=-1, loop=lid),
            _P("cool"),
            _P("barrier"),
        ]))
    if loops and not closed:
        out.append(("fill-open-loop", [_P("fill", loops[0]), _P("cool")]))

    # a two-hop shuttle through whatever the device joins, plus the flat cycle form
    walk = _walk_of(dev, a, 3)
    if len(walk) >= 3:
        stops = [n for n in walk if dev.nodes[n].kind == "site"]
        if len(stops) >= 2:
            out.append(("shuttle-and-simd", [
                _P("init", {"d0": walk[0]}),
                _P("shuttle", "d0", walk),
                _P("cool"),
            ]))
    seg = next(iter(dev.segments.values()), None)
    if seg is not None:
        u, v = seg.ends
        out.append(("move-and-simd", [
            _P("init", {"d0": u}),
            _P("move", "d0", u, v, via=[seg.id]),
            _P("simd", "shuttle", [["d0", v, u, [seg.id]]]),
            _P("simd", "shuttle", [["d0", u, v]], "inter"),
            _P("cool"),
        ]))
    return out


def _walk_of(dev, start, k):
    """A short node walk out of `start`, following whatever segments exist."""
    inc: dict[str, list] = {}
    for s in dev.segments.values():
        inc.setdefault(s.ends[0], []).append(s)
        inc.setdefault(s.ends[1], []).append(s)
    walk, seen = [start], {start}
    node = start
    for _ in range(k):
        nxt = None
        for s in inc.get(node, ()):
            other = s.other(node)
            if other not in seen:
                nxt = other
                break
        if nxt is None:
            break
        walk.append(nxt)
        seen.add(nxt)
        node = nxt
    return walk


#: Tier-1 refusals: what `Program.<verb>` raises BEFORE any replay.  The browser must
#: reproduce the message text, because the page's standard is that its error strip says
#: what `python -m qccd` would say.
def _prog_refusals(arch):
    dev = arch.device
    sites = [n.id for n in dev.nodes.values() if n.kind == "site"]
    loops = list(dev.loops)
    a = sites[0]
    far = sorted(sites)[-1]
    out = [
        ("init-unknown-node", [_P("init", {"d0": "S99_NOPE"})]),
        ("rotate-unknown-loop", [_P("init", {"d0": a}), _P("rotate", 1, "NOPE_LOOP")]),
        ("fill-unknown-loop", [_P("fill", "NOPE_LOOP")]),
        ("bad-mode", [_P("init", {"d0": a}),
                      _P("simd", "shuttle", [["d0", a, a]], "sideways")]),
        ("empty-cycle", [_P("init", {"d0": a}), _P("simd", "shuttle", [])]),
        # nothing measured: the decoder has nothing to be sent, and says so in both
        ("decode-nothing-measured", [_P("init", {"d0": a}), _P("decode")]),
        ("decode-twice", [_P("init", {"d0": a}), _P("measure", ["d0"]), _P("decode"),
                          _P("decode")]),
        # a physical swap exchanges two NEIGHBOURING positions, and pairs two ions
        ("swap-not-neighbours", [_P("init", {"d0": a, "d1": a}), _P("swap", [["d0", "d1"]], [2, 4])]),
        ("swap-one-ion", [_P("init", {"d0": a}), _P("swap", [["d0"]], [1, 2])]),
        # a background cooling names its ions: a broadcast one has nothing to keep clear of
        ("background-cool-names-no-ion", [_P("init", {"d0": a}), _P("cool", background=True)]),
    ]
    if len(sites) > 3:
        out.append(("shuttle-no-segment",
                    [_P("init", {"d0": a}), _P("shuttle", "d0", [a, far])]))
    open_loops = [lid for lid, lp in dev.loops.items() if not lp.closed]
    if open_loops:
        out.append(("rotate-open-loop",
                    [_P("fill", open_loops[0]), _P("rotate", 1, open_loops[0])]))
    return out


#: The frame fields an AUTHORED programme is responsible for.  `cost`, `steps` and `ctl`
#: come from Python's replay and a browser-authored programme has none of them -- that is
#: what `frameChecked === 0` means and the page says so rather than reporting drift zero.
PROG_FRAME_FIELDS = ["type", "cls", "mode", "place", "shift", "moves", "pairs", "sites",
                     "ions", "gate", "entails", "broadcast", "kind", "hops", "id", "c2lr", "at",
                     "quanta", "background", "train", "recool"]


@once
def _prog_cases() -> list[dict]:
    """Layer L10: THE PROGRAMME LANE.

    Diff FRAMES FIELD BY FIELD, not totals.  Measured: planting
    `cls: kw.cls || "rotate_cw"` in the rotate branch leaves every total, every per-ion
    quantum and `validateProgram` completely blind -- `rotate_cw` and `rotate_ccw` both
    declare `entails: ()` -- while Python's `MNEMONIC_BY_CLASS`, `prog.templates()` and
    `Instruction.cls` all differ.  A totals-only bucket would call that agreement.
    """
    from qccd.api import Machine

    out = []
    for stem in ("ring144_24v", "grid9x9", "cyclone_base", "stationary_chain"):
        f = ARCH_DIR / f"{stem}.arch.json"
        if not f.exists():
            continue
        arch = load(f)
        calls = _calls_of(arch)
        model = corrected_model("qccdsim_jones")
        dev_loops = {lid: list(lp.nodes) for lid, lp in arch.device.loops.items()}
        classes = {cid: dict(arch.simd_class(cid) or {}) for cid in arch.simd_classes}
        for name, records in _prog_scripts(arch):
            m = Machine(arch)
            p = m.program("bucket", provenance="off")
            try:
                p.apply_calls(records)
            except Exception as exc:                   # noqa: BLE001
                out.append({"name": f"prog:{stem}:{name}", "calls": calls,
                            "records": records, "loops": dev_loops, "classes": classes,
                            "arch_name": arch.name, "frames": None, "tsir": None,
                            "error": str(exc)})
                continue
            prog = p.build()
            res = replay(prog, arch, model, check_rules=False)
            vm = build_view_model(arch, prog, res, model, include_listing=False,
                                  include_control=False, provenance="off")
            out.append({
                "name": f"prog:{stem}:{name}",
                "calls": calls, "records": records, "loops": dev_loops,
                "classes": classes, "arch_name": arch.name,
                "frames": [{k: fr[k] for k in PROG_FRAME_FIELDS if k in fr}
                           for fr in vm["program"]["frames"]],
                "tsir": [i.to_json() for i in prog.instructions],
                "error": None,
            })
        for name, records in _prog_refusals(arch):
            m = Machine(arch)
            p = m.program("bucket", provenance="off")
            try:
                p.apply_calls(records)
            except Exception as exc:                   # noqa: BLE001
                msg = str(exc)
                # `apply_calls` prefixes the statement; the browser reports the statement
                # index separately, so compare the underlying sentence
                if "): " in msg:
                    msg = msg.split("): ", 1)[1]
                out.append({"name": f"prog:{stem}:FAIL-{name}", "calls": calls,
                            "records": records, "loops": dev_loops, "classes": classes,
                            "arch_name": arch.name, "frames": None, "tsir": None,
                            "error": msg})
            else:
                out.append({"name": f"prog:{stem}:ALLOW-{name}", "calls": calls,
                            "records": records, "loops": dev_loops, "classes": classes,
                            "arch_name": arch.name, "frames": None, "tsir": None,
                            "error": None, "accepted": True})
    return out + _junction_corner_prog_cases() + _c2lr_prog_cases()


def _junction_corner_prog_cases() -> list[dict]:
    """`fill` places one ion on every SLOT and a rotation lowers to the same frame on both
    sides, on a ring whose corners are bends (junction corners): the lowerer's half of the
    slot rule, which no shipped architecture can reach."""
    out = []
    for name, seed, _ in _junction_corner_programmes():
        if not name.endswith("-packed") and not name.startswith("dual6"):
            continue
        m = seed()
        arch = m.arch
        loops = sorted(arch.device.loops)
        records = [_P("fill", loops[0], "a")]
        if len(loops) > 1:
            records.append(_P("fill", loops[1], "b"))
        records += [_P("rotate", 1, loops[0]), _P("rotate", -3, loops[-1]),
                    _P("rotate", 2, loops[0], "rotate_cw")]
        p = m.program("bucket", provenance="off")
        p.apply_calls(records)
        prog = p.build()
        model = corrected_model("qccdsim_jones")
        res = replay(prog, arch, model, check_rules=False)
        vm = build_view_model(arch, prog, res, model, include_listing=False,
                              include_control=False, provenance="off")
        out.append({
            "name": f"prog:corners:{name}",
            "calls": _calls_of(arch), "records": records,
            "loops": {lid: list(lp.nodes) for lid, lp in arch.device.loops.items()},
            "classes": {cid: dict(arch.simd_class(cid) or {}) for cid in arch.simd_classes},
            "arch_name": arch.name,
            "frames": [{k: fr[k] for k in PROG_FRAME_FIELDS if k in fr}
                       for fr in vm["program"]["frames"]],
            "tsir": [i.to_json() for i in prog.instructions],
            "error": None,
        })
    return out


@once
def _prog_text_cases() -> list[dict]:
    """`renderProgramSource(parse(src).prog) === src`, byte for byte.

    The same property the architecture lane already holds, over the SAME `lit`/`kwd`.  A
    programme that renders back differently is a programme the user cannot round-trip
    through the text pane, and the text pane is the only authoring surface there is.
    """
    from qccd.ir.target_text import call_text, parse_call

    def as_read(r: dict) -> dict:
        # the record Python's own parser reads back from Python's own text: the text says
        # `gate MS d0,d1 @S0;` whether the record held `sites=[...]` or a positional list
        m, a, k = parse_call(call_text(r["method"], r["args"], r["kwargs"]))
        return {"method": m, "args": a, "kwargs": k}

    out = []
    arch = load(ARCH_DIR / "ring144_24v.arch.json")
    for name, records in _prog_scripts(arch) + _prog_refusals(arch):
        out.append({"name": f"progtext:{name}", "records": [as_read(r) for r in records]})
    return out


# ---------------------------------------------------------------------- the call form
#
# `m.set_zone("trap", capacity=4)` and `p.gate("MS", [["d0", "d1"]], sites=["S0"])` are what the
# listings printed before they took QCCDCert's syntax.  Nothing prints them now, and both text
# panes still read them.  When the printed form changed, every other text case here changed with
# it and this reader went untested: a deleted `p.` production and a deleted escape both passed.


@once
def _call_text_cases() -> list[dict]:
    """A statement in the call form, and the text Python prints for the same record: every
    record of every shipped listing, every escape, every programme verb, and the shapes the
    declarations do not write (which stay in the call form)."""
    from qccd.arch.hardware_text import statement_text
    from qccd.arch.listing import _call_form, _kwd, _lit
    from qccd.ir.target_text import call_text

    out, seen = [], set()

    def add(name, src, text):
        if src not in seen:
            seen.add(src)
            out.append({"name": f"calltext:{name}", "src": src, "text": text})

    def machine(name, call):
        add(name, _call_form(call), statement_text(call) or _call_form(call))

    for f in ARCH_FILES:
        for label, listing in _listing_shapes(load(f), f.stem.replace(".arch", "")):
            for line in listing.lines:
                if line.kind == "call" and line.call:
                    machine(f"{f.stem}:{label}:{line.call['method']}", line.call)
    for ch, tag in _ESCAPE_CHARS:
        machine(f"esc:{tag}", {"method": "describe", "args": [f"A{ch}B"], "kwargs": {"note": f"x{ch}y"}})
    add("esc:single-quoted", "m.describe('it\\'s')", 'describe "it\'s";')
    # what the declarations do not write: a machine built on the default template, a note alone
    machine("default-template", {"method": "from_template", "args": ["ring"], "kwargs": {"width": 8}})
    machine("note-only", {"method": "describe", "args": [], "kwargs": {"deck": "p.12"}})
    for stem in ("ring144_24v", "stationary_chain"):
        arch = load(ARCH_DIR / f"{stem}.arch.json")
        for name, records in _prog_scripts(arch) + _prog_refusals(arch):
            for r in records:
                sig = ", ".join([_lit(x) for x in r["args"]] + ([_kwd(r["kwargs"])] if r["kwargs"] else []))
                add(f"p:{stem}:{name}", f"p.{r['method']}({sig})",
                    call_text(r["method"], r["args"], r["kwargs"]))
    return out


#: Statements as a person writes them.  Python RUNS each one, on a small ring, and the browser
#: must arrive at the same machine -- or refuse, where Python refuses.
_CALLS_AS_TYPED = [
    'm.describe(description="two traps", deck="p.1")', 'm.describe(deck="p.2")',
    'm.set_zone(zone="trap", capacity=4)', 'm.set_zone("trap", capacity=4, gate=False)',
    'm.set_site_capacity("S0", capacity=3)', 'm.set_site_capacity(capacity=3, sites=["S0", "S1"])',
    'm.set_segment_length(segments="E0", length=2.5)', 'm.move_site("S0", 0.5, 0.25)',
    'm.move_site(site="S0")' , 'm.set_curve("split", points=[{"us": 80.0, "quanta": 6.0}])',
    'm.set_curve(points=[dict(us=80.0, quanta=6.0)], primitive="split")',
    'm.set_curve("split", [[80.0, 6.0], [90.0, 4.0]], "mine", "a paper")',
    'm.set_curve("split", [[80.0, 6.0]], source="a paper")',
    'm.set_degree_curve("junction_cross", 3, points=[[100.0, 3.0]])',
    'm.set_degree_curve("junction_cross", degree=4, points=[[120.0, 3.5]], table="mine")',
    'm.set_primitive(primitive="cool", us=100.0)',
    'm.declare_class(class_id="mine", type="shift", orbit="any")',
    'm.set_budget(dacs=64)',
    'm = Machine.ring(8)', 'm = Machine.ring(8, 2, 2)', 'm = Machine.ring(8, verticals=2, name="mine")',
    'm = Machine.grid(b=3, a=4)', 'm = Machine.racetrack(straight=6)',
    'm = Machine.blank(generator="ring", width=8, zones=["data", "trap", "load"])',
    # and what Python refuses
    'm.set_curve("split")', 'm.set_curve("split", [[80.0, 6.0]], note="x")',
    'm.set_degree_curve("junction_cross", points=[[100.0, 3.0]])',
    'm.move_site("S0", x=1.0, y=2.0)', 'm.describe("a", "b")', 'm.set_zone(capacity=4)',
    'm.set_zone("trap", zone="load")', 'm.set_site_capacity("S0", 2, 3)',
    'm.set_segment_length("E0")', 'm.declare_class(type="shift")', 'm.set_budget(64)',
    'm = Machine.ring()', 'm = Machine.ring(8, 2, 2, 5)', 'm = Machine.ring(8, width=9)',
]


@once
def _call_effect_cases() -> list[dict]:
    from qccd.api import Machine
    arch = Machine.ring(8, 2, 2, name="typed", template=DEFAULT_TEMPLATE).arch
    calls, out = _calls_of(arch), []
    for src in _CALLS_AS_TYPED:
        # Python itself reads the statement: these are Python statements, written above
        names = {"m": apply_program(calls), "Machine": Machine}
        case = {"name": f"calltyped:{src}", "calls": [] if src.startswith("m = ") else calls,
                "src": src, "doc": None}
        try:
            exec(src, names)                                    # noqa: S102
            case["doc"] = json.loads(json.dumps(names["m"].arch.to_json(expanded=True)))
        except (TypeError, ValueError, KeyError) as exc:
            case["refused"] = f"{type(exc).__name__}: {exc}"
        out.append(case)
    return out

# ---------------------------------------------------------------------- C2LR cases
#
# A C2LR device (docs/c2lr.md) is the one place the browser EXPANDS a step rather than
# replaying the moves it was given: a swap-or-stay step names direction bits, and where
# every crystal goes is the device's matching.  So it is compared in all three buckets that
# a step passes through -- the lowerer (frames and TSIR, field by field), the re-pricer
# (every total, every channel, every ion) and the rules (counts and messages, the C rules
# included) -- on lattices built by `Machine.c2lr_grid`, because none ships in `arch/`.

def _c2lr_machines():
    from qccd.api import Machine
    return [Machine.c2lr_grid(3, 3), Machine.c2lr_grid(4, 3, species="Yb-Ba"),
            Machine.c2lr_grid(3, 3, checkerboard=False, name="c2lr3x3_nocb")]


#: On the 3 x 3 lattice the W-S pairs are T0_0h-T1_0v (at J1_0), T0_1h-T1_1v (J1_1),
#: T1_0h-T2_0v (J2_0) and T1_1h-T2_1v (J2_1); T0_0v, T0_1v, T0_2h and T1_2h are unpaired.
_C2LR_PLACE = {"q0": "T0_1h", "q1": "T1_1v", "q2": "T0_0h", "q3": "T2_1v", "q4": "T0_0v"}


def _c2lr_scripts(arch) -> list[tuple[str, list, dict | None]]:
    """(name, records, rule config): every shape `tests/test_c2lr.py` judges, as the
    records both lowerers take -- swap, stay, enter + gate + exit, a move into an empty leg,
    a bit at the edge, every way C1's exit can be broken, the same exchange forged as plain
    moves, a crystal resting on a junction, the checkerboard (and the rule set that refuses
    it), and reorder-or-not where the device prices it."""
    init = _P("init", dict(_C2LR_PLACE))
    enter = [_P("swap_or_stay", "WS", ["q0", "q1"]), _P("swap_or_stay", "WS", ["q0"])]
    swap = [["q0", "T0_1h", "T1_1v", ["T0_1h.b", "T1_1v.a"]],
            ["q1", "T1_1v", "T0_1h", ["T1_1v.a", "T0_1h.b"]]]
    out: list[tuple[str, list, dict | None]] = [
        ("tour", [init, *enter, _P("gate", "MS", [["q0", "q1"]]),
                  _P("swap_or_stay", "WS", ["q0"]), _P("swap_or_stay", "WS", ["q2"]),
                  _P("cool")], None),
        ("idle", [init, _P("swap_or_stay", "WS", [])], None),
        ("edge-bit", [init, _P("swap_or_stay", "WS", ["q4"])], None),
        ("exit-by-another-diagonal", [init, *enter, _P("swap_or_stay", "WN", ["q0"])], None),
        ("exit-from-the-far-end", [init, *enter, _P("swap_or_stay", "ES", ["q0"])], None),
        ("the-resident-leaves", [init, *enter, _P("swap_or_stay", "ES", ["q1"])], None),
        ("a-plain-move-out", [init, *enter,
                              _P("move", "q0", "T0_1h", "T1_1v", via=["T0_1h.b", "T1_1v.a"],
                                 cls="swap_or_stay")], None),
        ("the-exchange-forged", [init, _P("simd", "swap_or_stay", swap)], None),
        ("the-exchange-as-shuttles", [init, _P("simd", "shuttle", swap)], None),
        ("two-placed-in-a-leg", [_P("init", {"q0": "T0_1h", "q1": "T0_1h"}),
                                 _P("swap_or_stay", "WS", [])], None),
        ("a-third-crystal", [_P("init", {**_C2LR_PLACE, "q5": "T1_1v"}), *enter,
                             _P("swap_or_stay", "WS", ["q5"])], None),
        ("resting-on-a-junction", [init, _P("move", "q0", "T0_1h", "J1_1", via=["T0_1h.b"],
                                            cls="swap_or_stay")], None),
        ("checkerboard", [init, _P("swap_or_stay", toward=["q0", "q1"],
                                   checkerboard={"parity": 0, "pairing": "P1"}),
                          _P("swap_or_stay", "EN", ["q2"], cls="swap_or_stay")], None),
        ("checkerboard-demonstrated", [init, _P("swap_or_stay", toward=["q0", "q1"],
                                                checkerboard={"parity": 0, "pairing": "P1"})],
         {"c2lr_forms": ["diagonal"]}),
    ]
    if "reorder_or_not" in arch.primitives.scalars:
        out.append(("reorder", [init, _P("swap_or_stay", "WS", ["q0", "q1"]),
                                _P("reorder_or_not", ["q3", "q0"]),
                                _P("reorder_or_not", reverse=[])], None))
    return out


def _c2lr_model(vm, model) -> dict:
    return {"kind": model.name,
            "corner_hops": int(getattr(model, "corner_hops", 1)),
            "junction_min_degree": int(getattr(model, "junction_min_degree", 3)),
            "length_scaling": bool(getattr(model, "length_scaling", False)),
            "pitch": float(getattr(model, "pitch", 1.0)),
            "include_anomalous": bool(getattr(model, "include_anomalous", True)),
            "anomalous_per_ms": float(vm["physics"].get("anomalous_per_ms", 0.0)),
            "policy": {"table": getattr(getattr(model, "policy", None), "table",
                                        "qccdsim_jones"),
                       "objective": getattr(getattr(model, "policy", None),
                                            "objective", "fastest")}}


#: Every script runs on the first lattice; the others carry what is theirs to show -- Yb-Ba
#: prices reorder-or-not and its own step, the lattice with no checkerboard refuses one --
#: and the deck model, whose unit is one routing operation per mover, prices three of them.
_C2LR_ON = {"c2lr3x3_BaSr": None, "c2lr4x3_YbBa": ("tour", "reorder", "builder"),
            "c2lr3x3_nocb": ("checkerboard", "builder")}
_C2LR_DECK = ("tour", "reorder", "builder")


def _c2lr_programmes():
    """(machine, name, TSIR, records or None, rule config) for every C2LR programme here:
    the hand-written scripts and the `c2lr` builder, on each lattice."""
    from qccd.compile.programs import build as build_prog
    out = []
    for m in _c2lr_machines():
        keep = _C2LR_ON.get(m.arch.name)
        for name, records, cfg in _c2lr_scripts(m.arch):
            if keep is not None and name not in keep:
                continue
            p = m.program("bucket", provenance="off")
            p.apply_calls(records)
            out.append((m, name, p.build(), records, cfg))
        out.append((m, "builder", build_prog(m.arch, "c2lr"), None, None))
    return out


#: (lattice, programme, model) -> (verification report, view model).  ONE verify and one
#: view model serve the price, the rules and the lowerer: a view model costs seconds (its
#: component registry and the course's measured cases), and the three buckets would
#: otherwise build the same one three times.
_C2LR_RUNS: dict = {}


def _c2lr_runs():
    """Yield (machine, name, prog, records, cfg, model, report, view model)."""
    for m, name, prog, records, cfg in _c2lr_programmes():
        models = [corrected_model("qccdsim_jones")]
        if name in _C2LR_DECK:
            models.append(deck_model())
        for model in models:
            key = (m.arch.name, name, model.name)
            if key not in _C2LR_RUNS:
                rep = verify(prog, m.arch, model, rule_config=cfg)
                vm = build_view_model(m.arch, prog, rep.result, model, include_listing=False,
                                      include_control=False, provenance="off")
                _C2LR_RUNS[key] = (rep, vm)
            rep, vm = _C2LR_RUNS[key]
            yield m, name, prog, records, cfg, model, rep, vm


@once
def _c2lr_pricing_cases() -> list[dict]:
    out = []
    for m, name, prog, _, _, model, rep, vm in _c2lr_runs():
        res = rep.result
        out.append({
            "name": f"price:{m.arch.name}:c2lr-{name}:{model.name}",
            "calls": _calls_of(m.arch),
            "frames": vm["program"]["frames"],
            "loops": vm["arch"]["loops"],
            "classes": vm.get("classes") or {},
            "model": _c2lr_model(vm, model),
            "totals": {"cost": res.total_cost, "steps": res.total_steps, "us": res.total_us},
            "transits": sum(res.junction_transits.values()),
            "peak": res.peak_quanta,
            "comp": {k: float(v) for k, v in res.quanta_components.items()},
            "per_ion": {k: float(sum(v.values())) for k, v in res.per_ion_quanta.items()},
        })
    return out


@once
def _c2lr_rule_cases() -> list[dict]:
    want_set = list(BROWSER_SET) + list(BROWSER_C2LR_SET)
    out = []
    for m, name, prog, _, cfg, model, rep, vm in _c2lr_runs():
        out.append({
            "name": f"rules:{m.arch.name}:c2lr-{name}:{model.name}",
            "calls": _calls_of(m.arch),
            "frames": vm["program"]["frames"],
            "loops": vm["arch"]["loops"],
            "classes": vm["classes"],
            "physics": vm["physics"],
            "model": vm["model"],
            "zone_types": vm["arch"]["zone_types"],
            "max_simd": vm["program"]["max_simd_classes"],
            "models_heating": bool(model.models_heating),
            "browser_set": want_set,
            "c2lr_forms": (cfg or {}).get("c2lr_forms"),
            "python": {r: n for r, n in rep.rules.by_rule().items() if r in want_set},
            "messages": sorted(v.message for v in rep.rules.violations if v.rule in want_set),
        })
    return out + _c2lr_document_cases(want_set)


def _c2lr_document_cases(want_set) -> list[dict]:
    """C10, the document's: a device that declares C2LR control and is not a lattice of legs
    (a ring -- the not-a-lattice reason is the same sentence on both sides), and a lattice
    whose census gives a leg two inputs and declares no shared signals."""
    from qccd.api import Machine
    ring = Machine.ring(3, 2, 2, name="ring_c2lr")
    lattice = Machine.c2lr_grid(3, 3)
    shapes = [
        ("not-a-lattice", _calls_of(ring.arch)
         + [{"method": "set_control", "args": [], "kwargs": {"model": "c2lr"}}],
         [_P("init", {"d0": "S1"}), _P("rotate", 1), _P("cool")]),
        ("a-wrong-census", _calls_of(lattice.arch)
         + [{"method": "set_control", "args": [],
             "kwargs": {"c2lr": {"inputs_per_leg": 2, "shared_signals": 0}}}],
         [_P("init", dict(_C2LR_PLACE)), _P("swap_or_stay", "WS", ["q0", "q1"])]),
    ]
    out = []
    model = corrected_model("qccdsim_jones")
    for name, calls, records in shapes:
        arch = _replay(calls).arch
        p = Machine(arch).program("bucket", provenance="off")
        p.apply_calls(records)
        rep = verify(p.build(), arch, model)
        vm = build_view_model(arch, p.build(), rep.result, model, include_listing=False,
                              include_control=False, provenance="off")
        out.append({
            "name": f"rules:{arch.name}:c2lr-{name}",
            "calls": calls,
            "frames": vm["program"]["frames"],
            "loops": vm["arch"]["loops"],
            "classes": vm["classes"],
            "physics": vm["physics"],
            "model": vm["model"],
            "zone_types": vm["arch"]["zone_types"],
            "max_simd": vm["program"]["max_simd_classes"],
            "models_heating": bool(model.models_heating),
            "browser_set": want_set,
            "c2lr_forms": None,
            "python": {r: n for r, n in rep.rules.by_rule().items() if r in want_set},
            "messages": sorted(v.message for v in rep.rules.violations if v.rule in want_set),
        })
    return out


@once
def _c2lr_prog_cases() -> list[dict]:
    out = []
    for m, name, prog, records, _, model, rep, vm in _c2lr_runs():
        if records is None or model.name == "deck":
            continue
        arch = m.arch
        out.append({
            "name": f"prog:{arch.name}:c2lr-{name}",
            "calls": _calls_of(arch), "records": records,
            "loops": {lid: list(lp.nodes) for lid, lp in arch.device.loops.items()},
            "classes": {cid: dict(arch.simd_class(cid) or {}) for cid in arch.simd_classes},
            "arch_name": arch.name,
            "frames": [{k: fr[k] for k in PROG_FRAME_FIELDS if k in fr}
                       for fr in vm["program"]["frames"]],
            "tsir": [i.to_json() for i in prog.instructions],
            "error": None,
        })
    # what `Program` refuses before any replay, in its own words: the template's shape
    m = _c2lr_machines()[0]
    init = _P("init", dict(_C2LR_PLACE))
    for name, rec in (
            ("no-diagonal", _P("swap_or_stay", toward=["q0"])),
            ("bad-diagonal", _P("swap_or_stay", "WE", ["q0"])),
            ("bad-parity", _P("swap_or_stay", checkerboard={"parity": 2, "pairing": "P1"})),
            ("bad-pairing", _P("swap_or_stay", checkerboard={"parity": 1, "pairing": "P3"})),
            ("twice", _P("swap_or_stay", "WS", ["q0", "q0"])),
            ("reverse-twice", _P("reorder_or_not", ["q3", "q3"]))):
        p = m.program("bucket", provenance="off")
        try:
            p.apply_calls([init, rec])
        except Exception as exc:                       # noqa: BLE001
            msg = str(exc)
            if "): " in msg:
                msg = msg.split("): ", 1)[1]
            out.append({"name": f"prog:{m.arch.name}:FAIL-c2lr-{name}",
                        "calls": _calls_of(m.arch), "records": [init, rec],
                        "loops": {}, "classes": {cid: dict(m.arch.simd_class(cid) or {})
                                                 for cid in m.arch.simd_classes},
                        "arch_name": m.arch.name, "frames": None, "tsir": None,
                        "error": msg})
        else:
            raise AssertionError(f"Program accepted the ill-formed C2LR step {name!r}")
    return out


def c2lr_only_cases(engine: Path = ENGINE, edit_js: Path = EDIT_JS) -> dict:
    """The C2LR cases of buckets 8, 15 and 16, so their guard costs one small corpus."""
    return {
        "engine": str(engine),
        "edit_js": str(edit_js),
        "schema_blob": export_schema(),
        "schema_version": SCHEMA_VERSION,
        "templates": _template_cases(),
        "template_default": DEFAULT_TEMPLATE,
        "pricing": _c2lr_pricing_cases(),
        "rules": _c2lr_rule_cases(),
        "prog": _c2lr_prog_cases(),
        "prog_frame_fields": list(PROG_FRAME_FIELDS),
    }


@requires_node
def test_the_c2lr_cases_are_bit_identical_and_not_vacuous(tmp_path):
    """The browser's C2LR twin against `qccd.verify.c2lr`, on every C2LR programme here.

    NOT VACUOUS, per bucket and per rule: the C rules Python reports must each be tripped
    somewhere, and so must R2, R3, R5 and R22 -- by the same exchange written as plain
    moves, which is what proves the template's exemption is keyed on where its routes came
    from and not on what the programme calls its step."""
    cases = c2lr_only_cases()
    tot: dict[str, int] = {}
    for c in cases["rules"]:
        for r, n in c["python"].items():
            tot[r] = tot.get(r, 0) + n
    for rule in ("C1", "C2", "C5", "C6", "C7", "C10", "R2", "R3", "R5", "R22"):
        assert tot.get(rule, 0) > 0, f"no C2LR case trips {rule}: {tot}"
    assert any(c["comp"].get("c2lr", 0) > 0 for c in cases["pricing"])
    assert any(c["comp"].get("split_merge", 0) > 0 for c in cases["pricing"]), (
        "no case gates two crystals in one leg, so merge + MS + split is unpriced")
    shifted = [f for c in cases["prog"] if c["frames"] for f in c["frames"]
               if (f.get("c2lr") or {}).get("shift")]
    assert any(1 in v for f in shifted for v in f["c2lr"]["shift"].values())
    r = run_parity(cases, tmp_path, "c2lr")
    assert r.get("mismatched") == 0, _report(r)
    assert r["compared"] > 1000, r


@requires_node
def test_the_browser_c2lr_rule_set_is_derived_on_both_sides(tmp_path):
    """`BROWSER_C2LR_SET` against `mirroredC2LRRules()`, which is derived from its dispatcher,
    and both against the rules `qccd.verify.rules` defines."""
    from qccd.verify.rules import C2LR_RULE_STATEMENTS
    assert set(_js_eval(tmp_path, "QCCD.MIRRORED_C2LR_RULES")) == set(BROWSER_C2LR_SET)
    assert set(BROWSER_C2LR_SET) == set(C2LR_RULE_STATEMENTS)
    assert not set(BROWSER_C2LR_SET) & set(_js_eval(tmp_path, "QCCD.MIRRORED_RULES"))


#: One plausible slip per half of the twin.  Each must be caught by the C2LR cases alone.
_C2LR_MUTATIONS = [
    ("        moved = num(spec.quanta_swap); stayed = num(spec.quanta_stay);",
     "        moved = num(spec.quanta_stay); stayed = num(spec.quanta_swap);",
     "the mover's and the stayer's heat, which every total but the per-ion one hides"),
    ("      out[la] = [j, lb];\n      out[lb] = [j, la];",
     "      out[la] = [j, la];\n      out[lb] = [j, lb];",
     "the matching itself: each leg paired with itself, so nothing ever moves"),
    ("function _c2lrExchange(w) { return !!(w.c2lr && w.c2lr.exchange); }",
     "function _c2lrExchange(w) { return false; }",
     "the R2/R3/R5/R22 exemption for a step whose routes are the device's"),
    ("    } else if (v === null || rec[0] !== v.key) {",
     "    } else if (v === null) {",
     "C1's same-step-type exit: a crystal leaving by another diagonal"),
    ("    if (j !== null) out[ion] = [j, own(toward, ion) ? 1 : -1];",
     "    if (j !== null) out[ion] = [j, -1];",
     "the drawing's shift direction for a toward bit that could not move"),
    ("        if (mg) for (var lm = 0; lm < inLeg.length; lm++) _deposit(q, life, comp, inLeg[lm], mg[0].q, peak);",
     "",
     "the merge before a gate in one leg, whose heat R7 must see"),
]


@pytest.mark.parametrize("anchor,replacement,why", _C2LR_MUTATIONS)
@requires_node
def test_the_c2lr_cases_catch_a_planted_drift(tmp_path, anchor, replacement, why):
    src = ENGINE.read_text(encoding="utf-8")
    assert src.count(anchor) == 1, f"the mutation anchor moved: {why}"
    hacked = tmp_path / "engine_broken.js"
    hacked.write_text(src.replace(anchor, replacement, 1), encoding="utf-8")
    r = run_parity(c2lr_only_cases(engine=hacked), tmp_path, "c2lrmut")
    assert r.get("mismatched", 0) > 0, (
        f"the C2LR cases did not notice a planted change to {why}; they guard nothing")


def _layout_cases(rng, seed: int = SEED) -> dict:
    """The drawing's buckets: every generated device and every layout."""
    cases: dict = {"generators": [], "layouts": []}

    # -- shipped devices, taken exactly as render.py builds the graph -------------------
    for f in ARCH_FILES:
        arch = load(f)
        nodes, segments = _draw_shape(arch.device)
        cases["layouts"].append({
            "name": f"ship:{arch.name}", "nodes": nodes, "segments": segments,
            "layout": compute_layout(nodes, segments),
        })

    # -- fuzzed generator parameters ---------------------------------------------------
    _assert_generator_corpus_is_not_vacuous(_fuzz_params(random.Random(seed)))
    for i, (name, params) in enumerate(_fuzz_params(rng)):
        rec = {"name": f"fuzz:{name}:{i}", "generator": name, "params": params}
        try:
            dev = expand_generator(name, params, None)
        except ExpansionError as exc:
            rec["error"] = str(exc)
            rec["device"] = None
            cases["generators"].append(rec)
            continue
        rec["device"] = json.loads(json.dumps(_wire(dev)))
        nodes, segments = _draw_shape(dev)
        rec["layout"] = compute_layout(nodes, segments)
        rec["layout_raw"] = None       # raw mode is exercised on the explicit bucket
        cases["generators"].append(rec)

    # -- drags and adversarial lattices, both modes -------------------------------------
    # `opts` is absent on every case here and present on the true-scale ones below, so one
    # bucket proves both that the option mirrors and that its ABSENCE changes nothing.
    for rec in (_drag_layouts(rng) + _adversarial_layouts(rng) + _true_scale_layouts(rng)
                + _hold_layouts(rng) + _dense_layouts(random.Random(seed + 1))):
        rec["layout"] = compute_layout(rec["nodes"], rec["segments"],
                                       **_layout_opts(rec))
        cases["layouts"].append(rec)
    return cases


def build_cases(seed: int = SEED, engine: Path = ENGINE) -> dict:
    rng = random.Random(seed)
    cases: dict = {"engine": str(engine), "edit_js": str(EDIT_JS), **_layout_cases(rng, seed)}
    cases["marks"] = _mark_cases(rng)
    cases["reprs"] = _repr_cases(rng)
    cases["hardware"] = _hardware_cases(rng)
    cases["programs"] = _program_cases()
    cases["sources"] = _source_cases()
    # the surface a DRAG exercises -- absent until coverage showed 39 of engine.js's 155
    # functions were never executed by this harness
    cases["pricing"] = _pricing_cases()
    cases["mutate"] = _mutate_cases(rng)
    cases["lint"] = _lint_cases()
    cases["refusals"] = [
        # Every one of these is text a user could type, and each must be REFUSED
        # rather than silently reinterpreted.  `render()` provably emits only the
        # closed escape set `json.dumps` produces, so anything outside it is a
        # mistake -- and saying so beats guessing.  This bucket exists because V8
        # coverage showed `_perr`, the tokenizer's entire refusal path across 19
        # throw sites, was executed ZERO times: the round-trip bucket proved valid
        # text survives and nothing proved malformed text is caught.  That is the
        # half of the b/f-escape defect that actually bit -- an unknown escape used
        # to fall through to `out += e` and yield 'AbB' with no error at all.
        {'name': 'unknown-escape', 'src': 'm.describe("a\\qb")'},
        {'name': 'short-unicode', 'src': 'm.describe("a\\u12b")'},
        {'name': 'bad-unicode', 'src': 'm.describe("a\\uZZZZb")'},
        {'name': 'unterminated', 'src': 'm.describe("abc'},
        {'name': 'trailing-comma-args', 'src': 'm.set_zone("data",,)'},
        {'name': 'unclosed-paren', 'src': 'm.set_zone("data"'},
        {'name': 'not-a-verb', 'src': 'm.definitely_not_a_method(1)'},
        {'name': 'bare-word', 'src': 'hello world'},
    ]
    # the eight from-scratch builder verbs -- the largest never-executed surface
    # in engine.js until this bucket existed
    cases["build"] = _build_cases(rng)
    cases["build_vocabulary"] = {"build": sorted(BUILD_METHODS),
                                 "seed": sorted(SEED_METHODS)}
    # the verdicts: 21 of the 28 rules, re-derived client-side off the pricing walk
    cases["rules"] = _rule_cases()
    cases["browser_set"] = list(BROWSER_SET)
    # the programme lane: the twelve authoring verbs, lowered to frames and to TSIR
    cases["prog"] = _prog_cases()
    cases["progtext"] = _prog_text_cases()
    cases["prog_frame_fields"] = list(PROG_FRAME_FIELDS)
    cases["program_methods"] = list(PROGRAM_METHODS)
    # the older call form, which both text panes still read
    cases["calltext"] = _call_text_cases()
    cases["calltyped"] = _call_effect_cases()
    # The schema travels with the corpus, straight out of `schema.py::export_schema()` --
    # the same call `render.py` puts in the page's data blob.  The engine has no copy.
    cases["schema_blob"] = export_schema()
    cases["schema_version"] = SCHEMA_VERSION
    cases["schema"] = _schema_cases(rng)
    # the template registry travels with the corpus, exactly as `render.py` puts it in the
    # page: `from_template` / `from_device` / `d.build()` are unexecutable without it
    cases["templates"] = _template_cases()
    cases["template_default"] = DEFAULT_TEMPLATE
    cases["classes"] = _class_cases()
    cases["strings"] = _string_cases()
    return cases


# ---------------------------------------------------------------------- schema cases

#: The ten families of one-token slip a hand-edited or browser-produced document actually
#: suffers.  Every family is applied at a RANDOM REACHABLE PLACE rather than at a listed
#: path, so the corpus exercises schema nodes nobody thought to name -- which is the whole
#: point of a walker mirror as opposed to a list of field checks.
_SCHEMA_MUTATIONS = ("bad_enum", "short_array", "wrong_type", "unknown_key",
                     "drop_required", "neg_number", "tiny_number", "big_number",
                     "bad_id", "bad_mapkey", "null_hole", "version")

N_SCHEMA_MUTANTS = 220


def _schema_slots(doc):
    """Every (container, key) a mutation can be planted at, with its JSON path."""
    out = []

    def rec(v, path, parent, key):
        out.append((parent, key, path, v))
        if isinstance(v, dict):
            for k, x in v.items():
                rec(x, f"{path}.{k}", v, k)
        elif isinstance(v, list):
            for i, x in enumerate(v):
                rec(x, f"{path}[{i}]", v, i)

    rec(doc, "$", None, None)
    return out


def _schema_mutate(doc: dict, rng: random.Random):
    d = copy.deepcopy(doc)
    kind = rng.choice(_SCHEMA_MUTATIONS)
    slots = _schema_slots(d)

    def pick(pred):
        c = [t for t in slots if t[0] is not None and pred(t[3])]
        return rng.choice(c) if c else None

    if kind == "bad_enum":
        t = pick(lambda v: isinstance(v, str))
        if not t:
            return None, None
        t[0][t[1]] = "mytable"                       # the exact string DEFECT 3 used
    elif kind == "short_array":
        t = pick(lambda v: isinstance(v, list) and len(v) >= 1)
        if not t:
            return None, None
        t[0][t[1]] = t[0][t[1]][:1]                  # the exact shape DEFECT 2 produced
    elif kind == "wrong_type":
        t = pick(lambda v: isinstance(v, (int, float, str)) and not isinstance(v, bool))
        if not t:
            return None, None
        t[0][t[1]] = True if rng.random() < 0.5 else ["x"]
    elif kind == "unknown_key":
        t = pick(lambda v: isinstance(v, dict))
        tgt = d if t is None else t[0][t[1]]
        tgt["wobble"] = 1
    elif kind == "drop_required":
        t = pick(lambda v: isinstance(v, dict) and v)
        tgt = d if t is None else t[0][t[1]]
        del tgt[rng.choice(list(tgt))]
    elif kind == "neg_number":
        t = pick(lambda v: isinstance(v, (int, float)) and not isinstance(v, bool))
        if not t:
            return None, None
        t[0][t[1]] = -abs(t[0][t[1]]) - 1
    elif kind in ("tiny_number", "big_number"):
        # Both plant an out-of-range value in a slot that ALREADY holds a non-integral
        # float, which is how they stay in a `{"type": "number"}` slot.  Planting them in
        # an `{"type": "integer"}` slot would compare the two sides on a question JSON
        # cannot ask: Python distinguishes `3` from `3.0` and a JS mirror provably cannot,
        # so `-1.23e+20` reads "expected integer, got number" in Python and
        # "below the minimum 0" in JS -- a difference in the CORPUS, not in the mirror.
        # See `test_the_browser_never_writes_a_fraction_into_an_integer_slot` for the
        # containment that makes that asymmetry unreachable in practice.
        #
        # `tiny_number` is small enough that Python's `repr` uses a two-digit exponent
        # (`-1e-07`) where JS's `String` uses one (`-1e-7`); `big_number` is above `1e16`,
        # where `str(int(f))` and `repr(f)` disagree and `String` follows the wrong one.
        # Between them they are what makes the shared number formatter falsifiable.
        t = pick(lambda v: isinstance(v, float) and not v.is_integer())
        if not t:
            return None, None
        t[0][t[1]] = -1e-7 if kind == "tiny_number" else -1.2345678901234568e+20
    elif kind == "bad_id":
        t = pick(lambda v: isinstance(v, str))
        if not t:
            return None, None
        t[0][t[1]] = "9 bad id!"
    elif kind == "bad_mapkey":
        t = pick(lambda v: isinstance(v, dict) and v)
        tgt = d if t is None else t[0][t[1]]
        tgt["%%"] = rng.choice(list(tgt.values()))
    elif kind == "null_hole":
        t = pick(lambda v: True)
        if not t:
            return None, None
        t[0][t[1]] = None
    else:
        d["schema_version"] = "9.9"
    return d, kind


def _schema_cases(rng: random.Random) -> list[dict]:
    """Documents plus PYTHON'S verdict on each, computed live on every run.

    Both the shipped `.arch.json` files and their EXPANDED forms -- the expanded one is
    what the browser exports, so it is the shape the defect actually appeared in.
    """
    docs = []
    for f in ARCH_FILES:
        docs.append((f.name, json.loads(f.read_text(encoding="utf-8"))))
        docs.append((f"{f.name}:expanded", load(f).to_json(expanded=True)))
    out = []
    for name, doc in docs:
        out.append({"name": name, "doc": doc, "errors": validate_document(doc)})
        for i in range(N_SCHEMA_MUTANTS):
            m, kind = _schema_mutate(doc, rng)
            if m is None:
                continue
            out.append({"name": f"{name}#mut{i}:{kind}", "doc": m,
                        "errors": validate_document(m)})
    return out


@once
def _drawn() -> dict:
    return _layout_cases(random.Random(SEED))


@once
def _raw_layouts() -> list[dict]:
    """Every explicit layout case with its UNQUANTIZED reference."""
    return [dict(rec, layout_raw=_raw_layout(rec["nodes"], rec["segments"], **_layout_opts(rec)))
            for rec in _drawn()["layouts"]]


def bucket_cases(engine: Path, *buckets: str) -> dict:
    """Only the named buckets, so a guard says WHICH one saw the mistake and makes no other."""
    make = {"classes": _class_cases, "strings": _string_cases, "sources": _source_cases,
            "calltext": _call_text_cases, "calltyped": _call_effect_cases,
            "schema": lambda: _schema_cases(random.Random(SEED)),
            "generators": lambda: _drawn()["generators"], "layouts": lambda: _drawn()["layouts"],
            "raw": _raw_layouts, "marks": lambda: _mark_cases(random.Random(SEED))}
    return {
        "engine": str(engine),
        "edit_js": str(EDIT_JS),
        "schema_blob": export_schema(),
        "schema_version": SCHEMA_VERSION,
        "templates": _template_cases(),
        "template_default": DEFAULT_TEMPLATE,
        **{"layouts" if b == "raw" else b: make[b]() for b in buckets},
    }


def _layout_opts(rec) -> dict:
    """The keyword options one layout case carries, as `compute_layout` takes them.

    A case with no `opts` is the default fit; one with `opts` is exercising `true_scale`.
    `tests/parity.mjs` hands the SAME dict to `Q.computeLayout` as its third argument, so
    the two sides cannot disagree about which question was asked.
    """
    o = rec.get("opts") or {}
    out = {}
    if "true_scale" in o:
        out["true_scale"] = o["true_scale"]
    if "unit_nm" in o:
        out["unit_nm"] = o["unit_nm"]
    if "hold" in o:
        out["hold"] = o["hold"]
    return out


def _raw_layout(nodes, segments, **opts):
    """`compute_layout` with the OUTPUT quantizer bypassed -- and only that one.

    The internal quantizers (`_lattice_step`'s nd=9, `_bows`'s nd=3) stay, because they are
    load-bearing rather than cosmetic: `ux` feeds `PITCH_CAP / ux` and therefore `sx`, from
    which every mark descends.  The engine's `{raw: true}` means exactly the same thing; a
    `raw` that differed between the two sides would have the harness comparing two
    different questions, which is how this very assertion first failed.
    """
    return compute_layout(nodes, segments, raw=True, **opts)


def run_parity(cases: dict, tmp_path: Path, tag: str = "cases") -> dict:
    path = tmp_path / f"{tag}.json"
    path.write_text(json.dumps(cases), encoding="utf-8")
    out = subprocess.run([node, str(RUNNER), str(path)],
                         capture_output=True, text=True, timeout=900,
                         cwd=str(ROOT))
    assert out.returncode == 0, f"parity.mjs failed: {out.stderr[-3000:]}"
    path.unlink()       # a whole corpus is large, and pytest keeps the folders of three runs
    line = out.stdout.strip().splitlines()[-1]
    return json.loads(line)


def _report(r: dict) -> str:
    """A failure message that localises the drift instead of dumping a blob."""
    rows = [f"{r['mismatched']} of {r['compared']} scalars differ; "
            f"tolerance is ZERO and that is the correct number.",
            f"worst (by ulp): {json.dumps(r.get('worst'), default=str)}",
            "shapes: " + ", ".join(f"{k} x{n}" for k, n in r.get("shapes", []))]
    for s in r.get("sample", []):
        rows.append(f"  {s['kind']:10s} {s['case']:28s} {s['key']:28s} "
                    f"py={s['py']} js={s['js']}")
    return chr(10).join(rows)


# --------------------------------------------------------------------------- the tests


@requires_node
def test_the_engine_is_bit_identical_to_python(tmp_path):
    """Every layout scalar, every generator field, every count: exact, tolerance ZERO."""
    cases = build_cases()
    # anti-vacuity, PER BUCKET: a bucket that silently stopped emitting cases reads as a
    # pass, and the global `compared` floor is far too coarse to notice one going empty.
    assert len(cases["programs"]) == 4 * len(ARCH_FILES), (
        "the four listing shapes are the point of this corpus")
    assert len(cases["templates"]) == len(ARCH_FILES)
    assert len(cases["classes"]) > 50 and len(cases["strings"]) > 100
    assert len(cases["calltext"]) > 300 and sum("refused" in c for c in cases["calltyped"]) >= 12
    # TRUE SCALE is a second branch inside `_fit`; a bucket that stopped emitting it would
    # read as a pass while the branch went unmirrored.
    ts = [c for c in cases["layouts"] if (c.get("opts") or {}).get("true_scale")]
    assert len(ts) >= 4 * len(ARCH_FILES), (
        "the true-scale layout bucket is gone; `_fit`'s nm-per-unit branch is unmirrored")
    # THE HELD VIEW is the other bypass of `_fit`, and the one an edit takes on every
    # gesture; the same vacuity argument applies.
    hold = [c for c in cases["layouts"] if (c.get("opts") or {}).get("hold")]
    assert len(hold) >= 2 * len(ARCH_FILES), (
        "the held-view layout bucket is gone; `compute_layout`'s `hold` is unmirrored")
    # A DRAWING MADE LARGER (`full_size`): the dense machines reach it, on both of its sides.
    dense = [c["layout"]["g"] for c in cases["layouts"] if c["name"].startswith("dense:")]
    assert sum(g == G_FULL for g in dense) >= 3 and any(g != G_FULL for g in dense), (
        "no dense machine is drawn at full size; `full_size` is unmirrored")
    assert any(":probe:node_plural" in c["name"] for c in cases["classes"]), (
        "the node-label singular probe is gone; a whole orbit branch is uncovered")
    r = run_parity(cases, tmp_path)
    assert r.get("mismatched") == 0, _report(r)
    # anti-vacuity: a harness that compared nothing would also report 0 mismatches
    assert r["compared"] > 300000, r


@requires_node
def test_the_unquantized_intermediates_agree_too(tmp_path):
    """Quantization is a mask: rounding to 3-4 dp hides the great majority of real
    divergence, so a round-only harness would shrug at drift one edit away from visible."""
    r = run_parity(bucket_cases(ENGINE, "generators", "raw"), tmp_path, "raw")
    assert r.get("mismatched") == 0, _report(r)
    assert r["compared"] > 20000, r


#: Each entry is a plausible one-token slip, and the harness MUST report a mismatch for
#: every one.  Note what is deliberately absent: swapping the two `K_ANISO` clamp lines.
#: That looked like an obvious mutation, and it is provably a no-op -- once one clamp binds,
#: the other cannot -- so including it would have been a mutation guard that proves nothing.
#: Checked over 200,000 random (sx, sy) pairs before it was dropped.
@pytest.mark.parametrize("mutation,why", [
    ("0.55 * g", "the `_bows` clearance radius"),
    ("var kts = Math.min(sx / ts[0], sy / ts[1]);",
     "true scale's nm-per-unit fit: the pair must be the LARGEST in the required ratio "
     "that still fits inside the budget both axes passed"),
    ("K_ION = GEOM.ION_D_FRAC_ACTIVE + 0.065", "the ion radius constant"),
    ("Math.floor(v * s + 0.5) / s", "the decimal quantizer"),
    ("set.add(_q(vals[i], 9))", "the internal lattice quantizer that `sx` descends from"),
    ("Math.min(Math.trunc(cap || 0), 6)",
     "the `int(cap or 0)` truncation in site_length, which render.py had already dropped"),
    ("segments['E' + prefix + x] = _seg('E' + prefix + x, prefix + x, prefix + (x + 1),\n"
     "                                        1.0, segCap, prefix, ['highway']);",
     "the ladder highway lane's `loop` field"),
])
@requires_node
def test_the_parity_harness_catches_a_planted_drift(tmp_path, mutation, why):
    """A parity test with no mutation guard is a golden vector wearing a disguise.

    Each mutation is a plausible one-token slip -- the exact shape of error that let a JS
    ion radius survive being multiplied by 2.5 -- and the harness must report a mismatch
    for every one of them.  If any of these passes, the harness has rotted into a no-op
    and the mirror is unguarded.
    """
    src = ENGINE.read_text(encoding="utf-8")
    assert mutation in src, f"the mutation anchor moved: {why}"
    if mutation == "0.55 * g":
        broken = src.replace("0.55 * g", "0.56 * g", 1)
    elif mutation.startswith("K_ION ="):
        broken = src.replace(mutation, "K_ION = GEOM.ION_D_FRAC_ACTIVE + 0.066", 1)
    elif mutation.startswith("Math.floor(v * s"):
        broken = src.replace(mutation, "Number(v.toFixed(nd))", 1)
    elif mutation.startswith("set.add("):
        broken = src.replace(mutation, "set.add(vals[i])", 1)
    elif mutation.startswith("Math.min(Math.trunc"):
        broken = src.replace(mutation, "Math.min(cap || 0, 6)", 1)
    elif mutation.startswith("var kts ="):
        # `max` instead of `min`: the true-scale pair would be the SMALLEST that contains
        # the budget rather than the largest that fits inside it, which overflows the
        # viewport on every device whose two axes do not already agree.
        broken = src.replace(mutation, "var kts = Math.max(sx / ts[0], sy / ts[1]);", 1)
    else:
        broken = src.replace(mutation, mutation.replace(", prefix, ['highway']", ", null, ['highway']"), 1)
    assert broken != src
    hacked = tmp_path / "engine_broken.js"
    hacked.write_text(broken, encoding="utf-8")

    # BOTH modes, and the guard fires if EITHER does.  This is not belt-and-braces: one of
    # these mutations (dropping the nd=9 lattice quantizer) moves `sx` by about 1e-9, which
    # `round(sx, 4)` erases completely.  The quantized corpus reports a clean zero for it.
    # That is the concrete demonstration of why the raw mode exists -- a round-only harness
    # would certify an engine whose lattice arithmetic had silently stopped matching.
    caught = {}
    for tag, layouts in (("quantized", "layouts"), ("raw", "raw")):
        r = run_parity(bucket_cases(hacked, "generators", layouts, "marks"), tmp_path, "mut_" + tag)
        caught[tag] = r.get("mismatched", 0)
    assert caught["quantized"] > 0 or caught["raw"] > 0, (
        f"neither the quantized nor the unquantized corpus noticed a planted change to "
        f"{why}; the harness is not guarding anything. counts={caught}")


#: One-token slips in the three surfaces the classes and strings buckets exist to guard.
#: Each must be caught, and each is caught only because those buckets exist -- the
#: pre-existing corpus reports a clean zero for every one of them.
@pytest.mark.parametrize("anchor,replacement,why,buckets", [
    ("'site') out.push(nid);\n    }\n    return out.sort(_cmpStr);\n  }",
     "'site') out.push(nid);\n    }\n    return out;\n  }",
     "the sort on classParticipants' `any` branch (bucket 11)", {"classes": "classes"}),
    ("  var labels = [orbit, /s$/.test(orbit) ? orbit.slice(0, -1) : orbit];",
     "  var labels = [orbit, orbit];",
     "the singular spelling never reaching the NODE probe (bucket 11)", {"classes": "classes"}),
    ("  var orbit = own(cls, 'orbit') ? _pyStrOf(cls.orbit) : 'any';",
     "  var orbit = cls.orbit ? _pyStrOf(cls.orbit) : '';",
     "a class with no orbit key resolving to every site (bucket 11)", {"classes": "classes"}),
    ("'b': '\\b', 'f': '\\f',", "'f': '\\f',",
     "the call form's `\\b` escape (bucket 12, the READ half)", {"calltext": "calltext"}),
    ("    else if (c === '\\f') out += '\\\\f';\n", "",
     "the writer's `\\f` escape (bucket 12, the WRITE half)",
     {"strings": "strings", "calltext": "calltext"}),
    ("  if (method === 'from_template') {", "  if (false) {",
     "the from_template branch of renderStmt (bucket: call form)", {"calltext": "calltext"}),
    ("  if (tw && own(HW_KEYWORDS, tw[1])) return parseHardwareStatement(text, line);\n", "",
     "the hardware declarations, the form every machine is printed in",
     {"sources": "text", "strings": "strings"}),
    ("    else if (own(kw, n)) { if (i === args.length && i < keep) { args.push(kw[n]); delete kw[n]; } }\n", "",
     "a required argument named by keyword (it set an empty curve and said nothing)",
     {"calltyped": "calltyped"}),
    ("    refuse('got an unexpected keyword argument ' + pyRepr(k));\n", "",
     "a keyword Python's method does not take", {"calltyped": "calltyped"}),
])
@requires_node
def test_the_new_buckets_catch_a_planted_drift(tmp_path, anchor, replacement, why, buckets):
    """MUTATION GUARD for buckets 11, 12, the listing corpus and the call form.

    Each of these anchors is a line that had a real defect in it, and the differential
    corpus as it stood before this change reported ZERO for every one -- which is why the
    buckets had to be added rather than the existing ones relied on.  A guard that only
    proved "some bucket fired" would not distinguish them, so each names the buckets that
    must see it (`{cases: the kind of mismatch}`), and only those are run.
    """
    src = ENGINE.read_text(encoding="utf-8")
    assert src.count(anchor) == 1, f"the mutation anchor moved: {why}"
    hacked = tmp_path / "engine_broken.js"
    hacked.write_text(src.replace(anchor, replacement, 1), encoding="utf-8")

    r = run_parity(bucket_cases(hacked, *buckets), tmp_path, "newmut")
    for shape in buckets.values():
        assert _bucket_hits(r, shape) > 0, (
            f"the corpus did not notice a planted change to {why}; that bucket is not "
            f"guarding anything: {r.get('shapes')}")



# --------------------------------------------------------- the build bucket + its guard


def build_only_cases(engine: Path = ENGINE, edit_js: Path = EDIT_JS,
                     seed: int = SEED) -> dict:
    """Just bucket 14, so the mutation guard costs one corpus rather than fourteen."""
    rng = random.Random(seed)
    return {
        "engine": str(engine),
        "edit_js": str(edit_js),
        "schema_blob": export_schema(),
        "schema_version": SCHEMA_VERSION,
        "templates": _template_cases(),
        "template_default": DEFAULT_TEMPLATE,
        "build": _build_cases(rng),
        "build_vocabulary": {"build": sorted(BUILD_METHODS),
                             "seed": sorted(SEED_METHODS)},
    }


def _bucket_hits(r: dict, kind: str) -> int:
    """How many mismatches landed in one bucket.  `shapes` is `[kind|key, count]`."""
    return sum(n for sig, n in r.get("shapes", []) if sig.split("|", 1)[0] == kind)


@requires_node
def test_the_build_bucket_is_not_vacuous(tmp_path):
    """ONE BUCKET, BOTH SIGNS.  A build corpus that quietly stopped emitting refusals --
    or stopped emitting acceptances -- would read as a clean pass, and the refusal half is
    the ONLY half that can ever see a missing refusal."""
    cases = build_only_cases()
    built = [c for c in cases["build"] if c["error"] is None]
    refused = [c for c in cases["build"] if c["error"]]
    assert len(built) > 380, f"only {len(built)} devices Python accepts"
    assert len(refused) > 380, f"only {len(refused)} devices Python refuses"
    # every planted family must actually have planted something Python refuses; a family
    # whose mutation silently did not apply would shrink the refusal half without notice
    for family in _BAD_FAMILIES:
        got = [c for c in refused if c["name"].startswith("bad:" + family + ":")]
        assert got, f"the {family!r} mutation family produced nothing Python refuses"
    r = run_parity(cases, tmp_path, "build")
    assert r.get("mismatched") == 0, _report(r)
    assert r["compared"] > 2000, r


def test_every_build_verb_is_actually_exercised():
    """The eight from-scratch verbs, named, so a corpus that stopped reaching one says so."""
    rng = random.Random(SEED)
    used = {c["method"] for case in _build_cases(rng) for c in case["calls"]}
    missing = set(BUILD_METHODS) - used
    assert not missing, sorted(missing)
    assert {"blank_device", "from_device"} <= used


@requires_node
def test_the_js_advertises_the_python_build_vocabulary(tmp_path):
    """Derived from the dispatcher on BOTH sides, so drift is impossible by construction."""
    assert set(_js_eval(tmp_path, "QCCD.BUILD_METHODS")) == set(BUILD_METHODS)
    assert set(_js_eval(tmp_path, "QCCD.SEED_METHODS")) == set(SEED_METHODS)


#: THE MUTATION GUARD for bucket 14.  Six one-token slips on the ACCEPTED half and one on
#: the REFUSED half.  Two of the six -- `d.loop`'s `closed` default and `DeviceBuilder`'s
#: generator -- scored ZERO divergences across 400 random devices before the hand family
#: was added, because the fuzzer always passed `closed=` explicitly and always named
#: "explicit".  A corpus that never omits an optional argument cannot test its default,
#: which is why the default-argument and named-generator families are part of the spec and
#: not decoration.  The seventh is the one that would have caught the state this bucket
#: was written for: with the seal deleted the browser builds every device Python refuses,
#: and every numeric bucket stays green.
_BUILD_MUTATIONS = [
    ("kw.length === undefined ? 1.0 : _finite(kw.length, 'a segment length', 'd.segment')",
     "Math.trunc(kw.length === undefined ? 1.0 "
     ": _finite(kw.length, 'a segment length', 'd.segment'))",
     "d.segment's declared length"),
    ("kw.closed === undefined ? true : !!kw.closed", "false",
     "d.loop's `closed` DEFAULT (invisible to a corpus that always passes it)"),
    ("kw.capacity === undefined ? 0\n"
     "                  : Math.trunc(_finite(kw.capacity, 'a site capacity', 'd.' + kind))",
     "kw.capacity === undefined ? 1\n"
     "                  : Math.trunc(_finite(kw.capacity, 'a site capacity', 'd.' + kind))",
     "d.site's `capacity` default, i.e. inherit-from-zone"),
    ("args[0] === undefined ? 'explicit' : String(args[0])", "'explicit'",
     "DeviceBuilder's generator name (invisible to a corpus that always names one)"),
    ("_zoneBlock(kw.zones || _zonesOfDevice(st.builder))", "_zoneBlock(kw.zones || [])",
     "blank_device's zone inference from the device"),
    ("kw.kind === undefined ? 'ring' : String(kw.kind)", "'ring'",
     "d.loop's `kind`"),
]


@pytest.mark.parametrize("anchor,replacement,why", _BUILD_MUTATIONS)
@requires_node
def test_the_build_bucket_catches_a_planted_drift(tmp_path, anchor, replacement, why):
    """Each mutation must be caught, and caught BY BUCKET 14 rather than by a neighbour."""
    src = ENGINE.read_text(encoding="utf-8")
    assert src.count(anchor) == 1, f"the mutation anchor moved: {why}"
    hacked = tmp_path / "engine_broken.js"
    hacked.write_text(src.replace(anchor, replacement, 1), encoding="utf-8")
    r = run_parity(build_only_cases(engine=hacked), tmp_path, "buildmut")
    assert r.get("mismatched", 0) > 0, (
        f"the build corpus did not notice a planted change to {why}; it is not guarding it")
    assert _bucket_hits(r, "build") > 0, (
        f"something mismatched but not in the build bucket, so the guard proves nothing "
        f"about {why}: {r.get('shapes')}")


@requires_node
def test_deleting_the_seal_makes_the_refusal_half_go_red(tmp_path):
    """THE GUARD THAT WOULD HAVE CAUGHT TODAY'S STATE.

    Before `_sealDevice` existed, `blank_device` and `from_device` ran no schema check, no
    incidence check and no `check_structure` -- so the browser built 403 of 403 devices
    Python refuses, and every numeric bucket stayed green.  Delete the seal and the `bad:`
    family must go from zero divergences to hundreds; without this a future refactor could
    quietly drop it again and nothing would notice.
    """
    src = ENGINE.read_text(encoding="utf-8")
    anchor = """    return _sealDevice(resolveCapacities(fresh),
                       kw.name === undefined ? 'custom' : String(kw.name));"""
    assert src.count(anchor) == 2, "the two seal call sites moved"
    hacked = tmp_path / "engine_unsealed.js"
    hacked.write_text(src.replace(anchor, "    return resolveCapacities(fresh);"),
                      encoding="utf-8")
    r = run_parity(build_only_cases(engine=hacked), tmp_path, "unsealed")
    # MEASURED: 334 of the 382 refusals go dark.  The other 48 are refused before the seal
    # ever runs -- by `d.junction`'s kwarg check, by the coordinate-arity check, by
    # `no_builder`, by the seeded-state check and by the unknown-verb dispatcher -- so the
    # floor is stated as what the seal is actually responsible for, not as the whole half.
    assert _bucket_hits(r, "build") > 300, (
        f"deleting the seal cost only {_bucket_hits(r, 'build')} divergences; the refusal "
        f"half of the build bucket is not doing its job: {r.get('shapes')}")


def _js_eval(tmp_path: Path, expr: str):
    """Ask the engine directly, the way `test_advertised_methods_are_dispatchable` does."""
    script = tmp_path / "probe.mjs"
    script.write_text(
        "import fs from 'fs';\n"
        f"new Function(fs.readFileSync({json.dumps(str(EDIT_JS))}, 'utf8'))();\n"
        f"new Function(fs.readFileSync({json.dumps(str(ENGINE))}, 'utf8'))();\n"
        f"process.stdout.write(JSON.stringify({expr}));\n", encoding="utf-8")
    out = subprocess.run([node, str(script)], capture_output=True, text=True, timeout=120,
                         cwd=str(ROOT))
    assert out.returncode == 0, out.stderr[-2000:]
    return json.loads(out.stdout)


# --------------------------------------------------------- the rules bucket + its guard


def rules_only_cases(engine: Path = ENGINE, edit_js: Path = EDIT_JS) -> dict:
    """Just bucket 15, so the mutation guard costs one corpus rather than fifteen."""
    return {
        "engine": str(engine),
        "edit_js": str(edit_js),
        "schema_blob": export_schema(),
        "schema_version": SCHEMA_VERSION,
        "templates": _template_cases(),
        "template_default": DEFAULT_TEMPLATE,
        "rules": _rule_cases(),
        "browser_set": list(BROWSER_SET),
    }


@requires_node
def test_the_rules_bucket_is_not_vacuous(tmp_path):
    """A corpus of clean architectures compares two empty lists and calls that agreement.

    Every rule the browser mirrors must have at least one case where PYTHON reports a
    violation, or that rule is untested however green the bucket looks.
    """
    cases = rules_only_cases()
    tot: dict[str, int] = {}
    for c in cases["rules"]:
        for r, n in c["python"].items():
            tot[r] = tot.get(r, 0) + n
    for rule in ("R1", "R6", "R6b", "R7", "R7c", "R19", "R20", "R21", "R22"):
        assert tot.get(rule, 0) > 0, f"no case in the corpus trips {rule}: {tot}"
    # The size floors were measured with the deck's rule cases in the corpus.  Without the
    # visualizer they leave (`HAVE_DECK`), and the rest measured 1,067 violations over
    # 1,213 comparisons -- still far from vacuous, so the floor drops rather than the test.
    floor = 3000 if HAVE_DECK else 500
    assert sum(tot.values()) > floor, tot
    assert any(not c["python"] for c in cases["rules"]), (
        "every case fails something; a mirror that reported a violation for EVERY cycle "
        "would pass, and the clean cases are what refuse that")
    r = run_parity(cases, tmp_path, "rules")
    assert r.get("mismatched") == 0, _report(r)
    assert r["compared"] > floor, r


def test_the_geometry_half_of_the_lint_bucket_is_not_vacuous():
    """A corpus of clean drawings compares two empty lists and calls that agreement.

    Every shipped architecture is clean geometry -- that is what shipping it means -- so
    R19, R20 and R21 have to be given something broken, and each of the three has to be
    broken by at least one case or it is untested however green the bucket looks.
    """
    tot: dict[str, int] = {}
    for c in _lint_cases():
        for v in c.get("geometry", ()):
            tot[v["rule"]] = tot.get(v["rule"], 0) + 1
    for rule in ("R19", "R20", "R21"):
        assert tot.get(rule, 0) > 0, f"no lint case in the corpus trips {rule}: {tot}"
    assert any(not c.get("geometry") for c in _lint_cases()), (
        "every case has broken geometry; a mirror that reported a violation for EVERY "
        "node would pass, and the clean architectures are what refuse that")


#: THE MUTATION GUARDS for bucket 15.  The first two are the defects a prototype of this
#: mirror actually had -- BOTH reported 864 where Python reported 1,728, and BOTH kept the
#: verdict identical, which is why the bucket compares counts and message multisets.
_RULE_MUTATIONS_JS = [
    ("    c2lrNow = null; chainNow = null; bgNow = null;\n    if (!onCycle) return;",
     "    c2lrNow = null; chainNow = null; bgNow = null;\n    if (!onCycle || type !== 'simd') return;",
     "judging TRANSPORT CYCLES ONLY -- Python builds a CycleView for every instruction, "
     "so a gate-only programme would report 'R1 passed'"),
    ("w.over = nOver ? Object.keys(over) : NONE;",
     "w.over = nOver ? Object.keys(over).filter(function (n) { "
     "return (occBefore[n] || 0) < (occ[n] || 0); }) : NONE;",
     "enumerating only the nodes that GAINED an ion this cycle -- Python re-reports a "
     "node every cycle it stays over capacity, whether or not anything moved there"),
    ("if (v > c) { if (!was) { over[n] = true; nOver++; } }",
     "if (v >= c) { if (!was) { over[n] = true; nOver++; } }",
     "R1's comparison, `>` for `>=`"),
    ("qStart === null ? q : qStart",
     "q",
     "R7's QUANTA PHASE -- reading `q` after this cycle's own anomalous term instead of "
     "the snapshot taken before it"),
    ("  return !!z[capability];",
     "  return true;",
     "R6's capability lookup"),
    ("if (n > budget) {",
     "if (n > budget * 1000) {",
     "R7's budget comparison"),
    # ...and the four rules that judge the DRAWING and the WAVEFORM, one plant per branch
    # that can be wrong on its own.  Every one of these leaves the verdict identical on
    # the cases it changes -- still "illegal", still the same rule id -- and changes only
    # how many violations are enumerated or exactly what the message says, which is what
    # the count-and-multiset comparison is for.  Three candidate plants were DROPPED here
    # because the corpus did not notice them, and each was answered by making a case
    # sharper rather than by keeping a guard that guards nothing: an inclusive
    # `_pointOnSegment` (no node in the corpus sits exactly at a rail end), a 1-degree R20
    # tolerance (until the r20 case asked for 90.5 against a 90-degree corner), and a
    # collapsed spur direction (until the r22 spur case docked AND undocked).
    ("    if (d > maxDeg) {",
     "    if (d > maxDeg + 1) {",
     "R19's degree comparison -- a mirror one rail more permissive than Python"),
    ("        if (ang < minAng - 1e-3) {",
     "        if (ang < minAng - 1.0) {",
     "R20's angle tolerance, R20_TOL_DEG's thousandth of a degree for a whole degree"),
    ("  if (Math.abs(cross) > RAIL_EPS * Math.sqrt(l2)) return false;",
     "  if (Math.abs(cross) > 0.5 * Math.sqrt(l2)) return false;",
     "R21's coincidence tolerance -- 1e-6 of a lattice unit for half of one, which turns "
     "'this node is ON the rail' into 'this node is NEAR the rail'"),
    ("      if (bb[0] > ba[2] || bb[2] < ba[0] || bb[1] > ba[3] || bb[3] < ba[1]) continue;",
     "      if (true) continue;",
     "R21's crossing pass, which the bounding-box reject must ACCELERATE and never decide"),
    ("      return loop + ':' + (d < 0 ? '-' : '+') + Math.abs(d);",
     "      return loop + ':' + Math.abs(d);",
     "the sign in R22's path label -- `action_label`'s `{delta:+d}`, which is what tells "
     "two ions driven in opposite directions apart"),
    ("    return own(on, m.src) ? 'spur:inward' : 'spur:outward';",
     "    return 'spur:inward';",
     "R22's spur direction, docking and undocking given the same label"),
    ("      _loopRails(w)[own(on, m.src) ? m.dst : m.src] === 1) {",
     "      true) {",
     "R22's spur test without the dead end: a chord between two loop nodes taken for a "
     "spur, so two ions leaving two chords in opposite directions share `spur:outward` "
     "(issue #18)"),
    ("  return sx + sy + '@' + r;",
     "  return sx + sy;",
     "R22's direction label without its angle: the sign-only label under which hops at 30 "
     "and 60 degrees shared a waveform (issue #19)"),
    ("  if (deg < 0.0) deg += 360.0;",
     "",
     "the direction angle's range, [0, 360) and not atan2's (-180, 180]"),
    ("  if (w.type !== 'simd' || !w.nmv || w.directControl) return [];",
     "  if (w.type !== 'simd' || !w.nmv) return [];",
     "R22's control-model gate: a directly-addressed plane is not broadcast and R22 does "
     "not apply to it at all"),
    ("    var sig = cls + ' ' + labels.join(',');",
     "    var sig = cls + ' ' + labels[0];",
     "R22's motion signature, keeping only the FIRST hop -- a multi-hop cycle whose ions "
     "diverge after the first segment then looks uniform"),
]


@pytest.mark.parametrize("anchor,replacement,why", _RULE_MUTATIONS_JS)
@requires_node
def test_the_rules_bucket_catches_a_planted_drift(tmp_path, anchor, replacement, why):
    src = ENGINE.read_text(encoding="utf-8")
    assert src.count(anchor) == 1, f"the mutation anchor moved: {why}"
    hacked = tmp_path / "engine_broken.js"
    hacked.write_text(src.replace(anchor, replacement, 1), encoding="utf-8")
    r = run_parity(rules_only_cases(engine=hacked), tmp_path, "rulesmut")
    if not r.get("mismatched", 0) and not HAVE_DECK:
        # some drifts show only on the deck's replay (measured: the over-capacity
        # re-report goes unnoticed without it), so a miss here is a gap, not a pass
        pytest.skip(f"{NO_DECK}; only the deck cases exercise {why}")
    assert r.get("mismatched", 0) > 0, (
        f"the rules corpus did not notice a planted change to {why}; it is not guarding it")
    assert _bucket_hits(r, "rules") > 0, (
        f"something mismatched but not in the rules bucket, so the guard proves nothing "
        f"about {why}: {r.get('shapes')}")


@requires_node
def test_the_browser_rule_set_is_derived_on_both_sides(tmp_path):
    """`BROWSER_SET` in Python and `mirroredRules()` in JS must be the same 21 rules.

    The JS side is derived from `RULE_FNS` plus the checked-by-construction rules,
    so a rule that is advertised-but-undispatchable is impossible there; this is what
    stops the PYTHON side shipping a `rule_checksum` entry for a rule nothing checks.
    """
    assert set(_js_eval(tmp_path, "QCCD.MIRRORED_RULES")) == set(BROWSER_SET)
    from qccd.verify.rules import RULE_STATEMENTS
    assert set(BROWSER_SET) <= set(RULE_STATEMENTS), (
        "the browser claims a rule qccd.verify.rules does not define")


# ------------------------------------------------------- the prog bucket + its guard


def prog_only_cases(engine: Path = ENGINE, edit_js: Path = EDIT_JS) -> dict:
    """Just bucket 16, so the mutation guard costs one corpus rather than sixteen."""
    return {
        "engine": str(engine),
        "edit_js": str(edit_js),
        "schema_blob": export_schema(),
        "schema_version": SCHEMA_VERSION,
        "templates": _template_cases(),
        "template_default": DEFAULT_TEMPLATE,
        "prog": _prog_cases(),
        "progtext": _prog_text_cases(),
        "prog_frame_fields": list(PROG_FRAME_FIELDS),
        "program_methods": list(PROGRAM_METHODS),
    }


def test_every_program_verb_is_exercised():
    """All twelve authoring verbs, named, so a corpus that stopped reaching one says so."""
    used = {r["method"] for c in _prog_cases() for r in c["records"]}
    missing = set(PROGRAM_METHODS) - used
    assert not missing, sorted(missing)


@requires_node
def test_the_prog_bucket_is_not_vacuous(tmp_path):
    """BOTH SIGNS.  Programmes Python lowers AND programmes Python refuses before any
    replay -- the second half is where the browser's error strip either says what
    `python -m qccd` says or says something else."""
    cases = prog_only_cases()
    built = [c for c in cases["prog"] if c["error"] is None]
    refused = [c for c in cases["prog"] if c["error"]]
    assert len(built) >= 12, len(built)
    assert len(refused) >= 15, len(refused)
    n_frames = sum(len(c["frames"] or ()) for c in built)
    assert n_frames > 80, f"the corpus lowers almost nothing ({n_frames} frames)"
    r = run_parity(cases, tmp_path, "prog")
    assert r.get("mismatched") == 0, _report(r)
    assert r["compared"] > 600, r


#: THE MUTATION GUARD for bucket 16.  The first is the one that matters most and the one
#: that motivates diffing frames rather than totals: planting it was MEASURED to leave
#: cost, steps, us, every per-ion quantum AND `validateProgram` completely unchanged,
#: because `rotate_cw` and `rotate_ccw` both declare `entails: ()`.
_PROG_MUTATIONS = [
    ("cls = (cls === null || cls === undefined) ? (delta >= 0 ? 'rotate_cw' : 'rotate_ccw')",
     "cls = (cls === null || cls === undefined) ? 'rotate_cw'",
     "the rotation DIRECTION, which lives in the class name and nowhere else -- invisible "
     "to every total and to validateProgram"),
    ("broadcast: !list.length", "broadcast: false",
     "`cool()` with no ions is a BROADCAST (R7c reads it)"),
    ("_emitFrame(ctx, { type: 'gate', cls: null, mode: 'intra', pairs: pp,",
     "_emitFrame(ctx, { type: 'gate', cls: null, mode: null, pairs: pp,",
     "a gate's mode, which R4b judges"),
    ("for (var i = 0; i < nodes.length; i++) place[prefix + i] = nodes[i];",
     "for (var i = 0; i < nodes.length; i++) place['d' + i] = nodes[i];",
     "`fill(loop, prefix)`'s prefix"),
    ("if (s.a === node) node = s.b;", "if (false) node = s.b;",
     "the `via` -> node-path walk, which is what the cost model charges"),
    ("kw.prefix === undefined ? 'd' : String(kw.prefix)", "'d'",
     "fill's keyword prefix"),
]


@pytest.mark.parametrize("anchor,replacement,why", _PROG_MUTATIONS)
@requires_node
def test_the_prog_bucket_catches_a_planted_drift(tmp_path, anchor, replacement, why):
    src = ENGINE.read_text(encoding="utf-8")
    assert src.count(anchor) == 1, f"the mutation anchor moved: {why}"
    hacked = tmp_path / "engine_broken.js"
    hacked.write_text(src.replace(anchor, replacement, 1), encoding="utf-8")
    r = run_parity(prog_only_cases(engine=hacked), tmp_path, "progmut")
    assert r.get("mismatched", 0) > 0, (
        f"the prog corpus did not notice a planted change to {why}")
    assert _bucket_hits(r, "prog") + _bucket_hits(r, "progtext") > 0, (
        f"something mismatched but not in the programme bucket: {r.get('shapes')}")


@pytest.mark.parametrize("anchor,replacement,bucket", [
    ("  if (tw && own(TT_KEYWORDS, tw[1])) return parseTargetStatement(text, line);", "", "progtext"),
    ("  if (_isName(p, 'p') && _peekOp(p, 1) === '.') {", "  if (false) {", "calltext"),
], ids=["the printed form", "the call form"])
@requires_node
def test_deleting_a_reader_of_programmes_breaks_the_text_lane(tmp_path, anchor, replacement, bucket):
    """THE TEXT-LANE GUARD.  A programme is read in two forms, `gate MS d0,d1 @S0;` and
    `p.gate("MS", ...)`.  Remove either production from `_parseStatement` and its statements stop
    parsing -- which must be reported as a PARSE ERROR rather than as a byte diff between two
    empty statement lists."""
    src = ENGINE.read_text(encoding="utf-8")
    assert src.count(anchor) == 1, f"the production moved: {anchor}"
    hacked = tmp_path / "engine_noprog.js"
    hacked.write_text(src.replace(anchor, replacement, 1), encoding="utf-8")
    cases = {**prog_only_cases(engine=hacked), "prog": [], "calltext": _call_text_cases()}
    r = run_parity(cases, tmp_path, "progtextmut")
    assert _bucket_hits(r, bucket) > 0, (
        f"the text lane read a programme without its reader: {r.get('shapes')}")


def _signature_text(fn, skip: tuple[str, ...] = ()) -> str:
    """A signature as `engine.js::CALL_PARAMS` writes it."""
    import inspect
    out, only = [], False
    for p in inspect.signature(fn).parameters.values():
        if p.name in skip:
            continue
        if p.kind is p.VAR_KEYWORD:
            out.append("**")
        elif p.kind is p.VAR_POSITIONAL:
            only = True
            out.append(f"*{p.name}")
        else:
            if p.kind is p.KEYWORD_ONLY and not only:
                only = True
                out.append("*")
            out.append(p.name + ("" if p.default is p.empty else "="))
    return " ".join(out)


@requires_node
def test_the_call_form_binds_arguments_as_python_does(tmp_path):
    """The parser's table of parameters IS Python's signatures, name for name."""
    from qccd.api import Machine, Program
    from qccd.arch import DeviceBuilder
    from qccd.arch.edit import MUTATE
    want = {n: _signature_text(getattr(Machine, n), ("self",)) for n in sorted(MUTATE) + ["blank"]}
    want |= {g: _signature_text(getattr(Machine, g), ("self",)) for g in GENERATORS if hasattr(Machine, g)}
    want |= {f"d.{n}": _signature_text(getattr(DeviceBuilder, n), ("self",))
             for n in ("site", "junction", "segment", "loop")}
    want["DeviceBuilder"] = _signature_text(DeviceBuilder.__init__, ("self",))
    assert _js_eval(tmp_path, "QCCD.CALL_PARAMS") == want
    assert _js_eval(tmp_path, "QCCD.PROGRAM_PARAMS") == {
        n: _signature_text(getattr(Program, n), ("self",)) for n in PROGRAM_METHODS}


@requires_node
def test_advertised_methods_are_dispatchable(tmp_path):
    """ADVERTISED IMPLIES DISPATCHABLE, probed directly rather than diffed.

    `methods()` feeds the "(have: ...)" text of both refusal messages, and it used to be a
    hand-written array beside the `CALLS` object it claimed to describe.  They disagreed:
    the engine refused `from_template` with a message that listed `from_template`.

    THIS MUST BE A DIRECT PROBE.  Measured: re-hard-coding `methods()` as a list that
    happens to match `CALLS` -- the precise shape of the shipped defect -- is invisible to
    every differential bucket (0, 0, 0).  Only asking the dispatcher catches it.
    """
    script = (
        "globalThis.QCCDEdit=require('./qccd/viz/js/edit.js');"
        "const Q=require('./qccd/viz/engine.js');"
        "const bad=[];"
        "for (const m of Q.methods()) {"
        "  try { Q.apply(null, {method:m, args:[], kwargs:{}}); }"
        "  catch (e) { if (e.code === 'unknown_method') bad.push(m); }"
        "}"
        "console.log(JSON.stringify({bad, methods: Q.methods(),"
        " seed: Q.SEED_METHODS, mutate: Q.MUTATE_METHODS, build: Q.BUILD_METHODS}));")
    out = subprocess.run([node, "-e", script], capture_output=True, text=True,
                         cwd=str(ROOT), timeout=120)
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout)
    assert not got["bad"], f"advertised-but-not-dispatchable: {got['bad']}"

    from qccd.arch.edit import BUILD, MUTATE, SEED
    assert set(got["methods"]) == set(SEED | MUTATE | BUILD), (
        f"only in js: {sorted(set(got['methods']) - set(SEED | MUTATE | BUILD))}; "
        f"only in python: {sorted(set(SEED | MUTATE | BUILD) - set(got['methods']))}")
    # and the three kind lists are a partition of what dispatches, not three more lists
    assert set(got["seed"]) == set(SEED)
    assert set(got["build"]) == set(BUILD)
    assert set(got["mutate"]) == set(MUTATE)


@requires_node
def test_the_js_covers_every_emitted_statement(tmp_path):
    """L0: the vocabulary is COMPUTED from the shipped listings, never hand-listed.

    Add a thirteenth method to `listing.py` and this goes red naming the method, before
    any numeric diff runs.  Costs zero maintenance.

    The vocabulary is harvested from ALL FOUR listing shapes.  Built from `template=None`
    alone it never contained `from_template` at all, so the method the engine advertised
    and could not dispatch was invisible here too.
    """
    archs = [load(f) for f in ARCH_FILES]
    vocab = statement_vocabulary(archs)
    for f in ARCH_FILES:
        arch = load(f)
        stem = f.stem.replace(".arch", "")
        for _label, listing in _listing_shapes(arch, stem):
            vocab |= {str(l.call["method"]) for l in listing.lines
                      if l.kind == "call" and l.call}
    # plus the statements only an EDITED architecture emits, pulled in by editing rather
    # than by anyone typing them
    from qccd.api import Machine
    m = Machine.load(ARCH_FILES[0])
    m.move_site(next(iter(m.arch.device.nodes)), 0.5, 0.25)
    vocab |= statement_vocabulary([m.arch])
    assert {"from_template", "from_device", "blank_device"} <= vocab, (
        "the four listing shapes no longer emit the seed verbs, so this test would pass "
        "for the wrong reason")
    out = subprocess.run(
        [node, "-e",
         "globalThis.QCCDEdit=require('./qccd/viz/js/edit.js');"
         "const Q=require('./qccd/viz/engine.js');"
         "console.log(JSON.stringify({m:Q.methods(),g:Q.generators()}));"],
        capture_output=True, text=True, cwd=str(ROOT), timeout=120)
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout)
    missing = vocab - set(got["m"])
    assert not missing, f"the JS interpreter implements none of: {sorted(missing)}"
    assert set(got["g"]) == set(GENERATORS), (
        f"generator sets differ: python={sorted(GENERATORS)} js={sorted(got['g'])}")


#: THE PAGES THIS REPOSITORY RENDERS, as (what it is, glob under `out/`, the command that
#: writes it).  Everything else under `out/` belongs to something else and is out of scope
#: -- see `_regen_pages`.
#:
#: The command is part of the entry because `qccd regen` does NOT write them all: the
#: course pages are `qccd tutorial`'s, and saying "run regen" for those sends whoever hits
#: this straight past the fix.  (Which it did, on 2026-09-19: `tutorial/` happened to be
#: current when this table was first measured, so the wrong command went in unnoticed.)
REGEN_SETS = (
    ("the demo devices", "*__*__*.html", "python -m qccd regen"),
    ("the studio", "studio.html", "python -m qccd regen"),
    ("the hand-checkable examples", "verify/*.html", "python -m qccd regen"),
    ("the course", "tutorial/*.html", "python -m qccd tutorial -o out/tutorial"),
)


def _regen_pages() -> list[Path]:
    """The emitted pages this build owns, with a positive control on every group.

    `out/` is not a directory of this repository's outputs; it is where everything lands.
    Site-build STAGING COPIES (`out/site-deploy`, `out/site-classical`, ...) sit beside
    them, and a staging copy preserves the bytes of a past build on purpose -- a site build
    copies entry pages verbatim instead of rendering them, so such a copy is stale by
    construction the instant the engine changes and is SUPPOSED to be.  Scratch dumps
    (`negfix.html`, `studio_ring.html`, the 08-23 `*.metal.html`) are nobody's output any
    more either.  Asserting on those asks a snapshot not to be a snapshot.

    Each glob must match at least one page.  A scan that quietly matches nothing passes
    every assertion in the caller and reports a green that means "there was nothing to
    look at" -- which is the exact failure these tests exist to catch, turned inward.
    """
    out: list[Path] = []
    for what, pattern, cmd in REGEN_SETS:
        got = [q for q in sorted(OUT_DIR.glob(pattern))
               if '<script id="data"' in q.read_text(encoding="utf-8", errors="replace")]
        assert got, (
            f"no pages matched {pattern!r} ({what}); either `{cmd}` has not run in this "
            f"tree or the glob is stale -- an empty scan is not a pass")
        out += got
    return out


def _command_for(page: Path) -> str:
    """The command that rewrites `page`, for a failure message that can be acted on."""
    for what, pattern, cmd in REGEN_SETS:
        if page in set(OUT_DIR.glob(pattern)):
            return cmd
    return "python -m qccd regen"


@requires_node
def test_the_page_inlines_this_exact_engine():
    """The bytes under test must be the bytes that ship.

    Same file in the page and in the harness makes a second copy structurally impossible
    rather than conventionally avoided.  Without this, a `render.py` change that pasted a
    fork of the engine would leave the parity test passing while the page ran the fork.
    """
    # the pages THIS BUILD owns, not everything that has ever been written under `out/`
    pages = _regen_pages()
    # EVERY file `render.py` inlines, asked of `render.py` rather than retyped here.  This
    # was a literal naming three of them; `js/transit.js` joined `ENGINE_JS` on 2026-09-19
    # and the literal did not, so a stale copy of it would have passed unnoticed.
    from qccd.viz.render import EDITOR_JS, ENGINE_JS
    names = tuple(ENGINE_JS) + tuple(EDITOR_JS)
    assert len(names) >= 5, f"only {len(names)} inlined file(s): {names}"
    src = [("qccd/viz/" + n, (ROOT / "qccd" / "viz" / n).read_text(encoding="utf-8"))
           for n in names]
    stale = []
    for p in pages:
        html = p.read_text(encoding="utf-8")
        missing = [n for n, t in src if t not in html]
        if missing:
            stale.append(f"  {p.relative_to(OUT_DIR)}: stale {', '.join(missing)}"
                         f"  -- rebuild with `{_command_for(p)}`")
    assert not stale, ("emitted pages do not carry the shipped JavaScript verbatim:\n"
                       + "\n".join(stale))
    assert len(pages) >= 18, (
        f"only {len(pages)} page(s) checked; regen writes ten demo devices, the studio, "
        f"seven verify pages and the course")


def test_layout_py_uses_only_portable_arithmetic():
    """`math.hypot`, the builtin `sum()` over floats and `round()` must stay OUT.

    All three have natural JS translations that are WRONG, and each broke a real device:
    `math.hypot` and `Math.hypot` miss by an ulp in opposite directions and that ulp
    reaches `g`, from which every mark is a fraction; CPython >= 3.12 compensates `sum()`
    and no JS loop reproduces it, which flipped the SIGN of a bow; and `round()` is
    half-to-even where every JS idiom is not.

    An AST walk rather than a grep, so the docstrings that EXPLAIN the ban do not trip it.
    This fails at the point of the mistake instead of three commits later when someone
    happens to run the fuzz.
    """
    src = (ROOT / "qccd" / "viz" / "layout.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    bad = []
    for node_ in ast.walk(tree):
        if not isinstance(node_, ast.Call):
            continue
        f = node_.func
        if isinstance(f, ast.Attribute) and f.attr == "hypot":
            bad.append((node_.lineno, "math.hypot -> use _hyp"))
        if isinstance(f, ast.Name) and f.id == "sum":
            bad.append((node_.lineno, "sum() -> use _fsum"))
        if isinstance(f, ast.Name) and f.id == "round":
            bad.append((node_.lineno, "round() -> use _q"))
    assert not bad, (
        "qccd/viz/layout.py is mirrored in qccd/viz/engine.js and the two are asserted "
        "BIT-IDENTICAL. These calls have no bit-identical JS translation:\n  "
        + "\n  ".join(f"line {ln}: {msg}" for ln, msg in bad))


@pytest.mark.skipif(sys.version_info < (3, 12), reason="sum() gained Neumaier compensation in 3.12")
def test_the_sum_trap_is_real_on_this_interpreter():
    """Documents the failure `_fsum` guards against, and proves it is live here.

    On CPython < 3.12 the compensation does not exist and a developer would see a green
    parity run for the wrong reason, so this states the version dependency out loud.
    """
    xs = [800.0] * 160
    acc = 0.0
    for v in xs:
        acc += v
    # they agree on this easy case; the point is that the guard is version-conditional
    assert sum(xs) == acc
    hard = [0.1] * 10 + [1e16, -1e16]
    naive = 0.0
    for v in hard:
        naive += v
    assert sum(hard) != naive, (
        "the builtin sum() is NOT compensated on this interpreter; _fsum is still "
        "required, but this test cannot demonstrate why")


# --------------------------------------------------------------- the schema mirror


#: Plausible one-token slips in `engine.js::_schemaWalk`.  Each is the shape of mistake
#: that would let one CLASS of unloadable document out of the browser while every other
#: class stayed caught -- which is exactly how DEFECT 3 shipped: `set_curve` validated
#: nothing at all, and nothing noticed because nothing was looking.
_SCHEMA_MUTATIONS_JS = [
    ("spec.enum.indexOf(value) < 0",
     "the enum check itself -- the DEFECT 3 hole, verbatim"),
    ("own(spec, 'min') && value.length < spec.min",
     "the array minimum -- the DEFECT 2 hole, verbatim"),
    ("if (!own(value, req[i])) errors.push",
     "the required-key check"),
    ("!_schemaMatch(spec.pattern, value)",
     "the id-pattern check"),
    # NOT LISTED: the `'^(?:' + pat + ')'` start anchor.  Every pattern in ARCH_SCHEMA
    # already carries its own `^`, so removing the wrapper is a no-op against the schema
    # that actually ships and the guard would pass for the wrong reason.  It stays in
    # engine.js because a future pattern without `^` must not silently change meaning;
    # what guards it is `!_schemaMatch(spec.pattern, value)` above, which IS falsifiable.
    ("if (Number.isInteger(x) && Math.abs(x) < 1e16) return String(x);",
     "the shared number formatter that keeps the two messages byte-identical"),
]


@requires_node
@pytest.mark.parametrize("mutation, why", _SCHEMA_MUTATIONS_JS,
                         ids=[m[0][:28] for m in _SCHEMA_MUTATIONS_JS])
def test_the_schema_bucket_catches_a_planted_drift(tmp_path, mutation, why):
    """The mutation guard for the eleventh bucket.

    The schema VALUES cannot drift -- they are shipped, not copied.  The WALKER can, and a
    walker that skipped one node type would be indistinguishable from a correct one on
    every valid document.  Break each check in turn; the bucket must notice every time.
    """
    src = ENGINE.read_text(encoding="utf-8")
    assert mutation in src, f"the mutation anchor moved: {why}"
    if mutation == "spec.enum.indexOf(value) < 0":
        broken = src.replace(mutation, "false", 1)
    elif mutation == "own(spec, 'min') && value.length < spec.min":
        broken = src.replace(mutation, "false", 1)
    elif mutation == "if (!own(value, req[i])) errors.push":
        broken = src.replace(mutation, "if (false) errors.push", 1)
    elif mutation == "!_schemaMatch(spec.pattern, value)":
        broken = src.replace(mutation, "false", 1)
    elif mutation == "'^(?:' + pat + ')'":
        broken = src.replace(mutation, "'(?:' + pat + ')'", 1)
    else:
        broken = src.replace(mutation, "return String(x);", 1)
    assert broken != src

    hacked = tmp_path / "engine_broken.js"
    hacked.write_text(broken, encoding="utf-8")
    r = run_parity(bucket_cases(hacked, "schema"), tmp_path, "schema_mut")
    shapes = dict(r.get("shapes", []))
    assert r.get("mismatched", 0) > 0, (
        f"the schema bucket did not notice a planted change to {why}; it is guarding "
        f"nothing. report={_report(r)}")
    assert any(k.startswith("schema|") for k in shapes), (
        f"something mismatched but not in the schema bucket, so the guard proves nothing "
        f"about the walker. shapes={shapes}")


@requires_node
def test_the_engine_carries_no_schema_constant_of_its_own(tmp_path):
    """The structural half of the anti-drift argument, as an assertion.

    A hand-copied enum is a second source of truth and this codebase has been bitten by it
    repeatedly -- `var SCHEMA_VERSION = '0.2'` was the last survivor.  The engine must now
    be UNABLE to answer a schema question without the shipped blob, so the failure mode of
    a page emitted without one is a loud refusal at boot rather than a validator that
    quietly passes everything.
    """
    import re
    # strip comments first: this file EXPLAINS the constant it deleted, and a scan that
    # could not tell an explanation from a declaration would forbid saying why.
    src = ENGINE.read_text(encoding="utf-8")
    code = re.sub(r"//.*", "", src)
    assert not re.search(r"var\s+SCHEMA_VERSION\s*=", code), (
        "the hand-copied schema version is back; it must come from D.schema")
    # `qccdsim_jones` and `local` are the DEFAULT arguments of `CurvePoint.table` and
    # `Machine.set_curve(table=...)` -- mirrors of a Python signature, not of the enum, and
    # the same category as `_generator_defaults()`.  They are named here so that adding a
    # third exemption is a deliberate edit rather than a widening of the rule.
    SIGNATURE_DEFAULTS = {"qccdsim_jones", "local"}
    for table in TABLES:
        if table in SIGNATURE_DEFAULTS:
            continue
        assert f"'{table}'" not in code, (
            f"the engine names the table {table!r} as a literal; the enum ships as data")
    # ...and no ARCHITECTURE STEM either.  `Machine.ring(...)` falls back to
    # `api.DEFAULT_TEMPLATE` when no template is named; the engine gets that through
    # `setTemplates(map, default)` off the data blob rather than writing the stem down,
    # which is the same category of second-source-of-truth as the schema version was.
    assert DEFAULT_TEMPLATE not in GENERATORS, (
        "the default template shares a name with a generator, so this scan would be "
        "checking the wrong literal")
    for quoted in (f"'{DEFAULT_TEMPLATE}'", f'"{DEFAULT_TEMPLATE}"'):
        assert quoted not in code, (
            f"the engine names {DEFAULT_TEMPLATE!r} as a literal; the default template "
            f"ships as data (D.template_default), off api.DEFAULT_TEMPLATE")

    script = (
        "const fs=require('fs');"
        "new Function(fs.readFileSync(%r,'utf8'))();"
        "new Function(fs.readFileSync(%r,'utf8'))();"
        "const Q=globalThis.QCCD;"
        "let threw=0;"
        "try{Q.validateDocument({});}catch(e){threw++;}"
        "try{Q.schemaVersion();}catch(e){threw++;}"
        "console.log(threw);"
    ) % (str(EDIT_JS).replace("\\", "/"), str(ENGINE).replace("\\", "/"))
    out = subprocess.run([node, "-e", script], capture_output=True, text=True,
                         timeout=120, cwd=str(ROOT))
    assert out.returncode == 0, out.stderr[-2000:]
    assert out.stdout.strip() == "2", (
        "an engine with no schema loaded answered a schema question anyway, which means "
        "it is carrying a copy: " + out.stdout)


def test_every_emitted_page_carries_the_live_schema():
    """The page's blob must hold the schema THIS build validates with.

    Shipping the schema is only worth anything if the shipped copy is the LIVE one; a
    stale blob would be a hand-copied enum with extra steps.  The failure message says
    "rebuild the pages" because that is genuinely the whole fix -- there is nothing to
    edit by hand any more, which is the point.
    """
    import re
    if not OUT_DIR.exists():
        pytest.skip("no emitted pages to check")
    # same scope, same reason: a staging copy ships the schema of the build that made it
    pages = _regen_pages()
    want = json.dumps(export_schema(), separators=(",", ":"), sort_keys=True)
    for p in pages:
        html = p.read_text(encoding="utf-8")
        m = re.search(r'<script id="data"[^>]*>(.*?)</script>', html, re.S)
        assert m, f"{p.name}: no data blob"
        blob = json.loads(m.group(1))
        assert "schema" in blob, f"{p.name}: emitted without the schema"
        got = json.dumps(blob["schema"], separators=(",", ":"), sort_keys=True)
        assert got == want, (
            f"{p.name} ships a schema this build does not validate with; "
            f"rebuild the pages")


@pytest.mark.parametrize("path", ARCH_FILES, ids=lambda p: p.stem)
def test_the_listing_replays_through_the_whitelist(path):
    """The Python half of L2, as its own assertion: `apply_program` on `call` records
    ALONE reproduces every shipped architecture with a zero structural diff."""
    arch = load(path)
    listing = architecture_listing(arch, verify=False)
    calls = [dict(l.call) for l in listing.lines if l.kind == "call" and l.call]
    assert calls, "a listing with no calls would make this vacuous"
    rebuilt = apply_program(calls).arch
    assert architecture_diff(arch, rebuilt) == []
    assert canonical(rebuilt.to_json(expanded=True)) == canonical(arch.to_json(expanded=True))
    assert arch_fingerprint(rebuilt) == arch_fingerprint(arch)


def test_a_call_record_never_needs_its_target_to_replay():
    """The regression guard for the defect this editor was built on.

    `listing.py` emitted the geometry statement with `args: []`, so the generator name
    survived only in `target="gen:ring"` and replaying the structured form raised
    `TypeError: Machine.blank() missing 1 required positional argument` on 9 of 9 shipped
    architectures.  The rendered text and the structured form disagreed, in the exact
    record an editor reads.
    """
    for path in ARCH_FILES:
        arch = load(path)
        for line in architecture_listing(arch, verify=False).lines:
            if line.kind == "call" and line.call and line.call["method"] in ("blank", "from_template"):
                assert line.call["args"], (
                    f"{path.name}: the geometry statement carries no generator in `args`; "
                    f"an editor replaying `call` alone cannot reconstruct it")
                assert line.call["args"][0] == arch.device.generator
                break
        else:
            pytest.fail(f"{path.name} emitted no geometry seed statement")
