"""A broken copy of a good programme, for learning what a rule catches.

The Debug page's tutorial teaches a rule by showing it at work twice: on a programme that keeps
it (a Goal 3 program as compiled), and on a copy broken on purpose in the one way the rule is
there to catch.  A rule that holds on both has not been tested; one that fails on both is
wrong.  This module makes the broken copy, from whatever program is open:

    break_program(arch, program, "parity", "wise")   -> the copy, the step that breaks, the story

Every fault is a change a compiler could make by mistake -- most of them the same mistake,
**running two steps as one** when the machine can broadcast only one waveform, one pair parity,
one laser angle, one chain position at a time -- and the search keeps the first place in the
programme where that change breaks the rule (judged by the grader's own evaluator, the same as
the page's Check).  Nothing else of the programme moves.
"""

from __future__ import annotations

import copy
import json
import re
from dataclasses import dataclass
from typing import Any, Callable, Iterator

from .session import DebugError, open_documents

__all__ = ["FAULTS", "Fault", "break_program", "faults_for"]


@dataclass(frozen=True)
class Fault:
    id: str
    rule: str            #: the rule this fault is there to break
    title: str           #: what the broken copy is, in a few words
    story: str           #: what was done and why the machine cannot do it ({a}, {b}: the steps merged)
    families: tuple      #: the machines it makes sense on
    edit: str            #: "merge" (two adjacent steps run as one), "retune" (one pulse of a layer at
                         #: the next layer's angle) or "drop" (one swap instruction left out)
    pick: Callable[[dict, dict], int]   #: how good a candidate (a, b) is: 0 not one, higher first
    clean: tuple = ()    #: rules the copy should still keep, so the lesson is about one rule
    fits: Callable[[Any, int], bool] | None = None   #: from the good programme's replay: is place k a clean one?


def _ions(i: dict) -> set:
    out = set(i.get("ions") or ())
    out |= {p["ion"] for p in i.get("participants") or ()}
    out |= set((i.get("template") or {}).get("toward") or ())
    return out


def _crossing(i: dict) -> bool:
    """Whether two of a step's ions trade places (an exchange)."""
    moves = {(p["from"], p["to"]) for p in i.get("participants") or ()}
    return any((b, a) in moves for a, b in moves)


_WISE = re.compile(r"^wise_h(\d)_([ab])$")


def _parity(a: dict, b: dict) -> int:
    """Two halves the same way, one of each parity (a merge half of even pairs and one of odd
    pairs, say): merged, the even and the odd zones would play two motions in one step."""
    ma, mb = _WISE.match(str(a.get("class") or "")), _WISE.match(str(b.get("class") or ""))
    if not (ma and mb) or ma.group(1) == mb.group(1) or ma.group(2) != mb.group(2):
        return 0
    return 1


def _layer(a: dict, _b: dict | None = None) -> int:
    """A layer of single-ion rotations, every pulse at one angle, on two ions or more."""
    if a.get("type") != "gate" or a.get("gate") != "R" or len(a.get("ions") or ()) < 2:
        return 0
    ps = {json.dumps(p) for p in a.get("params") or ()}
    return 1 if len(ps) == 1 else 0


def _next_angle(ins: list, k: int):
    """The angle of the next rotation layer after step k that plays another one."""
    own = json.dumps((ins[k].get("params") or [None])[0])
    for b in ins[k + 1:k + 40]:
        if b.get("type") == "gate" and b.get("gate") == "R":
            for q in b.get("params") or ():
                if json.dumps(q) != own:
                    return list(q)
    return None


def _same_pulse(a: dict, b: dict) -> int:
    """Two single-ion pulse steps at one angle: merged, they differ in nothing but where."""
    if a.get("type") != "gate" or b.get("type") != "gate" or a.get("gate") != "R" or b.get("gate") != "R":
        return 0
    # one angle in both teaches it plainest; a program packed already (every layer as full as its rules
    # allow) may have none such left, and then any two pulse steps will do
    pa = {json.dumps(p) for p in a.get("params") or ()}
    return 2 if pa and pa == {json.dumps(p) for p in b.get("params") or ()} else 1


_EXCHANGE = re.compile(r"^(swap_or_stay|reorder_or_not|wise_)")


def _moves(a: dict, b: dict) -> int:
    """Two plain transport steps (no exchange): merged, two waveforms in one step."""
    if a.get("type") != "simd" or b.get("type") != "simd" or "template" in a or "template" in b:
        return 0
    if _EXCHANGE.match(str(a.get("class") or "")) or _EXCHANGE.match(str(b.get("class") or "")):
        return 0
    if _crossing(a) or _crossing(b):
        return 0
    return 2 if len(a.get("participants") or ()) == 1 and len(b.get("participants") or ()) == 1 else 1


def _apart(s, k: int) -> bool:
    """Steps k and k+1 pulse ions at different chain positions in different traps (the replay of
    the good programme says where each pulse is): merged, they break R34 and nothing else."""
    a, b = s._ops(k), s._ops(k + 1)
    sa, sb = {str(o.site.id) for o in a if o.site is not None}, {str(o.site.id) for o in b if o.site is not None}
    pa, pb = {repr(o.facts.get("pattern")) for o in a}, {repr(o.facts.get("pattern")) for o in b}
    return bool(sa and sb) and not (sa & sb) and pa != pb


def _swap(a: dict, _b: dict | None = None) -> int:
    """A physical swap that brings an ion to the end of its chain before it leaves."""
    return 1 if a.get("type") == "swap" else 0


FAULTS: dict[str, Fault] = {f.id: f for f in (
    Fault("parity", "W2", "an even-pair step and an odd-pair step run as one",
          "Steps {a} and {b} were one step of even pairs (zone 0 with 1, 2 with 3, ...) and one of odd "
          "pairs (1 with 2, 3 with 4, ...). The broken copy runs them as one step, so the even and the odd "
          "DACs would have to play two different waveforms at once.",
          ("WISE",), "merge", _parity),
    Fault("angles", "W10", "a rotation layer with one pulse at another angle",
          "Step {a} was a layer of single-qubit rotations, every ion at one angle. The broken copy gives one "
          "of its ions the angle of the next layer, as if part of two layers had been run as one; but a WISE "
          "layer broadcasts one gate at one angle across the chip.",
          ("WISE",), "retune", _layer),
    Fault("positions", "R34", "pulses at two chain positions in one laser step",
          "Steps {a} and {b} each pulsed the ions at one position of their chains. The broken copy pulses "
          "both at once, but a broadcast laser reaches one chain position in a step.",
          ("Cyclone", "Grid", "Helios", "Conveyor", "C2LR"), "merge", _same_pulse, ("R12",), _apart),
    Fault("broadcast", "R22", "two different motions in one transport step",
          "Steps {a} and {b} moved ions with two different motions, one after the other. The broken copy "
          "moves them in one step, but under broadcast control every ion moving in a step makes the same "
          "motion.",
          ("Grid", "Helios", "Conveyor"), "merge", _moves),
    Fault("unpaid", "R42", "an ion leaves from inside its chain without the swap that brings it out",
          "Step {a} was a physical swap: two neighbours of a chain exchanged places (200 us), bringing an "
          "ion to the end of its chain before it left. The broken copy leaves the swap out, so the ion "
          "leaves from inside its chain, past an ion that stays, which no trap can do.",
          ("Cyclone", "Grid"), "drop", _swap),
)}


def faults_for(family: str) -> list[str]:
    return [f.id for f in FAULTS.values() if family in f.families]


def _candidates(prog: dict, fault: Fault, good=None) -> Iterator[tuple[int, dict]]:
    """(place, edited programme) for every place the fault could go, best first, in programme order."""
    ins = prog["instructions"]
    ranked: list[tuple[int, int]] = []
    for k in range(len(ins) - (1 if fault.edit == "merge" else 0)):
        a = ins[k]
        if a.get("type") == "init":
            continue
        if fault.edit == "merge":
            b = ins[k + 1]
            if a.get("type") != b.get("type") or _ions(a) & _ions(b):
                continue
            r = fault.pick(a, b)
        else:
            r = fault.pick(a, None)
        if r and fault.edit == "retune" and _next_angle(ins, k) is None:
            r = 0
        if r and fault.fits is not None and good is not None:
            try:                                  # a place the good replay says fits comes first
                r += 10 if fault.fits(good, k) else 0
            except Exception:
                pass
        if r:
            ranked.append((-r, k))
    for neg, k in sorted(ranked):
        out = copy.deepcopy(prog)
        a = out["instructions"][k]
        if fault.edit == "merge":
            b = out["instructions"].pop(k + 1)
            if a["type"] == "simd":
                a["participants"] = list(a.get("participants") or ()) + list(b.get("participants") or ())
            else:
                a["ions"] = list(a.get("ions") or ()) + list(b.get("ions") or ())
                if a.get("params") is not None and b.get("params") is not None:
                    a["params"] = list(a["params"]) + list(b["params"])
            a.setdefault("meta", {})["broken"] = f"steps {k + 1} and {k + 2} run as one"
        elif fault.edit == "retune":
            ps = [list(q) for q in a.get("params") or ()]
            ps[-1] = _next_angle(out["instructions"], k)
            a["params"] = ps
            a["meta"] = {**(a.get("meta") or {}), "broken": "one pulse at another angle"}
        else:
            out["instructions"].pop(k)
            if k < len(out["instructions"]):
                nxt = out["instructions"][k]
                nxt["meta"] = {**(nxt.get("meta") or {}), "broken": "the swap before it left out"}
        yield k, out


def break_program(arch: Any, program: Any, fault: str, rules: Any = None, *, model: Any = None,
                  tries: int = 24) -> dict:
    """The programme with one fault put in: the first place where it breaks the fault's rule.

    Returns `{"program": <TSIR JSON text>, "step": k, "rule": id, "fault": id, "title": ...,
    "story": ...}`, where step k (from 1) is the step of the copy where the rule fails.  `rules`
    is the rule set the page judges by; a rule it does not carry is judged from the website's
    catalogue.  Raises DebugError when the programme has no place for this fault."""
    f = FAULTS.get(fault)
    if f is None:
        raise DebugError(f"no fault {fault!r}: {', '.join(FAULTS)}")
    arch_doc = json.loads(arch) if isinstance(arch, str) else arch
    prog = json.loads(program) if isinstance(program, str) else program
    arch_text = json.dumps(arch_doc)
    from ..ruleset import catalogue
    from ..ruleset import load as load_rules
    in_set = False
    if isinstance(rules, str) and rules:
        try:
            in_set = f.rule in load_rules(rules).ids
        except Exception:
            in_set = False
    own = None
    if not in_set:
        r = next((x for x in catalogue().rules if x.id == f.rule), None)
        if r is None:
            raise DebugError(f"the catalogue has no rule {f.rule}")
        when = f"\n  when {r.when_text}" if r.when_text else ""
        own = f'assert {f.rule} "{r.title}"{when}:\n{r.text.rstrip().rstrip(";")};'
    good = None
    if f.fits is not None:
        try:
            good = open_documents(arch_text, json.dumps(prog), model, name="good")
        except Exception:
            good = None
    tried, dirty, fallback = 0, 0, None
    for k, out in _candidates(prog, f, good):
        tried += 1
        if tried > tries:
            break
        text = json.dumps(out)
        try:
            s = open_documents(arch_text, text, model, name="broken copy")
            res = s.check(rules if in_set else None, own, only=[f.rule] if in_set else None)
            hit = next((x for x in res["rules"] if x["id"] == f.rule and x["verdict"] == "fails"), None)
            if hit is None:
                continue
            keep = [r for r in f.clean if in_set and r in load_rules(rules).ids]
            if keep and s.check(rules, None, only=keep)["failing"]:
                if fallback is None:
                    fallback = (k, text, hit)
                dirty += 1
                if dirty >= 3:                    # no clean place near the start: this one will do
                    break
                continue
        except Exception:                                   # the copy does not replay: not this place
            continue
        return _found(f, k, text, hit, rules if in_set else "the catalogue")
    if fallback is not None:                          # it breaks another rule as well: still the lesson
        return _found(f, *fallback, rules if in_set else "the catalogue")
    raise DebugError(f"this programme has no place where {f.title} breaks {f.rule} "
                     f"(looked at {tried} candidate{'s' if tried != 1 else ''})")


def _found(f: Fault, k: int, text: str, hit: dict, judged_by: str) -> dict:
    step = next((x.get("step") for x in hit.get("failures") or () if x.get("step")), k + 1)
    return {"program": text, "step": step, "rule": f.rule, "fault": f.id, "title": f.title,
            "story": f.story.format(a=k + 1, b=k + 2), "merged": [k + 1, k + 2] if f.edit == "merge" else [k + 1],
            "judged_by": judged_by}
