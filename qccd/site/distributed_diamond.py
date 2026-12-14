"""Compare hub floorplans and factory widths on the same four-QCCD diamond."""
import json
from itertools import product
from shutil import copyfile
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from ..arch.generators import dual_loop, ring
from ..distributed.admission import (
    FACTORY_SHARING,
    certify,
    run_bytes,
    verification_session,
)
from ..distributed.circuit_replay import check_clifford, simulate_output
from ..distributed.continuous import render_machine_design, render_timed_modules
from ..distributed.design_selection import select_design
from .distributed_ghz_floorplans import (
    EXAMPLES,
    SERVICE_NS,
    checked_floorplan_comparison,
    write_machine,
)
from .distributed_h_tree import ASSETS, replay_design, write_archive

SOURCE = EXAMPLES / "diamond-graph.qasm"
EDGES = ((0, 1), (0, 2), (0, 3), (1, 3), (2, 3))
WIDTHS = (1, 2, 3)
HUBS = {"coupled-loops": "Coupled loops", "comb": "Comb", "cross": "Four-way junction"}
SELECTION = "diamond-floorplan-selection"


def machine_for(width, hub="comb"):
    if type(width) is not int or width not in WIDTHS:
        raise ValueError("the three-port diamond hub supports one to three factory lanes")
    if hub not in HUBS:
        raise ValueError(f"unknown diamond hub {hub!r}")
    base = json.loads((EXAMPLES / "comb-oracle.machine.json").read_bytes())
    junction = json.loads((EXAMPLES / "feedback-junction-ring.machine.json").read_bytes())["endpoints"][0]
    loop = json.loads((ASSETS.parent / "ring6d.arch.json").read_bytes())
    loop.update(name="Three-dock-ring", geometry=ring(5, 3, 3, dock_offset=1).to_json())
    endpoints = [base["endpoints"][0], junction, base["endpoints"][3],
                 {"architecture": loop, "gate": "A1", "storage": "S2", "ports": ["A5", "A9"]}]
    if hub == "coupled-loops":
        geometry = dual_loop(7, [2, 4], data_zone="trap").to_json()
        # A full pitch between the two end caps gives their control electrodes clearance.
        for node in geometry["nodes"]:
            node["pos"][0] *= 2
        geometry.update(generator="explicit", params={})
        arch = dict(loop, name="Coupled-loops", geometry=geometry,
                    description="Two concentric shuttle loops with two transfer junctions on each loop.")
        endpoints[0] = {"architecture": arch, "ports": ["AT1", "AT3", "AT5"], "storage": "DT3", "gate": "DB3"}
    elif hub == "cross":
        t = junction["architecture"]
        g = t["geometry"]
        north = dict(next(n for n in g["nodes"] if n["id"] == "West"), id="North", pos=[0, -1])
        arm = dict(g["segments"][0], id="North_J", ends=["North", "J"])
        geometry = dict(g, nodes=[*g["nodes"], north], segments=[*g["segments"], arm])
        arch = dict(t, name="Four-way-junction", geometry=geometry,
                    description="Three loading arms share a four-way junction leading to storage and the gate.")
        endpoints[0] = dict(junction, architecture=arch, ports=["West", "North", "East"])
    return dict(base, endpoints=endpoints, homes=list(range(4)), slots=[len(e["ports"]) for e in endpoints],
                factoryLanes=[[i % width for i in range(3)], [0, 1], [0], [0, 1]],
                links=[{"a": a, "b": b, "channel": i} for i, (a, b) in enumerate(EDGES)])


@verification_session()
def refresh():
    cache = {}
    paths = []
    for hub in HUBS:
        for width in WIDTHS:
            slug = f"diamond-{hub}-{width}"
            write_archive(slug, SOURCE.read_text(encoding="utf-8"), machine_for(width, hub), cache=cache)
            paths.append(ASSETS / f"{slug}.zip")
    result = select_design(paths, SERVICE_NS, statevector=True)
    (ASSETS / f"{SELECTION}.json").write_bytes(run_bytes(result))


def check_graph(run):
    _, state = simulate_output(run, reference=False)
    first = state.amp.get(0, 0)
    if abs(abs(first) - 0.25) > 1e-10:
        raise ValueError("incorrect four-qubit graph-state amplitude")
    for word in range(16):
        phase = sum((word >> a & 1) * (word >> b & 1) for a, b in EDGES)
        if abs(state.amp.get(word, 0) - (-1)**phase * first) > 1e-10:
            raise ValueError(f"incorrect diamond graph-state phase at {word:04b}")
    outcomes = check_clifford(run, all_bell_signs=True)["signedBranches"]
    if outcomes != 8**len(EDGES):
        raise ValueError("diamond simulation omitted signed branches")
    return outcomes


def hub_image(hub, width):
    if hub == "comb" and width == 3:
        return "diamond-module-0.png"
    return f"diamond-{hub}-{width}-hub.png"


def lane_comparison(cases):
    """Compare one and three lanes with the same circuit and factory draws."""
    def times(hub, metric):
        return ' and '.join(
            f'<a href="designs/diamond-{hub}-{lanes}/">{cases[hub, lanes][metric] / 1e6:.3f} ms</a>'
            for lanes in (1, 3))

    one, three = (cases["coupled-loops", n][1] for n in (1, 3))
    finish = (f'Both runs finish at {one / 1e6:.3f} ms.' if one == three else
              f'The two runs finish at {times("coupled-loops", 1)}.')
    return ('<p>Compare one lane with three on the same circuit. On the coupled-loop hub, the last hub pair '
            f'is ready at {times("coupled-loops", 0)}, respectively. {finish} '
            f'On the four-way junction, the one- and three-lane runs finish at {times("cross", 1)}.</p>')


def hub_previews(cases):
    cards = []
    for hub, label in HUBS.items():
        # Show one of each factory size on first visit.
        default = {"coupled-loops": 1, "comb": 3, "cross": 2}[hub]
        options = []
        for width in WIDTHS:
            ready, done = cases[hub, width]
            count = f'{width} {"lane" if width == 1 else "lanes"}'
            options.append(f'<option value="{width}" data-src="{hub_image(hub, width)}" '
                           f'data-pair="{ready / 1e6:.3f}" data-ready="{done / 1e6:.3f}"'
                           f'{" selected" if width == default else ""}>{count}</option>')
        slug = f"diamond-{hub}-{default}"
        cards.append(f'<figure class="fig" data-diamond-hub="{hub}"><a href="designs/{slug}/">'
                     f'<img src="{hub_image(hub, default)}" alt="{label} hub and its {default}-lane Bell factory">'
                     f'<b>Play {label}</b></a><figcaption><label>Hub factory <select aria-label="{label} factory size">'
                     + ''.join(options) + '</select></label><br><output>'
                     + f'Last hub pair at {cases[hub, default][0] / 1e6:.3f} ms · '
                     + f'Data ready at {cases[hub, default][1] / 1e6:.3f} ms</output><br>'
                     + f'<a data-machine href="{slug}.machine.json" download>Download machine JSON</a>'
                     '</figcaption></figure>')
    return ''.join(cards)


HUB_SELECTION = """<script>(() => {
  for (const card of document.querySelectorAll('[data-diamond-hub]')) {
    const select = card.querySelector('select'), link = card.querySelector('a'), image = card.querySelector('img');
    function update() {
      const option = select.selectedOptions[0], hub = card.dataset.diamondHub;
      const slug = 'diamond-' + hub + '-' + option.value;
      link.href = 'designs/' + slug + '/';
      card.querySelector('[data-machine]').href = slug + '.machine.json';
      image.src = option.dataset.src;
      image.alt = link.textContent.trim().replace(/^Play /, '') + ' hub and its ' + option.value + '-lane Bell factory';
      card.querySelector('output').textContent = 'Last hub pair at ' + option.dataset.pair
        + ' ms · Data ready at ' + option.dataset.ready + ' ms';
    }
    select.addEventListener('change', update);
    window.addEventListener('pageshow', update);
    update();
  }
})();</script>"""


def sharing_comparison(folder):
    slug = "diamond-cross-3"
    with ZipFile(ASSETS / f"{slug}.zip") as archive:
        machine = json.loads(archive.read("machine.json"))
        clock = json.loads(archive.read("native-programs.json"))["endpointClock"]
    report = certify({"machine": machine, "clock": clock, "owner": 0}, checker=FACTORY_SHARING)
    filename = f"{slug}-sharing.json"
    (folder / filename).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    copyfile(FACTORY_SHARING, folder / FACTORY_SHARING.name)
    return ('<p>The three-lane junction also shows what the factory contributes to a fixed program. '
            f'Its last operation finishes at {report["installedFinishNs"] / 1e6:.3f} ms with three lanes '
            f'and {report["sharedFinishNs"] / 1e6:.3f} ms when all three ports share a preparation lane. '
            'Both timings use the same native instructions, issue order and ion routes. '
            f'<a href="{filename}" download>Compare the event starts</a> · '
            f'<a href="{FACTORY_SHARING.name}" download>Read the Lean timing theorem</a>.</p>')


def customize():
    return ('<details><summary>Change a floorplan or wire a different factory</summary>'
            '<p>Choose a hub and lane count above and download its machine JSON. Each entry in '
            '<code>endpoints</code> specifies one QCCD’s architecture, gate, storage site and loading ports. '
            '<code>factoryLanes</code> assigns those ports to preparation lanes in the same order. '
            'For example, <code>[0, 1, 1]</code> lets the second and third ports share a lane. '
            'Save your changes as <code>machine.json</code> and download the '
            f'<a href="{SOURCE.name}" download>four-qubit input circuit</a>.</p>'
            f'<pre>python -m qccd.distributed compile-circuit {SOURCE.name} machine.json --seed 2 --out run.json\n'
            'python -m qccd.distributed native-circuit run.json --out playback</pre>'
            '<p>Open <code>playback/design.html</code> to inspect your edited machine on the Studio clock. '
            'To measure the effect of sharing a single preparation lane at module 0, replay the same native '
            'instruction order and routes. To reproduce the gallery’s calibrated device times, use the native '
            'clock from its Reproduce archive. Both commands compare every event start in Lean.</p>'
            '<pre>python -m qccd.distributed check-endpoints run.json playback/native-programs.json --share-factory 0\n'
            'python -m zipfile -e diamond-cross-3.zip junction\n'
            'python -m qccd.distributed check-endpoints junction/source-run.json junction/native-programs.json '
            '--share-factory 0</pre></details>')


@verification_session()
def catalog(folder, put):
    rows = []
    previews = []
    cases = {}
    history = None
    copyfile(SOURCE, folder / SOURCE.name)
    for hub, width in product(HUBS, WIDTHS):
        name = HUBS[hub]
        slug = f"diamond-{hub}-{width}"
        machine, run, targets, prepared, nodes, starts, done = replay_design(folder, slug)
        if machine != machine_for(width, hub) or run["source"] != SOURCE.read_text(encoding="utf-8"):
            raise ValueError("diamond replay differs from its source or hardware")
        write_machine(folder, slug, machine)
        outcomes = check_graph(run)
        image = hub_image(hub, width)
        copyfile(ASSETS / image, folder / image)
        if hub == "comb" and width == 3:
            # Each thumbnail opens the selected module inside the full, synchronized machine.
            modules = [(1, "diamond-module-1.png", "T-junction"), (2, "diamond-module-2.png", "Chain"),
                       (3, "diamond-module-3.png", "Docked ring")]
            for owner, image, label in modules:
                lanes = len(set(machine["factoryLanes"][owner]))
                caption = f'{label} · {lanes} {"lane" if lanes == 1 else "lanes"}'
                copyfile(ASSETS / image, folder / image)
                previews.append(f'<figure class="fig"><a href="designs/{slug}/#module-{owner}">'
                                f'<img src="{image}" alt=""><b>{caption}</b></a></figure>')
        sampled = [(j["gate"], j["prep"]["attempts"], j["m1"], j["m2"]) for j in run["jobs"] if j["prep"]]
        if len(sampled) != len(EDGES) or history is not None and history != sampled:
            raise ValueError("diamond comparison requires matching heralds and readouts")
        history = sampled
        with TemporaryDirectory() as frames:
            clock = render_timed_modules(run, targets, prepared, frames, nodes, starts)
            pulses = [(a, b) for a, b, _, x, y, kind, *_ in clock["network"] if kind == "factory" and "0" in (x, y)]
            peak = max(sum(a <= t < b for a, b in pulses) for t, _ in pulses)
            if len(pulses) != 3 or peak != width:
                raise ValueError("hub preparation intervals disagree with the installed lanes")
            cases[hub, width] = max(b for _, b in pulses), done
            rel = f"distributed/designs/{slug}/index.html"
            page = render_machine_design(run, frames, clock, folder.parent / rel,
                title=f"Diamond graph · {name}, {width}-lane factory",
                description={"coupled-loops": "Three loading ports on the outer loop feed storage and a gate on the inner loop. ",
                             "cross": "Three loading arms meet at one junction. Each pair must cross it to reach storage and the gate. ",
                             "comb": "Three loading ports feed the comb. "}[hub]
                            + "The hub shares pairs with a T-junction, a chain and a docked ring. "
                            "Play the whole machine, then click a factory "
                            "lane or a shuttle to inspect the current operation.",
                related_designs=[(f"{HUBS[other]}, {n}-lane factory", f"../diamond-{other}-{n}/")
                                 for other, n in product(HUBS, WIDTHS) if (other, n) != (hub, width)],
                reproduction=([("Input circuit, editable machine, native programs and Lean receipt", f"../../{slug}.zip")],
                              (f"python -m zipfile -e {slug}.zip replay\n"
                              "python -m qccd.distributed compile-circuit replay/input.qasm replay/machine.json "
                              "--seed 2 --out run.json\npython -m qccd.distributed check-circuit run.json "
                              "--statevector --all-bell-signs\npython -m qccd.distributed check-endpoints run.json "
                               "replay/native-programs.json --statevector --design design.html")))
            put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
        rows.append(f'<tr><th scope="row"><a href="designs/{slug}/">Play {name}, {width}-lane factory</a></th>'
                    f'<td>{peak}</td><td>{max(b for _, b in pulses)/1e6:.3f} ms</td>'
                    f'<td>{done/1e6:.3f} ms</td><td><a href="{slug}.zip" download>Reproduce</a></td></tr>')
    designs = list(product(HUBS, WIDTHS))
    files, result = checked_floorplan_comparison(folder, SELECTION, [f"diamond-{h}-{w}" for h, w in designs],
                                                  [j for j, op in enumerate(run["jobs"]) if op["prep"]])
    winners = [f'<a href="designs/diamond-{h}-{w}/">{HUBS[h]}, {w}-lane factory</a>'
               for (h, w), row in zip(designs, result["rows"], strict=True)
               if row["maxDelayNs"] == result["maxDelayNs"]]
    example = ""
    if result["maxDelayNs"]:
        best = result["selected"]
        witness = next(w for w in result["rows"][best]["witnesses"]
                       if w["leftNs"] - w["rightNs"] == result["maxDelayNs"])
        times = ", ".join(f'{ns/1e6:g}' for _, ns in sorted(witness["durations"]))
        hub, width = designs[best]
        other, lanes = designs[witness["against"]]
        example = (f'<p>With preparation times of {times} ms in circuit order, '
                   f'the {width}-lane {HUBS[hub].lower()} finishes in {witness["leftNs"]/1e6:.3f} ms '
                   f'and the {lanes}-lane {HUBS[other].lower()} finishes in {witness["rightNs"]/1e6:.3f} ms.</p>')
    low, high = SERVICE_NS
    return ('<h2 id="diamond-factories">Choose the hub and factory for a four-QCCD diamond</h2>'
            '<p>On the coupled-loop hub, ions enter at three outer ports and cross to the inner loop for storage '
            'and gates. The comb routes ions along a shared spine. The four-way junction funnels three loading arms '
            'into one storage arm. Each hub connects to a two-lane T-junction, a one-lane chain and a two-lane '
            'docked ring. Change a hub’s factory size to see its physical lanes '
            'and simulated finish time. Open its picture to inspect the complete machine. Play runs all four QCCDs and their factories '
            'on one clock. Click a shuttle or a distillation zone to inspect its next event.</p>'
            '<div class="gallery">' + hub_previews(cases) + ''.join(previews) + '</div>' + HUB_SELECTION + customize() +
            '<div class="tw"><table><thead><tr><th>Joint Design</th><th>Peak pairs in preparation at the hub</th>'
            '<th>Last hub pair ready</th><th>Data ready</th><th>Replay files</th></tr></thead><tbody>'
            + ''.join(rows) + '</tbody></table></div>' + lane_comparison(cases) + sharing_comparison(folder) +
            f'<p>All {len(designs)} designs use the same five remote gates, three hub output ports, and simulated heralds '
            'and readouts (seed 2). Statevector simulation checks all 16 amplitudes of the four-qubit graph state. '
            f'The logical channel was checked across {outcomes:,} signed feedback outcomes.</p>'
            '<details><summary>Which hub and factory size finish soonest as Bell preparation times vary?</summary>'
            f'<p>For the displayed readouts, each of the five Bell pairs can independently take '
            f'{low/1e6:g} to {high/1e6:g} ms. Lean compares all {len(designs)} installed schedules at matching durations. '
            'The smallest worst-case delay relative to the fastest design at the same durations '
            f'is {result["maxDelayNs"]/1e6:.3f} ms, attained by ' + ', '.join(winners) + '.</p>' + example +
            f'<p><a href="{SELECTION}.zip" download>Download the {len(designs)} machines and timing witnesses</a> '
            'and extract the archive to replay the comparison.</p><pre>python -m qccd.distributed select-design '
            + ' '.join(files) + f' --service-ns {low} {high} --statevector --out comparison.json</pre></details>')
