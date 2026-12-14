"""Compile a source CNOT into a two-endpoint protocol and sample its heralds."""
from __future__ import annotations

import random

from ..qec.qasm import parse_qasm
from .factory import sample_attempt

FORMAT = "qccd.remote-cx.v1"
ARCH = "grid2x3"


def operands(source: str) -> tuple[str, str]:
    circuit = parse_qasm(source)
    if circuit.n_qubits != 2 or len(circuit.ops) != 1 or circuit.ops[0].name != "CX":
        raise ValueError("this demo accepts one CNOT on two declared qubits")
    control, target = circuit.ops[0].qubits
    return ("A", "B")[control], ("A", "B")[target]


def lower(source: str) -> list[list[str]]:
    return remote_cnot(*operands(source))


def remote_cnot(control: str, target: str) -> list[list[str]]:
    a, b = control + ".net", target + ".net"
    return [
        ["X", b], ["Z_IF", a, "negative"],  # Psi± to Phi+
        ["CX", control + ".data", a], ["M", a, "m1"],
        ["SEND", control, target, "m1"], ["RECEIVE", target, "m1"],
        ["X_IF", b, "m1"], ["CX", b, target + ".data"],
        ["H", b], ["M", b, "m2"],
        ["SEND", target, control, "m2"], ["RECEIVE", control, "m2"],
        ["Z_IF", control + ".data", "m2"],
    ]


def simulate(source: str, seed: int, limit: int) -> dict:
    program = lower(source)
    if type(limit) is not int or limit < 1:
        raise ValueError("attempt limit must be a positive integer")
    rng = random.Random(seed)
    attempts = []
    consumer = None
    for number in range(1, limit + 1):
        attempt = sample_attempt(rng)
        attempts.append(attempt)
        if attempt["targets"] == [1, 1]:
            # Both consumer measurements are uniform for any data input. The
            # independent replay checks this and evaluates each possible branch.
            consumer = {"pair": number, "bits": [rng.randrange(2), rng.randrange(2)]}
            break
    return {"format": FORMAT, "modules": {"A": ARCH, "B": ARCH}, "source": source,
            "program": program, "seed": seed, "attempt_limit": limit,
            "attempts": attempts, "consumer": consumer}
