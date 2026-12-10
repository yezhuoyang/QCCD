from copy import deepcopy
from itertools import combinations_with_replacement, product
import json

import pytest

from qccd.cert.toolchain import available
from qccd.distributed.admission import verification_session
from qccd.distributed.circuit import compile_circuit, source_gates
from qccd.distributed.circuit_replay import check_clifford, simulate_output, simulate_process
from qccd.distributed.optical_cut import (
    OpticalPlacementError, _pack, apply_placement, assess_relays, check_regions, verify_cut, verify_placement,
)


def design(capacity):
    return dict(routing="bridge", capacity=capacity, slots=[1]*len(capacity), links=[],
                singleNs=10_000, localCxNs=550_000, remoteCxNs=1_602_000)


def clusters(sizes):
    source = [f"qreg q[{sum(sizes)}];"]
    root = 0
    for n in sizes:
        source.append(f"h q[{root}];")
        source.extend(f"cx q[{q-1}],q[{q}];" for q in range(root+1,root+n))
        root += n
    return "\n".join(source)


def test_regional_packing_recovers_from_best_fit_fragmentation():
    # Placing six in the seven-seat region strands the final two-wire component.
    source = clusters([6, 5, 2, 2])
    witness = check_regions(source, design([7, 8]), *source_gates(source), fixed=False, construct=True)
    assert witness["homes"][:6] == [1]*6 and witness["homes"][6:11] == [0]*5
    assert witness["homes"].count(0) == 7 and witness["homes"].count(1) == 8


def test_packing_matches_all_load_distributions_on_small_regions():
    for bins in (2, 3):
        designs = list(combinations_with_replacement(range(1, 9), bins))
        for count in range(1, 7):
            for sizes in combinations_with_replacement(range(1, 6), count):
                # Enumerate attainable loads without capacities, pruning or greedy placement.
                loads = {(0,)*bins}
                for size in sizes:
                    loads = {tuple(sorted((*row[:i], row[i]+size, *row[i+1:])))
                             for row in loads for i in range(bins)}
                for caps in designs:
                    expected = any(all(n <= c for n, c in zip(row, caps)) for row in loads)
                    homes = _pack(sizes[::-1], dict(enumerate(caps)))
                    assert (homes is not None) == expected
                    if homes is not None:
                        used = [0]*bins
                        for region, size in zip(homes, sizes[::-1], strict=True):
                            used[region] += size
                        assert all(n <= c for n, c in zip(used, caps))


@pytest.mark.skipif(not available(), reason="requires QCCDCert")
def test_large_disconnected_design_certifies_all_interacting_pairs():
    width = 512
    machine = dict(design([1]*width), links=[
        dict(a=i, b=i+1, channel=i) for i in range(width-1) if i % 4 != 3])
    source = f"qreg q[{width}];\n" + "\n".join(
        f"h q[{i}]; t q[{i}]; cx q[{i}],q[{width-1-i}];" for i in range(width//2))
    record = assess_relays(source, machine)
    assert record["certificate"]["packingTheorem"].endswith(".packing_iff_exact")
    assert len({row["root"] for row in record["forest"]}) == 128
    assert sorted(record["homes"]) == list(range(width))
    assert all(record["homes"][i]//4 == record["homes"][width-1-i]//4 for i in range(width//2))
    assert record["certificate"]["relayPool"] == []
    run = compile_circuit(source, dict(machine, homes=record["homes"]), seed=2)
    simulation = simulate_process(run)
    assert simulation["statevectorComponents"] == 256 and simulation["largestStatevectorComponent"] == 2
    assert simulation["processFidelity"] >= 1 - 1e-12
    pairs = [job["prep"] for job in run["jobs"] if job["prep"]]
    assert len(pairs) == 256
    assert max(p["beginNs"] for p in pairs) < min(p["readyNs"] for p in pairs)


def test_all_three_module_cuts_agree_with_exhaustive_homes_and_quantum_simulation():
    pairs = [(0, 1), (0, 2), (1, 2)]
    graphs = [[edge for i, edge in enumerate(pairs) if mask & (1 << i)] for mask in range(8)]
    inputs = []
    for interactions in graphs:
        source = "qreg q[3]; h q[0]; t q[0]; " + " ".join(
            f"cx q[{a}],q[{b}];" for a, b in interactions)
        inputs.append((source, source_gates(source)[1], interactions))

    total = possible = simulated = 0
    for capacities in product(range(3), repeat=3):
        homes = [h for h in product(range(3), repeat=3)
                 if all(h.count(i) <= cap for i, cap in enumerate(capacities))]
        for slots in product(range(2), repeat=3):
            for links in graphs:
                machine = dict(design(list(capacities)), slots=list(slots),
                               links=[dict(a=a, b=b, channel=0) for a, b in links])
                # Independent transitive closure of all enabled links, including zero-hop local gates.
                walk = {(a, a) for a in range(3)}
                for a, b in links:
                    if capacities[a] and capacities[b] and slots[a] and slots[b]:
                        walk.update(((a, b), (b, a)))
                for mid in range(3):
                    walk.update((a, b) for a in range(3) for b in range(3)
                                if (a, mid) in walk and (mid, b) in walk)

                for source, gates, interactions in inputs:
                    total += 1
                    feasible = any(all((h[a], h[b]) in walk for a, b in interactions) for h in homes)
                    if not feasible:
                        with pytest.raises(OpticalPlacementError):
                            check_regions(source, machine, 3, gates, fixed=False)
                        continue
                    chosen = check_regions(source, machine, 3, gates, fixed=False, construct=True)["homes"]
                    assert tuple(chosen) in homes
                    assert all((chosen[a], chosen[b]) in walk for a, b in interactions)
                    possible += 1
                    if possible % 11 == 1:
                        run = compile_circuit(source, dict(machine, homes=chosen), seed=total)
                        assert simulate_output(run)[0] >= 1 - 1e-12
                        simulated += 1
    assert (total, possible, simulated) == (13824, 4993, 454)


@pytest.mark.parametrize("mode", ["direct","bridge"])
def test_requested_replacement_can_move_an_overcrowded_initial_register(mode):
    machine = dict(design([2,2]), routing=mode, homes=[0,0,0,0])
    source = clusters([2,2])
    with pytest.raises(ValueError, match="exceeds module capacity"):
        compile_circuit(source,machine)
    run = compile_circuit(source,machine,optimize_placement=True)
    assert sorted(run["machine"]["homes"]) == [0,0,1,1]
    assert simulate_output(run)[0] == pytest.approx(1)


@pytest.mark.skipif(not available(), reason="requires QCCDCert")
def test_lean_certifies_constructive_relay_placement_and_rejects_forged_forests(tmp_path):
    from qccd.distributed.__main__ import main

    source = "qreg q[2]; h q[1]; t q[1]; cx q[1],q[0];"
    width, gates = source_gates(source)
    machine = dict(design([1, 1, 1, 0, 2]), homes=[0, 2], slots=[1, 1, 1, 1, 0],
                   links=[dict(a=0, b=1, channel=0), dict(a=1, b=2, channel=0)])
    with verification_session():
        witness = check_regions(source, machine, width, gates, fixed=True, construct=True)
        proof = verify_placement(witness)
        assert proof["status"] == "routable" and proof["dataHomes"] == [0, 2]
        assert proof["relayPool"] == [1] and proof["poolTheorem"].endswith(".synthesize_on_pool")
        for row, change in [(2, dict(edge=0)), (1, dict(parent=2, depth=3, edge=1)),
                            (1, dict(root=2)), (2, dict(parent=9))]:
            wrong = deepcopy(witness)
            wrong["forest"][row].update(change)
            with pytest.raises(ValueError, match="invalid hop or cyclic rank"):
                verify_placement(wrong)
        with pytest.raises(ValueError, match="fixed homes changed"):
            verify_placement(dict(witness, homes=[4, 4]))
        island = dict(witness, machine=dict(machine, homes=[0, 4]), homes=[0, 4])
        with pytest.raises(ValueError, match="crosses optical trees"):
            verify_placement(island)
        run = compile_circuit(source, machine)
        assert run["machine"]["homes"] == [0, 2, 1] and simulate_output(run)[0] == pytest.approx(1)

        qasm, design_file, report = (tmp_path/name for name in ("input.qasm", "machine.json", "report.json"))
        qasm.write_text(source)
        design_file.write_text(json.dumps(dict(machine, links=[])))
        command = ["assess-relays", str(qasm), str(design_file), "--out", str(report)]
        assert main(command) == 0 and main(["check-circuit", str(report)]) == 0
        assert json.loads(report.read_bytes())["certificate"]["status"] == "infeasible"
        assert main([*command, "--optimize-placement"]) == 0
        record = json.loads(report.read_bytes())
        assert record["homes"] == [4, 4] and record["certificate"]["status"] == "routable"
        assert record["certificate"]["packingTheorem"].endswith(".packing_iff_exact")
        assert main(["check-circuit", str(report)]) == 0
        run_file = tmp_path / "compiled.json"
        assert main(["compile-circuit", str(qasm), str(design_file), "--relay-placement", str(report),
                     "--out", str(run_file)]) == 0
        compiled = json.loads(run_file.read_bytes())
        assert compiled["machine"]["homes"] == record["homes"]
        assert simulate_output(compiled)[0] == pytest.approx(1)
        with pytest.raises(ValueError, match="different source or machine"):
            apply_placement(source + " h q[1];", record["machine"], record)
        with pytest.raises(ValueError, match="different source or machine"):
            apply_placement(source, machine, record)
        free = check_regions(source, machine, width, gates, fixed=False, construct=True)
        with pytest.raises(ValueError, match="joins separate interaction groups"):
            verify_placement(dict(free, groups=[[0], [1]]))
        with pytest.raises(ValueError, match="do not partition"):
            verify_placement(dict(free, groups=[[0, 1], [0]]))
        forest = deepcopy(free["forest"])
        forest[2] = dict(root=2, parent=2, depth=0, edge=0)
        # The two data wires fit on the isolated two-seat module, so only closure can detect this lie.
        with pytest.raises(ValueError, match="joins separate optical trees"):
            verify_placement(dict(free, forest=forest, homes=[4,4]))
        record["certificate"]["relayPool"] = []
        report.write_text(json.dumps(record))
        assert main(["check-circuit", str(report)]) == 1
        macro = ("OPENQASM 2.0; include \"qelib1.inc\"; "
                 "gate twist(theta) x,y { rz(theta) x; cz x,y; } "
                 "qreg left[1]; qreg right[1]; twist(pi/7) right[0],left[0];")
        assert assess_relays(macro, machine)["certificate"]["dataHomes"] == [0, 2]
        assert assess_relays(macro, dict(machine, links=[]))["certificate"]["status"] == "infeasible"
        with pytest.raises(ValueError, match="expected a unitary source"):
            assess_relays(source + " creg c[1]; measure q[0] -> c[0];", machine)


@pytest.mark.skipif(not available(), reason="requires QCCDCert")
def test_compiler_proves_fixed_and_free_cuts_and_replays_the_original_source(tmp_path):
    from qccd.distributed.__main__ import main
    source = clusters([4,3])
    machine = design([2,6])
    with verification_session():
        with pytest.raises(OpticalPlacementError) as rejected:
            compile_circuit(source, machine)
        cut = rejected.value.witness
        proof = verify_cut(cut)
        assert proof["theorem"].endswith(".no_placement") and proof["groupSizes"] == [4,3]
        assert proof["routingTheorem"].endswith(".no_routed_placement")
        assert proof["divisor"] == 1
        changed = deepcopy(cut)
        changed["machine"]["links"].append(dict(a=0,b=1,channel=0))
        with pytest.raises(ValueError, match="crosses the proposed cut"):
            verify_cut(changed)
        with pytest.raises(ValueError, match="connected blocks"):
            verify_cut(dict(cut, groups=[[0,1,2,4],[3,5,6]]))
        with pytest.raises(ValueError, match="connected blocks"):
            verify_cut(dict(cut, groups=[[0,1,2,3],[0,1,2]]))
        feasible = compile_circuit(source, changed["machine"])
        assert check_clifford(feasible)["choiStabilizers"] == 14
        assert simulate_output(feasible)[0] == pytest.approx(1)
        repaired = dict(cut, machine=dict(machine, capacity=[3,5]))
        with pytest.raises(ValueError, match="groups fit"):
            verify_cut(repaired)
        fixed = dict(design([1,0,1]), homes=[0,2], links=[
            dict(a=0,b=1,channel=0), dict(a=1,b=2,channel=1)])
        with pytest.raises(OpticalPlacementError) as separated:
            compile_circuit(clusters([2]), fixed)
        report = verify_cut(separated.value.witness)
        assert report["theorem"].endswith(".fixed_cut") and report["modules"] == [0,2]
        assert report["routingTheorem"].endswith(".fixed_no_routed")
        with pytest.raises(ValueError, match="named source interaction"):
            verify_cut(dict(separated.value.witness, source="qreg q[2]; h q[0];"))
        large = design([3]*16)
        with pytest.raises(OpticalPlacementError) as congested:
            compile_circuit(clusters([2]*24), large)
        assert verify_cut(congested.value.witness)["divisor"] == 2
        qasm, spec, certificate, run = [tmp_path/name for name in
                                         ("case.qasm","machine.json","cut.json","run.json")]
        qasm.write_text(source)
        spec.write_text(json.dumps(machine))
        assert main(["compile-circuit",str(qasm),str(spec),"--plan-only","--out",str(run),
                     "--explain-infeasible",str(certificate)]) == 1
        assert not run.exists() and main(["check-circuit",str(certificate)]) == 0
        record = json.loads(certificate.read_bytes())
        record["certificate"]["groupSizes"] = []
        certificate.write_text(json.dumps(record))
        assert main(["check-circuit",str(certificate)]) == 1
