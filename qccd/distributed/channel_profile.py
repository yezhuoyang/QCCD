"""Select native distributed programs with measured or specified Bell service bounds per channel."""
import json
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from .admission import (BLOCK_LIMITED_MACHINES, NATIVE_BLOCK_MACHINES, CHANNEL_MACHINES, CHANNEL_PROFILE, CHANNEL_WIRINGS,
                        certify, run_bytes, verification_session)
from .controller_bundle import check_profile_program, wiring_programs, write_bundle
from .native_sequence import simulate_sequence
from .service_margin import read_native_candidates


def validate_profile(profile):
    if not isinstance(profile, dict) or set(profile) != {"defaultNs", "channels"}:
        raise ValueError("a service profile needs defaultNs and channels")
    if type(profile["defaultNs"]) is not int or profile["defaultNs"] < 0 or not isinstance(profile["channels"], list):
        raise ValueError("supply a nonnegative default service bound and a list of channel overrides")
    seen = set()
    for entry in profile["channels"]:
        if (not isinstance(entry, list) or len(entry) != 2 or
                any(type(n) is not int or n < 0 for n in entry)):
            raise ValueError("each channel override is a pair of nonnegative integers [channel, boundNs]")
        channel, _ = entry
        if channel in seen:
            raise ValueError(f"duplicate bound for optical channel {channel}")
        seen.add(channel)


def simulate_profile(program, receipt, profile, row):
    overrides = dict(profile["channels"])
    chosen, services = [], []
    for k, index in zip(program["order"], row["armIndices"], strict=True):
        case = program["banks"][k][index]
        jobs = {}
        for event in case["clock"]["nodes"]:
            if event["kind"] == "factory":
                lock, = [s for s in event["locks"] if s.startswith("optical/")]
                channel = int(lock.removeprefix("optical/"))
                jobs[event["job"]] = overrides.get(channel, profile["defaultNs"])
        chosen.append((k, index, case))
        services.append(jobs)
    sim, _, _ = simulate_sequence(program, receipt, chosen, None, service_times=services)
    if sim["elapsedNs"] != row["worstNs"] or not sim["processFidelity"] >= 1 - 1e-10:
        raise ValueError("the simulated channel or physical finish differs from the certified execution")
    return dict(sim, armIndices=row["armIndices"], serviceTimesByBlock=[sorted(r.items()) for r in services])


def _profiles(first, output, also, inputs):
    pairs = [(Path(profile), Path(target)) for profile, target in [(first, output), *also]]
    outputs = {target.resolve() for _, target in pairs}
    protected = {Path(f).resolve() for f in inputs} | {f.resolve() for f, _ in pairs}
    if len(outputs) != len(pairs) or outputs & protected:
        raise ValueError("each profile needs a distinct proof destination separate from all inputs")
    cases = []
    for path, target in pairs:
        profile = json.loads(path.read_bytes())
        validate_profile(profile)
        cases.append((profile, target))
    return cases


def _compare(source_file, paths, machines, profiles, simulate, *, submission=None, factory=None, block_limit=None):
    from .native_codesign import _export_files

    if submission is not None and not paths:
        source, candidates, receipts = Path(source_file).read_text(encoding="utf-8"), [], []
    else:
        source, candidates, receipts = read_native_candidates(source_file, paths, profiles[0][1], machines)
    primary = profiles[0][1]
    primary.parent.mkdir(parents=True, exist_ok=True)
    results, outputs = [], []
    with TemporaryDirectory(dir=primary.parent) as tmp:
        for number, (profile, target) in enumerate(profiles):
            packet = dict(format="qccd.channel-profile.v1", source=source, profile=profile, candidates=candidates)
            checker = CHANNEL_PROFILE
            if submission is not None:
                packet.update(format="qccd.channel-machines.v1", machines=submission)
                checker = CHANNEL_MACHINES
            if factory is not None:
                packet.update(format="qccd.channel-wirings.v1", **factory)
                checker = CHANNEL_WIRINGS
            if block_limit is not None and block_limit < 8:
                packet.update(format="qccd.block-limited-machines.v1", blockLimit=block_limit)
                checker = BLOCK_LIMITED_MACHINES
                if any("nativeBlockCut" in entry for entry in submission):
                    packet["format"] = "qccd.native-block-machines.v1"
                    checker = NATIVE_BLOCK_MACHINES
            result = certify(packet, checker=checker)
            simulations = ([simulate_profile(p["program"], receipt, profile, row)
                            for p, receipt, row in zip(candidates, receipts, result["controllers"], strict=True)]
                           if simulate else None)
            selected, proof = Path(tmp) / "selected.zip", Path(tmp) / f"profile-{number}.zip"
            winner = result["selectedInput"]
            if winner is not None:
                copyfile(paths[winner], selected)
                check_profile_program(packet, result, selected)
            write_bundle(proof, run_bytes(packet), result)
            with ZipFile(proof, "a", ZIP_DEFLATED) as archive:
                if winner is not None:
                    archive.write(selected, "selected.zip")
                if factory is not None:
                    for _, index, filename in wiring_programs(result):
                        if filename != "selected.zip":
                            archive.write(paths[index], filename)
                if simulations is not None:
                    archive.writestr("simulations.json", run_bytes(simulations))
            outputs.append((target, proof))
            results.append(result if simulations is None else dict(result, simulations=simulations))
        _export_files(outputs)
    if len(results) == 1:
        return results[0]
    return dict(profiles=[dict(profile=profile, result=result)
                          for (profile, _), result in zip(profiles, results, strict=True)])


@verification_session()
def select_channel_profile(source_file, archives, profile_file, output, *, simulate=False, machines=None, also=()):
    paths = list(map(Path, archives))
    machines = None if machines is None else list(map(Path, machines))
    profiles = _profiles(profile_file, output, also, [source_file, *paths, *(machines or [])])
    return _compare(source_file, paths, machines, profiles, simulate)


@verification_session()
def compile_channel_profile(source_file, designs, profile_file, output, *, limit=64, simulate=False, also=(),
                            lane_budget=None, candidate_limit=None):
    """Compile from QASM and optimize across complete controllers generated on each machine."""
    from .native_codesign import classify_machines
    from .sequence_synthesis import BlockBudgetExclusion, synthesize_sequence

    output, source_file, profile_file = Path(output), Path(source_file), Path(profile_file)
    designs = list(map(Path, designs))
    if not designs:
        raise ValueError("supply at least one machine design")
    if type(limit) is not int or limit < 1:
        raise ValueError("the per-block program limit must be positive")
    profiles = _profiles(profile_file, output, also, [source_file, *designs])
    source = source_file.read_text(encoding="utf-8")
    factory = None
    if lane_budget is None:
        if candidate_limit is not None:
            raise ValueError("a wiring candidate limit requires a lane budget")
        submission = [dict(name=p.name, machine=json.loads(p.read_bytes())) for p in designs]
    else:
        from .factory_budget import family
        if len(designs) != 1:
            raise ValueError("supply one hardware template for a lane budget")
        template = json.loads(designs[0].read_bytes())
        factory = dict(template=template, budget=lane_budget)
        wirings, _ = family(template, lane_budget, candidate_limit)
        submission = [dict(name=f"wiring-{i}.json", machine=m) for i, m in enumerate(wirings)]
    inputs, eligible = classify_machines(source, submission)
    for entry, outcome in zip(submission, inputs, strict=True):
        if "cut" in outcome:
            entry["cut"] = outcome["cut"]
    output.parent.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=output.parent) as tmp:
        folder, programs, machines, cache = Path(tmp), [], [], {}
        original = folder / "original.qasm"
        original.write_bytes(source.encode("utf-8"))
        for i in eligible:
            design = folder / f"machine-{i}.json"
            machine = submission[i]["machine"]
            design.write_bytes(run_bytes(machine))
            def retain(candidates):
                submission[i]["controllerCount"] = len(candidates)
                for j, path in enumerate(candidates):
                    candidate = folder / f"machine-{i}-program-{j}.zip"
                    copyfile(path, candidate)
                    programs.append(candidate)
                    machines.append(design)

            try:
                synthesize_sequence(source, machine, folder / f"nominal-{i}.zip",
                                    limit, native_cache=cache, pre_herald=True, on_candidates=retain)
            except BlockBudgetExclusion as exc:
                submission[i][exc.field] = exc.evidence
        return _compare(original, programs, machines, profiles, simulate, submission=submission,
                        factory=factory, block_limit=limit)
