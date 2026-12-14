"""Bind a joint shuttle query to a Studio floorplan and its QCCDCert rule program."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from ..cert.compile import elaborate_rules
from ..cert.driver import rules_for_machine
from ..cert.machine import translate
from ..cert.toolchain import find
from ..cost import corrected_model
from .admission import JOINT_ENDPOINT, JOINT_ITINERARY, JOINT_REGISTER_RETURN, JOINT_SHUTTLES, certify
from .endpoints import layouts


def native_rules(hardware, rules, tc):
    with TemporaryDirectory() as directory:
        folder = Path(directory)
        name = elaborate_rules(folder, hardware, rules, tc)
        return json.loads((folder / name).read_bytes())["rules"]


def route_itinerary(request, tc, *, whole=False, closed=False):
    """A locally unreachable rendezvous can have a different reachable predecessor."""
    checker = JOINT_REGISTER_RETURN if closed else JOINT_ITINERARY if whole else JOINT_ENDPOINT
    proof = certify(request, checker=checker, toolchain=tc)
    dead_end = None
    if checker == JOINT_ENDPOINT and proof["status"] == "stage-unreachable":
        dead_end = proof
        checker = JOINT_ITINERARY
        proof = certify(request, checker=checker, toolchain=tc)
    return checker, proof, dead_end


def assess(machine, module, initial, pins, max_events=None):
    devices = layouts(machine)
    if type(module) is not int or module not in range(len(devices)):
        raise ValueError("unknown QCCD module")
    if max_events is not None and (type(max_events) is not int or max_events < 0):
        raise ValueError("the shuttle-event limit must be nonnegative")
    layout = devices[module]
    tr = translate(layout.arch, corrected_model(), [])
    if any(s not in tr.site_ids or tr.site_ids.index(s) in tr.rest for s in initial):
        raise ValueError("each initial site must be a resting site on this module")
    if any(type(i) is not int or i not in range(len(initial)) or s not in tr.site_ids for i, s in pins):
        raise ValueError("each pin needs an existing ion and a site on this module")
    tc = find()
    rules = rules_for_machine(layout.arch, tr, joint_shuttles=True)
    request = dict(device=tr.hardware["device"], rules=native_rules(tr.hardware, rules, tc),
                   initial=[tr.site_ids.index(s) for s in initial],
                   targets=[[(i, tr.site_ids.index(s)) for i, s in pins]], maxEvents=max_events)
    receipt = certify(request, checker=JOINT_SHUTTLES, toolchain=tc)
    result = dict(machine=machine, module=module, initial=initial, pins=pins, maxEvents=max_events, receipt=receipt)
    if receipt["status"] == "routed":
        result["finalSites"] = [tr.site_ids[i] for i in receipt["final"]]
        result["shuttles"] = [[dict(ion=m["ion"], path=tr.path_nodes[m["path"]]) for m in batch]
                              for batch in receipt["batches"]]
    return result
