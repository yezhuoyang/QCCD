"""Issue calibrated native batches from independent optical signals on a shared block clock."""
from .admission import ARBITRATION_DISPATCH, PARALLEL_DISPATCH, certify


def compile_blocks(request, receipt, bits, clocks, replay, queries, limit, *, arbitration_splits=None):
    if any(len(bank) > limit for bank in request["banks"]):
        raise ValueError(f"an installed bank exceeds the {limit} signed-arm limit")
    elapsed, services, starts = 0, [], []
    for clock, duration in zip(clocks, replay["blockDurationsNs"], strict=True):
        waits = {node["job"]: node["ns"] for node in clock["nodes"] if node["kind"] == "factory"}
        services.extend(waits[job] for job in sorted(waits))
        starts.append([elapsed + tick for tick in clock["starts"]])
        elapsed += duration
    packet = dict(sequence=request, source=request["source"], queries=list(queries),
                  flags=[b == "1" for b in bits], services=services)
    checker = PARALLEL_DISPATCH
    if arbitration_splits is not None:
        from .arbitration import certificate

        packet["arbitration"] = [[certificate(arm["clock"]["nodes"], arbitration_splits)
                                  for arm in bank] for bank in request["banks"]]
        checker = ARBITRATION_DISPATCH
    timing = certify(packet, checker=checker)
    if (timing["starts"] != starts or timing["elapsedNs"] != elapsed
            or timing["signedPaths"] != receipt["signedBranches"] or timing["sourceTheorem"] != receipt["theorem"]):
        raise ValueError("block dispatcher differs from the verified native sequence")
    if arbitration_splits is not None:
        from .arbitration import replay_bound
        from .native_sequence import selected_rows

        bounds = [replay_bound(packet["arbitration"][bank][arm], c["nodes"])
                  for (bank, arm, _), c in zip(selected_rows(request, receipt, bits), clocks, strict=True)]
        cost = timing["arbitration"]
        if (bounds != cost["blockLowerNs"] or sum(bounds) != cost["lowerNs"]
                or elapsed - sum(bounds) != cost["gapNs"]):
            raise ValueError("native replay differs from the certified arbitration bound")
    return timing, packet
