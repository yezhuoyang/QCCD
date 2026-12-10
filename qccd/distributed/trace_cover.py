"""Link installed native blocks while retaining each wire's source order."""
from collections import Counter, defaultdict, deque
from fractions import Fraction
from heapq import heappop, heappush
from itertools import count
from math import lcm

from .admission import GATE_PRICE_COVER, TRACE_COVER, certify
from .circuit import gates_qasm
from .native_sequence import bank_terms


def source_occurrences(original, issued):
    """Map each issued gate to its occurrence in the input, preserving repeated gate order."""
    pending = defaultdict(deque)
    for i, gate in enumerate(original):
        pending[gate["name"], tuple(gate["wires"])].append(i)
    indices = []
    for gate in issued:
        queue = pending[gate["name"], tuple(gate["wires"])]
        if not queue:
            raise ValueError("issued gate has no remaining source occurrence")
        indices.append(queue.popleft())
    if len(indices) != len(original):
        raise ValueError("issued program omits source occurrences")
    return indices


def consume(gates, pending, word):
    remaining = list(pending)
    for wanted in word:
        for index, occurrence in enumerate(remaining):
            gate = gates[occurrence]
            if gate == wanted:
                remaining.pop(index)
                break
            if any(q in gate["wires"] for q in wanted["wires"]):
                return None
        else:
            return None
    return tuple(remaining)


def gate_price_cover(gates, words, costs, interfaces):
    """Try a path on which every block attains a common additive lower bound."""
    def symbol(gate):
        return gate["name"], tuple(gate["wires"])

    # Increasing any one gate's charge must leave the sum within *every*
    # installed block's price, including blocks the candidate never uses.
    occurrences = defaultdict(list)
    for k, word in enumerate(words):
        for gate, n in Counter(map(symbol, word)).items():
            occurrences[gate].append((k, n))
    slack = list(map(Fraction, costs))
    weights = {}
    for i, gate in enumerate(gates):
        key = symbol(gate)
        if key in weights:
            continue
        if key not in occurrences:
            return None
        amount = min(slack[k] / n for k, n in occurrences[key])
        weights[key] = (i, amount)
        for k, n in occurrences[key]:
            slack[k] -= n * amount

    candidates = sorted((k for k in range(len(words)) if not slack[k] and words[k]),
                        key=lambda k: -len(words[k]))

    def joinable(order):
        if not order:
            return candidates
        exits = interfaces[order[-1]][1]
        return (k for k in candidates if exits == {interfaces[k][0]})

    # Preserve the listing on a tight literal cover. A cursor also avoids
    # copying the remaining circuit for every single-gate block on this path.
    order = []
    cursor = 0
    while cursor < len(gates):
        for k in joinable(order):
            end = cursor + len(words[k])
            if words[k] == gates[cursor:end]:
                order.append(k)
                cursor = end
                break
        else:
            break
    if cursor < len(gates):
        pending = tuple(range(len(gates)))
        order = []
        while pending:
            for k in joinable(order):
                rest = consume(gates, pending, words[k])
                if rest is not None:
                    pending = rest
                    order.append(k)
                    break
            else:
                return None
    scale = lcm(*(w.denominator for _, w in weights.values()))
    rows = [[i, int(scale * w)] for i, w in weights.values() if w]
    return order, dict(scale=scale, weights=rows)


def propose(source, banks, cap, *, compact=False):
    width, gates, words, costs, interfaces = bank_terms(source, banks, cap)
    if compact:
        cover = gate_price_cover(gates, words, costs, interfaces)
        if cover is not None:
            order, prices = cover
            issued = gates_qasm(width, [gate for k in order for gate in words[k]])
            return dict(source=source, issuedSource=issued, gatePrices=prices, order=order)
    root = (tuple(range(len(gates))), None)
    visited = set()
    incoming = defaultdict(list)
    frontier = [root]
    while frontier:
        state = frontier.pop()
        if state in visited:
            continue
        visited.add(state)
        remaining, previous = state
        for k, word in enumerate(words):
            if previous is not None and interfaces[previous][1] != {interfaces[k][0]}:
                continue
            rest = consume(gates, remaining, word)
            if rest is not None:
                successor = (rest, k)
                incoming[successor].append(state)
                frontier.append(successor)
    # Work backwards from every legal completion. A zero-gate native block
    # may change the ion placement, including through a zero-cost cycle.
    values = dict.fromkeys(visited)
    choices = {}
    queue = []
    serial = count()
    for state in sorted((s for s in visited if not s[0]), key=lambda s: -1 if s[1] is None else s[1]):
        values[state] = 0
        heappush(queue, (0, next(serial), state))
    while queue:
        cost, _, state = heappop(queue)
        if cost != values[state]:
            continue
        for previous in incoming[state]:
            candidate = cost + costs[state[1]]
            if values[previous] is None or candidate < values[previous]:
                values[previous] = candidate
                choices[previous] = state
                heappush(queue, (candidate, next(serial), previous))

    states = [[dict(pending=remaining, previous=previous), bound]
              for (remaining, previous), bound in sorted(
                  values.items(), key=lambda row: (row[0][0], -1 if row[0][1] is None else row[0][1]))]
    if values[root] is None:
        return dict(source=source, states=states, order=None)
    order = []
    state = root
    while state[0]:
        state = choices[state]
        order.append(state[1])
    issued = gates_qasm(width, [gate for k in order for gate in words[k]])
    return dict(source=source, issuedSource=issued, states=states, order=order)


def check(proposal, banks, controllers, cap):
    packet = proof_input(proposal, banks, controllers, cap)
    checker = GATE_PRICE_COVER if "gatePrices" in proposal else TRACE_COVER
    return certify(packet, checker=checker), packet


def proof_input(proposal, banks, controllers, cap):
    packet = dict(proposal, banks=banks, controllers=controllers)
    if cap is not None:
        packet["bellBoundNs"] = cap
    return packet


def link(proposal, banks, cap):
    from .native_sequence import native_request

    # Preserve the native linker's canonical choice between equal-price covers
    # of the winning instruction stream. The final proof checks this exact order.
    request = native_request(proposal["issuedSource"], banks, cap)
    request["sourceOrder"] = {key: value for key, value in proposal.items()
                              if key in ("source", "states", "gatePrices")}
    return request


def matched_source_order_time(request, order, bits, histories, *, comparison=None):
    """Run the source-order cover with identical waits and readouts for matching physical requests."""
    from .native_sequence import clock_at_services, selected_rows

    def requests(program):
        counts = Counter()
        for k in program["order"]:
            block = []
            run = program["banks"][k][0]["circuit"]
            machine = run["machine"]
            channels = {(e["a"], e["b"]): e["channel"] for e in machine["links"]}
            for j, job in enumerate(run["jobs"]):
                if job["prep"] is not None:
                    wires = tuple(job["gate"]["wires"])
                    endpoints = tuple(machine["homes"][q] for q in wires)
                    gate = (job["gate"]["name"], wires, endpoints, channels[tuple(sorted(endpoints))])
                    block.append((j, (gate, counts[gate])))
                    counts[gate] += 1
            yield block

    draws = {}
    i = 0
    for block, history in zip(requests(request), histories, strict=True):
        for j, key in block:
            draws[key] = bits[i:i+3], sum(a["durationNs"] for a in history[j])
            i += 3
    baseline = dict(request if comparison is None else comparison, order=order)
    blocks = list(requests(baseline))
    if {key for block in blocks for _, key in block} != draws.keys():
        return None
    flags = "".join(draws[key][0] for block in blocks for _, key in block)
    arms = selected_rows(baseline, {"remoteCalls": len(draws)}, flags)
    return sum(clock_at_services(arm["clock"], {j: draws[key][1] for j, key in block})[1]
               for block, (_, _, arm) in zip(blocks, arms, strict=True))
