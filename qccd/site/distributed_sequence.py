"""Publish programs synthesized from an editable QCCD network and a source circuit."""
from copy import deepcopy
from html import escape
import json
from pathlib import Path
from shutil import copyfile
from statistics import median
from zipfile import ZipFile

from ..distributed.admission import run_bytes, verification_session
from ..distributed.circuit import compile_circuit
from ..distributed.endpoints import layouts
from ..distributed.native_codesign import check_codesign, codesign, prove_compiled_controllers
from ..distributed.native_sequence import check_sequence, placements, plan_archived_cover, sample_clock, sequence_draws
from ..distributed.sequence_synthesis import plan_native_registers, synthesize_sequence
from ..distributed.sequence_design import shuttle_choices
from .distributed_boards import NAMES
from .distributed_h_tree import ASSETS

DESIGNS = (
    ("alternating-remote-phase", "feedback-chain-racetrack", "Short chain and racetrack"),
    ("alternating-junction-ring", "feedback-junction-ring", "T-junction and docked ring"),
)
PARALLEL = "parallel-native-sequence"
PHASE_GHZ = "phase-ghz3"
RELAY_PARALLEL = "relay-and-independent-cnot"
RELAY_PLACED = "five-qccd-two-pairs"
RELAY_PROOF = "relay-controller-portfolio-proof.zip"
FANOUT_REPEAT = "fanout-repeat"
FANOUT_RETURN = "fanout-return"
FANOUT_RETURN_PARALLEL = "fanout-return-parallel"
JOINT_RETURN = "repeat-joint-shuttles"
JOINT_REPAIR = "repeat-joint-shuttles-repair"
PORT_DESIGNS = (("fanout-shared", "Two outputs on one lane"), ("fanout-independent", "Two independent lanes"))
FANOUT_COMPARISON = "fanout-controller-comparison"
WINDOW_BELL = "bell-source-windows"
REGISTER_DESIGNS = {"fanout-register-one": [0], "fanout-register-two": [0, 2]}
REGISTER_PROOF = "fanout-register-controller-proof.zip"
REGISTER_LIBRARY_PROOF = "fanout-block-libraries-proof.zip"
REPEATED_REGISTERS = {"fanout-32-one-port": [0], "fanout-32-two-ports": [1, 2]}
REPEATED_LIBRARY_PROOF = "fanout-32-library-proof.zip"
CODESIGN = "native-floorplan-selection.zip"
BELL_BOUND_NS = 5_000_000
FACTORY_SEED = 17


def fanout_register_inputs():
    examples = Path(__file__).resolve().parents[2] / "examples" / "distributed"
    machine = json.loads((examples / "fanout-independent.machine.json").read_bytes())
    del machine["reservedWorkPorts"]
    return (examples / "factory-fanout.qasm").read_text(encoding="utf-8"), machine


def repeated_fanout(source):
    from ..distributed.circuit import gates_qasm, source_gates
    width, gates = source_gates(source)
    return gates_qasm(width, gates * 32)


@verification_session()
def refresh():
    from .distributed_screening import refresh as refresh_screening
    from .distributed_screening import SOURCE as bell_source
    refresh_screening()
    examples = Path(__file__).resolve().parents[2] / "examples" / "distributed"
    window_machine = json.loads((examples / "feedback-chain-racetrack.machine.json").read_bytes())
    window_machine["reservedWorkPorts"] = [[0], [0]]
    synthesize_sequence(bell_source, window_machine, ASSETS / f"{WINDOW_BELL}.zip", 8,
                        seed=2, bell_bound_ns=BELL_BOUND_NS, all_windows=True)
    from .distributed_fourier import refresh as refresh_fourier
    refresh_fourier(ASSETS / f"{WINDOW_BELL}.zip")
    from .distributed_toffoli import refresh as refresh_toffoli
    refresh_toffoli()
    from .distributed_partial import refresh as refresh_partial
    refresh_partial()
    from .distributed_product import refresh as refresh_product
    refresh_product()
    from .distributed_prefetch import refresh as refresh_prefetch
    refresh_prefetch()
    source = (examples / "alternating-remote-phase.qasm").read_text(encoding="utf-8")
    for slug, controller, _ in DESIGNS:
        machine = json.loads((examples / f"{controller}.machine.json").read_bytes())
        synthesize_sequence(source, machine, ASSETS / f"{slug}.zip", 8, seed=2, bell_bound_ns=BELL_BOUND_NS)
    codesign(source, [ASSETS / f"{slug}.zip" for slug, _, _ in DESIGNS], ASSETS / CODESIGN,
             bell_bound_ns=BELL_BOUND_NS)

    parallel = (examples / "feedback-parallel.qasm").read_text(encoding="utf-8")
    machine = json.loads((examples / "feedback-parallel.machine.json").read_bytes())
    synthesize_sequence(parallel, machine, ASSETS / f"{PARALLEL}.zip", 64, seed=2, bell_bound_ns=BELL_BOUND_NS)
    from .distributed_parallel_dispatch import refresh as refresh_parallel_rounds
    refresh_parallel_rounds()
    for slug, limit in ((PHASE_GHZ, 8), (RELAY_PARALLEL, 64), (FANOUT_REPEAT, 8)):
        source = (examples / f"{slug}.qasm").read_text(encoding="utf-8")
        machine = json.loads((examples / f"{slug}.machine.json").read_bytes())
        synthesize_sequence(source, machine, ASSETS / f"{slug}.zip", limit, seed=2, bell_bound_ns=BELL_BOUND_NS)
        if slug == RELAY_PARALLEL:
            synthesize_sequence(source, machine, ASSETS / f"{RELAY_PLACED}.zip", limit, seed=2,
                                bell_bound_ns=BELL_BOUND_NS, minimize_relay_pairs=True, shuttle_search="repair")
    from .distributed_trace_cover import refresh as refresh_trace_covers
    refresh_trace_covers()
    source = (examples / "factory-fanout.qasm").read_text(encoding="utf-8")
    for slug, _ in PORT_DESIGNS:
        machine = json.loads((examples / f"{slug}.machine.json").read_bytes())
        synthesize_sequence(source, machine, ASSETS / f"{slug}.zip", 64, seed=2, bell_bound_ns=BELL_BOUND_NS)
    codesign(source, [ASSETS / f"{slug}.zip" for slug, _ in PORT_DESIGNS],
             ASSETS / f"{FANOUT_COMPARISON}.zip", bell_bound_ns=BELL_BOUND_NS)
    source, open_machine = fanout_register_inputs()
    for slug, ports in REGISTER_DESIGNS.items():
        machine = dict(open_machine, reservedWorkPorts=[ports, [0], [0]])
        synthesize_sequence(source, machine, ASSETS / f"{slug}.zip", 64, seed=2,
                            bell_bound_ns=BELL_BOUND_NS, shuttle_search="repair")
    for slug, ports in REPEATED_REGISTERS.items():
        machine = dict(open_machine, reservedWorkPorts=[ports, [0], [0]])
        synthesize_sequence(repeated_fanout(source), machine, ASSETS / f"{slug}.zip", 64, seed=2,
                            bell_bound_ns=BELL_BOUND_NS, repeat_unit=True, shuttle_search="repair")
    source = (examples / "fanout-repeat.qasm").read_text(encoding="utf-8")
    machine = json.loads((examples / "fanout-independent.machine.json").read_bytes())
    for slug, limit in ((FANOUT_RETURN, 8), (FANOUT_RETURN_PARALLEL, 64)):
        synthesize_sequence(source, machine, ASSETS / f"{slug}.zip", limit, seed=2,
                            bell_bound_ns=BELL_BOUND_NS, repeat_unit=slug == FANOUT_RETURN_PARALLEL)
    source = (examples / f"{JOINT_RETURN}.qasm").read_text(encoding="utf-8")
    machine = json.loads((examples / "joint-shuttles.machine.json").read_bytes())
    synthesize_sequence(source, machine, ASSETS / f"{JOINT_REPAIR}.zip", 8, seed=2,
                        bell_bound_ns=BELL_BOUND_NS, repeat_unit=True, shuttle_search="repair")
    synthesize_sequence(source, machine, ASSETS / f"{JOINT_RETURN}.zip", 8, seed=2,
                        bell_bound_ns=BELL_BOUND_NS, repeat_unit=True)


def render_case(folder, put, slug):
    name = f"{slug}.zip"
    archive = Path(copyfile(ASSETS / name, folder / name))
    with ZipFile(archive) as z:
        request = json.loads(z.read("sequence.json"))
    rel = f"distributed/designs/{slug}/index.html"
    page = folder.parent / rel
    related = ([(label, f"../{other}/") for other, _, label in DESIGNS if other != slug]
               if any(slug == other for other, _, _ in DESIGNS) else [])
    seed = FACTORY_SEED
    if any(slug == other for other, _ in PORT_DESIGNS):
        seed = 2
        related = [(label, f"../{other}/") for other, label in PORT_DESIGNS if other != slug]
    if slug in REGISTER_DESIGNS or slug in REPEATED_REGISTERS:
        seed = 2
        peers = REGISTER_DESIGNS if slug in REGISTER_DESIGNS else REPEATED_REGISTERS
        sites = request["synthesis"]["machine"]["endpoints"][0]["ports"]
        related = [(f"Reserve {' and '.join(sites[i] for i in ports)}", f"../{other}/")
                   for other, ports in peers.items() if other != slug]
    if slug in (FANOUT_REPEAT, FANOUT_RETURN, FANOUT_RETURN_PARALLEL):
        seed = 2
    if slug in (FANOUT_RETURN, FANOUT_RETURN_PARALLEL):
        related = return_links(slug)
    relay_run = None
    if slug in (RELAY_PARALLEL, RELAY_PLACED):
        related = ([("the two-pair placement", f"../{RELAY_PLACED}/")] if slug == RELAY_PARALLEL else
                   [("the original relay placement", f"../{RELAY_PARALLEL}/")])
        if slug == RELAY_PARALLEL:
            relay_run = compile_circuit(request["source"], request["synthesis"]["machine"], seed=2)
    heat_options = {}
    if slug in REPEATED_REGISTERS:
        first, *others = request["order"]
        if len(others) != 31 or any(k != first for k in others[:-1]):
            raise ValueError("the 32-round demo requires a repeating physical block and a final block")
        heat_options = dict(heat_cycle=[first], heat_tail=[others[-1]], heat_proof_out=folder / f"{slug}-heat.zip")
    result = check_sequence(archive, design=page, design_title=NAMES[slug], factory_seed=seed, archive_href=f"../../{name}", **heat_options,
                            related_designs=related, relay_run=relay_run,
                            simulate_all=8 if slug == WINDOW_BELL else 64 if slug in (JOINT_RETURN, RELAY_PLACED, *REGISTER_DESIGNS) else None)
    put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
    return replay_record(request, result, seed)


def replay_record(request, result, seed):
    if result["bellBoundNs"] != BELL_BOUND_NS or result["machineBinding"]["arms"] != result["checkedPrograms"]:
        raise ValueError("published sequence requires the common Bell service limit and a bound hardware design")
    signs, histories = sequence_draws(request, seed)
    offset, attempts = 0, []
    for k, sampled in zip(request["order"], histories, strict=True):
        attempts.extend((offset+j, value) for j, value in sampled.items())
        offset += len(request["banks"][k][0]["circuit"]["jobs"])
    return dict(source=request["source"], attempts=attempts, signs=signs, machine=request["synthesis"]["machine"],
                elapsed=result["replay"]["elapsedNs"], worst=result["worstBlockSumNs"],
                blocks=result["blocks"], signed=result["signedBranches"], physical=result["physicalQubits"],
                order=request["order"], library_worst=result["libraryWorstNs"],
                fidelity=result["replay"]["processFidelity"],
                shuttle_choices=shuttle_choices(request, result),
                reserved=request["banks"][0][0]["circuit"]["machine"].get("reservedWorkPorts"),
                ports=result.get("installedPorts"), cover=request.get("coverSearch"),
                register_return=result.get("registerReturn"),
                relay_cost=result.get("relayConsumption"), exhaustive=result.get("exhaustiveSimulation"),
                overlap=result["replay"]["factoryPulseOverlapNs"], peak=result["replay"]["peakBellPairs"],
                above_bound=result["replay"]["requestsAboveBound"])


def section(records):
    rows = []
    shared = None
    for slug, _, title in DESIGNS:
        rec = records[slug]
        comparison = (rec["source"], rec["attempts"], rec["signs"])
        if shared is not None and comparison != shared:
            raise ValueError("the floorplans must replay the same circuit, factory attempts and readouts")
        shared = comparison
        machine = rec["machine"]
        lanes = [len(set(group)) for group in machine["factoryLanes"]]
        hardware = ", ".join(f"{escape(layout.arch.name)} ({n} {'lane' if n == 1 else 'lanes'})"
                             for layout, n in zip(layouts(machine), lanes, strict=True))
        rows.append(f'<tr><td><a href="designs/{slug}/">{title}</a></td><td>{hardware}</td>'
                    f'<td>{rec["elapsed"]/1e6:.3f} ms</td>'
                    f'<td>{rec["worst"]/1e6:.3f} ms</td>'
                    f'<td><a href="{slug}.zip" download>Reproduce</a></td></tr>')
    parallel = records[PARALLEL]
    if parallel["peak"] != 2:
        raise ValueError("the parallel demo must prepare both Bell pairs concurrently")
    return ('<h2 id="native-sequence">Five remote CNOTs on two machine designs</h2>'
            '<p>The chain shares one preparation lane between two ports. The T-junction gives each port its own lane. '
            'Play either design to follow both modules, their factories and returning ions on one clock.</p>'
            '<div class="tw"><table><thead><tr><th>Play and debug</th><th>QCCDs and factory sizes</th>'
            f'<th>Playback with seed {FACTORY_SEED}</th><th>Worst completion with each pair ready within '
            f'{BELL_BOUND_NS/1e6:g} ms</th><th>Archive</th></tr></thead><tbody>'
            + ''.join(rows) + '</tbody></table></div>'
            '<p>Each archive includes the editable machine description and input circuit. Open Reproduce this design '
            'to compile both into verified native controllers. The machines receive the same herald attempts and detector results. This circuit consumes one pair '
            'per block, so its serial dependencies leave the second lane idle. '
            '<a href="designs/parity-crossbar/">Play a parity circuit that uses parallel lanes</a>.</p>'
            '<p>For each machine Lean checks the complete signed quantum channel and the ion heat budgets for arbitrary '
            'finite preparation times. The timing column uses a separate assumption on Bell service time. Under that '
            'assumption Lean proves the compiler achieves the smallest worst completion time among exact covers '
            'from its installed controller library.</p>'
            f'<h2><a href="designs/{PARALLEL}/">Two simultaneous Bell pairs on four QCCDs</a></h2>'
            '<p>The compiler groups the two independent remote gates into one block. Follow both pairs in production '
            f'on the joint stage. Bell preparation overlaps native gates for {parallel["overlap"]/1e6:.3f} ms. '
            f'The recorded execution finishes in {parallel["elapsed"]/1e6:.3f} ms. '
            f'<a href="{PARALLEL}.zip" download>Download the circuit, machine and compiled controllers</a>.</p>')


@verification_session()
def catalog(folder, put):
    from .distributed_screening import catalog as screening
    from .distributed_fourier import catalog as fourier
    slugs = [slug for slug, _, _ in DESIGNS] + [PARALLEL]
    return (section({slug: render_case(folder, put, slug) for slug in slugs})
            + hardware_selection(folder) + screening(folder, put)
            + window_section(folder, put)
            + relay_section(folder, render_case(folder, put, RELAY_PARALLEL), render_case(folder, put, RELAY_PLACED))
            + relay_portfolio(folder)
            + port_section({slug: render_case(folder, put, slug) for slug, _ in PORT_DESIGNS})
            + register_family_section(folder, {slug: render_case(folder, put, slug) for slug in REGISTER_DESIGNS})
            + join_capacity_section(folder)
            + fourier(folder, put)
            + repeated_register_section(folder, {slug: render_case(folder, put, slug) for slug in REPEATED_REGISTERS})
            + fanout_comparison(folder)
            + repeat_section(folder, render_case(folder, put, FANOUT_REPEAT))
            + return_section(folder, {slug: render_case(folder, put, slug)
                                      for slug in (FANOUT_RETURN, FANOUT_RETURN_PARALLEL)})
            + joint_return_section(folder, render_case(folder, put, JOINT_RETURN))
            + register_demo(folder, put))


def window_section(folder, put):
    from ..distributed.circuit import gates_qasm, source_gates
    from ..distributed.native_sequence import search_native_cover
    from .distributed_screening import SOURCE
    case = render_case(folder, put, WINDOW_BELL)
    with ZipFile(folder / f"{WINDOW_BELL}.zip") as archive:
        request = json.loads(archive.read("sequence.json"))
    proof = request["synthesis"]["windowSearch"]
    width, gates = source_gates(SOURCE)
    expected = {gates_qasm(width, gates[a:b]) for a, b in ((0, 1), (0, 2), (1, 2))}
    blocks = {rows[0]["circuit"]["source"] for rows in request["banks"]}
    if (case["source"] != SOURCE or proof["intervals"] != 3 or proof["maxCalls"] != 1
            or blocks != expected
            or case["exhaustive"]["branches"] != 8 or case["exhaustive"]["minimumProcessFidelity"] < 1 - 1e-10):
        raise ValueError("Bell source-window example differs from the simulated program library")
    singles = [(i, rows) for i, rows in enumerate(request["banks"]) if len(rows[0]["circuit"]["sourceGates"]) == 1]
    split = search_native_cover(SOURCE, [rows for _, rows in singles], BELL_BOUND_NS)
    if split["order"] is None or len(split["order"]) != 2 or split["cost"] <= case["worst"]:
        raise ValueError("expected a slower physically compatible two-block cover")
    archives = " ".join(f"inputs/controllers/{singles[k][0]}.zip" for k in split["order"])
    return ('<details id="native-source-windows"><summary>Where can the native compiler split a circuit?</summary>'
            '<p>A Hadamard on the chain followed by a remote CNOT to the racetrack makes a Bell state. '
            'You can compile the Hadamard alone, the CNOT alone, or both together. '
            'Lean checks all three intervals against the eight-program budget, then checks the '
            'physical joins and prices the installed schedules. Both factories and their QCCDs share one clock.</p>'
            f'<p><a href="designs/{WINDOW_BELL}/">Play the selected schedule and inspect the alternatives</a> · '
            f'<a href="{WINDOW_BELL}.zip" download>Download circuit, machine, controllers and proof receipts</a></p>'
            '<p>Reference-entangled statevector simulation checked all eight signed outcomes. '
            f'With Bell service bounded by 5 ms, the best two-block plan takes up to {split["cost"]/1e6:.3f} ms. '
            f'Combining the gates in one block lowers the bound to {case["worst"]/1e6:.3f} ms.</p>'
            '<p>To reproduce the split, extract the download and link its two single-gate controllers.</p>'
            f'<pre>python -m zipfile -e {WINDOW_BELL}.zip inputs\n'
            f'python -m qccd.distributed compile-native-sequence inputs/input.qasm {archives} '
            '--block-limit 8 --bell-bound-ns 5000000 --out split.zip\n'
            'python -m qccd.distributed check-native-sequence split.zip --simulate-all 8</pre>'
            '</details>')


def joint_return_section(folder, case):
    examples = Path(__file__).resolve().parents[2] / "examples" / "distributed"
    name = JOINT_REPAIR + ".zip"
    with ZipFile(copyfile(ASSETS / name, folder / name)) as archive:
        original = json.loads(archive.read("sequence.json"))
        baseline = json.loads(archive.read("receipt.json"))
    earlier = sample_clock(original, baseline, FACTORY_SEED)
    if (case["source"] != (examples / f"{JOINT_RETURN}.qasm").read_text(encoding="utf-8")
            or case["machine"] != json.loads((examples / "joint-shuttles.machine.json").read_bytes())
            or case["source"] != original["source"] or case["machine"] != original["synthesis"]["machine"]
            or case["signs"] != earlier["outcomes"] or case["signed"] != baseline["signedBranches"]
            or earlier["serviceNs"] != [sum(a["durationNs"] for a in attempts) for _, attempts in case["attempts"]]
            or len(case["shuttle_choices"]) != 3 or not case["register_return"]
            or case["worst"] > baseline["worstBlockSumNs"] or baseline["bellBoundNs"] != BELL_BOUND_NS):
        raise ValueError("joint routing strategies must be compared on the same circuit, machine and factory history")
    selected = [case["shuttle_choices"][i]["strategy"].lower() for i in case["order"]]
    if len(selected) != 2:
        raise ValueError("the joint shuttle comparison expects two rounds")
    with ZipFile(folder / f"{JOINT_RETURN}.zip") as archive:
        optimized = json.loads(archive.read("sequence.json"))
        receipt = json.loads(archive.read("receipt.json"))
    trials = []
    for seed in range(128):
        fast = sample_clock(optimized, receipt, seed)
        previous = sample_clock(original, baseline, seed)
        times = {JOINT_RETURN: fast.pop("elapsedNs"), JOINT_REPAIR: previous.pop("elapsedNs")}
        if fast != previous or seed == FACTORY_SEED and times[JOINT_RETURN] != case["elapsed"]:
            raise ValueError("the shuttle schedules received different factory histories or playback times")
        trials.append(dict(fast, elapsedNs=times))
    timing_file = f"{JOINT_RETURN}-timings.json"
    (folder / timing_file).write_bytes(run_bytes(dict(
        requestSha256={JOINT_RETURN: receipt["run_sha256"], JOINT_REPAIR: baseline["run_sha256"]},
        bellBoundNs=BELL_BOUND_NS, trials=trials)))
    faster = sum(t["elapsedNs"][JOINT_RETURN] < t["elapsedNs"][JOINT_REPAIR] for t in trials)
    tied = sum(t["elapsedNs"][JOINT_RETURN] == t["elapsedNs"][JOINT_REPAIR] for t in trials)
    return (f'<h2 id="joint-return"><a href="designs/{JOINT_RETURN}/">Return two data ions between rounds</a></h2>'
            '<p>A seven-site chain and an eight-site racetrack run two rounds of H, local CNOT and remote CNOT. '
            'Watch the chain load its data ions at C0 and C2, bring them to the gate, then return them for '
            'the second round. The “Return shuttles” note in the Design lists which ions move together, and when.</p>'
            f'<p>Under Shuttle choices, round one uses <b>{selected[0]}</b> and round two uses '
            f'<b>{selected[1]}</b>. With each pair ready within 5 ms, the two-round bound is '
            f'{case["worst"]/1e6:.3f} ms. Searching for a return only after a failed join gives '
            f'{baseline["worstBlockSumNs"]/1e6:.3f} ms. At factory seed {FACTORY_SEED}, '
            f'the simulations finish in {case["elapsed"]/1e6:.3f} ms and {earlier["elapsedNs"]/1e6:.3f} ms respectively. '
            f'Across <a href="{timing_file}" download>128 matched factory histories</a>, the new schedule '
            f'finishes earlier in {faster}, ties in {tied} and finishes later in {len(trials)-faster-tied}. '
            f'Lean checks all {case["signed"]} signed outcomes and the minimum number of transport packets '
            'for the return itinerary. '
            f'<a href="{JOINT_RETURN}.zip" download>Reproduce this Design</a> · '
            f'<a href="{name}" download>Reproduce the repair-only schedule</a>. To replay every outcome on '
            'reference-entangled inputs, run '
            f'<code>python -m qccd.distributed check-native-sequence {JOINT_RETURN}.zip --simulate-all 64</code>.</p>')


def repeat_section(folder, case):
    baseline = folder / "fanout-independent.zip"
    with ZipFile(baseline) as archive:
        original = json.loads(archive.read("sequence.json"))
    old_machine = original["synthesis"]["machine"]
    machine = deepcopy(old_machine)
    machine["endpoints"][0]["residentSites"] = ["S0"]
    if machine != case["machine"] or not case["cover"]["theorem"].endswith(".search_minimum"):
        raise ValueError("the repeat experiment requires a certified cover on the gate-parked machine")
    for bank in original["banks"]:
        for arm in bank:
            sites = arm["endpoints"][0]["hardware"]["device"]["base"]["geometry"]["sites"]
            start, end = placements(arm)
            if (sites[start[0][0]]["name"], sites[end[0][0]]["name"]) != ("S2", "S0"):
                raise ValueError("baseline controller has a different hub boundary")
    from ..distributed.circuit import source_gates

    width, word = source_gates(original["source"])
    if source_gates(case["source"]) != (width, word * 2) or case["signed"] != 4096:
        raise ValueError("repeat comparison requires the same fanout twice")
    failure = plan_archived_cover(baseline, case["source"])
    if failure["order"] is not None or not failure["theorem"].endswith(".search_none_iff"):
        raise ValueError("baseline library unexpectedly covers the repeated fanout")
    (folder / "fanout-repeat.qasm").write_text(case["source"], encoding="utf-8", newline="\n")
    return (f'<h2 id="repeat-fanout"><a href="designs/{FANOUT_REPEAT}/">Can the racetrack repeat its fanout?</a></h2>'
            '<p>Every block in the <a href="designs/fanout-independent/">original controller library</a> '
            'starts the hub data ion at S2 and leaves it at the gate S0. Lean proves that no sequence of '
            'those blocks covers all six source gates in order. In this Design the resident ion starts at S0. '
            'The racetrack, chains, optical links and reserved factory outputs are the same.</p>'
            f'<p>The compiler uses {case["blocks"]} blocks for the four remote CNOTs. Lean verifies all '
            f'{case["signed"]:,} signed outcomes. The seed-2 simulation finishes in {case["elapsed"]/1e6:.3f} ms. '
            f'<a href="{FANOUT_REPEAT}.zip" download>Reproduce the working Design</a>.</p>'
            '<details><summary>Check both searches</summary><p>Download the '
            '<a href="fanout-repeat.qasm" download>repeated circuit</a> and the '
            '<a href="fanout-independent.zip" download>original controllers</a>. The first command returns '
            'a null order and the Lean impossibility theorem. The second returns the selected blocks and '
            'their worst completion time under the stored 5 ms service bound.</p>'
            '<pre>python -m qccd.distributed plan-native-cover fanout-independent.zip --source fanout-repeat.qasm\n'
            f'python -m qccd.distributed plan-native-cover {FANOUT_REPEAT}.zip</pre></details>')


def return_links(slug):
    designs = [(FANOUT_RETURN, "the four-block schedule"), (FANOUT_RETURN_PARALLEL, "the two-block schedule"),
               (FANOUT_REPEAT, "the racetrack loaded at S0")]
    return [(label, f"../{other}/") for other, label in designs if slug != other]


def return_section(folder, cases):
    with ZipFile(folder / "fanout-independent.zip") as z:
        machine = json.loads(z.read("machine.json"))
    source = (folder / "fanout-repeat.qasm").read_text(encoding="utf-8")
    single = cases[FANOUT_RETURN]
    rows = []
    trials = []
    inputs = {}
    for slug, peak in ((FANOUT_RETURN, 1), (FANOUT_RETURN_PARALLEL, 2)):
        case = cases[slug]
        proof = case["register_return"]
        if (case["machine"] != machine or case["source"] != source or case["signed"] != 4096 or case["peak"] != peak
                or not proof or not proof["theorem"].endswith(".closed_runs") or case["signs"] != single["signs"]
                or case["attempts"] != single["attempts"] or case["blocks"] * peak != 4):
            raise ValueError("return-shuttle comparison requires matched physical and feedback histories")
        with ZipFile(folder / f"{slug}.zip") as z:
            request = json.loads(z.read("sequence.json"))
            receipt = json.loads(z.read("receipt.json"))
        inputs[slug] = receipt["run_sha256"]
        times = []
        for seed in range(128):
            sample = sample_clock(request, receipt, seed)
            elapsed = sample.pop("elapsedNs")
            actual_peak = sample.pop("peakBellPairs")
            if actual_peak != peak or (seed == 2 and elapsed != case["elapsed"]):
                raise ValueError("factory timing sweep differs from the published playback")
            if slug == FANOUT_RETURN:
                trials.append(dict(sample, elapsedNs={}))
            elif any(trials[seed][k] != v for k, v in sample.items()):
                raise ValueError("paired factory simulations have different services or outcomes")
            trials[seed]["elapsedNs"][slug] = elapsed
            times.append(elapsed)
        rows.append(f'<tr><td><a href="designs/{slug}/">{case["blocks"]} blocks</a></td><td>{peak}</td>'
                    f'<td>{case["elapsed"]/1e6:.3f} ms</td><td>{median(times)/1e6:.3f} ms</td>'
                    f'<td>{case["worst"]/1e6:.3f} ms</td>'
                    f'<td><a href="{slug}.zip" download>Reproduce</a></td></tr>')
    (folder / "fanout-return-timings.json").write_bytes(
        run_bytes(dict(requestSha256=inputs, bellBoundNs=BELL_BOUND_NS, trials=trials)))
    faster = sum(t["elapsedNs"][FANOUT_RETURN_PARALLEL] < t["elapsedNs"][FANOUT_RETURN] for t in trials)
    frequency = "all 128 matched histories" if faster == 128 else f"{faster} of 128 matched histories"
    return ('<h2 id="return-shuttles">Repeat the fanout from S2</h2>'
            '<p>Both schedules load the hub at S2 and run the same six gates on the same three QCCDs. '
            'A return controller shuttles the data ion home from S0 while the factory work ions stay at their ports. '
            'In the two-block schedule each repeated group of gates can prepare two Bell pairs together. '
            'Lean checks all 4,096 signed outcomes of each schedule.</p>'
            '<div class="tw"><table><thead><tr><th>Play and debug</th><th>Peak pairs in preparation</th>'
            '<th>Seed 2 playback</th><th>Median of 128 histories</th><th>Worst time if each pair takes at most 5 ms</th>'
            '<th>Archive</th></tr></thead><tbody>' + ''.join(rows) + '</tbody></table></div>'
            f'<p>The two-block schedule finished earlier in {frequency}. '
            '<a href="fanout-return-timings.json" download>Download the per-seed services, readouts and times</a>. '
            'Use the factory seed on either Design’s Reproduce panel to replay a history.</p>')


def port_section(records):
    rows = []
    baseline = None
    for slug, label in PORT_DESIGNS:
        run = records[slug]
        machine = dict(run["machine"])
        fixed = machine.pop("reservedWorkPorts")[0]
        matched = (machine, run["source"], run["attempts"], run["signs"])
        if baseline is not None and matched != baseline:
            raise ValueError("fanout designs must share the installed hardware, circuit and factory draws")
        baseline = matched
        hub = run["ports"]["portAllocations"][0]
        if (hub["reservedSlots"] != fixed or hub["maximumLanes"] != run["peak"] or
                run["signed"] != 64 or run["above_bound"]):
            raise ValueError("fanout playback differs from its certified factory allocation")
        ports = ", ".join(escape(p) for p in hub["parkedSites"])
        rows.append(f'<tr><td><a href="designs/{slug}/">{label}</a></td><td>{ports}</td>'
                    f'<td>{run["peak"]}</td><td>{run["elapsed"]/1e6:.3f} ms</td>'
                    f'<td>{run["worst"]/1e6:.3f} ms</td><td><a href="{slug}.zip" download>Reproduce</a></td></tr>')
    return ('<h2 id="factory-ports">Which factory outputs should the racetrack reserve?</h2>'
            '<p>An eight-site racetrack sends Bell pairs to two four-site chains for successive CNOTs. '
            'Its three outputs share two preparation lanes. Reserving S2 and S4 assigns both work ions '
            'to the same lane. Reserving S4 and S6 lets the factory prepare both pairs together. '
            'Play either machine to follow the resident ion, both work ions and their routes.</p>'
            '<div class="tw"><table><thead><tr><th>Play and debug</th><th>Reserved traps</th>'
            '<th>Peak pairs in preparation</th><th>Seed 2 playback</th><th>Worst time with 5 ms per pair</th>'
            '<th>Archive</th></tr></thead><tbody>' + ''.join(rows) + '</tbody></table></div>')


def register_library_section(folder, plan):
    from ..distributed.controller_bundle import write_bundle

    witness, = plan["registerWitnesses"]
    packet, receipt = witness["input"], witness["receipt"]
    write_bundle(folder / REGISTER_LIBRARY_PROOF, run_bytes(packet), receipt)
    rows = []
    columns = []
    hardware = layouts(packet["machine"])
    for reservation, members in sorted(zip(receipt["reservations"], receipt["members"], strict=True), key=lambda p: len(p[0])):
        sites = ", ".join(hardware[m].ports[p] for m, p in reservation if m == 0)
        columns.append((sites, set(members)))
    for k, program in enumerate(packet["programs"]):
        matches = [str(a+1) if a+1 == b else f"{a+1}–{b}" for a, b, word in receipt["windows"] if word == k]
        gates = ", ".join(g["name"] + "(" + ", ".join(f'q{q}' for q in g["wires"]) + ")" for g in program["sourceGates"])
        rows.append(f'<tr><th scope="row">{", ".join(matches)}</th><td>{escape(gates)}</td>'
                    + ''.join(f'<td>{"Yes" if k in members else "No"}</td>' for _, members in columns) + '</tr>')
    return ('<details id="register-library-blocks"><summary>Which source blocks can each reservation use?</summary>'
            '<p>Each Yes means the block occurs in at least one complete partition of this circuit using the '
            'listed racetrack outputs and the C3 port on each leaf. Lean checks the gates before and after '
            'the block as well as the ports its own factory jobs require.</p>'
            '<div class="tw"><table><thead><tr><th>Source gates</th><th>Block</th>'
            + ''.join(f'<th>{escape(sites)}</th>' for sites, _ in columns)
            + '</tr></thead><tbody>' + ''.join(rows) + '</tbody></table></div>'
            f'<p><a href="{REGISTER_LIBRARY_PROOF}" download>Download the source-block proof and replay script</a>.</p>'
            f'<pre>python -m zipfile -e {REGISTER_LIBRARY_PROOF} register-proof\n'
            'python register-proof/replay.py /path/to/QCCDCert</pre></details>')


def join_capacity_section(folder):
    source, _ = fanout_register_inputs()
    probe = repeated_fanout(source)
    rows = []
    for slug, sites in (("fanout-register-two", "S2, S6"), (FANOUT_RETURN_PARALLEL, "S4, S6")):
        name = f"{slug}-join-proof.zip"
        proof = plan_archived_cover(ASSETS / f"{slug}.zip", probe, capacity=True, proof_out=folder / name)
        cover = proof["sourceCover"]
        if cover["gates"] != 96:
            raise ValueError("physical library comparison requires the full 32-round source")
        if slug == "fanout-register-two":
            if proof.get("maximumGates") != 3 or cover["order"] is not None:
                raise ValueError("unexpected bound on the open racetrack library")
            verdict = "At most three gates"
            outcome = "No joined program"
        else:
            if proof.get("gatesPerCycle") != 3 or len(cover["order"]) != 32:
                raise ValueError("returning controller must cover all 32 rounds")
            verdict = "Repeat the three-gate fanout any number of times"
            outcome = "32 joined blocks"
        rows.append(f'<tr><th scope="row"><a href="designs/{slug}/">{sites}</a></th><td>{verdict}</td>'
                    f'<td>{outcome}</td><td><a href="{name}" download>Lean proof</a></td></tr>')
    return ('<details id="physical-block-reuse"><summary>Which compiled blocks can run again?</summary>'
            '<p>In the S2, S6 library the data ion starts at S4 and finishes at S0. Every available block '
            'expects it back at S4. The S4, S6 library includes a controller that brings its ions back to '
            'their entry positions on every signed feedback outcome. Click a port set to inspect its joint Design.</p>'
            '<div class="tw"><table><thead><tr><th>Racetrack ports</th><th>Physical library capacity</th>'
            '<th>96-gate fanout</th><th>Reproduce</th></tr></thead><tbody>' + ''.join(rows) +
            '</tbody></table></div><p>The bound counts normalized source gates across all legal joins of the '
            'installed blocks. Each proof includes the circuit, native arms and a standalone replay. '
            'From the extracted proof directory, run <code>python replay.py PATH_TO_QCCDCert</code>.</p></details>')


def repeated_register_section(folder, cases):
    from ..distributed.circuit import source_gates
    from ..distributed.circuit_replay import check_clifford, simulate_process
    from ..distributed.sequence_synthesis import reuse_native_registers

    original, machine = fanout_register_inputs()
    source = repeated_fanout(original)
    plan = json.loads((folder / "fanout-registers.json").read_bytes())
    if plan["source"] != original or plan["machine"] != machine:
        raise ValueError("repeated fanout needs the source-block library from the open racetrack")
    proof = reuse_native_registers(source, plan, proof_out=folder / REPEATED_LIBRARY_PROOF)
    _, gates = source_gates(source)
    counts = [1] + [0] * len(gates)
    for a, b, _ in sorted(proof["windows"], key=lambda row: row[1]):
        counts[b] += counts[a]
    if counts[-1] != 4**32:
        raise ValueError("the repeated fanout has four source partitions per round")
    logical = compile_circuit(source, machine, seed=2)
    branches = check_clifford(logical, all_bell_signs=True)["signedBranches"]
    if branches != 8**64 or simulate_process(logical)["processFidelity"] < 1 - 1e-10:
        raise ValueError("the repeated logical circuit differs from the fanout channel")
    rows, history = [], None
    trials = []
    for slug, ports in REPEATED_REGISTERS.items():
        case = cases[slug]
        sampled = (case["signs"], case["attempts"])
        if (case["source"] != source or case["signed"] != branches
                or case["machine"] != dict(machine, reservedWorkPorts=[ports, [0], [0]])
                or case["blocks"] != 32 or case["peak"] != len(ports) or case["fidelity"] < 1 - 1e-10
                or history is not None and history != sampled):
            raise ValueError("repeated physical controllers must share their source, placement and feedback history")
        history = sampled
        with ZipFile(folder / f"{slug}.zip") as archive:
            program = json.loads(archive.read("sequence.json"))
            receipt = json.loads(archive.read("receipt.json"))
        samples = [sample_clock(program, receipt, seed) for seed in range(64)]
        if samples[2]["elapsedNs"] != case["elapsed"]:
            raise ValueError("sampled controller clock differs from native playback")
        trials.append(samples)
        middle = median(s["elapsedNs"] for s in samples)
        sites = ", ".join(case["ports"]["portAllocations"][0]["parkedSites"])
        rows.append(f'<tr><th scope="row"><a href="designs/{slug}/">Play {sites}</a></th>'
                    f'<td>{case["peak"]}</td><td>{case["elapsed"]/1e6:.3f} ms</td>'
                    f'<td>{middle/1e6:.3f} ms</td><td>{case["worst"]/1e6:.3f} ms</td><td><a href="{slug}.zip" download>Reproduce</a> · '
                    f'<a href="{slug}-heat.zip" download>Repeat heat proof</a></td></tr>')
    wins = 0
    over_limit = 0
    for one, two in zip(*trials, strict=True):
        if any(one[key] != two[key] for key in ("seed", "outcomes", "serviceNs")):
            raise ValueError("native clock trials used different Bell preparations or readouts")
        wins += two["elapsedNs"] < one["elapsedNs"]
        over_limit += any(ns > BELL_BOUND_NS for ns in one["serviceNs"])
    (folder / "fanout-32-rounds.qasm").write_text(source, encoding="utf-8")
    return ('<h2 id="fanout-32-rounds">Run 32 fanout rounds on three QCCDs</h2>'
            '<p>Play all 96 gates and 64 Bell deliveries on one clock. The two controllers use the same '
            'herald history and feed-forward bits. Inspect a handoff between rounds to follow the data '
            'and work ions from one block into the next. Lean checks composition across all '
            '2<sup>192</sup> signed outcomes. Native statevector simulation replays the displayed branch.</p>'
            '<div class="tw"><table><thead><tr><th>Racetrack outputs</th><th>Peak pairs in preparation</th>'
            '<th>Seed 2 playback</th><th>Median over 64 runs</th><th>Bound with 5 ms per pair</th><th>Replay files</th></tr></thead>'
            '<tbody>' + ''.join(rows) + '</tbody></table></div>'
            f'<p>The two-port schedule finishes earlier in {wins} of 64 matched trials (seeds 0–63). '
            'Each trial gives both machines the same 64 Bell preparation times and feedback bits. '
            f'{over_limit} trials contain at least one preparation above the 5 ms assumption for the timing bound.</p>'
            '<p>After the first return to the entry sites, each ion has the same heat ceiling at the end '
            'of the next round. Lean proves the gate-entry heat budget for any positive number of '
            'returning rounds followed by the final block, over all signed readouts and finite Bell service times.</p>'
            '<details><summary>How many source partitions fit this circuit?</summary>'
            '<p>The single-round library has six source blocks. Each round can be partitioned four ways. '
            f'An independent count on the {len(proof["windows"])} matching windows finds {counts[-1]:,} '
            'partitions across 32 rounds. Lean determines which blocks can participate with each reservation. '
            'That library uses S2 or S2 and S6. The native runs above compile a repeating three-gate block '
            'on S2 or S4 and S6. Each native join checks the physical ion positions for all feedback outcomes.</p>'
            f'<p><a href="fanout-32-rounds.qasm" download>96-gate circuit</a> · '
            f'<a href="{REPEATED_LIBRARY_PROOF}" download>Lean source-block proof</a> · '
            '<a href="fanout-registers.json" download>Single-round library</a></p>'
            '<pre>python -m qccd.distributed reuse-native-registers fanout-32-rounds.qasm '
            'fanout-registers.json --proof-out repeated-proof.zip</pre></details>')


def register_family_section(folder, cases):
    source, machine = fanout_register_inputs()
    plan = plan_native_registers(source, machine, 64, seed=2)
    families, = plan["windowSearch"]["registerFamilies"]
    reservations = {tuple(map(tuple, reservation)) for reservation in families["reservations"]}
    costs = []
    reference = None
    for slug, ports in REGISTER_DESIGNS.items():
        case = cases[slug]
        chosen = [ports, [0], [0]]
        actual = tuple((owner, slot) for owner, row in enumerate(chosen) for slot in row)
        if actual not in reservations:
            raise ValueError("published hardware uses a reservation absent from the source partitions")
        reservations.remove(actual)
        histories = (case["attempts"], case["signs"])
        if (case["source"] != source or case["machine"] != dict(machine, reservedWorkPorts=chosen)
                or case["exhaustive"]["branches"] != 64 or case["exhaustive"]["minimumProcessFidelity"] < 1 - 1e-10
                or reference is not None and histories != reference):
            raise ValueError("fanout register comparison needs matched, fully simulated native controllers")
        reference = histories
        sites = ", ".join(case["ports"]["portAllocations"][0]["parkedSites"])
        costs.append(f'<tr><th scope="row"><a href="designs/{slug}/">Play {sites}</a></th>'
                     f'<td>{case["physical"]}</td><td>{case["peak"]}</td><td>{case["elapsed"]/1e6:.3f} ms</td>'
                     f'<td>{case["worst"]/1e6:.3f} ms</td><td><a href="{slug}.zip" download>Reproduce</a></td></tr>')
    if reservations:
        raise ValueError("missing simulated source partition reservation")
    proof = prove_compiled_controllers(source, [folder / f"{slug}.zip" for slug in REGISTER_DESIGNS], folder / REGISTER_PROOF)
    if (proof["costs"] != [cases[slug]["worst"] for slug in REGISTER_DESIGNS]
            or [row["signedBranches"] for row in proof["controllers"]] != [cases[slug]["signed"] for slug in REGISTER_DESIGNS]):
        raise ValueError("installed controller proof differs from the simulated fanout designs")
    (folder / "fanout-open.machine.json").write_bytes(run_bytes(machine))
    (folder / "factory-fanout.qasm").write_text(source, encoding="utf-8")
    (folder / "fanout-registers.json").write_bytes(run_bytes(plan))
    return ('<details id="fanout-registers"><summary>Can the circuit reuse a factory output?</summary>'
            '<p>With no ports initially reserved, the compiler finds two ways to supply the fanout. '
            'Splitting it into separate deliveries lets the racetrack reuse S2. Preparing both pairs '
            'at once also needs S6. The leaf chains use C3 in both cases. Lean checks the exact set '
            f'of reservations across partitions of the {families["windows"]} admitted source windows.</p>'
            '<p>The compiler then builds a controller for each reservation with the same signed-program budget. '
            'Both joint players use the same sampled heralds and readouts. A native statevector simulation '
            'checked all 64 signed outcomes of each controller.</p>'
            '<div class="tw"><table><thead><tr><th>Racetrack outputs</th><th>Data and work ions</th>'
            '<th>Peak pairs in preparation</th><th>Seed 2 playback</th><th>Bound with 5 ms per pair</th>'
            '<th>Replay files</th></tr></thead><tbody>' + ''.join(costs) + '</tbody></table></div>'
            '<p><a href="factory-fanout.qasm" download>Circuit</a> · <a href="fanout-open.machine.json" download>'
            'Unreserved machine</a> · <a href="fanout-registers.json" download>Register plan and Lean inputs</a> · '
            f'<a href="{REGISTER_PROOF}" download>Lean proof for both installed controllers</a></p>'
            '<pre>python -m qccd.distributed check-native-registers fanout-registers.json '
            '--source factory-fanout.qasm --machine fanout-open.machine.json</pre>'
            + register_library_section(folder, plan) + '</details>')


def fanout_comparison(folder):
    examples = Path(__file__).resolve().parents[2] / "examples" / "distributed"
    archive = Path(copyfile(ASSETS / f"{FANOUT_COMPARISON}.zip", folder / f"{FANOUT_COMPARISON}.zip"))
    proof = folder / f"{FANOUT_COMPARISON}-proof.zip"
    with ZipFile(archive) as z:
        for index, (slug, _) in enumerate(PORT_DESIGNS):
            if z.read(f"designs/{index}.zip") != (folder / f"{slug}.zip").read_bytes():
                raise ValueError("the port comparison differs from the playable controllers")
    result = check_codesign(archive, source_file=examples / "factory-fanout.qasm",
                            machines=[examples / f"{slug}.machine.json" for slug, _ in PORT_DESIGNS],
                            portfolio_proof=proof)
    return fanout_proof_section(result)


def relay_portfolio(folder):
    source = Path(__file__).resolve().parents[2] / "examples" / "distributed" / f"{RELAY_PARALLEL}.qasm"
    proof = prove_compiled_controllers(source.read_text(encoding="utf-8"),
                                       [folder / f"{slug}.zip" for slug in (RELAY_PARALLEL, RELAY_PLACED)],
                                       folder / RELAY_PROOF)
    return relay_proof_section(proof)


def relay_proof_section(proof):
    routed, placed = proof["controllers"]
    if proof["selectedInput"] != 1 or placed["signedBranches"] != 64 or routed["signedBranches"] != 32768:
        raise ValueError("the verified relay controllers differ from the published placements")
    return ('<details id="relay-portfolio"><summary>Verify both placements against the original circuit</summary>'
            '<p>The original placement routes a CNOT through a relay. The optimized placement uses two '
            'direct links. Lean checks both sets of native pulse programs against the four-qubit source '
            'before relay expansion, including the source T gate. The two checks cover '
            f'{routed["signedBranches"]:,} and {placed["signedBranches"]} signed outcomes respectively. '
            'With 5 ms allowed per pair, the completion bounds are '
            f'{proof["costs"][0]/1e6:.3f} ms and {proof["costs"][1]/1e6:.3f} ms.</p>'
            f'<p><a href="{RELAY_PROOF}" download>Download the complete relay comparison proof</a>.</p>'
            f'<pre>python -m zipfile -e {RELAY_PROOF} proof\n'
            'python proof/replay.py /path/to/QCCDCert</pre>'
            '<p>To build the proof again from the two native archives, run</p>'
            f'<pre>python -m qccd.distributed prove-compiled-controllers proof/input.qasm '
            f'{RELAY_PARALLEL}.zip {RELAY_PLACED}.zip --out comparison-proof.zip</pre></details>')


def fanout_proof_section(result):
    proof = result["controllerPortfolio"]
    if (proof["selectedInput"] != 1 or proof["costs"] != [r["worstNs"] for r in result["designs"]]
            or proof["costs"][1] >= proof["costs"][0] or result["proof"]["bellBoundNs"] != BELL_BOUND_NS
            or [r["signedBranches"] for r in proof["controllers"]] != [64, 64]):
        raise ValueError("the proved port selection differs from the two compiled fanout controllers")
    arms = [r["installedArms"] for r in proof["controllers"]]
    return ('<details id="fanout-portfolio"><summary>Verify the pulse programs on both port assignments</summary>'
            f'<p>Lean checks the input circuit against {arms[0]} installed pulse arms on the shared lane '
            f'and {arms[1]} on the independent lanes. Both controllers implement the same quantum channel '
            'across all 64 signed outcomes. With each Bell pair ready within 5 ms, the compiler selects '
            f'the independent lanes with a bound of {proof["costs"][1]/1e6:.3f} ms. The shared lane has '
            f'a bound of {proof["costs"][0]/1e6:.3f} ms.</p>'
            f'<p><a href="{FANOUT_COMPARISON}-proof.zip" download>Download the complete Lean proof</a> · '
            f'<a href="{FANOUT_COMPARISON}.zip" download>Download both controllers and the selection</a></p>'
            f'<pre>python -m zipfile -e {FANOUT_COMPARISON}-proof.zip proof\n'
            'python proof/replay.py /path/to/QCCDCert</pre></details>')


def relay_section(folder, case, placed):
    if (case["physical"], case["peak"], case["signed"], case["above_bound"]) != (10, 2, 32768, 1):
        raise ValueError("the relay example must replay both simultaneous preparations on ten physical ions")
    proof = placed["relay_cost"]
    if (case["source"] != placed["source"] or case["relay_cost"]["scheduledPairs"] != 5
            or proof["scheduledPairs"] != 2 or not proof["allHomes"]["attained"]
            or placed["peak"] != 2 or placed["exhaustive"]["branches"] != 64
            or placed["exhaustive"]["minimumProcessFidelity"] < 1-1e-10):
        raise ValueError("five-QCCD native placement comparison differs from its verified schedules")
    medians = {}
    for slug in (RELAY_PARALLEL, RELAY_PLACED):
        with ZipFile(folder / f"{slug}.zip") as z:
            program = json.loads(z.read("sequence.json"))
            receipt = json.loads(z.read("receipt.json"))
        medians[slug] = median(sample_clock(program, receipt, seed)["elapsedNs"] for seed in range(64))
    rows = ''.join(f'<tr><td><a href="designs/{slug}/">{label}</a></td>'
                   f'<td>{", ".join(map(str,r["machine"]["homes"]))}</td>'
                   f'<td>{r["relay_cost"]["scheduledPairs"]}</td><td>{r["signed"]:,}</td>'
                   f'<td>{r["elapsed"]/1e6:.3f} ms</td><td>{medians[slug]/1e6:.3f} ms</td>'
                   f'<td>{r["worst"]/1e6:.3f} ms</td></tr>'
                   for slug,label,r in ((RELAY_PARALLEL,"Original homes",case),(RELAY_PLACED,"Optimized homes",placed)))
    return (f'<h2 id="relay-parallel"><a href="designs/{RELAY_PARALLEL}/">A relay and a simultaneous remote gate</a></h2>'
            '<p>The five modules share one Design canvas. The T-junction has two preparation lanes, the docked ring '
            'has one, and the first racetrack has three. The chain and the second racetrack each have one lane. '
            'Both placements below use this hardware.</p>'
            '<p>QCCD 0 reaches QCCD 2 through the docked ring on QCCD 1. On a separate link, '
            'QCCDs 3 and 4 prepare a Bell pair for their own CNOT. Play all five modules together, '
            'or select an ion to follow its preparation, shuttle and gate.</p>'
            f'<p>The compiler uses {case["blocks"]} blocks. The simulation finishes in '
            f'{case["elapsed"]/1e6:.3f} ms for factory seed {FACTORY_SEED}. '
            f'Lean checks all {case["signed"]:,} signed outcomes. Its {case["worst"]/1e6:.3f} ms worst-case bound '
            'assumes each pair is ready within 5 ms. One sampled preparation exceeded that limit.</p>'
            f'<p><a href="{RELAY_PARALLEL}.zip" download>Reproduce the five-QCCD design</a>. '
            'Recompile the same machine with <code>--block-limit 8</code> to allow one remote request per block.</p>'
            '<h3>Place qubit 1 next to qubit 0</h3>'
            '<p>Placing qubit 1 on QCCD 1 gives both CNOTs a direct optical link. '
            'The native clock overlaps the two Bell preparations. QCCD 2 stays on the Design page with no data gates. '
            'Lean checks the factory instruction for each routed job on every signed path. Two accepted pairs '
            'is the minimum over all static placements and four-sweep routes on these five QCCDs.</p>'
            '<div class="tw"><table><thead><tr><th>Play the design</th><th>Homes of q0, q1, q2, q3</th>'
            '<th>Bell pairs</th><th>Signed outcomes covered</th><th>Simulated completion, seed 17</th>'
            '<th>Median completion, seeds 0–63</th><th>Worst completion with 5 ms per pair</th>'
            f'</tr></thead><tbody>{rows}</tbody></table></div>'
            f'<p>All 64 signed paths of the optimized controller also passed a native statevector simulation. '
            f'<a href="{RELAY_PLACED}.zip" download>Download the input machine, placement run and native controller</a>.</p>'
            '<details><summary>Reproduce the factory checks for both placements</summary>'
            f'<pre>python -m zipfile -e {RELAY_PARALLEL}.zip original\n'
            'python -m qccd.distributed compile-circuit original/input.qasm original/machine.json '
            '--seed 2 --out original-run.json\n'
            f'python -m qccd.distributed check-native-sequence {RELAY_PARALLEL}.zip '
            '--relay-run original-run.json --factory-seed 17\n'
            f'python -m qccd.distributed check-native-sequence {RELAY_PLACED}.zip '
            '--factory-seed 17 --simulate-all 64</pre></details>')


def hardware_selection(folder):
    archive = Path(copyfile(ASSETS / CODESIGN, folder / CODESIGN))
    report = check_codesign(archive)
    published = {f"{slug}.zip": (slug, title) for slug, _, title in DESIGNS}
    names = [row["name"] for row in report["designs"]]
    with ZipFile(archive) as saved:
        if sorted(names) != sorted(published) or report["proof"]["bellBoundNs"] != BELL_BOUND_NS:
            raise ValueError("comparison differs from the published hardware choices or service bound")
        for i, name in enumerate(names):
            if saved.read(f"designs/{i}.zip") != (folder / name).read_bytes():
                raise ValueError(f"hardware comparison uses a different controller for {name}")
    slug, title = published[names[report["selected"]]]
    return ('<h2 id="native-floorplan-selection">Which floorplan finishes sooner in the worst case?</h2>'
            f'<p>For the five remote CNOTs, the compiler selects <a href="designs/{slug}/">{title}</a>. '
            f'Its worst completion time is {report["worstNs"]/1e6:.3f} ms when every Bell pair is ready '
            f'within {BELL_BOUND_NS/1e6:g} ms. This includes time for the work ions to return. '
            'Lean prices the native instructions for every signed outcome on each candidate and checks '
            'the choice across the installed controller libraries.</p>'
            f'<p><a href="{CODESIGN}" download>Download both machines, compiled controllers and selection proof</a>. '
            'Recheck the comparison, extract the selected controller, and open its Design.</p>'
            f'<pre>python -m qccd.distributed check-native-codesign {CODESIGN} --selected-out winner.zip\n'
            f'python -m qccd.distributed check-native-sequence winner.zip --factory-seed {FACTORY_SEED} '
            '--design design.html</pre>')


def register_demo(folder, put):
    case = render_case(folder, put, PHASE_GHZ)
    if (case["blocks"], case["physical"], case["signed"], case["reserved"]) != (2, 6, 64, [[0], [0], [0]]):
        raise ValueError("the phase-GHZ example requires two linked blocks on six persistent ions")
    return (f'<h2 id="persistent-register"><a href="designs/{PHASE_GHZ}/">Carry entanglement across three QCCDs</a></h2>'
            '<p>The T-junction first entangles its data ion with the docked ring. The ring applies a T gate '
            'and then entangles its ion with the racetrack. Play both remote gates on the same clock. '
            'Select a parked ion to see which module waits while the other two prepare a pair.</p>'
            f'<p>The compiler reserves one work port per QCCD. Lean verifies all {case["signed"]} signed outcomes '
            f'and carries the six ion heat budgets across the block boundary. The seed-{FACTORY_SEED} simulation '
            f'finishes in {case["elapsed"]/1e6:.3f} ms. '
            f'<a href="{PHASE_GHZ}.zip" download>Download the circuit, editable machine and native controllers</a>.</p>')
