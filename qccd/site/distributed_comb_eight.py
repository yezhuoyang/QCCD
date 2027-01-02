"""Compare the same optical gate on a comb and a figure-eight with a shared lane budget."""
import json
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from ..distributed.admission import CHANNEL_WIRINGS, certify, run_bytes, verification_session
from ..distributed.channel_profile import compile_channel_profile, simulate_profile
from ..distributed.controller_bundle import check_channel_program, wiring_programs
from ..distributed.native_sequence import check_sequence
from ..distributed.same_replay import same_replay
from .distributed_ghz_floorplans import EXAMPLES
from .distributed_h_tree import ASSETS

SLUG = "comb-figure-eight"
PROOF = f"{SLUG}-wirings.zip"
SOURCE = EXAMPLES / "reverse-cnot.qasm"
PROFILE = {"defaultNs": 1_000_000, "channels": [[0, 8_000_000]]}


def template():
    base = json.loads((EXAMPLES / "two-ports-per-hub.machine.json").read_bytes())
    endpoints = []
    for name in ("comb-oracle", "figure-eight"):
        layout = json.loads((EXAMPLES / f"{name}.machine.json").read_bytes())["endpoints"][0]
        endpoints.append(dict(layout, ports=layout["ports"][:2]))
    return dict(base, endpoints=endpoints)


@verification_session()
def refresh():
    with TemporaryDirectory() as tmp:
        hardware, profile = (Path(tmp) / name for name in ("template.json", "profile.json"))
        hardware.write_bytes(run_bytes(template()))
        profile.write_bytes(run_bytes(PROFILE))
        compile_channel_profile(SOURCE, [hardware], profile, ASSETS / PROOF, lane_budget=3, limit=8, simulate=True)


def variant(widths):
    return f"{SLUG}-{widths[0]}-{widths[1]}"


@verification_session()
def render_designs(folder, put):
    proof = copyfile(ASSETS / PROOF, folder / PROOF)
    rows = []
    with ZipFile(proof) as archive:
        packet, receipt, simulations = (json.loads(archive.read(n)) for n in
                                       ("witness.json", "receipt.json", "simulations.json"))
        if (packet["template"] != template() or packet["budget"] != 3 or packet["profile"] != PROFILE
                or packet["source"] != SOURCE.read_text(encoding="utf-8")
                or certify(packet, checker=CHANNEL_WIRINGS) != receipt):
            raise ValueError("comb and figure-eight proof differs from the published experiment")
        for machine, index, member in wiring_programs(receipt):
            design = packet["machines"][machine]["machine"]
            widths = tuple(len(set(ports)) for ports in design["factoryLanes"])
            slug = variant(widths)
            native = folder / f"{slug}.zip"
            native.write_bytes(archive.read(member))
            check_channel_program(packet, index, native)
            rel = f"distributed/designs/{slug}/index.html"
            page = folder.parent / rel
            page.parent.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory() as tmp:
                original = Path(tmp) / "machine.json"
                original.write_bytes(run_bytes(design))
                checked = check_sequence(
                    native, source_file=SOURCE, original_machine=original, design=page,
                    factory_seed=17, simulate_all=8, archive_href=f"../../{native.name}",
                    design_title=f"Comb and figure-eight with {widths[0]} + {widths[1]} Bell lanes",
                    related_designs=[("Swap the factory sizes", f"../{variant(widths[::-1])}/"),
                                     ("Compare and reproduce both wirings", f"../../#{SLUG}")])
            if (checked["exhaustiveSimulation"]["branches"] != 8 or
                    checked["exhaustiveSimulation"]["minimumProcessFidelity"] < 1 - 1e-10):
                raise ValueError("a signed controller branch failed to reproduce the reverse CNOT")
            cost = receipt["controllers"][index]
            sim = simulate_profile(packet["candidates"][index]["program"], checked, PROFILE, cost)
            if not same_replay(simulations[index], sim):
                raise ValueError("simulated completion differs from the archived native run")
            put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
            rows.append((widths, slug, cost["worstNs"]))
    if {widths for widths, _, _ in rows} != {(1, 2), (2, 1)}:
        raise ValueError("the two physical factory configurations must both be playable")
    return rows


def section(folder, rows):
    cards = []
    for (comb, eight), slug, ns in rows:
        preview = f"{slug}.png"
        copyfile(ASSETS / preview, folder / preview)
        label = (f'Comb with {comb} {"lane" if comb == 1 else "lanes"}, '
                 f'figure-eight with {eight} {"lane" if eight == 1 else "lanes"}')
        cards.append(f'<figure class="fig"><a href="designs/{slug}/">'
                     f'<img src="{preview}" alt="{label}"><b>Play {comb} + {eight} lanes</b></a>'
                     f'<figcaption>{label}. Worst finish {ns / 1e6:.3f} ms with an 8 ms Bell-pair bound.'
                     '</figcaption></figure>')
    timing = ("Both placements have the same worst finish. This circuit requests only one Bell pair."
              if len({ns for _, _, ns in rows}) == 1 else
              "The factory placement changes the native completion time even for this single Bell request.")
    return (f'<h2 id="{SLUG}">A comb and a figure-eight share three Bell lanes</h2>'
            '<p>One QCCD shuttles along a spine with three teeth. The other has two loops joined at a junction. '
            'Each has two connected loading ports. Give one factory two independent preparation lanes and '
            'wire both ports of the other to a single lane. Play either machine to follow the same remote '
            'CNOT from the reservoirs through distillation to both QCCDs. Both animations replay seed 17. '
            'Pause and click a factory ion to inspect its route.</p>'
            '<div class="gallery">' + ''.join(cards) + '</div>'
            f'<p>{timing} To watch several pairs being prepared at once, '
            '<a href="designs/wheel-mixed/">play the five-QCCD wheel with four different factory sizes</a>.</p>'
            '<details><summary>Reproduce both configurations</summary>'
            '<p>Lean checks every wiring at this budget and ranks the generated native controllers. '
            'Statevector replay checks all eight combinations of Bell sign and endpoint readouts for each Design. '
            f'<a href="{PROOF}" download>Download the circuit, template, bounds, native controllers and proof</a>.</p>'
            f'<pre>python -m zipfile -e {PROOF} comparison\n'
            'python -m qccd.distributed select-channel-profile comparison/input.qasm comparison/template.json '
            '--synthesize --lane-budget 3 --block-limit 8 --profile comparison/profile.json --simulate --out proof.zip\n'
            'python comparison/replay.py path/to/QCCDCert --source comparison/input.qasm '
            '--template comparison/template.json --lane-budget 3 --profile comparison/profile.json</pre></details>')


def catalog(folder, put):
    return section(folder, render_designs(folder, put))
