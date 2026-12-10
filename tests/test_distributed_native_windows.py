import json
from pathlib import Path

import pytest

from qccd.distributed import sequence_synthesis as synthesis
from qccd.distributed.admission import NATIVE_WINDOWS, certify, run_bytes, verification_session
from qccd.distributed.circuit import source_gates


EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "distributed"
BELL = 'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[2];\nh q[0];\ncx q[0],q[1];\n'


def test_studio_shows_archived_times_when_no_bell_deadline_is_supplied():
    from qccd.distributed.sequence_design import shuttle_choices
    request = dict(synthesis=dict(machine={}, sourceBlocks=[0]), order=[0, 0],
                   banks=[[dict(clock=dict(starts=[3], nodes=[dict(ns=7)])),
                           dict(clock=dict(starts=[5], nodes=[dict(ns=9)]))]])
    assert shuttle_choices(request, {}) == [
        dict(strategy="greedy-first", source=1, worst=14, rounds=[1, 2])]


@verification_session()
def test_checked_windows_follow_expanded_gates_placement_and_signed_capacity():
    source = BELL.replace('qreg q[2]', 'qreg q[3]') + 'cz q[1],q[2];\nswap q[0],q[2];\nt q[0];\n'
    _, gates = source_gates(source)
    homes = [0, 1, 1]
    for limit in (7, 8, 63, 64):
        result = certify(dict(source=source, homes=homes, blockLimit=limit), checker=NATIVE_WINDOWS)
        flags = [len({homes[q] for q in gate["wires"]}) == 2 for gate in gates]
        expected = [[a, b] for a in range(len(gates)) for b in range(a + 1, len(gates) + 1)
                    if 8 ** sum(flags[a:b]) <= limit]
        assert result["windows"] == expected and result["gates"] == len(gates)
        assert result["theorem"] == "QCCD.Distributed.NativeWindows.placed_windows"
    with pytest.raises(ValueError, match="source width"):
        certify(dict(source=source, homes=[0, 1], blockLimit=8), checker=NATIVE_WINDOWS)


@verification_session()
def test_sample_timeout_can_recover_by_splitting_the_window(monkeypatch, tmp_path):
    machine = json.loads((EXAMPLES / "feedback-chain-racetrack.machine.json").read_bytes())
    machine["reservedWorkPorts"] = [[0], [0]]
    compile_window = synthesis.compile_circuit

    # Limit the simulator to one attempt. At seed 7 the remote gate at index one
    # really times out, while the standalone CX has a successful calibration draw.
    from functools import partial
    monkeypatch.setattr(synthesis, "compile_circuit", partial(compile_window, attempt_limit=1))
    with pytest.raises(synthesis.NoWindowLibrary, match="factory attempts exhausted"):
        synthesis.candidate_libraries(BELL, machine, 8, 7)

    def link(source, library, path, limit, settings, *_args, **_kw):
        assert [r["sourceGates"] for r in library] == [[gate] for gate in source_gates(source)[1]]
        assert settings["allWindows"] is True
        synthesis.check_synthesis(dict(source=source, synthesis=settings), run_bytes(machine), library)
        assert settings["windowSearch"]["intervals"] == 3
        corrupted = dict(settings, windowSearch=dict(settings["windowSearch"], intervals=2))
        with pytest.raises(ValueError, match="source-window proof"):
            synthesis.check_synthesis(dict(source=source, synthesis=corrupted), run_bytes(machine), library)
        path.write_bytes(b"two surviving blocks")
        return {"worstBlockSumNs": 1}

    monkeypatch.setattr(synthesis, "link_library", link)
    out = tmp_path / "selected.zip"
    synthesis.synthesize_sequence(BELL, machine, out, 8, seed=7)
    assert out.read_bytes() == b"two surviving blocks"


@verification_session()
def test_block_budget_failure_does_not_publish_a_hardware_cut(tmp_path):
    from qccd.distributed.native_codesign import codesign

    previous = tmp_path / "comparison.zip"
    previous.write_bytes(b"previous comparison")
    with pytest.raises(ValueError, match="no source-block cover"):
        codesign(BELL, [EXAMPLES / "feedback-chain-racetrack.machine.json"], previous,
                 machines=True, all_windows=True, limit=7, bell_bound_ns=5_000_000)
    assert previous.read_bytes() == b"previous comparison"
