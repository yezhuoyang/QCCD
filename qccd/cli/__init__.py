"""`python -m qccd` -- the toolchain front end.

A programmable design tool for trapped-ion QCCD: describe a machine declaratively, load or
generate a program for it, replay and rule-check it, get a resource report, and render the
whole thing to one self-contained HTML page.

    python -m qccd machines                     what architectures exist, and their cost
    python -m qccd show ring144_24v            one machine in detail
    python -m qccd arch ring144_24v            the ARCHITECTURE as a program you can read
    python -m qccd listing ring144_24v --program deck --depth 0
                                               the HARDWARE PROGRAM, disassembled
    python -m qccd run ring144_24v --html out/ring.html
    python -m qccd demo                        every machine, every program, one index page
    python -m qccd phys ring144_24v            the ELECTRODES it implies, and their DRC
    python -m qccd gds ring144_24v -o ring.gds the same metal, for a fab tool

The machine / program / verify / report / view split is deliberate: a machine description is
independent of the program, a program is independent of the cost model, and the verifier
judges both. Swapping any one of the three is a flag, not a code change.
"""

from __future__ import annotations

import argparse

from . import cert, demo, machines, metal, pages, programs, sweeps


def build_parser() -> argparse.ArgumentParser:
    """Every command, each declared by the module that runs it."""
    ap = argparse.ArgumentParser(prog="qccd", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for module in (machines, metal, programs, sweeps, pages, demo, cert):
        module.add(sub)
    return ap


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    return args.run(args)
