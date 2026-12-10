"""One triangle graph state on a three-QCCD optical line and a closed triangle."""
import json
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from ..distributed.admission import run_bytes, verification_session
from ..distributed.bridge import certify_relay_cost
from ..distributed.circuit_replay import check_clifford, simulate_output, simulate_process
from ..distributed.continuous import render_machine_design, render_timed_modules
from ..distributed.native_codesign import check_codesign, codesign
from .distributed_h_tree import ASSETS, replay_design, write_archive


EXAMPLES = Path(__file__).resolve().parents[2] / "examples" / "distributed"
DESIGNS = {"triangle-relay": "Optical line with a relay", "triangle-direct": "Direct optical triangle"}
CUTS = "triangle-placement.zip"
RELAY_COST_RECEIPT = "triangle-relay-bell-cost.json"


def direct_lines():
    fixed = dict(machine_for("triangle-relay"), routing="direct")
    return [fixed, {k: v for k, v in fixed.items() if k != "homes"}]


def machine_for(slug):
    if slug not in DESIGNS:
        raise ValueError(f"unknown triangle design {slug}")
    machine = json.loads((EXAMPLES / "offset-junction.machine.json").read_bytes())
    if slug == "triangle-direct":
        machine["routing"] = "direct"
        machine["links"].append(dict(a=0, b=2, channel=2))
    return machine


def signed_branches(run):
    """Check the logical channel across Bell signs and symbolic feed-forward readouts."""
    return check_clifford(run, all_bell_signs=True)["signedBranches"]


@verification_session()
def refresh():
    source = (EXAMPLES / "triangle-graph.qasm").read_text(encoding="utf-8")
    cache = {}
    for slug in DESIGNS:
        write_archive(slug, source, machine_for(slug), cache=cache)
    with TemporaryDirectory() as tmp:
        paths = [Path(tmp) / name for name in ("fixed.json", "free.json")]
        for path, machine in zip(paths, direct_lines(), strict=True):
            path.write_bytes(run_bytes(machine))
        codesign(source, paths, ASSETS / CUTS, machines=True, bell_bound_ns=5_000_000)


@verification_session()
def catalog(folder, put):
    rows, previews = [], []
    for slug, title in DESIGNS.items():
        machine, run, targets, prepared, nodes, starts, done = replay_design(folder, slug)
        source = run.get("routing", {}).get("source", run["source"])
        if machine != machine_for(slug) or source != (EXAMPLES / "triangle-graph.qasm").read_text(encoding="utf-8"):
            raise ValueError("triangle replay has a different source or hardware")
        count = sum(job["prep"] is not None for job in run["jobs"])
        if count != (6 if slug == "triangle-relay" else 3) or simulate_process(run)["processFidelity"] < 1 - 1e-10:
            raise ValueError("remote operations differ from the triangle graph circuit")
        if slug == "triangle-relay":
            cost = certify_relay_cost(run, all_homes=True)
            if (cost["gateLowerBounds"] != [1,1,4] or not cost["allHomes"]["attained"]
                    or cost["allHomes"]["lowerBound"] != count):
                raise ValueError("the optical line failed its Bell consumption proof")
            (folder / RELAY_COST_RECEIPT).write_bytes(run_bytes(cost))
        branches = signed_branches(run)
        _, state = simulate_output(run, reference=False)
        first = state.amp.get(0, 0)
        if abs(abs(first)**2 - 1/8) > 1e-10 or any(
                abs(state.amp.get(word, 0) - first * (-1 if word.bit_count() >= 2 else 1)) > 1e-10
                for word in range(8)):
            raise ValueError("incorrect amplitude or phase in the triangle graph state")
        rel = f"distributed/designs/{slug}/index.html"
        command = (f"python -m zipfile -e {slug}.zip replay\n"
                   "python -m qccd.distributed compile-circuit replay/input.qasm replay/machine.json --seed 2 --out run.json\n"
                   "python -m qccd.distributed check-circuit run.json --statevector --stabilizers\n"
                   "python -m qccd.distributed check-endpoints run.json replay/native-programs.json --statevector --design design.html")
        with TemporaryDirectory() as frames:
            timeline = render_timed_modules(run, targets, prepared, frames, nodes, starts)
            page = render_machine_design(run, frames, timeline, folder.parent / rel, title=title,
                description=("Prepare a three-qubit graph state on a chain, an offset double junction and a docked ring. "
                             + ("Follow four remote CNOTs through the middle data ion for the closing graph edge."
                                if slug == "triangle-relay" else
                                "Follow the closing graph edge over the optical link between the chain and the ring.")),
                related_designs=[(label, f"../{peer}/") for peer, label in DESIGNS.items() if peer != slug],
                reproduction=([("Circuit, editable machine, native shuttles and Lean receipt", f"../../{slug}.zip")], command))
            put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
        rows.append(f'<tr><td><a href="designs/{slug}/">{title}</a></td><td>{count}</td><td>{branches:,}</td>'
                    f'<td>{done/1e6:.3f} ms</td><td><a href="{slug}.zip" download>Reproduce</a></td></tr>')
        image = f"{slug}.png"
        copyfile(ASSETS / image, folder / image)
        caption = ("The three QCCDs on the optical line." if slug == "triangle-relay" else
                   "The middle QCCD and its two-lane factory in the optical triangle.")
        previews.append(f'<figure class="fig"><a href="designs/{slug}/"><img src="{image}" alt="{caption}">'
                        f'<b>{title}</b></a><figcaption>{caption}</figcaption></figure>')
    archive = copyfile(ASSETS / CUTS, folder / CUTS)
    report = check_codesign(archive)
    with ZipFile(archive) as evidence:
        if evidence.read("input.qasm").decode() != source or any(
                json.loads(evidence.read(f"machines/{i}.json")) != machine for i, machine in enumerate(direct_lines())):
            raise ValueError("direct-placement evidence differs from the displayed line or input circuit")
    if report["status"] != "infeasible" or [row["certificate"]["theorem"].split(".")[-1]
            for row in report["inputs"]] != ["fixed_no_schedule", "free_no_schedule"]:
        raise ValueError("both direct-only line proposals need verified placement exclusions")
    return ('<h2 id="triangle-network">Three different QCCDs, one graph state</h2>'
            '<p>A four-site chain and a docked ring each have a single-lane Bell factory. Between them, '
            'two offset junctions connect a two-lane factory to a shared storage site and gate. '
            'Play either machine to inspect all three factories and QCCDs on one clock.</p>'
            '<div class="gallery">' + ''.join(previews) + '</div>'
            '<p>On the optical line the closing graph edge goes through the middle data ion, which must '
            'finish the relay with its quantum information restored. Adding a link between the outer modules '
            'lets them execute that edge directly. Both simulations use the same circuit and qubit homes. '
            'Times include sampled preparation retries, shuttles, gates and feedback (seed 2).</p>'
            '<div class="tw"><table><thead><tr><th>Machine design</th><th>Bell pairs consumed</th><th>Logical outcomes checked</th>'
            '<th>Data ready</th><th>Replay files</th></tr></thead><tbody>' + ''.join(rows) + '</tbody></table></div>'
            '<details><summary>Could changing the qubit homes eliminate the relay?</summary>'
            '<p>The two adjacent interactions each consume one pair. The closing interaction consumes four. '
            'Lean proves that six is the minimum on this line over all data placements, including routes '
            'that use different intermediate ions in the four-sweep protocol. '
            f'<a href="{RELAY_COST_RECEIPT}" download>Download the verified per-gate counts and relay paths</a>.</p>'
            '<pre>python -m zipfile -e triangle-relay.zip line\n'
            'python -m qccd.distributed check-circuit line/source-run.json --all-relay-homes --stabilizers</pre>'
            '<p>Each QCCD has one data seat. Every pair of source qubits interacts, but the ends of the optical '
            'line have no direct link. Lean checks that every placement on the direct-only line fails, including '
            'the homes used above. <a href="triangle-placement.zip" download>Download both machine inputs and proofs</a>.</p>'
            '<pre>python -m zipfile -e triangle-placement.zip replay\n'
            'python -m qccd.distributed check-native-codesign triangle-placement.zip '
            '--machines replay/machines/0.json replay/machines/1.json</pre></details>')
