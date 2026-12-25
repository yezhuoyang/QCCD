"""The delivery rails of a unit: from its Bell factory's lanes to its loading ports.

A rail is a real electrode, so the rails of the whole machine obey the rules every other machine
is drawn under: they meet at right angles (R20) and cross only at a junction (R21).  `route` finds
them on a square grid around the unit.  Ports fed by one lane share a trunk that branches at a
junction.

Where a delivery enters the unit:

* at the port, when the port has one rail of its own: the port then stands between two rails;
* otherwise at a junction next to the port, so that no trap gets a third rail;
* otherwise (a trap in the middle of a chain or a racetrack) at the port, whose third rail is the
  delivery rail.  The rule set `distributed` says what such a port may do.

A dock drawn inside its ring cannot be reached in the plane.  It is drawn on the ring's outside
instead: the same rail, as long as before, on the other side of the same slot.
"""
from __future__ import annotations

import heapq
import math
from functools import lru_cache
from itertools import islice, permutations

CLEAR = 0.3        # a rail keeps this far from rails and nodes it does not meet
TRACK = 0.5        # between two parallel tracks of the grid
BEND = 0.6         # what a corner costs, in units of length
CROSS = 8.0        # what crossing another lane's rail costs: it makes a junction
MARGIN = 2.0       # how far around the unit the grid goes
ORDERS = 24        # orders of the ports that are tried
SIDES = ((0, -1), (1, 0), (0, 1), (-1, 0))


class NoRoute(ValueError):
    pass


def _gap(p, q, a, b):
    """The distance between segments pq and ab."""
    def point(u, v, w):
        dx, dy = w[0] - v[0], w[1] - v[1]
        n = dx * dx + dy * dy
        t = 0.0 if not n else max(0.0, min(1.0, ((u[0] - v[0]) * dx + (u[1] - v[1]) * dy) / n))
        return math.hypot(u[0] - v[0] - t * dx, u[1] - v[1] - t * dy)

    def side(u, v, w):
        return (v[0] - u[0]) * (w[1] - u[1]) - (v[1] - u[1]) * (w[0] - u[0])

    if side(p, q, a) * side(p, q, b) < 0 and side(a, b, p) * side(a, b, q) < 0:
        return 0.0
    return min(point(p, a, b), point(q, a, b), point(a, p, q), point(b, p, q))


def _lines(fixed, low, high):
    """The grid's coordinates in one direction: the fixed ones, and tracks between them."""
    fixed = sorted({round(v, 6) for v in fixed})
    out = set(fixed)
    for k in range(math.floor(low / TRACK), math.ceil(high / TRACK) + 1):
        v = k * TRACK
        if all(abs(v - f) >= CLEAR for f in fixed):
            out.add(round(v, 6))
    return sorted(out)


def route(nodes: dict, rails: list, outs: list, ports: list) -> dict:
    """`nodes`: name -> (x, y, may a delivery pass through it); `rails`: (name, name);
    `outs`: the lane exit each port is fed from; `ports`: the loading ports.

    Returns `moved` (docks drawn on the other side of their slot), `bends` (new nodes, by place)
    and, for every port, `chains`: the places from the lane's exit to the node it enters at, and
    that node."""
    key = (tuple((n, round(x, 6), round(y, 6), bool(j)) for n, (x, y, j) in nodes.items()),
           tuple(map(tuple, rails)), tuple(outs), tuple(ports))
    return _route(*key)


@lru_cache(maxsize=None)
def _route(nodes, rails, outs, ports):
    pos = {n: (x, y) for n, x, y, _ in nodes}
    passes = {n for n, _, _, j in nodes if j}
    mates = {n: [] for n in pos}
    for a, b in rails:
        mates[a].append(b)
        mates[b].append(a)
    try:
        return dict(_best(pos, passes, mates, rails, outs, ports), moved={})
    except NoRoute:
        moved = {}
        for port in ports:                          # docks inside a ring: draw them outside
            if len(mates[port]) == 1:
                (sx, sy), (x, y) = pos[mates[port][0]], pos[port]
                there = (round(2 * sx - x, 6), round(2 * sy - y, 6))
                trial = dict(pos, **{port: there})
                line = ((sx, sy), there)
                if not _reached(pos, passes, mates, rails, outs[ports.index(port)], port) and all(
                        _gap(*line, pos[a], pos[b]) >= CLEAR for a, b in rails if mates[port][0] not in (a, b)):
                    moved[port] = there
                    pos = trial
        if not moved:
            raise
        return dict(_best(pos, passes, mates, rails, outs, ports), moved=moved)


def _reached(pos, passes, mates, rails, out, port):
    try:
        _best(pos, passes, mates, rails, (out,), (port,))
        return True
    except NoRoute:
        return False


def _best(pos, passes, mates, rails, outs, ports):
    grid = _Grid(pos, mates, rails, outs, ports)
    entries = []
    for port in ports:
        around = [j for j in mates[port] if j in passes and len(mates[j]) <= 3]
        entries.append([port] if len(mates[port]) < 2 or not around else around)
    orders = list(islice(permutations(range(len(ports))), ORDERS))
    found = _cheapest(grid, outs, entries, orders, (), {}, {}, 0.0, None)
    if found is None:
        raise NoRoute(f"no rails from {sorted(set(outs))} to {list(ports)} without crossing the unit")
    _, used, laid = found
    corners = {g for g, sides in used.items()
               if len(sides) != 2 or (lambda s: s[0][0] + s[1][0] or s[0][1] + s[1][1])(list(sides))}
    return dict(chains=[([grid.xy(g) for g in laid[i][0][1:-1] if g in corners], laid[i][1]) for i in range(len(ports))])


def _cheapest(grid, outs, entries, orders, done, used, laid, total, found):
    """The cheapest of `orders`, the first one of equals.  Orders that begin alike share the rails they
    begin with, and an order is left as soon as it costs more than the best one so far."""
    if len(done) == len(outs):
        return total, used, laid
    for i in dict.fromkeys(order[len(done)] for order in orders):
        try:
            cost, now, chain = _lay(grid, outs, entries, i, used, laid)
        except NoRoute:
            continue
        if found is None or total + cost < found[0] - 1e-9:
            found = _cheapest(grid, outs, entries, [o for o in orders if o[len(done)] == i], (*done, i),
                              now, {**laid, i: chain}, total + cost, found) or found
    return found


class _Grid:
    def __init__(self, pos, mates, rails, outs, ports):
        self.pos, self.mates = pos, mates
        self.walls = [(a, b, pos[a], pos[b]) for a, b in rails]
        self.dots = [(n, p) for n, p in pos.items()]
        near = set(ports) | {j for p in ports for j in mates[p]}
        fixed = [pos[n] for n in near | set(outs)]
        xs, ys = [p[0] for p in pos.values()], [p[1] for p in pos.values()]
        self.xs = _lines([p[0] for p in fixed], min(xs) - MARGIN, max(xs) + MARGIN)
        self.ys = _lines([p[1] for p in fixed], min(ys) - MARGIN, max(ys))
        self.ix = {v: i for i, v in enumerate(self.xs)}
        self.iy = {v: i for i, v in enumerate(self.ys)}
        self.name = {self.at(n): n for n in near | set(outs)}
        self.free = {}

    def at(self, node):
        x, y = self.pos[node]
        return self.ix[round(x, 6)], self.iy[round(y, 6)]

    def xy(self, g):
        return self.xs[g[0]], self.ys[g[1]]

    def step(self, g, d):
        h = g[0] + d[0], g[1] + d[1]
        return h if 0 <= h[0] < len(self.xs) and 0 <= h[1] < len(self.ys) else None

    def open(self, g, h, ends):
        """Whether a rail may run between two neighbouring grid points.  `ends`: the nodes of the
        unit and its factory this rail may stop at."""
        key = (min(g, h), max(g, h), ends)
        if key in self.free:
            return self.free[key]
        p, q = self.xy(g), self.xy(h)
        meets = {self.name[k] for k in (g, h) if self.name.get(k) in ends}
        ok = all(k not in self.name or self.name[k] in ends for k in (g, h))
        for n in meets if ok else ():
            u, v = self.pos[n], (q if self.pos[n] == p else p)
            if self.pos[n] not in (p, q):           # rounded coordinates
                v = q if math.dist(u, p) < math.dist(u, q) else p
            for m in self.mates[n]:
                w = self.pos[m]
                cos = ((v[0] - u[0]) * (w[0] - u[0]) + (v[1] - u[1]) * (w[1] - u[1])) / (math.dist(u, v) * math.dist(u, w))
                ok = ok and cos <= 0.5 + 1e-9        # 60 degrees (R20)
        ok = ok and all(n in meets or _gap(p, q, u, u) >= CLEAR for n, u in self.dots)
        ok = ok and all(a in meets or b in meets or _gap(p, q, u, v) >= CLEAR for a, b, u, v in self.walls)
        self.free[key] = ok
        return ok


def _lay(grid, outs, entries, i, used, laid):
    """Port `i`'s rail beside the rails already there: its cost, all rails now, and its places in order.
    `used`: grid point -> {direction: lane exit}; `laid`: port -> (its places from the lane's exit, its entry)."""
    out = outs[i]
    tree = {grid.at(out): None}                     # grid point of this lane's rails -> the one before it
    for j, (full, _) in laid.items():
        if outs[j] == out:
            tree.update(zip(full[1:], full))
    goals = {grid.at(n): n for n in entries[i]}
    there = [g for g in goals if g in tree]         # two ports behind one junction
    path, cost = (there[:1], 0.0) if there else _search(grid, tree, goals, frozenset([out, *entries[i]]), used, out,
                                                        len(tree) > 1)
    used = {g: dict(sides) for g, sides in used.items()}
    for a, b in zip(path, path[1:]):
        d = (b[0] - a[0], b[1] - a[1])
        used.setdefault(a, {})[d] = out
        used.setdefault(b, {})[(-d[0], -d[1])] = out
        tree[b] = a
    full = [path[-1]]
    while tree[full[-1]] is not None:
        full.append(tree[full[-1]])
    return cost, used, (full[::-1], goals[path[-1]])


def _search(grid, tree, goals, ends, used, lane, branching):
    root = next(g for g, before in tree.items() if before is None)
    best, queue, k = {}, [], 0
    for g in tree:
        if branching and g == root:
            continue                                # the lane's exit already has its trunk
        heapq.heappush(queue, (0.0, k, g, None, None))
        k += 1
    before = {}
    while queue:
        cost, _, g, d, came = heapq.heappop(queue)
        if (g, d) in best:
            continue
        best[g, d] = cost
        before[g, d] = came
        if g in goals and came is not None:
            path, state = [g], came
            while state is not None:
                path.append(state[0])
                state = before[state]
            return path[::-1], cost
        for e in SIDES:
            if d and e == (-d[0], -d[1]):
                continue
            sides = used.get(g, {})
            if e in sides:
                continue
            if came is not None and sides and e != d:
                continue                            # another rail is crossed straight, never joined
            h = grid.step(g, e)
            if h is None or (-e[0], -e[1]) in used.get(h, {}) or not grid.open(g, h, ends):
                continue
            there = used.get(h, {})
            if h in tree and h not in goals:
                continue
            extra = 0.0
            if there and h not in goals:
                if e in there or len(there) != 2 or (e[1], e[0]) not in there or grid.name.get(h):
                    continue
                extra = CROSS
            if not there and _crowded(grid, used, h, g):
                extra += 0.4
            a, b = grid.xy(g), grid.xy(h)
            heapq.heappush(queue, (cost + math.dist(a, b) + (BEND if d and e != d else 0.0) + extra, k, h, e, (g, d)))
            k += 1
    raise NoRoute(f"no way from {lane}")


def _crowded(grid, used, h, g):
    """Whether another rail runs on the next track: allowed, but a wider way is better."""
    x, y = grid.xy(h)
    for d in SIDES:
        n = grid.step(h, d)
        if n is not None and n != g and n in used and math.dist(grid.xy(n), (x, y)) < TRACK - 1e-9:
            return True
    return False
