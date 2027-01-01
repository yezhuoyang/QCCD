import itertools
import json
import math
import re
from zipfile import ZipFile

import pytest

from qccd.cert.toolchain import available
from qccd.cost import corrected_model
from qccd.distributed.__main__ import main
from qccd.distributed.admission import FACTORY_PROJECTION, ROUTED_HANDOFF, certify
from qccd.distributed.check import branch, check, native_branch
from qccd.distributed.factory import EXCITATION, branches, study
from qccd.distributed.handoff import GATE, PORT, STORE
from qccd.distributed.local import (
    architecture,
    compile_local,
    local_sources,
    prepare_consumer,
)
from qccd.distributed.pipeline import pipeline
from qccd.distributed.protocol import lower, simulate
from qccd.distributed.shared_clock import raw_witness
from qccd.site import distributed

SOURCE = 'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[2];\ncx q[0],q[1];'
REVERSE = SOURCE.replace("cx q[0],q[1]", "cx q[1],q[0]")


@pytest.mark.parametrize("signs", list(itertools.product((-1, 1), repeat=2)))
@pytest.mark.parametrize("source", [SOURCE, REVERSE])
def test_projected_pair_drives_cnot_on_every_branch(signs, source):
    outcomes, state = branches(signs)
    assert sum(dict(outcomes).values()) == pytest.approx(1)
    assert dict(outcomes)[1, 1] == pytest.approx((1 - EXCITATION) ** 2 / 2)
    # Bell coherence and relative sign are invisible in Z populations alone.
    assert state[0] == state[3] == 0
    assert abs(state[1]) ** 2 == pytest.approx(0.5)
    assert state[2] == pytest.approx(signs[0] * signs[1] * state[1])
    run = simulate(source, seed=1, limit=20)
    run["attempts"][-1]["signs"] = list(signs)
    result = check(run)
    assert result["consumer_branches_checked"] == 4
    assert result["minimum_ideal_process_fidelity"] == pytest.approx(1)


def test_optical_phase_cancels_only_when_shared():
    for first, second in ((0.73, 0.73), (0.73, 0.11), (0, math.pi)):
        _, state = branches((1, 1), (first, second))
        fidelity = abs(state[1] + state[2]) ** 2 / 2
        assert fidelity == pytest.approx(math.cos((first - second) / 2) ** 2)
        for m1, m2 in itertools.product((0, 1), repeat=2):
            p, gate_fidelity = branch(lower(SOURCE), state, False, {"m1": m1, "m2": m2}, "A", "B")
            assert p == pytest.approx(0.25)
            assert gate_fidelity == pytest.approx(fidelity)


def test_retry_timeout_and_saved_run(tmp_path, capsys):
    qasm = tmp_path / "demo.qasm"
    qasm.write_text(SOURCE)
    path = tmp_path / "remote.json"
    assert main(["simulate", str(qasm), "--out", str(path)]) == 0
    saved = json.loads(path.read_text())
    assert saved == simulate(SOURCE, 1, 20)
    assert len(saved["attempts"]) == 2
    assert saved["attempts"][0]["targets"] != [1, 1]
    assert main(["check", str(path)]) == 0
    timeout = simulate(SOURCE, 1, 1)
    assert check(timeout) == {"status": "timeout", "attempts": 1, "completed_source_gates": 0}
    timeout["consumer"] = saved["consumer"]
    path.write_text(json.dumps(timeout))
    assert main(["check", str(path)]) == 1
    assert "missing pair" in capsys.readouterr().err


@pytest.mark.parametrize("mutation", ["wrong_sign", "no_x", "no_z", "early_receive",
                                      "no_message", "remote_pulse", "wrong_pair", "source", "extra_attempt"])
def test_independent_replay_rejects_corruption(mutation):
    run = simulate(SOURCE, 1, 20)
    code = run["program"]
    if mutation == "wrong_sign":
        del code[1]
    elif mutation == "no_x":
        del code[6]
    elif mutation == "no_z":
        code.pop()  # even though the sampled m2 is zero
    elif mutation == "early_receive":
        code[4], code[5] = code[5], code[4]
    elif mutation == "no_message":
        del code[11]
    elif mutation == "remote_pulse":
        code[2][-1] = "B.net"
    elif mutation == "wrong_pair":
        run["consumer"]["pair"] = 1
    elif mutation == "source":
        run["source"] = REVERSE
    else:
        run["attempts"].append(run["attempts"][0])
    with pytest.raises(ValueError):
        check(run)


@pytest.mark.skipif(not available(), reason="requires QCCDCert")
def test_factory_certificate_accepts_unequal_raw_purities():
    proof = certify({"goodFractions": [[2, 3], [3, 4]]}, checker=FACTORY_PROJECTION)
    assert proof["probability"] == [1, 4]


@pytest.mark.skipif(not available(), reason="requires QCCDCert")
@pytest.mark.parametrize("fault,reason", [
    ("junction", "raw transport path lacks site reservation"),
    ("late_herald", "work-ion access outside its owner's factory lifetime"),
])
def test_routed_handoff_rejects_corruption(fault, reason):
    with ZipFile(distributed.CIRCUITS / "contention-shared-clock.zip") as archive:
        def load(name):
            return json.loads(archive.read(name + ".json"))

        policies = {p: load(p) for p in ("on-demand", "route-aware")}
        witness = raw_witness(load("raw-executions"), policies, load("endpoint-devices"))
    branch = witness["branches"][0]
    events = branch["clock"]["nodes"]
    if fault == "junction":
        event = next(e for e in events if e["kind"] == "simd" and any("/J" in lock for lock in e["locks"]))
        event["locks"].remove(next(lock for lock in event["locks"] if "/J" in lock))
    else:
        first = next(i for i, e in enumerate(events) if e["kind"] == "factory")
        branch["starts"][first] += 1
    with pytest.raises(ValueError, match=reason):
        certify(witness, checker=ROUTED_HANDOFF)


def test_factory_gadget_replays_rejected_ions_before_delivery():
    from qccd.gadget.bell_factory import attempt_trace

    attempts = [
        {"cycles": [162, 375], "signs": [-1, -1], "targets": [0, 1]},
        {"cycles": [54, 16], "signs": [1, -1], "targets": [1, 1]},
    ]
    start = 10_000
    end = start + 1_593_603
    trace = attempt_trace(attempts, start, end)
    assert [(a["start"], a["end"]) for a in trace] == [(start, start+852_042), (start+852_042, end)]
    with pytest.raises(ValueError, match="factory reservation"):
        attempt_trace(attempts, start, end+1)
    with pytest.raises(ValueError, match="first bilateral acceptance"):
        attempt_trace([attempts[1], attempts[1]], start, end)


def studio_record(page):
    """The Studio page's data record (the template's one `#data` blob)."""
    return json.loads(page.split('<script id="data" type="application/json">', 1)[1].split("</script>", 1)[0])


def machine_of(page):
    """The distributed machine a whole-machine Design page shows: its QCCDs, links and Bell requests."""
    return studio_record(page)["notes"]["machine"]


def factory_zones(page, module):
    """Preparation zones drawn in one QCCD's Bell factory."""
    return sum(".L" in n["id"] and n["id"].startswith(f"F{module}.") for n in studio_record(page)["arch"]["nodes"])


def test_factory_rate_and_backpressure():
    serial = study(40_000, seed=23)
    assert serial["mean_raw_herald_us"] == pytest.approx(130, abs=2)
    assert serial["acceptance"] == pytest.approx(0.321602, abs=0.007)
    assert serial["serial_pairs_per_second"] == pytest.approx(327, abs=9)
    free = pipeline(30, 11)
    assert free["delivered_pairs_per_second"] == pytest.approx(858, abs=22)
    assert free["starved_fraction"] == pytest.approx(0.133, abs=0.014)
    for period in (None, 2000):
        r = pipeline(5, 11, consume_every_us=period)
        assert r["output_blocked_ticks"] > 0
        assert 0 <= r["raw_stock"] <= r["raw_capacity"]
        assert r["delivered"] == r["output_stock"] + r["consumed"]
        assert r["output_stock"] + r["in_flight"] <= r["output_capacity"]
        assert r["ticks"] == r["distillations"] + r["starved_ticks"] + r["output_blocked_ticks"]
        if period is None:
            assert r["delivered"] == 4 and r["consumed"] == 0
        else:
            assert 2400 <= r["consumed"] <= 2500


def test_five_module_floorplans_and_factory_widths_vary_independently():
    from qccd.distributed.circuit_replay import check_clifford, simulate_output
    from qccd.site.distributed_ghz_floorplans import ASSETS, machine_for, related_variants, variants

    shapes = {}
    attempts = None
    for slug, base, _, lanes in variants():
        with ZipFile(ASSETS / f"{slug}.zip") as archive:
            machine = json.loads(archive.read("machine.json"))
            run = json.loads(archive.read("source-run.json"))
            clock = json.loads(archive.read("native-programs.json"))["endpointClock"]
        assert machine == machine_for(slug)
        assert check_clifford(run, all_bell_signs=True)["signedBranches"] == 8**4
        _, state = simulate_output(run, reference=False)
        assert set(state.amp) == {0, 31}
        assert abs(state.amp[0] - state.amp[31]) < 1e-10
        assert abs(abs(state.amp[0])**2 - 0.5) < 1e-10
        assert machine["factoryLanes"][0] == [i % lanes for i in range(4)]
        by_shape = shapes.setdefault(base, {})
        fixed = {k: v for k, v in machine.items() if k != "factoryLanes"}
        by_shape[lanes] = (fixed, machine["factoryLanes"][1:])
        sample = [(j["gate"], j["prep"]["attempts"], j["m1"], j["m2"]) for j in run["jobs"] if j["prep"]]
        assert len(sample) == 4 and (attempts is None or sample == attempts)
        attempts = sample
        intervals = [(s, s + n["ns"]) for n, s in zip(clock["nodes"], clock["starts"], strict=True)
                     if n["kind"] == "factory"]
        assert max(sum(a <= start < b for a, b in intervals) for start, _ in intervals) == lanes
        assert len(related_variants(slug)) == 6
    assert set(shapes) == {"ghz-chain6", "ghz-racetrack8", "ghz-fishbone", "h-tree-4"}
    for widths in shapes.values():
        assert set(widths) == {1, 2, 3, 4} and all(v == widths[1] for v in widths.values())
    hub = shapes["ghz-fishbone"][3][0]["endpoints"][0]
    geometry = hub["architecture"]["geometry"]
    positions = {n["id"]: n["pos"] for n in geometry["nodes"]}
    assert [positions[port][1] for port in hub["ports"]] == [1, -1, 1, -1]
    assert len({positions[port][0] for port in hub["ports"]}) == 4


def test_two_hubs_spend_the_same_lane_budget_on_different_qccds():
    from qccd.distributed.circuit_replay import simulate_output
    from qccd.site.distributed_two_hubs import ASSETS, SOURCE, SPLITS, machine_for

    reference = None
    for slug, widths in SPLITS.items():
        with ZipFile(ASSETS / f"{slug}.zip") as archive:
            machine = json.loads(archive.read("machine.json"))
            native = json.loads(archive.read("native-programs.json"))
            run = json.loads(archive.read("source-run.json"))
            assert archive.read("input.qasm").decode() == SOURCE.read_text(encoding="utf-8")
        assert machine == machine_for(slug)
        names = [a["name"] if isinstance(a, dict) else a for a in
                 (endpoint["architecture"] for endpoint in machine["endpoints"])]
        assert names == ["Figure-eight", "three-port-comb", "chain4", "ring6d", "race8", "Offset-double-junction"]
        assert [len(set(lanes)) for lanes in machine["factoryLanes"]] == [*widths, 1, 1, 1, 1]
        assert sum(widths) == 4 and len(native["targets"]) == 6
        _, state = simulate_output(run, reference=False)
        assert abs(abs(state.amp[0]) ** 2 - 0.5) < 1e-10
        assert abs(state.amp[0] - state.amp[63]) < 1e-10
        sample = [(j["gate"], j["prep"]["attempts"], j["m1"], j["m2"]) for j in run["jobs"] if j["prep"]]
        fixed = {k: v for k, v in machine.items() if k != "factoryLanes"}
        assert len(sample) == 5
        assert reference is None or (fixed, sample) == reference
        reference = fixed, sample


def test_diamond_endpoint_drawings_pass_studio_surface_rules():
    from qccd.distributed.endpoints import layouts
    from qccd.phys.build import build_layout
    from qccd.phys.drc import check
    from qccd.phys.tech import load_technology
    from qccd.site.distributed_diamond import HUBS, machine_for

    technology = load_technology("surface_default")
    for hub in HUBS:
        for module in layouts(machine_for(3, hub)):
            assert check(build_layout(module.arch, technology), module.arch).clean, module.arch.name


def test_diamond_coupled_loop_replays_use_both_physical_crossings():
    from qccd.site.distributed_diamond import ASSETS, WIDTHS, machine_for

    for width in WIDTHS:
        with ZipFile(ASSETS / f"diamond-coupled-loops-{width}.zip") as archive:
            machine = json.loads(archive.read("machine.json"))
            native = json.loads(archive.read("native-programs.json"))
        assert machine == machine_for(width, "coupled-loops")
        assert [len(set(lanes)) for lanes in machine["factoryLanes"]] == [width, 2, 1, 2]
        hub = machine["endpoints"][0]
        moves = [p for ins in native["targets"]["0"]["target"]["instructions"]
                 for p in ins.get("participants", []) if "via" in p]
        assert {p["from"] for p in moves if p["to"] == hub["storage"]} >= set(hub["ports"])
        assert {s for p in moves for s in p["via"] if s in {"C2", "C4"}} == {"C2", "C4"}


def test_diamond_cross_loads_all_three_arms_through_one_junction():
    from qccd.site.distributed_diamond import ASSETS, WIDTHS, machine_for

    for width in WIDTHS:
        with ZipFile(ASSETS / f"diamond-cross-{width}.zip") as archive:
            machine = json.loads(archive.read("machine.json"))
            native = json.loads(archive.read("native-programs.json"))
        assert machine == machine_for(width, "cross")
        assert [len(set(lanes)) for lanes in machine["factoryLanes"]] == [width, 2, 1, 2]
        hub = machine["endpoints"][0]
        transfers = [p for ins in native["targets"]["0"]["target"]["instructions"]
                     for p in ins.get("participants", [])
                     if p.get("from") in hub["ports"] and p.get("to") == hub["storage"]]
        assert {p["from"] for p in transfers} == {"West", "North", "East"}
        rails = {s["id"]: set(s["ends"]) for s in hub["architecture"]["geometry"]["segments"]}
        for move in transfers:
            incoming, outgoing = move["via"]
            assert rails[incoming] == {move["from"], "J"}
            assert rails[outgoing] == {"J", hub["storage"]}


def test_diamond_preview_matches_each_physical_factory_and_clock(tmp_path):
    from qccd.site.distributed_diamond import ASSETS, HUBS, WIDTHS, hub_image, hub_previews, machine_for, write_machine

    timings = {(hub, width): (width * 1000000, (width + 4) * 1000000) for hub in HUBS for width in WIDTHS}
    gallery = hub_previews(timings)
    for hub in HUBS:
        for width in WIDTHS:
            image = hub_image(hub, width)
            assert (ASSETS / image).is_file()
            assert f'data-src="{image}" data-pair="{width:.3f}" data-ready="{width + 4:.3f}"' in gallery
            slug = f"diamond-{hub}-{width}"
            write_machine(tmp_path, slug, machine_for(width, hub))
            with ZipFile(ASSETS / f"{slug}.zip") as z:
                assert json.loads((tmp_path / f"{slug}.machine.json").read_bytes()) == json.loads(z.read("machine.json"))
    for hub, width in (("coupled-loops", 1), ("comb", 3), ("cross", 2)):
        assert f'href="designs/diamond-{hub}-{width}/"' in gallery
        assert f'href="diamond-{hub}-{width}.machine.json" download' in gallery


def test_ghz_factory_previews_follow_the_native_program():
    from html.parser import HTMLParser
    from qccd.site.distributed_ghz_floorplans import ASSETS, floorplan_picker, variants

    class Picker(HTMLParser):
        def __init__(self):
            super().__init__()
            self.options = {}
            self.images = []

        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            if tag == "option":
                self.options[attrs["value"]] = attrs["data-ready"]
            elif tag == "img":
                self.images.append(attrs["src"])

    timings, expected, images = {}, {}, set()
    for slug, base, _, lanes in variants():
        with ZipFile(ASSETS / f"{slug}.zip") as archive:
            machine = json.loads(archive.read("machine.json"))
            clock = json.loads(archive.read("native-programs.json"))["endpointClock"]
        assert len(set(machine["factoryLanes"][0])) == lanes
        ready = max(t for n, t in zip(clock["nodes"], clock["starts"], strict=True) if n["kind"] == "done")
        timings[base, lanes] = (slug, ready)
        expected[slug] = f"{ready / 1e6:.3f} ms"
        images.add((ASSETS / f"{slug}-hub.png").read_bytes())
    picker = Picker()
    picker.feed(floorplan_picker(timings))
    assert picker.options == expected
    assert len(images) == len(expected) == 16
    assert set(picker.images) == {f"{base}-hub.png" for base, _ in timings}


def test_factory_floorplan_grows_with_installed_output_ports():
    from qccd.gadget.bell_factory import factory_floorplan

    widths = []
    for count in (1, 2, 3, 4, 8):
        floorplan = factory_floorplan(count)
        widths.append(floorplan["width"])
        assert len(set(floorplan["laneX"])) == count
        rails = {(s["a"], s["b"]) for s in floorplan["arch"]["segments"]}
        for lane in range(count):
            channel = [f"in{lane}", *(f"L{lane}.Z{i}" for i in range(6)), f"out{lane}"]
            assert all(edge in rails for edge in zip(channel, channel[1:]))
        assert ("reservoir", "refill") in rails and ("return", "refill") in rails
    assert all(small < large for small, large in zip(widths, widths[1:]))


def test_ladder_star_compiles_the_same_requests_at_both_factory_sizes():
    from qccd.site.distributed_dual_loop import ASSETS, SOURCE, ladder_machine

    reference = None
    for width in (1, 4):
        with ZipFile(ASSETS / f"ladder-star-{width}.zip") as archive:
            assert archive.read("input.qasm").decode() == SOURCE.read_text(encoding="utf-8")
            machine = json.loads(archive.read("machine.json"))
            run = json.loads(archive.read("source-run.json"))
            trials = json.loads(archive.read("factory-histories.json"))
        assert machine == ladder_machine(width)
        assert [len(set(lanes)) for lanes in machine["factoryLanes"]] == [width, 3, 2, 1, 2]
        hub = machine["endpoints"][0]["architecture"]["geometry"]
        assert len(hub["nodes"]) == 14
        assert sum("rung" in segment["labels"] for segment in hub["segments"]) == 3
        draws = [(job["gate"], job["prep"]["attempts"]) for job in run["jobs"] if job["prep"]]
        assert len(draws) == 4 and (reference is None or draws == reference)
        assert {row["seed"] for row in trials["completed"]} == set(range(32))
        reference = draws

@pytest.mark.skipif(not available(), reason="requires QCCDCert")
def test_site_replays_targets_through_shared_renderer(tmp_path):
    from qccd.gadget.bell_factory import attempt_trace
    from qccd.site.distributed_designs import DESIGNS, POLICY_DESIGNS, read_run
    from qccd.site.distributed_ghz_floorplans import variants
    from qccd.site.distributed_screening import DESIGNS as screened
    from qccd.site import distributed_cluster, distributed_parity, distributed_oracle, distributed_sequence as sequences
    pages = {}
    distributed.build_pages(tmp_path, lambda rel, page, depth, active, **kw: pages.update({rel: page}))
    landing = pages["distributed/guide.html"]
    demos = pages["distributed/index.html"]
    assert set(re.findall(r'href="(designs/[^"#]+/)"', landing)) == set(re.findall(r'href="(designs/[^"#]+/)"', demos))
    assert landing.index('id="ghz-machine-picker"') < landing.index('id="wheel-factories"') < landing.index('id="parity-accumulator"')
    assert landing.index('id="ghz-machine-picker"') < landing.index('id="parallel-block-dispatch"') < landing.index('id="diamond-factories"')
    for owner in range(4):
        assert 'href="designs/diamond-comb-3/"' in landing
    for slug, hub in (("coupled-loops", "Coupled-loops"), ("comb", "three-port-comb"), ("cross", "Four-way-junction")):
        for width in (1, 2, 3):
            diamond = pages[f"distributed/designs/diamond-{slug}-{width}/index.html"]
            scene = machine_of(diamond)
            assert [m["architecture"] for m in scene["modules"]] == [hub, "T-junction", "chain4", "Three-dock-ring"]
            assert [len(set(m["factoryLanes"])) for m in scene["modules"]] == [width, 2, 1, 2]
            assert len(scene["pairs"]) == 5
    for slug, slot in (("bell-east-port", 1), ("bell-open-hub", 0)):
        page = pages[f"distributed/designs/{slug}/index.html"]
        scene = machine_of(page)
        assert [m["architecture"] for m in scene["modules"]] == ["H-tree", "chain4"]
        assert [m["factoryLanes"] for m in scene["modules"]] == [[4, 8], [2]]
        assert [p["slots"] for p in scene["pairs"]] == [[slot, 0]]
    for slug, slot in (("comb-gate-entry", 0), ("comb-repaired-spine", 1)):
        page = pages[f"distributed/designs/{slug}/index.html"]
        scene = machine_of(page)
        assert [m["architecture"] for m in scene["modules"]] == ["three-port-comb", "race8"]
        assert [m["factoryLanes"] for m in scene["modules"]] == [[0, 1, 2], [0]]
        assert [p["slots"] for p in scene["pairs"]] == [[slot, 0]]
    for slug, links, pairs in (("triangle-direct", 3, 3), ("triangle-relay", 2, 6)):
        page = pages[f"distributed/designs/{slug}/index.html"]
        scene = machine_of(page)
        assert [module["architecture"] for module in scene["modules"]] == ["chain4", "Offset-double-junction", "ring6d"]
        assert [len(set(module["factoryLanes"])) for module in scene["modules"]] == [1, 2, 1]
        assert len(scene["links"]) == links and len(scene["pairs"]) == pairs
        assert page.count('<svg id="svg"') == 1 and f'../../{slug}.zip' in page
    for slug, links, pairs in (("source-direct", 3, 2), ("source-relay", 2, 5)):
        page = pages[f"distributed/designs/{slug}/index.html"]
        model = machine_of(page)
        assert [m["architecture"] for m in model["modules"]] == ["chain4", "T-junction", "race8"]
        assert [len(set(m["factoryLanes"])) for m in model["modules"]] == [1, 2, 1]
        assert len(model["links"]) == links and len(model["pairs"]) == pairs
        assert page.count('<svg id="svg"') == 1 and "check-source-requests" in page
    for lanes in (2, 3):
        slug = f"figure-eight-{lanes}"
        page = pages[f"distributed/designs/{slug}/index.html"]
        model = machine_of(page)
        assert [m["architecture"] for m in model["modules"]] == ["Figure-eight", "chain4", "ring6d", "race8"]
        hub = model["modules"][0]
        assert hub["ports"] == ["P0", "P1", "P2"]
        assert hub["factoryLanes"] == ([0, 1, 0] if lanes == 2 else [0, 1, 2])
        assert factory_zones(page, 0) == 6 * lanes
        assert page.count('<svg id="svg"') == 1
        assert 'figure-eight-selection.zip' in page
        assert "select-design figure-eight-2.zip figure-eight-3.zip" in page
    assert "13.255 ms" in pages["distributed/guide.html"] and "0.240 ms" in pages["distributed/guide.html"]
    comparison = pages["distributed/guide.html"].split('<h2 id="designs">', 1)[1].split("</table>", 1)[0]
    for slug, lanes, zones, ports, peak in [
        ("compact-star", 1, 6, 2, 1), ("junction-star", 2, 12, 2, 2), ("star-ghz", 3, 18, 3, 3)
    ]:
        row = comparison.split(f'href="designs/{slug}/"', 1)[1].split("</tr>", 1)[0]
        assert f"<td>{lanes}</td><td>{zones}</td><td>{ports}</td><td>{peak}</td>" in row
    compared = pages["distributed/guide.html"].split('id="controller-comparison"', 1)[1].split("</table>", 1)[0]
    for slug, architectures, lane_counts in (
        ("feedback-chain-racetrack", ["chain4", "race8"], [1, 1]),
        ("feedback-junction-ring", ["T-junction", "ring6d"], [2, 1]),
    ):
        page = pages[f"distributed/designs/{slug}/index.html"]
        model = machine_of(page)
        assert [m["architecture"] for m in model["modules"]] == architectures
        assert [len(set(m["factoryLanes"])) for m in model["modules"]] == lane_counts
        assert f'href="designs/{slug}/"' in compared
        assert "--all-feedback 8" in page and "--proof-out timing.zip" in page
        assert "check-selection-clocks feedback-selection.zip" in page
    with ZipFile(tmp_path / "distributed/feedback-selection.zip") as bundle:
        report = json.loads(bundle.read("selection.json"))
        for i, design in enumerate(report["designs"]):
            assert len(json.loads(bundle.read(f"native/{i}.json"))["cases"]) == 8
            assert json.loads(bundle.read(f"agreement/{i}.json"))["traces"] == design["clockBinding"]["traces"]
            assert f"controllers/{i}.zip" in bundle.namelist()
        assert {"lean/ControllerClock.lean", "lean/lanes/NativeControllerTrace.lean"} <= set(bundle.namelist())
    for slug, _, bits in POLICY_DESIGNS:
        page = pages[f"distributed/designs/{slug}/index.html"]
        model = machine_of(page)
        receipt = json.loads((tmp_path / "distributed" / f"{slug}.json").read_bytes())["feedbackPolicy"]
        counts = receipt["thermal"]["gateIonChecks"]
        assert len(counts) == 2 ** len(bits)
        assert f"Lean checked {sum(counts)} ion entries" in page
        assert "--schedule-cooling" in page and page.count('<svg id="svg"') == 1
        row = pages["distributed/guide.html"].split(f'href="designs/{slug}/"', 1)[1].split("</tr>", 1)[0]
        for m in model["modules"]:
            size = len(set(m["factoryLanes"]))
            assert f'{m["architecture"]} ({size} {"lane" if size == 1 else "lanes"})' in row
    repair = pages["distributed/designs/ghz-link-repair/index.html"]
    for size in (1, 4):
        page = pages[f"distributed/designs/h-tree-{size}/index.html"]
        scene = machine_of(page)
        assert page.count('<svg id="svg"') == 1
        assert [m["architecture"] for m in scene["modules"]] == ["H-tree", "race8", "ring6d", "chain4", "chain4"]
        hub = scene["modules"][0]
        assert hub["ports"] == ["NW", "SW", "NE", "SE"]
        assert len(set(hub["factoryLanes"])) == size
        assert factory_zones(page, 0) == 6 * size
        assert max(sum(q["start"] <= p["start"] < q["end"] for q in scene["pairs"]) for p in scene["pairs"]) == size
    assert "the docked ring one, the racetrack three and the chain one" in repair
    assert "free.cut.json" in repair and "fixed.cut.json" in repair
    assert "assess-relays" in repair and "--relay-placement placement.json" in repair
    assert "replay/native-programs.json" in repair and repair.count('<svg id="svg"') == 1
    repaired_machine = machine_of(repair)
    assert [(m["architecture"], len(set(m["factoryLanes"]))) for m in repaired_machine["modules"]] == [
        ("T-junction", 2), ("ring6d", 1), ("race8", 3), ("chain4", 1)]
    assert ["1", "2", 2] in repaired_machine["links"]
    assert [pair["owners"] for pair in sorted(repaired_machine["pairs"], key=lambda p: p["job"])] == [
        ["0", "1"], ["1", "2"], ["2", "3"]]
    tree = machine_of(pages["distributed/designs/branching-tree/index.html"])
    assert [len(set(module["factoryLanes"])) for module in tree["modules"]] == [2, 3, 1, 1, 1, 1, 1]
    assert len({module["architecture"] for module in tree["modules"]}) == 4
    for owner, expected_peak in (("1", 3), ("2", 1)):
        events = [p for p in tree["pairs"] if owner in p["owners"]]
        assert len(events) == 3
        assert max(sum(p["start"] <= other["start"] < p["end"] for p in events)
                   for other in events) == expected_peak
    expected = {"gadgets/bell-factory/index.html", "distributed/index.html", "distributed/guide.html", "distributed/A.html", "distributed/B.html",
                          "distributed/designs/toffoli-line/index.html", "distributed/designs/toffoli-triangle/index.html",
                          "distributed/designs/relay-from-two-controllers/index.html",
                          "distributed/designs/triangle-parity-phase/index.html",
                          "distributed/designs/triangle-parity-phase-relay/index.html",
                           "distributed/designs/overlap-triangle/index.html",
                          "distributed/designs/two-qubit-fourier/index.html",
                          *(f"distributed/designs/diamond-{hub}-{width}/index.html"
                            for hub in ("coupled-loops", "comb", "cross") for width in (1, 2, 3)),
                          "distributed/designs/branching-tree/index.html",
                          "distributed/designs/bell-on-two-resident-seats/index.html",
                          "distributed/designs/bell-with-available-port/index.html",
                          "distributed/designs/bell-on-reserved-line/index.html",
                        "distributed/designs/figure-eight-2/index.html", "distributed/designs/figure-eight-3/index.html",
                        "distributed/designs/source-direct/index.html", "distributed/designs/source-relay/index.html",
                          "distributed/designs/resident-itineraries/index.html",
                          "distributed/designs/joint-shuttles/index.html", "distributed/designs/whole-itinerary/index.html",
                          *(f"distributed/designs/{slug}/index.html" for slug, *_ in variants()),
                          *(f"distributed/designs/{slug}/index.html" for slug, _ in screened.values()),
                          *(f"distributed/designs/{slug}/index.html" for slug in (
                              *distributed_cluster.DESIGNS, *distributed_parity.DESIGNS,
                              *(key for key, *_ in distributed_oracle.DESIGNS),
                              *(key for key, *_ in sequences.DESIGNS),
                              *(key for key, _ in sequences.PORT_DESIGNS), sequences.PARALLEL,
                              *sequences.REGISTER_DESIGNS, *sequences.REPEATED_REGISTERS, sequences.WINDOW_BELL,
                              sequences.RELAY_PARALLEL, sequences.RELAY_PLACED, sequences.FANOUT_REPEAT, sequences.FANOUT_RETURN,
                              sequences.FANOUT_RETURN_PARALLEL, sequences.JOINT_RETURN, sequences.PHASE_GHZ)),
                          "distributed/designs/ghz-link-repair/index.html",
                          "distributed/designs/triangle-direct/index.html",
                          "distributed/designs/triangle-relay/index.html",
                          "distributed/designs/weighted-homes-initial/index.html",
                          "distributed/designs/weighted-homes-minimum/index.html",
                          *(f"distributed/designs/{slug}/index.html" for slug,*_ in DESIGNS),
                          *(f"distributed/designs/{slug}/index.html" for slug,*_ in POLICY_DESIGNS),
                          *(f"distributed/{name}/native-{i}.html" for name, count in
                            (("continuous32", 32), ("t-link", 2), ("chain-grid", 2), ("ring-racetrack", 2), ("bridge", 3), ("parallel-factory", 3), ("mixed-ghz", 3), ("star-ghz", 4),
                             ("compact-star", 4), ("junction-star", 4), ("parallel-relays-load-aware", 6), ("parallel-relays-shortest", 5),
                             ("contention-shared", 5), ("contention-independent", 5), ("resident-packed", 2),
                             ("grover4-1", 1), ("grover4-3", 3))
                            for i in range(count)),
                          *(f"distributed/resident-ghz/native-{i}.html" for i in range(2)),
                          *(f"distributed/grover4-two/native-{i}.html" for i in range(2)),
                          *(f"distributed/placement-{name}/native-{i}.html"
                            for name in ("fixed", "selected") for i in range(4)),
                          *(f"distributed/native-{i}.html" for i in range(3)),
                          *(f"distributed/remote-cx/native-{i}.html" for i in range(2))}
    assert expected <= set(pages), expected - set(pages)
    # every Design is linked from the section, and no link leads nowhere
    assert ({page for page in pages if "/designs/" in page}
            == {f"distributed/{slug}index.html" for slug in re.findall(r'href="(designs/[^"#?]+/)', demos)})
    from test_distributed_boards import check_index
    check_index(demos, {rel.split("/")[2]: page for rel, page in pages.items() if rel.startswith("distributed/designs/")})
    folder = tmp_path / "distributed"
    for slug, _, _, evidence, _, _ in DESIGNS:
        page = pages[f"distributed/designs/{slug}/index.html"]
        assert f'href="designs/{slug}/"' in pages["distributed/guide.html"]
        design = read_run(folder / evidence)
        modules = (list(map(str, range(len(design["machine"]["slots"])))) if "machine" in design
                   else list(design["modules"]))
        assert page.count('<svg id="svg"') == 1 and '<iframe' not in page
        assert 'id="progcol"' in page and studio_record(page)["source"]["lines"]
        model = machine_of(page)
        assert [module["id"] for module in model["modules"]] == modules
        if "factoryLanes" not in design.get("machine", {}):
            assert all(m["factoryLanes"] == [0] * len(m["ports"]) for m in model["modules"])
        for m, module in enumerate(model["modules"]):
            assert factory_zones(page, m) == 6 * len(set(module["factoryLanes"]))
        if slug == "ring-racetrack":
            assert [(m["architecture"], len(m["ports"])) for m in model["modules"]] == [("ring6d", 1), ("race8", 3)]
            assert model["modules"][1]["factoryLanes"] == [0, 0, 0]
        if slug == "mixed-ghz":
            assert [(m["architecture"], m["factoryLanes"]) for m in model["modules"]] == [
                ("chain4", [0]), ("race8", [0, 1]), ("ring6d", [0])]
            first, second = model["pairs"]
            assert max(first["start"], second["start"]) < min(first["end"], second["end"])
            assert machine_of(pages["gadgets/bell-factory/index.html"]) == model
        if slug == "star-ghz":
            assert [factory_zones(page, m) for m in range(4)] == [18, 6, 6, 6]
            assert [(m["architecture"], m["factoryLanes"]) for m in model["modules"]] == [
                ("race8", [0, 1, 2]), ("chain4", [0]), ("ring6d", [0]), ("grid2x3", [0])]
            preparations = model["pairs"]
            assert {tuple(p["owners"]) for p in preparations} == {("0", str(i)) for i in (1, 2, 3)}
            assert {p["slots"][0] for p in preparations} == {0, 1, 2}
            assert max(p["start"] for p in preparations) < min(p["end"] for p in preparations)
        if slug == "junction-star":
            hub = model["modules"][0]
            assert (hub["architecture"], hub["factoryLanes"], hub["ports"]) == ("T-junction", [0, 1], ["West", "East"])
            assert any(n["id"] == "M0.J" and n["deg"] == 3 for n in studio_record(page)["arch"]["nodes"])
            spans = [(p["start"], p["end"]) for p in model["pairs"]]
            assert max(sum(a <= t < b for a, b in spans) for t, _ in spans) == 2
        if slug == "compact-star":
            assert [m["architecture"] for m in model["modules"]] == ["chain4", "race8", "ring6d", "chain4"]
            assert model["modules"][0]["factoryLanes"] == [0, 0]
            assert {p["slots"][0] for p in model["pairs"]} == {0, 1}
            preparations = sorted(model["pairs"], key=lambda p: p["start"])
            assert all(a["end"] <= b["start"] for a, b in zip(preparations, preparations[1:]))
            assert any(fact.startswith("Try another floorplan: ") for fact in studio_record(page)["notes"]["facts"])
        expected = sum(bool(job["prep"]) for job in design["jobs"]) if "jobs" in design else 1
        assert len(model["pairs"]) == expected
        for pair in model["pairs"]:
            recorded = design["jobs"][pair["job"]]["prep"]["attempts"] if "jobs" in design else design["attempts"]
            last = attempt_trace(recorded, pair["start"], pair["end"])[-1]
            assert (last["end"], last["targets"]) == (pair["end"], [1, 1])
        record = studio_record(page)
        assert [layer["id"] for layer in record["layers"]["layers"]][-3:] == ["src", "dqc", "net"]
        assert record["notes"]["facts"] and record["reproduce"]["href"].startswith("../../")
    for name in ("bridge-path.json", "bridge-readouts.zip", "chain-grid-heralds.zip", "ghz-heralds.zip",
                 "ghz-link-profile.json", "ghz-link-proof.json", "parallel-relays-load-aware.zip",
                 "parallel-relays-shortest.zip"):
        assert (folder / name).is_file()
        assert f'href="{name}"' in pages["distributed/guide.html"]
    assert json.loads((folder / "factory-proof.json").read_bytes())["probability"] == [160801, 500000]
    assert (folder / "ghz32-clock.zip").is_file()
    with ZipFile(folder / "ghz32-clock.zip") as archive:
        raw = json.loads(archive.read("raw-certificate.json"))
        assert (raw["rawInstructions"], raw["modules"], raw["branchPulses"]) == (1205, 32, [822, 822])
        assert raw["pulseTheorem"] == "QCCD.Distributed.RawPulseSemantics.pulse_sound"
        assert raw["handoffTheorem"] == "QCCD.Distributed.RoutedHandoff.routed_delivery_sound"
        assert "endpoint-devices.json" in archive.namelist()
        endpoints = json.loads(archive.read("endpoint-semantics.json"))
        assert len(endpoints["interactions"]) == 32
        assert sum(len(m["events"]) for m in endpoints["interactions"]) == 8 * 31
        for handoff in raw["handoffs"]:
            assert (handoff["pairs"], handoff["roundTrips"]) == (31, 62)
            assert handoff["workAccesses"] > handoff["transportAccesses"] > 0
        for name in ("on-demand", "route-aware"):
            proof = json.loads(archive.read(name + ".json"))["pulseCertificate"]
            assert proof["theorem"] == "QCCD.Distributed.ContinuousComposition.certified_branch"
            assert (proof["pulses"], proof["inputColumns"], proof["referenceIons"]) == (822, 126, 32)
    assert 'href="designs/ghz32/"' in pages["distributed/guide.html"]
    retry = json.loads((folder / "ghz32-retry-proof.json").read_bytes())
    assert (retry["plans"], retry["trials"]) == (2, 32)
    assert retry["issueOrder"]["theorem"] == "QCCD.Distributed.OptimalClock.admitted_earliest"
    assert (folder / "ghz32-seed29-clock.zip").is_file()
    assert 'href="wide-online.zip"' in pages["distributed/guide.html"] and (folder / "wide-online.zip").is_file()
    fresh = json.loads((folder / "ghz-online-retry.json").read_bytes())
    assert (fresh["seed"], fresh["adaptive"]["paths"]) == (43, 64)
    assert fresh["attempts"] == {"pair/1": 13, "pair/2": 8}
    assert 'href="ghz-online-timeout.json"' in pages["distributed/guide.html"]
    stop = json.loads((folder / "ghz-online-timeout.json").read_bytes())
    assert (stop["stoppedNs"], stop["timeout"]["compatiblePaths"], stop["timeout"]["guardedPaths"]) == (2249889, 16, 64)
    assert "../designs/ghz32/" in pages["distributed/continuous32/native-0.html"]
    assert 'id="optical-contention"' in pages["distributed/guide.html"]
    assert 'id="qubit-placement"' in pages["distributed/guide.html"]
    assert 'href="designs/placement/"' in pages["distributed/guide.html"]
    assert "../designs/placement/" in pages["distributed/placement-selected/native-1.html"]
    assert "../designs/resident/" in pages["distributed/resident-ghz/native-0.html"]
    assert 'href="resident-ghz.zip"' in pages["distributed/guide.html"]
    trials = json.loads((folder / "resident-trials.json").read_bytes())
    assert [t["seed"] for t in trials] == list(range(128))
    assert all(t["packedAttempts"]["pair/2"] == t["chosenAttempts"]["pair/2"] for t in trials)
    assert sum(t["chosenDataReadyNs"] for t in trials) < sum(t["packedDataReadyNs"] for t in trials)
    assert json.loads((folder / "resident-placement-proof.json").read_bytes())["optimal"]
    assert 'href="grover4.qasm"' in pages["distributed/guide.html"]
    assert 'href="designs/grover-2/"' in pages["distributed/guide.html"]
    for n in (1, 2, 3):
        trials = json.loads((folder / f"grover4-{n}.trials.json").read_bytes())
        assert [t["seed"] for t in trials] == list(range(32))
        # Three Grover rotations in a search space of 16 give these exact magnitudes.
        expected = [(251/256 if k == 11 else 13/256)**2 for k in range(16)]
        assert all(t["probabilities"] == pytest.approx(expected) for t in trials)
        receipt = json.loads((folder / f"grover4-{n}.certificate.json").read_bytes())
        assert receipt["gates"] == 340
        endpoint = json.loads((folder / f"grover4-{n}.endpoints.json").read_bytes())
        assert endpoint["scalarModules"] == list(range(n))
        assert endpoint["wholeSource"] == (n == 1)
        assert (folder / f"grover4-{n}-native.zip").is_file()
    assert json.loads((folder / "placement-proof.json").read_bytes())["optimal"]
    for layout in ("shared", "independent"):
        name = f"contention-{layout}-clock.zip"
        assert f'href="{name}"' in pages["distributed/guide.html"] and (folder / name).is_file()
    for name, title in distributed.EXAMPLES.items():
        saved = json.loads((folder / f"{name}.json").read_bytes())
        receipt = json.loads((folder / f"{name}.certificate.json").read_bytes())
        assert receipt["theorem"] == "QCCD.Distributed.Circuit.compile_correct"
        assert receipt["makespanNs"] == max(j["endNs"] for j in saved["jobs"])
        assert title in pages["distributed/guide.html"]
        assert (folder / f"{name}.qasm").read_text() == saved["source"]
        assert json.loads((folder / f"{name}.machine.json").read_bytes()) == saved["machine"]
    bundle = json.loads((folder / "remote-cnot.json").read_text())
    assert check(bundle)["status"] == "completed"
    admission = json.loads((folder / "pair-admission.json").read_text())
    assert admission["precedence_starts"] == [0, 1, 2]
    assert admission["theorem"] == "QCCD.Distributed.schedule_sound"
    trace = json.loads((folder / "handoff.json").read_text())
    clock = json.loads((folder / "shared-clock.json").read_text())
    assert clock["idealGateTheorem"] == "QCCD.Distributed.RemoteCX.branch_operator"
    assert_handoff(trace, clock)
    for module, source in local_sources(bundle).items():
        assert (folder / f"{module}.qasm").read_text() == source
        assert f'Play module {module}' in pages["distributed/guide.html"]
        assert 'designs/remote-cnot/' in pages[f"distributed/{module}.html"]
    trace["lanes"]["A"]["rows"][0]["ns"] += 1
    (folder / "altered.json").write_text(json.dumps(trace))
    assert main(["check-handoff", str(folder / "altered.json"), "--endpoints",
                 str(folder / "endpoints.json")]) == 1


def assert_handoff(trace, receipt):
    clock = receipt["clock"]
    c = trace["control"]
    t = "B" if c == "A" else "A"
    assert receipt["pair"] == trace["run"]["consumer"]["pair"]
    assert min(e["startNs"] for e in clock) == trace["factoryReadyNs"]
    for module, lane in trace["lanes"].items():
        local = [e for e in clock if e["owner"] == module and e["id"] is not None]
        rows = lane["rows"]
        assert [e["id"] for e in local] == [r["id"] for r in rows]
        assert [e["endNs"] - e["startNs"] for e in local] == [r["ns"] for r in rows]
        assert all(i["endNs"] <= j["startNs"] for i, j in itertools.pairwise(local))
        assert [r["src"] for r in rows] + [GATE] == [PORT] + [r["dst"] for r in rows]
        storage, gate = [next(e["endNs"] for r, e in zip(rows, local)
                              if r["kind"] == "move" and r["dst"] == site) for site in (STORE, GATE)]
        assert storage < gate <= next(e["startNs"] for e in local if e["kind"] == "ms")
    for sender, receiver, bit in ((c, t, "m1"), (t, c, "m2")):
        read = next(e for e in clock if (e["owner"], e["kind"]) == (sender, "read"))
        flight = next(e for e in clock if e["owner"] == bit)
        receive = next(e for e in clock if (e["owner"], e["kind"]) == (receiver, "receive"))
        assert read["endNs"] <= flight["startNs"]
        assert flight["startNs"] + trace["flightNs"] == flight["endNs"] <= receive["startNs"]
        if bit == "m1":
            uses = [e for e in clock if e["owner"] == t and e["kind"] in ("ms", "data", "net", "read")]
        else:
            control_rows = trace["lanes"][c]["rows"]
            index = next(i for i, r in enumerate(control_rows) if r["kind"] == "read")
            tail_ids = {r["id"] for r in control_rows[index + 1:]}
            uses = [e for e in clock if e["owner"] == c and e["id"] in tail_ids]
            assert bool(uses) == bool(trace["run"]["consumer"]["bits"][1])
        assert all(receive["endNs"] <= e["startNs"] for e in uses)


def test_native_replay_detects_a_wrong_entangling_angle():
    record = json.loads(distributed.CACHE.read_bytes())
    run = record["run"]
    programs = {}
    for m, ep in record["endpoints"].items():
        tsir = ep["target"]
        if m == "A":
            ms = next(ins for ins in tsir["instructions"] if ins.get("gate") == "MS")
            ms["params"][0][0] *= -1
        programs[m], _, _ = prepare_consumer(m, architecture(run["modules"][m]), corrected_model(),
                                             tsir, run["consumer"]["pair"])
    with pytest.raises(ValueError, match="native pulses disagree"):
        native_branch(run, programs, record["clock"])


@pytest.mark.skipif(not available(), reason="requires the QCCDCert artifact")
def test_reverse_cnot_routes_and_waits_for_return(tmp_path):
    run = simulate(REVERSE, seed=1, limit=20)
    run["consumer"]["bits"] = [1, 1]  # both corrections must execute on this valid branch
    compile_local(run, tmp_path, flight_ns=200_000)
    trace = json.loads((tmp_path / "handoff.json").read_text())
    assert_handoff(trace, json.loads((tmp_path / "shared-clock.json").read_text()))
    moves = [r for r in trace["lanes"]["B"]["rows"] if r["kind"] == "move"]
    moves[1]["src"] = PORT
    with pytest.raises(ValueError, match="invalid physical handoff"):
        certify(trace, handoff=True)


@pytest.mark.skipif(not available(), reason="requires the QCCDCert artifact")
def test_lean_rejects_consumption_of_the_rejected_pair():
    run = simulate(SOURCE, seed=1, limit=20)
    run["consumer"]["pair"] = 1
    # Call the Lean entry point directly. Python's quantum checker also catches this defect.
    with pytest.raises(ValueError, match="invalid pair history"):
        certify(run)
