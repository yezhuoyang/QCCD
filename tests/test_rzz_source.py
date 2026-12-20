"""`rzz(angle)` as a SOURCE gate, by any angle, and the semantic route that checks it at every size.

A Trotter step's coupling and the small rotation of a state injection are exp(-i angle/2 Z(x)Z)
by an angle that is no quarter turn.  Every router reads it (`qccd.compile.c2lr_router.parse_qasm`),
plays it where it plays a CX, and lowers it to ONE entangling pulse by that angle (`pulses`).

What it compiled to is then held to the source circuit by `Compiler/bridge/check_cert.py`:
by the exact unitary when the circuit is small, and at every size by `rotation_route` -- the
Clifford part as a stabilizer tableau, each rotation by its axis, sign, angle and place.  These
tests hold the two routes to each other on the same programmes, and hold the route to refusing
every wrong programme made here: an angle, a sign, an axis, a partner, an order.
"""
from __future__ import annotations

import copy
import importlib.util
import json
import math
import random
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from qccd.api import Machine  # noqa: E402
from qccd.arch import Architecture, cyclone, wise  # noqa: E402
from qccd.compile import c2lr_router, conveyor_router, cyclone_router, helios_router, wise_router  # noqa: E402
from qccd.compile.c2lr_router import GATES_2Q, ROTATIONS_2Q, Refused, SourceOp, parse_qasm, pulses  # noqa: E402
from qccd.ir import gate_sets  # noqa: E402
from qccd.ir.tsir import TSIR  # noqa: E402

PI = math.pi
BRIDGE = ROOT / "Compiler" / "bridge"
SETS = ("ms", "rzz")
HEAD = 'OPENQASM 2.0;\ninclude "qelib1.inc";\n'

#: four data qubits and two ancillas: an X check and a Z check with two rotations by small angles
#: in them, one the other way round, and a readout.  Every two-qubit gate is between a data
#: qubit and an ancilla, which is what the ring and conveyor routers play.
CHECKS = (HEAD + 'qreg q[6];\ncreg c[2];\nh q[4];\ncx q[4],q[0];\ncx q[0],q[5];\nrzz(0.0123) q[4],q[1];\n'
          'rzz(-0.3621) q[1],q[5];\ncx q[4],q[2];\ncx q[3],q[5];\nh q[4];\n'
          'measure q[4] -> c[0];\nmeasure q[5] -> c[1];\n')
#: three qubits, any pair: two rotations that do not commute with the gates between them
FREE = (HEAD + 'qreg q[3];\ncreg c[3];\nh q[0];\nrzz(0.25) q[0],q[1];\nh q[1];\nrzz(-0.07) q[1],q[2];\n'
        'cx q[0],q[2];\nrzz(1.9) q[0],q[2];\nmeasure q -> c;\n')


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"rzz_source_{name}", BRIDGE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def U():
    return _load("unitary")


@pytest.fixture(scope="module")
def cc():
    return _load("check_cert")


# ------------------------------------------------------------------ reading and lowering


def test_rzz_is_read_with_its_angle_and_refused_without():
    n, ops = parse_qasm(HEAD + 'qreg q[3];\nrzz(0.0123) q[0],q[2];\nrzz(-1.5e-1) q[2], q[1];\ncx q[0],q[1];\n')
    assert n == 3
    assert [(o.name, o.qubits, o.params) for o in ops] == [("rzz", (0, 2), (0.0123,)), ("rzz", (2, 1), (-0.15,)),
                                                          ("cx", (0, 1), ())]
    assert ops[0].to_json() == {"i": 0, "name": "rzz", "qubits": [0, 2], "params": [0.0123], "line": 4}
    assert set(ROTATIONS_2Q) <= set(GATES_2Q)
    for bad, why in (("rzz q[0],q[1];", "written with its angle"), ("rzz(pi/4) q[0],q[1];", "parameterised gate"),
                     ("rzz(0.1) q[0],q[0];", "two distinct qubits"), ("rzz(0.1) q;", "two distinct qubits"),
                     ("rzz(0.1) q[0];", "two distinct qubits"), ("rxx(0.1) q[0],q[1];", "parameterised gate")):
        with pytest.raises(Refused, match=why):
            parse_qasm(HEAD + "qreg q[3];\n" + bad)


@pytest.mark.parametrize("gate_set", SETS)
@pytest.mark.parametrize("angle", (0.0123, -0.3621, PI / 2, -PI, 2.5, 7.0))
def test_the_pulses_of_rzz_are_the_rotation_by_its_angle(U, gate_set, angle):
    """One entangling pulse by the angle, no frame change, and no phase left over: the pulses
    multiply out to exp(-i angle/2 Z(x)Z) itself.  Either operand order is the same gate."""
    for qs in ((0, 1), (1, 0)):
        seq = pulses(SourceOp(0, "rzz", qs, 1, (), (angle,)), {0: "a", 1: "b"}, gate_set)
        M = np.eye(4, dtype=complex)
        for gate, operands, params in seq:
            m = {"R": U.r_pulse, "VZ": U.vz, **U.ENTANGLING}[gate](*params)
            M = U.apply_gate(M, m, [{"a": 0, "b": 1}[x] for x in operands], 2)
        assert np.allclose(M, U.gate_matrix("rzz", [angle])[0])
        entangling = [(g, p) for g, _, p in seq if g in gate_sets.ENTANGLERS]
        assert entangling == [(gate_sets.ENTANGLER[gate_set], (angle,))]
        assert {g for g, _, _ in seq} <= set(gate_sets.NATIVE[gate_set]) - {"VZ"}
    assert len(seq) == (1 if gate_set == "rzz" else 5)


# ------------------------------------------------------------------ every router


def _phys(v: str) -> dict:
    return json.loads((ROOT / "qccd" / "workspace" / "physics" / f"qccd-physics@{v}.json").read_text(encoding="utf-8"))


def _on_helios_physics(doc: dict, family) -> dict:
    """The machine under the Helios nominal physics (qccd-physics@3), as its family reads the primitives."""
    ph = _phys("3")
    doc.update(primitives=family(ph["primitives"]), heating=ph["heating"], species=ph["species"], budget=ph["budget"])
    return doc


def _compile(router: str, gate_set: str):
    """(source text, programme, certificate, device) of the small circuit on `router`."""
    if router == "conveyor":
        from qccd.arch.sandwich import conveyor_sandwich
        arch = conveyor_sandwich(4, layers=2).arch
        return (CHECKS, *conveyor_router.compile_conveyor(CHECKS, arch, 4, name="checks", gate_set=gate_set), arch)
    if router == "cyclone":
        arch = Architecture.from_json(_on_helios_physics(cyclone.device_doc(4, 3, name="cyclone4_n3"),
                                                         lambda prims: cyclone.primitives(prims, 3)))
        return (CHECKS, *cyclone_router.compile_cyclone(CHECKS, arch, 4, gate_set=gate_set), arch)
    if router == "c2lr":
        arch = Machine.c2lr_grid(3, 3, species="Yb-Ba").arch
        return (FREE, *c2lr_router.compile_c2lr(FREE, arch, gate_set=gate_set), arch)
    if router == "wise":
        arch = Architecture.from_json(_on_helios_physics(wise.device_doc(3, 2, 2, name="wise_h3_2x2"), wise.primitives))
        return (FREE, *wise_router.compile_wise(FREE, arch, gate_set=gate_set), arch)
    if router == "helios":
        from qccd.arch import helios
        arch = Architecture.from_json(_on_helios_physics(helios.device_doc("helios_98"), dict))
        return (FREE, *helios_router.compile_helios(FREE, arch, gate_set=gate_set), arch)
    raise KeyError(router)


ROUTERS = ("conveyor", "cyclone", "c2lr", "wise", "helios")


@pytest.fixture(scope="module")
def compiled(tmp_path_factory):
    cache: dict = {}
    base = tmp_path_factory.mktemp("rzz_source")

    def get(router: str, gate_set: str):
        if (router, gate_set) not in cache:
            text, prog, cert, arch = _compile(router, gate_set)
            path = base / f"{router}_{gate_set}.qasm"
            path.write_text(text, encoding="utf-8")
            cache[router, gate_set] = (path, prog, cert, arch)
        return cache[router, gate_set]

    return get


def _inputs(cc, path: Path, prog: TSIR, cert: dict):
    qc = cc.load_source(path)
    src = cc.source_ops(qc)
    n = cert["n_qubits"]
    qubit_of = {ion: int(k) for k, ion in cert["map"].items()}
    anc, problems = cc.readout_plan(src, list(cc.program_steps(prog, qubit_of)), n)
    return qc, src, n, anc, problems


def _unitary_same(cc, U, prog, cert, n, src, anc) -> bool:
    return bool(U.same_up_to_phase(cc.program_unitary(prog, cert, n, anc), cc.source_unitary(src, n, anc))[0])


@pytest.mark.parametrize("gate_set", SETS)
@pytest.mark.parametrize("router", ROUTERS)
def test_every_router_plays_rzz_and_the_programme_is_the_circuit(compiled, cc, U, router, gate_set):
    """The certificate keeps each angle; the programme holds one entangling pulse by it; the
    certificate's checks pass; and the emitted pulses are the source circuit, by the exact unitary
    and by the route for rotations, which agree."""
    path, prog, cert, arch = compiled(router, gate_set)
    text = path.read_text(encoding="utf-8")
    angles = sorted(o.params[0] for o in parse_qasm(text)[1] if o.name == "rzz")
    assert sorted(o["params"][0] for o in cert["circuit_ops"] if o["name"] == "rzz") == angles
    ent = gate_sets.ENTANGLER[gate_set]
    turns = sorted(p[0] for i in prog.instructions if i.gate == ent for p in i.params
                   if not cc.is_right_angle(p[0]))
    assert turns == [a for a in angles if not cc.is_right_angle(a)]
    assert gate_sets.of_program(prog) == gate_set

    qc, src, n, anc, problems = _inputs(cc, path, prog, cert)
    assert problems == []
    assert cc.certificate_shape(cert) == []
    assert cc.check_binding(cert, qc, src) == []
    assert cc.check_o1(cert, arch) == []
    assert cc.check_witnesses(cert, prog) == []
    assert cc.check_program_transport(cert, prog, arch) == []
    assert cc.check_program_order(cert, prog) == []
    with pytest.raises(NotImplementedError, match="non-Clifford"):
        cc.tableau_from_program(prog, cert, n, anc)
    assert _unitary_same(cc, U, prog, cert, n, src, anc)
    route = cc.rotation_route(prog, cert, n, src, anc)
    assert route == {"rotations": len(turns), "clifford": True, "problems": []}


def _mutants(prog: TSIR, gate_set: str):
    """Wrong programmes, each one change to a rotation's pulse: (name, programme)."""
    doc = prog.to_json()
    ent = gate_sets.ENTANGLER[gate_set]
    at = [k for k, i in enumerate(doc["instructions"]) if i.get("gate") == ent
          and any(abs(p[0] / (PI / 2) - round(p[0] / (PI / 2))) > 1e-9 for p in i.get("params", []))]
    assert at

    def change(name, f):
        d = copy.deepcopy(doc)
        f(d["instructions"])
        return name, TSIR.from_json(d)

    def params(ins, k, g):
        ins[k]["params"] = [[g(p[0])] if abs(p[0] / (PI / 2) - round(p[0] / (PI / 2))) > 1e-9 else p for p in ins[k]["params"]]

    yield change("sign", lambda ins: params(ins, at[0], lambda a: -a))
    yield change("angle", lambda ins: params(ins, at[-1], lambda a: a + 1e-3))
    yield change("quarter turn more", lambda ins: params(ins, at[0], lambda a: a + PI / 2))
    yield change("axis", lambda ins: ins[at[0]].__setitem__("gate", "RZZ" if ent == "MS" else "MS"))
    yield change("dropped", lambda ins: params(ins, at[0], lambda a: 0.0))


@pytest.mark.parametrize("gate_set", SETS)
@pytest.mark.parametrize("router", ROUTERS)
def test_a_wrong_rotation_is_never_the_circuit(compiled, cc, U, router, gate_set):
    """The route for rotations says what the exact unitary says, of every wrong programme too."""
    path, prog, cert, _ = compiled(router, gate_set)
    qc, src, n, anc, _ = _inputs(cc, path, prog, cert)
    for name, wrong in _mutants(prog, gate_set):
        assert not _unitary_same(cc, U, wrong, cert, n, src, anc), name
        route = cc.rotation_route(wrong, cert, n, src, anc)
        assert route["problems"] or not route["clifford"], (router, gate_set, name)


@pytest.mark.parametrize("gate_set", SETS)
def test_the_tiled_surface_compiler_plays_rzz(cc, tmp_path, gate_set):
    """A d = 3 surface round with two of its CNOTs made rotations: 17 qubits and their readouts,
    past a unitary; the route for rotations establishes it, and refuses it with a sign wrong."""
    from qccd.compile.tiled_surface import compile_tiled
    from qccd.qec import rotated_surface
    lines = rotated_surface(3, rounds=1).qasm.splitlines()
    cx = [k for k, ln in enumerate(lines) if ln.startswith("cx ")]
    for k, angle in ((cx[3], 0.0123), (cx[10], -0.3)):
        lines[k] = lines[k].replace("cx ", f"rzz({angle}) ")
    path = tmp_path / "surface.qasm"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    prog, cert, _ = compile_tiled(path.read_text(encoding="utf-8"), 3, gate_set=gate_set)
    qc, src, n, anc, problems = _inputs(cc, path, prog, cert)
    assert problems == [] and cc.check_binding(cert, qc, src) == [] and cc.check_witnesses(cert, prog) == []
    assert cc.check_program_order(cert, prog) == []
    assert cc.rotation_route(prog, cert, n, src, anc) == {"rotations": 2, "clifford": True, "problems": []}
    for name, wrong in _mutants(prog, gate_set):
        route = cc.rotation_route(wrong, cert, n, src, anc)
        assert route["problems"] or not route["clifford"], name


def test_the_circuit_with_another_angle_or_order_is_another_circuit(compiled, cc, U, tmp_path):
    path, prog, cert, _ = compiled("c2lr", "ms")
    text = path.read_text(encoding="utf-8")
    qc, src, n, anc, _ = _inputs(cc, path, prog, cert)
    swapped = text.replace("rzz(0.25) q[0],q[1];\nh q[1];\nrzz(-0.07) q[1],q[2];", "rzz(-0.07) q[1],q[2];\nh q[1];\nrzz(0.25) q[0],q[1];")
    assert swapped != text
    for other in (text.replace("rzz(0.25)", "rzz(0.26)"), text.replace("rzz(-0.07)", "rzz(0.07)"), swapped):
        p = tmp_path / "other.qasm"
        p.write_text(other, encoding="utf-8")
        osrc = cc.source_ops(cc.load_source(p))
        assert not _unitary_same(cc, U, prog, cert, n, osrc, anc)
        route = cc.rotation_route(prog, cert, n, osrc, anc)
        assert route["problems"] or not route["clifford"]


# ------------------------------------------------------------------ the route itself, on random circuits

ONE = ("h", "s", "sdg", "x", "z", "sx")
ROT = ("rz", "rx", "ry", "rzz", "rxx", "t", "tdg")


def _random(rng: random.Random, n: int, size: int) -> list[str]:
    out = []
    for _ in range(size):
        kind = rng.random()
        a, b = rng.sample(range(n), 2)
        if kind < 0.35:
            out.append(f"{rng.choice(ONE)} q[{a}];")
        elif kind < 0.6:
            out.append(f"{rng.choice(('cx', 'cz'))} q[{a}],q[{b}];")
        else:
            g = rng.choice(ROT)
            angle = rng.choice((rng.uniform(-4, 4), rng.uniform(-4, 4), PI / 2, -PI / 4, 3 * PI / 4, PI, 0.0))
            arg = "" if g in ("t", "tdg") else f"({angle!r})"
            out.append(f"{g}{arg} q[{a}]{f',q[{b}]' if g in ('rzz', 'rxx') else ''};")
    return out


def _form(cc, tmp: Path, lines: list[str], n: int):
    p = tmp / "r.qasm"
    p.write_text(HEAD + f"qreg q[{n}];\n" + "\n".join(lines) + "\n", encoding="utf-8")
    src = cc.source_ops(cc.load_source(p))
    return src, cc.source_rotations(src, n)


def test_the_rotation_form_decides_as_the_unitary_decides(cc, U, tmp_path):
    """On random circuits of Clifford gates and rotations, against themselves rewritten: the
    same circuit, two commuting neighbours swapped, a quarter turn moved out of a rotation, and
    one gate changed.  Equal forms are equal operators always; a changed circuit that is another
    operator never has an equal form."""
    rng = random.Random(20261219)
    equal = unequal = 0
    for trial in range(60):
        n = rng.choice((2, 3, 4))
        lines = _random(rng, n, rng.randint(4, 14))
        src, want = _form(cc, tmp_path, lines, n)
        base = cc.source_unitary(src, n)
        variants = [list(lines)]
        k = rng.randrange(len(lines) - 1)
        variants.append(lines[:k] + [lines[k + 1], lines[k]] + lines[k + 2:])                 # two neighbours swapped
        j = rng.randrange(len(lines))
        variants.append(lines[:j] + [rng.choice(_random(rng, n, 1))] + lines[j + 1:])          # one gate changed
        variants.append(lines[:j] + lines[j + 1:])                                             # one gate dropped
        split = []
        for ln in lines:                                                                       # rz(a) = s; rz(a - pi/2)
            if ln.startswith("rz("):
                a = float(ln[3:ln.index(")")])
                split += [f"s {ln.split()[-1]}", f"rz({a - PI / 2!r}) {ln.split()[-1]}"]
            else:
                split.append(ln)
        variants.append(split)
        for v in variants:
            osrc, got = _form(cc, tmp_path, v, n)
            same_u = bool(U.same_up_to_phase(cc.source_unitary(osrc, n), base)[0])
            same_f = got.clifford() == want.clifford() and cc.compare_rotations(got, want) == []
            assert not (same_f and not same_u), (trial, lines, v)      # sound: never equal forms of two operators
            equal += same_f
            unequal += (not same_u)
        # the circuit itself, and the quarter turn moved out, are always recognised
        for v in (variants[0], variants[4]):
            _, got = _form(cc, tmp_path, v, n)
            assert got.clifford() == want.clifford() and cc.compare_rotations(got, want) == [], (trial, lines, v)
    assert equal >= 120 and unequal >= 40


def test_a_rotation_by_a_quarter_turn_is_a_clifford_gate_on_both_sides(cc, tmp_path):
    """`rzz(pi/2)` is SQRT_ZZ: the stabilizer route reads it, and the rotation form has no entry."""
    lines = ["h q[0];", f"rzz({PI / 2!r}) q[0],q[1];", f"rx({-PI / 2!r}) q[1];", f"rz({PI!r}) q[0];", f"rxx({3 * PI / 2!r}) q[0],q[1];"]
    src, form = _form(cc, tmp_path, lines, 2)
    assert form.rotations == []
    assert form.clifford() == cc.circuit_tableau(None, 2, src).inverse()
    twin = ["h q[0];", "s q[0];", "s q[1];", "cz q[0],q[1];", "sxdg q[1];", "z q[0];"]
    tsrc, _ = _form(cc, tmp_path, twin, 2)
    assert cc.circuit_tableau(None, 2, src[:4]) == cc.circuit_tableau(None, 2, tsrc)


# ------------------------------------------------------------------ the verdict, at a size no unitary reaches


def test_check_cert_establishes_a_large_circuit_of_rotations(cc, tmp_path, capsys):
    """Twelve data qubits and twelve ancillas on the ring: 24 qubits and their readouts are far
    past a unitary.  R10's verdict was `not established`; the rotations make it `ok`, and a
    programme with one sign wrong is `not established`, never `ok`."""
    n_data = 12
    lines = [f"qreg q[{2 * n_data}];", f"creg c[{n_data}];"]
    lines += [f"h q[{n_data + k}];" for k in range(n_data)]
    for shift, gate in ((0, "cx"), (1, "rzz"), (2, "cx")):
        for k in range(n_data):
            d = (k + shift) % n_data
            lines.append(f"rzz({0.01 * (k + 1)!r}) q[{n_data + k}],q[{d}];" if gate == "rzz" else f"cx q[{n_data + k}],q[{d}];")
    lines += [f"h q[{n_data + k}];" for k in range(n_data)] + [f"measure q[{n_data + k}] -> c[{k}];" for k in range(n_data)]
    text = HEAD + "\n".join(lines) + "\n"
    arch_doc = cyclone.device_doc(n_data, 2, name="ring12")
    arch = Architecture.from_json(arch_doc)
    prog, cert = cyclone_router.compile_cyclone(text, arch, n_data)
    (tmp_path / "c.qasm").write_text(text, encoding="utf-8")
    (tmp_path / "arch.json").write_text(json.dumps(arch_doc), encoding="utf-8")

    def verdict(p: TSIR) -> tuple[int, dict]:
        (tmp_path / "prog.tsir.json").write_text(json.dumps(p.to_json()), encoding="utf-8")
        (tmp_path / "prog.qcert.json").write_text(json.dumps(cert), encoding="utf-8")
        code = cc.main([str(tmp_path / "prog"), "--qasm", str(tmp_path / "c.qasm"), "--arch", str(tmp_path / "arch.json"), "--json"])
        return code, json.loads(capsys.readouterr().out)

    code, v = verdict(prog)
    assert code == 0 and v["o2_semantics"] == "ok" and v["R10"] == "partial", v
    assert v["rotations"] == f"ok: {n_data} rotation(s), exact for every angle" and "rotation(s), each by its axis" in v["method"]
    assert "O1 and O2 both check out" in v["R10_reason"]
    name, wrong = next(_mutants(prog, "ms"))
    code, v = verdict(wrong)
    assert name == "sign" and v["o2_semantics"].startswith("not established:") and isinstance(v["rotations"], list)
    assert "rotations are not the circuit's" in v["R10_reason"]
