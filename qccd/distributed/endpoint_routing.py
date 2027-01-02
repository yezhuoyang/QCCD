"""Routes for one module of a distributed machine: declared seats, factory ports, a register that returns.

QCCDCert places the ions of a circuit where it likes.  A module's are given: the residents start
on declared seats, and each work ion makes round trips from its factory port to the gate trap.
`compile_endpoint` compiles such a program with one of four routers, and QCCDCert checks the
proposal of each as it checks the site's own (`qccd.cert.planner`):

* the greedy planner; where it gives up, Lean searches all reachable joint placements and pending
  delivery stages, and can move a resident before the blocked token;
* `minimum_moves`: that search directly.  Its objective counts single-ion moves for the full
  itinerary;
* `joint_shuttles`: several ions to a shuttle event, the fewest events for each delivery and
  rendezvous, or with `whole_itinerary` for all of them together;
* `feedback_plan`: a route the caller has already.
"""

from __future__ import annotations

from pathlib import Path

from ..cert.driver import PROPOSED, Result, compile_for_machine
from ..cert.planner import NoPlan, read_tokens
from ..cert.toolchain import Toolchain, find
from .admission import ENDPOINT_ROUTE, REGISTER_RETURN, RESIDENT_ROUTE, certify
from .shuttles import native_rules, route_itinerary


def endpoint_request(hardware, rest, source, initial, waypoints, round_trips, resident_sites=None):
    trips = sorted((round_trips or {}).items())
    request = dict(device=hardware["device"], source=source, initial=initial, noRest=rest, waypoints=waypoints,
                   trips=[dict(ion=ion, sites=sites) for ion, sites in trips])
    if resident_sites is not None:
        count = source["qubits"] - len(trips)
        if [q for q, _ in trips] != list(range(count, source["qubits"])):
            raise ValueError("resident placement requires a resident register followed by work ions")
        request.update(residentCount=count, residentSites=list(resident_sites))
    return request


def close_register(planner, plan, source, trips, device, tc):
    """Insert return shuttles before a remaining token that can execute at the entry traps."""
    tokens = source["code"]
    initial = plan["initial"]
    position = list(initial)
    groups = plan["transports"]
    last_move = 0
    for i, group in enumerate(groups):
        for packet in group:
            for move in packet:
                position[move["ion"]] = planner.paths[move["path"]]["dst"]
        if group:
            last_move = i
    if position == initial:
        return plan
    # QCCDCert proposals attach transports to the next token. Use the earliest
    # legal slot after the last shuttle, even if a conditional pulse follows it.
    for i in range(last_move, len(tokens)):
        need = planner.need(tokens[i])
        if need and not (len({initial[q] for q in need[0]}) == 1 and initial[need[0][0]] in need[1]):
            last_move = i + 1
    if last_move == len(tokens):
        raise NoPlan("the final endpoint token cannot execute at the entry traps")
    query = dict(device=device, source=dict(source, code=[tokens[last_move]]), start=position,
                 goal=initial, parked=sorted(trips), noRest=sorted(planner.rest))
    route = certify(query, checker=REGISTER_RETURN, toolchain=tc)
    if route["status"] == "unreachable":
        raise NoPlan("the resident register cannot return with the factory work ions parked")
    updated = list(groups)
    updated[last_move] = groups[last_move] + [[move] for move in route["moves"]]
    return dict(plan, transports=updated)


def propose(hardware: dict, rest: list[int], qasm_path: str | Path, tc: Toolchain | None = None,
            profile: str = "qiskit", *, initial: list[int],
            waypoints: tuple[tuple[int, int], ...] = (),
            round_trips: dict[int, tuple[int, ...]] | None = None, route_evidence: dict | None = None,
            minimum_moves: bool = False, resident_sites: tuple[int, ...] | None = None,
            joint_rules: list[dict] | None = None, whole_itinerary: bool = False,
            restore_register: bool = False) -> dict:
    """A route plan from the placement `initial`; a search's request and receipt go to `route_evidence`."""
    if whole_itinerary and joint_rules is None:
        raise ValueError("whole-itinerary routing requires the device rule program")
    tc = tc or find()
    planner, prog = read_tokens(hardware, rest, qasm_path, tc, profile)
    evidence = {} if route_evidence is None else route_evidence
    if joint_rules is not None:
        request = dict(endpoint=endpoint_request(hardware, rest, prog, initial, waypoints, round_trips),
                       rules=native_rules(hardware, joint_rules, tc))
        _, proof, dead_end = route_itinerary(request, tc, whole=whole_itinerary, closed=restore_register)
        if proof["status"] == "unreachable":
            raise NoPlan("no legal joint shuttle sequence satisfies the complete itinerary from this placement")
        if proof["status"] != "routed":
            raise ValueError("unexpected joint shuttle verdict")
        evidence.update(request=request, receipt=proof)
        if dead_end is not None:
            evidence["stageFailure"] = dead_end
        if restore_register:
            evidence["restoreRegister"] = True
        return {"initial": proof["initial"], "transports": proof["transports"]}
    if not minimum_moves:
        try:
            greedy = planner.plan(prog["qubits"], prog["code"], initial=initial,
                                  waypoints=waypoints, round_trips=round_trips)
            if restore_register:
                return close_register(planner, greedy, prog, round_trips or {}, hardware["device"], tc)
            return greedy
        except NoPlan:
            pass
    if restore_register:
        request = endpoint_request(hardware, rest, prog, initial, waypoints, round_trips)
        proof = certify(dict(itinerary=request), checker=REGISTER_RETURN, toolchain=tc)
        if proof["status"] == "unreachable":
            raise NoPlan("no fixed-entry single-ion itinerary restores the register before the final token")
        if minimum_moves:
            evidence.update(request=request, receipt=proof, restoreRegister=True)
        return dict(initial=initial, transports=proof["transports"])
    residents = prog["qubits"] - len(round_trips or {})
    work_ports = set(initial[residents:])
    vary = resident_sites is not None and (minimum_moves or residents > 1 or
           (residents == 1 and len(set(resident_sites) - work_ports) > 1))
    request = endpoint_request(hardware, rest, prog, initial, waypoints, round_trips, resident_sites if vary else None)
    proof = certify(request, checker=RESIDENT_ROUTE if vary else ENDPOINT_ROUTE, toolchain=tc)
    if proof["status"] == "unreachable":
        if "residentSites" in request:
            raise NoPlan("no legal single-ion route from any eligible resident placement")
        raise NoPlan("no legal single-ion routing satisfies the endpoint itinerary from this placement")
    if proof["status"] != "routed":
        raise ValueError(f"unexpected endpoint routing verdict {proof['status']!r}")
    evidence.update(request=request, receipt=proof)
    return {"initial": proof["initial"], "transports": proof["transports"]}


def check_feedback(plan: dict, start: list[int], trips: dict, seats: set[int]) -> None:
    """A caller's own plan starts its residents on declared seats and its work ions on their ports."""
    initial, residents = plan["initial"], len(start) - len(trips)
    if (residents < 0 or sorted(trips) != list(range(residents, len(start))) or
            len(initial) != len(start) or len(set(initial)) != len(initial) or
            any(type(i) is not int for i in initial) or initial[residents:] != start[residents:] or
            not set(initial[:residents]).issubset(seats)):
        raise ValueError("feedback plan starts outside the declared resident sites or work ports")


def compile_endpoint(arch, model, qasm_path: str | Path, folder: str | Path, *, initial_sites: tuple[str, ...],
                     waypoints: tuple[tuple[int, str], ...] = (),
                     round_trips: dict[int, tuple[str, ...]] | None = None, minimum_moves: bool = False,
                     resident_sites: tuple[str, ...] | None = None, feedback_plan: dict | None = None,
                     joint_shuttles: bool = False, whole_itinerary: bool = False, restore_register: bool = False,
                     extra_rules: list[dict] = (), tc: Toolchain | None = None) -> Result:
    """`qccd.cert.driver.compile_for_machine` from a fixed placement, with the router the options choose.
    Each round trip lists sites from a live ion's output port to its gate. The router follows
    them on first use and in reverse before reset, including on subsequent uses of the ion."""
    joint_shuttles = joint_shuttles or whole_itinerary
    if restore_register and (feedback_plan is not None or (minimum_moves and resident_sites is not None)):
        raise ValueError("return routing requires a fixed entry placement")
    if joint_shuttles and (minimum_moves or feedback_plan is not None):
        raise ValueError("joint shuttle synthesis needs its own endpoint routing policy")
    if feedback_plan is not None and (resident_sites is None or minimum_moves or waypoints):
        raise ValueError("a feedback plan requires its resident domain and reserved work ports")

    def router(tr, rules, qasm, tc):
        at = tr.site_ids.index
        start = [at(s) for s in initial_sites]
        trips = {ion: tuple(map(at, path)) for ion, path in (round_trips or {}).items()}
        seats = None if resident_sites is None else tuple(map(at, resident_sites))
        if feedback_plan is not None:
            check_feedback(feedback_plan, start, trips, set(seats))
            return feedback_plan, "QCCDCert admitted the route from the shared feedback placement", None
        evidence = {}
        plan = propose(tr.hardware, tr.rest, qasm, tc, initial=start, round_trips=trips,
                       waypoints=tuple((ion, at(site)) for ion, site in waypoints),
                       route_evidence=evidence, minimum_moves=minimum_moves, resident_sites=seats,
                       joint_rules=rules if joint_shuttles else None, whole_itinerary=whole_itinerary,
                       restore_register=restore_register)
        if joint_shuttles:
            scope = ("the complete closed endpoint itinerary" if restore_register else
                     "the complete endpoint itinerary" if whole_itinerary or "stageFailure" in evidence
                     else "each delivery and pulse rendezvous")
            said = (f"Lean minimized the shuttle events for {scope} "
                    f"({evidence['receipt']['events']} events in this program)")
        elif minimum_moves and restore_register:
            moves = sum(len(group) for group in plan["transports"])
            said = f"Lean minimized the closed endpoint itinerary to {moves} single-ion moves"
        elif evidence:
            said = f"Lean endpoint search found a minimum of {evidence['receipt']['moves']} single-ion moves"
        else:
            said = PROPOSED
        return plan, said, evidence or None

    return compile_for_machine(arch, model, qasm_path, folder, tc=tc, extra_rules=extra_rules,
                               joint_shuttles=joint_shuttles, router=router)
