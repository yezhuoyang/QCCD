"""Compare a four-cycle graph state on matched QCCD floorplans and Bell factories."""
import json
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from ..distributed.admission import verification_session
from ..distributed.circuit_replay import simulate_output
from ..distributed.continuous import render_machine_design, render_timed_modules
from ..distributed.dispatch_order import timing_sweep
from .distributed_h_tree import ASSETS, replay_design, write_archive


EXAMPLES = Path(__file__).resolve().parents[2] / "examples" / "distributed"
DESIGNS = {
    "cluster-chain": "Chain with one lane per factory",
    "cluster-ladder-shared": "Ladder with one lane per factory",
    "cluster-ladder": "Ladder with two wider factories",
}


def machine_for(slug):
    if slug not in DESIGNS:
        raise ValueError(f"unknown cluster-state machine {slug}")
    machine = json.loads((EXAMPLES / "square-cluster.machine.json").read_bytes())
    if slug == "cluster-chain":
        machine["endpoints"][0] = dict(architecture="chain4", gate="C0", storage="C1", ports=["C2", "C3"])
    if slug != "cluster-ladder":
        machine["factoryLanes"] = [[0] * count for count in machine["slots"]]
    return machine


@verification_session()
def refresh():
    source = (EXAMPLES / "square-cluster.qasm").read_text(encoding="utf-8")
    cache = {}
    for slug in DESIGNS:
        write_archive(slug, source, machine_for(slug), cache=cache, timing_trials=128)


def check_cluster_state(run):
    # A graph state has equal absolute amplitudes. Each occupied edge contributes a minus sign.
    _, state = simulate_output(run, reference=False)
    edges = ((0, 1), (1, 2), (2, 3), (3, 0))
    phase = state.amp.get(0, 0) * 4
    if abs(abs(phase) - 1) > 1e-10:
        raise ValueError("incorrect graph-state amplitude at 0000")
    for word in range(16):
        sign = (-1) ** sum((word >> a & 1) * (word >> b & 1) for a, b in edges)
        if abs(state.amp.get(word, 0) - phase * sign / 4) > 1e-10:
            raise ValueError(f"incorrect graph-state amplitude at {word:04b}")


def catalog(folder, put):
    figures = []
    source = (EXAMPLES / "square-cluster.qasm").read_text(encoding="utf-8")
    history = None
    for slug, title in DESIGNS.items():
        machine, run, targets, prepared, nodes, starts, ready = replay_design(folder, slug)
        if machine != machine_for(slug) or run["source"] != source:
            raise ValueError(f"{slug} uses a different machine or circuit")
        check_cluster_state(run)
        sample = [(j["gate"], j["prep"]["attempts"], j["m1"], j["m2"]) for j in run["jobs"] if j["prep"]]
        if len(sample) != 4 or (history is not None and sample != history):
            raise ValueError("cluster-state machines must replay the same four pairs and detector outcomes")
        history = sample
        with ZipFile(folder / f"{slug}.zip") as archive:
            sweep = json.loads(archive.read("factory-histories.json"))
        if (timing_sweep({"nodes": nodes}, 128, 64, cached_proof=sweep["timingProof"]) != sweep
                or len(sweep["completed"]) != 128):
            raise ValueError(f"{slug} does not reproduce the timing comparison")
        median_ms = sweep["medianDataReadyNs"] / 1e6
        widths = ", ".join(str(len(set(row))) for row in machine["factoryLanes"])
        with TemporaryDirectory() as frames:
            clock = render_timed_modules(run, targets, prepared, frames, nodes, starts)
            pairs = [(a, b) for a, b, _, _, _, kind, *_ in clock["network"] if kind == "factory"]
            peak = max(sum(start <= t < end for start, end in pairs) for t, _ in pairs)
            rel = f"distributed/designs/{slug}/index.html"
            page = render_machine_design(
                run, frames, clock, folder.parent / rel, title=title,
                description=(f"Four QCCDs prepare a square cluster state. Factories 0 through 3 have {widths} "
                             f"lanes respectively. At peak, {peak} Bell pairs are in preparation. "
                             f"Play the run or select an ion to trace its route. Data are ready at "
                             f"{ready/1e6:.3f} ms in this run (seed 2)."),
                related_designs=[(label, f"../{peer}/") for peer, label in DESIGNS.items() if peer != slug],
                reproduction=([("Circuit, editable machine, native programs and Lean receipt", f"../../{slug}.zip")],
                              f"python -m zipfile -e {slug}.zip replay\n"
                              "python -m qccd.distributed compile-circuit replay/input.qasm replay/machine.json "
                              "--seed 2 --out run.json\n"
                              "python -m qccd.distributed check-endpoints run.json replay/native-programs.json "
                              "--statevector --design design.html"))
            put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
        preview = f"{slug}.png"
        copyfile(ASSETS / preview, folder / preview)
        figures.append(f'<figure class="fig"><a href="designs/{slug}/"><img src="{preview}" '
                       f'alt="QCCD 0 and its Bell factory in the {title.lower()} design">'
                       f'<b>{title}</b></a><figcaption>Factory lanes by module: {widths}. '
                       f'Peak of {peak} pairs in preparation. Median data-ready time {median_ms:.3f} ms.'
                       f'</figcaption></figure>')
    return ('<h2 id="cluster-floorplans">One square cluster state on three machines</h2>'
            '<p>Choose a floorplan to play and debug all four QCCDs and their Bell factories. '
            'The first two machines change the path from the loading ports to the gate. '
            'The third gives the ladder and racetrack a second preparation lane each. '
            'The docked ring and chain at the other end of the optical links each use one lane.</p>'
            '<div class="gallery">' + ''.join(figures) + '</div>'
            '<p>The previews show QCCD 0. Each timing median uses the same 128 simulated factory histories '
            'with gate readouts fixed. Lean checks the recorded native execution and the sampled clocks. '
            'A statevector replay checks all 16 amplitudes of the cluster state.</p>')
