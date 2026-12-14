"""Link installed feedback programs, sharing a native block across repeated circuit segments."""
from __future__ import annotations

from copy import deepcopy
import hashlib
from io import BytesIO
from itertools import product
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from .admission import (
    LAYOUT_NETWORK, NATIVE_SEQUENCE, NOMINAL_SEQUENCE_HASH, RETIMED_PLAYBACK, SYNTHESIZED_MACHINE, certify, receipt_matches,
    INSTALLED_PORTS, NATIVE_COVER_INPUT, REGISTER_RETURN, ROUTED_SEQUENCE, SEQUENCE_HEAT, run_bytes, verification_session,
)
from .circuit import JOINT_POLICIES, check_source_lowering, factory_draws, source_gates
from .circuit_clock import PLAN_FORMATS, relay_demand_input, relay_record
from .continuous import check_declared_devices
from .dispatch_order import UnusableController
from .local_feedback import (check_bank_routes, check_installation, check_return_routes, check_return_targets, native_witness,
                             observed_branch, physical_branch)
from .controller_bundle import check_gate_listings, issued_source, logical_source
from .online import bind_devices
from .thermal import replay_sequence_heat, sequence_heat_input, verify_sequence_heat


def row_key(case):
    signs = readouts = 0
    for job in case["circuit"]["jobs"]:
        if job["prep"] is not None:
            signs = 2 * signs + job["negative"]
            readouts = 4 * readouts + 2 * job["m1"] + job["m2"]
    return signs, readouts


def install(archives, *, synthesis=None):
    """Relocate all block-local calibration operands onto one device table per QCCD."""
    if not archives:
        raise ValueError("supply at least one native feedback bank")
    banks = []
    returns = (synthesis or {}).get("returnBlocks", [])
    itineraries = (synthesis or {}).get("itineraryBlocks", [])
    if (not isinstance(returns, list) or not isinstance(itineraries, list)
            or len(returns) + len(itineraries) > len(archives)):
        raise ValueError("invalid number of generated controllers")
    return_start = len(archives) - len(returns)
    for index, data in enumerate(archives):
        with ZipFile(BytesIO(data)) as archive:
            bank = json.loads(archive.read("bank.json"))
            marked = "register-return.json" in archive.namelist()
            if marked and json.loads(archive.read("register-return.json")) != check_return_targets(bank):
                raise ValueError("archived return receipt differs from the native programs")
        check_installation(bank)
        whole = bank.get("wholeItinerary", False)
        if type(whole) is not bool or (marked and whole) or (synthesis is not None and
                whole != (return_start - len(itineraries) <= index < return_start)):
            raise ValueError("whole-itinerary controller differs from its declared library entry")
        if marked or index >= return_start:
            check_return_routes(bank)
        elif whole or (synthesis is not None and "sourceBlocks" in synthesis
                       and bank["run"]["machine"].get("endpointRouting") in JOINT_POLICIES) or any(
                "stageFailure" in t.get("routingSearch", {}) for t in bank["pool"].values()):
            check_bank_routes(bank, whole=whole)
        banks.append(bank)
    owners = [t["module"] for t in banks[0]["modules"]]
    if any([t["module"] for t in b["modules"]] != owners or
           b["run"]["machine"] != banks[0]["run"]["machine"] for b in banks[1:]):
        raise ValueError("native blocks must use the same machine and module registers")
    sources = {}
    linked_banks = [dict(b, modules=deepcopy(b["modules"]), pool={}) for b in banks]
    for i, owner in enumerate(owners):
        key = str(owner)
        # Keep the order used to build QCCDCert's calibration union for independent replay.
        pool = {r["target"]: b["pool"][r["target"]] for b in banks for r in b["modules"][i]["rows"]}
        refs = list(pool)
        linked = bind_devices(dict(pool=pool, bindings=[{key: ref} for ref in refs]))
        relocated = dict(zip(refs, (r[key] for r in linked["bindings"]), strict=True))
        sources[key] = list(dict.fromkeys(target["source"] for target in pool.values()))
        for bank in linked_banks:
            for row in bank["modules"][i]["rows"]:
                ref = relocated[row["target"]]
                row["target"] = ref
                bank["pool"][ref] = linked["pool"][ref]
    return linked_banks, sources


def native_rows(bank, sources, limit):
    run = bank["run"]
    remote = sum(j["prep"] is not None for j in run["jobs"])
    if 8**remote > limit:
        raise ValueError(f"this block needs {8**remote} signed native programs")
    table = native_witness(bank)
    rows = []
    for flags in product("01", repeat=3 * remote):
        branch, _ = observed_branch(run, "".join(flags))
        physical_branch(bank, branch, table, schedule_heat=True, thermal_cases=rows, calibration_sources=sources)
    return table, sorted(rows, key=row_key)


def native_cases(thermal_banks):
    return [[{key: value for key, value in case.items() if key != "modules"} for case in arms]
            for arms in thermal_banks]


def controller_archives(archive, request):
    controllers = [archive.read(f"controllers/{i}.zip") for i in range(len(request["banks"]))]
    if [hashlib.sha256(data).hexdigest() for data in controllers] != request["controllerArchives"]:
        raise ValueError("installed archive differs from the compiled sequence")
    return controllers


def installed_blocks(request, archives, machine_file=None, *, batch_evidence=None):
    banks, sources = install(archives, synthesis=request.get("synthesis"))
    if machine_file is not None:
        from .sequence_synthesis import check_synthesis
        check_synthesis(request, machine_file, [bank["run"] for bank in banks], batch_evidence=batch_evidence)
    blocks = [native_rows(b, sources, len(arms)) for b, arms in zip(banks, request["banks"], strict=True)]
    if run_bytes([table for table, _ in blocks]) != run_bytes(request["controllers"]):
        raise ValueError("native controller tables differ from the installed archives")
    return banks, sources, blocks


def best_cover(gates, words, costs):
    """Certify the Bellman lower bounds at every suffix, including unreachable suffixes."""
    stop = len(gates)
    unreachable = 1 + stop * max(costs, default=0)
    bounds = [unreachable] * stop + [0]
    choices = [None] * stop
    for i in reversed(range(stop)):
        for k, (word, cost) in enumerate(zip(words, costs, strict=True)):
            end = i + len(word)
            if not word or gates[i:end] != word or bounds[end] == unreachable:
                continue
            value = cost + bounds[end]
            if value < bounds[i]:
                bounds[i], choices[i] = value, k
    if bounds[0] == unreachable:
        raise ValueError("the installed native blocks do not cover the input circuit")
    order = []
    i = 0
    while i < stop:
        k = choices[i]
        order.append(k)
        i += len(words[k])
    return order, bounds


def placements(row):
    """Replay transport on the installed geometry, keeping the native ion address order."""
    initial, final = [], []
    for endpoint in row.get("endpoints", []):
        execution = endpoint["execution"]
        positions = execution["initial"].copy()
        initial.append(tuple(positions))
        paths = endpoint["hardware"]["device"]["base"]["geometry"]["paths"]
        for instruction in execution["instructions"]:
            for move in instruction.get("transport", {}).get("moves", []):
                positions[move["ion"]] = paths[move["path"]]["dst"]
        final.append(tuple(positions))
    return tuple(initial), tuple(final)


def placement_cover(gates, words, costs, interfaces):
    """Price suffixes separately for each predecessor's possible physical exits."""
    stop = len(gates)
    unreachable = 1 + stop * max(costs, default=0)
    bounds = [[unreachable] * stop + [0] for _ in range(len(words) + 1)]
    choices = [[None] * stop for _ in bounds]
    starts = [entry for entry, _ in interfaces]
    allowed = [range(len(words))]
    for _, exits in interfaces:
        allowed.append([k for k, start in enumerate(starts) if exits == {start}])
    for i in reversed(range(stop)):
        for previous, candidates in enumerate(allowed):
            for k in candidates:
                word = words[k]
                end = i + len(word)
                if not word or gates[i:end] != word:
                    continue
                value = costs[k] + bounds[k+1][end]
                if value < bounds[previous][i]:
                    bounds[previous][i], choices[previous][i] = value, k
    if bounds[0][0] == unreachable:
        raise ValueError("no native block cover joins the physical ion placements for every feedback outcome")
    order = []
    previous = i = 0
    while i < stop:
        k = choices[previous][i]
        order.append(k)
        previous, i = k + 1, i + len(words[k])
    return order, bounds


def recorded_finish(rows):
    return max((start + node["ns"] for arm in rows for start, node in
                zip(arm["clock"]["starts"], arm["clock"]["nodes"], strict=True)), default=0)


def bank_terms(source, banks, bell_bound_ns):
    from .continuous import price_order

    if bell_bound_ns is not None and (type(bell_bound_ns) is not int or bell_bound_ns < 0):
        raise ValueError("Bell service bound must be a nonnegative integer in nanoseconds")
    width, gates = source_gates(source)
    words, costs = [], []
    for rows in banks:
        if not rows:
            raise ValueError("empty native block")
        run = rows[0]["circuit"]
        n, word = source_gates(run.get("routing", {}).get("source", run["source"]))
        if n != width:
            raise ValueError("native block and source have different data widths")
        words.append(word)
        if bell_bound_ns is None:
            costs.append(recorded_finish(rows))
        else:
            finishes = []
            for row in rows:
                nodes = [dict(n, ns=bell_bound_ns) if n["kind"] == "factory" else n for n in row["clock"]["nodes"]]
                finishes.append(price_order(nodes, estimate=False)[0][1])
            costs.append(max(finishes))
    interfaces = []
    for rows in banks:
        signatures = [placements(row) for row in rows]
        initial = signatures[0][0]
        if any(start != initial for start, _ in signatures):
            raise ValueError("signed arms of a native block disagree on the initial ion placement")
        interfaces.append((initial, {end for _, end in signatures}))
    return width, gates, words, costs, interfaces


def make_request(source, banks, *, bell_bound_ns=None):
    if all("endpoints" in arm for rows in banks for arm in rows):
        return native_request(source, banks, bell_bound_ns)
    _, gates, words, costs, interfaces = bank_terms(source, banks, bell_bound_ns)
    if interfaces and any(start != interfaces[0][0] or exits != {start} for start, exits in interfaces):
        order, bounds = placement_cover(gates, words, costs, interfaces)
        packet = dict(source=source, order=order, placementBoundsNs=bounds, banks=banks)
    else:
        order, bounds = best_cover(gates, words, costs)
        packet = dict(source=source, order=order, boundsNs=bounds, banks=banks)
    if bell_bound_ns is not None:
        packet["bellBoundNs"] = bell_bound_ns
    return packet


def search_native_cover(source, banks, bell_bound_ns=None, *, capacity=False, alphabet=None, controllers=None,
                        route=False, basis_width=None, proof_out=None):
    """Construct the cheapest all-outcome splice directly from the installed native arms."""
    packet = dict(source=source, banks=banks)
    if route and alphabet is None:
        raise ValueError("supply a logical source alphabet for relay coverage")
    if basis_width is not None and not route:
        raise ValueError("a full logical basis requires relay coverage")
    if bell_bound_ns is not None:
        if type(bell_bound_ns) is not int or bell_bound_ns < 0:
            raise ValueError("Bell service bound must be a nonnegative integer in nanoseconds")
        packet["bellBoundNs"] = bell_bound_ns
    if alphabet is not None:
        if capacity:
            raise ValueError("select one of the alphabet and length-capacity analyses")
        from .library_language import inspect_language
        packet, proof = inspect_language(packet, alphabet, controllers, route=route, basis_width=basis_width)
    elif capacity:
        from .join_capacity import inspect_capacity
        packet, proof = inspect_capacity(packet)
    else:
        proof = certify(packet, checker=NATIVE_COVER_INPUT)
    if proof_out is not None:
        from .controller_bundle import write_bundle
        write_bundle(proof_out, run_bytes(packet), proof)
    return proof


class NoNativeCover(ValueError):
    """A complete Lean search exhausted the supplied native library."""

    def __init__(self, proof, banks):
        super().__init__("no native block cover joins the physical ion placements for every feedback outcome "
                         f"(Lean: {proof['theorem']}, search {proof['run_sha256']})")
        self.open_blocks = [i for i, rows in enumerate(banks)
                            if any(start != end for start, end in map(placements, rows))]


def native_request(source, banks, bell_bound_ns=None):
    proof = search_native_cover(source, banks, bell_bound_ns)
    order = proof.pop("order")
    if order is None:
        raise NoNativeCover(proof, banks)
    bounds = proof.pop("bounds")
    request = dict(source=source, banks=banks, order=order, coverSearch=proof)
    if proof["physicalSplices"]:
        request["placementBoundsNs"] = bounds
    else:
        request["boundsNs"] = bounds[0]
    if bell_bound_ns is not None:
        request["bellBoundNs"] = bell_bound_ns
    return request


def link_installed_source(source, cases, cap, *, controllers, force_route=False, commute_independent=None):
    from .bridge import installed_route

    machine = cases[0][0]["circuit"]["machine"]
    if not force_route and source_gates(source)[0] == len(machine["homes"]):
        if commute_independent is not False:
            from .trace_cover import propose, link, check

            proposal = propose(source, cases, cap, compact=True)
            if proposal["order"] is not None:
                return link(proposal, cases, cap), None
            # Python proposes a search result. Only Lean may rule out direct execution.
            proof, _ = check(proposal, cases, controllers, cap)
            failure = NoNativeCover(proof, cases)
            if commute_independent:
                raise failure
        else:
            try:
                return native_request(source, cases, cap), None
            except NoNativeCover as exc:
                failure = exc
        route = installed_route(source, machine)
        if source_gates(route["source"]) == source_gates(source):
            raise failure
    else:
        if commute_independent and not force_route:
            raise ValueError("direct independent gate ordering requires the installed data width")
        route = installed_route(source, machine)
    request = None
    if commute_independent is not False:
        from .trace_cover import propose, link, check

        proposal = propose(route["source"], cases, cap, compact=True)
        if proposal["order"] is not None:
            if commute_independent or source_gates(proposal["issuedSource"]) != source_gates(route["source"]):
                request = link(proposal, cases, cap)
        elif commute_independent:
            proof, _ = check(proposal, cases, controllers, cap)
            raise NoNativeCover(proof, cases)
    if request is None:
        request = native_request(route["source"], cases, cap)
    request["installedRouting"] = True
    return request, route


@verification_session()
def plan_archived_cover(path, source=None, bell_bound_ns=None, *, capacity=False, alphabet=None,
                        route=False, clifford_t=False, proof_out=None, commute_independent=None):
    """Reprice the archived library and solve for its routed stream or a replacement stream."""
    with ZipFile(path) as archive:
        request = json.loads(archive.read("sequence.json"))
        if commute_independent is None:
            commute_independent = ("sourceOrder" in request and not
                                   (capacity or alphabet is not None or route or clifford_t))
        if commute_independent and (capacity or alphabet is not None or clifford_t):
            raise ValueError("independent gate order requires a concrete source and installed native blocks")
        basis_width = None
        if clifford_t:
            from .gate_library import clifford_t_alphabet
            if capacity or alphabet is not None:
                raise ValueError("select one source-language analysis")
            basis_width = source_gates(request["source"] if source is None else source)[0]
            alphabet = clifford_t_alphabet(basis_width)
            route = True
        controllers = None
        if alphabet is not None or commute_independent:
            archives = controller_archives(archive, request)
            _, _, blocks = installed_blocks(request, archives)
            controllers = [table for table, _ in blocks]
            if run_bytes(native_cases([arms for _, arms in blocks])) != run_bytes(request["banks"]):
                raise ValueError("native library differs from the regenerated controller execution")
    if commute_independent:
        from .trace_cover import propose, check
        from .controller_bundle import write_bundle

        cap = request.get("bellBoundNs") if bell_bound_ns is None else bell_bound_ns
        lowering = None
        if route:
            from .admission import BRIDGE_PATH
            from .bridge import installed_route
            machine = request["banks"][0][0]["circuit"]["machine"]
            lowered = installed_route(logical_source(request) if source is None else source, machine)
            lowering = certify(dict(lowered, machine=machine), checker=BRIDGE_PATH)
            stream = lowered["source"]
        else:
            stream = request.get("sourceOrder", request)["source"] if source is None else source
        proposal = propose(stream, request["banks"], cap, compact=True)
        proof, packet = check(proposal, request["banks"], controllers, cap)
        if proof_out is not None:
            write_bundle(proof_out, run_bytes(packet), proof)
        return proof if lowering is None else dict(proof, installedRoute=lowering)
    if source is None:
        source = (request["routedProgram"]["source"] if not route and "routedProgram" in request
                  else logical_source(request))
    return search_native_cover(source, request["banks"],
                               request.get("bellBoundNs") if bell_bound_ns is None else bell_bound_ns,
                               capacity=capacity, alphabet=alphabet, controllers=controllers, route=route,
                               basis_width=basis_width, proof_out=proof_out)


def installed_ports_input(request):
    """Resolve the physical inventory independently of the native schedules it must cover."""
    from .circuit import usable_slots
    from .circuit_clock import port_witness
    from .endpoints import layouts

    if "synthesis" not in request:
        return None
    machine = request["banks"][0][0]["circuit"]["machine"]
    if "reservedWorkPorts" not in machine:
        return None
    hardware = layouts(machine)
    requested = request["synthesis"]["machine"].get("reservedWorkPorts", machine["reservedWorkPorts"])
    packet = dict(machine=machine, requested=requested, banks=request["banks"])
    physical = machine
    if "endpoints" not in machine:
        endpoints = [dict(architecture=layout.arch.to_json(), gate=layout.gate, storage=layout.storage,
                          ports=list(layout.ports), residentSites=list(layout.resident_sites)) for layout in hardware]
        packet["resolvedEndpoints"] = endpoints
        physical = dict(machine, endpoints=endpoints)
    packet["portAllocations"] = port_witness(hardware, usable_slots(physical, hardware))
    return packet


def native_relay_cost(request, thermal_banks, run, native_count):
    from .admission import NATIVE_RELAY_COST, PLANNED_RELAY_NATIVE, RESERVED_RELAY_PORTS
    from .bridge import optical_levels
    from .circuit_replay import check_inputs

    planned = run.get("format") in PLAN_FORMATS
    if planned:
        from .circuit_clock import certify_dispatch, check_saved_forecast

        check_saved_forecast(run, certify_dispatch(run))
    else:
        check_inputs(run)
    if run.get("routing", {}).get("source") != request["source"]:
        raise ValueError("the native controller and relay run have different original circuits")
    # Independent controller installation reconstructs the physical clocks and every signed arm.
    def projection(banks):
        return [[dict(circuit={k: arm["circuit"][k] for k in ("machine", "jobs")}, clock=arm["clock"])
                 for arm in rows] for rows in banks]

    installed = projection(thermal_banks)
    if run_bytes(installed) != run_bytes(projection(request["banks"])):
        raise ValueError("archived relay clocks or jobs differ from the installed native controller")
    if planned:
        from .trace_cover import source_occurrences

        gates = run["sourceGates"]
        ids = (source_occurrences(gates, source_gates(issued_source(request))[1]) if "issuedSource" in request
               else list(range(len(gates))))
        receipt = certify(dict(relay_demand_input(run), banks=installed, order=request["order"], relayJobOrder=ids),
                          checker=PLANNED_RELAY_NATIVE)
        if receipt["scheduledPairs"] != native_count:
            raise ValueError("planned relay demand differs from the native signed instrument")
        return receipt
    _, gates = source_gates(request["source"])
    levels = optical_levels(run["machine"], gates, all_homes=True)
    packet = dict(run=run, source=request["source"], levels=levels, banks=installed, order=request["order"])
    checker = NATIVE_RELAY_COST
    if "issuedSource" in request:
        from .admission import ORDERED_RELAY_COST
        from .trace_cover import source_occurrences
        packet["relayJobOrder"] = source_occurrences([j["gate"] for j in run["jobs"]],
                                                     source_gates(issued_source(request))[1])
        checker = ORDERED_RELAY_COST
    receipt = certify(packet, checker=checker)
    if receipt["scheduledPairs"] != native_count:
        raise ValueError("native signed instrument and physical factory clocks disagree on Bell consumption")
    if run["routing"].get("policy") == "reserved-ports":
        checked = certify(run, checker=RESERVED_RELAY_PORTS)
        if checked["scheduledPairs"] != native_count:
            raise ValueError("reserved-port and native controller counts differ")
        receipt["reservedRelayPorts"] = checked
    return receipt


def verify(request, heat_input, thermal_banks=None):
    if (heat_input["order"] != request["order"]
            or run_bytes(native_cases(heat_input["banks"])) != run_bytes(request["banks"])):
        raise ValueError("native sequence differs from the regenerated controller execution")
    layouts = []
    machine_cases = {}
    for rows in request["banks"]:
        if not rows:
            raise ValueError("empty native block")
        run = rows[0]["circuit"]
        machine_cases.setdefault(run_bytes(run["machine"]), []).extend(rows)
        if "endpoints" in run["machine"]:
            layouts.append(certify(dict(sourceRun=run, cases=rows), checker=LAYOUT_NETWORK))
    # Elaborate each source calibration once on each identical machine. Every signed
    # endpoint still compares its own device and rules against the fresh QCCDCert result.
    for cases in machine_cases.values():
        check_declared_devices(cases[0]["circuit"], cases)
    checker = ROUTED_SEQUENCE if "routedProgram" in request else NATIVE_SEQUENCE
    native = dict(certify(request, checker=checker), layoutRoutes=layouts)
    if "sourceOrder" in request:
        from .trace_cover import check

        if set(request["sourceOrder"]) not in ({"source", "states"}, {"source", "gatePrices"}):
            raise ValueError("invalid independent gate order witness")
        proposal = dict(request["sourceOrder"], issuedSource=issued_source(request), order=request["order"])
        proof, _ = check(proposal, request["banks"], request["controllers"], request.get("bellBoundNs"))
        if proof["costNs"] != native["worstBlockSumNs"]:
            raise ValueError("the reordered and issued programs have different native costs")
        native["sourceOrder"] = proof
    if request.get("installedRouting") or request.get("libraryRouting"):
        from .admission import BRIDGE_PATH
        from .bridge import installed_route

        machine = request["banks"][0][0]["circuit"]["machine"]
        route = request["routedProgram"]
        if request.get("installedRouting") and run_bytes(route) != run_bytes(installed_route(request["source"], machine)):
            raise ValueError("archived relay route differs from the installed register")
        if route["routing"]["source"] != request["source"]:
            raise ValueError("relay library lowered a different original circuit")
        native["installedRoute"] = certify(dict(route, machine=machine), checker=BRIDGE_PATH)
    if "synthesis" in request:
        native["machineBinding"] = certify(request, checker=SYNTHESIZED_MACHINE)
        returned = request["synthesis"].get("returnBlocks", [])
        if returned:
            native["registerReturn"] = certify(dict(banks=request["banks"][-len(returned):]), checker=REGISTER_RETURN)
    ports = installed_ports_input(request)
    if "portAllocations" in request and (ports is None or ports["portAllocations"] != request["portAllocations"]):
        raise ValueError("archived port journeys differ from the installed machine")
    if ports is not None:
        native["installedPorts"] = certify(ports, checker=INSTALLED_PORTS)
    native["wholeRunHeat"] = verify_sequence_heat(heat_input, native)
    if "relayPlacement" in request.get("synthesis", {}):
        if thermal_banks is None:
            raise ValueError("binding a relay placement requires the installed native clocks")
        record, _ = relay_record(request["synthesis"]["relayPlacement"])
        native["relayConsumption"] = native_relay_cost(request, thermal_banks, record, native["remoteCalls"])
    return native


@verification_session()
def compile_sequence(source, paths, target, limit, *, bell_bound_ns=None, synthesis=None, routed_program=None,
                     library=None, route_library=False, commute_independent=None):
    return _compile_sequence(source, paths, target, limit, bell_bound_ns=bell_bound_ns,
                             synthesis=synthesis, routed_program=routed_program, library=library,
                             route_library=route_library, commute_independent=commute_independent)


def _compile_sequence(source, paths, target, limit, *, bell_bound_ns=None, synthesis=None,
                      routed_program=None, prior_rows=None, library=None, route_library=False, thermal_banks_out=None,
                      commute_independent=None):
    if commute_independent and (routed_program is not None or synthesis is not None):
        raise ValueError("independent gate ordering links the gate streams of installed native blocks")
    if route_library and (synthesis is not None or routed_program is not None):
        raise ValueError("use one relay lowering for the installed controllers")
    if (limit is None and library is None) or (limit is not None and limit < 1):
        raise ValueError("the per-block program limit must be positive")
    if synthesis is None:
        check_source_lowering(source)
    target = Path(target)
    if target.resolve() in {Path(p).resolve() for p in paths}:
        raise ValueError("use a separate output archive for the native sequence")
    prior = None
    if library is None:
        archives = [Path(p).read_bytes() for p in paths]
    else:
        if paths or synthesis is not None:
            raise ValueError("use one installed library for this source")
        if Path(library).resolve() == target.resolve():
            raise ValueError("use a separate output archive for the native sequence")
        with ZipFile(library) as archive:
            prior = json.loads(archive.read("sequence.json"))
            archives = controller_archives(archive, prior)
        if limit is None:
            limit = max(map(len, prior["banks"]), default=0)
        if bell_bound_ns is None:
            bell_bound_ns = prior.get("bellBoundNs")
    banks, sources = install(archives, synthesis=prior.get("synthesis") if prior is not None else synthesis)
    # A return variant may extend the calibration union and change even an original
    # program's native addresses. Reuse rows only for the identical linked inputs.
    blocks = []
    if prior_rows is not None:
        keys = [hashlib.sha256(run_bytes([bank, sources, limit])).digest() for bank in banks]
        for stale in prior_rows.keys() - set(keys):
            del prior_rows[stale]
    for i, bank in enumerate(banks):
        if prior_rows is not None and keys[i] in prior_rows:
            blocks.append(prior_rows[keys[i]])
            continue
        try:
            block = native_rows(bank, sources, limit)
        except UnusableController as exc:
            exc.block_index = i
            raise
        blocks.append(block)
        if prior_rows is not None:
            prior_rows[keys[i]] = block
    thermal_banks = [rows for _, rows in blocks]
    cases = native_cases(thermal_banks)
    tables = [table for table, _ in blocks]
    if prior is not None and (run_bytes(cases) != run_bytes(prior["banks"])
                              or run_bytes(tables) != run_bytes(prior["controllers"])):
        raise ValueError("regenerated native controllers differ from the supplied library")
    if synthesis is not None and synthesis.get("parallelBatches"):
        stream = routed_program["source"] if routed_program is not None else source
        request, _ = link_installed_source(stream, cases, bell_bound_ns, controllers=tables,
                                          commute_independent=True)
    elif routed_program is not None or synthesis is not None:
        request = native_request(source if routed_program is None else routed_program["source"], cases, bell_bound_ns)
        if prior is not None:
            request["libraryRouting"] = True
    else:
        request, routed_program = link_installed_source(source, cases, bell_bound_ns, force_route=route_library,
                                                       controllers=tables, commute_independent=commute_independent)
    if routed_program is not None:
        if "sourceOrder" in request:
            request["issuedSource"] = request["source"]
        request.update(source=source, routedProgram=routed_program)
    if synthesis is not None:
        from .sequence_synthesis import check_synthesis

        request["synthesis"] = synthesis
        check_synthesis(request, run_bytes(synthesis["machine"]), [b["run"] for b in banks])
        ports = installed_ports_input(request)
        if ports is not None:
            request["portAllocations"] = ports["portAllocations"]
    request["controllers"] = tables
    request["controllerArchives"] = [hashlib.sha256(data).hexdigest() for data in archives]
    receipt = verify(request, sequence_heat_input(thermal_banks, request["order"]), thermal_banks)
    if thermal_banks_out is not None:
        thermal_banks_out.extend(thermal_banks)
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as directory:
        staged = Path(directory) / "linked.zip"
        with ZipFile(staged, "w", compression=ZIP_DEFLATED) as z:
            z.writestr("input.qasm", source)
            if "sourceOrder" in request:
                z.writestr("issued.qasm", issued_source(request))
            if routed_program is not None:
                z.writestr("routed.qasm", routed_program["source"])
            if synthesis is not None:
                z.writestr("machine.json", run_bytes(synthesis["machine"]))
                if "relayPlacement" in synthesis:
                    z.writestr("input-machine.json", run_bytes(synthesis["relayPlacement"]["inputMachine"]))
                    record, filename = relay_record(synthesis["relayPlacement"])
                    z.writestr(filename, run_bytes(record))
            for i, data in enumerate(archives):
                z.writestr(f"controllers/{i}.zip", data)
            z.writestr("sequence.json", run_bytes(request))
            z.writestr("receipt.json", run_bytes(receipt))
        staged.replace(target)
    return receipt


def signed_arm_index(bits, remote):
    sign = readouts = 0
    for _ in range(remote):
        sign = 2 * sign + int(next(bits))
        readouts = 4 * readouts + 2 * int(next(bits)) + int(next(bits))
    return sign * 4**remote + readouts


def selected_rows(request, receipt, outcomes):
    if len(outcomes) != 3 * receipt["remoteCalls"] or set(outcomes) - {"0", "1"}:
        raise ValueError("supply three bits (herald sign and two readouts) for each remote call")
    remaining = iter(outcomes)
    for k in request["order"]:
        rows = request["banks"][k]
        remote = sum(j["prep"] is not None for j in rows[0]["circuit"]["jobs"])
        index = signed_arm_index(remaining, remote)
        yield k, index, rows[index]


def sequence_draws(request, seed):
    """Sample a new physical herald history for every occurrence, including repeated blocks."""
    histories, bits = [], []
    offset = 0
    for k in request["order"]:
        jobs = request["banks"][k][0]["circuit"]["jobs"]
        sampled = {}
        for j, job in enumerate(jobs):
            if job["prep"] is None:
                continue
            attempts, observed = factory_draws(seed, offset+j, 64)
            if observed is None:
                raise ValueError(f"Bell request {offset+j} exhausted 64 attempts before acceptance")
            sampled[j] = attempts
            bits.extend("1" if bit else "0" for bit in observed)
        histories.append(sampled)
        offset += len(jobs)
    return "".join(bits), histories


def clock_at_services(clock, services):
    from .continuous import price_order

    nodes = [dict(n, ns=services[n["job"]]) if n["kind"] == "factory" else n for n in clock["nodes"]]
    (_, finish), starts = price_order(nodes, estimate=False)
    return dict(clock, nodes=nodes, starts=starts), finish


def sample_clock(request, receipt, seed):
    """Replay one seeded factory history on the selected signed native clocks."""
    from .shared_clock import concurrency_profile

    bits, histories = sequence_draws(request, seed)
    elapsed = peak = 0
    services = []
    for (_, _, arm), history in zip(selected_rows(request, receipt, bits), histories, strict=True):
        waits = {j: sum(a["durationNs"] for a in attempts) for j, attempts in history.items()}
        services.extend(waits.values())
        clock, finish = clock_at_services(arm["clock"], waits)
        elapsed += finish
        peak = max(peak, concurrency_profile(clock, clock["starts"])["peakBellPairs"])
    if "bellBoundNs" in receipt and all(t <= receipt["bellBoundNs"] for t in services):
        if elapsed > receipt["worstBlockSumNs"]:
            raise ValueError("sampled clock exceeds its verified service bound")
    return dict(seed=seed, outcomes=bits, serviceNs=services, elapsedNs=elapsed, peakBellPairs=peak)


def playback_segments(rows, histories, *, service_ns=None, service_times=None):
    """Check each distinct native arm and its Bell service times before statevector replay."""
    if service_ns is not None and (histories is not None or type(service_ns) is not int or service_ns < 0):
        raise ValueError("a uniform clock probe needs a nonnegative service time and no sampled history")
    if service_times is not None and (len(service_times) != len(rows) or histories is not None or service_ns is not None):
        raise ValueError("supply one service profile per executed block as its only timing input")
    groups, profile_indices, bindings, runs = {}, {}, [], []
    for i, (k, index, case) in enumerate(rows):
        run = case["circuit"]
        if histories is not None:
            run = deepcopy(run)
            for j, attempts in histories[i].items():
                run["jobs"][j]["prep"]["attempts"] = attempts
        jobs = {j: service_ns if service_ns is not None else sum(a["durationNs"] for a in job["prep"]["attempts"])
                for j, job in enumerate(run["jobs"]) if job["prep"] is not None}
        if service_times is not None:
            bounds = service_times[i]
            if jobs.keys() != bounds.keys() or any(type(t) is not int or t < 0 for t in bounds.values()):
                raise ValueError("service times must cover exactly the Bell requests with natural durations")
            jobs = {j: bounds[j] for j in jobs}
        key = k, index
        group = groups.setdefault(key, dict(arm=case, profiles=[]))
        profile = tuple(jobs.values())
        indices = profile_indices.setdefault(key, {})
        if profile not in indices:
            indices[profile] = len(group["profiles"])
            group["profiles"].append(list(profile))
        bindings.append((key, indices[profile], jobs))
        runs.append(run)
    programs = {}
    if groups:
        checked = certify(dict(cases=list(groups.values())), checker=RETIMED_PLAYBACK)
        programs = dict(zip(groups, checked["runs"], strict=True))
    segments, clocks, finishes = [], [], []
    for run, (key, i, jobs) in zip(runs, bindings, strict=True):
        program = programs[key][i]
        clock, finish = clock_at_services(groups[key]["arm"]["clock"], jobs)
        if list(jobs) != program["jobs"] or clock["starts"] != program["starts"]:
            raise ValueError("replayed factory services or instruction starts differ from the Lean instrument")
        segments.append((run, program))
        clocks.append(clock)
        finishes.append(finish)
    return segments, clocks, finishes, [wait for _, _, jobs in bindings for wait in jobs.values()]


def simulate_sequence(request, receipt, rows, histories, *, statevector=True, service_ns=None, service_times=None):
    from .boundary_replay import simulate_network_sequence
    from .shared_clock import concurrency_profile

    segments, clocks, finishes, waits = playback_segments(rows, histories, service_ns=service_ns,
                                                        service_times=service_times)
    _, gates = source_gates(logical_source(request))
    width = receipt["dataQubits"]  # Reference every resident wire, including a dirty relay.
    result = (simulate_network_sequence(width, gates, receipt["physicalQubits"], segments)
              if statevector else {"statevector": "not requested"})
    result.update(blockDurationsNs=finishes, elapsedNs=sum(finishes))
    profiles = [concurrency_profile(clock, clock["starts"]) for clock in clocks]
    result["peakBellPairs"] = max((p["peakBellPairs"] for p in profiles), default=0)
    result["factoryPulseOverlapNs"] = sum(p["factoryPulseOverlapNs"] for p in profiles)
    if "bellBoundNs" in receipt:
        exceeded = sum(value > receipt["bellBoundNs"] for value in waits)
        result.update(maxBellServiceNs=max(waits, default=0), requestsAboveBound=exceeded)
        if exceeded == 0 and sum(finishes) > receipt["worstBlockSumNs"]:
            raise ValueError("in-bound playback exceeds the verified worst-case time")
    return result, [run for run, _ in segments], clocks


def simulate_all_outcomes(request, receipt, limit, *, prefetch_heat=None, online_paths=None):
    """Simulate every signed outcome on reference-entangled inputs at archived service times."""
    from .boundary_replay import grouped_outcome_fidelity, outcome_fidelity

    count = 8 ** receipt["remoteCalls"]
    if type(limit) is not int or limit < count:
        raise ValueError(f"exhaustive simulation needs {count} signed outcome{'s' if count != 1 else ''}")
    if count != receipt["signedBranches"]:
        raise ValueError("signed outcome count differs from the verified circuit")
    if online_paths is not None and len(online_paths) != count:
        raise ValueError("incomplete online simulation clocks")
    arms = [(k, i, arm) for k in dict.fromkeys(request["order"]) for i, arm in enumerate(request["banks"][k])]
    segments, clocks, _, _ = playback_segments(arms, None)
    programs = {(k, i): segment for (k, i, _), segment in zip(arms, segments, strict=True)}
    schedules = {(k, i): clock for (k, i, _), clock in zip(arms, clocks, strict=True)}
    _, gates = source_gates(logical_source(request))
    if prefetch_heat is None and online_paths is None:
        choices = {}
        for k in dict.fromkeys(request["order"]):
            remote = sum(j["prep"] is not None for j in request["banks"][k][0]["circuit"]["jobs"])
            choices[k] = [((k, signed_arm_index(iter(bits), remote)), "".join(bits))
                          for bits in product("01", repeat=3*remote)]
        grouped = grouped_outcome_fidelity(receipt["dataQubits"], gates, receipt["physicalQubits"], programs,
                                           (choices[k] for k in request["order"]))
        if grouped["branches"] != count:
            raise ValueError("merged statevector histories differ from the signed channel count")
        return dict(grouped, nativeArms=len(programs))
    fidelity = outcome_fidelity(receipt["dataQubits"], gates, receipt["physicalQubits"], programs)
    least = None
    checked, early, savings, batch = 0, 0, [], []
    for number, flags in enumerate(product("01", repeat=3 * receipt["remoteCalls"]), 1):
        bits = "".join(flags)
        order = [(k, i) for k, i, _ in selected_rows(request, receipt, bits)]
        score = fidelity(order)
        if least is None or score < least[0]:
            least = score, bits
        if online_paths is not None:
            from .herald_prefetch import check_observed_path
            from .thermal import replay_sequence_heat

            profile = online_paths[number-1]
            clocks = [schedules[key] for key in order]
            saved, active = check_observed_path(clocks, profile["starts"])
            if (saved != profile["serialNs"] - profile["elapsedNs"]
                    or active != profile["earlyFactoryStarts"]):
                raise ValueError("online timing differs from native event replay")
            clock_rows = [dict(c, starts=t) for c, t in zip(clocks, profile["starts"], strict=True)]
            replay_sequence_heat(prefetch_heat, [i for _, i in order], receipt["wholeRunHeat"],
                                 clocks=clock_rows, shared_time=True)
            checked += 1
            early += active > 0
            savings.append(saved)
        elif prefetch_heat is not None:
            from .block_prefetch import BLOCK_PREFETCH, witness
            from .thermal import replay_sequence_heat

            proposal = witness([schedules[key] for key in order])
            combined = [dict(c, starts=t) for c, t in zip(proposal["clocks"], proposal["starts"], strict=True)]
            replay_sequence_heat(prefetch_heat, [i for _, i in order], receipt["wholeRunHeat"],
                                 clocks=combined, shared_time=True)
            batch.append(proposal)
            if len(batch) == 16 or number == count:
                reports = certify({"cases": batch}, checker=BLOCK_PREFETCH)["cases"]
                if len(reports) != len(batch):
                    raise ValueError("incomplete cross-block clock batch")
                for report in reports:
                    checked += 1
                    early += report["earlyFactoryStarts"] > 0
                    savings.append(report["serialNs"] - report["elapsedNs"])
                batch.clear()
    result = dict(branches=count, nativeArms=len(programs), minimumProcessFidelity=least[0], minimumAt=least[1])
    if prefetch_heat is not None:
        result["crossBlock"] = dict(checked=checked, pathsWithEarlyPreparation=early,
                                    minimumSavedNs=min(savings), maximumSavedNs=max(savings))
    return result


def check_original_source(text, source_file):
    if source_file is not None:
        original = Path(source_file).read_text(encoding="utf-8")
        if text.replace("\r\n", "\n").replace("\r", "\n") != original:
            raise ValueError("archived input differs from the supplied source circuit")


@verification_session()
def check_sequence(path, outcomes=None, design=None, *, factory_seed=None, archive_href=None, prefetch=False,
                   related_designs=(), simulate_all=None, relay_run=None, source_file=None, original_machine=None,
                   heat_cycle=None, heat_tail=(), heat_proof_out=None, library_heat=False, design_title=None,
                   reference_prefetch=False, online_minimum_ns=None, online_branch_limit=512, queries=(),
                   online_proof_out=None, online_blocks=False, arbitration_splits=None, source_order_proof_out=None,
                   batch_windows_proof_out=None):
    prefetch = prefetch or reference_prefetch
    if arbitration_splits is not None:
        if type(arbitration_splits) is not int or arbitration_splits < 0:
            raise ValueError("the arbitration split limit must be a nonnegative integer")
        online_blocks = True
    if online_blocks and online_minimum_ns is not None:
        raise ValueError("choose one online dispatch mode")
    online = online_minimum_ns is not None or online_blocks
    if online and prefetch:
        raise ValueError("choose an observed-herald controller or the recorded-path optimizer")
    if queries and not online:
        raise ValueError("hardware queries require an observed-herald controller")
    if online_proof_out is not None:
        if not online:
            raise ValueError("an online proof export requires an observed-herald controller")
        files = (path, source_file, original_machine, design, heat_proof_out)
        if any(Path(online_proof_out).resolve() == Path(other).resolve() for other in files if other is not None):
            raise ValueError("use a separate output for the online dispatch proof")
    if factory_seed is not None and outcomes is not None:
        raise ValueError("a sampled factory history supplies its own signed outcomes")
    if library_heat and heat_cycle is not None:
        raise ValueError("choose a repeat cycle or the whole thermal library")
    if heat_cycle is None and (heat_tail or (heat_proof_out is not None and not library_heat)):
        raise ValueError("a heat tail or heat proof export requires a repeat cycle")
    if heat_proof_out is not None and any(Path(heat_proof_out).resolve() == Path(p).resolve()
                                          for p in (path, source_file, original_machine, design) if p is not None):
        raise ValueError("use a separate output file for the thermal cycle proof")
    with ZipFile(path) as z:
        request = json.loads(z.read("sequence.json"))
        if batch_windows_proof_out is not None:
            outputs = (path, source_file, original_machine, design, heat_proof_out, online_proof_out, source_order_proof_out)
            if any(Path(batch_windows_proof_out).resolve() == Path(p).resolve() for p in outputs if p is not None):
                raise ValueError("use a separate output for the batch-window proof")
            if request.get("synthesis", {}).get("batchOrder") not in ("late", "critical"):
                raise ValueError("this archive has no merged batch-window search")
        if source_order_proof_out is not None:
            outputs = (path, source_file, original_machine, design, heat_proof_out, online_proof_out)
            if any(Path(source_order_proof_out).resolve() == Path(p).resolve() for p in outputs if p is not None):
                raise ValueError("use a separate output file for the independent gate order proof")
            if "sourceOrder" not in request:
                raise ValueError("this archive has no independent gate order proof")
        saved = json.loads(z.read("receipt.json"))
        choice_bundle = z.read("library-choice.zip") if "library-choice.zip" in z.namelist() else None
        machine_file = z.read("machine.json") if "synthesis" in request else None
        library_machine = library_proof = None
        if machine_file is None and ("machine.json" in z.namelist() or "library-machine-proof.json" in z.namelist()):
            library_machine = z.read("machine.json")
            library_proof = json.loads(z.read("library-machine-proof.json"))
        witness = request.get("synthesis", {}).get("relayPlacement")
        if witness is not None:
            record, filename = relay_record(witness)
            if (z.read("input-machine.json") != run_bytes(witness["inputMachine"]) or filename not in z.namelist()
                    or z.read(filename) != run_bytes(record)):
                raise ValueError("downloadable relay placement or input hardware differs from the synthesis witness")
        if z.read("input.qasm").decode() != logical_source(request):
            raise ValueError("archived input differs from the linked source")
        check_original_source(logical_source(request), source_file)
        check_gate_listings(z, request)
        if original_machine is not None:
            if machine_file is None and library_machine is None:
                raise ValueError("this controller archive has no submitted machine description")
            declared = z.read("input-machine.json") if witness is not None else machine_file or library_machine
            if run_bytes(json.loads(declared)) != run_bytes(json.loads(Path(original_machine).read_bytes())):
                raise ValueError("archived machine differs from the supplied machine")
        archives = controller_archives(z, request)
    inputs = (path, source_file, original_machine)
    if design is not None and any(p is not None and Path(design).resolve() == Path(p).resolve() for p in inputs):
        raise ValueError("use a separate file for the Design page")
    batch_evidence = {}
    banks, sources, blocks = installed_blocks(request, archives, machine_file, batch_evidence=batch_evidence)
    thermal_banks = [arms for _, arms in blocks]
    if "coverSearch" in request:
        block_source = issued_source(request)
        constructed = native_request(block_source, native_cases(thermal_banks), request.get("bellBoundNs"))
        for field in ("order", "coverSearch", "placementBoundsNs", "boundsNs"):
            if constructed.get(field) != request.get(field):
                raise ValueError("archived block cover differs from the verified native search")
    heat_input = sequence_heat_input(thermal_banks, request["order"])
    receipt = verify(request, heat_input, thermal_banks)
    # Earlier archives carry only the quantum receipt. Always verify the thermal model afresh.
    legacy = saved.get("checker_sha256") in NOMINAL_SEQUENCE_HASH.values()
    expected = ({k: v for k, v in receipt.items() if k != "wholeRunHeat"}
                if legacy and "wholeRunHeat" not in saved else receipt)
    if "wholeRunHeat" in saved and receipt_matches(saved["wholeRunHeat"], receipt["wholeRunHeat"], SEQUENCE_HEAT):
        expected = dict(expected, wholeRunHeat=saved["wholeRunHeat"])
    if "portAllocations" not in request and "installedPorts" not in saved:
        expected = {k: v for k, v in expected.items() if k != "installedPorts"}
    checker = ROUTED_SEQUENCE if "routedProgram" in request else NATIVE_SEQUENCE
    if not receipt_matches(saved, expected, checker):
        raise ValueError("sequence receipt differs from fresh native verification")
    if batch_evidence:
        receipt["batchWindows"] = batch_evidence["receipt"]
        receipt["proposedRounds"] = batch_evidence["witness"]["rounds"]
        if batch_windows_proof_out is not None:
            from .controller_bundle import write_bundle
            write_bundle(batch_windows_proof_out, run_bytes(batch_evidence["witness"]), receipt["batchWindows"])
    if choice_bundle is not None:
        from .library_codesign import replay_choice
        receipt = dict(receipt, libraryChoice=replay_choice(choice_bundle, request, receipt, heat_input))
    if library_machine is not None:
        from .gate_library import check_library_machine
        binding = check_library_machine(request, json.loads(library_machine))
        if not receipt_matches(library_proof, binding, SYNTHESIZED_MACHINE):
            raise ValueError("library machine receipt differs from the installed hardware")
        receipt = dict(receipt, libraryMachine=binding)
    if source_order_proof_out is not None:
        from .trace_cover import proof_input
        from .controller_bundle import write_bundle

        proposal = dict(request["sourceOrder"], issuedSource=issued_source(request), order=request["order"])
        packet = proof_input(proposal, request["banks"], request["controllers"], request.get("bellBoundNs"))
        write_bundle(source_order_proof_out, run_bytes(packet), receipt["sourceOrder"])
    if heat_cycle is not None:
        from .thermal import verify_heat_cycle
        receipt = dict(receipt, heatCycle=verify_heat_cycle(heat_input, receipt, request["source"],
                       heat_cycle, heat_tail, proof_out=heat_proof_out))
    if library_heat:
        from .thermal import verify_library_heat
        receipt = dict(receipt, libraryHeat=verify_library_heat(heat_input, request["source"], proof_out=heat_proof_out))
    if relay_run is not None:
        embedded = request.get("synthesis", {}).get("relayPlacement")
        if embedded is None:
            receipt["relayConsumption"] = native_relay_cost(request, thermal_banks, relay_run, receipt["remoteCalls"])
        else:
            record, _ = relay_record(embedded)
            if run_bytes(record) != run_bytes(relay_run):
                if "plan" not in embedded or relay_run.get("status") != "completed":
                    raise ValueError("supplied relay run differs from the controller's placement witness")
                from .sequence_synthesis import relay_run_inputs

                relay_run_inputs(request["source"], embedded["inputMachine"], relay_run)
                if any(run_bytes(record[k]) != run_bytes(relay_run[k])
                       for k in ("source", "routing", "machine", "sourceGates")):
                    raise ValueError("observed relay run differs from the pre-herald placement")
                receipt["sampledRelayConsumption"] = native_relay_cost(request, thermal_banks, relay_run,
                                                                        receipt["remoteCalls"])
    if simulate_all is not None and (online_blocks or not online):
        receipt = dict(receipt, exhaustiveSimulation=simulate_all_outcomes(
            request, receipt, simulate_all, prefetch_heat=heat_input if prefetch else None))
    if outcomes is not None or design is not None or factory_seed is not None or prefetch or online:
        if factory_seed is None:
            bits = "0" * (3 * receipt["remoteCalls"]) if outcomes is None else outcomes
            histories = None
        else:
            bits, histories = sequence_draws(request, factory_seed)
        chosen = list(selected_rows(request, receipt, bits))
        # Hardware queries and proof export only need the native clock and heat replay.
        # Explicit trajectory and Design requests also run the reference-state simulation.
        reference = not online_blocks or any(v is not None for v in (design, outcomes, factory_seed, simulate_all))
        replay, runs, clocks = simulate_sequence(request, receipt, chosen, histories, statevector=reference)
        if histories is not None and "sourceOrder" in receipt:
            from .trace_cover import matched_source_order_time

            baseline = receipt["sourceOrder"]["sourceOrderCover"]["order"]
            if baseline is not None:
                elapsed = matched_source_order_time(request, baseline, bits, histories)
                if elapsed is not None:
                    replay["matchedSourceOrderNs"] = elapsed
        heat = replay_sequence_heat(heat_input, [arm for _, arm, _ in chosen], receipt["wholeRunHeat"], clocks=clocks)
        result = dict(receipt, replay=dict(replay, outcomes=bits), heatReplay=heat)
        if factory_seed is not None:
            result["replay"]["factorySeed"] = factory_seed
        if online_blocks:
            from .parallel_dispatch import compile_blocks

            timing, packet = compile_blocks(request, receipt, bits, clocks, replay, queries, online_branch_limit,
                                            arbitration_splits=arbitration_splits)
            result["blockDispatch"] = timing
        elif online:
            from .herald_prefetch import check_observed_path, compile_policy

            timing, packet = compile_policy(request, receipt, online_minimum_ns, online_branch_limit, chosen,
                                            bits, clocks, queries, audit=simulate_all is not None)
            saved, early = check_observed_path(clocks, timing["starts"])
            if saved != timing["serialNs"] - timing["elapsedNs"] or early != timing["earlyFactoryStarts"]:
                raise ValueError("online controller differs from independent native timing replay")
            result["onlinePrefetch"] = timing
            if simulate_all is not None:
                result["exhaustiveSimulation"] = simulate_all_outcomes(
                    request, receipt, simulate_all, prefetch_heat=heat_input, online_paths=timing["audit"])
        elif prefetch:
            from .block_prefetch import compare

            timing = compare(clocks)
            if reference_prefetch:
                from .admission import PREFETCH_SOLVER

                reference = certify({"clocks": clocks}, checker=PREFETCH_SOLVER)
                if reference["starts"] != timing["starts"]:
                    raise ValueError("reference Lean scheduler differs from the certified event times")
                result["prefetchReference"] = reference
            result["prefetch"] = timing
        if online_minimum_ns is not None or prefetch:
            if timing["serialNs"] != replay["elapsedNs"]:
                raise ValueError("prefetch baseline differs from the verified native sequence")
            clocks = [dict(c, starts=ts) for c, ts in zip(clocks, timing["starts"], strict=True)]
            result["prefetchHeat"] = replay_sequence_heat(heat_input, [arm for _, arm, _ in chosen],
                                                          receipt["wholeRunHeat"], clocks=clocks, shared_time=True)
        if design is not None:
            from .sequence_design import render_sequence
            render_sequence(request, result, chosen, banks, sources, design, runs, clocks, archive_href=archive_href,
                            related_designs=related_designs, title=design_title)
        if online_proof_out is not None:
            from .controller_bundle import write_bundle

            write_bundle(online_proof_out, run_bytes(packet), timing)
        return result
    return receipt
