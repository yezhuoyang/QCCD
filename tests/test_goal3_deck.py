"""Goal 3 on the transport deck ("QCCD Transport Architectures") and the Helios nominal noise model.

* the deck's example tables are the census functions' output, number for number;
* the noise text writes the model's Stim column, and each of its rules (idle window, heat excess);
* the three compilers run surface d=3, each keeping its family's rule set and the circuit's order
  (the certificate checker is the independent word on that);
* each new rule catches a programme forged to break it;
* a family's prices are the deck's, step by step.
"""

from __future__ import annotations

import copy
import json
import math
import re
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GOAL = ROOT / "goals" / "goal3"
for p in (ROOT, GOAL):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
pytest.importorskip("stim")

from qccd.arch import Architecture, c2lr, cyclone, wise  # noqa: E402
from qccd.compile import c2lr_router, cyclone_router, wise_router  # noqa: E402
from qccd.cost.models import corrected_model  # noqa: E402
from qccd.ir.tsir import TSIR, Instruction, Participant  # noqa: E402
from qccd.ruleset import FAILS, check, legacy_config, load as load_rules  # noqa: E402
from qccd.ruleset.compile import circuit_of_certificate  # noqa: E402
from qccd.ruleset.programme import programme_execution  # noqa: E402

PHYS = json.loads((ROOT / "qccd" / "workspace" / "physics" / "qccd-physics@3.json").read_text(encoding="utf-8"))
TABLE = "helios"


# ------------------------------------------------------------------ the deck's tables


@pytest.mark.parametrize("cx,cy,want", [
    (4, 4, {"cells": 16, "legs": 32, "laser_pairs": 32, "broadcast_electrodes": 384, "c2lr_electrodes": 64,
            "shim_electrodes": 64, "junction_electrodes": 64, "total_electrodes": 576, "transport_dacs": 27,
            "shim_dacs_max": 64, "total_dacs_max": 91, "total_dacs_demultiplexed": 28, "switches": 32}),
    (16, 16, {"cells": 256, "legs": 512, "laser_pairs": 512, "broadcast_electrodes": 6144, "c2lr_electrodes": 1024,
              "shim_electrodes": 1024, "junction_electrodes": 1024, "total_electrodes": 9216, "transport_dacs": 27,
              "shim_dacs_max": 1024, "total_dacs_max": 1051, "total_dacs_demultiplexed": 36, "switches": 512}),
    (22, 23, {"cells": 506, "legs": 1012, "laser_pairs": 1012, "broadcast_electrodes": 12144, "c2lr_electrodes": 2024,
              "shim_electrodes": 2024, "junction_electrodes": 2024, "total_electrodes": 18216, "transport_dacs": 27,
              "shim_dacs_max": 2024, "total_dacs_max": 2051, "total_dacs_demultiplexed": 43, "switches": 1012}),
])
def test_the_deck_s_c2lr_examples(cx, cy, want):
    got = c2lr.deck_census(cx, cy)
    assert {k: got[k] for k in want} == want
    assert round(got["active_area_mm2"], 1) == {16: 2.2, 256: 36.0, 506: 71.2}[got["cells"]]


@pytest.mark.parametrize("h,cx,cy,want", [
    (5, 9, 19, {"cells": 171, "zones_per_cell": 6, "qubits": 1026, "gate_zones": 855, "grid_m": 54, "grid_n": 19,
                "dynamic_electrodes": 11970, "shim_electrodes": 10260, "dynamic_dacs": 120, "shim_dacs": 81,
                "transmission_gates": 34200, "off_chip_connections": 211, "reconfiguration_steps": 222, "laser_pairs": 855}),
    (3, 13, 20, {"cells": 260, "zones_per_cell": 4, "qubits": 1040, "gate_zones": 780, "grid_m": 52, "grid_n": 20,
                 "dynamic_electrodes": 13000, "shim_electrodes": 10400, "dynamic_dacs": 120, "shim_dacs": 82,
                 "transmission_gates": 36400, "off_chip_connections": 212, "reconfiguration_steps": 184, "laser_pairs": 780}),
    (7, 8, 16, {"cells": 128, "zones_per_cell": 8, "qubits": 1024, "gate_zones": 896, "grid_m": 64, "grid_n": 16,
                "dynamic_electrodes": 11520, "shim_electrodes": 10240, "dynamic_dacs": 120, "shim_dacs": 81,
                "transmission_gates": 33280, "off_chip_connections": 211, "reconfiguration_steps": 256, "laser_pairs": 896}),
])
def test_the_deck_s_wise_examples(h, cx, cy, want):
    got = wise.census(h, cx, cy)
    assert {k: got[k] for k in want} == want
    areas = {5: (164, 86, 103), 3: (166, 91, 104), 7: (164, 83, 102)}[h]
    assert (round(got["area_active_mm2"]), round(got["area_switch_mm2"]), round(got["area_capacitor_mm2"])) == areas
    assert round(got["switch_word_us"]) == {5: 21, 3: 21, 7: 20}[h]
    assert round(got["reconfiguration_ms"]) == {5: 22, 3: 18, 7: 26}[h]


@pytest.mark.parametrize("data,stab,x,n,want", [
    (144, 144, 72, 3, {"ancillas": 72, "total_ions": 216, "smallest_ring_at_30": 8, "shuttling_paths": 72, "l_junctions": 4,
                       "dc_electrodes": 800, "dacs": 30, "moves_per_ancilla_per_round": 144, "laser_pairs": 216}),
    (225, 216, 108, 4, {"ancillas": 108, "total_ions": 333, "smallest_ring_at_30": 12, "shuttling_paths": 108, "l_junctions": 4,
                        "dc_electrodes": 1160, "dacs": 30, "moves_per_ancilla_per_round": 216, "laser_pairs": 432}),
    (625, 600, 300, 4, {"ancillas": 300, "total_ions": 925, "smallest_ring_at_30": 31, "shuttling_paths": 300, "l_junctions": 4,
                        "dc_electrodes": 3080, "dacs": 30, "moves_per_ancilla_per_round": 600, "laser_pairs": 1200}),
])
def test_the_deck_s_cyclone_examples(data, stab, x, n, want):
    got = cyclone.census(data, stab, x, n)
    assert {k: got[k] for k in want} == want
    assert cyclone.fits(data, stab // 2, x, n) and not cyclone.fits(data, stab // 2, x, n - 1)


def test_the_gate_time_law_is_flat_to_twelve_ions_and_scaled_to_the_noise_model():
    assert cyclone.chain_gate_us(2) == cyclone.chain_gate_us(11) == pytest.approx(70.0)
    assert cyclone.chain_gate_us(15) == pytest.approx(70 * (13.33 * 15 - 54) / 100)
    assert cyclone.chain_gate_us(30) > 3 * cyclone.chain_gate_us(12)


def test_the_families_are_the_deck_s_three_and_their_sizes_the_deck_s():
    """The deck's three, since 2026-11-19 Helios and a conveyor, and since 2026-11-23 the default
    QCCD grid (the team's comment: "add default QCCD architecture")."""
    import families
    assert families.FAMILIES == ("Grid", "C2LR", "WISE", "Cyclone", "Helios", "Conveyor")
    assert set(families.RULES) == set(families.FAMILIES) == set(families.COLOURS)
    assert all("R34" in __import__("qccd.ruleset", fromlist=["load"]).load(s).ids for s in families.RULES.values())
    for code in ("surface3", "surface7", "color5", "bb72", "hgp58"):
        meta = json.loads((GOAL / "codes" / f"{code}_z" / "meta.json").read_text(encoding="utf-8"))
        # Helios's floorplan is fixed: one point where the code's qubits fit its 98, none where not
        assert len(families.points_for("Helios", meta)) == (1 if meta["ions"] <= families.HELIOS_QUBITS else 0), code
        # a conveyor's loops have a slot for every ancilla, and a trap room for its data and one visitor:
        # however many loops pass it, a gate runs only in a full dock (R43), so it is sized for one
        data = meta["ions"] - meta["n_ancilla"]
        for p in families.points_for("Conveyor", meta):
            traps, loops, cap = (p["params"][k] for k in ("traps", "loops", "capacity"))
            assert traps % 2 == 0 and traps * loops >= meta["n_ancilla"] and traps * (cap - 1) >= data, p["name"]
        assert families.points_for("Conveyor", meta), code
        for p in families.points_for("Grid", meta):
            assert 2 * p["params"]["a"] * p["params"]["b"] - p["params"]["a"] - p["params"]["b"] >= 1.1 * meta["ions"], p["name"]
    for code in ("surface3", "surface7", "color5", "bb72", "hgp58"):
        meta = json.loads((GOAL / "codes" / f"{code}_z" / "meta.json").read_text(encoding="utf-8"))
        ions, anc = meta["ions"], meta["n_ancilla"]
        for p in families.points_for("Cyclone", meta):
            x, n = p["params"]["x"], p["params"]["n"]
            assert x % 2 == 0 and n <= 30 and x * n >= ions and cyclone.fits(ions - anc, anc, x, n), p["name"]
            assert x >= anc, p["name"]                  # Y6: a trap for every ancilla
        for p in families.points_for("WISE", meta):
            assert wise.gate_zones(**p["params"]) >= 1.1 * ions, p["name"]
        for p in families.points_for("C2LR", meta):
            assert 2 * p["params"]["a"] * p["params"]["b"] - p["params"]["a"] - p["params"]["b"] >= 1.1 * ions, p["name"]
            assert p["species"] == "Yb-Ba"


# ------------------------------------------------------------------ the three compilers


def _compile(family: str, tmp: Path):
    import boards
    import sweep
    exp = boards.experiment("surface3")
    point = {"C2LR": {"family": "C2LR", "name": "c2lr5x4", "generator": "grid", "params": {"a": 5, "b": 4}, "species": "Yb-Ba"},
             "WISE": {"family": "WISE", "name": "wise_h3_3x3", "generator": "wise", "params": {"h": 3, "cx": 3, "cy": 3}},
             "Cyclone": {"family": "Cyclone", "name": "cyclone8_n3", "generator": "cyclone", "params": {"x": 8, "n": 3}},
             "Conveyor": {"family": "Conveyor", "name": "conveyor10_2L", "generator": "conveyor",
                          "params": {"traps": 10, "loops": 2, "capacity": 2}}}[family]
    work = tmp / family
    work.mkdir()
    arch_p = work / "device.arch.json"
    arch_p.write_text(json.dumps(sweep.device_doc(point, exp)), encoding="utf-8")
    cooled, cert_p = sweep.compile_point(point, exp, arch_p, work)
    arch = Architecture.from_json(json.loads(arch_p.read_text(encoding="utf-8")))
    return exp, arch, TSIR.load(str(cooled)), json.loads(cert_p.read_text(encoding="utf-8")), work


@pytest.fixture(scope="module", params=["C2LR", "WISE", "Cyclone", "Conveyor"])
def compiled(request, tmp_path_factory):
    return (request.param, *_compile(request.param, tmp_path_factory.mktemp("deck")))


@pytest.fixture(scope="module")
def wise_prog(tmp_path_factory):
    return _compile("WISE", tmp_path_factory.mktemp("w"))


@pytest.fixture(scope="module")
def cyclone_prog(tmp_path_factory):
    return _compile("Cyclone", tmp_path_factory.mktemp("c"))


def _judge(rs_name, prog, arch, cert):
    rs = load_rules(rs_name)
    exe = programme_execution(prog, arch, corrected_model(TABLE), circuit=circuit_of_certificate(cert),
                              rule_config=legacy_config(rs) or None, check_metrics=False)
    return {x.id: x.count for x in check(rs, exe).results if x.verdict == FAILS}


def test_each_family_keeps_its_own_rule_set(compiled):
    import families
    family, _exp, arch, prog, cert, _work = compiled
    assert _judge(families.RULES[family], prog, arch, cert) == {}


def test_the_certificate_checker_finds_the_circuit_s_order_kept(compiled):
    """The independent word on what the compilers did: every op in its place on every qubit."""
    _family, _exp, _arch, _prog, _cert, work = compiled
    done = subprocess.run([sys.executable, str(ROOT / "Compiler" / "bridge" / "check_cert.py"), str(work / "prog"),
                           "--qasm", str(work / "circuit.qasm"), "--arch", str(work / "device.arch.json"), "--json"],
                          capture_output=True, text=True, cwd=ROOT)
    got = json.loads(done.stdout)
    assert got["order"] == "ok" and got["transport"] == "ok", done.stdout[-400:]


def test_the_noiseless_program_is_the_experiment(compiled):
    from qccd.qec import evaluate_memory
    _family, exp, _arch, _prog, cert, work = compiled
    rep = evaluate_memory(str(work / "prog.cooled.tsir.json"), str(work / "device.arch.json"), exp, noise_id="qccd-noise@3",
                          cert=cert, ler_budget={"decoder": "pymatching", "max_shots": 2000, "max_errors": 5}, seed=1)
    assert rep["check"]["ok"], rep["check"]


def test_a_readout_run_reads_together_but_gates_keep_their_layers():
    src = """OPENQASM 2.0;
qreg q[3];
creg c[2];
h q[0];
h q[1];
h q[2];
cx q[1],q[2];
cx q[0],q[1];
measure q[1] -> c[0];
reset q[1];
measure q[2] -> c[1];
reset q[2];
h q[0];
"""
    ops = c2lr_router.parse_qasm(src)[1]
    gates = lambda lays: [[o.name for o in lay if o.name not in ("measure", "reset")] for lay in lays]  # noqa: E731
    got = c2lr_router.layers_reading_together(ops)
    # the gates' layers are `layers`' own; only the readouts close up
    assert gates(got)[:3] == gates(c2lr_router.layers(ops))[:3] == [["h", "h", "h"], ["cx"], ["cx"]]
    run = c2lr_router.parse_qasm('OPENQASM 2.0;\nqreg q[3];\ncreg c[3];\n' + "".join(
        f"measure q[{q}] -> c[{q}];\nreset q[{q}];\n" for q in range(3)))[1]
    count = lambda lays: sum(any(o.name == "measure" for o in lay) for lay in lays)  # noqa: E731
    assert count(c2lr_router.layers(run)) == 3 and count(c2lr_router.layers_reading_together(run)) == 1
    # every qubit keeps its sequence, in any case
    for q in range(3):
        want = [o.i for o in ops if q in o.qubits]
        assert [o.i for lay in got for o in lay if q in o.qubits] == want


# ------------------------------------------------------------------ what each new rule catches


def _forged(prog: TSIR, change) -> TSIR:
    out = TSIR.from_json(copy.deepcopy(prog.to_json()))
    change(out)
    return out


def _first(prog: TSIR, pred):
    return next(i for i in prog.instructions if pred(i))


def test_w2_catches_a_step_outside_its_kind(wise_prog):
    _exp, arch, prog, cert, _work = wise_prog
    def change(p):
        ins = _first(p, lambda i: i.cls == "wise_h0_a")
        ins_i = p.instructions.index(ins)
        p.instructions[ins_i] = replace(ins, cls="wise_h1_a")
    assert "W2" in _judge("wise", _forged(prog, change), arch, cert)


def test_w10_catches_two_angles_in_one_layer(wise_prog):
    _exp, arch, prog, cert, _work = wise_prog
    def change(p):
        i = p.instructions.index(_first(p, lambda x: x.gate == "R" and len(x.ions) >= 2))
        ins = p.instructions[i]
        params = list(ins.params)
        params[0] = (params[0][0] + 0.1,) + tuple(params[0][1:])
        p.instructions[i] = replace(ins, params=tuple(params))
    assert "W10" in _judge("wise", _forged(prog, change), arch, cert)


def test_w11_catches_a_reconfiguration_with_no_shim_charge(wise_prog):
    _exp, arch, prog, cert, _work = wise_prog
    def change(p):
        i = p.instructions.index(_first(p, lambda x: (x.meta or {}).get("kind") == "shim_charge"))
        del p.instructions[i]
    assert "W11" in _judge("wise", _forged(prog, change), arch, cert)
    cheap = copy.deepcopy(arch.to_json())
    cheap["primitives"]["ms_gate"]["us"] = 70
    assert "W11" in _judge("wise", prog, Architecture.from_json(cheap), cert)


def test_w1_catches_a_pair_left_together(wise_prog):
    _exp, arch, prog, cert, _work = wise_prog
    def change(p):
        i = p.instructions.index(_first(p, lambda x: (x.meta or {}).get("kind") == "split_after_gate"))
        ins = p.instructions[i]
        p.instructions.insert(i, Instruction(id=p.next_id(), type="reset", ions=(ins.participants[0].ion,)))
    assert "W1" in _judge("wise", _forged(prog, change), arch, cert)


def test_y2_and_y3_catch_data_moved_and_an_ancilla_left_behind(cyclone_prog):
    _exp, arch, prog, cert, _work = cyclone_prog
    def move_data(p):
        i = p.instructions.index(_first(p, lambda x: x.type == "simd"))
        ins = p.instructions[i]
        d = p.meta["data_ions"][0]
        here = next(v for k, v in p.instructions[0].placement.items() if k == d)
        slots = list(arch.device.loop_slots(next(iter(arch.device.loops))))
        away = slots[(slots.index(here) + 1) % len(slots)]
        p.instructions[i] = replace(ins, participants=ins.participants + (Participant(d, here, away),))
    assert "Y2" in _judge("cyclone-deck", _forged(prog, move_data), arch, cert)
    def leave_one(p):
        i = p.instructions.index(_first(p, lambda x: x.type == "simd"))
        ins = p.instructions[i]
        p.instructions[i] = replace(ins, participants=ins.participants[1:])
    # what stays behind makes the next hop wrong as well, so the replay may refuse it: either way it is not a design
    from qccd.verify.replay import ReplayError
    try:
        assert "Y3" in _judge("cyclone-deck", _forged(prog, leave_one), arch, cert)
    except ReplayError:
        pass


def test_y5_every_trap_holds_the_same_number_of_ions(cyclone_prog):
    """Y5 (the team's comment of 2026-11-23): one set of waveforms is broadcast to every trap, so
    every trap holds the same number of ions after every step, spare ions filling a trap that would
    be short.  A ring one ion short breaks it."""
    from collections import Counter
    _exp, arch, prog, cert, _work = cyclone_prog
    assert "Y5" not in _judge("cyclone-deck", prog, arch, cert)
    sites = list(arch.device.loop_slots(next(iter(arch.device.loops))))
    held = Counter(prog.instructions[0].placement.values())
    for ins in prog.instructions:
        if ins.type == "simd":
            for p in ins.participants:
                held[p.src] -= 1
                held[p.dst] += 1
            assert len({held[s] for s in sites}) == 1, ins.id
    def drop_a_spare_or_data(p):
        init = p.instructions[0]
        gone = (p.meta.get("spare_ions") or p.meta["data_ions"])[0]
        place = {k: v for k, v in init.placement.items() if k != gone}
        p.instructions[0] = replace(init, placement=place, quanta={k: v for k, v in init.quanta.items() if k != gone})
        p.instructions[:] = [i if i.type != "simd" else replace(i, participants=tuple(q for q in i.participants if q.ion != gone))
                             for i in p.instructions]
    from qccd.verify.replay import ReplayError
    try:
        assert "Y5" in _judge("cyclone-deck", _forged(prog, drop_a_spare_or_data), arch, cert)
    except ReplayError:
        pass
    # every even ring in range is swept, level or not (since 2026-12-04): from a trap an ancilla
    # (Y6) up to a trap a data qubit, six at most; a ring that is not level carries its spares
    from qccd.arch import cyclone
    assert cyclone.traps_for(25, 24) == [(24, 3), (26, 2)]
    assert cyclone.spares(25, 24, 24) == (23, 0) and cyclone.spares(25, 24, 26) == (1, 2)
    assert cyclone.traps_for(58, 42) == [(42, 3), (44, 3), (48, 3), (50, 3), (54, 3), (58, 2)]
    assert [x for x, _n in cyclone.traps_for(72, 72)] == [72]
    assert cyclone.spares(7, 3, 2) == (1, 1)


def test_y6_a_ring_has_a_trap_for_every_ancilla(cyclone_prog, tmp_path):
    """Y6 (Ke's rule for the final run, 2026-11-30): a Cyclone ring has at least as many traps as
    the code has ancilla qubits.  Surface d=3's 8 ancillas on 8 traps hold it; on 4 traps of 5 ions
    (Y1-Y5 hold there) it fails, and the spares that level a ring are not counted as ancillas."""
    import boards
    import sweep
    _exp, arch, prog, cert, _work = cyclone_prog
    assert len(list(arch.device.loop_slots(next(iter(arch.device.loops))))) == 8
    assert "Y6" not in _judge("cyclone-deck", prog, arch, cert)
    exp = boards.experiment("surface3")
    point = {"family": "Cyclone", "name": "cyclone4_n5", "generator": "cyclone", "params": {"x": 4, "n": 5}}
    arch_p = tmp_path / "device.arch.json"
    arch_p.write_text(json.dumps(sweep.device_doc(point, exp)), encoding="utf-8")
    cooled, cert_p = sweep.compile_point(point, exp, arch_p, tmp_path)
    small = Architecture.from_json(json.loads(arch_p.read_text(encoding="utf-8")))
    got = _judge("cyclone-deck", TSIR.load(str(cooled)), small, json.loads(cert_p.read_text(encoding="utf-8")))
    assert "Y6" in got and not {"Y1", "Y2", "Y3", "Y4", "Y5"} & set(got), got
    # colour d=3 has 3 ancillas: a ring of 4 levels them with one rotating spare, which is no ancilla
    exp3 = boards.experiment("color3")
    pt3 = {"family": "Cyclone", "name": "cyclone4_n3", "generator": "cyclone", "params": {"x": 4, "n": 3}}
    w3 = tmp_path / "c3"
    w3.mkdir()
    a3 = w3 / "device.arch.json"
    a3.write_text(json.dumps(sweep.device_doc(pt3, exp3)), encoding="utf-8")
    cooled3, cert3 = sweep.compile_point(pt3, exp3, a3, w3)
    prog3 = TSIR.load(str(cooled3))
    assert prog3.meta.get("spare_ions")
    assert "Y6" not in _judge("cyclone-deck", prog3, Architecture.from_json(json.loads(a3.read_text(encoding="utf-8"))),
                              json.loads(cert3.read_text(encoding="utf-8")))
    # and the sweep only offers rings that hold it
    import families
    for code in ("surface3", "surface5", "color3", "color5", "color7", "hgp58", "bb72"):
        meta = json.loads((GOAL / "codes" / f"{code}_z" / "meta.json").read_text(encoding="utf-8"))
        pts = families.points_for("Cyclone", meta)
        assert pts and all(p["params"]["x"] >= meta["n_ancilla"] for p in pts), code


def test_r39_a_conveyor_loop_turns_as_one(tmp_path):
    """R39 (the team's comment of 2026-11-20): when a step carries an ion along a loop, every ion
    standing on that loop goes with it.  Goal 3's conveyor does; leave one behind and it does not."""
    _exp, arch, prog, cert, _work = _compile("Conveyor", tmp_path)
    assert _judge("conveyor-deck", prog, arch, cert) == {}
    loops = {lid: list(arch.device.loop_slots(lid)) for lid in arch.device.loops}
    def rides_together(i):
        return i.cls == "conveyor" and len(i.participants) >= 2
    def leave_one(p):
        k = p.instructions.index(_first(p, rides_together))
        ins = p.instructions[k]
        p.instructions[k] = replace(ins, participants=ins.participants[1:])
    assert any(set(s) >= {q.src for q in _first(prog, rides_together).participants} for s in loops.values())
    from qccd.verify.replay import ReplayError
    try:
        assert "R39" in _judge("conveyor-deck", _forged(prog, leave_one), arch, cert)
    except ReplayError:
        pass


def _conveyor(tmp: Path, traps: int, loops: int, capacity: int):
    """Goal 3's Conveyor point of that size on surface d=3, compiled as the final run compiles it."""
    import boards
    import sweep
    exp = boards.experiment("surface3")
    point = {"family": "Conveyor", "name": f"conveyor{traps}_{loops}L", "generator": "conveyor",
             "params": {"traps": traps, "loops": loops, "capacity": capacity}, "speed_m_s": sweep.FINAL_SPEED}
    arch_p = tmp / "device.arch.json"
    arch_p.write_text(json.dumps(sweep.device_doc(point, exp)), encoding="utf-8")
    cooled, cert_p = sweep.compile_point(point, exp, arch_p, tmp)
    arch = Architecture.from_json(json.loads(arch_p.read_text(encoding="utf-8")))
    return arch, TSIR.load(str(cooled)), json.loads(cert_p.read_text(encoding="utf-8"))


def _site_corners(arch) -> set[str]:
    dev = arch.device
    return {c for lid in dev.loops for c in dev.corners(lid) if dev.nodes[c].kind == "site"}


def _empty_programme(arch):
    prog = TSIR(name="x", arch_spec="a")
    first = next(n for n, v in arch.device.nodes.items() if v.kind == "site")
    prog.add(Instruction(type="init", id=prog.next_id(), placement={"q0": first}, quanta={"q0": 0.0}))
    return prog, {"circuit_ops": [], "map": {"0": "q0"}}


def _loop_turning_on_its_slots(doc: dict, lid: str = "L0") -> dict:
    """The sandwich as it was drawn before 2026-12-02: loop `lid` turns on its end slots, its
    corner junctions gone."""
    out = copy.deepcopy(doc)
    geo = out["geometry"]
    bends = {n["id"] for n in geo["nodes"] if n["id"].startswith(lid + "C")}
    loop = next(lp for lp in geo["loops"] if lp["id"] == lid)
    slots = [n for n in loop["nodes"] if n not in bends]
    geo["nodes"] = [n for n in geo["nodes"] if n["id"] not in bends]
    geo["segments"] = [s for s in geo["segments"] if not set(s["ends"]) & bends and s.get("loop") != lid]
    for k in range(len(slots)):
        a, b = slots[k], slots[(k + 1) % len(slots)]
        geo["segments"].append({"id": f"{lid}E{k}", "ends": [a, b], "length": 1.0, "capacity": 1, "loop": lid,
                                "labels": ["rail"]})
    loop["nodes"] = slots
    for n in geo["nodes"]:
        n.pop("corner", None)
        n.pop("degree", None)
    for s in geo["segments"]:
        s.pop("corner_endpoints", None)
    return out


@pytest.mark.parametrize("traps, loops, capacity", [(10, 1, 2), (10, 2, 2)])
def test_r40_a_conveyor_loop_turns_on_bends_not_on_trapping_sites(traps, loops, capacity, tmp_path):
    """R40 (Ke Sun, Debug page, 2026-12-02): no trapping site on a corner of a ring.  Goal 3's
    conveyor turns every loop on four bare bends, one step beyond its end slots, and still has a
    slot facing every data trap; the drawing before, whose inner loop turned on four of its slots
    (conveyor10_1L's L0S0, L0S4, L0S5, L0S9), fails R40 four times."""
    import sweep
    point = {"family": "Conveyor", "name": f"conveyor{traps}_{loops}L", "generator": "conveyor",
             "params": {"traps": traps, "loops": loops, "capacity": capacity}, "speed_m_s": sweep.FINAL_SPEED}
    doc = sweep.device_doc(point, None)
    arch = Architecture.from_json(doc)
    dev = arch.device
    assert _site_corners(arch) == set()
    for lid in dev.loops:
        corners = dev.corners(lid)
        assert len(corners) == 4 and all(dev.is_bend(c) for c in corners), lid
        assert len(dev.loop_slots(lid)) == traps, "a slot facing every data trap"
    prog, cert = _empty_programme(arch)
    assert "R40" not in _judge("conveyor-deck", prog, arch, cert)
    old = Architecture.from_json(_loop_turning_on_its_slots(doc))
    assert _site_corners(old) == {"L0S0", f"L0S{traps // 2 - 1}", f"L0S{traps // 2}", f"L0S{traps - 1}"}
    prog, cert = _empty_programme(old)
    assert _judge("conveyor-deck", prog, old, cert).get("R40") == 4


@pytest.mark.parametrize("traps, loops, capacity", [(10, 1, 2), (10, 2, 2)])
def test_r41_gates_run_only_in_docks(traps, loops, capacity, tmp_path):
    """R41 (Ke Sun, Debug page, 2026-12-02): gates run only in docks, never in the ring.  A loop's
    slots declare no gate laser, so the docks are the machine's only gate sites; the router carries
    an ancilla's one-qubit gates down with it, and every gate of the program, frame changes
    included, plays on ions in a data trap.  A gate played on a riding ancilla fails R41 and R6."""
    arch, prog, cert = _conveyor(tmp_path, traps, loops, capacity)
    dev = arch.device
    gate_sites = {n for n, v in dev.nodes.items() if v.zone_type and arch.zone(v.zone_type).get("gate")}
    assert gate_sites == {f"D{k}" for k in range(traps)}
    assert _judge("conveyor-deck", prog, arch, cert) == {}
    on_loop = {n for lp in dev.loops.values() for n in lp.nodes}
    pos: dict[str, str] = {}
    gates = 0
    for ins in prog.instructions:
        if ins.type == "init":
            pos.update(ins.placement)
        for p in ins.participants:
            pos[p.ion] = p.dst
        if ins.type == "gate":
            ions = [i for pair in ins.pairs for i in pair] if ins.pairs else list(ins.ions)
            assert not any(pos[i] in on_loop for i in ions), ins
            gates += 1
    assert gates > 0
    # an X check's ancilla plays its Hadamards in the trap, not on its slot
    anc = next(i for i in pos if i not in prog.meta["data_ions"])
    start = next(k for k, i in enumerate(prog.instructions) if i.type == "init")
    pulse = next(i for i in prog.instructions if i.type == "gate" and not i.pairs and i.gate != "VZ")

    def on_a_slot(p):
        p.instructions.insert(start + 1, replace(pulse, id=p.next_id(), ions=(anc,), params=(pulse.params[0],)))
    got = _judge("conveyor-deck", _forged(prog, on_a_slot), arch, cert)
    assert "R41" in got and "R6" in got, got


@pytest.mark.parametrize("traps, loops, capacity", [(10, 1, 2), (10, 2, 2), (6, 2, 3)])
def test_r43_a_gate_runs_only_in_a_full_dock(traps, loops, capacity, tmp_path):
    """R43 (Ke Sun, Debug page, 2026-12-03): a dock's lasers are fixed, and its ions line up with
    them only when it holds its capacity, so a gate runs in a dock only while it is full.  A data
    trap is sized for its data and one visitor however many loops pass it, and spare ions fill the
    traps a code's data leave short: surface d=3's nine data in six traps of two leave three traps
    one short.  Every gate of the program then starts in a full trap.  The sizing before, room for
    a visitor a loop, leaves every two-loop trap one short when its gate runs."""
    arch, prog, cert = _conveyor(tmp_path, traps, loops, capacity)
    dev = arch.device
    assert _judge("conveyor-deck", prog, arch, cert) == {}
    spares = prog.meta.get("spare_ions", [])
    init = next(i for i in prog.instructions if i.type == "init")
    held = {}
    for ion, site in init.placement.items():
        held[site] = held.get(site, 0) + 1
    data_traps = {f"D{k}" for k in range(traps)}
    # every data trap starts with its capacity less the one visitor, spares making up the difference
    assert all(held.get(t, 0) == dev.nodes[t].capacity - 1 for t in data_traps), held
    assert len(spares) == traps * (capacity - 1) - 9
    assert set(spares) <= set(prog.meta["data_ions"]) and not set(spares) & set(prog.meta["qubit_map"].values())
    pos = dict(init.placement)
    gates = 0
    for ins in prog.instructions:
        for p in ins.participants:
            pos[p.ion] = p.dst
        if ins.type == "gate":
            site = pos[(ins.pairs[0][0] if ins.pairs else ins.ions[0])]
            assert sum(v == site for v in pos.values()) == dev.nodes[site].capacity, ins
            gates += 1
    assert gates > 0
    if loops == 2:
        # a visitor a loop, as the family sized its traps before: never full when a gate runs
        big = copy.deepcopy(arch.to_json())
        for node in big["geometry"]["nodes"]:
            if node["id"] in data_traps:
                node["capacity"] = node.get("capacity", capacity) + 1
        for z in big.get("zone_types", {}).values():
            if "capacity" in z and z["capacity"] == capacity:
                z["capacity"] = capacity + 1
        assert _judge("conveyor-deck", prog, Architecture.from_json(big), cert).get("R43", 0) > 0


def test_r43_a_data_qubit_s_own_gate_waits_for_the_visitor_it_leads_to(tmp_path):
    """A logical operation prepares data qubits with a gate of their own (the `h` that sets a patch to
    |+> before a merge).  Alone in its trap a data qubit is one ion short of the trap's capacity, so
    with full docks its gate waits for the visitor it leads to and plays in the full trap, before the
    two-qubit gate and in the qubit's own order.  The program passes `conveyor-deck`, R43 and the
    circuit's order (R10) included, as Goal 3's memories do."""
    import boards
    import sweep
    exp = boards.experiment("surface3")
    head, body = exp.qasm.split("creg", 1)
    decl, rest = body.split("\n", 1)
    exp = replace(exp, qasm=head + "creg" + decl + "\n" + "".join(f"h q[{q}];\n" for q in range(exp.n_data)) + rest)
    point = {"family": "Conveyor", "name": "conveyor10_2L", "generator": "conveyor",
             "params": {"traps": 10, "loops": 2, "capacity": 2}, "speed_m_s": sweep.FINAL_SPEED}
    arch_p = tmp_path / "device.arch.json"
    arch_p.write_text(json.dumps(sweep.device_doc(point, exp)), encoding="utf-8")
    cooled, cert_p = sweep.compile_point(point, exp, arch_p, tmp_path)
    arch = Architecture.from_json(json.loads(arch_p.read_text(encoding="utf-8")))
    prog, cert = TSIR.load(str(cooled)), json.loads(cert_p.read_text(encoding="utf-8"))
    assert _judge("conveyor-deck", prog, arch, cert) == {}
    data = {prog.meta["qubit_map"][str(q)] for q in range(exp.n_data)}
    pos: dict[str, str] = {}
    own = set()
    for ins in prog.instructions:
        if ins.type == "init":
            pos.update(ins.placement)
        for p in ins.participants:
            pos[p.ion] = p.dst
        if ins.type == "gate" and not ins.pairs and ins.gate != "VZ":
            for ion in set(ins.ions) & data:
                assert sum(v == pos[ion] for v in pos.values()) == arch.device.nodes[pos[ion]].capacity, ins
                own.add(ion)
    assert own == data


def test_a_two_loop_conveyor_is_compiled_for_the_reading_of_its_rule_set(tmp_path):
    """A trap between two conveyor loops moves its ions one of two ways (`qccd.verify.rules.is_lane_dock`),
    and a rule set says which with `lane_dock`.  Goal 3's point is compiled for a translation and judged
    by `conveyor-deck`: an ion leaves a trap for one loop as another enters it from the other loop, which
    mirrored docks cannot do, so `conveyor-mirror-deck` refuses that programme by R22.  The same circuit
    compiled for mirrored docks (`lane_dock="mirror"`) passes `conveyor-mirror-deck`, rule for rule."""
    import boards
    import sweep
    from qccd.compile import conveyor_router
    (tmp_path / "translate").mkdir()
    arch, prog, cert = _conveyor(tmp_path / "translate", 6, 2, 3)
    assert _judge("conveyor-deck", prog, arch, cert) == {}
    assert set(_judge("conveyor-mirror-deck", prog, arch, cert)) == {"R22"}
    exp = boards.experiment("surface3")
    work = tmp_path / "mirror"
    work.mkdir()
    arch_p = work / "device.arch.json"
    arch_p.write_text((tmp_path / "translate" / "device.arch.json").read_text(encoding="utf-8"), encoding="utf-8")
    cooled, cert_p = conveyor_router.compile_with_router(exp.qasm, arch_p, work, n_data=exp.n_data, table=sweep.TABLE,
                                                         lazy_cooling=True, pack=True, full_docks=True,
                                                         lane_dock="mirror")
    mirrored, cert_m = TSIR.load(str(cooled)), json.loads(cert_p.read_text(encoding="utf-8"))
    assert _judge("conveyor-mirror-deck", mirrored, arch, cert_m) == {}


def test_the_rule_words_run_in_the_debug_page_s_python():
    """The Debug page's bundle holds no compiler, so a word that needs one fails there on WISE alone."""
    from qccd.site.debugpage import PY_PACKAGES
    assert "compile" not in PY_PACKAGES and {"ruleset", "arch"} <= set(PY_PACKAGES)
    src = (ROOT / "qccd" / "ruleset" / "transport.py").read_text(encoding="utf-8")
    assert "..compile" not in src and "qccd.compile" not in src
    for mod in ("wise.py", "cyclone.py"):
        text = (ROOT / "qccd" / "arch" / mod).read_text(encoding="utf-8")
        assert "..compile" not in text, mod


def test_y1_and_y4_read_the_device():
    from qccd.api import Machine
    ring = Architecture.from_json(cyclone.device_doc(8, 4))
    grid = copy.deepcopy(Machine.grid(3, 3, name="g").arch.to_json())
    grid["geometry"]["params"]["family"] = "cyclone"
    for rid, doc, ok in (("Y1", ring.to_json(), True), ("Y1", grid, False)):
        prog = TSIR(name="x", arch_spec="a")
        arch = Architecture.from_json(doc)
        first = next(n for n, v in arch.device.nodes.items() if v.kind == "site")
        prog.add(Instruction(type="init", id=prog.next_id(), placement={"q0": first}, quanta={"q0": 0.0}))
        got = _judge("cyclone-deck", prog, arch, {"circuit_ops": [], "map": {"0": "q0"}})
        assert (rid not in got) == ok, (rid, doc["name"])
    big = copy.deepcopy(ring.to_json())
    big["zone_types"]["trap"]["capacity"] = 31
    for node in big["geometry"]["nodes"]:
        if node.get("kind") == "site":
            node["capacity"] = 31
    arch = Architecture.from_json(big)
    prog = TSIR(name="x", arch_spec="a")
    prog.add(Instruction(type="init", id=prog.next_id(), placement={"q0": "S0"}, quanta={"q0": 0.0}))
    assert "Y4" in _judge("cyclone-deck", prog, arch, {"circuit_ops": [], "map": {"0": "q0"}})
    with pytest.raises(ValueError):
        cyclone.device_doc(8, 31)
    with pytest.raises(ValueError):
        cyclone.device_doc(7, 4)


# ------------------------------------------------------------------ the prices


def _us(prog, arch, ins_pred):
    from qccd.verify.replay import replay
    res = replay(prog, arch, corrected_model(TABLE), check_rules=False, keep_cycles=True)
    by_id = {i.id: i for i in prog.instructions}
    return [c.t1 - c.t0 for c in res.cycles if ins_pred(by_id[c.instr_id])]


def test_wise_prices_are_the_deck_s(wise_prog):
    _exp, arch, prog, _cert, _work = wise_prog
    uniq = lambda pred: set(round(u, 6) for u in _us(prog, arch, pred))  # noqa: E731
    # T6: 385 us for a 1q layer, the noise model's 70 + 384 for a 2q layer; a shim layer has no pulse but the identity's
    assert uniq(lambda i: i.gate == "R") == {385.0}
    assert uniq(lambda i: i.gate == "MS") == {454.0}
    assert uniq(lambda i: i.gate == "VZ") == {0.0}
    assert uniq(lambda i: i.type == "measure") == {120.0 + 384}       # the table's readout and reset (qccd-physics@7 on)
    assert uniq(lambda i: i.type == "reset") == {10.0 + 384}
    assert uniq(lambda i: i.type == "cool") == {3000.0}
    # T1: a merge or split half between neighbours is t0 / 2; a pair trades its ions by a merge half, a
    # physical swap at the machine's in-chain price and a split half (R44: no step passes two ions)
    assert uniq(lambda i: str(i.cls).startswith(("wise_h0_", "wise_h1_"))) == {50.0}
    assert uniq(lambda i: str(i.cls).startswith("wise_v")) == {150.0}      # between rows: rails and junction zones
    assert uniq(lambda i: i.type == "swap") == {200.0}
    assert not any(i.type == "simd" and len({p.src for p in i.participants} & {p.dst for p in i.participants})
                   for i in prog.instructions)                              # no step moves into a zone another leaves


def test_cyclone_prices_are_the_deck_s(cyclone_prog):
    _exp, arch, prog, _cert, _work = cyclone_prog
    from qccd.verify.replay import replay
    g = cyclone.chain_gate_us(3)
    assert g == pytest.approx(70.0)
    uniq = {round(u, 6) for u in _us(prog, arch, lambda i: i.type == "simd")}
    # s + t on the slowest hop, which lockstep waits for: split 80 + merge 80 + move 10, and round the ring's
    # short side two degree-2 crossings of 10 each (T1, T2)
    assert uniq == {80 + 80 + 10 + 2 * 10}
    # the in-chain swap is a physical swap, an instruction of its own before the hop (2026-12-03): 200 us on
    # the paper's table, in place of the deck's GateSwap 3g
    assert set(_us(prog, arch, lambda i: i.type == "swap")) == {200.0}
    assert set(_us(prog, arch, lambda i: i.gate == "MS")) == {g}
    # feedback Q2: Cyclone cools by the other families' rule and time, so its ions heat and a cool takes 3 ms
    assert set(_us(prog, arch, lambda i: i.type == "cool")) == {3000.0}
    res = replay(prog, arch, corrected_model(TABLE), check_rules=False, keep_cycles=False)
    assert 0.0 < res.max_gate_quanta_seen <= 1.0


def test_c2lr_prices_are_the_deck_s():
    y, b = c2lr.C2LR_DECK["Yb-Ba"], c2lr.C2LR_DECK["Ba-Sr"]
    assert y["swap_or_stay"]["us"] == 400 and b["swap_or_stay"]["us"] == 312.5
    assert y["swap_or_stay"]["quanta_swap"] == pytest.approx(0.14) and y["swap_or_stay"]["quanta_stay"] == pytest.approx(0.035)
    assert b["swap_or_stay"]["quanta_swap"] == pytest.approx(0.135) and b["swap_or_stay"]["quanta_stay"] == pytest.approx(0.025)
    assert y["reorder_or_not"] == {**y["reorder_or_not"], "us": 93.0, "quanta": 0.007} and "reorder_or_not" not in b
    # the C2LR boards' own numbers are not these
    assert c2lr.C2LR_PHYSICS["Yb-Ba"]["swap_or_stay"]["quanta_stay"] == 0.165


def test_a_page_past_the_frame_cap_checks_the_frames_it_animates(wise_prog):
    """A page's self-check compares its own replay with the verifier's.  Past the cap it replays only its
    first frames, so the verifier's side must be those frames, not the whole programme's heat."""
    from qccd.verify.replay import replay
    from qccd.viz.render import build_view_model
    _exp, arch, prog, _cert, _work = wise_prog
    model = corrected_model(TABLE)
    res = replay(prog, arch, model)
    cap = 200
    capped = build_view_model(arch, prog, res, model, max_frames=cap)
    shown = TSIR(name=prog.name, arch_spec=prog.arch_spec)
    for ins in prog.instructions[:cap]:
        shown.add(ins)
    part = replay(shown, arch, model, check_rules=False, keep_cycles=False)
    comps = capped["checksum_components"]
    assert capped["program"]["truncated"]
    assert capped["checksum"] == {ion: round(sum(v.get(c, 0.0) for c in comps), 6) for ion, v in part.per_ion_quanta.items()}
    # the whole programme's heat is more, which is the false alarm this prevents
    whole = {ion: round(sum(v.get(c, 0.0) for c in comps), 6) for ion, v in res.per_ion_quanta.items()}
    assert max(whole.values()) > max(capped["checksum"].values())
    # a page under the cap is checked against the whole programme, as ever
    full = build_view_model(arch, prog, res, model)
    assert not full["program"]["truncated"] and full["checksum"] == whole


# ------------------------------------------------------------------ the noise model


def _stim(family_fixture) -> str:
    import sweep
    from qccd.qec.extract import extract
    _family, exp, arch, prog, cert, _work = family_fixture
    return str(extract(prog, arch, exp, noise=sweep.NOISE, cert=cert).circuit)


def test_the_physics_is_the_noise_model_s_numbers():
    from qccd.evalset import load
    p = PHYS["primitives"]
    assert (p["ms_gate"]["us"], p["measure"]["us"], p["reset"]["us"], p["cool"]["us"]) == (70, 150, 20, 3000)
    assert PHYS["heating"]["anomalous_rate_quanta_per_ms"] == 0.003
    assert p["z_gate"]["us"] == 0
    assert p["shuttle_segment"]["curve"][0]["quanta"] == 0.1 and p["split"]["curve"][0]["quanta"] == 2
    assert p["merge"]["curve"][0]["quanta"] == 0
    assert p["junction_cross"]["curve_by_degree"]["3"][0]["quanta"] == 0.014
    assert p["ms_gate"]["error_vs_quanta"] == "linear:9.5e-4"
    assert all(c["table"] == TABLE for k in ("split", "merge", "shuttle_segment") for c in p[k]["curve"])
    assert load("qccd-noise@3").clock == TABLE


def test_the_noise_text_writes_the_model_s_stim_column(compiled):
    text = _stim(compiled)
    nums = {float(x) for x in re.findall(r"(?:DEPOLARIZE[12]|X_ERROR|Z_ERROR)\(([0-9.e+-]+)\)", text)}
    close = lambda v: any(math.isclose(v, n, rel_tol=1e-6) for n in nums)  # noqa: E731
    # the two-ion gate: 5r/4 + 9.5e-4 x the excess quanta, never below the cooled baseline (a merge's quantum,
    # the paper's table, can stand between a cooling and the gate)
    two = [float(x) for x in re.findall(r"DEPOLARIZE2\(([0-9.e+-]+)\)", text)]
    base = 5 / 4 * (5.5e-4 - 1.1e-5)
    assert two and min(two) >= base * (1 - 1e-9), "2Q cooled, excluding cooling dephasing, ~6.74e-4"
    assert close(9e-5), "2Q leakage, folded"
    assert close(2.07e-5), "1Q computational"
    assert close(8.4e-6), "1Q leakage, folded"
    assert close(5e-5), "physical prep / reset"
    assert close(4.3e-4), "symmetric readout"


def test_only_wise_pays_for_the_residual_drive(compiled):
    from qccd.qec.extract import extract
    family, exp, arch, prog, cert, _work = compiled
    got = extract(prog, arch, exp, noise="qccd-noise@3", cert=cert).budget
    assert (got.get("residual_drive", 0.0) > 0) == (family == "WISE")
    if family == "WISE":
        # one layer of R on k of the 17 ions charges the other 17 - k at 1e-5, and the shim layers nothing
        pulses = [i for i in prog.instructions if i.gate == "R" and len(i.ions) > 1]
        assert got["residual_drive"] == pytest.approx(sum(17 - len(i.ions) for i in pulses) * 1e-5)


def test_the_idle_window_is_one_channel_over_the_whole_wait():
    from qccd.evalset import load
    ev = load("qccd-noise@3")
    chan = {c.name: c for c in ev.channels}
    assert "exp(0 - idle_s(i, o) / t_lin - pow(idle_s(i, o) / t_g, 2))" in chan["idle_dephasing"].text
    # the two-ion gate's excess reads the ledger, which counts from the last cooling
    assert "slope * gate_nbar(g)" in chan["ms"].text


# ------------------------------------------------------------------ the feedback (Ke, 2026-11-07)


def _ring(arch):
    dev = arch.device
    lid = next(iter(dev.loops))
    return dev, lid, list(dev.loop_slots(lid))


def test_a_ring_trap_counts_its_chain_from_the_end_toward_the_previous_trap(cyclone_prog):
    from qccd.verify.chains import frames
    _exp, arch, _prog, _cert, _work = cyclone_prog
    dev, lid, _slots = _ring(arch)
    fr = frames(dev)
    nodes = dev.loops[lid].nodes
    for i, s in enumerate(nodes):
        if dev.nodes[s].kind != "site":
            continue
        prev, nxt = nodes[i - 1], nodes[(i + 1) % len(nodes)]
        assert fr[s][dev.segment_between(s, prev).id] == 0
        assert fr[s][dev.segment_between(s, nxt).id] == 1


def test_an_ion_leaving_from_inside_its_chain_is_walked_to_its_end_by_physical_swaps(cyclone_prog):
    """Swap means a physical swap (Ke and John, 2026-12-03): two neighbours of one chain exchange places,
    200 us and 2 quanta each on the paper's table.  An ancilla at position 1 of 3 that leaves by the
    far end needs two of them, one neighbour at a time; the ions it passes keep their order."""
    from qccd.verify.chains import Chains
    from qccd.verify.replay import bend_vias
    _exp, arch, _prog, _cert, _work = cyclone_prog
    dev, lid, slots = _ring(arch)
    s0, s1 = slots[0], slots[1]
    first, last = Chains(dev).route_rails(s0, s1, bend_vias(dev, lid, 1).get(s0, ()))
    mv = [("a", s0, s1, first, last)]
    plain = Chains(dev)
    plain.start({"a": s0, "d1": s0, "d2": s0})
    assert plain.pattern(["a"]) == (3, (1,)) and plain.pattern(["a", "d2"]) == (3, (1, 3))
    assert plain.move(mv) == {"from_inside": ["a"], "at": {"a": (1, 1)}}
    paid = Chains(dev)
    paid.start({"a": s0, "d1": s0, "d2": s0})
    need = paid.exits(mv)
    assert need == {s0: [("a", "d1", 1), ("a", "d2", 2)]}
    for x, y, k in need[s0]:
        assert paid.swap([(x, y)], (k, k + 1)) == []
    assert paid.chain(s0) == ["d1", "d2", "a"]
    # the ancilla leaves from its end and enters its next trap at position 1
    assert paid.move(mv) == {"from_inside": [], "at": {"a": (3, 1)}}
    assert paid.chain(s0) == ["d1", "d2"] and paid.chain(s1) == ["a"]
    paid.start({"b": s1})
    assert paid.chain(s1) == ["a", "b"] and paid.chain(s0) == ["d1", "d2"]


def test_a_swap_exchanges_neighbours_at_the_positions_it_states(cyclone_prog):
    from qccd.verify.chains import Chains
    _exp, arch, _prog, _cert, _work = cyclone_prog
    dev, _lid, slots = _ring(arch)
    c = Chains(dev)
    c.start({"a": slots[0], "b": slots[0], "c": slots[0], "x": slots[1], "y": slots[1]})
    assert c.swap([("a", "b"), ("x", "y")], (1, 2)) == []
    assert c.chain(slots[0]) == ["b", "a", "c"] and c.chain(slots[1]) == ["y", "x"]
    # one waveform: every pair at the same two positions
    assert c.swap([("a", "c"), ("x", "y")], (2, 3)) == [
        f"swap x,y: they stand at positions 1,2 of {slots[1]}, not at 2,3"]
    c2 = Chains(dev)
    c2.start({"a": slots[0], "b": slots[0], "c": slots[0], "x": slots[1]})
    assert "not next to each other" in c2.swap([("a", "c")])[0]
    assert "not in one chain" in c2.swap([("a", "x")])[0]
    assert "neighbouring positions" in c2.swap([("a", "b")], (1, 3))[0]
    assert "a second pair" in c2.swap([("a", "b"), ("b", "c")])[0]


def test_plan_rounds_packs_each_trap_s_swaps_into_broadcast_steps():
    from qccd.verify.chains import plan_rounds
    seqs = {"T1": [("a", "d1", 1), ("a", "d2", 2)],
            "T2": [("b", "e2", 2)],
            "T3": [("c", "f1", 1), ("c", "f2", 2)]}
    steps = plan_rounds(seqs)
    # one pair of positions a step; every trap keeps its own order; nothing is left out
    assert all(len({k for _a, _b, k in st}) == 1 for st in steps)
    assert [x for st in steps for x in st if x in seqs["T1"]] == seqs["T1"]
    assert sorted(x for st in steps for x in st) == sorted(x for v in seqs.values() for x in v)
    assert steps == [[("a", "d1", 1), ("c", "f1", 1)], [("a", "d2", 2), ("b", "e2", 2), ("c", "f2", 2)]]


def test_every_rule_set_judges_the_in_chain_swap(cyclone_prog):
    """R42, core since 2026-12-03 (Cyclone's Y7 from 2026-12-01): an ion leaves its chain from its end.
    Cyclone's router writes the physical swaps that bring each ancilla there, as `swap` instructions;
    a programme without them moves ancillas out of the middle of their chains, and R42 sees it."""
    _exp, arch, prog, cert, _work = cyclone_prog
    swaps = [i for i in prog.instructions if i.type == "swap"]
    assert swaps, "the router writes its swaps before the rotations that need them"
    assert all(i.at and i.at[1] == i.at[0] + 1 for i in swaps)
    assert "R42" in load_rules("cyclone-deck").ids and "R42" not in _judge("cyclone-deck", prog, arch, cert)
    def unpay(p):
        p.instructions = [i for i in p.instructions if i.type != "swap"]
    got = _judge("cyclone-deck", _forged(prog, unpay), arch, cert)
    assert got.get("R42", 0) > 0, got



def test_the_chain_order_keeps_every_ion_through_a_placement_it_missed(cyclone_prog):
    from qccd.verify.chains import Chains
    _exp, arch, _prog, _cert, _work = cyclone_prog
    dev, _lid, slots = _ring(arch)
    c = Chains(dev)
    c.start({"a": slots[0]})
    # "z" was never placed: its move still lands it, and "a" moving where it already is changes nothing
    c.move([("z", slots[1], slots[2], None, None), ("a", slots[0], slots[0], None, None)])
    assert c.chain(slots[2]) == ["z"] and c.chain(slots[0]) == ["a"]
    # an ion the order holds in the wrong place is moved, not copied
    c.at["a"] = slots[0]
    c.move([("a", slots[3], slots[2], None, None)])
    assert sorted(c.chain(slots[2])) == ["a", "z"] and c.chain(slots[0]) == []
    # an ion listed twice in one step (R8's to refuse) moves once, by its first listing, and nothing raises
    c.move([("a", slots[2], slots[3], None, None), ("a", slots[2], slots[1], None, None)])
    assert c.chain(slots[3]) == ["a"] and c.chain(slots[1]) == []

def _two_traps(arch, ions):
    dev, _lid, slots = _ring(arch)
    prog = TSIR(name="x", arch_spec="a")
    placement = {i: slots[k] for i, k in ions}
    prog.add(Instruction(type="init", id=prog.next_id(), placement=placement, quanta={i: 0.0 for i in placement}))
    return prog, {"circuit_ops": [], "map": {str(n): i for n, i in enumerate(placement)}}


def test_r34_refuses_two_chain_positions_in_one_laser_step(cyclone_prog):
    _exp, arch, _prog, _cert, _work = cyclone_prog
    half = (math.pi / 2, 0.0)
    for ions, ok in ((("a", "c"), True), (("a", "d"), False)):
        prog, cert = _two_traps(arch, [("a", 0), ("b", 0), ("c", 1), ("d", 1)])
        prog.add(Instruction(type="gate", id=prog.next_id(), gate="R", mode="intra", arity=1,
                             params=(half, half), ions=ions))
        assert ("R34" in _judge("cyclone-deck", prog, arch, cert)) is not ok, ions
    # a frame change is no pulse
    prog, cert = _two_traps(arch, [("a", 0), ("b", 0), ("c", 1), ("d", 1)])
    prog.add(Instruction(type="gate", id=prog.next_id(), gate="VZ", mode="intra", arity=1,
                         params=((math.pi,), (math.pi,)), ions=("a", "d")))
    assert "R34" not in _judge("cyclone-deck", prog, arch, cert)


def test_r44_a_wise_pair_trades_by_merge_swap_split_never_in_one_step(wise_prog):
    """Two ions never pass each other (R44, a core rule; the project lead, 2026-12-03).  A WISE pair
    trades its ions by a merge half, a physical swap in the zone they then share and a split half,
    each priced as itself; the same trade as one step crosses the two on a rail and is refused."""
    from qccd.compile.chain_order import explicit
    from qccd.compile.wise_router import exchange_us
    from qccd.verify.replay import replay
    _exp, arch, prog, cert, _work = wise_prog
    # the router's programme writes its swaps, holds R44, and needs no swap added for its splits
    assert any(i.type == "swap" for i in prog.instructions)
    assert not any(i.type == "simd" and i.cls and not re.match(r"^wise_\w+_[ab]$", i.cls)
                   for i in prog.instructions)
    assert "R44" not in _judge("wise", prog, arch, cert)
    assert explicit(prog, cert, arch, model=corrected_model(TABLE))[2]["swaps"] == 0
    e = wise.Zones(arch).edges["h0"][0]
    merge = Instruction(type="simd", id=0, cls="wise_h0_a", mode="inter",
                        participants=(Participant("q", e.v, e.u, via=e.in_),))
    swap = Instruction(type="swap", id=0, pairs=(("p", "q"),), at=(1, 2))
    split = Instruction(type="simd", id=0, cls="wise_h0_b", mode="inter",
                        participants=(Participant("p", e.u, e.v, via=e.out),))
    crossing = Instruction(type="simd", id=0, cls="wise_h0_a", mode="inter",
                           participants=(Participant("p", e.u, e.v, via=e.out),
                                         Participant("q", e.v, e.u, via=e.in_)))

    def programme(*steps):
        prog = TSIR(name="x", arch_spec="a")
        prog.add(Instruction(type="init", id=prog.next_id(), placement={"p": e.u, "q": e.v},
                             quanta={"p": 0.0, "q": 0.0}))
        for st in steps:
            prog.add(replace(st, id=prog.next_id()))
        return prog
    circ = {"circuit_ops": [], "map": {"0": "p", "1": "q"}}
    traded = programme(merge, swap, split)
    failed = _judge("wise", traded, arch, circ)
    assert not {"R44", "R5", "R42", "W1", "W2", "W12"} & set(failed), failed
    model = corrected_model(TABLE)
    res = replay(traded, arch, model, check_rules=False, keep_cycles=True)
    us = sum(c.t1 - c.t0 for c in res.cycles if c.instr_id != traded.instructions[0].id)
    assert us == pytest.approx(exchange_us(wise.Zones(arch), arch, model)["h0"])
    # without the swap the split leaves from inside the chain (R42): the swap is not optional
    assert "R42" in _judge("wise", programme(merge, split), arch, circ)
    # in one step the two pass each other on the rail between the zones
    assert {"R44", "R5"} <= set(_judge("wise", programme(crossing), arch, circ))


def _one_step(arch, cls, pairs):
    """A programme of one WISE merge half (`cls` + "_a"): in each (u, v) pair, the ion of the edge's
    `v` zone moves into its `u` zone, where the other stands."""
    zones = wise.Zones(arch)
    via = {frozenset((e.u, e.v)): e for es in zones.edges.values() for e in es}
    prog = TSIR(name="x", arch_spec="a")
    place = {f"i{n}_{w}": z for n, pair in enumerate(pairs) for w, z in enumerate(pair)}
    prog.add(Instruction(type="init", id=prog.next_id(), placement=place, quanta={i: 0.0 for i in place}))
    parts = []
    for n, (u, v) in enumerate(pairs):
        e = via[frozenset((u, v))]
        parts.append(Participant(f"i{n}_{0 if e.v == u else 1}", e.v, e.u, via=e.in_))
    prog.add(Instruction(type="simd", id=prog.next_id(), cls=cls + "_a", mode="inter", participants=tuple(parts)))
    return _judge("wise", prog, arch, {"circuit_ops": [], "map": {}})


def test_w12_the_zones_are_a_chessboard_and_every_driven_pair_is_odd_with_even(wise_prog):
    """W12 (Ke, Debug page, 2026-12-02): every zone, gate zone or junction zone, is odd or even;
    the parity alternates along a row (a junction zone counting), is staggered between rows like a
    chessboard, and alternates between vertically neighbouring junction zones."""
    _exp, arch, _prog, _cert, _work = wise_prog
    assert [wise.parity(z) for z in ("X0_0", "G0_1", "G0_2", "G0_3", "X0_4", "G0_5")] == [0, 1, 0, 1, 0, 1]
    assert [wise.parity(z) for z in ("X0_0", "X1_0", "X2_0")] == [0, 1, 0]
    assert wise.parity("G0_1") != wise.parity("G1_1")
    z = wise.Zones(arch)
    assert all(wise.parity(e.u) == wise.parity(e.v) for e in z.edges["x"])
    assert set(z.drivable) == set(wise.KINDS) - {"x"} and z.routable
    assert all(wise.parity(e.u) != wise.parity(e.v) for es in z.drivable.values() for e in es)
    # each kind is one parity's: an h kind by its west zone, the others by their upper junction zone
    assert all(int(k[-1]) == wise.parity(e.u) for k in ("h0", "h1") for e in z.edges[k])
    assert all(int(k[-1]) == wise.parity(e.mid[0]) for k in z.edges if k[0] == "v" for e in z.edges[k])


def test_w12_one_operation_for_each_parity_and_another_for_its_neighbours(wise_prog):
    """Ke's step 13 (surface d=3 on wise_h3_3x3, final run of 2026-12-01): the pairs of a step were
    chosen by column, so G0_6 and G1_6, neighbours on the chessboard, both moved west.  On the
    chessboard the pairs of one step have their west zone of one parity in every row."""
    _exp, arch, prog, cert, _work = wise_prog
    # by column: row 0's pair from column 1, row 1's from column 1 -- both west zones moving east
    got = _one_step(arch, "wise_h1", [("G0_1", "G0_2"), ("G1_1", "G1_2")])
    assert "W12" in got, got
    # on the chessboard: row 1's pair starts a column on, and the step is one parity's
    got = _one_step(arch, "wise_h1", [("G0_1", "G0_2"), ("G1_2", "G1_3"), ("G2_1", "G2_2")])
    assert not {"W2", "W12"} & set(got), got
    # neighbours that both hold still break nothing: one pair alone
    assert "W12" not in _one_step(arch, "wise_h1", [("G0_1", "G0_2")])
    # between rows: the junction zones of one parity turn the same way, so one kind is one step
    assert not {"W2", "W12"} & set(_one_step(arch, "wise_vr0", [("G0_1", "G1_1"), ("G0_5", "G1_5")]))
    assert "W12" in _one_step(arch, "wise_vr0", [("G0_1", "G1_1"), ("G0_3", "G1_3")])
    # the router's programme holds it, and never swaps across a junction zone
    assert "W12" not in _judge("wise", prog, arch, cert)
    assert not any(i.cls == "wise_x" for i in prog.instructions)


def test_w12_catches_a_swap_across_a_junction_zone(wise_prog):
    """The two zones either side of a junction zone have one parity, so they would play mirror
    motions from one waveform set: W2 holds the step (it is the chip's own pair of its kind), and
    only W12 sees it."""
    _exp, arch, _prog, _cert, _work = wise_prog
    got = _one_step(arch, "wise_x", [("G0_3", "G0_5")])
    assert "W12" in got and "W2" not in got, got


def test_the_lazy_cooling_pass_never_cools_more_and_keeps_r7(cyclone_prog):
    from qccd.compile.cooling import CoolingPolicy, insert_cooling
    _exp, arch, _prog, _cert, work = cyclone_prog
    raw = TSIR.load(str(work / "prog.tsir.json"))
    every = insert_cooling(raw, arch, corrected_model(TABLE))
    lazy = insert_cooling(raw, arch, corrected_model(TABLE), policy=CoolingPolicy(lazy=True))
    assert lazy.r7_violations_after == 0 == every.r7_violations_after
    assert 0 < lazy.n_cools < every.n_cools


def test_c2lr_packs_by_chain_position(tmp_path):
    import boards
    import sweep
    exp = boards.experiment("surface3")
    point = {"family": "C2LR", "name": "c2lr5x4", "generator": "grid", "params": {"a": 5, "b": 4}, "species": "Yb-Ba"}
    arch = Architecture.from_json(sweep.device_doc(point, exp))
    rs = tmp_path / "r34.rules"
    rs.write_text('ruleset "r34"\ntitle "R34"\nabout "R34 alone"\nuse R34\n', encoding="utf-8")
    # R34 is a core rule (2026-12-03): the boards' layout and Goal 3's both pulse one position a step
    for reads_together in (False, True):
        prog, cert = c2lr_router.compile_c2lr(exp.qasm, arch, reads_together=reads_together)
        assert _judge(str(rs), prog, arch, cert).get("R34", 0) == 0
    assert set(load_rules("c2lr-deck").ids) - set(load_rules("c2lr-demonstrated").ids) == {"C11"}
    assert "R34" in load_rules("c2lr-demonstrated").ids


def test_a_physical_swap_is_an_op_on_the_two_ions_it_exchanges(cyclone_prog, wise_prog):
    from qccd.evalset.model import build_run
    _exp, arch, prog, _cert, _work = cyclone_prog
    run = build_run(prog, arch, TABLE)
    swaps = [o for o in run.ops if o.kind == "swap"]
    pairs = [tuple(p) for i in prog.instructions if i.type == "swap" for p in i.pairs]
    assert swaps and [tuple(o.ions) for o in swaps] == pairs
    assert all(o.step.pos0[o.ions[0]] == o.step.pos0[o.ions[1]] for o in swaps)
    assert not [o for o in run.ops if o.kind == "gate_swap"], "a swap is never three gates"
    # WISE's too: a pair trades its ions by a merge half, a swap and a split half (R44)
    _exp, warch, wprog, _cert, _work = wise_prog
    wswaps = [o for o in build_run(wprog, warch, TABLE).ops if o.kind == "swap"]
    assert wswaps and [tuple(o.ions) for o in wswaps] == [tuple(p) for i in wprog.instructions
                                                          if i.type == "swap" for p in i.pairs]
    assert all(o.step.pos0[o.ions[0]] == o.step.pos0[o.ions[1]] for o in wswaps)


def test_the_cost_table_reads_what_the_sweep_runs_on(monkeypatch):
    from qccd.site import goal3_costs
    n = goal3_costs._numbers()
    assert n["us_cool"] == PHYS["primitives"]["cool"]["us"] == 3000
    assert (n["split_q"], n["merge_q"], n["rail_q"], n["junction_q"]) == (1.0, 1.0, 0.0, 0.004)
    assert n["anomalous_per_s"] == pytest.approx(29.0) and n["junction_us"] == 1.0
    import sweep
    assert (goal3_costs.PHYSICS_ID, goal3_costs.SPEED_M_S) == (sweep.PHYSICS_ID, sweep.FINAL_SPEED)
    # the noise runs' physics is the one the releases that pin their model carry
    from qccd.qec.noise_ladder import FULL_NOISE
    assert goal3_costs.LADDER_PHYSICS_ID == sweep.physics_id(sweep.release("surface3", FULL_NOISE))
    assert goal3_costs.durations(goal3_costs.LADDER_PHYSICS_ID) == {"id": "qccd-physics@8", "us_measure": 120, "us_reset": 10}
    assert goal3_costs.durations(goal3_costs.PHYSICS_ID) == {"id": "qccd-physics@8", "us_measure": 120, "us_reset": 10}
    # the page names the model of the points it shows: releases 7's (sweep.NOISE, qccd-noise@9)
    assert goal3_costs.NOISE_ID == sweep.NOISE == "qccd-noise@9"
    # qccd-physics@8: a crossing's 1 us adds to the rails' time, and a stay costs what a swap does (the paper)
    assert n["c2lr_us"] == 750 / 4 + 1 and (n["c2lr_swap_q"], n["c2lr_stay_q"]) == (0.004, 0.004)
    assert n["net_of_background"] and n["junction_adds_time"] and n["stay_as_swap"] and n["gate_heat_mean"]
    assert (n["reorder_us"], n["reorder_q"]) == (200.0, 2.0)
    # a pair trades by two halves, each its path and junction zones, around merge, swap and split (R44)
    assert (n["wise_h"], n["wise_x"], n["wise_v"]) == (360 + 2 * 150 / 4, 360 + 2 * (400 / 4 + 1), 360 + 2 * (650 / 4 + 2))
    assert n["r_2q"] == pytest.approx(5.39e-4)
    # qccd-noise@8 samples the leakage: the idle rate, and the repump inside the cooling
    assert n["leak_idle_per_s"] == pytest.approx(4.0e-4 / 55e-3) and "leak_fold" not in n
    html = goal3_costs.section()
    assert html.count("<table") == 3 and goal3_costs.PENDING in html
    # the crosstalk row is the named model's: chip-wide (qccd-noise@6) ...
    if goal3_costs.NOISE_ID == "qccd-noise@6":
        assert n["p_crosstalk"] == 7.2e-5 and "chip-wide" in html and "by distance" not in html
    # ... or by distance (qccd-noise@7, @8): the two rates and their Stim arguments
    assert "Clifft" in html and "repump" in html and "a gate with a leaked ion" in html and "an ion → DEPOLARIZE1" not in html
    monkeypatch.setattr(goal3_costs, "NOISE_ID", "qccd-noise@7")
    n7, html7 = goal3_costs._numbers(), goal3_costs.section()
    # qccd-noise@7 folds its leakage into depolarization, at the transport-layer rate
    assert n7["leak_fold"] == 0.75 and n7["leak_transport_per_s"] == pytest.approx(4.0e-4 / 55e-3)
    assert "an ion → DEPOLARIZE1" in html7 and "repump" not in html7
    assert (n7["r_crosstalk_near"], n7["r_crosstalk_far"]) == (2.1e-4, 4.3e-5) and "p_crosstalk" not in n7
    assert "3.15 × 10⁻⁴" in html7 and "6.45 × 10⁻⁵" in html7 and "by distance" in html7 and "chip-wide" not in html7
    other = lambda d: {k: v for k, v in d.items()                            # noqa: E731
                       if "crosstalk" not in k and not k.startswith(("leak", "repump")) and k != "gate_heat_mean"}
    assert n7["gate_heat_mean"] is False                    # qccd-noise@7's gate heat is the hotter ion's
    assert "(qccd-noise@7)" in html7 and other(n7) == other(n)
    # the paper's error model: every operation its table time, cooled above n-bar = 1 but never at the start,
    # a reset disturbing no other ion (qccd-noise@9), the gate's heat the mean of its two ions' (Eq. 2)
    assert (n["us_1q"], n["us_ms"], n["budget"]) == (5.0, 70.0, 0.95) and "p_reset_crosstalk" not in n
    assert "standalone-reset crosstalk" in html and "a reset disturbs no other ion" in html and "does not end it" in html
    assert "never at the start" in html and "(n_a + n_b) / 2" in html
    assert "none over a split, merge, swap or junction crossing" in html and "its time added to theirs" in html


# ------------------------------------------------------------------ the team's comments of 2026-11-30
#
# Ke: "Same operations on different ions at the same positions of the trapping sites should happen
# at the same time" (broadcast packing), "the compiler might not make full use of parallel
# operations for WISE" (the odd-even reconfiguration), and C2LR's transport broadcast (C11).


@pytest.fixture(scope="module")
def c2lr_prog(tmp_path_factory):
    return _compile("C2LR", tmp_path_factory.mktemp("c2"))


def test_no_run_of_laser_steps_could_be_packed_tighter(compiled):
    """Every family's certified programme is already packed: a second packing finds nothing, and
    so no two instructions of a run that the rules would let run together were left apart."""
    from qccd.compile.broadcast_pack import pack
    family, _exp, arch, _prog, cert, work = compiled
    prog = TSIR.load(str(work / "prog.tsir.json"))
    _p, _c, saved = pack(prog, cert, arch, same_angle=family == "WISE", model=corrected_model(TABLE))
    assert saved == 0


def test_packing_puts_the_same_pulse_on_a_control_and_its_target_in_one_step(wise_prog):
    """The case Ke pointed at (wise_h5_3x2, steps 45-46): after the MS gate and the split, the
    control's R(-pi/2, 0) and the target's R(-pi/2, 0) are one broadcast, and packing never makes a
    programme longer."""
    import boards
    from qccd.compile.broadcast_pack import pack
    _exp, arch, _prog, cert, work = wise_prog
    plain, plain_cert = wise_router.compile_wise(boards.experiment("surface3").qasm, arch)
    packed, packed_cert, saved = pack(plain, plain_cert, arch, same_angle=True, model=corrected_model(TABLE))
    assert saved > 0 and len(packed.instructions) == len(plain.instructions) - saved
    ms = _first(packed, lambda i: i.gate == "MS")
    c, t = ms.pairs[0]
    after = packed.instructions[packed.instructions.index(ms) + 1:]
    both = [i for i in after if i.gate == "R" and c in i.ions and t in i.ions]
    assert both, "the control's and the target's R(-pi/2, 0) should share one instruction"
    assert set(_judge("wise", packed, arch, packed_cert)) <= {"R7"}       # uncooled: the cooling pass comes after


def test_a_packed_instruction_keeps_r34_and_r12(compiled):
    """What packing may not merge: two chain positions (R34), two gates in one trap (R12)."""
    import families
    family, _exp, arch, prog, cert, _work = compiled
    fails = _judge(families.RULES[family], prog, arch, cert)
    assert "R34" not in fails and "R12" not in fails


def test_a_c2lr_gate_step_moves_every_crystal_the_same_way(c2lr_prog):
    """C2LR's broadcast, made visible: a gate's crystal enters its partner's leg from its
    horizontal leg, so every crystal an enter or exit step moves makes one and the same motion."""
    _exp, arch, prog, cert, _work = c2lr_prog
    exe = programme_execution(prog, arch, corrected_model(TABLE), check_metrics=False)
    motions: dict[int, set] = {}
    for o in exe.ops:
        if o.kind == "move" and o.step is not None:
            motions.setdefault(o.step, set()).add(o.facts.get("motion"))
    gate_steps = [k for k in motions if (exe.steps[k]["instruction"].meta or {}).get("kind") in ("enter", "exit")]
    assert gate_steps
    assert all(len(motions[k]) == 1 for k in gate_steps)
    assert "C11" not in _judge("c2lr-deck", prog, arch, cert)


def test_c11_catches_a_step_whose_crystals_on_one_axis_go_two_ways():
    """C11: the horizontal legs share one set of waveforms, so a step in which two horizontal
    crystals turn different ways -- here a checkerboard step, two diagonals at once -- breaks it,
    though R22 (which leaves swap-or-stay steps to the C rules) holds."""
    from qccd.arch.c2lr import Variation, geometry
    import boards
    import sweep
    point = {"family": "C2LR", "name": "c2lr5x4", "generator": "grid", "params": {"a": 5, "b": 4}, "species": "Yb-Ba"}
    doc = copy.deepcopy(sweep.device_doc(point, boards.experiment("surface3")))
    doc["control"]["c2lr"]["checkerboard"] = ["P1", "P2"]
    arch = Architecture.from_json(doc)
    geo = geometry(arch)
    a = b = None
    for j in geo.junctions:
        if geo.colour is None or geo.colour.get(j) != 0:
            continue
        arm = geo.arm[j]
        if a is None and "W" in arm and "S" in arm:
            a = (arm["W"], arm["S"])
        elif b is None and a and "E" in arm and "N" in arm and not {arm["E"], arm["N"]} & set(a):
            b = (arm["E"], arm["N"])
    assert a and b
    prog = TSIR(name="c11", arch_spec="c11")
    prog.instructions = [
        Instruction.from_json({"type": "init", "id": 0, "placement": {"x": a[0], "y": b[0]}, "quanta": {"x": 0, "y": 0}}),
        Instruction.from_json({"type": "simd", "id": 1, "class": "swap_or_stay", "mode": "inter",
                               "template": {"kind": "swap_or_stay", "checkerboard": {"parity": 0, "pairing": "P1"},
                                            "toward": ["x", "y"]}})]
    rs = load_rules("c2lr-deck")
    exe = programme_execution(prog, arch, corrected_model(TABLE), rule_config=legacy_config(rs) or None,
                              check_metrics=False)
    got = {x.id: x.verdict for x in check(rs, exe).results}
    assert got["C11"] == FAILS and got["R22"] != FAILS


def test_the_final_campaign_runs_on_the_paper_s_table():
    """The user, 2026-12-01: the noise model is the paper's error model, "100% consistent with the
    paper" (Table II, Eqs. 1-2, App. B) -- every row, as the sweep's physics, noise model and speed
    carry it, on each machine's real geometry, with each family's own steps composed from its rows
    and nothing else (qccd.arch.paper)."""
    import sweep
    from qccd.arch import paper
    from qccd.evalset import load
    assert (sweep.PHYSICS_ID, sweep.NOISE, sweep.FINAL_SPEED) == ("qccd-physics@8", "qccd-noise@9", 4.0)
    assert (paper.PHYSICS_ID, paper.SPEED_M_S) == (sweep.PHYSICS_ID, sweep.FINAL_SPEED)
    p = sweep.physics()["primitives"]
    pt = lambda k: p[k]["curve"][0]                                          # noqa: E731
    # the table as printed; a machine nets the background out of each transport row (qccd-physics@8)
    assert (p["1q_gate"]["us"], p["ms_gate"]["us"], p["measure"]["us"], p["reset"]["us"], p["cool"]["us"]) == \
        (5, 70, 120, 10, 3000)                         # qccd-physics@7 on: a readout 120 us, a reset 10 us
    assert (pt("split")["us"], pt("split")["quanta"], pt("merge")["us"], pt("merge")["quanta"]) == (80, 1, 80, 1)
    assert (pt("ion_swap")["us"], pt("ion_swap")["quanta"]) == (200, 2)
    # a linear shuttle: d / 4 m/s, and kappa_lin d = Gamma_bg d / v, which is the background's heat over its time
    assert p["shuttle_speed"] == {**p["shuttle_speed"], "speed_m_s": 4.0, "um_per_length": 1.0}
    assert pt("shuttle_segment")["quanta"] == 0.0
    assert sweep.physics()["heating"]["anomalous_rate_quanta_per_ms"] == 0.029
    assert 29.0 / 4.0 == pytest.approx(7.3, abs=0.06)                        # quanta a metre, the paper's ~7.3
    assert {d: (c[0]["us"], c[0]["quanta"]) for d, c in p["junction_cross"]["curve_by_degree"].items()} == \
        {"3": (1.0, 0.004), "4": (1.0, 0.004)}
    assert "gate_swap" not in p
    ev = load(sweep.NOISE)
    par = {k: float(eval(ev.param_text[k], {}, {})) for k in ("r_1q", "r_2q", "leak_1q", "leak_2q",
                                                              "p_reset", "p_readout", "r_crosstalk_near",
                                                              "r_crosstalk_far", "slope", "leak_idle_per_s")}
    assert 1.5 * par["r_1q"] == pytest.approx(2.07e-5) and 1.25 * par["r_2q"] == pytest.approx(6.7375e-4)
    # qccd-noise@8 samples the paper's leakage (Clifft); the decoder's prior folds a leak into DEPOLARIZE1(3p/4),
    # which is qccd-noise@7's leak_fold of 0.75: the paper's rows as before
    assert "leak_fold" not in ev.param_text and float(load("qccd-noise@7").param_text["leak_fold"]) == 0.75
    assert 0.75 * par["leak_1q"] == pytest.approx(8.4e-6)
    assert 0.75 * par["leak_2q"] / 2 == pytest.approx(9.0e-5)
    assert 0.75 * par["leak_idle_per_s"] * 55e-3 == pytest.approx(3.0e-4)
    assert (par["p_readout"], par["p_reset"], par["slope"]) == (4.3e-4, 5e-5, 9.5e-4)
    # measurement crosstalk by distance (the paper's rule of 2026-12-14): 2.1e-4 in a measured ion's trap,
    # 4.3e-5 elsewhere, which is Helios' 4.8e-5 average with its three neighbours taken out
    assert (par["r_crosstalk_near"], par["r_crosstalk_far"]) == (2.1e-4, 4.3e-5)
    assert (3 * par["r_crosstalk_near"] + 94 * par["r_crosstalk_far"]) / 97 == pytest.approx(4.8e-5, rel=5e-3)
    names = [c.name for c in ev.channels]
    assert "crosstalk" not in names and {"crosstalk_near", "crosstalk_far"} <= set(names)
    assert "gate_swap" not in names and "gate_swap_leakage" not in names, "the in-chain swap has no gate error"
    # App. B: no residual drive; no crosstalk from a reset (qccd-noise@9: the table has measurement's alone);
    # Sec. Error model: a virtual frame change does not end an idle window; Fig. 3: cool when either ion
    # exceeds n-bar = 1; Eq. 2: the gate's n-bar is the mean of its two ions'
    assert "residual_drive" not in names and "reset_crosstalk" not in names
    assert "p_reset_crosstalk" not in ev.param_text and "pair_nbar" in ev.text()
    chan = {c.name: c for c in ev.channels}
    assert {d.name: d.text for d in ev.defines}["idle_s"].startswith("idle(i, o)")
    assert 'gate(o) != "VZ"' in chan["idle_dephasing"].text and 'gate(o) != "VZ"' in chan["idle_leakage"].text
    assert p["ms_gate"]["max_quanta"] == 0.95
    assert sweep.physics()["composition"] == {**sweep.physics()["composition"], "wise_layer_shim": False,
                                              "cyclone_chain_law": False}
    # every family on its real geometry: rails in um, each its own length at 4 m/s
    exp = __import__("boards").experiment("surface3")
    point = {"family": "Cyclone", "name": "cyclone8_n3", "generator": "cyclone", "params": {"x": 8, "n": 3}}
    at4 = sweep.device_doc({**point, "speed_m_s": 4.0}, exp)
    pr = at4["primitives"]
    assert {sg["length"] for sg in at4["geometry"]["segments"]} == {250.0}
    assert pr["shuttle_speed"]["um_per_length"] == 1.0 and pt("shuttle_segment")["quanta"] == 0.0
    # Cyclone's ancilla reaches its trap's edge by physical swaps, instructions of their own priced by
    # `ion_swap` (200 us, 2 quanta), so its split is the table's 80 us and 1 quantum (2026-12-03), each
    # less the background over its own time, which the replay adds back (qccd-physics@8)
    bg = 29.0 / 1e6
    assert pr["split"]["curve"][0]["us"] == 80 and pr["split"]["curve"][0]["quanta"] == pytest.approx(1 - 80 * bg)
    assert pr["ion_swap"]["curve"][0]["us"] == 200 and pr["ion_swap"]["curve"][0]["quanta"] == pytest.approx(2 - 200 * bg)
    # every operation its table time, on every family: no WISE shim, no Cyclone chain-length law
    big = sweep.device_doc({**point, "name": "cyclone6_n24", "params": {"x": 6, "n": 24}, "speed_m_s": 4.0}, exp)
    assert big["primitives"]["ms_gate"]["us"] == 70
    wpt = {"family": "WISE", "name": "wise_h3_3x3", "generator": "wise", "params": {"h": 3, "cx": 3, "cy": 3},
           "speed_m_s": 4.0}
    wp = sweep.device_doc(wpt, exp)["primitives"]
    assert (wp["1q_gate"]["us"], wp["ms_gate"]["us"], wp["measure"]["us"], wp["reset"]["us"]) == (5, 70, 120, 10)
    assert wp["1q_gate"]["residual_inactive"] == 0
    # any other speed keeps the speed law
    at6 = sweep.device_doc({**point, "speed_m_s": 6.0}, exp)["primitives"]
    assert at6["shuttle_segment"]["curve"][0]["quanta"] == pytest.approx(0.36 * (6 / 35) ** 2)


def test_each_family_s_steps_are_composed_from_the_paper_s_rows():
    """C2LR's swap-or-stay and reorder, WISE's swap and Cyclone's hop, from the table's rows alone."""
    from qccd.arch import paper
    base = paper.physics()["primitives"]
    c2 = paper.primitives(base, "C2LR")
    assert c2["swap_or_stay"]["us"] == 187.5 and (c2["swap_or_stay"]["quanta_swap"], c2["swap_or_stay"]["quanta_stay"]) == (0.004, 0.0)
    assert (c2["reorder_or_not"]["us"], c2["reorder_or_not"]["quanta_reverse"], c2["reorder_or_not"]["quanta_stay"]) == (200, 2, 0)
    w = paper.primitives(base, "WISE")
    # no exchange step of its own: a pair trades by two halves and the table's in-chain swap (R44)
    assert "wise_swap" not in w and (w["ion_swap"]["curve"][0]["us"], w["ion_swap"]["curve"][0]["quanta"]) == (200, 2)
    assert [(w[k]["curve"][0]["us"], w[k]["curve"][0]["quanta"]) for k in ("split", "merge")] == [(80, 1), (80, 1)]
    assert w["ms_gate"]["us"] == 70 + 384                    # qccd-physics@5 (release 2): the shim charge stays
    comp = paper.physics()["composition"]                    # qccd-physics@6: the paper's table time, every family
    assert paper.primitives(base, "WISE", composition=comp)["ms_gate"]["us"] == 70
    assert paper.primitives(base, "Cyclone", {"n": 24}, comp)["ms_gate"]["us"] == 70
    assert paper.primitives(base, "Cyclone", {"n": 24})["ms_gate"]["us"] > 70
    assert w["junction_cross"]["curve_by_degree"]["4"][0]["quanta"] == 0.004
    for fam, um in (("C2LR", 187.5), ("WISE", 150.0), ("Conveyor", 250.0)):
        assert paper.primitives(base, fam)["shuttle_segment"]["curve"][0]["us"] == um / 4
    assert paper.primitives(base, "Cyclone", {"n": 12})["shuttle_segment"]["curve"][0]["us"] == 350 / 4


def test_the_grader_measures_a_machine_and_ignores_the_lengths_it_declares():
    """A design's rails are priced at their real length, from its geometry: a length it writes is not used."""
    import sweep
    from qccd.arch import paper
    exp = __import__("boards").experiment("surface3")
    point = {"family": "WISE", "name": "wise_h3_3x3", "generator": "wise", "params": {"h": 3, "cx": 3, "cy": 3}}
    doc = sweep.device_doc({**point, "speed_m_s": 4.0}, exp)
    assert paper.family_of(doc) == "WISE"
    cheat = json.loads(json.dumps(doc))
    for sg in cheat["geometry"]["segments"]:
        sg["length"] = 1e-3
    again = paper.machine(cheat)
    assert [sg["length"] for sg in again["geometry"]["segments"]] == [sg["length"] for sg in doc["geometry"]["segments"]]
    assert sorted({sg["length"] for sg in again["geometry"]["segments"]}) == [150.0, 200.0, 250.0]


def test_the_grader_prices_a_goal3_design_by_the_paper_s_table():
    """The current Goal 3 releases say `"pricing": "paper"`: the grader scores a design as the
    final run's sweep built it -- the same machine, nothing listed as its own -- and measures the
    rails of one that declares other lengths (2026-12-01)."""
    import sweep
    from qccd.arch import paper
    from qccd.workspace.tasks import find_release, physics_mismatch, scored_device
    rel = find_release(sweep.release("surface3").id)
    assert rel.manifest["physics"]["pricing"] == paper.PRICING
    assert (rel.manifest["physics"]["rank_table"], rel.manifest["qec"]["noise"]) == ("helios", sweep.NOISE)
    assert rel.physics()["primitives"] == paper.physics()["primitives"]
    exp = __import__("boards").experiment("surface3")
    for point in ({"family": "WISE", "name": "wise_h3_3x3", "generator": "wise", "params": {"h": 3, "cx": 3, "cy": 3}},
                  {"family": "Cyclone", "name": "cyclone8_n3", "generator": "cyclone", "params": {"x": 8, "n": 3}},
                  {"family": "C2LR", "name": "c2lr4x4", "generator": "grid", "params": {"a": 4, "b": 4},
                   "species": "Yb-Ba"}):
        doc = sweep.device_doc({**point, "speed_m_s": sweep.FINAL_SPEED}, exp)
        scored, own = scored_device(doc, rel)
        assert own["ignored"] == [] and own["added"] == [] and own["family"] == point["family"]
        assert physics_mismatch(scored, rel) == []
        for b in ("primitives", "heating", "budget"):
            assert scored[b] == doc[b], (point["name"], b)
        assert [s["length"] for s in scored["geometry"]["segments"]] == [s["length"] for s in doc["geometry"]["segments"]]
    cheat = json.loads(json.dumps(doc))
    cheat["geometry"]["segments"][0]["length"] = 1.0
    cheat["primitives"]["swap_or_stay"]["us"] = 1.0
    scored, own = scored_device(cheat, rel)
    assert scored["geometry"]["segments"][0]["length"] == doc["geometry"]["segments"][0]["length"] != 1.0
    assert scored["primitives"]["swap_or_stay"]["us"] == doc["primitives"]["swap_or_stay"]["us"] != 1.0
    assert "primitives.swap_or_stay.us" in own["ignored"]
    assert f"geometry.segments.{cheat['geometry']['segments'][0]['id']}.length" in own["ignored"]


def test_w11_holds_each_layer_to_the_shim_charge_its_physics_sets():
    """W11 (the deck's S11) asks every WISE layer to carry its shim charge.  Under the paper's table
    (qccd-physics@6) no operation carries one, and the machine says so (`wise_layer`, 0 us): every
    Goal 3 WISE point of release 3 failed W11 until the rule read it.  A machine that sets no charge
    of its own -- every qccd-physics@5 machine, release 2 -- is still held to 128 shims at 3 us."""
    from types import SimpleNamespace as NS
    from qccd.arch import paper
    from qccd.arch.wise import SHIM_US
    from qccd.ruleset.transport import _shims
    base = paper.physics()["primitives"]
    comp = paper.physics()["composition"]
    rule = lambda prim: _shims(NS(hw=NS(arch=NS(primitives=NS(scalars=prim)))))
    at6 = paper.primitives(base, "WISE", composition=comp)
    assert at6["wise_layer"]["us"] == 0 and at6["1q_gate"]["us"] == 5 and rule(at6)
    at5 = paper.primitives(base, "WISE")
    assert "wise_layer" not in at5 and at5["1q_gate"]["us"] >= SHIM_US and rule(at5)
    # a machine pricing the table's times but claiming no charge of its own is still held to the shim
    bare = {k: v for k, v in at6.items() if k != "wise_layer"}
    assert not rule(bare)


# ------------------------------------------------------------------ Helios, as Ke's slides draw it


def _helios_doc():
    from qccd.arch import helios
    return helios.device_doc("helios98")


def test_helios_is_drawn_to_scale_and_priced_by_its_real_lengths():
    """Ke Sun's slides "Helios Rules and Layout" (2026-12-02), H19 and H20: a 2.8 mm ring of 82 sites and
    the junction; on each leg 0.6 mm of approach, a 1.9 mm cache of 8 sites, 4 zones at 750 um, a 0.7 mm gap
    and 6.3 mm of storage of 49 sites; the legs 0.85 mm apart, 15.3 mm in all.  Goal 3 prices every rail by
    that length at 4 m/s (`paper.machine`)."""
    from qccd.arch import helios, paper, sizes
    doc = _helios_doc()
    nodes = {n["id"]: n for n in doc["geometry"]["nodes"]}
    um = lambda nid: tuple(c * helios.UNIT_UM for c in nodes[nid]["pos"])        # noqa: E731
    zone = lambda z: [n for n in nodes.values() if n.get("zone_type") == z]       # noqa: E731
    assert (len(zone("ring_storage")), len(zone("cache")), len(zone("operation_1q")) + len(zone("operation_2q")),
            len(zone("leg_storage"))) == (82, 16, 8, 98)
    caps = {z: v["capacity"] for z, v in doc["zone_types"].items()}
    assert caps == {"ring_storage": 1, "cache": 1, "operation_1q": 2, "operation_2q": 2, "leg_storage": 1}
    assert sum(caps[n["zone_type"]] for n in nodes.values() if n.get("zone_type")) == 212      # H19's ~212
    # the ring: every site 1.4 mm from its centre, the junction on it
    for nid in ["X0"] + [f"R{i}" for i in range(82)]:
        assert math.hypot(*um(nid)) == pytest.approx(1400.0, abs=1e-3)
    x0 = um("X0")[0]
    for leg, y in (("U", 425.0), ("L", -425.0)):
        assert {round(um(n)[1], 6) for n in nodes if n[0] == leg and n[1] in "COL"} == {y}
        # region by region, from the junction: each site at the middle of its share of the region
        assert um(f"{leg}C0")[0] - x0 == pytest.approx(600 + 1900 / 16)
        assert um(f"{leg}C7")[0] - x0 == pytest.approx(600 + 1900 - 1900 / 16)
        assert [um(f"{leg}O{i}")[0] - x0 for i in range(4)] == pytest.approx([2500 + 375 + 750 * i for i in range(4)])
        assert um(f"{leg}L0")[0] - x0 == pytest.approx(2500 + 3000 + 700 + 6300 / 98)
        assert um(f"{leg}L48")[0] - x0 == pytest.approx(12500 - 6300 / 98)
    assert um("UL48")[0] + 6300 / 98 - (-1400.0) == pytest.approx(15300.0)        # 15.3 mm, ring to storage's end
    # every rail's real length, as Goal 3 writes it into the machine and prices it
    priced = paper.machine(doc, "Helios")
    lengths = {sg["id"]: sg["length"] for sg in priced["geometry"]["segments"]}
    assert lengths == pytest.approx(sizes.segment_um(doc, "Helios"))
    by_ends = {tuple(sg["ends"]): lengths[sg["id"]] for sg in priced["geometry"]["segments"]}
    assert by_ends[("X0", "UC0")] == pytest.approx(math.hypot(600 + 1900 / 16, 425))
    assert by_ends[("UC0", "UC1")] == pytest.approx(237.5)
    assert by_ends[("UC7", "UO0")] == pytest.approx(1900 / 16 + 375)
    assert by_ends[("UO0", "UO1")] == by_ends[("UO2", "UO3")] == pytest.approx(750.0)
    assert by_ends[("UO3", "UL0")] == pytest.approx(375 + 700 + 6300 / 98)
    assert by_ends[("UL0", "UL1")] == pytest.approx(6300 / 49)
    assert by_ends[("X0", "R0")] == pytest.approx(2 * 1400 * math.sin(math.pi / 83))
    arch = Architecture.from_json(priced)
    model = corrected_model(TABLE)
    for sid in ("EU0", "EU9", "EU12", "ER5"):
        seg = arch.device.segments[sid]
        assert model.move(arch, seg, *seg.ends).us == pytest.approx(lengths[sid] / 4.0)       # 4 m/s


def test_helios_runs_two_qubit_gates_in_zones_2_and_4_of_each_leg():
    """H6: of each leg's four operation zones, counted from the junction, the 2nd and 4th run a two-qubit
    gate (`operation_2q`); the 1st and 3rd only single-qubit gates, preparation and measurement."""
    doc = _helios_doc()
    arch = Architecture.from_json(doc)
    zt = doc["zone_types"]
    assert zt["operation_1q"] == {"capacity": 2, "gate": True, "gate2": False, "spam": True, "cool": True,
                                  "background_cool": True}
    assert zt["operation_2q"] == {"capacity": 2, "gate": True, "gate2": True, "spam": True, "cool": True,
                                  "background_cool": True}
    assert sorted(n for n in arch.device.nodes if arch.can(n, "gate2")) == ["LO1", "LO3", "UO1", "UO3"]
    assert sorted(n for n in arch.device.nodes if arch.can(n, "gate")) == sorted(
        f"{leg}O{i}" for leg in "UL" for i in range(4))
    rs = load_rules("helios-deck")
    assert {"HS1", "HS2", "HS3", "HS6", "HS7", "HS10", "HS11", "HS12", "HS13"} <= set(rs.ids)
    for rid in ("HS1", "HS2", "HS6", "HS7"):
        rule = next(r for r in rs.rules if r.id == rid)
        assert rule.source.startswith("Ke Sun, Helios Rules and Layout (2026-12-02); arXiv:2511.05465"), rid


def _helios_pair(zone: str, *, cool: bool = True) -> TSIR:
    """Two ions in one operation zone and one entangler on them, cooled first unless not."""
    prog = TSIR(name=f"a pair in {zone}", arch_spec="arch/helios98.arch.json")
    prog.add(Instruction(type="init", id=prog.next_id(), placement={"q0": zone, "q1": zone},
                         quanta={"q0": 0.0, "q1": 0.0}))
    if cool:
        prog.add(Instruction(type="cool", id=prog.next_id(), broadcast=True))
    prog.add(Instruction(type="gate", id=prog.next_id(), gate="MS", mode="intra", pairs=(("q0", "q1"),)))
    return prog


def _failed(rs_name, prog, arch):
    from qccd.verify import verify
    rs = load_rules(rs_name)
    exe = programme_execution(prog, arch, corrected_model(TABLE), rule_config=legacy_config(rs) or None,
                              check_metrics=False)
    new = {x.id for x in check(rs, exe).results if x.verdict == FAILS}
    old = set(verify(prog, arch, corrected_model(TABLE), check_metrics=False).rules.failed())
    return new, old


def test_a_two_qubit_gate_in_a_one_qubit_zone_is_refused():
    """A pair gated in zone 1 or 3 fails R6 (through gate2) in both verifiers and HS6 by name; the same
    pair in zone 2 or 4 holds both.  HS7 asks the pair to be cooled after it last moved."""
    arch = Architecture.from_json(_helios_doc())
    for zone in ("UO0", "UO2", "LO0", "LO2"):
        new, old = _failed("helios-deck", _helios_pair(zone), arch)
        assert {"R6", "HS6"} <= new and "R6" in old, (zone, new, old)
        assert not new - {"R6", "HS6"}, (zone, new)
    for zone in ("UO1", "UO3", "LO1", "LO3"):
        new, old = _failed("helios-deck", _helios_pair(zone), arch)
        assert not {"R6", "HS6", "HS7"} & new and "R6" not in old, (zone, new, old)


@pytest.fixture(scope="module")
def helios_prog(tmp_path_factory):
    """Surface d=3 on Helios as the final run compiles it: priced by the paper's table at 4 m/s."""
    import boards
    import sweep
    exp = boards.experiment("surface3")
    point = {"family": "Helios", "name": "helios98", "generator": "helios", "params": {}, "speed_m_s": 4.0}
    work = tmp_path_factory.mktemp("h")
    arch_p = work / "device.arch.json"
    arch_p.write_text(json.dumps(sweep.device_doc(point, exp)), encoding="utf-8")
    cooled, cert_p = sweep.compile_point(point, exp, arch_p, work)
    arch = Architecture.from_json(json.loads(arch_p.read_text(encoding="utf-8")))
    return exp, arch, TSIR.load(str(cooled)), json.loads(cert_p.read_text(encoding="utf-8")), work


def test_the_helios_router_holds_helios_deck(helios_prog):
    """The baseline batch router's programme holds every rule of helios-deck, HS1-HS13 included: every
    two-qubit gate in one of the four two-qubit zones, at most four pairs a step, each pair cooled after
    it last moved.  Without its coolings, HS7 (and R7) fail."""
    import families
    _exp, arch, prog, cert, _work = helios_prog
    assert families.RULES["Helios"] == "helios-deck"
    assert _judge("helios-deck", prog, arch, cert) == {}
    pos: dict[str, str] = {}
    two_qubit_steps = 0
    for ins in prog.instructions:
        pos.update(ins.placement or {})
        if ins.type == "gate" and ins.pairs:
            two_qubit_steps += 1
            sites = {pos[a] for a, b in ins.pairs} | {pos[b] for a, b in ins.pairs}
            assert sites <= {"UO1", "UO3", "LO1", "LO3"} and len(ins.pairs) <= 4, (ins.id, sites)
        pos.update({p.ion: p.dst for p in ins.participants})
    assert two_qubit_steps
    uncooled = _forged(prog, lambda p: p.instructions.__setitem__(
        slice(None), [i for i in p.instructions if i.type != "cool"]))
    got = _judge("helios-deck", uncooled, arch, cert)
    assert "HS7" in got and "R7" in got, got
