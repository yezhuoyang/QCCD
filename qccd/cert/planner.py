"""This project's router, as an extension of QCCDCert: it proposes, QCCDCert checks.

QCCDCert's transport search moves the operands of the next pulse; on a machine whose gate
zones hold two ions (a ring with two docks, say) an operand can reach its zone only after a
bystander has made room, and the search gives up.  QCCDCert's answer is its routing-proposal
stage (paper, Section 4; Lean `RoutePlan`): an external router proposes an initial placement
and, for every pulse/control token, the transports to perform before it -- and **nothing in a
proposal is trusted**: every proposed transport is admitted only with a proof of its core
legality at the placement reached so far, every rule is checked on every frame as before, and
the result is the same routed program the search would produce, so Theorem
`verified_compilation` covers it unchanged.

The first pass is greedy, token by token: for a token whose operands are not where a capable
calibration is, pick the capable site nearest to them, make room there by moving bystanders
to the nearest site with space, then bring each operand along a shortest route that is free
now (its transit sites empty, its destination with room).  Single-ion transports only; the
parallel schedule of QCCDCert overlaps them later where they share no resource.

For fixed-placement endpoint programs the Lean fallback searches all reachable joint placements
and pending delivery stages. It can move a resident before the blocked token. The minimum-moves
policy selects this search directly. Its objective counts single-ion moves for the full itinerary.
"""

from __future__ import annotations

import json
from collections import deque
from pathlib import Path

from .toolchain import Toolchain, find


class NoPlan(RuntimeError):
    """The greedy proposal found no way to serve a token."""


def _wave_key(w: dict) -> str:
    return json.dumps(w, sort_keys=True, separators=(",", ":"))


class Planner:
    def __init__(self, hardware: dict, rest: list[int]):
        dev = hardware["device"]
        base = dev["base"]
        geo = base["geometry"]
        self.cap = [s["capacity"] for s in geo["sites"]]
        self.paths = geo["paths"]
        self.mandatory = {b["channel"] for b in geo.get("broadcasts", []) if b.get("mandatory")}
        self.rest = set(rest)
        # single-ion moves only: paths on a channel without a mandatory broadcast
        self.out: dict[int, list[int]] = {}
        for i, p in enumerate(self.paths):
            if p["channel"] not in self.mandatory:
                self.out.setdefault(p["src"], []).append(i)
        self.cal_sites: dict[str, set[int]] = {}
        for c in base["calibrations"]:
            self.cal_sites.setdefault(_wave_key(c["waveform"]), set()).add(c["site"])
        self.read_sites = {r["site"] for r in dev.get("readouts", [])}
        self.pump_sites = {r["site"] for r in dev.get("pumps", [])}
        self.n_sites = len(self.cap)

    # ---------------------------------------------------------------- what a token needs
    def need(self, tok: dict) -> tuple[list[int], set[int]] | None:
        kind, b = next(iter(tok.items()))
        if kind == "pulse":
            pk, pb = next(iter(b["operation"]["pulse"].items()))
            wave = {pk: {k: v for k, v in pb.items() if k in ("theta", "phi")}}
            ions = [pb["ion"]] if pk == "r" else [pb["control"], pb["target"]]
            return ions, set(self.cal_sites.get(_wave_key(wave), ()))
        if kind == "measure":
            return [b["ion"]], set(self.read_sites)
        if kind == "reset":
            return [b["ion"]], set(self.pump_sites)
        return None  # latch, barrier: no placement requirement

    # ---------------------------------------------------------------- moves
    def legal(self, pos: list[int], ion: int, path: int) -> bool:
        p = self.paths[path]
        if pos[ion] != p["src"] or p["dst"] in self.rest:
            return False
        if any(v in pos for v in p["via"]):              # a transit site must be empty
            return False
        return pos.count(p["dst"]) + 1 <= self.cap[p["dst"]]

    def route(self, pos: list[int], ion: int, goal: set[int], avoid: set[int] = frozenset()) -> list[int] | None:
        """Shortest sequence of legal single moves of `ion` (others fixed) ending in `goal`."""
        start = pos[ion]
        if start in goal:
            return []
        prev = {start: None}
        q = deque([start])
        while q:
            s = q.popleft()
            for i in self.out.get(s, []):
                p = self.paths[i]
                d = p["dst"]
                if d in prev or d in self.rest or d in avoid and d not in goal:
                    continue
                trial = list(pos)
                trial[ion] = s
                if not self.legal(trial, ion, i):
                    continue
                prev[d] = (s, i)
                if d in goal:
                    out = []
                    while prev[d] is not None:
                        s0, i0 = prev[d]
                        out.append(i0)
                        d = s0
                    return out[::-1]
                q.append(d)
        return None

    def distance(self, src: int) -> dict[int, int]:
        dist = {src: 0}
        q = deque([src])
        while q:
            s = q.popleft()
            for i in self.out.get(s, []):
                d = self.paths[i]["dst"]
                if d not in dist and d not in self.rest:
                    dist[d] = dist[s] + 1
                    q.append(d)
        return dist

    def close_register(self, plan, source, trips, device, tc):
        """Insert return shuttles before a remaining token that can execute at the entry traps."""
        from ..distributed.admission import REGISTER_RETURN, certify

        tokens = source["code"]
        initial = plan["initial"]
        position = list(initial)
        groups = plan["transports"]
        last_move = 0
        for i, group in enumerate(groups):
            for packet in group:
                for move in packet:
                    position[move["ion"]] = self.paths[move["path"]]["dst"]
            if group:
                last_move = i
        if position == initial:
            return plan
        # QCCDCert proposals attach transports to the next token. Use the earliest
        # legal slot after the last shuttle, even if a conditional pulse follows it.
        for i in range(last_move, len(tokens)):
            need = self.need(tokens[i])
            if need and not (len({initial[q] for q in need[0]}) == 1 and initial[need[0][0]] in need[1]):
                last_move = i + 1
        if last_move == len(tokens):
            raise NoPlan("the final endpoint token cannot execute at the entry traps")
        query = dict(device=device, source=dict(source, code=[tokens[last_move]]), start=position,
                     goal=initial, parked=sorted(trips), noRest=sorted(self.rest))
        route = certify(query, checker=REGISTER_RETURN, toolchain=tc)
        if route["status"] == "unreachable":
            raise NoPlan("the resident register cannot return with the factory work ions parked")
        updated = list(groups)
        updated[last_move] = groups[last_move] + [[move] for move in route["moves"]]
        return dict(plan, transports=updated)

    # ---------------------------------------------------------------- the proposal
    def initial(self, qubits: int, tokens: list[dict]) -> list[int]:
        """Spread the ions over the sites with room, gate-capable sites first, in the order
        the ions are first used, never on a site no ion may stand on."""
        order = []
        for t in tokens:
            nd = self.need(t)
            for q in (nd[0] if nd else []):
                if q not in order:
                    order.append(q)
        order += [q for q in range(qubits) if q not in order]
        capable = set().union(*self.cal_sites.values()) if self.cal_sites else set()
        sites = sorted((s for s in range(self.n_sites) if s not in self.rest and self.cap[s] > 0),
                       key=lambda s: (s not in capable, s))
        pos = [-1] * qubits
        used = {s: 0 for s in sites}
        for q in order:
            # one ion per site while there is room, then fill sites up to their capacity
            s = next((x for x in sites if used[x] == 0), None)
            if s is None:
                s = next((x for x in sites if used[x] < self.cap[x]), None)
            if s is None:
                raise NoPlan(f"{qubits} ions do not fit on this machine")
            pos[q] = s
            used[s] += 1
        return pos

    def plan(self, qubits: int, tokens: list[dict], *, initial: list[int] | None = None,
             waypoints: tuple[tuple[int, int], ...] = (),
             round_trips: dict[int, tuple[int, ...]] | None = None) -> dict:
        pos = self.initial(qubits, tokens) if initial is None else list(initial)
        if initial is not None and (len(pos) != qubits or any(
            s not in range(self.n_sites) or s in self.rest or pos.count(s) > self.cap[s] for s in pos
        )):
            raise NoPlan("invalid initial placement")
        if waypoints and not tokens:
            raise NoPlan("a delivery route needs a consuming program")
        init = list(pos)
        steps: list[list[list[dict]]] = []
        routes = round_trips or {}
        delivered = set()
        for ion, path in routes.items():
            if ion not in range(qubits) or len(path) < 2 or pos[ion] != path[0]:
                raise NoPlan("round trip requires an ion initially at its factory output")

        def move(events: list[list[dict]], ion: int, seq: list[int]) -> None:
            for i in seq:
                events.append([{"ion": ion, "path": i}])
                pos[ion] = self.paths[i]["dst"]

        def make_room(events, site, keep):
            # Factory work ions stay on their declared round trip. A resident may park
            # elsewhere when a delivery or a two-ion pulse needs its seat.
            free = {s for s in range(self.n_sites) if s != site and s not in self.rest
                    and pos.count(s) < self.cap[s]}
            ports = {path[0] for path in routes.values()}
            for by, current in enumerate(pos):
                if current == site and by not in keep and by not in routes:
                    path = self.route(pos, by, free - ports, avoid={site})
                    if path is not None:
                        move(events, by, path)
                        return True
            return False

        for n, tok in enumerate(tokens):
            events: list[list[dict]] = []
            nd = self.need(tok)
            visits = list(waypoints) if n == 0 else []
            for ion in nd[0] if nd else ():
                if ion not in routes:
                    continue
                if "reset" in tok:
                    if ion not in delivered:
                        raise NoPlan("return before delivery")
                    visits.extend((ion, s) for s in reversed(routes[ion][:-1]))
                    delivered.remove(ion)
                elif ion not in delivered:
                    visits.extend((ion, s) for s in routes[ion][1:])
                    delivered.add(ion)
            for ion, site in visits:
                if ion not in range(qubits):
                    raise NoPlan(f"unknown delivery ion {ion}")
                if pos[ion] != site and pos.count(site) >= self.cap[site]:
                    if not make_room(events, site, nd[0] if nd else ()):
                        raise NoPlan(f"no free seat for delivery ion {ion} at site {site}")
                path = self.route(pos, ion, {site})
                if path is None:
                    raise NoPlan(f"no delivery route for ion {ion} to site {site}")
                move(events, ion, path)
            if nd:
                ions, sites = nd
                for ion in ions:
                    if ion in routes:
                        sites = sites & {routes[ion][-1] if ion in delivered else routes[ion][0]}
                if not sites:
                    raise NoPlan(f"token {n}: no calibration serves it on this machine")
                if not (len({pos[q] for q in ions}) == 1 and pos[ions[0]] in sites):
                    dists = {q: self.distance(pos[q]) for q in ions}
                    ranked = sorted(sites, key=lambda s: (sum(dists[q].get(s, 10 ** 6) for q in ions), s))
                    done = False
                    for t in ranked:
                        if any(t not in dists[q] for q in ions) or self.cap[t] < len(ions):
                            continue
                        trial = list(pos)
                        saved = len(events)
                        ok = True
                        # make room: bystanders leave t for the nearest site with space
                        while sum(1 for q in range(qubits) if pos[q] == t and q not in ions) > self.cap[t] - len(ions):
                            if not make_room(events, t, ions):
                                ok = False
                                break
                        for q in ions:
                            if not ok:
                                break
                            r = self.route(pos, q, {t})
                            if r is None:
                                # one blocker on the way: move it aside and try again
                                ok = False
                                break
                            move(events, q, r)
                        if ok:
                            done = True
                            break
                        del events[saved:]
                        pos[:] = trial
                    if not done:
                        raise NoPlan(f"token {n}: no route brings ions {ions} together at a capable site")
            steps.append(events)
        return {"initial": init, "transports": steps}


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


def propose(hardware: dict, rest: list[int], qasm_path: str | Path, tc: Toolchain | None = None,
            profile: str = "qiskit", *, initial: list[int] | None = None,
            waypoints: tuple[tuple[int, int], ...] = (),
            round_trips: dict[int, tuple[int, ...]] | None = None, route_evidence: dict | None = None,
            minimum_moves: bool = False, resident_sites: tuple[int, ...] | None = None,
            joint_rules: list[dict] | None = None, whole_itinerary: bool = False,
            restore_register: bool = False) -> dict:
    if whole_itinerary and joint_rules is None:
        raise ValueError("whole-itinerary routing requires the device rule program")
    tc = tc or find()
    out = tc.run("qccd-dynamic", "pulses", Path(qasm_path).resolve(), "--qasm-profile", profile)
    prog = json.loads(out)["pulses"]
    planner = Planner(hardware, rest)
    if joint_rules is not None:
        from ..distributed.shuttles import native_rules, route_itinerary

        start = initial if initial is not None else planner.initial(prog["qubits"], prog["code"])
        request = dict(endpoint=endpoint_request(hardware, rest, prog, start, waypoints, round_trips),
                       rules=native_rules(hardware, joint_rules, tc))
        _, proof, dead_end = route_itinerary(request, tc, whole=whole_itinerary, closed=restore_register)
        if proof["status"] == "unreachable":
            raise NoPlan("no legal joint shuttle sequence satisfies the complete itinerary from this placement")
        if proof["status"] != "routed":
            raise ValueError("unexpected joint shuttle verdict")
        if route_evidence is not None:
            route_evidence.update(request=request, receipt=proof)
            if dead_end is not None:
                route_evidence["stageFailure"] = dead_end
            if restore_register:
                route_evidence["restoreRegister"] = True
        return {"initial": proof["initial"], "transports": proof["transports"]}
    if not minimum_moves:
        try:
            greedy = planner.plan(prog["qubits"], prog["code"], initial=initial,
                                  waypoints=waypoints, round_trips=round_trips)
            if restore_register:
                return planner.close_register(greedy, prog, round_trips or {}, hardware["device"], tc)
            return greedy
        except NoPlan:
            if initial is None and not waypoints and not round_trips and resident_sites is None:
                raise
    if restore_register:
        from ..distributed.admission import REGISTER_RETURN, certify

        request = endpoint_request(hardware, rest, prog, initial, waypoints, round_trips)
        proof = certify(dict(itinerary=request), checker=REGISTER_RETURN, toolchain=tc)
        if proof["status"] == "unreachable":
            raise NoPlan("no fixed-entry single-ion itinerary restores the register before the final token")
        if minimum_moves and route_evidence is not None:
            route_evidence.update(request=request, receipt=proof, restoreRegister=True)
        return dict(initial=initial, transports=proof["transports"])
    from ..distributed.admission import ENDPOINT_ROUTE, RESIDENT_ROUTE, certify

    start = initial if initial is not None else planner.initial(prog["qubits"], prog["code"])
    residents = prog["qubits"] - len(round_trips or {})
    work_ports = set(start[residents:])
    vary = resident_sites is not None and (minimum_moves or residents > 1 or
           (residents == 1 and len(set(resident_sites) - work_ports) > 1))
    request = endpoint_request(hardware, rest, prog, start, waypoints, round_trips, resident_sites if vary else None)
    proof = certify(request, checker=RESIDENT_ROUTE if vary else ENDPOINT_ROUTE, toolchain=tc)
    if proof["status"] == "unreachable":
        if "residentSites" in request:
            raise NoPlan("no legal single-ion route from any eligible resident placement")
        raise NoPlan("no legal single-ion routing satisfies the endpoint itinerary from this placement")
    if proof["status"] != "routed":
        raise ValueError(f"unexpected endpoint routing verdict {proof['status']!r}")
    if route_evidence is not None:
        route_evidence.update(request=request, receipt=proof)
    return {"initial": proof["initial"], "transports": proof["transports"]}
