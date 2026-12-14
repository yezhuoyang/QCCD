"""Find a closed family of physical block frontiers or an uncovered source word."""
from collections import deque


def language_certificate(blocks, successors, alphabet):
    """Cursor (b + 1, k) has consumed k gates of block b. (0, 0) is the initial cursor."""
    start = (0, 0)
    frontiers = [(start,)]
    indexes = {frontiers[0]: 0}
    parents = [None]
    rows = []

    def advance(frontier, word):
        # Different prefixes can share a future exactly when their cursor and offset agree.
        trail = {(c, 0): (c, ()) for c in frontier}
        pending = deque(trail)
        reached = {}
        while pending:
            cursor, pos = state = pending.popleft()
            before, path = trail[state]
            block, used = cursor
            if pos == len(word):
                reached[cursor] = (before, path)
                continue
            if block and used < len(blocks[block - 1]):
                if blocks[block - 1][used] == word[pos]:
                    step = ((block, used + 1), pos + 1)
                    if step not in trail:
                        trail[step] = (before, path)
                        pending.append(step)
            else:
                choices = successors[block - 1] if block else range(len(blocks))
                for b in choices:
                    step = ((b + 1, 0), pos)
                    if step not in trail:
                        trail[step] = (before, path + (b,))
                        pending.append(step)
        return reached

    for i, cursors in enumerate(frontiers):
        routes = []
        for token, word in enumerate(alphabet):
            reached = advance(cursors, word)
            after = tuple(sorted(reached))
            if not any(b == 0 or used == len(blocks[b - 1]) for b, used in after):
                failure = [token]
                row = i
                while parents[row] is not None:
                    row, previous_token = parents[row]
                    failure.append(previous_token)
                return {"counterexample": failure[::-1]}
            if after not in indexes:
                indexes[after] = len(frontiers)
                frontiers.append(after)
                parents.append((i, token))
            moves = []
            for cursor in after:
                before, extra = reached[cursor]
                moves.append({"before": before, "extra": extra})
            routes.append({"target": indexes[after], "moves": moves})
        rows.append({"cursors": cursors, "routes": routes})
    return {"rows": rows}


def inspect_language(packet, alphabet, controllers=None, *, route=False, basis_width=None):
    from .admission import LIBRARY_CONTROLLER, LIBRARY_LANGUAGE, RELAY_LIBRARY, certify
    from .bridge import installed_route
    from .circuit import source_gates
    from .join_capacity import block_graph

    words, edges = block_graph(packet)
    alphabet = list(alphabet)
    if route:
        if controllers is None:
            raise ValueError("logical relay coverage requires the installed controllers")
        machine = packet["banks"][0][0]["circuit"]["machine"]
        sample = installed_route(packet["source"], machine)
        routes = [installed_route(source, machine) for source in alphabet]
        packet = dict(packet, source=sample["source"], sampleRoute=sample, fragmentRoutes=routes)
        if basis_width is not None:
            packet["basisWidth"] = basis_width
        alphabet = [r["source"] for r in routes]
    width, _ = source_gates(packet["source"])
    parsed = [source_gates(source) for source in alphabet]
    if any(n != width for n, _ in parsed):
        raise ValueError("source alphabet fragments must use the installed data width")
    proof = language_certificate(words, edges, [g for _, g in parsed])
    witness = dict(packet, alphabet=alphabet, languageCertificate=proof)
    if route:
        if "rows" in proof:
            witness["controllers"] = controllers
        return witness, certify(witness, checker=RELAY_LIBRARY)
    if controllers is not None and "rows" in proof:
        witness["controllers"] = controllers
        return witness, certify(witness, checker=LIBRARY_CONTROLLER)
    return witness, certify(witness, checker=LIBRARY_LANGUAGE)
