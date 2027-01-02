"""Run a matched five-module GHZ experiment on dual-loop and ladder hubs."""
import json
from shutil import copyfile
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from ..arch.generators import dual_loop, ladder
from ..distributed.admission import NATIVE_OPEN_SERVICE, certify, verification_session
from ..distributed.circuit_replay import check_clifford, simulate_output
from ..distributed.continuous import price_order, render_machine_design, render_timed_modules
from ..distributed.dispatch_order import timing_sweep
from ..distributed.controller_bundle import check_open_service_archive
from ..distributed.open_service import compare_open_service, replay_open_service, simulate_witnesses
from ..distributed.same_replay import same_replay
from .distributed_ghz_floorplans import EXAMPLES
from .distributed_h_tree import ASSETS, replay_design, write_archive

WIDTHS = (1, 4)
SOURCE = EXAMPLES / "h-tree-ghz5.qasm"
LADDER_PROOF = "ladder-open-service.zip"


def machine_for(lanes):
    machine = json.loads((EXAMPLES / "h-tree.machine.json").read_bytes())
    arch = json.loads((ASSETS.parent / "chain4.arch.json").read_bytes())
    arch.update(name="dual-loop-hub", description="Four outer loading traps feed an inner storage and gate loop.",
                geometry=dual_loop(7, couplings=[2, 4], data_zone="trap", corners="junction").to_json())
    machine["endpoints"][0] = dict(architecture=arch, gate="DT3", storage="DT1",
                                   ports=["AT1", "AT5", "AB1", "AB5"])
    machine["endpoints"][4] = json.loads((EXAMPLES / "feedback-parallel.machine.json").read_bytes())["endpoints"][0]
    ports = len(machine["endpoints"][0]["ports"])
    if type(lanes) is not int or not 1 <= lanes <= ports:
        raise ValueError(f"expected between one and {ports} preparation lanes")
    machine["factoryLanes"][0] = [i % lanes for i in range(ports)]
    return machine


def ladder_machine(lanes):
    from .distributed_wheel import machine_for as wheel_machine

    machine = wheel_machine("wheel-mixed")
    star = json.loads((EXAMPLES / "h-tree.machine.json").read_bytes())
    machine["links"] = star["links"]
    arch = json.loads((ASSETS.parent / "chain4.arch.json").read_bytes())
    arch.update(name="ladder7", description="Two rails joined at three rungs.",
                geometry=ladder(7, rungs=[1, 3, 5], site_zone="trap").to_json())
    ports = ["T0", "B0", "T6", "B6"]
    if type(lanes) is not int or not 1 <= lanes <= len(ports):
        raise ValueError("the ladder has four loading ports")
    machine["endpoints"][0] = dict(architecture=arch, gate="T4", storage="B2", ports=ports)
    machine["factoryLanes"][0] = [i % lanes for i in range(len(ports))]
    return machine


@verification_session()
def refresh():
    cache = {}
    for lanes in WIDTHS:
        write_archive(f"dual-loop-{lanes}", SOURCE.read_text(encoding="utf-8"), machine_for(lanes),
                      cache=cache, timing_trials=32)
        write_archive(f"ladder-star-{lanes}", SOURCE.read_text(encoding="utf-8"), ladder_machine(lanes),
                      cache=cache, timing_trials=32)
    compare_open_service(ASSETS / "ladder-star-4.zip", ASSETS / "ladder-star-1.zip", 750_000,
                         probe_ns=10**9, statevector=True, proof_out=ASSETS / LADDER_PROOF)


def compare_hubs(folder, put, family, hardware, title, description):
    rows, histories = [], []
    reference = None
    for lanes in WIDTHS:
        slug = f"{family}-{lanes}"
        machine, run, targets, prepared, nodes, starts, ready = replay_design(folder, slug)
        draws = [(j["gate"], j["prep"]["attempts"], j["m1"], j["m2"]) for j in run["jobs"] if j["prep"]]
        if (machine != hardware(lanes) or run["source"] != SOURCE.read_text(encoding="utf-8")
                or len(draws) != 4 or reference is not None and draws != reference):
            raise ValueError(f"{family} comparison requires matching circuit, machine and factory draws")
        reference = draws
        _, state = simulate_output(run, reference=False)
        zero = state.amp.get(0, 0)
        if (abs(abs(zero)**2 - 0.5) > 1e-10 or abs(state.amp.get(31, 0) - zero) > 1e-10
                or check_clifford(run, all_bell_signs=True)["signedBranches"] != 8**4):
            raise ValueError(f"{slug} failed the five-qubit GHZ or feedback check")
        with ZipFile(folder / f"{slug}.zip") as z:
            trials = json.loads(z.read("factory-histories.json"))
        if trials != timing_sweep({"nodes": nodes}, 32, 64, cached_proof=trials["timingProof"]):
            raise ValueError(f"{slug} timing trials differ from the compiled clock")
        times = {r["seed"]: r["dataReadyNs"] for r in trials["completed"]}
        if set(times) != set(range(32)):
            raise ValueError(f"incomplete {slug} factory timing sample")
        histories.append(times)
        with TemporaryDirectory() as frames:
            clock = render_timed_modules(run, targets, prepared, frames, nodes, starts)
            pulses = [(a, b) for a, b, _, x, y, kind, *_ in clock["network"] if kind == "factory" and "0" in (x, y)]
            peak = max(sum(a <= t < b for a, b in pulses) for t, _ in pulses)
            if len(pulses) != 4 or peak != lanes:
                raise ValueError(f"factory replay differs from the declared {slug} capacity")
            rel = f"distributed/designs/{slug}/index.html"
            other = next(n for n in WIDTHS if n != lanes)
            page = render_machine_design(run, frames, clock, folder.parent / rel,
                title=f"{title} with a {lanes}-lane Bell factory", description=description,
                related_designs=[(f"Play the {other}-lane hub", f"../{family}-{other}/")],
                reproduction=([("Circuit, machine, native programs and 32 factory timing trials", f"../../{slug}.zip")],
                              f"python -m zipfile -e {slug}.zip replay\n"
                              "python -m qccd.distributed compile-circuit replay/input.qasm replay/machine.json "
                              "--seed 2 --out run.json\npython -m qccd.distributed check-endpoints run.json "
                              "replay/native-programs.json --statevector --design design.html"))
            put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
        rows.append(f'<tr><td><a href="designs/{slug}/">{lanes}-lane factory</a></td><td>{peak}</td>'
                    f'<td>{ready/1e6:.3f} ms</td><td>{trials["medianDataReadyNs"]/1e6:.3f} ms</td>'
                    f'<td><a download href="{slug}.zip">Reproduce</a></td></tr>')
    serial, wide = histories
    return ('<div class="tw"><table><thead><tr><th>Play and debug</th><th>Peak pairs in preparation</th>'
            '<th>Data ready, seed 2</th><th>Median over 32 histories</th><th>Inputs and replay</th></tr></thead>'
            '<tbody>' + ''.join(rows) + '</tbody></table></div>'
            f'<p>With matched simulated Bell service times, four lanes finished earlier on '
            f'{sum(wide[i] < serial[i] for i in wide)} of 32 histories.</p>')


@verification_session()
def catalog(folder, put):
    description = ("Follow an accepted hub ion from one of four outer ports to DT1 on the inner loop, "
                   "then to the gate at DT3. The four partners travel through a racetrack, a docked ring, "
                   "a chain and a T-junction.")
    return ('<h2 id="dual-loop-hub">Two concentric ion rails, four loading ports</h2>'
            '<p>Four remote CNOTs create a five-qubit GHZ state. The hub loads Bell ions onto its outer rail '
            'and shuttles them to storage and a gate on the inner rail. The four other QCCDs use a racetrack, '
            'a docked ring, a chain and a T-junction. Choose a factory to play all five modules together.</p>'
            + compare_hubs(folder, put, "dual-loop", machine_for, "Dual-loop QCCD", description))


@verification_session()
def ladder_timing_note(folder):
    proof = copyfile(ASSETS / LADDER_PROOF, folder / LADDER_PROOF)
    with ZipFile(proof) as archive:
        packet, receipt, simulations = (json.loads(archive.read(name)) for name in
                                        ("witness.json", "receipt.json", "simulations.json"))
        for i, lanes in enumerate((4, 1)):
            design = (folder / f"ladder-star-{lanes}.zip").read_bytes()
            if archive.read(f"designs/{i}.zip") != design:
                raise ValueError("the public ladder Design differs from the timing comparison")
            check_open_service_archive(packet, i, design)
    if (packet["floors"] != [dict(job=i, minimumNs=750000) for i in range(1, 5)]
            or certify(packet, checker=NATIVE_OPEN_SERVICE) != receipt
            or not same_replay(simulations, simulate_witnesses(packet, receipt))):
        raise ValueError("ladder timing proof or retimed simulation differs from its published inputs")
    replay_open_service(packet, receipt)
    wide = receipt["dataReady"]["firstMinusSecond"]
    narrow = receipt["dataReady"]["secondMinusFirst"]
    if wide["status"] != "finite" or wide["maximumDifferenceNs"] <= 0 or narrow["status"] != "unbounded":
        raise ValueError("the timing claims no longer describe these compiled ladder schedules")
    waits = ", ".join(str(t) for _, t in wide["durations"])
    durations = dict(wide["durations"])
    first_gates = []
    for plan in packet["plans"]:
        order = [dict(n, ns=durations[n["job"]]) if n["kind"] == "factory" else n for n in plan]
        _, starts = price_order(order, estimate=False)
        first_gates.append(min(t + n["ns"] for n, t in zip(order, starts, strict=True)
                               if n["kind"] == "done" and n["job"] in durations))
    return ('<h3 id="ladder-service-bound">Can the one-lane ladder finish first?</h3>'
            '<p>Yes. Keep the compiled instruction orders and detector outcomes fixed. Let each Bell '
            'preparation take any whole number of nanoseconds from 750,000 upward. Under those assumptions, '
            f'the largest possible four-lane delay is <strong>{wide["maximumDifferenceNs"]/1e6:.3f} ms</strong>. '
            f'For example, give the four requests durations of {waits} ns in source order. '
            f'The one-lane program has its data ready at {wide["rightNs"]/1e6:.6f} ms and '
            f'the four-lane program at {wide["leftNs"]/1e6:.6f} ms. The instruction orders matter here. '
            f'The one-lane program completes its first remote gate at {first_gates[1]/1e6:.6f} ms. '
            f'The four-lane program completes its first remote gate at {first_gates[0]/1e6:.6f} ms. '
            'Lean checks the bound and the native programs at these times. The statevector simulator '
            'also replays both programs with the data qubits entangled with a reference. '
            'These times are for the compiled programs, before the one 18 µs swap that each ladder needs '
            '(<a href="#recorded-swaps">why</a>).</p>'
            '<p>In the other direction there is no finite bound. Given any proposed delay, the checker '
            'constructs a finite service history that makes the one-lane program fall further behind.</p>'
            f'<details><summary>Reproduce the timing proof</summary><p><a href="{LADDER_PROOF}" download>'
            'Download both compiled machines, the Lean checker and the witness histories</a>. '
            'Extract the proof and replay it against the recorded QCCDCert version.</p>'
            f'<pre>python -m zipfile -e {LADDER_PROOF} ladder-proof\n'
            'python ladder-proof/replay.py path/to/QCCDCert</pre><p>To simulate the native pulses at '
            'each witness time, run the QCCD compiler on the two extracted designs.</p>'
            '<pre>python -m qccd.distributed compare-open-service ladder-proof/designs/0.zip '
            'ladder-proof/designs/1.zip --minimum-ns 750000 --probe-ns 1000000000 '
            '--statevector --out timing.json</pre></details>')


PORTFOLIO = (("ladder-star-4", "Ladder, four lanes"), ("ladder-star-1", "Ladder, one lane"),
             ("dual-loop-4", "Dual loop, four lanes"))
PORTFOLIO_PROOF = "ghz5-open-portfolio.zip"


def refresh_portfolio():
    from ..distributed.open_service import select_open_portfolio

    return select_open_portfolio([ASSETS / f"{slug}.zip" for slug, _ in PORTFOLIO], 750_000, probe_ns=10**9,
                                 statevector=True, proof_out=ASSETS / PORTFOLIO_PROOF)


@verification_session()
def portfolio_note(folder, objective="dataReady"):
    from ..distributed.open_service import replay_open_portfolio

    proof = copyfile(ASSETS / PORTFOLIO_PROOF, folder / PORTFOLIO_PROOF)
    with ZipFile(proof) as archive:
        packet, receipt = (json.loads(archive.read(n)) for n in ("witness.json", "receipt.json"))
        for i, (slug, _) in enumerate(PORTFOLIO):
            design = (ASSETS / f"{slug}.zip").read_bytes()
            if archive.read(f"designs/{i}.zip") != design:
                raise ValueError("a public Design differs from the portfolio comparison")
            check_open_service_archive(packet, i, design)
    if packet["floors"] != [dict(job=i, minimumNs=750000) for i in range(1, 5)]:
        raise ValueError("portfolio floors differ from the published claim")
    replay_open_portfolio(packet, receipt)
    result = receipt[objective]
    win = result["selected"]

    def cell(row):
        d = row["maxDelayNs"]
        return "no finite bound" if d is None else f"{d/1e6:.6f} ms"

    rows = "".join(
        f'<tr><td><a href="designs/{slug}/">{name}</a>{" <strong>(selected)</strong>" if i == win else ""}</td>'
        f'<td>{cell(result["rows"][i])}</td><td>{cell(receipt["allReturned"]["rows"][i])}</td></tr>'
        for i, (slug, name) in enumerate(PORTFOLIO))
    name = PORTFOLIO[win][1]
    loss = result["maxDelayNs"]
    loss_text = ("no finite bound" if loss is None else
                 f"at most <strong>{loss/1e6:.6f} ms</strong> later than the fastest of the three")
    return ('<h3 id="ghz5-open-portfolio">Which machine to install before the Bell waits are known?</h3>'
            '<p>Three compiled machines run the same five-qubit GHZ circuit '
            '(<code>h-tree-ghz5.qasm</code>, four remote CNOTs): the ladder with four preparation lanes, '
            'the ladder with one lane, and the dual-loop hub with four lanes. Their archives carry the same '
            'four source Bell requests and the same detector outcomes. Each request may take any whole number '
            'of nanoseconds from 750,000 upward. Feedback uses the recorded outcomes and the compiled '
            'instruction order of each machine is kept fixed. '
            f'The selector picks the machine whose worst loss against every other candidate is smallest, '
            f'for the time the data is ready. It picks the <strong>{name}</strong>: for every Bell history '
            f'within the floors, it finishes {loss_text}.</p>'
            '<div class="tw"><table><thead><tr><th>Play the Design</th><th>Worst delay, data ready</th>'
            '<th>Worst delay, all ions returned</th></tr></thead><tbody>' + rows + '</tbody></table></div>'
            '<p>Lean computes each worst delay exactly. A finite value comes with a Bell history that attains '
            'it. "No finite bound" comes with a history that exceeds any requested delay (here one second). '
            'The compiler replays every native program at those times and simulates its statevector. '
            'The delays are for the compiled programs, before their 18 µs swaps: one in each ladder and '
            'six in the dual loop (<a href="#recorded-swaps">why</a>).</p>'
            f'<details><summary>Reproduce the selection</summary><p><a href="{PORTFOLIO_PROOF}" download>'
            'Download the input circuit and machines (inside each compiled Design), the Lean checker, '
            'receipt and witness histories</a>. Replay it against the recorded QCCDCert version.</p>'
            f'<pre>python -m zipfile -e {PORTFOLIO_PROOF} portfolio\n'
            'python portfolio/replay.py path/to/QCCDCert</pre><p>To select again and simulate the native '
            'programs at every witness:</p>'
            '<pre>python -m qccd.distributed select-open-service portfolio/designs/0.zip '
            'portfolio/designs/1.zip portfolio/designs/2.zip --minimum-ns 750000 --probe-ns 1000000000 '
            '--statevector --out selection.json</pre></details>')


@verification_session()
def ladder_catalog(folder, put):
    description = ("The ladder receives Bell ions at its four rail ends. Follow a shuttle from a loading "
                   "port to storage at B2 and the gate at T4. Its partners travel through a comb, "
                   "racetrack, chain and figure-eight.")
    return ('<h2 id="ladder-star">A ladder, comb, racetrack, chain and figure-eight</h2>'
            '<p>Four remote CNOTs prepare a five-qubit GHZ state. The ladder has two seven-trap rails '
            'joined by three rungs. Its four end ports can share one preparation lane or each have their own. '
            'The other factories have three, two, one and two lanes respectively. Play either Design '
            'to follow the same four Bell requests across the entire machine.</p>'
            + compare_hubs(folder, put, "ladder-star", ladder_machine, "Seven-column ladder", description)
            + ladder_timing_note(folder) + portfolio_note(folder))
