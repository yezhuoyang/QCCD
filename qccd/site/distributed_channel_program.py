"""Compile the same circuit on four candidate machines and play the selected native program."""
import json
from html import escape
from shutil import copyfile
from tempfile import TemporaryDirectory
from pathlib import Path
from zipfile import ZipFile

from ..distributed.admission import CHANNEL_MACHINES, certify, run_bytes, verification_session
from ..distributed.channel_profile import compile_channel_profile, simulate_profile
from ..distributed.controller_bundle import check_profile_program
from ..distributed.native_sequence import check_sequence
from ..distributed.same_replay import same_replay
from .distributed_ghz_floorplans import EXAMPLES
from .distributed_h_tree import ASSETS
from .distributed_screening import machines, rail_proposals

SLUG = "channel-compiled"
PROOF = SLUG + "-proof.zip"
NATIVE = SLUG + "-native.zip"
CUTS = SLUG + "-cuts.zip"
SOURCE = EXAMPLES / "feedback-junction-ring.qasm"
PROFILE = {"defaultNs": 1_000_000, "channels": [[0, 8_000_000]]}


def proposals():
    optical = machines()
    return [rail_proposals()[0], optical[3], optical[0], optical[1]]


@verification_session()
def refresh():
    with TemporaryDirectory() as tmp:
        profile = Path(tmp) / "profile.json"
        profile.write_bytes(run_bytes(PROFILE))
        paths = []
        for name, machine in proposals():
            path = Path(tmp) / name
            path.write_bytes(run_bytes(machine))
            paths.append(path)
        compile_channel_profile(SOURCE, paths, profile, ASSETS / PROOF, limit=8, simulate=True)
        compile_channel_profile(SOURCE, paths[::2], profile, ASSETS / CUTS, limit=8, simulate=True)


def read_comparison(folder, filename, designs, selected):
    path = folder / filename
    copyfile(ASSETS / filename, path)
    with ZipFile(path) as z:
        p, report, sims = (json.loads(z.read(k)) for k in ("witness.json", "receipt.json", "simulations.json"))
        if ("selected.zip" in z.namelist()) != (selected is not None):
            raise ValueError("the channel comparison has an unexpected playable program")
        if selected is not None:
            (folder / NATIVE).write_bytes(z.read("selected.zip"))
    if (p["source"] != SOURCE.read_text(encoding="utf-8") or p["profile"] != PROFILE or
            [entry["machine"] for entry in p["machines"]] != designs or report["selectedMachine"] != selected or
            certify(p, checker=CHANNEL_MACHINES) != report):
        raise ValueError("channel comparison differs from the submitted source, hardware or selected machine")
    return p, report, sims


@verification_session()
def catalog(folder, put):
    designs = [m for _, m in proposals()]
    p, report, sims = read_comparison(folder, PROOF, designs, 3)
    _, exhausted, empty = read_comparison(folder, CUTS, designs[::2], None)
    if (report["machines"][::2] != exhausted["machines"] or empty or exhausted["status"] != "infeasible" or
            [p["machines"][i]["cut"]["format"] for i in (0, 2)] !=
            ["qccd.native-rail-cut.v1", "qccd.optical-cut.v1"]):
        raise ValueError("the two excluded inputs must reproduce their original rail and optical obstructions")
    program = folder / NATIVE
    check_profile_program(p, report, program)
    # These two pre-herald controllers have one remote operation and no extra relay register.
    for c, row, saved in zip(p["candidates"], report["controllers"], sims, strict=True):
        replay = simulate_profile(c["program"], dict(dataQubits=2, physicalQubits=4), PROFILE, row)
        if not same_replay(saved, replay):
            raise ValueError("source-compiled channel comparison failed statevector replay")
    rel = f"distributed/designs/{SLUG}/index.html"
    page = folder.parent / rel
    page.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as tmp:
        hardware = Path(tmp) / "machine.json"
        hardware.write_bytes(run_bytes(designs[report["selectedMachine"]]))
        checked = check_sequence(program, source_file=SOURCE, original_machine=hardware, factory_seed=17,
                                 simulate_all=8, design=page, archive_href=f"../../{NATIVE}",
                                 design_title="Compile a remote CNOT on a chain and a racetrack",
                                 related_designs=[("Compare all four machines and reproduce", f"../../#{SLUG}")])
    exhaustive = checked["exhaustiveSimulation"]
    if exhaustive["branches"] != 8 or exhaustive["minimumProcessFidelity"] < 1 - 1e-10:
        raise ValueError("the selected native Design failed signed statevector replay")
    put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
    times = iter(report["controllers"])
    labels = ("H-tree and chain", "T-junction and docked ring", "Chain and racetrack, link removed",
              "Chain and racetrack, link installed")
    rail, optical = (report["machines"][i]["cut"] for i in (0, 2))
    boundary, = rail["railCuts"]
    blocked = ", ".join(dict.fromkeys(" → ".join(map(escape, leg)) for leg in boundary["blockedJourneys"]))
    slots = ", ".join(map(str, boundary["slots"]))
    q, r = optical["wires"]
    a, b = optical["modules"]
    reasons = {0: f'The storage rail on QCCD {boundary["module"]} cannot carry ions on {blocked} '
                  f'from loading ports {slots}.',
               2: f'CNOT q[{q}] → q[{r}] has fixed homes on QCCDs {a} and {b} in separate optical components.'}
    rows = []
    for i, (label, group) in enumerate(zip(labels, report["machines"], strict=True)):
        finish = min((next(times)["worstNs"] for _ in range(group["controllerCount"])), default=None)
        result = reasons[i] if finish is None else f'{finish/1e6:.3f} ms'
        rows.append(f'<tr><th scope="row">{label}</th><td>{result}</td></tr>')
    return (f'<h3 id="{SLUG}">Which machines can execute this remote gate?</h3>'
            '<p>The input applies H and T, a remote CNOT, then T† and H. Each optical channel has '
            'up to 8 ms to prepare a pair on the connected designs. Lean checks the obstructions and '
            'the exact worst completion time of each generated controller.</p>'
            '<div class="tw"><table><thead><tr><th>Submitted hardware</th><th>Worst finish or obstruction</th>'
            '</tr></thead><tbody>' + ''.join(rows) + '</tbody></table></div><p>'
            f'<a href="designs/{SLUG}/">Play the selected chain and racetrack together</a>. '
            'The Design replays a seeded herald history and exposes the factory lanes, transport '
            'instructions and gates. Statevector replay checks all eight signed branches.</p>'
            f'<details><summary>Compile and reproduce</summary><p><a href="{PROOF}" download>'
            'Download the original QASM, four machine files, channel bounds, selected controller and Lean proof</a>. '
            f'<a href="{CUTS}" download>Reproduce the run with only the two excluded machines</a>.</p>'
            f'<pre><code>python -m zipfile -e {PROOF} comparison\n'
            'python -m qccd.distributed select-channel-profile comparison/input.qasm '
            + ' '.join(f'comparison/designs/{i}/machine.json' for i in range(len(designs))) +
            ' --synthesize --block-limit 8 '
            '--profile comparison/profile.json --simulate --out selection.zip\n'
            'python comparison/replay.py path/to/QCCDCert</code></pre></details>')
