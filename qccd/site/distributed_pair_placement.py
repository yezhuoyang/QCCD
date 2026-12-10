"""Compare Bell demand before and after reassigning data ions on the same hardware."""
import json
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from ..distributed.admission import run_bytes, verification_session
from ..distributed.circuit import compile_circuit
from ..distributed.circuit_replay import check_clifford
from ..distributed.continuous import render_machine_design, render_timed_modules
from ..distributed.pair_placement import optimize, verify, verify_native
from ..distributed.sequence_synthesis import synthesize_sequence
from .distributed_h_tree import ASSETS, replay_design, write_archive
from .distributed_triangle import EXAMPLES, machine_for, signed_branches


DESIGNS = {"weighted-homes-initial": "Original qubit homes", "weighted-homes-minimum": "Minimum Bell consumption"}
EVIDENCE = "weighted-homes-placement.zip"
NATIVE = "weighted-homes-controller.zip"
LARGE = "ghz64-pair-placement.zip"


def problem():
    source = (EXAMPLES / "weighted-interactions.qasm").read_text(encoding="utf-8")
    machine = machine_for("triangle-direct")
    machine.update(capacity=[1,2,1], homes=[1,1,0,2], endpointRouting="joint-shuttles")
    machine["endpoints"][1]["residentSites"] = ["Gate","West"]
    return source, machine


def scaling_case():
    width = 64
    source = ('OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[64];\nh q[0];\n'
              + ''.join(f'cx q[{i}],q[{i+1}];\n' for i in range(width-1)))
    machine = dict(capacity=[1]*width, homes=list(range(width)), slots=[1]+[2]*(width-2)+[1],
                   links=[dict(a=i,b=i+1,channel=i) for i in range(width-1)],
                   factoryLanes=[[0]]+[[0,1] if i%2 else [0,0] for i in range(1,width-1)]+[[0]],
                   singleNs=10_000, localCxNs=550_000, remoteCxNs=1_602_000)
    return source, machine


def archive_case(path, record, run):
    with TemporaryDirectory(dir=path.parent) as tmp:
        staged = Path(tmp) / path.name
        with ZipFile(staged, "w", ZIP_DEFLATED) as z:
            z.writestr("input.qasm", record["source"])
            for name, value in (("machine",record["machine"]), ("placement",record), ("run",run)):
                z.writestr(name+".json", run_bytes(value))
        staged.replace(path)


def replay_case(path, inputs):
    source, machine = inputs
    with ZipFile(path) as z:
        record = json.loads(z.read("placement.json"))
        run = json.loads(z.read("run.json"))
        if (record["source"] != source or record["machine"] != machine or z.read("input.qasm").decode() != source
                or json.loads(z.read("machine.json")) != machine):
            raise ValueError("pair placement comparison has different inputs")
    if compile_circuit(source,dict(machine,homes=record["homes"]),seed=2) != run:
        raise ValueError("sampled execution differs from the certified qubit homes")
    return record, run, verify(record,run=run)


@verification_session()
def refresh():
    source, machine = problem()
    record = optimize(source,machine)
    placed = dict(machine,homes=record["homes"])
    cache = {}
    for slug, hardware in zip(DESIGNS,(machine,placed),strict=True):
        write_archive(slug,source,hardware,cache=cache)
    archive_case(ASSETS / EVIDENCE,record,compile_circuit(source,placed,seed=2))
    synthesize_sequence(source,placed,ASSETS / NATIVE,8,bell_bound_ns=5_000_000,shuttle_search="repair")
    source, machine = scaling_case()
    record = optimize(source,machine)
    archive_case(ASSETS / LARGE,record,compile_circuit(source,dict(machine,homes=record["homes"]),seed=2))


@verification_session()
def catalog(folder, put):
    for name in (EVIDENCE,NATIVE,LARGE):
        copyfile(ASSETS / name, folder / name)
    record, chosen, bound = replay_case(folder / EVIDENCE,problem())
    native = verify_native(record,folder / NATIVE,simulate_all=64)
    large_record, large_run, scaling = replay_case(folder / LARGE,scaling_case())
    symbolic = check_clifford(large_run)
    if (bound["scheduledPairs"] != 2 or native["signedBranches"] != 64 or scaling["scheduledPairs"] != 63
            or native["bellBoundNs"] != 5_000_000
            or native["exhaustiveSimulation"]["minimumProcessFidelity"] < 1 - 1e-10
            or not large_record["certificate"]["theorem"].endswith(".single_seats") or symbolic["independentReadouts"] != 126):
        raise ValueError("unexpected minimum or feedback count in pair placement comparison")
    preps = [j["prep"] for j in large_run["jobs"] if j["prep"]]
    peak = max(sum(p["beginNs"] <= row["beginNs"] < p["readyNs"] for p in preps) for row in preps)
    rows = []
    for slug,title in DESIGNS.items():
        optimal = slug == "weighted-homes-minimum"
        machine, run, targets, prepared, nodes, starts, done = replay_design(folder,slug)
        expected = dict(record["machine"],homes=record["homes"]) if optimal else record["machine"]
        count = sum(j["prep"] is not None for j in run["jobs"])
        if machine != expected or run["source"] != record["source"] or (optimal and run != chosen) or count != (2 if optimal else 4):
            raise ValueError("animation differs from its placement or Bell demand")
        branches = signed_branches(run)
        rel = f"distributed/designs/{slug}/index.html"
        command = (f"python -m zipfile -e {slug}.zip replay\n"
                   "python -m qccd.distributed check-endpoints replay/source-run.json replay/native-programs.json "
                   "--statevector --design design.html")
        files = [("Native shuttles, source circuit and recorded run",f"../../{slug}.zip")]
        if optimal:
            files.extend([("Placement evidence and editable inputs",f"../../{EVIDENCE}"),
                          ("Signed native controller",f"../../{NATIVE}")])
            command += (f"\npython -m zipfile -e {EVIDENCE} placement\n"
                        "python -m qccd.distributed check-pairs placement/placement.json --run placement/run.json\n"
                        f"python -m qccd.distributed check-pairs placement/placement.json --native {NATIVE}")
        with TemporaryDirectory() as frames:
            timeline = render_timed_modules(run,targets,prepared,frames,nodes,starts)
            page = render_machine_design(run,frames,timeline,folder.parent / rel,title=title,
                description=("Follow the same five CNOTs across the chain, double junction and ring. "
                             + ("The middle QCCD holds q1 and q2. Their three CNOTs run locally."
                                if optimal else "The middle QCCD holds q0 and q1. Each interaction with q2 needs a Bell pair.")),
                related_designs=[(label,f"../{peer}/") for peer,label in DESIGNS.items() if peer != slug],
                reproduction=(files,command))
            put(rel,page.read_text(encoding="utf-8"),3,"distributed")
        rows.append(f'<tr><td><a href="designs/{slug}/">{title}</a></td><td>{", ".join(map(str,machine["homes"]))}</td>'
                    f'<td>{count}</td><td>{branches:,}</td><td>{done/1e6:.3f} ms</td></tr>')
    return ('<h2 id="minimum-bell-pairs">How many Bell pairs does this circuit need?</h2>'
            '<p>The middle QCCD has room for two data ions. The chain and the docked ring have one seat each. '
            'Qubits 1 and 2 interact three times. Keeping them together leaves just the two outer CNOTs '
            'to request Bell pairs. Lean proves that every direct placement needs at least two pairs. '
            'Play either schedule to inspect the shuttles, both factory lanes and all four data ions.</p>'
            '<div class="tw"><table><thead><tr><th>Play design</th><th>Homes of q0, q1, q2, q3</th>'
            '<th>Pairs consumed</th><th>Logical outcomes checked</th><th>Data ready, seed 2</th>'
            '</tr></thead><tbody>' + ''.join(rows) + '</tbody></table></div>'
            f'<p><a href="{EVIDENCE}" download>Download the placement proof and inputs</a> · '
            f'<a href="{NATIVE}" download>Download the native controller for the selected homes</a>. '
            f'The native compiler checked {native["checkedPrograms"]} signed block programs and selected a '
            f'{native["blocks"]}-block schedule. With up to 5 ms to prepare each pair, its verified worst '
            f'completion time is {native["worstBlockSumNs"]/1e6:.3f} ms. All 64 signed branches reproduced '
            'the input channel in a native statevector simulation.</p>'
            f'<pre>python -m zipfile -e {EVIDENCE} placement\n'
            'python -m qccd.distributed optimize-pairs placement/input.qasm placement/machine.json --out optimal.json\n'
            f'python -m qccd.distributed check-pairs optimal.json --native {NATIVE}\n'
            f'python -m qccd.distributed check-native-sequence {NATIVE} --simulate-all 64</pre>'
            '<details><summary>Repeat the resource check on 64 modules</summary>'
            '<p>A 64-qubit GHZ circuit runs along an optical line with one data seat per module. '
            'All 63 CNOTs consume pairs at every legal placement. The circuit simulator checked all '
            f'126 feed-forward readouts symbolically for the recorded Bell signs. At peak, {peak} pair '
            'preparations overlap in the sampled circuit schedule. '
            f'<a href="{LARGE}" download>Download the circuit, machine, placement proof and simulation</a>.</p>'
            f'<pre>python -m zipfile -e {LARGE} ghz\n'
            'python -m qccd.distributed check-pairs ghz/placement.json --run ghz/run.json\n'
            'python -m qccd.distributed check-circuit ghz/run.json --stabilizers</pre></details>')
