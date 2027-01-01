"""A program for a machine, written in Python one machine step at a time.

Space and time are explicit.  Space is the node and segment ids of the machine; time is the sequence
of cycles, and a cycle is one machine step in which everything happens together.  `Program.cycle(cls)`
takes exactly one SIMD class because the machine takes exactly one per step (R4).
"""

from __future__ import annotations

import functools
import os
from pathlib import Path
from typing import Iterable, Mapping, Sequence

from ..ir.provenance import CALL_KEY, PROV_KEY, CallLog, capture_site
from ..ir.tsir import (TSIR, Instruction, Participant, loop_shift, reorder_or_not,
                       swap_or_stay, template_problems)
from .program_listing import disassemble

__all__ = ["Cycle", "PROGRAM_METHODS", "Program"]


def _traced(fn):
    """Record the Python call that ran `fn`, unless an outer traced call is open.

    The guard is what makes `p.shuttle(...)` one record instead of one per hop: the
    `p.move` calls it makes inside see an open call and inherit it, so every instruction
    the shuttle emits points at the shuttle line the user actually wrote.
    """
    names = fn.__code__.co_varnames[1:fn.__code__.co_argcount]
    op = fn.__name__

    @functools.wraps(fn)
    def wrapper(self, *a, **kw):
        log = self._prov
        if log is None or log.current is not None:
            return fn(self, *a, **kw)
        # sys._getframe, never traceback/inspect: see qccd.ir.provenance for the
        # 350x / 15000x measurements that make that not a style preference
        log.open(op, capture_site(1), names, a, kw)
        try:
            return fn(self, *a, **kw)
        finally:
            log.close()

    wrapper.__wrapped__ = fn
    return wrapper


class Cycle:
    """One machine step: one SIMD class, many participants (R4).

    Handed to you by `Program.cycle`; collect moves on it and they are issued together.
    """

    def __init__(self, cls: str, mode: str = "inter"):
        self.cls = cls
        self.mode = mode
        self._moves: list[Participant] = []
        self.meta: dict = {}

    def move(
        self,
        ion: str,
        src: str,
        dst: str,
        via: Sequence[str] | None = None,
    ) -> "Cycle":
        """One ion from `src` to `dst`.

        `via` lists the segments crossed, in order. Give it whenever the route passes
        through anything -- a junction between two traps, for instance -- because the
        cost model charges what the path crosses, not what it ends on.
        """
        self._moves.append(Participant(ion, src, dst, tuple(via or ())))
        return self

    def moves(self, items: Iterable[Sequence]) -> "Cycle":
        for it in items:
            self.move(*it)
        return self

    def __len__(self) -> int:
        return len(self._moves)


class Program:
    """A TSIR program under construction.  Every method returns `self` so it chains."""

    def __init__(self, machine, name: str, *,
                 provenance: str = "calls", root: str | None = None):
        self._m = machine
        self._prog = TSIR(name=name, arch_spec=machine.spec_path)
        self._prov = None if provenance == "off" else CallLog(
            provenance, root if root is not None else os.getcwd())
        if self._prov is not None:
            # the live lists, so the log in `meta` is always current without a stamp step
            self._prog.meta[PROV_KEY] = self._prov.to_json()

    def _meta(self, meta: Mapping, **extra) -> dict:
        """The meta of an instruction about to be emitted, tagged with its call."""
        d = dict(meta, **extra) if extra else dict(meta)
        if self._prov is not None and self._prov.current is not None:
            d[CALL_KEY] = self._prov.current
        return d

    # -- state ---------------------------------------------------------------

    @_traced
    def init(
        self,
        placement: Mapping[str, str],
        quanta: Mapping[str, float] | None = None,
        **meta,
    ) -> "Program":
        """Place every ion.  A program must open with this."""
        unknown = [n for n in placement.values() if n not in self._m.arch.device.nodes]
        if unknown:
            raise ValueError(f"no such node(s) on {self._m.name}: {unknown[:5]}")
        self._prog.add(Instruction(
            type="init", id=self._prog.next_id(), placement=dict(placement),
            quanta={k: float((quanta or {}).get(k, 0.0)) for k in placement},
            meta=self._meta(meta)))
        return self

    @_traced
    def fill(self, loop: str | None = None, prefix: str = "d", **meta) -> "Program":
        """Place one ion on every slot of a loop -- the packed ring, in one call."""
        loop = loop or self._m.default_loop
        # its SLOTS: a junction corner on the loop is passed, never filled
        nodes = list(self._m.arch.device.loop_slots(loop))
        return self.init({f"{prefix}{i}": n for i, n in enumerate(nodes)}, **meta)

    # -- transport -----------------------------------------------------------

    @_traced
    def rotate(self, delta: int, loop: str | None = None, cls: str | None = None,
               **meta) -> "Program":
        """Rigid lockstep rotation: one template, every ion on the loop.

        `delta` is in slots; sign is the direction. This is one instruction however many
        ions move and however far, because that is what the hardware issues.
        """
        loop = loop or self._m.default_loop
        if loop not in self._m.arch.device.loops:
            raise ValueError(f"no loop {loop!r} on {self._m.name}")
        if not self._m.arch.device.loops[loop].closed and delta:
            raise ValueError(f"loop {loop!r} is open; a rigid rotation is undefined")
        cls = cls or ("rotate_cw" if delta >= 0 else "rotate_ccw")
        self._prog.add(Instruction(
            type="simd", id=self._prog.next_id(), cls=cls, mode="inter",
            template=loop_shift(loop, int(delta)),
            meta=self._meta(meta, kind="rotate", hops=abs(int(delta)))))
        return self

    def cycle(self, cls: str, mode: str = "inter", **meta) -> "_CycleCtx":
        """Open one machine step of class `cls`.

        Use as a context manager; the moves collected inside are issued together::

            with p.cycle("dock") as c:
                c.move("d0", "S0", "A0", via=["V0"])
        """
        if mode not in ("intra", "inter"):
            raise ValueError(f"mode must be 'intra' or 'inter', not {mode!r} (R4b)")
        # `cycle` cannot use @_traced: it RETURNS before the context manager emits the
        # instruction, so the guard would have closed by then.  Capture here, hand the
        # index to the context, and the reported line is the `with p.cycle(...)` the
        # user wrote rather than `_CycleCtx.__exit__`.
        call = None
        if self._prov is not None:
            call = (self._prov.current if self._prov.current is not None
                    else self._prov.record("cycle", capture_site(1),
                                           ("cls", "mode"), (cls, mode), meta))
        return _CycleCtx(self, Cycle(cls, mode), meta, call)

    def _route(self, ion: str, src: str, dst: str, via) -> None:
        """Refuse a route whose `via` does not connect `src` to `dst`.

        `Cycle.move` stored whatever it was handed and the error surfaced much later, out
        of the replay or out of `render.py::_node_path`, as a bare `KeyError` on a segment
        id.  A design tool has to say which STATEMENT is wrong while the user is looking at
        it -- and the browser mirror cannot even build a frame without walking the route,
        so this is the check that keeps the two halves refusing the same programmes.
        """
        dev = self._m.arch.device
        node = str(src)
        for sid in via or ():
            if str(sid) not in dev.segments:
                raise KeyError(str(sid))
            node = dev.segments[str(sid)].other(node)
        if via and node != str(dst):
            raise ValueError(
                f"the route of {ion!r} ends at {node!r} but was declared to end at {dst!r}")

    @_traced
    def simd(self, cls: str, moves: Sequence[Sequence], mode: str = "inter",
             **meta) -> "Program":
        """One machine step, FLAT: `with p.cycle(cls, mode) as c: c.moves(moves)`.

        This exists because the browser's Python-subset grammar joins physical lines on
        BRACKET DEPTH ALONE -- Python's own rule, and exactly what admits the multi-line
        `set_curve(name, [\n dict(...),\n])` the emitter produces.  Teaching it `with`
        and indented suites would put a second, competing line-joining rule in the same
        function and the byte-for-byte `render(parse(x)) == x` assertion would be the
        first casualty.

        So the browser writes `p.simd(...)`, and this is what makes that text mean the
        same thing when it is pasted into a `.py`.  Text that PARSES and does something
        different in Python is strictly worse than text that does not parse -- and
        `p.cycle("dock", moves=[...])` would be accepted today (it swallows `**meta`),
        return an un-entered context manager and emit NOTHING: a silently empty program
        that still prices.

        Each move is `(ion, src, dst)` or `(ion, src, dst, via)` with `via` the rails, or
        `(ion, [src, ..., dst])` -- the route by its sites, as QCCDCert writes it
        (`transport ion:src->...->dst[cls];`, qccd/ir/target_text.py).
        """
        moves = [self._route_move(mv) for mv in moves]
        for mv in moves:
            self._route(str(mv[0]), str(mv[1]), str(mv[2]),
                        mv[3] if len(mv) > 3 else ())
        with self.cycle(cls, mode, **meta) as c:
            c.moves(moves)
        return self

    def _route_move(self, mv: Sequence) -> tuple:
        """`(ion, [src, ..., dst])` -> `(ion, src, dst, rails)` on this machine."""
        if len(mv) == 2 and isinstance(mv[1], (list, tuple)):
            dev = self._m.arch.device
            path = [str(n) for n in mv[1]]
            via = [dev.segment_between(u, v).id for u, v in zip(path, path[1:])]
            return (str(mv[0]), path[0], path[-1], via)
        return tuple(mv)

    @_traced
    def move(self, ion: str, src: str, dst: str, via: Sequence[str] | None = None,
             cls: str = "shuttle", **meta) -> "Program":
        """One ion, one step -- shorthand for a cycle with a single participant."""
        self._route(ion, src, dst, via)
        with self.cycle(cls, **meta) as c:
            c.move(ion, src, dst, via)
        return self

    @_traced
    def shuttle(self, ion: str, path: Sequence[str], cls: str = "shuttle",
                **meta) -> "Program":
        """Walk one ion along a node path, one trap-to-trap step per cycle.

        Intermediate junctions are transited, never rested on: a hop from trap to trap
        crossing a junction is one cycle with the segments in `via`.
        """
        dev = self._m.arch.device
        stops = [n for n in path if dev.nodes[n].kind == "site"]
        idx = {n: i for i, n in enumerate(path)}
        for a, b in zip(stops, stops[1:]):
            hop = list(path[idx[a]:idx[b] + 1])
            via = [dev.segment_between(u, v).id for u, v in zip(hop, hop[1:])]
            self.move(ion, a, b, via=via, cls=cls, **meta)
        return self

    # -- C2LR (docs/c2lr.md) -------------------------------------------------

    @_traced
    def swap_or_stay(self, diagonal: str | None = None, toward: Sequence[str] = (), *,
                     checkerboard: Mapping | None = None, cls: str = "swap_or_stay",
                     **meta) -> "Program":
        """One C2LR swap-or-stay step: every junction plays one `diagonal` ("WS", "WN",
        "ES", "EN"), or -- assumed, not in arXiv:2403.00756 -- the two-pair
        `checkerboard={"parity": 0 | 1, "pairing": "P1" | "P2"}`.

        `toward` names the crystals shifted toward their pair's junction; every other one
        shifts away.  That is the whole of what a programme says: which legs pair, and so
        where each crystal goes, is the DEVICE's matching, so this writes no participants
        and the replay expands the step (`qccd.verify.c2lr`).  The template's shape is
        refused here, as a route that does not connect is refused by `move`."""
        tpl = swap_or_stay(diagonal, toward, checkerboard=checkerboard)
        bad = template_problems(tpl)
        if bad:
            raise ValueError(bad[0])
        self._prog.add(Instruction(type="simd", id=self._prog.next_id(), cls=cls,
                                   mode="inter", template=tpl, meta=self._meta(meta)))
        return self

    @_traced
    def reorder_or_not(self, reverse: Sequence[str] = (), *, cls: str = "reorder_or_not",
                       **meta) -> "Program":
        """One C2LR reorder-or-not step: the listed crystals' wells turn 180 degrees in
        place, every crystal heated (C9).  Priced only on a machine whose physics measures
        it (Yb-Ba in arXiv:2403.00756)."""
        tpl = reorder_or_not(reverse)
        bad = template_problems(tpl)
        if bad:
            raise ValueError(bad[0])
        self._prog.add(Instruction(type="simd", id=self._prog.next_id(), cls=cls,
                                   mode="inter", template=tpl, meta=self._meta(meta)))
        return self

    @_traced
    def swap(self, pairs: Sequence[Sequence[str]], at: Sequence[int], **meta) -> "Program":
        """A physical swap: each pair, two ions next to each other in one chain, exchange places,
        every pair at the same two chain positions `at` (k, k+1) -- one waveform, priced by the
        machine's `ion_swap`.  The only way the order inside a chain changes in place
        (`qccd.verify.chains`): a laser reaches one position a step, and an ion leaves its chain
        only from the end facing its rail, so a programme swaps ions into place."""
        pp = [list(p) for p in pairs]
        if not pp or any(len(p) != 2 for p in pp):
            raise ValueError("a swap names pairs of two ions, each two neighbours of one chain")
        k = [int(x) for x in at]
        if len(k) != 2 or k[1] != k[0] + 1 or k[0] < 1:
            raise ValueError(f"a swap exchanges two neighbouring chain positions k, k+1, not {k!r}")
        self._prog.add(Instruction(type="swap", id=self._prog.next_id(),
                                   pairs=tuple((str(a), str(b)) for a, b in pp), at=tuple(k),
                                   meta=self._meta(meta)))
        return self

    # -- gates, SPAM, cooling ------------------------------------------------

    @_traced
    def gate(self, name: str, pairs: Sequence[Sequence[str]],
             sites: Sequence[str] | None = None, **meta) -> "Program":
        """One or more co-located pairs, driven together."""
        pp = tuple((a, b) for a, b in pairs)
        self._prog.add(Instruction(
            type="gate", id=self._prog.next_id(), gate=name, mode="intra",
            pairs=pp, sites=tuple(sites or ()), meta=self._meta(meta)))
        return self

    @_traced
    def cool(self, ions: Sequence[str] | None = None, *, background: bool = False,
             **meta) -> "Program":
        """Cooling.  With no ions it is a global broadcast -- one op, every ion (R7c).

        `background=True` starts a background cooling of the named ions (docs/tsir.md): the
        statements after it run while it lasts, until the next `barrier()` closes it."""
        if background and not ions:
            raise ValueError("a background cooling names its ions")
        self._prog.add(Instruction(
            type="cool", id=self._prog.next_id(),
            ions=tuple(ions or ()), broadcast=not ions, background=bool(background),
            meta=self._meta(meta)))
        return self

    @_traced
    def measure(self, ions: Sequence[str], **meta) -> "Program":
        self._prog.add(Instruction(type="measure", id=self._prog.next_id(),
                                   ions=tuple(ions), meta=self._meta(meta)))
        return self

    @_traced
    def reset(self, ions: Sequence[str], **meta) -> "Program":
        self._prog.add(Instruction(type="reset", id=self._prog.next_id(),
                                   ions=tuple(ions), meta=self._meta(meta)))
        return self

    @_traced
    def barrier(self, **meta) -> "Program":
        self._prog.add(Instruction(type="barrier", id=self._prog.next_id(),
                                   meta=self._meta(meta)))
        return self

    @_traced
    def decode(self, ions: Sequence[str] | None = None, **meta) -> "Program":
        """Call the decoder on the outcomes of `ions` -- by default, every ion measured
        since the last `decode`, in the order they were last measured.

        Classical: it moves no ion and costs no machine time (the decoder works alongside
        the ions), and on the studio the wires from where those ions were measured to the
        decoder light while it runs."""
        if ions is None:
            ions = self._undecoded()
        ions = tuple(str(i) for i in ions)
        if not ions:
            raise ValueError("nothing to decode: no ion has been measured since the last "
                             "decode")
        self._prog.add(Instruction(type="decode", id=self._prog.next_id(), ions=ions,
                                   meta=self._meta(meta)))
        return self

    def _undecoded(self) -> tuple[str, ...]:
        """The ions measured since the last `decode`, in the order they were last measured."""
        out: list[str] = []
        for instr in reversed(self._prog.instructions):
            if instr.type == "decode":
                break
            if instr.type == "measure":
                for ion in reversed(instr.ions):
                    if ion not in out:
                        out.append(ion)
        return tuple(reversed(out))

    # -- claims and output ---------------------------------------------------

    def claim(self, **metrics) -> "Program":
        """Assert what this program should cost.  R9 checks it against the replay."""
        self._prog.metrics.update(metrics)
        return self

    def apply_calls(self, records: "Sequence[Mapping]") -> "Program":
        """Replay a list of `{method, args, kwargs}` program records.

        THE ROUND-TRIP CLOSER, mirroring `Machine.apply_edits`: a program authored in the
        browser can be re-executed by the real toolchain and re-verified.  A WHITELIST
        DISPATCHER, never `getattr` on arbitrary text and never `exec` -- `PROGRAM_METHODS`
        is the vocabulary and nothing outside it can be named.
        """
        for i, rec in enumerate(records):
            method = str(rec.get("method", ""))
            if method not in PROGRAM_METHODS:
                raise ValueError(
                    f"statement {i}: {method!r} is not a program method "
                    f"(have: {', '.join(PROGRAM_METHODS)})")
            fn = getattr(self, method)
            try:
                fn(*list(rec.get("args", ())), **dict(rec.get("kwargs", {})))
            except (ValueError, KeyError, TypeError) as exc:
                raise ValueError(f"statement {i} ({method}): {exc}") from None
        return self

    def build(self) -> TSIR:
        return self._prog

    def listing(self, **kw):
        """Disassemble this program.  See `qccd.author.program_listing.disassemble`."""
        return disassemble(self._prog, self._m.arch, **kw)

    @property
    def tsir(self) -> TSIR:
        return self._prog

    def __len__(self) -> int:
        return len(self._prog)

    def save(self, path) -> Path:
        return self._prog.save(path, indent=1)

    def __repr__(self) -> str:
        return f"<Program {self._prog.name!r} on {self._m.name}: {len(self._prog)} instr>"


class _CycleCtx:
    def __init__(self, prog: Program, cycle: Cycle, meta: dict,
                 call: int | None = None):
        self._p, self._c, self._meta = prog, cycle, meta
        self._call = call

    def __enter__(self) -> Cycle:
        return self._c

    def __exit__(self, exc_type, exc, tb) -> bool:
        if exc_type is not None:
            return False
        if not self._c._moves:
            raise ValueError(f"cycle {self._c.cls!r} moves nothing")
        self._p._prog.add(Instruction(
            type="simd", id=self._p._prog.next_id(), cls=self._c.cls,
            mode=self._c.mode, participants=tuple(self._c._moves),
            meta=self._tag(dict(self._meta, **self._c.meta))))
        return False

    def _tag(self, meta: dict) -> dict:
        if self._call is not None:
            meta[CALL_KEY] = self._call
        return meta


#: The authoring vocabulary, DERIVED from `Program` rather than listed beside it.
#:
#: `qccd/viz/engine.js` mirrors this as `PCALLS` and `tests/test_engine_parity.py` asserts
#: the two sets are equal, so the browser's parser cannot advertise a verb its lowerer
#: lacks -- a drift that no differential bucket could ever see, because Python would never
#: emit the verb in the first place.
PROGRAM_METHODS: tuple[str, ...] = tuple(sorted(
    name for name in vars(Program)
    if not name.startswith("_")
    and callable(vars(Program)[name])
    and name not in ("build", "listing", "save", "cycle", "apply_calls")
))
