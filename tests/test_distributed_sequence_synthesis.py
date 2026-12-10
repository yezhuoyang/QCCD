from copy import deepcopy
import json
from pathlib import Path
from zipfile import ZipFile

import pytest
from qccd.cert.planner import Planner

from qccd.distributed.admission import (
    LAYOUT_NETWORK, REGISTER_RETURN, ROUTED_SEQUENCE, SOURCE_LOWERING, SYNTHESIZED_MACHINE, certify, run_bytes, verification_session,
)
from qccd.distributed.circuit import check_source_lowering, gates_qasm, source_gates
from qccd.distributed.sequence_synthesis import (
    block_windows, candidate_libraries, check_synthesis, cover_members, repeating_prefix, route_before_partition,
)


EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "distributed"


def test_published_joint_return_reuses_a_closed_packet_program_in_both_rounds():
    from io import BytesIO
    from qccd.distributed.native_sequence import placements
    from qccd.site.distributed_sequence import ASSETS, JOINT_REPAIR, JOINT_RETURN

    with ZipFile(ASSETS / f"{JOINT_REPAIR}.zip") as archive:
        request = json.loads(archive.read("sequence.json"))
        receipt = json.loads(archive.read("receipt.json"))
        with ZipFile(BytesIO(archive.read("controllers/1.zip"))) as controller:
            bank = json.loads(controller.read("bank.json"))
    assert request["source"] == (EXAMPLES / f"{JOINT_RETURN}.qasm").read_text()
    assert request["synthesis"]["machine"] == json.loads((EXAMPLES / "joint-shuttles.machine.json").read_bytes())
    assert request["order"] == [1, 1] and receipt["signedBranches"] == 64
    assert receipt["registerReturn"]["signedPrograms"] == 8
    direct, returned = receipt["libraryWorstNs"]
    assert returned < direct and receipt["worstBlockSumNs"] == 2 * returned
    for arm in request["banks"][1]:
        start, end = placements(arm)
        assert start == end == ((0, 2, 6), (0, 2))
        chain = arm["endpoints"][0]["execution"]
        packets = [i["transport"]["moves"] for i in chain["instructions"] if "transport" in i]
        assert len(packets) == 10 and sum(len(packet) > 1 for packet in packets) == 6
    assert all(t["routingSearch"]["receipt"]["nativeMinimum"].endswith(".native_minimum")
               for t in bank["pool"].values())


def test_shuttle_comparison_selects_the_fastest_joinable_pair_of_signed_controllers():
    from qccd.distributed.native_sequence import placements, sample_clock
    from qccd.distributed.sequence_design import shuttle_choices
    from qccd.site.distributed_sequence import ASSETS, JOINT_REPAIR, JOINT_RETURN

    def load(slug):
        with ZipFile(ASSETS / f"{slug}.zip") as archive:
            return json.loads(archive.read("sequence.json")), json.loads(archive.read("receipt.json"))

    request, receipt = load(JOINT_RETURN)
    earlier, baseline = load(JOINT_REPAIR)
    assert request["source"] == earlier["source"]
    assert request["synthesis"]["machine"] == earlier["synthesis"]["machine"]
    choices = shuttle_choices(request, receipt)
    assert {c["strategy"] for c in choices} == {"Stage search with recovery", "Whole itinerary", "Return to entry"}
    assert all(c["source"] == 1 for c in choices)
    assert all(len(bank) == 8 for bank in request["banks"]) and receipt["signedBranches"] == 64
    interfaces = [{placements(arm) for arm in bank} for bank in request["banks"]]
    costs = receipt["libraryWorstNs"]
    joined = {(i, j): costs[i] + costs[j] for i, left in enumerate(interfaces) for j, right in enumerate(interfaces)
              if all(end == start for _, end in left for start, _ in right)}
    assert joined[tuple(request["order"])] == min(joined.values()) == receipt["worstBlockSumNs"]
    assert min(joined.values()) <= baseline["worstBlockSumNs"]
    sample, old = (sample_clock(q, r, 17) for q, r in ((request, receipt), (earlier, baseline)))
    assert (sample["outcomes"], sample["serviceNs"]) == (old["outcomes"], old["serviceNs"])


@verification_session()
def test_shortest_return_and_blocked_return_on_the_installed_racetrack():
    archive = EXAMPLES.parents[1] / "qccd/site/compiled/distributed/fanout-independent.zip"
    with ZipFile(archive) as z:
        run = json.loads(z.read("sequence.json"))
    ep = run["banks"][0][0]["endpoints"][0]
    device = ep["hardware"]["device"]
    planner = Planner(dict(device=device), [])
    reset = next(dict(i["pump"]) for i in ep["execution"]["instructions"] if "pump" in i)
    del reset["calibration"]
    query = dict(device=device, source=dict(qubits=3, bits=2, code=[dict(reset=reset)]),
                 start=[0, 4, 6], goal=[2, 4, 6], parked=[1, 2], noRest=[])
    proof = certify(query, checker=REGISTER_RETURN)
    assert proof["status"] == "routed" and proof["theorem"].endswith(".route")
    pos = query["start"].copy()
    assert len(proof["moves"]) == 2
    for move in proof["moves"]:
        ion, path = move["ion"], move["path"]
        assert ion == 0 and planner.legal(pos, ion, path)
        pos[ion] = planner.paths[path]["dst"]
    assert pos == query["goal"]
    # S5 lies between two reserved ports; the resident has no route to it.
    assert certify(dict(query, goal=[5, 4, 6]), checker=REGISTER_RETURN)["status"] == "unreachable"
    with pytest.raises(ValueError, match="parked work ion"):
        certify(dict(query, goal=[2, 5, 6]), checker=REGISTER_RETURN)
    with pytest.raises(ValueError, match="away from their entry traps"):
        certify(dict(banks=[run["banks"][0]]), checker=REGISTER_RETURN)

    # A whole-itinerary search can bring two data ions together before a gate
    # and separate them again before the final reset, with no synthetic pulses.
    native = next(i["pulse"] for i in ep["execution"]["instructions"] if
                  "pulse" in i and "ms" in i["pulse"]["operation"]["pulse"])
    pulse = dict(pulse=dict(operation=native["operation"], guarded=native["guarded"]))
    problem = dict(device=device, initial=[2, 3, 6], noRest=[], trips=[], waypoints=[],
                   source=dict(qubits=3, bits=2, code=[pulse, dict(reset=reset)]))
    full = certify(dict(itinerary=problem), checker=REGISTER_RETURN)
    assert full["status"] == "routed" and sum(map(len, full["transports"])) == 2
    problem["source"]["code"].pop()
    assert certify(dict(itinerary=problem), checker=REGISTER_RETURN)["status"] == "unreachable"


def test_return_variants_are_bound_to_the_original_circuit_and_bank_indices():
    source = (EXAMPLES / "fanout-repeat.qasm").read_text()
    machine = json.loads((EXAMPLES / "fanout-independent.machine.json").read_bytes())
    library, = candidate_libraries(source, machine, 8, 2)
    req = dict(source=source, synthesis=dict(machine=machine, blockLimit=8, seed=2, returnBlocks=[0, 2]))
    installed = library + [library[0], library[2]]
    check_synthesis(req, run_bytes(machine), installed)
    for indices in ([2, 0], [0, 0], [-1, 2], [True, 2], [0, len(library)], [0, 1]):
        req["synthesis"]["returnBlocks"] = indices
        with pytest.raises(ValueError):
            check_synthesis(req, run_bytes(machine), installed)


def test_joint_portfolio_drops_only_the_unavailable_feedback_program(tmp_path, monkeypatch):
    from qccd.distributed import sequence_synthesis as synthesis
    from qccd.distributed.dispatch_order import UnavailableOutcome

    source = (EXAMPLES / "repeat-joint-shuttles.qasm").read_text()
    machine = json.loads((EXAMPLES / "joint-shuttles.machine.json").read_bytes())
    library, = candidate_libraries(source, machine, 8, 2, repeat_unit=True)
    settings = dict(machine=machine, seed=2, blockLimit=8, repeatUnit=True)
    attempts = []

    def compile_portfolio(text, paths, path, limit, *, synthesis, **_):
        attempts.append([p.name for p in paths])
        check_synthesis(dict(source=text, synthesis=synthesis), run_bytes(machine), library * len(paths))
        if len(paths) == 3:
            exc = UnavailableOutcome("pulse before detector readout", [])
            exc.block_index = 0
            raise exc
        assert synthesis["sourceBlocks"] == [] and synthesis["itineraryBlocks"] == synthesis["returnBlocks"] == [0]
        return synthesis

    monkeypatch.setattr(synthesis, "write_bank", lambda *args, **kwargs: None)
    monkeypatch.setattr(synthesis, "_compile_sequence", compile_portfolio)
    result = synthesis.link_library(source, library, tmp_path/"result.zip", 8, settings, None, {}, {}, 5_000_000)
    assert attempts == [["bank-0.zip", "bank-1.zip", "bank-2.zip"], ["bank-1.zip", "bank-2.zip"]]
    for label, indices in (("sourceBlocks", None), ("itineraryBlocks", [True]), ("returnBlocks", [2])):
        bad = dict(source=source, synthesis=dict(result, **{label: indices}))
        with pytest.raises(ValueError):
            check_synthesis(bad, run_bytes(machine), library * 2)


def test_compiler_recognizes_only_exact_repeated_gate_groups_with_identical_operands():
    from itertools import product

    for size in range(10):
        for word in product(range(2), repeat=size):
            brute = next((k for k in range(1, size) if size % k == 0 and word == word[:k] * (size//k)), None)
            assert repeating_prefix(word) == brute
    source = (EXAMPLES / "fanout-repeat.qasm").read_text()
    machine = json.loads((EXAMPLES / "fanout-independent.machine.json").read_bytes())
    motif, = candidate_libraries(source, machine, 64, 2, repeat_unit=True)
    assert len(motif) == 1 and source_gates(source)[1] == 2 * source_gates(motif[0]["source"])[1]
    assert motif in candidate_libraries(source, machine, 64, 2)
    with pytest.raises(ValueError, match="no repeated unit"):
        candidate_libraries(source.replace("q[1]", "q[2]", 1), machine, 64, 2, repeat_unit=True)
    with pytest.raises(ValueError, match="block limit"):
        candidate_libraries(source, machine, 8, 2, repeat_unit=True)


def test_small_blocks_span_an_added_relay_and_bind_the_route():
    machine = json.loads((EXAMPLES / "phase-ghz3.machine.json").read_bytes())
    machine.update(routing="bridge", homes=[0, 2])
    source = gates_qasm(2, [dict(name="CX", wires=[0, 1])])
    routed, placed, evidence = route_before_partition(source, machine)
    assert placed["homes"] == [0, 2, 1] and machine["homes"] == [0, 2]
    assert evidence["routing"] == {"source": source, "cxSpans": [4]}
    library, = candidate_libraries(routed, placed, 8, 2)
    assert len(library) == 2
    packet = dict(source=source, routedProgram=evidence, synthesis=dict(machine=machine, blockLimit=8, seed=2))
    check_synthesis(packet, run_bytes(machine), library)
    forged = deepcopy(packet)
    forged["routedProgram"]["routing"]["cxSpans"] = [2]
    with pytest.raises(ValueError, match="routed block stream"):
        check_synthesis(forged, run_bytes(machine), library)


@verification_session()
def test_lean_rejects_wrong_relay_or_substituted_original_before_linking():
    original = gates_qasm(3, [dict(name="CX", wires=[0, 1])])
    wrong = gates_qasm(3, [dict(name="CX", wires=[2, 1])])
    route = dict(source=wrong, routing=dict(source=original, cxSpans=[1]))
    with pytest.raises(ValueError, match="relay CNOT segment changes the source map"):
        certify(dict(source=original, routedProgram=route), checker=ROUTED_SEQUENCE)
    with pytest.raises(ValueError, match="belongs to another input circuit"):
        certify(dict(source=wrong, routedProgram=route), checker=ROUTED_SEQUENCE)


def test_cz_and_swap_lower_with_source_register_order():
    source = ('OPENQASM 2.0; include "qelib1.inc"; qreg leftreg[1]; qreg rightreg[2]; '
              'cz rightreg[1],leftreg[0]; swap leftreg[0],rightreg[0];')
    width, gates = source_gates(source)
    assert width == 3
    assert [(g["name"], g["wires"]) for g in gates] == [
        ("H", [0]), ("CX", [2, 0]), ("H", [0]), ("CX", [0, 1]), ("CX", [1, 0]), ("CX", [0, 1])]


@verification_session()
def test_source_lowering_checks_original_qelib_before_synthesis():
    source = 'OPENQASM 2.0; include "qelib1.inc"; qreg q[2]; cz q[1],q[0]; swap q[0],q[1];'
    assert check_source_lowering(source)["gates"] == 6
    width, gates = source_gates(source)
    gates[1]["wires"].reverse()
    with pytest.raises(ValueError, match="differs from the parsed input"):
        certify(dict(source=source, expanded=gates_qasm(width, gates)), checker=SOURCE_LOWERING)
    with pytest.raises(ValueError, match="duplicate declaration"):
        check_source_lowering(source.replace("q[", "x["))


def test_window_search_covers_local_runs_and_respects_the_signed_program_limit():
    source = (EXAMPLES / "alternating-remote-phase.qasm").read_text()
    _, gates = source_gates(source)
    for limit in (8, 64, 512):
        windows = list(block_windows(gates, [0,1], limit))
        assert len(windows) == len(set(windows))
        assert all(1 <= 8**sum(g["name"] == "CX" for g in gates[a:b]) <= limit for a,b in windows)
        viable = cover_members([(a,b,(a,b)) for a,b in windows], len(gates))
        assert any(a == 0 for a,b in viable) and any(b == len(gates) for a,b in viable)
    assert cover_members([(0, 2, "usable"), (2, 4, "end"), (1, 4, "unreachable"), (0, 3, "dead")], 4) == {
        "usable", "end"}
    with pytest.raises(ValueError, match="at least 8"):
        list(block_windows(gates, [0,1], 7))


def test_source_to_machine_synthesis_reuses_words_and_binds_the_actual_seed():
    source = (EXAMPLES / "alternating-remote-phase.qasm").read_text()
    design = json.loads((EXAMPLES / "feedback-chain-racetrack.machine.json").read_bytes())
    library, = candidate_libraries(source, design, 8, 2)
    words = [r["source"] for r in library]
    assert len(words) == len(set(words)) == 8
    assert all(r["machine"] == design for r in library)
    req = dict(source=source, synthesis=dict(machine=design, blockLimit=8, seed=2))
    check_synthesis(req, run_bytes(design), library)
    with pytest.raises(ValueError, match="archived machine"):
        check_synthesis(req, run_bytes(dict(design, slots=[1,1])), library)
    forged = deepcopy(library)
    forged[0]["jobs"][0]["endNs"] += 1
    with pytest.raises(ValueError, match="installed blocks"):
        check_synthesis(req, run_bytes(design), forged)


def test_disjoint_remote_gates_can_share_a_native_block_or_a_persistent_register():
    source = (EXAMPLES / "feedback-parallel.qasm").read_text()
    design = json.loads((EXAMPLES / "feedback-parallel.machine.json").read_bytes())
    library, persistent = candidate_libraries(source, design, 64, 2)
    assert len(library) == 1
    assert [j["prep"]["slots"] for j in library[0]["jobs"] if j["prep"]] == [[0,0],[0,0]]
    assert len(persistent) > len(library)
    split, = candidate_libraries(source, design, 8, 2)
    from qccd.distributed.continuous import projections

    assert len(split) == 2
    for run in split:
        assert run["machine"]["reservedWorkPorts"] == [[0], [0], [0], [0]]
        modules = projections(run)
        assert set(modules) == {0, 1, 2, 3}
        for owner, mod in modules.items():
            assert mod["residents"] == [owner] and mod["ions"] == {0: 1}
            if not mod["statements"]:
                assert mod["source"].splitlines()[-2:] == ["qreg q[2];", "creg c[1];"]
    assert "reservedWorkPorts" not in design


@verification_session()
def test_route_checker_binds_an_idle_work_ion_to_its_port():
    archive = EXAMPLES.parents[1] / "qccd/site/compiled/distributed/phase-ghz3.zip"
    with ZipFile(archive) as saved:
        request = json.loads(saved.read("sequence.json"))
    case = request["banks"][request["order"][0]][0]
    active = {case["circuit"]["machine"]["homes"][q] for job in case["circuit"]["jobs"]
              if job["prep"] for q in job["gate"]["wires"]}
    idle = next(ep for ep in case["endpoints"] if ep["hardware"]["module"] not in active)
    assert certify(case, checker=LAYOUT_NETWORK)["cases"][0]["roundTrips"] == 2
    idle["execution"]["initial"][1] = idle["execution"]["initial"][0]
    with pytest.raises(ValueError, match="assigned physical port"):
        certify(case, checker=LAYOUT_NETWORK)


@verification_session()
def test_lean_binds_every_branch_to_fixed_or_inferred_machine_fields():
    machine = json.loads((EXAMPLES / "feedback-junction-ring.machine.json").read_bytes())
    source = gates_qasm(2,[dict(name="CX",wires=[0,1])])
    def packet(user, arms):
        return dict(source=source,synthesis=dict(machine=user),banks=[[dict(circuit=dict(machine=a)) for a in arms]])
    assert certify(packet(machine,[machine]*2),checker=SYNTHESIZED_MACHINE)["fixedHomes"]
    inferred = {k:v for k,v in machine.items() if k!="homes"}
    assert not certify(packet(inferred,[machine]),checker=SYNTHESIZED_MACHINE)["fixedHomes"]
    for field,value in (("homes",[1,0]),("factoryLanes",[[0,0],[0]]),("slots",[1,1]),
                        ("links",[]),("factoryPortPolicy","ordered")):
        with pytest.raises(ValueError,match="differs from the requested machine"):
            certify(packet(machine,[dict(machine,**{field:value})]),checker=SYNTHESIZED_MACHINE)
    with pytest.raises(ValueError,match="changes across native arms"):
        certify(packet(machine,[machine,dict(machine,slots=[0,0])]),checker=SYNTHESIZED_MACHINE)
    reserved = dict(machine, reservedWorkPorts=[[1], [0]])
    library, = candidate_libraries(source, reserved, 8, 2)
    block, = library
    assert [job["prep"]["slots"] for job in block["jobs"] if job["prep"]] == [[1, 0]]
    assert certify(packet(machine,[reserved]),checker=SYNTHESIZED_MACHINE)["fixedHomes"]
    with pytest.raises(ValueError,match="differs from the requested machine"):
        certify(packet(reserved,[dict(machine,reservedWorkPorts=[[0], [0]])]),checker=SYNTHESIZED_MACHINE)
    with pytest.raises(ValueError,match="distinct installed ports"):
        certify(packet(machine,[dict(machine,reservedWorkPorts=[[2], [0]])]),checker=SYNTHESIZED_MACHINE)

def test_published_parallel_controller_is_bound_to_the_downloadable_machine():
    import hashlib
    from io import BytesIO
    from zipfile import ZipFile
    from qccd.site.distributed_sequence import ASSETS, PARALLEL

    with ZipFile(ASSETS / f"{PARALLEL}.zip") as archive:
        request = json.loads(archive.read("sequence.json"))
        receipt = json.loads(archive.read("receipt.json"))
        machine = archive.read("machine.json")
        assert request["source"] == archive.read("input.qasm").decode()
        installed = []
        for i in range(len(request["banks"])):
            with ZipFile(BytesIO(archive.read(f"controllers/{i}.zip"))) as bank:
                installed.append(json.loads(bank.read("bank.json"))["run"])
    check_synthesis(request, machine, installed)
    digest = hashlib.sha256(run_bytes(request)).hexdigest()
    assert receipt["machineBinding"]["run_sha256"] == receipt["run_sha256"] == digest
    assert receipt["machineBinding"]["arms"] == receipt["signedBranches"] == 64
    assert receipt["blocks"] == 1 and receipt["remoteCalls"] == 2


def test_published_return_controllers_restore_the_same_s2_machine_for_every_signed_arm():
    from hashlib import sha256
    from qccd.distributed.native_sequence import placements
    from qccd.site.distributed_sequence import ASSETS, FANOUT_RETURN, FANOUT_RETURN_PARALLEL

    machine = json.loads((EXAMPLES / "fanout-independent.machine.json").read_bytes())
    source = (EXAMPLES / "fanout-repeat.qasm").read_text()
    costs = []
    for slug, blocks in ((FANOUT_RETURN, 4), (FANOUT_RETURN_PARALLEL, 2)):
        with ZipFile(ASSETS / f"{slug}.zip") as archive:
            req = json.loads(archive.read("sequence.json"))
            receipt = json.loads(archive.read("receipt.json"))
            assert json.loads(archive.read("machine.json")) == req["synthesis"]["machine"] == machine
            assert archive.read("input.qasm").decode() == req["source"] == source
        assert sha256(run_bytes(req)).hexdigest() == receipt["run_sha256"]
        assert receipt["signedBranches"] == 4096 and len(req["order"]) == blocks
        first_return = len(req["banks"]) - len(req["synthesis"]["returnBlocks"])
        assert req["order"][-1] < first_return and all(k >= first_return for k in req["order"][:-1])
        restored = req["banks"][first_return:]
        assert receipt["registerReturn"]["signedPrograms"] == sum(map(len, restored))
        for bank in restored:
            for row in bank:
                start, end = placements(row)
                assert start == end and start[0] == (2, 4, 6)
        costs.append(receipt["worstBlockSumNs"])
    assert costs[1] < costs[0]
