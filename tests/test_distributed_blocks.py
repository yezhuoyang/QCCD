import json
from copy import deepcopy

import pytest

from qccd.cert.toolchain import available
from qccd.distributed.admission import BLOCKS, certify
from qccd.distributed.blocks import (
    bind_calls,
    composition,
    load_blocks,
    simulate_blocks,
)
from qccd.distributed.circuit import compile_circuit
from qccd.site.distributed import CIRCUITS, example


def test_32_module_program_reuses_one_library_on_entangled_inputs():
    library = load_blocks()
    run = example("ghz32")
    saved = json.loads((CIRCUITS / "ghz32-blocks.json").read_bytes())
    report = composition(run, library, cached=saved["receipt"], simulate=True)
    assert report == saved
    assert report["remoteCalls"] == 31 and len(library[0]) == 8
    sim = report["simulation"]
    assert (sim["referenceStabilizers"], sim["uniformReadouts"], sim["cleanReturns"]) == (64, 62, 62)
    assert all(sim["branchUses"])
    assert sim["distinctWorkIons"] < sim["cleanReturns"]
    with pytest.raises(ValueError, match="stale native composition"):
        composition(example("ghz32", seed=17), library, cached=saved["receipt"])


def test_ordered_operands_and_work_slot_reuse_survive_relabeling():
    machine = deepcopy(example("ghz")["machine"])
    machine.update(homes=[2, 1, 0], slots=[1, 1, 1])
    source = ('OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[3];\nh q[0];\n'
              'cx q[1],q[0];\ns q[1];\ncx q[2],q[1];\ncx q[0],q[1];\n')
    run = compile_circuit(source, machine, seed=17)
    calls, (codes, _) = bind_calls(run), load_blocks()
    sim = simulate_blocks(run, calls, codes)
    assert (sim["cleanReturns"], sim["distinctWorkIons"]) == (6, 3)
    call = next(c for c in calls if "work" in c)
    call["wires"] = call["wires"][::-1]
    with pytest.raises(ValueError, match="disagrees with reference"):
        simulate_blocks(run, calls, codes)


@pytest.mark.skipif(not available(), reason="requires the QCCDCert Lean artifact")
@pytest.mark.parametrize("defect", ["dirty ion", "wrong slot"])
def test_lean_rejects_incorrect_blocks_or_bindings(defect):
    codes, _ = load_blocks()
    run = example("ghz32")
    calls = bind_calls(run)
    if defect == "dirty ion":
        codes[7].append({"kind": "X", "q": 2, "t": 0, "axis": 0, "turn": 0})
        message = "nonzero work-ion output"
    else:
        call = next(c for c in calls if "work" in c)
        call["work"][0][1] ^= 1
        message = "incorrect call order, operands or work slots"
    with pytest.raises(ValueError, match=message):
        certify({"blocks": codes, "circuit": run, "calls": calls}, checker=BLOCKS)
