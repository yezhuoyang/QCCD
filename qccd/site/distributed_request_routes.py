"""Compare optical connectivity on the same three-module machine and input circuit."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from ..distributed.admission import DURATION_COMPARISON, SOURCE_REQUESTS, checker_hash, checker_sources, run_bytes
from ..distributed.continuous import render_machine_design, render_timed_modules
from ..distributed.design_selection import align_requests, clock_plan, logical_requests, replay_bounds, select_design, source_request_input
from .distributed_h_tree import ASSETS, replay_design, write_archive


DESIGNS = (("source-direct", "Direct optical link"), ("source-relay", "Through the T-junction relay"))
EVIDENCE = "source-request-routes.zip"
INTERVAL = (750_000, 15_000_000)


def route_machines():
    examples = Path(__file__).resolve().parents[2] / "examples" / "distributed"
    chain, race = json.loads((examples / "feedback-chain-racetrack.machine.json").read_bytes())["endpoints"]
    junction = json.loads((examples / "feedback-junction-ring.machine.json").read_bytes())["endpoints"][0]
    source = (examples / "source-request-routes.qasm").read_text(encoding="utf-8")
    for i, (slug, _) in enumerate(DESIGNS):
        links = [dict(a=0, b=1, channel=0), dict(a=1, b=2, channel=1)]
        if i == 0:
            links.append(dict(a=0, b=2, channel=2))
        machine = dict(endpoints=[dict(chain, ports=chain["ports"][:1]), junction, race], homes=[0,1,2],
                       capacity=[1,1,1], slots=[1,2,1], factoryLanes=[[0],[0,1],[0]], links=links,
                       singleNs=10_000, localCxNs=550_000, remoteCxNs=1_602_000, routing="bridge")
        yield slug, source, machine


def refresh():
    cache = {}
    for slug, source, machine in route_machines():
        write_archive(slug, source, machine, cache=cache)
    result = select_design([ASSETS / f"{slug}.zip" for slug, _ in DESIGNS], INTERVAL, statevector=True)
    (ASSETS / "source-request-routes.json").write_bytes(run_bytes(result))


def catalog(folder, put):
    result = json.loads((ASSETS / "source-request-routes.json").read_bytes())
    request, receipt = result["comparisonInput"], result["receipt"]
    states = [replay_design(folder, slug) for slug, _ in DESIGNS]
    runs = [s[1] for s in states]
    checked = [(logical_requests(s[1]), clock_plan(dict(nodes=s[4])), {}) for s in states]
    plans, labels = align_requests(checked)
    mappings = [record["factoryJobMap"] for _, _, record in checked]
    packet = source_request_input(runs, labels, mappings, fixed_feedback=True)
    if (plans != request["plans"] or run_bytes(labels) != run_bytes(result["requests"])
            or request["intervals"] != [dict(job=i, low=INTERVAL[0], high=INTERVAL[1])
                                         for i in sorted(l["job"] for l in labels)]
            or result["sourceRequests"]["run_sha256"] != hashlib.sha256(run_bytes(packet)).hexdigest()
            or result["sourceRequests"]["checker_sha256"] != checker_hash(SOURCE_REQUESTS, packet)
            or receipt["run_sha256"] != hashlib.sha256(run_bytes(request)).hexdigest()
            or receipt["checker_sha256"] != checker_hash(DURATION_COMPARISON, request)):
        raise ValueError("source correspondence or physical clock differs from the verified route comparison")
    replay_bounds(plans, request["intervals"], receipt)
    table = []
    with ZipFile(folder / EVIDENCE, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("source-requests.json", run_bytes(packet))
        archive.writestr("selection.json", run_bytes(result))
        archive.writestr("comparison-input.json", run_bytes(request))
        for checker, prefix in ((SOURCE_REQUESTS, "requests"), (DURATION_COMPARISON, "timing")):
            for src in checker_sources(checker, lanes=True):
                archive.write(src, f"lean/{prefix}/{src.name}")
    for i, ((slug, title), state) in enumerate(zip(DESIGNS, states, strict=True)):
        machine, run, targets, prepared, nodes, starts, done = state
        other, _ = DESIGNS[1-i]
        name = f"{slug}.zip"
        if result["designs"][i]["sha256"] != hashlib.sha256((folder / name).read_bytes()).hexdigest():
            raise ValueError(f"the native archive differs for {slug}")
        rel = f"distributed/designs/{slug}/index.html"
        with TemporaryDirectory() as frames:
            timeline = render_timed_modules(run, targets, prepared, frames, nodes, starts)
            by_id = {label["job"]: label for label in labels}
            page = render_machine_design(run, frames, timeline, folder.parent / rel, title=title,
                request_map={job: by_id[shared] for job, shared in mappings[i]},
                description="Follow both source CNOTs on the chain, T-junction and racetrack. Select each factory delivery to inspect its native job.",
                related_designs=[("Play the other optical network", f"../{other}/")],
                reproduction=([("Circuit, machine and native schedules", f"../../{name}"),
                               ("Other optical network", f"../../{other}.zip"),
                               ("Source request map and timing witnesses", f"../../{EVIDENCE}")],
                              f"python -m zipfile -e {EVIDENCE} evidence\n"
                              "python -m qccd.distributed check-source-requests evidence/source-requests.json\n"
                              f"python -m zipfile -e {name} replay\n"
                              "python -m qccd.distributed check-endpoints replay/source-run.json replay/native-programs.json --statevector --design replay.html\n"
                              "python -m qccd.distributed select-design source-direct.zip source-relay.zip "
                              "--service-ns 750000 15000000 --statevector --out selection.json"))
            put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
        loss = receipt["dataReady"]["rows"][i]["maxDelayNs"]
        table.append(f'<tr><td><a href="designs/{slug}/">{title}</a></td><td>{len(machine["links"])}</td>'
                     f'<td>{len(mappings[i])}</td><td>{done / 1e6:.3f} ms</td><td>{loss / 1e6:.3f} ms</td></tr>')
    counterexample = receipt["dataReady"]["rows"][0]["witnesses"][1]
    waits = dict(counterexample["durations"])
    first, direct_only = (waits[j] / 1e6 for _, j in mappings[0])
    relay_waits = ", ".join(f"{waits[j] / 1e6:g}" for _, j in mappings[1][1:])
    return ('<h2 id="source-request-routes">Two CNOTs with and without a direct optical link</h2>'
            '<p>Play the same circuit on three QCCDs. The chain and racetrack each have one factory lane. '
            'The T-junction between them has two. Only the optical links change.</p>'
            '<div class="tw"><table><thead><tr><th>Play and debug</th><th>Optical links</th>'
            '<th>Bell pairs consumed</th><th>Data ready in playback</th><th>Worst extra time to data ready</th>'
            '</tr></thead><tbody>' + ''.join(table) + '</tbody></table></div>'
            '<p>Both machines use the same pair request for the first CNOT. For the second CNOT the direct link '
            'uses one pair. The relay uses four, visiting each neighboring link twice and restoring the relay data. '
            'Lean checks which requests correspond before comparing times. The bound holds for the displayed '
            'feedback outcomes with each request taking 0.75–15 ms.</p>'
            f'<p>When the shared preparation takes {first:g} ms, the direct-only preparation takes {direct_only:g} ms '
            f'and the four relay preparations take {relay_waits} ms, the relay finishes in '
            f'{counterexample["rightNs"] / 1e6:.3f} ms and the direct machine in '
            f'{counterexample["leftNs"] / 1e6:.3f} ms. '
            f'<a href="{EVIDENCE}">Download the request map and proofs</a>.</p>')
