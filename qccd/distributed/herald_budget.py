"""Allocate bounded factory attempts across the actual optical links of a routed run."""
from collections import Counter
from fractions import Fraction

from .circuit import natural


def allocations(run, links, budget, bank_limit):
    if not natural(budget):
        raise ValueError("the total factory attempt budget must be a nonnegative integer")
    homes = run["machine"]["homes"]
    requests = [[i, sorted(homes[q] for q in job["gate"]["wires"])]
                for i, job in enumerate(run["jobs"]) if job["prep"] is not None]
    counts = Counter(tuple(edge) for _, edge in requests)
    edges = [(link["a"], link["b"]) for link in links]
    if set(edges) != set(counts) or len(set(edges)) != len(edges):
        raise ValueError("each used optical link needs exactly one profile")
    profiles = []
    gains = []
    for edge, link in zip(edges, links, strict=True):
        limit = link["attempts"]
        if not natural(limit) or limit > bank_limit:
            raise ValueError("retry allocation exceeds the compiled native bank")
        raw = link["goodFractions"]
        if (len(raw) != 2 or any(len(pair) != 2 or not all(map(natural, pair)) or
                                 pair[1] == 0 or pair[0] > pair[1] for pair in raw)):
            raise ValueError("two raw-pair fractions in [0,1] are required")
        control, target = (Fraction(*pair) for pair in raw)
        p = control*target/2
        calls = counts[edge]
        profiles.append({"calls": calls, "cap": limit, "goodFractions": raw})
        gains.append([(1-(1-p)**k)**calls for k in range(limit+1)])

    # Unspendable attempts cannot affect the feasible set. A table entry is the best
    # probability for the remaining links at that remaining worst-case budget.
    usable = min(budget, sum(p["calls"]*p["cap"] for p in profiles))
    rows = [[Fraction(1)]*(usable+1)]
    decisions = []
    for profile, factors in reversed(list(zip(profiles, gains, strict=True))):
        calls = profile["calls"]
        scores, choices = [], []
        for left in range(usable+1):
            values = [factors[k]*rows[-1][left-k*calls]
                      for k in range(min(profile["cap"], left//calls)+1)]
            best = max(values)
            scores.append(best)
            choices.append(values.index(best))
        rows.append(scores)
        decisions.append(choices)
    left = usable
    selected = []
    for profile, choices in zip(profiles, reversed(decisions), strict=True):
        k = choices[left]
        selected.append(k)
        left -= k*profile["calls"]
    witness = {"budget": usable, "profiles": profiles, "allocation": selected,
               "rows": [[list(v.as_integer_ratio()) for v in row] for row in reversed(rows)]}
    return requests, [dict(link, attempts=k) for link, k in zip(links, selected, strict=True)], witness
