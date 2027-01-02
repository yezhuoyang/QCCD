"""Cool a compiled program's ions often enough for its gates (rules R7 and R7c).

The OCaml compiler writes a program without cooling; `qccd/compile/cooling.py` decides where it goes,
and a second opinion in OCaml about when an ion is too hot to gate would buy nothing.  This is the command:

    python -m qccd.compile.cool ghz8.tsir.json --arch arch/grid9x9.arch.json -o ghz8.cooled.tsir.json
"""

from __future__ import annotations

import argparse

from ..arch import load
from ..cost.models import corrected_model
from ..ir.tsir import TSIR
from .cooling import CoolingPolicy, insert_cooling


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m qccd.compile.cool", description=__doc__.splitlines()[0])
    ap.add_argument("program")
    ap.add_argument("--arch", required=True)
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--table", default="qccdsim_jones")
    ap.add_argument("--objective", default="fastest",
                    choices=["fastest", "coolest", "balanced"],
                    help="which point of each primitive's (us, quanta) curve to take")
    ap.add_argument("--max-gate-quanta", type=float, default=None,
                    help="override the architecture's R7 budget (a sweep axis)")
    args = ap.parse_args(argv)

    arch = load(args.arch)
    prog = TSIR.load(args.program)
    model = corrected_model(args.table, objective=args.objective)

    policy = CoolingPolicy()
    if args.max_gate_quanta is not None:
        policy = CoolingPolicy(max_gate_quanta=args.max_gate_quanta)

    r = insert_cooling(prog, arch, model, policy=policy)
    r.program.save(args.out, indent=None)

    share = 100 * r.cooling_share
    print(f"{prog.name}: {len(prog)} -> {len(r.program)} instructions")
    print(f"  {r.n_cools} global cooling operations, {r.cooling_us / 1000:.2f} ms "
          f"({share:.1f}% of runtime)")
    print(f"  R7 violations {r.r7_violations_before} -> {r.r7_violations_after}")
    print(f"  -> {args.out}")
    # The pass is meant to converge; if it did not, saying so is the whole point of
    # having a number for it.
    return 0 if r.r7_violations_after == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
