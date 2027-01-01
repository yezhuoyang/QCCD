"""A matched five-QCCD experiment varying hub geometry and Bell preparation capacity."""
import json
from hashlib import sha256
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from ..arch.generators import chain
from ..distributed.admission import DURATION_COMPARISON, checker_hash, run_bytes, verification_session
from ..distributed.chain_swaps import played_clock
from ..distributed.design_selection import clock_plan, replay_bounds, select_design
from ..distributed.continuous import render_machine_design, render_timed_modules
from .distributed_h_tree import ASSETS, replay_design, write_archive


EXAMPLES = Path(__file__).resolve().parents[2] / "examples" / "distributed"
HUBS = {
    "ghz-chain6": ("Six-site chain", 1),
    "ghz-racetrack8": ("Eight-site racetrack", 2),
    "ghz-fishbone": ("Four-port fishbone", 3),
    "h-tree-4": ("H-tree", 4),
}
WIDTHS = (1, 2, 3, 4)
SERVICE_NS = (750_000, 15_000_000)
SELECTION = "ghz-floorplan-selection"


def variants():
    for base, (title, original_width) in HUBS.items():
        for lanes in WIDTHS:
            if base == "h-tree-4":
                slug = f"h-tree-{lanes}"
            else:
                slug = base if lanes == original_width else f"{base}-{lanes}"
            yield slug, base, title, lanes


def related_variants(slug):
    designs = {key: (base, title, lanes) for key, base, title, lanes in variants()}
    base, _, lanes = designs[slug]
    return [(f"{title}, {width} {'lane' if width == 1 else 'lanes'}", f"../{peer}/")
            for peer, (other, title, width) in designs.items()
            if peer != slug and (other == base or width == lanes)]


def floorplan_picker(timings):
    cards = []
    for base, (title, default) in HUBS.items():
        options = []
        for lanes in WIDTHS:
            slug, ready = timings[base, lanes]
            selected = " selected" if lanes == default else ""
            options.append(f'<option value="{slug}" data-ready="{ready / 1e6:.3f} ms"{selected}>'
                           f'{lanes} {"lane" if lanes == 1 else "lanes"}</option>')
        slug, ready = timings[base, default]
        cards.append(f'<figure class="fig" data-hub="{title}"><a href="designs/{slug}/">'
                     f'<img src="{slug}-hub.png" alt="{title} with a {default}-lane Bell factory">'
                     f'<b>Play {title}</b></a><figcaption><label hidden>Factory size '
                     f'<select aria-label="{title} factory size">{"".join(options)}</select></label><br>'
                     f'<output>Data ready at {ready / 1e6:.3f} ms</output> · '
                     f'<a data-machine href="{slug}.machine.json" download>Machine JSON</a> · '
                     f'<a data-replay href="{slug}.zip" download>Reproduce</a></figcaption></figure>')
    return '<div class="gallery" id="ghz-machine-picker">' + ''.join(cards) + '</div>' + """
<script>(() => {
  for (const card of document.querySelectorAll('#ghz-machine-picker figure')) {
    const select = card.querySelector('select'), image = card.querySelector('img');
    function update() {
      const option = select.selectedOptions[0], slug = option.value;
      image.src = slug + '-hub.png';
      image.alt = card.dataset.hub + ' with a ' + option.textContent.split(' ')[0] + '-lane Bell factory';
      card.querySelector('a').href = 'designs/' + slug + '/';
      card.querySelector('[data-machine]').href = slug + '.machine.json';
      card.querySelector('[data-replay]').href = slug + '.zip';
      card.querySelector('output').textContent = 'Data ready at ' + option.dataset.ready;
    }
    select.addEventListener('change', update);
    window.addEventListener('pageshow', update);
    update();
    select.closest('label').hidden = false;
  }
})();</script>"""


def mixed_wheel_choices():
    from .distributed_wheel import machine_for

    widths = [str(len(set(lanes))) for lanes in machine_for("wheel-mixed")["factoryLanes"]]
    counts = ", ".join(widths[:-1]) + " and " + widths[-1]
    return ('<p id="mixed-wheel-choice"><a href="designs/wheel-mixed/">Play five different QCCDs together</a>. '
            f'The H-tree, comb, racetrack, chain and figure-eight have {counts} factory lanes respectively. '
            '<a href="designs/wheel-single/">Play the same wheel with one lane per module</a>. '
            '<a href="#wheel-factories">Compare their simulated Bell production and completion times</a>.</p>')


def gallery_intro(timings):
    return ('<h2 id="ghz-floorplans">Choose a QCCD and Bell factory</h2>'
            '<p>Run the same five-qubit GHZ circuit on a chain, racetrack, fishbone or H-tree hub. '
            'Choose one to four Bell preparation lanes for the hub. Each Design plays all five '
            'QCCDs and their factories on one clock. Pause and click an ion to inspect its route.</p>'
            + floorplan_picker(timings) +
            '<p><a href="designs/ladder-star-4/">Play the four-lane ladder and its four different receivers</a> · '
            '<a href="#ladder-star">Compare the one- and four-lane ladder factories</a>.</p>'
            + mixed_wheel_choices())


def write_machine(folder, slug, machine):
    (folder / f"{slug}.machine.json").write_text(json.dumps(machine, indent=2) + "\n", encoding="utf-8")


def machine_for(slug):
    _, base, _, lanes = next(row for row in variants() if row[0] == slug)
    machine = json.loads((EXAMPLES / "h-tree.machine.json").read_bytes())
    if base == "ghz-chain6":
        arch = json.loads((ASSETS.parent / "chain4.arch.json").read_bytes())
        arch.update(name="chain6", geometry=chain(6).to_json(),
                    description="Six traps on a line with four loading ports.")
        machine["endpoints"][0] = dict(architecture=arch, gate="C0", storage="C1",
                                       ports=["C2", "C3", "C4", "C5"])
    elif base == "ghz-racetrack8":
        machine["endpoints"][0] = dict(architecture="race8", gate="S0", storage="S1",
                                       ports=["S2", "S3", "S5", "S6"])
    elif base == "ghz-fishbone":
        arch = json.loads((EXAMPLES / "ghz-fishbone.arch.json").read_bytes())
        machine["endpoints"][0] = dict(architecture=arch, gate="Gate", storage="Store",
                                       ports=["P0", "P1", "P2", "P3"])
    machine["factoryLanes"][0] = [port % lanes for port in range(machine["slots"][0])]
    return machine


@verification_session()
def refresh():
    source = (EXAMPLES / "h-tree-ghz5.qasm").read_text(encoding="utf-8")
    cache = {}
    for slug, _, _, _ in variants():
        if slug not in ("h-tree-1", "h-tree-4"):  # Produced by distributed_h_tree.refresh.
            write_archive(slug, source, machine_for(slug), cache=cache)
    paths = [ASSETS / f"{slug}.zip" for slug, *_ in variants()]
    selection = select_design(paths, SERVICE_NS, statevector=True)
    (ASSETS / f"{SELECTION}.json").write_bytes(run_bytes(selection))


def checked_floorplan_comparison(folder, name, slugs, jobs):
    """Bind every timing extremum to the installed downloadable native designs."""
    data = (ASSETS / f"{name}.json").read_bytes()
    selection = json.loads(data)
    request, receipt = selection["comparisonInput"], selection["receipt"]
    low, high = SERVICE_NS
    intervals = [dict(job=i, low=low, high=high) for i in jobs]
    if (request["intervals"] != intervals or selection["objective"] != "dataReady"
            or selection["selected"] != receipt["dataReady"]["selected"]
            or receipt["theorem"] != "QCCD.Distributed.DurationComparison.select"
            or receipt["run_sha256"] != sha256(run_bytes(request)).hexdigest()
            or receipt["checker_sha256"] != checker_hash(DURATION_COMPARISON, request)):
        raise ValueError("floorplan selection differs from the declared Bell service range or timing proof")
    replay_bounds(request["plans"], intervals, receipt)
    filenames = []
    for slug, report, plan in zip(slugs, selection["designs"], request["plans"], strict=True):
        path = folder / f"{slug}.zip"
        with ZipFile(path) as archive:
            clock = played_clock(archive)
        if (report["archive"] != path.name or report["sha256"] != sha256(path.read_bytes()).hexdigest()
                or plan != clock_plan(clock)):
            raise ValueError(f"{slug} differs from the hardware comparison")
        filenames.append(path.name)
    with ZipFile(folder / f"{name}.zip", "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("selection.json", data)
        for filename in filenames:
            archive.write(folder / filename, filename)
    return filenames, receipt["dataReady"]


def selection_note(folder):
    designs = list(variants())
    filenames, result = checked_floorplan_comparison(folder, SELECTION, [r[0] for r in designs], range(1, 5))
    winners = []
    for (slug, _, title, lanes), row in zip(designs, result["rows"], strict=True):
        if row["maxDelayNs"] == result["maxDelayNs"]:
            winners.append(f'<a href="designs/{slug}/">{title} ({lanes} {"lane" if lanes == 1 else "lanes"})</a>')
    return ('<details><summary>Which hardware handles variable Bell preparation times best?</summary>'
            '<p>For the displayed readouts and compiled instruction orders, each of the four pairs can take '
            f'any integer number of nanoseconds from 0.75 to 15 ms. Lean compares the {len(designs)} schedules at '
            'matching pair durations. The smallest worst delay relative to the fastest design for those '
            f'durations is {result["maxDelayNs"]/1e6:.3f} ms. The following designs achieve it. ' + ', '.join(winners) +
            f'.</p><p><a href="{SELECTION}.zip" download>Download all {len(designs)} designs and the timing proof</a>. '
            'Extract the archive and replay the comparison.</p><pre>python -m qccd.distributed select-design '
            + ' '.join(filenames) + ' --service-ns 750000 15000000 --statevector --out comparison.json</pre></details>')


def catalog(folder, put):
    timings = {}
    source = (EXAMPLES / "h-tree-ghz5.qasm").read_text(encoding="utf-8")
    reference = None
    for slug, base, title, lanes in variants():
        machine, run, targets, prepared, nodes, starts, done = replay_design(folder, slug)
        outcomes = [(job["gate"], job["prep"]["attempts"], job["m1"], job["m2"])
                    for job in run["jobs"] if job["prep"]]
        if (machine != machine_for(slug) or run["source"] != source or len(outcomes) != 4
                or reference is not None and outcomes != reference):
            raise ValueError(f"{slug} differs from the matched GHZ experiment")
        reference = outcomes
        with TemporaryDirectory() as frames:
            clock = render_timed_modules(run, targets, prepared, frames, nodes, starts)
            pulses = [(r[0], r[1]) for r in clock["network"] if r[5] == "factory" and "0" in r[3:5]]
            peak = max(sum(a <= time < b for a, b in pulses) for time, _ in pulses)
            if peak != lanes or len(pulses) != len(outcomes):
                raise ValueError(f"{slug} does not demonstrate its installed hub lanes")
            timings[base, lanes] = (slug, done)
            if slug not in ("h-tree-1", "h-tree-4"):
                rel = f"distributed/designs/{slug}/index.html"
                page = render_machine_design(
                    run, frames, clock, folder.parent / rel, title=f"{title} with a {lanes}-lane Bell factory",
                    description=(f"Four remote CNOTs entangle five QCCDs. At peak, the hub prepares "
                                 f"{peak} Bell {'pair' if peak == 1 else 'pairs'} at a time. "
                                 "Select a factory ion to follow it from the reservoir to a loading port, "
                                 "or step through a shuttle to the gate."),
                    related_designs=related_variants(slug),
                    reproduction=([("Input circuit, editable machine, native programs and Lean receipt",
                                    f"../../{slug}.zip")],
                                  f"python -m zipfile -e {slug}.zip replay\n"
                                  "python -m qccd.distributed compile-circuit replay/input.qasm replay/machine.json "
                                  "--seed 2 --out run.json\npython -m qccd.distributed check-endpoints run.json "
                                  "replay/native-programs.json --statevector --design design.html"))
                put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
        preview = f"{slug}-hub.png"
        copyfile(ASSETS / preview, folder / preview)
        write_machine(folder, slug, machine)
    rows = []
    for base, (title, _) in HUBS.items():
        cells = []
        for lanes in WIDTHS:
            slug, done = timings[base, lanes]
            cells.append(f'<td><a href="designs/{slug}/" aria-label="Play {title}, {lanes}-lane factory">'
                         f'{done / 1e6:.3f} ms</a></td>')
        rows.append(f'<tr><th scope="row">{title}</th>' + ''.join(cells) + '</tr>')
    return (gallery_intro(timings) +
            '<p>Each preview shows the hub. The four receiving QCCDs, optical links and simulated '
            'heralds and readouts are identical across these runs (seed 2). '
            'Choose a time below to play that combination. Times measure when the data are ready, '
            'including transfers through storage to the gate.</p>'
            '<div class="tw"><table><thead><tr><th scope="col">Hub floorplan</th>'
            + ''.join(f'<th scope="col">{lanes}-lane factory</th>' for lanes in WIDTHS)
            + '</tr></thead><tbody>' + ''.join(rows) + '</tbody></table></div>'
            + selection_note(folder)
            + '<details><summary>Try a different combination</summary><p>Download a Reproduce archive. '
            'In <code>machine.json</code>, each <code>endpoints</code> entry defines one QCCD, its gate, '
            'storage site and loading ports. The corresponding <code>factoryLanes</code> row assigns '
            'a preparation lane to each port. For example, on any of these four-port hubs, '
            '<code>[0, 0, 0, 0]</code> shares one lane and <code>[0, 1, 0, 1]</code> alternates '
            'between two. From the extracted archive, recompile both the circuit and the native '
            'shuttles, then open <code>design.html</code>.</p>'
            '<pre>python -m qccd.distributed compile-circuit input.qasm machine.json --seed 2 --out run.json\n'
            'python -m qccd.distributed native-circuit run.json --out native\n'
            'python -m qccd.distributed check-endpoints run.json native/native-programs.json '
            '--statevector --design design.html</pre></details>')
