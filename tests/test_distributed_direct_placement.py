from itertools import combinations, product

import pytest

from qccd.distributed.admission import DIRECT_SUBMISSION, certify, verification_session
from qccd.distributed.circuit import compile_circuit, source_gates
from qccd.distributed.circuit_replay import simulate_process
from qccd.distributed.optical_cut import DIRECT_FORMAT, OpticalPlacementError, check_direct, verify_cut


def test_direct_screen_matches_all_small_seat_assignments():
    pairs = list(combinations(range(3), 2))
    graphs = [[e for i, e in enumerate(pairs) if mask & (1 << i)] for mask in range(8)]
    for caps, slots, links in product(product(range(3), repeat=3), product(range(2), repeat=3), graphs):
        machine = dict(capacity=caps, slots=slots, links=[dict(a=a, b=b) for a, b in links])
        homes = [h for h in product(range(3), repeat=3) if all(h.count(m) <= caps[m] for m in range(3))]
        for interactions in graphs:
            gates = [dict(name="CX", wires=e) for e in interactions]
            feasible = any(all(h[q] == h[r] or (tuple(sorted((h[q], h[r]))) in links and slots[h[q]] and slots[h[r]])
                               for q, r in interactions) for h in homes)
            if feasible:
                check_direct("", machine, 3, gates, fixed=False)
            else:
                with pytest.raises(OpticalPlacementError):
                    check_direct("", machine, 3, gates, fixed=False)


@verification_session()
def test_direct_exclusion_binds_routing_and_placement_freedom():
    source = 'OPENQASM 2.0; include "qelib1.inc"; qreg q[2]; h q[0]; cx q[0],q[1];'
    fixed = dict(capacity=[1, 1, 1], slots=[1, 1, 1], homes=[0, 2],
                 links=[dict(a=0, b=1, channel=0), dict(a=1, b=2, channel=1)],
                 singleNs=10, localCxNs=100, remoteCxNs=1000)
    with pytest.raises(OpticalPlacementError) as cut:
        compile_circuit(source, fixed)
    assert verify_cut(cut.value.witness)["theorem"].endswith(".fixed_no_schedule")
    free = {k: v for k, v in fixed.items() if k != "homes"}
    bridged = dict(fixed, routing="bridge")
    for machine in (free, bridged):
        run = compile_circuit(source, machine)
        assert simulate_process(run)["processFidelity"] == pytest.approx(1)
    cut_input = dict(format=DIRECT_FORMAT, machine=fixed, fixedHomes=True)
    for machine, error in ((free, "direct placement exists"), (bridged, "requires direct optical routing")):
        with pytest.raises(ValueError, match=error):
            certify(dict(source=source, bellBoundNs=2000, inputs=[dict(machine=machine, cut=cut_input)]),
                    checker=DIRECT_SUBMISSION)
    # A different interaction graph on the same connected line excludes every home assignment.
    triangle = source.replace("qreg q[2]", "qreg q[3]") + " cx q[1],q[2]; cx q[2],q[0];"
    with pytest.raises(OpticalPlacementError) as cut:
        compile_circuit(triangle, free)
    assert verify_cut(cut.value.witness)["theorem"].endswith(".free_no_schedule")
    check_direct(triangle, dict(free, capacity=[2, 1, 1]), *source_gates(triangle), fixed=False)
