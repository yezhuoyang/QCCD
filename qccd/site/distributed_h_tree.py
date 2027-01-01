"""Compare two factory sizes on the same five-module H-tree device."""
import hashlib
import json
import shutil
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from ..distributed.admission import DURATION_COMPARISON, JOINT_ITINERARY, RESIDENT_FEEDBACK, checker_hash, checker_sources, run_bytes
from ..distributed.boundary_replay import simulate_network
from ..distributed.chain_swaps import RECORD, played, played_clock, swap_record, with_swaps
from ..distributed.circuit import JOINT_POLICIES, compile_circuit
from ..distributed.continuous import (
    certify_network, check_route_searches, compile_targets, feedback_schedule, native_route_groups,
    render_machine_design, render_timed_modules, replay_sweep_cache, sweep_readouts,
)
from ..distributed.handoff import DEFAULT_FLIGHT_NS
from ..distributed.endpoints import layouts


SIZES = (4, 1)
ASSETS = Path(__file__).parent / "compiled" / "distributed"


def figure_eight_machines():
    path = Path(__file__).resolve().parents[2] / "examples/distributed/figure-eight.machine.json"
    for lanes in (2, 3):
        machine = json.loads(path.read_bytes())
        if lanes == 3:
            machine["factoryLanes"][0] = [0, 1, 2]
        yield lanes, machine


def include_itinerary_proof(archive, targets):
    for path in checker_sources(JOINT_ITINERARY, lanes=False):
        archive.write(path, f"lean/{path.name}")
    for owner, target in targets.items():
        archive.writestr(f"routing/{owner}.json", run_bytes(target["routingSearch"]["request"]))


def include_resident_proof(archive, placement, requests_dir):
    archive.writestr("placement.json", run_bytes(placement))
    archive.writestr("input-machine.json", run_bytes(placement["inputMachine"]))
    for row in placement["modules"]:
        name = f"module-{row['module']}.json"
        archive.write(Path(requests_dir) / name, f"placement/{name}")
    machine = placement["machine"]
    for path in checker_sources(RESIDENT_FEEDBACK, lanes="factoryLanes" in machine, persistent="reservedWorkPorts" in machine):
        if f"lean/{path.name}" not in archive.namelist():
            archive.write(path, f"lean/{path.name}")


def write_archive(slug, source, machine, *, cache=None, placement=None, requests_dir=None, timing_trials=0):
    run = compile_circuit(source, machine, seed=2)
    with TemporaryDirectory(dir=ASSETS) as tmp:
        targets = compile_targets(run, tmp, cache=cache)
        if machine.get("endpointRouting") in JOINT_POLICIES:
            check_route_searches(run, targets)
        _, prepared, graph, starts, witness = feedback_schedule(run, targets, DEFAULT_FLIGHT_NS, clock_model="device")
        clock = dict(witness["clock"], clockModel="device")
        proof = certify_network(run, targets, clock)
        simulate_network(run, proof)
        swapped = swap_record(*with_swaps(run, targets, prepared, graph["nodes"], starts))
        path = Path(tmp) / f"{slug}.zip"
        with ZipFile(path, "w", compression=ZIP_DEFLATED) as archive:
            archive.writestr("source-run.json", run_bytes(run))
            archive.writestr("native-programs.json", run_bytes(dict(
                targets=targets, endpointClock=clock, networkSemantics=proof)))
            archive.writestr("input.qasm", source)
            archive.writestr("machine.json", run_bytes(machine))
            if swapped is not None:
                archive.writestr(RECORD, run_bytes(swapped))
            if timing_trials:
                from ..distributed.dispatch_order import timing_sweep

                archive.writestr("factory-histories.json",
                                 run_bytes(timing_sweep(swapped["clock"] if swapped else clock, timing_trials, 64)))
            if machine.get("endpointRouting") == "whole-itinerary":
                include_itinerary_proof(archive, targets)
            if placement is not None:
                from ..distributed.local_feedback import write_bank
                from ..distributed.resident_itineraries import check_execution

                check_execution(placement, run, dict(targets=targets, endpointClock=clock))
                include_resident_proof(archive, placement, requests_dir)
                controller = Path(tmp) / "controller.zip"
                write_bank(run, controller, placement["limit"])
                archive.write(controller, "controller.zip")
        path.replace(ASSETS / path.name)


def refresh():
    from ..distributed.design_selection import select_design

    inputs = Path(__file__).resolve().parents[2] / "examples" / "distributed"
    source = (inputs / "h-tree-ghz5.qasm").read_text(encoding="utf-8")
    native_cache = {}
    for lanes, design in figure_eight_machines():
        write_archive(f"figure-eight-{lanes}", (ASSETS / "star-ghz.qasm").read_text(encoding="utf-8"),
                      design, cache=native_cache, timing_trials=128)
    selection = select_design([ASSETS / f"figure-eight-{lanes}.zip" for lanes in (2, 3)], (750_000, 15_000_000))
    (ASSETS / "figure-eight-selection.json").write_bytes(run_bytes(selection))
    for size in SIZES:
        machine = json.loads((inputs / "h-tree.machine.json").read_bytes())
        machine["factoryLanes"][0] = [i % size for i in range(machine["slots"][0])]
        write_archive(f"h-tree-{size}", source, machine, cache=native_cache)
    write_archive("branching-tree", (inputs / "branching-tree.qasm").read_text(encoding="utf-8"),
                  json.loads((inputs / "branching-tree.machine.json").read_bytes()), cache=native_cache)
    source = (inputs / "joint-shuttles.qasm").read_text(encoding="utf-8")
    machine = json.loads((inputs / "joint-shuttles.machine.json").read_bytes())
    for policy in JOINT_POLICIES:
        variant = dict(machine, endpointRouting=policy)
        write_archive(policy, source, variant, cache=native_cache)
        with TemporaryDirectory() as tmp:
            sweep_readouts(compile_circuit(source, variant, seed=2), tmp, limit=4,
                           archive=ASSETS / f"{policy}-readouts.zip")


    from ..distributed.resident_itineraries import optimize_residents
    machine["endpoints"][0]["residentSites"] = ["C0", "C2", "C3", "C4"]
    machine["endpoints"][1]["residentSites"] = ["S0", "S1"]
    with TemporaryDirectory() as tmp:
        placement = optimize_residents(source, machine, requests_dir=tmp)
        write_archive("resident-itineraries", source, placement["machine"], cache=native_cache,
                      placement=placement, requests_dir=tmp)


def comparison(folder, put):
    from .distributed_ghz_floorplans import related_variants
    rows = []
    reference = None
    for size in SIZES:
        slug = f"h-tree-{size}"
        filename = f"{slug}.zip"
        with ZipFile(shutil.copyfile(ASSETS / filename, folder / filename)) as archive:
            run = json.loads(archive.read("source-run.json"))
            machine = json.loads(archive.read("machine.json"))
            source = archive.read("input.qasm").decode()
            native = json.loads(archive.read("native-programs.json"))
        if compile_circuit(source, machine, seed=2) != run:
            raise ValueError("H-tree replay differs from its input circuit or machine")
        targets, clock = native["targets"], native["endpointClock"]
        common = ({k: v for k, v in machine.items() if k != "factoryLanes"}, machine["factoryLanes"][1:],
                  source, targets, [job["prep"]["attempts"] for job in run["jobs"] if job["prep"]])
        if reference is not None and common != reference:
            raise ValueError("H-tree comparison changed the hardware, local programs or sampled attempts")
        reference = common
        _, prepared, nodes, starts, witness = feedback_schedule(run, targets, DEFAULT_FLIGHT_NS, clock_model="device")
        if clock != dict(witness["clock"], clockModel="device"):
            raise ValueError("H-tree animation differs from its native clock")
        proof = certify_network(run, targets, clock, cached=native["networkSemantics"])
        simulate_network(run, proof)
        done = max(t for n, t in zip(nodes["nodes"], starts, strict=True) if n["kind"] == "done")
        title = f"H-tree with a {'four' if size == 4 else 'single'}-lane Bell factory"
        with TemporaryDirectory() as frames:
            timeline = render_timed_modules(run, targets, prepared, frames, nodes["nodes"], starts)
            pairs = [(row[0], row[1]) for row in timeline["network"] if row[5] == "factory"]
            peak = max(sum(a <= t < b for a, b in pairs) for t, _ in pairs)
            if len(pairs) != 4 or peak != size or len(set(machine["factoryLanes"][0])) != size:
                raise ValueError("H-tree preparation intervals differ from the advertised factory comparison")
            rel = f"distributed/designs/{slug}/index.html"
            page = render_machine_design(run, frames, timeline, folder.parent / rel, title=title,
                description=("Follow the hub's half of each Bell pair into one of the four outer ports. "
                             "Each accepted ion travels through the central storage site to the gate. "
                             "Select a factory ion to inspect its attempt, or step through a QCCD to see the shuttles. "
                             f"At peak, the hub prepares {peak} {'pair' if peak == 1 else 'pairs'} at a time. "
                             f"The data are ready at {done/1e6:.3f} ms."),
                related_designs=related_variants(slug),
                reproduction=([("Circuit, machine, native programs and Lean result", f"../../{filename}")],
                              f"python -m zipfile -e {filename} replay\n"
                              "python -m qccd.distributed compile-circuit replay/input.qasm replay/machine.json "
                              "--seed 2 --out run.json\npython -m qccd.distributed check-endpoints run.json "
                              "replay/native-programs.json --statevector --design replay.html"))
            put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
        rows.append(f'<tr><td><a href="designs/{slug}/">{size}-lane factory</a></td><td>{machine["slots"][0]}</td>'
                    f'<td>{peak}</td><td>{done/1e6:.3f} ms</td></tr>')
    return ('<h2 id="h-tree">Five QCCDs on an H-tree hub</h2>'
            '<p>Play the five-qubit GHZ circuit on an H-shaped hub, an eight-site racetrack, a docked ring '
            'and two chains. Both runs use four hub ports, the same ion routes and the same factory attempts. '
            'Only the number of preparation lanes at the hub changes.</p>'
            '<div class="tw"><table><thead><tr><th>Hub design</th><th>Output ports</th>'
            '<th>Peak simultaneous preparations</th><th>Data ready</th></tr></thead><tbody>'
            + ''.join(rows) + '</tbody></table></div>')


def replay_design(folder, slug):
    filename = f"{slug}.zip"
    with ZipFile(shutil.copyfile(ASSETS / filename, folder / filename)) as archive:
        machine = json.loads(archive.read("machine.json"))
        run = json.loads(archive.read("source-run.json"))
        native = json.loads(archive.read("native-programs.json"))
        if compile_circuit(archive.read("input.qasm").decode(), machine, seed=2) != run:
            raise ValueError(f"{slug} inputs disagree with the saved execution")
        targets = native["targets"]
        _, prepared, graph, starts, witness = feedback_schedule(run, targets, DEFAULT_FLIGHT_NS, clock_model="device")
        clock = dict(witness["clock"], clockModel="device")
        if native["endpointClock"] != clock:
            raise ValueError(f"{slug} replay differs from the native schedule")
        proof = certify_network(run, targets, clock, cached=native["networkSemantics"])
        simulate_network(run, proof)
        prepared, nodes, starts, _ = played(archive, run, targets, prepared, graph["nodes"], starts)
    done = max(t for n, t in zip(nodes, starts, strict=True) if n["kind"] == "done")
    return machine, run, targets, prepared, nodes, starts, done


def figure_eight(folder, put):
    from ..distributed.design_selection import clock_plan, replay_bounds

    rows = []
    histories = []
    reference = None
    selection = json.loads((ASSETS / "figure-eight-selection.json").read_bytes())
    request, receipt = selection["comparisonInput"], selection["receipt"]
    intervals = [dict(job=j, low=750_000, high=15_000_000) for j in (1, 2, 3)]
    if (request["intervals"] != intervals or len(request["plans"]) != 2 or len(selection["designs"]) != 2 or
            receipt["theorem"] != "QCCD.Distributed.DurationComparison.select" or
            receipt["run_sha256"] != hashlib.sha256(run_bytes(request)).hexdigest() or
            receipt["checker_sha256"] != checker_hash(DURATION_COMPARISON, request)):
        raise ValueError("figure-eight comparison differs from the timing proof")
    replay_bounds(request["plans"], intervals, receipt)
    evidence = "figure-eight-selection.zip"
    with ZipFile(folder / evidence, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("selection.json", run_bytes(selection))
        archive.writestr("comparison-input.json", run_bytes(request))
        for src in checker_sources(DURATION_COMPARISON, lanes=False):
            archive.write(src, f"lean/{src.name}")
    for i, (lanes, expected_machine) in enumerate(figure_eight_machines()):
        slug = f"figure-eight-{lanes}"
        machine, run, targets, prepared, nodes, starts, done = replay_design(folder, slug)
        history = run["source"], [j["prep"]["attempts"] for j in run["jobs"] if j["prep"]]
        if machine != expected_machine or (reference is not None and history != reference):
            raise ValueError("figure-eight replay differs from the hardware or shared factory history")
        reference = history
        with ZipFile(folder / f"{slug}.zip") as archive:
            trial = json.loads(archive.read("factory-histories.json"))
            clock = played_clock(archive)
        if (selection["designs"][i]["sha256"] != hashlib.sha256((folder / f"{slug}.zip").read_bytes()).hexdigest()
                or request["plans"][i] != clock_plan(clock)):
            raise ValueError("figure-eight timing proof belongs to a different machine or program")
        bound = receipt["dataReady"]["rows"][i]["maxDelayNs"]
        samples = {r["seed"]: r["dataReadyNs"] for r in trial["completed"]}
        if (set(samples) != set(range(128)) or trial["attemptLimit"] != 64 or
                trial["timingProof"]["trials"] != len(samples)):
            raise ValueError("incomplete paired factory timing experiment")
        histories.append(samples)
        with TemporaryDirectory() as frames:
            timeline = render_timed_modules(run, targets, prepared, frames, nodes, starts)
            pairs = [(a, b) for a, b, _, left, right, kind, *_ in timeline["network"]
                     if kind == "factory" and "0" in (left, right)]
            peak = max(sum(a <= t < b for a, b in pairs) for t, _ in pairs)
            if len(pairs) != 3 or peak != lanes:
                raise ValueError("figure-eight replay differs from the advertised hub concurrency")
            other = 3 if lanes == 2 else 2
            rel = f"distributed/designs/{slug}/index.html"
            sharing = ("Ports P0 and P2 share lane 0. Inspect their attempts to see when the lane becomes free."
                       if lanes == 2 else "Each port has its own lane. Press Play to see all three pairs in preparation together.")
            page = render_machine_design(run, frames, timeline, folder.parent / rel,
                title=f"Figure-eight hub with {lanes} Bell preparation lanes",
                description=("Two loops meet at an X-junction. Follow a heralded ion to Store on the north loop, "
                             "then through the junction to Gate on the south loop. " + sharing),
                related_designs=[(f"Play the same circuit with {other} hub lanes", f"../figure-eight-{other}/")],
                reproduction=([("Circuit, machine, native programs and factory timing trials", f"../../{slug}.zip"),
                               ("Worst-case delay comparison and Lean proof", f"../../{evidence}"),
                               (f"Other compiled design ({other} lanes)", f"../../figure-eight-{other}.zip")],
                              f"python -m zipfile -e {slug}.zip replay\n"
                              "python -m qccd.distributed compile-circuit replay/input.qasm replay/machine.json "
                              "--seed 2 --out run.json\npython -m qccd.distributed check-endpoints run.json "
                              "replay/native-programs.json --statevector --design replay.html\n"
                              "python -m qccd.distributed select-design figure-eight-2.zip figure-eight-3.zip "
                              "--service-ns 750000 15000000 --out selection.json --selected-out selected.zip"))
            put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
        rows.append(f'<tr><td><a href="designs/{slug}/">{lanes}-lane hub</a></td><td>{peak}</td>'
                    f'<td>{done / 1e6:.3f} ms</td><td>{trial["medianDataReadyNs"] / 1e6:.3f} ms</td>'
                    f'<td>{bound / 1e6:.3f} ms</td></tr>')
    first, second = histories
    faster = sum(second[k] < first[k] for k in first)
    tied = sum(second[k] == first[k] for k in first)
    return ('<h2 id="figure-eight">A figure-eight hub connected to a chain, a docked ring and a racetrack</h2>'
            '<p>Choose a factory size to play all four QCCDs together. Both designs run the same four-qubit GHZ '
            'circuit with three hub ports, three optical channels and the same simulated herald attempts (seed 2).</p>'
            '<div class="tw"><table><thead><tr><th>Factory design</th><th>Peak pairs in preparation</th>'
            '<th>Data ready in replay</th><th>Median across 128 histories</th>'
            '<th>Largest delay against the other hub, 0.75–15 ms per pair</th></tr></thead><tbody>'
            + ''.join(rows) + '</tbody></table></div>'
            f'<p>Holding readouts and each compiled instruction order fixed, the third lane finished earlier in '
            f'{faster} paired simulations, tied in {tied}, and finished later in {len(first) - faster - tied}.</p>'
            '<p>For the last column, each pair can take any integer number of nanoseconds in the indicated range. '
            'Both hubs see the same three durations. Lean finds the largest extra wait for data on each hub '
            'and a set of durations that attains it. '
            f'<a href="{evidence}">Download the timing witnesses and Lean proof</a>.</p>')


def resident_itineraries(folder, put):
    import hashlib
    from ..distributed.local_feedback import outcome_keys

    slug = "resident-itineraries"
    machine, run, targets, prepared, nodes, starts, done = replay_design(folder, slug)
    with ZipFile(folder / f"{slug}.zip") as archive:
        placement = json.loads(archive.read("placement.json"))
        if placement["machine"] != machine or placement["source"] != run["source"]:
            raise ValueError("resident loadout differs from the compiled machine or source")
        observed = outcome_keys(run)
        rows, total = [], 0
        for row in placement["modules"]:
            owner = row["module"]
            request = archive.read(f"placement/module-{owner}.json")
            receipt = row["receipt"]
            target = targets[str(owner)]
            selected = next(r["variant"] for r in row["outcomes"]
                            if set(r["trueKeys"]) == observed.intersection(row["keys"]))
            count = sum(map(len, native_route_groups(target["execution"], packets=True)))
            if (hashlib.sha256(request).hexdigest() != receipt["run_sha256"] or
                    receipt["theorem"] != "QCCD.Distributed.ResidentFeedback.compile" or
                    target["execution"]["initial"] != receipt["initial"] or
                    count != receipt["branchEvents"][selected]):
                raise ValueError("published loadout or event count differs from the placement proof")
            total += count
            resident_count = machine["homes"].count(owner)
            seats = ", ".join(map(escape, row["initialSites"][:resident_count]))
            rows.append(f'<tr><td>QCCD {owner}</td><td>{seats}</td><td>{receipt["placements"]}</td>'
                        f'<td>{len(row["outcomes"])}</td><td>{receipt["worstEvents"]}</td></tr>')
    title = "Load resident ions before Bell-pair feedback"
    with TemporaryDirectory() as frames:
        timeline = render_timed_modules(run, targets, prepared, frames, nodes, starts)
        rel = f"distributed/designs/{slug}/index.html"
        page = render_machine_design(run, frames, timeline, folder.parent / rel, title=title,
            description=("The two residents on the chain start at C3 and C4. Play the local gate, then follow "
                         "the Bell ion from C6 through storage at C5 into C4. Click an ion to inspect its route. "
                         f"The two modules use {total} shuttle events in total. Data are ready at {done/1e6:.6f} ms. "
                         "The original loading takes the same time on this factory history."),
            related_designs=[("Compare the original C0 and C2 loading", "../whole-itinerary/")],
            reproduction=([("Placement proof, native programs, circuit and both machines", f"../../{slug}.zip")],
                          f"python -m zipfile -e {slug}.zip replay\n"
                          "python -m qccd.distributed check-residents replay/placement.json "
                          "--run replay/source-run.json --targets replay/native-programs.json\n"
                          "python -m qccd.distributed check-endpoints replay/source-run.json "
                          "replay/native-programs.json --statevector --design replay.html\n"
                          "python -m qccd.distributed check-local-feedback replay/controller.zip "
                          "--verify-policy 8 --statevector"))
        put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
    return (f'<h2 id="{slug}"><a href="designs/{slug}/">{title}</a></h2>'
            '<p>For each QCCD, Lean selects a single loading arrangement that minimizes the largest '
            'shuttle count over all planned herald and readout outcomes.</p>'
            '<div class="tw"><table><thead><tr><th>Module</th><th>Resident sites</th>'
            '<th>Legal loadouts</th><th>Local outcome rows</th><th>Worst-case shuttle events</th>'
            '</tr></thead><tbody>' + ''.join(rows) + '</tbody></table></div>')


def joint_shuttles(folder, put, slug="joint-shuttles"):
    _, run, targets, prepared, nodes, starts, done = replay_design(folder, slug)
    outcomes = folder / f"{slug}-readouts.zip"
    shutil.copyfile(ASSETS / outcomes.name, outcomes)
    with ZipFile(outcomes) as archive:
        summary = json.loads(archive.read("summary.json"))
    replay_sweep_cache(run, summary, outcomes, targets["0"]["compiler"])
    parallel, deliveries, total = [], [], 0
    for owner, target in targets.items():
        groups = native_route_groups(target["execution"], packets=True)
        saved = target["routingSearch"]["receipt"]
        if groups != saved["transports"] or saved["events"] != sum(map(len, groups)):
            raise ValueError("joint shuttle receipts differ from the native packet boundaries")
        total += saved["events"]
        work = {trip["ion"] for trip in target["routingSearch"]["request"]["endpoint"]["trips"]}
        for node, t in zip(nodes, starts, strict=True):
            if node.get("module") == int(owner) and node["kind"] == "simd":
                ins = target["execution"]["instructions"][node["instruction"] - 1]
                moved = {move["ion"] for move in ins["transport"]["moves"]}
                if len(moved) > 1:
                    parallel.append(t)
                    if moved & work and moved - work:
                        deliveries.append(t)
    if not parallel:
        raise ValueError("joint shuttle demonstration requires a simultaneous native event")
    whole = slug == "whole-itinerary"
    title = "Minimum shuttle events on each QCCD" if whole else "Parallel shuttles on a chain and a racetrack"
    peer = "joint-shuttles" if whole else "whole-itinerary"
    with ZipFile(ASSETS / f"{peer}.zip") as archive:
        other_run = json.loads(archive.read("source-run.json"))
        other_targets = json.loads(archive.read("native-programs.json"))["targets"]
    if (other_run["machine"] != dict(run["machine"], endpointRouting=peer)
            or other_run["source"] != run["source"] or other_run["jobs"] != run["jobs"]
            or {m: t["execution"]["initial"] for m, t in targets.items()}
            != {m: t["execution"]["initial"] for m, t in other_targets.items()}):
        raise ValueError("route comparison requires identical hardware, starting sites, gates and factory attempts")
    other_total = sum(len(group) for t in other_targets.values()
                      for group in native_route_groups(t["execution"], packets=True))
    peer_label = "One rendezvous at a time" if whole else "Whole endpoint itinerary"
    method = ("The router plans all deliveries and gates on each module together." if whole
              else "The router plans each rendezvous from the preceding placement.")
    delivery = (f" At {min(deliveries)/1e6:.6f} ms a resident and a Bell ion share a shuttle event."
                if deliveries else "")
    finished = max(t + n["ns"] for n, t in zip(nodes, starts, strict=True))
    with TemporaryDirectory() as frames:
        timeline = render_timed_modules(run, targets, prepared, frames, nodes, starts)
        rel = f"distributed/designs/{slug}/index.html"
        page = render_machine_design(run, frames, timeline, folder.parent / rel, title=title,
            description=("Play a three-qubit GHZ circuit on two QCCDs. Two resident ions start at C0 and C2. "
                         f"At {min(parallel)/1e6:.6f} ms they begin moving toward gate C4 on separate rails. "
                         "Follow the Bell pair through storage C5 for the remote gate. "
                         f"{method}{delivery} The run uses {total} shuttle events. Data are ready at "
                         f"{done/1e6:.6f} ms and the last native instruction ends at {finished/1e6:.6f} ms. "
                         f"Lean checked all {len(summary['branches'])} readout branches against the source circuit."),
            related_designs=[(f"{peer_label} ({other_total} shuttle events)", f"../{peer}/")],
            reproduction=([("Circuit, machine and checked native programs", f"../../{slug}.zip"),
                           ("All readout branches and channel proof", f"../../{outcomes.name}")],
                          f"python -m zipfile -e {slug}.zip replay\n"
                          "python -m qccd.distributed check-endpoints replay/source-run.json "
                          "replay/native-programs.json --statevector --design replay.html\n"
                          f"python -m qccd.distributed check-readouts {outcomes.name}"))
        put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
    return (f'<h2 id="{slug}"><a href="designs/{slug}/">{title}</a></h2>'
            f'<p>{len(parallel)} of the {total} shuttle events move multiple ions together. '
            'Select the chain to inspect the two resident ions, then follow their remote gate on the common clock.</p>')


def branching_tree(folder, put):
    """Show preparation and delivery at internal nodes as well as at the leaves."""
    slug = "branching-tree"
    filename = f"{slug}.zip"
    machine, run, targets, prepared, nodes, starts, done = replay_design(folder, slug)
    title = "Seven-QCCD GHZ tree with asymmetric Bell factories"
    with TemporaryDirectory() as frames:
        timeline = render_timed_modules(run, targets, prepared, frames, nodes, starts)
        events = [row for row in timeline["network"] if row[5] == "factory"]
        rows = []
        for module, layout in enumerate(layouts(machine)):
            local = [row for row in events if str(module) in row[3:5]]
            peak = max((sum(a <= t < b for a, b, *_ in local) for t, *_ in local), default=0)
            lane_count = len(set(machine["factoryLanes"][module]))
            if peak > lane_count:
                raise ValueError(f"QCCD {module} overbooks its Bell factory")
            rows.append(f'<tr><td><a href="designs/{slug}/#module-{module}">QCCD {module}</a></td>'
                        f'<td>{escape(layout.arch.name)}</td><td>{len(layout.ports)}</td><td>{lane_count}</td>'
                        f'<td>{len(local)}</td><td>{peak}</td></tr>')
        rel = f"distributed/designs/{slug}/index.html"
        page = render_machine_design(run, frames, timeline, folder.parent / rel, title=title,
            description=("Follow q0 as it entangles two branches. QCCD 1 uses a three-lane factory on a "
                         "two-junction bus. On the other branch, QCCD 2 feeds two chain ports from one lane. "
                         "Press Play to follow both branches, or select an ion to inspect its preparation and delivery. "
                         f"All seven data qubits are ready at {done / 1e6:.3f} ms in this run."),
            reproduction=([("Circuit, machine, native programs and Lean result", f"../../{filename}")],
                          f"python -m zipfile -e {filename} replay\n"
                          "python -m qccd.distributed compile-circuit replay/input.qasm replay/machine.json "
                          "--seed 2 --out run.json\npython -m qccd.distributed check-endpoints run.json "
                          "replay/native-programs.json --statevector --design replay.html"))
        put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
    return (f'<h2 id="branching-tree"><a href="designs/{slug}/">{title}</a></h2>'
            '<p>The racetrack root sends entanglement down two branches. The three-port bus can prepare '
            'a pair with its parent while preparing pairs for its children. The chain relay shares one '
            'preparation lane across two ports. Select a QCCD to inspect it inside the running machine.</p>'
            '<div class="tw"><table><thead><tr><th>Module</th><th>Floorplan</th><th>Ports</th>'
            '<th>Factory lanes</th><th>Pairs prepared</th><th>Peak simultaneous preparations</th>'
            '</tr></thead><tbody>' + ''.join(rows) + '</tbody></table></div>')
