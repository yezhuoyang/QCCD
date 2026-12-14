"""Run the five-vertex wheel graph on heterogeneous QCCDs and Bell factories."""
import json
from math import sqrt
from shutil import copyfile
from tempfile import TemporaryDirectory

from ..distributed.admission import run_bytes, verification_session
from ..distributed.circuit_replay import check_clifford, simulate_output
from ..distributed.continuous import render_machine_design, render_timed_modules
from ..distributed.design_selection import select_design
from .distributed_ghz_floorplans import EXAMPLES
from .distributed_h_tree import ASSETS, replay_design, write_archive


SOURCE = EXAMPLES / "wheel-graph.qasm"
EDGES = ((0, 1), (0, 2), (0, 3), (0, 4), (1, 2), (2, 3), (3, 4), (1, 4))
DESIGNS = {"wheel-mixed": "Mixed factory widths", "wheel-single": "One lane per module"}
COMPARISON = "wheel-timing-comparison.json"


def machine_for(slug):
    def load(name):
        return json.loads((EXAMPLES / f"{name}.machine.json").read_bytes())

    if slug not in DESIGNS:
        raise ValueError(f"unknown wheel machine {slug}")
    base = load("h-tree")
    tree, race, _, chain, _ = base["endpoints"]
    comb = load("comb-oracle")["endpoints"][0]
    figure = load("figure-eight")["endpoints"][0]
    endpoints = [tree, comb, race, chain, figure]
    slots = [len(e["ports"]) for e in endpoints]
    lanes = [[0, 1, 2, 3], [0, 1, 2], [0, 1], [0], [0, 0, 1]]
    if slug == "wheel-single":
        lanes = [[0] * n for n in slots]
    return dict(base, endpoints=endpoints, slots=slots, factoryLanes=lanes,
                links=[dict(a=a, b=b, channel=i) for i, (a, b) in enumerate(EDGES)])


@verification_session()
def refresh():
    cache = {}
    for slug in DESIGNS:
        write_archive(slug, SOURCE.read_text(encoding="utf-8"), machine_for(slug), cache=cache)


def check_wheel_state(run):
    _, state = simulate_output(run, reference=False)
    scale = state.amp.get(0, 0)
    if abs(abs(scale) - 1 / sqrt(32)) > 1e-10:
        raise ValueError("incorrect wheel graph amplitude at 00000")
    for word in range(32):
        phase = sum((word >> a & 1) * (word >> b & 1) for a, b in EDGES)
        if abs(state.amp.get(word, 0) - (-1) ** phase * scale) > 1e-10:
            raise ValueError(f"incorrect wheel graph phase at {word:05b}")


@verification_session()
def render_designs(folder, put):
    source = SOURCE.read_text(encoding="utf-8")
    rows = []
    history = None
    for slug, title in DESIGNS.items():
        machine, run, targets, prepared, nodes, starts, done = replay_design(folder, slug)
        if machine != machine_for(slug) or run["source"] != source:
            raise ValueError("wheel replay differs from the advertised hardware or source")
        check_wheel_state(run)
        if check_clifford(run, all_bell_signs=True)["signedBranches"] != 8**len(EDGES):
            raise ValueError("logical replay omitted wheel graph feedback outcomes")
        sample = [(j["gate"], j["prep"]["attempts"], j["m1"], j["m2"]) for j in run["jobs"] if j["prep"]]
        if len(sample) != len(EDGES) or history is not None and history != sample:
            raise ValueError("wheel comparison requires matched herald histories and gate readouts")
        history = sample
        widths = [len(set(row)) for row in machine["factoryLanes"]]
        with TemporaryDirectory() as frames:
            clock = render_timed_modules(run, targets, prepared, frames, nodes, starts)
            pulses = [(a, b, x, y) for a, b, _, x, y, kind, *_ in clock["network"] if kind == "factory"]
            if len(pulses) != len(EDGES):
                raise ValueError("wheel clock is missing a Bell preparation")
            peak = max(sum(a <= t < b for a, b, _, _ in pulses) for t, *_ in pulses)
            for i, width in enumerate(widths):
                local = [(a, b) for a, b, x, y in pulses if str(i) in (x, y)]
                if any(sum(a <= t < b for a, b in local) > width for t, _ in local):
                    raise ValueError("wheel schedule exceeds installed factory width")
            rel = f"distributed/designs/{slug}/index.html"
            page = render_machine_design(
                run, frames, clock, folder.parent / rel, title=f"Five-QCCD wheel · {title}",
                description="The H-tree connects to a comb, racetrack, chain and figure-eight. "
                            "The four outer modules also form a ring. Play all eight Bell deliveries together, "
                            "or pause and click a factory ion to inspect its attempt.",
                related_designs=[(label, f"../{peer}/") for peer, label in DESIGNS.items() if peer != slug],
                reproduction=([("Circuit, machine, native programs and Lean receipt", f"../../{slug}.zip")],
                              f"python -m zipfile -e {slug}.zip replay\n"
                              "python -m qccd.distributed compile-circuit replay/input.qasm replay/machine.json "
                              "--seed 2 --out run.json\npython -m qccd.distributed check-endpoints run.json "
                              "replay/native-programs.json --statevector --design design.html"))
            put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
        rows.append(f'<tr><th scope="row"><a href="designs/{slug}/">{title}</a></th>'
                    f'<td>{", ".join(map(str, widths))}</td><td>{peak}</td><td>{done/1e6:.3f} ms</td>'
                    f'<td><a href="{slug}.zip" download>Reproduce</a></td></tr>')
    return rows


def section(folder, rows):
    previews = []
    for module, name, lanes in ((0, "H-tree", 4), (1, "Comb", 3), (3, "Chain", 1)):
        preview = f"wheel-module-{module}.png"
        copyfile(ASSETS / preview, folder / preview)
        caption = f'{name} · {lanes} {"lane" if lanes == 1 else "lanes"}'
        previews.append(f'<figure class="fig"><a href="designs/wheel-mixed/#module-{module}">'
                        f'<img src="{preview}" alt="{name} QCCD with its Bell factory"><b>{caption}</b>'
                        '</a></figure>')
    return ('<h2 id="wheel-factories">Five different QCCDs on a wheel network</h2>'
            '<p>An H-tree sits at the hub. A comb, racetrack, straight chain and figure-eight form the rim. '
            'Play either design to see all five modules and their factories on one clock. '
            'Select an ion to follow a preparation attempt, or a shuttle to inspect its route.</p>'
            '<div class="gallery">' + ''.join(previews) + '</div>'
            '<div class="tw"><table><thead><tr><th>Play design</th><th>Factory lanes in module order</th>'
            '<th>Peak pairs in preparation</th><th>Data ready</th><th>Replay files</th></tr></thead>'
            '<tbody>' + ''.join(rows) + '</tbody></table></div>'
            '<p>Both machines prepare the same five-qubit wheel graph state with eight remote controlled-phase '
            'gates. The runs share the same seed, heralds and gate readouts. Statevector simulation checks '
            'all 32 output amplitudes against the graph state. A symbolic Clifford simulation also checks '
            'the logical channel for all 16,777,216 combinations of Bell signs and gate readouts.</p>'
            '<details><summary>Reproduce the logical simulation</summary><pre>'
            'python -m zipfile -e wheel-mixed.zip replay\npython -m qccd.distributed check-circuit '
            'replay/source-run.json --statevector --all-bell-signs</pre></details>')


def comparison(folder, selection):
    result = selection["receipt"]["dataReady"]
    names = [f"{slug}.zip" for slug in DESIGNS]
    if ([d["archive"] for d in selection["designs"]] != names or len(selection["requests"]) != 8
            or selection["objective"] != "dataReady" or result["selected"] != selection["selected"]):
        raise ValueError("unexpected candidates or objective in the wheel comparison")
    (folder / COMPARISON).write_bytes(run_bytes(selection))
    rows = []
    for (slug, title), row in zip(DESIGNS.items(), result["rows"], strict=True):
        rows.append(f'<tr><th scope="row"><a href="designs/{slug}/">{title}</a></th>'
                    f'<td>{row["maxDelayNs"]/1e6:.3f} ms</td></tr>')
    return ('<details id="wheel-timing"><summary>Which design is faster when Bell preparation times vary?</summary>'
            '<p>Each of the eight pairs can take between 0.75 and 15 ms. For every combination of integer '
            'nanosecond durations, Lean compares the two compiled schedules at the same durations and gate '
            'readouts. The table gives the most each machine can finish behind the other.</p>'
            '<table><thead><tr><th>Factory configuration</th><th>Maximum delay</th></tr></thead><tbody>'
            + ''.join(rows) + '</tbody></table>'
            f'<p><a href="{COMPARISON}" download>Download the timing witnesses and Lean receipt</a>. '
            'To reproduce the comparison, download the two machines above and run</p><pre>'
            'python -m qccd.distributed select-design ' + ' '.join(names)
            + ' --service-ns 750000 15000000 --statevector --out comparison.json</pre></details>')


@verification_session()
def catalog(folder, put):
    intro = section(folder, render_designs(folder, put))
    selection = select_design([folder / f"{slug}.zip" for slug in DESIGNS], (750_000, 15_000_000),
                              statevector=True)
    return intro + comparison(folder, selection)
