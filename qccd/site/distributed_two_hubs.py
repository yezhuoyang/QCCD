"""Allocate a fixed Bell preparation budget across two different QCCD hubs."""
import json
from hashlib import sha256
from shutil import copyfile
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from ..distributed.admission import FACTORY_BUDGET, run_bytes, verification_session
from ..distributed.chain_swaps import played_clock
from ..distributed.continuous import render_machine_design, render_timed_modules
from ..distributed.design_selection import select_design
from ..distributed.factory_budget import lane_wirings
from .distributed_boards import NAMES
from .distributed_ghz_floorplans import EXAMPLES
from .distributed_h_tree import ASSETS, replay_design, write_archive


SOURCE = EXAMPLES / "two-hub-ghz.qasm"
SPLITS = {"two-hubs-3-1": (3, 1), "two-hubs-2-2": (2, 2), "two-hubs-1-3": (1, 3)}
SELECTION = "two-hub-lane-selection.json"
ALL_WIRINGS = "two-hub-port-wirings"
SIGNED_BUDGET = "chain-racetrack-lane-budget"
SIGNED_GHZ = "two-hub-signed-ghz"


def machine_for(slug):
    def load(name):
        return json.loads((EXAMPLES / f"{name}.machine.json").read_bytes())

    left, right = SPLITS[slug]
    base = load("figure-eight")
    figure, chain, ring, race = base["endpoints"]
    comb = load("comb-oracle")["endpoints"][0]
    offset = load("offset-junction")["endpoints"][1]
    offset["ports"] = offset["ports"][:1]
    return dict(base, homes=list(range(6)), capacity=[1]*6, slots=[3, 3, 1, 1, 1, 1],
                endpoints=[figure, comb, chain, ring, race, offset],
                factoryLanes=[[i % width for i in range(3)] for width in (left, right)] + [[0] for _ in range(4)],
                links=[dict(a=a, b=b, channel=i) for i, (a, b) in
                       enumerate(((0, 1), (0, 2), (1, 3), (0, 4), (1, 5)))])


def wiring_family():
    template = machine_for("two-hubs-2-2")
    del template["factoryLanes"]
    known = {run_bytes(machine_for(slug)["factoryLanes"]): slug for slug in SPLITS}
    return template, {known.get(run_bytes(lanes), f"two-hub-wiring-{i}"): dict(template, factoryLanes=lanes)
                      for i, lanes in enumerate(lane_wirings(template["slots"], 8))}


@verification_session()
def refresh():
    from ..distributed.factory_budget import compile_budget
    from ..distributed.sequence_synthesis import synthesize_sequence

    cache = {}
    _, machines = wiring_family()
    for slug, machine in machines.items():
        write_archive(slug, SOURCE.read_text(encoding="utf-8"), machine, cache=cache)
    compile_budget((EXAMPLES / "reverse-cnot.qasm").read_text(encoding="utf-8"),
                   EXAMPLES / "two-ports-per-hub.machine.json", 3, ASSETS / f"{SIGNED_BUDGET}.zip",
                   bell_bound_ns=5_000_000, limit=8, shuttle_search="repair")
    synthesize_sequence(SOURCE.read_text(encoding="utf-8"), signed_ghz_machine(), ASSETS / f"{SIGNED_GHZ}.zip",
                        64, bell_bound_ns=5_000_000, shuttle_search="repair")


def render_designs(folder, put, machines=None):
    rows = []
    reference = None
    source = SOURCE.read_text(encoding="utf-8")
    if machines is None:
        machines = {slug: machine_for(slug) for slug in SPLITS}
    for slug, expected in machines.items():
        left, right = (len(set(row)) for row in expected["factoryLanes"][:2])
        machine, run, targets, prepared, nodes, starts, done = replay_design(folder, slug)
        if machine != expected or run["source"] != source:
            raise ValueError(f"{slug} replay differs from its circuit or hardware")
        history = [(job["gate"], job["prep"]["attempts"], job["m1"], job["m2"])
                   for job in run["jobs"] if job["prep"]]
        if len(history) != 5 or (reference is not None and history != reference):
            raise ValueError("two-hub comparison requires identical Bell attempts and readouts")
        reference = history
        with TemporaryDirectory() as frames:
            clock = render_timed_modules(run, targets, prepared, frames, nodes, starts)
            peaks = []
            for owner in ("0", "1"):
                pulses = [(a, b) for a, b, _, x, y, kind, *_ in clock["network"]
                          if kind == "factory" and owner in (x, y)]
                peaks.append(max(sum(a <= t < b for a, b in pulses) for t, _ in pulses))
            if any(peak > lanes for peak, lanes in zip(peaks, (left, right), strict=True)):
                raise ValueError("simultaneous preparations exceeded the installed factory capacity")
            rel = f"distributed/designs/{slug}/index.html"
            wiring = ""
            if slug not in SPLITS:
                assignments = []
                for module in (0, 1):
                    ports = machine["endpoints"][module]["ports"]
                    assignments.append(", ".join(f"{p} → lane {lane}" for p, lane in
                                                 zip(ports, machine["factoryLanes"][module], strict=True)))
                wiring = f" Figure-eight outputs use {assignments[0]}. Comb outputs use {assignments[1]}."
            page = render_machine_design(
                run, frames, clock, folder.parent / rel,
                title=f"Figure-eight and comb QCCDs · {left} + {right} hub lanes" + (
                    "" if slug in SPLITS else f" · wiring {slug.rsplit('-', 1)[1]}"),
                description=(f"The figure-eight has {left} preparation {'lane' if left == 1 else 'lanes'} and "
                             f"the comb has {right}. Play to follow five Bell pairs through six QCCDs. "
                             "Click a factory ion, optical link or shuttle to inspect its part in the GHZ circuit." + wiring),
                related_designs=[(f"Figure-eight {a} · comb {b}", f"../{other}/")
                                 for other, (a, b) in SPLITS.items() if other != slug],
                reproduction=([("Input circuit, machine, native programs and Lean receipt", f"../../{slug}.zip")],
                              f"python -m zipfile -e {slug}.zip replay\n"
                              "python -m qccd.distributed compile-circuit replay/input.qasm replay/machine.json "
                              "--seed 2 --out run.json\npython -m qccd.distributed check-endpoints run.json "
                              "replay/native-programs.json --statevector --design design.html"))
            put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
        rows.append(f'<tr><th scope="row"><a href="designs/{slug}/">Play {left} + {right}</a></th>'
                    f'<td>{peaks[0]} / {peaks[1]}</td><td>{done / 1e6:.3f} ms</td>'
                    f'<td><a href="{slug}.zip" download>Reproduce</a></td></tr>')
    return rows


def section(folder, rows):
    archives = [folder / f"{slug}.zip" for slug in SPLITS]
    selection = select_design(archives, (750_000, 15_000_000), statevector=True)
    (folder / SELECTION).write_bytes(run_bytes(selection))
    result = selection["receipt"]["dataReady"]
    left, right = list(SPLITS.values())[result["selected"]]
    cards = []
    for slug, (a, b) in SPLITS.items():
        image = f"{slug}-hubs.png"
        copyfile(ASSETS / image, folder / image)
        cards.append(f'<figure class="fig"><a href="designs/{slug}/"><img src="{image}" '
                     f'alt="Figure-eight with {a} preparation lanes and comb with {b}">'
                     f'<b>Play {a} + {b} lanes</b></a></figure>')
    return ('<h2 id="two-hub-factories">Where should the factory lanes go?</h2>'
            '<p>A figure-eight and a three-tooth comb link a chain, a docked ring, a racetrack, '
            'and an offset double junction. Each of these four outer QCCDs has one Bell preparation lane. '
            'Choose how the two hubs share four more. Each design plays the entire six-qubit GHZ circuit '
            'on one clock. The previews show the two hubs.</p><div class="gallery">' + ''.join(cards) +
            '</div><div class="tw"><table><thead><tr><th>Figure-eight + comb lanes</th>'
            '<th>Peak active lanes at each hub</th><th>Data ready</th><th>Replay files</th>'
            '</tr></thead><tbody>' + ''.join(rows) + '</tbody></table></div>'
            '<p>All three runs use the same five optical links, qubit homes, heralds and readouts (seed 2). '
            'Times include distillation retries, native ion transport, gates and feedback.</p>'
            '<details><summary>Which split handles variable preparation times best?</summary>'
            '<p>Holding gate readouts and instruction orders fixed, Lean compares the native schedules '
            'when each of the five pairs can take any integer number of nanoseconds from 0.75 to 15 ms. '
            f'The {left} + {right} split minimizes the worst delay relative to the fastest candidate '
            f'for the same durations. Its worst delay is {result["maxDelayNs"] / 1e6:.3f} ms. '
            f'<a href="{SELECTION}" download>Download the comparison and Lean receipt</a>.</p>'
            '<p>Download all three replay files to repeat the selection.</p><pre>'
            'python -m qccd.distributed select-design ' + ' '.join(p.name for p in archives) +
            ' --service-ns 750000 15000000 --statevector --out comparison.json</pre></details>')


@verification_session()
def catalog(folder, put):
    intro = section(folder, render_designs(folder, put))
    template, machines = wiring_family()
    render_designs(folder, put, {s: m for s, m in machines.items() if s not in SPLITS})
    selection = select_design([folder / f"{s}.zip" for s in machines], (750_000, 15_000_000),
                              statevector=True, factory_budget=dict(template=template, budget=8))
    return (intro + wiring_table(folder, template, machines, selection)
            + signed_example(folder, put) + signed_ghz(folder, put))


def wiring_table(folder, template, machines, selection):
    result = selection["receipt"]["dataReady"]
    certificate = selection["factoryBudget"]
    if (certificate["template"] != template or certificate["budget"] != 8 or
            certificate["proof"]["candidates"] != len(machines) or selection["selected"] != result["selected"]):
        raise ValueError("factory wiring coverage differs from the native comparison")
    rows = []
    with ZipFile(folder / f"{ALL_WIRINGS}.zip", "w", ZIP_DEFLATED) as bundle:
        bundle.writestr("template.json", run_bytes(template))
        bundle.writestr("selection.json", run_bytes(selection))
        bundle.write(FACTORY_BUDGET, f"lean/{FACTORY_BUDGET.name}")
        for (slug, machine), design, timing in zip(machines.items(), selection["designs"], result["rows"], strict=True):
            path = folder / f"{slug}.zip"
            if design["archive"] != path.name or sha256(path.read_bytes()).hexdigest() != design["sha256"]:
                raise ValueError("native timing report differs from the published wiring")
            with ZipFile(path) as archive:
                clock = played_clock(archive)
            done = max(t for n, t in zip(clock["nodes"], clock["starts"], strict=True) if n["kind"] == "done")
            bundle.write(path, path.name)
            a, b = (" ".join(map(str, lanes)) for lanes in machine["factoryLanes"][:2])
            rows.append(f'<tr><td>{a}</td><td>{b}</td><td>{done/1e6:.3f} ms</td><td>{timing["maxDelayNs"]/1e6:.3f} ms</td>'
                        f'<td><a href="designs/{slug}/">Play design</a></td></tr>')
    slug = list(machines)[result["selected"]]
    figure, comb = (" ".join(map(str, lanes)) for lanes in machines[slug]["factoryLanes"][:2])
    tied = sum(row["maxDelayNs"] == result["maxDelayNs"] for row in result["rows"])
    selected = result["selected"]
    alternating = list(machines).index("two-hubs-2-2")
    def delay(i, j):
        witness = result["rows"][i]["witnesses"][j]
        if witness["against"] != j:
            raise ValueError("timing witness refers to a different factory wiring")
        return max(0, witness["leftNs"] - witness["rightNs"])
    comparison = ""
    if delay(selected, alternating) == 0:
        lead = delay(alternating, selected)
        comparison = (f'For the recorded gate readouts and Bell durations from 0.75 to 15 ms, it finishes '
                      f'at least as early as the alternating 0 1 0 wiring at both hubs. Its largest lead '
                      f'is {lead/1e6:.3f} ms. ')
    return (f'<h2 id="{ALL_WIRINGS}">Which ports should share a preparation lane?</h2>'
            '<p>Eight lanes across six QCCDs allow eleven different ways to wire the outputs. '
            'Even with two lanes at each hub, three ports can share those lanes in three ways per hub. '
            'The compiler generated every arrangement, then ran the same GHZ circuit on each.</p>'
            f'<p>{tied} wirings achieve the smallest worst delay, {result["maxDelayNs"]/1e6:.3f} ms. '
            f'The first in port order uses {figure} at the figure-eight and {comb} at the comb. {comparison}'
            f'<a href="designs/{slug}/">Play the selected wiring</a> · '
            f'<a href="{ALL_WIRINGS}.zip" download>Reproduce all eleven native designs</a></p>'
            '<details><summary>Compare all port assignments</summary>'
            '<p>Read each row in port order. Equal numbers at one hub share a lane. The delay is the largest '
            'difference from the fastest wiring at the same five Bell preparation times, with each time '
            'between 0.75 and 15 ms and the gate readouts held fixed.</p>'
            '<div class="tw"><table><thead><tr><th>Figure-eight (P0, P1, P2)</th>'
            '<th>Comb (Port0, Port1, Port2)</th><th>Data ready, seed 2</th><th>Worst delay</th>'
            '<th>Joint animation</th></tr></thead>'
            '<tbody>' + ''.join(rows) + '</tbody></table></div><p>Extract the download and run</p><pre>'
            'python -m qccd.distributed select-design ' + ' '.join(f'{s}.zip' for s in machines) +
            ' --factory-template template.json --factory-lane-budget 8 --service-ns 750000 15000000 '
            '--statevector --out comparison.json</pre></details>')


def signed_example(folder, put):
    from ..distributed.factory_budget import check_budget
    from ..distributed.native_sequence import check_sequence

    archive = folder / f"{SIGNED_BUDGET}.zip"
    winner = folder / f"{SIGNED_BUDGET}-selected.zip"
    copyfile(ASSETS / archive.name, archive)
    template = EXAMPLES / "two-ports-per-hub.machine.json"
    with ZipFile(archive) as bundle:
        if bundle.read("input.qasm").decode() != (EXAMPLES / "reverse-cnot.qasm").read_text(encoding="utf-8"):
            raise ValueError("the signed controller differs from the displayed reverse CNOT")
    result = check_budget(archive, winner, templates=[template], expected_budget=3,
                          portfolio_proof=folder / f"{SIGNED_BUDGET}-portfolio-proof.zip",
                          source_file=EXAMPLES / "reverse-cnot.qasm")
    rel = f"distributed/designs/{SIGNED_BUDGET}/index.html"
    page = folder.parent / rel
    page.parent.mkdir(exist_ok=True, parents=True)
    sim = check_sequence(winner, design=page, design_title=NAMES[SIGNED_BUDGET], factory_seed=17, simulate_all=8, archive_href=f"../../{winner.name}")
    put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
    return signed_comparison(folder, archive, result, sim)


def signed_comparison(folder, archive, result, sim):
    from io import BytesIO
    from ..distributed.controller_bundle import write_bundle
    from ..distributed.native_codesign import CONTROLLER_WITNESS

    designs = result["designs"]
    if (len(designs) != 2 or any(d["signedBranches"] != 8 or d["worstNs"] != result["worstNs"] for d in designs)
            or sim["exhaustiveSimulation"]["minimumProcessFidelity"] < 1 - 1e-10):
        raise ValueError("the signed budgets or simulated reverse CNOT channels differ")
    proof = result["selectedController"]
    if (proof["selectedInput"] != result["selectedInput"] or proof["worstNs"] != result["worstNs"]
            or proof["signedBranches"] != sim["exhaustiveSimulation"]["branches"]
            or proof["rankingTheorem"] != result["factorySelection"]["theorem"]):
        raise ValueError("the selected-controller proof and the simulated controller differ")
    portfolio_name = f"{SIGNED_BUDGET}-portfolio-proof.zip"
    with ZipFile(folder / portfolio_name) as bundle:
        portfolio = json.loads(bundle.read("receipt.json"))
    if (portfolio != result["controllerPortfolio"] or portfolio["costs"] != result["factorySelection"]["costs"]
            or [c["signedBranches"] for c in portfolio["controllers"]] != [d["signedBranches"] for d in designs]):
        raise ValueError("the full portfolio proof differs from the published factory wirings")
    proof_name = f"{SIGNED_BUDGET}-proof.zip"
    with ZipFile(archive) as outer, ZipFile(BytesIO(outer.read("native.zip"))) as native:
        write_bundle(folder / proof_name, native.read(CONTROLLER_WITNESS), proof)
    return ('<details id="controller-selection"><summary>Check every Bell sign and gate readout on a smaller machine</summary>'
            '<p>A chain and a racetrack each have two loading ports. With three preparation lanes '
            'there are two possible wirings. A single reverse CNOT uses one pair. Both compiled '
            f'controllers have a worst completion time of {result["worstNs"]/1e6:.3f} ms over all eight '
            'signed outcomes for pair preparation up to 5 ms. All eight outcomes of the selected controller '
            'also reproduced the reference CNOT in statevector simulation.</p>'
            f'<p><a href="designs/{SIGNED_BUDGET}/">Play the selected controller</a> · '
            f'<a href="{archive.name}" download>Download both native controllers and the hardware proof</a></p>'
            '<p>Lean checks the selected pulse program against the installed machine and the costs of both wirings. '
            'For every accepted witness, <code>SelectedController.accepted</code> proves that summing over the '
            'gate readouts gives the input circuit’s quantum channel for every herald history, assuming clean work ions. '
            f'<a href="{proof_name}" download>Download the standalone Lean proof</a>. Extract it into '
            '<code>proof</code> and run the following with a built QCCDCert checkout.</p>'
            '<pre>python proof/replay.py /path/to/QCCDCert</pre>'
            '<p>For the three-lane factory budget, Lean also checks that every legal wiring is represented '
            'and binds both wirings to their installed pulse programs for the same input circuit. '
            f'<a href="{portfolio_name}" download>Replay the proof for every wiring</a> '
            'with the same command.</p>'
            f'<pre>python -m qccd.distributed check-native-codesign {archive.name} --factory-lane-budget 3 '
            '--source proof/input.qasm --machines proof/template.json '
            '--selected-out winner.zip\npython -m qccd.distributed check-native-sequence winner.zip '
            '--simulate-all 8 --factory-seed 17 --design design.html</pre></details>')


def signed_ghz_machine():
    template = machine_for("two-hubs-2-2")
    template["factoryLanes"][:2] = [[0, 0, 1], [0, 0, 1]]
    return template


@verification_session()
def signed_ghz(folder, put):
    from ..distributed.native_sequence import check_sequence

    archive = folder / f"{SIGNED_GHZ}.zip"
    copyfile(ASSETS / archive.name, archive)
    with ZipFile(archive) as z:
        if (json.loads(z.read("machine.json")) != signed_ghz_machine()
                or z.read("input.qasm").decode() != SOURCE.read_text(encoding="utf-8")):
            raise ValueError("signed GHZ controller has different circuit or hardware")
    rel = f"distributed/designs/{SIGNED_GHZ}/index.html"
    page = folder.parent / rel
    page.parent.mkdir(parents=True, exist_ok=True)
    result = check_sequence(archive, design=page, design_title=NAMES[SIGNED_GHZ], factory_seed=17,
                            archive_href=f"../../{archive.name}")
    section = signed_ghz_section(result)
    put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
    return section


def signed_ghz_section(result):
    replay = result["replay"]
    if (result["remoteCalls"] != 5 or result["signedBranches"] != 8**5 or result["bellBoundNs"] != 5_000_000
            or replay["processFidelity"] < 1 - 1e-10 or result["machineBinding"]["arms"] != result["checkedPrograms"]):
        raise ValueError("six-module replay differs from the installed signed controller")
    exceeded = replay["requestsAboveBound"]
    measured = (f'{exceeded} of the five simulated requests exceeded the 5 ms service bound.' if exceeded
                else 'All five simulated preparations met the 5 ms service bound.')
    return (f'<h2 id="{SIGNED_GHZ}">Play a six-QCCD GHZ controller with feedback</h2>'
            '<p>The figure-eight and comb each share two lanes across three output ports (0, 0, 1). '
            'One remote CNOT entangles the hubs. Four more connect the outer modules. '
            f'Lean checks the compiled controller for all {result["signedBranches"]:,} combinations of Bell '
            f'signs and gate readouts. With each Bell request served within 5 ms, its certified completion '
            f'bound is {result["worstBlockSumNs"]/1e6:.3f} ms.</p>'
            f'<p>Play the seed-17 run to follow the selected feedback branches through all six modules. '
            f'It finished in {replay["elapsedNs"]/1e6:.3f} ms. {measured} The simulated channel agreed '
            'with the input circuit on reference-entangled inputs.</p>'
            f'<p><a href="designs/{SIGNED_GHZ}/">Play the six-module controller</a> · '
            f'<a href="{SIGNED_GHZ}.zip" download>Download the machine, circuit, programs and Lean receipt</a></p>'
            f'<pre>python -m qccd.distributed check-native-sequence {SIGNED_GHZ}.zip '
            '--factory-seed 17 --design replay.html</pre>')
