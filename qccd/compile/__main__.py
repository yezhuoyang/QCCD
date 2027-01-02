"""`python -m qccd.compile CIRCUIT --arch MACHINE -o FOLDER [--rules SET]`

Compile a circuit under a rule set, cool it, and judge the result by every rule of the set.
"""

from __future__ import annotations

import argparse
import sys

from .. import console
from .under_rules import compile_under
from ..ruleset.__main__ import print_report


def main(argv=None) -> int:
    console.plain()
    ap = argparse.ArgumentParser(prog="python -m qccd.compile", description=(
        "Compile a circuit under a rule set, cool it, and judge the result by every rule of the set."))
    ap.add_argument("circuit", help="an OpenQASM 2.0 file")
    ap.add_argument("--arch", required=True, help="the machine: an architecture document")
    ap.add_argument("-o", "--out", required=True, help="the folder everything is written to")
    ap.add_argument("--rules", default="standard", help="a rule set's name, or a .rules file")
    ap.add_argument("--qccdc", default=None, help="the compiler to run (default: the one `qccd toolchain status` shows)")
    a = ap.parse_args(argv)
    try:
        out = compile_under(a.circuit, a.arch, a.rules, a.out, qccdc=a.qccdc)
    except RuntimeError as exc:             # no compiler here, or the machine cannot be handed to it
        print(exc, file=sys.stderr)
        return 2
    if not out["compiled"]:
        print(out["log"][-2000:])
        print("the compiler wrote no programme")
        return 2
    print(f"programme: {out['programme']}")
    return print_report(out["report"])


if __name__ == "__main__":
    sys.exit(main())
