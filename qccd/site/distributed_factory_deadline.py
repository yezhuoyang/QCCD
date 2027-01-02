"""Joint Design for sizing the Bell factories against a native completion deadline."""
import json
from pathlib import Path
from hashlib import sha256
from random import Random
from shutil import copyfile
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from ..distributed.admission import CHANNEL_PROFILE, SERVICE_MARGIN, certify, run_bytes, verification_session
from ..distributed.channel_profile import select_channel_profile, simulate_profile
from ..distributed.controller_bundle import check_profile_program
from ..distributed.factory_deadline import check_deadline, compile_deadline, write_selection
from ..distributed.native_sequence import check_sequence, clock_at_services, sample_clock
from ..distributed.same_replay import same_replay
from ..distributed.service_margin import prove_service_margin, simulate_boundary
from .distributed_round_ports import ASSETS, CAP, SOURCE, machine
from . import distributed_round_ports as ports

SLUG = "factory-deadline"
PROOF = f"{SLUG}-proof.zip"
PROGRAM = f"{SLUG}-controller.zip"
SHARED = f"{SLUG}-shared"
DEADLINE = 10_000_000
RELAXED = 16_000_000
RELAXED_PROOF = f"{SLUG}-16ms.zip"
MARGIN = "factory-service-margin.zip"


def channel_profile(slow):
    return {"defaultNs": 1_000_000, "channels": [[slow, 8_000_000]]}


def channel_archive(slow):
    return f"racetrack-slow-channel-{slow}.zip"


CHANNEL_TRIALS = "racetrack-channel-trials.json"


def paired_channel_trials(programs, profile, worst):
    """Match each physical request by its source gate, channel and three signed readouts."""
    banks = []
    requests = [(0, (0, 1)), (1, (2, 3))]
    for p in programs:
        bank_id, = p["order"]
        indexed = {}
        for i, case in enumerate(p["banks"][bank_id]):
            clock = case["clock"]
            calls = {}
            for event in clock["nodes"]:
                if event["kind"] == "factory":
                    lock, = [s for s in event["locks"] if s.startswith("optical/")]
                    j = event["job"]
                    job = case["circuit"]["jobs"][j]
                    if job["gate"]["name"] != "CX":
                        raise ValueError("unexpected gate in the two-CNOT trial")
                    key = int(lock.split("/")[1]), tuple(job["gate"]["wires"])
                    if key in calls:
                        raise ValueError("duplicate source gate on a trial channel")
                    calls[key] = j, 4*int(job["negative"]) + 2*int(job["m1"]) + int(job["m2"])
            if sorted(calls) != requests:
                raise ValueError("the trial controllers must use the same physical links and logical gates")
            key = tuple(calls[r][1] for r in requests)
            if key in indexed:
                raise ValueError("duplicate signed execution for a trial")
            indexed[key] = i, clock, [calls[r][0] for r in requests]
        if len(indexed) != 64:
            raise ValueError("the two-CNOT trial requires every signed outcome")
        banks.append(indexed)
    rng = Random(2027)
    caps = dict(profile["channels"])
    trials = []
    for _ in range(128):
        signs = tuple(rng.randrange(8) for _ in requests)
        service = [rng.randrange(caps.get(channel, profile["defaultNs"]) + 1) for channel, _ in requests]
        finishes, arms = [], []
        for bank, bound in zip(banks, worst, strict=True):
            arm, clock, jobs = bank[signs]
            _, t = clock_at_services(clock, dict(zip(jobs, service, strict=True)))
            if t > bound:
                raise ValueError("bounded service sample exceeded the certified worst finish")
            finishes.append(t)
            arms.append(arm)
        trials.append(dict(signedByChannel=signs, serviceNs=service, arms=arms, finishNs=finishes))
    return trials


def template():
    m = machine(4, "lane-aware")
    m["endpoints"][1]["ports"] = ["S2", "S6"]
    m["slots"][1] = 2
    del m["factoryLanes"]
    return m


@verification_session()
def refresh():
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "template.json"
        path.write_bytes(run_bytes(template()))
        compile_deadline(SOURCE, path, DEADLINE, ASSETS / PROOF, bell_bound_ns=CAP)
        programs = [Path(tmp) / name for name in (f"{SHARED}.zip", PROGRAM)]
        with ZipFile(ASSETS / PROOF) as bundle:
            for member, program in zip(("alternatives/3.zip", "selected.zip"), programs, strict=True):
                program.write_bytes(bundle.read(member))
        source = Path(tmp) / "input.qasm"
        source.write_text(SOURCE, encoding="utf-8")
        prove_service_margin(source, programs, DEADLINE, ASSETS / MARGIN, simulate=True)
        profiles = []
        for slow in (0, 1):
            bounds = Path(tmp) / f"profile-{slow}.json"
            bounds.write_bytes(run_bytes(channel_profile(slow)))
            profiles.append((bounds, ASSETS / channel_archive(slow)))
        select_channel_profile(source, [ASSETS / ports.PROGRAM, programs[1]], *profiles[0],
                               also=profiles[1:], simulate=True)


@verification_session()
def channel_study(folder):
    rows, winners, trials = [], [], []
    programs = [ASSETS / ports.PROGRAM, folder / PROGRAM]
    for slow in (0, 1):
        filename = channel_archive(slow)
        path = folder / filename
        copyfile(ASSETS / filename, path)
        with ZipFile(path) as z:
            packet, receipt, sims = (json.loads(z.read(key)) for key in
                                     ("witness.json", "receipt.json", "simulations.json"))
            if (packet["source"] != SOURCE or packet["profile"] != channel_profile(slow) or
                    certify(packet, checker=CHANNEL_PROFILE) != receipt):
                raise ValueError("optical profile comparison differs from the native circuit or channel bounds")
            index = receipt["selectedInput"]
            check_profile_program(packet, receipt, programs[index])
            if z.read("selected.zip") != programs[index].read_bytes():
                raise ValueError("packaged winner differs from the playable controller")
        times, native_programs = [], []
        for candidate, program, row, saved in zip(packet["candidates"], programs, receipt["controllers"],
                                                  sims, strict=True):
            with ZipFile(program) as z:
                native = json.loads(z.read("sequence.json"))
                original = json.loads(z.read("receipt.json"))
            replay = simulate_profile(native, original, packet["profile"], row)
            if (candidate["archiveSha256"] != sha256(program.read_bytes()).hexdigest() or
                    native != candidate["program"] or not same_replay(saved, replay)):
                raise ValueError("channel profile statevector replay differs from the comparison")
            times.append(row["worstNs"])
            native_programs.append(native)
        sample = paired_channel_trials(native_programs, packet["profile"], times)
        trials.append(dict(profile=packet["profile"], runs=sample))
        faster = sum(r["finishNs"][index] < r["finishNs"][1-index] for r in sample)
        winner = (ports.SLUG, SLUG)[index]
        winners.append(winner)
        rows.append(f'<tr><th scope="row">Channel {slow}</th><td>{times[0]/1e6:.3f} ms</td>'
                    f'<td>{times[1]/1e6:.3f} ms</td><td><a href="designs/{winner}/">Play the '
                    f'{("three", "two")[index]}-port Design</a> · <a href="{filename}" download>Reproduce</a></td>'
                    f'<td>{faster} / {len(sample)}</td></tr>')
    if len(set(winners)) != 2:
        raise ValueError("the racetrack comparison requires two different optimum controllers")
    (folder / CHANNEL_TRIALS).write_bytes(run_bytes(dict(seed=2027, controllerOrder=[ports.SLUG, SLUG], trials=trials)))
    return ('<h3 id="channel-service-bounds">Which racetrack wins when one optical channel slows?</h3>'
            '<p>Both controllers execute the same two CNOTs on a chain, racetrack and docked ring. '
            'The racetrack has two preparation lanes. One controller can use three loading ports and '
            'the other can use two. The chain uses channel 0 and the ring uses channel 1. '
            'Give one optical channel up to 8 ms per pair and the other up to '
            '1 ms. The timing columns give the exact worst completion time over all signed executions.</p>'
            '<div class="tw"><table><thead><tr><th>Channel with the 8 ms bound</th>'
            '<th>Three-port controller</th><th>Two-port controller</th><th>Fastest guarantee</th>'
            '<th>Winner faster in paired trials</th>'
            '</tr></thead><tbody>' + ''.join(rows) + '</tbody></table></div>'
            '<p>Each paired trial gives both machines the same signed outcomes and preparation times for '
            'the same logical gates. Trials sample each channel uniformly within its bound. '
            f'<a href="{CHANNEL_TRIALS}" download>Download the 256 paired simulations</a>.</p>'
            '<p>Play opens the joint machine on its recorded herald history. Each proof download includes '
            'the winning native program and a statevector replay at the channel bounds.</p>'
            '<details><summary>Reproduce the channel comparison</summary>'
            f'<p>Download the <a href="{ports.PROGRAM}" download>three-port</a> and '
            f'<a href="{PROGRAM}" download>two-port</a> native programs.</p>'
            f'<pre><code>python -m zipfile -e {channel_archive(0)} comparison\n'
            f'python -m qccd.distributed select-channel-profile comparison/input.qasm {ports.PROGRAM} {PROGRAM} '
            '--profile comparison/profile.json --simulate --out result.zip</code></pre></details>')


@verification_session()
def service_study(folder):
    path = folder / MARGIN
    copyfile(ASSETS / MARGIN, path)
    with ZipFile(path) as proof:
        packet = json.loads(proof.read("witness.json"))
        saved = json.loads(proof.read("receipt.json"))
        simulations = json.loads(proof.read("simulations.json"))
    if (packet["source"] != SOURCE or packet["deadlineNs"] != DEADLINE or
            run_bytes(certify(packet, checker=SERVICE_MARGIN)) != run_bytes(saved)):
        raise ValueError("service tolerance differs from the checked circuit or deadline")
    rows = []
    for candidate, row, traces, slug, archive, name in zip(packet["candidates"], saved["controllers"],
            simulations, (SHARED, SLUG), (f"{SHARED}.zip", PROGRAM),
            ("Shared lane", "Independent lanes"), strict=True):
        program = folder / archive
        if row["status"] != "finite" or candidate["archiveSha256"] != sha256(program.read_bytes()).hexdigest():
            raise ValueError("service comparison requires the two published native controllers")
        with ZipFile(program) as z:
            pulses = json.loads(z.read("sequence.json"))
            receipt = json.loads(z.read("receipt.json"))
        if (pulses != candidate["program"] or
                not same_replay(traces, simulate_boundary(pulses, receipt, row))):
            raise ValueError("signed boundary simulation differs from the published controller")
        rows.append(f'<tr><th scope="row"><a href="designs/{slug}/">{name}</a></th>'
                    f'<td>{row["maximumBellNs"]:,} ns</td><td>{row["maxFinishNs"]:,} ns</td>'
                    f'<td>{row["nextFinishNs"]:,} ns</td></tr>')
    return ('<h3 id="bell-service-tolerance">How long can Bell preparation take?</h3>'
            '<p>Keep the two native programs and the 10 ms deadline fixed. Lean finds the longest '
            'per-request preparation time that still guarantees completion for every signed outcome. '
            'The last column replays a specific signed execution with each request taking one '
            'nanosecond longer. Statevector simulation also checks the source circuit on both sides '
            'of each cutoff.</p><div class="tw"><table><thead><tr><th>Joint Design</th>'
            '<th>Maximum Bell service time</th><th>Worst finish at limit</th>'
            '<th>Worst finish at limit + 1 ns</th></tr></thead><tbody>' + ''.join(rows) +
            '</tbody></table></div><details><summary>Reproduce the service limits</summary>'
            f'<p><a href="{MARGIN}" download>Download the Lean proof, signed arm indices and simulations</a>. '
            f'Download the <a href="{SHARED}.zip" download>shared-lane</a> and '
            f'<a href="{PROGRAM}" download>independent-lane</a> native controllers to replay the comparison.</p>'
            f'<pre><code>python -m zipfile -e {MARGIN} margin\n'
            f'python -m qccd.distributed prove-service-margin margin/input.qasm {SHARED}.zip {PROGRAM} '
            f'--deadline-ns {DEADLINE} --simulate --out reproduced.zip</code></pre></details>')


@verification_session()
def catalog(folder, put):
    proof, playable = folder / PROOF, folder / PROGRAM
    copyfile(ASSETS / PROOF, proof)
    with TemporaryDirectory() as tmp:
        source, machine_file = Path(tmp) / "input.qasm", Path(tmp) / "template.json"
        source.write_text(SOURCE, encoding="utf-8")
        machine_file.write_bytes(run_bytes(template()))
        decision = check_deadline(proof, expected_deadline=DEADLINE, expected_bell_bound=CAP,
                                  templates=[machine_file], source_file=source, selected_out=playable)
    if decision["minimumLanes"] != 4 or [b["lanes"] for b in decision["budgets"]] != [3, 4]:
        raise ValueError("the racetrack comparison requires a three-lane alternative and four-lane winner")
    shared = folder / f"{SHARED}.zip"
    with ZipFile(proof) as z:
        shared.write_bytes(z.read("alternatives/3.zip"))
        packet = json.loads(z.read("witness.json"))
    relaxed = write_selection(dict(packet, tiers=packet["tiers"][:1], deadlineNs=RELAXED),
                              folder / RELAXED_PROOF, {3: shared})
    if relaxed["minimumLanes"] != 3:
        raise ValueError("the smaller factory must meet the relaxed deadline")
    rows, trials, channels = [], {}, {}
    for slug, archive, name, other, budget in zip(
            [SHARED, SLUG], [shared, playable], ["Shared lane", "Independent lanes"],
            [SLUG, SHARED], decision["budgets"], strict=True):
        rel = f"distributed/designs/{slug}/index.html"
        page = folder.parent / rel
        page.parent.mkdir(parents=True, exist_ok=True)
        checked = check_sequence(archive, factory_seed=17, simulate_all=64, design=page,
                                 design_title=f"{name} at the racetrack Bell factory",
                                 archive_href=f"../../{archive.name}",
                                 related_designs=[("Play the other racetrack factory", f"../{other}/"),
                                                  ("Factory sizing proof", f"../../#{SLUG}")])
        process = checked["exhaustiveSimulation"]
        if (process["branches"] != 64 or process["minimumProcessFidelity"] < 1 - 1e-10 or
                checked["worstBlockSumNs"] != budget["worstNs"]):
            raise ValueError("deadline demo disagrees with native signed-controller simulation")
        with ZipFile(archive) as z:
            program = json.loads(z.read("sequence.json"))
        count = budget["lanes"]
        channels[count] = process
        trials[count] = [sample_clock(program, checked, seed) for seed in range(32)]
        if trials[count][17]["elapsedNs"] != checked["replay"]["elapsedNs"]:
            raise ValueError("the playback differs from its sampled factory history")
        on_time = sum(r["elapsedNs"] <= DEADLINE for r in trials[count])
        rows.append(f'<tr><th scope="row"><a href="designs/{slug}/">{name}</a></th><td>{count}</td>'
                    f'<td>{budget["worstNs"]/1e6:.6f} ms</td><td>{checked["replay"]["elapsedNs"]/1e6:.6f} ms</td>'
                    f'<td>{on_time} / 32</td></tr>')
        put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
    if any((a["serviceNs"], a["outcomes"]) != (b["serviceNs"], b["outcomes"])
           for a, b in zip(trials[3], trials[4], strict=True)):
        raise ValueError("the compared hardware must replay identical factory histories")
    simulation_file = f"{SLUG}-trials.json"
    (folder / simulation_file).write_bytes(run_bytes(dict(
        bellBoundNs=CAP, deadlineNs=DEADLINE, statevectorByLaneCount=channels, trialsByLaneCount=trials)))
    bounds = sum(all(t <= CAP for t in r["serviceNs"]) for r in trials[4])
    return (f'<h2 id="{SLUG}">How many Bell lanes meet the deadline?</h2>'
            f'<p><a href="designs/{SLUG}/">Play two remote CNOTs on a chain, racetrack and docked ring.</a> '
            'Each outer module has one optical port. The compiler can wire the two racetrack ports to a '
            'shared lane or give each its own lane. Both gates use different data ions. Press Play to follow '
            'their factory ions and shuttles together, or pause and click one to inspect its instruction.</p>'
            f'<p>The completion deadline is {DEADLINE/1e6:g} ms, assuming each requested Bell pair is ready '
            f'within {CAP/1e6:g} ms. Lean checks the installed controllers and every cheaper port wiring. '
            f'The smallest passing configuration uses {decision["minimumLanes"]} lanes across the three QCCDs. '
            f'With a {RELAXED/1e6:g} ms deadline, a shared lane at the hub suffices and the total drops to '
            f'{relaxed["minimumLanes"]}. <a href="{RELAXED_PROOF}" download>Replay the relaxed deadline proof</a>.</p>'
            '<div class="tw"><table><thead><tr><th>Joint Design</th><th>Total installed lanes</th>'
            '<th>Best certified completion bound</th><th>Simulated finish, seed 17</th>'
            '<th>Trials meeting deadline</th></tr></thead><tbody>' +
            ''.join(rows) + '</tbody></table></div>'
            '<p>Statevector replay checked all 64 signed outcomes on both machines. Of 32 matched '
            f'factory histories, {bounds} met the per-pair service assumption. '
            f'<a href="{simulation_file}" download>Download the statevector results and timing trials</a>.</p>'
            f'<details><summary>Reproduce the factory sizing decision</summary><p><a href="{PROOF}" download>'
            'Download the editable floorplan, circuit, native controller and Lean proof</a>.</p>'
            f'<pre><code>python -m zipfile -e {PROOF} sizing\n'
            'python -m qccd.distributed codesign-native-sequence sizing/input.qasm --machines sizing/template.json '
            f'--factory-deadline-ns {DEADLINE} --bell-bound-ns {CAP} --out decision.zip\n'
            'python -m qccd.distributed check-native-codesign decision.zip --selected-out native.zip\n'
            'python -m qccd.distributed check-native-sequence native.zip --factory-seed 17 --simulate-all 64 '
            '--design design.html</code></pre></details>' + service_study(folder) + channel_study(folder))
