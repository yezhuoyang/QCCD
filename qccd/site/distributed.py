"""Build the distributed simulation demonstration from replayable records.

Refresh the checked-in consumer targets with `python -m qccd.site.distributed`.
The ordinary website build only needs Python and the saved targets.
"""
from __future__ import annotations

import hashlib
import html
import json
import math
from fractions import Fraction
from itertools import combinations
from pathlib import Path
from statistics import fmean, median
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from ..cost import corrected_model
from ..distributed.admission import BRIDGE_CONNECTIVITY, certify, checker_hash, run_bytes
from ..distributed.blocks import (
    BLOCK_ARCHIVE,
    bind_calls,
    block_run,
    composition,
    load_blocks,
    outcome,
    simulate_blocks,
)
from ..distributed.check import check, native_branch
from ..distributed.boundary_replay import simulate_boundaries, simulate_network
from ..distributed.chain_swaps import RECORD, add_record, played, swap_record, with_swaps
from ..distributed.circuit import compile_circuit
from ..distributed.circuit_replay import check_clifford, simulate_output
from ..distributed.continuous import (
    certify_endpoints,
    certify_network,
    certify_output,
    compile_targets,
    endpoint_clock,
    feedback_schedule,
    render_modules,
    render_timed_modules,
    replay_sweep_cache,
    replay_targets,
    study_native,
    sweep_readouts,
)
from ..distributed.factory import factory_certificate, study
from ..distributed.handoff import DEFAULT_FLIGHT_NS, GATE, STORE, witness
from ..distributed.heralds import compile_bank, factory_trials as herald_trials, read_bank
from ..distributed.local import (
    architecture,
    compile_local,
    local_sources,
    prepare_consumer,
    render_consumer,
)
from ..distributed.online import read_study as read_online_study, retry_study, sample_online, save_study, target_bank
from ..distributed.pipeline import pipeline
from ..distributed.placement import certify_placement
from ..distributed.protocol import simulate
from ..distributed.shared_clock import (
    check_retry_timings, factory_trials, read_study as read_clock_study, thermal_replay, write_study as write_clock_study,
)

CACHE = Path(__file__).parent / "compiled" / "distributed-cnot.json"
CIRCUITS = CACHE.parent / "distributed"
EXAMPLES = {"ghz": "Three-module GHZ", "contention": "Five modules sharing an optical channel",
            "ghz32": "32-module GHZ tree"}


def example(name, seed=1):
    if name == "ghz32":
        links = [{"a": q, "b": q + stride, "channel": q % 4}
                 for stride in (1, 2, 4, 8, 16) for q in range(stride)]
        machine = {"homes": list(range(32)), "capacity": [1]*32, "slots": [2]*32, "links": links,
                   "singleNs": 10_000, "localCxNs": 550_000, "remoteCxNs": 1_602_000}
        lines = ["OPENQASM 2.0;", 'include "qelib1.inc";', "qreg q[32];", "h q[0];"]
        source = "\n".join(lines + [f'cx q[{e["a"]}],q[{e["b"]}];' for e in links]) + "\n"
    else:
        source = (CIRCUITS / f"{name}.qasm").read_text(encoding="utf-8")
        machine = json.loads((CIRCUITS / f"{name}.machine.json").read_bytes())
    return compile_circuit(source, machine, seed=seed)


def wide_feedback_run():
    width = 16
    lines = ["OPENQASM 2.0;", 'include "qelib1.inc";', f"qreg q[{width}];",
             *(f"h q[{q}];" for q in range(width-1)), f"cx q[0],q[{width-1}];"]
    machine = {"homes": list(range(width)), "capacity": [1]*width, "slots": [1]*width,
               "links": [{"a": 0, "b": width-1, "channel": 0}], "singleNs": 10_000,
               "localCxNs": 550_000, "remoteCxNs": 1_602_000}
    return compile_circuit("\n".join(lines) + "\n", machine)


def refresh_feedback_designs():
    from ..distributed.local_feedback import replay_bank, write_bank
    from ..distributed.policy_selection import select_policies
    from .distributed_designs import COMPARED_CONTROLLERS, POLICY_DESIGNS, SERVICE_NS

    inputs = Path(__file__).resolve().parents[2] / "examples" / "distributed"
    for slug, _, bits in POLICY_DESIGNS:
        source = COMPARED_CONTROLLERS[0] if slug in COMPARED_CONTROLLERS else slug
        run = compile_circuit((inputs / f"{source}.qasm").read_text(encoding="utf-8"),
                              json.loads((inputs / f"{slug}.machine.json").read_bytes()), seed=2)
        bank = CIRCUITS / f"{slug}.zip"
        write_bank(run, bank, limit=8)
        result = replay_bank(bank, bits, statevector=True, policy_limit=2 ** len(bits), schedule_heat=True)
        (CIRCUITS / f"{slug}.json").write_bytes(run_bytes(result))
    result = select_policies([CIRCUITS / f"{s}.zip" for s in COMPARED_CONTROLLERS],
                             SERVICE_NS, limit=8, statevector=True)
    (CIRCUITS / "feedback-selection.json").write_bytes(run_bytes(result))


def refresh():
    (CIRCUITS / "factory-proof.json").write_bytes(run_bytes(factory_certificate()))
    source = (CACHE.parent / "cx" / "circuit.qasm").read_text(encoding="utf-8")
    run = simulate(source, seed=1, limit=20)
    admission = certify(run)
    with TemporaryDirectory() as scratch:
        folder = Path(scratch)
        compile_local(run, folder)
        clock = json.loads((folder / "shared-clock.json").read_text(encoding="utf-8"))
        endpoints = json.loads((folder / "endpoints.json").read_text(encoding="utf-8"))
    CACHE.write_text(json.dumps({"run": run, "admission": admission, "endpoints": endpoints, "clock": clock},
                                indent=1) + "\n", encoding="utf-8")
    receipts = {name: certify(example(name), circuit=True) for name in EXAMPLES}
    (CIRCUITS / "certificates.json").write_text(json.dumps(receipts, indent=2) + "\n", encoding="utf-8")
    run = example("ghz")
    with TemporaryDirectory() as scratch:
        targets = compile_targets(run, scratch)
    results, prepared = study_native(run, targets)
    exact = certify_output(run, targets, results, prepared)
    record = {"targets": targets, "receipts": {k: v["receipt"] for k, v in results.items()},
              "exact": exact["receipt"]}
    (CIRCUITS / "ghz-native.json").write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8")
    with TemporaryDirectory() as scratch:
        sweep = sweep_readouts(run, scratch, archive=CIRCUITS / "ghz-native-readouts.zip")
    (CIRCUITS / "ghz-native-readouts.json").write_text(json.dumps(sweep, indent=1) + "\n", encoding="utf-8")
    for seed in (1, 2):
        with TemporaryDirectory() as scratch:
            sweep_readouts(example("t-link", seed), scratch, limit=4, archive=CIRCUITS / f"t-link-seed{seed}.zip")
    for design in ("chain-grid", "ring-racetrack"):
        with TemporaryDirectory() as scratch:
            sweep_readouts(floorplan_run(design), scratch, limit=4, archive=CIRCUITS / f"{design}.zip")
    compile_bank(chain_grid_run(), CIRCUITS / "chain-grid-heralds.zip", cap=2, limit=16)
    link_bank = CIRCUITS / "ghz-heralds.zip"
    compile_bank(example("ghz"), link_bank, cap=2, limit=256)
    refresh_factory_lanes()
    refresh_factory_lanes("mixed-ghz")
    refresh_factory_lanes("star-ghz")
    refresh_factory_lanes("compact-star")
    refresh_factory_lanes("junction-star")
    from .distributed_h_tree import refresh as refresh_h_tree
    refresh_h_tree()
    from .distributed_port_dispatch import refresh as refresh_port_dispatch
    refresh_port_dispatch()
    from .distributed_two_hubs import refresh as refresh_two_hubs
    refresh_two_hubs()
    from .distributed_wheel import refresh as refresh_wheel
    refresh_wheel()
    from .distributed_diamond import refresh as refresh_diamond
    refresh_diamond()
    from .distributed_accumulator import refresh as refresh_accumulator
    refresh_accumulator()
    from .distributed_ghz_floorplans import refresh as refresh_ghz_floorplans
    refresh_ghz_floorplans()
    from .distributed_dual_loop import refresh as refresh_dual_loop
    refresh_dual_loop()
    from .distributed_pentagon import refresh as refresh_pentagon
    refresh_pentagon()
    from .distributed_triangle import refresh as refresh_triangle
    refresh_triangle()
    from .distributed_pair_placement import refresh as refresh_pair_placement
    refresh_pair_placement()
    from .distributed_parity import refresh as refresh_parity
    refresh_parity()
    from .distributed_cluster import refresh as refresh_cluster
    refresh_cluster()
    from .distributed_request_routes import refresh as refresh_request_routes
    refresh_request_routes()
    refresh_feedback_designs()
    from .distributed_sequence import refresh as refresh_sequences
    refresh_sequences()
    from .distributed_factory_deadline import refresh as refresh_factory_deadline
    refresh_factory_deadline()
    from .distributed_channel_program import refresh as refresh_channel_program
    refresh_channel_program()
    from .distributed_comb_eight import refresh as refresh_comb_eight
    refresh_comb_eight()
    from .distributed_block_limit import refresh as refresh_block_limit
    refresh_block_limit()
    from .distributed_native_block_seats import refresh as refresh_native_block_seats
    refresh_native_block_seats()
    from .distributed_link import refresh as refresh_link_repair
    refresh_link_repair(CIRCUITS)
    links = json.loads((CIRCUITS / "ghz-link-profile.json").read_bytes())["links"]
    from ..cert.toolchain import find
    _, result = read_bank(link_bank, find().fingerprint(), links=links, budget=3, trials=50_000, seed=2027)
    (CIRCUITS / "ghz-link-proof.json").write_bytes(run_bytes(result["design"]))
    refresh_bridge()
    with TemporaryDirectory() as scratch:
        sweep_readouts(example("bridge"), scratch, limit=256, archive=CIRCUITS / "bridge-readouts.zip")
    for policy in ("shortest", "load-aware"):
        refresh_relay_record(f"parallel-relays-{policy}", parallel_relay_run(0, policy))
    with TemporaryDirectory() as scratch:
        save_study(CIRCUITS / "ghz-online.zip", run, target_bank(run, scratch, 64))
    archive = CIRCUITS / "ghz-online.zip"
    policy, _, _ = read_online_study(archive)
    samples = [sample_online(policy, seed) for seed in range(128)]
    retry = retry_study(archive, slowest_completed_seed(samples))
    (CIRCUITS / "ghz-online-retry.json").write_bytes(run_bytes(retry))
    stopped = retry_study(archive, 2, attempt_limit=1)
    (CIRCUITS / "ghz-online-timeout.json").write_bytes(run_bytes(stopped))
    with TemporaryDirectory() as scratch:
        wide = wide_feedback_run()
        save_study(CIRCUITS / "wide-online.zip", wide, target_bank(wide, scratch, 8), limit=8)
    with TemporaryDirectory() as scratch:
        block = block_run()
        save_study(BLOCK_ARCHIVE, block, target_bank(block, scratch, 8), limit=8)
    report = composition(example("ghz32"), load_blocks(), simulate=True)
    (CIRCUITS / "ghz32-blocks.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    run = example("ghz32")
    cache = {}
    with TemporaryDirectory() as scratch:
        write_clock_study(CIRCUITS / "ghz32-clock.zip", run, compile_targets(run, scratch, cache=cache))
    _, policies, _ = read_clock_study(CIRCUITS / "ghz32-clock.zip", run)
    trials = factory_trials(policies, (example("ghz32", seed) for seed in range(32)))
    (CIRCUITS / "ghz32-retry-proof.json").write_bytes(run_bytes(check_retry_timings(policies, trials)))
    seed = slowest_prefetch_trial(trials)["seed"]
    stress = example("ghz32", seed)
    with TemporaryDirectory() as scratch:
        targets = compile_targets(stress, scratch, cache=cache)
        write_clock_study(CIRCUITS / f"ghz32-seed{seed}-clock.zip", stress, targets)
    with TemporaryDirectory() as scratch:
        cache = {}
        for name, run in channel_designs():
            targets = compile_targets(run, Path(scratch) / name, cache=cache)
            write_clock_study(CIRCUITS / f"contention-{name}-clock.zip", run, targets)
    for name, candidate in placement_designs():
        with TemporaryDirectory() as scratch:
            save_study(CIRCUITS / f"placement-{name}.zip", candidate, target_bank(candidate, scratch, 64))
        if name == "selected":
            (CIRCUITS / "placement-proof.json").write_bytes(run_bytes(certify_placement(candidate)))
    packed, chosen, search = resident_designs()
    for name, run, limit in (("resident-packed", packed, 64), ("resident-ghz", chosen, 8)):
        with TemporaryDirectory() as scratch:
            save_study(CIRCUITS / f"{name}.zip", run, target_bank(run, scratch, limit), limit=limit)
        policy, paths, _ = read_online_study(CIRCUITS / f"{name}.zip", run)
        replay = controller_run(CIRCUITS / f"{name}.zip", paths, sample_online(policy, run["seed"]))
        add_record(CIRCUITS / f"{name}.zip", swap_record(*with_swaps(*replay, clock_model="studio")))
    (CIRCUITS / "resident-placement-proof.json").write_bytes(run_bytes(certify_placement(search)))
    grover_proofs = {}
    for n, _, run in grover_designs():
        grover_proofs[str(n)] = certify(run, circuit=True)
        with TemporaryDirectory() as scratch:
            targets = compile_targets(run, scratch)
            results, prepared = study_native(run, targets)
            clock = endpoint_clock(results["route-aware"])
            record = {"targets": targets, "receipts": {k: p["receipt"] for k, p in results.items()},
                      "exact": None, "endpointClock": clock, "endpointSemantics": certify_endpoints(run, targets, clock=clock)}
            record["endpointReplay"] = simulate_boundaries(run, record["endpointSemantics"])
            record["networkSemantics"] = certify_network(run, targets, clock)
            record["networkReplay"] = simulate_network(run, record["networkSemantics"])
            with ZipFile(CIRCUITS / f"grover4-{n}-native.zip", "w", ZIP_DEFLATED) as archive:
                archive.writestr("native-programs.json", run_bytes(record))
            add_record(CIRCUITS / f"grover4-{n}-native.zip", swap_record(*with_swaps(
                run, targets, prepared, clock["nodes"], clock["starts"], clock_model="studio")))
    (CIRCUITS / "grover4-certificates.json").write_bytes(run_bytes(grover_proofs))


def placement_designs():
    source = (CIRCUITS / "parallel-pairs.qasm").read_text(encoding="utf-8")
    machine = json.loads((CIRCUITS / "parallel-pairs.machine.json").read_bytes())
    return [(name, compile_circuit(source, machine, optimize_placement=opt))
            for name, opt in (("fixed", False), ("selected", True))]


def controller_run(archive, paths, sample):
    """The run a controller makes for one sample of its factories and readouts, as it was compiled."""
    branch_id, = [i for i, path in enumerate(paths) if path["bits"] == sample["bits"]]
    if paths[branch_id]["dataReadyNs"] != sample["dataReadyNs"]:
        raise ValueError("module player clock differs from the simulated controller")
    with ZipFile(archive) as bank_zip:
        bank = json.loads(bank_zip.read("bank.json"))
        physical = json.loads(bank_zip.read("adaptive-input.json"))["cases"][branch_id]["branch"]
    targets = {m: bank["pool"][ref] for m, ref in bank["bindings"][branch_id].items()}
    clock = physical["clock"]
    branch = clock["circuit"]
    _, prepared = replay_targets(branch, targets)
    return branch, targets, prepared, clock["nodes"], physical["starts"]


def controller_players(archive, paths, sample, folder, put):
    """The players of that run, and when each of its events starts and ends."""
    run, targets, prepared, nodes, starts = controller_run(archive, paths, sample)
    with ZipFile(archive) as saved:
        prepared, nodes, starts, _ = played(saved, run, targets, prepared, nodes, starts, clock_model="studio")
    links = module_players(run, targets, prepared, folder / archive.stem, nodes, starts, put)
    return links, {n["key"]: (t, t + n["ns"]) for n, t in zip(nodes, starts, strict=True)}


def module_players(run, targets, prepared, players, nodes, starts, put):
    render_timed_modules(run, targets, prepared, players, nodes, starts)
    links = []
    for m in sorted(prepared):
        page = players / f"native-{m}.html"
        links.append(f'<a href="{players.name}/{page.name}">{m}</a>')
    return links


def resident_designs():
    chosen = example("resident-ghz")
    machine = dict(chosen["machine"])
    del machine["homes"]
    search = compile_circuit(chosen["source"], machine)
    if any(chosen[k] != search[k] for k in chosen):
        raise ValueError("automatic placement differs from the native resident example")
    packed = compile_circuit(chosen["source"], dict(machine, homes=search["placement"]["baselineHomes"]))
    return packed, chosen, search


def grover_designs():
    source = (CIRCUITS / "grover4.qasm").read_text(encoding="utf-8")
    for seats in ([5], [3, 2], [2, 2, 1]):
        n = len(seats)
        links = [{"a": a, "b": b, "channel": i} for i, (a, b) in enumerate(combinations(range(n), 2))]
        machine = {"capacity": seats, "slots": [1]*n, "links": links,
                   "singleNs": 10_000, "localCxNs": 550_000, "remoteCxNs": 1_602_000}
        yield n, machine, compile_circuit(source, machine)


def grover_probabilities(run, expected):
    _, state = simulate_output(run, reference=False)
    probabilities = [abs(state.amp.get(k, 0))**2 for k in range(16)]
    if (state.prob(4, 1) > 1e-10 or any(abs(p - (expected if k == 11 else (1-expected)/15)) > 1e-10
                                         for k, p in enumerate(probabilities))):
        raise ValueError("distributed Grover output disagrees with the search distribution")
    return probabilities


def t_link_demo(folder, put, compiler):
    archives, signs, players = [], set(), []
    for seed in (1, 2):
        run = example("t-link", seed)
        path = CIRCUITS / f"t-link-seed{seed}.zip"
        with ZipFile(path) as archive:
            summary = json.loads(archive.read("summary.json"))
            replay_sweep_cache(run, summary, path, compiler)
            remote = next(j for j in run["jobs"] if j["prep"])
            signs.add(remote["negative"])
            cases = [row["networkReplay"] for row in summary["branches"]]
            if len(cases) != 4 or any(abs(c["branchProbability"] - 0.25) > 1e-10 for c in cases):
                raise ValueError("incomplete feedback probabilities for the remote T circuit")
            if seed == 1:
                baseline = summary
                row = summary["branches"][-1]
                remote["m1"], remote["m2"] = map(bool, row["bits"])
                pool = json.loads(archive.read("module-targets.json"))
                targets = {m: pool[key] for m, key in row["moduleTargets"].items()}
                _, prepared = replay_targets(run, targets)
                nodes = json.loads(archive.read("clock-inputs.json"))["cases"][-1]["nodes"]
                starts = summary["timing"]["cases"][-1]["starts"]
                players = module_players(run, targets, prepared, folder / "t-link", nodes, starts, put)
        (folder / path.name).write_bytes(path.read_bytes())
        sign = "Negative" if remote["negative"] else "Positive"
        archives.append(f'<a href="{path.name}">{sign} Bell pair</a>')
    if signs != {False, True}:
        raise ValueError("feedback demo requires both accepted Bell signs")
    for name in ("t-link.qasm", "t-link.machine.json"):
        (folder / name).write_bytes((CIRCUITS / name).read_bytes())
    return f"""<h3 id="remote-feedback">A remote CNOT between T and T†</h3>
<p>Two modules run a five-gate circuit. For each Bell sign, Lean checks a physical program
for every combination of the two detector results. Each program implements the original
circuit on arbitrary input data and returns both work ions to zero. Lean proves that each
outcome has probability ¼ conditional on the herald. Summing the four native outputs gives
the original circuit’s output for every input with clean work ions. A separate simulation
with entangled reference ions gives process fidelity one to numerical precision for all eight runs.</p>
<p>Play the branch where both detectors read one on module {" · ".join(players)}.
Download the <a href="t-link.qasm">source</a>, <a href="t-link.machine.json">machine</a>,
and the four schedules and proofs for each herald sign. {" · ".join(archives)}.</p>
{chain_grid_demo(folder, put, compiler, baseline, nodes)}
{herald_demo(folder, compiler)}"""


def herald_demo(folder, compiler):
    path = CIRCUITS / "chain-grid-heralds.zip"
    bank, result = read_bank(path, compiler)
    if bank["sourceRun"] != chain_grid_run():
        raise ValueError("retry channel belongs to another source or layout")
    proof = result["semantics"]
    success = proof["success"][0] / proof["success"][1]
    samples = herald_trials(proof["remoteCalls"], bank["attemptLimit"], 20_000, 2027)
    (folder / path.name).write_bytes(path.read_bytes())
    return f"""<h3 id="bounded-heralds">What if the factory runs out of attempts?</h3>
<p>The chain and grid modules give their Bell factory {bank['attemptLimit']} attempts.
The bank covers success on either attempt, both Bell signs, and every gate readout.
Lean checked {len(result['branches'])} native schedules. Each count and sign has a
sampled factory duration. The existing module players above show the gate sequence.</p>
<p>Under independent fresh attempts, the successful output is the original circuit’s
output multiplied by {success:.9f}. The remaining probability is a factory timeout.
Pulse simulation gave successful probability {result['simulatedSuccess']:.9f}.
In {samples['trials']:,} independent factory simulations, {samples['completed']:,} completed
and {samples['timedOut']:,} timed out. <a href="{path.name}">Native programs and retry-channel proof</a></p>"""


def floorplan_run(design):
    machine = json.loads((CIRCUITS / f"{design}.machine.json").read_bytes())
    return compile_circuit((CIRCUITS / "t-link.qasm").read_text(encoding="utf-8"), machine, seed=1)


def chain_grid_run():
    return floorplan_run("chain-grid")


def link_design_demo(folder, compiler):
    names = ("ghz-heralds.zip", "ghz-link-profile.json", "ghz-link-proof.json")
    archive, profile, certificate = (CIRCUITS / name for name in names)
    links = json.loads(profile.read_bytes())["links"]
    saved = json.loads(certificate.read_bytes())
    bank, result = read_bank(archive, compiler, links=links, budget=3, trials=50_000, seed=2027,
                             saved_design=saved)
    if bank["sourceRun"] != example("ghz"):
        raise ValueError("optical link study belongs to another GHZ circuit")
    design = result["design"]
    if ({**design, "simulatedSuccess": 0} != {**saved, "simulatedSuccess": 0} or
            not math.isclose(design["simulatedSuccess"], saved["simulatedSuccess"], rel_tol=1e-10)):
        raise ValueError("optical design study differs from the published result")
    num, den = design["certificate"]["success"]
    samples = design["simulation"]
    for name in names:
        (folder / name).write_bytes((CIRCUITS / name).read_bytes())
    rows = []
    for link in design["selectedLinks"]:
        a, b = (Fraction(*f) for f in link["goodFractions"])
        rows.append(f"<tr><td>{link['a']} ↔ {link['b']}</td><td>{a} and {b}</td>"
                    f"<td>{a*b/2}</td><td>{link['attempts']}</td></tr>")
    return f"""<h3 id="optical-link-design">Which GHZ link should get the extra attempt?</h3>
<p>The three-module GHZ circuit needs two Bell pairs. Its factories share a worst-case budget
of {design['attemptBudget']} distillation attempts. These illustrative optical parameters determine
how often each attempt succeeds.</p>
<table><thead><tr><th>Link</th><th>Raw good fractions</th><th>Success per attempt</th>
<th>Selected attempt limit</th></tr></thead><tbody>{''.join(rows)}</tbody></table>
<p>Under independent fresh attempts, the best static allocation gives the circuit a {num}/{den}
chance of finishing. Lean checked optimality and proved that the successful native channel
implements the source circuit with that probability. All {len(result['branches'])} native feedback
programs were replayed on an input entangled with a reference. In {samples['trials']:,}
four-ion simulations, {samples['completed']:,} finished.</p>
<p><a href="{archive.name}">Native program bank</a> · <a href="{profile.name}">Optical link profile</a> ·
<a href="{certificate.name}">Lean result</a></p>
<p>Download the bank and the link profile into the same directory, then replay the study.</p>
<pre><code>python -m qccd.distributed check-heralds {archive.name} --design {profile.name} --attempt-budget 3 --trials 50000 --seed 2027</code></pre>"""


def refresh_bridge():
    run = example("bridge")
    (CIRCUITS / "bridge-path.json").write_bytes(run_bytes(certify(run, checker=BRIDGE_CONNECTIVITY)))
    refresh_relay_record("bridge", run)


def factory_lane_run(independent=True, *, design="parallel-factory"):
    source_name = "star-ghz" if design in ("star-ghz", "compact-star", "junction-star") else "ghz"
    source = (CIRCUITS / f"{source_name}.qasm").read_text(encoding="utf-8")
    if design == "parallel-factory":
        machine = json.loads((CIRCUITS / "ghz.machine.json").read_bytes())
        machine["factoryLanes"] = [[0, 0], [0, 1], [0, 0]]
    elif design in ("mixed-ghz", "star-ghz", "compact-star", "junction-star"):
        machine = json.loads((CIRCUITS / f"{design}.machine.json").read_bytes())
    else:
        raise ValueError(f"unknown factory comparison {design!r}")
    if not independent:
        machine["factoryLanes"] = [[0] * slots for slots in machine["slots"]]
    return compile_circuit(source, machine, seed=2)


def refresh_factory_lanes(design="parallel-factory"):
    run = factory_lane_run(design=design)
    with TemporaryDirectory(dir=CIRCUITS) as scratch:
        targets = compile_targets(run, scratch)
        _, prepared, graph, starts, witness = feedback_schedule(run, targets, DEFAULT_FLIGHT_NS, clock_model="device")
        clock = witness["clock"]
        if "endpoints" in run["machine"]:
            clock["clockModel"] = "device"
        proof = certify_network(run, targets, clock)
        swapped = swap_record(*with_swaps(run, targets, prepared, graph["nodes"], starts))
        archive = Path(scratch) / f"{design}.zip"
        with ZipFile(archive, "w", compression=ZIP_DEFLATED) as out:
            out.writestr("source-run.json", run_bytes(run))
            out.writestr("native-programs.json", run_bytes(dict(targets=targets, endpointClock=clock,
                                                                networkSemantics=proof)))
            if swapped is not None:
                out.writestr(RECORD, run_bytes(swapped))
        archive.replace(CIRCUITS / archive.name)


def parallel_factory_demo(folder, put, compiler, design="parallel-factory"):
    path = CIRCUITS / f"{design}.zip"
    with ZipFile(path) as archive:
        run = json.loads(archive.read("source-run.json"))
        record = json.loads(archive.read("native-programs.json"))
        swapped = json.loads(archive.read(RECORD)) if RECORD in archive.namelist() else None
    if run != factory_lane_run(design=design):
        raise ValueError("parallel factory trace differs from its machine design")
    targets = record["targets"]
    times = []
    reference = (factory_lane_run(design="star-ghz") if design == "compact-star"
                 else factory_lane_run(False, design=design))
    baseline_targets = targets
    if design == "compact-star":
        with ZipFile(CIRCUITS / "star-ghz.zip") as archive:
            if reference != json.loads(archive.read("source-run.json")):
                raise ValueError("racetrack reference differs from its archived run")
            baseline_targets = json.loads(archive.read("native-programs.json"))["targets"]
        if (reference["source"] != run["source"] or
                [j["prep"]["attempts"] for j in reference["jobs"] if j["prep"]] !=
                [j["prep"]["attempts"] for j in run["jobs"] if j["prep"]]):
            raise ValueError("star floorplans require the same circuit and factory draws")
    for branch, native in ((reference, baseline_targets), (run, targets)):
        _, prepared, graph, starts, witness = feedback_schedule(branch, native, DEFAULT_FLIGHT_NS, clock_model="device")
        prepared, nodes, starts, swaps = with_swaps(branch, native, prepared, graph["nodes"], starts)
        times.append(max(t for n, t in zip(nodes, starts, strict=True) if n["kind"] == "done"))
    if swap_record(prepared, nodes, starts, swaps) != swapped:
        raise ValueError("the archive's swaps differ from the ones its run needs")
    if "endpoints" in run["machine"]:
        witness["clock"]["clockModel"] = "device"
    if record["endpointClock"] != witness["clock"]:
        raise ValueError("parallel factory animation differs from its native clock")
    proof = certify_network(run, targets, witness["clock"], cached=record["networkSemantics"])
    if proof["qccdcert"] != compiler or not math.isclose(simulate_network(run, proof)["processFidelity"], 1):
        raise ValueError("parallel factory trace differs from the source GHZ circuit")
    (folder / path.name).write_bytes(path.read_bytes())
    (folder / f"{design}.machine.json").write_bytes(run_bytes(run["machine"]))
    module_players(run, targets, prepared, folder / design, nodes, starts, put)
    if design == "compact-star":
        return f"""<h3 id="compact-star">One GHZ circuit on two hub designs</h3>
<p>The chain hub feeds two output ports from a single preparation lane. The racetrack hub
has three ports with independent lanes. With the same seed-2 factory attempts, the data are ready
at {times[1]/1e6:.3f} ms on the chain and {times[0]/1e6:.3f} ms on the racetrack.
Both the local ion routes and the preparation schedule change between machines.</p>
<p><a href="designs/compact-star/">Play the chain hub</a> ·
<a href="designs/star-ghz/">Play the racetrack hub</a></p>"""
    title = {"parallel-factory": "Two preparations at one module",
             "mixed-ghz": "GHZ on a chain, a racetrack and a docked ring",
             "junction-star": "Two Bell preparation lanes feeding a T-junction",
             "star-ghz": "Three simultaneous Bell preparations at a racetrack hub"}[design]
    machine = run["machine"]
    lanes = max(len(set(row)) for row in machine["factoryLanes"])
    return f"""<h3 id="{design}">{title}</h3>
<p>The hub supplies a Bell pair to each neighbor on a separate optical channel.
With the same herald history and gate programs, the {len(machine["homes"])}-qubit GHZ output is ready at
{times[0]/1e6:.3f} ms with one shared preparation lane and {times[1]/1e6:.3f} ms with {lanes} independent lanes.
<a href="designs/{design}/">Play the complete machine</a>.</p>"""


def refresh_relay_record(name, run):
    with TemporaryDirectory(dir=CIRCUITS) as scratch:
        targets = compile_targets(run, scratch)
        results, _ = study_native(run, targets)
        clock = endpoint_clock(results["route-aware"])
        proof = certify_network(run, targets, clock)
        record = {"targets": targets, "endpointClock": clock, "networkSemantics": proof,
                  "networkReplay": simulate_network(run, proof),
                  "receipts": {key: result["receipt"] for key, result in results.items()}}
        path = Path(scratch) / f"{name}.zip"
        with ZipFile(path, "w", compression=ZIP_DEFLATED) as archive:
            archive.writestr("source-run.json", run_bytes(run))
            archive.writestr("native-programs.json", run_bytes(record))
        path.replace(CIRCUITS / path.name)


def relay_record(name, run, compiler):
    path = CIRCUITS / f"{name}.zip"
    with ZipFile(path) as archive:
        if run != json.loads(archive.read("source-run.json")):
            raise ValueError("relay demo source or machine changed")
        record = json.loads(archive.read("native-programs.json"))
    targets = record["targets"]
    results, prepared = study_native(run, targets, receipts=record["receipts"])
    chosen = results["route-aware"]
    clock = endpoint_clock(chosen)
    if clock != record["endpointClock"]:
        raise ValueError("relay schedule differs from its exported native clock")
    proof = certify_network(run, targets, clock, cached=record["networkSemantics"])
    simulation = simulate_network(run, proof)
    saved = record["networkReplay"]
    if (proof["qccdcert"] != compiler or simulation["readouts"] != saved["readouts"] or
            any(not math.isclose(simulation[k], saved[k], rel_tol=1e-10)
                for k in ("processFidelity", "branchProbability"))):
        raise ValueError("relay demo disagrees with the original-source pulse replay")
    return targets, prepared, chosen, clock, proof, simulation


def bridge_demo(folder, put, compiler):
    run = example("bridge")
    path_proof = json.loads((CIRCUITS / "bridge-path.json").read_bytes())
    if (path_proof["checker_sha256"] != checker_hash(BRIDGE_CONNECTIVITY) or
            path_proof["run_sha256"] != hashlib.sha256(run_bytes(run)).hexdigest() or
            path_proof["qccdcert"] != compiler):
        raise ValueError("relay path proof differs from the displayed source, checker or machine")
    targets, prepared, chosen, clock, proof, simulation = relay_record("bridge", run, compiler)
    players = module_players(run, targets, prepared, folder / "bridge", clock["nodes"], clock["starts"], put)
    for name in ("bridge.zip", "bridge.qasm", "bridge.machine.json", "bridge-path.json"):
        (folder / name).write_bytes((CIRCUITS / name).read_bytes())
    (folder / "bridge.run.json").write_bytes(run_bytes(run))
    pairs = proof["instrument"]["remoteCalls"]
    trips = proof["layoutRoutes"]["cases"][0]["roundTrips"]
    ends = {e["key"]: t + e["ns"] for e, t in zip(clock["nodes"], clock["starts"], strict=True)}
    transfers = []
    for job, record in enumerate(run["jobs"]):
        if record["prep"] is not None:
            a, b = record["gate"]["wires"]
            transfers.append(f'<tr><td>q{a} → q{b}</td><td>{len(record["prep"]["attempts"])}</td>'
                             f'<td>{ends[f"pair/{job}"]/1e6:.3f}</td><td>{ends[f"done/{job}"]/1e6:.3f}</td></tr>')
    return f"""<h3 id="indirect-cnot">A CNOT across three modules</h3>
<p>Modules 0 and 2 share no optical link. The compiler uses the data qubit on module 1
as a relay. Four neighboring CNOTs implement the original gate and restore the relay,
even when it is entangled with other data. Each neighboring gate consumes a distilled pair.</p>
<p>For any register of usable relay wires, Lean proves that every circuit in the supported
gate set has an equivalent logical implementation when each interacting pair is connected.
The certificate below checks those connections on this machine.</p>
<table><thead><tr><th>Neighboring CNOT</th><th>Factory attempts</th><th>Pair ready (ms)</th>
<th>Gate complete (ms)</th></tr></thead><tbody>{''.join(transfers)}</tbody></table>
<p>On this herald and feedback record, Lean checked {pairs} pair deliveries and {trips} ion
round trips. The data finished in {chosen['dataReadyNs']/1e6:.3f} ms. Native pulse replay on
data entangled with references gave process fidelity {simulation['processFidelity']:.9f}
and branch probability {simulation['branchProbability']:.8f} conditional on the heralds.</p>
<p>Play module {' · '.join(players)}. <a href="bridge.qasm">Original QASM</a> ·
<a href="bridge.machine.json">Machine</a> · <a href="bridge.run.json">Routed schedule</a> ·
<a href="bridge-path.json">Lean synthesis, path and gate-count certificate</a> ·
<a href="bridge.zip">Native programs and proofs</a></p>
{bridge_readouts(folder, run, compiler)}
{parallel_relay_demo(folder, put, compiler)}"""


def bridge_readouts(folder, run, compiler):
    path = CIRCUITS / "bridge-readouts.zip"
    with ZipFile(path) as archive:
        summary = json.loads(archive.read("summary.json"))
    replay_sweep_cache(run, summary, path, compiler)
    rows = summary["branches"]
    if not math.isclose(math.fsum(r["networkReplay"]["branchProbability"] for r in rows), 1.0, rel_tol=1e-10):
        raise ValueError("relay feedback probabilities do not sum to one")
    times = [r["dataReadyNs"]/1e6 for r in rows]
    (folder / path.name).write_bytes(path.read_bytes())
    return f"""<p>For the same herald history, Lean checked all {len(rows)} possible feedback
records. Their native output densities sum to the original five-gate circuit’s output on
arbitrary data and references. Simulated data completion ranged from {min(times):.3f} to
{max(times):.3f} ms across those records. <a href="{path.name}">All feedback programs,
clocks and channel proof</a></p>"""


def parallel_relay_run(seed, policy):
    source = (CIRCUITS / "parallel-relays.qasm").read_text(encoding="utf-8")
    machine = json.loads((CIRCUITS / "parallel-relays.machine.json").read_bytes())
    return compile_circuit(source, machine, seed=seed, relay_policy=policy)


def parallel_relay_trials(seeds):
    rows = []
    for seed in seeds:
        runs = [parallel_relay_run(seed, policy) for policy in ("shortest", "load-aware")]
        if any(a["prep"]["attempts"] != b["prep"]["attempts"] or
               any(a[k] != b[k] for k in ("negative", "m1", "m2"))
               for a, b in zip(runs[0]["jobs"], runs[1]["jobs"], strict=True)):
            raise ValueError("relay policies used different factory draws")
        rows.append(tuple(max(j["endNs"] for j in run["jobs"]) for run in runs))
    return rows


def parallel_relay_demo(folder, put, compiler):
    times = parallel_relay_trials(range(64))
    baseline, chosen = (fmean(column)/1e6 for column in zip(*times))
    for name in ("parallel-relays.qasm", "parallel-relays.machine.json"):
        (folder / name).write_bytes((CIRCUITS / name).read_bytes())
    rows = []
    for policy in ("shortest", "load-aware"):
        run = parallel_relay_run(0, policy)
        name = f"parallel-relays-{policy}"
        targets, prepared, selected, clock, proof, _ = relay_record(name, run, compiler)
        (folder / f"{name}.zip").write_bytes((CIRCUITS / f"{name}.zip").read_bytes())
        (folder / f"{name}.run.json").write_bytes(run_bytes(run))
        boundaries = []
        for event, start in zip(clock["nodes"], clock["starts"], strict=True):
            if event["kind"] == "factory":
                boundaries.extend(((start, 1), (start + event["ns"], -1)))
        previous = active = overlap = 0
        for time, change in sorted(boundaries):
            if active >= 2:
                overlap += time - previous
            active += change
            previous = time
        rows.append(f'<tr><td>{policy}</td><td>{selected["dataReadyNs"]/1e6:.3f}</td><td>{overlap/1e6:.3f}</td>'
                    f'<td>{proof["layoutRoutes"]["cases"][0]["roundTrips"]}</td>'
                    f'<td><a href="{name}.run.json">Schedule</a> · <a href="{name}.zip">Proofs</a></td></tr>')
        links = module_players(run, targets, prepared, folder / name, clock["nodes"], clock["starts"], put)
        if policy == "load-aware":
            players = links
    return f"""<h3 id="parallel-relays">Two independent gates competing for a relay</h3>
<p>In this six-module design the first gate uses module 4. The second can reach its
target in two links through either module 4 or module 5. The load-aware policy selects
module 5 so the factories on both paths can run concurrently. Both policies consume eight
pairs and use the same attempt history for each corresponding neighboring CNOT.</p>
<p>Across {len(times)} paired simulations the mean data-ready time was {baseline:.3f} ms
with fixed shortest-path tie breaking and {chosen:.3f} ms with load-aware ties. These
times use the logical service model.</p>
<table><thead><tr><th>Relay policy</th><th>Native data ready, seed 0 (ms)</th>
<th>Two factories active (ms)</th><th>Verified ion round trips</th><th>Download</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table>
<p>Play modules {' · '.join(players)} on the load-aware schedule.
<a href="parallel-relays.qasm">Original QASM</a> ·
<a href="parallel-relays.machine.json">Six-module machine</a></p>"""


def floorplan_comparison(design, folder, put, compiler, baseline):
    run = floorplan_run(design)
    path = CIRCUITS / f"{design}.zip"
    original = example("t-link", 1)
    if run["jobs"] != original["jobs"] or run["sourceGates"] != original["sourceGates"]:
        raise ValueError("floorplan comparison changed the logical schedule or factory history")
    with ZipFile(path) as archive:
        summary = replay_sweep_cache(run, json.loads(archive.read("summary.json")), path, compiler)
        cases = json.loads(archive.read("branch-inputs.json"))["cases"]
        pool = json.loads(archive.read("module-targets.json"))
        rows = []
        for row, ref, case in zip(summary["branches"], baseline["branches"], cases, strict=True):
            if row["bits"] != ref["bits"]:
                raise ValueError("floorplans use different detector outcomes")
            bits = "".join(map(str, row["bits"]))
            rows.append(f'<tr><td>{bits}</td><td>{ref["dataReadyNs"]/1e6:.3f}</td>'
                        f'<td>{row["dataReadyNs"]/1e6:.3f}</td></tr>')
            if bits == "11":
                targets = {m: pool[k] for m, k in row["moduleTargets"].items()}
                _, prepared = replay_targets(case["circuit"], targets)
                clock = case["clock"]
                players = module_players(case["circuit"], targets, prepared, folder / design,
                                         clock["nodes"], clock["starts"], put)
    for name in (f"{design}.zip", f"{design}.machine.json"):
        (folder / name).write_bytes((CIRCUITS / name).read_bytes())
    return rows, clock, players


def chain_grid_demo(folder, put, compiler, baseline, grid_nodes):
    rows, clock, players = floorplan_comparison("chain-grid", folder, put, compiler, baseline)
    ring_rows, _, _ = floorplan_comparison("ring-racetrack", folder, put, compiler, baseline)
    durations = [sum(n["ns"] for n in steps if n.get("module") == 0 and n["kind"] == "simd") / 1e6
                 for steps in (grid_nodes, clock["nodes"])]
    return f"""<h3 id="endpoint-layouts">Changing the control module’s floorplan</h3>
<p>The same T–CNOT–T† circuit uses the same herald history and two data ions in both designs.
The target data ion stays on a junction grid. The chain’s communication ion travels from
port C2 through storage C1 to gate C0 and returns to C2 after readout. Lean checks both
ion journeys for every feedback outcome and verifies the complete circuit channel.</p>
<table><thead><tr><th>Detector bits</th><th>Two grids (ms)</th><th>Chain and grid (ms)</th>
</tr></thead><tbody>{''.join(rows)}</tbody></table>
<p>Times show simulated data completion. For outcome 11, the control module spends
{durations[0]:.3f} ms on transport on the grid and {durations[1]:.3f} ms on the chain,
including the return trip. Play the chain (0) or grid (1) for outcome 11
using module {" · ".join(players)}. <a href="chain-grid.machine.json">Machine design</a> ·
<a href="chain-grid.zip">Programs, clocks and Lean proofs</a></p>
<h3 id="ring-racetrack">A docked ring coupled to a racetrack</h3>
<p>The control module uses a six-position ring with two external docks. Its factory connects to A3.
The target has eight sites on a closed racetrack with factory exits at S2, S4 and S6.
One preparation lane serves all three exits. This circuit requests one Bell pair and uses one exit.</p>
<table><thead><tr><th>Detector bits</th><th>Two grids (ms)</th><th>Ring and racetrack (ms)</th></tr></thead>
<tbody>{''.join(ring_rows)}</tbody></table>
<p><a href="designs/ring-racetrack/">Play the joint design</a> ·
<a href="ring-racetrack.machine.json">Machine design</a> ·
<a href="ring-racetrack.zip">Programs, clocks and Lean proofs</a></p>"""


def grover_demo(folder, put, compiler):
    receipts = json.loads((CIRCUITS / "grover4-certificates.json").read_bytes())
    expected = math.sin(7 * math.asin(1/4))**2
    rows = []
    players = []
    two_module_timing = ""
    for n, machine, run in grover_designs():
        proof = receipts[str(n)]
        if (proof["checker_sha256"] != checker_hash() or proof["qccdcert"] != compiler or
                proof["run_sha256"] != hashlib.sha256(run_bytes(run)).hexdigest()):
            raise ValueError(f"stale Grover schedule on {n} modules")
        trials = []
        for seed in range(32):
            trial = run if seed == run["seed"] else compile_circuit(run["source"], run["machine"], seed=seed)
            trials.append({"seed": seed, "makespanNs": max(j["endNs"] for j in trial["jobs"]),
                           "probabilities": grover_probabilities(trial, expected)})
        prefix = f"grover4-{n}"
        for suffix, value in (("machine", machine), ("run", run), ("certificate", proof), ("trials", trials)):
            (folder / f"{prefix}.{suffix}.json").write_bytes(run_bytes(value))
        filename = f"{prefix}-native.zip"
        with ZipFile(CIRCUITS / filename) as archive:
            record = json.loads(archive.read("native-programs.json"))
            targets = record["targets"]
            results, prepared = study_native(run, targets, receipts=record["receipts"])
            routed = results["route-aware"]
            shown, nodes, starts, swaps = played(archive, run, targets, prepared, routed["witness"]["nodes"],
                                                 routed["receipt"]["starts"], clock_model="studio")
        clock = endpoint_clock(routed)
        if clock != record["endpointClock"]:
            raise ValueError("endpoint proof uses a different physical clock from the player")
        endpoint_proof = certify_endpoints(run, targets, cached=record["endpointSemantics"], clock=clock)
        replay = simulate_boundaries(run, endpoint_proof)
        network = certify_network(run, targets, clock, cached=record["networkSemantics"])
        joint = simulate_network(run, network)
        if (replay["readouts"] != routed["simulation"]["readouts"] or
                replay["readouts"] != record["endpointReplay"]["readouts"] or
                replay["readouts"] != joint["readouts"] or replay["readouts"] != record["networkReplay"]["readouts"] or
                any(not math.isclose(replay[k], reference[k], rel_tol=1e-10, abs_tol=0.0)
                    for reference in (routed["simulation"], record["endpointReplay"], joint, record["networkReplay"])
                    for k in ("processFidelity", "branchProbability"))):
            raise ValueError("joint endpoint replay differs from the native pulse simulation")
        if endpoint_proof["wholeSource"] != (n == 1) or len(endpoint_proof["scalarModules"]) != n:
            raise ValueError("incomplete Grover endpoint proof")
        (folder / f"{prefix}.endpoints.json").write_bytes(run_bytes(endpoint_proof))
        (folder / f"{prefix}.network.json").write_bytes(run_bytes(network))
        if any(t["compiler"] != compiler for t in targets.values()):
            raise ValueError("Grover native programs use a different QCCDCert build")
        audits = thermal_replay(shown, dict(nodes=nodes), starts, architecture("grid2x3"), corrected_model())
        ready = max(t for node, t in zip(nodes, starts, strict=True) if node["kind"] == "done")
        if any(not audit["check"]["ok"] for _, audit in audits.values()):
            raise ValueError("Grover routed schedule violates the thermal budget")
        directory = "grover4-two" if n == 2 else prefix
        links = module_players(run, targets, shown, folder / directory, nodes, starts, put)
        if n == 2:
            players = links
            two_module_timing = (f'On two modules the data are ready at {results["on-demand"]["dataReadyNs"]/1e6:.3f} ms '
                                 f'with on-demand pairs and {routed["dataReadyNs"]/1e6:.3f} ms with route-aware preparation, '
                                 'both before the swaps.')
        (folder / filename).write_bytes((CIRCUITS / filename).read_bytes())
        pairs = sum(j["prep"] is not None for j in run["jobs"])
        interactions = endpoint_proof["interactions"]
        event_count = sum(len(module["events"]) for module in interactions)
        if event_count != 8 * pairs:
            raise ValueError("incomplete physical Bell-pair interactions")
        interrupted = sum(module["interruptedInstructions"] for module in interactions)
        homes = ", ".join(str(m) for m in run["machine"]["homes"])
        rows.append(f'<tr><td>{n}</td><td>{homes}</td><td>{pairs}</td><td>{proof["makespanNs"]/1e6:.3f}</td>'
                    f'<td>{fmean(t["makespanNs"] for t in trials)/1e6:.3f}</td><td>{ready/1e6:.3f}</td><td>{swaps}</td>'
                    f'<td>{event_count} / {interrupted}</td>'
                    f'<td><a href="{prefix}.machine.json">Machine</a> · <a href="{prefix}.run.json">Schedule</a> · '
                    f'<a href="{prefix}.certificate.json">Schedule proof</a> · '
                    f'<a href="{prefix}.endpoints.json">Endpoint proof</a> · '
                    f'<a href="{prefix}.network.json">Joint program and proof</a> · '
                    f'<a href="{prefix}.trials.json">Trials</a> · <a href="{filename}">Native programs and proofs</a></td></tr>')
    (folder / "grover4.qasm").write_bytes((CIRCUITS / "grover4.qasm").read_bytes())
    return f"""<h3 id="grover-search">Four-qubit Grover search on one, two and three modules</h3>
<p>This implementation of the NetQStack workload searches for 1011 in three iterations.
Four data qubits and one clean scratch qubit use 340 single-qubit gates and CNOTs in total.
Across 32 factory histories on each design, the simulations give 1011 with probability {expected:.9f}, reproduce the other
15 probabilities to within 10⁻¹⁰, and return the scratch qubit to zero.</p>
<p>The logical times use fixed gate service costs and sampled factory retries. The native column uses
the seed 1 QCCDCert programs with transport, cooling and pulse durations, and the 18 µs swaps that let ions pass
each other inside a trap (<a href="#recorded-swaps">why</a>). Lean checks the logical
schedule and the native clock before the swaps. It also proves that every module implements its endpoint QASM,
including T and T†, for arbitrary inputs entangled with reference ions. On one module this
covers the full Grover source. For every design, Lean also checks a single chronological program
on the shared data and work ions. A factory arrival prepares both halves of its signed pair in
one step. For clean slots, Lean derives this injection and its acceptance weight from the
mixed raw pairs in the common-phase factory model. A measurement writes a separate message bit before its detector is reused.
Lean proves that the recorded physical execution implements the original Grover circuit on
arbitrary data with clean network work ions. Each remote CNOT contributes a factor of ¼
to the probability of its recorded outcomes, conditional on the factory heralds. Studio
independently checks the result on data entangled with reference ions.</p>
<p>The last count shows endpoint interactions and the number of normalized instructions that
were partway through their pulse sequence at an interaction. Lean keeps the exact pulse
prefix at those times and checks that each correction follows delivery of its measurement bit.</p>
<table><thead><tr><th>Modules</th><th>Homes of q0–q4</th><th>Pairs consumed</th>
<th>Logical, seed 1 (ms)</th><th>Logical mean, 32 seeds (ms)</th><th>Native, seed 1 (ms)</th><th>Swaps in it</th>
<th>Interactions / interrupted instructions</th><th>Replay</th>
</tr></thead><tbody>{''.join(rows)}</tbody></table>
<p>{two_module_timing} Play module {" · ".join(players)} · <a href="grover4.qasm">Grover source circuit</a></p>"""


def resident_demo(folder, put, compiler):
    packed, run, search = resident_designs()
    placement = certify_placement(search, json.loads((CIRCUITS / "resident-placement-proof.json").read_bytes()))
    if placement["qccdcert"] != compiler:
        raise ValueError("resident placement proof uses another QCCDCert build")
    archive = CIRCUITS / "resident-ghz.zip"
    policy, paths, proofs = read_online_study(archive, run, compiler)
    baseline = CIRCUITS / "resident-packed.zip"
    original, original_paths, base_proofs = read_online_study(baseline, packed, compiler)
    controller_players(baseline, original_paths, sample_online(original, packed["seed"]), folder, put)
    comparisons = []
    for seed in range(128):
        a, b = (sample_online(controller, seed) for controller in (original, policy))
        if a["status"] != "completed" or b["status"] != "completed":
            raise ValueError("incomplete resident comparison")
        common = "pair/2"
        durations = [s["factoryIntervals"][common]["acceptedNs"] - s["factoryIntervals"][common]["startNs"]
                     for s in (a, b)]
        if durations[0] != durations[1] or any(a["bits"][k] != bit for k, bit in b["bits"].items()):
            raise ValueError("shared remote gate received different factory durations or readouts")
        comparisons.append({"seed": seed, "packedDataReadyNs": a["dataReadyNs"], "chosenDataReadyNs": b["dataReadyNs"],
                            "packedAttempts": a["attempts"], "chosenAttempts": b["attempts"]})
    (folder / "resident-trials.json").write_bytes(run_bytes(comparisons))
    links, times = controller_players(archive, paths, sample_online(policy, run["seed"]), folder, put)
    design = dict(run["machine"])
    del design["homes"]
    (folder / "resident-unplaced.machine.json").write_bytes(run_bytes(design))
    for file in (archive.name, baseline.name, "resident-ghz.qasm", "resident-placement-proof.json"):
        (folder / file).write_bytes((CIRCUITS / file).read_bytes())
    return f"""<h3 id="resident-ions">Three data qubits on two QCCDs</h3>
<p>Module 0 holds source qubits q0 and q2. It applies a local CNOT between them,
then its second resident, q2, controls a remote CNOT targeting q1 on module 1.
Watch the first resident move aside so the factory ion can enter the gate site.
The two CNOTs consume one distilled Bell pair in total.</p>
<p>On seed {run["seed"]} the factory starts at {times["pair/2"][0]/1e6:.3f} ms and accepts its pair at
{times["pair/2"][1]/1e6:.6f} ms. The local CNOT finishes at {times["done/1"][1]/1e6:.6f} ms,
and the remote CNOT finishes at {times["done/2"][1]/1e6:.6f} ms.
Lean checked the native instructions on all {proofs["adaptive"]["paths"]} feedback paths.
The reference-state simulation reproduced the source circuit on every path.</p>
<p>Filling the two seats of module 0 in source order puts q0 and q1 together and requires two
remote gates. The placement search puts q0 and q2 together. Across 128 seeds, mean data-ready
time changes from {fmean(v["packedDataReadyNs"] for v in comparisons)/1e6:.3f} ms to
{fmean(v["chosenDataReadyNs"] for v in comparisons)/1e6:.3f} ms, both before the 18 µs swaps inside the
traps (<a href="#recorded-swaps">why</a>). The remote gate common to
both placements uses the same sampled factory duration and readouts in each trial.
<a href="{baseline.name}">All {base_proofs["adaptive"]["paths"]} paths for the source-order placement</a> ·
<a href="resident-trials.json">Trial timings and pair attempts</a></p>
<p>Play module {" · ".join(links)} · <a href="resident-ghz.qasm">Source circuit</a> ·
<a href="resident-unplaced.machine.json">Hardware for automatic placement</a> ·
<a href="resident-placement-proof.json">Placement certificate</a> ·
<a href="{archive.name}">Controller, targets and proofs</a></p>"""


def placement_demo(folder, put, compiler):
    designs = placement_designs()
    selected = designs[1][1]
    proof = certify_placement(selected, json.loads((CIRCUITS / "placement-proof.json").read_bytes()))
    if proof["qccdcert"] != compiler:
        raise ValueError("placement proof uses a different QCCDCert build")
    for file in ("parallel-pairs.qasm", "parallel-pairs.machine.json", "placement-proof.json"):
        (folder / file).write_bytes((CIRCUITS / file).read_bytes())
    rows, trials = [], []
    for name, run in designs:
        archive = CIRCUITS / f"placement-{name}.zip"
        policy, paths, receipts = read_online_study(archive, run, compiler)
        samples = [sample_online(policy, seed) for seed in range(128)]
        if any(s["status"] != "completed" for s in samples):
            raise ValueError("placement experiment includes a stopped trial")
        trials.append(samples)
        (folder / archive.name).write_bytes(archive.read_bytes())
        seed_one = samples[1]
        links, _ = controller_players(archive, paths, seed_one, folder, put)
        predicted = next(p["predictedNs"] for p in run["comparison"] if p["policy"] == run["policy"])
        homes = ", ".join(map(str, run["machine"]["homes"]))
        rows.append(f'<tr><td>{name.title()}</td><td>{homes}</td><td>{predicted/1e6:.3f} ms</td>'
                    f'<td>{fmean(s["dataReadyNs"] for s in samples)/1e6:.3f} ms</td>'
                    f'<td><a href="{archive.name}">{receipts["adaptive"]["paths"]} paths</a></td>'
                    f'<td>{" · ".join(links)}</td></tr>')
    paired = list(zip(*trials, strict=True))
    comparisons = []
    for seed, (a, b) in enumerate(paired):
        durations = [{k: v["acceptedNs"] - v["startNs"] for k, v in s["factoryIntervals"].items()} for s in (a, b)]
        if durations[0] != durations[1] or a["attempts"] != b["attempts"] or a["bits"] != b["bits"]:
            raise ValueError("placement comparison changed factory service or detector outcomes")
        comparisons.append({"seed": seed, "factoryDurationNs": durations[0], "attempts": a["attempts"],
                            "bits": a["bits"], "fixedDataReadyNs": a["dataReadyNs"],
                            "selectedDataReadyNs": b["dataReadyNs"]})
    (folder / "placement-trials.json").write_bytes(run_bytes(comparisons))
    wins = sum(b["dataReadyNs"] < a["dataReadyNs"] for a, b in paired)
    return f"""<h3 id="qubit-placement">Which modules should hold the four data ions?</h3>
<p>Two independent CNOTs prepare Bell states on logical pairs (0, 1) and (2, 3).
The initial placement sends both factory requests through one optical channel. Moving the initial
homes of q1 and q2 lets both factories run at once on the same four-module machine.</p>
<table><thead><tr><th>Placement</th><th>Modules for q0, q1, q2, q3</th><th>Forecast</th>
<th>Mean simulated data-ready time</th><th>Verified controller</th><th>Play module · seed 1</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table>
<p>Lean certified a lower bound of {proof["lowerNs"]/1e6:.6f} ms across all placements and all
legal schedules in the forecast model, which assigns {proof["pairNs"]/1e6:.6f} ms to each pair.
The selected placement reaches that bound. On the native QCCD controllers, {wins} of 128 paired
simulations finished earlier after placement. Both runs of each seed used the same attempts and
detector outcomes. The simulation clocks include ion transport, cooling and feedback.</p>
<p><a href="parallel-pairs.qasm">Input circuit</a> · <a href="parallel-pairs.machine.json">Machine design</a> ·
<a href="placement-proof.json">Placement and scheduling proof</a> ·
<a href="placement-trials.json">Paired simulation results</a></p>"""


def channel_designs():
    shared = example("contention")
    machine = dict(shared["machine"], links=[dict(edge, channel=i)
                   for i, edge in enumerate(shared["machine"]["links"])])
    return [("shared", shared), ("independent", compile_circuit(shared["source"], machine, seed=1))]


def optical_contention(folder, put, compiler):
    rows, controls = [], []
    for name, run in channel_designs():
        archive = CIRCUITS / f"contention-{name}-clock.zip"
        targets, policies, prepared = read_clock_study(archive, run)
        result = policies["route-aware"]
        module_players(run, targets, prepared, folder / f"contention-{name}", result["witness"]["nodes"],
                       result["receipt"]["starts"], put)
        if result["rawCertificate"]["qccdcert"] != compiler:
            raise ValueError("channel comparison uses a different compiler")
        histories = [(job["prep"]["attempts"], job["prep"]["slots"], job["negative"], job["m1"], job["m2"])
                     for job in run["jobs"] if job["prep"]]
        controls.append((targets, histories))
        gate = run["sourceGates"].index({"name": "CX", "wires": [2, 3]})
        finish = next(t for e, t in zip(result["witness"]["nodes"], result["receipt"]["starts"], strict=True)
                      if e["key"] == f"done/{gate}")
        channels = len({e["channel"] for e in run["machine"]["links"]})
        (folder / archive.name).write_bytes(archive.read_bytes())
        rows.append(f'<tr><td>{channels}</td><td>{finish/1e6:.3f} ms</td>'
                    f'<td>{result["summary"]["dataReadyNs"]/1e6:.3f} ms</td>'
                    f'<td>{result["rawCertificate"]["handoffs"][1]["roundTrips"]}</td>'
                    f'<td><a href="{archive.name}">Targets and proofs</a></td></tr>')
    if controls[0] != controls[1]:
        raise ValueError("channel experiment changed the local programs or the factory and feedback outcomes")
    return f"""<h3 id="optical-contention">Does a third optical channel help?</h3>
<p>Five modules run the same circuit and prefetch policy. In the two-channel design, links
0–1 and 2–3 share a channel. The three-channel design gives each link its own channel.
Both runs use the same local programs, slot assignments and seed 1 factory and readout outcomes.</p>
<table><thead><tr><th>Optical channels</th><th>CNOT 2 → 3 complete</th>
<th>All data ready</th><th>Verified ion round trips</th><th>Verified run</th></tr></thead><tbody>{''.join(rows)}</tbody></table>
<p>The extra channel lets modules 2 and 3 finish earlier. The dependent CNOTs on modules
0, 1 and 4 still determine when this circuit finishes. Each archive includes the physical
clock and the whole-circuit Lean certificate for both scheduling policies.</p>"""


def slowest_completed_seed(samples):
    return max((i for i, s in enumerate(samples) if s["status"] == "completed"),
               key=lambda i: samples[i]["dataReadyNs"])


def slowest_prefetch_trial(trials):
    return max((t for t in trials if t["status"] == "completed"), key=lambda t:
               t["policies"]["route-aware"]["dataReadyNs"] - t["policies"]["on-demand"]["dataReadyNs"])


def shared_ghz(folder, put, compiler):
    run = example("ghz32")
    archive = CIRCUITS / "ghz32-clock.zip"
    targets, policies, prepared = read_clock_study(archive, run)
    if any(p["receipt"]["qccdcert"] != compiler for p in policies.values()):
        raise ValueError("shared clock and the distributed examples use different local compiler builds")
    (folder / archive.name).write_bytes(archive.read_bytes())
    players = folder / "continuous32"
    policy = policies["route-aware"]
    module_players(run, targets, prepared, players, policy["witness"]["nodes"], policy["receipt"]["starts"], put)
    rows = []
    for label, policy in (("On demand", "on-demand"), ("Prefetch", "route-aware")):
        s = policies[policy]["summary"]
        rows.append(f'<tr><td>{label}</td><td>{s["dataReadyNs"]/1e6:.3f} ms</td>'
                    f'<td>{s["allReturnedNs"]/1e6:.3f} ms</td><td>{s["factoryPulseOverlapNs"]/1e6:.3f} ms</td></tr>')
    s = policies["route-aware"]["summary"]
    proof = policies["route-aware"]["pulseCertificate"]
    raw = policies["route-aware"]["rawCertificate"]
    boundaries = policies["route-aware"]["endpointSemantics"]["interactions"]
    network = policies["route-aware"]["networkSemantics"]
    (folder / "ghz32.network.json").write_bytes(run_bytes(network))
    endpoints_checked = len(boundaries)
    interactions = sum(len(lane["events"]) for lane in boundaries)
    handoff = raw["handoffs"][1]
    trials = factory_trials(policies, (example("ghz32", seed) for seed in range(32)))
    differences = [t["policies"]["on-demand"]["dataReadyNs"] - t["policies"]["route-aware"]["dataReadyNs"]
                   for t in trials if t["status"] == "completed"]
    retry = check_retry_timings(policies, trials, json.loads((CIRCUITS / "ghz32-retry-proof.json").read_bytes()))
    (folder / "ghz32-clock-trials.json").write_bytes(run_bytes(trials))
    (folder / "ghz32-retry-proof.json").write_bytes(run_bytes(retry))
    seed = slowest_prefetch_trial(trials)["seed"]
    stress_archive = CIRCUITS / f"ghz32-seed{seed}-clock.zip"
    _, stress, _ = read_clock_study(stress_archive, example("ghz32", seed))
    if any(p["receipt"]["qccdcert"] != compiler for p in stress.values()):
        raise ValueError("retry comparison uses a different compiler")
    (folder / stress_archive.name).write_bytes(stress_archive.read_bytes())
    return f"""<h3 id="shared-ghz">32 modules on one physical clock</h3>
<p>Each module keeps its data ion through the whole GHZ circuit. Both schedules use the same
routing search, 31 herald histories and feedback outcomes. Prefetch lets the factory start a
pair while its data ions are busy. The clock includes ion transport, cooling, remote messages
and the return of each measured ion to its factory port. The endpoint checker located
{interactions} network interactions in the original programs of all {endpoints_checked} modules.
Lean also checked the {network["effects"]} clock-ordered quantum and communication effects on
{network["qubits"]} resident and work ions. It proved that this physical branch implements
the original GHZ circuit on arbitrary data, with conditional weight
2<sup>−{network["instrument"]["conditionalWeightDenominatorPowerOfTwo"]}</sup>.
<a href="ghz32.network.json">Joint program and proof</a></p>
<table><thead><tr><th>Pair preparation</th><th>Data ready</th><th>Last ion returned</th>
<th>Factory and gates active together</th></tr></thead><tbody>{''.join(rows)}</tbody></table>
<p>Lean checked resource exclusion, event dependencies and {s["cleanReturns"]} output-slot
lifetimes. Studio replayed all {s["checkedMS"]} MS gates against the entry budget of one motional quantum.
Lean also checked that the {proof["pulses"]} native pulses can be grouped by source gate by moving
only operations on disjoint ions. It multiplied the physical pulse matrices and checked all
{proof["inputColumns"]} local input columns, including every output with a nonzero work bit.
The circuit proof composes these calls for arbitrary data entangled with
{proof["referenceIons"]} mathematical reference qubits, with clean work ions at entry and exit.
Both schedules share {raw["rawInstructions"]:,} original QCCDCert instructions. Lean reconstructed
the pulses from their exact angles, the accepted Bell heralds and the recorded readouts. A local
theorem verifies every supported R and MS pulse against QCCDCert’s analytic matrices.
Both reconstructed traces passed the circuit proof. For {handoff["pairs"]} accepted Bell pairs,
Lean followed all {handoff["roundTrips"]} work ions from their assigned port through storage to the
MS gate and readout, then back through storage to reset at the same port. It verified the
reservations for every crossed junction and the owner of all {handoff["workAccesses"]} raw work-ion
accesses, including {handoff["transportAccesses"]} shuttle moves.
An independent simulation passed all
{s["referenceStabilizers"]} reference stabilizers on this seed's Clifford branch.
The times are simulated for the grid2x3 endpoint profile.</p>
<p>To isolate the cost of factory retries, we kept both native instruction orders fixed and
replaced only the factory durations with samples from seeds 0–31. Prefetch finished the data
earlier in {sum(d > 0 for d in differences)} of {len(differences)} timing replays. The median
time saved was {median(differences)/1e6:.3f} ms. Its largest slowdown was
{max(0,-min(differences))/1e6:.3f} ms. Lean independently reproduced both completion times
for each policy on all {retry["trials"]} completed histories. With the issue order fixed,
the start of a command is independent of its own retry duration and those of later commands.
These timing samples keep the seed 1 feedback path and cooling instructions fixed. For each chosen order of conflicting
operations, Lean also proves that every command starts as early as the reservations and
dependencies allow. Changing that order can change the completion time.</p>
<p>Seed {seed} had the smallest prefetch advantage in the fixed-order comparison.
We recompiled it using its own herald signs and readouts and checked cooling at every MS gate.
The verified full-circuit replay reached
data completion in {stress["on-demand"]["summary"]["dataReadyNs"]/1e6:.3f} ms on demand and
{stress["route-aware"]["summary"]["dataReadyNs"]/1e6:.3f} ms with prefetch.
<a href="{stress_archive.name}">Replay seed {seed} with its native programs</a></p>
<p><a href="continuous32/native-0.html">Play module 0 through the full circuit</a> ·
<a href="ghz32-clock.zip">Download both clocks, targets and certificates</a> ·
<a href="ghz32-clock-trials.json">Factory durations and paired timings</a> ·
<a href="ghz32-retry-proof.json">Retry timing certificate</a></p>"""


def composed_ghz(folder, put, compiler):
    library = load_blocks(compiler=compiler)
    saved = json.loads((CIRCUITS / "ghz32-blocks.json").read_bytes())
    report = composition(example("ghz32"), library, cached=saved["receipt"], simulate=True)
    if saved != report:
        raise ValueError("GHZ block calls or native simulation disagree with their saved inputs")
    (folder / "ghz32-blocks.json").write_bytes(run_bytes(report))
    (folder / BLOCK_ARCHIVE.name).write_bytes(BLOCK_ARCHIVE.read_bytes())
    trials = []
    for seed in range(32):
        trial = example("ghz32", seed)
        row = {"seed": seed, "status": trial["status"]}
        if trial["status"] == "completed":
            row.update(simulate_blocks(trial, bind_calls(trial), library[0]))
        trials.append(row)
    (folder / "ghz32-block-trials.json").write_bytes(run_bytes(trials))
    total_calls = sum(sum(row.get("branchUses", [])) for row in trials)

    run = block_run()
    job = run["jobs"][0]
    i = outcome(job["negative"], job["m1"], job["m2"])
    with ZipFile(BLOCK_ARCHIVE) as z:
        bank = json.loads(z.read("bank.json"))
        targets = {m: bank["pool"][k] for m, k in bank["bindings"][i].items()}
        clock = json.loads(z.read("clock-input.json"))["cases"][i]
        times = json.loads(z.read("receipts.json"))["clock"]["cases"][i]
    _, prepared = replay_targets(run, targets)
    players = folder / "remote-cx"
    render_timed_modules(run, targets, prepared, players, clock["nodes"], times["starts"])
    sim = report["simulation"]
    return f"""<h3 id="composed-ghz">One remote-CNOT block, {report["remoteCalls"]} calls</h3>
<p>The 32-module GHZ program uses the same eight native feedback paths at every remote gate.
Lean checks that each path implements CNOT on arbitrary data and returns both work ions to zero.
Its composition theorem carries that result through the compiler's scheduled gate order,
including data entangled with spectators. A separate storage proof shows that a call preserves
Bell pairs already held in other slots.</p>
<p>In the seed 1 replay, {sim["nativeOperations"]} native quantum operations produced
{sim["uniformReadouts"]} measurement bits. All {sim["cleanReturns"]} work-ion returns and
{sim["referenceStabilizers"]} final data/reference stabilizers passed.
Across seeds 0–31 the simulator replayed {total_calls} remote calls.
The players show one call on two grid2x3 endpoints. The 32-module timing table uses the logical
scheduler's gate durations. Local gates retain their ideal operator semantics.</p>
<p><a href="remote-cx/native-0.html">Play control endpoint</a> ·
<a href="remote-cx/native-1.html">Play target endpoint</a> ·
<a href="remote-cx-block.zip">Reusable native controller and targets</a> ·
<a href="ghz32-blocks.json">Compiled calls and composition certificate</a> ·
<a href="ghz32-block-trials.json">Seed-by-seed native replay</a></p>"""


def continuous_ghz(folder, put):
    run = example("ghz")
    record = json.loads((CIRCUITS / "ghz-native.json").read_bytes())
    targets = record["targets"]
    results, prepared = study_native(run, targets, receipts=record["receipts"])
    exact = certify_output(run, targets, results, prepared, cached=record["exact"])
    sweep = json.loads((CIRCUITS / "ghz-native-readouts.json").read_bytes())
    archive = CIRCUITS / "ghz-native-readouts.zip"
    sweep = replay_sweep_cache(run, sweep, archive, record["exact"]["qccdcert"])
    if sweep["semantics"].get("channelTheorem") != "QCCD.Distributed.NetworkBatch.complete_channel":
        raise ValueError("GHZ demo requires the complete native channel for its heralds")
    (folder / archive.name).write_bytes(archive.read_bytes())
    feedback = CIRCUITS / "ghz-online.zip"
    policy, paths, proofs = read_online_study(feedback, run, record["exact"]["qccdcert"])
    adaptive = proofs["adaptive"]
    (folder / feedback.name).write_bytes(feedback.read_bytes())
    wide_archive = CIRCUITS / "wide-online.zip"
    _, wide_paths, wide_proofs = read_online_study(wide_archive, wide_feedback_run(), record["exact"]["qccdcert"])
    (folder / wide_archive.name).write_bytes(wide_archive.read_bytes())
    (folder / "ghz-policy.json").write_bytes(run_bytes(policy))
    trials = [sample_online(policy, seed) for seed in range(128)]
    completed = [r for r in trials if r["status"] == "completed"]
    saved_retry = json.loads((CIRCUITS / "ghz-online-retry.json").read_bytes())
    retry = retry_study(feedback, slowest_completed_seed(trials), saved=saved_retry["adaptive"])
    if retry != saved_retry:
        raise ValueError("fresh factory trial differs from its recorded controller execution")
    (folder / "ghz-online-retry.json").write_bytes(run_bytes(retry))
    saved_stop = json.loads((CIRCUITS / "ghz-online-timeout.json").read_bytes())
    stopped = retry_study(feedback, 2, attempt_limit=1, saved=saved_stop["timeout"])
    if stopped != saved_stop:
        raise ValueError("stopped execution differs from its recorded controller prefix")
    (folder / "ghz-online-timeout.json").write_bytes(run_bytes(stopped))
    sampled = trials[1]
    second_pair = sampled["factoryIntervals"]["pair/2"]
    (folder / "ghz-online-trials.json").write_bytes(run_bytes({"firstSeed": 0, "attemptLimit": 64, "runs": trials}))
    render_modules(run, targets, results, prepared, folder)
    players = []
    for m in prepared:
        page = folder / f"native-{m}.html"
        players.append(f'<a href="{page.name}">Play module {m}</a>')
    for name, doc in (("ghz-native", record), ("ghz-native-schedules", results), ("ghz-native-branch", exact),
                      ("ghz-native-readouts", sweep)):
        (folder / f"{name}.json").write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    rows = "".join(f'<tr><td>{policy}</td><td>{r["dataReadyNs"]/1e6:.3f}</td>'
                   f'<td>{r["allReturnedNs"]/1e6:.3f}</td></tr>' for policy, r in results.items())
    rows += (f'<tr><td>Online feedback</td><td>{sampled["dataReadyNs"]/1e6:.3f}</td>'
             f'<td>{sampled["allReturnedNs"]/1e6:.3f}</td></tr>')
    return f"""<h2 id="native-ghz">Three-module GHZ on the grid2x3 floorplan</h2>
<p>Follow data ion q0 in module 1 through both CNOTs. Its two network ions travel through storage,
meet q0 at the gate, return to their factory output sites and reset. Each player shows one continuous
QCCDCert target. Its instruction notes give the shared time from the start of the run.</p>
<p>{' · '.join(players)}</p>
<table><thead><tr><th>Seed 1 policy</th><th>Data ready (ms)</th><th>Data ready and all ions returned (ms)</th>
</tr></thead><tbody>{rows}</tbody></table>
<p>The clock prices the compiled moves, rotations, entangling pulses, recycling and cooling.
Broadcast cooling and factory production share the occupied output sites. Each measurement bit takes
1 µs to reach its receiver. For the recorded herald signs and readouts, Lean compared all
{exact["receipt"]["inputColumns"]} data-input columns across {exact["receipt"]["outputRows"]} output
rows in the ideal quarter-turn pulse model. Lean also checked the calibrated programs for all
{len(sweep["branches"])} combinations of the four readouts. Their output densities sum to
the original GHZ circuit on arbitrary input data, conditional on these heralds.
<a href="ghz-native-readouts.zip">All branch programs and Lean inputs</a> ·
<a href="ghz-native-readouts.json">All branch receipts</a> · <a href="ghz-native-branch.json">Sampled branch check</a> ·
<a href="ghz-native.json">Native programs and receipts</a> · <a href="ghz-native-schedules.json">Shared schedules</a>.</p>
<h3 id="online-controller">One controller for both remote CNOTs</h3>
<p>The controller can queue work on another module while a Bell pair is being prepared.
In the displayed run, preparation of the second pair starts at {second_pair["startNs"]/1e6:.3f} ms
and succeeds at {second_pair["acceptedNs"]/1e6:.3f} ms. The first CNOT finishes at
{sampled["gateReadyNs"]["done/1"]/1e6:.3f} ms.
A module executes each reservation when its inputs arrive and its sites are free. A detector
sign or measurement message can change the next commands only after its delivery.
Lean checked the actual commands on all {adaptive["paths"]} paths through this controller,
covering both pair signs and all four measurement bits. Every path uses the same physical
device and calibration table at each module. The proof links the delivered bits, issued pulses,
ion routes and signed Bell pairs to the same source circuit on arbitrary input data.
Under seed 1's factory
durations, the data are ready in {min(p['dataReadyNs'] for p in paths)/1e6:.3f}–{max(p['dataReadyNs'] for p in paths)/1e6:.3f} ms.</p>
<p>With fresh factory retries and readouts for seeds 0–127, {len(completed)} of {len(trials)} executions
completed within 64 distillation attempts per request. Mean time to data ready across completed
runs was {fmean(r['dataReadyNs'] for r in completed)/1e6:.3f} ms.
Seed {retry["seed"]} took the longest. Its two factories needed {retry["attempts"]["pair/1"]} and
{retry["attempts"]["pair/2"]} attempts. Using those waits, Lean rechecked every feedback path
of the same controller. The observed path finished its data in {retry["dataReadyNs"]/1e6:.3f} ms.
<a href="ghz-policy.json">Executable controller</a> · <a href="ghz-online.zip">Native programs, Lean inputs and receipts</a> ·
<a href="ghz-online-trials.json">Seed-by-seed results</a> · <a href="ghz-online-retry.json">Longest verified trial</a>.</p>
<h3 id="factory-timeout">When the second Bell pair fails</h3>
<p>With one attempt per request, seed {stopped["seed"]} finishes the Hadamard at
{stopped["gateReadyNs"]["done/0"]/1e6:.3f} ms and delivers the first CNOT's control measurement.
The second factory exhausts its attempt at {stopped["stoppedNs"]/1e6:.6f} ms.
At that instant {sum(e["state"] == "inFlight" for e in stopped["events"])} command is still running and
{sum(e["state"] == "queued" for e in stopped["events"])} reservations are waiting.
Lean replayed the commands through the stop and checked both failed work ions against the raw
instructions on all {stopped["timeout"]["compatiblePaths"]} branches consistent with the delivered replies.
Across all {stopped["timeout"]["guardedPaths"]} branches, Lean also proved that each instruction
using a Bell work ion must wait for its owning factory under any timing that honors the controller's dependencies.
<a href="ghz-online-timeout.json">Stopped execution, detector results and Lean receipt</a>.</p>
<h3>Feedback on a wider register</h3>
<p>A {wide_proofs["adaptive"]["devices"]}-module circuit prepares a Bell state between modules 0 and 15
while fourteen other modules apply independent Hadamard gates. Lean checked all
{len(wide_paths)} feedback paths. A separate stabilizer simulation checked
{wide_paths[0]["referenceStabilizers"]} data–reference correlations on each path.
The factory-order proof covers {wide_proofs["factoryOrder"]["guardedRawAccesses"]} raw work-ion
accesses across those paths for every assignment of factory durations.
<a href="wide-online.zip">Download the 16-module controller and proofs</a>.</p>"""


def circuit_studies(folder, compiler):
    receipts = json.loads((CIRCUITS / "certificates.json").read_bytes())
    blocks = []
    for name, title in EXAMPLES.items():
        run = example(name)
        receipt = receipts[name]
        if (receipt["checker_sha256"] != checker_hash() or receipt["qccdcert"] != compiler
                or receipt["run_sha256"] != hashlib.sha256(run_bytes(run)).hexdigest()):
            raise ValueError(f"stale circuit certificate: refresh {name}")
        symbolic = check_clifford(run)
        simulation = (f'Ideal process fidelity {simulate_output(run)[0]:.10f} on the sampled branch. '
                      if len(run["machine"]["homes"]) <= 8 else "")
        for suffix, payload in (("json", run), ("certificate.json", receipt), ("machine.json", run["machine"])):
            (folder / f"{name}.{suffix}").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        (folder / f"{name}.qasm").write_text(run["source"], encoding="utf-8")
        samples = [example(name, seed) for seed in range(32)]
        completed = [s for s in samples if s["status"] == "completed"]
        measures = []
        for idx, row in enumerate(run["comparison"]):
            average = fmean(s["comparison"][idx]["realizedNs"] for s in completed)
            measures.append(f'<tr><td>{row["policy"]}</td><td>{row["predictedNs"]/1e6:.3f}</td>'
                            f'<td>{row["realizedNs"]/1e6:.3f}</td><td>{average/1e6:.3f}</td></tr>')
        explanation = {
            "ghz": "The middle module keeps its logical qubit between two remote CNOTs. A second "
                   "memory slot lets it prepare the next pair while the first gate runs.",
            "contention": "Links 0–1 and 2–3 share an optical channel. Giving 0–1 priority lets "
                          "the dependent link 1–4 begin while 2–3 uses the shared channel.",
            "ghz32": "Five layers of fan-out consume 31 pairs on four optical channels. "
                     "The symbolic simulation undoes the source circuit and checks every data ion against its reference.",
        }[name]
        gates = []
        if name != "ghz32":
            for idx, job in sorted(enumerate(run["jobs"]), key=lambda item: item[1]["startNs"]):
                prep = job["prep"]
                production = (f'{prep["beginNs"]/1e6:.3f}–{prep["readyNs"]/1e6:.3f}'
                              if prep else "—")
                label = job["gate"]["name"] + " " + ", ".join(f"q[{q}]" for q in job["gate"]["wires"])
                gates.append(f'<tr><td>{idx}</td><td>{label}</td><td>{production}</td>'
                             f'<td>{job["startNs"]/1e6:.3f}–{job["endNs"]/1e6:.3f}</td></tr>')
        timeline = (f'<details><summary>Seed 1 gate and pair times</summary><table><thead><tr>'
                    f'<th>Source index</th><th>Gate</th><th>Factory (ms)</th><th>Compute (ms)</th>'
                    f'</tr></thead><tbody>{"".join(gates)}</tbody></table></details>' if gates else "")
        blocks.append(f"""<h3>{title}</h3><p>{explanation}</p>
<table><thead><tr><th>Policy</th><th>Predicted (ms)</th><th>Seed 1 (ms)</th>
<th>Mean, seeds 0–31 (ms)</th></tr></thead><tbody>{''.join(measures)}</tbody></table>
{timeline}
<p>The compiler selected {run["policy"]} using expected costs. All policies saw the same attempts
per source gate. {len(completed)} of 32 runs completed. {simulation}The symbolic simulation passed
{symbolic["choiStabilizers"]} reference stabilizers across all outcomes of {symbolic["independentReadouts"]}
independent measurement bits. <a href="{name}.qasm">Source circuit</a> ·
<a href="{name}.machine.json">Distributed machine</a> · <a href="{name}.json">Schedule and attempts</a> ·
<a href="{name}.certificate.json">Lean certificate</a>.</p>""")
    return "".join(blocks)


def remote_cnot_bundle(folder, run, record, prepared, trace):
    """The two-module remote CNOT as one whole-machine record for its Design page."""
    from ..distributed.handoff import PORT
    from ..distributed.whole_machine import save_bundle
    from ..ir.provenance import blank_root
    from .distributed_designs import REMOTE_CNOT

    names = list(record["endpoints"])
    first, second = run["attempts"][-1]["signs"]
    negative = int(first != second)
    modules = [dict(name=m, arch=architecture(run["modules"][m]).to_json(expanded=True), ports=[PORT], lanes=[0],
                    homes=[i], rest={}) for i, m in enumerate(names)]
    times, messages = {m: {} for m in names}, []
    for row in record["clock"]["clock"]:
        if row["id"] is not None:
            times[row["owner"]][str(row["id"])] = [row["startNs"], row["endNs"], row["kind"]]
        elif row["kind"] == "flight":
            messages.append([row["startNs"], row["endNs"], *names, row["owner"]])
    segment = dict(programs={m: blank_root(prepared[m][0].to_json()) for m in names},
                   sources={m: dict(source=record["endpoints"][m]["source"],
                                    certificate=record["endpoints"][m]["certificate"]) for m in names},
                   times=times, messages=messages,
                   pairs=[dict(job=0, owners=names, slots=[0, 0], start=0, end=trace["factoryReadyNs"],
                               attempts=run["attempts"])],
                   circuit=dict(source=run["source"], spans=None, homes=[0, 1],
                                jobs=[[0, "CX", [0, 1], [0, 0], [negative, *run["consumer"]["bits"]]]]))
    save_bundle(folder / REMOTE_CNOT, modules, [segment], [[*names, 0]])


def write_checker(folder: Path) -> None:
    """What a design page checks edited programs with: the worker and the Python it runs.  The worker
    is the Hamiltonian pages' own, told to load this checker."""
    from ..distributed.ir import web

    worker = (Path(__file__).parents[1] / "hamsim" / "web" / "worker.js").read_text(encoding="utf-8")
    name = "qccd.hamsim.lang.web"
    if name not in worker:
        raise ValueError("the page checker's worker no longer names its module")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "worker.js").write_text(worker.replace(name, web.__name__), encoding="utf-8", newline="\n")
    (folder / "lang.json").write_text(json.dumps(web.bundle(), ensure_ascii=False, separators=(",", ":")),
                                      encoding="utf-8", newline="\n")


def build_pages(out: Path, put):
    from . import debugpage
    site_put = put

    def put(rel, page, depth, active, **kw):
        if debugpage.STUDIO_MARK in page:
            kw.setdefault("app", True)
        site_put(rel, page, depth, active, **kw)

    from .build import PAGE, STYLE
    record = json.loads(CACHE.read_text(encoding="utf-8"))
    run = record["run"]
    verdict = check(run)
    admission = record["admission"]
    if (admission["run_sha256"] != hashlib.sha256(run_bytes(run)).hexdigest()
            or admission["checker_sha256"] != checker_hash()
            or any(item["compiler"] != admission["qccdcert"] for item in record["endpoints"].values())):
        raise ValueError("the Lean admission record is stale: refresh the distributed example")
    folder = out / "distributed"
    folder.mkdir(parents=True, exist_ok=True)
    write_checker(folder / "check")
    (folder / "remote-cnot.json").write_text(json.dumps(run, indent=2) + "\n", encoding="utf-8")
    (folder / "pair-admission.json").write_text(json.dumps(admission, indent=2) + "\n", encoding="utf-8")
    links = []
    clock = record["clock"]
    model = corrected_model()
    prepared = {}
    for module, endpoint in record["endpoints"].items():
        arch = architecture(run["modules"][module])
        prepared[module] = prepare_consumer(module, arch, model, endpoint["target"], run["consumer"]["pair"])
    trace = witness(run, {m: p[2] for m, p in prepared.items()}, DEFAULT_FLIGHT_NS)
    if (clock["run_sha256"] != hashlib.sha256(run_bytes(trace)).hexdigest()
            or clock["checker_sha256"] != checker_hash() or clock["qccdcert"] != admission["qccdcert"]):
        raise ValueError("the shared clock is stale: refresh the distributed example")
    native = native_branch(run, {m: p[0] for m, p in prepared.items()}, clock)
    for name, doc in (("handoff", trace), ("shared-clock", clock), ("endpoints", record["endpoints"]),
                      ("native-replay", native)):
        (folder / f"{name}.json").write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    for module, source in local_sources(run).items():
        endpoint = record["endpoints"][module]
        if source != endpoint["source"]:
            raise ValueError(f"local source changed for module {module}: refresh the compiled example")
        qasm = folder / f"{module}.qasm"
        qasm.write_text(source, encoding="utf-8")
        page = folder / f"{module}.html"
        result = render_consumer(module, architecture(run["modules"][module]), model,
                                 prepared[module], endpoint["certificate"], qasm, page, clock)
        links.append(f'<li><a href="{module}.html">Play module {module}</a> · '
                     f'{result["local_transport_steps"]} transport steps · '
                     f'{result["local_runtime_us"]:g} µs locally · <a href="{module}.qasm">local QASM</a></li>')
    remote_cnot_bundle(folder, run, record, prepared, trace)
    rows = []
    for i, attempt in enumerate(run["attempts"], 1):
        disposition = "Accepted" if attempt["targets"] == [1, 1] else "Rejected"
        rows.append(f'<tr><td>{i}</td><td>{", ".join(map(str, attempt["cycles"]))}</td>'
                    f'<td>{", ".join(map(str, attempt["signs"]))}</td>'
                    f'<td>{", ".join(map(str, attempt["targets"]))}</td><td>{disposition}</td></tr>')
    serial = study(100_000, seed=1)
    factory = factory_certificate(json.loads((CIRCUITS / "factory-proof.json").read_bytes()))
    if factory["qccdcert"] != admission["qccdcert"]:
        raise ValueError("factory proof and endpoint programs use different QCCDCert builds")
    (folder / "factory-proof.json").write_bytes(run_bytes(factory))
    numerator, denominator = factory["probability"]
    continuous = pipeline(10, seed=1)
    idle = pipeline(10, seed=1, consume_every_us=None)
    timing = []
    arrivals = {(module, row["id"]): label for module, local in trace["lanes"].items()
                for row in local["rows"] if row["kind"] == "move"
                for site, label in ((STORE, "Move into storage"), (GATE, "Move into the gate site"))
                if row["dst"] == site}
    labels = {"ms": "Local entangling pulse", "read": "Network ion readout",
              "flight": "Classical transmission", "receive": "Result available"}
    for event in sorted(clock["clock"], key=lambda e: (e["startNs"], e["endNs"])):
        label = arrivals.get((event["owner"], event["id"]), labels.get(event["kind"]))
        if label:
            timing.append(f'<tr><td>{event["owner"]}</td><td>{label}</td>'
                          f'<td>{event["startNs"]/1000:,.3f}</td><td>{event["endNs"]/1000:,.3f}</td></tr>')
    body = f"""<h1>Distributed Computation</h1>
<h2>Circuit scheduling across modules</h2>
<p>The compiler can choose a home module for each data ion or use a supplied placement.
It schedules the circuit over the machine's direct optical links. The checker verifies
per-wire order, factory ports, shared optical channels, pair storage and compute occupancy.
Each machine design specifies its output slots and optical channels. Designs with independent
preparation lanes can produce pairs concurrently at one module. In the circuit-level model a remote
CNOT holds both compute lanes for 1.602 ms, taken from the routed example below.
Factory durations include sampled retries. Local single-qubit gates cost 10 µs.</p>
{placement_demo(folder, put, admission["qccdcert"])}
{resident_demo(folder, put, admission["qccdcert"])}
{t_link_demo(folder, put, admission["qccdcert"])}
{bridge_demo(folder, put, admission["qccdcert"])}
{grover_demo(folder, put, admission["qccdcert"])}
{circuit_studies(folder, admission["qccdcert"])}
{composed_ghz(folder, put, admission["qccdcert"])}
{shared_ghz(folder, put, admission["qccdcert"])}
{parallel_factory_demo(folder, put, admission["qccdcert"])}
{parallel_factory_demo(folder, put, admission["qccdcert"], "mixed-ghz")}
{parallel_factory_demo(folder, put, admission["qccdcert"], "star-ghz")}
{parallel_factory_demo(folder, put, admission["qccdcert"], "compact-star")}
{parallel_factory_demo(folder, put, admission["qccdcert"], "junction-star")}
{optical_contention(folder, put, admission["qccdcert"])}
{continuous_ghz(folder, put)}
{link_design_demo(folder, admission["qccdcert"])}
<h2>One routed remote CNOT</h2><p>Run a CNOT with its control in module A and its target in module B.
A successful distillation supplies a shared Bell pair. Each module operates on its own ions
and sends one measurement result to the other module.</p>
<pre>{html.escape(run["source"].strip())}</pre>
<table><thead><tr><th>Distillation</th><th>Herald cycles per raw pair</th><th>Detector signs</th>
<th>Target readouts (A, B)</th><th>Result</th></tr></thead><tbody>{''.join(rows)}</tbody></table>
<p>Replay consumed pair {run["consumer"]["pair"]}. The sampled gate measurements were
{run["consumer"]["bits"][0]} and {run["consumer"]["bits"][1]}.
With both data inputs entangled with reference qubits, simulation found ideal process fidelity
{verdict["minimum_ideal_process_fidelity"]:.10f} on all {verdict["consumer_branches_checked"]} measurement branches.
<a href="remote-cnot.json" download>Download the replay</a>.</p>
<p>For an ideal signed Bell pair, Lean proves that each measurement branch applies half the CNOT
operator to the data amplitudes. Each branch therefore has probability one quarter and produces
the same normalized output. <a href="pair-admission.json">Inspect pair admission</a>.</p>
<h2>From the factory port to the gate</h2>
<p>The pair becomes available {trace["factoryReadyNs"]/1000:,.3f} µs after the request in the serial
factory model. Each module routes its network ion through storage to its data ion.
The shared clock uses the replayed transport, pulse, cooling and readout durations and assumes
{trace["flightNs"]/1000:g} µs one way per classical message.</p>
<table><thead><tr><th>Module or bit</th><th>Event</th><th>Start (µs)</th><th>Finish (µs)</th></tr></thead>
<tbody>{''.join(timing)}</tbody></table>
<p>Replaying the actual rotation and entangling pulse angles in shared-clock order gave ideal
process fidelity {native["ideal_process_fidelity"]:.10f} on the sampled branch, with probability
{native["probability"]:.4f}. This simulation assumes ideal transport, cooling and idle storage.</p>
<ul>{''.join(links)}</ul><p>Instruction notes in both players show shared timestamps.
<a href="handoff.json">Download the routed handoff witness</a> ·
<a href="endpoints.json">Download both QCCDCert targets and certificates</a> ·
<a href="shared-clock.json">Inspect the Lean schedule</a>.</p>
<h2 id="bell-factory">Continuous Bell-pair production</h2><p>The serial simulation accepted {serial["accepted"]:,}
of {serial["distillations"]:,} distillations. With ideal local gates and symmetric links,
Lean proves that a bilateral (1,1) readout leaves a pure Bell pair with the sign determined by
the two heralds. At the modeled excitation of 0.198, its exact acceptance probability is
{numerator:,}/{denominator:,} ({numerator/denominator:.4%}) per distillation attempt, assuming
a common optical phase. <a href="factory-proof.json">Factory certificate</a></p>
<p>In a {continuous["seconds"]}-second run with four raw buffer places per endpoint,
the clocked pipeline delivered {continuous["delivered"]:,} pairs. With no consumer, its four-place
output store filled and blocked {idle["output_blocked_ticks"]:,} ticks. These are timing-model results
with a 325 µs distillation clock and idealized shuttle times. Both runs used seed 1.</p>"""
    from .distributed_designs import catalog, module_links
    from .distributed_programs import catalog as programs
    heading, studies = body.split("</h1>", 1)
    body = (heading + "</h1>" + programs(folder, put) + catalog(folder, put) + '<details id="experiments"><summary>Compiler experiments and verification results</summary>'
            + module_links(studies) + '</details><script>function revealExperiment(){var e=document.getElementById(location.hash.slice(1));'
            "if(e && e.closest('#experiments')){document.getElementById('experiments').open=true;e.scrollIntoView()}}"
            "addEventListener('hashchange',revealExperiment);revealExperiment();</script>")
    narrow = """@media(max-width:1000px){
            body #sitenav{height:auto;flex-wrap:wrap;row-gap:0}
            body #sitenav>a{height:32px}
        }"""
    guide = body.replace("<h1>Distributed Computation</h1>", '<h1>Distributed Computation: the guide</h1>'
                         '<p><a href="./">&larr; Back to the demos</a></p>', 1)
    put("distributed/guide.html", PAGE.format(title="Distributed Computation guide · QCCD Studio",
        style=STYLE, extra_css=narrow, body=guide), 1, "distributed")
    put("distributed/index.html", PAGE.format(title="Distributed Computation · QCCD Studio",
        style=STYLE, extra_css=narrow, body=demo_index(body)), 1, "distributed")


def demo_index(body):
    """The landing page: the machine chooser, then one row per experiment with its Designs.
    The experiments themselves are in guide.html beside it."""
    import html
    import re

    layers = re.search(r'<h2 id="programs">.*?(?=<h2)', body, re.S)[0]
    first = re.search(r'<h2 id="distributed-machines">.*?(?=<h2)', body, re.S)[0]
    first = layers + re.sub(r"<p>.*?</p>", "", first, count=1, flags=re.S)
    rows, seen = [], set(re.findall(r'href="(designs/[^"#]+/)"', first))
    for section in re.split(r"(?=<h2[ >])", body)[1:]:
        head = re.match(r'<h2(?: id="([^"]*)")?>(.*?)</h2>', section, re.S)
        if not head or head[1] in ("programs", "distributed-machines"):
            continue
        links = []
        for href in re.findall(r'href="(designs/[^"#]+/)"', section):
            if href not in seen:
                seen.add(href)
                links.append(f'<a href="{href}">{html.escape(href.split("/")[1])}</a>')
        if links:
            title = html.escape(re.sub(r"<[^>]+>", "", head[2]).strip())
            read = f' <a class="muted" href="guide.html#{head[1]}">Read</a>' if head[1] else ""
            rows.append(f'<tr><th scope="row">{title}{read}</th><td>{" &middot; ".join(links)}</td></tr>')
    missing = set(re.findall(r'href="(designs/[^"#]+/)"', body)) - seen
    if missing:
        raise ValueError(f"the demo index lost Designs: {sorted(missing)}")
    return ('<h1>Distributed Computation</h1>'
            '<p>Several QCCDs joined by Bell-pair factories, run on one clock. Open a Design and press Play; '
            'pause and click a factory, ion or shuttle to inspect it. Every Design shows its programs beside the ions, '
            'from the circuit to the pulses. '
            '<a href="guide.html">The guide</a> explains every experiment and its proofs.</p>'
            + first + '<h2 id="all-demos">All demos</h2><div class="tw"><table><thead><tr><th>Experiment</th>'
            '<th>Play a Design</th></tr></thead><tbody>' + "".join(rows) + "</tbody></table></div>")


if __name__ == "__main__":
    refresh()
