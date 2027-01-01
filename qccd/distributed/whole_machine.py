"""One Studio page for a whole distributed machine.

Every QCCD, its Bell factory and the delivery rails become one architecture, and every
native instruction plus every factory attempt becomes one program in shared-clock order.
`render_html` then draws it with the ordinary Studio template: one Play, the Program
column, Debug.  Module instructions and factory attempt boundaries carry their recorded
shared-clock times; motion between zones inside one factory attempt is illustrative.

A design is kept as a *bundle* (`whole-machine.json` beside the run): the modules'
hardware, and one or more segments, each holding the modules' native programs, their
shared-clock times and the Bell requests the factories served.  A single run is one
segment; a block sequence is one segment per block on the same clock.
"""
from __future__ import annotations

import json
from collections import deque
from pathlib import Path
from tempfile import TemporaryDirectory

from ..arch import loads as load_arch
from ..cost import corrected_model
from ..gadget.bell_factory import ZONES, attempt_trace, factory_floorplan
from ..ir import source_map
from ..ir.provenance import blank_root
from ..ir.tsir import TSIR, Instruction
from ..verify.replay import replay
from .circuit import factory_lane
from .endpoints import layouts
from .rails import route
from .ir.case import recorded_circuit

BUNDLE = "whole-machine.json"
CHECKER = "../../check/worker.js"    # the programs' checker, from a design page of the site
GAP = 3.0          # model units between neighbouring modules
FACTORY_GAP = 2.0  # between a module and the factory under it
ROW_GAP = 3.0      # between one row of modules, with their factories, and the next


# ---------------------------------------------------------------- the bundle

def machine_modules(machine):
    """The modules of a compiled machine description, as the bundle records them."""
    out = []
    for m, layout in enumerate(layouts(machine)):
        ports = list(layout.ports[:machine["slots"][m]])
        homes = [q for q, home in enumerate(machine["homes"]) if home == m]
        rest = layout.initial(homes, layout.reserved_ports if homes else ())
        out.append(dict(name=str(m), arch=layout.arch.to_json(expanded=True), ports=ports,
                        lanes=[factory_lane(machine, m, i) for i in range(len(ports))], homes=homes,
                        rest={f"q{i}": site for i, site in enumerate(rest)}))
    return out


def run_segment(run, targets, prepared, nodes, starts):
    """One run on the shared clock: native programs, their recorded times, the Bell requests."""
    machine = run["machine"]
    times = {str(m): {} for m in prepared}
    pairs, messages = [], []
    for node, t in zip(nodes, starts, strict=True):
        if node.get("module") is not None and node.get("instruction") is not None:
            times[str(node["module"])][str(node["instruction"])] = [t, t + node["ns"], node["kind"]]
        elif node["kind"] in ("factory", "m1", "m2"):
            job = run["jobs"][node["job"]]
            owners = [str(machine["homes"][q]) for q in job["gate"]["wires"]]
            if node["kind"] == "factory":
                pairs.append(dict(job=node["job"], owners=owners, slots=list(job["prep"]["slots"]),
                                  start=t, end=t + node["ns"], attempts=job["prep"]["attempts"]))
            else:
                messages.append([t, t + node["ns"], *owners, node["kind"]])
    return dict(programs={str(m): blank_root(prog.to_json()) for m, (prog, *_) in prepared.items()},
                sources={str(m): dict(source=targets[str(m)]["source"],
                                      certificate=targets[str(m)]["certificate"]) for m in prepared},
                times=times, pairs=pairs, messages=messages, circuit=recorded_circuit(run))


def shift_segment(segment, offset, job_offset=0):
    """The same segment later on the shared clock (a block that starts after the previous one)."""
    return dict(segment,
                times={m: {i: [a + offset, b + offset, k] for i, (a, b, k) in rows.items()}
                       for m, rows in segment["times"].items()},
                pairs=[dict(p, job=p["job"] + job_offset, start=p["start"] + offset, end=p["end"] + offset)
                       for p in segment["pairs"]],
                messages=[[a + offset, b + offset, *rest] for a, b, *rest in segment["messages"]])


def machine_links(machine):
    return [[str(link["a"]), str(link["b"]), link["channel"]] for link in machine["links"]]


def save_bundle(folder, modules, segments, links):
    path = Path(folder) / BUNDLE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(dict(modules=modules, segments=segments, links=links), separators=(",", ":")),
                    encoding="utf-8")
    return path


def load_bundle(folder):
    return json.loads((Path(folder) / BUNDLE).read_bytes())


def summary(bundle):
    """What the catalogs report about a design: per module its floorplan, residents, ports and
    lanes; every Bell request with its attempts on the shared clock."""
    modules = []
    for mod in bundle["modules"]:
        first = next((s["programs"][mod["name"]] for s in bundle["segments"] if mod["name"] in s["programs"]), None)
        initial = dict(first["instructions"][0]["placement"]) if first else dict(mod["rest"])
        modules.append(dict(id=mod["name"], architecture=mod["arch"]["name"], homes=mod["homes"],
                            ports=mod["ports"], factoryLanes=mod["lanes"], initial=initial))
    pairs = [dict(p, attempts=attempt_trace(p["attempts"], p["start"], p["end"]))
             for s in bundle["segments"] for p in s["pairs"]]
    sizes = {len(set(m["lanes"])) for m in bundle["modules"] if m["ports"]}
    return dict(modules=modules, pairs=pairs, links=bundle["links"],
                factories={n: factory_floorplan(n) for n in sizes},
                messages=[row for s in bundle["segments"] for row in s["messages"]])


# ---------------------------------------------------------------- the machine

def _mod(m, name):
    return f"M{m}.{name}"


def _fac(m, name):
    return f"F{m}.{name}"


def _lane_index(mod, slot):
    return sorted(set(mod["lanes"])).index(mod["lanes"][slot])


def _factory(mod):
    """A unit's factory and its delivery rails, in the unit's own coordinates: the factory's floorplan,
    where its nodes are, each port's lane exit, and the rails (`rails.route`)."""
    g = mod["arch"]["geometry"]
    where = {n["id"]: tuple(n["pos"][:2]) for n in g["nodes"]}
    if not mod["ports"]:
        return {}, {}, [], dict(moved={}, chains=[])
    plan = factory_floorplan(len(set(mod["lanes"])))["arch"]
    outs = [f"out{_lane_index(mod, slot)}" for slot in range(len(mod["ports"]))]
    # the factory stands under the unit, its lanes below the ports they serve
    ox = (sum(where[p][0] for p in mod["ports"]) / len(outs)
          - sum(n["x"] for o in outs for n in plan["nodes"] if n["id"] == o) / len(outs))
    oy = (max(p[1] for p in where.values()) + FACTORY_GAP + 0.5 * (len(outs) - 1)
          - min(n["y"] for n in plan["nodes"]))
    fpos = {n["id"]: (n["x"] + ox, n["y"] + oy) for n in plan["nodes"]}
    laid = route({**{n["id"]: (*where[n["id"]], n["kind"] == "junction") for n in g["nodes"]},
                  **{_fac("", k): (*p, False) for k, p in fpos.items()}},         # equal units: one search
                 [tuple(s["ends"]) for s in g["segments"]]
                 + [(_fac("", s["a"]), _fac("", s["b"])) for s in plan["segments"]],
                 [_fac("", o) for o in outs], mod["ports"])
    return plan, fpos, outs, laid


def with_deliveries(mod):
    """The unit alone, with the last piece of every delivery rail.  A loading port in the middle of a
    chain is a junction of three rails then, and an ion that enters it crosses one."""
    doc = json.loads(json.dumps(mod["arch"]))
    g = doc["geometry"]
    _, fpos, outs, laid = _factory(mod)
    for n in g["nodes"]:
        n.pop("degree", None)
        n.pop("corner", None)
        n["pos"] = list(laid["moved"].get(n["id"], n["pos"]))
    for s in g["segments"]:
        s.pop("corner_endpoints", None)
    last = dict.fromkeys((tuple(chain[-1] if chain else fpos[outs[slot]]), entry)
                         for slot, (chain, entry) in enumerate(laid["chains"]))
    for k, (place, entry) in enumerate(last):
        g["nodes"].append(dict(id=f"delivery{k}", kind="junction", capacity=0, labels=["delivery"], pos=list(place)))
        g["segments"].append(dict(id=f"deliver{k}", ends=[f"delivery{k}", entry], labels=["rail", "delivery"],
                                  capacity=1, length=1.0))
    return load_arch(json.dumps(doc))


def combined_arch(modules, reservoir, floor=None):
    """The units, each with its factory underneath and rails from every preparation lane's exit to the
    loading ports that lane serves (`rails.route`).  They stand side by side, or in the rows of
    `floor`: [[0, 1, 2], [5, 4, 3]] puts units 0 to 2 above units 5 to 3.

    Returns the machine, its document and `deliveries`: (unit, port slot) -> the rails a Bell ion
    takes from its lane's exit to the port."""
    nodes, segments, loops, deliveries = [], [], [], {}
    floor = floor or [range(len(modules))]
    if sorted(m for row in floor for m in row) != list(range(len(modules))):
        raise ValueError("`floor` has to name every unit once")
    x = top = low = 0.0                      # the next unit's left edge, its row's top, the lowest point so far
    first = {row[0] for row in floor}
    for m in (m for row in floor for m in row):
        if m in first and nodes:
            x, top = 0.0, low + ROW_GAP
        mod = modules[m]
        g = mod["arch"]["geometry"]
        where = {n["id"]: tuple(n["pos"][:2]) for n in g["nodes"]}
        plan, fpos, outs, laid = _factory(mod)
        where.update(laid["moved"])
        bends = sorted({p for chain, _ in laid["chains"] for p in chain})
        places = [*where.values(), *bends, *fpos.values()]
        dx, dy = x - min(p[0] for p in places), top - min(p[1] for p in where.values())
        put = lambda p: [p[0] + dx, p[1] + dy]
        for n in g["nodes"]:
            nodes.append(dict(n, id=_mod(m, n["id"]), pos=put(where[n["id"]]),
                              labels=[*n.get("labels", ()), f"qccd{m}"]))
        for s in g["segments"]:
            seg = dict(s, id=_mod(m, s["id"]), ends=[_mod(m, e) for e in s["ends"]])
            if s.get("loop"):
                seg["loop"] = _mod(m, s["loop"])
            segments.append(seg)
        for loop in g.get("loops", ()):
            loops.append(dict(loop, id=_mod(m, loop["id"]), nodes=[_mod(m, n) for n in loop["nodes"]]))
        for n in plan.get("nodes", ()):
            site = n["kind"] == "site"
            entry = dict(id=_fac(m, n["id"]), kind=n["kind"], pos=put(fpos[n["id"]]),
                         capacity=(reservoir[m] if n["id"] == "reservoir" else n["cap"]) if site else 0,
                         labels=["factory", f"qccd{m}"])
            if site:
                entry["zone_type"] = "load" if n["id"] == "reservoir" else "trap"
                entry["capacity_explicit"] = n["id"] == "reservoir"      # as many as the program uses
            nodes.append(entry)
        if plan:                             # where spent ions go: never back among the fresh ones
            x0, y0 = fpos["refill"]
            nodes.append(dict(id=_fac(m, "spent"), kind="site", pos=put((x0, y0 + 0.5)), capacity=reservoir[m],
                              capacity_explicit=True, zone_type="load", labels=["factory", f"qccd{m}"]))
            segments.append(dict(id=_fac(m, "refill--spent"), ends=[_fac(m, "refill"), _fac(m, "spent")],
                                 labels=["rail"], capacity=2, length=1.0))
        for s in plan.get("segments", ()):
            segments.append(dict(id=_fac(m, s["id"].replace("/", "--")), ends=[_fac(m, s["a"]), _fac(m, s["b"])],
                                 labels=list(s.get("labels", ["rail"])), capacity=s.get("cap", 2), length=1.0))
        for k, p in enumerate(bends):
            nodes.append(dict(id=_fac(m, f"d{k}"), kind="junction", pos=put(p), capacity=0,
                              labels=["factory", "delivery", f"qccd{m}"]))
        rails = {}
        for slot, (chain, entry) in enumerate(laid["chains"]):
            port = mod["ports"][slot]
            stops = [_fac(m, outs[slot]), *(_fac(m, f"d{bends.index(p)}") for p in chain), _mod(m, entry)]
            via = []
            for a, b in zip(stops, stops[1:]):
                if (a, b) not in rails:
                    rails[a, b] = _fac(m, f"deliver{len(rails)}")
                    segments.append(dict(id=rails[a, b], ends=[a, b], labels=["rail", "delivery"], capacity=1,
                                         length=1.0))
                via.append(rails[a, b])
            if entry != port:                    # in through the junction beside the port
                via.append(next(_mod(m, s["id"]) for s in g["segments"] if set(s["ends"]) == {entry, port}))
            deliveries[m, slot] = via
        x += max(p[0] for p in places) - min(p[0] for p in places) + GAP
        low = max(low, *(p[1] + dy for p in places))
    # degree and corners are derived by the loader from the joined graph
    for n in nodes:
        n.pop("degree", None)
        n.pop("corner", None)
    for s in segments:
        s.pop("corner_endpoints", None)
        if s.get("loop") is None:
            s.pop("loop", None)
    doc = dict(modules[0]["arch"], name="distributed-machine",
               description="Every QCCD of the distributed machine with its Bell factory and delivery rails.",
               geometry=dict(generator="explicit", params={}, nodes=nodes, segments=segments, loops=loops))
    return load_arch(json.dumps(doc)), doc, deliveries


class _Graph:
    def __init__(self, doc):
        g = doc["geometry"]
        self.adj = {n["id"]: [] for n in g["nodes"]}
        for s in g["segments"]:
            a, b = s["ends"]
            self.adj[a].append((b, s["id"]))
            self.adj[b].append((a, s["id"]))

    def path(self, a, b):
        prev = {a: None}
        queue = deque([a])
        while queue:
            u = queue.popleft()
            if u == b:
                break
            for v, seg in self.adj[u]:
                if v not in prev:
                    prev[v] = (u, seg)
                    queue.append(v)
        if b not in prev:
            raise ValueError(f"no rail from {a} to {b}")
        via = []
        while prev[b] is not None:
            b, seg = prev[b]
            via.append(seg)
        return via[::-1]


def _rename_instruction(doc, m, epoch_of):
    """A module instruction in the whole machine's names.  `epoch_of(ion)` gives the
    ion's current name (a loading-port ion is a fresh factory ion after each reset)."""
    d = dict(doc)
    node = lambda s: _mod(m, s)
    if "placement" in d:
        d["placement"] = {epoch_of(q): node(s) for q, s in d["placement"].items()}
    if "quanta" in d:
        d["quanta"] = {epoch_of(q): v for q, v in d["quanta"].items()}
    if d.get("quanta_delta"):
        d["quanta_delta"] = {epoch_of(q): v for q, v in d["quanta_delta"].items()}
    if "participants" in d:
        d["participants"] = [dict(p, ion=epoch_of(p["ion"]), **{"from": node(p["from"]), "to": node(p["to"])},
                                  via=[node(v) for v in p.get("via", ())]) for p in d["participants"]]
    if "ions" in d:
        d["ions"] = [epoch_of(q) for q in d["ions"]]
    if "pairs" in d:
        d["pairs"] = [[epoch_of(a), epoch_of(b)] for a, b in d["pairs"]]
    if "sites" in d:
        d["sites"] = [node(s) for s in d["sites"]]
    if "holds" in d:
        d["holds"] = [node(h) for h in d["holds"]]
    if isinstance(d.get("template"), dict):
        d["template"] = {k: (node(v) if k in ("orbit", "loop") and isinstance(v, str) else v)
                         for k, v in d["template"].items()}
    return d


def _bell_ions(modules, segments):
    """(module, slot) -> the native ion that receives that port's Bell halves."""
    index = {mod["name"]: m for m, mod in enumerate(modules)}
    served = {(index[o], s) for seg in segments for p in seg["pairs"] for o, s in zip(p["owners"], p["slots"])}
    port_ion = {}
    for seg in segments:
        for m, mod in enumerate(modules):
            prog = seg["programs"].get(mod["name"])
            if prog is None:
                continue
            at = {s: q for q, s in prog["instructions"][0]["placement"].items()}
            for slot, port in enumerate(mod["ports"]):
                if (m, slot) in served and port in at:
                    if port_ion.setdefault((m, slot), at[port]) != at[port]:
                        raise ValueError(f"QCCD {mod['name']} port {port} holds different ions in different blocks")
    return port_ion


def _take_ions(tries, placement, order):
    """Which waiting ion each factory attempt takes: the one next to the rail when it starts.

    Sets every attempt's ion (`name`), its place in the program's order (`order`), and `late`, the
    time a rejected ion's return is listed at when another lane took an ion while it was on its
    way back.  Lists each reservoir's ions in `placement` from its closed end to its rail."""
    for x in tries:
        x["late"], x["order"] = None, order
        order += len(ZONES) + 1
    for m in sorted({x["m"] for x in tries}):
        home = _fac(m, "reservoir")
        waiting = [name for name, site in placement.items() if site == home]
        stack, flying, names = list(range(len(waiting))), [], {}
        for x in sorted((x for x in tries if x["m"] == m), key=lambda x: (x["attempt"]["start"], x["order"])):
            now = x["attempt"]["start"]
            for y in sorted(flying, key=lambda y: y["attempt"]["end"]):
                if y["attempt"]["end"] <= now:
                    stack.append(y["token"])
                    flying.remove(y)
                elif y["back"] <= now:
                    y["late"] = y["attempt"]["end"]
            if not stack:
                raise ValueError(f"the reservoir of {x['owner']} is empty at {now} ns")
            x["token"] = stack.pop()
            if x["ion"] is None:
                flying.append(x)
            else:
                names[x["token"]] = x["ion"]
        rest = iter([n for n in waiting if n not in set(names.values())])
        for k in range(len(waiting)):
            if k not in names:
                names[k] = next(rest)
        for x in tries:
            if x["m"] == m:
                x["name"] = names[x["token"]]
        for k in range(len(waiting)):                # listed from position 1, the closed end
            placement[names[k]] = placement.pop(names[k])
    return order


def _present(ion, locations):
    """The Bell ion that stands at the port when the program names its next delivery too early."""
    name, _, k = ion.partition("~")
    while k and int(k) and locations[ion].endswith(".reservoir"):
        k = int(k) - 1
        ion = f"{name}~{k}"
    return ion


def whole_program(modules, segments, doc, deliveries):
    graph = _Graph(doc)
    index = {mod["name"]: m for m, mod in enumerate(modules)}
    port_ion = _bell_ions(modules, segments)
    bell = {(m, q) for (m, _), q in port_ion.items()}
    events = []          # (t0, order, instruction-json, mark)
    placement, quanta = {}, {}
    order = 0
    current = {}         # (module, ion) -> the epoch module instructions now act on
    started = set()
    here = {}            # (module, ion) -> where a resident ion is, to join blocks

    # --- module programs at their recorded shared-clock times
    for s, seg in enumerate(segments):
        for m, mod in enumerate(modules):
            pj = seg["programs"].get(mod["name"])
            if pj is None:
                continue
            prog = TSIR.from_json(pj)
            init = prog.instructions[0]
            if init.type != "init":
                raise ValueError(f"QCCD {mod['name']}'s native program does not start with its placement")
            if m in started:
                moved = {q: site for q, site in init.placement.items()
                         if (m, q) not in bell and here.get((m, q)) != site}
                if moved:
                    raise ValueError(f"block {s + 1} starts QCCD {mod['name']}'s ions at different sites "
                                     f"from the previous block's exits: {moved}")
            else:
                started.add(m)
                for q, site in init.placement.items():
                    if (m, q) not in bell:
                        here[(m, q)] = site
                    name = f"{_mod(m, q)}~0" if (m, q) in bell else _mod(m, q)
                    if (m, q) in bell:
                        current[(m, q)] = 0
                    placement[name] = _fac(m, "reservoir") if (m, q) in bell else _mod(m, site)
                    quanta[name] = float(init.quanta.get(q, 0.0))
            name = lambda q, m=m: f"{_mod(m, q)}~{current[(m, q)]}" if (m, q) in current else _mod(m, q)
            for ins in prog.instructions[1:]:
                if ins.type == "init":
                    continue
                t0, t1, kind = seg["times"][mod["name"]][str(ins.id)]
                d = _rename_instruction(ins.to_json(), m, name)
                d.update(t0=t0, t1=t1)
                d["meta"] = dict(d.get("meta", {}), qccd=mod["name"], native_id=ins.id)
                events.append((t0, order, d, dict(m=m, seg=s, native=ins.id, kind=kind)))
                order += 1
                for q, site in (ins.placement or {}).items():
                    here[(m, q)] = site
                for part in ins.participants:
                    here[(m, part.ion)] = part.dst
                if ins.type == "reset":
                    for q in ins.ions:
                        if (m, q) in current:
                            current[(m, q)] += 1
                            later = f"{_mod(m, q)}~{current[(m, q)]}"
                            placement[later] = _fac(m, "reservoir")
                            quanta[later] = 0.0
    for m, mod in enumerate(modules):
        if m not in started:                 # a QCCD with no instructions: its residents at rest
            for q, site in mod["rest"].items():
                placement[_mod(m, q)] = _mod(m, site)
                quanta[_mod(m, q)] = 0.0

    # --- factories: every recorded attempt, at its recorded start and end.  The ions waiting in a
    # reservoir are alike until one is delivered, so an attempt takes the one next to the rail
    # (R42); `token` numbers them, and an ion's name is the delivery it ends up making.
    used, tries = {}, []
    pairs = sorted((p for seg in segments for p in seg["pairs"]), key=lambda p: (p["start"], p["job"]))
    for pair in pairs:
        attempts = attempt_trace(pair["attempts"], pair["start"], pair["end"])
        for owner, slot in zip(pair["owners"], pair["slots"]):
            m = index[owner]
            q = port_ion[(m, slot)]
            k = used.get((m, q), 0)
            used[(m, q)] = k + 1
            ion = f"{_mod(m, q)}~{k}"
            if ion not in placement:
                raise ValueError(f"QCCD {owner} port ion {q} has more Bell deliveries than resets")
            for a, attempt in enumerate(attempts):
                accepted = attempt["targets"] == [1, 1]
                span = (attempt["end"] - attempt["start"]) / (len(ZONES) + 1)
                tries.append(dict(m=m, owner=owner, slot=slot, job=pair["job"], a=a, attempt=attempt, span=span,
                                  back=attempt["start"] + round(len(ZONES) * span), ion=ion if accepted else None))
    order = _take_ions(tries, placement, order)
    for x in tries:
        m, attempt, span, ion, home = x["m"], x["attempt"], x["span"], x["name"], _fac(x["m"], "reservoir")
        lane = _lane_index(modules[m], x["slot"])
        base = dict(m=m, factory=True, job=x["job"], attempt=x["a"], ion=ion)
        at = home
        for h, zone in enumerate(ZONES):
            stop = _fac(m, f"L{lane}.Z{h}")
            h0, h1 = attempt["start"] + round(h * span), attempt["start"] + round((h + 1) * span)
            events.append((h0, x["order"] + h, dict(
                type="simd", id=0, **{"class": "shuttle"}, mode="inter",
                participants=[{"ion": ion, "from": at, "to": stop, "via": graph.path(at, stop)}],
                t0=h0, t1=h1, meta=dict(qccd=x["owner"], factory=True, job=x["job"], attempt=x["a"],
                                        zone=zone, illustrative=True)), dict(base, zone=zone)))
            at = stop
        accepted, exit_ = x["ion"] is not None, _fac(m, f"out{lane}")
        dest = _mod(m, modules[m]["ports"][x["slot"]]) if accepted else home
        via = [*graph.path(at, exit_), *(deliveries[m, x["slot"]] if accepted else graph.path(exit_, home))]
        events.append((x["late"] or x["back"], x["order"] + len(ZONES), dict(
            type="simd", id=0, **{"class": "shuttle"}, mode="inter",
            participants=[{"ion": ion, "from": at, "to": dest, "via": via}],
            t0=x["back"], t1=attempt["end"], meta=dict(qccd=x["owner"], factory=True, job=x["job"], attempt=x["a"],
                                                       decision="accept" if accepted else "reject")),
            dict(base, decision=accepted, slot=x["slot"], recorded=attempt["end"])))

    events.sort(key=lambda e: (e[0], e[1]))
    # the units run side by side: the recorded shared clock times and heats the machine
    prog = TSIR("distributed-machine", "distributed-machine", meta=dict(clock="recorded"))
    prog.add(Instruction.from_json(dict(type="init", id=0, placement=placement, quanta=quanta,
                                        meta=dict(kind="init", note="every QCCD and its Bell factory"))))
    marks = []
    locations, arrives = dict(placement), {}
    ids = {}
    for t0, _, d, mark in events:
        d = dict(d, id=prog.next_id())
        # a spent Bell ion still on the port leaves it before the next delivery
        if mark.get("decision") is True:
            port = d["participants"][0]["to"]
            for other, site in list(locations.items()):
                if site == port and other != mark["ion"]:
                    home = _fac(mark["m"], "spent")
                    exit_ = _fac(mark["m"], f"out{_lane_index(modules[mark['m']], mark['slot'])}")
                    via = [*deliveries[mark["m"], mark["slot"]][::-1], *graph.path(exit_, home)]
                    back = Instruction.from_json(dict(
                        type="simd", id=prog.next_id(), **{"class": "shuttle"}, mode="inter",
                        participants=[{"ion": other, "from": port, "to": home, "via": via}],
                        t0=t0, t1=t0, meta=dict(qccd=modules[mark["m"]]["name"], factory=True, spent=True,
                                                illustrative=True)))
                    prog.add(back)
                    locations[other] = home
                    marks.append(dict(id=back.id, frame=len(prog.instructions) - 1, label="return",
                                      note=f"Spent Bell ion {other} leaves the port on the return rail"))
        if d["type"] == "cool" and not d.get("ions"):      # a unit's lasers reach the ions in that unit
            d.update(broadcast=False, ions=[q for q, site in locations.items()
                                            if site.startswith(_mod(mark["m"], "")) and arrives.get(q, 0) <= t0])
        if d["type"] == "swap":            # at a port, with the ion that is there: the spent one until a delivery
            d["pairs"] = [[_present(q, locations) for q in pair] for pair in d["pairs"]]
        ins = Instruction.from_json(d)
        prog.add(ins)
        for p in ins.participants:
            locations[p.ion], arrives[p.ion] = p.dst, d["t1"]
        frame = len(prog.instructions) - 1
        owner = modules[mark["m"]]["name"]
        if mark.get("factory"):
            if "decision" in mark:
                label = "accept" if mark["decision"] else "reject"
                what = ("accepts; the ion is delivered to the loading port" if mark["decision"]
                        else "rejects; the ion returns to the reservoir")
                note = (f"Factory {owner}, Bell request {mark['job']}, attempt {mark['attempt'] + 1}: "
                        f"detector {what} at {mark['recorded'] / 1e6:.6f} ms (recorded)")
            else:
                label = mark["zone"]
                note = (f"Factory {owner}, Bell request {mark['job']}, attempt {mark['attempt'] + 1}: "
                        f"{mark['zone']} zone, {t0 / 1e6:.6f}-{d['t1'] / 1e6:.6f} ms (illustrative inside the attempt)")
        else:
            ids[(mark["seg"], mark["m"], mark["native"])] = ins.id
            label = f"QCCD {owner}"
            note = f"QCCD {owner} {mark['kind']}: shared time {t0 / 1e6:.6f}-{d['t1'] / 1e6:.6f} ms (recorded)"
        marks.append(dict(id=ins.id, frame=frame, label=label, note=note))
    reservoir = {m: max(2, sum(1 for site in placement.values() if site == _fac(m, "reservoir")))
                 for m in range(len(modules))}
    return prog, marks, ids, reservoir


def whole_source(modules, segments, ids, folder):
    """The modules' own source maps, one after another, in the whole program's ids."""
    lines, ops = [], []
    realises, toward, after = {}, {}, {}
    for s, seg in enumerate(segments):
        for m, mod in enumerate(modules):
            if mod["name"] not in seg["programs"]:
                continue
            prog = TSIR.from_json(seg["programs"][mod["name"]])
            target = seg["sources"][mod["name"]]
            qasm = Path(folder) / f"native-{s}-{m}.qasm"
            qasm.write_text(target["source"], encoding="utf-8")
            part = source_map.build(prog, target["certificate"], qasm)
            line0, op0 = len(lines) + 1, (max((o["i"] for o in ops), default=-1) + 1)
            block = f" · block {s + 1}" if len(segments) > 1 else ""
            lines.append(f"// QCCD {mod['name']}{block}")
            lines.extend(part["lines"])
            ops.extend(dict(o, i=o["i"] + op0, line=o["line"] + line0 if o["line"] else 0) for o in part["ops"])
            for src, dst in ((part["realises"], realises), (part["toward"], toward), (part["after"], after)):
                for native, got in src.items():
                    key = (s, m, int(native))
                    if key in ids:
                        dst[str(ids[key])] = [g + op0 for g in got]
    return dict(name="native-programs.qasm", lines=lines, ops=ops, realises=realises, toward=toward, after=after)


def html_facts(details):
    """A design's notes as plain study-note facts: each section's heading and its prose.
    Tables stay on the catalog page, which has room for them."""
    import html
    import re

    facts = []
    for part in re.split(r"(?=<h2)", details or ""):
        part = re.sub(r"<table.*?</table>", "", part, flags=re.S)
        part = re.sub(r"<details.*?</details>", "", part, flags=re.S)
        head = re.search(r"<h2[^>]*>(.*?)</h2>", part, re.S)
        body = re.sub(r"<h2[^>]*>.*?</h2>", "", part, flags=re.S)
        text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", body)).split())
        title = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", head[1])).split()) if head else ""
        if text or title:
            facts.append(f"{title}: {text}" if title and text else title or text)
    return facts


def assemble(bundle):
    """The whole machine and its program: (arch, prog, marks, ids)."""
    modules, segments = bundle["modules"], bundle["segments"]
    # the reservoir's size depends on how many Bell ions the program uses: build twice
    floor = bundle.get("floor")
    _, *drawn = combined_arch(modules, {m: 2 for m in range(len(modules))}, floor)
    _, _, _, reservoir = whole_program(modules, segments, *drawn)
    arch, *drawn = combined_arch(modules, reservoir, floor)
    prog, marks, ids, _ = whole_program(modules, segments, *drawn)
    return arch, prog, marks, ids


def judge(arch, prog, model) -> dict:
    """The whole machine's program under the rules, for `render_html(ruleset=)`.

    The rule set is the website's standard one, unless a loading port has the delivery rail for its
    third: then it is `distributed`, which says how such a port is read, and the note names them."""
    from ..ruleset import check, load
    from ..ruleset.programme import programme_execution

    dev = arch.device
    ports = [n for n, node in dev.nodes.items() if node.kind == "site" and dev.degree(n) >= 3
             and any("delivery" in dev.segments[s].labels for s in dev.incidence[n])]
    rules = load("distributed" if ports else "standard")
    results = check(rules, programme_execution(prog, arch, model, check_metrics=False)).to_json()["rules"]
    note = "Every loading port takes its deliveries without a third rail."
    if ports:
        note = (f"The delivery rail is the third rail at {', '.join(sorted(ports))}. This rule set counts it only "
                "while an ion is on it, which assumes electrodes that hold it closed in between.")
    past = next((r.get("count") for r in results if r["id"] == "R42" and r["verdict"] == "fails"), 0)
    if past:
        note += (f" R42 fails: {past} move{'s' if past > 1 else ''} of this run take an ion out of its trap past "
                 "another one. That needs a physical swap, which the run was compiled without.")
    return dict(ruleset=rules.name, title=rules.title, results=results, note=note)


def swap_facts(prog, compiled, blocks=False) -> list[str]:
    """What the page says about the physical swaps of a program, if it has any.  A block sequence
    (`blocks`) gets its swaps when its page is made, so its download holds no record of them."""
    swaps = [ins for ins in prog.instructions if ins.type == "swap"]
    if not swaps:
        return []
    each = " or ".join(f"{t:g}" for t in sorted({(ins.t1 - ins.t0) / 1000 for ins in swaps}))
    told = (f"{len(swaps)} physical swap{'s' if len(swaps) > 1 else ''} of {each} us bring{'s' if len(swaps) == 1 else ''} "
            "an ion to the end of its trap that it leaves by, where it would otherwise pass another ion (rule R42)")
    return [told if compiled else
            told + ". The certified program in the download was compiled without them. They were added and the "
                   "run was timed again" + (", with every event in the same order" if blocks else
                                            "; the download's with-swaps.json holds the result")]


def render_bundle(bundle, path, *, title, lede, facts=(), index=None, reproduce=None, check=None):
    """The design page: the ordinary Studio template over the whole machine.  `check` is the address
    of the page checker's worker (`ir.web`), relative to `path`: with it the reader can edit the
    programs above the hardware and check them again in the page."""
    from ..viz.render import render_html

    modules, segments = bundle["modules"], bundle["segments"]
    arch, prog, marks, ids = assemble(bundle)
    prog.name = title                   # the browser's tab and the Debug page's list say which design it is
    model = corrected_model()
    result = replay(prog, arch, model, check_rules=False)
    with TemporaryDirectory() as tmp:
        source = whole_source(modules, segments, ids, tmp)
    # the machine in the catalogs' terms, for readers of the page record (tests, agents)
    machine = {k: v for k, v in summary(bundle).items() if k != "factories"}
    machine["pairs"] = [{k: v for k, v in p.items() if k != "attempts"} for p in machine["pairs"]]
    ends = max((ins.t1 for ins in prog.instructions if ins.t1 is not None), default=0) / 1e6
    notes = {"title": "Shared machine clock", "marks": marks, "machine": machine,
             "facts": [*facts, *swap_facts(prog, "ir" in bundle, "blocks" in bundle), "Module instructions and factory attempt boundaries are recorded "
                               "shared-clock times; motion between zones inside one attempt is illustrative",
                       "The units and the factories work at the same time. The page plays their instructions in the "
                       f"order in which they start; the last one ends at {ends:.2f} ms, the runtime in the page's header"]}
    if index:
        notes["index"] = index
    layers = None
    if "ir" in bundle or all("circuit" in s for s in segments):
        from .ir.case import open_case
        from .ir.page import payload, receipt
        case = open_case(bundle, prog, ids)
        layers = payload(case, bundle.get("verdict") or receipt(case))
        if check:
            layers["check"] = check
    return render_html(arch, prog, result, model, Path(path), headline=title, lede=lede,
                       notes=notes, source=source, layers=layers, reproduce=reproduce,
                       ruleset=judge(arch, prog, model))


def render_whole_machine(run, targets, prepared, nodes, starts, path, *, title, lede, **page):
    bundle = dict(modules=machine_modules(run["machine"]), links=machine_links(run["machine"]),
                  segments=[run_segment(run, targets, prepared, nodes, starts)])
    return render_bundle(bundle, path, title=title, lede=lede, **page)
