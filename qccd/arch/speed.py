"""Shuttling speed: what carrying an ion along a rail costs, from the speed it is carried at.

A machine's physics prices a shuttle as one operating point, a time and a heat per rail, whatever
the rail's length (qccd-physics@3: 5 us and 0.1 quanta, the Helios Nominal Noise Model's example
clock).  That says nothing about how fast the ion moves: on a drawing whose trap pitch is 464 um
(the default technology), 5 us a rail is 93 m/s.  This module prices a rail from a speed instead.

**Time.**  A rail of length L carried at speed v takes L / v (1 m/s is 1 um/us).

**Heat.**  Starting and stopping an ion kicks its axial motion, and the kick's amplitude grows
with the speed, so the quanta left behind grow as its square:

    quanta(v) = 0.36 * (v / 35 m/s)^2        per shuttle, whatever the rail's length

anchored on the fastest shuttle measured with sub-quantum excitation (Sterk et al., npj Quantum
Inf. 8, 68 (2022), arXiv:2201.07358: 210 um one way in 6 us, 35 m/s, at most 0.36 +- 0.08 quanta
gained, with closed-loop optimised waveforms).  At 4 m/s it gives 0.005 quanta a rail, which is
what Quantinuum measures for a Ba-Yb crystal there: 0.013 to 0.030 quanta for a round trip of four
375 um legs through a junction, of which the background heating over the trip's 375 us (29
quanta/s, not subtracted in the paper) is 0.011 (Burton et al., Phys. Rev. Lett. 130, 173202
(2023), arXiv:2206.11888, Table II and Fig. 3).  The same paper finds the excitation negligible
up to 6 m/s through a junction and coherent excitation above it, so a junction keeps the time its
own source gives it (100 to 120 us in qccd-physics@3, about 4 m/s over one pitch) and this law
covers straight rails only.  It is a simulation assumption, not a measurement of any one machine:
a real waveform's excitation is the Fourier weight of its acceleration at the trap frequency, and
can be far below or above a kick's.

**What speed then changes.**  No noise model here gives transport an error of its own.  Speed
reaches the logical error rate two ways, pulling against each other: a slower rail is longer idle
time on every ion that waits through it (the noise model's dephasing and idle leakage, and the
background heating, which accrues with time), and a faster rail is more heat for the next
two-ion gate to meet, or one more cooling before it (rule R7).

**Each rail its own length** (the team's slide, 2026-11-30: "use the real trap size and shuttling
speed to calculate the shuttling time").  Given the architecture (`family`), `at_speed` declares
the speed on the machine as a primitive, `shuttle_speed` = {speed_m_s, um_per_length}, and the
segments carry their real lengths (`qccd.arch.sizes.with_lengths`); `CorrectedModel.move` then
prices every rail at length x um_per_length / speed: 187.5 um from a C2LR or Grid trap to its
junction, 150 um between two WISE gate zones and 200 um to a junction zone, 250 / 350 / 450 um
between Cyclone traps, 106 um a step round Helios's 2.8 mm ring.  The steps a machine prices whole
take their path over the same speed too: a C2LR swap-or-stay is 750 um of travel (the slide's
note on Delaney 2024), and a WISE swap is two halves of its path (150 um to a neighbour, 400 um
across a junction zone, 650 um between rows).  Since every segment is priced at its own length, a
machine of mixed lengths (a WISE chip, a Cyclone ring) needs no single price.  Without a family the
old reading stands: every rail one `pitch` (default one trap pitch of the default technology).
`rail_um` is that drawn reading of a machine, one segment's length at the default pitch, and
refuses a machine whose segments are not all one length.

Junction dwell, splits, merges and C2LR's reorder-or-not keep their own sources' times: they are
not a carry along a rail.

`at_speed` rewrites the machine's primitives; everything that prices a programme (the replay, the
cooling pass, the page) reads them, so they stay together.  Without it, nothing changes.
"""

from __future__ import annotations

import copy
import math
from typing import Mapping

__all__ = ["KICK_QUANTA", "KICK_M_S", "JUNCTION_M_S", "pitch_um", "rail_um", "rail_us", "rail_quanta",
           "implied_m_s", "at_speed", "SOURCE", "MixedRails"]

KICK_QUANTA, KICK_M_S = 0.36, 35.0       # arXiv:2201.07358: 35 m/s, at most 0.36 +- 0.08 quanta
JUNCTION_M_S = 6.0                       # arXiv:2206.11888: negligible excitation up to 6 m/s through a junction
SOURCE = ("speed law: time = length / speed; heat = 0.36 (v / 35 m/s)^2 a shuttle, arXiv:2201.07358, "
          "consistent with arXiv:2206.11888 at 4 m/s")


def pitch_um(tech=None) -> float:
    """One lattice unit of a drawing in micrometres: the technology's trap pitch (464 um on the
    default one, which every Goal 3 page is drawn in)."""
    from ..phys.tech import Technology, load_technology
    t = tech if isinstance(tech, Technology) else load_technology(tech or "surface_default")
    return t.nm_per_unit_x.nm / 1000.0


class MixedRails(ValueError):
    """A machine whose segments are not all one length: one `shuttle_segment` point cannot price them."""


def rail_um(arch, tech=None) -> float:
    """The length of one of `arch`'s segments in micrometres: every segment's drawn length (in
    lattice units, `Segment.length`) times the trap pitch.  A corner piece is charged one segment
    as any other, so it counts too.  Raises `MixedRails` when the segments differ in length."""
    from . import Architecture
    a = arch if isinstance(arch, Architecture) else Architecture.from_json(dict(arch))
    lengths = sorted({round(float(seg.length), 9) for seg in a.device.segments.values()})
    if not lengths:
        raise MixedRails(f"{a.name} has no segments to carry an ion along")
    if len(lengths) > 1:
        raise MixedRails(f"{a.name}'s segments are not all one length ({', '.join(f'{x:g}' for x in lengths)} "
                         "lattice units): one shuttle price cannot give each its own time")
    return lengths[0] * pitch_um(tech)


def rail_us(length_um: float, speed_m_s: float) -> float:
    """The time to carry an ion `length_um` at `speed_m_s`."""
    if speed_m_s <= 0:
        raise ValueError(f"a shuttling speed is positive, not {speed_m_s}")
    return float(length_um) / float(speed_m_s)


def rail_quanta(speed_m_s: float) -> float:
    """The quanta one shuttle at `speed_m_s` leaves in the ion's axial motion."""
    return KICK_QUANTA * (float(speed_m_s) / KICK_M_S) ** 2


def implied_m_s(us: float, length_um: float | None = None) -> float:
    """The speed a fixed time per rail means on a rail of `length_um` (default: one pitch)."""
    return (pitch_um() if length_um is None else float(length_um)) / float(us)


def at_speed(primitives: Mapping, speed_m_s: float, *, family: str | None = None,
             params: Mapping | None = None, pitch: float | None = None,
             quanta: float | None = None) -> dict:
    """`primitives` with every rail carried at `speed_m_s`, and the kick's heat on each.

    With `family` (one of `qccd.arch.sizes.FAMILIES`), each rail takes ITS OWN length over the
    speed: the machine declares `shuttle_speed`, which `CorrectedModel.move` reads with the
    segment's `length` (write those with `qccd.arch.sizes.with_lengths`); the `shuttle_segment`
    point keeps the heat and, for whoever reads a time off it, the family's most common rail.  A
    C2LR swap-or-stay takes its 750 um over the speed, and a WISE swap two halves of its path.

    Without one, every rail is one pitch (`pitch`, default the default technology's 464 um).

    Junction crossings, splits, merges and C2LR's reorder-or-not keep their own sources' times.

    `quanta`, when given, is the heat of one shuttle in place of the speed law's: the paper's table
    (qccd-physics@4) gives 0.0075 quanta a shuttle at 6 m/s, Burton 2023's single-ion round-trip proxy."""
    from . import sizes as S
    law = quanta is None
    quanta = rail_quanta(speed_m_s) if law else float(quanta)
    out = copy.deepcopy(dict(primitives))
    old = (out.get("shuttle_segment") or {}).get("curve") or [{}]
    table = old[0].get("table", "helios")
    if family is None:
        L = pitch_um() if pitch is None else float(pitch)
        what = f"{L:g} um"
    else:
        L = float(pitch) if pitch is not None else _typical_rail_um(family, params)
        what = f"{L:g} um, the most common {family} rail; every rail takes its own length"
        unit = S.sizes(family, params).um_per_unit
        out["shuttle_speed"] = {
            "speed_m_s": float(speed_m_s), "um_per_length": unit,
            "note": f"a rail of length l takes l x {unit:g} um / {speed_m_s:g} m/s; lengths are {family}'s "
                    "real element sizes (qccd.arch.sizes.with_lengths)",
            "source": f"{S.SLIDE}; {SOURCE}"}
    if speed_m_s <= 0:
        raise ValueError(f"a shuttling speed is positive, not {speed_m_s}")
    us = rail_us(L, speed_m_s)
    out["shuttle_segment"] = {"curve": [{
        "us": us, "quanta": quanta, "table": table,
        "label": f"shuttle one rail: {what} at {speed_m_s:g} m/s, {us:.4g} us, {quanta:.3g} quanta",
        "source": SOURCE if law else f"{SOURCE.split(';')[0]}; heat {quanta:g} quanta a shuttle, as the "
                                     "paper's Helios-based table gives it (Burton 2023 Table I)"}]}
    if "wise_swap" in out:
        by = dict(out["wise_swap"].get("us_by_kind") or {})
        if family is None:
            by["h"] = 2 * us
            note = f"At {speed_m_s:g} m/s a swap between neighbours is two rails, {2 * us:.4g} us"
        else:
            paths = S.wise_paths_um()
            for kind, um in paths.items():
                by[kind] = 2 * rail_us(um, speed_m_s)
            note = (f"At {speed_m_s:g} m/s a swap step is two halves of its path, "
                    + ", ".join(f"{k} {2 * um:g} um = {by[k]:.4g} us" for k, um in paths.items()))
        out["wise_swap"] = {**out["wise_swap"], "us_by_kind": by,
                            "note": f"{out['wise_swap'].get('note', '')}. {note}".strip(". ")}
    if family is not None and "swap_or_stay" in out:
        step = dict(out["swap_or_stay"])
        step["us"] = rail_us(S.C2LR_SWAP_UM, speed_m_s)
        step["note"] = (f"{step.get('note', '')}. At {speed_m_s:g} m/s: {S.C2LR_SWAP_UM:g} um of effective travel "
                        f"(the slide's note on Delaney 2024), {step['us']:.4g} us; the heat is the deck's").strip(". ")
        out["swap_or_stay"] = step
    return out


def _typical_rail_um(family: str, params: Mapping | None) -> float:
    """The rail a family has most of, in um (what a reader of the `shuttle_segment` point sees)."""
    from . import sizes as S
    if family in ("C2LR", "Grid"):
        return S.C2LR_CELL_UM / 2
    if family == "WISE":
        return S.SITE_UM
    if family == "Cyclone":
        return S.cyclone_trap(int((params or {}).get("n") or 1))[0]
    if family == "Conveyor":
        return S.JUNCTION_UM
    return 2 * math.pi * (S.HELIOS_RING_DIAMETER_UM / 2) / 83      # Helios: one step round the ring
