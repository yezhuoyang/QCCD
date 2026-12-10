"""Compare three machine-generated schedules of six remote gates on shared optical channels."""
import json
from shutil import copyfile

from ..distributed.admission import certify, verification_session
from ..distributed.circuit import compile_circuit, gates_qasm, source_gates
from ..distributed.circuit_replay import check_clifford
from ..distributed.native_sequence import check_sequence, sample_clock, sequence_draws
from ..distributed.sequence_synthesis import parallel_batches, plan_native_rounds, synthesize_sequence
from ..distributed.trace_cover import matched_source_order_time
from .distributed_batch_order import checked_candidates
from .distributed_trace_cover import ASSETS, CAP, EXAMPLES

SLUG = "critical-bell-chain"
SOURCE = EXAMPLES / f"{SLUG}.qasm"
MACHINE = EXAMPLES / f"{SLUG}.machine.json"
PROGRAM, CANDIDATES, DEPTH = (f"{SLUG}{suffix}.zip" for suffix in ("", "-candidates", "-depth"))
SHARED = f"{SLUG}-one-channel.zip"
TIMES = f"{SLUG}-matched-times.json"
RING = "ring32-rounds.zip"
RING_RUN = "ring32-circuit-run.json"
HISTORIES = 8**6


def scale_example(folder, template):
    count = 32
    machine = dict(template, homes=list(range(count)), capacity=[1]*count)
    for field in ("endpoints", "slots", "factoryLanes", "reservedWorkPorts"):
        rows = template[field]
        machine[field] = [rows[i % len(rows)] for i in range(count)]
    edges = [(i, (i + 1) % count) for i in range(count)]
    machine["links"] = [dict(a=min(a, b), b=max(a, b), channel=a) for a, b in edges]
    gates = [dict(name="CX", wires=list(edges[i])) for layer in range(32) for i in range(layer % 2, count, 2)]
    source = gates_qasm(count, gates)
    proof = plan_native_rounds(source, machine, 64, proof_out=folder / RING)
    run = compile_circuit(source, machine, seed=17)
    if run["status"] != "completed":
        raise ValueError("the 32-module network did not finish its factory requests")
    clock = certify(run, circuit=True)
    signed = check_clifford(run, all_bell_signs=True)
    endpoints = sum(len(a.get("portAssignments", [])) for a in proof["resourceUsage"])
    if (proof["bellDepth"] != 32 or proof["proposedBellLayers"] != 256 or not proof["minimumLayersAttained"]
            or endpoints != 2 * len(gates)
            or clock["gates"] != len(gates) or clock["makespanNs"] != max(j["endNs"] for j in run["jobs"])
            or signed["choiStabilizers"] != 64 or signed["signedBranches"] != 2**1536):
        raise ValueError("wide ring differs from its certified capacity or signed Clifford simulation")
    (folder / RING_RUN).write_text(json.dumps(run, separators=(",", ":")), encoding="utf-8")
    return ('<details><summary>Reproduce the 32-QCCD scheduling and simulation checks</summary>'
            '<p>On an optical ring of 32 heterogeneous QCCDs, the input applies 512 CNOTs in alternating '
            'layers. The wires require 32 remote-gate layers. At a limit of 64 signed programs per block, '
            'at most two requests fit in a round. The scheduler attains the resulting 256-round minimum '
            'and assigns a physical port at both ends of all 512 requests. '
            'A separate network-level Clifford simulation checks the original circuit on reference-entangled '
            f'inputs across all 512 Bell signs and 1,024 gate readouts. The verified seed-17 network schedule '
            f'finishes at {clock["makespanNs"]/1e6:.6f} ms.</p>'
            f'<p><a download href="{RING}">Machine, QASM and round proof</a> · '
            f'<a download href="{RING_RUN}">Simulated network schedule</a></p>'
            f'<pre>python -m zipfile -e {RING} ring\npython ring/replay.py PATH_TO_BUILT_QCCDCERT\n'
            'python -m qccd.distributed plan-native-rounds ring/input.qasm ring/machine.json --block-limit 64\n'
            f'python -m qccd.distributed check-circuit {RING_RUN} --stabilizers --all-bell-signs</pre></details>')


@verification_session()
def refresh():
    synthesize_sequence(SOURCE.read_text(encoding="utf-8"), json.loads(MACHINE.read_bytes()), ASSETS / PROGRAM,
                        64, bell_bound_ns=CAP, commute_independent=True, portfolio_proof=ASSETS / CANDIDATES)


def render(folder, put):
    archive = copyfile(ASSETS / PROGRAM, folder / PROGRAM)
    source = copyfile(SOURCE, folder / SOURCE.name)
    machine = copyfile(MACHINE, folder / MACHINE.name)
    rel = f"distributed/designs/{SLUG}/index.html"
    page = folder.parent / rel
    page.parent.mkdir(parents=True, exist_ok=True)
    result = check_sequence(archive, source_file=source, original_machine=machine, design=page,
                            factory_seed=17, simulate_all=HISTORIES,
                            design_title="Six remote gates on three shared optical channels",
                            archive_href=f"../../{PROGRAM}",
                            related_designs=[("Compare early and late Bell preparation", "../relay-batch-order/")])
    put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
    return result


@verification_session()
def describe(folder, result, *, verified_ranking=None):
    winner, inputs, ranked = checked_candidates(folder / PROGRAM, copyfile(ASSETS / CANDIDATES, folder / CANDIDATES),
                                                SOURCE, MACHINE, verified_ranking)
    machine, source = json.loads(MACHINE.read_bytes()), SOURCE.read_text(encoding="utf-8")
    depth = plan_native_rounds(source, machine, proof_out=folder / DEPTH)
    shared = dict(machine, links=[dict(edge, channel=0) for edge in machine["links"]])
    serial = plan_native_rounds(source, shared, proof_out=folder / SHARED)
    gates = source_gates(source)[1]
    rounds = {mode: len(parallel_batches(gates, machine, 64, late=mode == "late")) for mode in ("early", "late")}
    rounds["critical"] = depth["proposedBellLayers"]
    if (rounds != {"early": 5, "late": 5, "critical": 4} or depth["bellDepth"] != rounds["critical"]
            or not depth["minimumLayersAttained"] or not serial["minimumLayersAttained"]
            or depth["resourceLowerBound"] != 3 or serial["resourceLowerBound"] != 6
            or serial["bellDepth"] != depth["bellDepth"] or serial["proposedBellLayers"] != 6
            or result["worstBlockSumNs"] != ranked["worstNs"] or result["remoteCalls"] != len(gates)
            or result["exhaustiveSimulation"]["branches"] != HISTORIES
            or result["exhaustiveSimulation"]["minimumProcessFidelity"] < 1 - 1e-10):
        raise ValueError("shared-channel example differs from its verified rounds or statevector replay")
    candidates = {}
    for row, bound in zip(inputs, ranked["costs"], strict=True):
        program = row["program"]
        mode = program["synthesis"].get("batchOrder", "early")
        if mode not in candidates or bound < candidates[mode][0]:
            candidates[mode] = bound, program
    selected = winner["synthesis"].get("batchOrder", "early")
    if set(candidates) != set(rounds):
        raise ValueError("the native comparison must include all three executable scheduling policies")
    trials = []
    for seed in range(32):
        draws = sequence_draws(winner, seed)
        elapsed = {mode: matched_source_order_time(winner, program["order"], *draws, comparison=program)
                   for mode, (_, program) in candidates.items()}
        if any(ns is None for ns in elapsed.values()) or elapsed[selected] != sample_clock(winner, result, seed)["elapsedNs"]:
            raise ValueError("shared-channel example could not match its physical Bell requests")
        trials.append(dict(seed=seed, elapsedNs=elapsed))
    (folder / TIMES).write_text(json.dumps(trials, indent=2) + "\n", encoding="utf-8")
    table = []
    for mode, layers in rounds.items():
        bound, program = candidates[mode]
        fastest = sum(row["elapsedNs"][mode] == min(row["elapsedNs"].values()) for row in trials)
        elapsed = trials[17]["elapsedNs"][mode]
        table.append(f'<tr><th scope="row">{mode.capitalize()}</th><td>{layers}</td><td>{len(program["order"])}</td>'
                     f'<td>{bound/1e6:.3f} ms</td><td>{elapsed/1e6:.6f} ms</td><td>{fastest}/32</td></tr>')
    if trials[17]["elapsedNs"][selected] != result["replay"]["elapsedNs"]:
        raise ValueError("seed 17 differs from the Design playback clock")
    return (f'<h3 id="{SLUG}"><a href="designs/{SLUG}/">Which Bell request should start first?</a></h3>'
            '<p>Run six remote CNOTs on a T-junction, docked ring, two racetracks and a chain. '
            'The comparison reserves one work port on each module. Two pairs of optical links share channels. '
            'Prioritizing the longest remaining chain of remote gates '
            'fits the circuit into four proposed rounds, the minimum imposed by its wire dependencies. '
            'Assigning all five links to one optical channel raises the verified resource bound to six rounds. '
            'The native compiler then prices the executable blocks, including shuttles, factory waits and readouts.</p>'
            '<div class="tw"><table><thead><tr><th scope="col">Priority</th><th scope="col">Proposed rounds</th>'
            '<th scope="col">Native blocks</th><th scope="col">Bound at 5 ms per request</th>'
            '<th scope="col">Simulated time, seed 17</th><th scope="col">Fastest, including ties</th>'
            '</tr></thead><tbody>' + ''.join(table) +
            f'</tbody></table></div><p>The player runs the selected {selected} schedule. The 32 trials give each '
            'physical request the same factory waits and readouts across schedules. Statevector replay checked '
            f'all {HISTORIES:,} signed feedback histories against the original circuit.</p>'
            '<details><summary>Reproduce the three scheduling policies</summary><p>'
            f'<a download href="{SOURCE.name}">Circuit</a> · <a download href="{MACHINE.name}">Machine</a> · '
            f'<a download href="{PROGRAM}">Selected program</a> · <a download href="{CANDIDATES}">Native comparison</a> · '
            f'<a download href="{DEPTH}">Three-channel round proof</a> · '
            f'<a download href="{SHARED}">Single-channel machine and round proof</a> · '
            f'<a download href="{TIMES}">32 matched native timing trials</a></p>'
            f'<pre>python -m qccd.distributed compile-native-sequence {SOURCE.name} --machine {MACHINE.name} '
            f'--commute-independent --block-limit 64 --bell-bound-ns {CAP} --out program.zip --portfolio-proof candidates.zip\n'
            f'python -m qccd.distributed check-native-sequence program.zip --source {SOURCE.name} --machine {MACHINE.name} '
            f'--factory-seed 17 --simulate-all {HISTORIES} --design design.html\n'
            f'python -m qccd.distributed plan-native-rounds {SOURCE.name} {MACHINE.name} --proof-out rounds.zip\n'
            'python -m zipfile -e rounds.zip depth\npython depth/replay.py PATH_TO_BUILT_QCCDCERT</pre></details>'
            + scale_example(folder, machine))


def catalog(folder, put):
    return describe(folder, render(folder, put))
