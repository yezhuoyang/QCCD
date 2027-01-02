"""Chain order: where in its trap each ion stands, step by step -- the one definition.

A trap holds its ions as a chain, and where an ion stands in it matters to the hardware twice: a
broadcast laser reaches one chain position at a time (R34, the team's feedback F2), and an ion can
leave its chain only from the end that faces the rail it leaves by (R42).  So the order is part of
the programme's semantics, not something a reader guesses: every compiler, the rules, the noise
model and the page keep it by these rules, and a programme states it (`at`, below) so that what it
claims can be checked against them.

* **a site's frame.**  Position 1 is the end toward the previous node of the loop the site is a
  slot of, so every trap of a ring is the same trap; on any other site it is the end with the
  smaller coordinate along the axis its rails mostly run.
* **the start.**  An `init` puts a site's ions in the order it lists them, from position 1.
* **a swap.**  A `swap` instruction exchanges two ions that stand next to each other in one chain:
  a physical swap (200 us and 2 quanta in the paper's table), the only way an order changes in
  place.  There is no other reordering: a "gate swap" is three two-ion gates, which move qubits
  between ions, not ions.
* **leaving.**  An ion leaves by the end facing the rail it leaves on.  Ions leaving one site by
  one rail in one step go as a train, the one nearest that end first.  An ion with a staying ion
  between it and that end cannot leave (R42): `move` records it in `from_inside`, and moves it
  anyway so that the rest of the programme can still be judged.  `exits` plans the swaps that
  bring every leaving ion to its end first.
* **arriving.**  An ion arrives at the end facing the rail it arrives on.  A train keeps its
  order, so its leader ends up innermost.
* **never passing.**  No transport step carries one ion past another (R44): two ions travelling
  one rail in opposite directions in one step would pass through each other on the rail's RF null,
  and an ion carried through a trap where an ion stays would have to pass it.  Where two ions
  must trade places a programme writes the swap: `passing` names every ion a step carries past
  another, and is the one definition of it.

What a programme states (`qccd.ir.tsir`): a laser instruction's `at` is the chain positions it
addresses, the same in every trap it plays in; a swap's `at` is the two positions it exchanges; a
participant's `at` is where it stood in the chain it leaves and where it stands in the chain it
joins.  `move` and `pattern` return exactly those numbers.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Mapping, Sequence

__all__ = ["Chains", "ChainStep", "frames", "pattern_text", "plan_rounds", "laser_operands", "passing",
           "NO_PULSE"]

_EPS = 1e-9
#: gates that are no pulse: a frame change and an identity reach no chain position
NO_PULSE = ("VZ", "I")


def laser_operands(ins) -> list[tuple[str, ...]]:
    """The operands a laser instruction reaches, one tuple each (a pair, or one ion); empty for an
    instruction that plays no laser (a transport step, a cooling, a frame change)."""
    if ins.type == "gate":
        if ins.gate in NO_PULSE:
            return []
        if ins.pairs:
            return [tuple(p) for p in ins.pairs]
        if ins.arity == 1 or len(ins.ions) != 2:
            return [(i,) for i in ins.ions]
        return [tuple(ins.ions)]
    if ins.type in ("measure", "reset"):
        return [(i,) for i in ins.ions]
    return []


@dataclass
class ChainStep:
    """What one instruction did to the order, and what it reached: the facts every rule about
    chain positions reads (R0's stated positions, R14, R34, R42)."""

    #: ions that left their chain from inside it (R42), in the order they were met
    from_inside: tuple[str, ...] = ()
    #: each mover's (position it left, position it joined)
    moved: Mapping[str, tuple[int, int]] = field(default_factory=dict)
    #: each laser operand's pattern (`Chains.pattern`), in operand order
    patterns: tuple = ()
    #: positions the instruction states that the order does not have, and a swap that is not
    #: two neighbours of one chain (R0)
    problems: tuple[str, ...] = ()
    #: each ion the step carries past another, and what it passes (R44, `passing`)
    passed: Mapping[str, str] = field(default_factory=dict)


def frames(dev) -> dict[str, dict[str, int]]:
    """site -> {rail id: 0 or 1}: which end of the site each of its rails meets, 0 being
    position 1's end."""
    slot_of: dict[str, tuple] = {}
    for lp in dev.loops.values():
        k = len(lp.nodes)
        for i, n in enumerate(lp.nodes):
            if lp.closed or 0 < i < k - 1:
                slot_of.setdefault(n, (lp.nodes[(i - 1) % k], lp.nodes[(i + 1) % k]))
    out: dict[str, dict[str, int]] = {}
    for n, node in dev.nodes.items():
        if node.kind != "site":
            continue
        here = node.pos
        vec = {}
        for sid in dev.incidence[n]:
            there = dev.nodes[dev.segments[sid].other(n)].pos
            vec[sid] = (there[0] - here[0], there[1] - here[1])
        if n in slot_of:
            prev, nxt = slot_of[n]
            a, b = dev.nodes[prev].pos, dev.nodes[nxt].pos
            axis = (b[0] - a[0], b[1] - a[1])
            if abs(axis[0]) <= _EPS and abs(axis[1]) <= _EPS:
                axis = (1.0, 0.0)
            ends = {}
            for sid, (dx, dy) in vec.items():
                other = dev.segments[sid].other(n)
                if other == prev:
                    ends[sid] = 0
                elif other == nxt:
                    ends[sid] = 1
                else:
                    ends[sid] = 0 if dx * axis[0] + dy * axis[1] < 0 else 1
            out[n] = ends
            continue
        along_x = sum(abs(dx) for dx, _ in vec.values()) >= sum(abs(dy) for _, dy in vec.values())
        ends = {}
        for sid, (dx, dy) in vec.items():
            main, side = (dx, dy) if along_x else (dy, dx)
            ends[sid] = (0 if main < 0 else 1) if abs(main) > _EPS else (0 if side < 0 else 1)
        out[n] = ends
    return out


def pattern_text(pat: tuple[int, tuple[int, ...]] | None) -> str:
    """`(3, (1, 2))` as "1,2 of 3"."""
    if pat is None:
        return "none"
    n, pos = pat
    return f"{','.join(str(p) for p in pos)} of {n}"


def passing(paths: Sequence[tuple[str, Sequence[tuple[str, str, str]]]],
            standing: Mapping[str, Sequence[str]], sites) -> dict[str, str]:
    """Every ion one transport step carries past another ion (R44), and what it passes.

    `paths` is each mover's route, `(ion, hops)`, a hop being `(rail, from node, to node)` in the
    order the ion takes them; `standing` is site -> the ions standing there that do not move in the
    step; `sites` holds the machine's trapping sites (a junction holds no chain).  An ion passes
    another where

    * the other travels one of its rails the other way in the same step: on a rail an ion rides the
      RF null, a single line, so the two would pass through each other (the head-on exchange of
      R5, on every machine and with no exemption); or
    * its route runs THROUGH a site where an ion stands: entering the chain at one end and leaving
      by the other, it would have to pass every ion standing there.

    Ions that leave one site together, a train, or ride one rail the same way, pass nobody, and
    arriving at a site where ions stand is a merge, not a pass.  Trading places is the `swap`
    instruction's: two neighbours of one chain, 200 us and 2 quanta in the paper's table."""
    going: dict[tuple[str, str], list[str]] = {}
    for ion, hops in paths:
        for rail, a, _b in hops:
            going.setdefault((rail, a), []).append(ion)
    out: dict[str, str] = {}
    for ion, hops in paths:
        why = None
        for rail, a, b in hops:
            other = next((o for o in going.get((rail, b), ()) if o != ion), None)
            if other is not None:
                why = f"{other} on rail {rail}, travelling the other way in the same step"
                break
        if why is None:
            for _rail, _a, b in hops[:-1]:
                here = [o for o in standing.get(b, ()) if o != ion]
                if b in sites and here:
                    why = f"{', '.join(sorted(here))} standing in {b}, which its route runs through"
                    break
        if why is not None:
            out[ion] = why
    return out


def plan_rounds(seqs: Mapping[str, Sequence[tuple[str, str, int]]]) -> list[list[tuple[str, str, int]]]:
    """Each site's swaps, in its order, packed into broadcast steps: one step exchanges ONE pair of
    positions (k, k+1) in every site it plays in, so it takes the next swap of every site whose
    next swap is at the positions most sites are ready for.  `seqs`: site -> its swaps, each
    `(ion at k, ion at k+1, k)`.  Returns the steps in order."""
    head = {s: 0 for s in seqs}
    out: list[list[tuple[str, str, int]]] = []
    order = list(seqs)
    while True:
        ready: dict[int, list[str]] = {}
        for s in order:
            if head[s] < len(seqs[s]):
                ready.setdefault(seqs[s][head[s]][2], []).append(s)
        if not ready:
            return out
        k = min(ready, key=lambda k: (-len(ready[k]), k))
        out.append([seqs[s][head[s]] for s in ready[k]])
        for s in ready[k]:
            head[s] += 1


class Chains:
    """The order of every site's chain, kept through a programme's swaps and moves."""

    def __init__(self, dev, frame: Mapping[str, Mapping[str, int]] | None = None):
        self.dev = dev
        self.frame = dict(frame) if frame is not None else frames(dev)
        self.order: dict[str, list[str]] = {}
        self.at: dict[str, str] = {}

    # ------------------------------------------------------------------ state

    def start(self, placement: Mapping[str, str]) -> None:
        """An `init`: every ion it names where it says, in the order it lists them, after any
        already there; an ion it does not name stays where it was."""
        for ion, site in placement.items():
            old = self.at.get(ion)
            if old is not None:
                self.order[old].remove(ion)
                if not self.order[old]:
                    del self.order[old]
            self.order.setdefault(site, []).append(ion)
            self.at[ion] = site

    def chain(self, site: str) -> list[str]:
        return list(self.order.get(site, ()))

    def position(self, ion: str) -> int | None:
        """1-based, from the site's position-1 end."""
        site = self.at.get(ion)
        if site is None:
            return None
        return self.order[site].index(ion) + 1

    def pattern(self, ions: Iterable[str]) -> tuple[int, tuple[int, ...]] | None:
        """What a laser must address to reach `ions`: their chain's length and their positions
        in it.  None if they are not all in one site's chain."""
        ions = list(ions)
        sites = {self.at.get(i) for i in ions}
        if len(sites) != 1 or None in sites:
            return None
        site = sites.pop()
        chain = self.order[site]
        return len(chain), tuple(sorted(chain.index(i) + 1 for i in ions))

    def end_of(self, site: str, rail: str | None) -> int:
        """0 if `rail` meets `site` at its position-1 end, else 1."""
        ends = self.frame.get(site, {})
        if rail in ends:
            return ends[rail]
        return 1

    # ------------------------------------------------------------------ swaps

    def swap(self, pairs: Sequence[tuple[str, str]], at: Sequence[int] = ()) -> list[str]:
        """One `swap` instruction: each pair, two ions next to each other in one chain, exchange
        places.  `at`, when stated, is the two positions every pair stands at.  Returns what is
        wrong, empty if nothing; a pair of two ions in one chain is exchanged even when they are
        not neighbours, so that the rest of the programme can still be judged."""
        problems: list[str] = []
        sites: set[str] = set()
        want = tuple(int(x) for x in at)
        if want and (len(want) != 2 or want[1] != want[0] + 1):
            problems.append(f"swap at {list(want)}: a swap exchanges two neighbouring positions k, k+1")
            want = ()
        for a, b in pairs:
            sa, sb = self.at.get(a), self.at.get(b)
            if sa is None or sb is None or sa != sb:
                problems.append(f"swap {a},{b}: the two ions are not in one chain")
                continue
            if sa in sites:
                problems.append(f"swap {a},{b}: a second pair in {sa}'s chain in one swap")
            sites.add(sa)
            chain = self.order[sa]
            i, j = chain.index(a), chain.index(b)
            if abs(i - j) != 1:
                problems.append(f"swap {a},{b}: they stand at positions {i + 1} and {j + 1} of {sa}, "
                                f"not next to each other")
            elif want and (min(i, j) + 1, max(i, j) + 1) != want:
                problems.append(f"swap {a},{b}: they stand at positions {min(i, j) + 1},{max(i, j) + 1} "
                                f"of {sa}, not at {want[0]},{want[1]}")
            chain[i], chain[j] = chain[j], chain[i]
        return problems

    def exits(self, moves: Sequence[tuple[str, str, str, str | None, str | None]]
              ) -> dict[str, list[tuple[str, str, int]]]:
        """The swaps that bring every ion of one step's `moves` (as `move` takes them) to the end
        it leaves by: site -> its swaps in order, each `(ion at k, ion at k+1, k)`.  Nothing is
        changed here; `swap` them, then `move`.  Each leaving ion, nearest its end first, is
        walked toward that end past every staying ion."""
        out: dict[str, list[tuple[str, str, int]]] = {}
        trains: dict[tuple[str, str | None], list[str]] = {}
        listed: set[str] = set()
        for ion, src, dst, first, _last in moves:
            if src == dst or ion in listed or self.at.get(ion) != src:
                continue
            listed.add(ion)
            trains.setdefault((src, first), []).append(ion)
        work = {s: list(c) for s, c in self.order.items()}
        for (src, first), group in trains.items():
            chain = work[src]
            end = self.end_of(src, first)
            leaving = set(group)
            # nearest the exit first; each then goes as far as the ions already brought there
            rank_of = sorted(group, key=lambda i: chain.index(i) if end == 0 else len(chain) - 1 - chain.index(i))
            for rank, ion in enumerate(rank_of):
                target = rank if end == 0 else len(chain) - 1 - rank
                k = chain.index(ion)
                step = -1 if k > target else 1
                while k != target:
                    j = k + step
                    if chain[j] in leaving:
                        break                      # a train: the ions ahead leave with it
                    lo = min(k, j)
                    out.setdefault(src, []).append((chain[lo], chain[lo + 1], lo + 1))
                    chain[k], chain[j] = chain[j], chain[k]
                    k = j
        return out

    # ------------------------------------------------------------------ moves

    def move(self, moves: Sequence[tuple[str, str, str, str | None, str | None]]) -> dict:
        """One step's moves, each `(ion, src, dst, first rail, last rail)`.  Returns
        `{"from_inside": [ion, ...], "at": {ion: (position it left, position it joined)}}`."""
        inside: list[str] = []
        at: dict[str, list] = {}
        trains: dict[tuple[str, str | None], list[tuple]] = {}
        listed: set[str] = set()
        for m in moves:
            ion, src, dst, first, last = m
            # an ion listed twice in one step (R8 refuses it) moves by its first listing here
            if src == dst or ion in listed:
                continue
            listed.add(ion)
            trains.setdefault((src, first), []).append(m)
        arriving: list[tuple[int, tuple]] = []
        for (src, first), group in trains.items():
            chain = self.order.get(src, [])
            if len(group) == 1 and chain == [group[0][0]]:
                # an ion alone in its site, as most are in a step that moves a whole ring: at
                # either end, in nobody's way, and the site is empty after it
                at[group[0][0]] = [1, None]
                arriving.append((0, group[0]))
                del self.order[src]
                self.at.pop(group[0][0], None)
                continue
            end = self.end_of(src, first)
            leaving = {m[0] for m in group}

            # nearest the exit first
            def dist(i: str) -> int:
                k = chain.index(i)
                return k if end == 0 else len(chain) - 1 - k
            order = sorted((m for m in group if m[0] in chain), key=lambda m: dist(m[0]))
            for rank, m in enumerate(order):
                ion = m[0]
                k = chain.index(ion)
                at[ion] = [k + 1, None]
                edge = rank if end == 0 else len(chain) - 1 - rank
                if k != edge:
                    blockers = chain[min(k, edge):max(k, edge) + 1]
                    if any(b not in leaving for b in blockers):
                        inside.append(ion)
            for rank, m in enumerate(order):
                arriving.append((rank, m))
            # an ion the order does not hold here (a placement it missed) still arrives, after the train
            for rank, m in enumerate((m for m in group if m[0] not in chain), start=len(order)):
                arriving.append((rank, m))
            for m in order:
                if m[0] in chain:
                    chain.remove(m[0])
                self.at.pop(m[0], None)
            if not chain:
                self.order.pop(src, None)
        # arrivals: the train's leader (rank 0) goes in first, so it ends innermost
        for rank, m in sorted(arriving, key=lambda x: x[0]):
            ion, src, dst, first, last = m
            stale = self.at.pop(ion, None)
            if stale is not None and ion in self.order.get(stale, ()):
                self.order[stale].remove(ion)      # held elsewhere by a placement the order missed
                if not self.order[stale]:
                    del self.order[stale]
            chain = self.order.setdefault(dst, [])
            if self.end_of(dst, last) == 0:
                chain.insert(0, ion)
            else:
                chain.append(ion)
            self.at[ion] = dst
        for ion, rec in at.items():
            rec[1] = self.position(ion)
        return {"from_inside": inside, "at": {i: (a, b) for i, (a, b) in at.items()}}

    def step(self, ins, routes: Sequence[tuple[str | None, str | None]] | None = None) -> ChainStep:
        """Apply instruction `ins` to the order and say what it did (`ChainStep`).  `routes`, for
        a transport step, is each participant's (first rail, last rail) as the replay resolved
        them; without it they are read off the participant (`route_rails`)."""
        if ins.type == "init":
            self.start(ins.placement)
            return ChainStep()
        if ins.type == "swap":
            return ChainStep(problems=tuple(self.swap(ins.pairs, ins.at)))
        if ins.type == "simd":
            parts = ins.participants
            if routes is None:
                routes = [self.route_rails(p.src, p.dst, p.via) for p in parts]
            out = self.move([(p.ion, p.src, p.dst, r[0], r[1]) for p, r in zip(parts, routes)])
            problems = [f"{p.ion} {p.src}->{p.dst} states positions {list(p.at)}, the chains give "
                        f"{list(out['at'][p.ion])}"
                        for p in parts if p.at is not None and p.ion in out["at"]
                        and tuple(p.at) != tuple(out["at"][p.ion])]
            return ChainStep(from_inside=tuple(out["from_inside"]), moved=out["at"], problems=tuple(problems))
        ops = laser_operands(ins)
        if not ops:
            return ChainStep()
        pats = tuple(self.pattern(o) for o in ops)
        problems: list[str] = []
        if ins.at:
            want = tuple(int(x) for x in ins.at)
            for o, pat in zip(ops, pats):
                if pat is None:
                    problems.append(f"{','.join(o)}: not in one chain, so at no position {list(want)}")
                elif pat[1] != want:
                    problems.append(f"{','.join(o)} stand at {pattern_text(pat)}, not at {list(want)}")
        return ChainStep(patterns=pats, problems=tuple(problems))

    def route_rails(self, src: str, dst: str, via: Sequence[str]) -> tuple[str | None, str | None]:
        """The rail a participant leaves `src` on and the one it reaches `dst` by."""
        if via:
            return via[0], via[-1]
        try:
            sid = self.dev.segment_between(src, dst).id
        except KeyError:
            return None, None
        return sid, sid
