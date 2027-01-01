"""The words the WISE and Cyclone rule sets are written in (the transport deck's S-rules).

A WISE step's pairs are the machine's own (`qccd.arch.wise.Zones`) and a Cyclone step's
one trap round its ring, so each word reads the programme's step against the machine, never a
claim of the programme's.  Each answers for one step, or for the machine, as the C rules' words
do; `qccd/ruleset/library/wise.rules` and `cyclone-deck.rules` say what must hold.
"""

from __future__ import annotations

from collections import Counter

from ..ir.gate_sets import ENTANGLERS
from .model import Site, Step
from .vocabulary import Ctx, EvalError, NotApplicable, term

__all__: list[str] = []


def _params(ctx: Ctx) -> dict:
    arch = ctx.hw.arch
    dev = getattr(arch, "device", None)
    return dict(getattr(dev, "params", None) or {})


def _step(ctx: Ctx, k, fn: str) -> dict:
    ctx.need("programme", "steps")
    if not isinstance(k, Step):
        raise EvalError(f"{fn} needs a step, got {k!r}")
    return ctx.exe.steps[k.id]


def _wise_pairs(ctx: Ctx) -> dict[tuple[str, str], set[tuple[str, str]]]:
    """(pair kind, half) -> the moves that kind of step may make, from the machine."""
    def make():
        from ..arch.wise import Zones
        out: dict = {}
        for kind, edges in Zones(ctx.hw.arch).edges.items():
            out[(kind, "a")] = {(e.v, e.u) for e in edges}
            out[(kind, "b")] = {(e.u, e.v) for e in edges}
        return out
    return ctx.once("wise_pairs", make)


def _half(cls: str | None) -> tuple[str, str] | None:
    from ..arch.wise import half_of
    return half_of(cls)


@term("wise_device()", "true or false", "Whether the machine is a WISE chip: its drawing says so, as "
      "the machine's generator parameters do.", "hardware")
def _wise_device(ctx: Ctx):
    return _params(ctx).get("family") == "wise"


@term("cyclone_device()", "true or false", "Whether the machine is a Cyclone ring: its drawing says "
      "so, as the machine's generator parameters do.", "hardware")
def _cyclone_device(ctx: Ctx):
    return _params(ctx).get("family") == "cyclone"


@term("helios_device()", "true or false", "Whether the machine declares the published Helios "
      "functional floorplan.", "hardware")
def _helios_device(ctx: Ctx):
    return _params(ctx).get("family") == "helios"


#: Helios's operation zones: one zone type before the slides (2026-12-02), then single- and
#: two-qubit zones (H6)
HELIOS_LOGIC = ("operation", "operation_1q", "operation_2q")


def _helios_regions(ctx: Ctx) -> tuple[list[Site], list[Site], list[Site], list[Site]]:
    by_zone = {
        zone: [s for s in ctx.hw.sites if ctx.hw.zone.get(s) == zone]
        for zone in ("ring_storage", "cache", "leg_storage")
    }
    operation = [s for s in ctx.hw.sites if ctx.hw.zone.get(s) in HELIOS_LOGIC]
    return (by_zone["ring_storage"], by_zone["cache"], operation, by_zone["leg_storage"])


@term("helios_topology()", "true or false", "Whether the machine has the published Helios "
      "functional topology: 82 ring-storage sites on one closed ring, one degree-four X "
      "junction, and eight operation zones split across upper and lower legs.", "hardware")
def _helios_topology(ctx: Ctx):
    ring, cache, operation, legs = _helios_regions(ctx)
    params = _params(ctx)
    loops = list(ctx.hw.loops.values())
    if (params.get("qubits"), params.get("ring_storage_qubits"),
            params.get("operation_zones")) != (98, 82, 8):
        return False
    if len(ring) != 82 or len(cache) < 2 or len(operation) != 8 or not legs:
        return False
    if len(loops) != 1 or not set(ring).issubset(set(loops[0])):
        return False
    return len(ctx.hw.junctions) == 1 and ctx.hw.degree[ctx.hw.junctions[0]] == 4


@term("helios_logic_capacity()", "true or false", "Whether Helios's eight operation zones "
      "hold a batch of at most sixteen qubits, two per zone.", "hardware")
def _helios_logic_capacity(ctx: Ctx):
    operation = _helios_regions(ctx)[2]
    return len(operation) == 8 and all(ctx.hw.capacity[s] == 2 for s in operation) \
        and sum(ctx.hw.capacity[s] for s in operation) == 16


@term("helios_region_abilities()", "true or false", "Whether gates, preparation and "
      "measurement are confined to Helios operation zones while all four functional regions "
      "retain sympathetic cooling.", "hardware")
def _helios_region_abilities(ctx: Ctx):
    ring, cache, operation, legs = _helios_regions(ctx)
    if not all({"gate", "spam", "cool"} <= set(ctx.hw.abilities[s]) for s in operation):
        return False
    return all("cool" in ctx.hw.abilities[s] and "gate" not in ctx.hw.abilities[s]
               and "spam" not in ctx.hw.abilities[s] for s in ring + cache + legs)


@term("helios_ring_control()", "true or false", "Whether the storage ring declares both "
      "rigid rotation directions and memory transport uses the published broadcast grouping.",
      "hardware")
def _helios_ring_control(ctx: Ctx):
    arch = ctx.hw.arch
    extra = (arch.control.get("classes") or {}).get("extra") or []
    classes = {c.get("id"): c for c in extra}
    return ((arch.control.get("wiring") or {}).get("scheme") == "broadcast_groups"
            and classes.get("helios_rotate_cw", {}).get("delta") == 1
            and classes.get("helios_rotate_ccw", {}).get("delta") == -1)


def _helios_legs(ctx: Ctx) -> list[list[Site]]:
    """Each leg's operation zones, from the junction outwards (by the rails between them)."""
    dev = ctx.hw.arch.device
    operation = set(_helios_regions(ctx)[2])
    junctions = list(ctx.hw.junctions)
    if len(junctions) != 1:
        return []
    legs = []
    x0 = junctions[0].id
    for sid in dev.incidence[x0]:
        seg = dev.segments[sid]
        if seg.loop is not None:
            continue                                   # a rail of the ring, not a leg
        here, prev, zones = seg.other(x0), x0, []
        while True:
            if Site(here) in operation:
                zones.append(Site(here))
            nxt = [dev.segments[x].other(here) for x in dev.incidence[here]]
            nxt = [n for n in nxt if n != prev]
            if len(nxt) != 1:
                break
            prev, here = here, nxt[0]
        legs.append(zones)
    return legs


@term("helios_two_qubit_zones()", "true or false", "Whether exactly four of Helios's operation "
      "zones run a two-qubit gate, the 2nd and 4th of each leg counted from the junction, and the "
      "other four only single-qubit gates, preparation and measurement.", "hardware")
def _helios_two_qubit_zones(ctx: Ctx):
    legs = _helios_legs(ctx)
    if len(legs) != 2 or any(len(z) != 4 for z in legs):
        return False
    gate2 = lambda s: "gate2" in ctx.hw.abilities.get(s, ())         # noqa: E731
    return all([gate2(s) for s in zones] == [False, True, False, True] for zones in legs)


@term("helios_logic_ions(t)", "a number", "How many ions stand in Helios's operation zones at "
      "instant t: the batch being processed.", "time", kinds=("programme",))
def _helios_logic_ions(ctx: Ctx, t):
    from .vocabulary import _instant
    k = _instant(ctx, t, "helios_logic_ions")
    operation = ctx.once("helios_logic", lambda: _helios_regions(ctx)[2])
    return sum(ctx.exe.occupancy.at(s, k) for s in operation)


@term("cooled_since_moved(i, t)", "true or false", "Whether ion i has been cooled since it last "
      "moved, by instant t: a cooling that reached it began no earlier than its last transport "
      "ended, and ended by t.", "time", kinds=("programme",))
def _cooled_since_moved(ctx: Ctx, i, t):
    import bisect
    from .model import TRANSPORT_KINDS
    from .vocabulary import _instant

    def make():
        moved: dict = {}
        cooled: dict = {}
        for o in ctx.exe.ops_of(TRANSPORT_KINDS):
            for ion in o.ions:
                moved.setdefault(ion, []).append(o.end)
        for o in ctx.exe.ops_of(("cool",)):
            for ion in o.ions:
                cooled.setdefault(ion, []).append((o.end, o.start))
        for v in moved.values():
            v.sort()
        for v in cooled.values():
            v.sort()
        return moved, cooled
    moved, cooled = ctx.once("cooled_since_moved", make)
    k = _instant(ctx, t, "cooled_since_moved")
    ends = moved.get(i, [])
    j = bisect.bisect_right(ends, k)
    last = ends[j - 1] if j else -1
    # the coolings that ended by t: is one of them begun at or after the last move's end?
    cs = cooled.get(i, [])
    upto = bisect.bisect_right(cs, (k, float("inf")))
    return any(start >= last for _, start in cs[:upto])


@term("shifted_whole_since_cooled(i, t)", "true or false", "Whether, by instant t, ion i was ground-state "
      "cooled (a full cooling, not a re-cool) and has since moved exactly once: from one operation zone to "
      "the next one along its leg, in a step that carried every ion of its zone the same way (the crystal "
      "moved whole, with no split and no merge).", "time", kinds=("programme",))
def _shifted_whole_since_cooled(ctx: Ctx, i, t):
    from .model import TRANSPORT_KINDS
    from .vocabulary import _instant, _is_recool

    def make():
        moves: dict = {}
        cools: dict = {}
        leaving: dict = {}
        for o in ctx.exe.ops_of(TRANSPORT_KINDS):
            if o.kind != "move":
                continue
            for ion in o.ions:
                moves.setdefault(ion, []).append(o)
            if o.path:
                key = (o.step, o.path[0], o.path[-1])
                leaving[key] = leaving.get(key, 0) + len(o.ions)
        for o in ctx.exe.ops_of(("cool",)):
            if not _is_recool(ctx, o):
                for ion in o.ions:
                    cools.setdefault(ion, []).append(o)
        return moves, cools, leaving, set(_helios_regions(ctx)[2])
    moves, cools, leaving, zones = ctx.once("shifted_whole_since_cooled", make)
    k = _instant(ctx, t, "shifted_whole_since_cooled")
    full = [c for c in cools.get(i, []) if c.start <= k]
    if not full:
        return False
    last = max(full, key=lambda c: c.start)
    since = [m for m in moves.get(i, []) if m.start >= last.start and m.end <= k]
    if len(since) != 1:
        return False
    m = since[0]
    if len(m.path) != 2 or m.path[0] not in zones or m.path[1] not in zones:
        return False
    return leaving[(m.step, m.path[0], m.path[-1])] == ctx.exe.occupancy.at(m.path[0], m.start)


@term("one_parity(k)", "true or false", "Whether WISE step k plays one kind of pair at one parity, "
      "one way: its class names the kind and a half (the merge half `a`, one ion of a pair moving into "
      "its partner's zone, or the split half `b`, one moving out), and each of its moves is one of the "
      "machine's pairs of that kind taken that way, no zone taking part twice.  Two ions of a pair "
      "trade zones only by a merge half, a swap instruction and a split half (R44).", "execution",
      kinds=("programme",))
def _one_parity(ctx: Ctx, k):
    ins = _step(ctx, k, "one_parity")["instruction"]
    key = _half(ins.cls)
    if key is None:
        return False
    allowed = _wise_pairs(ctx).get(key, set())
    seen: set[str] = set()
    for p in ins.participants:
        if (p.src, p.dst) not in allowed or p.src in seen or p.dst in seen:
            return False
        seen |= {p.src, p.dst}
    return True


@term("one_kind(k)", "true or false", "Whether step k is one kind of operation across the chip: a "
      "gate step's physical pulses all the same gate at the same angle.  A frame change is not a "
      "pulse.", "execution", kinds=("programme",))
def _one_kind(ctx: Ctx, k):
    ins = _step(ctx, k, "one_kind")["instruction"]
    if ins.type != "gate" or ins.gate in ("VZ", "I"):
        return True
    return len({tuple(p) for p in (ins.params or ())}) <= 1


def _wise_edges(ctx: Ctx) -> dict[frozenset, object]:
    """{a pair's two zones: its `Edge`} for every pair of the machine, whatever its kind: W2 judges
    the kind a step names, W12 what its pairs play."""
    def make():
        from ..arch.wise import Zones
        return {frozenset((e.u, e.v)): e for es in Zones(ctx.hw.arch).edges.values() for e in es}
    return ctx.once("wise_edges", make)


def _heading(a: str, b: str) -> str:
    """The compass heading from zone a to the next zone b on its path: east is a larger column,
    south a larger row."""
    from ..arch.wise import zone_at
    (ra, ca), (rb, cb) = zone_at(a), zone_at(b)
    return "E" if cb > ca else "W" if cb < ca else "S" if rb > ra else "N"


def wise_operations(ctx: Ctx, k) -> dict[str, tuple] | None:
    """What each zone of WISE transport step k plays, from the pairs its moves use: zone -> its
    operation.  A pair the step uses plays both its ends, whether one ion moves or two: a gate zone
    plays (gate zone, the step's class, the headings of the path to its partner), a junction zone on
    the way (junction zone, the step's class, the two arms the path joins there).  A zone in no
    pair holds still and is not in the map.  None where a move is no pair of the machine, or a
    zone would play two operations, or the step names no WISE class."""
    ins = _step(ctx, k, "wise_operations")["instruction"]
    if _half(ins.cls) is None:
        return None
    pairs = _wise_edges(ctx)
    out: dict[str, tuple] = {}
    for p in ins.participants:
        e = pairs.get(frozenset((p.src, p.dst)))
        if e is None:
            return None
        path = (e.u, *e.mid, e.v)
        heads = [_heading(a, b) for a, b in zip(path, path[1:])]
        back = {"E": "W", "W": "E", "N": "S", "S": "N"}
        got = {e.u: ("gate zone", ins.cls, "".join(heads)),
               e.v: ("gate zone", ins.cls, "".join(back[h] for h in reversed(heads)))}
        for i, j in enumerate(e.mid, start=1):
            got[j] = ("junction zone", ins.cls, "".join(sorted((back[heads[i - 1]], heads[i]))))
        for zone, op in got.items():
            if out.setdefault(zone, op) != op:
                return None
    return out


@term("one_operation_per_parity(k)", "true or false", "Whether WISE transport step k can be played by "
      "the chip's two shared waveform sets: every zone that takes part plays its parity's one operation "
      "-- every odd gate zone the same motion, every odd junction zone the same turn, and likewise the "
      "even ones -- and no two nearest neighbours (along a row or a junction column, or between rows) "
      "that both take part play the same.  A zone's operation is its pair's end: the step's class and "
      "the headings to its partner, or the two arms a junction zone joins.  Zones that hold still take "
      "no part.", "execution", kinds=("programme",))
def _one_operation_per_parity(ctx: Ctx, k):
    from ..arch.wise import parity, zone_at
    ops = wise_operations(ctx, k)
    if ops is None:
        return False
    per: dict[tuple, set] = {}
    for zone, op in ops.items():
        per.setdefault((parity(zone), op[0]), set()).add(op)
    if any(len(v) > 1 for v in per.values()):
        return False
    at = {zone_at(z): op for z, op in ops.items()}
    return not any(at.get((r + dr, c + dc)) == op for (r, c), op in at.items() for dr, dc in ((0, 1), (1, 0)))


@term("pairs_only_to_gate_or_split(k)", "true or false", "Whether, once step k is over, a zone that "
      "holds two ions is on its way to a gate or a swap and then a split: step k is a pair's merge or "
      "split half (one parity merging or splitting while another waits), their two-ion gate, their "
      "swap instruction, or their cooling, and any other step leaves every zone holding one.",
      "execution", kinds=("programme",))
def _pairs_only(ctx: Ctx, k):
    st = _step(ctx, k, "pairs_only_to_gate_or_split")
    if not st["holds_two"]:
        return True
    ins = st["instruction"]
    return (_half(ins.cls) is not None or ins.type in ("cool", "swap")
            or (ins.type == "gate" and ins.gate in ENTANGLERS))


@term("shim_opens(k)", "true or false", "Whether step k, if it opens a reconfiguration, comes "
      "straight after the layer that charges its shims: a step with no pulse, an identity.  A "
      "reconfiguration is the merge halves, swap instructions and split halves that sort the qubits "
      "for a layer's gates; a step that merges for a gate is that gate's layer, and carries its charge "
      "in the gate's price.", "execution", kinds=("programme",))
def _shim_opens(ctx: Ctx, k):
    steps = ctx.exe.steps
    if (_step(ctx, k, "shim_opens")["instruction"].meta or {}).get("kind") not in RECONFIGURE:
        return True
    for j in range(k.id - 1, -1, -1):
        ins = steps[j]["instruction"]
        if ins.type == "cool":          # the cooling pass may stand between them
            continue
        return ins.type == "swap" or (ins.meta or {}).get("kind") in RECONFIGURE + ("shim_charge",)
    return False


#: the steps of a WISE reconfiguration, as the WISE router names them: the
#: merge half and the split half around each layer of swaps
RECONFIGURE = ("sort_merge", "sort_split")


@term("shims_in_every_layer()", "true or false", "Whether every layer's price on this machine carries "
      "its shim charge: the time of 128 shims at 3 us each, before the pulse -- or, on a machine whose "
      "physics sets the charge itself (`wise_layer`: the paper's table, qccd-physics@6, charges none), "
      "that charge.", "hardware")
def _shims(ctx: Ctx):
    from ..arch.wise import SHIM_US
    prim = ctx.hw.arch.primitives.scalars
    layer = prim.get("wise_layer") if hasattr(prim, "get") else None
    need = float(layer["us"]) if layer and layer.get("us") is not None else SHIM_US
    return all(float(prim[p]["us"]) >= need for p in ("1q_gate", "ms_gate", "measure", "reset"))


@term("ring_device()", "true or false", "Whether the machine is one closed ring: every site on the "
      "one loop with two rails, and every junction an L at its corners, of degree 2.", "hardware")
def _ring_device(ctx: Ctx):
    hw = ctx.hw
    if len(hw.loops) != 1:
        return False
    on = set(next(iter(hw.loops.values())))
    return all(n in on for n in hw.nodes) and all(hw.degree[n] == 2 for n in hw.nodes) and not hw.junctions


def _data(ctx: Ctx) -> set[str]:
    got = (ctx.exe.facts.get("program_meta") or {}).get("data_ions")
    if got is None:
        raise NotApplicable("the programme does not say which of its ions are data")
    return set(got)


@term("data_stays(k)", "true or false", "Whether step k moves no data qubit: only ancillas travel.",
      "execution", kinds=("programme",))
def _data_stays(ctx: Ctx, k):
    ins = _step(ctx, k, "data_stays")["instruction"]
    return not ({p.ion for p in ins.participants} & _data(ctx))


@term("lockstep(k)", "true or false", "Whether Cyclone step k is part of a rotation in lockstep: "
      "the unbroken run of transport steps it belongs to moves every ancilla the same number of times, "
      "each time one trap on round the ring in the same direction.  A trap's ancillas leave in turn, "
      "so a rotation may take several steps, and a run may hold several rotations.  The physical swaps "
      "that bring each ancilla to its trap's end between those steps are part of the run.", "execution",
      kinds=("programme",))
def _lockstep(ctx: Ctx, k):
    _step(ctx, k, "lockstep")
    steps = ctx.exe.steps
    run = ("simd", "swap")
    lo = k.id
    while lo > 0 and steps[lo - 1]["type"] in run:
        lo -= 1
    hi = k.id
    while hi + 1 < len(steps) and steps[hi + 1]["type"] in run:
        hi += 1
    arch = ctx.hw.arch
    lid = next(iter(arch.device.loops))
    slots = list(arch.device.loop_slots(lid))
    nxt = {s: slots[(i + 1) % len(slots)] for i, s in enumerate(slots)}
    moved: list[str] = []
    for j in range(lo, hi + 1):
        if steps[j]["type"] != "simd":
            continue
        for p in steps[j]["instruction"].participants:
            if nxt.get(p.src) != p.dst:
                return False
            moved.append(p.ion)
    times = Counter(moved)
    return set(times) == {i.id for i in ctx.exe.ions} - _data(ctx) and len(set(times.values())) == 1


@term("conveyor_device()", "true or false", "Whether the machine is a conveyor: it has a named "
      "loop, and its drawing names no family with rules of its own for one (a Cyclone ring keeps "
      "its data on the loop's traps, and Helios turns its ring a site at a time past the junction).",
      "hardware")
def _conveyor_device(ctx: Ctx):
    return bool(ctx.hw.loops) and _params(ctx).get("family") not in ("cyclone", "helios", "wise")


@term("loop_turns_whole(k)", "true or false", "Whether step k, if it carries an ion along a loop, "
      "carries every ion standing on that loop along it, the same number of slots the same way.  An "
      "ion that leaves the loop in the step, or stands off it, is not counted.", "execution",
      kinds=("programme",))
def _loop_turns_whole(ctx: Ctx, k):
    _step(ctx, k, "loop_turns_whole")

    def make() -> list[bool]:
        # a slot is a place an ion can stand: a corner the loop passes is none, so an ion carried
        # round one has moved one slot, as every other has
        dev = ctx.hw.arch.device
        loops = {lid: (set(lp.nodes), list(dev.loop_slots(lid))) for lid, lp in dev.loops.items()}
        where: dict[str, str] = {}
        for i in ctx.exe.ions:
            s = ctx.exe.position.at(i, 0)
            if s is not None:
                where[i.id] = s.id
        out = []
        for st in ctx.exe.steps:
            ins = st["instruction"]
            ok = True
            if ins.type == "simd":
                for on, slots in loops.values():
                    n = len(slots)
                    along = {p.ion: (slots.index(p.dst) - slots.index(p.src)) % n
                             for p in ins.participants if p.src in slots and p.dst in slots}
                    if not along:
                        continue
                    gone = {p.ion for p in ins.participants if p.src in on and p.dst not in on}
                    riding = {i for i, s in where.items() if s in on} - gone
                    if riding - set(along) or len(set(along.values())) > 1:
                        ok = False
                for p in ins.participants:
                    where[p.ion] = p.dst
            out.append(ok)
        return out
    return ctx.once("loop_turns_whole", make)[k.id]


@term("corner(n)", "true or false", "Whether node n is a corner of a named loop: a node of the loop where "
      "its rail turns, the way in and the way out pointing different ways as drawn.  A bare junction "
      "there is a bend an ion is carried round; a site there is a trap on the turn.", "hardware")
def _corner(ctx: Ctx, n):
    def make() -> frozenset:
        dev = getattr(ctx.hw.arch, "device", None)
        if dev is None:
            raise NotApplicable("corner needs the machine's drawing, and this execution carries none")
        return frozenset(Site(c) for lid in dev.loops for c in dev.corners(lid))
    return n in ctx.once("loop_corners", make)


@term("docks", "a set of sites", "The sites off every named loop: on a conveyor, the traps and docks "
      "beside its loops, where an ion stands still while a loop turns.  A slot of a loop is none.",
      "hardware", domain=True)
def _docks(ctx: Ctx):
    def make() -> list:
        on = {s for slots in ctx.hw.loops.values() for s in slots}
        return [s for s in ctx.hw.sites if s not in on]
    return ctx.once("docks", make)


@term("traps_level(k)", "true or false", "Whether every trap of the ring holds the same number of "
      "ions once step k is over: counted from where the programme puts its ions at the start and "
      "every move since.", "execution", kinds=("programme",))
def _traps_level(ctx: Ctx, k):
    _step(ctx, k, "traps_level")

    def make() -> list[bool]:
        # the start is not a step: where the programme puts its ions is the first instant
        sites = [s.id for s in ctx.hw.sites if isinstance(s, Site)]
        held: Counter = Counter({s: int(ctx.exe.occupancy.at(Site(s), 0) or 0) for s in sites})
        out = []
        for st in ctx.exe.steps:
            ins = st["instruction"]
            if ins.type == "simd":
                for p in ins.participants:
                    held[p.src] -= 1
                    held[p.dst] += 1
            out.append(len({held[s] for s in sites}) <= 1)
        return out
    return ctx.once("traps_level", make)[k.id]


@term("trap_for_every_ancilla()", "true or false", "Whether the ring has at least as many traps as "
      "the code has ancilla qubits: the programme's ions that are neither its data nor the spares "
      "that level the traps (`program_meta`'s data_ions and spare_ions).", "execution",
      kinds=("programme",))
def _trap_for_every_ancilla(ctx: Ctx):
    ctx.need("programme", "ancillas")
    spare = set((ctx.exe.facts.get("program_meta") or {}).get("spare_ions") or ())
    ancillas = {i.id for i in ctx.exe.ions} - _data(ctx) - spare
    dev = ctx.hw.arch.device
    if dev.loops:
        traps = len(list(dev.loop_slots(next(iter(dev.loops)))))
    else:
        traps = sum(1 for s in ctx.hw.sites if isinstance(s, Site))
    return traps >= len(ancillas)


@term("laser(o)", "true or false", "Whether operation o needs a laser to reach its ions: a pulse, a "
      "two-ion gate, a readout or a reset.  A frame change and an identity are no pulse.",
      "execution", kinds=("programme",))
def _laser(ctx: Ctx, o):
    from .vocabulary import _op
    return bool(_op(o, "laser").facts.get("laser"))


@term("pattern(o)", "a name", "What a laser must address to reach operation o's ions: their positions "
      "in their chain and the chain's length, as \"1,2 of 3\".  Position 1 is the end of a trap toward "
      "the previous node of its ring, or on any other site the end with the smaller coordinate; the "
      "order is kept step by step from the start (`qccd.verify.chains`).", "execution",
      kinds=("programme",))
def _pattern(ctx: Ctx, o):
    from ..verify.chains import pattern_text
    from .vocabulary import _op
    return pattern_text(_op(o, "pattern").facts.get("pattern"))


@term("traps_within_thirty()", "true or false", "Whether no trap of the ring holds more than 30 ions.",
      "hardware")
def _within(ctx: Ctx):
    from ..arch.cyclone import MAX_IONS_PER_TRAP
    return all(ctx.hw.capacity[s] <= MAX_IONS_PER_TRAP for s in ctx.hw.sites if isinstance(s, Site))
