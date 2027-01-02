"""The BB board: every design that runs the board's round, measured into the board's rows.

Since 2026-11-02 the board is release bb144@2: Bravyi et al.'s syndrome round (one ancilla
per check, 288 ions, the depth-8 schedule of Fig. 5 of arXiv:2308.07915), compiled from the
release's circuit by the released qccdc, which keeps every qubit's gates in the circuit's
order.  Until then it held the q06 codesign study's 29 designs, all compiled from 24-ancilla
variants of the round; those programmes no longer run the board's circuit, so they left it
(the git history has them).  Shapes the compiler does not serve yet are listed as refusals.

The programmes are in `BBResults/programs/`.  Each design's row of `manifest.json` carries its
claim, its numbers, all measured on that programme (`_numbers`; until 2026-10-23 they were read
from the study's data files, which mixed two compiles on some rows), and the study's notes on
the steps it drew conclusions from.

    python Codesign/scripts/bb_studio.py -o BBResults/studio

No page is written here.  The website draws a design's page from its row, its machine and its
programme (`qccd/site/entry.py`), and the board's chart from the rows (`qccd/site/chartpage.py`).
The name a design wears on the chart is in `qccd/site/board_texts.py`.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from qccd.arch import load  # noqa: E402
from qccd.arch.expanded import write as write_expanded  # noqa: E402
from qccd.compile.decode import insert_decodes  # noqa: E402
from qccd.cost import corrected_model  # noqa: E402
from qccd.ir.tsir import TSIR, iter_pairs  # noqa: E402
from qccd.procs import python_module  # noqa: E402
from qccd.verify import verify  # noqa: E402
from qccd.viz.notes import DEMUX_ALT  # noqa: E402
from qccd.qec import reproduce as reproduce_zip  # noqa: E402
from qccd.repo_paths import resolve, to_repo  # noqa: E402

DATA = ROOT / "Codesign" / "data"
#: every compiled entry's R10 verdict, keyed by a digest of the bytes the check read
R10_CACHE = DATA / "bb_r10.json"
#: the board's programmes since 2026-11-02 (bb144@2): `<key>.arch.json` is the device as a
#: design is entered on the release (`qccd.releases.board_device`), `<key>.qasm` the
#: release's circuit, `<key>.stages.json` what qccdc reported, `<key>.tsir.json`/`.qcert.json` its
#: programme and certificate with the order inside every chain made explicit, as the workspace's
#: compile job does since 2026-12-03 (`qccd.compile.chain_order`), and `<key>.cooled.tsir.json` that
#: programme with cooling inserted (`qccd.compile.cool --table qccdsim_jones`, the release's one
#: allowed transformation); `<key>.compile.json` records the
#: modes tried, exit codes, seconds and the compiler's sha256, `<key>.<mode>.log` its output
BB2 = ROOT / "BBResults" / "programs"
#: the released compiler every entry of the board was compiled with
QCCDC = "cd3efedbbc10"
#: what a refused device's compile was given: the release's own limit
TIME_LIMIT = "30 minutes (the release's compile_timeout_s, 1800 s)"
#: the release every entry of this board is compiled from
BB_RELEASE = "bb144@2"

# --------------------------------------------------------------------------- catalogue

#: One entry per design on the board.  `prefix` names a compiled programme
#: (`<prefix>.cooled.tsir.json`, `.qcert.json`, and `.qasm` beside it unless `qasm` overrides);
#: an entry with no prefix is a device the compiler could not serve, and gets a page of the
#: device alone with the refusal as its lede: the compiler's own words and the time it had.
#: `"draft": True` keeps an entry off the board (its manifest) unless `--drafts`.
#:
#: SINCE 2026-11-02 THE BOARD IS RELEASE bb144@2 (the user: "for BBCode, we should use the order
#: designed by Bravyi", then "Ship with what compiles").  Every compiled entry was compiled from
#: the release's circuit (`<prefix>.qasm`, a copy of qccd/workspace/releases/bb144@2/circuit.qasm)
#: by the released qccdc cd3efedbbc10 as the workspace's compile job runs it -- `rotate` first on a
#: device with a closed loop, else `compile`, with no options -- then its chain order made explicit
#: and cooled by qccd.compile.cool at the rank table.  The devices are `qccd.releases.board_device`
#: of a template plus a generator: the release's physics, the template's zones and control.  Which
#: engine wrote each programme and whether it keeps the circuit's order are read off its files
#: (`_engine_and_order`), not typed.
#: The 29 entries before (the q06 study, compiled from 24-ancilla variants of bb144@1's round)
#: are in the git history with their claims.
CATALOG: tuple[dict, ...] = (
    # one dock per check: every check ion parks in a dock, the data ions ride the loop and
    # rigid rotation brings each to its checks in the schedule's order (qccdc rotate)
    {"key": "ring146_h2_d144", "family": "ring + docks",
     "title": "ring(146, 2, 144) with junction corners: a dock for every check -- the release's starter",
     "arch": BB2 / "ring146_h2_d144.arch.json", "prefix": BB2 / "ring146_h2_d144",
     "compiled": {"compiler": QCCDC, "date": "2026-11-02", "note": "qccdc rotate, then chain_order and insert_cooling"},
     "claim": ("The release's starter. Each of the 144 check ions waits in a dock of its own, and the "
               "144 data ions ride a loop of 288 slots, one in every second slot. Rigid rotation turns "
               "the whole loop to bring each data ion past its checks' docks in the schedule's order: "
               "411 rotations, 11,640 hops, and 864 contacts in 411 batches -- about two a batch, "
               "since each check takes its CNOTs one at a time, in the schedule's order. The heating model "
               "asks for 411 cools. It is the programme the workspace's compile job writes for the "
               "starter, instruction for instruction.")},
    {"key": "ring145_h3_d144", "family": "ring + docks",
     "title": "ring(145, 3, 144) with junction corners: the same 288-slot loop and 144 docks, height 3",
     "arch": BB2 / "ring145_h3_d144.arch.json", "prefix": BB2 / "ring145_h3_d144",
     "compiled": {"compiler": QCCDC, "date": "2026-11-02", "note": "qccdc rotate, then chain_order and insert_cooling"},
     "claim": ("The same loop of 288 slots and the same 144 docks, drawn on a rectangle of height 3. The "
               "compiler writes the same programme as for ring(146, 2, 144), instruction for instruction "
               "and cool for cool (411 rotations, 11,640 hops, 411 batches); what differs is the machine: "
               "where its corners turn, and its die.")},
    {"key": "ring144_h4_d144", "family": "ring + docks",
     "title": "ring(144, 4, 144) with junction corners: the same 288-slot loop and 144 docks, height 4",
     "arch": BB2 / "ring144_h4_d144.arch.json", "prefix": BB2 / "ring144_h4_d144",
     "compiled": {"compiler": QCCDC, "date": "2026-11-02", "note": "qccdc rotate, then chain_order and insert_cooling"},
     "claim": ("The same loop and docks again, on a rectangle of height 4: once more the same programme, "
               "instruction for instruction and cool for cool, on a different machine. Drawn at height 4, "
               "some dock rails cross without a junction (V100 and V142 among them), so "
               "R21 refuses the machine and it is listed under Disqualified, never ranked.")},
    {"key": "ring218_h2_d144", "family": "ring + docks",
     "title": "ring(218, 2, 144) with junction corners: a roomier loop of 432 slots, 144 docks",
     "arch": BB2 / "ring218_h2_d144.arch.json", "prefix": BB2 / "ring218_h2_d144",
     "compiled": {"compiler": QCCDC, "date": "2026-11-02", "note": "qccdc rotate, then chain_order and insert_cooling"},
     "claim": ("A roomier loop: 432 slots for the same 144 docks, so the data ions ride every third slot. "
               "The schedule keeps its 411 batches, but each rotation has farther to go: 18,885 hops "
               "instead of 11,640.")},
    # dock-free loops that gate on the loop itself, on the Cyclone template (4-ion traps):
    # rotation needs docks and refuses, so `compile` runs
    {"key": "cyc148_h2", "family": "loop without docks",
     "title": "ring(148, 2, 0) with junction corners: 292 traps of up to 4 ions, no docks",
     "arch": BB2 / "cyc148_h2.arch.json", "prefix": BB2 / "cyc148_h2",
     "compiled": {"compiler": QCCDC, "date": "2026-11-02", "note": "qccdc compile, then chain_order and insert_cooling"},
     "claim": ("No docks: one loop of 292 traps that hold up to four ions each and can all gate, so a data "
               "ion and its check meet in a trap on the loop itself. Rotation needs docks and refuses; the "
               "general router serves it in 2,289 transport cycles. Another 7,114 steps swap neighbours in "
               "their chains, so that each ion leaves from its chain's end; the heating model asks for "
               "13 cools.")},
    {"key": "cyc148_h3", "family": "loop without docks",
     "title": "ring(148, 3, 0) with junction corners: 294 traps of up to 4 ions, height 3, no docks",
     "arch": BB2 / "cyc148_h3.arch.json", "prefix": BB2 / "cyc148_h3",
     "compiled": {"compiler": QCCDC, "date": "2026-11-02", "note": "qccdc compile, then chain_order and insert_cooling"},
     "claim": ("The 292-trap loop drawn on a rectangle of height 3, which adds a trap on each short side: "
               "294 traps. The general router serves it in 2,215 transport cycles, with 6,285 swap steps "
               "and 14 cools.")},
    {"key": "cyc120_h2", "family": "loop without docks",
     "title": "ring(120, 2, 0) with junction corners: 236 traps of up to 4 ions, no docks",
     "arch": BB2 / "cyc120_h2.arch.json", "prefix": BB2 / "cyc120_h2",
     "compiled": {"compiler": QCCDC, "date": "2026-11-02", "note": "qccdc compile, then chain_order and insert_cooling"},
     "claim": ("The same kind of loop with 236 traps, so the ions start up to four to a trap. The general "
               "router still serves it directly, in 1,850 transport cycles, with 5,903 swap steps and "
               "8 cools.")},
    {"key": "cyc100_h2", "family": "loop without docks",
     "title": "ring(100, 2, 0) with junction corners: 196 traps of up to 4 ions, no docks",
     "arch": BB2 / "cyc100_h2.arch.json", "prefix": BB2 / "cyc100_h2",
     "compiled": {"compiler": QCCDC, "date": "2026-11-02",
                  "note": "qccdc compile (split rounds), then chain_order and insert_cooling"},
     "claim": ("Shorter still: 196 traps. The "
               "general router alone does not route it; its fallback does, by running each round it "
               "cannot route in halves and deferring the rest, still in the circuit's order: 1,694 "
               "transport cycles, 5,682 swap steps and 10 cools, after 1,462 s of compiling.")},
    # THE CONVEYOR SANDWICH (docs/PLAN-3d.md, Codesign/findings/q07-layers.md): data that never
    # move, between two conveyor loops of ancillas.  One graph built on three layers, on two,
    # and in a plane (`qccd.arch.sandwich`), each compiled by the machine's own router
    # (`qccd.compile.conveyor_router`), NOT by qccdc.  Their files are made here, from the
    # release (`make`, `_make_sandwich`), so these three rebuild on any checkout.
    # UNPUBLISHED (the user, 2026-11-10): `"restricted": "layers"` keeps an entry off the board
    # every reader sees: the website draws the board twice, whole for readers granted `layers`
    # (under /layers/) and without these entries for the others.
    {"key": "sandwich72_L3", "family": "conveyor sandwich", "restricted": "layers",
     "title": "conveyor sandwich on three layers: 72 data traps between a loop below and a loop above",
     "arch": BB2 / "sandwich72_L3.arch.json", "prefix": BB2 / "sandwich72_L3",
     "make": {"positions": 72, "layers": 3},
     "compiled": {"by": "the conveyor router", "date": "2026-11-10", "note": "then insert_cooling"},
     "claim": ("The data ions never move: L and R ion k share trap k. The X checks ride a conveyor loop "
               "on the layer below and the Z checks one on the layer above, with a riser from every slot "
               "to the trap it faces. A layer of CNOTs is a turn of a loop and a hop, whatever the number "
               "of checks, and each layer has a broadcast of its own, so the two loops turn in the same "
               "cycle: 118 transport cycles and 19 cools. Compiled by a router written for this machine, "
               "in under a second. Press 3D on its page to turn it.")},
    {"key": "sandwich72_L2", "family": "conveyor sandwich", "restricted": "layers",
     "title": "conveyor sandwich on two layers: one loop in the data traps' plane, one above",
     "arch": BB2 / "sandwich72_L2.arch.json", "prefix": BB2 / "sandwich72_L2",
     "make": {"positions": 72, "layers": 2},
     "compiled": {"by": "the conveyor router", "date": "2026-11-10", "note": "then insert_cooling"},
     "claim": ("The same machine with the X checks' loop in the data traps' own plane, inside their "
               "ring, and the Z checks' loop a layer above. The loops still turn together; the hops of "
               "the loop in the plane are a planar machine's: 151 transport cycles and 19 cools.")},
    {"key": "sandwich72_L1", "family": "conveyor sandwich", "restricted": "layers",
     "title": "conveyor sandwich in one plane: a loop inside the ring of 72 data traps and one outside",
     "arch": BB2 / "sandwich72_L1.arch.json", "prefix": BB2 / "sandwich72_L1",
     "make": {"positions": 72, "layers": 1},
     "compiled": {"by": "the conveyor router", "date": "2026-11-10", "note": "then insert_cooling"},
     "claim": ("The same machine as a planar one: nested racetracks. One broadcast, so the two loops "
               "take turns, and a hop from the top row and one from the bottom row are two waveforms: "
               "213 transport cycles and 19 cools. What the layers of the two entries above add is the "
               "difference from this one.")},
    # the shapes the compiler does not serve yet: listed, never ranked; the router work for
    # them is a separate follow-up (the user, 2026-11-02).  ring146_h2_d72 is the device the probe
    # of 2026-11-02 compiled (the expanded device is the same) with the same compiler
    # and circuit; its logs are `<key>.compile.log` / `<key>.rotate.log`.  The others were compiled
    # here, `<key>.compile.json` recording each try.
    # grid13x13 takes ring144_24v's control.channels and control.wiring (broadcast channels, WISE
    # shims: 57 DACs) in place of grid9x9's direct control (12,480 DACs against the task's 128).
    # The probe compiled the direct-wired one (`grid13x13_direct.probe.*`): out of time at 30 min,
    # with the same account up to split rounds.
    {"key": "grid13x13", "family": "lattice",
     "title": "grid13x13 with broadcast control, 312 traps -- not yet compiled by our compiler",
     "arch": BB2 / "grid13x13.arch.json",
     "refusal": ("not yet compiled by our compiler: qccdc compile gave up after 1,781 s, inside the "
                 f"release's {TIME_LIMIT}. Its own account: the general router's transport candidate "
                 "exceeds site capacity at T8_8v; rigid rotation does not apply (the device has no "
                 "closed loop with docks); the race track does not apply (no closed loop); split rounds "
                 "do not complete either."),
     "claim": ("A lattice of 312 traps joined by 165 junctions, with the default template's broadcast "
               "control (57 DACs; grid9x9's own direct control would need 12,480, against the task's "
               "128). It has room for the 288 ions, but the router's next move would overfill a trap, "
               "the fallbacks that need no free trap, rotation and the race track, need a closed loop, "
               "and splitting the rounds does not get through either.")},
    {"key": "ring146_h2_d72", "family": "ring + docks",
     "title": "ring(146, 2, 72) with junction corners: a dock for every second check -- not yet compiled",
     "arch": BB2 / "ring146_h2_d72.arch.json",
     "refusal": ("not yet compiled by our compiler: qccdc compile did not finish in "
                 f"{TIME_LIMIT}. Its own account: the general router left 881 operations "
                 "unrealised; rigid rotation does not apply (144 qubits need a dock but the device "
                 "has 72); the race track does not apply (a dock is off the loop, so the device is "
                 "not a single loop); it was running split rounds when the time ran out. qccdc "
                 "rotate refuses it at once: 144 qubits need a dock but the device has 72."),
     "claim": ("The starter's loop with half its docks: 72 for 144 checks. Rotation needs a dock for "
               "every check, and the general router leaves 881 of the round's 1,152 operations "
               "unplaced.")},
    {"key": "cyc76_h2", "family": "loop without docks",
     "title": "ring(76, 2, 0) with junction corners: 148 traps of up to 4 ions -- not yet compiled",
     "arch": BB2 / "cyc76_h2.arch.json",
     "refusal": ("not yet compiled by our compiler: qccdc compile gave up after 1,709 s, inside the "
                 f"release's {TIME_LIMIT}. Its own account: q237 cannot reach S80 from S12 within 156 "
                 "cycles; rigid rotation does not apply (the device has no closed loop with docks); the "
                 "race track does not apply (288 qubits but the loop has 148 sites, and a rigid shift "
                 "needs every ion alone in its site); split rounds do not complete either."),
     "claim": ("The shortest loop of the kind: 148 traps for 288 ions, two to a trap on average. With "
               "that little room the router cannot bring every ion to where its next gate is.")},
    # racetrack150 takes ring144_24v's control.wiring (WISE: demultiplexed shims) in place of
    # H2's per-trap shim drivers, which would need 332 DACs against the task's 128.  The device
    # compiled for 30 minutes was H2's own (`racetrack150.compiled_as.arch.json`); export_arch of the
    # two differs in control.wiring alone, whose scheme qccdc's compile never reads.
    {"key": "racetrack150", "family": "loop without docks",
     "title": "racetrack(150): an H2-style race track of 300 two-ion traps, no junctions -- not yet compiled",
     "arch": BB2 / "racetrack150.arch.json",
     "refusal": ("not yet compiled by our compiler: qccdc compile did not finish in "
                 f"{TIME_LIMIT}. Its own account: the general router: q143 cannot reach S45 from S144 "
                 "within 308 cycles; rigid rotation does not apply (the device has no closed loop "
                 "with docks); it was trying the race track (rigid shifts of the whole loop, swaps in "
                 "its zones) when the time ran out."),
     "claim": ("Quantinuum H2's shape, made long enough for the round: one loop of 300 traps of up to "
               "two ions, with no junctions at all, on H2's template but with demultiplexed shims (H2's "
               "own shim drivers would need 332 DACs here, against the task's 128). The 288 ions nearly "
               "fill it, and neither the router nor the race track finishes.")},
)

#: each family's transport mechanism, and what the shape must have for it
FAMILY_NOTE = {
    "ring + docks": ("rigid rotation", "a closed loop AND a gate-capable dock for every check"),
    "loop without docks": ("the general router", "a closed loop of gate-capable traps that hold four ions, so two ions meet on the loop itself, and room enough to pass"),
    "lattice": ("none yet", "route diversity; the router does not finish this round on it yet"),
    "conveyor sandwich": ("its own router: a loop turns, then its ancillas hop",
                          "a conveyor loop for each kind of check, a slot of it facing every data trap"),
}


def _make_sandwich(entry: dict) -> None:
    """Write a conveyor sandwich's files where `board_row` reads an entry's: the device entered
    on the release, the release's circuit, the router's programme and certificate, and the
    programme with cooling inserted.  Nothing here needs qccdc, and the router is
    deterministic, so the files are made again on every build."""
    from qccd.arch.device import Architecture
    from qccd.arch.sandwich import conveyor_sandwich
    from qccd.compile.conveyor_router import COMPILER_NAME, compile_conveyor
    from qccd.compile.cooling import insert_cooling
    from qccd.ir.provenance import blank_root_file
    from qccd.releases import board_device, find_release
    rel = find_release(BB_RELEASE)
    make = entry["make"]
    machine = conveyor_sandwich(make["positions"], layers=make["layers"], capacity=3)
    doc = board_device(machine.to_json(expanded=True), rel)
    arch = Architecture.from_json(doc)
    prefix = str(entry["prefix"])
    Path(prefix).parent.mkdir(parents=True, exist_ok=True)
    Path(entry["arch"]).write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8", newline="\n")
    Path(prefix + ".qasm").write_text(rel.circuit_text(), encoding="utf-8", newline="\n")
    prog, cert = compile_conveyor(rel.circuit_text(), arch, 144, name="bb144")
    table = rel.manifest.get("rank_table", "qccdsim_jones")
    cooled = insert_cooling(prog, arch, corrected_model(table)).program
    cooled.meta.update(prog.meta)
    prog.save(prefix + ".tsir.json", indent=None)
    cooled.save(prefix + ".cooled.tsir.json", indent=None)
    for suffix in (".tsir.json", ".cooled.tsir.json"):
        blank_root_file(prefix + suffix)                # they are committed: no folder of this computer
    Path(prefix + ".qcert.json").write_text(json.dumps(cert), encoding="utf-8")
    Path(prefix + ".stages.json").write_text(json.dumps({"engine": "conveyor", "compiler": COMPILER_NAME}),
                                             encoding="utf-8")


# --------------------------------------------------------------------------- numbers

def _numbers(entry: dict) -> dict:
    """Every figure of an entry, MEASURED on the programme its page shows and the device it
    names -- nothing read from the study's data files.

    Until 2026-10-23 this read the study's data files (`q06i_profiles.json`, `q06g_E3.json`,
    `q06j_torus.json`, `q06l_random.json`), which were written when each programme was first
    compiled.  Several programmes were rewritten since (the R22 split, the pricing pass, the
    recompiles), so a row could carry instructions and ions per instruction from September's
    compile beside a time replayed from today's: entries 09-12 did.  Now one function
    measures one (device, programme) pair, the way `arch_profile.profile` and
    `small_codes.py` do, plus what the programme asks of the control hardware
    (`qccd.cost.waveforms` and `hardware_report(census=...)`).  `board_row` then replaces
    the two times with the replay of the page's own programme (decodes inserted), which is
    the same number."""
    out: dict = {}
    if entry.get("prefix") and Path(str(entry["prefix"]) + ".cooled.tsir.json").is_file():
        out.update(_measure(entry))
    if entry.get("recompiled"):
        rc = entry["recompiled"]
        out["recompiled"] = f"recompiled {rc['date']} with qccdc {rc['compiler']}"
    if entry.get("compiled"):
        c = entry["compiled"]
        by = c.get("by") or f"qccdc {c['compiler']}"
        out["compiled"] = f"compiled {c['date']} with {by}" + (f" ({c['note']})" if c.get("note") else "")
    if entry.get("q06l"):
        # the graph's diameter is a property of the device the study generated, not of any
        # compile, so it is still read from the study's record of that graph
        g = {r["key"]: r for r in json.loads((DATA / "q06l_random.json").read_text(encoding="utf-8"))}
        d = ((g.get(entry["q06l"]) or {}).get("graph") or {}).get("diameter")
        if d is not None:
            out["diameter"] = d
    v = r10_verdict(entry)
    out["r10"] = v["r10"] if v else None
    if v:
        out["r10_verdict"] = v["verdict"]
    out.update(_engine_and_order(entry))
    return out


def _engine_and_order(entry: dict) -> dict:
    """Which of qccdc's engines wrote the programme, and whether each qubit's operations keep
    the circuit's order -- both READ off the files, never typed.

    The engine is `<prefix>.stages.json`'s own `engine` (rotate, general, ...).  The order is
    `check_cert.check_program_order` on the certified programme and its certificate, the check
    the grader's semantics stage reports as `order`: for each qubit, no operation may start
    before the qubit's previous one in the circuit has finished, even where the two commute.
    Its count is the whole number of such operations (check_cert's JSON keeps six lines).
    The certificate's copy of the circuit is the release's circuit op for op (R10's binding).
    Empty for an entry with no compiled programme."""
    prefix = entry.get("prefix")
    if not prefix or not Path(str(prefix) + ".qcert.json").is_file():
        return {}
    import re
    from qccd.verify.check_cert import check_program_order
    out: dict = {}
    stages = Path(str(prefix) + ".stages.json")
    if stages.is_file():
        out["engine"] = json.loads(stages.read_text(encoding="utf-8")).get("engine")
    probs = check_program_order(json.loads(Path(str(prefix) + ".qcert.json").read_text(encoding="utf-8")),
                                TSIR.load(str(prefix) + ".tsir.json"))
    total = next((int(m.group(1)) for p in probs for m in [re.match(r"\.\.\. (\d+) ops in all", p)] if m),
                 len(probs))
    out["order_violations"] = total
    if probs:
        out["order_first"] = probs[0][:240]
    return out


def _measure(entry: dict) -> dict:
    """The numbers of one compiled entry, from `<prefix>.cooled.tsir.json` on `entry["arch"]`.

    Time, error and parallelism as `arch_profile.profile` computes them (`q06_campaign.score`
    on both cost tables, `broadcast_use`, the gate parallelism); the device's DACs, area,
    electrodes per trap and today's design-rule verdict as `q06_campaign.buildability`
    computes them; batches and rigid hops from the replay's own per-class ledger, so they are
    this programme's and not a compile log's; the rotation's distance from its lower bound
    only where the schedule that fed this compile is beside it AND agrees with the programme
    on batches and hops.  Then the control figures: the waveform census of the programme
    and `hardware_report(arch, census=...)` -- the waveforms played at once, the DACs that
    takes, the select bits a switched broadcast plane loads per cycle and at what rate, and
    the shim demultiplexer's charging time at the declared order and at `DEMUX_ALT`."""
    from arch_profile import gate_parallelism
    from q06_campaign import broadcast_use, buildability, score
    from qccd.cost.hardware import hardware_report
    from qccd.cost.waveforms import waveform_census

    arch_p = Path(entry["arch"])
    arch = load(str(arch_p))
    prog = TSIR.load(str(entry["prefix"]) + ".cooled.tsir.json")
    s = score(arch, prog, table="qccdsim_jones")
    bc = broadcast_use(arch, prog)
    moving = sum(us for k, us in s["us_by_class"].items() if k not in ("gate", "measure", "reset", "cool"))
    pairs = gate_parallelism(prog)
    out: dict = {
        "T_jones": round(s["T_round_ms"], 3),
        "p_eff_vs_threshold": round(s["p_eff_vs_threshold"], 3),
        "transport_instructions": bc["transport_instructions"],
        "ions_per_instruction": round(bc["ions_per_instruction"], 2),
        "us_per_ion": round(moving / bc["ion_moves"], 2) if bc["ion_moves"] else None,
        "pairs_per_gate": pairs["pairs_per_gate"] or None,
        "cool_share_pct": round(100.0 * s["clock_ms"]["cooling"] / s["T_round_ms"], 1) if s["T_round_ms"] else None,
    }
    try:
        b = buildability(arch_p)
    except Exception as exc:   # a graph with no drawing (the q06l random graphs): no metal to judge
        out["dacs"] = hardware_report(arch).dacs
        out["drc_error"] = f"{type(exc).__name__}: {exc}"[:160]
    else:
        out.update(dacs=b["dacs"], area_mm2=b["area_mm2"], pads_per_trap=b["pads_per_trap"],
                   buildable=b["buildable"], drc_clean=b["drc_clean"], drc=b["drc"])
    try:
        out["T_transport"] = round(score(arch, prog, table="transport_excitation")["T_round_ms"], 3)
    except Exception:      # a device whose curves lack the second table
        pass
    if s["batches"]:
        out["batches"], out["hops"] = s["batches"], s["rotate_hops"]
        sched = Path(str(entry["prefix"]) + ".sched.schedule.json")
        st = json.loads(sched.read_text(encoding="utf-8")).get("stats", {}) if sched.is_file() else {}
        if st.get("batches") == s["batches"] and st.get("hops") == s["rotate_hops"]:
            if st.get("revolutions") and st.get("bound_revolutions"):
                out["rotation_gap_pct"] = round(100 * (st["revolutions"] / st["bound_revolutions"] - 1), 1)
            if st.get("batch_sizes"):
                out["batch_sizes"] = {int(k): v for k, v in st["batch_sizes"].items()}
    # ---- what the programme asks of the control hardware
    c = waveform_census(prog, arch)
    hw = hardware_report(arch, census=c)
    alt = next(r for r in hw.demux_tradeoff if r["M"] == DEMUX_ALT)    # its default orders hold 16
    out.update({
        "dacs_census": hw.dacs,
        "dacs_dynamic_required": hw.dacs_dynamic_required,
        "waveforms_max": c.max_concurrent,
        "motions_max": c.max_signatures,
        "transport_cycles": c.n_transport_cycles,
        "cycles_multi_motion": sum(v for k, v in c.signature_histogram.items() if k >= 2),
        "cycles_with_holds": c.n_cycles_with_holds,
        "switch_per_site": bool(arch.control_plane.switch_per_site),
        "select_bits_per_site": hw.select_bits_per_site,
        "select_bits_per_cycle": hw.select_bits_per_cycle,
        "select_rate_mbit_s": round(hw.select_rate_mbit_s or 0.0, 1),
        "reconfigurations": c.n_reconfigurations,
        "gate_layers": c.n_gate_layers,
        "demux_order": hw.demux_order,
        "shim_charge_us_per_layer": hw.shim_charge_us_per_layer,
        "shim_charge_ms": round(hw.shim_charge_total_us / 1000.0, 3),
        "shim_charge_every_layer_ms": round(hw.shim_charge_total_us_every_layer / 1000.0, 3),
        "demux_alt": DEMUX_ALT,
        "shim_charge_m16_ms": round(alt["charge_us_reconfigurations"] / 1000.0, 3),
        "shim_charge_every_layer_m16_ms": round(alt["charge_us_every_layer"] / 1000.0, 3),
        "shim_dacs_m16": alt["shim_dacs"],
        "shim_dacs_m16_wise": alt["shim_dacs_wise"],
    })
    return out


_RELEASE_OF: dict = {}


def release_of(out_dir: Path) -> str | None:
    """The task release whose board is written to `out_dir` (its `seed`, tasks/<id>/task.json)."""
    key = str(Path(out_dir).resolve())
    if not _RELEASE_OF:
        for f in sorted((ROOT / "tasks").glob("*/task.json")):
            t = json.loads(f.read_text(encoding="utf-8"))
            if isinstance(t.get("seed"), str):
                _RELEASE_OF[str((ROOT / t["seed"]).resolve())] = t.get("release") or f"{t['id']}@{t.get('version', 1)}"
    return _RELEASE_OF.get(key)


def task_of(out_dir: Path) -> dict | None:
    """The task whose board is written to `out_dir` (tasks/<id>/task.json, by its `seed`)."""
    key = Path(out_dir).resolve()
    for f in sorted((ROOT / "tasks").glob("*/task.json")):
        t = json.loads(f.read_text(encoding="utf-8"))
        if isinstance(t.get("seed"), str) and (ROOT / t["seed"]).resolve() == key:
            return t
    return None


def over_budget(arch, release_id: str | None) -> list[str]:
    """What the official grader refuses this device for (DEVICE.OVER_BUDGET, #15): the
    release's budget against `hardware_report` with every number the device declares about
    its wiring counted at no less than the physics -- the grader's own call
    (qccd/workspace/evaluator.py), so a board ranks nothing the grader would refuse."""
    if not release_id or not arch or not Path(arch).exists():
        return []
    from qccd.cost.hardware import WIRING_FLOORS, hardware_report
    from qccd.releases import find_release
    budget = find_release(release_id).physics().get("budget") or {}
    return list(hardware_report(load(str(arch)), floors=WIRING_FLOORS, budget=budget).over_budget)


def _digest(paths) -> str:
    h = hashlib.sha256()
    for p in paths:
        p = Path(p)
        h.update(p.name.encode() + b"\0")
        h.update(p.read_bytes() if p.is_file() else b"-")
    return h.hexdigest()[:16]


def r10_verdict(entry: dict) -> dict | None:
    """R10 for a compiled entry, DECIDED rather than typed -- as `small_codes.py` decides it:
    the proved checker on the certificate's checker input, then the semantic check against the
    source circuit (`check_cert.py --qcheck`).  The catalogue used to carry `"r10": True` by
    hand, and `01_baseline_stride` kept saying "passed" after the checker learnt the strict
    order its certificate breaks.  Cached in `R10_CACHE` under a digest of everything the check
    reads -- programme, certificate, circuit, device, the two bridge scripts and the checker
    binary -- so a new checker or a recompiled entry is checked again, and nothing else is.
    None for an entry with no compiled programme."""
    prefix = entry.get("prefix")
    if not prefix or not Path(str(prefix) + ".qcert.json").is_file():
        return None
    from qccd.toolchain import Toolchain
    qcheck = Toolchain.discover().qcheck
    qasm = Path(entry.get("qasm") or str(prefix) + ".qasm")
    arch = Path(entry["arch"])
    key = _digest([Path(str(prefix) + ".tsir.json"), Path(str(prefix) + ".qcert.json"), qasm, arch,
                   *(ROOT / p for p in ("qccd/verify/check_cert.py", "qccd/verify/mk_qcheck_input.py", "qccd/arch/expanded.py"))]
                  + ([qcheck] if qcheck else []))
    try:
        cache = json.loads(R10_CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}
    hit = cache.get(entry["key"])
    if hit and hit.get("key") == key:
        return hit
    if qcheck is None:
        return {"key": key, "r10": None, "verdict": "not run: no checker built here"}
    with tempfile.TemporaryDirectory() as td:
        expanded, qc = Path(td) / "arch.expanded.json", Path(td) / "prog.qcheck.json"

        def run(*cmd, timeout=1800):
            p = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, timeout=timeout)
            return p.returncode, p.stdout + p.stderr
        write_expanded(load(arch), expanded)
        rc, log = run(*python_module("qccd.verify.mk_qcheck_input", prefix, "--arch", expanded, "-o", qc))
        why = ""
        if rc == 0:
            rc, log = run(*python_module("qccd.verify.check_cert", prefix, "--qasm", qasm, "--arch", arch,
                                         "--qcheck", qc))
            if "R10 passed" not in log and qc.is_file():
                # check_cert says only that the proved checker refused; its first reason is the news
                _, qlog = run(qcheck, qc)
                why = next((ln.strip()[2:] for ln in qlog.splitlines() if ln.strip().startswith("- ")), "")
    verdict = next((ln.strip() for ln in log.splitlines() if "-> R10" in ln), "") or log.strip()[-200:]
    if why:
        verdict += ": " + why
    res = {"key": key, "r10": "R10 passed" in log, "verdict": verdict[:240],
           "checked": datetime.date.today().isoformat()}
    cache[entry["key"]] = res
    R10_CACHE.write_text(json.dumps(cache, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return res


# --------------------------------------------------------------------------- notes

def _marks(entry: dict, prog: TSIR, arch, report) -> list[dict]:
    """The steps the study's conclusions were read off, each as (frame, label, note).

    A frame index is the instruction's position, because `build_view_model` emits one
    frame per instruction in order (the pages here are well under `max_frames`).
    """
    dev = arch.device
    ins = prog.instructions
    marks: list[dict] = []

    def add(i, label, note, kind="note"):
        # one note per step: a second claim at the same instruction joins the first
        for m in marks:
            if m["frame"] == i:
                m["label"] += f" / {label}"
                m["note"] += f"  ALSO: {note}"
                if kind == "fail" or (kind == "warn" and m["kind"] == "note"):
                    m["kind"] = kind
                return
        marks.append({"frame": i, "step": i + 1, "id": ins[i].id, "label": label,
                      "note": note, "kind": kind})

    kinds = [(i, x.type, (x.meta or {}).get("kind")) for i, x in enumerate(ins)]
    # the round's split, from the page's own replay: what share cooling and transport take
    res = getattr(report, "result", None)
    by_type = dict(getattr(res, "us_by_type", {}) or {})
    total_us = float(getattr(res, "total_us", 0.0) or 0.0)

    def share(kind: str) -> str:
        return f"{100.0 * by_type.get(kind, 0.0) / total_us:.0f}%" if total_us else "a share"
    plane = arch.control_plane
    n_contacts = sum(1 for x in ins if x.type == "gate" for _ in iter_pairs(x)) or 1
    # a batch's size is its CONTACT count -- the pairs of the contact gate that follows
    # the dock -- not the dock's rider count: under `--dock-all` every rider beside a
    # dock pulls in with the batch whether or not it has a contact this turn
    docks = []
    for i, t, k in kinds:
        if t == "simd" and k == "dock":
            gate = next((j for j in range(i + 1, min(i + 8, len(ins)))
                         if ins[j].type == "gate" and (ins[j].meta or {}).get("kind") == "contact"), None)
            n = sum(1 for _ in iter_pairs(ins[gate])) if gate is not None else len(ins[i].participants or ())
            docks.append((i, n))
    n_batches = len(docks)

    # violations first: they are what a debugger opens the page for
    seen_rules = set()
    for v in report.rules.violations:
        if v.severity != "error" or v.rule in seen_rules:
            continue
        seen_rules.add(v.rule)
        pos = next((i for i, x in enumerate(ins) if x.id == v.instr_id), None)
        if pos is not None:
            add(pos, f"{v.rule} fails here", v.message, kind="fail")
        elif v.instr_id < 0 and ins:
            # an architecture-level rule (R11, R19-R21) names no instruction: the
            # device itself is what fails, so the note stands on the first frame
            add(0, f"{v.rule} fails on this device", v.message, kind="fail")

    if n_batches:
        rot = next((i for i, t, k in kinds if t == "simd" and k == "rotate"), None)
        if rot is not None:
            init = next((x for x in ins if x.type == "init"), None)
            on_loop = {n for lp in dev.loops.values() if lp.closed for n in lp.nodes}
            riders = sum(1 for s in ((init.placement or {}).values() if init else ()) if s in on_loop)
            hops = (ins[rot].meta or {}).get("hops")
            hold = ""
            if plane.declared and plane.grouping != "direct" and plane.switch_per_site:
                # the hold is a waveform too (R4d's hold clause, 2026-10-23)
                hold = (" Every loaded site the rotation does not move -- a docked ancilla -- "
                        "HOLDS meanwhile: its two-way switch selects the hold bank instead of the "
                        "motion bank, 1 select bit per site per cycle. A switchless channel cannot "
                        "hold a docked ion while it moves the loop (R4d).")
            add(rot, "rigid rotation",
                f"one loop_shift template turns the whole loop{f' by {hops} hops' if hops else ''}: "
                f"every rider moves with one waveform, {riders} ions here. This is the broadcast "
                f"primitive the ring is built around.{hold}")
        sizes = Counter(n for _, n in docks)
        first = docks[0][0]
        add(first, f"batch 1 of {n_batches}",
            f"a dock: {docks[0][1]} riders pull into their spurs at once. Each batch pays dock "
            f"+ undock + one forced cool (about 725 us) whatever its size; mean fill here is "
            f"{n_contacts / n_batches:.1f} contacts of {max(sizes) if sizes else '?'} possible.")
        small = [(i, n) for i, n in docks if n == 1]
        if small:
            add(small[0][0], f"a 1-contact batch ({len(small)} of {n_batches})",
                f"one rider docks alone, and the batch still pays its full overhead: "
                f"{len(small)} such batches cost about {len(small) * 0.73:.1f} ms for "
                f"{100 * len(small) / n_contacts:.1f}% of the contacts.", kind="warn")
        big = max(docks, key=lambda t: t[1])
        if big[1] > 1 and big[0] != first:
            add(big[0], f"the fullest batch ({big[1]} contacts)",
                "every ancilla in use at once: this is what the lockstep placement is "
                "engineered to make happen, and the per-batch overhead is amortised best here.")
        cool = next((i for i, t, k in kinds if t == "cool" and k == "cool"), None)
        if cool is not None:
            add(cool, "forced cool",
                "300 us, once per batch: an ion that has crossed a junction carries 3 quanta "
                "against a 1-quantum gate budget, so the cool is structural, not a policy. "
                f"Cooling is {share('cool')} of the round.")
        undock = next((i for i, t, k in kinds if t == "simd" and k == "undock"), None)
        if undock is not None:
            add(undock, "undock", "the riders leave their spurs. Entering the degree-3 rail node "
                "is charged as a junction crossing -- the price of the only mechanism a loop has.")
        contact = next((i for i, t, k in kinds if t == "gate" and k == "contact"), None)
        if contact is not None:
            n_pairs = sum(1 for _ in iter_pairs(ins[contact]))
            add(contact, f"contact gates ({n_pairs} pairs at once)",
                "the two-qubit gates of one batch, all in one instruction; each pair sits in "
                "its own dock. The Circuit pane shows which QASM statements this discharges.")
    else:
        # the individual router: no batches, no rotation
        shuttles = [(i, len(x.participants or ())) for i, x in enumerate(ins)
                    if x.type == "simd" and x.participants]
        if shuttles:
            big = max(shuttles, key=lambda t: t[1])
            add(big[0], f"the busiest shuttle ({big[1]} ions)",
                f"the most ions this router ever moves at once, against a ring rotation's 144. "
                f"The mean is {sum(n for _, n in shuttles) / len(shuttles):.1f}. Every hop is "
                f"the `shuttle` class, whatever its direction.")
            typical = next((i for i, n in shuttles if n <= 5), None)
            if typical is not None:
                add(typical, "a typical shuttle", "a handful of ions, each on its own route: the "
                    f"{share('simd')} of this round that is transport is made of instructions "
                    "like this one.")
            # the instruction wanting the most distinct directions
            def ndirs(x):
                d = set()
                for p in x.participants:
                    a, b = dev.nodes[p.src].pos, dev.nodes[p.dst].pos
                    d.add((round(b[0] - a[0], 6), round(b[1] - a[1], 6)))
                return len(d)
            most = max(shuttles, key=lambda t: ndirs(ins[t[0]]))
            k = ndirs(ins[most[0]])
            if k > 1 and (arch.control or {}).get("model") == "direct":
                # Only a direct-control device plays several motions in one cycle: under
                # simd_classes R22 allows one, and a second lab-frame "direction" there is a
                # periodic wrap (the torus) of the same motion.  One motion takes every
                # electrode role of a cell, so k motions need k channel SETS (R4d's count since
                # 2026-10-23), not k channels.
                add(most[0], f"{k} directions at once",
                    f"ions moving {k} different ways in one instruction. A ring rotation asks for "
                    f"one. Every site of a direct machine has channels of its own, so this is "
                    f"legal here. The 32-channel broadcast block is two banks of 16, a motion and "
                    f"the hold, so it plays one of these per cycle: R4d counts the banks, R22 the "
                    f"cycles.")
        cool = next((i for i, t, k in kinds if t == "cool"), None)
        if cool is not None:
            add(cool, "cool", f"the lattice cools too; {share('cool')} of its round.")
    marks.sort(key=lambda m: m["frame"])
    return marks


# --------------------------------------------------------------------------- notes

def board_row(entry: dict, out_dir: Path) -> dict:
    """The entry's row of its board's `manifest.json`: every number measured on the programme its
    page shows.  The website draws the page from this row, the machine and the programme
    (`qccd/site/entry.py`), and refuses it if they do not agree."""
    if entry.get("make"):
        _make_sandwich(entry)
    arch_p = Path(entry["arch"])
    if not arch_p.exists():
        return {**{k: str(v) for k, v in entry.items()}, "status": f"missing {arch_p.name}"}
    arch = load(str(arch_p))
    # the rules are judged on the board's clock (`table`; a Goal 1 board's is `quantinuum`)
    table = entry.get("table") or "qccdsim_jones"
    own = isinstance(entry.get("numbers"), dict)
    numbers = dict(entry["numbers"]) if own else _numbers(entry)
    marks: list[dict] = []
    # "Download and reproduce": a compiled entry of a board has a zip (qccd/qec/reproduce.py),
    # served beside its page; the page's button and the index's row both lead to it
    board = (release_of(out_dir) or "").split("@")[0]
    zip_link = reproduce_zip.link(board, entry["key"]) if (board and entry.get("prefix")) else None
    if entry.get("prefix"):
        prefix = str(entry["prefix"])
        for f in (Path(prefix + ".cooled.tsir.json"), Path(prefix + ".qcert.json"), Path(entry.get("qasm") or prefix + ".qasm")):
            if not f.exists():
                return {**{k: str(v) for k, v in entry.items()}, "status": f"missing {f.name}"}
        # the programme as the page shows it, with the decoder's calls (`qccd.compile.decode`): a
        # `decode` moves no ion and takes no time, so the numbers are the compiler's programme's
        prog = insert_decodes(TSIR.load(prefix + ".cooled.tsir.json"))
        report = verify(prog, arch, corrected_model(table), check_metrics=False)
        marks = _marks(entry, prog, arch, report)
        rules = report.rules.summary()
        # The running times the board ranks by are the REPLAYED ones: a programme can be rewritten
        # after the study's data files were (a recompile, a uniformising pass).
        jones = report if table == "qccdsim_jones" else verify(prog, arch, corrected_model("qccdsim_jones"), check_metrics=False)
        numbers["T_jones"] = round(jones.result.total_us / 1000.0, 3)
        try:
            alt = verify(prog, arch, corrected_model("transport_excitation"), check_metrics=False)
            numbers["T_transport"] = round(alt.result.total_us / 1000.0, 3)
        except Exception:      # a device whose curves lack the second table keeps the study's figure
            pass
        numbers["T_source"] = "replay"
        if not own:
            # the BB board's own rows: "every rule passes" from the page's own verdict
            numbers["rules_ok"] = not rules["failed"]
    else:
        prog = TSIR(name="not compiled", arch_spec=str(arch_p))
        rules = verify(prog, arch, corrected_model(table), check_metrics=False).rules.summary()
    return {**{k: (str(v) if isinstance(v, Path) else v) for k, v in entry.items()},
            **({"reproduce": zip_link} if zip_link else {}),
            "status": "ok", "page": f"{entry['key']}.html", "instructions": len(prog),
            "rules_failed": rules["failed"], "rules_passed": len(rules["passed"]),
            "disqualified": bool(rules["failed"]),
            "marks": marks, "numbers": numbers,
            # the website reads the top-level flag too (qccd/site/boardrows.py::proved)
            "r10": numbers.get("r10"),
            "over_budget": over_budget(arch_p, release_of(out_dir)),
            "sites": sum(1 for n in arch.device.nodes.values() if n.kind == "site"),
            "junctions": len(arch.device.junction_nodes),
            "loops": sum(1 for lp in arch.device.loops.values() if lp.closed)}


# --------------------------------------------------------------------------- main

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("-o", "--out", default=str(ROOT / "BBResults" / "studio"))
    ap.add_argument("--only", default=None, help="one catalogue key")
    ap.add_argument("--drafts", action="store_true", help="also build the entries marked draft")
    a = ap.parse_args(argv)
    out_dir = Path(a.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    drafts = set() if a.drafts else {e["key"] for e in CATALOG if e.get("draft")}
    rows = []
    if a.only and (out_dir / "manifest.json").exists():
        # one entry measured again, the others kept: the manifest is the board's record
        # (a key the catalogue no longer names is not kept: its design has left the board)
        keys = {e["key"] for e in CATALOG}
        rows = [r for r in resolve(json.loads((out_dir / "manifest.json").read_text(encoding="utf-8")))
                if r["key"] != a.only and r["key"] not in drafts and r["key"] in keys]
    for entry in CATALOG:
        if a.only and entry["key"] != a.only:
            continue
        if entry["key"] in drafts:
            continue
        r = board_row(entry, out_dir)
        rows.append(r)
        print(f"  {entry['key']:30s} {r['status']:10s}"
              + (f" {r['instructions']:5d} instr  {len(r['marks']):2d} notes"
                 + (f"  RULES FAILED {r['rules_failed']}" if r.get('rules_failed') else "")
                 if r["status"] == "ok" else ""), flush=True)
    rows.sort(key=lambda r: r["key"])
    manifest = out_dir / "manifest.json"
    manifest.write_text(json.dumps(to_repo(rows), indent=1, default=str), encoding="utf-8")
    print(f"-> {manifest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
