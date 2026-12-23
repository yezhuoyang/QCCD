"""The physical swaps of the recorded distributed runs (`qccd.distributed.chain_swaps`)."""
from __future__ import annotations

import json
from functools import cache
from pathlib import Path
from zipfile import ZipFile

import pytest

from qccd.cost import corrected_model
from qccd.distributed import native_sequence
from qccd.distributed.chain_swaps import (RECORD, _hold_heat, played, played_clock, sequence_with_swaps, swap_record,
                                          with_swaps)
from qccd.distributed.continuous import replay_targets
from qccd.distributed.design_selection import clock_plan
from qccd.distributed.endpoints import layouts
from qccd.distributed.local_feedback import native_witness, physical_branch
from qccd.distributed.whole_machine import (assemble, judge, machine_links, machine_modules, run_segment,
                                            shift_segment)
from qccd.ir.tsir import TSIR

DESIGNS = Path(__file__).resolve().parents[1] / "qccd/site/compiled/distributed"
# a port whose spent ion is in the way, a joint controller, two hubs, a chain hub, and a Studio clock
SWAPPED = ("branching-tree", "bv-chain", "two-hubs-2-2", "compact-star", "ghz-link-repair")
PLAIN = ("bv-comb", "h-tree-1", "junction-star")


@cache
def recorded(slug):
    with ZipFile(DESIGNS / f"{slug}.zip") as archive:
        names = archive.namelist()
        run = json.loads(archive.read("source-run.json" if "source-run.json" in names else "run.json"))
        native = json.loads(archive.read("native-programs.json"))
        saved = json.loads(archive.read(RECORD)) if RECORD in names else None
    _, prepared = replay_targets(run, native["targets"])
    return run, native["targets"], prepared, native["endpointClock"], saved


def broken(run, targets, prepared, nodes, starts):
    """The rules the whole machine breaks."""
    arch, prog, _, _ = assemble(dict(modules=machine_modules(run["machine"]), links=machine_links(run["machine"]),
                                     segments=[run_segment(run, targets, prepared, nodes, starts)]))
    return {r["id"] for r in judge(arch, prog, corrected_model())["results"] if r["verdict"] == "fails"}


@pytest.mark.parametrize("slug", SWAPPED)
def test_the_swaps_of_a_recorded_run(slug):
    run, targets, prepared, clock, saved = recorded(slug)
    assert broken(run, targets, prepared, clock["nodes"], clock["starts"]) == {"R42"}
    with ZipFile(DESIGNS / f"{slug}.zip") as archive:
        now, nodes, starts, swaps = played(archive, run, targets, prepared, clock["nodes"], clock["starts"],
                                           clock_model=clock.get("clockModel", "studio"))
        assert played_clock(archive) == saved["clock"]
    assert swaps == saved["swaps"] > 0
    assert broken(run, targets, now, nodes, starts) == set()

    # nothing but swaps was added: every instruction of the compiled programs is there, in its order
    for m, (prog, _) in prepared.items():
        own = {ins.id: ins.to_json() for ins in prog}
        after = [ins for ins in now[m][0] if ins.type not in ("swap", "cool")]
        assert [ins.to_json() for ins in after] == [own[i] for i in own if own[i]["type"] != "cool"]
    # a swap takes its own time, and the unit does nothing else meanwhile
    timed = {n["key"]: (n, t) for n, t in zip(nodes, starts, strict=True)}
    events = [(n, t) for n, t in timed.values() if n["kind"] == "swap"]
    assert len(events) == swaps and {n["ns"] for n, _ in events} == {18_000}
    for n, t in events:
        assert all(end <= t or t + n["ns"] <= start for other, start in timed.values()
                   if other is not n and other["ns"] and set(other["locks"]) & set(n["locks"])
                   for end in [start + other["ns"]])


def test_every_swap_is_needed():
    run, targets, prepared, clock, saved = recorded("branching-tree")
    now, nodes, starts, _ = with_swaps(run, targets, prepared, clock["nodes"], clock["starts"])
    for m, (prog, report) in now.items():
        for ins in prog:
            if ins.type == "swap":
                less = TSIR.from_json(dict(prog.to_json(), instructions=[
                    i.to_json() for i in prog if i.id != ins.id]))
                assert broken(run, targets, {**now, m: (less, report)}, nodes, starts)


@pytest.mark.parametrize("slug", PLAIN)
def test_a_run_without_passing_ions_is_left_alone(slug):
    run, targets, prepared, clock, saved = recorded(slug)
    now, nodes, starts, swaps = with_swaps(run, targets, prepared, clock["nodes"], clock["starts"])
    assert saved is None and swaps == 0 and swap_record(now, nodes, starts, swaps) is None
    assert now is prepared and nodes is clock["nodes"] and starts is clock["starts"]


def test_other_swaps_in_the_archive_are_refused(tmp_path):
    run, targets, prepared, clock, saved = recorded("bv-chain")
    for wrong in (None, dict(saved, swaps=saved["swaps"] + 1)):
        path = tmp_path / "design.zip"
        with ZipFile(path, "w") as out:
            out.writestr("other.json", "{}")
            if wrong:
                out.writestr(RECORD, json.dumps(wrong))
        with ZipFile(path) as archive, pytest.raises(ValueError, match="swaps differ"):
            played(archive, run, targets, prepared, clock["nodes"], clock["starts"])


@pytest.mark.parametrize("name", ("bv-selection", "figure-eight-selection", "ghz-floorplan-selection"))
def test_designs_are_compared_on_the_clocks_their_pages_play(name):
    chosen = json.loads((DESIGNS / f"{name}.json").read_bytes())
    for design, plan in zip(chosen["designs"], chosen["comparisonInput"]["plans"], strict=True):
        with ZipFile(DESIGNS / design["archive"]) as archive:
            assert clock_plan(played_clock(archive)) == plan
            swaps = json.loads(archive.read(RECORD))["swaps"] if RECORD in archive.namelist() else None
        assert design.get("swaps") == swaps


def sequence(slug):
    """A linked program's blocks for all-zero outcomes, one after another, and their calibrated units."""
    with ZipFile(DESIGNS / f"{slug}.zip") as archive:
        request, receipt = (json.loads(archive.read(name)) for name in ("sequence.json", "receipt.json"))
        banks, sources = native_sequence.install(native_sequence.controller_archives(archive, request),
                                                 synthesis=request.get("synthesis"))
    blocks, hardware, begin = [], [], 0
    for k, _, case in native_sequence.selected_rows(request, receipt, "0" * (3 * receipt["remoteCalls"])):
        targets, _, _, prepared, _, _ = physical_branch(banks[k], case["circuit"], native_witness(banks[k]),
                                                        schedule_heat=True, calibration_sources=sources)
        clock = case["clock"]
        blocks.append((case["circuit"], targets, prepared, clock["nodes"], [begin + t for t in clock["starts"]]))
        hardware.append([ep["hardware"] for ep in case["endpoints"]])
        begin = finish(blocks)
    return blocks, hardware


def finish(blocks):
    return max(t + node["ns"] for *_, nodes, starts in blocks for node, t in zip(nodes, starts, strict=True))


def whole_run(blocks):
    machine = blocks[0][0]["machine"]
    segments, jobs = [], 0
    for run, *rest in blocks:
        segments.append(shift_segment(run_segment(run, *rest), 0, jobs))
        jobs += len(run["jobs"])
    arch, prog, _, _ = assemble(dict(modules=machine_modules(machine), links=machine_links(machine), segments=segments))
    return {r["id"] for r in judge(arch, prog, corrected_model())["results"] if r["verdict"] == "fails"}


@pytest.mark.parametrize("slug, count", (("fanout-shared", 2), ("fanout-return", 8)))
def test_the_swaps_of_a_linked_program(slug, count):
    blocks, hardware = sequence(slug)
    assert whole_run(blocks) == {"R42"}
    played, swaps = sequence_with_swaps(blocks, hardware)
    assert swaps == count and whole_run(played) == set()
    assert finish(blocks) < finish(played) <= finish(blocks) + 18_000 * swaps
    for (_, _, before, old, was), (_, _, after, new, now) in zip(blocks, played, strict=True):
        # the same events in the same order, so a controller acts on what it knew; only later
        kept = [(n, t) for n, t in zip(new, now, strict=True) if n["kind"] != "swap"]
        assert [n["key"] for n, _ in kept] == [n["key"] for n in old]
        assert all(t >= s for (_, t), s in zip(kept, was, strict=True))
        for m, (prog, _) in before.items():
            assert [i.to_json() for i in after[m][0] if i.type != "swap"] == [i.to_json() for i in prog]


def test_a_gate_that_waits_until_its_ions_are_hot_is_refused():
    (run, targets, prepared, nodes, starts), = (blocks := sequence("fanout-shared"))[0]
    modules = {m: {"layout": layout} for m, layout in enumerate(layouts(run["machine"]))}
    _hold_heat(blocks[0], modules, blocks[1])
    pairs = {(m, ins.id) for m, (prog, _) in prepared.items() for ins in prog if ins.pairs}
    gate = min(t for node, t in zip(nodes, starts, strict=True) if (node.get("module"), node.get("instruction")) in pairs)
    late = [t + 10**12 * (t >= gate) for t in starts]
    with pytest.raises(ValueError, match="exceeds its budget"):
        _hold_heat([(run, targets, prepared, nodes, late)], modules, blocks[1])


def test_a_linked_program_without_passing_ions_is_left_alone():
    blocks, hardware = sequence("bell-resident-seats-split-rail")
    played, swaps = sequence_with_swaps(blocks, hardware)
    assert played is blocks and swaps == 0


def test_a_design_lists_the_ions_that_shuttle_together():
    from qccd.distributed.sequence_design import shared_shuttles

    def move(number, *ions):
        return dict(type="simd", id=number, participants=[{"ion": q, "from": a, "to": b} for q, a, b in ions])

    pair, alone = move(1, ("q0", "C0", "C1"), ("q1", "C2", "C3")), move(2, ("q0", "C1", "C2"))
    program = dict(instructions=[dict(type="init", id=0), pair, alone])
    segments = [dict(programs={"0": program}, times={"0": {"0": [t, t, "init"], "1": [t, t + 5, "move"],
                                                           "2": [t + 5, t + 9, "move"]}}) for t in (100, 0)]
    moves = ["q0 C0 → C1", "q1 C2 → C3"]
    assert shared_shuttles(segments) == [(0, "0", moves), (100, "0", moves)]
