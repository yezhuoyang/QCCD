"""Design catalog and per-design views of the distributed compiler's native players."""
import hashlib
import html
import json
import posixpath
import re
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from ..distributed.chain_swaps import played_clock
from ..distributed.whole_machine import CHECKER, html_facts, load_bundle, render_bundle, summary as bundle_summary


# Each design uses the source run in its published evidence and its own native animations.
STAR_HUBS = {
    "compact-star": "Four-site chain",
    "junction-star": "T-junction",
    "star-ghz": "Eight-site racetrack",
}
POLICY_DESIGNS = (
    ("feedback-junction-ring", "T-junction and docked ring", "101"),
    ("feedback-chain-racetrack", "Four-site chain and eight-site racetrack", "001"),
    ("feedback-parallel", "Two simultaneous Bell pairs on four QCCDs", "010101"),
)
COMPARED_CONTROLLERS = ("feedback-junction-ring", "feedback-chain-racetrack")
SERVICE_NS = (750_000, 15_000_000)


def controller_command():
    names = " ".join(f"{slug}.zip" for slug in COMPARED_CONTROLLERS)
    return (f"python -m qccd.distributed select-design {names} --all-feedback 8 "
            f"--service-ns {SERVICE_NS[0]} {SERVICE_NS[1]} --statevector "
            "--out selection.json --selected-out selected.zip --proof-out timing.zip")


def controller_comparison(folder, assets, cases):
    from ..distributed.admission import POLICY_COMPARISON, checker_hash, run_bytes
    from ..distributed.design_selection import logical_requests, replay_bounds, request_ids, service_intervals
    from ..distributed.policy_selection import branch_plan, policy_input, write_selection_bundle

    result = json.loads((assets / "feedback-selection.json").read_bytes())
    request, receipt = result["comparisonInput"], result["receipt"]
    ids, labels = request_ids([logical_requests(cases[s]["run"]) for s in COMPARED_CONTROLLERS],
                              fixed_feedback=False)
    policies = [policy_input(cases[s]["run"], ids, cases[s]["clocks"]) for s in COMPARED_CONTROLLERS]
    intervals = service_intervals([row["job"] for row in labels], SERVICE_NS, ())
    if (request != dict(intervals=intervals, policies=policies) or json.loads(run_bytes(labels)) != result["requests"]
            or result["objective"] != "dataReady" or result["selected"] != receipt["dataReady"]["selected"]
            or receipt["theorem"] != "QCCD.Distributed.PolicyComparison.select"
            or receipt["checker_sha256"] != checker_hash(POLICY_COMPARISON, request)
            or receipt["run_sha256"] != hashlib.sha256(run_bytes(request)).hexdigest()):
        raise ValueError("controller selection differs from the installed programs")
    replay_bounds(policies, intervals, receipt, branch_plan=branch_plan)
    rows = []
    for i, (slug, report) in enumerate(zip(COMPARED_CONTROLLERS, result["designs"], strict=True)):
        case = cases[slug]
        proof = report["verification"]["feedbackPolicy"]
        if (report["archive"] != f"{slug}.zip" or report["sha256"] != hashlib.sha256(case["archive"].read_bytes()).hexdigest()
                or proof["channels"] != case["proof"]["channels"] or proof["thermal"] != case["proof"]["thermal"]):
            raise ValueError(f"controller selection used a different program bank for {slug}")
        binding = report["clockBinding"]
        if (binding["agreement"]["branches"] != proof["branches"]
                or binding["agreement"]["boundTheorem"] != "QCCD.Distributed.ControllerClock.installed_bound"):
            raise ValueError(f"missing native timing bound for {slug}")
        ready, returned = (receipt[k]["rows"][i]["maxDelayNs"] for k in ("dataReady", "allReturned"))
        rows.append(f'<tr><td><a href="designs/{slug}/">{case["title"]}</a></td><td>{case["floorplans"]}</td>'
                    f'<td>{proof["branches"]}</td><td>{ready / 1e6:.3f} ms</td><td>{returned / 1e6:.3f} ms</td></tr>')
    winner = cases[COMPARED_CONTROLLERS[result["selected"]]]
    write_selection_bundle(folder / "feedback-selection.zip", result, [cases[s]["archive"] for s in COMPARED_CONTROLLERS],
                           (dict(cases=cases[s]["networks"]) for s in COMPARED_CONTROLLERS))
    return ('<h2 id="controller-comparison">One circuit on two different QCCD designs</h2>'
            '<p>Play the same remote CNOT between non-Clifford gates on either machine. '
            'The chain shares one preparation lane between two ports. The T-junction gives each port its own lane. '
            'Both modules and their factories run together in each Design.</p>'
            '<div class="tw"><table><thead><tr><th>Play and debug</th><th>QCCD floorplan and factory size</th>'
            '<th>Feedback branches</th><th>Worst extra time to data ready</th><th>Worst extra time to ion return</th>'
            '</tr></thead><tbody>' + ''.join(rows) + '</tbody></table></div>'
            f'<p>Lean selects the {winner["title"]} for data readiness before feedback arrives. '
            'Both timing bounds compare the machines under the same herald, readouts and Bell preparation time. '
            'The bounds cover all eight feedback outcomes and every integer duration from 0.75 to 15 ms. '
            'Lean checks both timing columns against every branch of each installed controller. '
            'Each player shows one recorded execution.</p>'
            '<p><a href="feedback-selection.zip" download>Download the selected controller, timing witnesses and Lean proof</a>. '
            'To watch several pairs being prepared at once, play the '
            '<a href="designs/figure-eight-3/">three-lane figure-eight</a> or the '
            '<a href="designs/h-tree-4/">four-lane H-tree</a>.</p>')
DESIGNS = (
    ("junction-star", "Four-module GHZ star with a two-lane T-junction hub", "Follow accepted ions from opposite arms through the shared storage site to the gate. The chain, docked ring and grid each have a single-lane factory.", "junction-star.zip", "junction-star", "junction-star"),
    ("compact-star", "Four-module GHZ star with a single-lane chain hub", "Follow three Bell pairs through one preparation lane and two output ports. Compare the same circuit on a three-lane racetrack hub.", "compact-star.zip", "compact-star", "compact-star"),
    ("star-ghz", "Four-module GHZ star with a three-lane hub", "Watch the racetrack prepare three Bell pairs at once for a chain, a docked ring and a grid. Select a lane to follow its delivery.", "star-ghz.zip", "star-ghz", "star-ghz"),
    ("mixed-ghz", "GHZ on a chain, a racetrack and a docked ring", "Watch the two-lane racetrack factory prepare a Bell pair with each single-lane neighbor.", "mixed-ghz.zip", "mixed-ghz", "mixed-ghz"),
    ("ring-racetrack", "Docked ring and eight-site racetrack", "Follow the two halves of a Bell pair to a ring dock and a racetrack. One lane feeds the racetrack’s three output ports.", "ring-racetrack.zip", "ring-racetrack", "ring-racetrack"),
    ("chain-grid", "Remote gate on a chain and a grid", "See how different local floorplans implement the same non-Clifford circuit.", "chain-grid.zip", "chain-grid", "endpoint-layouts"),
    ("parallel-factory", "Two factory lanes on a three-module GHZ circuit", "Inspect two Bell pairs in production at the middle QCCD on separate optical channels.", "parallel-factory.zip", "parallel-factory", "parallel-factory"),
    ("remote-cnot", "Bell factory and remote CNOT", "Follow a distilled pair from the factory port to storage and the gate zone.", "remote-cnot.json", "", "bell-factory"),
    ("bridge", "Three-module CNOT relay", "Route a CNOT between nonadjacent modules while preserving the relay’s data.", "bridge.zip", "bridge", "indirect-cnot"),
    ("parallel-relays", "Parallel gates with load-aware routing", "Follow two independent gates through separate relays.", "parallel-relays-load-aware.zip", "parallel-relays-load-aware", "parallel-relays"),
    ("shortest-relays", "Parallel gates with shortest-path routing", "Inspect the competing relay reservations in the baseline design.", "parallel-relays-shortest.zip", "parallel-relays-shortest", "parallel-relays"),
    ("ghz", "Three-module GHZ", "Follow two Bell-pair requests, gate readouts and classical feedback.", "ghz-online.zip", ".", "native-ghz"),
    ("ghz32", "32-module GHZ", "Follow prefetch and ion movement on each of 32 modules.", "ghz32-clock.zip", "continuous32", "shared-ghz"),
    ("resident", "GHZ with two resident data ions", "Inspect the local gate and the remote gate after automatic placement.", "resident-ghz.zip", "resident-ghz", "resident-ions"),
    ("resident-packed", "GHZ with source-order placement", "Compare the two remote gates required by the initial packing.", "resident-packed.zip", "resident-packed", "resident-ions"),
    ("grover-2", "Grover search on two modules", "Step through the native programs for four-qubit amplitude amplification.", "grover4-2.run.json", "grover4-two", "grover-search"),
    ("grover-1", "Grover search on one module", "Inspect the local reference design for the distributed search.", "grover4-1.run.json", "grover4-1", "grover-search"),
    ("grover-3", "Grover search on three modules", "Follow the same circuit with data distributed across three QCCDs.", "grover4-3.run.json", "grover4-3", "grover-search"),
    ("placement", "Compiler-selected placement", "Inspect how the chosen homes change Bell-pair demand.", "placement-selected.zip", "placement-selected", "qubit-placement"),
    ("fixed-placement", "Fixed placement", "Follow the same parallel-pair circuit with its original data homes.", "placement-fixed.zip", "placement-fixed", "qubit-placement"),
    ("t-link", "Remote CNOT between T and T†", "Track the two measurement replies through a non-Clifford circuit.", "t-link-seed1.zip", "t-link", "remote-feedback"),
    ("shared-channel", "Shared optical channel", "Compare the timing of factories that share a channel.", "contention-shared-clock.zip", "contention-shared", "optical-contention"),
    ("independent-channels", "Independent optical channels", "Watch the same gates with a separate channel for each link.", "contention-independent-clock.zip", "contention-independent", "optical-contention"),
    ("remote-block", "Reusable remote CNOT", "Inspect both endpoints of the native block used in the GHZ construction.", "remote-cx-block.zip", "remote-cx", "composed-ghz"),
)


def read_run(path):
    if path.suffix == ".json":
        return json.loads(path.read_bytes())
    with ZipFile(path) as z:
        member = "run.json" if "run.json" in z.namelist() else "source-run.json"
        return json.loads(z.read(member))


# The two-module remote CNOT predates compiled machines; its page record is written by
# `distributed.build_pages` into this directory of the site's distributed folder.
REMOTE_CNOT = "remote-cnot"


def module_bookmark(file, slug, module):
    """Preserve an existing native URL as a link to its complete design."""
    target = posixpath.relpath(f"designs/{slug}", posixpath.dirname(file) or ".")
    href = html.escape(f"{target}/", quote=True)
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<title>QCCD {module} · Distributed Computation</title>'
            f'<meta http-equiv="refresh" content="0;url={href}"></head>'
            f'<body><main><a href="{href}">Open QCCD {module} in the complete machine</a>'
            f'</main></body></html>')


def module_links(studies):
    """Keep links from experiment results inside the complete machine design."""
    designs = {directory: slug for slug, _, _, _, directory, _ in DESIGNS}

    def link(match):
        path = Path(match[1])
        slug = designs[""] if path.stem in ("A", "B") else designs.get(path.parent.as_posix())
        return f'href="designs/{slug}/"' if slug else match[0]

    return re.sub(r'href="((?:[\w.-]+/)?native-\d+\.html|[AB]\.html)"', link, studies)


def replay_command(path, run):
    cli = "python -m qccd.distributed"
    if path.suffix == ".json":
        command = "check-circuit --statevector" if "machine" in run else "certify"
    else:
        with ZipFile(path) as archive:
            files = set(archive.namelist())
        if "policy.json" in files:
            command = "check-online"
        elif "clock-inputs.json" in files and "summary.json" in files:
            command = "check-readouts"
        elif "route-aware.json" in files:
            command = "check-shared-clock"
        elif {"native-programs.json", "source-run.json"} <= files:
            directory = path.stem + "-replay"
            return (f"python -m zipfile -e {path.name} {directory}\n"
                    f"{cli} check-endpoints {directory}/source-run.json {path.name} --statevector")
        else:
            raise ValueError(f"No replay command for {path.name}")
    return f"{cli} {command} {path.name}"


def design_clock(folder, player_dir):
    if player_dir:
        return json.loads((folder / player_dir / "design-clock.json").read_bytes())
    clock = json.loads((folder / "shared-clock.json").read_bytes())
    handoff = json.loads((folder / "handoff.json").read_bytes())
    lanes = {}
    network = [[0, handoff["factoryReadyNs"], "Bell factory A ↔ B", "A", "B", "factory"]]
    for row in clock["clock"]:
        if row["id"] is not None:
            lane = lanes.setdefault(row["owner"], [[0, 0, 0, "init"]])
            lane.append([row["startNs"], row["endNs"], len(lane), row["kind"]])
        elif row["kind"] == "flight":
            network.append([row["startNs"], row["endNs"], "Feedback " + row["owner"], "A", "B", row["owner"]])
    return {"lanes": lanes, "network": network}


def policy_designs(folder, put):
    from ..distributed.admission import FEEDBACK_POLICY, PRE_SEQUENCE_CHANNEL_HASH, RETIMED_CHANNEL, THERMAL_BINDING, checker_hash
    from ..distributed.local_feedback import (
        branch_clocks, native_witness, observed_branch, physical_branch, policy_witnesses, recorded_queries, render_feedback_design,
    )
    from ..distributed.online import digest

    assets = Path(__file__).parent / "compiled" / "distributed"
    rows = []
    cases = {}
    for slug, title, bits in POLICY_DESIGNS:
        archive = shutil.copyfile(assets / f"{slug}.zip", folder / f"{slug}.zip")
        receipt = shutil.copyfile(assets / f"{slug}.json", folder / f"{slug}.json")
        with ZipFile(archive) as z:
            bank = json.loads(z.read("bank.json"))
        (folder / f"{slug}.qasm").write_text(bank["run"]["source"], encoding="utf-8")
        (folder / f"{slug}.machine.json").write_text(
            json.dumps(bank["run"]["machine"], indent=2) + "\n", encoding="utf-8")
        record = json.loads(receipt.read_bytes())
        branch, remote = observed_branch(bank["run"], bits)
        policy = record["feedbackPolicy"]
        count = 8 ** len(remote)
        table = native_witness(bank)
        targets, _, modules, prepared, physical, _ = physical_branch(bank, branch, table, schedule_heat=True)
        thermal_cases = []
        networks, groups = policy_witnesses(bank, table, physical, schedule_heat=True, thermal_cases=thermal_cases)
        queries, _ = recorded_queries(physical)
        channel_hash = checker_hash(RETIMED_CHANNEL, branch["machine"])
        historical = PRE_SEQUENCE_CHANNEL_HASH.get(channel_hash)
        if historical and all(row["checkerSha256"] == historical for row in policy["channels"]):
            channel_hash = historical
        channels = [dict(heraldSigns=k, branches=len(cases), checkerSha256=channel_hash,
                         runSha256=digest(dict(sourceRun=cases[0]["circuit"], cases=cases)))
                    for k, cases in groups.items()]
        if (policy["branches"] != count or policy["channels"] != channels
                or policy["channelTheorem"] != "QCCD.Distributed.RetimedChannel.complete_channel"
                or policy["checker_sha256"] != checker_hash(FEEDBACK_POLICY, branch["machine"])
                or policy["run_sha256"] != digest(dict(bank=table, networks=networks, queries=queries))):
            raise ValueError(f"refresh the verified feedback policy for {slug}")
        thermal = policy["thermal"]
        checks = [sum(len(s["gates"]) for m in case["modules"] for s in m["steps"]) for case in thermal_cases]
        if (thermal["theorem"] != "QCCD.Distributed.ThermalSafety.gate_entry_safe"
                or thermal["gateIonChecks"] != checks
                or thermal["checker_sha256"] != checker_hash(THERMAL_BINDING, branch["machine"])
                or thermal["run_sha256"] != digest(dict(cases=thermal_cases))):
            raise ValueError(f"refresh the verified gate-entry heat result for {slug}")
        command = (f"python -m qccd.distributed check-local-feedback {slug}.zip --outcomes {bits} "
                   f"--verify-policy {count} --schedule-cooling --statevector --design replay.html")
        links = [(label, f"../../{slug}.{suffix}") for label, suffix in (
            ("Native program bank", "zip"), ("Verification result", "json"),
            ("Input circuit", "qasm"), ("Machine design", "machine.json"))]
        related = []
        if slug in COMPARED_CONTROLLERS:
            peer, name, _ = next(r for r in POLICY_DESIGNS if r[0] in COMPARED_CONTROLLERS and r[0] != slug)
            related = [(f"Play the same circuit on the {name}", f"../{peer}/")]
            links.extend([("Other program bank", f"../../{peer}.zip"),
                          ("Hardware comparison and selected controller", "../../feedback-selection.zip")])
            command += "\npython -m qccd.distributed check-selection-clocks feedback-selection.zip\n" + controller_command()
        rel = f"distributed/designs/{slug}/index.html"
        with TemporaryDirectory() as scratch:
            page = render_feedback_design(
                bank, branch, remote, targets, prepared, physical, record, Path(scratch),
                folder.parent / rel, title=title,
                reproduction=(links, command), related_designs=related)
            put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
        lanes = branch["machine"]["factoryLanes"]
        floorplans = []
        for owner, lane_ids in enumerate(lanes):
            size = len(set(lane_ids))
            name = html.escape(modules[owner]["layout"].arch.name)
            floorplans.append(f'{name} ({size} {"lane" if size == 1 else "lanes"})')
        rows.append(f'<tr><td><a href="designs/{slug}/">{title}</a></td><td>{" · ".join(floorplans)}</td>'
                    f'<td>{count}</td><td>{sum(checks)}</td></tr>')
        if slug in COMPARED_CONTROLLERS:
            cases[slug] = dict(title=title, floorplans=" · ".join(floorplans), archive=archive,
                               proof=policy, run=bank["run"], clocks=branch_clocks(networks), networks=networks)
    comparison = controller_comparison(folder, assets, cases)
    return comparison, ('<h2 id="verified-feedback">Verified Bell-pair timing</h2>'
            '<p>Play a recorded execution and inspect its gates and factory deliveries. '
            'For every finite Bell-preparation time, Lean checks the circuit output and the declared '
            'heat budget at each two-ion gate.</p>'
            '<div class="tw"><table><thead><tr><th>Machine</th><th>QCCD floorplan and factory size</th>'
            '<th>Verified readout branches</th><th>Ion entries checked for heat</th></tr></thead><tbody>'
            + ''.join(rows) + '</tbody></table></div>')


def factory_gadget(path, bundle):
    from .distributed_ghz_floorplans import HUBS

    hubs = ", ".join(f"{title} ({lanes} {'lane' if lanes == 1 else 'lanes'})" for title, lanes in HUBS.values())
    return render_bundle(bundle, path, title="Bell distillation factory",
        lede="Follow ions from the reservoirs to the detectors.",
        facts=["The racetrack prepares two pairs concurrently, one with the chain and one with the docked ring. "
               "Select a factory zone or an ion to inspect it",
               f"The same five-QCCD circuit runs on other hubs in Distributed Computation: {hubs}"],
        index="../", reproduce={"href": "../../distributed/mixed-ghz.zip", "name": "mixed-ghz.zip"},
        check="../../distributed/check/worker.js")


def mixed_machine_links():
    return ('<h2 id="distributed-machines">Choose a distributed machine</h2><p>Press Play in any Design to run all QCCDs and '
            'Bell factories on one clock. Pause and click a factory ion, gate or shuttle to inspect it.</p>'
            '<div class="tw"><table><thead><tr><th>Network</th><th>QCCD floorplans</th>'
            '<th>Play a factory configuration</th></tr></thead><tbody>'
            '<tr><th scope="row">Three in a line</th><td>Chain, racetrack and docked ring</td>'
            '<td>Racetrack with <a href="designs/factory-deadline-shared/">one shared lane</a> or '
            '<a href="designs/factory-deadline/">two independent lanes</a></td></tr>'
            '<tr><th scope="row">Three in a triangle</th><td>T-junction, docked ring and racetrack</td>'
            '<td><a href="designs/overlap-triangle/">Two, one and three lanes</a></td></tr>'
            '<tr><th scope="row">Five on a wheel</th><td>H-tree, comb, racetrack, chain and figure-eight</td>'
            '<td><a href="designs/wheel-mixed/">Four, three, two, one and two lanes</a></td></tr>'
            '<tr><th scope="row">Five in a star</th><td>Seven-column ladder, comb, racetrack, chain and figure-eight</td>'
            '<td>Ladder with <a href="designs/ladder-star-1/">one shared lane</a> or '
            '<a href="designs/ladder-star-4/">four independent lanes</a>. '
            'The other factories have three, two, one and two lanes.</td></tr>'
            '<tr><th scope="row">Six in a star</th><td>Pentagonal hub with five different receivers</td>'
            '<td>Hub with <a href="designs/pentagon-2/">two lanes</a> or '
            '<a href="designs/pentagon-5/">five lanes</a></td></tr></tbody></table></div>'
            '<p><a href="#ghz-floorplans">Compare hub floorplans on the same GHZ circuit</a> · '
            '<a href="designs/parallel-rounds/">Play two independent Bell links on four QCCDs</a></p>')


def catalog(folder, put, show):
    """The guide's studies and designs. `show` runs a study, or leaves it out (`studies.Studies`)."""
    from .distributed_channel_program import catalog as channel_program
    from .distributed_comb_eight import catalog as comb_eight
    from .distributed_block_limit import catalog as block_limit
    from .distributed_native_block_seats import catalog as native_block_seats
    from .distributed_factory_deadline import catalog as factory_deadline
    from .distributed_pentagon import catalog as pentagonal_hubs
    from .distributed_dual_loop import catalog as dual_loop_hubs, ladder_catalog
    from .distributed_h_tree import branching_tree, comparison as h_tree_comparison, figure_eight, joint_shuttles, resident_itineraries
    from .distributed_link import design as link_repair
    entries = []
    hub_examples = {}
    for slug, title, summary, evidence, player_dir, anchor in DESIGNS:
        run = read_run(folder / evidence)
        machine = run.get("machine")
        if machine:
            names = [(str(i), f"{player_dir}/native-{i}.html") for i in range(len(machine["slots"]))]
            active = {str(machine["homes"][q]) for job in run["jobs"] for q in job["gate"]["wires"]}
        else:
            names = [(m, f"{m}.html") for m in run["modules"]]
            active = set(run["modules"])
        players = [(m, "../../"+Path(path).as_posix()) for m,path in names if (folder/path).is_file()]
        if not players or not active.issubset(m for m,_ in players):
            raise ValueError(f"{title} is missing a native module animation")
        clock = design_clock(folder, player_dir)
        if set(clock["lanes"]) != {m for m, _ in players}:
            raise ValueError(f"{title} has different native programs and clock lanes")
        bundle = load_bundle(folder / (player_dir or REMOTE_CNOT))
        scene = bundle_summary(bundle)
        layout = []
        for m in scene["modules"]:
            owner = m["id"]
            data = ", ".join(f"q{q}" for q in m["homes"]) or "—"
            links = [f"{b if a == owner else a} (channel {ch})" for a,b,ch in scene["links"] if owner in (a,b)]
            lane_text = ", ".join(f"{html.escape(port)} → {lane}" for port, lane in
                                  zip(m["ports"], m["factoryLanes"], strict=True)) or "—"
            layout.append(f"<tr><td>{html.escape(owner)}</td><td>{html.escape(m['architecture'])}</td>"
                          f"<td>{data}</td><td>{lane_text}</td><td>{', '.join(links) or '—'}</td></tr>")
        factory_heading = "Output port → preparation lane ID"
        hardware = ("<table><thead><tr><th>Module</th><th>Floorplan</th><th>Resident qubits</th>"
                    f"<th>{factory_heading}</th><th>Optical neighbors</th></tr></thead><tbody>"
                    + ''.join(layout) + "</tbody></table>")
        if slug == "star-ghz":
            if len(scene["pairs"]) != 3:
                raise ValueError("the GHZ star requires one Bell pair on each spoke")
            begin = max(pair["start"] for pair in scene["pairs"])
            end = min(pair["end"] for pair in scene["pairs"])
            if end <= begin:
                raise ValueError("the three hub preparations must overlap on the native clock")
            hardware += (f"<p>From {begin/1e6:.3f} to {end/1e6:.3f} ms all three hub lanes are preparing pairs. "
                         "Pause in that interval and select an ion in each lane to see its optical partner and current attempt. "
                         "The three CNOTs use the same control qubit and execute in circuit order.</p>")
        machine_file = folder / f"{slug}.machine.json"
        if machine and machine_file.is_file() and json.loads(machine_file.read_bytes()) == machine:
            hardware += f'<p><a href="../../{machine_file.name}" download>Download the machine design</a></p>'
        qasm = run.get("routing", {}).get("source", run["source"]).strip()
        intro = f'<p><a href="../../">Distributed Computation</a></p><h1>{title}</h1><p>{summary}</p>'
        if slug in STAR_HUBS:
            links = [f'<a href="../{peer}/">{label}</a>' for peer, label in STAR_HUBS.items() if peer != slug]
            intro += '<p>Play the same circuit on another hub. ' + ' · '.join(links) + '</p>'
            rows = []
            for variant, hub in STAR_HUBS.items():
                with ZipFile(folder / f"{variant}.zip") as archive:
                    other = json.loads(archive.read("source-run.json"))
                    native_clock = played_clock(archive)
                spec = other["machine"]
                if (other["source"] != run["source"] or spec["links"] != machine["links"] or
                        [j["prep"]["attempts"] for j in other["jobs"] if j["prep"]] !=
                        [j["prep"]["attempts"] for j in run["jobs"] if j["prep"]]):
                    raise ValueError("GHZ hardware comparison requires matching circuits, links and herald attempts")
                ready = max(t for n, t in zip(native_clock["nodes"], native_clock["starts"], strict=True)
                            if n["kind"] == "done")
                rows.append(f'<tr><td>{hub}</td><td>{len(set(spec["factoryLanes"][0]))}</td>'
                            f'<td>{spec["slots"][0]}</td><td>{ready / 1e6:.3f} ms</td></tr>')
                if variant == slug:
                    hub_module = scene["modules"][0]
                    lane_count = len(set(hub_module["factoryLanes"]))
                    zones = sum(n["zone"] == "trap" for n in scene["factories"][lane_count]["arch"]["nodes"])
                    pairs = [p for p in scene["pairs"] if hub_module["id"] in p["owners"]]
                    peak = max(sum(p["start"] <= arriving["start"] < p["end"] for p in pairs)
                               for arriving in pairs)
                    hub_examples[slug] = (
                        f'<tr><td><a href="designs/{slug}/">{hub}</a></td><td>{lane_count}</td>'
                        f'<td>{zones}</td><td>{spec["slots"][0]}</td><td>{peak}</td>'
                        f'<td>{ready / 1e6:.3f} ms</td></tr>')
            hardware += ('<h3>The same circuit on three machines</h3><p>All runs use the same three '
                         'optical links, input circuit and seed-2 factory attempts. Data-ready time '
                         'includes the recorded retries, local shuttling, gates and feedback.</p>'
                         '<table><thead><tr><th>Hub</th><th>Preparation lanes</th><th>Output ports</th>'
                         '<th>Data ready</th></tr></thead><tbody>' + ''.join(rows) + '</tbody></table>')
        details = f'''<h2>Hardware design</h2>{hardware}
<p><a href="../../../gadgets/bell-factory/">Bell distillation factory gadget</a></p>
<h2>Reproduce this design</h2>
<p><a href="../../{evidence}" download>Download {evidence}</a> and run this with the distributed compiler
and a built QCCDCert checkout.</p><pre><code>{html.escape(replay_command(folder / evidence, run))}</code></pre>
<p><a href="../../#{anchor}">Read the experiment</a> · <a href="../../../reproduce/">Reproduce gallery</a></p>'''
        if slug in STAR_HUBS:
            (folder / "star-ghz.qasm").write_text(qasm + "\n", encoding="utf-8")
            details += (f'<h2>Try another floorplan</h2><p>Download the '
                        f'<a href="../../star-ghz.qasm" download>GHZ circuit</a> and '
                        f'<a href="../../{slug}.machine.json" download>machine design</a>. '
                        'Each endpoint declares its architecture, gate, storage site and output ports. '
                        'Ports with the same preparation lane ID share a factory lane.</p>'
                        f'<pre><code>python -m qccd.distributed compile-circuit star-ghz.qasm {slug}.machine.json '
                        '--seed 2 --out run.json\npython -m qccd.distributed native-circuit run.json --out native\n'
                        'python -m qccd.distributed check-endpoints run.json native/native-programs.json '
                        '--statevector --design design.html</code></pre>')
        rel = f"distributed/designs/{slug}/index.html"
        page = render_bundle(bundle, folder.parent / rel, title=title, lede=html_facts(summary)[0],
                             facts=html_facts(intro.split("</h1>", 1)[-1] + details), index="../../",
                             reproduce={"href": f"../../{evidence}", "name": evidence}, check=CHECKER)
        put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
        for module, file in names:
            native = Path(file)
            if (folder / native).is_file():
                put("distributed/" + native.as_posix(), module_bookmark(native.as_posix(), slug, module),
                    len(native.parts), "distributed")
        if slug == "mixed-ghz":
            rel = "gadgets/bell-factory/index.html"
            page = factory_gadget(folder.parent / rel, bundle)
            put(rel, page.read_text(encoding="utf-8"), 2, "architecture")
        if slug in hub_examples:
            continue
        designs = dict.fromkeys((m["architecture"], len(set(m["factoryLanes"]))) for m in scene["modules"])
        floorplans = " · ".join(f'{html.escape(arch)} ({lanes} {"lane" if lanes == 1 else "lanes"})'
                                for arch, lanes in designs)
        entries.append(f'<tr><td><a href="designs/{slug}/">{title}</a></td><td>{len(names)}</td><td>{floorplans}</td>'
                       f'<td>{summary}</td></tr>')
    comparison = ''.join(hub_examples[slug] for slug in STAR_HUBS)
    from .distributed_oracle import catalog as oracle_floorplans
    from .distributed_parity import catalog as parity_machines
    from .distributed_sequence import catalog as native_sequence
    from .distributed_request_routes import catalog as request_routes
    controllers, feedback = show(policy_designs, folder, put, without=("", ""))
    from .distributed_cluster import catalog as cluster_machines
    from .distributed_ghz_floorplans import catalog as ghz_floorplans
    from .distributed_port_dispatch import catalog as port_dispatch
    from .distributed_two_hubs import catalog as two_hubs
    from .distributed_triangle import catalog as triangle_network
    from .distributed_pair_placement import catalog as pair_placement
    from .distributed_wheel import catalog as wheel_machines
    from .distributed_diamond import catalog as diamond_machines
    from .distributed_toffoli import catalog as toffoli_networks
    from .distributed_partial import catalog as partial_machines
    from .distributed_product import catalog as parity_phase
    from .distributed_prefetch import catalog as cross_block
    from .distributed_parallel_dispatch import catalog as parallel_blocks
    from .distributed_trace_cover import catalog as trace_covers
    from .distributed_accumulator import catalog as parity_accumulator
    return f"""{mixed_machine_links()}
{show(ghz_floorplans, folder, put)}
{show(ladder_catalog, folder, put)}
{show(comb_eight, folder, put)}
{show(block_limit, folder, put)}
{show(native_block_seats, folder, put)}
{show(factory_deadline, folder, put)}
{show(channel_program, folder, put)}
{show(pentagonal_hubs, folder, put)}
{show(dual_loop_hubs, folder, put)}
{show(parallel_blocks, folder, put)}
{show(trace_covers, folder, put)}
{show(diamond_machines, folder, put)}
{show(toffoli_networks, folder, put)}
{show(partial_machines, folder, put)}
{show(parity_phase, folder, put)}
{show(cross_block, folder, put)}
{show(wheel_machines, folder, put)}
{show(parity_accumulator, folder, put)}
{show(two_hubs, folder, put)}
{show(port_dispatch, folder, put)}
{show(triangle_network, folder, put)}
{show(pair_placement, folder, put)}
{show(cluster_machines, folder, put)}
{show(parity_machines, folder, put)}
{show(oracle_floorplans, folder, put)}
{show(native_sequence, folder, put)}
{show(request_routes, folder, put)}
{controllers}
{show(figure_eight, folder, put)}
{show(branching_tree, folder, put)}
{show(resident_itineraries, folder, put)}
{show(joint_shuttles, folder, put, "whole-itinerary")}
{show(joint_shuttles, folder, put)}
{show(h_tree_comparison, folder, put)}
<h2 id="designs">One GHZ circuit on three machines</h2>
<p>Choose a hub to play all four QCCDs and their Bell factories together. Click a factory ion to inspect its preparation attempt and follow its delivery to a gate.</p>
<div class="tw"><table><thead><tr><th>Hub design</th><th>Preparation lanes</th><th>Factory work zones</th><th>Output ports</th><th>Peak pairs in preparation</th><th>Data ready</th></tr></thead><tbody>{comparison}</tbody></table></div>
<p>Each simulation uses the same input circuit, three optical links and sequence of factory attempts (seed 2). The times include local ion transport, gates and feedback.</p>
{feedback}
{show(link_repair, folder, put)}
<h2>More distributed designs</h2><div class="tw"><table><thead><tr><th>Design and animation</th>
<th>Modules</th><th>Floorplan and factory</th><th>What to watch</th></tr></thead><tbody>""" + ''.join(entries) + "</tbody></table></div>"
