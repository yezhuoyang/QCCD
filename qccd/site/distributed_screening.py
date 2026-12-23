"""Compare working and optically disconnected proposals for the same two-qubit program."""
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import json

from ..distributed.admission import run_bytes
from ..distributed.native_codesign import check_codesign, codesign
from ..distributed.native_sequence import check_sequence
from .distributed_boards import NAMES
from .distributed_h_tree import ASSETS


ARCHIVE = "bell-link-submission.zip"
PLACEMENT_ARCHIVE = "bell-seat-submission.zip"
FLOORPLAN_ARCHIVE = "bell-free-floorplans.zip"
ENTRY_ARCHIVE = "bell-native-entry-space.zip"
RAIL_ARCHIVE = "bell-rail-comparison.zip"
RAIL_DESIGNS = ("bell-east-port", "bell-open-hub")
COMB_ARCHIVE = "comb-entry-comparison.zip"
COMB_DESIGNS = ("comb-gate-entry", "comb-repaired-spine")
LOCAL_DESIGN = "bell-on-two-resident-seats"
PORT_DESIGN = "bell-with-available-port"
RESERVED_LINE = "bell-on-reserved-line"
SOURCE = 'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[2];\nh q[0];\ncx q[0],q[1];\n'
DESIGNS = {1: ("bell-link-chain", "Chain and racetrack"), 3: ("bell-link-junction", "Junction and ring")}


def machines():
    examples = Path(__file__).resolve().parents[2] / "examples" / "distributed"
    chain = json.loads((examples / "feedback-chain-racetrack.machine.json").read_bytes())
    junction = json.loads((examples / "feedback-junction-ring.machine.json").read_bytes())
    cut = dict(chain, links=[])
    return [("fixed-cut.json", cut), ("chain-racetrack.json", chain),
            ("free-cut.json", {k: v for k, v in cut.items() if k != "homes"}), ("junction-ring.json", junction)]


def seat_proposals():
    examples = Path(__file__).resolve().parents[2] / "examples" / "distributed"
    one_seat = machines()[0][1]
    two_seats = json.loads((examples / "resident-routing.machine.json").read_bytes())
    return [("m0.json", one_seat), ("two-seats.json", dict(two_seats, capacity=[2, 1], links=[]))]


def free_floorplans():
    return [(f"m{i}.json", m) for i, (_, m) in enumerate(machines()) if i in (0, 1, 3)]


def entry_proposals():
    _, (_, local) = seat_proposals()
    connected = dict(local, capacity=[1, 1], links=[dict(a=0, b=1, channel=0)])
    chain, ring = local["endpoints"]
    shared = dict(connected, endpoints=[dict(chain, residentSites=["C3"]), ring])
    parked = dict(local, reservedWorkPorts=[[0], [0]], endpoints=[dict(chain, residentSites=["C0", "C3"]), ring])
    return [("parked-port.json", parked), ("two-data-traps.json", local),
            ("shared-port.json", shared), ("available-port.json", connected)]


def reserved_line():
    connected = entry_proposals()[-1][1]
    racetrack = machines()[1][1]["endpoints"][1]
    return dict(connected, endpoints=[*connected["endpoints"], racetrack], capacity=[1]*3, slots=[1]*3,
                reservedWorkPorts=[[], [0], [0]], links=[dict(a=0, b=1, channel=0), dict(a=1, b=2, channel=1)],
                routing="bridge", relayPlacementObjective="bell-pairs")


def rail_proposals():
    path = Path(__file__).resolve().parents[2] / "examples/distributed/h-tree.machine.json"
    proposals = []
    for name, removed in (("closed", "Store_Gate"), ("east", "NW_Left"), ("open", None)):
        reference = json.loads(path.read_bytes())
        hub, chain = reference["endpoints"][0], reference["endpoints"][3]
        hub["ports"] = ["NW", "NE"]
        graph = hub["architecture"]["geometry"]
        graph["segments"] = [s for s in graph["segments"] if s["id"] != removed]
        machine = dict(reference, endpoints=[hub, chain], slots=[2, 1], homes=[0, 1], capacity=[1, 1],
                       factoryLanes=[[4, 8], [2]], links=[dict(a=0, b=1, channel=0)])
        proposals.append((name + ".json", machine))
    return proposals


def comb_proposals():
    path = Path(__file__).resolve().parents[2] / "examples/distributed/comb-oracle.machine.json"
    proposals = []
    for name in ("occupied-output", "gate-entry", "repaired-spine"):
        machine = json.loads(path.read_bytes())
        comb, race = machine["endpoints"][:2]
        graph = comb["architecture"]["geometry"]
        if name != "repaired-spine":
            graph["segments"] = [s for s in graph["segments"] if s["id"] != "J0_S1"]
        comb["residentSites"] = ["Port0", "Gate"] if name == "gate-entry" else ["Port0"]
        proposals.append((name + ".json", dict(machine, capacity=[1, 1], homes=[0, 1], slots=[3, 1],
                          endpoints=[comb, race], factoryLanes=[[0, 1, 2], [0]], links=[dict(a=0, b=1, channel=0)])))
    return proposals


def refresh():
    from ..distributed.sequence_synthesis import synthesize_sequence

    with TemporaryDirectory() as folder:
        for archive, proposals, search in ((ARCHIVE, machines(), False), (PLACEMENT_ARCHIVE, seat_proposals(), True),
                                           (FLOORPLAN_ARCHIVE, free_floorplans(), True),
                                           (ENTRY_ARCHIVE, entry_proposals(), True),
                                           (RAIL_ARCHIVE, rail_proposals(), False),
                                           (COMB_ARCHIVE, comb_proposals(), False)):
            paths = []
            for name, machine in proposals:
                path = Path(folder) / name
                path.write_bytes(run_bytes(machine))
                paths.append(path)
            codesign(SOURCE, paths, ASSETS / archive, machines=True, minimize_relay_pairs=search,
                     limit=8, bell_bound_ns=5_000_000)
    synthesize_sequence(SOURCE, reserved_line(), ASSETS / f"{RESERVED_LINE}.zip", 8,
                        minimize_relay_pairs=True, bell_bound_ns=5_000_000)


def seat_comparison(folder, put):
    bundle = Path(copyfile(ASSETS / PLACEMENT_ARCHIVE, folder / PLACEMENT_ARCHIVE))
    controller = folder / f"{LOCAL_DESIGN}.zip"
    result = check_codesign(bundle, selected_out=controller)
    coverage = result["coverage"]
    with ZipFile(bundle) as archive:
        designs = [json.loads(archive.read(f"machines/{i}.json")) for i in range(len(result["inputs"]))]
        if archive.read("input.qasm").decode() != SOURCE or designs != [m for _, m in seat_proposals()]:
            raise ValueError("placement comparison differs from the submitted circuit or floorplans")
    if (result["selectedInput"], coverage["paretoInputs"], coverage["bellPairs"],
            coverage["installedDataHomes"]) != (1, [1], [None, 0], [None, [0, 0]]):
        raise ValueError("expected two co-located data ions on the selected disconnected machine")
    rel = f"distributed/designs/{LOCAL_DESIGN}/index.html"
    page = folder.parent / rel
    checked = check_sequence(controller, design=page, design_title=NAMES[LOCAL_DESIGN], simulate_all=1, factory_seed=17,
                             archive_href=f"../../{controller.name}",
                             related_designs=[(name, f"../{slug}/") for slug, name in DESIGNS.values()])
    if (checked["remoteCalls"] != 0 or checked["replay"]["elapsedNs"] != result["worstNs"]
            or checked["exhaustiveSimulation"]["minimumProcessFidelity"] < 1 - 1e-10):
        raise ValueError("local Bell preparation differs from the verified native schedule")
    put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
    floorplans = Path(copyfile(ASSETS / FLOORPLAN_ARCHIVE, folder / FLOORPLAN_ARCHIVE))
    ranked = check_codesign(floorplans)
    with ZipFile(floorplans) as archive:
        originals = [json.loads(archive.read(f"machines/{i}.json")) for i in range(len(ranked["inputs"]))]
        if archive.read("input.qasm").decode() != SOURCE or originals != [m for _, m in free_floorplans()]:
            raise ValueError("connected placement comparison differs from the submitted floorplans")
    comparison = ranked["coverage"]
    if (comparison["paretoInputs"], comparison["bellPairs"]) != ([1], [None, 1, 1]):
        raise ValueError("expected one pair on each connected machine")
    _, chain, junction = comparison["costs"]
    return ('<h3 id="bell-seat-placement">Can the circuit run with no optical link?</h3>'
            '<p>Both proposals initially put one data ion on each side of a missing link. '
            'With one seat per module the CNOT is impossible. The second proposal has two data seats '
            'on its chain. The compiler places both ions there and runs H and CNOT locally. '
            'The docked ring and both factories stay visible and idle in the animation.</p>'
            f'<p>The native simulation finishes in {result["worstNs"]/1e6:.3f} ms with zero factory requests. '
            f'<a href="designs/{LOCAL_DESIGN}/">Play the two-resident design</a> · '
            f'<a href="{PLACEMENT_ARCHIVE}" download>Reproduce both hardware decisions</a>.</p>'
            '<p>With one seat per module and a working optical link, both connected floorplans use one pair. '
            f'At the 5 ms Bell service bound, the chain and racetrack finish within {chain/1e6:.3f} ms and '
            f'the junction and ring within {junction/1e6:.3f} ms. '
            f'<a href="{FLOORPLAN_ARCHIVE}" download>Download the pair and completion-time comparison</a>.</p>')


def entry_comparison(folder, put):
    bundle = Path(copyfile(ASSETS / ENTRY_ARCHIVE, folder / ENTRY_ARCHIVE))
    result = check_codesign(bundle)
    coverage = result["coverage"]
    cuts = [result["inputs"][i]["certificate"] for i in (0, 2)]
    if (result["selectedInput"], coverage["bellPairs"], coverage["installedDataHomes"],
            cuts[0]["residentCapacity"], cuts[1]["portUpperBounds"]) != (
            1, [None, 0, None, 1], [None, [0, 0], None, [0, 1]], [1, 1], [0, 1]):
        raise ValueError("native entry-space results differ from the four submitted floorplans")
    program = folder / f"{PORT_DESIGN}.zip"
    with ZipFile(bundle) as archive:
        proposals = entry_proposals()
        originals = [json.loads(archive.read(f"machines/{i}.json")) for i in range(len(result["inputs"]))]
        if originals != [m for _, m in proposals] or archive.read("input.qasm").decode() != SOURCE:
            raise ValueError("entry capacities or source differ from the submitted experiment")
        program.write_bytes(archive.read(f'designs/{result["inputs"][3]["design"]}.zip'))
    rel = f"distributed/designs/{PORT_DESIGN}/index.html"
    page = folder.parent / rel
    remote = check_sequence(program, design=page, design_title=NAMES[PORT_DESIGN], simulate_all=8, factory_seed=17,
                            archive_href=f"../../{program.name}",
                            related_designs=[("two data traps on the chain", f"../{LOCAL_DESIGN}/")])
    _, local_ns, _, remote_ns = coverage["costs"]
    if (remote["worstBlockSumNs"] != remote_ns or remote["exhaustiveSimulation"]["branches"] != 8
            or remote["exhaustiveSimulation"]["minimumProcessFidelity"] < 1 - 1e-10):
        raise ValueError("native Bell simulation differs from the compared controller")
    put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
    return ('<h3 id="bell-entry-space">Can the data ion and the factory ion both fit?</h3>'
            '<p>Each proposal runs the same H and CNOT on a four-site chain and a docked ring. '
            'C3 is the chain’s factory output. The compiler can move the data homes on every proposal.</p>'
            '<div class="tw"><table><thead><tr><th>Chain entry configuration</th><th>Optical link</th>'
            '<th>Native result</th></tr></thead><tbody>'
            '<tr><td>Two nominal seats, C0 and C3. A parked work ion occupies C3.</td><td>Disconnected</td>'
            '<td>One data trap remains on each module. The CNOT cannot run.</td></tr>'
            '<tr><td>Two data traps, C0 and C1.</td><td>Disconnected</td>'
            f'<td><a href="designs/{LOCAL_DESIGN}/">Play the local CNOT</a> · 0 pairs · {local_ns/1e6:.3f} ms</td></tr>'
            '<tr><td>One data seat. Its only permitted trap is C3.</td><td>Connected</td>'
            '<td>The data ion occupies the only entry for the Bell ion.</td></tr>'
            '<tr><td>One data seat. C0 and C1 are available, leaving C3 free.</td><td>Connected</td>'
            f'<td><a href="designs/{PORT_DESIGN}/">Play the remote CNOT</a> · 1 pair · '
            f'at most {remote_ns/1e6:.3f} ms with a 5 ms Bell service bound</td></tr></tbody></table></div>'
            f'<p><a href="{ENTRY_ARCHIVE}" download>Download the four proposals, native controllers and checks</a>.</p>'
            f'<details><summary>Reproduce the entry-space comparison</summary><pre>python -m zipfile -e {ENTRY_ARCHIVE} entry\n'
            f'python -m qccd.distributed check-native-codesign {ENTRY_ARCHIVE} --machines '
            'entry/machines/0.json entry/machines/1.json entry/machines/2.json entry/machines/3.json '
            '--selected-out local.zip\npython -m qccd.distributed check-native-sequence entry/designs/1.zip '
            '--factory-seed 17 --simulate-all 8 --design remote.html</pre></details>')


def reserved_line_demo(folder, put):
    program = Path(copyfile(ASSETS / f"{RESERVED_LINE}.zip", folder / f"{RESERVED_LINE}.zip"))
    rel = f"distributed/designs/{RESERVED_LINE}/index.html"
    page = folder.parent / rel
    with ZipFile(program) as archive:
        machine = json.loads(archive.read("input-machine.json"))
        schedule = json.loads(archive.read("relay-run.json"))
        if machine != reserved_line() or archive.read("input.qasm").decode() != SOURCE:
            raise ValueError("reserved relay line differs from the submitted machine or circuit")
    result = check_sequence(program, design=page, design_title=NAMES[RESERVED_LINE], simulate_all=8, factory_seed=17,
                            archive_href=f"../../{program.name}", related_designs=[("chain and ring", f"../{PORT_DESIGN}/")])
    proof = result["relayConsumption"]
    if (schedule["routing"].get("policy") != "reserved-ports" or schedule["machine"]["homes"] != [1, 2]
            or proof["reservedRelayPorts"]["scheduledPairs"] != 1 or result["remoteCalls"] != 1
            or result["exhaustiveSimulation"]["minimumProcessFidelity"] < 1 - 1e-10):
        raise ValueError("reserved-port line did not issue one verified Bell pair on the second link")
    put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
    return ('<h4>Move the data to a link with work ions</h4>'
            '<p>A chain, docked ring and racetrack form a line. The submitted homes put the two data ions '
            'on the chain and ring. Only the ring and racetrack reserve work ions. The compiler moves '
            'the data homes to those two modules and issues one verified Bell request. '
            f'<a href="designs/{RESERVED_LINE}/">Play all three modules</a> · '
            f'<a href="{program.name}" download>Download the machine and signed controller</a>.</p>')


def _rail_programs(folder, put, bundle, report, proposals, slugs, ports, peer_title, *, data_sites=None):
    times = []
    with ZipFile(bundle) as archive:
        originals = [json.loads(archive.read(f"machines/{i}.json")) for i in range(len(proposals))]
        if archive.read("input.qasm").decode() != SOURCE or originals != [m for _, m in proposals]:
            raise ValueError("rail comparison differs from the submitted floorplans or circuit")
        for i, (slug, port) in enumerate(zip(slugs, ports, strict=True), 1):
            program = folder / f"{slug}.zip"
            program.write_bytes(archive.read(f'designs/{report["inputs"][i]["design"]}.zip'))
            rel = f"distributed/designs/{slug}/index.html"
            page = folder.parent / rel
            peer = slugs[2-i]
            result = check_sequence(program, design=page, design_title=NAMES[slug], factory_seed=17, simulate_all=8,
                                    archive_href=f"../../{program.name}",
                                    related_designs=[(peer_title, f"../{peer}/")])
            fidelity = result["exhaustiveSimulation"]
            if (result["remoteCalls"] != 1 or fidelity["branches"] != 8 or
                    fidelity["minimumProcessFidelity"] < 1 - 1e-10):
                raise ValueError("native rail simulation differs from the Bell circuit")
            with ZipFile(program) as native:
                sequence = json.loads(native.read("sequence.json"))
            for group in sequence["banks"]:
                for arm in group:
                    if data_sites is not None:
                        hub = arm["endpoints"][0]
                        sites = hub["hardware"]["device"]["base"]["geometry"]["sites"]
                        if sites[hub["execution"]["initial"][0]]["name"] != data_sites[i-1]:
                            raise ValueError("compiled data entry differs from the comparison")
                    for job in arm["circuit"]["jobs"]:
                        prep = job["prep"]
                        if prep and originals[i]["endpoints"][0]["ports"][prep["slots"][0]] != port:
                            raise ValueError("signed controller used a different physical loading port")
            put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
            times.append(result["replay"]["elapsedNs"]/1e6)
    return times


def rail_comparison(folder, put):
    bundle = Path(copyfile(ASSETS / RAIL_ARCHIVE, folder / RAIL_ARCHIVE))
    report = check_codesign(bundle)
    cut = report["inputs"][0]["certificate"]
    if (report["coverage"]["bellPairs"] != [None, 1, 1] or
            cut["railCuts"] != [dict(module=0, slots=[0, 1], blockedJourneys=[["Store", "Gate"]] * 2)]):
        raise ValueError("expected two severed delivery paths and one pair on each viable design")
    rows = ['<tr><td>Storage-to-gate rail removed</td><td>Neither port reaches the gate</td>'
            '<td>Infeasible for the submitted circuit and homes</td></tr>']
    times = _rail_programs(folder, put, bundle, report, rail_proposals(), RAIL_DESIGNS, ("NE", "NW"),
                           "Compare the other H-tree")
    for variant, slug, port, ms in zip(("Northwest branch removed", "All rails installed"), RAIL_DESIGNS,
                                       ("NE", "NW"), times, strict=True):
        rows.append(f'<tr><td>{variant}</td><td>Port {port}</td><td>'
                    f'<a href="designs/{slug}/">Play both QCCDs and factories</a> · {ms:.3f} ms</td></tr>')
    return ('<h3 id="bell-shuttle-rails">Can the Bell ion reach the computation zone?</h3>'
            '<p>A two-lane H-tree factory supplies a four-site chain with a single preparation lane. '
            'All three designs have the same input circuit, optical link and factory ports. '
            'Only the hub rails change. Click a factory ion in either working design to inspect its journey.</p>'
            '<div class="tw"><table><thead><tr><th>H-tree design</th><th>Delivery</th>'
            '<th>Native replay, factory seed 17</th></tr></thead><tbody>' + ''.join(rows) +
            '</tbody></table></div><p>Lean checks the disconnected rail boundary against the QCCDCert '
            'transport paths. Both working controllers reproduce the source on all eight signed branches. '
            f'<a href="{RAIL_ARCHIVE}" download>Download the three machines and controllers</a>.</p>'
            f'<details><summary>Reproduce the rail comparison</summary><pre>python -m zipfile -e {RAIL_ARCHIVE} rails\n'
            f'python -m qccd.distributed check-native-codesign {RAIL_ARCHIVE} --machines rails/machines/0.json '
            'rails/machines/1.json rails/machines/2.json\npython -m qccd.distributed check-native-sequence '
            'rails/designs/0.zip --factory-seed 17 --simulate-all 8 --design east.html</pre></details>')


def comb_entry_comparison(folder, put):
    bundle = Path(copyfile(ASSETS / COMB_ARCHIVE, folder / COMB_ARCHIVE))
    report = check_codesign(bundle)
    cut = report["inputs"][0]["certificate"]
    if (report["coverage"]["bellPairs"] != [None, 1, 1] or cut["portUpperBounds"] != [0, 1] or
            cut["railCuts"] != [dict(module=0, slots=[1, 2], blockedJourneys=[["Port1", "Store"], ["Port2", "Store"]])]):
        raise ValueError("expected one occupied reachable port on the three-lane comb")
    gate, spine = _rail_programs(folder, put, bundle, report, comb_proposals(), COMB_DESIGNS,
                                 ("Port0", "Port1"), "Compare the other comb", data_sites=("Gate", "Port0"))
    return comb_entry_section(report, gate, spine)


def comb_entry_section(report, gate, spine):
    _, gate_bound, spine_bound = report["coverage"]["costs"]
    winner = {1: "allowing the gate as a data trap", 2: "repairing the spine"}[report["selectedInput"]]
    return ('<h3 id="comb-factory-entry">When the only reachable output is the data trap</h3>'
            '<p>A three-lane comb and a single-lane racetrack share an optical link. A gap in the comb’s '
            'spine cuts Port1 and Port2 off from storage. Port0 can reach the gate, but it is the data ion’s '
            'only permitted starting trap. Lean checks both constraints together. The remote CNOT has no '
            'work-ion entry on this design.</p><div class="tw"><table><thead><tr><th>Change to the comb</th>'
            '<th>Data starts at</th><th>Bell ion enters at</th><th>Seed 17 replay</th>'
            '<th>Worst completion</th></tr></thead><tbody>'
            f'<tr><td>Allow a second data trap</td><td>Gate</td><td>Port0</td><td><a href="designs/{COMB_DESIGNS[0]}/">'
            f'Play the gate-entry design</a> · {gate:.3f} ms</td><td>{gate_bound/1e6:.3f} ms</td></tr>'
            f'<tr><td>Restore the spine rail</td><td>Port0</td><td>Port1</td><td><a href="designs/{COMB_DESIGNS[1]}/">'
            f'Play the repaired spine</a> · {spine:.3f} ms</td><td>{spine_bound/1e6:.3f} ms</td></tr></tbody></table></div>'
            f'<p>With up to {report["bellBoundNs"]/1e6:g} ms to supply the pair, the compiler selects {winner} '
            'for the shortest worst-case completion time. Both repairs use one Bell pair. Both controllers '
            'match the source on all eight signed simulation branches. '
            f'<a href="{COMB_ARCHIVE}" download>Download all three machines, both controllers and their proofs</a>.</p>'
            f'<details><summary>Reproduce the comb comparison</summary><pre>python -m zipfile -e {COMB_ARCHIVE} comb\n'
            f'python -m qccd.distributed check-native-codesign {COMB_ARCHIVE} --machines comb/machines/0.json '
            'comb/machines/1.json comb/machines/2.json --selected-out fastest.zip\npython -m qccd.distributed '
            'check-native-sequence fastest.zip --factory-seed 17 --simulate-all 8 --design comb.html</pre></details>')


def catalog(folder, put):
    bundle = Path(copyfile(ASSETS / ARCHIVE, folder / ARCHIVE))
    result = check_codesign(bundle)
    if result["bellBoundNs"] != 5_000_000 or result["selectedInput"] not in DESIGNS:
        raise ValueError("unexpected Bell service bound or selected hardware")
    rows = []
    with ZipFile(bundle) as archive:
        if archive.read("input.qasm").decode() != SOURCE:
            raise ValueError("hardware comparison has a different input circuit")
        for i, ((name, machine), row) in enumerate(zip(machines(), result["inputs"], strict=True)):
            if name != row["name"] or json.loads(archive.read(f"machines/{i}.json")) != machine:
                raise ValueError("hardware proposal differs from the Bell-link experiment")
            if i in DESIGNS:
                slug, title = DESIGNS[i]
                program = folder / f"{slug}.zip"
                program.write_bytes(archive.read(f'designs/{row["design"]}.zip'))
                rel = f"distributed/designs/{slug}/index.html"
                page = folder.parent / rel
                related = [(label, f"../{peer}/") for peer, label in DESIGNS.values() if peer != slug]
                checked = check_sequence(program, design=page, design_title=NAMES[slug], factory_seed=17, simulate_all=8,
                                         archive_href=f"../../{program.name}", related_designs=related)
                cost = result["coverage"]["costs"][i]
                if cost != checked["worstBlockSumNs"] or checked["exhaustiveSimulation"]["branches"] != 8:
                    raise ValueError("displayed program differs from the signed hardware comparison")
                put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
                status = "Selected" if i == result["selectedInput"] else "Compiled"
                cells = (f'<a href="designs/{slug}/">{title}</a>', status, f'{cost/1e6:.3f} ms')
            else:
                fixed = i == 0
                expected = ".fixed_no_routed" if fixed else ".no_routed_placement"
                if not row["certificate"]["routingTheorem"].endswith(expected):
                    raise ValueError("missing optical routing obstruction")
                cells = ("Disconnected, fixed homes" if fixed else "Disconnected, free placement",
                         "The CNOT crosses an optical cut" if fixed else "Neither component has two resident seats", "—")
            rows.append('<tr>' + ''.join(f'<td>{cell}</td>' for cell in cells) + '</tr>')
    return ('<h2 id="bell-link-submission">Can these machines prepare a Bell state?</h2>'
            '<p>The four proposals compile the same H and CNOT. Each disconnected proposal has one data seat '
            'on either side of the missing link. For the connected designs, open the animation to follow '
            'both ions from their factories to their QCCDs. Both programs were simulated on all eight '
            'Bell-sign and readout branches.</p><div class="tw"><table><thead><tr><th>Submitted hardware</th>'
            '<th>Compiler result</th><th>Worst completion at 5 ms per pair</th></tr></thead><tbody>'
            + ''.join(rows) + '</tbody></table></div>'
            f'<p><a href="{ARCHIVE}" download>Download all four machine descriptions, both native programs '
            'and the Lean checks</a>. Extract the archive and verify the winner against the original inputs.</p>'
            f'<pre>python -m zipfile -e {ARCHIVE} run\npython -m qccd.distributed check-native-codesign {ARCHIVE} '
            '--machines run/machines/0.json run/machines/1.json run/machines/2.json run/machines/3.json '
            '--selected-out winner.zip\npython -m qccd.distributed check-native-sequence winner.zip '
            '--factory-seed 17 --simulate-all 8 --design design.html</pre>' + seat_comparison(folder, put)
            + entry_comparison(folder, put) + reserved_line_demo(folder, put) + rail_comparison(folder, put)
            + comb_entry_comparison(folder, put))
