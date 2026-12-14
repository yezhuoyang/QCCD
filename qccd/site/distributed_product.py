"""Replay a long sequence of parity-phase operations on a heterogeneous optical triangle."""
import json
from cmath import exp
from math import pi, sqrt
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from ..distributed.admission import PRODUCT_PORTFOLIO, verification_session
from ..distributed.circuit import source_gates
from ..distributed.circuit_replay import local_gate
from ..distributed.controller_bundle import write_bundle
from ..distributed.join_capacity import block_graph
from ..distributed.library_codesign import compile_portfolio
from ..distributed.native_codesign import _export_files
from ..distributed.native_sequence import check_sequence
from ..gadget.logic.statevec import SparseState
from .distributed_partial import (
    ASSETS,
    BOUND_NS,
    EXAMPLES,
    native_request,
    triangle_library,
)

SLUG = "triangle-parity-phase"
RELAY_SLUG = "triangle-parity-phase-relay"
TITLE = "Sixteen parity-phase rounds on an optical triangle"
SOURCE = EXAMPLES / f"{SLUG}.qasm"
LIBRARIES = ("parity-relay-library.zip", "parity-direct-library.zip")
EXECUTION_PROOF = PRODUCT_PORTFOLIO.with_name("ProductExecution.lean")


def source_error(word):
    """Compare the QASM on all eight basis states to the analytic parity-phase operator."""
    phase = exp(1j * pi / 4)
    error = 0.0
    for basis in range(8):
        expected = [complex(i == basis) for i in range(8)]
        for _ in range(16):
            expected = [((expected[i & ~1] + (-1 if i & 1 else 1) * expected[i | 1]) / sqrt(2))
                        * (phase if (i ^ (i >> 2)) & 1 else 1) for i in range(8)]
        state = SparseState(3)
        state.amp = {basis: 1}
        for gate in word:
            local_gate(state, gate)
        error = max(error, *(abs(state.amp.get(i, 0) - expected[i]) for i in range(8)))
    return error


@verification_session()
def refresh():
    shared = {("H", (0,)), ("T", (2,)), ("CX", (0, 1)), ("CX", (1, 2))}
    sample = 'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[3];\nh q[0];\n'
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        raw = [triangle_library(folder, name, instructions, sample) for name, instructions in
               zip(LIBRARIES, (shared, shared | {("CX", (0, 2))}), strict=True)]
        program = folder / f"{SLUG}.zip"
        compile_portfolio(SOURCE.read_text(), [(path,) for path in raw], program, bell_bound_ns=BOUND_NS)
        relayed = folder / f"{RELAY_SLUG}.zip"
        compile_portfolio(SOURCE.read_text(), [(raw[0],)], relayed, bell_bound_ns=BOUND_NS)
        _export_files([(ASSETS / p.name, p) for p in [*raw, program, relayed]])


def section(result, relayed):
    choice, sampled = result["libraryChoice"], result["replay"]
    relay, direct = choice["programs"]
    return ('<h2 id="parity-phase-routes">Compile 16 parity-phase rounds on an optical triangle</h2>'
            '<p>Each round applies H on wire 0, computes the parity of wires 0 and 2 with a remote CNOT, '
            'applies T to that parity and uncomputes it. Wire 1 can hold independent quantum data. '
            'The T-junction, docked ring and racetrack have two, one and three factory lanes.</p>'
            f'<p><a href="designs/{SLUG}/">Play all 16 rounds and inspect the factories</a>. '
            'Click a factory lane to follow its ion through a preparation attempt. '
            'The timing proof assumes each pair is ready within 5 ms. The replay samples retries.</p>'
            '<div class="tw"><table><thead><tr><th>Play installed CNOTs</th><th>Bell pairs</th>'
            '<th>Search states reached</th><th>Seed 17 finish</th><th>Preparations over 5 ms</th>'
            '<th>Worst finish at 5 ms per pair</th>'
            '</tr></thead><tbody>'
            + ''.join(f'<tr><th scope="row"><a href="designs/{slug}/">{label}</a></th><td>{r["remoteCalls"]}</td>'
                      f'<td>{r["productStates"]:,}</td><td>{replay["elapsedNs"] / 1e6:.3f} ms</td>'
                      f'<td>{replay["requestsAboveBound"]} of {r["remoteCalls"]}</td>'
                      f'<td>{r["worstNs"] / 1e6:.3f} ms</td></tr>'
                      for label, slug, r, replay in (("0→1 and 1→2", RELAY_SLUG, relay, relayed["replay"]),
                                                     ("0→1, 1→2 and 0→2", SLUG, direct, sampled)))
            + '</tbody></table></div>'
            '<p>The second installation admits both a direct and a relay expansion for each of the 32 source '
            'CNOTs. That gives 4,294,967,296 route combinations. When two prefixes leave the same gates and '
            'controller placement for the rest of the program, the compiler keeps the cheaper prefix. '
            'Lean checks the winning cost against all physically joinable schedules in these libraries. '
            'A statevector simulation checks the displayed feedback path against the input circuit. '
            'All eight basis inputs also agree with the analytic parity-phase operation.</p>'
            '<details><summary>Reproduce the hardware selection and animation</summary>'
            f'<p><a href="{SOURCE.name}" download>Input QASM</a> · '
            f'<a href="{LIBRARIES[0]}" download>Relay library</a> · '
            f'<a href="{LIBRARIES[1]}" download>Direct and relay library</a> · '
            f'<a href="{SLUG}.zip" download>Selected controller</a> · '
            f'<a href="{RELAY_SLUG}.zip" download>Relay-only controller</a> · '
            f'<a href="{SLUG}-execution.zip" download>Standalone Lean proof</a> · '
            f'<a href="{EXECUTION_PROOF.name}" download>General compiler correctness theorem</a></p>'
            f'<pre>python -m qccd.distributed compile-native-portfolio {SOURCE.name} '
            f'--native-library {LIBRARIES[0]} --native-library {LIBRARIES[1]} --out parity.zip\n'
            f'python -m qccd.distributed check-native-sequence parity.zip --source {SOURCE.name} '
            '--factory-seed 17 --design design.html\n'
            f'python -m zipfile -e {SLUG}-execution.zip proof\n'
            'python proof/replay.py PATH_TO_QCCDCert --execution-theorem</pre></details>')


def copy_inputs(folder):
    for name in LIBRARIES:
        copyfile(ASSETS / name, folder / name)
        words, joins = block_graph(native_request(folder / name))
        if any(len(row) != len(words) for row in joins):
            raise ValueError("a feedback branch prevents an advertised combination of routes")
    copyfile(SOURCE, folder / SOURCE.name)
    copyfile(EXECUTION_PROOF, folder / EXECUTION_PROOF.name)


def export_execution_proof(folder):
    with ZipFile(folder / f"{SLUG}-selection.zip") as proof:
        write_bundle(folder / f"{SLUG}-execution.zip", proof.read("witness.json"),
                     json.loads(proof.read("receipt.json")))


@verification_session()
def render_case(folder, put, slug):
    title = {SLUG: TITLE, RELAY_SLUG: "Sixteen parity-phase rounds through the docked ring"}[slug]
    archive = Path(copyfile(ASSETS / f"{slug}.zip", folder / f"{slug}.zip"))
    if slug == SLUG:
        with ZipFile(archive) as saved:
            (folder / f"{SLUG}-selection.zip").write_bytes(saved.read("library-choice.zip"))
        export_execution_proof(folder)
    rel = f"distributed/designs/{slug}/index.html"
    page = folder.parent / rel
    result = check_sequence(archive, design=page, source_file=SOURCE, factory_seed=17,
                            archive_href=f"../../{slug}.zip", design_title=title)
    put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
    return result


def checked_section(result, relayed):
    width, word = source_gates(SOURCE.read_text())
    expected = [("H", [0]), ("CX", [0, 2]), ("T", [2]), ("CX", [0, 2])] * 16
    choice = result["libraryChoice"]
    if (width != 3 or [(g["name"], g["wires"]) for g in word] != expected or source_error(word) > 1e-12
            or choice["selected"] != 1 or choice["nativeRelayPaths"] != [1, 2]
            or [r["remoteCalls"] for r in choice["programs"]] != [128, 32]
            or any(r["productStates"] is None for r in choice["programs"])
            or relayed["libraryChoice"]["programs"][0] != choice["programs"][0]
            or result["signedBranches"] != 8**32 or relayed["signedBranches"] != 8**128
            or any(p["replay"]["processFidelity"] < 1 - 1e-10 for p in (result, relayed))):
        raise ValueError("long parity-phase replay differs from the original circuit or installed controllers")
    return section(result, relayed)


@verification_session()
def catalog(folder, put):
    copy_inputs(folder)
    return checked_section(render_case(folder, put, SLUG), render_case(folder, put, RELAY_SLUG))
