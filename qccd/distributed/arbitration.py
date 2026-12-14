"""Search for lower bounds over all orders of contending native operations."""
from collections import defaultdict
from dataclasses import dataclass
from heapq import heapify, heappop, heappush


@dataclass(frozen=True)
class CriticalPath:
    fixed: int = 0
    jobs: tuple[int, ...] = ()
    nodes: tuple[int, ...] = ()

    def extend(self, i, node):
        if node["kind"] == "factory":
            return CriticalPath(self.fixed, self.jobs + (node["job"],), self.nodes + (i,))
        return CriticalPath(self.fixed + node["ns"], self.jobs, self.nodes + (i,))

    def covers(self, other):
        if self.fixed < other.fixed or len(self.jobs) < len(other.jobs):
            return False
        remaining = iter(self.jobs)
        return all(j in remaining for j in other.jobs)


def frontier(paths):
    maximal = []
    for path in paths:
        if any(p.covers(path) for p in maximal):
            continue
        maximal = [p for p in maximal if not path.covers(p)]
        maximal.append(path)
    return maximal


def longest_paths(nodes, parents):
    successors = [[] for _ in nodes]
    need = [len(ps) for ps in parents]
    for i, ps in enumerate(parents):
        for p in ps:
            successors[p].append(i)
    ready = [i for i, count in enumerate(need) if count == 0]
    heapify(ready)
    starts, finishes = [None]*len(nodes), [None]*len(nodes)
    ancestors = [0]*len(nodes)
    while ready:
        i = heappop(ready)
        ps = sorted(parents[i])
        starts[i] = frontier(p for j in ps for p in finishes[j]) if ps else [CriticalPath()]
        finishes[i] = [p.extend(i, nodes[i]) for p in starts[i]]
        for j in ps:
            ancestors[i] |= ancestors[j] | (1 << j)
        for j in successors[i]:
            need[j] -= 1
            if need[j] == 0:
                heappush(ready, j)
    if any(need):
        raise ValueError("cyclic arbitration constraints")
    return frontier(p for fs in finishes for p in fs), starts, finishes, ancestors


def certificate(nodes, split_limit):
    """A leaf contains dependency chains. Each fork tries both orders of a shared lock."""
    if type(split_limit) is not int or split_limit < 0:
        raise ValueError("the arbitration split limit must be a nonnegative integer")
    ids = {n["key"]: i for i, n in enumerate(nodes)}
    parents = [{ids[k] for k in n["parents"]} for n in nodes]
    if split_limit == 0:
        paths = longest_paths(nodes, parents)[0]
        return {"leaf": {"paths": [p.nodes for p in paths]}}
    fixed = [set(ps) for ps in parents]
    users = defaultdict(list)
    for i, node in enumerate(nodes):
        for lock in set(node["locks"]):
            if users[lock]:
                fixed[i].add(users[lock][-1])
            users[lock].append(i)
    target = longest_paths(nodes, fixed)[0]
    conflicts = sorted({(i,j) for row in users.values() for k,j in enumerate(row) for i in row[:k]})
    left = split_limit

    def visit():
        nonlocal left
        paths, starts, finishes, ancestors = longest_paths(nodes, parents)
        missing = [p for p in target if not any(q.covers(p) for q in paths)]
        if left and missing:
            # Try the contested sites on the installed critical paths first.
            preferred = [edge for path in missing for edge in zip(path.nodes, path.nodes[1:])]
            for i, j in [*preferred, *conflicts]:
                if ancestors[j] & (1 << i) or ancestors[i] & (1 << j):
                    continue
                if all(any(s.covers(f) for s in starts[j]) for f in finishes[i]):
                    continue
                if all(any(s.covers(f) for s in starts[i]) for f in finishes[j]):
                    continue
                left -= 1
                parents[j].add(i)
                first = visit()
                parents[j].remove(i)
                parents[i].add(j)
                second = visit()
                parents[i].remove(j)
                return {"fork": {"i": i, "j": j, "left": first, "right": second}}
        return {"leaf": {"paths": [p.nodes for p in paths]}}
    return visit()


def replay_bound(tree, nodes):
    """Independently price the submitted certificate at the sampled service durations."""
    if "leaf" in tree:
        return max((sum(nodes[i]["ns"] for i in path) for path in tree["leaf"]["paths"]), default=0)
    fork = tree["fork"]
    return min(replay_bound(fork["left"], nodes), replay_bound(fork["right"], nodes))
