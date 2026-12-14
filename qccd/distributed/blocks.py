"""Reuse a checked two-data, two-network-ion CNOT at the calls of a distributed circuit."""
from __future__ import annotations

import json
from pathlib import Path
from zipfile import ZipFile

from .admission import BLOCKS, certify, checker_hash
from .circuit import compile_circuit
from .circuit_replay import CliffordReplay, check_inputs, input_gates
from .online import digest, replay_study

BLOCK_ARCHIVE = Path(__file__).resolve().parents[1] / "site/compiled/distributed/remote-cx-block.zip"


def block_run():
    machine = {"homes": [0, 1], "capacity": [1, 1], "slots": [1, 1],
               "links": [{"a": 0, "b": 1, "channel": 0}],
               "singleNs": 10000, "localCxNs": 550000, "remoteCxNs": 1602000}
    return compile_circuit('OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[2];\ncx q[0],q[1];\n', machine)


def outcome(sign, m1, m2):
    if any(type(bit) is not bool for bit in (sign, m1, m2)):
        raise ValueError("expected three Boolean block observations")
    return 4 * sign + 2 * m1 + m2


def load_blocks(path=BLOCK_ARCHIVE, *, compiler=None):
    """Bind the eight operator witnesses to the native controller, routing, and local targets."""
    with ZipFile(path) as z:
        run = json.loads(z.read("run.json"))
        version = json.loads(z.read("receipts.json"))["exact"]["qccdcert"]
        models = json.loads(z.read("exact-input.json"))["cases"]
    if (check_inputs(run) != 2 or run["sourceGates"] != [{"name": "CX", "wires": [0, 1]}]
            or run["jobs"][0]["prep"] is None):
        raise ValueError("the block interface requires one remote CNOT from data wire 0 to wire 1")
    _, rows = replay_study(path, run, compiler or version)
    codes = []
    for row, model in zip(rows, models, strict=True):
        b = row["bits"]
        if (outcome(b["pair/0"], b["m1/0"], b["m2/0"]) != len(codes) or model["width"] != 4
                or model["dataWidth"] != 2 or model["source"] != [
                    {"kind": "CX", "q": 0, "t": 1, "turn": 0, "axis": 0}]):
            raise ValueError("invalid interface or branch ordering for the remote CNOT")
        codes.append(model["native"])
    if len(codes) != 8:
        raise ValueError("the remote CNOT needs eight verified branches")
    return codes, version


def bind_calls(run):
    """Use the same stable start-time order as QCCDCert's byStart."""
    check_inputs(run)
    calls = []
    for i, job in sorted(enumerate(run["jobs"]), key=lambda item: item[1]["startNs"]):
        gate = job["gate"]
        call = {"job": i, "gate": gate["name"], "wires": gate["wires"]}
        if job["prep"] is not None:
            if gate["name"] != "CX" or len(set(gate["wires"])) != 2:
                raise ValueError("the remote block requires distinct control and target data ions")
            call["work"] = [[run["machine"]["homes"][q], s] for q, s in
                            zip(gate["wires"], job["prep"]["slots"], strict=True)]
        calls.append(call)
    return calls


def simulate_blocks(run, calls, codes):
    """Postselect real native Clifford pulses on a persistent data/reference/slot tableau."""
    n = len(run["machine"]["homes"])
    slots = sorted({tuple(slot) for c in calls for slot in c.get("work", [])})
    network = {slot: n + i for i, slot in enumerate(slots)}
    state = CliffordReplay(n, n + len(slots))
    returns = operations = 0
    branches = [0]*8

    for c in calls:
        if "work" not in c:
            state.local(c["gate"], c["wires"])
            continue
        job = run["jobs"][c["job"]]
        b = outcome(job["negative"], job["m1"], job["m2"])
        branches[b] += 1
        work = [network[tuple(slot)] for slot in c["work"]]
        wires = [*c["wires"], *work]
        if any(not state.is_zero(a) for a in work):
            raise ValueError("factory received a dirty work ion")
        for op in codes[b]:
            k, q, t = op["kind"], wires[op["q"]], wires[op["t"]]
            operations += 1
            state.pulse(k, q, t, op["turn"], op["axis"])
        if any(not state.is_zero(a) for a in work):
            raise ValueError("native CNOT left a dirty work ion")
        returns += len(work)
    state.check_source(input_gates(run))
    return {"referenceStabilizers": 2*n, "uniformReadouts": state.reads, "cleanReturns": returns,
            "distinctWorkIons": len(network), "nativeOperations": operations, "branchUses": branches}


def composition(run, library, *, cached=None, simulate=False):
    codes, compiler = library
    calls = bind_calls(run)
    witness = {"blocks": codes, "circuit": run, "calls": calls}
    receipt = certify(witness, checker=BLOCKS) if cached is None else cached
    if (receipt["run_sha256"] != digest(witness) or receipt["checker_sha256"] != checker_hash(BLOCKS, witness)
            or receipt["qccdcert"] != compiler or receipt["branches"] != 8
            or receipt["logicalSchedule"]["gates"] != len(calls)):
        raise ValueError("stale native composition certificate")
    result = {"format": "qccd.native-block-circuit.v1", "librarySha256": digest(codes),
              "calls": calls, "remoteCalls": sum("work" in c for c in calls), "receipt": receipt}
    if simulate:
        result["simulation"] = simulate_blocks(run, calls, codes)
    return result
