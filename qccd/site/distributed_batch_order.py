"""Price early and late factory preparation on the same editable five-QCCD machine."""
import json
from hashlib import sha256
from shutil import copyfile
from zipfile import ZipFile

from ..distributed.admission import CONTROLLER_PORTFOLIO, certify, receipt_matches, verification_session
from ..distributed.circuit import compile_circuit
from ..distributed.native_sequence import check_sequence, sample_clock, sequence_draws
from ..distributed.sequence_synthesis import synthesize_sequence
from ..distributed.trace_cover import matched_source_order_time
from .distributed_trace_cover import ASSETS, CAP, EXAMPLES, RELAY, RELAY_MACHINE

SLUG = "relay-batch-order"
SOURCE = EXAMPLES / f"{RELAY}.qasm"
PROGRAM = f"{SLUG}.zip"
CANDIDATES = f"{SLUG}-candidates.zip"
WINDOWS = f"{SLUG}-windows.zip"


@verification_session()
def refresh():
    source = SOURCE.read_text(encoding="utf-8")
    machine = json.loads(RELAY_MACHINE.read_bytes())
    synthesize_sequence(source, machine, ASSETS / PROGRAM, 64, bell_bound_ns=CAP,
                        relay_run=compile_circuit(source, machine, seed=2),
                        batch_order=("early", "late"), portfolio_proof=ASSETS / CANDIDATES)


def render(folder, put):
    source = copyfile(SOURCE, folder / SOURCE.name)
    archive = copyfile(ASSETS / PROGRAM, folder / PROGRAM)
    rel = f"distributed/designs/{SLUG}/index.html"
    page = folder.parent / rel
    page.parent.mkdir(parents=True, exist_ok=True)
    result = check_sequence(archive, source_file=source, original_machine=RELAY_MACHINE,
                            factory_seed=17, simulate_all=32768, batch_windows_proof_out=folder / WINDOWS,
                            design=page, design_title="Timing Bell preparation across a relay",
                            archive_href=f"../../{PROGRAM}", related_designs=[
                                ("Compare the installed library", f"../{RELAY}/"),
                                ("Play the five-QCCD wheel", "../wheel-mixed/")])
    put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
    return result


def checked_candidates(archive, bundle, source, machine_file, verified_ranking=None):
    with ZipFile(bundle) as z:
        witness = z.read("witness.json")
        packet = json.loads(witness)
        saved = json.loads(z.read("receipt.json"))
    ranked = certify(packet, checker=CONTROLLER_PORTFOLIO) if verified_ranking is None else verified_ranking
    with ZipFile(archive) as z:
        native = json.loads(z.read("sequence.json"))
    rows = packet["inputs"]
    machine = json.loads(machine_file.read_bytes())
    if (not receipt_matches(saved, ranked, CONTROLLER_PORTFOLIO)
            or ranked["run_sha256"] != sha256(witness).hexdigest() or ranked["selectedInput"] != 0
            or packet["source"] != source.read_text(encoding="utf-8")
            or any(r["machine"] != machine for r in rows) or rows[0]["program"] != native):
        raise ValueError("controller comparison differs from its source, hardware or published winner")
    return native, rows, ranked


@verification_session()
def describe(folder, result, *, verified_ranking=None):
    native, rows, ranked = checked_candidates(folder / PROGRAM, copyfile(ASSETS / CANDIDATES, folder / CANDIDATES),
                                              SOURCE, RELAY_MACHINE, verified_ranking)
    rounds = result["batchWindows"]
    with ZipFile(folder / WINDOWS) as z:
        if (json.loads(z.read("receipt.json")) != rounds
                or sha256(z.read("witness.json")).hexdigest() != rounds["run_sha256"]):
            raise ValueError("downloadable round proof differs from the generated program")
    if (len(rows) != 2 or native["synthesis"].get("batchOrder") != "late"
            or not rows[1]["program"]["synthesis"].get("parallelBatches")
            or "batchOrder" in rows[1]["program"]["synthesis"]
            or result["worstBlockSumNs"] != ranked["costs"][0] or ranked["costs"][0] >= ranked["costs"][1]
            or result["relayConsumption"]["scheduledPairs"] != 5 or result["remoteCalls"] != 5
            or result["exhaustiveSimulation"]["branches"] != 32768
            or result["exhaustiveSimulation"]["minimumProcessFidelity"] < 1 - 1e-10):
        raise ValueError("factory timing comparison differs from its source, hardware or generated candidates")
    early = rows[1]["program"]
    elapsed = []
    for seed in range(32):
        before = matched_source_order_time(native, early["order"], *sequence_draws(native, seed), comparison=early)
        if before is None:
            raise ValueError("the two programs request different physical Bell pairs")
        elapsed.append((before, sample_clock(native, result, seed)["elapsedNs"]))
    before, after = elapsed[17]
    early_wins = sum(a < b for a, b in elapsed)
    late_wins = sum(b < a for a, b in elapsed)
    ties = len(elapsed) - early_wins - late_wins
    return (f'<h3 id="{SLUG}"><a href="designs/{SLUG}/">When should the independent factory start?</a></h3>'
            '<p>The T-junction, docked ring, two racetracks and chain run on one clock. The compiler '
            'generates both schedules from the machine. One can prepare the independent pair alongside '
            'the first relay hop. The other can prepare it alongside the last. Lean checks the '
            f'{len(rounds["windows"])} admissible ranges of complete rounds in the second ordering. '
            f'At a 5 ms Bell service bound, the certified block sum falls from {ranked["costs"][1]/1e6:.3f} '
            f'to {ranked["costs"][0]/1e6:.3f} ms.</p><p>At matched waits and readouts, seed 17 finishes '
            f'at {before/1e6:.6f} ms with the early schedule and {after/1e6:.6f} ms with the selected schedule. '
            f'Across 32 trials, the selected schedule finishes first {late_wins} times, the early '
            f'schedule finishes first {early_wins} times, and {ties} trials tie. '
            'Statevector simulation checked all 32,768 signed histories of the selected program.</p>'
            '<details><summary>Reproduce both machine-generated schedules</summary><p>'
            f'<a download href="{SOURCE.name}">Circuit</a> · <a download href="{PROGRAM}">Machine and controller</a> · '
            f'<a download href="{CANDIDATES}">Candidate comparison proof</a> · '
            f'<a download href="{WINDOWS}">Round-order and window proof</a></p>'
            f'<pre>python -m zipfile -e {PROGRAM} inputs\n'
            'python -m qccd.distributed compile-circuit inputs/input.qasm inputs/input-machine.json --seed 2 --out route.json\n'
            'python -m qccd.distributed compile-native-sequence inputs/input.qasm --machine inputs/input-machine.json '
            f'--relay-run route.json --batch-order early --batch-order late --block-limit 64 --bell-bound-ns {CAP} '
            '--out program.zip --portfolio-proof candidates.zip\n'
            'python -m qccd.distributed check-native-sequence program.zip --source inputs/input.qasm '
            '--machine inputs/input-machine.json --factory-seed 17 --simulate-all 32768 '
            '--batch-windows-proof-out rounds.zip --design design.html\n'
            'python -m zipfile -e rounds.zip rounds\npython rounds/replay.py PATH_TO_BUILT_QCCDCERT\n'
            'python -m zipfile -e candidates.zip candidates\npython candidates/replay.py PATH_TO_BUILT_QCCDCERT</pre></details>')


def catalog(folder, put):
    return describe(folder, render(folder, put))
