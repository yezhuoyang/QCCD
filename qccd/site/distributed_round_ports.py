"""Check the physical Bell-port choices for simultaneous CNOTs at a crowded racetrack."""
import json
from shutil import copyfile
from zipfile import ZipFile

from ..distributed.admission import verification_session
from ..distributed.circuit import compile_circuit, gates_qasm
from ..distributed.circuit_replay import check_clifford, simulate_output
from ..distributed.native_sequence import check_sequence
from ..distributed.sequence_synthesis import plan_native_rounds, synthesize_sequence
from .distributed_trace_cover import ASSETS, CAP, EXAMPLES

SLUG = "shared-racetrack-ports"
PROGRAM = f"{SLUG}.zip"
TIMES = f"{SLUG}-times.json"
SOURCE = gates_qasm(4, [dict(name="CX", wires=[0, 1]), dict(name="CX", wires=[2, 3])])
DESIGNS = (("three-seats", 3, "lane-aware"), ("four-ordered", 4, "ordered"),
           ("four-lanes", 4, "lane-aware"))


def machine(seats, policy):
    base = json.loads((EXAMPLES / "crowded-racetrack.machine.json").read_bytes())
    leaf, hub, other = base["endpoints"]
    return dict(base, homes=[0, 1, 1, 2], capacity=[1, 2, 1], factoryPortPolicy=policy,
                endpoints=[leaf, dict(hub, residentSites=["S2", "S4", "S6", "S3"][:seats]), other])


@verification_session()
def refresh():
    synthesize_sequence(SOURCE, machine(4, "lane-aware"), ASSETS / PROGRAM, 64,
                        batch_order="critical", bell_bound_ns=CAP)


def render(folder, put):
    archive = copyfile(ASSETS / PROGRAM, folder / PROGRAM)
    source = folder / f"{SLUG}.qasm"
    source.write_text(SOURCE, encoding="utf-8")
    target = folder / f"{SLUG}.machine.json"
    target.write_text(json.dumps(machine(4, "lane-aware"), indent=2) + "\n", encoding="utf-8")
    rel = f"distributed/designs/{SLUG}/index.html"
    page = folder.parent / rel
    page.parent.mkdir(parents=True, exist_ok=True)
    result = check_sequence(archive, source_file=source, original_machine=target, factory_seed=17,
                            simulate_all=64, design=page, design_title="Two Bell deliveries to one racetrack",
                            archive_href=f"../../{PROGRAM}",
                            related_designs=[("Six gates on shared optical channels", "../critical-bell-chain/")])
    assignments = result["batchWindows"]["resourceUsage"]
    planned = {(a["gate"], axis["resource"]): a["slot"] for axis in assignments
               for a in axis.get("portAssignments", [])}
    with ZipFile(archive) as z:
        native = json.loads(z.read("sequence.json"))
    if len(native["order"]) != 1 or len(planned) != 4:
        raise ValueError("the racetrack demo needs one block serving both Bell pairs")
    for arm in native["banks"][native["order"][0]]:
        run = arm["circuit"]
        actual = {}
        for gate, job in enumerate(run["jobs"]):
            for q, slot in zip(job["gate"]["wires"], job["prep"]["slots"], strict=True):
                actual[gate, f'factory {run["machine"]["homes"][q]}'] = slot
        if actual != planned:
            raise ValueError("an installed native arm uses a different port from the round proposal")
    put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
    return result


@verification_session()
def describe(folder, native):
    rows, reference = [], {}
    trials = [dict(seed=s, elapsedNs={}) for s in range(32)]
    for slug, seats, policy in DESIGNS:
        m = machine(seats, policy)
        filename = f"{SLUG}-{slug}.zip"
        proof = plan_native_rounds(SOURCE, m, proof_out=folder / filename)
        hub = next(r for r in proof["resourceUsage"] if r["resource"] == "factory 1")
        slots = hub["portAssignments"]
        if (len(slots) != 2 or {r["gate"] for r in slots} != {0, 1}
                or len({(r["round"], r["lane"]) for r in slots}) != 2):
            raise ValueError("simultaneous hub deliveries need distinct reachable lanes")
        for trial in trials:
            seed = trial["seed"]
            run = compile_circuit(SOURCE, m, seed=seed)
            draws = [(j["prep"]["attempts"], j["negative"], j["m1"], j["m2"]) for j in run["jobs"]]
            if reference.setdefault(seed, draws) != draws:
                raise ValueError("racetrack machines received different factory histories")
            if (check_clifford(run, all_bell_signs=True)["signedBranches"] != 64
                    or simulate_output(run)[0] < 1 - 1e-10):
                raise ValueError("racetrack replay differs from the source channel")
            trial["elapsedNs"][slug] = max(j["endNs"] for j in run["jobs"])
        finish = trials[17]["elapsedNs"][slug]
        ports = m["endpoints"][1]["ports"]
        labels = ", ".join(f'{ports[r["slot"]]} (lane {r["lane"]})' for r in slots)
        rows.append(f'<tr><th scope="row">{seats} sites, {policy}</th><td>{hub["issueCapacity"]}</td>'
                    f'<td>{hub["capacity"]}</td><td>{proof["proposedBellLayers"]}</td><td>{labels}</td>'
                    f'<td>{finish/1e6:.6f} ms</td><td><a download href="{filename}">Machine and proof</a></td></tr>')
    (folder / TIMES).write_text(json.dumps(trials, indent=2) + "\n", encoding="utf-8")
    faster = sum(t["elapsedNs"]["four-lanes"] < t["elapsedNs"]["four-ordered"] for t in trials)
    replay = native["exhaustiveSimulation"]
    if (replay["branches"] != 64 or replay["minimumProcessFidelity"] < 1 - 1e-10
            or native["batchWindows"]["proposedBellLayers"] != 1):
        raise ValueError("the installed native program differs from the simultaneous two-CNOT plan")
    return (f'<h3 id="{SLUG}"><a href="designs/{SLUG}/">Which Bell ports can the racetrack use?</a></h3>'
            '<p>A chain and a docked ring each request a Bell pair with a different data ion on the central '
            'racetrack. Two of its three output ports share lane 7. The third uses lane 19. '
            'Lean checks the paths from each port through storage to the gate and back, the remaining '
            'resident seats, and the lane assignment for each request.</p>'
            '<div class="tw"><table><thead><tr><th>Resident sites and port policy</th><th>Selected lanes</th>'
            '<th>Possible lanes</th><th>Proposed rounds</th><th>Hub outputs in gate order</th>'
            '<th>Network completion, seed 17</th><th>Reproduce</th></tr></thead><tbody>' + ''.join(rows) +
            f'</tbody></table></div><p>With the fourth site, lane-aware allocation finished earlier than '
            f'ordered allocation on {faster} of 32 matched factory histories. '
            f'<a download href="{TIMES}">Download the matched network times</a>.</p>'
            '<p>The joint Design runs the four-site, lane-aware configuration. '
            'In its unit programs, each “deliver” line names the port at either end of a pair. All 64 installed arms use '
            'these four endpoint assignments. Statevector replay checked the '
            f'native program on all 64 signed histories. Its simulated seed-17 completion time, including '
            f'native shuttles, is {native["replay"]["elapsedNs"]/1e6:.6f} ms.</p>'
            '<details><summary>Reproduce Bell port selection and native playback</summary><p>'
            f'<a download href="{SLUG}.qasm">Source circuit</a> · '
            f'<a download href="{SLUG}.machine.json">Four-site machine</a> · '
            f'<a download href="{PROGRAM}">Native program</a></p>'
            f'<pre>python -m zipfile -e {SLUG}-four-lanes.zip ports\n'
            'python ports/replay.py PATH_TO_BUILT_QCCDCERT\n'
            'python -m qccd.distributed plan-native-rounds ports/input.qasm ports/machine.json\n'
            'python -m qccd.distributed compile-circuit ports/input.qasm ports/machine.json --seed 17 --out run.json\n'
            'python -m qccd.distributed check-circuit run.json --stabilizers --all-bell-signs\n'
            f'python -m qccd.distributed compile-native-sequence {SLUG}.qasm --machine {SLUG}.machine.json '
            '--batch-order critical --block-limit 64 --bell-bound-ns 5000000 --out native.zip\n'
            f'python -m qccd.distributed check-native-sequence native.zip --source {SLUG}.qasm '
            f'--machine {SLUG}.machine.json --factory-seed 17 --simulate-all 64 --design design.html</pre></details>')


def catalog(folder, put):
    return describe(folder, render(folder, put))
