"""The physical swaps a recorded run was compiled without (rule R42).

QCCDCert keeps no order inside a trap, so its programs may take an ion out of a trap past another
one.  A real trap needs a swap for that.  A recorded run is still certified as it was compiled;
`with_swaps` then writes the swaps as instructions and lets the same scheduler give the run a new
shared clock, so that every page and table reads the time the hardware would take.

A unit's own program shows an ion at every loading port from the start.  On the machine a port is
empty until its first delivery, and holds the spent ion until the next one.  The swaps are therefore
found on the whole machine, at the times of the run.  They move those times, so the two are
repeated until the swaps no longer change."""
from __future__ import annotations

import json
from zipfile import ZIP_DEFLATED, ZipFile

from ..compile import chain_order
from ..cost import corrected_model
from ..ir.provenance import blank_root
from ..ir.tsir import TSIR, Instruction
from ..verify import verify
from .admission import run_bytes
from .continuous import replay_targets, target_transport_sites
from .endpoints import layouts
from .handoff import DEFAULT_FLIGHT_NS

RECORD = "with-swaps.json"      # in a design's archive: its programs and clock with the swaps
ROUNDS = 8          # how often the swaps may still change before the run is given up


def _whole(blocks):
    """The whole machine's program for these blocks, and (block, module, instruction) by its ids.
    A block is (run, targets, prepared, nodes, starts), with its starts on the one shared clock."""
    from .whole_machine import assemble, machine_links, machine_modules, run_segment, shift_segment

    machine, segments, jobs = blocks[0][0]["machine"], [], 0
    for run, *rest in blocks:
        segments.append(shift_segment(run_segment(run, *rest), 0, jobs))
        jobs += len(run["jobs"])
    arch, prog, _, ids = assemble(dict(modules=machine_modules(machine), links=machine_links(machine), segments=segments))
    return arch, prog, {whole: native for native, whole in ids.items()}


def _needed(blocks):
    """(block, module, move) -> the swaps the whole machine still needs right before that move."""
    arch, prog, native = _whole(blocks)
    after, _, told = chain_order.explicit(prog, None, arch, model=corrected_model())
    if told["unswappable"]:
        raise ValueError("a move of this run would need a swap in the middle of its way")
    own, need = {ins.id for ins in prog}, {}
    for ins in after:
        if ins.type == "swap" and ins.id not in own:
            if ins.meta["before"] not in native:
                raise ValueError("a factory's delivery would need a swap at the loading port")
            pairs = tuple(tuple(q.split(".", 1)[1].split("~")[0] for q in pair) for pair in ins.pairs)
            need.setdefault(native[ins.meta["before"]], []).append((pairs, tuple(ins.at)))
    return need


def missing_swaps(run, targets, prepared, nodes, starts):
    """(module, move) -> the swaps this run still needs right before that move."""
    return {key[1:]: swaps for key, swaps in _needed([(run, targets, prepared, nodes, starts)]).items()}


def _written(modules, prepared, need):
    """The units' programs with these swaps before their moves, replayed on each unit."""
    model, out = corrected_model(), {}
    for m, (prog, report) in prepared.items():
        if not any(owner == m for owner, _ in need):
            out[m] = prog, report
            continue
        after = TSIR(name=prog.name, arch_spec=prog.arch_spec, meta=dict(prog.meta), metrics=dict(prog.metrics),
                     id_seq=1 + max(ins.id for ins in prog))
        for ins in prog:
            for pairs, at in need.get((m, ins.id), ()):
                after.instructions.append(Instruction(type="swap", id=after.next_id(), pairs=pairs, at=at,
                                                      meta={"kind": "swap", "before": ins.id}))
            after.instructions.append(ins)
        report = verify(after, modules[m]["layout"].arch, model, check_metrics=False)
        if not report.ok():
            raise ValueError(f"module {m} breaks a hardware rule with its swaps: {report.summary()['rules']}")
        out[m] = after, report
    return out


def _bare(prepared):
    out = {}
    for m, (prog, report) in prepared.items():
        bare = TSIR(name=prog.name, arch_spec=prog.arch_spec, meta=prog.meta, metrics=prog.metrics, id_seq=prog.id_seq)
        bare.instructions = [ins for ins in prog if ins.type != "swap"]
        out[m] = bare, report
    return out


def with_swaps(run, targets, prepared, nodes, starts, *, clock_model="device"):
    """(prepared, nodes, starts, number of swaps): the run as it was given when no ion passes another.
    `clock_model` is the one its clock was made with (`continuous.feedback_schedule`)."""
    from .shared_clock import schedule

    need = missing_swaps(run, targets, prepared, nodes, starts)
    if not need:
        return prepared, nodes, starts, 0
    modules, original = replay_targets(run, targets)
    flight_ns = next((n["ns"] for n in nodes if n["kind"] == "m1"), DEFAULT_FLIGHT_NS)
    for _ in range(ROUNDS):
        graph, starts, prepared, _, _ = schedule(
            run, modules, _written(modules, original, need), prefetch=True, flight_ns=flight_ns,
            transport_sites=target_transport_sites(targets),
            native_targets=targets if clock_model == "device" else None)
        now = missing_swaps(run, targets, _bare(prepared), graph["nodes"], starts)
        if now == need:
            if missing_swaps(run, targets, prepared, graph["nodes"], starts):
                raise ValueError("an ion still passes another one after the swaps")
            return prepared, graph["nodes"], starts, sum(map(len, need.values()))
        need = now
    raise ValueError("the swaps and the shared clock keep changing each other")


def _stretched(prepared, nodes, model, modules):
    """A block's clock with its swaps: every event keeps its place in the order, so a controller
    still acts on what it knew, and only the times move."""
    from .continuous import price_order

    added, order = {}, []
    for m, (prog, *_) in prepared.items():
        for ins in prog:
            if ins.type == "swap":
                added.setdefault((m, ins.meta["before"]), []).append(ins)
    for node in nodes:
        for ins in added.get((node.get("module"), node.get("instruction")), ()):
            m, key = node["module"], f"local/{node['module']}/{ins.id}"
            ns = round(1000 * model.swap(modules[m]["layout"].arch, len(ins.pairs)).us)
            order.append(dict(node, key=key, ns=ns, kind="swap", instruction=ins.id))
            node = dict(node, parents=sorted({*node["parents"], key}))
        order.append(node)
    (_, finish), starts = price_order(order, estimate=False)
    return order, starts, finish


def _hold_heat(blocks, modules, hardware):
    """Replay the heat of the blocks on their clock; raises where a two-ion gate starts too hot."""
    from .thermal import _model, replay_sequence_heat, sequence_heat_input

    packet = sequence_heat_input([[dict(modules=[_model(h["module"], modules[h["module"]]["layout"].arch,
                                                        prepared[h["module"]][0], h) for h in found])]
                                  for (_, _, prepared, _, _), found in zip(blocks, hardware, strict=True)],
                                 list(range(len(blocks))))
    ions = {(m["module"], q): initial for (arm,) in reversed(packet["banks"]) for m in arm["modules"]
            for q, initial in enumerate(m["initial"])}
    replay_sequence_heat(packet, [0] * len(blocks), dict(ions=[
        dict(module=m, ion=q, initial=initial, boundaryCeilings=[None] * len(blocks))
        for (m, q), initial in ions.items()]),
        clocks=[dict(nodes=nodes, starts=starts) for _, _, _, nodes, starts in blocks], shared_time=True)


def sequence_with_swaps(blocks, hardware):
    """(blocks, number of swaps) for blocks that play one after another, as `with_swaps` does for
    one run.  `hardware` lists, block by block, the calibrated units of its certified programs.
    The blocks are given back as they came when no ion passes another."""
    need = _needed(blocks)
    if not need:
        return blocks, 0
    model = corrected_model()
    modules = {m: {"layout": layout} for m, layout in enumerate(layouts(blocks[0][0]["machine"]))}
    for _ in range(ROUNDS):
        played, bare, begin = [], [], 0
        for k, (run, targets, prepared, nodes, _) in enumerate(blocks):
            own = {(m, move): swaps for (block, m, move), swaps in need.items() if block == k}
            written = _written(modules, prepared, own)
            order, starts, finish = _stretched(written, nodes, model, modules)
            starts = [begin + t for t in starts]
            played.append((run, targets, written, order, starts))
            bare.append((run, targets, _bare(written), order, starts))
            begin += finish
        now = _needed(bare)
        if now == need:
            if _needed(played):
                raise ValueError("an ion still passes another one after the swaps")
            _hold_heat(played, modules, hardware)
            return played, sum(map(len, need.values()))
        need = now
    raise ValueError("the swaps and the shared clock keep changing each other")


def swap_record(prepared, nodes, starts, swaps):
    """What `RECORD` holds, or None for a run no ion of which passes another."""
    if not swaps:
        return None
    return json.loads(run_bytes(dict(swaps=swaps, clock=dict(nodes=nodes, starts=starts),
                                     programs={str(m): blank_root(prog.to_json()) for m, (prog, *_) in prepared.items()})))


def add_record(path, record):
    """Put a run's swaps, if it has any, into its finished archive."""
    if record is not None:
        with ZipFile(path, "a", compression=ZIP_DEFLATED) as archive:
            archive.writestr(RECORD, run_bytes(record))


def played(archive, run, targets, prepared, nodes, starts, *, clock_model="device"):
    """`with_swaps` for a design in an open archive, which must hold the same swaps."""
    out = with_swaps(run, targets, prepared, nodes, starts, clock_model=clock_model)
    saved = json.loads(archive.read(RECORD)) if RECORD in archive.namelist() else None
    if swap_record(*out) != saved:
        raise ValueError("the archive's swaps differ from the ones its run needs")
    return out


def played_clock(archive):
    """The clock a design's page plays: the compiled one, or the one with the swaps."""
    if RECORD in archive.namelist():
        return json.loads(archive.read(RECORD))["clock"]
    return json.loads(archive.read("native-programs.json"))["endpointClock"]
