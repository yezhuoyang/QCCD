"""Replay the same four-QCCD GHZ input before and after joining two optical regions."""
import json
import math
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from ..distributed.admission import OPTICAL_CUT, OPTICAL_PLACEMENT, checker_hash, run_bytes, verification_session
from ..distributed.boundary_replay import simulate_network
from ..distributed.chain_swaps import RECORD, played, swap_record, with_swaps
from ..distributed.circuit import compile_circuit, source_gates
from ..distributed.continuous import (
    certify_network, compile_targets, endpoint_clock, render_machine_design, render_timed_modules,
    replay_targets, study_native,
)
from ..distributed.online import digest
from ..distributed.optical_cut import OpticalPlacementError, assess_relays, check_regions, verify_cut
from ..distributed.handoff import DEFAULT_FLIGHT_NS

ARCHIVE = "ghz-link-repair.zip"
PAGE = "distributed/designs/ghz-link-repair/index.html"
INPUTS = Path(__file__).resolve().parents[2] / "examples" / "distributed"


def machines(machine):
    before = dict(machine, routing="bridge")
    after = dict(before, links=[*before["links"], dict(a=1, b=2, channel=2)])
    return before, after


def inputs():
    source = (INPUTS / "network-ghz4.qasm").read_text(encoding="utf-8")
    return source, *machines(json.loads((INPUTS / "feedback-parallel.machine.json").read_bytes()))


def cuts(source, before):
    width, gates = source_gates(source)
    for fixed in (True, False):
        try:
            check_regions(source, before, width, gates, fixed=fixed)
        except OpticalPlacementError as exc:
            yield ("fixed.cut.json" if fixed else "free.cut.json"), exc.witness
        else:
            raise ValueError("expected a disconnected GHZ register")


def write_evidence(path, run, record, receipts):
    source, before, after = inputs()
    with ZipFile(path, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("network-ghz4.qasm", source)
        for name, data in [("two-regions.machine.json",before), ("connected.machine.json",after),
                           ("run.json",run), ("native-programs.json",record), *receipts.items()]:
            archive.writestr(name, run_bytes(data))


def refresh(assets):
    source, before, after = inputs()
    with TemporaryDirectory(dir=assets) as scratch, verification_session():
        receipts = {name: dict(cut, certificate=verify_cut(cut)) for name, cut in cuts(source,before)}
        receipts["free.placement.json"] = assess_relays(source, after, optimize_placement=True)
        run = compile_circuit(source, after, seed=2)
        targets = compile_targets(run, Path(scratch) / "modules")
        schedules, _ = study_native(run, targets, flight_ns=DEFAULT_FLIGHT_NS)
        clock = endpoint_clock(schedules["route-aware"])
        record = dict(targets=targets, endpointClock=clock, networkSemantics=certify_network(run,targets,clock))
        _, prepared = replay_targets(run, targets)
        swapped = swap_record(*with_swaps(run, targets, prepared, clock["nodes"], clock["starts"],
                                          clock_model="studio"))
        if swapped is not None:
            receipts[RECORD] = swapped
        staged = Path(scratch) / ARCHIVE
        write_evidence(staged, run, record, receipts)
        staged.replace(assets / ARCHIVE)


def design(folder, put):
    assets = Path(__file__).parent / "compiled" / "distributed"
    path = shutil.copyfile(assets / ARCHIVE, folder / ARCHIVE)
    with ZipFile(assets / "feedback-parallel.zip") as original:
        before, after = machines(json.loads(original.read("bank.json"))["run"]["machine"])
    with ZipFile(path) as archive:
        def read(name):
            return json.loads(archive.read(name))
        run, record = read("run.json"), read("native-programs.json")
        source = archive.read("network-ghz4.qasm").decode()
        width, gates = source_gates(source)
        ghz = [dict(name="H", wires=[0]), *(dict(name="CX", wires=[i,i+1]) for i in range(3))]
        if (width != 4 or gates != ghz or read("two-regions.machine.json") != before or
                read("connected.machine.json") != after or
                run != compile_circuit(source, after, seed=2)):
            raise ValueError("link-repair evidence differs from the matched source or machines")
        for name, cut in cuts(source,before):
            saved = read(name)
            receipt = saved.pop("certificate")
            theorem = "fixed_no_routed" if cut["fixedHomes"] else "no_routed_placement"
            if (saved != cut or receipt["status"] != "infeasible" or receipt["run_sha256"] != digest(cut)
                    or receipt["checker_sha256"] != checker_hash(OPTICAL_CUT, cut)
                    or receipt["routingTheorem"] != f"QCCD.Distributed.OpticalCutBinding.{theorem}"
                    or receipt["qccdcert"] != record["networkSemantics"]["qccdcert"]):
                raise ValueError("refresh the optical-cut proof for the disconnected machine")
        placement = read("free.placement.json")
        receipt = placement.pop("certificate")
        expected = check_regions(source, after, width, gates, fixed=False, construct=True)
        if (placement != expected or receipt["status"] != "routable"
                or receipt["dataHomes"] != after["homes"] or receipt["dataHomes"] != placement["homes"]
                or receipt["run_sha256"] != digest(placement)
                or receipt["checker_sha256"] != checker_hash(OPTICAL_PLACEMENT, placement)
                or receipt["packingTheorem"] != "QCCD.Distributed.RegionalPlacement.packing_iff_exact"
                or receipt["qccdcert"] != record["networkSemantics"]["qccdcert"]):
            raise ValueError("refresh the constructive placement proof for the connected machine")
    targets, clock = record["targets"], record["endpointClock"]
    proof = certify_network(run, targets, clock, cached=record["networkSemantics"])
    if not math.isclose(simulate_network(run, proof)["processFidelity"], 1):
        raise ValueError("connected native execution differs from the GHZ circuit")
    command = (f"python -m zipfile -e {ARCHIVE} replay\n"
               "python -m qccd.distributed check-circuit replay/fixed.cut.json\n"
               "python -m qccd.distributed check-circuit replay/free.cut.json\n"
               "python -m qccd.distributed check-circuit replay/free.placement.json\n"
               "python -m qccd.distributed assess-relays replay/network-ghz4.qasm replay/connected.machine.json "
               "--optimize-placement --out placement.json\n"
               "python -m qccd.distributed compile-circuit replay/network-ghz4.qasm replay/connected.machine.json "
               "--relay-placement placement.json --seed 2 --out compiled.json\n"
               "python -m qccd.distributed check-circuit compiled.json --statevector\n"
               "python -m qccd.distributed check-endpoints replay/run.json replay/native-programs.json "
               "--statevector --design replay.html")
    with TemporaryDirectory() as frames:
        _, prepared = replay_targets(run, targets)
        with ZipFile(path) as archive:
            prepared, nodes, starts, _ = played(archive, run, targets, prepared, clock["nodes"], clock["starts"],
                                                 clock_model="studio")
        timeline = render_timed_modules(run, targets, prepared, frames, nodes, starts)
        title = "Four-QCCD GHZ after connecting the ring and racetrack"
        description = ("Play all four QCCDs together. The T-junction has two factory lanes, "
                       "the docked ring one, the racetrack three and the chain one. "
                       "Select an ion at the ring factory to follow the Bell pair on the added link "
                       "from QCCD 1 to QCCD 2.")
        page = render_machine_design(run, frames, timeline, folder.parent / PAGE, title=title, description=description,
            reproduction=([("Circuit, both machines, placement proofs and native program", f"../../{ARCHIVE}")], command))
        put(PAGE, page.read_text(encoding="utf-8"), 3, "distributed")
    return ('<h2 id="ghz-link-repair">Joining two optical regions</h2>'
            '<p>The T-junction and docked ring have two resident seats between them. The racetrack '
            'and chain have two more. Lean proves the four-qubit GHZ chain cannot run on these '
            'two separate regions at any placement. Adding one link from the ring to the racetrack '
            'connects all four modules. The placement checker assigns a home to each qubit '
            'and proves that all three CNOTs have routes before the first Bell request. Follow the deliveries in the '
            '<a href="designs/ghz-link-repair/">joint Design</a> or '
            f'<a href="{ARCHIVE}" download>reproduce both machines</a>.</p>')
