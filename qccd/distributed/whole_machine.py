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
from ..ir.tsir import TSIR, Instruction
from ..verify.replay import replay
from .circuit import factory_lane
from .endpoints import layouts

BUNDLE = "whole-machine.json"
GAP = 3.0          # model units between neighbouring modules
FACTORY_GAP = 2.0  # between a module and the factory under it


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
    return dict(programs={str(m): prog.to_json() for m, (prog, *_) in prepared.items()},
                sources={str(m): dict(source=targets[str(m)]["source"],
                                      certificate=targets[str(m)]["certificate"]) for m in prepared},
                times=times, pairs=pairs, messages=messages)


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


def combined_arch(modules, reservoir):
    """The modules side by side, each with its factory underneath and an L-shaped rail from
    every preparation lane's exit to the loading port that lane serves."""
    nodes, segments, loops = [], [], []
    x = 0.0
    for m, mod in enumerate(modules):
        g = mod["arch"]["geometry"]
        xs = [n["pos"][0] for n in g["nodes"]]
        ys = [n["pos"][1] for n in g["nodes"]]
        dx, dy = x - min(xs), -min(ys)
        where = {}
        for n in g["nodes"]:
            pos = [n["pos"][0] + dx, n["pos"][1] + dy]
            where[n["id"]] = pos
            nodes.append(dict(n, id=_mod(m, n["id"]), pos=pos, labels=[*n.get("labels", ()), f"qccd{m}"]))
        for s in g["segments"]:
            seg = dict(s, id=_mod(m, s["id"]), ends=[_mod(m, e) for e in s["ends"]])
            if s.get("loop"):
                seg["loop"] = _mod(m, s["loop"])
            segments.append(seg)
        for loop in g.get("loops", ()):
            loops.append(dict(loop, id=_mod(m, loop["id"]), nodes=[_mod(m, n) for n in loop["nodes"]]))
        width = max(xs) - min(xs)
        bottom = max(ys) + dy
        if mod["ports"]:
            plan = factory_floorplan(len(set(mod["lanes"])))["arch"]
            fx = [n["x"] for n in plan["nodes"]]
            fy = [n["y"] for n in plan["nodes"]]
            ox, oy = x - min(fx), bottom + FACTORY_GAP - min(fy)
            fpos = {}
            for n in plan["nodes"]:
                site = n["kind"] == "site"
                fpos[n["id"]] = [n["x"] + ox, n["y"] + oy]
                entry = dict(id=_fac(m, n["id"]), kind=n["kind"], pos=fpos[n["id"]],
                             capacity=(reservoir[m] if n["id"] == "reservoir" else n["cap"]) if site else 0,
                             labels=["factory", f"qccd{m}"])
                if site:
                    entry["zone_type"] = "load" if n["id"] == "reservoir" else "trap"
                nodes.append(entry)
            for s in plan["segments"]:
                segments.append(dict(id=_fac(m, s["id"].replace("/", "--")), ends=[_fac(m, s["a"]), _fac(m, s["b"])],
                                     labels=list(s.get("labels", ["rail"])), capacity=s.get("cap", 2), length=1.0))
            # delivery: up out of the lane, across at a height of its own, up into the port
            top = min(p[1] for p in fpos.values())
            count = len(mod["ports"])
            for slot, port in enumerate(mod["ports"]):
                out = fpos[f"out{_lane_index(mod, slot)}"]
                level = top - FACTORY_GAP * (slot + 1) / (count + 1)
                bend = [_fac(m, f"d{slot}a"), _fac(m, f"d{slot}b")]
                nodes.append(dict(id=bend[0], kind="junction", pos=[out[0], level], capacity=0,
                                  labels=["factory", "delivery", f"qccd{m}"]))
                nodes.append(dict(id=bend[1], kind="junction", pos=[where[port][0], level], capacity=0,
                                  labels=["factory", "delivery", f"qccd{m}"]))
                chain = [_fac(m, f"out{_lane_index(mod, slot)}"), *bend, _mod(m, port)]
                for k, (a, b) in enumerate(zip(chain, chain[1:])):
                    segments.append(dict(id=_fac(m, f"deliver{slot}.{k}"), ends=[a, b],
                                         labels=["rail", "delivery"], capacity=1, length=1.0))
            width = max(width, max(fx) - min(fx))
        x += width + GAP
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
    return load_arch(json.dumps(doc)), doc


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


def whole_program(modules, segments, doc):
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

    # --- factories: every recorded attempt, at its recorded start and end
    used = {}
    where = dict(placement)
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
            lane = _lane_index(modules[m], slot)
            zones = [_fac(m, f"L{lane}.Z{z}") for z in range(len(ZONES))]
            for a, attempt in enumerate(attempts):
                span = (attempt["end"] - attempt["start"]) / (len(zones) + 1)
                for h, stop in enumerate(zones):
                    h0 = attempt["start"] + round(h * span)
                    h1 = attempt["start"] + round((h + 1) * span)
                    events.append((h0, order, dict(
                        type="simd", id=0, **{"class": "shuttle"}, mode="inter",
                        participants=[{"ion": ion, "from": where[ion], "to": stop,
                                       "via": graph.path(where[ion], stop)}],
                        t0=h0, t1=h1, meta=dict(qccd=owner, factory=True, job=pair["job"], attempt=a,
                                                zone=ZONES[h], illustrative=True)),
                        dict(m=m, factory=True, job=pair["job"], attempt=a, zone=ZONES[h], ion=ion)))
                    order += 1
                    where[ion] = stop
                accepted = attempt["targets"] == [1, 1]
                h0 = attempt["start"] + round(len(zones) * span)
                dest = _mod(m, modules[m]["ports"][slot]) if accepted else _fac(m, "reservoir")
                events.append((h0, order, dict(
                    type="simd", id=0, **{"class": "shuttle"}, mode="inter",
                    participants=[{"ion": ion, "from": where[ion], "to": dest, "via": graph.path(where[ion], dest)}],
                    t0=h0, t1=attempt["end"], meta=dict(qccd=owner, factory=True, job=pair["job"], attempt=a,
                                                        decision="accept" if accepted else "reject")),
                    dict(m=m, factory=True, job=pair["job"], attempt=a, decision=accepted, ion=ion,
                         recorded=attempt["end"])))
                order += 1
                where[ion] = dest

    events.sort(key=lambda e: (e[0], e[1]))
    prog = TSIR("distributed-machine", "distributed-machine")
    prog.add(Instruction.from_json(dict(type="init", id=0, placement=placement, quanta=quanta,
                                        meta=dict(kind="init", note="every QCCD and its Bell factory"))))
    marks = []
    locations = dict(placement)
    ids = {}
    for t0, _, d, mark in events:
        d = dict(d, id=prog.next_id())
        # a spent Bell ion still on the port goes back to the reservoir before the next delivery
        if mark.get("decision") is True:
            port = d["participants"][0]["to"]
            for other, site in list(locations.items()):
                if site == port and other != mark["ion"]:
                    home = _fac(mark["m"], "reservoir")
                    back = Instruction.from_json(dict(
                        type="simd", id=prog.next_id(), **{"class": "shuttle"}, mode="inter",
                        participants=[{"ion": other, "from": port, "to": home, "via": graph.path(port, home)}],
                        t0=t0, t1=t0, meta=dict(qccd=modules[mark["m"]]["name"], factory=True, spent=True,
                                                illustrative=True)))
                    prog.add(back)
                    locations[other] = home
                    marks.append(dict(id=back.id, frame=len(prog.instructions) - 1, label="return",
                                      note=f"Spent Bell ion {other} leaves the port on the return rail"))
        ins = Instruction.from_json(d)
        prog.add(ins)
        for p in ins.participants:
            locations[p.ion] = p.dst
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
    reservoir = {m: 2 + sum(1 for name, site in placement.items() if site == _fac(m, "reservoir"))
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


def render_bundle(bundle, path, *, title, lede, facts=(), index=None, reproduce=None):
    """The design page: the ordinary Studio template over the whole machine."""
    from ..viz.render import render_html

    modules, segments = bundle["modules"], bundle["segments"]
    # the reservoir's size depends on how many Bell ions the program uses: build twice
    _, doc = combined_arch(modules, {m: 2 for m in range(len(modules))})
    _, _, _, reservoir = whole_program(modules, segments, doc)
    arch, doc = combined_arch(modules, reservoir)
    prog, marks, ids, _ = whole_program(modules, segments, doc)
    model = corrected_model()
    result = replay(prog, arch, model, check_rules=False)
    with TemporaryDirectory() as tmp:
        source = whole_source(modules, segments, ids, tmp)
    # the machine in the catalogs' terms, for readers of the page record (tests, agents)
    machine = {k: v for k, v in summary(bundle).items() if k != "factories"}
    machine["pairs"] = [{k: v for k, v in p.items() if k != "attempts"} for p in machine["pairs"]]
    notes = {"title": "Shared machine clock", "marks": marks, "machine": machine,
             "facts": [*facts, "Module instructions and factory attempt boundaries are recorded "
                               "shared-clock times; motion between zones inside one attempt is illustrative"]}
    if index:
        notes["index"] = index
    return render_html(arch, prog, result, model, Path(path), headline=title, lede=lede,
                       notes=notes, source=source, reproduce=reproduce)


def render_whole_machine(run, targets, prepared, nodes, starts, path, *, title, lede, **page):
    bundle = dict(modules=machine_modules(run["machine"]), links=machine_links(run["machine"]),
                  segments=[run_segment(run, targets, prepared, nodes, starts)])
    return render_bundle(bundle, path, title=title, lede=lede, **page)
