"""Bind the device model's per-ion heat coefficients to installed native module programs."""
import json
from fractions import Fraction
from math import lcm

from ..compile.physical_stages import bind_operating_points
from ..cost import corrected_model
from ..ir.tsir import iter_pairs
from .admission import SEQUENCE_HEAT, THERMAL_BINDING, certify


def _amount(value):
    amount = Fraction(str(value))
    if amount < 0:
        raise ValueError("thermal calibration must be nonnegative")
    return amount


def _model(owner, arch, program, hardware):
    cost = corrected_model()
    bound = bind_operating_points(program, arch, cost)
    ions = [f"q{i}" for i in range(hardware["qubits"])]
    first = bound.instructions[0]
    if first.type != "init" or set(first.placement) != set(ions):
        raise ValueError("thermal initial placement differs from the installed qubit register")
    initial = [_amount(first.quanta.get(q, 0)) for q in ions]
    rate = _amount(cost.anomalous_per_us(arch)) / 1000
    budget = _amount(arch.primitives.scalar("ms_gate")["max_quanta"])
    scale = lcm(rate.denominator, budget.denominator, *(v.denominator for v in initial))
    steps = []
    for ins in bound:
        heat = ins.operating_point["intrinsic_quanta"]
        if not set(heat).issubset(ions):
            raise ValueError("intrinsic heating names an unknown ion")
        deposits = [_amount(heat.get(q, 0)) for q in ions]
        scale = lcm(scale, *(v.denominator for v in deposits))
        pairs = iter_pairs(ins) if ins.type == "gate" else ()
        gates = sorted({ions.index(q) for pair in pairs for q in pair})
        cooling = (dict(broadcast=ins.broadcast, ions=[ions.index(q) for q in ins.ions])
                   if ins.type == "cool" else None)
        steps.append(dict(index=ins.id, gates=gates, deposit=deposits, cooling=cooling))
    for step in steps:
        step["deposit"] = [int(scale*v) for v in step["deposit"]]
    cool = arch.primitives.scalars.get("cool", {})
    duration = _amount(cost.cool(arch).us)*1000 if cool else Fraction(0)
    if duration.denominator != 1:
        raise ValueError("cooling duration is not an integral number of hardware nanoseconds")
    sites = hardware["device"]["base"]["geometry"]["sites"]
    return dict(module=owner, scale=scale, rate=int(scale*rate), budget=int(scale*budget),
                initial=[int(scale*v) for v in initial], steps=steps,
                coolSites=[i for i, s in enumerate(sites) if arch.can(s["name"], "cool")],
                removesAll=cool.get("removes_quanta") == "all",
                broadcastable=bool(cool.get("broadcastable")), coolingNs=int(duration))


def thermal_case(modules, prepared, physical):
    endpoints = physical["endpoints"]
    models = []
    for ep in endpoints:
        hardware = ep["hardware"]
        m = hardware["module"]
        models.append(_model(m, modules[m]["layout"].arch, prepared[m][0], hardware))
    return dict(physical, modules=models)


def verify_thermal(cases):
    proof = certify(dict(cases=cases), checker=THERMAL_BINDING)
    expected = [sum(len(s["gates"]) for m in case["modules"] for s in m["steps"]) for case in cases]
    if (proof["theorem"] != "QCCD.Distributed.ThermalSafety.gate_entry_safe"
            or proof["gateIonChecks"] != expected):
        raise ValueError("incomplete retimed thermal verification")
    return proof


def sequence_heat_input(banks, order):
    """Use one exact integer unit per physical module through every block and outcome."""
    scales = {}
    for arms in banks:
        for case in arms:
            for model in case["modules"]:
                owner = model["module"]
                scales[owner] = lcm(scales.get(owner, 1), model["scale"])

    def normalize(model):
        scale = scales[model["module"]]
        factor = scale // model["scale"]
        return dict(model, scale=scale, rate=factor*model["rate"], budget=factor*model["budget"],
                    initial=[factor*x for x in model["initial"]],
                    steps=[dict(s, deposit=[factor*x for x in s["deposit"]]) for s in model["steps"]])

    return dict(order=order, banks=[[dict(c, modules=[normalize(m) for m in c["modules"]])
                                     for c in arms] for arms in banks])


def verify_sequence_heat(packet, native):
    if "placementTheorem" in native:
        packet = dict(packet, physicalSplices=True)
    proof = certify(packet, checker=SEQUENCE_HEAT)
    from .circuit import register_interface

    # Idle modules have no native instructions and hence no gate-entry obligations.
    # Require every resident and work ion on every executing module, by physical address.
    homes, modules = register_interface(packet["banks"][0][0]["circuit"])
    expected = {(owner, i) for owner, slots in modules for i in range(homes.count(owner) + len(slots))}
    reported = [(r["module"], r["ion"]) for r in proof["ions"]]
    if (proof["theorem"] != "QCCD.Distributed.SequenceHeat.whole_run_safe"
            or proof["blocks"] != native["blocks"] or proof["signedBranches"] != native["signedBranches"]
            or len(homes) + sum(len(slots) for _, slots in modules) != native["physicalQubits"]
            or len(reported) != len(expected) or set(reported) != expected):
        raise ValueError("thermal proof does not cover the linked program and its physical ions")
    return proof


def verify_library_heat(packet, source, *, proof_out=None):
    from .admission import run_bytes
    from .controller_bundle import write_bundle

    witness = dict(packet, order=[], source=source, physicalSplices=True, universalHeat=True)
    proof = certify(witness, checker=SEQUENCE_HEAT)
    expected = [(m["module"], i) for m in packet["banks"][0][0]["modules"] for i in range(len(m["initial"]))]
    if (proof["theorem"] != "QCCD.Distributed.SequenceHeat.library_safe"
            or proof["blocks"] != len(packet["banks"])
            or proof["signedPrograms"] != sum(map(len, packet["banks"]))
            or [(ion["module"], ion["ion"]) for ion in proof["ions"]] != expected):
        raise ValueError("thermal invariant does not cover every installed signed program")
    if proof_out is not None:
        write_bundle(proof_out, run_bytes(witness), proof)
    return proof


def verify_heat_cycle(packet, native, source, cycle, tail=(), *, proof_out=None):
    """Prove gate-entry safety for one or more copies of a physical cycle followed by a tail."""
    from .admission import run_bytes
    from .controller_bundle import write_bundle

    cycle, tail = list(cycle), list(tail)
    if not cycle or any(type(k) is not int or not 0 <= k < len(packet["banks"]) for k in cycle + tail):
        raise ValueError("supply a nonempty heat cycle and installed block indices")
    witness = dict(packet, order=cycle + cycle + tail, cycleBlocks=len(cycle), source=source)
    if "placementTheorem" in native:
        witness["physicalSplices"] = True
    proof = certify(witness, checker=SEQUENCE_HEAT)
    if (proof["theorem"] != "QCCD.Distributed.SequenceHeat.repeated_heat_safe"
            or (proof["cycle"], proof["tail"]) != (cycle, tail)):
        raise ValueError("the thermal proof did not certify the requested cycle and tail")
    if proof_out is not None:
        write_bundle(proof_out, run_bytes(witness), proof)
    return proof


def replay_sequence_heat(packet, selections, proof, *, clocks=None, shared_time=False):
    """Follow a recorded native clock in exact integer heat units, including the idle tail."""
    ions = {(row["module"], row["ion"]): row for row in proof["ions"]}
    heat = {key: row["initial"] for key, row in ions.items()}
    cursors = dict.fromkeys(heat, 0)
    report = []
    for block, (bank, arm) in enumerate(zip(packet["order"], selections, strict=True)):
        case = packet["banks"][bank][arm]
        clock = case["clock"] if clocks is None else clocks[block]
        times = {node["key"]: (t, t+node["ns"]) for node, t in zip(clock["nodes"], clock["starts"], strict=True)}
        finish = max((end for _, end in times.values()), default=0)
        rows = []
        for model in case["modules"]:
            owner, rate = model["module"], model["rate"]
            for q in range(len(model["initial"])):
                key = owner, q
                entry = value = heat[key]
                cursor, peak = cursors[key] if shared_time else 0, None
                for step in model["steps"]:
                    start, end = times[f'local/{owner}/{step["index"]}']
                    if start < cursor:
                        raise ValueError("overlapping module operations during heat replay")
                    value += rate * (start-cursor)
                    if q in step["gates"]:
                        if value > model["budget"]:
                            raise ValueError("native two-ion gate exceeds its budget during heat replay")
                        peak = value if peak is None else max(peak, value)
                    value += rate * (end-start) + step["deposit"][q]
                    cool = step["cooling"]
                    if cool and (cool["broadcast"] or q in cool["ions"]):
                        value = 0
                    cursor = end
                # A following block can already occupy another module on the shared clock.
                # Carry each ion from its last real instruction until its next instruction.
                heat[key] = value if shared_time else value + rate * (finish-cursor)
                cursors[key] = cursor
                cap = ions[key]["boundaryCeilings"][block]
                if not shared_time and cap is not None and heat[key] > cap:
                    raise ValueError("recorded heat exceeds the certified boundary ceiling")
                rows.append(dict(module=owner, ion=q, scale=model["scale"], entry=entry,
                                 peakGateEntry=peak, budget=model["budget"], exit=heat[key]))
        report.append(rows)
    return report


def bind_cooling_queries(answers, thermal):
    """Attach the certified cooling scope to the dispatcher's calibrated reservations."""
    scopes = {(name, tuple(locks), duration): scope
              for key, scope in thermal["coolingScopes"].items()
              for name, locks, duration in [json.loads(key)]}
    for answer in answers:
        for cmd in answer["commands"]:
            if cmd["kind"] == "cool":
                cmd["operation"] = scopes[cmd["id"], tuple(sorted(cmd["resources"])), cmd["durationNs"]]
