"""Compare two native issue orders without an upper bound on Bell service time."""
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from .admission import NATIVE_OPEN_SERVICE, OPEN_PORTFOLIO, RETIMED_PLAYBACK, certify, run_bytes, verification_session
from .boundary_replay import simulate_network
from .continuous import price_order
from .controller_bundle import check_open_service_archive, write_bundle
from .design_selection import matched_native_clocks


def replay_open_service(packet, receipt):
    for metric, key in enumerate(("dataReady", "allReturned")):
        for left, direction in enumerate(("firstMinusSecond", "secondMinusFirst")):
            replay_difference(packet, receipt[key][direction], metric, left, 1-left)


def replay_difference(packet, row, metric, left, right):
    floors = {f["job"]: f["minimumNs"] for f in packet["floors"]}
    plans = packet["plans"]

    def finish(plan, durations, metric):
        order = [dict(n, ns=durations[n["job"]]) if n["kind"] == "factory" else n for n in plan]
        return price_order(order, estimate=False)[0][metric]

    durations = dict(row["durations"])
    if (len(durations) != len(row["durations"]) or durations.keys() != floors.keys()
            or any(durations[j] < lo for j, lo in floors.items())):
        raise ValueError("timing witness differs from the declared Bell service floors")
    lhs = finish(plans[left], durations, metric)
    rhs = finish(plans[right], durations, metric)
    if [lhs, rhs] != [row["leftNs"], row["rightNs"]]:
        raise ValueError("native replay differs from the reported clock witness")
    if row["status"] == "finite":
        if lhs - rhs != row["maximumDifferenceNs"]:
            raise ValueError("native replay does not attain the signed timing bound")
    elif row["status"] == "unbounded":
        jobs = set(row["raisedJobs"])
        offset = finish(plans[right], floors, metric)
        probe = packet["probeNs"]
        expected = {j: lo + (offset + probe + 1 if j in jobs else 0) for j, lo in floors.items()}
        if (not jobs <= floors.keys() or row["offsetNs"] != offset or row["probeNs"] != probe
                or durations != expected or lhs - rhs <= probe):
            raise ValueError("native replay does not exceed the requested delay on the unbounded ray")
    else:
        raise ValueError("unknown timing classification")


def simulate_witnesses(packet, receipt):
    # Source job numbers may differ from native job numbers, especially on relayed gates.
    queries = [dict(receipt[key][direction]["durations"])
               for key in ("dataReady", "allReturned") for direction in ("firstMinusSecond", "secondMinusFirst")]
    return simulate_durations(packet, queries)


def simulate_durations(packet, queries):
    orders = [sorted(mapping) for mapping in packet["mappings"]]
    groups = [dict(arm=case, profiles=[[d[shared] for _, shared in mapping] for d in queries])
              for case, mapping in zip(packet["cases"], orders, strict=True)]
    playback = certify(dict(cases=groups), checker=RETIMED_PLAYBACK)
    results = []
    for i, programs in enumerate(playback["runs"]):
        plan, case = packet["plans"][i], packet["cases"][i]
        rows = []
        for d, program in zip(queries, programs, strict=True):
            order = [dict(n, ns=d[n["job"]]) if n["kind"] == "factory" else n for n in plan]
            times, starts = price_order(order, estimate=False)
            if program["jobs"] != [local for local, _ in orders[i]] or program["starts"] != starts:
                raise ValueError("retimed native playback differs from the comparison witness")
            rows.append(dict(dataReadyNs=times[0], allReturnedNs=times[1],
                             **simulate_network(case["circuit"], program)))
        results.append(rows)
    return results


def service_packet(paths, minimum_ns, overrides, probe_ns, statevector, version):
    if any(type(v) is not int or v < 0 for v in (minimum_ns, probe_ns)):
        raise ValueError("minimum service time and probe must be nonnegative integer nanoseconds")
    # The bound is proved for the certified programs, so for the issue orders before any swap.
    _, plans, labels, reports, matched, cases = matched_native_clocks(paths, statevector=statevector, swaps=False)
    floors = dict.fromkeys((label["job"] for label in labels), minimum_ns)
    seen = set()
    for job, minimum in overrides:
        if type(job) is not int or job in seen or job not in floors or type(minimum) is not int or minimum < 0:
            raise ValueError("expected one nonnegative service floor per named source request")
        floors[job] = minimum
        seen.add(job)
    packet = dict(format=version, cases=cases, plans=plans, requests=labels,
                  mappings=[r["factoryJobMap"] for r in reports], archiveDigests=[r["sha256"] for r in reports],
                  floors=[dict(job=j, minimumNs=t) for j, t in sorted(floors.items())], probeNs=probe_ns)
    return packet, reports, matched


def save_service_proof(dest, paths, packet, receipt, simulations):
    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=dest.parent) as tmp:
        staged = Path(tmp) / "proof.zip"
        write_bundle(staged, run_bytes(packet), receipt)
        with ZipFile(staged, "a", compression=ZIP_DEFLATED) as archive:
            if simulations is not None:
                archive.writestr("simulations.json", run_bytes(simulations))
            for i, path in enumerate(paths):
                data = path.read_bytes()
                check_open_service_archive(packet, i, data)
                archive.writestr(f"designs/{i}.zip", data)
        staged.replace(dest)


@verification_session()
def compare_open_service(first, second, minimum_ns=0, overrides=(), *, probe_ns=0, statevector=False, proof_out=None):
    paths = [Path(first), Path(second)]
    if proof_out is not None and Path(proof_out).resolve() in {p.resolve() for p in paths}:
        raise ValueError("use a separate proof path from the two designs")
    packet, reports, matched = service_packet(paths, minimum_ns, overrides, probe_ns, statevector, "qccd.open-service.v1")
    receipt = certify(packet, checker=NATIVE_OPEN_SERVICE)
    replay_open_service(packet, receipt)
    simulations = simulate_witnesses(packet, receipt) if statevector else None
    if proof_out is not None:
        save_service_proof(Path(proof_out), paths, packet, receipt, simulations)
    result = dict(designs=reports, requests=packet["requests"], comparisonInput=packet, receipt=receipt, sourceRequests=matched)
    if simulations is not None:
        result["witnessSimulations"] = simulations
    return result


def replay_open_portfolio(packet, receipt):
    count = len(packet["plans"])
    histories = {}
    for metric, objective in enumerate(("dataReady", "allReturned")):
        result = receipt[objective]
        rows = result["rows"]
        if [r["design"] for r in rows] != list(range(count)) or not rows:
            raise ValueError("portfolio rows differ from the candidate list")
        delays = []
        for i, row in enumerate(rows):
            cells = row["against"]
            if len(cells) != count:
                raise ValueError("portfolio comparison omits competitors")
            for j, cell in enumerate(cells):
                replay_difference(packet, cell, metric, i, j)
            delay = (None if any(c["status"] == "unbounded" for c in cells)
                     else max(0, *(c["maximumDifferenceNs"] for c in cells)))
            if row["maxDelayNs"] != delay:
                raise ValueError("portfolio row differs from its worst native timing loss")
            delays.append(delay)
            worst = next(c for c in cells if c.get("maximumDifferenceNs") == delay)
            key = tuple(sorted(dict(worst["durations"]).items()))
            histories[key] = dict(key)
        winner = min(range(count), key=lambda i: (delays[i] is None, delays[i] or 0))
        if result["selected"] != winner or result["maxDelayNs"] != delays[winner]:
            raise ValueError("selected schedule differs from the minimax native schedule")
    return list(histories.values())


@verification_session()
def select_open_portfolio(paths, minimum_ns=0, overrides=(), *, probe_ns=0, objective="dataReady",
                          statevector=False, selected_out=None, proof_out=None):
    from .design_selection import export_selected

    paths = [Path(p) for p in paths]
    if not paths or objective not in ("dataReady", "allReturned"):
        raise ValueError("expected a nonempty portfolio and known timing objective")
    outputs = [Path(p).resolve() for p in (selected_out, proof_out) if p is not None]
    if len(set(outputs)) != len(outputs) or set(outputs).intersection(p.resolve() for p in paths):
        raise ValueError("use separate paths for inputs, proof and selected design")
    packet, reports, matched = service_packet(paths, minimum_ns, overrides, probe_ns, statevector,
                                              "qccd.open-portfolio.v1")
    receipt = certify(packet, checker=OPEN_PORTFOLIO)
    queries = replay_open_portfolio(packet, receipt)
    simulations = None
    if statevector:
        simulations = dict(durations=[sorted(d.items()) for d in queries],
                           runs=simulate_durations(packet, queries))
    if proof_out is not None:
        save_service_proof(Path(proof_out), paths, packet, receipt, simulations)
    selected = receipt[objective]["selected"]
    if selected_out is not None:
        export_selected(paths[selected], reports[selected]["sha256"], selected_out)
    result = dict(selected=selected, objective=objective, designs=reports, requests=packet["requests"],
                  comparisonInput=packet, receipt=receipt, sourceRequests=matched)
    if simulations is not None:
        result["witnessSimulations"] = simulations
    return result
