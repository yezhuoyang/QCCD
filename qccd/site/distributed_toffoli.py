"""Run the same three-qubit Toffoli on a line and a triangle of heterogeneous QCCDs."""
import json
from math import isclose
from pathlib import Path
from shutil import copyfile
from zipfile import ZipFile

from ..distributed.admission import (
    RELAY_LIBRARY,
    certify,
    run_bytes,
    verification_session,
)
from ..distributed.boundary_replay import simulate_network_sequence
from ..distributed.circuit import source_gates
from ..distributed.circuit_replay import local_gate
from ..distributed.controller_bundle import write_bundle
from ..distributed.gate_library import build_library
from ..distributed.library_codesign import read_candidate, read_heat, verify_portfolio
from ..distributed.native_sequence import check_sequence, playback_segments
from ..gadget.logic.statevec import SparseState
from .distributed_h_tree import ASSETS

EXAMPLES = Path(__file__).resolve().parents[2] / "examples" / "distributed"
SOURCE = EXAMPLES / "relay-toffoli.qasm"
DESIGNS = {"toffoli-line": "Optical line", "toffoli-triangle": "Optical triangle"}
BOUND_NS = 5_000_000
REPRODUCE = (
    '<p>To recheck the hardware choice and ion heat limits, extract the selection proof and run its checker '
    'against a built QCCDCert checkout.</p>'
    '<pre>python -m zipfile -e toffoli-selection.zip evidence\n'
    'python evidence/replay.py PATH_TO_QCCDCert</pre>'
    '<p>To compile and play the example locally, download the QASM and both sets of controllers, basis proofs '
    'and heat proofs. Substitute your own QASM to try another circuit.</p>'
    '<pre>python -m qccd.distributed compile-native-portfolio relay-toffoli.qasm '
    '--candidate toffoli-line.zip toffoli-line-basis.zip '
    '--candidate toffoli-triangle.zip toffoli-triangle-basis.zip '
    '--heat-proofs toffoli-line-heat.zip toffoli-triangle-heat.zip --out chosen.zip --proof-out choice.zip\n'
    'python -m qccd.distributed check-native-sequence chosen.zip --source relay-toffoli.qasm '
    '--factory-seed 17 --design design.html</pre>'
)


def machine_for(slug):
    machine = json.loads((EXAMPLES / "phase-ghz3.machine.json").read_bytes())
    if slug == "toffoli-triangle":
        machine["links"].append({"a": 0, "b": 2, "channel": 2})
    elif slug != "toffoli-line":
        raise ValueError(f"unknown Toffoli machine {slug}")
    return machine


def source_error(source):
    width, gates = source_gates(source)
    if width != 3:
        raise ValueError("the Toffoli reference has three data wires")
    error = 0.0
    for x in range(8):
        state = SparseState(width)
        state.amp = {x: 1}
        for gate in gates:
            local_gate(state, gate)
        target = x ^ 4 if x & 3 == 3 else x
        error = max(error, *(abs(state.amp.get(y, 0) - int(y == target)) for y in range(8)))
    return error


def signed_simulation(request, receipt):
    arms = [(k, i, arm) for k, bank in enumerate(request["banks"]) for i, arm in enumerate(bank)]
    segments, _, _, _ = playback_segments(arms, None)
    minimum = 1.0
    for run, program in segments:
        _, gates = source_gates(run.get("routing", run)["source"])
        check = simulate_network_sequence(receipt["dataQubits"], gates, receipt["physicalQubits"], [(run, program)])
        if not isclose(check["branchProbability"], 2 ** -check["readouts"], rel_tol=1e-9):
            raise ValueError("native Toffoli block has an incorrect readout probability")
        if not isclose(check["processFidelity"], 1.0, rel_tol=0, abs_tol=1e-10):
            raise ValueError("native Toffoli block differs from its source on reference-entangled inputs")
        minimum = min(minimum, check["processFidelity"])
    return len(arms), minimum


@verification_session()
def refresh():
    for slug in DESIGNS:
        build_library(SOURCE.read_text(), machine_for(slug), ASSETS / f"{slug}.zip", 8, bell_bound_ns=BOUND_NS,
                      proof_out=ASSETS / f"{slug}-basis.zip", heat_proof_out=ASSETS / f"{slug}-heat.zip")


@verification_session()
def build_case(folder, put, slug):
    archive, proof = (Path(copyfile(ASSETS / name, folder / name)) for name in (f"{slug}.zip", f"{slug}-basis.zip"))
    witness = read_candidate(archive, proof)
    machine_file = folder / f"{slug}-machine.json"
    machine_file.write_bytes(run_bytes(machine_for(slug)))
    rel = f"distributed/designs/{slug}/index.html"
    page = folder.parent / rel
    result = check_sequence(archive, factory_seed=17, source_file=SOURCE, original_machine=machine_file,
                            design=page, archive_href=f"../../{slug}.zip", design_title=f"Toffoli · {DESIGNS[slug]}",
                            related_designs=[(label, f"../{other}/") for other, label in DESIGNS.items() if other != slug])
    with ZipFile(archive) as saved:
        request = json.loads(saved.read("sequence.json"))
    arms, minimum = signed_simulation(request, result)
    if (source_error(request["source"]) > 1e-12 or result["remoteCalls"] != (12 if slug == "toffoli-line" else 6)
            or result["replay"]["processFidelity"] < 1 - 1e-10 or arms != result["checkedPrograms"]):
        raise ValueError("Toffoli source, native controller or reference simulation differs")
    put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
    return ({"pairs": result["remoteCalls"], "signed": result["signedBranches"], "arms": arms, "fidelity": minimum,
             "elapsed": result["replay"]["elapsedNs"], "worstNs": result["worstBlockSumNs"],
             "aboveBound": result["replay"]["requestsAboveBound"],
             "longestNs": result["replay"]["maxBellServiceNs"],
             "order": request["order"]}, witness)


def comparison(folder, cases):
    heat = [read_heat(copyfile(ASSETS / f"{slug}-heat.zip", folder / f"{slug}-heat.zip")) for slug in DESIGNS]
    packet = {"format": "qccd.library-codesign.v1", "source": SOURCE.read_text(), "bellBoundNs": BOUND_NS,
              "libraries": [cases[slug][1] for slug in DESIGNS], "thermalLibraries": heat}
    answer = verify_portfolio(packet)
    if ([len(report["ions"]) for report in answer["thermalLibraries"]] != [9, 9]
            or answer["selectedHeatTheorem"] != "QCCD.Distributed.SequenceHeat.whole_run_safe"):
        raise ValueError("incomplete calibrated ion coverage for the Toffoli comparison")
    rows, slow = [], []
    for (slug, label), row in zip(DESIGNS.items(), answer["programs"], strict=True):
        case, witness = cases[slug]
        basis = certify(witness, checker=RELAY_LIBRARY)
        if basis.get("basisGates") != 15 or basis.get("logicalQubits") != 3:
            raise ValueError("machine did not certify the full three-wire gate basis")
        write_bundle(folder / f"{slug}-basis.zip", run_bytes(witness), basis)
        if row["order"] != case["order"] or row["worstNs"] != case["worstNs"] or row["remoteCalls"] != case["pairs"]:
            raise ValueError("portable compiler selected a different native program from the joint Design")
        if case["aboveBound"]:
            slow.append(f'{label.lower()} ({case["aboveBound"]} of {case["pairs"]}, longest '
                        f'{case["longestNs"] / 1e6:.3f} ms)')
        rows.append(f'<tr><th scope="row"><a href="designs/{slug}/">Play {label.lower()}</a></th>'
                    f'<td>{case["pairs"]}</td><td>{case["elapsed"] / 1e6:.3f} ms</td>'
                    f'<td>{case["worstNs"] / 1e6:.3f} ms</td><td>{case["arms"]}</td>'
                    f'<td><a href="{slug}.zip" download>Controllers</a> · '
                    f'<a href="{slug}-basis.zip" download>Basis proof</a> · '
                    f'<a href="{slug}-heat.zip" download>Heat proof</a> · '
                    f'<a href="{slug}-machine.json" download>Machine</a></td></tr>')
    write_bundle(folder / "toffoli-selection.zip", run_bytes(packet), answer)
    source = "relay-toffoli.qasm"
    copyfile(SOURCE, folder / source)
    winner = list(DESIGNS)[answer["selected"]]
    timing = ('<p>Seed 17 includes preparations above the 5 ms bound on the ' + ' and the '.join(slow)
              + '. The bounded column applies when every pair arrives within 5 ms.</p>') if slow else ''
    return ('<h2 id="toffoli-libraries">Compile a Toffoli on two optical networks</h2>'
            '<p>The T-junction at QCCD 0 has a two-lane factory, the docked ring at QCCD 1 has one lane, '
            'and the racetrack at QCCD 2 has three. On the optical line, '
            'two logical CNOTs must use the middle ion as a relay. On the triangle, the two outer modules '
            'have a direct link. Play either machine and click a factory ion or shuttle to inspect its operation.</p>'
            '<div class="tw"><table><thead><tr><th>Joint Design</th><th>Bell pairs</th><th>Seed-17 finish</th>'
            '<th>Worst finish at 5 ms per pair</th><th>Signed native programs simulated</th><th>Reproduce</th>'
            '</tr></thead><tbody>' + ''.join(rows) + '</tbody></table></div>' + timing +
            '<p>The statevector check compares all eight input columns with the Toffoli matrix. Separate simulations '
            'check each installed signed block with reference-entangled data and replay the complete seed-17 circuit. '
            f'The compositional proof covers {cases["toffoli-line"][0]["signed"]:,} signed paths on the line '
            f'and {cases["toffoli-triangle"][0]["signed"]:,} on the triangle. '
            'Lean checks gate-entry heat for all nine ions on each machine under the calibrated heating model. '
            'This safety check allows arbitrary finite Bell waits, including the slow preparation in the line replay.</p>'
            '<details><summary>Reproduce this run or compile another circuit</summary>'
            '<p>Each library supports H, T and T† on all three wires and CNOT in all six directions. For every '
            'finite circuit over those gates, Lean proves that the portfolio compiler chooses a native program '
            'with the original quantum channel and the lowest worst-case block sum among both libraries’ legal '
            'covers of their respective relay expansions. The work ions start clean. Data and relay ions may '
            'already be entangled with a reference. These libraries admit up to eight signed programs per '
            'block, so a block can contain one remote CNOT. The program waits at block boundaries.</p>'
            f'<p>For Toffoli, the compiler selects the <a href="designs/{winner}/">{DESIGNS[winner].lower()}</a>. '
            f'<a href="{source}" download>Input QASM</a> · <a href="toffoli-selection.zip" download>'
            'Both libraries, selected paths and standalone Lean proof</a>.</p>'
            + REPRODUCE + '</details>')


@verification_session()
def catalog(folder, put):
    return comparison(folder, {slug: build_case(folder, put, slug) for slug in DESIGNS})
