"""Compare serial and cross-block clocks for two signed optical controllers."""
import json
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from ..distributed.admission import verification_session
from ..distributed.circuit import source_gates
from ..distributed.factory import SERIAL_FIXED_US
from ..distributed.native_sequence import check_sequence, compile_sequence
from .distributed_partial import ASSETS, BOUND_NS, EXAMPLES

SLUG = "overlap-triangle"
SOURCE = EXAMPLES / f"{SLUG}.qasm"
OBSERVATIONS = EXAMPLES / f"{SLUG}.observations.json"
MIN_SERVICE_NS = 1000 * SERIAL_FIXED_US
ONLINE_PROOF = f"{SLUG}-online.zip"


def refresh():
    source = SOURCE.read_text(encoding="utf-8")
    _, gates = source_gates(source)
    with TemporaryDirectory() as tmp, ZipFile(ASSETS / "toffoli-triangle.zip") as library:
        request = json.loads(library.read("sequence.json"))
        paths = []
        for part in (gates[:3], gates[3:]):
            for i, bank in enumerate(request["banks"]):
                run = bank[0]["circuit"]
                if source_gates(run.get("routing", run)["source"])[1] == part:
                    path = Path(tmp) / f"bank-{i}.zip"
                    path.write_bytes(library.read(f"controllers/{i}.zip"))
                    paths.append(path)
                    break
            else:
                raise ValueError("the optical triangle is missing a controller for this circuit")
        return compile_sequence(source, paths, ASSETS / f"{SLUG}.zip", 8, bell_bound_ns=BOUND_NS)


def reproduction():
    return ('<details><summary>Reproduce the cross-block timing comparison</summary>'
            f'<p><a href="{SOURCE.name}" download>Input circuit</a> · '
            f'<a href="{SLUG}.zip" download>Both signed native controllers</a> · '
            f'<a href="{OBSERVATIONS.name}" download>Three hardware register snapshots</a></p>'
            f'<pre>python -m qccd.distributed check-native-sequence {SLUG}.zip --source {SOURCE.name} '
            f'--factory-seed 17 --online-prefetch {MIN_SERVICE_NS} --observations {OBSERVATIONS.name} '
            '--simulate-all 64 --design design.html</pre>'
            '<p>Each query returns the native commands due at that tick. To compare against the earliest '
            'schedule for a fully recorded path, run the same archive with <code>--reference-prefetch</code> '
            'in place of the online and observation options.</p>'
            f'<p><a href="{ONLINE_PROOF}" download>Download the online controller timing proof</a> '
            'to rebuild the Lean checker and replay the register snapshots directly against QCCDCert.</p>'
            f'<pre>python -m zipfile -e {ONLINE_PROOF} proof\npython proof/replay.py PATH_TO_QCCDCERT</pre></details>')


@verification_session()
def catalog(folder, put):
    archive = Path(copyfile(ASSETS / f"{SLUG}.zip", folder / f"{SLUG}.zip"))
    copyfile(SOURCE, folder / SOURCE.name)
    copyfile(OBSERVATIONS, folder / OBSERVATIONS.name)
    rel = f"distributed/designs/{SLUG}/index.html"
    page = folder.parent / rel
    result = check_sequence(archive, design=page, source_file=SOURCE, factory_seed=17, online_minimum_ns=MIN_SERVICE_NS,
                            queries=json.loads(OBSERVATIONS.read_bytes()),
                            online_proof_out=folder / ONLINE_PROOF,
                            simulate_all=64, archive_href=f"../../{SLUG}.zip",
                            design_title="Prepare the next Bell pair across a controller boundary")
    timing = result["onlinePrefetch"]
    sample = result["exhaustiveSimulation"]
    survey = sample["crossBlock"]
    if (result["blocks"] != 2 or timing["earlyFactoryStarts"] != 1 or survey["checked"] != 64
            or survey["pathsWithEarlyPreparation"] != 64 or survey["minimumSavedNs"] <= 0
            or sample["minimumProcessFidelity"] < 1-1e-10
            or not any(c["kind"] == "factory" for c in timing["queries"][0]["commands"])
            or timing["queries"][1]["commands"]
            or not any(c["id"] == "1/pair/0" for c in timing["queries"][2]["commands"])):
        raise ValueError("the cross-block example differs from its native simulation")
    put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
    return ('<h2 id="cross-block-prefetch">Prepare the next Bell pair while a controller finishes</h2>'
            '<p>The first controller applies T†, a remote CNOT and T. The second controller needs a new '
            'pair for a CNOT between the T-junction and the docked ring. Its factory starts during the '
            'first controller’s final local operations. Both controllers retain their ion routes.</p>'
            f'<p><a href="designs/{SLUG}/">Play the overlapping factories and inspect the handoff</a>. '
            f'On factory seed 17 the shared clock finishes in {timing["elapsedNs"]/1e6:.6f} ms. '
            f'The serial clock takes {timing["serialNs"]/1e6:.6f} ms with the same attempts. '
            f'Every factory attempt includes {MIN_SERVICE_NS/1e6:g} ms of fixed work. '
            'The dispatcher allows any additional optical waiting time. It issues commands using '
            'the clock and detector results available at that tick.</p>'
            '<p>In the downloadable observations, the first herald arrives after 1.95 ms of service. '
            'At 4.006 ms the dispatcher starts the next factory with only the first pair’s herald and '
            'two readouts. The second pair’s duration and sign are still unknown.</p>'
            f'<p>At archived service times the second factory starts early on all {survey["checked"]} signed paths. '
            f'The smallest saving is {survey["minimumSavedNs"]/1e6:.3f} ms. A reference-entangled simulation '
            'checks every path against the input circuit. Lean checks the original effect order, physical '
            'resources and heat-gap bounds. Each ordinary instruction keeps its calibrated duration '
            'as the herald waits grow.</p>' + reproduction())
