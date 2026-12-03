"""The physical size of each Goal 3 architecture's repeating elements, and what follows from it.

The team's slide "QCCD Architecture Physical Sizes & Shuttling Speeds" (2026-11-30) gives, for
the six architectures Goal 3 compares, the size of each repeating element along the trap axis and
how many DC electrode pairs it carries.  Its two requirements are this module's two uses:

1. **a shuttle's time is its real length over the shuttling speed** (`segment_um`, read by
   `qccd.arch.speed.at_speed`); and
2. **the animation draws each element's real number of DC electrodes** (`technology` and `place`,
   read by Goal 3's point pages).

The table (`TABLE`) is the slide's, row for row, each with the slide's own word for where it came
from: *published* (a paper says so), *assumed* (the team chose it where no paper does), *derived*
(arithmetic on the other rows) or *= another architecture*.  An electrode pair whose size no source
gives is 50 um along the axis.

**Where an element is, follows from how big its neighbours are.**  Elements abut along a row: the
distance between the centres of two neighbours is half of one plus half of the other.  So on WISE
a gate zone is 150 um from the next and 200 um from a junction zone (75 + 125); a WISE cell of one
junction and n gate zones is (250 + 150 n) um long, as the slide derives; on Cyclone a trap of up to
5 / 15 / 30 ions is 250 / 350 / 450 um long, and a trap next to a corner is L/2 + 125 um from it.
`place` puts every node of a machine where that says, in `UNIT_UM` steps, and a segment's length
is then the distance between its two ends -- the same number the page draws and the replay prices.

**What the slide does not say is said here, and marked.**  WISE's rows and Cyclone's two sides are
one junction (250 um) apart (the slide's note: "WISE vertical pitch assumed equal to junction
height").  A Conveyor loop slot is where a rail leaves the loop for its data trap, so slots are one
junction apart and the rest of the drawing keeps its proportions.  Helios publishes no electrode
layout, but `qccd.arch.helios` draws it to scale at `UNIT_UM` a unit (the team's slides "Helios
Rules and Layout", Ke Sun 2026-12-02, H19-H20): the published 2.8 mm ring, whose 83 stops are
106 um apart, then on each leg 0.6 mm of junction approach, a 1.9 mm cache of 8 sites, four
operation zones at the published 750 um pitch, a 0.7 mm gap and 6.3 mm of leg storage (49 sites),
the legs 0.85 mm apart, 15.3 mm in all.  So its lengths are its drawn distances, as on every other
machine.
"""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass, replace
from typing import Mapping

__all__ = ["SLIDE", "TABLE", "UNIT_UM", "UNKNOWN_PAIR_UM", "C2LR_SWAP_UM", "FAMILIES", "Row", "Sizes",
           "sizes", "cyclone_trap", "place", "segment_um", "with_lengths", "drawn", "wise_paths_um",
           "technology", "family_of_point"]

SLIDE = "QCCD Architecture Physical Sizes & Shuttling Speeds (team slide, 2026-11-30)"
DELANEY = "Delaney et al., PRX 14, 041028 (2024)"
MALINOWSKI = "Malinowski et al., PRX Quantum 4, 040313 (2023)"
RANSFORD = "Ransford et al., arXiv:2511.05465"

#: an electrode pair whose size no source gives, along the axis (the slide's footnote)
UNKNOWN_PAIR_UM = 50.0
#: the drawing step of every machine `place` repositions: one unknown electrode pair, so every
#: element the slide sizes is a whole number of steps (150 = 3, 250 = 5, 350 = 7, 450 = 9)
UNIT_UM = 50.0
#: a C2LR swap's effective travel: the slide's note on Delaney 2024's 3.0 / 3.3 m/s
C2LR_SWAP_UM = 750.0

FAMILIES = ("Grid", "C2LR", "WISE", "Cyclone", "Helios", "Conveyor")


@dataclass(frozen=True)
class Row:
    """One row of the slide's table."""

    family: str
    element: str
    dc: str
    size: str
    source: str


TABLE: tuple[Row, ...] = (
    Row("C2LR", "Cell: X-junction + H leg + V leg", "9 per site + 1 shared, ~35 um each", "375 x 375 um",
        f"published: {DELANEY}"),
    Row("Grid", "Cell: X-junction + H leg + V leg", "9 per site + 1 shared, ~35 um each", "375 x 375 um", "= C2LR"),
    Row("WISE", "Trapping site (gate zone)", "3 pairs", "150 um", "assumed"),
    Row("WISE", "X-junction", "5 x 5 pairs", "250 x 250 um", "assumed"),
    Row("WISE", "Cell: 1 junction + n sites", "5 + 3n pairs", "(250 + 150 n) x 250 um", "derived"),
    Row("Cyclone", "Trap: <= 5 / 6-15 / 16-30 ions", "5 / 7 / 9 pairs", "250 / 350 / 450 um", "assumed"),
    Row("Cyclone", "L-junction (ring corner)", "5 x 5 pairs", "250 x 250 um", "assumed = WISE"),
    Row("Conveyor", "Trapping site", "3 pairs", "150 um", "= WISE"),
    Row("Conveyor", "Junction", "5 x 5 pairs", "250 x 250 um", "= WISE"),
    Row("Helios", "Operation-zone pitch", "not published", "750 um", f"published: {RANSFORD}"),
    Row("Helios", "Ring diameter / chip length", "not published", "2.8 mm / 15.3 mm", f"published: {RANSFORD}"),
)

SITE_UM = 150.0                  # WISE / Conveyor trapping site
JUNCTION_UM = 250.0              # WISE / Cyclone / Conveyor junction, and WISE's row pitch
C2LR_CELL_UM = 375.0
HELIOS_ZONE_PITCH_UM = 750.0
HELIOS_RING_DIAMETER_UM = 2800.0


@dataclass(frozen=True)
class Sizes:
    """What one architecture at one size draws and prices with."""

    family: str
    #: micrometres per drawing step of the placed machine (and per unit of a segment's `length`)
    um_per_unit: float
    #: DC electrode pairs under every trapping site, and their pitch along the axis
    site_pairs: int | None
    pair_um: float
    #: DC electrode pairs a junction carries along each of its axes (0: none drawn)
    junction_pairs: int
    #: one line on where these numbers came from
    note: str
    #: True when `place` moves the nodes; False when the machine is drawn as it is
    replaced: bool = True


def cyclone_trap(n: int) -> tuple[float, int]:
    """A Cyclone trap of up to `n` ions: its length in um and its DC electrode pairs (the slide)."""
    if n <= 5:
        return 250.0, 5
    if n <= 15:
        return 350.0, 7
    if n <= 30:
        return 450.0, 9
    raise ValueError(f"a Cyclone trap holds at most 30 ions, not {n}")


def family_of_point(point: Mapping) -> str:
    """The family a Goal 3 point (or row) belongs to."""
    fam = point.get("family")
    if fam not in FAMILIES:
        raise KeyError(f"not one of the six architectures the slide sizes: {fam!r}")
    return fam


def sizes(family: str, params: Mapping | None = None) -> Sizes:
    """The slide's numbers for `family` at the size `params` names (Cyclone's ions per trap)."""
    p = dict(params or {})
    if family in ("C2LR", "Grid"):
        # the cell is junction pitch 1 on the lattice, so the machine is drawn as it is, at 375 um
        # a step: a leg is 9 pairs of 37.5 um and the junction one shared electrode
        return Sizes(family, C2LR_CELL_UM, 9, C2LR_CELL_UM / 10, 0,
                     f"{DELANEY}: a 375 x 375 um cell, 9 DC electrodes on each site and 1 shared at the "
                     "junction, 375 / 10 = 37.5 um each" + ("" if family == "C2LR" else "; Grid = C2LR"),
                     replaced=False)
    if family == "WISE":
        return Sizes(family, UNIT_UM, 3, UNKNOWN_PAIR_UM, 5,
                     "gate zone 150 um, 3 pairs; X-junction 250 x 250 um, 5 x 5 pairs (assumed); rows one "
                     "junction (250 um) apart")
    if family == "Cyclone":
        n = int(p.get("n", p.get("ions_per_trap", 0)) or 0)
        if n <= 0:
            raise ValueError("a Cyclone point names its ions per trap, n")
        length, pairs = cyclone_trap(n)
        return Sizes(family, UNIT_UM, pairs, UNKNOWN_PAIR_UM, 5,
                     f"a trap of up to {n} ions is {length:g} um with {pairs} pairs; L-junction 250 x 250 um, "
                     "5 x 5 pairs (assumed = WISE); the two sides one junction apart")
    if family == "Conveyor":
        return Sizes(family, JUNCTION_UM, 3, UNKNOWN_PAIR_UM, 5,
                     "sites 150 um with 3 pairs, junctions 250 um (= WISE); a loop slot is where a rail "
                     "leaves the loop, so slots are one junction (250 um) apart", replaced=False)
    if family == "Helios":
        # `qccd.arch.helios` draws the machine to scale at one step a UNIT_UM: as C2LR's, the
        # drawing is already where the sizes put it
        return Sizes(family, UNIT_UM, None, UNKNOWN_PAIR_UM, 0,
                     f"{RANSFORD}: 750 um operation-zone pitch, 2.8 mm ring, 15.3 mm long; the legs' regions "
                     "from Fig. 2b's proportions (H20); no electrode layout published", replaced=False)
    raise KeyError(f"not one of the six architectures the slide sizes: {family!r}")


# ------------------------------------------------------------------------------------- placement


def _nodes(doc: Mapping) -> list[dict]:
    return list((doc.get("geometry") or {}).get("nodes") or ())


def _rows(nodes: list[dict]) -> dict[float, list[dict]]:
    out: dict[float, list[dict]] = {}
    for n in nodes:
        out.setdefault(float(n["pos"][1]), []).append(n)
    for row in out.values():
        row.sort(key=lambda n: float(n["pos"][0]))
    return out


def _abut(row: list[dict], size_um) -> dict[str, float]:
    """Centres along a row of abutting elements: each is half its own size and half its
    neighbour's from the one before."""
    xs: dict[str, float] = {}
    x = 0.0
    for i, n in enumerate(row):
        if i:
            x += size_um(row[i - 1]) / 2 + size_um(n) / 2
        xs[n["id"]] = x
    return xs


def _is_junction(n: Mapping) -> bool:
    return n.get("kind") == "junction"


def _place_rows(doc: dict, size_um, pitch_um: float) -> None:
    """Every row of the machine laid out by `_abut`, rows `pitch_um` apart, in `UNIT_UM` steps."""
    nodes = _nodes(doc)
    for k, (y, row) in enumerate(sorted(_rows(nodes).items())):
        xs = _abut(row, size_um)
        for n in row:
            n["pos"] = [round(xs[n["id"]] / UNIT_UM, 6), round(k * pitch_um / UNIT_UM, 6)]


def place(doc: Mapping, family: str, params: Mapping | None = None) -> dict:
    """A copy of the machine document with every node where its real size puts it.

    The topology, ids, capacities and everything else are untouched; only `pos` moves, and only on
    the families whose elements differ in size along a row (WISE, Cyclone).  C2LR, Grid and Conveyor
    are already drawn at one step a cell / a slot, and Helios to scale (`qccd.arch.helios`)."""
    s = sizes(family, params)
    out = copy.deepcopy(dict(doc))
    if not s.replaced:
        return out
    if family == "WISE":
        _place_rows(out, lambda n: JUNCTION_UM if _is_junction(n) else SITE_UM, JUNCTION_UM)
    elif family == "Cyclone":
        n_ions = int((params or {}).get("n") or 0)
        trap, _ = cyclone_trap(n_ions)
        _place_rows(out, lambda n: JUNCTION_UM if _is_junction(n) else trap, JUNCTION_UM)
    return out


def _um_positions(doc: Mapping, family: str, params: Mapping | None) -> dict[str, tuple[float, float]]:
    s = sizes(family, params)
    placed = place(doc, family, params)
    return {n["id"]: (float(n["pos"][0]) * s.um_per_unit, float(n["pos"][1]) * s.um_per_unit)
            for n in _nodes(placed)}


def segment_um(doc: Mapping, family: str, params: Mapping | None = None) -> dict[str, float]:
    """Every segment's real length in um: the distance between its two ends' centres."""
    pos = _um_positions(doc, family, params)
    out = {}
    for sg in (doc.get("geometry") or {}).get("segments") or ():
        (ax, ay), (bx, by) = pos[sg["ends"][0]], pos[sg["ends"][1]]
        out[sg["id"]] = math.hypot(ax - bx, ay - by)
    return out


def with_lengths(doc: Mapping, family: str, params: Mapping | None = None) -> tuple[dict, float]:
    """A copy of the document whose segments declare their real lengths, and the um one unit of
    `length` is (the family's drawing step, `Sizes.um_per_unit`, so a placed machine's lengths
    are its drawn distances).  Positions are left where they were: the compilers read the machine
    as it was compiled, and only a pricer that asks for it (`speed.at_speed`'s `shuttle_speed`)
    reads a length."""
    um = segment_um(doc, family, params)
    out = copy.deepcopy(dict(doc))
    unit = sizes(family, params).um_per_unit
    for sg in out["geometry"]["segments"]:
        sg["length"] = round(um[sg["id"]] / unit, 6)
    return out, unit


def drawn(doc: Mapping, family: str, params: Mapping | None = None) -> tuple[dict, object]:
    """The machine as its page draws it, and the technology it is drawn in: every node where its
    real size puts it (`place`), every segment declaring its real length in drawing steps, and the
    family's electrodes (`technology`).  Helios comes back as it was, since `qccd.arch.helios`
    already draws it to scale, with its scale (`technology`)."""
    if family == "Helios":
        return copy.deepcopy(dict(doc)), technology(family, params)
    placed = place(doc, family, params)
    lengths, unit = with_lengths(doc, family, params)
    by_id = {sg["id"]: sg["length"] for sg in lengths["geometry"]["segments"]}
    for sg in placed["geometry"]["segments"]:
        sg["length"] = by_id[sg["id"]]
    return placed, technology(family, params)


def wise_paths_um(h: int | None = None) -> dict[str, float]:
    """How far a WISE pair's merge or split half carries its ion, by the pair's kind: a neighbour (`h`), across a
    junction zone (`x`, 200 + 200 um) and between rows through the junction zones (`v`, 200 + 250
    + 200 um)."""
    to_junction = SITE_UM / 2 + JUNCTION_UM / 2
    return {"h": SITE_UM, "x": 2 * to_junction, "v": 2 * to_junction + JUNCTION_UM}


# ------------------------------------------------------------------------------------ technology


def technology(family: str, params: Mapping | None = None):
    """The technology a point's page is drawn in: the default surface process, at the family's
    scale, with the family's electrode pairs per site and per junction and its electrode pitch.

    Helios publishes no electrode layout, so its page draws the default process's electrodes, but
    at Helios's own scale: one drawing unit is `UNIT_UM`, as `qccd.arch.helios` draws it.  Without
    that the page measured Helios's drawing at the default 464 um a unit, and its scale bar and
    every length it printed were 9.28 times too long (a 26 mm ring; reported 2026-12-03)."""
    from ..phys.tech import Count, Dim, load_technology
    s = sizes(family, params)
    base = load_technology("surface_default")
    if s.site_pairs is None:
        src = f"{RANSFORD}, drawn by qccd.arch.helios at {UNIT_UM:g} um a unit"
        return replace(base,
                       name="helios_scale",
                       description=("The default surface process at Helios's scale: the published 2.8 mm "
                                    "ring and 15.3 mm length. No electrode layout is published, so the "
                                    "electrodes drawn are the default process's."),
                       source=src,
                       nm_per_unit_x=Dim(int(round(s.um_per_unit * 1000)), src),
                       nm_per_unit_y=Dim(int(round(s.um_per_unit * 1000)), src))
    src = f"{SLIDE}: {s.note}"
    dims = dict(base.dims)
    pitch = int(round(s.pair_um * 1000))
    if abs(s.pair_um - UNKNOWN_PAIR_UM) > 1e-9:
        # C2LR's 37.5 um electrodes: the minimum DC gap (5 um) keeps the metal above l_dc's 30 um floor
        dims["dc_pitch"] = Dim(pitch, f"{SLIDE}: {DELANEY}, 375 um / 10 electrodes")
        dims["gap"] = Dim(5000, "declared: the technology rules' minimum DC gap, so a 37.5 um electrode keeps "
                                "32.5 um of metal")
        dims["well_gap"] = Dim(5000, "declared: equal to g_dc, as in surface_default")
    else:
        # an electrode pair no source sizes is 50 um along the axis, gap included, so a 150 um zone
        # holds exactly its 3 pairs and a 250 um junction its 5
        dims["dc_pitch"] = Dim(pitch, f"{SLIDE}: an unknown DC pair is 50 um along the axis")
    # `Technology.__post_init__` checks the technology rules' minimums, so a size the rules refuse
    # is a TechnologyError here, not a page drawn at it
    return replace(base,
                name=f"{family.lower()}_slide_2026_11",
                description=f"The default surface process drawn at {family}'s real element sizes ({SLIDE}).",
                source=src, dims=dims,
                nm_per_unit_x=Dim(int(round(s.um_per_unit * 1000)), src),
                nm_per_unit_y=Dim(int(round(s.um_per_unit * 1000)), src),
                n_dc_pairs_count=Count(int(s.site_pairs), src),
                n_dc_pairs_junction=Count(int(s.junction_pairs), src))
