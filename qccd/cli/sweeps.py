"""Commands that run an analysis over the values of one design knob."""

from __future__ import annotations

from pathlib import Path

from .common import machine_file


def cmd_analyses(args) -> int:
    """What the tool can run, and what each one's knobs are."""
    from ..analysis import ANALYSES

    for key in sorted(ANALYSES):
        d = ANALYSES[key].describe()
        print(f"{key}  ({d['name']})")
        print(f"  {d['summary']}")
        print(f"  knobs:   {', '.join(_flat_keys(d['setup']))}")
        print(f"  outputs: {', '.join(d['data_labels'])}")
        print()
    return 0


def _flat_keys(setup, prefix=""):
    out = []
    for k, v in setup.items():
        if isinstance(v, dict) and v:
            out += _flat_keys(v, f"{prefix}{k}.")
        else:
            out.append(f"{prefix}{k}={v!r}" if not prefix else f"{prefix}{k}")
    return out


def _parse_values(raw: str):
    """`0:1:0.25` is a range; otherwise a comma list. Numbers where they parse."""
    def num(x):
        try:
            return int(x) if x.strip().lstrip("-").isdigit() else float(x)
        except ValueError:
            return x.strip()

    if ":" in raw:
        try:
            lo, hi, step = (float(x) for x in raw.split(":"))
            n = int(round((hi - lo) / step))
        except (ValueError, ZeroDivisionError):
            n = -1
        if n < 0:
            raise SystemExit(f"{raw!r} is not a range: write lo:hi:step, with a step that leads from lo to hi")
        # ROUND TO THE STEP'S OWN PRECISION. `0 + 3*0.2` is 0.6000000000000001, which is
        # the correct float and a terrible axis label; the sweep key is printed verbatim.
        places = max(len(x.split(".")[1]) if "." in x else 0 for x in raw.split(":"))
        return [round(lo + i * step, places + 2) for i in range(n + 1)]
    return [num(x) for x in raw.split(",")]


def cmd_sweep(args) -> int:
    """Vary one knob and print the curve -- the question an architect actually asks."""
    from ..analysis import get_analysis

    try:
        cls = get_analysis(args.analysis)
    except KeyError as exc:
        raise SystemExit(exc.args[0]) from None
    setup = {"device": str(machine_file(args.device))}
    if args.model:
        setup["model"] = args.model
    for pair in args.set or ():
        k, _, v = pair.partition("=")
        node = setup
        parts = k.split(".")
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = _parse_values(v)[0]
    a = cls(**setup)

    values = _parse_values(args.values)
    try:
        r = a.sweep(args.key, values)          # a value that fails is a row of the result; this is the knob's name
    except KeyError as exc:
        raise SystemExit(exc.args[0]) from None
    print(f"{args.analysis} on {args.device}: {args.key} over "
          f"{len(values)} settings")
    print(r.table())
    for f in r.failures:
        print(f"  {args.key}={f.value!r} failed: {f.error}")
    if args.json:
        import json as _json
        Path(args.json).write_text(
            _json.dumps(r.as_dict(), indent=1, default=str), encoding="utf-8")
        print(f"  wrote {args.json}")
    return 0


def add(sub) -> None:
    """Declare this module's commands."""
    p_analyses = sub.add_parser("analyses", help="what analyses exist, and their knobs")
    p_analyses.set_defaults(run=cmd_analyses)

    p_sweep = sub.add_parser("sweep", help="vary one design knob and print the curve")
    p_sweep.add_argument("analysis",
                         help="reach | budget | field (see `qccd analyses`)")
    p_sweep.add_argument("device")
    p_sweep.add_argument("key", help="the knob, dotted for nested (scale.junction)")
    p_sweep.add_argument("values",
                         help="comma list, or lo:hi:step for a range")
    p_sweep.add_argument("--model", choices=["deck", "corrected"], default=None)
    p_sweep.add_argument("--set", action="append", metavar="KEY=VALUE",
                         help="fix another knob for the whole sweep; repeatable")
    p_sweep.add_argument("--json", default=None)
    p_sweep.set_defaults(run=cmd_sweep)
