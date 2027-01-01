"""The checker as a design page calls it: JSON text in, JSON text out.

A page of this pipeline lets its reader edit the programs and check them again where they are read
(the Layers view, `qccd/viz/js/layers.js`).  The page runs this module in the browser, on the
runtime the Debug page serves; `bundle()` is every source file it needs.

    request   {"texts": {"ham"?, "src", "dqc", "net"},
               "was": the same, as last checked,
               "lower": bool,       write every program below the first changed one again
               "machine", "plain", "ran"}      (`page.payload`'s `edit.base`)
    answer    the page's layers (`page.texts`), with "texts" (as checked), "ok" and a "note"

A text that does not read, a gate in the wrong unit, a copy that is never closed, a unit that waits
for ever: each comes back as a failed check on its layer, with its line.  Nothing raises.

The page's machine goes on running the programs the page was published with.  The note says whether
its pulses do the edited programs too; `python -m qccd.distributed compile` makes a page that runs them.
"""
from __future__ import annotations

import json
from pathlib import Path

from . import hamiltonian, page
from .check import Programs, _match, passes, plain, read_qasm
from .distribute import NoRoom
from .program import (Event, Operand, ProgramError, lower, make_net, name_steps, parse_dqc, parse_net, port_names,
                      print_dqc, print_net)
from .schedule import best, plan

__all__ = ["check", "bundle", "FILES"]

#: package markers are written empty: the real ones import the whole compiler
_EMPTY = ("qccd/__init__.py", "qccd/distributed/__init__.py")
_OWN = ("__init__", "program", "matrices", "check", "distribute", "schedule", "hamiltonian", "page", "web")


def _files() -> tuple[str, ...]:
    from ...hamsim.lang.web import FILES as LANG            # the Hamiltonian's language and its cards

    return tuple(dict.fromkeys((*_EMPTY, *LANG, *(f"qccd/distributed/ir/{m}.py" for m in _OWN))))


def bundle() -> dict[str, str]:
    """{path: source}, as the page's worker writes them before importing this module."""
    from ...hamsim.lang.web import bundle as lang

    root = Path(__file__).resolve().parents[3]
    return {**lang(), **{rel: "" if rel in _EMPTY else (root / rel).read_text(encoding="utf-8").replace("\r\n", "\n")
                         for rel in _files() if rel not in lang()}}


ORDER = ("ham", "src", "dqc", "net")


def _head(p) -> tuple:
    return p.machine, tuple(p.units), tuple(p.homes), tuple(p.links)


def _lower(texts: dict, was: dict, machine: dict, read) -> None:
    """Write every program below the first one that changed.  A changed first line of the distributed
    circuit (which unit holds which qubit) distributes the circuit again, for that placement."""
    changed = [k for k in ORDER if k in texts and texts[k] != was.get(k)]
    top = changed[0] if changed else next(k for k in ORDER if k in texts)
    if top == "ham":
        texts["src"] = hamiltonian.circuit(texts["ham"])
    p = parse_dqc(texts["dqc"] if top == "dqc" else was["dqc"])
    if top != "net":
        if top != "dqc" or _head(p) != _head(parse_dqc(was["dqc"])):
            width, source = read(texts["src"])
            if width != len(p.homes):
                raise NoRoom(f"the units hold {len(p.homes)} qubits and the circuit has {width}: say in the distributed "
                             "circuit which unit holds each, then compile")
            planned = best(source, dict(machine, links=p.links), p.homes)
            texts["dqc"] = print_dqc(planned.p)
        else:
            planned = plan(p, machine, keep=True)
        texts["net"] = print_net(make_net(planned.p, port_names(planned.p, machine["names"], planned.ports), planned.order))


def _note(ran, p) -> str:
    """Do the pulses of this page do the edited programs?"""
    events = [Event(op, u, e, q, o, label, tuple(Operand(*a) for a in args)) for op, u, e, q, o, label, args in ran]
    miss = _match(events, [e for e, _ in lower(p)], lambda a, b: passes(a, b, p.shares))
    return ("The animation runs the published programs. " +
            ("It does your programs too: the steps are the same, up to exchanges that change nothing." if not miss else
             "Yours do other steps: <code>python -m qccd.distributed compile</code> makes a page that runs them."))


def check(request: str) -> str:
    req = json.loads(request)
    texts = {k: str(v).replace("\r\n", "\n") for k, v in req["texts"].items() if k in ORDER}
    bad: dict[str, list[dict]] = {k: [] for k in ORDER}

    def circuit(text):
        width, source = read_qasm(text)
        return width, plain(source) if req.get("plain") else source

    if req.get("lower"):
        try:
            _lower(texts, req.get("was") or {}, req["machine"], circuit)
            texts = {k: v.rstrip("\n") for k, v in texts.items()}
        except (ProgramError, ValueError) as e:
            bad["dqc"].append(page.row(False, "The compiler can distribute this circuit", getattr(e, "reason", str(e))))

    got: dict = {}
    for k, read in (("ham", hamiltonian.circuit), ("src", circuit), ("dqc", parse_dqc), ("net", parse_net)):
        if k in texts:
            try:
                got[k] = read(texts[k])
            except (ProgramError, ValueError) as e:
                bad[k].append(page.row(False, "It reads as a program", getattr(e, "reason", str(e)),
                                       getattr(e, "line", None) or None))
    checks = {k: list(v) for k, v in bad.items()}
    links, note = {}, "The animation runs the published programs."
    if {"src", "dqc", "net"} <= got.keys():
        width, source = got["src"]
        p = got["dqc"]
        try:
            if width != len(p.homes):
                raise ProgramError(0, f"the units hold {len(p.homes)} qubits and the circuit has {width}")
            c = Programs(text=texts["src"], source=source, p=p, dqc=texts["dqc"], net=name_steps(got["net"], p),
                         units=texts["net"], ham=texts.get("ham") if "ham" in got else None)
            for k, rows in page.text_checks(c, req["machine"]).items():
                checks[k] += rows
            if c.ham:
                checks["ham"] += hamiltonian.check(c.ham, source, width, whole=0)
            links = page.texts(c, checks)[0]
            if "ham" in texts and not c.ham:
                links["layers"].insert(0, page.layer("ham", texts["ham"], checks["ham"]))
            if all(r["ok"] for rows in checks.values() for r in rows):
                note = _note(req["ran"], p)
        except (ProgramError, ValueError) as e:
            checks["dqc"].append(page.row(False, "It holds together", getattr(e, "reason", str(e)),
                                          getattr(e, "line", None) or None))
    out = links or dict(v=1, layers=[page.layer(k, texts[k], checks[k]) for k in ORDER if k in texts], links={},
                        hints=page.HINTS, cols=["dqc", "net", "hw"], machine=req["machine"]["name"], view="")
    return json.dumps(dict(out, note=note, texts=texts, ok=all(r["ok"] for x in out["layers"] for r in x["checks"])),
                      separators=(",", ":"))
