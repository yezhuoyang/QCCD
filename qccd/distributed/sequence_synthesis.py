"""Synthesize native feedback libraries from a source circuit and a physical machine."""
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory

from ..cert.planner import NoPlan
from .admission import (NATIVE_WINDOWS, PLANNED_RELAY_ROUNDS, REGISTER_FAMILIES, REGISTER_LIBRARIES, ROUND_RESOURCES,
                        certify, run_bytes, verification_session)
from .circuit import (FIXED_ENTRY_POLICIES, JOINT_POLICIES, calibrate_circuit, check_source_lowering, compile_circuit, factory_lane,
                      gates_qasm, prepare_circuit, register_interface, source_gates, usable_slots, validate_machine)
from .dispatch_order import UnusableController
from .circuit_clock import PLAN_FORMATS, candidates, plan_circuit, relay_demand_input, relay_record
from .local_feedback import write_bank
from .native_sequence import NoNativeCover, _compile_sequence


def block_windows(gates, homes, limit):
    """Cut on either side of remote calls, keeping local runs available to either neighbor."""
    if type(limit) is not int or limit < 1:
        raise ValueError("the per-block program limit must be positive")
    remote = [i for i, gate in enumerate(gates) if len({homes[q] for q in gate["wires"]}) == 2]
    if not remote:
        yield 0, len(gates)
        return
    # Each remote call contributes three outcome bits and hence eight signed programs.
    calls = (limit.bit_length() - 1) // 3
    if calls == 0:
        raise ValueError("a remote CNOT needs at least 8 signed programs per block")
    for left, first in enumerate(remote):
        starts = (0,) if left == 0 else sorted({remote[left - 1] + 1, first})
        for right in range(left, min(left + calls, len(remote))):
            ends = ((len(gates),) if right + 1 == len(remote)
                    else sorted({remote[right] + 1, remote[right + 1]}))
            for start in starts:
                for end in ends:
                    yield start, end


def bell_priorities(gates, homes):
    """Longest remaining chain of dependent Bell calls, including dependencies through local gates."""
    remaining = [0] * len(homes)
    priorities = [0] * len(gates)
    for i in reversed(range(len(gates))):
        wires = gates[i]["wires"]
        remote = len(wires) == 2 and homes[wires[0]] != homes[wires[1]]
        depth = max(remaining[q] for q in wires) + remote
        priorities[i] = depth
        for q in wires:
            remaining[q] = depth
    return priorities


def parallel_batches(gates, machine, limit, *, late=False, priorities=None):
    """Assign gates in traversal order to the first round with free wires, lanes and channel."""
    if type(limit) is not int or limit < 1:
        raise ValueError("the per-block program limit must be positive")
    calls = (limit.bit_length() - 1) // 3
    homes = machine["homes"]
    channels = {(edge["a"], edge["b"]): edge["channel"] for edge in machine["links"]}
    ports = machine.get("reservedWorkPorts")
    capacity = [len({factory_lane(machine, m, s) for s in slots if ports is None or s in ports[m]})
                for m, slots in enumerate(usable_slots(machine))]
    earliest = [0] * len(homes)
    local, remote = defaultdict(list), defaultdict(list)
    used_lanes, used_channels = defaultdict(Counter), defaultdict(set)
    indices = range(len(gates))
    if priorities is not None:
        # Stable ties keep local gates ahead of dependent successors of equal depth.
        indices = sorted(indices, key=lambda i: -priorities[i])
    for i in reversed(indices) if late else indices:
        gate = gates[i]
        wires = gate["wires"]
        batch = max(earliest[q] for q in wires)
        endpoints = sorted({homes[q] for q in wires})
        if len(endpoints) == 1:
            local[batch].append(i)
            after = batch
        else:
            channel = channels.get(tuple(endpoints))
            if not calls or channel is None or any(not capacity[m] for m in endpoints):
                raise NoWindowLibrary("a parallel block needs a direct link, two factory ports and eight signed arms")
            while (len(remote[batch]) >= calls or channel in used_channels[batch]
                   or any(used_lanes[batch][m] >= capacity[m] for m in endpoints)):
                batch += 1
            remote[batch].append(i)
            used_channels[batch].add(channel)
            used_lanes[batch].update(endpoints)
            after = batch + 1
        for q in wires:
            earliest[q] = after
    rounds = sorted(local.keys() | remote.keys(), reverse=late)
    if late:
        # A reverse pass encounters local successors before their remote predecessor.
        # Remote gates in a round are wire-disjoint, so their visit order is legal.
        return [remote[i] + local[i][::-1] for i in rounds]
    return [local[i] + remote[i] for i in rounds]


def batch_windows(groups, gates, homes, limit, *, merge):
    """Offer adjacent whole rounds when their combined feedback bank fits the arm budget."""
    stops, counts = [0], [0]
    for group in groups:
        stops.append(stops[-1] + len(group))
        calls = sum(len({homes[q] for q in gates[i]["wires"]}) > 1 for i in group)
        counts.append(counts[-1] + calls)
    budget = (limit.bit_length() - 1) // 3
    for left in range(len(groups)):
        for right in range(left + 1, len(stops) if merge else left + 2):
            if counts[right] - counts[left] > budget:
                break
            yield stops[left], stops[right]


def round_witness(source, gates, homes, groups, limit, priorities=None):
    issued = (gates[i] for row in groups for i in row)
    packet = dict(source=source, issuedSource=gates_qasm(len(homes), issued), homes=homes,
                  rounds=groups, blockLimit=limit)
    if priorities is not None:
        packet["priorities"] = priorities
    return packet


def bind_round_machine(packet, machine, original, route, placement=None):
    from .circuit_clock import port_witness
    from .endpoints import layouts

    packet.update(format="qccd.round-resources.v2", originalSource=original, machine=machine)
    if "endpoints" in machine:
        hardware = layouts(machine)
        packet["portAllocations"] = port_witness(hardware, usable_slots(machine, hardware))
    if route is not None:
        packet["routedProgram"] = route
    if placement is not None and "plan" in placement:
        packet["inputMachine"] = placement["inputMachine"]
        packet["relayDemand"] = relay_demand_input(placement["plan"])
        return PLANNED_RELAY_ROUNDS
    return ROUND_RESOURCES


def cover_members(edges, stop):
    """Return exactly the words on a complete path within a single physical register interface."""
    outgoing = defaultdict(list)
    for start, end, word in edges:
        outgoing[start].append((end, word))
    reachable = {0}
    positions = sorted(outgoing)
    for start in positions:
        if start in reachable:
            reachable.update(end for end, _ in outgoing[start])
    viable, words = {stop}, set()
    for start in reversed(positions):
        if start in reachable:
            for end, word in outgoing[start]:
                if end in viable:
                    viable.add(start)
                    words.add(word)
    return words


def prepare_native(source, machine):
    """Choose data homes and optical hops that the requested native work register can issue."""
    reserved = machine.get("reservedWorkPorts")
    if reserved is None:
        return prepare_circuit(source, machine)[0]
    from .endpoints import layouts

    validate_machine(dict(machine, homes=[]), 0)
    eligible = [bool(layout.unreserved_seats and set(layout.connected_ports).intersection(row))
                for layout, row in zip(layouts(machine), reserved, strict=True)]
    links = [edge for edge in machine["links"] if eligible[edge["a"]] and eligible[edge["b"]]]
    prepared, _, _ = prepare_circuit(source, dict(machine, links=links))
    # Eligibility restricts the search; the certificate must still identify the entire installed network.
    prepared["machine"] = dict(prepared["machine"], links=machine["links"])
    return prepared


def repeating_prefix(gates):
    """Find the shortest exact period of the normalized gate stream in linear time."""
    if len(gates) < 2:
        return None
    prefix = [0] * len(gates)
    for i in range(1, len(gates)):
        matched = prefix[i - 1]
        while matched and gates[i] != gates[matched]:
            matched = prefix[matched - 1]
        prefix[i] = matched + int(gates[i] == gates[matched])
    period = len(gates) - prefix[-1]
    return period if period < len(gates) and len(gates) % period == 0 else None


class NoWindowLibrary(ValueError):
    """The generated source windows did not yield an executable controller library."""


class BlockBudgetExclusion(NoWindowLibrary):
    """The checker ruled out a local-only source cover on this hardware."""
    def __init__(self, packet, proof):
        super().__init__("no source-block cover: these interactions require a remote CNOT and at least 8 signed programs per block")
        self.evidence = {k: packet[k] for k in ("groups", "divisor") if k in packet}
        self.field = "nativeBlockCut" if packet["format"] == "qccd.native-block-budget.v1" else "blockCut"
        self.proof = proof


def register_families(source, machine, edges, runs, witnesses=None, *, legacy=False):
    """Generate every persistent port set used by at least one complete source partition."""
    words = list(dict.fromkeys(word for _, _, word in edges))
    packet = dict(source=source, machine=machine, programs=[runs[w] for w in words])
    proof = certify(packet, checker=REGISTER_LIBRARIES)
    member_ids = proof["members"]
    if legacy:
        # Retain the exact submission and checker fingerprints in existing downloads.
        archived = certify(packet, checker=REGISTER_FAMILIES)
        if any(archived[k] != proof[k] for k in ("windows", "ports", "reservations")):
            raise ValueError("register checkers disagree on the source windows or their work ports")
        proof = archived
    if witnesses is not None:
        witnesses.append(dict(input=packet, receipt=dict(proof)))
    proof["windows"] = len(proof["windows"])
    del proof["ports"]
    candidates = []
    for reservation, indices in zip(proof["reservations"], member_ids, strict=True):
        parked = [[] for _ in machine["slots"]]
        for owner, slot in reservation:
            parked[owner].append(slot)
        candidates.append((parked, {words[k] for k in indices}))
    return candidates, proof


def candidate_libraries(source, machine, limit, seed, *, repeat_unit=False, all_windows=False,
                        window_report=None, complete_registers=True, register_witnesses=None,
                        legacy_registers=False, parallel=False, late=False, critical=False, batch_evidence=None,
                        routed_program=None, relay_placement=None, pre_herald=False):
    width, gates = source_gates(source)
    if sum((all_windows, repeat_unit, parallel)) > 1:
        raise ValueError("choose one native block generation mode")
    if ((late or critical) and not parallel) or (late and critical):
        raise ValueError("choose a single ordering for parallel block generation")
    prepared = prepare_native(source, machine)
    # Choose data homes once using the whole circuit. Each block lowers its original source gates.
    fixed = dict(prepared["machine"], homes=prepared["machine"]["homes"][:width])
    def build_window(word):
        return calibrate_circuit(word, fixed) if pre_herald else compile_circuit(word, fixed, seed=seed)

    if parallel:
        priorities = bell_priorities(gates, fixed["homes"]) if critical else None
        groups = parallel_batches(gates, fixed, limit, late=late, priorities=priorities)
        windows = list(batch_windows(groups, gates, fixed["homes"], limit, merge=late or critical))
        if batch_evidence is not None:
            depths = priorities if critical else bell_priorities(gates, fixed["homes"])
            packet = round_witness(source, gates, fixed["homes"], groups, limit, depths)
            original = routed_program["routing"]["source"] if routed_program is not None else source
            checker = bind_round_machine(packet, fixed, original, routed_program, relay_placement)
            proof = certify(packet, checker=checker)
            cuts = [0]
            for group in groups:
                cuts.append(cuts[-1] + len(group))
            checked = [(cuts[a], cuts[b]) for a, b in proof["windows"] if late or critical or b == a + 1]
            if checked != windows:
                raise ValueError("generated native windows differ from the Lean round enumeration")
            batch_evidence.update(witness=packet, receipt=proof)
        gates = [gates[i] for group in groups for i in group]
    period = repeating_prefix(gates) if not parallel else None
    if repeat_unit and period is None:
        raise ValueError("the input gate stream has no repeated unit")
    if all_windows:
        result = certify(dict(source=source, homes=fixed["homes"], blockLimit=limit), checker=NATIVE_WINDOWS)
        windows = result.pop("windows")
        if result["gates"] != len(gates):
            raise ValueError("Lean and the native compiler disagree on the source window indices")
        if window_report is not None:
            window_report.update(result, intervals=len(windows))
    if not gates:
        if type(limit) is not int or limit < 1:
            raise ValueError("the per-block program limit must be positive")
        if all_windows and complete_registers and "reservedWorkPorts" not in fixed:
            _, report = register_families(source, fixed, [], {}, register_witnesses, legacy=legacy_registers)
            if window_report is not None:
                window_report["registerFamilies"] = [dict(report, homes=fixed["homes"])]
        # Never executed. This bank supplies native device and thermal calibration at time zero.
        probe = gates_qasm(width, [dict(name="I", wires=[q]) for q in range(width)])
        return [[build_window(probe)]]
    runs, grouped = {}, defaultdict(list)
    if repeat_unit:
        windows = ((start, start + period) for start in range(0, len(gates), period))
    elif not all_windows and not parallel:
        windows = block_windows(gates, fixed["homes"], limit)
    timeouts = []
    for start, end in windows:
        word = gates_qasm(width, gates[start:end])
        if word not in runs:
            run = build_window(word)
            if run["status"] != "completed":
                timeouts.append((start + 1, end))
                runs[word] = None
                continue
            count = sum(j["prep"] is not None for j in run["jobs"])
            reserved = fixed.get("reservedWorkPorts")
            fits = (reserved is None or all(tuple(reserved[m]) == ports
                    for m, ports in register_interface(run)[1]))
            runs[word] = run if fits and 8**count <= limit else None
        if runs[word] is not None:
            grouped[register_interface(runs[word])].append((start, end, word))
    libraries = []
    for edges in grouped.values():
        members = cover_members(edges, len(gates))
        if members:
            libraries.append([run for word, run in runs.items() if word in members])
    # Pin the union of work ports across compatible source windows. An idle module
    # still owns its resident data and parked work ions on the next block's clock.
    by_homes = defaultdict(list)
    for (homes, _), edges in grouped.items():
        by_homes[homes].extend(edges)
    if register_witnesses is not None and not by_homes:
        by_homes[tuple(fixed["homes"])] = []
    proofs = []
    for homes, edges in by_homes.items():
        families = []
        if all_windows and complete_registers and "reservedWorkPorts" not in fixed:
            placed_machine = runs[edges[0][2]]["machine"] if edges else fixed
            families, report = register_families(source, placed_machine, edges, runs, register_witnesses,
                                                 legacy=legacy_registers)
            words = {word for _, members in families for word in members}
            if not words and register_witnesses is None:
                continue
            proofs.append(dict(report, homes=list(homes)))
        else:
            words = cover_members(edges, len(gates))
            if any(words <= {r["source"] for r in library} for library in libraries):
                continue
        if not words:
            continue
        # Also allow the previous pooled register so different partitions can
        # share an installation with more ports than any one partition uses.
        active = [set() for _ in fixed["slots"]]
        for word in words:
            for owner, ports in register_interface(runs[word])[1]:
                active[owner].update(ports)
        pooled = [sorted(row) for row in active]
        if pooled == fixed.get("reservedWorkPorts", pooled) and all(parked != pooled for parked, _ in families):
            families.append((pooled, words))
        for parked, members in families:
            libraries.append([dict(r, machine=dict(r["machine"], reservedWorkPorts=parked))
                              for word, r in runs.items() if word in members])
    if proofs and window_report is not None:
        window_report["registerFamilies"] = proofs
    if not libraries:
        if register_witnesses is not None:
            return []
        detail = f"; factory attempts exhausted in source windows {timeouts}" if timeouts else ""
        raise NoWindowLibrary(f"no source-block cover fits the data placement, work ports and {limit}-program block limit{detail}")
    # A repeated word can succeed independently of an unimplementable neighboring window.
    # The full-window optimizer also evaluates its other candidate libraries.
    if period is not None and not repeat_unit:
        motif = runs.get(gates_qasm(width, gates[:period]))
        if motif is not None and [motif] not in libraries:
            libraries.insert(0, [motif])
    return libraries


def route_before_partition(source, machine):
    """Expose individual optical hops to the block optimizer and keep their source witness."""
    if machine.get("routing") == "bridge":
        prepared = prepare_native(source, machine)
        if any(span > 1 for span in prepared["routing"]["cxSpans"]):
            route = {key: prepared[key] for key in ("source", "routing")}
            return prepared["source"], prepared["machine"], route
    return source, machine, None


def searches_relay_homes(machine):
    return (machine.get("routing") == "bridge" and "homes" not in machine
            and machine.get("relayPlacementObjective") == "bell-pairs")


def relay_run_inputs(source, machine, run):
    """Replay a requested placement against the supplied source and original hardware."""
    from .circuit_replay import check_inputs

    routing = run.get("routing", {})
    if routing.get("source") != source or run.get("machine", {}).get("routing") != "bridge":
        raise ValueError("relay placement run belongs to a different original circuit or routing mode")
    planned_input = run.get("format") in PLAN_FORMATS
    if not planned_input:
        check_inputs(run)
    machine = dict(machine, routing="bridge")
    if routing.get("placement", {}).get("objective") == "bell-pairs":
        machine["relayPlacementObjective"] = "bell-pairs"
    planned, _, planning = prepare_circuit(source, machine, optimize_placement="placement" in routing,
                                    relay_policy=routing.get("policy"))
    if any(run_bytes(planned[k]) != run_bytes(run[k]) for k in ("source", "machine", "sourceGates", "routing")):
        raise ValueError("relay placement run differs from the requested hardware or initial homes")
    if planned_input:
        if (run.get("status") != "planned" or "jobs" in run
                or run_bytes(run.get("candidates")) != run_bytes(candidates(planning))):
            raise ValueError("relay plan differs from the pre-herald optimizer")
        if "schedule" in run or "certificate" in run:
            from .circuit_clock import certify_dispatch, check_saved_forecast

            check_saved_forecast(run, certify_dispatch(run))
    width, _ = source_gates(source)
    declared = dict(run["machine"], homes=run["machine"]["homes"][:width])
    return declared, {k: run[k] for k in ("source", "routing")}


def link_library(source, library, path, limit, settings, route, banks, native_cache, bell_bound_ns,
                 *, shuttle_search="all"):
    """Price joint shuttle alternatives on the native clock before choosing the block cover."""
    policy = settings["machine"].get("endpointRouting", "greedy-first")
    compare_banks = shuttle_search == "all" and (policy in JOINT_POLICIES or settings.get("allWindows", False))
    inputs = source, library, path, limit, settings, route, banks, native_cache, bell_bound_ns
    try:
        return _link_library(*inputs, policy=policy, compare_banks=compare_banks)
    except (NoPlan, UnusableController, NoNativeCover):
        if compare_banks or shuttle_search != "all" or settings.get("batchOrder") not in ("late", "critical"):
            raise
        # An optional merged window can fail even when its individual rounds are executable.
        return _link_library(*inputs, policy=policy, compare_banks=True)


def _link_library(source, library, path, limit, settings, route, banks, native_cache, bell_bound_ns,
                  *, policy, compare_banks):
    def bank_for(run, restore=False, whole=False):
        key = run_bytes(run), restore, whole
        if key not in banks:
            bank = path.parent / f"bank-{len(banks)}.zip"
            try:
                write_bank(run, bank, limit, cache=native_cache, restore_register=restore, whole_itinerary=whole)
            except NoPlan:
                if not restore and not compare_banks:
                    banks[key] = None
                    raise
                bank = None
            banks[key] = bank
        if banks[key] is None and not restore and not compare_banks:
            raise NoPlan("the requested native controller has no physical itinerary")
        return banks[key]

    prior_rows = {}
    if compare_banks:
        choices = []
        kinds = ["sourceBlocks"]
        if policy == "joint-shuttles":
            kinds.append("itineraryBlocks")
        if policy in FIXED_ENTRY_POLICIES:
            kinds.append("returnBlocks")
        for kind in kinds:
            for i, run in enumerate(library):
                bank = bank_for(run, whole=kind == "itineraryBlocks", restore=kind == "returnBlocks")
                if bank is not None:
                    choices.append((kind, i, bank))
        unavailable = None
        while choices:
            options = dict(settings)
            for kind in kinds:
                indices = [i for mode, i, _ in choices if mode == kind]
                if kind == "sourceBlocks" or indices:
                    options[kind] = indices
            try:
                return _compile_sequence(source, [bank for _, _, bank in choices], path, limit, bell_bound_ns=bell_bound_ns,
                                         synthesis=options, routed_program=route, prior_rows=prior_rows)
            except UnusableController as exc:
                if exc.block_index is None:
                    raise
                # Only this program failed its physical clock. Re-link the remaining calibrations.
                choices.pop(exc.block_index)
                unavailable = exc
            except NoNativeCover:
                if unavailable is not None:
                    raise unavailable
                raise
        if unavailable is not None:
            raise unavailable
        raise NoPlan("no source window admits a shuttle itinerary on the supplied machine")
    paths = [bank_for(run) for run in library]
    try:
        return _compile_sequence(source, paths, path, limit, bell_bound_ns=bell_bound_ns,
                                 synthesis=settings, routed_program=route, prior_rows=prior_rows)
    except NoNativeCover as failure:
        if policy not in FIXED_ENTRY_POLICIES:
            raise
        returned = []
        for k in failure.open_blocks:
            bank = bank_for(library[k], restore=True)
            if bank is not None:
                paths.append(bank)
                returned.append(k)
        if not returned:
            raise
    return _compile_sequence(source, paths, path, limit, bell_bound_ns=bell_bound_ns,
                             synthesis=dict(settings, returnBlocks=returned), routed_program=route, prior_rows=prior_rows)


def sequence_inputs(source, machine, seed, relay_run, minimize_relay_pairs, pre_herald=False, *, block_limit=None):
    check_source_lowering(source)
    if minimize_relay_pairs and relay_run is not None:
        raise ValueError("supply a relay run or request a new placement search")
    if block_limit is not None and 0 < block_limit < 8 and relay_run is None and not minimize_relay_pairs:
        from .local_block_budget import plan_local_blocks

        packet, proof = plan_local_blocks(source, machine, block_limit)
        if proof["status"] == "requires-remote":
            raise BlockBudgetExclusion(packet, proof)
        return source, dict(machine, homes=proof["homes"]), machine, None, dict(localBlockPlacement=proof)
    search = minimize_relay_pairs or searches_relay_homes(machine)
    if relay_run is None and (search or pre_herald and machine.get("routing") == "bridge"):
        proposal = dict(machine, routing="bridge", relayPlacementObjective="bell-pairs") if search else machine
        relay_run = plan_circuit(source, proposal, optimize_placement=search,
                                 relay_policy="reserved-ports" if "reservedWorkPorts" in machine else None)
    if relay_run is None:
        target_source, placed, route = route_before_partition(source, machine)
        witness = {}
    else:
        field = "plan" if relay_run.get("format") in PLAN_FORMATS else "run"
        witness = dict(relayPlacement={"inputMachine": machine, field: relay_run})
        machine, route = relay_run_inputs(source, machine, relay_run)
        target_source, placed = route["source"], relay_run["machine"]
    return target_source, placed, machine, route, witness


@verification_session()
def plan_native_rounds(source, machine, limit=64, *, order="critical", seed=2, relay_run=None, proof_out=None):
    """Check the proposed layers and resource lower bounds before synthesizing feedback banks."""
    from .controller_bundle import write_bundle

    if order not in ("early", "late", "critical"):
        raise ValueError("unknown native round ordering")
    target, placed, _, route, metadata = sequence_inputs(source, machine, seed, relay_run, False, True, block_limit=limit)
    width, gates = source_gates(target)
    fixed = prepare_native(target, placed)["machine"]
    fixed = dict(fixed, homes=fixed["homes"][:width])
    priorities = bell_priorities(gates, fixed["homes"])
    groups = parallel_batches(gates, fixed, limit, late=order == "late",
                             priorities=priorities if order == "critical" else None)
    witness = round_witness(target, gates, fixed["homes"], groups, limit, priorities)
    checker = bind_round_machine(witness, fixed, source, route, metadata.get("relayPlacement"))
    receipt = certify(witness, checker=checker)
    if proof_out is not None:
        write_bundle(proof_out, run_bytes(witness), receipt)
    return dict(receipt, order=order, rounds=groups, priorities=priorities, homes=fixed["homes"])


@verification_session()
def plan_native_registers(source, machine, limit=64, *, seed=2, legacy_registers=False, budget_placement=True):
    """Inspect the register libraries considered before native pulse synthesis."""
    try:
        stream, placed, _, route, placement = sequence_inputs(
            source, machine, seed, None, False, block_limit=limit if budget_placement else None)
    except BlockBudgetExclusion as exc:
        # Inspection reports the unmatched source windows even for an empty library.
        stream, placed, _, route, _ = sequence_inputs(source, machine, seed, None, False)
        placement = {"localBlockPlacement": exc.proof}
    report, witnesses = {}, []
    libraries = candidate_libraries(stream, placed, limit, seed, all_windows=True,
                                    window_report=report, register_witnesses=witnesses, legacy_registers=legacy_registers)
    plan = dict(source=source, machine=machine, seed=seed, blockLimit=limit, routed=route is not None,
                windowSearch=report, registerWitnesses=witnesses,
                libraries=[dict(homes=library[0]["machine"]["homes"],
                                reservedWorkPorts=library[0]["machine"].get("reservedWorkPorts"),
                                programs=len(library)) for library in libraries])
    if "localBlockPlacement" in placement:
        plan["localBlockPlacement"] = placement["localBlockPlacement"]
    return plan


def legacy_register_report(window):
    if not isinstance(window, dict) or "registerFamilies" not in window:
        return False
    groups = window["registerFamilies"]
    if not isinstance(groups, list) or any(not isinstance(group, dict) for group in groups):
        raise ValueError("invalid archived register families")
    return bool(groups) and all("libraryTheorem" not in group for group in groups)


def check_native_registers(plan, source, machine, *, proof_out=None, group=0):
    if not isinstance(plan, dict):
        raise ValueError("expected a native register plan object")
    if plan.get("source") != source or run_bytes(plan.get("machine")) != run_bytes(machine):
        raise ValueError("register plan differs from the original source or machine")
    if type(plan.get("seed")) is not int or type(plan.get("blockLimit")) is not int:
        raise ValueError("register plan needs an integer seed and block limit")
    expected = plan_native_registers(source, machine, plan["blockLimit"], seed=plan["seed"],
                                     legacy_registers=legacy_register_report(plan.get("windowSearch")),
                                     budget_placement="localBlockPlacement" in plan)
    if run_bytes(expected) != run_bytes(plan):
        raise ValueError("register plan differs from the regenerated source windows, factory jobs or reservations")
    if proof_out is not None:
        witness = register_witness(expected, group)
        receipt = witness["receipt"]
        if "libraryTheorem" not in receipt:
            receipt = certify(witness["input"], checker=REGISTER_LIBRARIES)
        from .controller_bundle import write_bundle
        write_bundle(proof_out, run_bytes(witness["input"]), receipt)
    return dict(libraries=expected["libraries"], windowSearch=expected["windowSearch"])


def register_witness(plan, group):
    witnesses = plan["registerWitnesses"]
    if type(group) is not int or not 0 <= group < len(witnesses):
        raise ValueError("register proof group must name an inferred reservation search in the plan")
    return witnesses[group]


@verification_session()
def reuse_native_registers(source, plan, *, group=0, proof_out=None):
    """Check a different source against the exact scheduled words in a saved placement group."""
    from .controller_bundle import write_bundle
    if not isinstance(plan, dict) or not {"source", "machine"} <= plan.keys():
        raise ValueError("expected a native register plan with source and machine")
    check_native_registers(plan, plan["source"], plan["machine"])
    witness = register_witness(plan, group)
    if source_gates(source)[0] != source_gates(witness["input"]["source"])[0]:
        raise ValueError("new source width differs from the saved block library")
    packet = dict(witness["input"], source=source)
    proof = certify(packet, checker=REGISTER_LIBRARIES)
    if proof_out is not None:
        write_bundle(proof_out, run_bytes(packet), proof)
    return proof


@verification_session()
def synthesize_sequence(source, machine, target, limit, *, seed=2, bell_bound_ns=None, repeat_unit=False,
                        shuttle_search="all", relay_run=None, minimize_relay_pairs=False, native_cache=None,
                        all_windows=False, commute_independent=None, portfolio_proof=None, batch_order=None,
                        pre_herald=False, on_candidates=None):
    """Install each compatible library, then keep the fastest certified compiled sequence."""
    if type(limit) is not int or limit < 1:
        raise ValueError("the per-block program limit must be positive")
    if shuttle_search not in ("all", "repair"):
        raise ValueError("unknown joint shuttle search")
    if repeat_unit and all_windows:
        raise ValueError("choose either all source windows or a fixed repeating unit")
    orders = ("early", "late", "critical")
    if batch_order is not None:
        if not isinstance(batch_order, (str, list, tuple)):
            raise ValueError("batch order must name one or more parallel scheduling orders")
        selected = (batch_order,) if isinstance(batch_order, str) else tuple(batch_order)
        if (not selected or any(order not in orders for order in selected)
                or commute_independent is False or all_windows or repeat_unit):
            raise ValueError("batch order requires parallel machine synthesis")
        orders = tuple(dict.fromkeys(selected))
        commute_independent = True
    if bell_bound_ns is not None and (type(bell_bound_ns) is not int or bell_bound_ns < 0):
        raise ValueError("Bell service bound must be a nonnegative integer in nanoseconds")
    target = Path(target)
    if portfolio_proof is not None:
        if bell_bound_ns is None:
            raise ValueError("comparing generated controllers requires a common Bell service bound")
        if Path(portfolio_proof).resolve() == target.resolve():
            raise ValueError("use separate destinations for the program and hardware comparison proof")
    input_machine = machine
    target_source, placed, machine, route, witness = sequence_inputs(
        source, machine, seed, relay_run, minimize_relay_pairs, pre_herald, block_limit=limit)
    pre_herald = pre_herald or "plan" in witness.get("relayPlacement", {})
    automatic_windows = not (all_windows or repeat_unit)
    if commute_independent and not automatic_windows:
        raise ValueError("parallel batch synthesis requires its own block boundaries")
    target.parent.mkdir(parents=True, exist_ok=True)
    if native_cache is None:
        native_cache = {}

    compiled = []
    parallel_results = {}

    def search(folder, banks, exhaustive, order=None):
        winner = None
        rejected = []
        window = limit
        parallel = order is not None
        while True:
            window_report = {}
            try:
                libraries = candidate_libraries(target_source, placed, window, seed, repeat_unit=repeat_unit,
                                                all_windows=exhaustive, window_report=window_report, parallel=parallel,
                                                late=order == "late", critical=order == "critical",
                                                batch_evidence={} if parallel else None, routed_program=route,
                                                relay_placement=witness.get("relayPlacement"),
                                                pre_herald=pre_herald)
            except NoWindowLibrary:
                if winner is None:
                    raise
                break
            settings = dict(machine=machine, seed=0 if pre_herald else seed, blockLimit=limit, **witness)
            if pre_herald:
                settings["factoryCalibration"] = "mean-service"
            if parallel:
                settings["parallelBatches"] = True
            if order in ("late", "critical"):
                settings["batchOrder"] = order
            if exhaustive:
                settings["allWindows"] = True
                settings["windowSearch"] = window_report
            if repeat_unit:
                settings["repeatUnit"] = True
            if window != limit:
                settings["windowLimit"] = window
            retry_calls = 0
            for library in libraries:
                key = (window, tuple(run_bytes(r) for r in library)) if parallel else None
                if key in parallel_results:
                    previous = parallel_results[key]
                    if winner is None or previous[0]["worstBlockSumNs"] < winner[0]["worstBlockSumNs"]:
                        winner = previous
                    continue
                mode = "parallel" if parallel else "source-windows"
                path = folder / f"{mode}-{len(compiled) + 1}.zip"
                try:
                    receipt = link_library(source, library, path, limit, settings, route, banks,
                                           native_cache, bell_bound_ns, shuttle_search=shuttle_search)
                except UnusableController as exc:
                    largest = max(sum(j["prep"] is not None for j in r["jobs"]) for r in library)
                    retry_calls = max(retry_calls, largest - 1)
                    rejected.append(exc)
                    continue
                except (ValueError, NoPlan) as exc:
                    if len(libraries) == 1 and winner is None:
                        raise
                    rejected.append(exc)
                    continue
                compiled.append(path)
                if parallel:
                    parallel_results[key] = receipt, path
                if winner is None or receipt["worstBlockSumNs"] < winner[0]["worstBlockSumNs"]:
                    winner = receipt, path
            if not retry_calls:
                break
            window = 8 ** retry_calls
        if winner is None:
            reason = "no generated library passed native verification: " + " | ".join(map(str, rejected))
            if all(isinstance(e, (NoNativeCover, NoPlan, UnusableController)) for e in rejected):
                raise NoWindowLibrary(reason)
            raise ValueError(reason)
        return winner

    with TemporaryDirectory(dir=target.parent) as tmp:
        folder, banks = Path(tmp), {}
        unavailable = (NoWindowLibrary, NoNativeCover, NoPlan, UnusableController)

        def literal_search():
            try:
                return search(folder, banks, all_windows)
            except unavailable:
                if all_windows or repeat_unit:
                    raise
                return search(folder, banks, True)

        candidate = None
        if automatic_windows and commute_independent is not False and (limit >= 64 or commute_independent):
            width, gates = source_gates(target_source)
            fixed = prepare_native(target_source, placed)["machine"]
            fixed = dict(fixed, homes=fixed["homes"][:width])
            rejection = None
            for order in orders:
                try:
                    priorities = bell_priorities(gates, fixed["homes"]) if order == "critical" else None
                    groups = parallel_batches(gates, fixed, limit, late=order == "late", priorities=priorities)
                    if (on_candidates is None and not commute_independent and
                            [i for row in groups for i in row] == list(range(len(gates)))):
                        continue
                    batch_folder = folder / order
                    batch_folder.mkdir()
                    result = search(batch_folder, banks, False, order=order)
                    if candidate is None or result[0]["worstBlockSumNs"] < candidate[0]["worstBlockSumNs"]:
                        candidate = result
                except unavailable as exc:
                    rejection = exc
            if commute_independent and candidate is None:
                raise rejection
        if commute_independent:
            receipt, path = candidate
        else:
            try:
                receipt, path = literal_search()
            except unavailable:
                if candidate is None:
                    raise
                receipt, path = candidate
            if candidate and candidate[0]["worstBlockSumNs"] < receipt["worstBlockSumNs"]:
                receipt, path = candidate
        if on_candidates is not None:
            on_candidates(tuple(compiled))
        if portfolio_proof is None:
            path.replace(target)
        else:
            from .native_codesign import _export_files, prove_compiled_controllers

            proof = folder / "generated-controllers.zip"
            candidates = [path, *(other for other in compiled if other != path)]
            comparison = prove_compiled_controllers(source, candidates, proof, machine=input_machine,
                                                    minimize_relay_pairs=minimize_relay_pairs)
            if comparison["selectedInput"] != 0 or comparison["worstNs"] != receipt["worstBlockSumNs"]:
                raise ValueError("the generated program differs from the Lean comparison winner")
            _export_files([(target, path), (Path(portfolio_proof), proof)])
    return receipt


def check_synthesis(request, machine_file, installed, *, batch_evidence=None):
    """Bind the downloadable design and the generated program library to the verified request."""
    metadata = request["synthesis"]
    if machine_file != run_bytes(metadata["machine"]):
        raise ValueError("archived machine differs from the synthesis input")
    parallel = metadata.get("parallelBatches", False)
    if type(parallel) is not bool or parallel != ("sourceOrder" in request):
        raise ValueError("parallel batch synthesis requires the original gate-order witness")
    if "batchOrder" in metadata and (not parallel or metadata["batchOrder"] not in ("late", "critical")):
        raise ValueError("invalid parallel batch ordering in the generated program")
    from .native_sequence import logical_source
    source, machine = logical_source(request), metadata["machine"]
    if "localBlockPlacement" in metadata:
        from .admission import LOCAL_BLOCK_BUDGET

        saved = metadata["localBlockPlacement"]
        if "relayPlacement" in metadata or "routedProgram" in request:
            raise ValueError("local-only placement cannot issue a relay program")
        packet = dict(format="qccd.local-block-budget.v1", source=source, machine=machine,
                      blockLimit=metadata["blockLimit"], homes=saved["homes"])
        proof = certify(packet, checker=LOCAL_BLOCK_BUDGET)
        if proof != saved or proof["status"] != "local":
            raise ValueError("local data placement differs from the signed block budget proof")
        machine = dict(machine, homes=proof["homes"])
    elif "relayPlacement" in metadata:
        witness = metadata["relayPlacement"]
        record, _ = relay_record(witness)
        declared, route = relay_run_inputs(source, witness["inputMachine"], record)
        if run_bytes(declared) != machine_file or run_bytes(route) != run_bytes(request.get("routedProgram")):
            raise ValueError("archived machine or relay lowering differs from the selected placement")
        machine, source = record["machine"], route["source"]
    elif "routedProgram" in request:
        source, machine, route = route_before_partition(source, machine)
        if route is None or request["routedProgram"] != route:
            raise ValueError("routed block stream differs from the requested circuit and machine")
    if parallel and source != request["sourceOrder"]["source"]:
        raise ValueError("parallel gate ordering differs from the lowered source")
    window = metadata.get("windowLimit", metadata["blockLimit"])
    if type(window) is not int or not 1 <= window <= metadata["blockLimit"]:
        raise ValueError("installed window exceeds the requested per-block limit")
    repeat_unit = metadata.get("repeatUnit", False)
    if type(repeat_unit) is not bool:
        raise ValueError("invalid repeated-unit synthesis setting")
    all_windows = metadata.get("allWindows", False)
    if type(all_windows) is not bool:
        raise ValueError("invalid all-windows synthesis setting")
    saved_window = metadata.get("windowSearch")
    if all_windows and not isinstance(saved_window, dict):
        raise ValueError("missing source-window proof from the synthesis input")
    window_report = {}
    evidence = {}
    if "factoryCalibration" in metadata and metadata["factoryCalibration"] != "mean-service":
        raise ValueError("unknown native factory calibration")
    expected = candidate_libraries(source, machine, window, metadata["seed"], repeat_unit=repeat_unit,
                                   all_windows=all_windows, window_report=window_report,
                                   parallel=parallel, late=metadata.get("batchOrder") == "late",
                                   critical=metadata.get("batchOrder") == "critical", batch_evidence=evidence,
                                   routed_program=request.get("routedProgram"),
                                   relay_placement=metadata.get("relayPlacement"),
                                   pre_herald="factoryCalibration" in metadata,
                                   complete_registers=all_windows and "registerFamilies" in saved_window,
                                   legacy_registers=legacy_register_report(saved_window))
    if metadata.get("windowSearch") != (window_report if all_windows else None):
        raise ValueError("archived source-window proof differs from the parsed circuit, placement or budget")
    actual = [run_bytes(run) for run in installed]
    returned = metadata.get("returnBlocks", [])
    itineraries = metadata.get("itineraryBlocks", [])
    direct = metadata.get("sourceBlocks")
    for label, indices in (("return", returned), ("itinerary", itineraries), ("source", metadata.get("sourceBlocks", []))):
        if (not isinstance(indices, list) or any(type(k) is not int or k < 0 for k in indices)
                or indices != sorted(set(indices))):
            raise ValueError(f"invalid {label} controller indices")
    if itineraries and machine.get("endpointRouting") != "joint-shuttles":
        raise ValueError("alternative joint itineraries require the joint-shuttles machine policy")
    if (direct is not None and not all_windows and metadata.get("batchOrder") not in ("late", "critical")
            and machine.get("endpointRouting") not in JOINT_POLICIES):
        raise ValueError("filtered sources require a window search or a joint shuttle machine")
    for runs in expected:
        indices = (list(range(len(runs))) if direct is None else direct) + itineraries + returned
        if any(k >= len(runs) for k in indices):
            continue
        base = [run_bytes(run) for run in runs]
        if [base[k] for k in indices] == actual:
            if batch_evidence is not None:
                batch_evidence.update(evidence)
            return
    raise ValueError("installed blocks differ from the source and machine synthesis")
