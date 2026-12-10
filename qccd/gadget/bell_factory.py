"""Physical Bell-factory gadget and replay of the recorded distillation attempts."""
from __future__ import annotations

from ..distributed.factory import CYCLE_NS, SERIAL_FIXED_US

ZONES = ("Cool", "Photon", "Buffer", "CNOT", "Detect", "Decide")


def attempt_trace(attempts, start, end):
    """Keep simulated attempt boundaries exact, including aggregate rounding in v1 handoffs."""
    if not attempts:
        raise ValueError("Bell delivery has no herald history")
    rows = []
    raw_cycles = 0
    now = start
    for index, attempt in enumerate(attempts):
        cycles, signs, targets = (attempt[key] for key in ("cycles", "signs", "targets"))
        if (len(cycles) != 2 or any(type(c) is not int or c <= 0 for c in cycles)
                or len(signs) != 2 or any(s not in (-1, 1) for s in signs)
                or len(targets) != 2 or any(t not in (0, 1) for t in targets)):
            raise ValueError("invalid recorded four-ion distillation attempt")
        if (targets == [1, 1]) != (index == len(attempts) - 1):
            raise ValueError("delivery must end at its first bilateral acceptance")
        raw_cycles += sum(cycles)
        until = (now + attempt["durationNs"] if "durationNs" in attempt else
                 start + round(raw_cycles * CYCLE_NS) + (index+1) * 1000 * SERIAL_FIXED_US)
        if until <= now:
            raise ValueError("nonpositive factory duration")
        rows.append(dict(start=now, end=until, cycles=cycles, signs=signs, targets=targets))
        now = until
    if now != end:
        raise ValueError("herald history differs from the compiled factory reservation")
    return rows

def factory_floorplan(lanes):
    """Diagram positions follow the reservoir and return loop. Studio draws the hardware."""
    from ..viz.layout import compute_layout

    if type(lanes) is not int or lanes < 1:
        raise ValueError("a factory needs at least one output lane")
    lane_x = [116 + 58*i for i in range(lanes)]
    nodes, segments = [], []
    def node(name, x, y, cap=0, zone=None, corner=False):
        nodes.append(dict(id=name, x=x/52, y=y/52, cap=cap, zone=zone, corner=corner,
                          kind="site" if cap else "junction", deg=0))
    def rail(a, b, role="rail"):
        segments.append(dict(id=f"{a}/{b}", a=a, b=b, labels=[role], cap=2))

    node("reservoir", 17, 346, 2, "load")
    node("refill", 42, 346)
    node("return", 42, 177, corner=True)
    rail("reservoir", "refill")
    rail("return", "refill", "highway")
    previous_bottom, previous_top = "refill", "return"
    for lane, x in enumerate(lane_x):
        low, high = f"in{lane}", f"out{lane}"
        node(low, x, 346)
        node(high, x, 177)
        rail(previous_bottom, low)
        rail(previous_top, high, "highway")
        prior = low
        for zone in range(6):
            site = f"L{lane}.Z{zone}"
            node(site, x, 327-26*zone, 2, "trap")
            rail(prior, site, "compute" if zone in (3,4) else "rail")
            prior = site
        rail(prior, high)
        previous_bottom, previous_top = low, high
    degree = {n["id"]:0 for n in nodes}
    for seg in segments:
        degree[seg["a"]] += 1
        degree[seg["b"]] += 1
    for n in nodes:
        n["deg"] = degree[n["id"]]
    return dict(laneX=lane_x, width=lane_x[-1]+56, arch=dict(nodes=nodes, segments=segments, loops={}),
                layout=compute_layout(nodes, segments, hold=(52,52,0,0)))
