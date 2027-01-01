"""Compare two output-port schedules on the same native four-module device."""
import json
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from ..distributed.admission import run_bytes
from ..distributed.chain_swaps import played_clock
from ..distributed.circuit_clock import certify_dispatch, forecast, plan_circuit
from ..distributed.continuous import render_machine_design, render_timed_modules
from ..distributed.design_selection import select_design
from ..distributed.dispatch_order import timing_sweep
from .distributed_h_tree import ASSETS, replay_design, write_archive


EXAMPLES = Path(__file__).resolve().parents[2] / "examples/distributed"
DESIGNS = (("port-earliest", "Earliest-ready ports"), ("port-lookahead", "Port lookahead"))
PLAN = "figure-eight-port-plan.json"
SELECTION = "figure-eight-port-selection.json"


def inputs():
    source = (EXAMPLES / "returning-fanout.qasm").read_text(encoding="utf-8")
    machine = json.loads((EXAMPLES / "figure-eight.machine.json").read_bytes())
    return source, (machine, dict(machine, factorySearchLimit=128))


def refresh():
    source, machines = inputs()
    cache = {}
    for (slug, _), machine in zip(DESIGNS, machines, strict=True):
        write_archive(slug, source, machine, cache=cache, timing_trials=128)
    plan = plan_circuit(source, machines[1])
    proof = certify_dispatch(plan)
    (ASSETS / PLAN).write_bytes(run_bytes(dict(plan, schedule=forecast(proof), certificate=proof)))


def catalog(folder, put):
    source, machines = inputs()
    plan = json.loads(Path(copyfile(ASSETS / PLAN, folder / PLAN)).read_bytes())
    if {k: v for k, v in plan.items() if k not in ("schedule", "certificate")} != plan_circuit(source, machines[1]):
        raise ValueError("port comparison has a different source or optimization request")
    proof = certify_dispatch(plan)
    optimum = proof["portSearch"]
    if (proof != plan["certificate"] or forecast(proof) != plan["schedule"] or
            not optimum["complete"] or optimum["assignments"] != 81):
        raise ValueError("incomplete figure-eight port search")
    paths = [ASSETS / f"{slug}.zip" for slug, _ in DESIGNS]
    selection = select_design(paths, (750_000, 15_000_000), statevector=True)
    (folder / SELECTION).write_bytes(run_bytes(selection))
    robust = selection["receipt"]["dataReady"]
    histories, rows = [], []
    for i, (slug, title) in enumerate(DESIGNS):
        machine, run, targets, prepared, nodes, starts, done = replay_design(folder, slug)
        if machine != machines[i] or run["source"] != source:
            raise ValueError("port allocation differs from the installed figure-eight design")
        with ZipFile(folder / f"{slug}.zip") as archive:
            trial = json.loads(archive.read("factory-histories.json"))
            clock = played_clock(archive)
        if timing_sweep(clock, 128, 64, cached_proof=trial["timingProof"]) != trial:
            raise ValueError("paired factory timing trials differ from the native clock")
        histories.append({r["seed"]: r["dataReadyNs"] for r in trial["completed"]})
        issues = [j["prep"] for j in run["jobs"] if j["prep"]]
        ports = [machine["endpoints"][0]["ports"][p["slots"][0]] for p in issues]
        predicted = next(row["predictedNs"] for row in run["comparison"] if row["policy"] == run["policy"])
        if predicted != optimum["selectedNs" if i else "referenceNs"]:
            raise ValueError("displayed port sequence differs from the verified forecast")
        peer, other = DESIGNS[1-i]
        with TemporaryDirectory() as frames:
            timeline = render_timed_modules(run, targets, prepared, frames, nodes, starts)
            rel = f"distributed/designs/{slug}/index.html"
            page = render_machine_design(
                run, frames, timeline, folder.parent / rel, title=f"{title} on a two-lane figure-eight",
                description=("The hub sends Bell pairs to the chain, ring, racetrack and back to the chain. "
                             f"The requests use {', '.join(ports)} in that order. "
                             "P0 and P2 share a preparation lane. Select a factory ion to inspect its request."),
                related_designs=[(other, f"../{peer}/")],
                reproduction=([("Machine, circuit, native instructions and timing trials", f"../../{slug}.zip"),
                               ("Check the port search", f"../../{PLAN}"), ("Native clock comparison", f"../../{SELECTION}")],
                              f"python -m zipfile -e {slug}.zip replay\npython -m qccd.distributed compile-circuit "
                              "replay/input.qasm replay/machine.json --seed 2 --out run.json\n"
                              "python -m qccd.distributed check-endpoints run.json replay/native-programs.json "
                              "--statevector --design design.html"))
            put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
        rows.append(f'<tr><th scope="row"><a href="designs/{slug}/">{title}</a></th><td>{" → ".join(ports)}</td>'
                    f'<td>{predicted/1e6:.3f} ms</td><td>{done/1e6:.3f} ms</td>'
                    f'<td>{trial["medianDataReadyNs"]/1e6:.3f} ms</td></tr>')
    first, second = histories
    if first.keys() != second.keys() or len(first) != 128:
        raise ValueError("missing a matched retry history")
    wins = sum(second[k] < first[k] for k in first)
    ties = sum(second[k] == first[k] for k in first)
    return ('<h2 id="factory-port-dispatch">Which factory output should prepare the next Bell pair?</h2>'
            '<p>Four remote CNOTs use the same figure-eight hub and two preparation lanes. Ports P0 and P2 '
            'share a lane. P1 has its own. The compiler can score the remaining gates before choosing the first port. '
            'Lean checks all 81 assignments for this gate order at the modeled mean Bell service time.</p>'
            '<div class="tw"><table><thead><tr><th>Schedule and animation</th><th>Hub outputs</th>'
            '<th>Circuit forecast</th><th>Native data ready, seed 2</th><th>Native median, 128 histories</th>'
            '</tr></thead><tbody>' + ''.join(rows) + '</tbody></table></div>'
            f'<p>With the recorded gate readouts held fixed, lookahead finished sooner on {wins} histories, tied on '
            f'{ties} and finished later on {128-wins-ties}. With each Bell service varying independently from 0.75 to '
            f'15 ms, {DESIGNS[robust["selected"]][1]} minimizes the largest delay relative to the faster of the '
            f'two native schedules. Its largest such delay is {robust["maxDelayNs"]/1e6:.3f} ms.</p>'
            f'<p><a href="{PLAN}" download>Download the port assignment proof</a> · '
            f'<a href="{SELECTION}" download>Download the native timing comparison</a>.</p>'
            '<details><summary>Reproduce the search</summary><pre>python -m zipfile -e port-earliest.zip replay\n'
            'python -m qccd.distributed compile-circuit replay/input.qasm replay/machine.json --factory-port-search '
            '128 --plan-only --out plan.json\npython -m qccd.distributed check-circuit plan.json</pre></details>')
