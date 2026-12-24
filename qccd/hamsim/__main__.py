"""The four layers of a Hamiltonian simulation, from a terminal (docs/hamsim-languages.md).

    python -m qccd.hamsim check  H.ham C.lq P.qec          every check of every layer; a failure names its line
    python -m qccd.hamsim lower  H.ham C.lq P.qec [-o F]   write the logical circuit again from the Hamiltonian
                                                           (C.lq's design is kept: its blocks, where each spin starts)
    python -m qccd.hamsim gates  H.ham C.lq P.qec [-o F]   one step as OpenQASM, every instruction through its protocol
    python -m qccd.hamsim show   H.ham                     the Hamiltonian as read: terms, product-formula layers
    python -m qccd.hamsim step   ENTRY [--traps N]         design a ring for one whole Trotter step of a catalogue
                                                           entry, compile and judge it, write its record (minutes)

A file name without a folder is looked for in qccd/hamsim/programs/ when it is not in the
current folder.  The exit status is 0 when everything passes.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from .lang import compile as comp
from .lang import ham as hamlang
from .lang import stack
from .lang.lex import LangError


def _where(name: str) -> str:
    return str(Path(name).resolve()) if Path(name).exists() else str(stack.PROGRAMS / name)


def _load(a):
    return stack.load(_where(a.ham), _where(a.lq), _where(a.qec))


def _report(st, out=sys.stdout) -> bool:
    P = stack.payload(st)
    ok = True
    for L in P["layers"]:
        bad = [c for c in L["checks"] if not c["ok"]]
        print(f"{L['title']} ({L['file']}): {len(L['checks']) - len(bad)} of {len(L['checks'])} checks pass", file=out)
        for c in L["checks"]:
            if not c["ok"] or "-v" in sys.argv:
                at = f"line {c['line']}: " if c["line"] else ""
                print(f"  {'ok  ' if c['ok'] else 'FAIL'} {at}{c['claim']}" + (f" -- {c['how']}" if c["how"] else ""), file=out)
        ok = ok and not bad
    return ok and st.ok


def _emit(text: str, path: str | None):
    if path:
        Path(path).write_text(text, encoding="utf-8", newline="\n")
        print(f"wrote {path}")
    else:
        sys.stdout.write(text)


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(prog="python -m qccd.hamsim", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("check", "lower", "gates"):
        p = sub.add_parser(name)
        p.add_argument("ham")
        p.add_argument("lq")
        p.add_argument("qec")
        p.add_argument("-v", action="store_true", help="list the checks that pass too")
        if name != "check":
            p.add_argument("-o", "--out")
        if name == "lower":
            p.add_argument("--merge", action="store_true", help="a second-order formula merged: a layer that follows itself is played "
                                                                "once, at the whole angle (first { } repeat N - 1 { } last { })")
    p = sub.add_parser("show")
    p.add_argument("ham")
    p = sub.add_parser("step")
    p.add_argument("entry")
    p.add_argument("--traps", type=int, help="the ring's traps (default: the entry's machine's)")
    p.add_argument("--iters", type=int, default=4000, help="moves of the placement search")
    p.add_argument("--polish", type=int, default=300, help="moves judged on the whole step")
    p.add_argument("--again", action="store_true", help="compile the record's own plan again, without a search")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "step":
            from . import catalogue as cg, machine as mc
            cat = cg._private()[2] + cg.ENTRIES
            e = next((x for x in cat if x.id == a.entry), None)
            if e is None:
                print(f"no entry {a.entry} ({', '.join(x.id for x in cat)})", file=sys.stderr)
                return 2
            inst = next(i for i in cg.INSTANCES + cg._private()[1] if i.id == e.instance)
            rec = mc.record(e.machine[1], bool(e.restricted)) if a.again and e.machine else None
            named = re.fullmatch(r"cyclone(\d+)_n\d+", e.machine[1] if e.machine else "")
            traps = a.traps or (int(named.group(1)) if named else 0)
            if not traps:
                print(f"{a.entry} names no ring: say --traps", file=sys.stderr)
                return 2
            res = mc.compile_step(cg.stack_of(e, inst), traps, private=bool(e.restricted),
                                  plan=rec["plan"] if rec else None, iters=a.iters, polish=a.polish, log=print)
            print(f"{res['point']}: {res['T_ms'] / 1000.0:.2f} s a step, {res['instructions']:,} instructions, "
                  f"{res['ions']} ions, {res['rules']} rules, failed: {res['rules_failed'] or 'none'}")
            return 1 if res["rules_failed"] else 0
        if a.cmd == "show":
            h = hamlang.parse(stack.read(_where(a.ham)))
            print(f"{h.n} spins on a {h.lattice.kind}; {len(h.terms)} terms; {h.steps or 1} steps")
            for i, L in enumerate(h.layers(), 1):
                print(f"  layer {i}: {L.letters} on {len(L.terms)} terms" + (f" (group {L.group + 1})" if L.group is not None else ""))
            return 0
        if a.cmd == "lower":
            from .lang import qec as qeclang
            h = hamlang.parse(stack.read(_where(a.ham)))
            q = qeclang.parse(stack.read(_where(a.qec)))
            _emit(comp.lower(h, q, comp.head_of(stack.read(_where(a.lq))), merge=a.merge), a.out)
            return 0
        st = _load(a)
        if a.cmd == "check":
            ok = _report(st)
            if ok:
                c = st.gate_counts()
                print(f"one step: {len(st.lq.body)} logical instructions, {c.get('cx', 0):,} physical CNOTs")
            return 0 if ok else 1
        if not _report(st, sys.stderr):
            return 1
        text, _ = comp.qasm(st.lowered(), st.qec, title=f"{st.lq_file}: one step")
        _emit(text, a.out)
        return 0
    except LangError as e:
        print(f"line {e.line}, column {e.col}: {e.reason}", file=sys.stderr)
        return 1
    except FileNotFoundError as e:
        print(f"no such file: {e.filename}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
