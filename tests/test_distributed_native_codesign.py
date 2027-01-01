from copy import deepcopy

import pytest

from qccd.distributed.admission import CODESIGN_SUBMISSION, NATIVE_CODESIGN, certify, verification_session


def test_failed_proof_export_restores_existing_winner(tmp_path, monkeypatch):
    from pathlib import Path
    from qccd.distributed.native_codesign import _export_files

    original = Path.replace
    winner, proof = tmp_path / "winner.zip", tmp_path / "proof.zip"
    winner.write_bytes(b"earlier winner")
    source = tmp_path / "verified.zip"
    source.write_bytes(b"verified replacement")

    def fail_second(path, dest):
        if dest == proof:
            raise OSError("proof destination unavailable")
        return original(path, dest)

    monkeypatch.setattr(Path, "replace", fail_second)
    with pytest.raises(OSError, match="proof destination unavailable"):
        _export_files([(winner, source), (proof, source)])
    assert winner.read_bytes() == b"earlier winner" and not proof.exists()


@verification_session()
def test_co_design_placement_search_binds_factory_lanes_homes_and_optical_cuts():
    from qccd.distributed.admission import PLACED_SUBMISSION
    from qccd.distributed.native_codesign import _proposal

    source = 'OPENQASM 2.0; include "qelib1.inc"; qreg q[2]; cx q[0],q[1];'
    original = dict(capacity=[2, 1], slots=[2, 1], links=[], homes=[0, 1],
                    factoryLanes=[[0, 1], [0]], singleNs=1, localCxNs=1, remoteCxNs=2)
    proposed = _proposal(original, True)
    installed = dict(proposed, homes=[0, 0])
    clock = dict(nodes=[dict(key="pulse", kind="instruction", ns=5, parents=[], locks=[])], starts=[0])
    schedule = dict(machine=installed, declaredMachine=proposed, source=source, clocks=[[clock]],
                    order=[0], bellBoundNs=20, worstBlockSumNs=5)
    def packet(machine, outcome, search=True):
        return dict(source=source, bellBoundNs=20, minimizeRelayPairs=search,
                    inputs=[dict(machine=machine, **outcome)])

    proof = certify(packet(original, dict(schedule=schedule)), checker=PLACED_SUBMISSION)
    assert proof["installedDataHomes"] == [[0, 0]] and proof["costs"] == [5]
    assert proof["bellPairs"] == [0] and proof["paretoInputs"] == [0]
    changed = dict(schedule, machine=dict(installed, factoryLanes=[[0, 0], [0]]))
    with pytest.raises(ValueError, match="installed native hardware"):
        certify(packet(original, dict(schedule=changed)), checker=PLACED_SUBMISSION)
    fixed = dict(proposed, homes=[0, 1])
    with pytest.raises(ValueError, match="fixed homes"):
        certify(packet(fixed, dict(schedule=dict(schedule, declaredMachine=fixed)), False),
                checker=PLACED_SUBMISSION)
    cut = dict(interaction=[0, 1], regions=[0, 1], fixedHomes=True, groups=[[0, 1]], divisor=2)
    with pytest.raises(ValueError, match="fit in the declared optical regions"):
        certify(packet(original, dict(cut=cut)), checker=PLACED_SUBMISSION)

    # Two trade-offs, including a tied proposal and a dominated schedule. Independent
    # clock events permit three bounded preparations to overlap; selections can repeat a bank.
    def priced(preparations, rounds, time):
        nodes = [dict(key=f"bell{i}", kind="factory", job=i, ns=1, parents=[], locks=[])
                 for i in range(preparations)]
        nodes.append(dict(clock["nodes"][0], ns=time))
        return dict(schedule, clocks=[[dict(nodes=nodes, starts=[0] * len(nodes))]], order=[0] * rounds,
                    worstBlockSumNs=max(time, 20 if preparations else 0) * rounds)
    compared = [priced(0, 2, 16), priced(3, 1, 5), priced(1, 2, 28), priced(3, 1, 5)]
    multiple = dict(source=source, bellBoundNs=20, minimizeRelayPairs=True,
                    inputs=[dict(machine=original, schedule=s) for s in compared])
    proof = certify(multiple, checker=PLACED_SUBMISSION)
    assert proof["paretoInputs"] == [0, 1, 3] and proof["bellPairs"] == [0, 3, 2, 3]
    assert proof["costs"] == [32, 20, 56, 20] and proof["selectedInput"] == 1
    forged = deepcopy(compared[1])
    forged["clocks"][0].append(clock)
    with pytest.raises(ValueError, match="demand differs across signed native arms"):
        certify(packet(original, dict(schedule=forged)), checker=PLACED_SUBMISSION)


def test_comparison_distinguishes_the_submitted_machine_from_optimized_homes():
    import json
    from zipfile import ZipFile
    from qccd.distributed.native_codesign import _candidate
    from qccd.site.distributed_sequence import ASSETS, RELAY_PLACED

    path = ASSETS / f"{RELAY_PLACED}.zip"
    with ZipFile(path) as archive:
        original = json.loads(archive.read("input-machine.json"))
        selected = json.loads(archive.read("machine.json"))
        receipt = json.loads(archive.read("receipt.json"))
    assert original["homes"] != selected["homes"]
    witness, _ = _candidate(path, path.name, receipt, machine=original, submission=True)
    assert witness["declaredMachine"] == original and witness["machine"]["homes"] == selected["homes"]
    with pytest.raises(ValueError, match="different input machine"):
        _candidate(path, path.name, receipt, machine=selected, submission=True)


def test_a_pair_search_submission_needs_the_native_request_certificate(tmp_path):
    import json
    from zipfile import ZipFile
    from qccd.distributed.native_codesign import _candidate
    from qccd.site.distributed_screening import ASSETS, PLACEMENT_ARCHIVE

    path = tmp_path / "controller.zip"
    with ZipFile(ASSETS / PLACEMENT_ARCHIVE) as bundle:
        path.write_bytes(bundle.read("designs/0.zip"))
    with ZipFile(path) as archive:
        free = json.loads(archive.read("input-machine.json"))
        receipt = json.loads(archive.read("receipt.json"))
    _, row = _candidate(path, path.name, receipt, machine=free, submission=True)
    assert row["remoteCalls"] == 0
    with pytest.raises(ValueError, match="verified native relay run"):
        _candidate(path, path.name, dict(receipt, relayConsumption={}), machine=free, submission=True)


@pytest.mark.cert
def test_hardware_comparison_passes_repeat_and_shuttle_search_to_each_machine(tmp_path, monkeypatch):
    import json
    from io import BytesIO
    from zipfile import ZipFile
    from qccd.distributed import native_codesign
    from qccd.distributed.__main__ import main
    from qccd.site.distributed_sequence import ASSETS, CODESIGN

    with ZipFile(ASSETS / CODESIGN) as archive:
        source = tmp_path / "circuit.qasm"
        source.write_bytes(archive.read("input.qasm"))
        candidates = [archive.read(f"designs/{i}.zip") for i in (0, 1)]
    machines = []
    for i, data in enumerate(candidates):
        machine = tmp_path / f"machine-{i}.json"
        with ZipFile(BytesIO(data)) as built:
            machine.write_bytes(built.read("machine.json"))
        machines.append(machine)
    invoked = []
    caches = []

    def capture(text, design, target, limit, *, seed, bell_bound_ns, repeat_unit, shuttle_search, native_cache,
                all_windows, pre_herald):
        i = len(invoked)
        caches.append(native_cache)
        assert native_cache is caches[0]
        assert all_windows is False and pre_herald is False
        assert text == source.read_text() and design == json.loads(machines[i].read_bytes())
        invoked.append((limit, seed, bell_bound_ns, repeat_unit, shuttle_search))
        target.write_bytes(candidates[i])
        with ZipFile(target) as archive:
            return json.loads(archive.read("receipt.json"))

    monkeypatch.setattr(native_codesign, "synthesize_sequence", capture)
    output = tmp_path / "comparison.zip"
    cut = tmp_path / "disconnected.json"
    cut.write_text(json.dumps(dict(json.loads(machines[0].read_bytes()), links=[])))
    direct_line = tmp_path / "direct-line.json"
    direct_line.write_text(json.dumps(dict(capacity=[1, 1, 1], homes=[0, 2], slots=[1, 1, 1],
                                           links=[dict(a=0, b=1, channel=0), dict(a=1, b=2, channel=1)],
                                           singleNs=10, localCxNs=100, remoteCxNs=1000)))
    submitted = [cut, direct_line, *machines, cut]
    assert main(["codesign-native-sequence", str(source), "--machines", *map(str, submitted),
                 "--out", str(output), "--repeat-unit", "--shuttle-search", "repair", "--block-limit", "8",
                 "--bell-bound-ns", "5000000"]) == 0
    assert invoked == [(8, 2, 5_000_000, True, "repair")] * 2 and output.exists()
    with ZipFile(output) as archive:
        saved = json.loads(archive.read("selection.json"))
        witness = json.loads(archive.read("selected-controller.json"))
    assert saved["selectedInput"] == saved["selected"] + 2
    assert saved["selectedController"]["selectedInput"] == saved["selectedInput"]
    assert saved["selectedController"]["worstNs"] == saved["worstNs"]
    complete = saved["controllerPortfolio"]
    assert complete["selectedInput"] == saved["selectedInput"]
    assert complete["costs"] == saved["coverage"]["costs"]
    assert [c is not None for c in complete["controllers"]] == [False, False, True, True, False]
    assert witness["program"]["order"] == witness["inputs"][saved["selectedInput"]]["schedule"]["order"]
    assert saved["coverage"]["costs"] == [None, None, *saved["proof"]["designWorstNs"], None]
    assert saved["inputs"][1]["certificate"]["theorem"].endswith(".fixed_no_schedule")
    assert [r["name"] for r in saved["inputs"]] == [p.name for p in submitted]
    assert saved["coverage"]["theorem"].endswith(".selected_minimum")
    with pytest.raises(ValueError, match="or their order"):
        native_codesign.check_codesign(output, machines=[direct_line, cut, *reversed(machines), cut])


@verification_session()
def test_all_cut_machine_submission_replays_and_keeps_existing_export(tmp_path):
    import json
    from zipfile import ZipFile
    from qccd.distributed.native_codesign import codesign, check_codesign

    machine = dict(capacity=[1, 1], slots=[1, 1], links=[], singleNs=1, localCxNs=1, remoteCxNs=2)
    paths = [tmp_path / "free.json", tmp_path / "fixed.json"]
    for path, m in zip(paths, (machine, dict(machine, homes=[0, 1])), strict=True):
        path.write_text(json.dumps(m))
    source = 'OPENQASM 2.0; include "qelib1.inc"; qreg q[2]; cx q[0],q[1];'
    output = tmp_path / "cuts.zip"
    report = codesign(source, paths, output, machines=True, bell_bound_ns=2)
    assert report["selected"] is None and report["worstNs"] is None and report["designs"] == []
    assert report["coverage"]["theorem"].endswith(".all_cut") and report["coverage"]["costs"] == [None, None]
    assert [row["cut"]["fixedHomes"] for row in report["inputs"]] == [False, True]
    assert check_codesign(output, machines=paths) == report
    dest = tmp_path / "prior.zip"
    dest.write_bytes(b"prior")
    with pytest.raises(ValueError, match="no schedule to export"):
        check_codesign(output, dest)
    assert dest.read_bytes() == b"prior"
    with ZipFile(output) as z:
        files = {name: z.read(name) for name in z.namelist()}
    report["inputs"][0]["certificate"] = report["inputs"][1]["certificate"]
    files["selection.json"] = json.dumps(report).encode()
    with ZipFile(output, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    with pytest.raises(ValueError, match="fresh native verification"):
        check_codesign(output)


def test_gallery_opens_the_verified_winner_when_archive_and_display_orders_differ(tmp_path, monkeypatch):
    from shutil import copyfile
    from zipfile import ZipFile
    import json
    from qccd.site import distributed_sequence as gallery

    with ZipFile(gallery.ASSETS / gallery.CODESIGN) as archive:
        report = json.loads(archive.read("selection.json"))
    monkeypatch.setattr(gallery, "check_codesign", lambda path: report)
    for slug, _, _ in gallery.DESIGNS:
        copyfile(gallery.ASSETS / f"{slug}.zip", tmp_path / f"{slug}.zip")
    section = gallery.hardware_selection(tmp_path)
    winner = report["designs"][report["selected"]]["name"].removesuffix(".zip")
    assert f'href="designs/{winner}/"' in section


@verification_session()
def test_comparison_reprices_native_clocks_checks_sources_and_finds_first_minimum():
    source = 'OPENQASM 2.0; include "qelib1.inc"; qreg q[2]; cx q[0],q[1];'
    prepare = dict(key="pair", kind="factory", job=0, ns=2, parents=[], locks=["lane"])
    pulse = dict(key="pulse", kind="instruction", ns=5, parents=[], locks=["lane"])
    serial = dict(nodes=[prepare, pulse], starts=[0, 2])
    parallel = dict(nodes=[prepare, dict(pulse, locks=["other"])], starts=[0, 0])
    def candidate(clock, total):
        return dict(source=source, bellBoundNs=20, clocks=[[clock]], order=[0, 0], worstBlockSumNs=total)
    packet = dict(source=source, bellBoundNs=20, designs=[
        candidate(serial, 50), candidate(parallel, 40), candidate(parallel, 40)])
    result = certify(packet, checker=NATIVE_CODESIGN)
    assert (result["selected"], result["designWorstNs"]) == (1, [50, 40, 40])
    for key, value, message in [
            ("worstBlockSumNs", 14, "bounded native clocks"),
            ("bellBoundNs", 2, "different Bell service bound"),
            ("source", source.replace("q[0],q[1]", "q[1],q[0]"), "different source circuit"),
            ("order", [1], "absent native bank")]:
        changed = deepcopy(packet)
        changed["designs"][0][key] = value
        with pytest.raises(ValueError, match=message):
            certify(changed, checker=NATIVE_CODESIGN)


@verification_session()
def test_lean_checks_cut_against_original_links_and_freedom_to_place():
    source = 'OPENQASM 2.0; include "qelib1.inc"; qreg q[2]; cx q[0],q[1];'
    machine = dict(capacity=[2, 1], slots=[1, 1], links=[], homes=[0, 1],
                   singleNs=1, localCxNs=1, remoteCxNs=2)
    cut = dict(interaction=[0, 1], regions=[0, 1], fixedHomes=True)
    record = dict(source=source, bellBoundNs=2, inputs=[dict(machine=machine, cut=cut)])
    assert certify(record, checker=CODESIGN_SUBMISSION)["costs"] == [None]
    connected = dict(machine, links=[dict(a=0, b=1, channel=0)])
    # A cut may not replace the submitted machine with its own disconnected copy.
    record["inputs"] = [dict(machine=connected, cut=dict(cut, machine=machine))]
    with pytest.raises(ValueError, match="crosses the proposed cut"):
        certify(record, checker=CODESIGN_SUBMISSION)
    # With free homes both wires fit on module zero. Claiming fixed homes inside the cut cannot exclude this design.
    free = {k: v for k, v in machine.items() if k != "homes"}
    record["inputs"] = [dict(machine=free, cut=dict(cut, groups=[[0, 1]], divisor=2))]
    with pytest.raises(ValueError, match="fit in the declared optical regions"):
        certify(record, checker=CODESIGN_SUBMISSION)


def test_historical_controller_fingerprints_require_identical_portfolio_evidence():
    from copy import deepcopy
    import json
    from zipfile import ZipFile
    from qccd.distributed.admission import CLOSED_SEQUENCE_HASH, CONTROLLER_PORTFOLIO, SELECTED_CONTROLLER, checker_hash
    from qccd.distributed.native_codesign import same_portfolio
    from qccd.site.distributed_sequence import ASSETS

    with ZipFile(ASSETS / "fanout-controller-comparison.zip") as archive:
        saved = json.loads(archive.read("selection.json"))
    fresh = deepcopy(saved)
    for field, checker in (("selectedController", SELECTED_CONTROLLER), ("controllerPortfolio", CONTROLLER_PORTFOLIO)):
        old = saved[field]["checker_sha256"]
        fresh[field]["checker_sha256"] = checker_hash(checker, CLOSED_SEQUENCE_HASH[checker][old])
    assert same_portfolio(saved, fresh)
    fresh["controllerPortfolio"]["worstNs"] += 1
    assert not same_portfolio(saved, fresh)
