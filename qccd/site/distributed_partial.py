"""Compile on partial native installations and play a CNOT with a missing direct controller."""
import json
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from ..distributed.admission import run_bytes, verification_session
from ..distributed.circuit import source_gates
from ..distributed.controller_bundle import write_bundle
from ..distributed.gate_library import attach_library_machine
from ..distributed.library_codesign import (
    circuit_library,
    compile_portfolio,
    verify_portfolio,
)
from ..distributed.native_sequence import check_sequence, compile_sequence
from .distributed_h_tree import ASSETS
from .distributed_toffoli import BOUND_NS, EXAMPLES

SLUG = "relay-from-two-controllers"
FIRMWARE = "triangle-two-instructions.zip"
TRIANGLE_LIBRARIES = (FIRMWARE.removesuffix(".zip"), "toffoli-triangle")
SOURCE = EXAMPLES / "outer-module-cnot.qasm"
PAIRS = EXAMPLES / "relay-and-independent-cnot.qasm"
CUT = EXAMPLES / "cross-component-cnot.qasm"
CUT_MACHINES = ("parallel-native-sequence", "bell-on-reserved-line")
NETWORKS = {
    "parallel-native-sequence": "Four QCCDs, two independent links",
    "five-qccd-two-pairs": "Five QCCDs, direct placement",
    "relay-and-independent-cnot": "Five QCCDs, relay placement",
}


def native_request(path):
    with ZipFile(path) as archive:
        return json.loads(archive.read("sequence.json"))


def triangle_library(folder, filename, instructions, sample):
    """Install the signed blocks implementing the requested native instruction set."""
    paths = []
    found = set()
    with ZipFile(ASSETS / "toffoli-triangle.zip") as installed:
        request = json.loads(installed.read("sequence.json"))
        machine = json.loads(installed.read("machine.json"))
        for k, bank in enumerate(request["banks"]):
            run = bank[0]["circuit"]
            _, gates = source_gates(run.get("routing", run)["source"])
            if len(gates) != 1:
                continue
            key = gates[0]["name"], tuple(gates[0]["wires"])
            if key not in instructions:
                continue
            found.add(key)
            path = folder / f"block-{k}.zip"
            path.write_bytes(installed.read(f"controllers/{k}.zip"))
            paths.append(path)
    if found != instructions:
        raise ValueError("triangle installation lacks a requested instruction")
    raw = folder / filename
    compile_sequence(sample, paths, raw, 8, bell_bound_ns=BOUND_NS)
    attach_library_machine(raw, native_request(raw), machine)
    return raw


@verification_session()
def refresh():
    from ..distributed.native_codesign import _export_files

    with TemporaryDirectory() as temp:
        folder = Path(temp)
        sample = "OPENQASM 2.0;\ninclude \"qelib1.inc\";\nqreg q[3];\ncx q[0],q[1];\n"
        raw = triangle_library(folder, FIRMWARE, {("CX", (0, 1)), ("CX", (1, 2))}, sample)
        program = folder / f"{SLUG}.zip"
        compile_portfolio(SOURCE.read_text(), [(raw,)], program, bell_bound_ns=BOUND_NS)
        _export_files([(ASSETS / FIRMWARE, raw), (ASSETS / program.name, program)])


def comparison_input(source, slugs):
    candidates = [native_request(ASSETS / f"{slug}.zip") for slug in slugs]
    packet = {"format": "qccd.native-route-portfolio.v1", "source": source, "bellBoundNs": BOUND_NS,
              "libraries": [circuit_library(source, candidate) for candidate in candidates]}
    return packet, candidates


@verification_session()
def compare_networks(folder):
    packet, candidates = comparison_input(PAIRS.read_text(), NETWORKS)
    proof = verify_portfolio(packet)
    check_comparison(proof, candidates)
    write_bundle(folder / "partial-network-selection.zip", run_bytes(packet), proof)
    cut, _ = comparison_input(CUT.read_text(), CUT_MACHINES)
    rejected = verify_portfolio(cut)
    check_cut(rejected)
    write_bundle(folder / "cross-component-proof.zip", run_bytes(cut), rejected)
    triangle, _ = comparison_input(SOURCE.read_text(), TRIANGLE_LIBRARIES)
    routes = verify_portfolio(triangle)
    check_triangle(routes)
    write_bundle(folder / "triangle-controller-selection.zip", run_bytes(triangle), routes)
    return proof, routes


def check_comparison(proof, candidates):
    programs = proof["programs"]
    if (len(programs) != 3 or proof["selected"] != 1 or "unavailable" not in programs[0]
            or proof.get("routeEnumerationTheorem") != "QCCD.Distributed.NativeRelayRoutes.wire_paths_exact"):
        raise ValueError("unexpected hardware selection for the parallel-pair circuit")
    for native, row in zip(candidates[1:], programs[1:], strict=True):
        if row["order"] != native["order"] or source_gates(native["source"]) != source_gates(PAIRS.read_text()):
            raise ValueError("selected path differs from the linked native Design")


def check_cut(proof):
    if (proof["selected"] is not None or not proof["theorem"].endswith(".unavailable_iff")
            or [r["unavailable"] for r in proof["programs"]] != ["no complete relay expansion", "register too narrow"]):
        raise ValueError("cross-component example lacks the expected rejection evidence")


def check_triangle(proof):
    programs = proof["programs"]
    if (proof["selected"] != 1 or proof["nativeRelayPaths"] != [1, 2]
            or [row["viableExpansions"] for row in programs] != [1, 2]
            or [row["cxSpans"] for row in programs] != [[4], [1]]
            or [row["remoteCalls"] for row in programs] != [4, 1]):
        raise ValueError("triangle libraries do not reproduce the relay and direct alternatives")


@verification_session()
def render_case(folder, put):
    raw = Path(copyfile(ASSETS / FIRMWARE, folder / FIRMWARE))
    program = Path(copyfile(ASSETS / f"{SLUG}.zip", folder / f"{SLUG}.zip"))
    copyfile(SOURCE, folder / SOURCE.name)
    copyfile(PAIRS, folder / "partial-network-input.qasm")
    copyfile(CUT, folder / CUT.name)
    with ZipFile(raw) as saved:
        machine = folder / "partial-triangle-machine.json"
        machine.write_bytes(saved.read("machine.json"))
    with ZipFile(program) as saved:
        (folder / f"{SLUG}-choice.zip").write_bytes(saved.read("library-choice.zip"))
    rel = f"distributed/designs/{SLUG}/index.html"
    page = folder.parent / rel
    result = check_sequence(program, design=page, source_file=SOURCE, original_machine=machine, factory_seed=17,
                            simulate_all=4096,
                            archive_href=f"../../{SLUG}.zip", design_title="Relay a CNOT with two installed instructions")
    row = result["libraryChoice"]["programs"][0]
    if (row["cxSpans"] != [4] or row["remoteCalls"] != 4 or result["signedBranches"] != 4096
            or result["exhaustiveSimulation"]["branches"] != result["signedBranches"]
            or result["exhaustiveSimulation"]["minimumProcessFidelity"] < 1 - 1e-10
            or result["replay"]["processFidelity"] < 1 - 1e-10 or result["installedRoute"]["wirePaths"] != [[0, 1, 2]]):
        raise ValueError("relay replay differs from the selected physical path")
    put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
    return result


def section(compared, routes, relay):
    rows = []
    for (slug, name), row in zip(NETWORKS.items(), compared["programs"], strict=True):
        if "unavailable" in row:
            outcome = '<td colspan="2">No native block schedule for this input</td>'
        else:
            outcome = f'<td>{row["remoteCalls"]}</td><td>{row["worstNs"] / 1e6:.3f} ms</td>'
            name = f'<a href="designs/{slug}/">{name}</a>'
        rows.append(f'<tr><th scope="row">{name}</th>{outcome}<td><a href="{slug}.zip" download>'
                    'Native installation</a></td></tr>')
    return ('<h2 id="partial-native-machines">Which installed machines can run this circuit?</h2>'
            '<p>Apply H and T on wire 0 and H on wire 2, then run the independent CNOTs 0→1 and 2→3. '
            'The four-QCCD installation has one native block for the two pairs, and that block omits the T gate. '
            'Both five-QCCD installations can issue the input. Play either schedule to inspect the factories, '
            'the overlapping preparations and the local shuttles.</p>'
            '<div class="tw"><table><thead><tr><th>Installed machine</th><th>Bell pairs</th>'
            '<th>Worst finish at 5 ms per pair</th><th>Reproduce</th></tr></thead><tbody>'
            + ''.join(rows) + '</tbody></table></div>'
            '<p><a href="partial-network-input.qasm" download>Input circuit</a> · '
            '<a href="partial-network-selection.zip" download>Three-machine selection proof</a></p>'
            '<details><summary>A circuit that neither installation can issue</summary>'
            '<p>Request a CNOT from wire 0 to wire 3. The four-QCCD machine has optical links 0–1 and 2–3. '
            'Its components cannot exchange a pair. The second installation has two resident wires, while '
            f'the circuit declares four. <a href="{CUT.name}" download>Input QASM</a> · '
            '<a href="bell-on-reserved-line.zip" download>Two-wire installation</a> · '
            '<a href="cross-component-proof.zip" download>No-program proof</a>.</p>'
            f'<pre>python -m qccd.distributed check-native-portfolio cross-component-proof.zip --source {CUT.name}</pre></details>'
            f'<h3><a href="designs/{SLUG}/">Relay a CNOT with two installed instructions</a></h3>'
            '<p>The T-junction, docked ring and racetrack form an optical triangle. Its controller library '
            'can issue CNOT 0→1 and 1→2. To implement 0→2, the compiler uses 0→1, 1→2, 0→1, 1→2. '
            'The middle data wire regains its original state even when entangled with a reference. '
            'Watch the two-lane, one-lane and three-lane factories on the same clock. '
            f'The seed-17 run takes {relay["replay"]["elapsedNs"]/1e6:.3f} ms. '
            f'Lean checks all {relay["signedBranches"]:,} signed paths. A statevector simulation also replays '
            'each one, keeping all three data ions entangled with reference qubits at the input.</p>'
            '<p>Equip the same triangle with its full controller library and two paths become available. '
            'Lean selects the direct link. It consumes one Bell pair and finishes within '
            f'{routes["programs"][1]["worstNs"] / 1e6:.3f} ms, compared with four pairs and '
            f'{routes["programs"][0]["worstNs"] / 1e6:.3f} ms for the relay, at the same 5 ms preparation bound. '
            '<a href="toffoli-triangle.zip" download>Full triangle library</a> · '
            '<a href="triangle-controller-selection.zip" download>Compare both installations and replay the proof</a>.</p>'
            '<details><summary>Reproduce the relay and hardware selection</summary>'
            f'<p><a href="{SOURCE.name}" download>Relay input</a> · <a href="{FIRMWARE}" download>Two-instruction library</a> · '
            f'<a href="partial-triangle-machine.json" download>Triangle hardware</a> · <a href="{SLUG}.zip" download>'
            f'Compiled relay</a> · <a href="{SLUG}-choice.zip" download>Relay selection proof</a></p>'
            f'<pre>python -m qccd.distributed compile-native-portfolio {SOURCE.name} --native-library {FIRMWARE} '
            f'--out relay.zip\npython -m qccd.distributed check-native-sequence relay.zip --source {SOURCE.name} '
            '--machine partial-triangle-machine.json --factory-seed 17 --simulate-all 4096 --design design.html\n'
            'python -m qccd.distributed compile-native-portfolio partial-network-input.qasm '
            '--native-library parallel-native-sequence.zip --native-library five-qccd-two-pairs.zip '
            '--native-library relay-and-independent-cnot.zip --out selected.zip\n'
            'python -m qccd.distributed check-native-portfolio partial-network-selection.zip '
            '--source partial-network-input.qasm</pre></details>')


def catalog(folder, put):
    compared, routes = compare_networks(folder)
    return section(compared, routes, render_case(folder, put))
