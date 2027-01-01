"""A case as a TLA+ specification, for Lamport's model checker TLC.

    python -m qccd.distributed tla ising-4.zip --out ising-4
    java -cp tla2tools.jar tlc2.TLC -config ising-4/Case.cfg ising-4/Case.tla

`tla/Distributed.tla` is the machine that `lean/Machine.lean` specifies: every unit and every link a
process, `Init /\\ [][Next]_vars /\\ WF`.  `Case.tla` gives it the programs of one case.  TLC then goes
through every way in which the processes can interleave.  It finds the same properties that Lean
proves, by other means, and one more: the machine implements the circuit, by a refinement mapping
(`tla/Circuit.tla`).  The number of states grows with every unit, so this is for small cases.
"""
from __future__ import annotations

from pathlib import Path

from .program import Gate, lower, split

__all__ = ["write", "case_module"]

HERE = Path(__file__).with_name("tla")
CONFIG = """SPECIFICATION Spec
CONSTANTS Proc <- CaseProc  Prog <- CaseProg  Gates <- CaseGates  Before <- CaseBefore
INVARIANTS OneIon NoGuessing NeverStuck
PROPERTIES Terminates ImplementsCircuit
CHECK_DEADLOCK FALSE
"""


def _value(x) -> str:
    if isinstance(x, dict):
        return "[" + ", ".join(f"{k} |-> {_value(v)}" for k, v in x.items()) + "]"
    if isinstance(x, set):
        return "{" + ", ".join(sorted(map(_value, x))) + "}"
    if isinstance(x, tuple):
        return "<<" + ", ".join(map(_value, x)) + ">>"
    return f'"{x}"' if isinstance(x, str) else str(x)


def _before(p) -> tuple[dict[int, int], dict[int, set]]:
    """Statement -> number of its gate, and the gates each gate waits for: on every qubit the last one that
    changed it and, for a gate that changes it, those that have read it since."""
    number, wait, changed, readers = {}, {}, {}, {}
    for i, s in enumerate(p.body):
        if isinstance(s, Gate):
            g = number[i] = len(number) + 1
            reads, target = split(s.name, s.args)
            wait[g] = {changed[a.qubit] for a in s.args if a.qubit in changed}
            for a in reads:
                readers.setdefault(a.qubit, set()).add(g)
            if target is not None:
                wait[g] |= readers.pop(target.qubit, set()) - {g}
                changed[target.qubit] = g
    return number, wait


def case_module(c, tickets: dict[int, int]) -> str:
    """The programs of a case.  `tickets`: the place of every pair in the queues for ports and lines."""
    p, shares, lanes = c.p, c.p.shares, c.machine["lanes"]
    number, before = _before(p)
    stmt = [i for _, i in lower(p)]
    channel = {frozenset((a, b)): f"channel {x}" for a, b, x in p.links}
    port = lambda e, u: f"M{u} port {c.hw.ports[e][0 if u == shares[e].src else 1]}"  # noqa: E731

    def step(o, u) -> dict:
        e = o.pair
        if o.kind == "try":
            s = shares[e]
            return dict(op="make", pair=e, ticket=tickets[e], ports={port(e, s.src), port(e, s.dst)},
                        lines={channel[frozenset((s.src, s.dst))],
                               *(f"M{v} lane {lanes[v][c.hw.ports[e][i]]}" for i, v in enumerate((s.src, s.dst)))})
        if o.kind == "reset":
            return dict(op="reset", pair=e, port=port(e, u))
        if o.kind == "send":
            return dict(op="send", bit=o.bit, to=f"M{o.peer}")
        if o.kind == "await":
            return dict(op="await", bit=o.bit)
        if o.kind == "gate":                       # the herald's sign comes with the pair itself
            told = o.cond if o.cond and o.cond[1] != "sign" else ()
            return dict(op="gate", gate=number.get(stmt[o.event], 0) if o.cond is None and o.event is not None else 0,
                        needs=told)
        return dict(op=o.kind, pair=e)

    progs = {f"M{u}": [step(o, u) for o in ops] for u, ops in c.net.units.items()}
    progs |= {f"M{a}--M{b}": [step(o, None) for o in ops if o.kind != "deliver"] for (a, b), ops in c.net.links.items()}
    names = {k: "Program" + "".join(x if x.isalnum() else "_" for x in k) for k in progs}
    lists = "".join(f"{names[k]} == <<\n  " + ",\n  ".join(map(_value, v)) + ">>\n" for k, v in progs.items())
    which = "\n  [] ".join(f"p = {_value(k)} -> {n}" for k, n in names.items())
    return (f"---- MODULE Case ----\n\\* {c.p.machine}: written by `python -m qccd.distributed tla`\nEXTENDS Distributed\n"
            f"{lists}CaseProc == {_value(set(progs))}\nCaseProg == TLCEval([p \\in CaseProc |->\n  CASE {which}])\n"
            f"CaseGates == 1..{len(number)}\nCaseBefore == TLCEval({_value(tuple(before.values()))})\n====\n")


def write(folder: Path, c, tickets: dict[int, int]) -> Path:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for name in ("Distributed", "Circuit"):
        (folder / f"{name}.tla").write_text((HERE / f"{name}.tla").read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
    (folder / "Case.tla").write_text(case_module(c, tickets), encoding="utf-8", newline="\n")
    (folder / "Case.cfg").write_text(CONFIG, encoding="utf-8", newline="\n")
    return folder
