"""Replay independent optical waits on four heterogeneous QCCD modules."""
import json
from pathlib import Path
from shutil import copyfile

from ..distributed.admission import verification_session
from ..distributed.native_sequence import check_sequence, compile_sequence
from .distributed_partial import ASSETS, EXAMPLES

SLUG = "parallel-rounds"
SOURCE = EXAMPLES / f"{SLUG}.qasm"
OBSERVATIONS = EXAMPLES / f"{SLUG}.observations.json"
PROOF = f"{SLUG}-proof.zip"


def refresh():
    return compile_sequence(SOURCE.read_text(encoding="utf-8"), [], ASSETS / f"{SLUG}.zip", 64,
                            library=ASSETS / "parallel-native-sequence.zip")


@verification_session()
def catalog(folder, put):
    for path in (SOURCE, OBSERVATIONS, ASSETS / f"{SLUG}.zip"):
        copyfile(path, folder / path.name)
    rel = f"distributed/designs/{SLUG}/index.html"
    page = folder.parent / rel
    queries = json.loads(OBSERVATIONS.read_bytes())
    result = check_sequence(folder / f"{SLUG}.zip", design=page, source_file=SOURCE, factory_seed=17,
                            online_blocks=True, online_branch_limit=64, arbitration_splits=16, queries=queries,
                            online_proof_out=folder / PROOF, archive_href=f"../../{SLUG}.zip",
                            design_title="Two independent Bell links on four different QCCDs")
    proof, replay = result["blockDispatch"], result["replay"]
    batches = [q["commands"] for q in proof["queries"]]
    arbitration = proof["arbitration"]
    if (not arbitration["everyHistoryOptimal"] or arbitration["tightArms"] != 64
            or arbitration["lowerNs"] != proof["elapsedNs"] or arbitration["gapNs"] != 0
            or proof["installedArms"] != 64 or result["blocks"] != 12 or result["remoteCalls"] != 24
            or proof["signedPaths"] != 8**24 or replay["peakBellPairs"] != 2 or replay["processFidelity"] < 1-1e-10
            or sum(c["kind"] == "factory" for c in batches[0]) != 2
            or not any(c["kind"] == "gate" and c["module"] == 0 for c in batches[1])
            or not any(c["kind"] == "simd" and c["module"] == 1 for c in batches[1])
            or not any(c["id"].startswith("7/") for c in batches[4])):
        raise ValueError("independent herald dispatch differs from the native playback")
    put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
    return description(queries, proof)


def description(queries, proof):
    return (f'<h2 id="parallel-block-dispatch"><a href="designs/{SLUG}/">Two Bell links on four different QCCDs</a></h2>'
            '<p>A two-lane T-junction serves a single-lane docked ring. A three-lane racetrack serves a '
            'single-lane chain. Play all four modules and their factories on one clock, or click a lane, '
            'junction or ion to inspect its work.</p>'
            f'<p>At {queries[0]["tickNs"]/1e6:g} ms both links begin preparing a pair. At '
            f'{queries[1]["tickNs"]/1e6:.6f} ms the first herald releases a gate on the T-junction and '
            'a shuttle on the ring. The racetrack and chain are still preparing their pair. '
            f'The run of 24 remote gates, including ion returns, finishes in '
            f'{proof["elapsedNs"]/1e6:.6f} ms on seed 17.</p>'
            '<p>Lean checks the 64 signed programs for one round, then composes that bank 12 times. '
            'The dispatcher can use each completed service and readout independently. Blocks meet at '
            'a completion barrier. A reference-entangled simulation checks the recorded run against '
            'the four-qubit input circuit. With these native operations, dependencies and round boundaries, '
            'Lean proves that changing the order of access to shared sites cannot shorten the run, '
            'for every signed outcome and every finite Bell preparation time.</p>'
            '<details><summary>Reproduce the independent heralds</summary>'
            f'<p><a href="{SOURCE.name}" download>Input QASM</a> · '
            f'<a href="{SLUG}.zip" download>Installed native sequence</a> · '
            f'<a href="{OBSERVATIONS.name}" download>Hardware register snapshots</a> · '
            f'<a href="{PROOF}" download>Lean controller and source-channel proof</a></p>'
            f'<pre>python -m qccd.distributed check-native-sequence {SLUG}.zip --source {SOURCE.name} '
            f'--online-blocks --arbitration-splits 16 --factory-seed 17 --observations {OBSERVATIONS.name} --design design.html</pre>'
            f'<pre>python -m zipfile -e {PROOF} proof\npython proof/replay.py PATH_TO_QCCDCERT</pre>'
            '<p>To change the hardware, download the <a href="parallel-native-sequence.zip">one-round '
            'circuit and editable four-QCCD machine</a>. Edit the endpoint geometry, port assignments or '
            'factory lanes in <code>machine.json</code>. Compile that round and link it to the full circuit.</p>'
            '<pre>python -m zipfile -e parallel-native-sequence.zip hardware\n'
            'python -m qccd.distributed compile-native-sequence hardware/input.qasm --machine hardware/machine.json '
            '--seed 2 --block-limit 64 --bell-bound-ns 5000000 --out hardware.zip\n'
            f'python -m qccd.distributed compile-native-sequence {SOURCE.name} --library hardware.zip --out rounds.zip\n'
            'python -m qccd.distributed check-native-sequence rounds.zip --online-blocks --arbitration-splits 16 --factory-seed 17 '
            '--design design.html</pre></details>')
