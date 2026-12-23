"""The programs between a circuit and the hardware of a distributed machine (`qccd.distributed.ir`).

What these tests hold:

* the compiler's programs pass every check, on random circuits and machines;
* nothing can be left out: without any one statement, a program fails a check;
* the hardware program is read back from its pulses, and a changed pulse is found;
* Lean accepts the compiled cases and refuses runs whose steps are in a wrong order;
* the page's checker needs nothing but the standard library, and never raises.
"""
from __future__ import annotations

import copy
import dataclasses
import json
import random
import re
import shutil
import subprocess
import sys
from functools import cache
from pathlib import Path
from zipfile import ZipFile

import pytest

from qccd.distributed.ir import archive, hamiltonian, matrices, page, proof, readback, web
from qccd.distributed.ir.case import compile_case, open_case
from qccd.distributed.ir.check import Source, check_dqc, check_machine, check_net, read_qasm
from qccd.distributed.ir.distribute import NoRoom, distribute, place
from qccd.distributed.ir.program import (KINDS, ProgramError, Share, lower, make_net, parse_dqc, parse_net, print_dqc,
                                         print_net)
from qccd.distributed.whole_machine import assemble, corrected_model, judge, render_bundle
from qccd.ruleset import load
from qccd.site import distributed_programs as site

REPO = Path(__file__).resolve().parents[1]
INPUTS = REPO / "examples" / "distributed"
SLUGS = [x.slug for x in site.CASES]


def lean_missing() -> bool:
    try:
        proof._lean()
    except FileNotFoundError:
        return True
    return False


def compiler_missing() -> bool:
    from qccd.cert.toolchain import ToolchainMissing, find

    try:
        find()
    except ToolchainMissing:
        return True
    return False


needs_lean = pytest.mark.skipif(lean_missing(), reason="needs the checker's Lean toolchain")
needs_compiler = pytest.mark.skipif(compiler_missing(), reason="needs QCCDCert (QCCD_CERT)")


def machine(units=2, ports=2, links=None) -> dict:
    links = links or [(a, b, k) for k, (a, b) in enumerate((a, b) for a in range(units) for b in range(a + 1, units))]
    return dict(name="m", units=["grid2x3"] * units, ports=[ports] * units, capacity=[4] * units, links=links)


@cache
def opened(slug: str):
    bundle = archive.load(site.CASES_DIR / f"{slug}.zip")
    arch, prog, _, ids = assemble(bundle)
    return bundle, arch, prog, open_case(bundle, prog, ids)


def fails(rows) -> list[str]:
    return [r["claim"] for r in rows if not r["ok"]]


# ---------------------------------------------------------------- the compiler and the checks

def random_circuit(rng, n, length) -> list[Source]:
    out = []
    for k in range(length):
        name = rng.choice(["h", "rz", "rx", "cx", "cx", "cz", "rzz", "rzz", "cp", "ccx" if n > 2 else "cx"])
        out.append(Source(name, "0.3" if name[0] == "r" or name == "cp" else "", tuple(rng.sample(range(n), KINDS[name][0])), k + 4))
    return out


@pytest.mark.parametrize("seed", range(12))
def test_a_distributed_circuit_passes_every_check(seed):
    rng = random.Random(seed)
    units = rng.choice([2, 3, 4])
    links = [(k, k + 1, k % 2) for k in range(units - 1)] if seed % 2 else None      # a line, or everybody with everybody
    m = machine(units, rng.choice([2, 3]), links)
    n = rng.randint(3, 2 * units)
    source = random_circuit(rng, n, 25)
    p = distribute(source, m, [rng.randrange(units) for _ in range(n)])
    back = parse_dqc(print_dqc(p))
    assert print_dqc(back) == print_dqc(p)
    net = parse_net(print_net(make_net(p)))
    assert print_net(net) == print_net(make_net(p))
    assert fails(check_machine(back, m) + check_dqc(back, source) + check_net(net, back)) == []
    remote = sum(len({p.homes[q] for q in g.args}) > 1 for g in source)
    assert not remote or len(p.shares) > 0


def test_one_pair_serves_every_gate_up_to_the_next_change_of_its_qubit():
    source = [Source("cx", "", (0, 1), 1), Source("cx", "", (0, 2), 2), Source("rz", "0.1", (0,), 3), Source("cx", "", (0, 1), 4)]
    assert len(distribute(source, machine(), [0, 1, 1]).shares) == 1
    source.insert(2, Source("h", "", (0,), 9))
    assert len(distribute(source, machine(), [0, 1, 1]).shares) == 2


def test_the_placement_keeps_the_units_capacities_and_saves_pairs():
    source = [Source("cx", "", (0, 2), 1), Source("cx", "", (1, 3), 2)]
    m = dict(machine(), capacity=[2, 2])
    homes = place(source, 4, m)
    assert sorted(map(homes.count, (0, 1))) == [2, 2]
    assert not distribute(source, m, homes).shares


def test_a_machine_without_a_way_between_two_units_is_refused():
    with pytest.raises(NoRoom, match="no way from M0 to M2"):
        distribute([Source("cx", "", (0, 1), 7)], machine(3, links=[(0, 1, 0)]), [0, 2])


TEXT = """machine "m";
unit M0 grid2x3 holds q[0], q[1];
unit M1 grid2x3 holds q[2], q[3];
link M0 -- M1 channel 0;

M0: h q[0];
share e0: q[0] from M0 to M1;
M1: cx q[0]@e0, q[2];
M1: cx q[0]@e0, q[3];
close e0;
M0: h q[0];
share e1: q[3] from M1 to M0;
M0: cx q[3]@e1, q[1];
close e1;
"""
CIRCUIT = """OPENQASM 2.0;
qreg q[4];
h q[0];
cx q[0],q[2];
cx q[0],q[3];
h q[0];
cx q[3],q[1];
"""


def judged(dqc: str, net: str | None = None) -> list[str]:
    try:
        p = parse_dqc(dqc)
        rows = check_machine(p, machine()) + check_dqc(p, read_qasm(CIRCUIT)[1])
        return fails(rows + check_net(parse_net(net or print_net(make_net(p))), p))
    except ProgramError as e:
        return [str(e)]


def test_every_statement_of_a_distributed_circuit_is_needed():
    assert judged(TEXT) == []
    lines = TEXT.split("\n")
    for k, line in enumerate(lines):
        if line and not line.startswith("machine"):
            assert judged("\n".join(lines[:k] + lines[k + 1:])), f"nobody misses `{line}`"


def test_every_statement_of_the_unit_programs_is_needed():
    text = print_net(make_net(parse_dqc(TEXT)))
    lines = text.split("\n")
    for k, line in enumerate(lines):
        if line and not line.startswith("machine"):
            assert judged(TEXT, "\n".join(lines[:k] + lines[k + 1:])), f"nobody misses `{line}`"


@pytest.mark.parametrize("old, new, said", [
    ("M1: cx q[0]@e0, q[2];", "M0: cx q[0], q[2];", "q[2] lives in M1, not in M0"),
    ("M0: h q[0];\nshare e1", "share e1", "Its gates are the source"),
    ("close e0;\nM0: h q[0];", "M0: h q[0];\nclose e0;", "Every gate has its operands"),
    ("M1: cx q[0]@e0, q[2];", "M1: cx q[2], q[0]@e0;", "Every gate has its operands"),
    ("link M0 -- M1 channel 0;", "link M0 -- M1 channel 3;", "Its units and links are this machine's"),
    ("share e1:", "share e0:", "a pair is spent once"),
])
def test_a_wrong_distributed_circuit_is_refused_with_its_reason(old, new, said):
    assert TEXT.count(old) == 1
    p = TEXT.replace(old, new)
    try:
        q = parse_dqc(p)
        rows = check_machine(q, machine()) + check_dqc(q, read_qasm(CIRCUIT)[1])
        text = " ".join(r["claim"] + " " + r["how"] for r in rows if not r["ok"])
    except ProgramError as e:
        text = str(e)
    assert said in text


def test_two_units_that_wait_for_each_other_are_found():
    net = print_net(make_net(parse_dqc(TEXT)))
    stuck = net.replace("  send e0.a to M1;\n", "")
    row = next(r for r in check_net(parse_net(stuck), parse_dqc(TEXT)) if not r["ok"])
    assert "wait for each other" in row["how"] and row["line"]


def test_ports_are_counted():
    more = TEXT.replace("share e0: q[0] from M0 to M1;", "\n".join(f"share e{k}: q[0] from M0 to M1;" for k in (0, 7, 8)))
    rows = check_machine(parse_dqc(more), machine(ports=2))
    assert fails(rows) == ["Every half of a pair finds a free loading port"] and rows[-1]["line"] == 9


# ---------------------------------------------------------------- the Hamiltonian

HAM = r"""% a small one
\qubits{3}
J = 0.5, \quad h = 1
H = J \sum_{i<j} Z_i Z_j
  + h \sum_{i} X_i + 0.3 \sum_{i<j} Y_i Y_j
\evolve{t = 0.4, \delta t = 0.2, order = ORDER}
"""


@pytest.mark.parametrize("order", [1, 2])
def test_the_circuit_of_a_hamiltonian_is_its_product_formula(order):
    text = HAM.replace("ORDER", str(order))
    n, source = read_qasm(hamiltonian.circuit(text))
    assert fails(hamiltonian.check(text, source, n) + hamiltonian.check_on_state(text, source, n)) == []
    for k, g in enumerate(source):                 # no gate can be left out or turned a little differently
        less = source[:k] + source[k + 1:]
        assert fails(hamiltonian.check_on_state(text, less, n)), f"nobody misses line {g.line}"
        if g.params:
            off = [*source[:k], g._replace(params="0.123"), *source[k + 1:]]
            assert fails(hamiltonian.check(text, off, n)) and fails(hamiltonian.check_on_state(text, off, n))


def test_a_term_on_three_spins_is_refused_at_its_line():
    with pytest.raises(ProgramError, match="line 2: a term on more than two spins"):
        hamiltonian.circuit("\\qubits{3}\nH = Z_0 Z_1 Z_2\n\\evolve{t = 1, \\delta t = 1, order = 1}\n")


def test_a_time_step_of_nothing_is_refused():
    for step in ("0", "-0.2"):
        with pytest.raises(ValueError, match="line 6.*whole number of steps"):
            hamiltonian.circuit(HAM.replace("ORDER", "1").replace("\\delta t = 0.2", f"\\delta t = {step}"))


def test_the_plain_matrices_are_unitary_and_applied_as_numpy_applies_them():
    import numpy as np

    rng = np.random.default_rng(3)
    for name, (k, _) in KINDS.items():
        count = {"u2": 2, "u": 3, "u3": 3, "cu3": 3}.get(name, int(name.lstrip("c") in ("rz", "rx", "ry", "p", "u1", "rzz")))
        label = name + (f"({','.join(['0.3', 'pi/5', '-1.1'][:count])})" if count else "")
        m = readback.matrix(label)
        assert np.allclose(m @ m.conj().T, np.eye(1 << k)), label
        v = rng.normal(size=16) + 1j * rng.normal(size=16)
        on = list(rng.permutation(4)[:k])
        assert np.allclose(matrices.run([(label, on)], list(v), 4),
                           readback._apply(v.reshape((2,) * 4), m, on).reshape(-1)), label


# ---------------------------------------------------------------- the published cases

@pytest.mark.parametrize("slug", SLUGS)
def test_a_published_case_passes_every_check(slug):
    """Its texts, its pulses and the hardware rules; Lean's kept verdict is for this very case."""
    bundle, arch, prog, c = opened(slug)
    x = next(x for x in site.CASES if x.slug == slug)
    given = (INPUTS / x.program).read_text(encoding="utf-8").replace("\r\n", "\n")
    assert given == (c.ham or c.text)
    got = archive.examine(bundle, bundle["verdict"])
    assert got["ok"], archive.report(got)
    assert abs(bundle["verdict"]["simulation"]["fidelity"] - 1) < 1e-9


@needs_compiler
@pytest.mark.parametrize("slug", SLUGS)
def test_the_compiler_makes_the_published_case_again(slug):
    x = next(x for x in site.CASES if x.slug == slug)
    m = json.loads((INPUTS / f"{x.machine}.machine.json").read_bytes())
    made = compile_case(x.slug, (INPUTS / x.program).read_text(encoding="utf-8"), m, seed=x.seed)
    kept = {k: v for k, v in opened(slug)[0].items() if k != "verdict"}
    assert json.loads(json.dumps(made)) == kept


@needs_compiler
@pytest.mark.parametrize("name", sorted({x.machine for x in site.CASES}))
@pytest.mark.parametrize("seed", range(3))
def test_any_circuit_becomes_ion_movement_under_the_rules(name, seed):
    """Down every layer, on each of the machines, for circuits nobody chose: the pulses do the
    programs' steps and the hardware rules hold."""
    m = json.loads((INPUTS / f"{name}.machine.json").read_bytes())
    goes_down(random_circuit(random.Random(100 * seed + len(name)), 4, 14), 4, m, seed + 1)


def goes_down(gates, n, m, seed):
    text = f"OPENQASM 2.0;\ninclude \"qelib1.inc\";\nqreg q[{n}];\n" + "\n".join(
        f"{g.name}{f'({g.params})' if g.params else ''} {','.join(f'q[{q}]' for q in g.args)};" for g in gates)
    bundle = compile_case("random", text, m, seed=seed)
    arch, prog, _, ids = assemble(bundle)
    c = open_case(bundle, prog, ids)
    assert fails(check_machine(c.p, c.machine) + check_dqc(c.p, c.source) + check_net(c.net, c.p)) == []
    readback.events(c.hw, c.p, c.net)
    assert readback.simulate(c.hw, c.p, c.net, c.source, c.attempts)["fidelity"] == pytest.approx(1, abs=1e-9)
    assert [r for r in judge(arch, prog, corrected_model())["results"] if r["verdict"] == "fails"] == []


FLOORPLANS = {f.stem.split(".")[0]: m for f in sorted(INPUTS.glob("*.machine.json"))
              if "endpoints" in (m := json.loads(f.read_bytes()))}
#: these cannot run every circuit: two units without a way between them, or a unit in the middle
#: with one port, which can take a copy or pass one on but not both
TOO_SMALL = {"feedback-parallel": "no way from", "critical-bell-chain": "one more loading port",
             "parity-compact": "one more loading port", "phase-ghz3": "one more loading port",
             "relay-and-independent-cnot": "one more loading port"}


@needs_compiler
@pytest.mark.parametrize("name", FLOORPLANS)
def test_every_machine_of_the_library_runs_a_circuit_or_says_why_not(name):
    m = FLOORPLANS[name]
    n = min(4, sum(m["capacity"]))
    gates = [g for g in random_circuit(random.Random(5), n, 16) if g.name != "ccx"]
    if name in TOO_SMALL:
        with pytest.raises(NoRoom, match=TOO_SMALL[name]):
            goes_down(gates, n, m, 2)
    else:
        goes_down(gates, n, m, 2)


def test_a_port_behind_another_is_used_only_when_a_circuit_needs_both():
    from qccd.distributed.ir.native import usable_ports

    m = FLOORPLANS["parity-crossbar"]                      # M2 is a chain whose ports stand one behind the other
    assert m["slots"][2] == 2 and len(usable_ports(m)[2]) == 1
    assert usable_ports(FLOORPLANS["racetrack-grid"]) == [[0, 1], [0, 1]]
    assert usable_ports(FLOORPLANS["fanout-shared"])[0] == [0, 1]      # the file keeps the third port for data


@needs_lean
def test_lean_gives_the_kept_verdicts_again():
    texts = []
    for slug in SLUGS:
        _, _, _, c = opened(slug)
        texts.append(proof.case_text(c.p, c.source, readback.events(c.hw, c.p, c.net)[0]))
    for slug, said in zip(SLUGS, proof.judge(texts), strict=True):
        kept = opened(slug)[0]["verdict"]
        assert said["accept"] and all(kept[k] == said[k] for k in said)


@needs_lean
def test_the_theorems_rest_on_lean_alone():
    said = proof._run(["Axioms.lean"], proof.compiled()).stdout
    print(said)
    rows = dict(re.findall(r"'QCCD\.Distributed\.IR\.(\w+)' (?:depends on axioms: \[([^\]]*)\]|does not depend on any axioms)", said))
    assert set(rows) == {"every_schedule", "lower_correct", "units_correct", "accept_sound", "failed_attempt", "heralded_within"}
    assert {x.strip() for v in rows.values() for x in v.split(",") if x.strip()} <= {"propext", "Quot.sound", "Classical.choice"}


@needs_lean
def test_lean_refuses_a_run_whose_steps_are_wrong():
    _, _, _, c = opened("ising-4")
    ran = readback.events(c.hw, c.p, c.net)[0]
    where = {op: next(i for i, e in enumerate(ran) if e.op == op) for op in ("fail", "copy", "readA", "fixX", "fixZ", "readB")}

    def without(k):
        return ran[:k] + ran[k + 1:]

    def moved(k, to):
        rest = without(k)
        return rest[:to] + [ran[k]] + rest[to:]

    wrong = {f"without {op}": without(i) for op, i in where.items() if op != "fail"}
    wrong["a correction before its readout"] = moved(where["fixX"], where["readA"])
    wrong["a copy before the pair"] = moved(where["copy"], 0)
    wrong["a pair twice"] = ran + [next(e for e in ran if e.op == "pair")]
    late = [*without(where["fail"]), ran[where["fail"]]]
    wrong["an attempt after the pair was made"] = late
    said = proof.judge([proof.case_text(c.p, c.source, x) for x in [ran, without(where["fail"]), *wrong.values()]])
    assert said[0]["accept"] and said[1]["accept"]              # with a failed attempt less it is as right
    assert [name for name, s in zip(wrong, said[2:], strict=True) if s["accept"]] == []


def test_a_changed_pulse_is_found():
    _, _, prog, c = opened("ising-4")
    pulses = [i for i, ins in enumerate(prog.instructions) if ins.type == "gate"]
    for i in random.Random(1).sample(pulses, 12):
        other = copy.copy(prog)
        other.instructions = list(prog.instructions)
        ins = prog.instructions[i]
        other.instructions[i] = dataclasses.replace(ins, params=tuple((p[0] + 0.05, *p[1:]) for p in ins.params))
        with pytest.raises(readback.Mismatch):
            readback.events(readback.Hardware(other, c.hw.step, c.hw.ports, c.hw.pair_of, c.hw.bits), c.p, c.net)


def test_the_kept_file_and_its_texts_are_one_case(tmp_path):
    bundle = opened("shared-control")[0]
    path = archive.save(tmp_path / "a.zip", bundle, {})
    assert path.read_bytes() == archive.save(tmp_path / "b.zip", bundle, {}).read_bytes()
    assert archive.load(path) == bundle
    with ZipFile(path) as z:
        files = {name: z.read(name) for name in z.namelist()}
    texts = [n for n in files if n.endswith((".ham", ".qasm", ".dqc", ".net"))]
    assert len(texts) == 3
    for name in texts:                              # a text somebody changed is not the case's any more
        with ZipFile(tmp_path / "c.zip", "w") as out:
            for n, data in files.items():
                out.writestr(n, data + b"\n" if n == name else data)
        with pytest.raises(ValueError, match=name):
            archive.load(tmp_path / "c.zip")


def test_the_documentation_shows_the_real_programs():
    text = (REPO / "docs" / "distributed-languages.md").read_text(encoding="utf-8")
    ir = opened("shared-control")[0]["ir"]
    blocks = [b for b in re.findall(r"```\n(.*?)```", text, re.S) if not b.startswith("python")]
    assert len(blocks) == 2
    for block, kept in zip(blocks, (ir["dqc"], ir["net"]), strict=True):
        assert block.split("  …")[0] in kept
    x = next(x for x in site.CASES if x.slug == "ising-4")
    assert f"examples/distributed/{x.program} examples/distributed/{x.machine}.machine.json --seed {x.seed}" in text


@pytest.mark.parametrize("slug", [x.slug for x in site.CASES])
def test_a_design_page_says_how_to_compile_it_from_its_own_download(slug):
    x, path = next(x for x in site.CASES if x.slug == slug), site.CASES_DIR / f"{slug}.zip"
    again, check = site.commands(archive.load(path), x.seed, path.name)
    files = re.search(r"compile (\S+) (\S+) --seed (\d+)", again).groups()
    with ZipFile(path) as z:
        program, machine = (z.read(n).decode() for n in files[:2])          # both are in the download
    given = REPO / "examples" / "distributed"
    assert program == (given / x.program).read_text(encoding="utf-8") and int(files[2]) == x.seed
    assert json.loads(machine) == json.loads((given / f"{x.machine}.machine.json").read_bytes())
    assert check.endswith(f"verify {path.name}")


# ---------------------------------------------------------------- the loading ports' rule set

def test_a_second_ion_at_an_open_loading_port_breaks_the_rules():
    """`distributed` counts a delivery rail only while an ion is on it, and then the port is a
    junction: with an idle ion on the port every delivery there breaks D1, and nothing else says so."""
    _, arch, prog, _ = opened("ising-4")
    good = judge(arch, prog, corrected_model())
    assert good["ruleset"] == "distributed" and all(r["verdict"] != "fails" for r in good["results"])
    assert {r.id for r in load("standard").rules} | {"D1"} == {r["id"] for r in good["results"]}

    dev = arch.device
    port = next(n for n in sorted(dev.nodes) if dev.nodes[n].kind == "site" and dev.degree(n) >= 3
                and any("delivery" in dev.segments[s].labels for s in dev.incidence[n]))
    other = copy.copy(prog)
    other.instructions = [dataclasses.replace(i, placement={**i.placement, "idle": port}, quanta={**i.quanta, "idle": 0.0})
                          if i.type == "init" else i for i in prog.instructions]
    bad = {r["id"]: r for r in judge(arch, other, corrected_model())["results"]}
    assert bad["D1"]["verdict"] == "fails" and bad["D1"]["count"] >= 1


def test_a_delivery_is_an_ordinary_rail_under_the_standard_rules():
    """What `distributed` allows is what `standard` refuses, and only at the loading ports."""
    from qccd.ruleset import check
    from qccd.ruleset.programme import programme_execution

    _, arch, prog, _ = opened("ising-4")
    got = check(load("standard"), programme_execution(prog, arch, corrected_model(), check_metrics=False)).to_json()["rules"]
    assert {r["id"] for r in got if r["verdict"] == "fails"} <= {"R2", "R23"}


# ---------------------------------------------------------------- the page

@cache
def shown(slug: str) -> dict:
    bundle, _, _, c = opened(slug)
    return json.loads(json.dumps(page.payload(c, bundle["verdict"])))


def request(slug: str, lower=False, **change) -> dict:
    pl = shown(slug)
    texts = {x["id"]: "\n".join("".join(w[1] for w in line) for line in x["lines"]) for x in pl["layers"]}
    now = dict(texts)
    for k, (a, b) in change.items():
        assert a in now[k]
        now[k] = now[k].replace(a, b, 1)
    return dict(pl["edit"]["base"], texts=now, was=texts, lower=lower)


def ask(slug: str, **kw) -> dict:
    return json.loads(web.check(json.dumps(request(slug, **kw))))


@pytest.mark.parametrize("slug", SLUGS)
def test_every_instruction_says_its_line_in_every_program(slug):
    _, _, prog, c = opened(slug)
    pl = shown(slug)
    ids = [x["id"] for x in pl["layers"]]
    assert ids == (["ham"] if c.ham else []) + ["src", "dqc", "net"]
    size = [len(x["lines"]) for x in pl["layers"]]
    for ins in prog.instructions:
        if ins.type in ("gate", "measure") or ins.meta.get("decision"):
            at = pl["steps"][str(ins.id)]
            assert at[-1] and at[-2], ins
            assert all(1 <= n <= size[k] for k, lines in enumerate(at) for n in lines)
    assert pl["now"]["end"] == pytest.approx(max(i.t1 for i in prog.instructions if i.t1 is not None) / 1e6, abs=1e-3)
    seen = {t[2] for ties in pl["now"]["ties"] for t in ties}
    assert {"try", "pair", "copy"} <= seen


def test_the_page_checker_accepts_what_is_published_and_writes_it_again():
    for slug in SLUGS:
        same = ask(slug)
        assert same["ok"] and "It does your programs too" in same["note"], slug
        again = ask(slug, lower=True)
        assert again["ok"] and again["texts"] == same["texts"], slug


def test_the_page_checker_distributes_the_circuit_again_for_another_placement():
    got = ask("ising-4", lower=True, dqc=("holds q[0], q[1];\nunit M1 grid2x3 holds q[2], q[3]",
                                          "holds q[0], q[2];\nunit M1 grid2x3 holds q[1], q[3]"))
    assert got["ok"] and "Yours do other steps" in got["note"]
    assert parse_dqc(got["texts"]["dqc"]).homes == [0, 1, 0, 1]
    got = ask("ising-4", lower=True, ham=("J = 0.5", "J = 0.7"))
    assert got["ok"] and "rzz(0.28)" in got["texts"]["src"]


def test_the_page_checker_answers_for_any_text():
    rng = random.Random(5)
    base = request("ising-4")
    for _ in range(150):
        req = copy.deepcopy(base)
        k = rng.choice(list(req["texts"]))
        t = req["texts"][k]
        a = rng.randrange(len(t))
        req["texts"][k] = t[:a] + rng.choice(["", ";", "}", "q[9]", "M7", "e9", "\n", "("]) + t[a + rng.randrange(6):]
        req["lower"] = rng.random() < 0.5
        out = json.loads(web.check(json.dumps(req)))
        assert [x["id"] for x in out["layers"]] == ["ham", "src", "dqc", "net"]
        assert out["ok"] == all(r["ok"] for x in out["layers"] for r in x["checks"])


def test_the_page_checker_runs_from_its_bundle_alone(tmp_path):
    """In the browser there is no numpy and no compiler: only these files."""
    for rel, text in web.bundle().items():
        f = tmp_path / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8")
    (tmp_path / "ask.json").write_text(json.dumps(request("ising-4")), encoding="utf-8")
    code = ("import sys, json; sys.path = [p for p in sys.path if 'site-packages' not in p]; sys.path.insert(0, sys.argv[1])\n"
            "import qccd.distributed.ir.web as w\n"
            "out = json.loads(w.check(open(sys.argv[1] + '/ask.json', encoding='utf-8').read()))\n"
            "assert out['ok'] and not {'numpy', 'scipy', 'subprocess'} & set(sys.modules)")
    got = subprocess.run([sys.executable, "-I", "-c", code, str(tmp_path)], capture_output=True, text=True, timeout=60)
    assert got.returncode == 0, got.stderr


def test_the_section_writes_the_checker_and_says_what_it_shows(tmp_path):
    from qccd.site.distributed import write_checker

    write_checker(tmp_path)
    assert web.__name__ in (tmp_path / "worker.js").read_text(encoding="utf-8")
    assert json.loads((tmp_path / "lang.json").read_text(encoding="utf-8")) == web.bundle()


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_a_design_opens_on_its_programs_whatever_the_browser_remembers(tmp_path):
    x = next(x for x in site.CASES if x.slug == "shared-control")
    page = render_bundle(archive.load(site.CASES_DIR / f"{x.slug}.zip"), tmp_path / "p.html", title=x.title, lede=x.watch)
    r = subprocess.run(["node", str(REPO / "tests" / "layers_open.mjs"), str(page)], capture_output=True, text=True, timeout=300)
    if r.returncode == 2:
        pytest.skip("needs Chrome")
    seen = json.loads(r.stdout)
    assert len(seen) == 3 and all(columns == ["dqc", "net"] for columns in seen.values()), seen


def test_the_pairs_a_page_counts_are_the_pairs_of_the_run():
    for slug in SLUGS:
        bundle, _, prog, c = opened(slug)
        shares = [s.pair for s in c.p.body if isinstance(s, Share)]
        assert sorted(x["job"] for x in bundle["segments"][0]["pairs"]) == sorted(shares)
        assert sum(e.op == "pair" for e, _ in lower(c.p)) == len(shares)
