"""Replay the certified block boundaries on a single Studio clock."""
from html import escape
from pathlib import Path

from .admission import run_bytes
from .chain_swaps import sequence_with_swaps
from .circuit import JOINT_POLICIES, source_gates
from .whole_machine import (CHECKER, html_facts, machine_links, machine_modules, render_bundle, run_segment, shift_segment,
                            summary)
from .local_feedback import native_witness, physical_branch


def shuttle_choices(request, receipt):
    settings = request["synthesis"]
    if "sourceBlocks" not in settings:
        return []
    routing = settings["machine"].get("endpointRouting", "greedy-first")
    direct = {"joint-shuttles": "Stage search with recovery", "whole-itinerary": "Whole itinerary"}.get(routing, routing)
    strategies = [(label, source) for name, label in (("sourceBlocks", direct), ("itineraryBlocks", "Whole itinerary"),
                  ("returnBlocks", "Return to entry")) for source in settings.get(name, [])]
    rounds = [[] for _ in strategies]
    for i, k in enumerate(request["order"], 1):
        rounds[k].append(i)
    prices = receipt.get("libraryWorstNs")
    if prices is None:
        from .native_sequence import recorded_finish
        prices = [recorded_finish(rows) for rows in request["banks"]]
    return [dict(strategy=label, source=source + 1, worst=worst, rounds=used)
            for (label, source), worst, used in zip(strategies, prices, rounds, strict=True)]


def observed_factory_starts(runs, clocks):
    signals, launches = [], []
    remote = 0
    for run, clock in zip(runs, clocks, strict=True):
        ids = {}
        for i, job in enumerate(run["jobs"]):
            if job["prep"]:
                ids[i] = remote
                remote += 1
        for node, tick in zip(clock["nodes"], clock["starts"], strict=True):
            kind = node["kind"]
            if kind not in ("factory", "m1", "m2"):
                continue
            job = run["jobs"][node["job"]]
            pair = ids[node["job"]]
            if kind == "factory":
                wire_a, wire_b = job["gate"]["wires"]
                a, b = (run["machine"]["homes"][q] for q in (wire_a, wire_b))
                launches.append((tick, pair, a, b))
                value = f'herald/{pair}={int(job["negative"])} ({node["ns"]/1e6:.6f} ms)'
            else:
                value = f'{kind}/{pair}={int(job[kind])}'
            signals.append((tick + node["ns"], value))
    if not launches:
        return ""
    signals.sort()
    rows = []
    for tick, pair, a, b in sorted(launches):
        known = ", ".join(value for when, value in signals if when <= tick) or "Empty"
        rows.append(f'<tr><td>{tick/1e6:.6f} ms</td><td>{pair}</td><td>QCCD {a} ↔ QCCD {b}</td>'
                    f'<td>{known}</td></tr>')
    return ('<h2>Factory dispatch on this run</h2><p>The register shows the heralds, completed '
            'service times and gate readouts available when each request starts.</p>'
            '<div class="tw"><table><thead><tr><th>Issue time</th><th>Request</th><th>Endpoints</th>'
            '<th>Observed register</th></tr></thead><tbody>' + ''.join(rows) + '</tbody></table></div>')


def shared_shuttles(segments):
    """(start, module, moves) of every shuttle that takes more than one ion, in time order."""
    return sorted((segment["times"][m][str(ins["id"])][0], m,
                   [f'{p["ion"]} {p["from"]} → {p["to"]}' for p in ins["participants"]])
                  for segment in segments for m, prog in segment["programs"].items()
                  for ins in prog["instructions"] if len(ins.get("participants", ())) > 1)


def render_sequence(request, receipt, chosen, banks, sources, path, runs, clocks, *, archive_href=None, related_designs=(), title=None):
    from .native_sequence import issued_source
    from .trace_cover import source_occurrences
    first = request["banks"][0][0]["circuit"]
    native, rows = {}, []
    joins = {}
    elapsed = job_offset = 0
    online = receipt.get("onlinePrefetch")
    prefetch = online or receipt.get("prefetch")
    parts = machine_modules(first["machine"])
    links = machine_links(first["machine"])
    segments, blocks, begin = [], [], 0
    for (k, index, case), run, clock in zip(chosen, runs, clocks, strict=True):
        if (k, index) not in native:
            bank = banks[k]
            targets, _, _, prepared, fresh, _ = physical_branch(
                bank, case["circuit"], native_witness(bank), schedule_heat=True, calibration_sources=sources)
            if run_bytes(fresh) != run_bytes(case):
                raise ValueError("animated controller differs from the certified native program")
            native[k, index] = targets, prepared
        starts = clock["starts"] if prefetch else [begin + t for t in clock["starts"]]
        blocks.append((run, *native[k, index], clock["nodes"], starts))
        begin = max([begin, *(t + n["ns"] for t, n in zip(starts, clock["nodes"], strict=True))])
    # Blocks that overlap keep the clock Lean checked, and the page says which of their moves still need a swap.
    swaps, certified = 0, begin
    if not prefetch and blocks:
        blocks, swaps = sequence_with_swaps(blocks, [[ep["hardware"] for ep in case["endpoints"]] for _, _, case in chosen])
    for number, ((k, _, _), (run, targets, prepared, nodes, starts)) in enumerate(zip(chosen, blocks, strict=True), 1):
        start = min(starts, default=elapsed) if prefetch else elapsed
        segment = shift_segment(run_segment(run, targets, prepared, nodes, starts), 0, job_offset)
        segments.append(segment)
        part = summary(dict(modules=parts, segments=[segment], links=links))
        duration = max((t + n["ns"] - start for t, n in zip(starts, nodes, strict=True)), default=0)
        if number > 1 and "coverSearch" in request:
            boundary = tuple((m["id"], tuple(m["initial"].items())) for m in part["modules"])
            joins.setdefault(boundary, []).append(f"{number-1} → {number}")
        calls = [j for j in run["jobs"] if j["prep"]]
        outputs = " ".join("".join(str(int(j[key])) for key in ("negative", "m1", "m2")) for j in calls)
        rows.append(f"<tr><td>{number}</td><td>{k+1}</td><td>{outputs}</td><td>{start/1e6:.6f} ms</td>"
                    f"<td>{(start+duration)/1e6:.6f} ms</td></tr>")
        elapsed = max(elapsed, start + duration)
        job_offset += len(run["jobs"])
    whole = summary(dict(modules=parts, segments=segments, links=links))
    hardware = [f'{escape(m["architecture"])} ({len(set(m["factoryLanes"]))} '
                f'{"lane" if len(set(m["factoryLanes"])) == 1 else "lanes"})' for m in whole["modules"]]
    modules = len(whole["modules"])
    if title is None:
        title = f'Circuit on {modules} {"QCCD" if modules == 1 else "QCCDs"}'
    replay = receipt["replay"]
    if not receipt["blocks"]:
        explanation = "The input circuit has no gates. All data ions stay at their initial sites."
    elif not receipt["remoteCalls"]:
        explanation = "Play the local gates and select an ion to inspect its instructions."
    elif prefetch:
        explanation = ("Play the signed controller path on one clock. Select a factory ion to inspect its "
                       "preparation while another module is still running the previous controller.")
    else:
        gates = "remote CNOT" if receipt["remoteCalls"] == 1 else "remote CNOTs"
        explanation = (f'Play {receipt["remoteCalls"]} {gates}. Each block begins once the preceding block '
                       'finishes. Select an ion to inspect its factory attempt, shuttle, or gate.')
    intro = f"<h1>{escape(title)}</h1><p>{explanation}</p>"
    intro += "<p>" + " · ".join(f"QCCD {i} · {name}" for i, name in enumerate(hardware)) + "</p>"
    if related_designs:
        alternatives = [f'<a href="{escape(href, quote=True)}">{escape(label)}</a>' for label, href in related_designs]
        intro += "<p>Play the same circuit on " + ", ".join(alternatives) + ".</p>"
    if prefetch:
        if elapsed != prefetch["elapsedNs"]:
            raise ValueError("animated time differs from the checked cross-block clock")
        intro += (f'<p>Cross-block playback finishes in {elapsed/1e6:.6f} ms. The serial program takes '
                  f'{prefetch["serialNs"]/1e6:.6f} ms for the same outcomes and preparation durations. '
                  f'{prefetch["earlyFactoryStarts"]} preparations begin before the preceding blocks finish. ')
        if online:
            intro += (f'The dispatcher uses completed heralds and readouts. Lean checked all {online["paths"]} '
                      f'signed paths for services of at least {online["minimumNs"]/1e6:g} ms.</p>')
        else:
            intro += 'This clock uses the service durations of the recorded path.</p>'
    if receipt["remoteCalls"] and "factorySeed" in replay:
        intro += (f'<p>Factory seed {replay["factorySeed"]} generated the herald attempts and readouts shown here. '
                  f'The last operation finishes at {elapsed/1e6:.6f} ms.</p>')
    if swaps:
        intro += (f'<p>Physical swaps inside the traps move the finish from {certified/1e6:.6f} to {elapsed/1e6:.6f} ms. '
                  'The completion times Lean proved below are for the certified program, without the swaps.</p>')
    details = ('<h2>Block execution</h2><div class="tw"><table><thead><tr><th>Block</th><th>Library entry</th>'
               '<th>Herald, m1, m2 per pair</th><th>Start</th><th>Finish</th></tr></thead><tbody>'
               + ''.join(rows) + '</tbody></table></div>'
               f'<p>Lean checked {receipt["checkedPrograms"]} native programs. Their composition covers '
               f'{receipt["signedBranches"]:,} signed outcomes for arbitrary finite Bell preparation times. '
               'Later blocks may encounter different waits after different readouts. The selected branches have process fidelity '
               f'{receipt["replay"]["processFidelity"]:.10f} in a reference-entangled simulation. The quantum proof assumes '
               'ideal calibrated operations.</p>')
    if "sourceOrder" in request:
        if "routedProgram" in request:
            details += ('<details><summary>Relay operations before scheduling</summary>'
                        f'<pre>{escape(request["routedProgram"]["source"])}</pre></details>')
        details += ('<h2>Independent source gates</h2><p>The compiler preserved the order on each wire '
                    'and matched independent gates to the installed blocks. Lean checked the selected '
                    'native channel against the original circuit.</p><details><summary>Issued gate order</summary>'
                    f'<pre>{escape(issued_source(request))}</pre></details>')
        proof = receipt["sourceOrder"]
        baseline = proof["sourceOrderCover"]
        if baseline["order"] is None:
            details += '<p>The installed library has no cover that follows the original listing gate by gate.</p>'
        else:
            details += (f'<p>The minimum sum of native block times is {baseline["cost"]/1e6:.3f} ms in '
                        f'source order and {proof["costNs"]/1e6:.3f} ms when independent gates can move.</p>')
        if "gatePrices" in request["sourceOrder"]:
            _, gates = source_gates(request["sourceOrder"]["source"])
            prices = request["sourceOrder"]["gatePrices"]
            # The proof uses the first matching charge for a gate.
            effective = {}
            for i, value in prices["weights"]:
                g = gates[i]
                wires = ", ".join(f"q[{q}]" for q in g["wires"])
                effective.setdefault(f'{g["name"]} {wires}', value)
            charges = []
            for gate, value in effective.items():
                charge = f"{value:,}" if prices["scale"] == 1 else f"{value:,}/{prices['scale']}"
                charges.append(f'<tr><td>{escape(gate)}</td><td>{charge} ns</td></tr>')
            details += ('<details><summary>Why this gate order is optimal</summary>'
                        '<p>Each occurrence of a gate contributes the charge shown below. Other gates contribute '
                        'zero. Lean checks that the charges in every installed block fit within its time bound. '
                        'Adding the charges for the original circuit gives a lower bound on every legal order. '
                        'The selected program attains that bound.</p><table><thead><tr><th>Gate</th>'
                        '<th>Charge per occurrence</th></tr></thead><tbody>' + ''.join(charges) +
                        '</tbody></table></details>')
        if "matchedSourceOrderNs" in replay:
            details += (f'<p>Using the same preparation times and readouts for each remote gate, the source-order '
                        f'program finishes at {replay["matchedSourceOrderNs"]/1e6:.6f} ms. '
                        f'The program shown finishes at {replay["elapsedNs"]/1e6:.6f} ms'
                        f'{", both without swaps" if swaps else ""}.</p>')
    if online:
        details += observed_factory_starts(runs, clocks)
    if dispatch := receipt.get("blockDispatch"):
        details += (f'<h2>Independent Bell requests</h2><p>The dispatcher uses the herald signs, '
                    f'completed service times and gate readouts available at each tick. '
                    f'Lean checks {dispatch["installedArms"]} signed native programs and composes '
                    'them at each block boundary. Within a block, a ready link can issue gates '
                    'while a different link continues preparing its pair.</p>')
        details += observed_factory_starts(runs, [dict(c, starts=t) for c, t in zip(
            clocks, dispatch["starts"], strict=True)])
        if cost := dispatch.get("arbitration"):
            details += (f'<h2>Could another lock order finish earlier?</h2><p>The recorded run finishes in '
                        f'{dispatch["elapsedNs"]/1e6:.6f} ms. Lean proves that every schedule with the same '
                        'native operations, dependencies, service times and block boundaries takes at least '
                        f'{cost["lowerNs"]/1e6:.6f} ms, even if it changes which operation uses a shared site first.</p>')
            if cost["everyHistoryOptimal"]:
                details += (f'<p>All {cost["tightArms"]} signed programs attain the bound for every combination '
                            'of finite Bell preparation times. This dispatcher therefore attains the earliest '
                            'finish for every signed history on this installation.</p>')
    if "libraryChoice" in receipt:
        choice = receipt["libraryChoice"]
        rows = []
        for r in choice["programs"]:
            result = (f'<td colspan="2">{escape(r["unavailable"])}</td>' if "unavailable" in r else
                      f'<td>{r["remoteCalls"]}</td><td>{r["worstNs"] / 1e6:.3f} ms</td>')
            rows.append(f'<tr><th scope="row">{r["index"] + 1}'
                        f'{" (selected)" if r["index"] == choice["selected"] else ""}</th>'
                        f'<td>{r["installedWires"]}</td><td>{r["physicalQubits"]}</td>{result}</tr>')
        choices = "".join(rows)
        details += (f'<h2>Hardware selection</h2><p>The compiler compared all candidates for this input at a '
                    f'{choice["bellBoundNs"] / 1e6:g} ms bound per Bell pair. The replay checks which machines '
                    'can issue the circuit and matches the least-cost program to the machine shown above.</p>'
                    '<div class="tw"><table><thead><tr><th>Candidate</th><th>Resident wires</th><th>Physical ions</th>'
                    '<th>Bell pairs</th><th>Worst finish</th></tr></thead><tbody>' + choices + '</tbody></table></div>')
        if "thermalLibraries" in choice:
            checked = choice["thermalLibraries"][choice["selected"]]
            details += (f'<p>For the selected machine, Lean checks the gate-entry heat budgets of '
                        f'{len(checked["ions"])} ions across {checked["signedPrograms"]} signed native programs. '
                        'The selected block order also passes with arbitrary finite Bell waits.</p>')
    if "relayConsumption" in receipt:
        proof = receipt["relayConsumption"]
        if sorted(pair["job"] for pair in whole["pairs"]) != proof["nativeRequestJobs"]:
            raise ValueError("animated factory jobs differ from the certified native requests")
        pairs = proof["scheduledPairs"]
        job_ids = ", ".join(str(j) for j in proof["nativeRequestJobs"]) or "none"
        rows = ''.join(f'<tr><td>{i+1}</td><td>{" → ".join(f"q{wire}" for wire in path)}</td>'
                       f'<td>{cost}</td></tr>' for i,(path,cost) in enumerate(
                           zip(proof["wirePaths"], proof["gateLowerBounds"], strict=True)))
        details += ('<details><summary>Inspect Bell requests and relay paths</summary>'
                    f'<p>All signed native paths consume {pairs} accepted pairs. '
                    f'The lower bound over all data placements is {proof["allHomes"]["lowerBound"]}. '
                    f'Issued job indices served by the factory (numbered from zero) are {job_ids}.</p>'
                    '<div class="tw"><table><thead><tr><th>Source CNOT</th><th>Wire path</th>'
                    f'<th>Pair lower bound at these homes</th></tr></thead><tbody>{rows}</tbody></table></div></details>')
    if "coverSearch" in request:
        search = request["coverSearch"]
        details += (f'<p>Lean searched {search["blocks"]} installed blocks for a minimum-cost cover of '
                    f'{search["gates"]} source operations. A block can follow another only when all signed '
                    'exits put the ions at its starting traps. The search also considers blocks that only '
                    'move ions between gates.</p>')
        if joins:
            join_rows = []
            for boundary, occurrences in joins.items():
                for owner, placement in boundary:
                    ions = ", ".join(f'{escape(ion)} at {escape(site)}' for ion, site in placement)
                    join_rows.append(f'<tr><td>{", ".join(occurrences)}</td><td>{escape(owner)}</td>'
                                     f'<td>{ions or "—"}</td></tr>')
            details += ('<details><summary>Inspect ion placements between blocks</summary>'
                        '<p>Each row gives the native ion addresses at the start of the next block. '
                        'Lean checks that every signed exit of the previous block reaches those traps.</p>'
                        '<div class="tw"><table><thead><tr><th>Block transition</th><th>QCCD</th>'
                        '<th>Ion and trap</th></tr></thead><tbody>' + ''.join(join_rows)
                        + '</tbody></table></div></details>')
    if "bellBoundNs" in receipt and not receipt["remoteCalls"]:
        details += (f'<h2>Completion time</h2><p>The native program finishes in '
                    f'{receipt["worstBlockSumNs"]/1e6:.6f} ms. All gates run locally and the '
                    'program requests zero Bell pairs.</p>')
    elif "bellBoundNs" in receipt:
        outside = replay["requestsAboveBound"]
        details += (f'<h2>Bell preparation and completion time</h2><p>The compiler assumes each pair takes at most '
                    f'{receipt["bellBoundNs"]/1e6:g} ms to prepare. Across all signed outcomes and service times '
                    f'within that limit, the verified worst completion time is {receipt["worstBlockSumNs"]/1e6:.6f} ms. '
                    f'The longest preparation in this playback took {replay["maxBellServiceNs"]/1e6:.6f} ms. ')
        details += (f'{outside} requests exceeded the limit, so the time guarantee does not apply to this playback.</p>'
                    if outside else 'Every preparation in this playback met the limit.</p>')
    if "exhaustiveSimulation" in receipt:
        study = receipt["exhaustiveSimulation"]
        details += (f'<h2>Statevector replay for all outcomes</h2><p>The simulator ran all {study["branches"]:,} '
                    f'signed outcomes on reference-entangled inputs using the archived Bell service times. '
                    f'The minimum process fidelity was {study["minimumProcessFidelity"]:.12f}.</p>')
        if "crossBlock" in study:
            cross = study["crossBlock"]
            details += (f'<p>Lean checked a cross-block clock for all {cross["checked"]} signed paths. '
                        f'A preparation started early on {cross["pathsWithEarlyPreparation"]} paths. '
                        f'The time saved ranged from {cross["minimumSavedNs"]/1e6:.6f} to '
                        f'{cross["maximumSavedNs"]/1e6:.6f} ms.</p>')
    if "synthesis" in request:
        spans = []
        first_gate = 1
        for k in request["order"]:
            block = request["banks"][k][0]["circuit"]
            count = len(source_gates(block.get("routing", {}).get("source", block["source"]))[1])
            spans.append(f"{first_gate}–{first_gate+count-1} (entry {k+1})")
            first_gate += count
        entries = len(request["banks"])
        entry_label = "controller entry" if entries == 1 else "controller entries"
        binding = receipt["machineBinding"]
        details += (f'<h2>Compilation from the machine design</h2><p>Lean checked all {binding["arms"]} native entries '
                    'against the requested machine and data placement. The compiler generated '
                    f'{entries} reusable {entry_label} from the input circuit and machine. '
                    f'It considered blocks with up to {request["synthesis"]["blockLimit"]} signed outcomes each. ')
        gate_stream = ("issued gate order" if "sourceOrder" in request else
                       "routed circuit" if "routedProgram" in request else "expanded circuit")
        details += ('The selected blocks cover gates ' + ', '.join(spans) + f' in the {gate_stream}.</p>' if spans
                    else 'The source has no gates to execute.</p>')
        if request["synthesis"].get("parallelBatches"):
            original = source_gates(request["sourceOrder"]["source"])[1]
            indices = iter(source_occurrences(original, source_gates(issued_source(request))[1]))
            rows = []
            for i, k in enumerate(request["order"], 1):
                run = request["banks"][k][0]["circuit"]
                word = source_gates(run.get("routing", run)["source"])[1]
                occurrences = [str(next(indices) + 1) for _ in word]
                calls = sum(j["prep"] is not None for j in run["jobs"])
                rows.append(f'<tr><td>{i}</td><td>{", ".join(occurrences)}</td><td>{calls}</td></tr>')
            stream_name = "relay lowering" if "routedProgram" in request else "original expanded circuit"
            if proof := receipt.get("batchWindows"):
                ends = [[] for _ in proof["roundCalls"]]
                for first, stop in proof["windows"]:
                    ends[first].append(str(stop))
                proposals = []
                for i, (ids, count, stops) in enumerate(zip(receipt["proposedRounds"], proof["roundCalls"],
                                                             ends, strict=True), 1):
                    numbers = ", ".join(str(k + 1) for k in ids)
                    proposals.append(f'<tr><td>{i}</td><td>{numbers}</td><td>{count}</td>'
                                     f'<td>{", ".join(stops) or "None"}</td></tr>')
                if "bellDepth" in proof:
                    policy = request["synthesis"].get("batchOrder", "early")
                    priority_text = {"early": "forward in source order", "late": "backward from the end of the circuit",
                                     "critical": "by prioritizing the longest remaining chain of remote gates"}
                    scheduling = (f'{priority_text[policy]}. '
                                  f'The proposal uses {proof["proposedBellLayers"]} remote-gate layers. '
                                  f'Wire dependencies alone require {proof["bellDepth"]}. '
                                  'The channel, factory and feedback capacities give a separate lower bound '
                                  f'of {proof["resourceLowerBound"]}')
                    if proof["minimumLayersAttained"]:
                        scheduling += '. The proposed layer count attains the combined lower bound'
                else:
                    scheduling = 'backward from the end of the circuit'
                search = ('Forward batching offers each round as a separate native block.'
                          if request["synthesis"].get("batchOrder", "early") == "early"
                          else 'The native linker priced the executable blocks.')
                details += (f'<p>The compiler scheduled {len(proof["roundCalls"])} rounds {scheduling}. '
                            'Lean checked their gate dependencies and enumerated all '
                            f'{len(proof["windows"])} consecutive ranges of whole rounds within the '
                            f'signed-program budget. {search}</p>'
                            '<details><summary>Inspect the proposed rounds</summary>'
                            f'<p>Gate numbers refer to the {stream_name}. The last column lists the '
                            'rounds where a candidate block starting on this row can end.</p>'
                            '<table><thead><tr><th>Start round</th><th>Gate numbers</th><th>Bell requests</th>'
                            '<th>Possible last rounds</th></tr></thead><tbody>' + ''.join(proposals) +
                            '</tbody></table></details>')
                if "resourceUsage" in proof:
                    resources = []
                    for axis in proof["resourceUsage"]:
                        capacity = str(axis["capacity"])
                        if axis.get("issueCapacity", axis["capacity"]) != axis["capacity"]:
                            capacity = f'{axis["issueCapacity"]} selected / {capacity} possible'
                        resources.append(f'<tr><th scope="row">{escape(axis["resource"])}</th><td>{capacity}</td>'
                                         f'<td>{axis["requests"]}</td><td>{axis["minimumRounds"]}</td></tr>')
                    explanation = ('Factory capacity accounts for the routes through storage to the gate, '
                                   'resident-ion seats and reserved ports. When a different allocation could '
                                   'expose more lanes, the minimum-round bound uses that larger capacity.'
                                   if "portAllocations" in proof else
                                   'A factory row counts distinct installed lanes available under the port reservation.')
                    details += ('<details><summary>Inspect factory and channel capacities</summary>'
                                f'<p>{explanation}</p>'
                                '<table><thead><tr><th>Resource</th><th>Requests per round</th>'
                                '<th>Requests in circuit</th><th>Minimum rounds</th></tr></thead>'
                                f'<tbody>{"".join(resources)}</tbody></table></details>')
                    assignments = sorted((row["round"], row["gate"], axis["resource"], row["slot"], row["lane"])
                                         for axis in proof["resourceUsage"] for row in axis.get("portAssignments", []))
                    if assignments:
                        entries = ''.join(f'<tr><td>{r + 1}</td><td>{g + 1}</td><td>{escape(resource)}</td>'
                                          f'<td>{slot}</td><td>{lane}</td></tr>'
                                          for r, g, resource, slot, lane in assignments)
                        details += ('<details><summary>Inspect Bell ports by round</summary>'
                                    f'<p>Each proposed remote gate in the {stream_name} has one port at each end. '
                                    'The native linker can choose a different port when it builds the final blocks.</p>'
                                    '<table><thead><tr><th>Round</th><th>Gate</th><th>Factory</th>'
                                    f'<th>Port</th><th>Lane</th></tr></thead><tbody>{entries}</tbody></table></details>')
            details += ('<details><summary>How the machine compiler grouped the input</summary>'
                        '<p>The compiler synthesized these blocks from the input QASM and the machine. '
                        f'The indices count gates in the {stream_name}, starting at one.</p>'
                        '<table><thead><tr><th>Native block</th><th>Gate indices in execution order</th>'
                        '<th>Bell requests</th></tr></thead><tbody>' + ''.join(rows) + '</tbody></table></details>')
        if window_search := request["synthesis"].get("windowSearch"):
            details += (f'<p>Lean enumerated all {window_search["intervals"]} nonempty source intervals '
                        f'within the {request["synthesis"].get("windowLimit", request["synthesis"]["blockLimit"])}'
                        '-program budget on this placement.</p>')
            if families := window_search.get("registerFamilies"):
                register_rows = []
                has_members = all("members" in group for group in families)
                for group in families:
                    homes = ", ".join(map(str, group["homes"]))
                    for i, reservation in enumerate(group["reservations"]):
                        ports = ", ".join(f"QCCD {m} P{p}" for m, p in reservation) or "None"
                        count = f'<td>{len(group["members"][i])}</td>' if has_members else ''
                        register_rows.append(f"<tr><td>{homes}</td><td>{ports}</td>{count}</tr>")
                details += ('<h2>Factory ports across block boundaries</h2><p>Each row lists the ports used '
                            'by a complete partition of this circuit into the checked source programs. '
                            'Repeated deliveries can use the same port.</p><div class="tw"><table><thead><tr>'
                            '<th>Data homes</th><th>Ports used</th>'
                            + ('<th>Blocks on complete partitions</th>' if has_members else '')
                            + '</tr></thead><tbody>'
                            + "".join(register_rows) + "</tbody></table></div>")
        choices = shuttle_choices(request, receipt)
        if choices:
            strategy_rows = []
            timing = "Worst block time" if "bellBoundNs" in receipt else "Latest archived finish"
            window_labels = {}
            if window_search:
                _, stream = source_gates(request.get("routedProgram", request)["source"])
                for rows, choice in zip(request["banks"], choices, strict=True):
                    key = choice["source"]
                    if key in window_labels:
                        continue
                    circuit = rows[0]["circuit"]
                    _, word = source_gates(circuit.get("routing", circuit)["source"])
                    matches = [str(i + 1) if len(word) == 1 else f"{i+1}–{i+len(word)}"
                               for i in range(len(stream) - len(word) + 1) if stream[i:i+len(word)] == word]
                    window_labels[key] = ", ".join(matches) if matches else "Calibration only"
            for i, choice in enumerate(choices, 1):
                rounds = ", ".join(map(str, choice["rounds"])) or "—"
                window = window_labels.get(choice["source"], choice["source"])
                strategy_rows.append(f'<tr><td>{i}</td><td>{window}</td><td>{choice["strategy"]}</td>'
                                     f'<td>{choice["worst"]/1e6:.3f} ms</td><td>{rounds}</td></tr>')
            label = "Matching source gates" if window_search else "Source window"
            details += ('<h2>Shuttle choices</h2><p>The compiler prices each controller on the native clock. '
                        'A block can follow an entry only when every possible detector outcome leaves the ions '
                        'at the traps required by that block.</p><div class="tw"><table><thead><tr><th>Entry</th>'
                        f'<th>{label}</th><th>Routing strategy</th><th>{timing}</th>'
                        '<th>Used in blocks</th></tr></thead><tbody>' + ''.join(strategy_rows) + '</tbody></table></div>')
        if "registerReturn" in receipt:
            proof = receipt["registerReturn"]
            first_return = entries - proof["blocks"]
            selected = [str(i) for i, k in enumerate(request["order"], 1) if k >= first_return]
            return_text = (f'In blocks {", ".join(selected)}, resident ions shuttle back to their entry traps. '
                           if selected else 'The selected schedule uses the open itineraries. ')
            details += ('<h2>Return shuttles</h2><p>' + return_text +
                        f'Lean checked all {proof["signedPrograms"]} signed programs in the return controllers. '
                        'Pause at a block boundary and select a resident ion to inspect its path.</p>')
            if request["synthesis"]["machine"].get("endpointRouting") in JOINT_POLICIES:
                packets = shared_shuttles(segments)
                details += ('<p>The return controller minimizes simultaneous shuttle events over the whole '
                            'delivery itinerary, including the last pulse or readout at the entry traps.</p>')
                if packets:
                    details += ('<p>Ions that shuttle together in this playback: ' +
                                '; '.join(f'{a/1e6:.3f} ms on QCCD {escape(m)}, ' + ' and '.join(map(escape, moves))
                                          for a, m, moves in packets) + '.</p>')
        if "routedProgram" in request:
            routing = receipt["sourceRouting"]
            relays = routing["addedRelayIons"]
            details += (f'<p>The {routing["sourceGates"]} input operations become {routing["loweredGates"]} '
                        f'routed operations using {relays} additional relay {"ion" if relays == 1 else "ions"}. '
                        'The archive includes both circuits. Lean verifies the native sequence against the input '
                        'and checks that relay ions recover their incoming quantum state.</p>')
        if "windowLimit" in request["synthesis"]:
            details += (f'<p>A larger block needed a detector result before it arrived. The installed library '
                        f'uses windows of up to {request["synthesis"]["windowLimit"]} signed outcomes.</p>')
    if "peakBellPairs" in replay and receipt["remoteCalls"] and not prefetch:
        details += (f'<p>The peak number of Bell pairs in preparation was {replay["peakBellPairs"]}. '
                    f'Preparation overlapped native gates for {replay["factoryPulseOverlapNs"]/1e6:.6f} ms.</p>')
    if "installedPorts" in receipt:
        port_rows = []
        for module, allocation in zip(whole["modules"], receipt["installedPorts"]["portAllocations"], strict=True):
            slots = allocation.get("reservedSlots", [])
            ports = ", ".join(f'{escape(module["ports"][s])} (lane {module["factoryLanes"][s]})' for s in slots)
            residents = ", ".join(f'q{q} at {escape(module["initial"][f"q{i}"])}'
                                  for i, q in enumerate(module["homes"]))
            port_rows.append(f'<tr><td>{module["id"]}</td><td>{residents or "—"}</td><td>{ports or "—"}</td>'
                             f'<td>{allocation["maximumLanes"]}</td></tr>')
        details += ('<h2>Factory ports and starting traps</h2><p>Lean checks each Bell request against the '
                    'reserved ports and their shuttle paths to storage and the gate. The last column gives the '
                    'largest number of independent lanes that fit while preserving the reservations and data seats.</p>'
                    '<div class="tw"><table><thead><tr><th>QCCD</th><th>Data ions</th><th>Reserved outputs</th>'
                    '<th>Maximum usable lanes</th></tr></thead><tbody>' + ''.join(port_rows) + '</tbody></table></div>')
    heat_rows = []
    for number, block in enumerate(receipt.get("prefetchHeat", receipt["heatReplay"]), 1):
        for ion in block:
            scale = ion["scale"]
            peak = ion["peakGateEntry"]
            gate = "—" if peak is None else f'{peak/scale:.5f}'
            heat_rows.append(f'<tr><td>{number}</td><td>{ion["module"]}</td><td>q{ion["ion"]}</td>'
                             f'<td>{ion["entry"]/scale:.5f}</td><td>{gate}</td>'
                             f'<td>{ion["budget"]/scale:.5f}</td><td>{ion["exit"]/scale:.5f}</td></tr>')
    heat_note = ('The shared-clock simulation checks the heat of each ion at every native two-ion gate. '
                 'It carries heat from each module’s last instruction across block boundaries.' if prefetch else
                 'Lean verifies the heat budget at every native two-ion gate for every signed outcome and any '
                 'finite Bell preparation times under the declared heating and cooling model. '
                 'Ions keep heating until the last module finishes each block.')
    details += (f'<h2>Ion heat across blocks</h2><p>{heat_note}</p>'
                '<details><summary>Inspect the heat on this playback</summary><p>All values are in motional quanta. '
                'Each exit value becomes the entry value in the next block. A dash means the ion took part '
                'in no two-ion gate during that block.</p><div class="tw"><table><thead><tr><th>Block</th>'
                '<th>QCCD</th><th>Ion</th><th>Entry</th><th>Highest gate entry</th><th>Gate budget</th>'
                '<th>Exit</th></tr></thead><tbody>' + ''.join(heat_rows) + '</tbody></table></div></details>')
    if archive_href:
        archive_name = Path(archive_href).name
        option = (f'--factory-seed {replay["factorySeed"]}' if "factorySeed" in replay
                  else f'--outcomes {escape(replay["outcomes"])}')
        if online:
            option += f' --online-prefetch {online["minimumNs"]} --online-branch-limit {online["paths"]}'
        elif receipt.get("blockDispatch"):
            option += f' --online-blocks --online-branch-limit {max(map(len, request["banks"]))}'
            if cost := receipt["blockDispatch"].get("arbitration"):
                option += f' --arbitration-splits {cost["maxSplitsUsed"]}'
        elif prefetch:
            option += " --prefetch"
        details += ('<h2>Reproduce this design</h2>'
                    f'<p><a href="{escape(archive_href, quote=True)}" download>Download the circuit, installed '
                    'controllers, native schedules and Lean receipt</a>.</p>'
                    f'<pre><code>python -m qccd.distributed check-native-sequence {escape(archive_name)} '
                    f'{option} --design replay.html</code></pre>'
                    '<p>Change the factory seed to replay another set of physical attempts on this machine.</p>')
        if "synthesis" in request:
            opts = request["synthesis"]
            bound = f' --bell-bound-ns {request["bellBoundNs"]}' if "bellBoundNs" in request else ""
            unit = ' --repeat-unit' if opts.get("repeatUnit") else ' --all-windows' if opts.get("allWindows") else ''
            if opts.get("parallelBatches"):
                unit = f' --batch-order {opts.get("batchOrder", "early")}'
            repair = ((opts.get("allWindows") or opts["machine"].get("endpointRouting") in JOINT_POLICIES)
                      and "sourceBlocks" not in opts and "itineraryBlocks" not in opts)
            search = " --shuttle-search repair" if repair else ""
            calibration = (" --pre-herald" if opts.get("factoryCalibration") == "mean-service" else "")
            from .circuit_clock import relay_record

            placement = (f'--machine inputs/input-machine.json --relay-run inputs/{relay_record(opts["relayPlacement"])[1]}'
                         if "relayPlacement" in opts else "--machine inputs/machine.json")
            details += ('<p>To compile from the source circuit and an editable physical machine, extract the archive '
                        'and run the following commands.</p>'
                        f'<pre><code>python -m zipfile -e {escape(archive_name)} inputs\n'
                        f'python -m qccd.distributed compile-native-sequence inputs/input.qasm {placement} '
                        f'--block-limit {opts["blockLimit"]} --seed {opts["seed"]}{bound}{unit}{search}{calibration} --out compiled.zip\n'
                        f'python -m qccd.distributed check-native-sequence compiled.zip {option} '
                        '--design replay.html</code></pre>')
    facts = html_facts(intro.split("</h1>", 1)[-1] + details)
    reproduce = {"href": archive_href, "name": Path(archive_href).name} if archive_href else None
    return render_bundle(dict(modules=parts, segments=segments, links=links, blocks=len(blocks)), path, title=title, lede=explanation,
                         facts=facts, index="../../" if archive_href else None, reproduce=reproduce,
                         check=CHECKER if archive_href else None)
