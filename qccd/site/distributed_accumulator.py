"""Collect five remote parity contributions at separate ports of a racetrack."""
import json
from shutil import copyfile
from tempfile import TemporaryDirectory

from ..distributed.admission import run_bytes, verification_session
from ..distributed.circuit_replay import check_clifford, simulate_output
from ..distributed.continuous import render_machine_design, render_timed_modules
from ..distributed.design_selection import select_design
from .distributed_ghz_floorplans import EXAMPLES
from .distributed_h_tree import ASSETS, replay_design, write_archive


SOURCE = EXAMPLES / "parity-accumulator.qasm"
WIDTHS = (5, 2)
COMPARISON = "parity-accumulator-timing.json"


def machine_for(width):
    def load(name):
        return json.loads((EXAMPLES / f"{name}.machine.json").read_bytes())

    base = load("h-tree")
    tree, race, ring, chain, _ = base["endpoints"]
    comb = load("comb-oracle")["endpoints"][0]
    figure = load("figure-eight")["endpoints"][0]
    hub = dict(race, ports=["S2", "S3", "S4", "S5", "S6"])
    if type(width) is not int or not 1 <= width <= len(hub["ports"]):
        raise ValueError("choose between one lane and one independent lane per hub port")
    endpoints = [hub, *(dict(e, ports=e["ports"][:1]) for e in (chain, ring, comb, tree, figure))]
    leaves = range(1, len(endpoints))
    lanes = [[slot % width for slot in range(len(hub["ports"]))]] + [[0] for _ in leaves]
    return dict(base, homes=list(range(len(endpoints))), capacity=[1] * len(endpoints),
                slots=[len(e["ports"]) for e in endpoints], endpoints=endpoints, factoryLanes=lanes,
                links=[dict(a=0, b=i, channel=i - 1) for i in leaves])


@verification_session()
def refresh():
    source = SOURCE.read_text(encoding="utf-8")
    cache = {}
    for width in WIDTHS:
        write_archive(f"parity-accumulator-{width}", source, machine_for(width), cache=cache)


def check_parity(run):
    _, state = simulate_output(run, reference=False)
    # Bit zero stores the parity of the other five bits. All 32 terms are in phase.
    scale = state.amp.get(0, 0)
    if abs(abs(scale)**2 - 1/32) > 1e-10 or any(
        abs(state.amp.get(word, 0) - (scale if word.bit_count() % 2 == 0 else 0)) > 1e-10
        for word in range(64)
    ):
        raise ValueError("the simulated output differs from the six-qubit parity state")
    return check_clifford(run, all_bell_signs=True)["signedBranches"]


@verification_session()
def catalog(folder, put):
    rows = []
    previews = []
    history = None
    for width in WIDTHS:
        slug = f"parity-accumulator-{width}"
        machine, run, targets, prepared, nodes, starts, done = replay_design(folder, slug)
        if machine != machine_for(width) or run["source"] != SOURCE.read_text(encoding="utf-8"):
            raise ValueError("parity replay differs from the displayed circuit or machine")
        jobs = [j for j in run["jobs"] if j["prep"]]
        sample = [(j["gate"], j["prep"]["attempts"], j["m1"], j["m2"]) for j in jobs]
        if len(jobs) != 5 or (history is not None and sample != history):
            raise ValueError("the two factories must replay the same heralds and gate readouts")
        history = sample
        if check_parity(run) != 8**5:
            raise ValueError("incomplete signed parity circuit simulation")
        with TemporaryDirectory() as frames:
            clock = render_timed_modules(run, targets, prepared, frames, nodes, starts)
            pairs = [(a, b) for a, b, _, x, y, kind, *_ in clock["network"]
                     if kind == "factory" and "0" in (x, y)]
            peak = max(sum(a <= t < b for a, b in pairs) for t, _ in pairs)
            if len(pairs) != 5 or peak != width:
                raise ValueError("hub factory occupancy differs from the native schedule")
            rel = f"distributed/designs/{slug}/index.html"
            page = render_machine_design(
                run, frames, clock, folder.parent / rel, title=f"Five-input parity · {width}-lane racetrack hub",
                description=f"Five leaf QCCDs each have a single-lane Bell factory. QCCD 0 has five output "
                            f"ports and {width} preparation lanes feeding one gate. Press Play to watch the "
                            "reservoirs, distillation attempts and local shuttles together. Select a factory "
                            "ion to inspect its heralds, or a site on the racetrack to inspect the native program.",
                related_designs=[(f"Play the {other}-lane hub", f"../parity-accumulator-{other}/")
                                 for other in WIDTHS if other != width],
                reproduction=([("Input circuit, editable machine, native programs and Lean receipt", f"../../{slug}.zip")],
                              f"python -m zipfile -e {slug}.zip replay\n"
                              "python -m qccd.distributed compile-circuit replay/input.qasm replay/machine.json "
                              "--seed 2 --out run.json\npython -m qccd.distributed check-circuit run.json "
                              "--statevector --all-bell-signs\npython -m qccd.distributed check-endpoints "
                              "run.json replay/native-programs.json --statevector --design design.html"))
            put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
        rows.append(f'<tr><th scope="row"><a href="designs/{slug}/">Play the {width}-lane hub</a></th>'
                    f'<td>{peak}</td><td>{done/1e6:.3f} ms</td>'
                    f'<td><a href="{slug}.zip" download>Reproduce</a></td></tr>')
        copyfile(ASSETS / f"{slug}.png", folder / f"{slug}.png")
        previews.append(f'<figure class="fig"><a href="designs/{slug}/"><img src="{slug}.png" '
                        f'alt="Racetrack above its {width}-lane Bell factory at 0.750 ms">'
                        f'<b>Play the {width}-lane hub</b></a></figure>')
    archives = [folder / f"parity-accumulator-{w}.zip" for w in WIDTHS]
    selection = select_design(archives, (750_000, 15_000_000), statevector=True)
    (folder / COMPARISON).write_bytes(run_bytes(selection))
    result = selection["receipt"]["dataReady"]
    winner = WIDTHS[result["selected"]]
    delays = [r["maxDelayNs"]/1e6 for r in result["rows"]]
    return ('<h2 id="parity-accumulator">Five inputs, one racetrack accumulator</h2>'
            '<p>A chain, docked ring, comb, H-tree and figure-eight each contribute one qubit to a parity '
            'calculation on a sixth QCCD. Each leaf has a single-lane Bell factory. The racetrack hub has '
            'five receiving ports. Play either design to see all six QCCDs and their factories on one clock.</p>'
            '<div class="gallery">' + ''.join(previews) + '</div>'
            '<table><thead><tr><th>Design</th><th>Peak pairs in preparation</th><th>Data ready</th>'
            '<th>Replay files</th></tr></thead><tbody>' + ''.join(rows) + '</tbody></table>'
            '<p>Both runs use the same circuit, floorplans, optical links and sampled heralds (seed 2). '
            'The statevector checks all 64 output amplitudes. The logical Clifford replay checks all '
            '32,768 combinations of Bell signs and gate readouts.</p>'
            '<details><summary>Compare factory sizes over a range of preparation times</summary>'
            '<p>For the recorded gate readouts, each pair can take any integer number of nanoseconds '
            'from 0.75 to 15 ms. Lean compares when the data are ready on the two native schedules '
            'at exactly the same five preparation durations. '
            f'The five-lane hub can finish at most {delays[0]:.3f} ms behind the two-lane hub, and '
            f'the two-lane hub can finish at most {delays[1]:.3f} ms behind the five-lane hub. '
            f'The compiler selects the {winner}-lane design by minimizing that worst delay.</p>'
            f'<p><a href="{COMPARISON}" download>Download the timing witnesses and Lean receipt</a>.</p>'
            '<pre>python -m qccd.distributed select-design parity-accumulator-5.zip parity-accumulator-2.zip '
            '--service-ns 750000 15000000 --statevector --out comparison.json</pre></details>')
