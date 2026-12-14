"""WISE: a grid of zones sorted by parallel switched swaps, and gates run in layers.

Malinowski, Allcock and Ballance, arXiv:2305.12773, as the team's transport deck ("QCCD Transport
Architectures", part 2) writes it for QCCD Studio: sweep h, Cx and Cy, keep the rest at the
paper's defaults.

**The machine.**  A unit cell is one junction zone and h gate zones along the row; the chip is Cx x
Cy cells, and junction zones join the rows directly (deck, Hardware model).  So a row is a line of
zones and every (h+1)-th zone of it is an X-junction.  Each gate zone is a site.  The deck says the
idealised grid's "one qubit per junction" breaks R23, and that the realistic layout fits if
junction zones are modelled as sites (S8).  This model takes the other way out of the same
conflict, which needs no rule dropped: a junction zone is a real junction, every ion crosses it
inside a step (R2, R23), and no ion rests there.  A machine therefore holds at most `h` qubits per
cell where the deck's full occupancy is h + 1; its hardware census is the deck's all the same.

**A swap is a merge, a physical swap and a split** (the project lead, 2026-12-03).  One ion of
the pair moves into its partner's zone (the merge half `a` of the pair's kind), the two are
exchanged there by a `swap` instruction (the in-chain swap: 200 us and 2 quanta on each ion in the
paper's table), and the other moves out into the zone the first one left (the split half `b`).
Each part is an instruction of the programme, priced as any other: a half by its route (its rails,
the junction zones it crosses, and the merge or split it makes), the swap by `ion_swap`.  A zone
holds two ions only between such a merge and its split (W1).  Until 2026-12-03 the pair exchanged
inside one step priced by its kind (`wise_swap`, the team's feedback F4), so two ions passed each
other on a rail and no swap was written or heated; R44 refuses that now on every machine.  A move
into an empty zone is a half of the same kind.

**Parity** (W12; Ke, Debug page, 2026-12-02).  Every zone, gate zone or junction zone, is odd or
even on a chessboard, (row + column) mod 2, the column counting every zone of the row.  The odd
electrodes share one waveform set and the even ones another, so each swap kind pairs an odd zone with
an even one and is named by a parity: an `h` kind by its west zone's, a kind between rows by its
upper junction zone's.  The `x` kind, straight across a junction zone, pairs two zones of one parity,
which the two waveform sets cannot play: the replay still prices it, for programmes written before
W12, but no router takes it.  A qubit changes cell through the two junction zones between rows, on
one side (`vr`, `vl`) or diagonally (`vd`, `va`).

**A two-qubit gate merges, gates and splits** (S9): one ion moves into its partner's zone (the
merge half `a`), the MS pulse, and it moves back (the split half `b`), each half t0 / 2 on the
deck's clock.

**A layer is its shim charge and its pulse** (deck T4, T6), so each gate's price includes the
384 us of shim charging.
"""

from __future__ import annotations

import copy
import math
from collections import deque
from dataclasses import dataclass
from typing import Mapping

__all__ = ["SWAP_US", "SHIM_US", "DYNAMIC_DACS", "KINDS", "device_doc", "primitives", "census", "is_wise",
           "ctl_classes", "half_of", "gate_zone", "junction_zone", "gate_zones", "zone_at", "parity", "sizes_for",
           "Edge", "Zones", "NotWise"]

SWAP_US = 100.0              # deck T1, t0
SHIM_US = 3.0 * 128          # deck T4: 128 shims x 3 us each, before every layer
PULSE_1Q_US = 1.0            # deck T5; the noise model has no one-qubit duration but its example clock
DYNAMIC_DACS = 120           # deck HW2
RESIDUAL_1Q = 1e-5           # deck T9: what a layer of pulses costs a zone sitting it out, the bound as the value
_DECK = "QCCD Transport Architectures deck, WISE"


def gate_zone(r: int, c: int) -> str:
    return f"G{r}_{c}"


def junction_zone(r: int, c: int) -> str:
    return f"X{r}_{c}"


def zone_at(zone: str) -> tuple[int, int] | None:
    """(row, column) of a gate zone `G{r}_{c}` or a junction zone `X{r}_{c}`; None for any other name."""
    z = str(zone)
    if len(z) < 4 or z[0] not in "GX" or "_" not in z:
        return None
    r, _, c = z[1:].partition("_")
    return (int(r), int(c)) if r.isdigit() and c.isdigit() else None


def parity(zone: str) -> int | None:
    """A zone's parity, 1 odd and 0 even (Ke, Debug page, 2026-12-02): it alternates along each row,
    a junction zone counting as a site of the row; it is staggered between neighbouring rows like a
    chessboard; and so it alternates between vertically neighbouring junction zones.  That is (row +
    column) mod 2, the column counting every zone of the row.  None for a name that is no zone."""
    at = zone_at(zone)
    return None if at is None else (at[0] + at[1]) % 2


def gate_zones(h: int, cx: int, cy: int) -> int:
    """How many qubits the model holds: one per gate zone while sorting."""
    return h * cx * cy


#: the swap steps' kinds, each named by a parity (`parity`): within a cell, the pairs whose west zone
#: has parity 0 or 1; across a junction zone (`x`); and between rows, through the two junction zones
#: of a column whose upper one has parity 0 or 1 -- on its east side (`vr`), its west side (`vl`),
#: west above to east below (`vd`) or east above to west below (`va`).  Every kind but `x` pairs an
#: odd zone with an even one, so the chip's two waveform sets can play it (W12); an `x` pair's two
#: zones have the same parity, so `Zones.drivable` leaves it out and only an older programme has one.
KINDS = ("h0", "h1", "x", "vr0", "vr1", "vl0", "vl1", "vd0", "vd1", "va0", "va1")


def ctl_classes() -> list[dict]:
    """A step's kinds, each one kind and parity across the whole chip (S4, S5): for every pair kind
    (`h0` ... `vl1`) its merge half `a`, one ion of each pair moving into its partner's zone
    (`wise_h0_a` ...), and its split half `b`, one moving out again.  A two-qubit gate is a merge
    half, the pulse and a split half; a swap of two qubits is a merge half, a `swap` instruction and
    a split half (the project lead, 2026-12-03): no step exchanges two ions by itself."""
    out = []
    for kind in KINDS:
        for half, what in (("a", "the merge half"), ("b", "the split half")):
            out.append({"id": f"wise_{kind}_{half}", "type": "shift", "orbit": "zones",
                        "note": f"{what} of a {kind} pair, for a two-qubit gate or around a swap instruction: one "
                                "waveform for every active zone"})
    return out


def half_of(cls: str | None) -> tuple[str, str] | None:
    """The pair kind and half a class names (`wise_va0_b` -> ("va0", "b")), or None for any other
    class."""
    parts = str(cls or "").split("_")
    if len(parts) == 3 and parts[0] == "wise" and parts[1] in KINDS and parts[2] in ("a", "b"):
        return parts[1], parts[2]
    return None


def device_doc(h: int, cx: int, cy: int, *, name: str | None = None) -> dict:
    """The chip as a machine document, before any physics: `explicit` geometry, since the layout's
    rows join only through their junction zones and no generator draws that."""
    from ..arch.schema import SCHEMA_VERSION
    if h < 2 or cx < 1 or cy < 1:
        raise ValueError(f"WISE needs h >= 2 and a positive size, not h={h}, {cx} x {cy}")
    k = h + 1
    m = cx * k
    nodes: list[dict] = []
    segs: list[dict] = []
    junctions: set[tuple[int, int]] = set()
    for r in range(cy):
        for c in range(m):
            if c % k == 0:
                junctions.add((r, c))
                nodes.append({"id": junction_zone(r, c), "pos": [float(c), float(r)], "kind": "junction",
                              "labels": ["junction_zone"]})
            else:
                nodes.append({"id": gate_zone(r, c), "pos": [float(c), float(r)], "kind": "site", "capacity": 2,
                              "zone_type": "gate_zone", "labels": ["gate_zone"]})

    def nid(r: int, c: int) -> str:
        return junction_zone(r, c) if (r, c) in junctions else gate_zone(r, c)

    for r in range(cy):
        for c in range(m - 1):
            segs.append({"id": f"H{r}_{c}", "ends": [nid(r, c), nid(r, c + 1)], "length": 1.0, "capacity": 1,
                         "labels": ["row"]})
    for r in range(cy - 1):
        for c in range(0, m, k):
            segs.append({"id": f"V{r}_{c}", "ends": [nid(r, c), nid(r + 1, c)], "length": 1.0, "capacity": 1,
                         "labels": ["column"]})
    return {
        "name": name or f"wise_h{h}_{cx}x{cy}",
        "schema_version": SCHEMA_VERSION,
        "description": (f"WISE: {cx} x {cy} cells of one junction zone and {h} gate zones, {h * cx * cy} gate zones "
                        "in all, sorted by parallel switched swaps"),
        "geometry": {"generator": "explicit",
                     "params": {"family": "wise", "h": h, "cx": cx, "cy": cy},
                     "nodes": nodes, "segments": segs, "loops": []},
        "zone_types": {"gate_zone": {"capacity": 2, "gate": True, "spam": True, "cool": True,
                                     "note": "one qubit while sorting, two for a gate (S1); a pair of gate beams "
                                             "(HW8)"}},
        "control": {
            "model": "simd_classes",
            "classes": {"generator": "wise_parity", "count": len(ctl_classes()), "extra": ctl_classes(),
                        "note": "one operation kind per step (S4): each class is one direction for the whole chip"},
            "max_simd_classes_per_cycle": 1,
            "wiring": {"scheme": "wise", "dacs_dynamic": DYNAMIC_DACS, "shim_per_dac": 127,
                       "electrodes_per_trap": 10, "electrodes_per_junction": 20,
                       "compensation_electrodes_per_trap": 10,
                       "note": f"{_DECK} HW1, HW2, HW5: 2 states x 2 parities x (10 + 20) dynamic DACs, shims through "
                               "1:128 demultiplexers"},
            "channels": {"grouping": "broadcast", "roles": {"linear_h": 6, "linear_v": 6, "junction": 4},
                         "differential": 2, "switch_per_site": True},
        },
    }


def primitives(base: Mapping) -> dict:
    """The deck's prices on `base` (qccd-physics@3's primitives).  Where the noise model has a
    number it wins: 70 us for the native gate rather than the deck's 100.  A swap of two qubits is
    priced by `base`'s own in-chain swap (`ion_swap`), around a merge half and a split half."""
    out = copy.deepcopy(dict(base))
    table = out["split"]["curve"][0]["table"]
    def priced(key: str, pulse: float, why: str) -> None:
        out[key] = {**out[key], "us": pulse + SHIM_US,
                    "note": f"{out[key].get('note', '')}. On WISE a layer is its shim charge plus its pulse: {why}".strip(". "),
                    "source": f"{out[key].get('source', '')}; {_DECK} T4, T6"}
    priced("1q_gate", PULSE_1Q_US, "384 + 1 us (deck T5, T6)")
    out["1q_gate"]["residual_inactive"] = RESIDUAL_1Q
    priced("ms_gate", float(base["ms_gate"]["us"]), "384 + 70 us; the noise model's gate rather than the deck's 100")
    priced("measure", float(base["measure"]["us"]), "384 + 150 us")
    priced("reset", float(base["reset"]["us"]), "384 + 20 us")
    # the physics' own split and merge heat (qccd-physics@3: 2 and 0, grouped on the split;
    # qccd-physics@4, the paper's table: 1 each, per operation)
    split_q = float(base["split"]["curve"][0]["quanta"])
    merge_q = float(base["merge"]["curve"][0]["quanta"])
    rail_q = float(base["shuttle_segment"]["curve"][0]["quanta"])
    out["shuttle_segment"] = {"curve": [{"us": SWAP_US / 2, "quanta": rail_q, "table": table,
                                         "label": "half of t0 per rail: the merge half or the split half of a pair, for a "
                                                  "gate or around a swap; heat from the noise model, as the paper gives none",
                                         "source": f"{_DECK} T1; Helios Nominal Noise Model Sec. 5"}]}
    if merge_q == 0:
        # qccd-physics@3 groups the merge's heat with the split: each half deposits the split's 2
        half = {"merge": split_q, "split": split_q}
        why = (f"A merge and split together heat each ion of the pair by {split_q:g} quanta; the replay deposits it "
               "on the ion that moves in each half")
    else:
        half = {"merge": merge_q, "split": split_q}
        why = f"The merge half {merge_q:g} quanta, the split half {split_q:g}, on the ion that moves in each"
    for key in ("merge", "split"):
        out[key] = {"curve": [{"us": 0.0, "quanta": half[key], "table": table,
                               "source": f"{_DECK} T1; {base[key]['curve'][0].get('source', 'Helios Nominal Noise Model Sec. 5')}",
                               "label": f"inside the half's time. {why}"}]}
    out["junction_cross"] = {"curve_by_degree": {
        d: [{"us": 0.0, "quanta": 0.014, "table": table, "label": "inside a step's time; heat is the "
             "noise model's proxy per crossing",
             "source": f"{_DECK} T1, S6; Helios Nominal Noise Model Sec. 4"}]
        for d in ("3", "4")}}
    return out


class NotWise(ValueError):
    """The machine is not a WISE chip, so a swap step has no pairs on it."""


@dataclass(frozen=True)
class Edge:
    """A pair of gate zones a swap step can exchange: `u` <- `v` is its merge half, and
    `in_` and `out` are the rails each half takes, where it is more than the one between them.
    `mid` is the junction zones between them, in order from `u`."""

    kind: str
    u: str
    v: str
    in_: tuple[str, ...] = ()
    out: tuple[str, ...] = ()
    mid: tuple[str, ...] = ()


class Zones:
    """The gate zones as a graph whose edges are the swap steps' pairs.

    `edges` is every kind the replay prices; `drivable` the kinds whose every pair joins an odd zone
    and an even one, which the chip's two waveform sets can play (W12), and `nbrs` and `dist` are
    over those: a router's graph.  `routable` says whether it joins every gate zone."""

    #: an exchange of a pair's two ions in t0, by its kind's letter, where no one has priced the
    #: machine's (`prices`): a neighbour, and a junction step across a junction zone or between rows
    COST = {"h": 1, "x": 4, "v": 4}

    def __init__(self, arch):
        p = (arch.device.params if hasattr(arch.device, "params") else {}) or {}
        if p.get("family") != "wise":
            raise NotWise(f"{arch.name} is not a WISE chip: its geometry does not say family wise")
        self.h, self.cx, self.cy = int(p["h"]), int(p["cx"]), int(p["cy"])
        #: kind -> how long exchanging one of its pairs takes on this machine (merge half, swap,
        #: split half), set by a router that prices it (`qccd.compile.wise_router.exchange_us`)
        self.prices: dict[str, float] = {}
        k = self.h + 1
        m = self.cx * k
        self.sites = [gate_zone(r, c) for r in range(self.cy) for c in range(m) if c % k]
        self.edges: dict[str, list[Edge]] = {}

        def add(e: Edge) -> None:
            self.edges.setdefault(e.kind, []).append(e)

        for r in range(self.cy):
            for c in range(m):
                if c % k == 0:      # a junction zone
                    if c and c + 1 < m:
                        add(Edge("x", gate_zone(r, c - 1), gate_zone(r, c + 1),
                                 (f"H{r}_{c}", f"H{r}_{c - 1}"), (f"H{r}_{c - 1}", f"H{r}_{c}"),
                                 (junction_zone(r, c),)))
                    continue
                if c + 1 < m and (c + 1) % k:
                    # one parity for the chip: the pairs whose west zone is even, or odd (chessboard)
                    add(Edge(f"h{(r + c) % 2}", gate_zone(r, c), gate_zone(r, c + 1)))
        for r in range(self.cy - 1):
            for c in range(0, m, k):
                p = (r + c) % 2                 # the upper junction zone's parity
                mid = (junction_zone(r, c), junction_zone(r + 1, c))
                # the row below's rail to its junction zone, the column, this row's rail away
                rails = (f"H{r + 1}_{c}", f"V{r}_{c}", f"H{r}_{c}")
                add(Edge(f"vr{p}", gate_zone(r, c + 1), gate_zone(r + 1, c + 1), rails, rails[::-1], mid))
                if c:
                    rails = (f"H{r + 1}_{c - 1}", f"V{r}_{c}", f"H{r}_{c - 1}")
                    add(Edge(f"vl{p}", gate_zone(r, c - 1), gate_zone(r + 1, c - 1), rails, rails[::-1], mid))
                    # the diagonals: west above to east below, and east above to west below
                    rails = (f"H{r + 1}_{c}", f"V{r}_{c}", f"H{r}_{c - 1}")
                    add(Edge(f"vd{p}", gate_zone(r, c - 1), gate_zone(r + 1, c + 1), rails, rails[::-1], mid))
                    rails = (f"H{r + 1}_{c - 1}", f"V{r}_{c}", f"H{r}_{c}")
                    add(Edge(f"va{p}", gate_zone(r, c + 1), gate_zone(r + 1, c - 1), rails, rails[::-1], mid))
        self.slots = [e for kind, es in self.edges.items() if kind.startswith("h") for e in es]
        if not self._joined(self.edges):
            raise NotWise(f"{arch.name}'s gate zones are not all connected")
        self.drivable = {kind: es for kind, es in self.edges.items()
                         if all(parity(e.u) != parity(e.v) for e in es)}
        self.nbrs: dict[str, list[str]] = {s: [] for s in self.sites}
        for es in self.drivable.values():
            for e in es:
                self.nbrs[e.u].append(e.v)
                self.nbrs[e.v].append(e.u)
        for v in self.nbrs.values():
            v.sort()
        self.dist = {s: self._bfs(s) for s in self.sites}
        self.routable = all(len(d) == len(self.sites) for d in self.dist.values())

    def _joined(self, edges: Mapping[str, list[Edge]]) -> bool:
        nbrs: dict[str, set[str]] = {s: set() for s in self.sites}
        for es in edges.values():
            for e in es:
                nbrs[e.u].add(e.v)
                nbrs[e.v].add(e.u)
        seen = {self.sites[0]} if self.sites else set()
        todo = list(seen)
        while todo:
            for y in nbrs[todo.pop()]:
                if y not in seen:
                    seen.add(y)
                    todo.append(y)
        return len(seen) == len(self.sites)

    def _bfs(self, src: str) -> dict[str, int]:
        out = {src: 0}
        todo = deque([src])
        while todo:
            x = todo.popleft()
            for y in self.nbrs[x]:
                if y not in out:
                    out[y] = out[x] + 1
                    todo.append(y)
        return out

    def cost(self, kind: str) -> float:
        """How long exchanging a pair of `kind` takes: the machine's own price (`prices`, its merge
        half, swap and split half) where a router set one, so it weighs a junction step as the
        physics does, else the deck's ratio in t0."""
        return self.prices.get(kind, self.COST[kind[0]])


def is_wise(doc: Mapping) -> bool:
    return ((doc.get("geometry") or {}).get("params") or {}).get("family") == "wise"


def census(h: int, cx: int, cy: int) -> dict:
    """The deck's hardware table for one chip (WISE, Examples; its paper column is Table I of
    arXiv:2305.12773).  `qubits` is the deck's full occupancy, one per zone."""
    n_c = cx * cy
    k = h + 1
    n = k * n_c
    n_gz = h * n_c
    m, rows = cx * k, cy
    n_de = n_c * (10 * h + 20)
    n_se = 10 * n
    shim_dacs = math.ceil(n_se / 127)
    n_tg = 2 * n_de + n_se
    steps = 2 * m + k * rows
    return {"cells": n_c, "zones_per_cell": k, "zones": n, "qubits": n, "gate_zones": n_gz, "grid_m": m, "grid_n": rows,
            "dynamic_electrodes": n_de, "shim_electrodes": n_se, "dynamic_dacs": 2 * 2 * (10 + 20),
            "shim_dacs": shim_dacs, "transmission_gates": n_tg, "area_active_mm2": n * 0.16,
            "area_switch_mm2": n_tg * 0.0025, "area_capacitor_mm2": n_se * 0.01,
            "off_chip_connections": 2 * 2 * (10 + 20) + shim_dacs + 10, "switch_word_us": n / 50.0,
            "reconfiguration_steps": steps, "reconfiguration_ms": steps * SWAP_US / 1000.0,
            "laser_pairs": n_gz}


def sizes_for(ions: int) -> list[tuple[int, int, int]]:
    """The (h, Cx, Cy) a code of `ions` is swept at: for each h of the deck's examples, the
    near-square chips whose gate zones hold 1.1 to 3 times the ions, as the other families'
    sizes are."""
    out = []
    for h in (3, 5, 7):
        for cy in range(1, 40):
            for cx in (cy, cy + 1):
                z = h * cx * cy
                # near-square in zones: a row of (h + 1) cx zones against cy rows
                if 1.1 * ions <= z <= 3 * ions and (h + 1) * cx >= cy:
                    out.append((h, cx, cy))
    # at most four per h, evenly through the range, so a family is not one size repeated
    keep = []
    for h in (3, 5, 7):
        got = sorted({s for s in out if s[0] == h}, key=lambda s: s[1] * s[2])
        if len(got) > 4:
            got = [got[round(i * (len(got) - 1) / 3)] for i in range(4)]
        keep += got
    return keep
