"""Run the same input circuit before and after legally moving independent source gates."""
import json
from hashlib import sha256
from shutil import copyfile
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from ..distributed.admission import verification_session
from ..distributed.circuit import gates_qasm
from ..distributed.native_sequence import check_sequence, compile_sequence
from .distributed_partial import ASSETS, EXAMPLES

CASES = {
    "paired-cnot-order": ("relay-and-independent-cnot", "Three remote CNOTs on five QCCDs"),
    "independent-source": ("parallel-native-sequence", "Two independent circuits on four QCCDs"),
    "independent-before-relay": ("relay-and-independent-cnot", "One direct CNOT and one relayed CNOT"),
}
RELAY = "independent-before-relay"
RELAY_MACHINE = EXAMPLES / "relay-and-independent-cnot.machine.json"
CAP = 5_000_000
LONG_PROOF = "independent-128-proof.zip"
CHANNEL_PROOF = "independent-128-channel-profile.zip"


def repeated_source():
    return gates_qasm(4, [g for a, b in ((0, 1), (2, 3)) for _ in range(128)
                          for g in (dict(name="H", wires=[a]), dict(name="CX", wires=[a, b]))])


@verification_session()
def refresh():
    from .distributed_machine_batches import refresh as refresh_machine_batches
    refresh_machine_batches()
    for slug, (library, _) in CASES.items():
        source = (EXAMPLES / f"{slug}.qasm").read_text(encoding="utf-8")
        installed = ASSETS / f"{library}.zip"
        program = ASSETS / f"{slug}.zip"
        compile_sequence(source, [], program, None, library=installed, route_library=slug == RELAY,
                         bell_bound_ns=CAP)
        if slug == RELAY:
            from ..distributed.circuit import compile_circuit
            from ..distributed.native_codesign import prove_compiled_controllers
            from ..distributed.sequence_synthesis import synthesize_sequence
            machine = json.loads(RELAY_MACHINE.read_bytes())
            synthesize_sequence(source, machine, ASSETS / f"{slug}-machine.zip", 64, bell_bound_ns=CAP,
                                batch_order="early", relay_run=compile_circuit(source, machine, seed=2))
            with TemporaryDirectory() as tmp:
                literal = Path(tmp) / "literal.zip"
                compile_sequence(source, [], literal, None, library=installed, route_library=True,
                                 commute_independent=False, bell_bound_ns=CAP)
                prove_compiled_controllers(source, [program, literal], ASSETS / f"{slug}-controllers.zip")
    compile_sequence(repeated_source(), [], ASSETS / "independent-128.zip", None,
                     library=ASSETS / "parallel-native-sequence.zip", bell_bound_ns=CAP)
    from ..distributed.channel_profile import select_channel_profile
    from .distributed_factory_deadline import channel_profile
    with TemporaryDirectory() as tmp:
        qasm, profile = Path(tmp) / "input.qasm", Path(tmp) / "profile.json"
        qasm.write_text(repeated_source(), encoding="utf-8")
        profile.write_text(json.dumps(channel_profile(0)), encoding="utf-8")
        select_channel_profile(qasm, [ASSETS / "independent-128.zip"], profile, ASSETS / CHANNEL_PROOF, simulate=True)
    from .distributed_batch_order import refresh as refresh_batch_order
    refresh_batch_order()
    from .distributed_critical_rounds import refresh as refresh_critical_rounds
    refresh_critical_rounds()
    from .distributed_round_ports import refresh as refresh_round_ports
    refresh_round_ports()


@verification_session()
def render_example(folder, put, slug):
    _, title = CASES[slug]
    source = EXAMPLES / f"{slug}.qasm"
    archive = copyfile(ASSETS / f"{slug}.zip", folder / f"{slug}.zip")
    copyfile(source, folder / source.name)
    rel = f"distributed/designs/{slug}/index.html"
    page = folder.parent / rel
    page.parent.mkdir(parents=True, exist_ok=True)
    proof_file = f"{slug}-proof.zip"
    related = ([("Play the five-QCCD wheel", "../wheel-mixed/"),
                ("Compare a four-lane dual-loop hub", "../dual-loop-4/")] if slug == RELAY else ())
    result = check_sequence(archive, source_file=source, design=page, factory_seed=17, design_title=title,
                            archive_href=f"../../{slug}.zip", source_order_proof_out=folder / proof_file,
                            related_designs=related, simulate_all=32768 if slug == RELAY else None)
    put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
    return result


@verification_session()
def describe_example(folder, slug, result, *, machine_result=None, portfolio_result=None):
    library, title = CASES[slug]
    source = folder / f"{slug}.qasm"
    archive = folder / f"{slug}.zip"
    proof_file = f"{slug}-proof.zip"
    proof, replay = result["sourceOrder"], result["replay"]
    if (not proof["reordered"] or len(proof["order"]) != result["blocks"] or replay["peakBellPairs"] != 2
            or replay["processFidelity"] < 1-1e-10):
        raise ValueError(f"{slug} failed its independent gate order or native simulation check")
    baseline = proof["sourceOrderCover"]
    extra_download = ""
    machine_replay = ""
    route = " --route" if slug == RELAY else ""
    verify_all = " --simulate-all 32768" if slug == RELAY else ""
    if slug == RELAY:
        from ..distributed.admission import CONTROLLER_PORTFOLIO, certify, receipt_matches
        from ..distributed.native_sequence import sample_clock, sequence_draws
        from ..distributed.trace_cover import matched_source_order_time
        bundle = copyfile(ASSETS / f"{slug}-controllers.zip", folder / f"{slug}-controllers.zip")
        compiled_machine = copyfile(ASSETS / f"{slug}-machine.zip", folder / f"{slug}-machine.zip")
        if machine_result is None:
            machine_result = check_sequence(compiled_machine, source_file=source, original_machine=RELAY_MACHINE)
        with ZipFile(compiled_machine) as z:
            declared = json.loads(z.read("receipt.json"))
            if (machine_result["run_sha256"] != declared["run_sha256"]
                    or z.read("input.qasm").decode() != source.read_text(encoding="utf-8")
                    or json.loads(z.read("input-machine.json")) != json.loads(RELAY_MACHINE.read_bytes())):
                raise ValueError("machine replay differs from the distributed example")
        consumption = machine_result["relayConsumption"]
        if (machine_result["theorem"] != "QCCD.Distributed.RoutedSequence.ordered_relay_channel"
                or consumption["nativeTheorem"] != "QCCD.Distributed.OrderedRelayCost.original_requests"
                or not consumption["attained"] or consumption["lowerBound"] != 5):
            raise ValueError("generated hardware program did not certify all five original Bell requests")
        with ZipFile(bundle) as z:
            witness = z.read("witness.json")
            packet = json.loads(witness)
            saved = json.loads(z.read("receipt.json"))
        selected = certify(packet, checker=CONTROLLER_PORTFOLIO) if portfolio_result is None else portfolio_result
        with ZipFile(archive) as z:
            winner = json.loads(z.read("sequence.json"))
        if (not receipt_matches(saved, selected, CONTROLLER_PORTFOLIO) or selected["run_sha256"] != sha256(witness).hexdigest()
                or packet["source"] != source.read_text(encoding="utf-8")
                or selected["costs"] != [proof["costNs"], baseline["cost"]] or selected["selectedInput"] != 0
                or packet["inputs"][0]["program"] != winner or result["sourceDataQubits"] != 4
                or result["dataQubits"] != 5 or result["remoteCalls"] != 5
                or result["theorem"] != "QCCD.Distributed.RoutedSequence.ordered_relay_channel"
                or result["exhaustiveSimulation"]["branches"] != 32768
                or result["exhaustiveSimulation"]["minimumProcessFidelity"] < 1 - 1e-10):
            raise ValueError("the relay comparison differs from the two original-source controllers")
        earlier = 0
        for seed in range(32):
            parallel = sample_clock(winner, result, seed)["elapsedNs"]
            literal = matched_source_order_time(winner, baseline["order"], *sequence_draws(winner, seed))
            if literal is None:
                raise ValueError("the two schedules have different physical Bell requests")
            earlier += parallel < literal
        story = ('Four input wires occupy a five-QCCD machine. A T-junction has two factory lanes, '
                 'and one racetrack has three. The docked ring, chain and second racetrack each have '
                 'one lane. The second CNOT uses four link operations '
                 'and restores the fifth ion to its incoming state. An independent CNOT can prepare its '
                 f'Bell pair alongside a relay hop. At the 5 ms service bound, the minimum block sum '
                 f'falls from {baseline["cost"]/1e6:.3f} to {proof["costNs"]/1e6:.3f} ms. '
                 f'With the same seed-17 preparation times and readouts, the original order finishes at '
                 f'{replay["matchedSourceOrderNs"]/1e6:.6f} ms and the parallel order at '
                 f'{replay["elapsedNs"]/1e6:.6f} ms. The parallel schedule finishes earlier in '
                 f'{earlier} of 32 matched simulations. Statevector simulation follows '
                 'all 32,768 signed histories with a reference for every resident wire, including the relay.')
        story += (f' Compiling directly from the editable machine produces {machine_result["blocks"]} blocks. '
                  f'Lean checks all {consumption["checkedNativeArms"]} native arms and proves that the '
                  f'{consumption["scheduledPairs"]} Bell requests attain the minimum for this placement.')
        extra_download = f' · <a href="{bundle.name}" download>Original circuit and both native controller proofs</a>'
        extra_download += f' · <a href="{compiled_machine.name}" download>Editable machine and generated controllers</a>'
        machine_replay = (f'\n\npython -m qccd.distributed compile-native-sequence {source.name} --library {library}.zip '
                          f'--route --source-line-order --bell-bound-ns {CAP} --out original-order.zip\n'
                          f'python -m zipfile -e {compiled_machine.name} machine\n'
                          f'python -m qccd.distributed compile-circuit {source.name} machine/input-machine.json '
                          '--seed 2 --out route.json\n'
                          f'python -m qccd.distributed compile-native-sequence {source.name} --machine machine/input-machine.json '
                          f'--relay-run route.json --batch-order early --block-limit 64 --bell-bound-ns {CAP} --out generated.zip\n'
                          f'python -m qccd.distributed check-native-sequence generated.zip --source {source.name} '
                          '--machine machine/input-machine.json --factory-seed 17 --simulate-all 32768 --design generated.html')
    elif slug == "paired-cnot-order":
        if baseline["cost"] <= proof["costNs"] or replay["matchedSourceOrderNs"] <= replay["elapsedNs"]:
            raise ValueError("expected a shorter paired CNOT program on the same hardware and draws")
        story = (f'The original listing takes {baseline["cost"]/1e6:.3f} ms at the block cost bound. '
                 f'Moving the gate on wires 2 and 3 into a parallel block lowers that cost to '
                 f'{proof["costNs"]/1e6:.3f} ms. The two CNOTs sharing wire 4 retain their order. '
                 f'With the same sampled preparations and readouts, the finish moves from '
                 f'{replay["matchedSourceOrderNs"]/1e6:.6f} to {replay["elapsedNs"]/1e6:.6f} ms.')
    else:
        if baseline["order"] is not None or result["blocks"] != 3:
            raise ValueError("expected the parallel bank to cover three rounds after gate reordering")
        story = ('The QASM lists three rounds on one pair of wires before the three rounds on the other. '
                 'The installed block operates on both pairs together. The compiler interleaves the wires '
                 'into three legal blocks. The library cannot cover the original line order.')
    return (f'<h3><a href="designs/{slug}/">{title}</a></h3><p>{story}</p>'
            '<details><summary>Reproduce the compilation and simulation</summary>'
            f'<p><a href="{source.name}" download>Original QASM</a> · <a href="{library}.zip" download>'
            f'Installed library</a> · <a href="{slug}.zip" download>Compiled program</a> · '
            f'<a href="{proof_file}" download>Gate-order proof and replay</a>{extra_download}</p>'
            f'<pre>python -m qccd.distributed compile-native-sequence {source.name} --library {library}.zip{route} '
            f'--bell-bound-ns {CAP} --out program.zip\n'
            f'python -m qccd.distributed check-native-sequence program.zip --source {source.name} '
            f'--factory-seed 17{verify_all} --design design.html --source-order-proof-out proof.zip\n'
            'python -m zipfile -e proof.zip proof\n'
            'python proof/replay.py PATH_TO_BUILT_QCCDCERT --execution-theorem'
            + (f'\npython -m zipfile -e {slug}-controllers.zip controllers\n'
               'python controllers/replay.py PATH_TO_BUILT_QCCDCERT' if slug == RELAY else '')
            + machine_replay + '</pre></details>')


def example(folder, put, slug):
    return describe_example(folder, slug, render_example(folder, put, slug))


def section(examples):
    return ('<h2 id="independent-source-order">Which remote gates can run together?</h2>'
            '<p>Each Design runs every module and Bell factory on one clock. The compiler searches '
            'physically compatible native blocks while preserving each wire’s gate order. Lean checks '
            'the original circuit and minimizes the sum of worst-case block times across the installed '
            'library at a 5 ms Bell-service bound.</p>' + ''.join(examples))


@verification_session()
def repeated_profile_section(folder):
    from ..distributed.admission import CHANNEL_PROFILE, checker_hash
    from ..distributed.channel_profile import simulate_profile
    from ..distributed.controller_bundle import check_profile_program
    from ..distributed.same_replay import same_replay
    from .distributed_factory_deadline import channel_profile

    program = ASSETS / "independent-128.zip"
    copyfile(ASSETS / CHANNEL_PROOF, folder / CHANNEL_PROOF)
    with ZipFile(folder / CHANNEL_PROOF) as bundle, ZipFile(program) as native:
        witness = bundle.read("witness.json")
        packet, receipt = json.loads(witness), json.loads(bundle.read("receipt.json"))
        saved, = json.loads(bundle.read("simulations.json"))
        original = json.loads(native.read("receipt.json"))
        if (packet["source"] != repeated_source() or packet["profile"] != channel_profile(0) or
                receipt["theorem"] != "QCCD.Distributed.ChannelProfile.optimal" or
                receipt["run_sha256"] != sha256(witness).hexdigest() or receipt["qccdcert"] != original["qccdcert"] or
                receipt["checker_sha256"] != checker_hash(CHANNEL_PROFILE, witness) or
                bundle.read("selected.zip") != program.read_bytes()):
            raise ValueError("128-round channel proof differs from its source, machine or checker")
    check_profile_program(packet, receipt, program)
    candidate, = packet["candidates"]
    row, = receipt["controllers"]
    names = [e["architecture"] if isinstance(e["architecture"], str) else e["architecture"]["name"]
             for e in candidate["machine"]["endpoints"]]
    widths = [len(set(lanes)) for lanes in candidate["machine"]["factoryLanes"]]
    replay = simulate_profile(candidate["program"], original, packet["profile"], row)
    if (names != ["T-junction", "ring6d", "race8", "chain4"] or widths != [2, 1, 3, 1] or
            len(row["armIndices"]) != 128 or original["remoteCalls"] != 256 or
            replay["peakBellPairs"] != 2 or not same_replay(saved, replay)):
        raise ValueError("128-round simulation differs from its signed channel witness")
    return ('<p id="independent-128-channels">The T-junction, docked ring, racetrack and chain have '
            'two, one, three and one factory lanes respectively. With up to 8 ms per pair on channel 0 '
            f'and 1 ms on the other channel, the exact worst finish is {row["worstNs"]/1e9:.6f} s. '
            'Statevector replay reaches that time across all 128 blocks with two pairs in preparation at peak. '
            f'<a href="{CHANNEL_PROOF}" download>Reproduce the channel bounds and signed execution</a>.</p>')


def scaling_example(folder, put):
    source = folder / "independent-128.qasm"
    source.write_text(repeated_source(), encoding="utf-8", newline="\n")
    rel = "distributed/designs/independent-128/index.html"
    page = folder.parent / rel
    page.parent.mkdir(parents=True, exist_ok=True)
    program = copyfile(ASSETS / "independent-128.zip", folder / "independent-128.zip")
    result = check_sequence(program, source_file=source, design=page, factory_seed=17,
                            design_title="128 parallel rounds on four QCCDs",
                            archive_href="../../independent-128.zip", source_order_proof_out=folder / LONG_PROOF)
    replay, report = result["replay"], result["sourceOrder"]
    if (report["order"] != [0] * 128 or report.get("gatePriceCount") != 1
            or result["remoteCalls"] != 256 or result["signedBranches"] != 8**256
            or replay["processFidelity"] < 1-1e-10 or replay["peakBellPairs"] != 2):
        raise ValueError("the long native program differs from the proved or simulated circuit")
    put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
    return ('<h3 id="independent-128"><a href="designs/independent-128/">128 parallel rounds on four QCCDs</a></h3>'
            '<p>The same installation executes 256 remote CNOTs in 128 parallel blocks. '
            f'One nonzero gate charge certifies the minimum block sum of {report["costNs"]/1e6:.3f} ms '
            f'at the 5 ms service bound. Play the full seed-17 run through {replay["elapsedNs"]/1e6:.3f} ms.</p>'
            + repeated_profile_section(folder) +
            '<details><summary>Reproduce the 512-gate program</summary>'
            '<p><a href="independent-128.qasm" download>Original QASM</a> · '
            '<a href="parallel-native-sequence.zip" download>Installed library</a> · '
            '<a href="independent-128.zip" download>Compiled program</a> · '
            f'<a href="{LONG_PROOF}" download>Lean proof and replay</a></p>'
            '<pre>python -m qccd.distributed compile-native-sequence independent-128.qasm '
            '--library parallel-native-sequence.zip --bell-bound-ns 5000000 --out program.zip\n'
            'python -m qccd.distributed check-native-sequence program.zip --source independent-128.qasm '
            '--factory-seed 17 --design design.html --source-order-proof-out proof.zip\n'
            'python -m zipfile -e proof.zip proof\n'
            'python proof/replay.py PATH_TO_BUILT_QCCDCERT --execution-theorem</pre></details>')


def catalog(folder, put):
    from .distributed_machine_batches import catalog as machine_batches
    from .distributed_batch_order import catalog as batch_order
    from .distributed_critical_rounds import catalog as critical_rounds
    from .distributed_round_ports import catalog as round_ports
    examples = [example(folder, put, slug) for slug in CASES]
    examples.append(batch_order(folder, put))
    examples.append(critical_rounds(folder, put))
    examples.append(round_ports(folder, put))
    return section(examples) + scaling_example(folder, put) + machine_batches(folder, put)
