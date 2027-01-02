"""Replay native placements on a comb and a figure-eight with limited or isolated traps."""
import json
from copy import deepcopy
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from ..distributed.admission import NATIVE_BLOCK_MACHINES, certify, run_bytes, verification_session
from ..distributed.channel_profile import compile_channel_profile, simulate_profile
from ..distributed.controller_bundle import check_profile_program
from ..distributed.native_sequence import check_sequence
from ..distributed.same_replay import same_replay
from ..distributed.sequence_synthesis import synthesize_sequence
from .distributed_block_limit import PROFILE, proposals
from .distributed_h_tree import ASSETS

SLUG = "bell-resident-seats"
PROOF = f"{SLUG}-proof.zip"
REMOTE = f"{SLUG}-remote"
LOCAL = f"{SLUG}-local"
SPLIT = f"{SLUG}-split-rail"
IDLE = f"{SLUG}-idle-ion"
SOURCE = 'OPENQASM 2.0; include "qelib1.inc"; qreg q[2]; h q[0]; cx q[0],q[1];'
IDLE_SOURCE = SOURCE.replace("qreg q[2]", "qreg q[4]") + "\nh q[2];\n"


def machines():
    sparse = proposals()[-1]
    for endpoint in sparse["endpoints"]:
        endpoint["residentSites"] = [endpoint["gate"]]
    roomy = deepcopy(sparse)
    comb = roomy["endpoints"][0]
    comb["residentSites"].append(comb["storage"])
    return sparse, roomy


def split_rail_machine(module=0):
    _, machine = machines()
    eight = machine["endpoints"][1]
    eight["residentSites"].append(eight["storage"])
    endpoint = machine["endpoints"][module]
    rail = endpoint["architecture"]["geometry"]
    rail["segments"] = [s for s in rail["segments"] if endpoint["storage"] not in s["ends"]]
    return machine


@verification_session()
def refresh():
    sparse, roomy = machines()
    with TemporaryDirectory() as tmp:
        base = Path(tmp)
        source, profile = base / "bell.qasm", base / "profile.json"
        source.write_bytes(SOURCE.encode())
        profile.write_bytes(run_bytes(PROFILE))
        designs = [base / "one-seat.json", base / "extra-seat.json"]
        for path, m in zip(designs, [sparse, roomy], strict=True):
            path.write_bytes(run_bytes(m))
        compile_channel_profile(source, designs, profile, ASSETS / PROOF, limit=7, simulate=True)
        synthesize_sequence(SOURCE, sparse, ASSETS / f"{REMOTE}.zip", 8, pre_herald=True)
        synthesize_sequence(SOURCE, split_rail_machine(), ASSETS / f"{SPLIT}.zip", 7, pre_herald=True)
        synthesize_sequence(IDLE_SOURCE, split_rail_machine(1), ASSETS / f"{IDLE}.zip", 7, pre_herald=True)


@verification_session()
def rail_design(folder, put):
    archive = copyfile(ASSETS / f"{SPLIT}.zip", folder / f"{SPLIT}.zip")
    rel = f"distributed/designs/{SPLIT}/index.html"
    page = folder.parent / rel
    page.parent.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory() as tmp:
        source, machine = Path(tmp) / "bell.qasm", Path(tmp) / "machine.json"
        source.write_bytes(SOURCE.encode())
        machine.write_bytes(run_bytes(split_rail_machine()))
        result = check_sequence(archive, source_file=source, original_machine=machine, design=page,
                                factory_seed=17, simulate_all=1, archive_href=f"../../{SPLIT}.zip",
                                design_title="Bell state on a figure-eight beside a disconnected comb",
                                related_designs=[("Play the intact comb", f"../{LOCAL}/"),
                                                 ("Compare resident traps", f"../../#{SLUG}")])
    if (result["machineBinding"]["installedHomes"] != [1, 1] or result["remoteCalls"] != 0
            or result["exhaustiveSimulation"]["minimumProcessFidelity"] < 1 - 1e-10):
        raise ValueError("the checker must bind both Bell-state operands to the working figure-eight")
    put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
    return ('<p>Both QCCDs can also offer two resident traps while only one can shuttle between them. '
            'Disconnect the comb’s storage rail and the compiler places both data ions on the figure-eight. '
            f'<a href="designs/{SPLIT}/">Play the machine with the broken rail</a> · '
            f'<a href="{SPLIT}.zip" download>Download its source, hardware and native controller</a>.</p>')


@verification_session()
def idle_design(folder, put):
    archive = copyfile(ASSETS / f"{IDLE}.zip", folder / f"{IDLE}.zip")
    theorem = NATIVE_BLOCK_MACHINES.with_name("IdleRegister.lean")
    copyfile(theorem, folder / theorem.name)
    rel = f"distributed/designs/{IDLE}/index.html"
    page = folder.parent / rel
    page.parent.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory() as tmp:
        source, machine = Path(tmp) / "input.qasm", Path(tmp) / "machine.json"
        source.write_bytes(IDLE_SOURCE.encode())
        machine.write_bytes(run_bytes(split_rail_machine(1)))
        checked = check_sequence(archive, source_file=source, original_machine=machine, design=page,
                                 simulate_all=1, factory_seed=17, archive_href=f"../../{IDLE}.zip",
                                 design_title="Four data ions on a comb and a split figure-eight",
                                 related_designs=[("Compare resident traps", f"../../#{SLUG}")])
    if (checked["machineBinding"]["installedHomes"] != [0, 0, 1, 1] or checked["dataQubits"] != 4
            or checked["remoteCalls"] != 0 or checked["exhaustiveSimulation"]["minimumProcessFidelity"] < 1 - 1e-10):
        raise ValueError("the native program must implement the full four-wire source on the submitted hardware")
    put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
    return (f'<p><a href="designs/{IDLE}/">Play four ions on three gate-reachable traps</a>. '
            'The comb entangles q[0] and q[1] while the figure-eight applies H to q[2]. '
            'Pause and select the ion in the figure-eight’s isolated storage trap. Its local label q1 '
            'corresponds to source wire q[3], whose state the circuit preserves. '
            f'<a href="{IDLE}.zip" download>Reproduce the four-qubit channel simulation</a> · '
            f'<a href="{theorem.name}" download>Lean proof that an operand placement extends to the full register</a>.</p>')


@verification_session()
def catalog(folder, put):
    sparse, roomy = machines()
    proof = copyfile(ASSETS / PROOF, folder / PROOF)
    remote = copyfile(ASSETS / f"{REMOTE}.zip", folder / f"{REMOTE}.zip")
    local = folder / f"{LOCAL}.zip"
    with ZipFile(proof) as archive:
        packet, receipt, sims = (json.loads(archive.read(n)) for n in ("witness.json", "receipt.json", "simulations.json"))
        local.write_bytes(archive.read("selected.zip"))
    if (packet["source"] != SOURCE or [g["machine"] for g in packet["machines"]] != [sparse, roomy]
            or packet["blockLimit"] != 7 or packet["profile"] != PROFILE
            or certify(packet, checker=NATIVE_BLOCK_MACHINES) != receipt or receipt["selectedMachine"] != 1
            or receipt["machines"][0]["blockCut"]["residentCapacity"] != [1, 1]):
        raise ValueError("native seat comparison differs from the original circuit or available traps")
    check_profile_program(packet, receipt, local)
    rows = []
    with TemporaryDirectory() as tmp:
        source, machine = Path(tmp) / "bell.qasm", Path(tmp) / "machine.json"
        source.write_bytes(SOURCE.encode())
        for slug, archive, m, budget, title, sibling in (
                (REMOTE, remote, sparse, 8, "Remote Bell state with one resident trap on each QCCD", LOCAL),
                (LOCAL, local, roomy, 7, "Local Bell state with a second resident trap on the comb", REMOTE)):
            machine.write_bytes(run_bytes(m))
            rel = f"distributed/designs/{slug}/index.html"
            page = folder.parent / rel
            page.parent.mkdir(exist_ok=True, parents=True)
            checked = check_sequence(
                archive, source_file=source, original_machine=machine, design=page, factory_seed=17,
                simulate_all=budget, archive_href=f"../../{slug}.zip", design_title=title,
                related_designs=[("Play the other placement", f"../{sibling}/"),
                                 ("Compare the resident traps", f"../../#{SLUG}")])
            counts = (checked["remoteCalls"], checked["exhaustiveSimulation"]["branches"])
            if counts != ((1, 8) if slug == REMOTE else (0, 1)) or (
                    checked["exhaustiveSimulation"]["minimumProcessFidelity"] < 1 - 1e-10):
                raise ValueError("a signed native branch failed to prepare the source Bell state")
            if slug == LOCAL:
                i = receipt["selectedInput"]
                simulated = simulate_profile(packet["candidates"][i]["program"], checked, PROFILE, receipt["controllers"][i])
                if not same_replay(sims, [simulated]):
                    raise ValueError("the native seat winner differs from its published timing simulation")
            put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
            milliseconds = checked["replay"]["elapsedNs"] / 1e6
            rows.append(f'<tr><td><a href="designs/{slug}/">{title}</a></td><td>{budget}</td>'
                        f'<td>{counts[0]}</td><td>{milliseconds:.3f} ms</td></tr>')
    return (f'<h3 id="{SLUG}">Where can the two halves of a Bell state live?</h3>'
            '<p>Both QCCDs advertise capacity for two data ions. Start with one permitted resident trap on '
            'each device. The factory must supply a Bell pair across the optical link, and the controller '
            'needs eight signed outcomes. Play the remote Design to follow the factory ions and detector replies. '
            'Then allow a second resident ion at the comb’s storage trap. The compiler places both qubits '
            'on the comb and the same source now runs with one signed outcome.</p>'
            '<div class="tw"><table><thead><tr><th>Play and debug</th><th>Arm limit</th><th>Remote calls</th>'
            '<th>Seed 17 finish</th></tr></thead><tbody>' + ''.join(rows) + '</tbody></table></div>'
            '<details><summary>Reproduce the two placements</summary>'
            f'<p><a href="{PROOF}" download>Download the seven-arm comparison and its Lean proof</a> · '
            f'<a href="{REMOTE}.zip" download>Download the eight-arm remote controller</a>.</p>'
            f'<pre>python -m zipfile -e {PROOF} comparison\n'
            'python comparison/replay.py path/to/QCCDCert --block-limit 7 --execution-theorem\n'
            f'python -m qccd.distributed check-native-sequence {REMOTE}.zip --source comparison/input.qasm '
            '--machine comparison/designs/0/machine.json --simulate-all 8 --factory-seed 17 --design remote.html</pre></details>'
            + rail_design(folder, put) + idle_design(folder, put))
