"""Quantinuum Helios's published physical architecture, drawn to scale.

Ransford et al., arXiv:2511.05465, Fig. 2 and Sec. II A publish the functional floorplan: 98 Ba
qubits, 82 available in a rotatable storage ring while a batch of 16 uses eight two-ion operation
zones, with cache and leg storage joined by one X junction.  The team's slides "Helios Rules and
Layout" (Ke Sun, 2026-12-02; H19, H20) give the lengths and the trapping sites, and this module
draws them to scale, one drawing unit `UNIT_UM` (50 um), so that the distance between a rail's two
ends is its real length and Goal 3 prices each shuttle by it (`qccd.arch.sizes.segment_um`, read by
`qccd.arch.paper.machine`):

=====================  ==========  ======================================================
region                 length      trapping sites (one ion a site, unless said)
=====================  ==========  ======================================================
storage ring           2.8 mm dia  82 sites and the X junction: 83 stops, 106 um apart
junction approach      0.6 mm      none (from the junction to the cache, on each leg)
cache                  1.9 mm      8 a leg, 237.5 um apart: the next batch of up to 16
quantum logic          3.0 mm      4 zones a leg at the published 750 um pitch, 2 ions each
gap                    0.7 mm      none
leg storage            6.3 mm      49 a leg, 128.6 um apart (98 in all)
=====================  ==========  ======================================================

The two legs run side by side 0.85 mm apart (y = +-425 um), so the chip is 2.8 + 0.6 + 1.9 + 3.0 +
0.7 + 6.3 = 15.3 mm long, the paper's figure.  Of each leg's four operation zones, counting from
the junction, zones 2 and 4 run two-qubit gates (zone type `operation_2q`) and zones 1 and 3 only
single-qubit ones, preparation and measurement (`operation_1q`, `gate2: false`): the slides' H6.
The per-region site counts are the slides' estimates (H19: "277 wells is reported; per-region site
counts are estimates"); the electrodes are not drawn, as no electrode layout is published.
"""

from __future__ import annotations

import copy
import json
import math
from pathlib import Path

from .device import Architecture, Device, ExpansionError, Loop, Node, Segment

PHYSICS = Path(__file__).resolve().parents[1] / "workspace" / "physics" / "qccd-physics@3.json"

SLIDES = "Ke Sun, Helios Rules and Layout (2026-12-02); arXiv:2511.05465"
#: micrometres per drawing unit: a rail's drawn length times this is its real length
UNIT_UM = 50.0
#: the slides' H20, in um: fixed by the paper (ring, zone pitch, total) or from Fig. 2b's proportions
RING_DIAMETER_UM = 2800.0
APPROACH_UM = 600.0
CACHE_UM = 1900.0
ZONE_PITCH_UM = 750.0
GAP_UM = 700.0
LEG_STORAGE_UM = 6300.0
LEG_SPACING_UM = 850.0
#: the slides' H19: trapping sites a region holds (one ion each), and the 2Q zones (H6), from 1
RING_SITES, CACHE_SITES, ZONES_PER_LEG, LEG_STORAGE_SITES = 82, 8, 4, 49
TWO_QUBIT_ZONES = (2, 4)
#: the short cooling Helios gives a pair it has just shifted one zone (arXiv:2511.05465, Sec. II.3)
RECOOL_US = 300.0


def helios(
    ring_sites: int = RING_SITES,
    *,
    operation_zones_per_leg: int = ZONES_PER_LEG,
    cache_sites: int = CACHE_SITES,
    leg_storage_sites: int = LEG_STORAGE_SITES,
    segment_capacity: int = 1,
) -> Device:
    """The Helios floorplan of arXiv:2511.05465 Fig. 2, to scale (the slides' H19 and H20).

    The ring's centre is the origin; the X junction X0 is the ring's stop nearest the legs, and the
    ring's sites R0..R81 run anticlockwise from it.  Each leg (U above, L below) runs from X0: its
    cache sites `<leg>C0..`, its operation zones `<leg>O0..O3` (O0 the nearest the junction, so
    O1 and O3 are the slides' zones 2 and 4, the two-qubit zones), then its storage sites
    `<leg>L0..` (L0 the nearest the logic region: the stack's open end, H14).  Every position is in
    drawing units of `UNIT_UM`."""
    if ring_sites < 4:
        raise ExpansionError("Helios needs at least four ring-storage sites")
    if operation_zones_per_leg < 1 or cache_sites < 1 or leg_storage_sites < 1:
        raise ExpansionError("Helios needs a cache, an operation zone and leg storage on each leg")

    u = lambda um: round(um / UNIT_UM, 6)            # noqa: E731
    nodes: dict[str, Node] = {}
    segments: dict[str, Segment] = {}
    loops: dict[str, Loop] = {}
    r = RING_DIAMETER_UM / 2
    stops = ring_sites + 1
    # X0 is the only junction.  It is a stop of the ring and opens the upper and lower legs.
    nodes["X0"] = Node(id="X0", pos=(u(r), 0.0), kind="junction", labels=("x_junction",))
    order = ["X0"]
    for i in range(ring_sites):
        theta = 2.0 * math.pi * (i + 1) / stops
        nid = f"R{i}"
        nodes[nid] = Node(id=nid, pos=(u(r * math.cos(theta)), u(r * math.sin(theta))),
                          kind="site", zone_type="ring_storage", labels=("ring_storage", "memory"))
        order.append(nid)
    for i, (a, b) in enumerate(zip(order, order[1:] + order[:1])):
        sid = f"ER{i}"
        segments[sid] = Segment(id=sid, ends=(a, b), capacity=segment_capacity,
                                loop="storage_ring", labels=("ring_storage",))
    loops["storage_ring"] = Loop(id="storage_ring", nodes=tuple(order), closed=True,
                                  kind="ring", note=f"rotatable {ring_sites}-qubit storage ring")

    x0 = r
    cache_pitch = CACHE_UM / cache_sites
    store_pitch = LEG_STORAGE_UM / leg_storage_sites
    logic_at = x0 + APPROACH_UM + CACHE_UM
    store_at = logic_at + ZONE_PITCH_UM * operation_zones_per_leg + GAP_UM
    for prefix, sign, label in (("U", 1, "upper"), ("L", -1, "lower")):
        y = u(sign * LEG_SPACING_UM / 2)
        path = ["X0"]
        for i in range(cache_sites):
            nid = f"{prefix}C{i}"
            nodes[nid] = Node(id=nid, pos=(u(x0 + APPROACH_UM + cache_pitch * (i + 0.5)), y), kind="site",
                              zone_type="cache", labels=("cache", label, "memory"))
            path.append(nid)
        for i in range(operation_zones_per_leg):
            nid = f"{prefix}O{i}"
            two = (i + 1) in TWO_QUBIT_ZONES
            nodes[nid] = Node(id=nid, pos=(u(logic_at + ZONE_PITCH_UM * (i + 0.5)), y), kind="site",
                              zone_type="operation_2q" if two else "operation_1q",
                              labels=("operation", label, "logic", "two_qubit" if two else "one_qubit"))
            path.append(nid)
        for i in range(leg_storage_sites):
            nid = f"{prefix}L{i}"
            nodes[nid] = Node(id=nid, pos=(u(store_at + store_pitch * (i + 0.5)), y), kind="site",
                              zone_type="leg_storage", labels=("leg_storage", label, "memory"))
            path.append(nid)
        for i, (a, b) in enumerate(zip(path, path[1:])):
            sid = f"E{prefix}{i}"
            segments[sid] = Segment(id=sid, ends=(a, b), capacity=segment_capacity, labels=(label,))

    return Device(
        nodes=nodes, segments=segments, loops=loops, generator="helios",
        params={"family": "helios", "qubits": 98, "ring_storage_qubits": 82,
                "operation_zones": 2 * operation_zones_per_leg,
                "operation_batch_qubits": 4 * operation_zones_per_leg,
                "two_qubit_zones": 2 * len([z for z in TWO_QUBIT_ZONES if z <= operation_zones_per_leg]),
                "ring_sites": ring_sites,
                "operation_zones_per_leg": operation_zones_per_leg,
                "cache_sites": cache_sites,
                "leg_storage_sites": leg_storage_sites,
                "segment_capacity": segment_capacity,
                "um_per_unit": UNIT_UM},
    )


def device_doc(name: str = "helios_98") -> dict:
    physics = json.loads(PHYSICS.read_text(encoding="utf-8"))
    geometry = helios().to_json()
    # Keep the public architecture self-contained for the browser and schema.  ``helios``
    # remains the Python authoring helper; an exported document carries its explicit graph.
    geometry["generator"] = "explicit"
    return {
        "name": name,
        "schema_version": "0.3",
        "description": (
            "Quantinuum Helios: 98 Ba-137 qubits in a QCCD with a rotatable 82-qubit storage ring, "
            "one four-way junction, and on each of two legs a cache, four two-ion operation zones "
            "(the 2nd and 4th from the junction run two-qubit gates) and leg storage. Drawn to "
            "scale, 50 um a unit: 2.8 mm ring, 750 um zone pitch, 15.3 mm in all."
        ),
        "provenance": {
            "paper": "2511.05465",
            "measured": "98 qubits; 8 operation zones; batches of 16; all-to-all connectivity; "
                        "2.8 mm ring; 750 um zone pitch; 15.3 mm long",
            "layout": SLIDES + ": H6 (two-qubit zones), H19 (trapping sites), H20 (lengths, "
                      "from Fig. 2b's proportions, +-10-15%)",
            "note": "Published functional topology at estimated real lengths, not an electrode-level mask layout",
        },
        "zone_types": {
            "ring_storage": {"capacity": 1, "gate": False, "spam": False, "cool": True},
            "cache": {"capacity": 1, "gate": False, "spam": False, "cool": True},
            # the logic region cools in the background while the next batch is sorted through the
            # ring and into the cache (the slides' H5; arXiv:2511.05465, Sec. II): `background_cool`
            "operation_1q": {"capacity": 2, "gate": True, "gate2": False, "spam": True, "cool": True,
                             "background_cool": True},
            "operation_2q": {"capacity": 2, "gate": True, "gate2": True, "spam": True, "cool": True,
                             "background_cool": True},
            "leg_storage": {"capacity": 1, "gate": False, "spam": False, "cool": True},
        },
        "primitives": physics["primitives"],
        "heating": physics["heating"],
        "species": physics["species"],
        "budget": physics["budget"],
        "geometry": geometry,
        "control": {
            "model": "simd_classes",
            "classes": {
                "generator": "helios_regions",
                "count": 3,
                "extra": [
                    {"id": "helios_rotate_cw", "type": "shift",
                     "orbit": "storage_ring", "delta": 1},
                    {"id": "helios_rotate_ccw", "type": "shift",
                     "orbit": "storage_ring", "delta": -1},
                    {"id": "helios_shuttle", "type": "shift", "orbit": "any",
                     "note": "one crystal between adjacent functional regions"},
                ],
            },
            "max_simd_classes_per_cycle": 1,
            "intra_inter_exclusive": True,
            "wiring": {
                "scheme": "broadcast_groups",
                "dacs_dynamic": 3,
                "shim_per_dac": 1,
                "electrodes_per_trap": 3,
                "electrodes_per_junction": 4,
                "compensation_electrodes_per_trap": 1,
                "note": "repeating triplet broadcast pattern in memory regions",
            },
            "optical": {"addressing": "focused", "per_zone_switch": True},
            "channels": {"grouping": "broadcast", "switch_per_site": True},
        },
    }


def architecture(name: str = "helios_98") -> Architecture:
    return Architecture.from_json(device_doc(name))


def shift_machine(doc: dict, *, transport_scale: float = 1.0) -> dict:
    """A priced Helios machine document with the three steps the dedicated scheduler writes
    (`qccd.compile.helios_scheduler`), each declared so that the replay plays it and a rule can judge it:

    * the rails between two operation zones carry a pair (`capacity` 2): a pair shifts from one zone to
      the next as one crystal, in one step (arXiv:2511.05465, Sec. II.3; the slides' H8);
    * `primitives.recool`: the short cooling after that shift, `RECOOL_US` ("a small (~300 us) additional
      amount of cooling to remove any energy gained from the shift operation", Sec. II.3), which a `cool`
      instruction whose meta says `recool` is priced by;
    * `primitives.train_follow`: how long after the ion before it an ion sets off that follows it
      through the junction (an instruction whose meta says `train: "follow"`): one ring pitch at the
      machine's speed plus the junction's time.  Derived, not published.

    `doc` is the machine as the paper's table prices it (`qccd.arch.paper.machine`): its rails carry their
    real lengths and it declares its speed.  `transport_scale` multiplies the time of every transport
    step that is not a rail (a split, a merge, an in-chain swap, a junction crossing) and keeps each
    one's total heat: the rails' own share of the scale is the speed the document was priced at, which
    the caller divides by the scale (`goals/goal3/sweep.py`, `device_doc`).  A scale of 1 changes no
    time.  Returns a new document; `doc` is left as it is."""
    scale = float(transport_scale)
    if not scale > 0.0:
        raise ValueError(f"a transport time scale is positive, not {transport_scale!r}")
    out = copy.deepcopy(doc)
    prims = out["primitives"]
    if "shuttle_speed" not in prims:
        raise ValueError("the Helios scheduler's machine is priced by its rails' real lengths at a declared speed "
                         "(primitives.shuttle_speed, as qccd.arch.paper.machine writes it)")
    speed = float(prims["shuttle_speed"]["speed_m_s"])
    rate = float(out["heating"]["anomalous_rate_quanta_per_ms"]) / 1000.0          # quanta per us
    if scale != 1.0:
        points = [prims["split"]["curve"][0], prims["merge"]["curve"][0], prims["ion_swap"]["curve"][0]]
        points += [c[0] for c in prims["junction_cross"]["curve_by_degree"].values()]
        for point in points:
            us = float(point["us"])
            point["quanta"] = float(point["quanta"]) + rate * (us - us * scale)   # the table's total heat, kept
            point["us"] = us * scale
    geometry = out["geometry"]
    zone_type = {n["id"]: n.get("zone_type") or "" for n in geometry["nodes"]}
    pair_rails = []
    for sg in geometry["segments"]:
        if all(zone_type[e].startswith("operation") for e in sg["ends"]):
            sg["capacity"] = 2
            pair_rails.append(sg["id"])
    ring = next(sg for sg in geometry["segments"] if set(sg["ends"]) == {"R0", "R1"})
    pitch = float(ring["length"]) * float(prims["shuttle_speed"].get("um_per_length", 1.0))
    junction_us = float(prims["junction_cross"]["curve_by_degree"]["4"][0]["us"])
    prims["recool"] = {
        "us": RECOOL_US, "removes_quanta": "all",
        "source": "arXiv:2511.05465 Sec. II.3: 'a small (~300 us) additional amount of cooling to remove any "
                  "energy gained from the shift operation'",
        "note": "the cooling of a pair that was ground-state cooled and has since shifted, whole, one zone "
                "(a `cool` whose meta says `recool`; rule HS8)"}
    prims["train_follow"] = {
        "us": pitch / speed + junction_us, "spacing": "pitch",
        "source": "derived, not published: one ring pitch (%.1f um) at the machine's speed plus the junction's "
                  "time" % pitch,
        "note": "how long after the ion before it an ion sets off that follows it through the junction (a "
                "transport step whose meta says `train: \"follow\"`)"}
    out.setdefault("provenance", {})["shift"] = {
        "what": "the machine with the dedicated Helios scheduler's steps declared (qccd.arch.helios.shift_machine): "
                "zone rails that carry a pair, a re-cool, a following time through the junction",
        "transport_scale": scale, "speed_m_s": speed, "pair_rails": pair_rails}
    return out
