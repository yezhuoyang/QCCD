import json
from copy import deepcopy
from pathlib import Path

import pytest

from qccd.distributed.admission import REGISTER_FAMILIES, REGISTER_LIBRARIES, certify, verification_session
from qccd.distributed.circuit import compile_circuit, source_gates
from qccd.distributed.sequence_synthesis import check_native_registers, plan_native_registers


EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "distributed"


@pytest.fixture(scope="module")
def plan():
    machine = json.loads((EXAMPLES / "fanout-independent.machine.json").read_bytes())
    del machine["reservedWorkPorts"]
    return plan_native_registers((EXAMPLES / "factory-fanout.qasm").read_text(), machine)


def partitions(source, programs):
    _, gates = source_gates(source)
    words = []
    for program in programs:
        homes = program["machine"]["homes"]
        used = frozenset((homes[q], port) for job in program["jobs"] if job["prep"]
                         for q, port in zip(job["gate"]["wires"], job["prep"]["slots"], strict=True))
        words.append((source_gates(program["source"])[1], used))

    def visit(offset, used, ids):
        if offset == len(gates):
            yield used, ids
        for k, (word, ports) in enumerate(words):
            if word and gates[offset:offset + len(word)] == word:
                yield from visit(offset + len(word), used | ports, ids | {k})
    paths = list(visit(0, frozenset(), set()))
    return {allowed: {k for used, ids in paths if used <= allowed for k in ids} for allowed, _ in paths}


@verification_session()
def test_every_complete_fanout_cover_has_its_actual_reservation(plan):
    witness, = plan["registerWitnesses"]
    packet = witness["input"]
    assert plan["windowSearch"]["intervals"] == 6
    assert [(row["reservedWorkPorts"], row["programs"]) for row in plan["libraries"]
            if row["reservedWorkPorts"]] == [([[0, 2], [0], [0]], 6), ([[0], [0], [0]], 4)]
    prelude, body = packet["source"].split("h q[0];", 1)
    for source in (packet["source"], packet["source"] + "h q[0];" + body, prelude, prelude + "x q[2];"):
        report = certify(dict(packet, source=source), checker=REGISTER_LIBRARIES)
        if source == packet["source"]:
            assert report == witness["receipt"]
        assert {frozenset(map(tuple, row)): set(ids) for row, ids in zip(
            report["reservations"], report["members"], strict=True)} == partitions(source, packet["programs"])


@verification_session()
def test_matching_local_blocks_need_a_complete_cover_on_both_sides(plan):
    machine = plan["machine"]
    header = 'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[3];\n'

    def local(gates):
        return header + "".join(f"{gate} q[0];\n" for gate in gates)

    source = local("hxst")
    programs = [compile_circuit(local(word), machine, seed=2) for word in ("hxst", "hxst", "h", "x", "t", "xs", "st")]
    # X fits the empty work register. Before the ST block is admitted it strands the remaining S.
    for count, expected in ((6, [0, 1, 2, 4, 5]), (7, list(range(7)))):
        packet = dict(source=source, machine=programs[0]["machine"], programs=programs[:count])
        proof = certify(packet, checker=REGISTER_LIBRARIES)
        assert proof["reservations"] == [[]] and proof["members"] == [expected]
        assert proof["libraryTheorem"].endswith(".programs_exact")


@verification_session()
def test_register_checker_rejects_port_or_machine_substitution(plan):
    packet = deepcopy(plan["registerWitnesses"][0]["input"])
    program = next(p for p in packet["programs"] if any(j["prep"] for j in p["jobs"]))
    job = next(j for j in program["jobs"] if j["prep"])
    job["prep"]["slots"][0] = 99
    with pytest.raises(ValueError, match="invalid circuit schedule"):
        certify(packet, checker=REGISTER_FAMILIES)
    packet = deepcopy(plan["registerWitnesses"][0]["input"])
    packet["machine"] = dict(packet["machine"], singleNs=packet["machine"]["singleNs"] + 1)
    with pytest.raises(ValueError, match="different machines"):
        certify(packet, checker=REGISTER_LIBRARIES)


@verification_session()
def test_empty_source_needs_no_factory_port_and_plan_replay_binds_every_reservation(plan):
    source = plan["source"].partition("h q[0];")[0]
    empty = plan_native_registers(source, plan["machine"])
    assert empty["windowSearch"]["registerFamilies"][0]["reservations"] == [[]]
    uncovered = plan_native_registers(source + "cx q[0],q[1];", plan["machine"], limit=7)
    assert uncovered["libraries"] == []
    assert uncovered["windowSearch"]["registerFamilies"][0]["reservations"] == []
    assert uncovered["localBlockPlacement"]["status"] == "requires-remote"
    legacy = {key: value for key, value in uncovered.items() if key != "localBlockPlacement"}
    assert check_native_registers(legacy, uncovered["source"], plan["machine"])["libraries"] == []
    incomplete = deepcopy(plan)
    incomplete["windowSearch"]["registerFamilies"][0]["reservations"].pop()
    with pytest.raises(ValueError, match="regenerated source windows"):
        check_native_registers(incomplete, plan["source"], plan["machine"])
