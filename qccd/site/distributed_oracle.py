"""Run one Bernstein–Vazirani oracle on three QCCD and Bell factory configurations."""
import hashlib
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory

from ..distributed.admission import DURATION_COMPARISON, checker_hash, run_bytes
from ..distributed.circuit_replay import simulate_output
from ..distributed.continuous import render_machine_design, render_timed_modules
from ..distributed.design_selection import align_requests, clock_plan, logical_requests, replay_bounds, select_design, service_intervals
from .distributed_h_tree import ASSETS, replay_design, write_archive


EXAMPLES = Path(__file__).resolve().parents[2] / "examples" / "distributed"
SERVICE_NS = (750_000, 15_000_000)
DESIGNS = (
    ("bv-chain", "Four-site chain", 1),
    ("bv-comb-serial", "Three-port comb", 1),
    ("bv-comb", "Three-port comb", 3),
)


def machine_for(slug):
    if slug == "bv-chain":
        return json.loads((ASSETS / "compact-star.machine.json").read_bytes())
    machine = json.loads((EXAMPLES / "comb-oracle.machine.json").read_bytes())
    if slug == "bv-comb-serial":
        machine["factoryLanes"][0] = [0] * machine["slots"][0]
    elif slug != "bv-comb":
        raise ValueError(f"unknown oracle design {slug}")
    return machine


def refresh():
    source = (EXAMPLES / "bernstein-vazirani-111.qasm").read_text(encoding="utf-8")
    cache = {}
    for slug, _, _ in DESIGNS:
        write_archive(slug, source, machine_for(slug), cache=cache)
    result = select_design([ASSETS / f"{slug}.zip" for slug, _, _ in DESIGNS], SERVICE_NS, statevector=True)
    (ASSETS / "bv-selection.json").write_bytes(run_bytes(result))


def catalog(folder, put):
    rows = []
    history = None
    clocks = []
    selection = (ASSETS / "bv-selection.json").read_bytes()
    result = json.loads(selection)
    request, proof = result["comparisonInput"], result["receipt"]
    if (proof["theorem"] != "QCCD.Distributed.DurationComparison.select"
            or proof["checker_sha256"] != checker_hash(DURATION_COMPARISON, request)
            or proof["run_sha256"] != hashlib.sha256(run_bytes(request)).hexdigest()):
        raise ValueError("timing comparison differs from its Lean receipt")
    source = (EXAMPLES / "bernstein-vazirani-111.qasm").read_text(encoding="utf-8")
    for i, (slug, hub, lanes) in enumerate(DESIGNS):
        machine, run, targets, prepared, nodes, starts, done = replay_design(folder, slug)
        if machine != machine_for(slug):
            raise ValueError(f"{slug} does not use its declared device")
        if run["source"] != source:
            raise ValueError(f"{slug} does not implement the oracle example")
        if result["designs"][i]["sha256"] != hashlib.sha256((folder / f"{slug}.zip").read_bytes()).hexdigest():
            raise ValueError(f"{slug} archive differs from the design used in the timing comparison")
        clocks.append((logical_requests(run), clock_plan(dict(nodes=nodes)), {}))
        attempts = [(j["gate"], j["prep"]["attempts"], j["m1"], j["m2"]) for j in run["jobs"] if j["prep"]]
        if history is not None and attempts != history:
            raise ValueError("the compared machines used different Bell attempts or gate readouts")
        history = attempts
        # q0 is the phase ancilla. The three input bits occupy q1 through q3.
        _, state = simulate_output(run, reference=False)
        probability = sum(abs(a)**2 for k, a in state.amp.items() if ((k >> 1) & 7) == 7)
        if not math.isclose(probability, 1., abs_tol=1e-10, rel_tol=0):
            raise ValueError(f"{slug} produced an incorrect Bernstein–Vazirani output")
        title = f"{hub} with {'one factory lane' if lanes == 1 else 'three factory lanes'}"
        with TemporaryDirectory() as frames:
            timeline = render_timed_modules(run, targets, prepared, frames, nodes, starts)
            pairs = [(a, b) for a, b, _, left, right, kind, *_ in timeline["network"]
                     if kind == "factory" and "0" in (left, right)]
            peak = max(sum(a <= t < b for a, b in pairs) for t, _ in pairs)
            if len(pairs) != 3 or peak != lanes or len(set(machine["factoryLanes"][0])) != lanes:
                raise ValueError(f"{slug} did not exercise its installed preparation lanes")
            rel = f"distributed/designs/{slug}/index.html"
            related = [(f"{name}, {n} factory {'lane' if n == 1 else 'lanes'}", f"../{peer}/")
                       for peer, name, n in DESIGNS if peer != slug]
            downloads = [(f"Compiled {name} ({n} {'lane' if n == 1 else 'lanes'})", f"../../{peer}.zip")
                         for peer, name, n in DESIGNS]
            downloads.append(("Timing comparison and Lean receipt", "../../bv-selection.json"))
            page = render_machine_design(
                run, frames, timeline, folder.parent / rel, title=title,
                description=("QCCD 0 holds the oracle ancilla. A racetrack, a docked ring and a chain hold "
                             "the three inputs. Each sends one remote CNOT to the oracle. Select a factory "
                             "ion to inspect its heralds, or step through QCCD 0 to follow an accepted ion "
                             f"into storage and the gate. The three input bits read 111 with probability "
                             f"{probability:.3f} in ideal simulation. Data are ready at {done/1e6:.3f} ms."),
                related_designs=related,
                reproduction=(downloads,
                              f"python -m zipfile -e {slug}.zip replay\n"
                              "python -m qccd.distributed compile-circuit replay/input.qasm replay/machine.json "
                              "--seed 2 --out run.json\n"
                              "python -m qccd.distributed check-endpoints run.json replay/native-programs.json "
                              "--statevector --design replay.html\n"
                              "python -m qccd.distributed select-design bv-chain.zip bv-comb-serial.zip bv-comb.zip "
                              "--service-ns 750000 15000000 --statevector --out selection.json"))
            put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
        delay = proof["dataReady"]["rows"][i]["maxDelayNs"]
        rows.append(f'<tr><td><a href="designs/{slug}/">{title}</a></td><td>{machine["slots"][0]}</td>'
                    f'<td>{peak}</td><td>{done/1e6:.3f} ms</td><td>{delay/1e6:.3f} ms</td></tr>')
    plans, labels = align_requests(clocks)
    intervals = service_intervals([r["job"] for r in labels], SERVICE_NS, ())
    if request != dict(plans=plans, intervals=intervals) or run_bytes(labels) != run_bytes(result["requests"]):
        raise ValueError("timing comparison differs from the replayed oracle schedules")
    replay_bounds(plans, intervals, proof)
    (folder / "bv-selection.json").write_bytes(selection)
    return ('<h2 id="oracle-floorplans">Choose the hardware for a distributed Bernstein–Vazirani circuit</h2>'
            '<p>Play all four QCCDs and their Bell factories on one clock. The oracle sits on a short chain '
            'or on a comb whose three loading spurs feed a common storage site and gate. '
            'Compare the two combs to isolate the effect of factory size. Each uses the same three output ports.</p>'
            '<div class="tw"><table><thead><tr><th>Play and debug the whole machine</th><th>Oracle ports</th>'
            '<th>Peak pairs in preparation</th><th>Data ready in playback</th><th>Worst extra time</th></tr></thead><tbody>' + ''.join(rows) +
            '</tbody></table></div><p>Each run uses the same circuit, optical links, herald attempts and gate '
            'readouts. The three satellite modules each have one factory lane. All three designs recover '
            'the hidden string 111 in ideal simulation. Worst extra time compares each machine against the fastest '
            'of the three for the same pair durations. Lean checks every integer duration from 0.75 to 15 ms '
            'per pair with the displayed feedback outcomes. <a href="bv-selection.json" download>Download the '
            'comparison and its timing witnesses</a>.</p>')
