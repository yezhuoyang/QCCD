"""Propose replayable length bounds or productive cycles on signed native block joins."""
from collections import deque


def capacity_certificate(lengths, successors):
    """Supply a witness to Lean. State n is the unconstrained first block."""
    n = len(lengths)
    edges = [*successors, list(range(n))]
    limits = [0] * (n + 1)
    for _ in range(n):
        after = [max((lengths[b] + limits[b] for b in row), default=0) for row in edges]
        if after == limits:
            break
        limits = after

    def find_path(start, finish, allowed):
        # Start outside the visited set so a nonempty return to start is discoverable.
        parents = {}
        pending = deque([start])
        while pending:
            a = pending.popleft()
            for b in edges[a]:
                if b in parents or not allowed(a, b):
                    continue
                parents[b] = a
                if finish(b):
                    path = [b]
                    while parents[path[-1]] != start:
                        path.append(parents[path[-1]])
                    return path[::-1]
                if b != start:
                    pending.append(b)
        return None

    if all(lengths[b] + limits[b] <= limits[a] for a, row in enumerate(edges) for b in row):
        path = [] if not limits[n] else find_path(n, lambda b: not limits[b],
                                                 lambda a, b: lengths[b] + limits[b] == limits[a])
        if path is None:
            raise ValueError("could not reconstruct an attained native library bound")
        return dict(limits=[limits[n], *limits[:n]], path=path)

    # Some positive-length block belongs to a cycle. Its last edge re-enters that block.
    for a, count in enumerate(lengths):
        if count:
            cycle = find_path(a, lambda b: b == a, lambda _a, _b: True)
            if cycle is not None:
                return dict(path=cycle)
    raise ValueError("could not reconstruct a productive native block cycle")


def block_graph(packet):
    from .circuit import source_gates
    from .native_sequence import placements

    starts, exits, words = [], [], []
    for bank in packet["banks"]:
        if not bank:
            raise ValueError("empty native feedback table")
        run = bank[0]["circuit"]
        _, gates = source_gates(run.get("routing", run)["source"])
        words.append(gates)
        starts.append(placements(bank[0])[0])
        exits.append({placements(arm)[1] for arm in bank})
    edges = [[b for b, entry in enumerate(starts) if ends == {entry}] for ends in exits]
    return words, edges


def inspect_capacity(packet):
    from .admission import JOIN_CAPACITY, certify

    words, edges = block_graph(packet)
    witness = dict(packet, capacityCertificate=capacity_certificate(list(map(len, words)), edges))
    return witness, certify(witness, checker=JOIN_CAPACITY)
