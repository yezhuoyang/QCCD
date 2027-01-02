"""Compile two independent Bell states under a signed feedback bank size constraint."""
import json
from itertools import combinations
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from ..distributed.admission import BLOCK_LIMITED_MACHINES, certify, run_bytes, verification_session
from ..distributed.channel_profile import compile_channel_profile, simulate_profile
from ..distributed.controller_bundle import check_profile_program
from ..distributed.native_sequence import check_sequence
from ..distributed.same_replay import same_replay
from .distributed_comb_eight import ASSETS, EXAMPLES, template

SLUG = "signed-block-placement"
SOURCE = EXAMPLES / "two-local-bell-states.qasm"
PROFILE = dict(defaultNs=8_000_000, channels=[])
PROOF = f"{SLUG}-proof.zip"


def proposals():
    free = dict(template(), capacity=[2,2], localCxNs=50_000_000, factoryLanes=[[0,0],[0,1]])
    free.pop("homes")
    fixed = dict(free, homes=[0,0,1,1])
    small = dict(free, capacity=[1]*4, slots=[2]*4, endpoints=free["endpoints"]*2,
                 factoryLanes=free["factoryLanes"]*2,
                 links=[dict(a=a,b=b,channel=i) for i,(a,b) in enumerate(combinations(range(4),2))])
    return [dict(fixed, links=[]), fixed, small, free]


@verification_session()
def refresh():
    with TemporaryDirectory() as tmp:
        paths = []
        for i, m in enumerate(proposals()):
            path = Path(tmp) / f"machine-{i}.json"
            path.write_bytes(run_bytes(m))
            paths.append(path)
        profile = Path(tmp) / "profile.json"
        profile.write_bytes(run_bytes(PROFILE))
        compile_channel_profile(SOURCE, paths, profile, ASSETS / PROOF, limit=7, simulate=True)


@verification_session()
def catalog(folder, put):
    proof = copyfile(ASSETS / PROOF, folder / PROOF)
    native = folder / f"{SLUG}.zip"
    with ZipFile(proof) as z:
        packet, result, sims = (json.loads(z.read(n)) for n in ("witness.json", "receipt.json", "simulations.json"))
        native.write_bytes(z.read("selected.zip"))
    machines = proposals()
    if (packet["source"] != SOURCE.read_text(encoding="utf-8") or packet["profile"] != PROFILE
            or packet["blockLimit"] != 7 or [g["machine"] for g in packet["machines"]] != machines
            or certify(packet, checker=BLOCK_LIMITED_MACHINES) != result or result["selectedMachine"] != 3):
        raise ValueError("the signed block comparison differs from its source, hardware or selection")
    disconnected, pinned, crowded, working = result["machines"]
    if (disconnected["cut"]["status"] != "infeasible" or working["controllerCount"] != 1
            or any(g["blockCut"]["status"] != "requires-remote" for g in (pinned, crowded))):
        raise ValueError("the physical and software exclusions differ from the published machines")
    check_profile_program(packet, result, native)
    rel = f"distributed/designs/{SLUG}/index.html"
    page = folder.parent / rel
    page.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as tmp:
        original = Path(tmp) / "machine.json"
        original.write_bytes(run_bytes(machines[3]))
        checked = check_sequence(native, source_file=SOURCE, original_machine=original, design=page,
                                 factory_seed=17, simulate_all=1, archive_href=f"../../{native.name}",
                                 design_title="Two local Bell states on a comb and a figure-eight",
                                 related_designs=[("Compare hardware and reproduce", f"../../#{SLUG}"),
                                                  ("Follow a remote CNOT", "../comb-figure-eight-1-2/")])
    program = packet["candidates"][0]["program"]
    homes = program["synthesis"]["localBlockPlacement"]["homes"]
    if (homes[0] != homes[2] or homes[1] != homes[3] or homes[0] == homes[1]
            or checked["remoteCalls"] != 0 or checked["exhaustiveSimulation"]["branches"] != 1
            or checked["exhaustiveSimulation"]["minimumProcessFidelity"] < 1 - 1e-10):
        raise ValueError("the native run must prepare one Bell state locally on each QCCD")
    row, = result["controllers"]
    if not same_replay(sims, [simulate_profile(program, checked, PROFILE, row)]):
        raise ValueError("local statevector or QCCDCert timing replay differs from the comparison")
    put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
    return (f'<h3 id="{SLUG}">Can both QCCDs prepare a Bell state with seven feedback arms?</h3>'
            '<p>The source entangles q[0] with q[2] and q[1] with q[3]. A remote CNOT in this protocol '
            'has eight combinations of Bell sign and readouts. The compiler has room for seven signed '
            'programs per block, so it must place each pair together.</p>'
            '<div class="tw"><table><thead><tr><th>Hardware and placement</th><th>Compiler result</th></tr>'
            '</thead><tbody><tr><th>No link between the fixed homes</th><td>Physical optical cut</td></tr>'
            '<tr><th>Connected, same fixed homes</th><td>Both CNOTs cross the link and require eight arms</td></tr>'
            '<tr><th>Four linked QCCDs with one seat each</th><td>Every placement separates both pairs</td></tr>'
            '<tr><th>Comb and figure-eight with two seats each</th>'
            f'<td><a href="designs/{SLUG}/">Play both QCCDs</a> · one arm · {row["worstNs"]/1e6:.3f} ms</td>'
            '</tr></tbody></table></div>'
            '<p>Both CNOTs in the selected Design run on resident ions. The factories stay idle throughout. '
            'The placement forecast uses 50 ms per local CNOT for this experiment. The table reports '
            'the completion time of the compiled native pulses.</p>'
            f'<details><summary>Reproduce the placement and native simulation</summary><p><a href="{PROOF}" download>'
            'Download the source, four hardware submissions, native program and Lean proof</a>.</p>'
            f'<pre>python -m zipfile -e {PROOF} comparison\n'
            'python -m qccd.distributed select-channel-profile comparison/input.qasm '
            + ' '.join(f'comparison/designs/{i}/machine.json' for i in range(4)) +
            ' --synthesize --block-limit 7 --profile comparison/profile.json --simulate --out result.zip\n'
            'python comparison/replay.py path/to/QCCDCert --block-limit 7</pre></details>')
