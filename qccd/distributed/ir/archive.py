"""A compiled case as one file, and the commands that write and check it.

    python -m qccd.distributed compile ising.ham machine.json --out ising.zip --page ising.html
    python -m qccd.distributed verify ising.zip
    python -m qccd.distributed tla ising.zip --out ising          (for the model checker TLC, `tla.py`)

The zip holds the case's texts (`model.ham`, `circuit.qasm`, `machine.dqc`, `units.net`), the
machine it was compiled for (`machine.json`) and `whole-machine.json`: every unit's hardware program,
the clock, and Lean's verdict.  `verify` believes none of it: it checks each text against the one
above it, reads the hardware program back, runs Lean and the simulation again and checks the
hardware rules.
"""
from __future__ import annotations

import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from .case import compile_case, open_case
from .page import _checks, receipt
from .proof import tickets

__all__ = ["save", "load", "examine", "report"]

BUNDLE = "whole-machine.json"
TEXTS = dict(ham="model.ham", source="circuit.qasm", dqc="machine.dqc", net="units.net")


def save(path, bundle: dict, machine: dict) -> Path:
    """The zip; the same case gives the same bytes."""
    files = {name: bundle["ir"][k] for k, name in TEXTS.items() if k in bundle["ir"]}
    files["machine.json"] = json.dumps(machine, indent=2) + "\n"
    files[BUNDLE] = json.dumps(bundle, separators=(",", ":"))
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(path, "w", ZIP_DEFLATED) as z:
        for name, text in files.items():
            z.writestr(ZipInfo(name), text.encode(), compress_type=ZIP_DEFLATED)
    return path


def load(path) -> dict:
    with ZipFile(path) as z:
        bundle = json.loads(z.read(BUNDLE))
        for k, name in TEXTS.items():
            if (name in z.namelist()) != (k in bundle["ir"]) or k in bundle["ir"] and z.read(name).decode() != bundle["ir"][k]:
                raise ValueError(f"{name} is not the text the hardware program was compiled from: compile it")
    return bundle


def examine(bundle: dict, said: dict | None = None) -> dict:
    """Every check of a case.  `said` is Lean's verdict and the simulation, made here if not given."""
    from ..whole_machine import assemble, corrected_model, judge
    from .readback import run

    arch, prog, _, ids = assemble(bundle)
    c = open_case(bundle, prog, ids)
    said = said or receipt(c)
    checks = _checks(c, run(c.hw, c.p, c.net), said)
    rules = judge(arch, prog, corrected_model())
    broken = [r for r in rules["results"] if r["verdict"] == "fails"]
    checks["hw"] = [dict(ok=not broken, claim=f"The hardware rules hold (rule set `{rules['ruleset']}`)", line=None,
                         how=", ".join(f"{r['id']}: {r.get('count')} times" for r in broken) or
                         f"{sum(r['verdict'] == 'holds' for r in rules['results'])} rules on {len(prog.instructions)} instructions")]
    return dict(case=c, said=said, checks=checks, ok=all(r["ok"] for rows in checks.values() for r in rows))


def report(got: dict) -> str:
    titles = dict(ham="Hamiltonian", src="Circuit", dqc="Distributed circuit", net="Unit programs", hw="Hardware program")
    out = []
    for k, title in titles.items():
        if got["checks"].get(k):
            out.append(title)
            out += [f"  {'ok  ' if r['ok'] else 'FAIL'} {r['claim']}" + (f" (line {r['line']})" if r["line"] and not r["ok"] else "")
                    + f"\n         {r['how']}" for r in got["checks"][k]]
    return "\n".join(out)


def add_commands(commands) -> None:
    c = commands.add_parser("compile", help="compile a circuit or a Hamiltonian onto several units, down to moving ions")
    c.add_argument("program", type=Path, help="an OpenQASM 2 circuit or a Hamiltonian (.ham)")
    c.add_argument("machine", type=Path, help="the units, their loading ports and the links between them (JSON)")
    c.add_argument("--dqc", type=Path, help="a distributed circuit to use in the place of the compiler's")
    c.add_argument("--seed", type=int, default=1, help="the factories' luck and the readouts")
    c.add_argument("--out", type=Path, required=True, help="the case, as a zip")
    c.add_argument("--page", type=Path, help="also write its design page")
    v = commands.add_parser("verify", help="check a compiled case again, from its texts to its pulses")
    v.add_argument("case", type=Path)
    v.add_argument("--page", type=Path, help="also write its design page")
    t = commands.add_parser("tla", help="write a compiled case as a TLA+ specification, for the model checker TLC")
    t.add_argument("case", type=Path)
    t.add_argument("--out", type=Path, required=True, help="the folder of the specification")


def run(args) -> int:
    if args.command == "tla":
        from ..whole_machine import assemble
        from . import readback, tla

        bundle = load(args.case)
        _, prog, _, ids = assemble(bundle)
        c = open_case(bundle, prog, ids)
        folder = tla.write(args.out, c, tickets(readback.run(c.hw, c.p, c.net)))
        print(f"java -cp tla2tools.jar tlc2.TLC -config {folder / 'Case.cfg'} {folder / 'Case.tla'}")
        return 0
    if args.command == "compile":
        machine = json.loads(args.machine.read_bytes())
        bundle = compile_case(args.program.stem, args.program.read_text(encoding="utf-8"), machine, seed=args.seed,
                              dqc=args.dqc.read_text(encoding="utf-8") if args.dqc else None)
        got = examine(bundle)
        bundle["verdict"] = got["said"]
        save(args.out, bundle, machine)
    else:
        bundle = load(args.case)
        got = examine(bundle)
        if bundle.get("verdict") != got["said"]:
            print("the verdict kept in the file differs from the one just made; the one just made counts")
            bundle["verdict"] = got["said"]
    print(report(got))
    print(f"{bundle['ir']['ends'] / 1e6:.2f} ms on the machine's clock")
    if args.page:
        from ..whole_machine import render_bundle

        name = got["case"].p.machine
        render_bundle(bundle, args.page, title=name, lede=f"{name}: compiled and checked from its circuit to its pulses")
    return 0 if got["ok"] else 1
