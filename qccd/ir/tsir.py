"""Layer 2 -- TSIR, the control IR.  PLAN §4.

A TSIR program is a list of instructions over an architecture.  Two things about the
shape are deliberate:

**One instruction is one concurrent cycle.**  A `simd` instruction carries *many*
participants and a `gate` instruction carries *many* pairs, because a broadcast-wired
machine really does drive them together -- that is the whole content of R4's "a class
fixes (type, direction), participation is variadic".  Cost aggregates as a sum across
participants and depth/duration as a max, which is what makes "9.1% batch utilization"
a number the IR can even express.

**Cost, duration and quanta are annotations, not content.**  An instruction says what
moves where; `qccd.verify.replay` computes what it costs under a given
`qccd.cost` model.  Any annotations already present are *claims*, and R9 is exactly the
check that the claims equal the replay.  That separation is what lets M1 and M2 run the
identical schedule under the deck's model and under the corrected one and attribute
every difference to the model rather than to the program.

The `template` form of a `simd` instruction (`{"kind": "loop_shift", "loop": ..., "delta":
...}`) is not a compression trick.  PLAN §1's thesis is that rigid rotation needs exactly
one movement template where an odd-even sort needs many, so the IR has to be able to say
"one template" in one object; counting templates is how M4 will measure it.
"""

from __future__ import annotations

import functools
import json
from dataclasses import dataclass, field, replace
from pathlib import Path
from sys import intern
from typing import Iterable, Iterator, Mapping, Sequence

__all__ = [
    "iter_operands",
    "Participant",
    "Instruction",
    "TSIR",
    "INSTRUCTION_TYPES",
    "TEMPLATE_KINDS",
    "C2LR_TEMPLATES",
    "loop_shift",
    "swap_or_stay",
    "reorder_or_not",
    "template_problems",
]

#: Every instruction type the verifier knows how to replay.
INSTRUCTION_TYPES = (
    "init",  # place ions, set initial quanta
    "simd",  # a transport cycle: one class, variadic participants
    "gate",  # one or more co-located pairs, driven together
    # a physical swap: each pair, two ions next to each other in one chain, exchange places.
    # The only way the order inside a chain changes in place (`qccd.verify.chains`); several
    # pairs, in different traps, are one broadcast at one pair of positions (`at`)
    "swap",
    "measure",
    "reset",
    "cool",  # broadcast or per-ion sympathetic/Doppler cooling
    # explicit synchronization.  It costs nothing, except where it closes a background cooling
    # (`Instruction.background`): there the clock waits until the cooling has lasted its time
    "barrier",
    # call the decoder on the outcomes of the named ions: their syndrome bits go down the
    # wire from where they were measured, and the decoder's frame update goes on to the
    # classical memory.  CLASSICAL -- it moves no ion and costs no machine time, because
    # the decoder works alongside the ions; only something that reads its answer waits.
    "decode",
)


def _name(x) -> str:
    """An ion's, a trap's or a segment's name as read from a file: one string for all its uses.  A
    step of a ring names every ion it moves, so a long programme holds each name ten thousand times."""
    return intern(str(x))


@functools.lru_cache(maxsize=4096)
def _places(a: int, b: int) -> tuple[int, int]:
    """One pair for all its uses, as `_name`."""
    return (a, b)


@dataclass(frozen=True, slots=True)
class Participant:
    """One ion's movement inside a `simd` cycle."""

    ion: str
    src: str
    dst: str
    via: tuple[str, ...] = ()  # segment ids, in traversal order
    #: where the ion stands in its chains, 1-based from each site's position-1 end
    #: (`qccd.verify.chains`): `(position in the chain it leaves, position in the chain it
    #: joins)`.  A claim, checked against the chain order (R0); None states nothing.
    at: tuple[int, int] | None = None

    def to_json(self) -> dict:
        d = {"ion": self.ion, "from": self.src, "to": self.dst}
        if self.via:
            d["via"] = list(self.via)
        if self.at is not None:
            d["at"] = list(self.at)
        return d

    @staticmethod
    def from_json(d: Mapping) -> "Participant":
        at = d.get("at")
        return Participant(
            ion=_name(d["ion"]),
            src=_name(d["from"]),
            dst=_name(d["to"]),
            via=tuple(_name(v) for v in d.get("via", ())),
            at=_places(int(at[0]), int(at[1])) if at is not None else None,
        )


def loop_shift(loop: str, delta: int) -> dict:
    """The rigid-rotation movement template."""
    return {"kind": "loop_shift", "loop": loop, "delta": int(delta)}


#: The C2LR templates (docs/c2lr.md): a step the replay expands from the DEVICE, the
#: programme supplying only one bit per crystal.
C2LR_TEMPLATES = ("swap_or_stay", "reorder_or_not")
#: Every movement template the replay can expand.
TEMPLATE_KINDS = ("loop_shift",) + C2LR_TEMPLATES

_DIAGONALS = ("WS", "WN", "ES", "EN")


def swap_or_stay(diagonal: str | None = None, toward: Sequence[str] = (), *,
                 checkerboard: Mapping | None = None) -> dict:
    """One C2LR swap-or-stay step: every junction plays one `diagonal` ("WS", "WN", "ES",
    "EN"; demonstrated), or -- assumed, not in arXiv:2403.00756 -- the two-pair
    `checkerboard={"parity": p, "pairing": "P1" | "P2"}`.  `toward` names the crystals
    shifted toward their pair's junction; every other crystal shifts away.  The pairs and
    the routes are the device's (`qccd.arch.c2lr`), never the programme's."""
    t: dict = {"kind": "swap_or_stay"}
    if checkerboard is not None:
        t["checkerboard"] = {"parity": int(checkerboard["parity"]),
                             "pairing": str(checkerboard["pairing"])}
    else:
        t["diagonal"] = diagonal
    t["toward"] = [str(i) for i in toward]
    return t


def reorder_or_not(reverse: Sequence[str] = ()) -> dict:
    """One C2LR reorder-or-not step: the listed crystals' wells turn 180 degrees, in place."""
    return {"kind": "reorder_or_not", "reverse": [str(i) for i in reverse]}


def _ion_list(v, what: str) -> list[str]:
    if not isinstance(v, (list, tuple)) or not all(isinstance(i, str) for i in v):
        return [f"`{what}` must be a list of ion names"]
    dup = sorted({i for i in v if list(v).count(i) > 1})
    return [f"`{what}` names {dup[0]!r} twice"] if dup else []


def template_problems(tpl: Mapping, participants: Sequence = ()) -> list[str]:
    """What is wrong with a movement template's SHAPE, empty if nothing.

    The C2LR templates are held tight on purpose (C2: a step's only per-leg choice is the
    direction bit): no key beyond the ones below, and no participants beside the template,
    because a route the programme wrote is exactly what the replay must not take from it."""
    kind = tpl.get("kind")
    if kind not in TEMPLATE_KINDS:
        return [f"unknown movement template kind {kind!r} (known: {', '.join(TEMPLATE_KINDS)})"]
    out: list[str] = []
    if kind == "loop_shift":
        if not isinstance(tpl.get("loop"), str):
            out.append("a loop_shift template names no `loop`")
        if isinstance(tpl.get("delta"), bool) or not isinstance(tpl.get("delta"), int):
            out.append("a loop_shift template's `delta` must be a whole number")
        return out
    allowed = ({"kind", "diagonal", "checkerboard", "toward"} if kind == "swap_or_stay"
               else {"kind", "reverse"})
    extra = sorted(set(tpl) - allowed)
    if extra:
        out.append(f"a {kind} template carries {', '.join(map(repr, extra))}; its only "
                   f"per-crystal choice is the list it names (C2)")
    if participants:
        out.append(f"a {kind} step lists its own participants; its routes are the device's "
                   f"matching, never the programme's (C2)")
    if kind == "reorder_or_not":
        out += _ion_list(tpl.get("reverse", []), "reverse")
        return out
    has_d, has_c = tpl.get("diagonal") is not None, tpl.get("checkerboard") is not None
    if has_d == has_c:
        out.append("a swap_or_stay template names exactly one of `diagonal` and `checkerboard`")
    elif has_d and tpl["diagonal"] not in _DIAGONALS:
        out.append(f"diagonal {tpl['diagonal']!r} is not one of {', '.join(_DIAGONALS)}")
    elif has_c:
        cb = tpl["checkerboard"]
        if not isinstance(cb, Mapping) or set(cb) != {"parity", "pairing"}:
            out.append("`checkerboard` is {\"parity\": 0 | 1, \"pairing\": \"P1\" | \"P2\"}")
        else:
            if isinstance(cb["parity"], bool) or cb["parity"] not in (0, 1):
                out.append(f"checkerboard parity {cb['parity']!r} is not 0 or 1")
            if cb["pairing"] not in ("P1", "P2"):
                out.append(f"checkerboard pairing {cb['pairing']!r} is not P1 or P2")
    out += _ion_list(tpl.get("toward", []), "toward")
    return out


@dataclass(frozen=True, slots=True)
class Instruction:
    """One concurrent cycle of the machine."""

    type: str
    id: int

    # --- transport ---------------------------------------------------------
    cls: str | None = None  # SIMD class id; serialized as "class"
    mode: str | None = None  # "intra" | "inter"  (R4b)
    template: Mapping | None = None  # e.g. loop_shift("L0", +1)
    participants: tuple[Participant, ...] = ()
    holds: tuple[str, ...] = ()  # resources occupied over [t0, t1)

    # --- gates / SPAM ------------------------------------------------------
    gate: str | None = None  # "MS" | "CX" | "SWAP" | "R" | ...
    #: How many ions one instance of this gate acts on.  `None` infers it the way the
    #: IR always has -- `pairs`, or two `ions` -- which keeps every existing document
    #: reading exactly as before.  `arity=1` says the `ions` list is a BATCH of
    #: single-qubit gates driven together, one per ion, which is what lets 144 beams at
    #: 144 different traps be one machine cycle instead of 144 of them.  Without it the
    #: two-ion spelling would be ambiguous between "one pair" and "two singles".
    arity: int | None = None
    #: Gate parameters, one tuple per operand, aligned with `pairs` or with `ions`.
    #: `R` without an angle is not a hardware instruction, so a compiler that emits
    #: native pulses has to be able to say which rotation it means; an imported schedule
    #: that names logical gates carries none and this stays empty.
    params: tuple[tuple[float, ...], ...] = ()
    pairs: tuple[tuple[str, str], ...] = ()
    ions: tuple[str, ...] = ()
    sites: tuple[str, ...] = ()
    #: The chain positions this instruction reaches, 1-based from each site's position-1 end
    #: (`qccd.verify.chains`), the same in every trap it plays in: one position for a pulse,
    #: readout or reset on one ion, two for a pair (a two-ion gate, or the two neighbours a
    #: `swap` exchanges, k and k+1).  A broadcast laser reaches one position a step (R34), and a
    #: swap is one waveform, so one list says it for the whole instruction.  A claim, checked
    #: against the chain order (R0).  Required on a `swap`; empty elsewhere states nothing.
    at: tuple[int, ...] = ()

    # --- cooling -----------------------------------------------------------
    broadcast: bool = False
    #: A BACKGROUND COOLING (docs/tsir.md, "Background cooling"): the cooling starts here and the
    #: clock does not wait for it -- the instructions after it run while it lasts, until the next
    #: `barrier`, which closes it.  It lasts from here to that barrier and at least the machine's
    #: cooling time (the barrier waits for the rest), and its effects (the n-bar reset, the repump)
    #: take effect at the barrier.  It names its ions; only a machine that declares it may run one
    #: (a zone type's `background_cool`), and nothing reaches the ions it cools, or the sites they
    #: stand in, until it is closed (R0).
    background: bool = False

    # --- init --------------------------------------------------------------
    placement: Mapping[str, str] = field(default_factory=dict)
    quanta: Mapping[str, float] = field(default_factory=dict)

    # --- annotations (claims; R9 checks them against the replay) -----------
    t0: float | None = None
    t1: float | None = None
    cost: float | None = None
    steps: int | None = None
    quanta_delta: Mapping[str, float] | None = None
    operating_point: Mapping | None = None

    # --- provenance --------------------------------------------------------
    meta: Mapping = field(default_factory=dict)

    def with_annotations(
        self,
        *,
        t0: float,
        t1: float,
        cost: float,
        steps: int,
        quanta_delta: Mapping[str, float] | None = None,
        operating_point: Mapping | None = None,
    ) -> "Instruction":
        return replace(
            self,
            t0=t0,
            t1=t1,
            cost=cost,
            steps=steps,
            quanta_delta=dict(quanta_delta) if quanta_delta else None,
            operating_point=operating_point,
        )

    def moved_ions(self) -> tuple[str, ...]:
        return tuple(p.ion for p in self.participants)

    def to_json(self) -> dict:
        d: dict = {"type": self.type, "id": self.id}
        if self.cls is not None:
            d["class"] = self.cls
        if self.mode is not None:
            d["mode"] = self.mode
        if self.template is not None:
            d["template"] = dict(self.template)
        if self.participants:
            d["participants"] = [p.to_json() for p in self.participants]
        if self.holds:
            d["holds"] = list(self.holds)
        if self.gate is not None:
            d["gate"] = self.gate
        if self.arity is not None:
            d["arity"] = self.arity
        if self.params:
            d["params"] = [list(p) for p in self.params]
        if self.pairs:
            d["pairs"] = [list(p) for p in self.pairs]
        if self.ions:
            d["ions"] = list(self.ions)
        if self.sites:
            d["sites"] = list(self.sites)
        if self.at:
            d["at"] = list(self.at)
        if self.broadcast:
            d["broadcast"] = True
        if self.background:
            d["background"] = True
        if self.placement:
            d["placement"] = dict(self.placement)
        if self.quanta:
            d["quanta"] = dict(self.quanta)
        for key in ("t0", "t1", "cost", "steps"):
            v = getattr(self, key)
            if v is not None:
                d[key] = v
        if self.quanta_delta:
            d["quanta_delta"] = dict(self.quanta_delta)
        if self.operating_point:
            d["operating_point"] = dict(self.operating_point)
        if self.meta:
            d["meta"] = dict(self.meta)
        return d

    @staticmethod
    def from_json(d: Mapping) -> "Instruction":
        pairs = tuple((_name(a), _name(b)) for a, b in d.get("pairs", ()))
        return Instruction(
            type=_name(d["type"]),
            id=int(d["id"]),
            cls=d.get("class"),
            mode=d.get("mode"),
            template=d.get("template"),
            participants=tuple(Participant.from_json(p) for p in d.get("participants", ())),
            holds=tuple(_name(h) for h in d.get("holds", ())),
            gate=d.get("gate"),
            arity=d.get("arity"),
            params=tuple(tuple(float(x) for x in p) for p in d.get("params", ())),
            pairs=pairs,
            ions=tuple(_name(i) for i in d.get("ions", ())),
            sites=tuple(_name(s) for s in d.get("sites", ())),
            at=tuple(int(x) for x in d.get("at", ())),
            broadcast=bool(d.get("broadcast", False)),
            background=bool(d.get("background", False)),
            placement=dict(d.get("placement", {})),
            quanta=dict(d.get("quanta", {})),
            t0=d.get("t0"),
            t1=d.get("t1"),
            cost=d.get("cost"),
            steps=d.get("steps"),
            quanta_delta=d.get("quanta_delta"),
            operating_point=d.get("operating_point"),
            meta=dict(d.get("meta", {})),
        )


@dataclass
class TSIR:
    """A timed, rule-checkable hardware program."""

    name: str
    arch_spec: str
    instructions: list[Instruction] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)
    meta: dict = field(default_factory=dict)
    #: high-water mark of the identity allocator.
    #:
    #: `Instruction.id` is an IDENTITY, not a position.  It is allocated once, by
    #: `next_id()`, and no pass may reassign it: every join in the system keys on it
    #: (`CycleRecord.instr_id`, `Violation.instr_id`, `ControlRecord.instr_id`,
    #: `Listing.by_id`, the page's `LROW`, `prov.calls_to_instructions`), so an id that
    #: silently re-targets is a handle that lies.  Ids are therefore unique but neither
    #: dense nor monotonic in program order -- position is carried by `Line.index` and
    #: by the frame's own array index, which is where a human-readable address belongs.
    id_seq: int = 0

    # ---------------------------------------------------------------- basics

    def __len__(self) -> int:
        return len(self.instructions)

    def __iter__(self) -> Iterator[Instruction]:
        return iter(self.instructions)

    def add(self, instr: Instruction) -> Instruction:
        self.instructions.append(instr)
        return instr

    def next_id(self) -> int:
        """Allocate a fresh identity.  SIDE-EFFECTING: never call it to peek.

        It used to be `len(self.instructions)`, i.e. a position dressed as a handle.
        That is what let `cooling._rebuild` re-label every instruction and silently
        re-target 1,576 of the 1,578 ids `prov.index_by_line` had handed out.
        """
        nid = self.id_seq
        self.id_seq = nid + 1
        return nid

    def of_type(self, *types: str) -> tuple[Instruction, ...]:
        want = set(types)
        return tuple(i for i in self.instructions if i.type in want)

    def templates(self) -> dict[str, int]:
        """Distinct movement templates -> how many machine cycles each is issued for.

        This is PLAN §1's quantity: rigid rotation should need one template where an
        odd-even sort needs many.  A shift by k is *not* k templates -- it is the same
        unit-hop template driven k times, which is exactly the property that makes one
        broadcast waveform enough -- so the key normalizes to (loop, direction) and the
        value counts unit cycles.  An instruction with explicit participants is keyed by
        its class: variadic participation within one class is still one template (R4).
        """
        out: dict[str, int] = {}
        for i in self.instructions:
            if i.type != "simd":
                continue
            if i.template and i.template.get("kind") == "loop_shift":
                delta = int(i.template["delta"])
                if delta == 0:
                    continue
                sign = "+1" if delta > 0 else "-1"
                key = f"loop_shift:{i.template['loop']}:{sign}"
                out[key] = out.get(key, 0) + abs(delta)
            elif i.template and i.template.get("kind") == "swap_or_stay":
                # one waveform per variation, however the bits are set: the bits are the
                # per-leg switch, not a different template (C2)
                cb = i.template.get("checkerboard")
                key = (f"swap_or_stay:{i.template.get('diagonal')}" if cb is None else
                       f"swap_or_stay:checkerboard:{cb.get('pairing')}:{cb.get('parity')}")
                out[key] = out.get(key, 0) + 1
            elif i.template and i.template.get("kind") == "reorder_or_not":
                out["reorder_or_not"] = out.get("reorder_or_not", 0) + 1
            else:
                key = f"class:{i.cls}"
                out[key] = out.get(key, 0) + 1
        return out

    def ion_names(self) -> tuple[str, ...]:
        for i in self.instructions:
            if i.type == "init":
                return tuple(i.placement)
        return ()

    # ---------------------------------------------------------------- json

    def to_json(self) -> dict:
        return {
            "name": self.name,
            "arch_spec": self.arch_spec,
            "instructions": [i.to_json() for i in self.instructions],
            "metrics": dict(self.metrics),
            "meta": dict(self.meta),
            "id_seq": self.id_seq,
        }

    @staticmethod
    def from_json(d: Mapping) -> "TSIR":
        instrs = [i if isinstance(i, Instruction) else Instruction.from_json(i) for i in d.get("instructions", ())]
        # the migration hook: a document written before `id_seq` existed carries ids
        # that were positions, and positions are already unique, so reinterpreting them
        # as identities is safe -- the allocator just has to resume above the highest.
        seq = (int(d["id_seq"]) if "id_seq" in d
               else max((i.id for i in instrs), default=-1) + 1)
        return TSIR(
            name=str(d["name"]),
            arch_spec=str(d["arch_spec"]),
            instructions=instrs,
            metrics=dict(d.get("metrics", {})),
            meta=dict(d.get("meta", {})),
            id_seq=seq,
        )

    def save(self, path: str | Path, *, indent: int | None = None) -> Path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(self.to_json(), indent=indent) + "\n", encoding="utf-8")
        return p

    @staticmethod
    def load(path: str | Path) -> "TSIR":
        return TSIR.from_json(_document(Path(path).read_text(encoding="utf-8")))


def _document(text: str) -> dict:
    """`json.loads(text)` of a programme, its instructions already made.

    They are read one at a time, and each one's JSON is let go before the next.  Read whole, the JSON
    of a long programme lies between the instructions made from it, and the memory it took cannot be
    given back: 2.7 GB for a programme that holds 0.6."""
    decode, space = json.JSONDecoder().raw_decode, json.decoder.WHITESPACE.match
    at = 0

    def expect(mark: str) -> None:
        nonlocal at
        at = space(text, at).end()
        if text[at:at + 1] != mark:
            raise ValueError(f"no {mark!r} at {at}")
        at = space(text, at + 1).end()

    def more(end: str) -> bool:
        """Whether another item follows, or the list or object ends here."""
        nonlocal at
        at = space(text, at).end()
        if text[at:at + 1] == end:
            at += 1
            return False
        expect(",")
        return True

    doc: dict = {}
    try:
        expect("{")
        while True:
            key, at = decode(text, at)
            expect(":")
            if key == "instructions":
                expect("[")
                doc[key] = made = []
                while True:
                    one, at = decode(text, at)
                    if type(one) is not dict:
                        raise ValueError("an instruction is an object")
                    made.append(Instruction.from_json(one))
                    if not more("]"):
                        break
            else:
                doc[key], at = decode(text, at)
            if not more("}"):
                break
        if space(text, at).end() != len(text) or not all(type(k) is str for k in doc):
            raise ValueError("more than one document")
    except ValueError:
        return json.loads(text)         # no instructions, or not a programme: json reads it, or says what is wrong
    return doc


def validate_program(prog: TSIR) -> list[str]:
    """Shape checks that need no architecture: ids, types, required fields."""
    errors: list[str] = []
    seen: set[int] = set()
    for n, instr in enumerate(prog.instructions):
        where = f"instructions[{n}] (id={instr.id})"
        if instr.type not in INSTRUCTION_TYPES:
            errors.append(f"{where}: unknown type {instr.type!r}")
        if instr.id in seen:
            errors.append(f"{where}: duplicate instruction id")
        seen.add(instr.id)
        if instr.type == "init" and not instr.placement:
            errors.append(f"{where}: init carries no placement")
        if instr.type == "decode" and not instr.ions:
            errors.append(f"{where}: decode names no ions -- it sends the outcomes of ions "
                          f"measured before it")
        if instr.type == "simd":
            if instr.cls is None:
                errors.append(f"{where}: simd carries no class (R4 needs one)")
            if not instr.participants and not instr.template:
                errors.append(f"{where}: simd has neither participants nor a template")
            if instr.mode not in ("intra", "inter"):
                errors.append(f"{where}: simd mode must be 'intra' or 'inter' (R4b)")
            if instr.template:
                errors += [f"{where}: {p}"
                           for p in template_problems(instr.template, instr.participants)]
        if instr.type == "gate":
            # A gate carries either `pairs` (many co-located two-qubit gates driven
            # together), exactly two `ions` (the other spelling of one pair), or exactly
            # one `ion` -- a single-qubit gate.  The one-operand form exists because a
            # compiler from a general circuit has to be able to say "rotate this ion";
            # without it the IR could express an ESM schedule and nothing else.
            if instr.arity == 1:
                if not instr.ions:
                    errors.append(f"{where}: arity=1 gate carries no `ions`")
                if instr.pairs:
                    errors.append(f"{where}: arity=1 gate must not carry `pairs`")
            elif not instr.pairs and len(instr.ions) not in (1, 2):
                errors.append(
                    f"{where}: gate needs `pairs`, two `ions`, or one `ion`")
            if instr.gate is None:
                errors.append(f"{where}: gate carries no gate name")
        if instr.type == "swap":
            if not instr.pairs or instr.ions:
                errors.append(f"{where}: swap carries `pairs`, each two neighbouring ions of one chain")
            if len(instr.at) != 2 or instr.at[1] != instr.at[0] + 1 or instr.at[0] < 1:
                errors.append(f"{where}: swap needs `at`, the two neighbouring positions k, k+1 it "
                              f"exchanges in every chain")
        if instr.at and instr.type in ("gate", "measure", "reset"):
            wide = 2 if instr.type == "gate" and (instr.pairs or (instr.arity != 1 and len(instr.ions) == 2)) else 1
            if len(instr.at) != wide or any(x < 1 for x in instr.at) or list(instr.at) != sorted(set(instr.at)):
                errors.append(f"{where}: `at` names the {wide} chain position(s) each operand reaches, "
                              f"in order, from 1")
    if seen and prog.id_seq <= max(seen):
        # the allocator may never hand out an id that is already alive: `next_id()` is
        # what makes `Instruction.id` an identity, and an allocator that collides turns
        # it back into a position with extra steps.
        errors.append(
            f"id_seq={prog.id_seq} would re-issue a live id (highest in use is "
            f"{max(seen)})")
    if prog.instructions and prog.instructions[0].type != "init":
        errors.append("instructions[0]: a program must open with `init`")
    return errors


def iter_pairs(instr: Instruction) -> Iterable[tuple[str, str]]:
    """The gate's *two-qubit* operand pairs, written as `pairs` or as two `ions`.

    A one-qubit gate yields nothing here, which is what every two-qubit rule wants: R6b
    has no co-location to check, R7 has no pair whose hotter ion sets the error.  Use
    `iter_operands` for the checks that apply to a gate of any arity.
    """
    if instr.arity == 1 or instr.type == "swap":
        return
    if instr.pairs:
        yield from instr.pairs
    elif len(instr.ions) == 2:
        yield (instr.ions[0], instr.ions[1])


def iter_operands(instr: Instruction) -> Iterable[tuple[str, ...]]:
    """Every operand tuple of a gate, of either arity.

    Two-qubit gates come back as pairs, one-qubit gates as singletons.  R6 (does this
    zone permit a gate at all) and R12 (one gate per trap per cycle) are about the
    *operation*, not about its arity, so they read this.
    """
    if instr.arity == 1:
        for ion in instr.ions:
            yield (ion,)
    elif instr.pairs:
        yield from instr.pairs
    elif len(instr.ions) == 2:
        yield (instr.ions[0], instr.ions[1])
    elif len(instr.ions) == 1:
        yield (instr.ions[0],)


def total_participants(instrs: Sequence[Instruction]) -> int:
    return sum(len(i.participants) for i in instrs)
