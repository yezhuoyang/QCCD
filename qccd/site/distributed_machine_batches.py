"""Synthesize and compare native controllers for two independent CNOT chains."""
import json
from shutil import copyfile
from zipfile import ZipFile

from ..distributed.admission import CONTROLLER_PORTFOLIO, certify, receipt_matches, run_bytes, verification_session
from ..distributed.native_sequence import check_sequence, sample_clock, sequence_draws
from ..distributed.sequence_synthesis import synthesize_sequence
from ..distributed.trace_cover import matched_source_order_time
from .distributed_partial import ASSETS, EXAMPLES

SLUG = "two-cnot-chains"
MACHINE = EXAMPLES / "feedback-parallel.machine.json"
SOURCE = EXAMPLES / f"{SLUG}.qasm"
PROOF = f"{SLUG}-candidates.zip"
CAP = 5_000_000


@verification_session()
def refresh():
    synthesize_sequence(SOURCE.read_text(encoding="utf-8"), json.loads(MACHINE.read_bytes()),
                        ASSETS / f"{SLUG}.zip", 64, seed=2, bell_bound_ns=CAP, portfolio_proof=ASSETS / PROOF)


@verification_session()
def render_program(folder, put, archive):
    src = copyfile(SOURCE, folder / SOURCE.name)
    machine = copyfile(MACHINE, folder / f"{SLUG}.machine.json")
    program = copyfile(archive, folder / f"{SLUG}.zip")
    rel = f"distributed/designs/{SLUG}/index.html"
    page = folder.parent / rel
    page.parent.mkdir(parents=True, exist_ok=True)
    result = check_sequence(program, source_file=src, original_machine=machine, factory_seed=17, design=page,
                            simulate_all=4096, design_title="Synthesizing parallel Bell requests on four QCCDs",
                            archive_href=f"../../{SLUG}.zip")
    put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
    return result


@verification_session()
def comparison_section(folder, result):
    src, machine, program = folder / SOURCE.name, folder / f"{SLUG}.machine.json", folder / f"{SLUG}.zip"
    proof = copyfile(ASSETS / PROOF, folder / PROOF)
    with ZipFile(program) as z:
        native = json.loads(z.read("sequence.json"))
    with ZipFile(proof) as z:
        packet = json.loads(z.read("witness.json"))
        saved = json.loads(z.read("receipt.json"))
    comparison = certify(packet, checker=CONTROLLER_PORTFOLIO)
    designs = packet["inputs"]
    submitted_machine = json.loads(machine.read_bytes())
    if (not receipt_matches(saved, comparison, CONTROLLER_PORTFOLIO)
            or packet["source"] != src.read_text(encoding="utf-8")
            or any(d["machine"] != submitted_machine for d in designs)
            or run_bytes(designs[comparison["selectedInput"]]["program"]) != run_bytes(native)):
        raise ValueError("hardware comparison differs from the original circuit, machine or selected program")
    choices = [(price, d["program"]) for price, d in zip(comparison["costs"], designs, strict=True)
               if not d["program"]["synthesis"].get("parallelBatches")]
    before, literal = min(choices, key=lambda row: row[0])
    if (not native["synthesis"].get("parallelBatches") or before <= result["worstBlockSumNs"]
            or comparison["worstNs"] != result["worstBlockSumNs"] or result["replay"]["peakBellPairs"] != 2
            or result["exhaustiveSimulation"]["branches"] != 4096
            or result["exhaustiveSimulation"]["minimumProcessFidelity"] < 1 - 1e-10):
        raise ValueError("the synthesized parallel program did not improve the literal-window bound")
    elapsed = []
    for seed in range(32):
        bits, histories = sequence_draws(native, seed)
        baseline = matched_source_order_time(native, literal["order"], bits, histories, comparison=literal)
        if baseline is None:
            raise ValueError("the candidate circuits use different physical Bell requests")
        elapsed.append((sample_clock(native, result, seed)["elapsedNs"], baseline))
    now, then = elapsed[17]
    return (f'<h2 id="machine-batches"><a href="designs/{SLUG}/">How does the machine compiler '
            'build a parallel block?</a></h2>'
            '<p>Two CNOT chains run on a T-junction, a docked ring, a racetrack and a chain with '
            'two, one, three and one factory lanes respectively. '
            'The compiler builds and prices native controllers from the QASM. In the Design, open '
            '<b>How the machine compiler grouped the input</b> to see which source gates share each block. '
            f'The best generated source-window program costs {before/1e6:.3f} ms at the 5 ms Bell-service bound. '
            f'Grouping independent requests lowers the bound to {comparison["worstNs"]/1e6:.3f} ms.</p>'
            f'<p>With identical factory waits and readouts, seed 17 finishes at {now/1e6:.6f} ms '
            f'compared with {then/1e6:.6f} ms for source windows. The parallel program finishes earlier '
            f'on {sum(a < b for a, b in elapsed)} of 32 seeds. Statevector replay checked all 4,096 '
            'signed feedback histories against the original circuit on reference-entangled inputs.</p>'
            '<details><summary>Reproduce synthesis from the machine description</summary><p>'
            f'<a download href="{src.name}">Original QASM</a> · <a download href="{machine.name}">Editable machine</a> · '
            f'<a download href="{program.name}">Compiled program</a> · <a download href="{PROOF}">Candidate proof and replay</a></p>'
            f'<pre>python -m qccd.distributed compile-native-sequence {src.name} --machine {machine.name} '
            f'--block-limit 64 --bell-bound-ns {CAP} --out program.zip --portfolio-proof comparison.zip\n'
            f'python -m qccd.distributed check-native-sequence program.zip --source {src.name} --machine {machine.name} '
            '--factory-seed 17 --simulate-all 4096 --design design.html\npython -m zipfile -e comparison.zip proof\n'
            'python proof/replay.py PATH_TO_BUILT_QCCDCERT</pre></details>')


@verification_session()
def catalog(folder, put):
    result = render_program(folder, put, ASSETS / f"{SLUG}.zip")
    return comparison_section(folder, result)
