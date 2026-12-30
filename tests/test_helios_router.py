"""The Helios baseline router (qccd/compile/helios_router.py): no two ions pass each other, gates
keep the input's order, and every programme passes the `helios` rule set.

`passings` replays a programme's transport on its own and reports every move in which an ion
passes another -- through a place someone stands on, or out of a two-ion zone past the ion it
shares it with.  The replay's rules (R5, R14, R25) do not see that today, so the test does.
"""

from __future__ import annotations

import pytest

from qccd.arch.helios import architecture
from qccd.compile import helios_router
from qccd.cost.models import corrected_model
from qccd.ir.tsir import TSIR


def passings(prog: TSIR, arch) -> list[str]:
    """Every move in which an ion passes another (empty: none does)."""
    dev = arch.device
    pos: dict[str, str] = {}
    near: dict[str, tuple[str, str]] = {}      # a two-ion place -> (the side, the ion on that side)
    out: list[str] = []
    for ins in prog.instructions:
        if ins.type == "init":
            pos.update(ins.placement)
            continue
        if ins.type != "simd":
            continue
        before = dict(pos)
        movers = {p.ion for p in ins.participants}
        for p in ins.participants:
            nodes = [p.src]
            for sid in p.via or (dev.segment_between(p.src, p.dst).id,):
                nodes.append(dev.segments[sid].other(nodes[-1]))
            others = {i: n for i, n in before.items() if i not in movers}
            for n in nodes[1:-1]:
                hit = [i for i, m in others.items() if m == n]
                if hit:
                    out.append(f"instruction {ins.id}: {p.ion} passes {hit} at {n}")
            # leaving a place it shares: only out of its own side
            mates = [i for i, m in others.items() if m == p.src]
            if mates and p.src in near:
                side, ion_near = near[p.src]
                first = nodes[1]
                if (first == side) != (p.ion == ion_near):
                    out.append(f"instruction {ins.id}: {p.ion} leaves {p.src} past {mates}")
            if not mates:
                near.pop(p.src, None)
            # coming into a place someone is in: it stands on the side it came from
            if [i for i, m in others.items() if m == p.dst]:
                near[p.dst] = (nodes[-2], p.ion)
        for p in ins.participants:
            pos[p.ion] = p.dst
        for place in [k for k in near if sum(1 for m in pos.values() if m == k) < 2]:
            del near[place]
    return out


def _qasm(n: int, body: str) -> str:
    return f'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[{n}];\ncreg c[{n}];\n{body}'


#: the circuits that drove one ion through others before: a partner three zones away, and every pair
CIRCUITS = {
    "far partner": _qasm(3, "h q[0];\ncx q[0],q[2];\nmeasure q[0] -> c[0];\nmeasure q[2] -> c[2];\n"),
    "eight, far apart": _qasm(8, "h q[0];\ncx q[0],q[7];\ncx q[7],q[3];\ncz q[1],q[6];\n"
                                 + "".join(f"measure q[{i}] -> c[{i}];\n" for i in range(8))),
    "every pair of five": _qasm(5, "".join(f"cx q[{a}],q[{b}];\n" for a in range(5) for b in range(5) if a != b)
                                   + "".join(f"measure q[{i}] -> c[{i}];\n" for i in range(5))),
}


@pytest.mark.parametrize("name", sorted(CIRCUITS))
def test_no_ion_passes_another_and_every_rule_holds(name, tmp_path):
    import json
    from qccd.arch.helios import device_doc
    arch = architecture()
    # the router's own check first: it replays and verifies what it wrote (raises on a broken rule)
    (tmp_path / "helios.arch.json").write_text(json.dumps(device_doc()), encoding="utf-8")
    helios_router.compile_with_router(CIRCUITS[name], tmp_path / "helios.arch.json", tmp_path / "work", name=name)
    prog, cert = helios_router.compile_helios(CIRCUITS[name], arch, name=name)
    assert passings(prog, arch) == []
    # nothing rests on the junction: a ring step carries an ion across it inside one cycle
    pos = {}
    for ins in prog.instructions:
        pos.update(ins.placement or {})
        pos.update({p.ion: p.dst for p in ins.participants})
        assert "X0" not in pos.values(), ins.id
    # each qubit's operations run in the input's order (R25); a batch runs other qubits' side by side
    ops = {o["i"]: o["qubits"] for o in cert["circuit_ops"]}
    seen: dict[int, int] = {}
    for g in sorted(cert["gates"], key=lambda g: g["t"]):
        for q in ops[g["dag"]]:
            assert seen.get(q, -1) < g["dag"], (q, g["dag"])
            seen[q] = g["dag"]
    from qccd.compile.cooling import insert_cooling
    from qccd.site.architecture_compilation import _judge
    model = corrected_model("helios")
    cooled = insert_cooling(prog, arch, model).program
    assert passings(cooled, arch) == []
    for ruleset in ("helios", "helios-deck", "standard"):
        _, rep = _judge(arch, cooled, ruleset, model, cert)      # raises on a failing rule
        assert not rep.failed()


def test_the_checker_sees_an_ion_driven_through_another():
    """The first router walked q2 LO2 -> LO1 -> LO0, through q1: `passings` must say so."""
    from qccd.ir.tsir import Instruction, Participant
    arch = architecture()
    prog = TSIR(name="through", arch_spec="arch/helios_98.arch.json")
    prog.add(Instruction(type="init", id=prog.next_id(), placement={"q0": "LO0", "q1": "LO1", "q2": "LO2"},
                         quanta={"q0": 0.0, "q1": 0.0, "q2": 0.0}))
    for a, b in (("LO2", "LO1"), ("LO1", "LO0")):
        prog.add(Instruction(type="simd", id=prog.next_id(), cls="helios_shuttle", mode="inter",
                             participants=(Participant("q2", a, b),)))
    assert passings(prog, arch) == [f"instruction 2: q2 leaves LO1 past ['q1']"]


def test_a_full_ring_is_refused():
    """The ring needs a hole to turn: 82 qubits on its 82 sites cannot be served."""
    with pytest.raises(helios_router.Refused):
        helios_router.compile_helios(_qasm(82, "h q[0];\n"), architecture())


def test_a_batch_runs_its_pairs_in_the_four_two_qubit_zones_at_once():
    """Eight independent CNOTs are two batches of four: only zones 2 and 4 of each leg run a two-qubit
    gate (Ke Sun, "Helios Rules and Layout", 2026-12-02, H6), and each batch's MS step plays its four
    pairs in all four of them at once (H9)."""
    q = _qasm(16, "".join(f"cx q[{2 * k}],q[{2 * k + 1}];\n" for k in range(8)))
    prog, _ = helios_router.compile_helios(q, architecture())
    pos, steps = {}, []
    for ins in prog.instructions:
        pos.update(ins.placement or {})
        pos.update({p.ion: p.dst for p in ins.participants})
        if ins.type == "gate" and ins.gate == "MS":
            steps.append({pos[a] for a, b in ins.pairs if pos[a] == pos[b]})
    assert steps == [{"UO1", "UO3", "LO1", "LO3"}] * 2


def test_a_laser_step_split_by_chain_position_keeps_the_certificate_right():
    """qccd.compile.chain_order: a pulse on two ions at different positions of their traps becomes
    two steps, each stating its position, and the certificate's witnesses follow (its clock is the
    compiler's and only orders the moves and gates, so it stays)."""
    from qccd.api import Machine
    from qccd.compile.chain_order import explicit
    from qccd.ir.tsir import Instruction
    arch = Machine.chain(2, name="two_traps").arch
    s0, s1 = sorted(n for n, v in arch.device.nodes.items() if v.kind == "site")[:2]
    prog = TSIR(name="t", arch_spec="arch/two_traps.arch.json")
    prog.add(Instruction(type="init", id=prog.next_id(), placement={"a": s0, "b": s0, "c": s1},
                         quanta={"a": 0.0, "b": 0.0, "c": 0.0}))
    # b stands at position 2 of a chain of two, c at position 1 of a chain of one
    prog.add(Instruction(type="gate", id=prog.next_id(), gate="R", mode="intra", arity=1,
                         params=((1.0, 0.0), (2.0, 0.0)), ions=("b", "c"), meta={"op": [0, 1]}))
    cert = {"moves": [], "gates": [{"dag": 0, "instr": 1, "t": 5, "ions": ["b"]}, {"dag": 1, "instr": 1, "t": 5, "ions": ["c"]}],
            "claims": {"cycles": 2}}
    out, c, rep = explicit(prog, cert, arch)
    gates = [i for i in out.instructions if i.type == "gate"]
    assert rep["splits"] == 1 and [g.ions for g in gates] == [("b",), ("c",)]
    assert [g.at for g in gates] == [(2,), (1,)]
    assert [g.params for g in gates] == [((1.0, 0.0),), ((2.0, 0.0),)]
    assert {g["dag"]: g["instr"] for g in c["gates"]} == {0: gates[0].id, 1: gates[1].id}
    assert [g["t"] for g in c["gates"]] == [5, 5] and c["claims"]["cycles"] == 3
    again, _, rep2 = explicit(out, c, arch)
    assert rep2 == {"swaps": 0, "swapped": 0, "splits": 0, "unswappable": 0}
    assert [i.to_json() for i in again.instructions] == [i.to_json() for i in out.instructions]


def _doc(prog: TSIR) -> str:
    import json
    return json.dumps(prog.to_json(), sort_keys=True)


@pytest.mark.parametrize("name", sorted(CIRCUITS))
def test_the_other_way_is_off_unless_asked_for(name, monkeypatch):
    """`background_cool` is an option: left out, or False, the router writes what it always wrote, and the
    module that holds the other way is never entered."""
    from qccd.compile import helios_background
    arch = architecture()
    asked = _doc(helios_router.compile_helios(CIRCUITS[name], arch, name=name, background_cool=True)[0])

    def never(*a, **k):
        raise AssertionError("the option is off")
    monkeypatch.setattr(helios_background, "compile_background", never)
    plain = _doc(helios_router.compile_helios(CIRCUITS[name], arch, name=name)[0])
    assert plain == _doc(helios_router.compile_helios(CIRCUITS[name], arch, name=name, background_cool=False)[0])
    assert '"background": true' not in plain and '"background": true' in asked


@pytest.mark.parametrize("name", sorted(CIRCUITS))
def test_with_leg_storage_and_background_cooling_every_rule_holds(name, tmp_path):
    """The router's other way (`background_cool=True`, qccd/compile/helios_background.py): a batch with a
    two-qubit gate is cooled in the background, and the programme holds Helios's rule set with HS5 and R0
    judged, not skipped."""
    import json
    from qccd.arch.helios import device_doc
    from qccd.compile.cooling import insert_cooling
    from qccd.site.architecture_compilation import _judge
    arch = architecture()
    (tmp_path / "helios.arch.json").write_text(json.dumps(device_doc()), encoding="utf-8")
    final, _ = helios_router.compile_with_router(CIRCUITS[name], tmp_path / "helios.arch.json", tmp_path / "work",
                                                 name=name, background_cool=True)
    assert json.loads((tmp_path / "work" / "compile.json").read_text(encoding="utf-8"))["background_cool"] is True
    written = TSIR.load(str(final))
    assert any(i.type == "cool" and i.background for i in written.instructions)
    prog, cert = helios_router.compile_helios(CIRCUITS[name], arch, name=name, background_cool=True)
    assert passings(prog, arch) == []
    ops = {o["i"]: o["qubits"] for o in cert["circuit_ops"]}
    seen: dict[int, int] = {}
    for g in sorted(cert["gates"], key=lambda g: g["t"]):
        for q in ops[g["dag"]]:
            assert seen.get(q, -1) < g["dag"], (q, g["dag"])
            seen[q] = g["dag"]
    model = corrected_model("helios")
    cooled = insert_cooling(prog, arch, model).program
    for ruleset in ("helios", "helios-deck"):
        _, rep = _judge(arch, cooled, ruleset, model, cert)      # raises on a failing rule
        assert not rep.failed()
    verdicts = {r.id: r.verdict for r in rep.results}
    assert verdicts["HS5"] == "holds" and verdicts["R0"] == "holds"
