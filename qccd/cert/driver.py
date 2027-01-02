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
from .planner import propose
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


#: what the notes say of a route this project's router proposed
PROPOSED = ("this site's router (qccd.cert.planner), proposing; QCCDCert's routing-proposal stage "
            "admitted every transport with its legality proof")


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


def greedy_route(tr: M.Translation, rules: list[dict], qasm_path: Path, tc: Toolchain):
    """The router `compile_for_machine` falls back to: see `planner`."""
    return propose(tr.hardware, tr.rest, qasm_path, tc), PROPOSED, None


def compile_for_machine(arch, model, qasm_path: str | Path, folder: str | Path, *,
                        tc: Toolchain | None = None, extra_rules: list[dict] = (),
                        search_seconds: float = 120, joint_shuttles: bool = False, router=None) -> Result:
    """`search_seconds` boxes QCCDCert's own transport search; past it, or when the search
    finds no route, this project's router proposes the routes and QCCDCert checks them.

    `router(translation, rules, qasm_path, tc)` replaces both, for a caller whose ions have
    declared places: it answers the route plan, the sentence the notes say of it, and the
    search's evidence or None.  Nothing it answers is trusted: QCCDCert admits each transport."""
    tc = tc or find()
    qasm_path = Path(qasm_path)
    waves = M.waveforms(qasm_path, tc)
    tr = M.translate(arch, model, waves)
    rules = rules_for_machine(arch, tr, extra_rules, joint_shuttles=joint_shuttles)
    text = qasm_path.read_text(encoding="utf-8")
    comp, routing, route_evidence = None, "QCCDCert's transport search", None
    if router is None:
        searched = Toolchain(tc.root, timeout=min(tc.timeout, search_seconds))
        try:
            comp = compile_dir(folder, tr.hardware, rules, text, tc=searched, profile="qiskit")
        except (ToolFailed, subprocess.TimeoutExpired) as exc:
            if isinstance(exc, ToolFailed) and "No placement, route" not in exc.output:
                raise
    if comp is None:
        plan, routing, route_evidence = (router or greedy_route)(tr, rules, qasm_path, tc)
        comp = compile_dir(folder, tr.hardware, rules, text, tc=tc, profile="qiskit", route_plan=plan)
    tr.notes.append(f"Routing: {routing}.")
    prog = to_tsir(tr, comp.execution, name=qasm_path.stem, arch_spec=arch.name, stages=comp.stages, qasm=comp.qasm)
    (Path(folder) / "prog.tsir.json").write_text(json.dumps(prog, indent=1) + "\n", encoding="utf-8")
    (Path(folder) / "translation.json").write_text(json.dumps(
        {"site_ids": tr.site_ids, "path_segments": tr.path_segments, "path_nodes": tr.path_nodes,
         "notes": tr.notes}, indent=1) + "\n", encoding="utf-8")
    cert = certificate(prog, comp.qasm)
    (Path(folder) / "prog.qcert.json").write_text(json.dumps(cert, indent=1) + "\n", encoding="utf-8")
    return Result(tr, rules, comp, prog, cert, route_evidence)
