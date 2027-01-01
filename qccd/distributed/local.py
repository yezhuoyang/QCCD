"""Compile the two local projections of a completed consumer branch.

Each projection takes its two ion states as inputs. Received classical bits
are specialized to this transcript. Both cooled local targets supply their
route, pulses and timing to the shared Lean scheduler.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from ..arch import Architecture
from ..cert.driver import SPREAD
from ..cert.extensions import heat
from ..cert.toolchain import ROOT
from ..cost import corrected_model
from ..ir.source_map import build as source_map
from ..verify import verify
from ..viz.render import render_html
from .admission import certify, run_bytes
from .check import check, native_branch
from .endpoint_routing import compile_endpoint
from .handoff import DEFAULT_FLIGHT_NS, GATE, PORT, STORE, lane, witness


def local_sources(run):
    if check(run)["status"] != "completed":
        raise ValueError("a timed-out run has no consumer to compile")
    m1, m2 = run["consumer"]["bits"]
    sign1, sign2 = run["attempts"][-1]["signs"]
    bits = {"m1": m1, "m2": m2, "negative": sign1 != sign2}
    header = ['OPENQASM 2.0;', 'include "qelib1.inc";', 'qreg q[2];', 'creg c[1];']
    sources = {module: header.copy() for module in run["modules"]}
    wires = {"data": "q[0]", "net": "q[1]"}
    for op, *args in run["program"]:
        if op in ("SEND", "RECEIVE"):
            continue
        module, role = args[0].split(".")
        q = wires[role]
        if op == "CX":
            other = wires[args[1].split(".")[1]]
            sources[module].append(f"cx {q},{other};")
        elif op == "M":
            sources[module].append(f"measure {q} -> c[0];")
        elif op in ("X_IF", "Z_IF"):
            if bits[args[1]]:
                sources[module].append(f"{op[0].lower()} {q};")
        else:
            sources[module].append(f"{op.lower()} {q};")
    return {module: "\n".join(lines) + "\n" for module, lines in sources.items()}


def architecture(name):
    machine = ROOT / "qccd" / "site" / "compiled" / f"{name}.arch.json"
    return Architecture.from_json(json.loads(machine.read_text(encoding="utf-8")))


def prepare_consumer(module, arch, model, tsir, pair):
    prog, _ = heat(tsir, arch, model)
    report = verify(prog, arch, model, check_metrics=False)
    if not report.ok():
        raise ValueError(f"module {module} failed local replay: {report.summary()['rules']['failed']}")
    input_lane = lane(prog, report.result, pair)
    input_lane["targetSha256"] = hashlib.sha256(run_bytes(tsir)).hexdigest()
    return prog, report, input_lane


def render_consumer(module, arch, model, prepared, certificate, qasm, page, clock):
    prog, report, _ = prepared
    summary = report.summary()
    marks = []
    frames = {ins.id: frame for frame, ins in enumerate(prog.instructions)}
    for event in clock["clock"]:
        if event["owner"] == module and event["id"] is not None:
            i = event["id"]
            marks.append({"id": i, "frame": frames[i], "kind": "note", "label": event["kind"],
                          "note": f"Shared clock {event['startNs'] / 1000:g}–{event['endNs'] / 1000:g} µs"})
    render_html(arch, prog, report.result, model, page,
                headline=f"Remote CNOT · module {module}",
                lede=f"Pair {clock['pair']}. The network ion q[1] travels from {PORT} through "
                     f"storage at {STORE} to q[0] at the gate {GATE}.",
                notes={"title": "Shared execution clock", "facts": [("The playback clock is local. "
                       "Instruction notes give the shared time from the start of the factory request.")],
                       "marks": marks},
                source=source_map(prog, certificate, qasm))
    return {"page": str(page), "device": arch.name, "local_runtime_us": summary["metrics"]["runtime_us"],
            "passed_rules": summary["rules"]["passed"],
            "local_transport_steps": sum(i.type == "simd" for i in prog.instructions)}


def compile_local(run: dict, folder: Path, *, flight_ns=DEFAULT_FLIGHT_NS) -> dict:
    model = corrected_model()
    prepared = {}
    targets = {}
    endpoints = {}
    for module, source in local_sources(run).items():
        arch = architecture(run["modules"][module])
        local = folder / module
        local.mkdir(parents=True, exist_ok=True)
        qasm = local / "endpoint.qasm"
        qasm.write_text(source, encoding="utf-8")
        result = compile_endpoint(arch, model, qasm, local, extra_rules=[SPREAD],
                                  initial_sites=(GATE, PORT), waypoints=((1, STORE), (1, GATE)))
        prepared[module] = prepare_consumer(module, arch, model, result.tsir, run["consumer"]["pair"])
        targets[module] = arch, result.certificate, qasm
        endpoints[module] = {"source": source, "target": result.tsir, "certificate": result.certificate,
                             "compiler": result.compilation.fingerprint}
    trace = witness(run, {m: p[2] for m, p in prepared.items()}, flight_ns)
    clock = certify(trace, handoff=True)
    native = native_branch(run, {m: p[0] for m, p in prepared.items()}, clock)
    for name, doc in (("handoff", trace), ("shared-clock", clock), ("endpoints", endpoints), ("native-replay", native)):
        (folder / f"{name}.json").write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    results = {}
    for module, (arch, certificate, qasm) in targets.items():
        results[module] = render_consumer(module, arch, model, prepared[module], certificate, qasm,
                                          qasm.parent / "index.html", clock)
    return results
