"""Compile a circuit for a studio machine with QCCDCert.

    from qccd.cert.driver import compile_for_machine
    r = compile_for_machine(arch, model, "bell.qasm", "out/bell")
    r.compilation.finish        # QCCDCert's finish time (µs, the translation's unit)
    r.tsir                      # the same target code as a TSIR programme for the player

1. the compiler lists the program's exact waveforms (`qccd-dynamic catalogue`);
2. `machine.translate` writes the machine as a QCCDCert hardware program;
3. the rule program: `cap` (no site over capacity during an event), `rest` (no ion rests on a
   junction), `wave` (one waveform per transport channel per event);
4. QCCDCert compiles (`compile.compile_dir`): every stage, the timed target code, the
   parallel schedule;
5. `tsir.to_tsir` turns the target code into TSIR, with each instruction's source statement.

Steps 1-4 are QCCDCert's and Theorem `verified_compilation` covers their result.  What the
studio's own replay then reports about the TSIR (its R-rules, heat, cooling) is this
project's extension and is labelled so wherever it is shown.
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

from . import machine as M
from .compile import Compilation, compile_dir
from .examples import CAP, ONE_WAVEFORM, const, observe
from .toolchain import Toolchain, ToolFailed, find
from .tsir import certificate, to_tsir

#: R12 as an assertion: one optical action per site per event.
ONE_PER_TRAP = {"name": "beam", "category": "operationTiming",
                "formula": {"all": {"name": "s", "domain": "sites",
                                    "body": {"le": {"lhs": observe("pulsesAt", "s"), "rhs": const(1)}}}}}
#: R4 as an assertion: one movement class per step -- a transport uses one channel only
#: (the shared shuttle channel, or one loop's rotation channel).
ONE_CLASS = {"name": "class", "category": "transportControl",
             "formula": {"all": {"name": "c", "domain": "channels",
                                 "body": {"or": {"lhs": {"eq": {"lhs": observe("channelUse", "c"), "rhs": const(0)}},
                                                 "rhs": {"eq": {"lhs": observe("channelUse", "c"),
                                                                "rhs": {"atom": {"expression": {"base": {"expression": "moveCount"}}}}}}}}}}}
#: A designer's placement rule: at most one ion per site at the start.
SPREAD = {"name": "spread", "category": "staticOccupancy",
          "formula": {"all": {"name": "s", "domain": "sites",
                              "body": {"implies": {"lhs": {"and": {"lhs": {"eq": {"lhs": {"atom": {"expression": {"base": {"expression": "start"}}}}, "rhs": const(0)}},
                                                                    "rhs": {"eq": {"lhs": {"atom": {"expression": {"base": {"expression": "duration"}}}}, "rhs": const(0)}}}},
                                                   "rhs": {"le": {"lhs": observe({"occupancy": {"phase": "before"}}, "s"), "rhs": const(1)}}}}}}}


@dataclass
class Result:
    translation: M.Translation
    rules: list[dict]
    compilation: Compilation
    tsir: dict
    certificate: dict          # the circuit side of qccd.ir.source_map.build
    routing_search: dict | None = None


def rest_rule(tr: M.Translation, n_traps: int) -> dict | None:
    """`assert rest: N+(J..) = 0 and ...;` -- after every event, no ion sits on a junction
    (a pure junction, or a trap where three or more rails meet: studio rule R23)."""
    js = list(tr.rest)
    if not js:
        return None
    f = None
    for j in js:
        eq = {"eq": {"lhs": observe({"occupancy": {"phase": "after"}}, j), "rhs": const(0)}}
        f = eq if f is None else {"and": {"lhs": f, "rhs": eq}}
    return {"name": "rest", "category": "staticOccupancy", "formula": f}


def joint_transport_rules(arch, translation):
    """Encode Studio rail capacities, loop directions and per-layer waveform agreement."""
    from collections import defaultdict
    from ..verify.rules import enters_bend, hop_label, loop_node_set

    def uses(indices):
        first, *rest = indices
        total = observe("pathUse", first)
        for i in rest:
            total = {"add": {"lhs": total, "rhs": observe("pathUse", i)}}
        return total

    dev = arch.device
    on_loop = loop_node_set(dev)
    rail_paths = defaultdict(list)
    classes = defaultdict(lambda: defaultdict(set))
    loop_indices = {lid: {site: i for i, site in enumerate(loop.nodes)} for lid, loop in dev.loops.items()}
    for i, (sites, segments) in enumerate(zip(translation.path_nodes, translation.path_segments, strict=True)):
        labels, layers = [], set()
        for a, b, sid in zip(sites[:-1], sites[1:], segments, strict=True):
            rail_paths[sid].append(i)
            seg = dev.segments[sid]
            if seg.loop is not None:
                seq = loop_indices[seg.loop]
                direction = (seq[b] - seq[a]) % len(seq)
                classes["loop", seg.loop][direction].add(i)
            if not enters_bend(dev, a, b, seg):
                labels.append(hop_label(dev, on_loop, a, b, seg))
            layers.update((dev.layer_of(a), dev.layer_of(b)))
        if arch.control.get("model", "simd_classes") != "direct":
            for layer in layers:
                classes["motion", layer][tuple(labels)].add(i)
    rules = []

    def add(name, formula):
        rules.append(dict(name=f"{name}{len(rules)}", category="transportControl", formula=formula))

    for sid, indices in rail_paths.items():
        add("rail", {"le": {"lhs": uses(indices), "rhs": const(dev.segments[sid].capacity)}})
    for groups in classes.values():
        if len(groups) > 1:
            for key, indices in groups.items():
                others = set.union(*(paths for label, paths in groups.items() if label != key))
                add("motion", {"or": {"lhs": {"eq": {"lhs": uses(sorted(indices)), "rhs": const(0)}},
                                      "rhs": {"eq": {"lhs": uses(sorted(others)), "rhs": const(0)}}}})
    return rules


def rules_for_machine(arch, translation, extra_rules=(), *, joint_shuttles=False):
    rest = rest_rule(translation, len(arch.device.sites()))
    return [CAP, *([rest] if rest else []), ONE_WAVEFORM, ONE_PER_TRAP,
            *([ONE_CLASS] if translation.loop_channels else []),
            *(joint_transport_rules(arch, translation) if joint_shuttles else []), *extra_rules]


def compile_for_machine(arch, model, qasm_path: str | Path, folder: str | Path, *,
                        tc: Toolchain | None = None, extra_rules: list[dict] = (),
                        search_seconds: float = 120, initial_sites: tuple[str, ...] | None = None,
                        waypoints: tuple[tuple[int, str], ...] = (),
                        round_trips: dict[int, tuple[str, ...]] | None = None, minimum_moves: bool = False,
                        resident_sites: tuple[str, ...] | None = None,
                        feedback_plan: dict | None = None, joint_shuttles: bool = False,
                        whole_itinerary: bool = False, restore_register: bool = False) -> Result:
    """`search_seconds` boxes QCCDCert's own transport search; past it, or when the search
    finds no route, this project's router proposes the routes and QCCDCert checks them.
    A fixed live-in placement or mandatory delivery waypoints use the same checked proposal path.
    Each round trip lists sites from a live ion's output port to its gate. The router follows
    them on first use and in reverse before reset, including on subsequent uses of the ion."""
    joint_shuttles = joint_shuttles or whole_itinerary
    if restore_register and (initial_sites is None or feedback_plan is not None or
                             (minimum_moves and resident_sites is not None)):
        raise ValueError("return routing requires a fixed entry placement")
    if joint_shuttles and (minimum_moves or feedback_plan is not None):
        raise ValueError("joint shuttle synthesis needs its own endpoint routing policy")
    tc = tc or find()
    qasm_path = Path(qasm_path)
    waves = M.waveforms(qasm_path, tc)
    tr = M.translate(arch, model, waves)
    rules = rules_for_machine(arch, tr, extra_rules, joint_shuttles=joint_shuttles)
    text = qasm_path.read_text(encoding="utf-8")
    routing = "QCCDCert's transport search"
    searched = Toolchain(tc.root, timeout=min(tc.timeout, search_seconds))
    comp = None
    route_evidence = {}
    if feedback_plan is not None:
        if initial_sites is None or resident_sites is None or minimum_moves or waypoints:
            raise ValueError("a feedback plan requires its resident domain and reserved work ports")
        initial = feedback_plan["initial"]
        reserved = [tr.site_ids.index(s) for s in initial_sites]
        residents = len(reserved) - len(round_trips or {})
        eligible = {tr.site_ids.index(s) for s in resident_sites}
        if (residents < 0 or sorted(round_trips or {}) != list(range(residents, len(reserved))) or
                len(initial) != len(reserved) or len(set(initial)) != len(initial) or
                any(type(i) is not int for i in initial) or initial[residents:] != reserved[residents:] or
                not set(initial[:residents]).issubset(eligible)):
            raise ValueError("feedback plan starts outside the declared resident sites or work ports")
        comp = compile_dir(folder, tr.hardware, rules, text, tc=tc, profile="qiskit", route_plan=feedback_plan)
        routing = "QCCDCert admitted the route from the shared feedback placement"
    elif (initial_sites is None and not waypoints and not round_trips and not minimum_moves
          and resident_sites is None and not joint_shuttles):
        try:
            comp = compile_dir(folder, tr.hardware, rules, text, tc=searched, profile="qiskit")
        except (ToolFailed, subprocess.TimeoutExpired) as exc:
            if isinstance(exc, ToolFailed) and "No placement, route" not in exc.output:
                raise
    if comp is None:
        # QCCDCert admits each proposed transport, including any required delivery moves.
        from .planner import propose
        initial = None if initial_sites is None else [tr.site_ids.index(s) for s in initial_sites]
        visits = tuple((ion, tr.site_ids.index(site)) for ion, site in waypoints)
        routes = {ion: tuple(tr.site_ids.index(site) for site in path)
                  for ion, path in (round_trips or {}).items()}
        plan = propose(tr.hardware, tr.rest, qasm_path, tc, initial=initial, waypoints=visits, round_trips=routes,
                       route_evidence=route_evidence, minimum_moves=minimum_moves,
                       joint_rules=rules if joint_shuttles else None, whole_itinerary=whole_itinerary,
                       restore_register=restore_register,
                       resident_sites=None if resident_sites is None else tuple(tr.site_ids.index(s) for s in resident_sites))
        comp = compile_dir(folder, tr.hardware, rules, text, tc=tc, profile="qiskit", route_plan=plan)
        routing = ("this site's router (qccd.cert.planner), proposing; QCCDCert's routing-proposal stage "
                   "admitted every transport with its legality proof")
        if joint_shuttles:
            scope = ("the complete closed endpoint itinerary" if restore_register else
                     "the complete endpoint itinerary" if whole_itinerary or "stageFailure" in route_evidence
                     else "each delivery and pulse rendezvous")
            routing = (f"Lean minimized the shuttle events for {scope} "
                       f"({route_evidence['receipt']['events']} events in this program)")
        elif minimum_moves and restore_register:
            moves = sum(len(group) for group in plan["transports"])
            routing = f"Lean minimized the closed endpoint itinerary to {moves} single-ion moves"
        elif route_evidence:
            routing = f"Lean endpoint search found a minimum of {route_evidence['receipt']['moves']} single-ion moves"
    tr.notes.append(f"Routing: {routing}.")
    prog = to_tsir(tr, comp.execution, name=qasm_path.stem, arch_spec=arch.name, stages=comp.stages, qasm=comp.qasm)
    (Path(folder) / "prog.tsir.json").write_text(json.dumps(prog, indent=1) + "\n", encoding="utf-8")
    (Path(folder) / "translation.json").write_text(json.dumps(
        {"site_ids": tr.site_ids, "path_segments": tr.path_segments, "path_nodes": tr.path_nodes,
         "notes": tr.notes}, indent=1) + "\n", encoding="utf-8")
    cert = certificate(prog, comp.qasm)
    (Path(folder) / "prog.qcert.json").write_text(json.dumps(cert, indent=1) + "\n", encoding="utf-8")
    return Result(tr, rules, comp, prog, cert, route_evidence or None)
