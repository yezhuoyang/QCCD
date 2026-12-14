"""Five optical docks on a pentagonal rail, with matched two- and five-lane runs."""
import json
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from ..distributed.admission import verification_session
from ..distributed.circuit_replay import check_clifford
from ..distributed.continuous import render_machine_design, render_timed_modules
from ..distributed.dispatch_order import timing_sweep
from .distributed_ghz_floorplans import EXAMPLES
from .distributed_h_tree import replay_design, write_archive
from .distributed_wheel import machine_for as wheel_machine


WIDTHS = (2, 5)
SOURCE = EXAMPLES / "pentagon-ghz6.qasm"


def machine_for(width):
    if type(width) is not int or not 1 <= width <= 5:
        raise ValueError("the pentagonal hub has five optical docks")
    wheel = wheel_machine("wheel-mixed")
    arch = json.loads((EXAMPLES / "pentagon-hub.arch.json").read_bytes())
    hub = dict(architecture=arch, gate="Gate", storage="Store", ports=[f"Dock{i}" for i in range(5)])
    leaves = [dict(e, ports=e["ports"][:1]) for e in wheel["endpoints"]]
    return dict(wheel, endpoints=[hub, *leaves], capacity=[1] * 6, homes=list(range(6)),
                slots=[5, 1, 1, 1, 1, 1], factoryLanes=[[i % width for i in range(5)], *[[0] for _ in leaves]],
                links=[dict(a=0, b=i + 1, channel=i) for i in range(5)])


@verification_session()
def refresh():
    cache = {}
    for width in WIDTHS:
        write_archive(f"pentagon-{width}", SOURCE.read_text(encoding="utf-8"), machine_for(width),
                      cache=cache, timing_trials=32)


@verification_session()
def catalog(folder, put):
    rows, histories, history = [], {}, None
    for width in WIDTHS:
        slug = f"pentagon-{width}"
        machine, run, targets, prepared, nodes, starts, ready = replay_design(folder, slug)
        draws = [(j["gate"], j["prep"]["attempts"], j["m1"], j["m2"]) for j in run["jobs"] if j["prep"]]
        if (machine != machine_for(width) or run["source"] != SOURCE.read_text(encoding="utf-8") or
                len(draws) != 5 or history is not None and history != draws):
            raise ValueError("pentagon comparison requires matching source gates and herald histories")
        history = draws
        if check_clifford(run, all_bell_signs=True)["signedBranches"] != 8**5:
            raise ValueError("the five-link logical channel failed symbolic replay")
        with ZipFile(folder / f"{slug}.zip") as archive:
            trials = json.loads(archive.read("factory-histories.json"))
        if trials != timing_sweep({"nodes": nodes}, 32, 64, cached_proof=trials["timingProof"]):
            raise ValueError("the sampled factory timings differ from their native clock")
        histories[width] = {r["seed"]: r["dataReadyNs"] for r in trials["completed"]}
        with TemporaryDirectory() as frames:
            clock = render_timed_modules(run, targets, prepared, frames, nodes, starts)
            pulses = [(a, b) for a, b, _, x, y, kind, *_ in clock["network"] if kind == "factory" and "0" in (x, y)]
            peak = max(sum(a <= t < b for a, b in pulses) for t, _ in pulses)
            if len(pulses) != 5 or peak != width:
                raise ValueError("native factory intervals differ from the installed hub capacity")
            other = next(n for n in WIDTHS if n != width)
            rel = f"distributed/designs/{slug}/index.html"
            page = render_machine_design(
                run, frames, clock, folder.parent / rel, title=f"Pentagonal QCCD with a {width}-lane Bell factory",
                description="Five optical links connect the pentagon to an H-tree, comb, racetrack, chain and "
                            "figure-eight. Press Play to run the six QCCDs together. Select a factory ion to "
                            "inspect its heralds, then follow the accepted ion from its dock to storage and the gate.",
                related_designs=[(f"Play the same circuit with {other} hub lanes", f"../pentagon-{other}/")],
                reproduction=([("Circuit, hardware, native programs, Lean receipt and 32 timing trials", f"../../{slug}.zip")],
                              f"python -m zipfile -e {slug}.zip replay\n"
                              "python -m qccd.distributed check-endpoints replay/source-run.json "
                              "replay/native-programs.json --statevector --design design.html"))
            put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
        rows.append(f'<tr><th scope="row"><a href="designs/{slug}/">Play {width}-lane hub</a></th>'
                    f'<td>{peak}</td><td>{ready / 1e6:.3f} ms</td><td>{trials["medianDataReadyNs"] / 1e6:.3f} ms</td>'
                    f'<td><a href="{slug}.zip" download>Reproduce</a></td></tr>')
    narrow, wide = (histories[n] for n in WIDTHS)
    if set(narrow) != set(range(32)) or narrow.keys() != wide.keys():
        raise ValueError("pentagon comparison needs the same completed factory histories")
    faster = sum(wide[seed] < t for seed, t in narrow.items())
    return ('<h2 id="pentagonal-hub">Five docks on a pentagonal QCCD</h2>'
            '<p>A central QCCD supplies five remote CNOTs for a six-qubit GHZ state. Its five neighbors each '
            'have a single preparation lane. On the two-lane hub, several docks share a lane. On the '
            'five-lane hub, each dock can prepare a pair independently. The gates share a control ion '
            'and use it in circuit order. Both simulations use the same heralds and gate readouts.</p>'
            '<div class="tw"><table><thead><tr><th>Joint Design</th><th>Peak simultaneous preparations</th>'
            '<th>Data ready, seed 2</th><th>Median over 32 histories</th><th>Replay files</th></tr></thead><tbody>'
            + ''.join(rows) + '</tbody></table></div>'
            f'<p>With gate readouts held fixed and Bell preparation times resampled, the five-lane hub '
            f'finished earlier in {faster} of 32 matched trials.</p>')
