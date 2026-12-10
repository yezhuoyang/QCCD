"""Common native calibration tables for detector-dependent programs on one device."""
import json
from copy import deepcopy

from .admission import run_bytes


def split_calibrations(device):
    core = deepcopy(device)
    gates = core["base"].pop("calibrations")
    profiles = core["base"].pop("broadcasts")
    lengths = core.pop("chainLengths", None) or []
    if len(lengths) > len(gates):
        raise ValueError("chain calibration outside the device table")
    pairs = [(gate, lengths[i] if i < len(lengths) else None) for i, gate in enumerate(gates)]
    return core, pairs, profiles


def link_designs(designs):
    """Union waveforms in first-use order, retaining each source program's index maps."""
    common, palette, broadcasts, maps = None, {}, {}, []
    for design in designs:
        core, pairs, profiles = split_calibrations(design["device"])
        base = dict(design, device=core)
        if common is None:
            common = {key: core if key == "device" else deepcopy(value) for key, value in base.items()}
        elif common != base:
            raise ValueError("feedback changes the underlying hardware or rules of a module")
        gates = [palette.setdefault(run_bytes(pair), len(palette)) for pair in pairs]
        groups = [broadcasts.setdefault(run_bytes(p), len(broadcasts)) for p in profiles]
        maps.append((gates, groups))
    if common is None:
        raise ValueError("a linked device requires at least one source program")
    entries = [json.loads(k) for k in palette]
    device = common["device"]
    device["base"]["calibrations"] = [g for g, _ in entries]
    device["chainLengths"] = [n for _, n in entries] if any(n is not None for _, n in entries) else None
    device["base"]["broadcasts"] = [json.loads(k) for k in broadcasts]
    return common, maps
