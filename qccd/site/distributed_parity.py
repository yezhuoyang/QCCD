"""Compare QCCD geometry and Bell factory capacity on the same five-wire parity circuit."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from ..distributed.circuit_replay import simulate_output
from ..distributed.continuous import render_machine_design, render_timed_modules
from ..distributed.dispatch_order import timing_sweep
from .distributed_h_tree import replay_design, write_archive


EXAMPLES = Path(__file__).resolve().parents[2] / "examples" / "distributed"
SOURCE = EXAMPLES / "parity-fanout.qasm"
DESIGNS = {
    "parity-compact": "Short chain and racetrack",
    "parity-crossbar-shared": "X-junction with shared lanes",
    "parity-crossbar": "X-junction with independent lanes",
}


def machine_for(slug):
    if slug not in DESIGNS:
        raise ValueError(f"unknown parity machine {slug}")
    layout = "parity-crossbar" if slug == "parity-crossbar-shared" else slug
    machine = json.loads((EXAMPLES / f"{layout}.machine.json").read_bytes())
    if slug == "parity-crossbar-shared":
        machine["factoryLanes"] = [[0] * slots for slots in machine["slots"]]
    return machine


def refresh():
    source = SOURCE.read_text(encoding="utf-8")
    cache = {}
    for slug in DESIGNS:
        write_archive(slug, source, machine_for(slug), cache=cache, timing_trials=128)


def catalog(folder, put):
    source = SOURCE.read_text(encoding="utf-8")
    rows = []
    history = None
    for slug, title in DESIGNS.items():
        machine, run, targets, prepared, nodes, starts, done = replay_design(folder, slug)
        if machine != machine_for(slug) or run["source"] != source:
            raise ValueError(f"{slug} differs from the published source or floorplan")
        with ZipFile(folder / f"{slug}.zip") as archive:
            saved = json.loads(archive.read("factory-histories.json"))
        sweep = timing_sweep({"nodes": nodes}, 128, 64, cached_proof=saved["timingProof"])
        if sweep != saved or len(sweep["completed"]) != 128:
            raise ValueError(f"{slug} does not reproduce the 128 completed timing trials")
        jobs = [job for job in run["jobs"] if job["prep"]]
        sample = [(j["gate"], j["prep"]["attempts"], j["m1"], j["m2"]) for j in jobs]
        if len(jobs) != 6 or (history is not None and history != sample):
            raise ValueError("parity comparison requires matching attempts and readouts for all six pairs")
        history = sample
        _, state = simulate_output(run, reference=False)
        # q0 and q1 are the low bits. Each of the three output bits holds their XOR.
        expected = [a + 2*b + 28*(a ^ b) for a in (0, 1) for b in (0, 1)]
        if any(abs(abs(state.amp.get(k, 0))**2 - 0.25) > 1e-10 for k in expected):
            raise ValueError(f"{slug} did not copy the parity to all three outputs")

        with TemporaryDirectory() as frames:
            timeline = render_timed_modules(run, targets, prepared, frames, nodes, starts)
            pairs = [(row[0], row[1]) for row in timeline["network"] if row[5] == "factory"]
            peak = max(sum(start <= t < end for start, end in pairs) for t, _ in pairs)
            widths = ", ".join(str(len(set(lanes))) for lanes in machine["factoryLanes"])
            rel = f"distributed/designs/{slug}/index.html"
            hardware = ("QCCD 0 loads ions on a short chain." if slug == "parity-compact" else
                        "QCCD 0 receives ions on the north, east and south arms of an X-junction. "
                        "The west arm leads to storage and the gate.")
            page = render_machine_design(
                run, frames, timeline, folder.parent / rel, title=title,
                description=(f"{hardware} QCCDs 0 and 1 each send three remote CNOTs. "
                             f"The five factories have {widths} preparation lanes in module order. "
                             f"At peak, {peak} Bell pairs are in preparation across the machine. "
                             "Press Play or click a factory ion to inspect its detector results."),
                related_designs=[(label, f"../{other}/") for other, label in DESIGNS.items() if other != slug],
                reproduction=([("Circuit, editable machine, native programs and Lean receipt", f"../../{slug}.zip")],
                              f"python -m zipfile -e {slug}.zip replay\n"
                              "python -m qccd.distributed compile-circuit replay/input.qasm replay/machine.json "
                              "--seed 2 --out run.json\n"
                              "python -m qccd.distributed check-endpoints run.json replay/native-programs.json "
                              "--statevector --design replay.html"))
            put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
        rows.append(f'<tr><td><a href="designs/{slug}/">{title}</a></td><td>{widths}</td>'
                    f'<td>{peak}</td><td>{done / 1e6:.3f} ms</td>'
                    f'<td>{sweep["medianDataReadyNs"] / 1e6:.3f} ms</td></tr>')
    return ('<h2 id="parity-machines">One parity circuit on three machine designs</h2>'
            '<p>Two input QCCDs send their parity to three receivers over six optical links. '
            'Open a Design to play all five modules and their factories together.</p>'
            '<div class="tw"><table><thead><tr><th>Play and debug</th><th>Factory lanes on QCCDs 0–4</th>'
            '<th>Peak pairs in preparation</th><th>Data ready in playback</th><th>Median over 128 trials</th></tr></thead><tbody>'
            + ''.join(rows) + '</tbody></table></div>'
            '<p>The two X-junction machines have identical traps, loading ports and optical links. '
            'Their lane assignments determine which ports can prepare a pair at the same time. '
            'All three runs use the same sampled heralds and gate readouts. Lean checks the native execution '
            'on that branch, and a statevector replay checks it against the input circuit. '
            'For the median, the scheduler replays the same 128 sets of Bell preparation times on each design '
            'with the gate readouts fixed. Each archive includes the timing results and Lean receipt.</p>'
            '<details><summary>Try another floorplan or factory size</summary><p>Download the archive from a Design '
            'and extract it. In <code>machine.json</code>, each entry in <code>endpoints</code> lists a QCCD, '
            'its storage site, gate and output ports. In its <code>factoryLanes</code> row, give two ports the '
            'same lane number to share a preparation lane, or different numbers to prepare in parallel. '
            'Recompile the circuit and open <code>native/design.html</code> to play the resulting machine.</p>'
            '<pre>python -m qccd.distributed compile-circuit input.qasm machine.json --seed 2 --out run.json\n'
            'python -m qccd.distributed native-circuit run.json --out native</pre></details>')
