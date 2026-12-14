import json
from hashlib import sha256
from zipfile import ZipFile

import pytest

from qccd.distributed.admission import BLOCK_LIMITED_MACHINES, CHANNEL_MACHINES, CHANNEL_PROFILE, certify, verification_session
from qccd.distributed.channel_profile import compile_channel_profile, validate_profile
from qccd.distributed.controller_bundle import check_profile_program
from qccd.site.distributed_factory_deadline import ASSETS, channel_archive, channel_profile, paired_channel_trials


def test_optical_profiles_reject_ambiguous_or_negative_bounds():
    for profile in ({"defaultNs": True, "channels": []}, {"defaultNs": -1, "channels": []},
                    {"defaultNs": 1, "channels": [[0, 1], [0, 1]]},
                    {"defaultNs": 1, "channels": [[1, False]]},
                    {"defaultNs": 1, "channels": [[-1, 5]]}, {"channels": []}):
        with pytest.raises(ValueError):
            validate_profile(profile)
    validate_profile({"defaultNs": 0, "channels": [[3, 0], [0, 11]]})


def test_repeated_native_arm_checks_each_distinct_duration_vector_once(monkeypatch):
    from qccd.distributed import native_sequence

    node = dict(kind="factory", job=0, key="pair/0", parents=[], locks=["optical/0"], ns=17)
    arm = dict(clock=dict(nodes=[node]), circuit=dict(jobs=[dict(prep=dict(attempts=[dict(durationNs=17)]))]))

    def check_batch(packet, *, checker):
        assert checker == native_sequence.RETIMED_PLAYBACK
        assert [c["profiles"] for c in packet["cases"]] == [[[11], [3]]]
        return dict(runs=[[dict(jobs=[0], starts=[0]) for _ in range(2)]])

    monkeypatch.setattr(native_sequence, "certify", check_batch)
    rows = [(0, 0, arm)] * 3
    segments, clocks, finishes, waits = native_sequence.playback_segments(
        rows, None, service_times=[{0: 11}, {0: 3}, {0: 11}])
    assert len(segments) == len(clocks) == 3 and finishes == waits == [11, 3, 11]
    for bad in ([{0: 1}], [{1: 11}] * 3, [{0: True}] * 3):
        with pytest.raises(ValueError):
            native_sequence.playback_segments(rows, None, service_times=bad)


def test_portable_winner_binds_the_source_listing_even_if_the_archive_digest_is_updated(tmp_path):
    archive = tmp_path / "selected.zip"
    program = {"source": "OPENQASM 2.0; qreg q[1]; h q[0];"}
    with ZipFile(archive, "w") as z:
        z.writestr("sequence.json", json.dumps(program))
        z.writestr("input.qasm", program["source"] + " x q[0];")
    candidate = dict(archiveSha256=sha256(archive.read_bytes()).hexdigest(), program=program)
    with pytest.raises(ValueError, match="selected native source"):
        check_profile_program(dict(source=program["source"], candidates=[candidate]), {"selectedInput": 0}, archive)


def test_swapping_slow_channel_changes_the_certified_winner(tmp_path):
    winners = []
    for slow, expected in enumerate(((13_687_000, 11_977_000), (12_196_000, 12_822_000))):
        with ZipFile(ASSETS / channel_archive(slow)) as z:
            packet, receipt, sims = [json.loads(z.read(name)) for name in
                                     ("witness.json", "receipt.json", "simulations.json")]
            assert json.loads(z.read("profile.json")) == packet["profile"] == channel_profile(slow)
            selected = tmp_path / f"winner-{slow}.zip"
            selected.write_bytes(z.read("selected.zip"))
        check_profile_program(packet, receipt, selected)
        winners.append(receipt["selectedInput"])
        for c, row, sim, ns in zip(packet["candidates"], receipt["controllers"], sims, expected, strict=True):
            p = c["program"]
            assert ns == row["worstNs"] == sim["elapsedNs"]
            assert row["armIndices"] == sim["armIndices"]
            assert 1 - 1e-10 <= sim["processFidelity"] and sim["branchProbability"] > 0
            for k, arm, jobs in zip(p["order"], row["armIndices"], sim["serviceTimesByBlock"], strict=True):
                service = dict(jobs)
                for n in p["banks"][k][arm]["clock"]["nodes"]:
                    if n["kind"] == "factory":
                        assert service[n["job"]] == (8_000_000 if f"optical/{slow}" in n["locks"] else 1_000_000)
        trials = paired_channel_trials([p["program"] for p in packet["candidates"]], packet["profile"], expected)
        i = receipt["selectedInput"]
        assert sum(t["finishNs"][i] < t["finishNs"][1-i] for t in trials) == (128, 100)[slow]
        assert any(t["arms"][0] != t["arms"][1] for t in trials)
    assert winners == [1, 0]
    with pytest.raises(ValueError, match="selected controller archive"):
        check_profile_program(packet, receipt, tmp_path / "winner-0.zip")


@verification_session()
def test_compile_local_source_and_bind_hardware_and_profile(tmp_path):
    source, hardware, profile, output = [tmp_path / n for n in ("h.qasm", "chain.json", "rates.json", "result.zip")]
    source.write_text('OPENQASM 2.0; include "qelib1.inc"; qreg q[1]; h q[0];')
    machine = dict(homes=[0], capacity=[1], slots=[0], links=[], singleNs=10000, localCxNs=550000,
                   remoteCxNs=1602000, endpoints=[dict(architecture="chain4", gate="C0", storage="C1", ports=[])])
    hardware.write_text(json.dumps(machine))
    profile.write_text(json.dumps(channel_profile(0)))
    other_profile, other_proof = tmp_path / "other.json", tmp_path / "other.zip"
    other_profile.write_text(json.dumps(channel_profile(1)))
    reports = compile_channel_profile(source, [hardware], profile, output, limit=1, simulate=True,
                                      also=[(other_profile, other_proof)])["profiles"]
    assert [r["profile"] for r in reports] == [channel_profile(0), channel_profile(1)]
    report = reports[0]["result"]
    with ZipFile(other_proof) as z:
        assert json.loads(z.read("profile.json")) == channel_profile(1)
    with pytest.raises(ValueError, match="distinct proof destination"):
        compile_channel_profile(source, [hardware], profile, output, also=[(other_profile, output)])
    assert report["selectedInput"] == 0 and report["simulations"][0]["processFidelity"] >= 1 - 1e-10
    with ZipFile(output) as z:
        packet = json.loads(z.read("witness.json"))
        assert json.loads(z.read("designs/0/machine.json")) == machine
        assert z.read("input.qasm").decode() == source.read_text()
    candidate = packet["candidates"][0]
    duplicate = dict(packet, machines=[dict(packet["machines"][0], controllerCount=2)], candidates=2 * [candidate])
    assert packet["format"] == "qccd.block-limited-machines.v1" and packet["blockLimit"] == 1
    tied = certify(duplicate, checker=BLOCK_LIMITED_MACHINES)
    assert tied["selectedMachine"] == tied["selectedInput"] == 0
    assert tied["controllers"] == 2 * [report["controllers"][0]]
    for forged in (dict(packet, profile=dict(defaultNs=5, channels=[[1, 0], [1, 2]])),
                   dict(packet, source=packet["source"] + "x q[0];"), dict(packet, candidates=[]),
                   dict(packet, candidates=[dict(candidate, machine=dict(machine, slots=[1]))])):
        with pytest.raises(ValueError):
            certify(forged, checker=BLOCK_LIMITED_MACHINES)


def test_search_failure_cannot_be_used_to_exclude_a_machine(tmp_path, monkeypatch):
    from qccd.distributed import sequence_synthesis
    from qccd.site.distributed_screening import machines

    source, hardware, profile, target = (tmp_path / n for n in ("bell.qasm", "machine.json", "profile.json", "proof.zip"))
    source.write_text('OPENQASM 2.0; include "qelib1.inc"; qreg q[2]; cx q[0],q[1];')
    hardware.write_text(json.dumps(machines()[1][1]))
    profile.write_text(json.dumps(channel_profile(0)))
    target.write_bytes(b"previous proof")
    def no_cover(*args, **kwargs):
        raise sequence_synthesis.NoWindowLibrary("no generated cover")
    monkeypatch.setattr(sequence_synthesis, "synthesize_sequence", no_cover)
    with pytest.raises(sequence_synthesis.NoWindowLibrary):
        compile_channel_profile(source, [hardware], profile, target, limit=1)
    assert target.read_bytes() == b"previous proof"


@verification_session()
def test_all_cut_bundle_rejects_transplanted_evidence_or_an_unexplained_absence(tmp_path):
    from qccd.distributed.controller_bundle import replay
    from qccd.site.distributed_channel_program import CUTS
    from qccd.site.distributed_screening import machines

    with ZipFile(ASSETS / CUTS) as archive:
        packet = json.loads(archive.read("witness.json"))
        result = json.loads(archive.read("receipt.json"))
        assert result["selectedInput"] is result["selectedMachine"] is None
        assert result["controllers"] == [] and result["status"] == "infeasible"
        assert json.loads(archive.read("simulations.json")) == []
        assert "selected.zip" not in archive.namelist()
        archive.extractall(tmp_path)
    a, b = packet["machines"]
    bad_groups = ([a, dict(b, machine=machines()[1][1])], [a, dict(b, controllerCount=1)],
                  [a, dict(machine=b["machine"], controllerCount=0)], [])
    for entries in bad_groups:
        with pytest.raises(ValueError):
            certify(dict(packet, machines=entries), checker=CHANNEL_MACHINES)
    (tmp_path / "selected.zip").write_bytes(b"unexpected")
    with pytest.raises(ValueError, match="unexpected native program"):
        replay(tmp_path, tmp_path)


def test_channel_compiler_preserves_each_kind_of_hardware_obstruction(tmp_path):
    from qccd.site import distributed_screening as screening

    source, profile, output = (tmp_path / name for name in ("input.qasm", "bounds.json", "cuts.zip"))
    source.write_text(screening.SOURCE)
    profile.write_text(json.dumps(channel_profile(0)))
    line = dict(homes=[0, 2], capacity=[1]*3, slots=[1]*3, singleNs=10000,
                localCxNs=550000, remoteCxNs=1602000,
                links=[dict(a=0, b=1, channel=0), dict(a=1, b=2, channel=1)])
    hardware = [line, screening.machines()[2][1], screening.entry_proposals()[2][1],
                screening.rail_proposals()[0][1], screening.comb_proposals()[0][1]]
    paths = []
    for i, machine in enumerate(hardware):
        path = tmp_path / f"{i}.json"
        path.write_text(json.dumps(machine))
        paths.append(path)
    result = compile_channel_profile(source, paths, profile, output, limit=8)
    assert result["status"] == "infeasible" and result["selectedMachine"] is None
    with ZipFile(output) as archive:
        assert "selected.zip" not in archive.namelist()
        packet = json.loads(archive.read("witness.json"))
        assert [json.loads(archive.read(f"designs/{i}/machine.json")) for i in range(5)] == hardware
    assert [m["cut"]["format"] for m in packet["machines"]] == [
        f"qccd.{kind}.v1" for kind in ("direct-placement-cut", "optical-cut", "native-seat-cut",
                                      "native-rail-cut", "rail-seat-cut")]
    assert all(row["cut"]["status"] == "infeasible" and row["controllerCount"] == 0 for row in result["machines"])


def test_portable_comparison_binds_external_machine_order_source_and_bounds(tmp_path):
    from qccd.distributed.controller_bundle import check_channel_inputs, replay
    from qccd.site.distributed_channel_program import CUTS

    with ZipFile(ASSETS / CUTS) as archive:
        archive.extractall(tmp_path)
    packet = json.loads((tmp_path / "witness.json").read_bytes())
    machines = [tmp_path / f"designs/{i}/machine.json" for i in range(2)]
    source, profile = tmp_path / "input.qasm", tmp_path / "profile.json"
    check_channel_inputs(packet, source, machines, profile)
    for changed in (machines[::-1], machines[:1], machines * 2):
        with pytest.raises(ValueError, match="machines or their order"):
            replay(tmp_path, tmp_path, machines=changed)
    # True and 1 compare equal in Python but name different input data for the Lean decoder.
    altered = json.loads(machines[0].read_bytes())
    altered["capacity"][0] = True
    machines[0].write_text(json.dumps(altered))
    with pytest.raises(ValueError, match="machines or their order"):
        check_channel_inputs(packet, machines=machines)
    profile.write_text(json.dumps(channel_profile(1)))
    with pytest.raises(ValueError, match="original channel bounds"):
        replay(tmp_path, tmp_path, profile=profile)
    source.write_text(source.read_text() + "x q[0];")
    with pytest.raises(ValueError, match="original source"):
        replay(tmp_path, tmp_path, source_file=source)


def test_winning_controller_maps_back_to_original_machine_across_two_cuts(tmp_path):
    from qccd.site.distributed_channel_program import PROOF, proposals

    with ZipFile(ASSETS / PROOF) as archive:
        packet, receipt, sims = (json.loads(archive.read(k)) for k in
                                 ("witness.json", "receipt.json", "simulations.json"))
        program = tmp_path / "winner.zip"
        program.write_bytes(archive.read("selected.zip"))
    designs = [m for _, m in proposals()]
    assert [m["machine"] for m in packet["machines"]] == designs
    assert [m["controllerCount"] for m in receipt["machines"]] == [0, 1, 0, 1]
    assert (receipt["selectedInput"], receipt["selectedMachine"]) == (1, 3)
    winner = packet["candidates"][receipt["selectedInput"]]
    assert winner["machine"] == designs[receipt["selectedMachine"]]
    check_profile_program(packet, receipt, program)
    for ns, row, sim in zip([10_481_000, 10_181_000], receipt["controllers"], sims, strict=True):
        assert ns == row["worstNs"] == sim["elapsedNs"]
        assert row["armIndices"] == sim["armIndices"] and sim["processFidelity"] >= 1 - 1e-10
