"""Replay a small routed logical circuit with reference-entangled inputs and sampled Bell pairs."""
from __future__ import annotations

import cmath
import math

from ..gadget.logic.statevec import SparseState
from ..gadget.logic.tableau import Tableau
from .circuit import source_gates, validate_machine
from .factory import CYCLE_NS, SERIAL_FIXED_US, branches
from .protocol import remote_cnot


class CliffordReplay:
    """One persistent register plus a Bell reference for each data qubit."""

    def __init__(self, data_width, width):
        self.data_width = data_width
        self.width = width
        self.tab = Tableau(width + data_width, bell=[(q, width + q) for q in range(data_width)])
        self.gates = {"I": lambda q: None, "X": self.tab.x, "Y": self.tab.y, "Z": self.tab.z,
                      "H": self.tab.h, "S": self.tab.s, "S_DAG": self.tab.s_dag, "CX": self.tab.cx}
        self.assignment = self.reads = 0

    def local(self, name, wires):
        if name not in self.gates:
            raise ValueError("native tableau replay requires Clifford local gates")
        self.gates[name](*wires)

    def value(self, x, z):
        expr = self.tab.value(x, z)
        return None if expr is None else expr[0] ^ ((expr[1] & self.assignment).bit_count() % 2)

    def is_zero(self, q):
        return self.value(0, 1 << q) == 0

    def phase(self, q, turns):
        for _ in range(turns % 4):
            self.tab.s(q)

    def pulse(self, kind, q, t, turn, axis):
        if kind in ("P0", "P1"):
            const, var, fresh = self.tab.measure_pauli(0, 1 << q, record=False)
            if not fresh:
                raise ValueError("native CNOT readout was not uniformly random")
            if bool(const) != (kind == "P1"):
                self.assignment |= var
            self.reads += 1
        elif kind in ("R", "MS"):
            if kind == "MS":
                self.tab.cx(q, t)
            else:
                self.phase(q, -axis)
            self.tab.h(q)
            self.phase(q, turn)
            self.tab.h(q)
            if kind == "MS":
                self.tab.cx(q, t)
            else:
                self.phase(q, axis)
        else:
            self.local(kind, [q, t] if kind == "CX" else [q])

    def check_source(self, gates):
        for gate in reversed(gates):
            name = {"S": "S_DAG", "S_DAG": "S"}.get(gate["name"], gate["name"])
            self.local(name, gate["wires"])
        for q in range(self.data_width):
            mask = (1 << q) | (1 << (q + self.width))
            if self.value(mask, 0) != 0 or self.value(0, mask) != 0:
                raise ValueError(f"native composition disagrees with reference qubit {q}")


def input_gates(bundle):
    if bundle["machine"].get("routing") == "bridge":
        return source_gates(bundle["routing"]["source"])[1]
    return bundle["sourceGates"]


def check_inputs(bundle):
    if bundle.get("format") != "qccd.distributed-circuit.v1" or bundle.get("status") != "completed":
        raise ValueError("expected a completed distributed circuit")
    if "routing" in bundle or "routing" in bundle["machine"]:
        from .bridge import check_routing

        check_routing(bundle)
    width, gates = source_gates(bundle["source"])
    validate_machine(bundle["machine"], width, gates=gates)
    if gates != bundle["sourceGates"] or gates != [j["gate"] for j in bundle["jobs"]]:
        raise ValueError("scheduled gates differ from the source circuit")
    for j in bundle["jobs"]:
        if j["prep"] is None:
            continue
        trials = j["prep"]["attempts"]
        if not trials:
            raise ValueError("missing pair attempts")
        for i, attempt in enumerate(trials):
            cycles, signs, targets = (attempt[k] for k in ("cycles", "signs", "targets"))
            if (len(cycles) != 2 or not all(type(x) is int and x > 0 for x in cycles)
                    or len(signs) != 2 or not all(type(x) is int and x in (-1, 1) for x in signs)
                    or len(targets) != 2 or not all(type(x) is int and x in (0, 1) for x in targets)
                    or not dict(branches(tuple(signs))[0]).get(tuple(targets), 0)
                    or (targets == [1, 1]) != (i == len(trials) - 1)
                    or attempt["durationNs"] != round(sum(cycles) * CYCLE_NS) + SERIAL_FIXED_US * 1000):
                raise ValueError("invalid factory attempt, readout or calibrated duration")
        if j["negative"] != (trials[-1]["signs"][0] != trials[-1]["signs"][1]):
            raise ValueError("Bell phase does not match the accepted detector signs")
    return width


def local_gate(st, gate):
    q = gate["wires"][0]
    name = gate["name"]
    if name == "CX":
        st.cx(q, gate["wires"][1])
    elif name == "H":
        st.h(q)
    elif name in ("X", "Y"):
        st.x(q)
        if name == "Y":
            st.phase(q, -1)  # global phase is immaterial
    elif name != "I":
        angles = {"Z": math.pi, "S": math.pi/2, "S_DAG": -math.pi/2, "T": math.pi/4, "T_DAG": -math.pi/4}
        st.phase(q, cmath.exp(1j * angles[name]))


def remote_gate(st, job, anc):
    control, target = job["gate"]["wires"]
    signs = tuple(job["prep"]["attempts"][-1]["signs"])
    _, resource = branches(signs)
    st.amp = {b | (i << anc): a * r for b, a in st.amp.items() for i, r in enumerate(resource) if r}
    wires = {"A.data": control, "B.data": target, "A.net": anc, "B.net": anc + 1}
    bits = {"m1": job["m1"], "m2": job["m2"], "negative": job["negative"]}
    probability = 1.
    for op, wire, *args in remote_cnot("A", "B"):
        if op == "CX":
            st.cx(wires[wire], wires[args[0]])
        elif op == "X" or (op == "X_IF" and bits[args[0]]):
            st.x(wires[wire])
        elif op == "Z_IF" and bits[args[0]]:
            st.phase(wires[wire], -1)
        elif op == "H":
            st.h(wires[wire])
        elif op == "M":
            probability *= st.postselect(wires[wire], bits[args[0]])
    for q in (anc, anc + 1):
        st.reset(q)
    if not math.isclose(probability, .25, abs_tol=1e-10):
        raise ValueError(f"remote CNOT branch probability {probability}")


def simulate_output(bundle, *, reference=True):
    n = check_inputs(bundle)
    if n > 8:
        raise ValueError("small-state simulation supports at most eight data qubits")
    return _simulate(n, input_gates(bundle), bundle["jobs"], reference)


def _simulate(n, gates, jobs, reference):
    anc = 2*n if reference else n
    state, oracle = SparseState(anc + 2), SparseState(anc)
    if reference:
        for st in (state, oracle):
            for q in range(n):
                st.h(q)
                st.cx(q, q+n)
    for gate in gates:
        local_gate(oracle, gate)
    for job in sorted(jobs, key=lambda j: j["startNs"]):
        if job["prep"] is None:
            local_gate(state, job["gate"])
        else:
            remote_gate(state, job, anc)
    fidelity = abs(sum(x.conjugate() * state.amp.get(b, 0) for b, x in oracle.amp.items())) ** 2
    if not math.isclose(fidelity, 1., abs_tol=1e-10):
        raise ValueError(f"distributed output differs from source: fidelity={fidelity}")
    return fidelity, state


def simulate_process(bundle):
    """Compare the Choi states using the tensor factors common to both gate streams."""
    from .optical_cut import components

    width = check_inputs(bundle)
    gates, jobs = input_gates(bundle), bundle["jobs"]
    if width <= 8:
        return {"processFidelity": _simulate(width, gates, jobs, True)[0]}
    neighbors = [set() for _ in range(width)]
    # A relay used by two source components makes them one factor in the actual run.
    for stream in (gates, (job["gate"] for job in jobs)):
        for gate in stream:
            if gate["name"] == "CX":
                a, b = gate["wires"]
                neighbors[a].add(b)
                neighbors[b].add(a)
    groups = components(neighbors)
    largest = max(map(len, groups))
    if largest > 8:
        raise ValueError(f"statevector replay supports at most eight wires per interacting component, found {largest}")
    owner = {q: i for i, group in enumerate(groups) for q in group}
    local = {q: i for group in groups for i, q in enumerate(group)}
    sources = [[] for _ in groups]
    schedules = [[] for _ in groups]

    def remap(gate):
        return dict(gate, wires=[local[q] for q in gate["wires"]])

    for gate in gates:
        sources[owner[gate["wires"][0]]].append(remap(gate))
    for job in jobs:
        gate = job["gate"]
        schedules[owner[gate["wires"][0]]].append(dict(job, gate=remap(gate)))
    # The trace fixes every readout. Each component has its own maximally entangled
    # reference and the squared overlap of the product states is the product of overlaps.
    fidelity = math.prod(_simulate(len(group), src, ops, True)[0]
                         for group, src, ops in zip(groups, sources, schedules, strict=True))
    if not math.isclose(fidelity, 1., abs_tol=1e-10):
        raise ValueError(f"distributed output differs from source: fidelity={fidelity}")
    return dict(processFidelity=min(1., fidelity), statevectorComponents=len(groups), largestStatevectorComponent=largest)


def check_clifford(bundle, *, all_bell_signs=False):
    """Compare Choi stabilizers across every readout and, optionally, every Bell sign."""
    n = check_inputs(bundle)
    anc = 2*n
    tab = Tableau(anc + 2, bell=[(q, q+n) for q in range(n)])
    gates = {"I": lambda _: None, "X": tab.x, "Y": tab.y, "Z": tab.z, "H": tab.h,
             "S": tab.s, "S_DAG": tab.s_dag, "CX": tab.cx}
    sign_count = 0
    for job in sorted(bundle["jobs"], key=lambda j: j["startNs"]):
        name, qs = job["gate"]["name"], job["gate"]["wires"]
        if name not in gates:
            raise ValueError(f"{name} requires the non-Clifford simulation or the general Lean checker")
        if job["prep"] is None:
            gates[name](*qs)
            continue
        tab.h(anc)
        tab.cx(anc, anc+1)
        tab.x(anc+1)
        sign = tab.input_bit() if all_bell_signs else (job["negative"], 0)
        sign_count += 1
        tab.conditional_pauli(0, 1 << anc, *sign)
        wires = {"A.net": anc, "B.net": anc+1, "A.data": qs[0], "B.data": qs[1]}
        bits = {"negative": sign}
        for op, wire, *args in remote_cnot("A", "B"):
            if op in ("SEND", "RECEIVE"):
                continue
            q = wires[wire]
            if op == "CX":
                tab.cx(q, wires[args[0]])
            elif op == "M":
                const, var, fresh = tab.measure_pauli(0, 1 << q)
                if not fresh:
                    raise ValueError("remote measurement was not an independent uniform bit")
                bits[args[0]] = const, var
            elif op in ("X_IF", "Z_IF"):
                tab.conditional_pauli((1 << q) if op == "X_IF" else 0,
                                      (1 << q) if op == "Z_IF" else 0, *bits[args[0]])
            else:
                gates[op](q)
        tab.reset(anc)
        tab.reset(anc+1)
    # Undo the source, then every data/reference pair must be Phi+ independently of every bit.
    for g in reversed(input_gates(bundle)):
        gates[{"S": "S_DAG", "S_DAG": "S"}.get(g["name"], g["name"])](*g["wires"])
    for q in range(n):
        mask = (1 << q) | (1 << (q+n))
        if tab.value(mask, 0) != (0, 0) or tab.value(0, mask) != (0, 0):
            raise ValueError(f"source inversion failed for reference pair {q}")
    result = {"choiStabilizers": 2*n, "independentReadouts": len(tab.records)}
    if all_bell_signs:
        if len(tab.records) != 2 * sign_count:
            raise ValueError("missing independent gate readout in the signed Clifford replay")
        result.update(independentBellSigns=sign_count, signedBranches=1 << (sign_count + len(tab.records)))
    return result
