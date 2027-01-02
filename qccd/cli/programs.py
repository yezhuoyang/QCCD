"""Commands about a program on a machine: replay it, list it, take back a design from the browser."""

from __future__ import annotations

import json
from pathlib import Path

from ..api import Machine
from ..arch import Architecture
from ..author.program_listing import disassemble, quanta_trace, render
from ..compile import CoolingPolicy, insert_cooling
from ..cost import t1_metrics, t2_metrics
from ..ir import TSIR
from ..verify import verify
from ..verify.control import control_trace
from ..verify.replay import ReplayError
from ..viz import render_html
from .common import load_machine, model_of, program_for


def cmd_run(args) -> int:
    arch = load_machine(args.device)
    # A `.tsir.json` written by the browser, or one of the built-in builders.  Without
    # this the escape hatch the design tool prints -- "download both and run this" -- is a
    # promise the CLI cannot keep: `run` had no way to load a program from a file at all.
    prog = (TSIR.load(args.tsir) if getattr(args, "tsir", None)
            else program_for(arch, args.program, args.k or ""))
    model = model_of(args)

    if args.cool and model.models_heating:
        result = insert_cooling(prog, arch, model, policy=CoolingPolicy())
        prog = result.program
        print(f"cooling: inserted {result.n_cools} global operations, "
              f"{result.cooling_us / 1000:.1f} ms, R7 "
              f"{result.r7_violations_before} -> {result.r7_violations_after}")

    try:
        report = verify(prog, arch, model)
    except ReplayError as exc:
        print(f"{arch.name}  x  {prog.name}: the replay stopped")
        print(f"  {exc}")
        return 1
    res = report.result
    t1 = t1_metrics(prog, arch, res)
    rules = report.rules.summary()

    print(f"{arch.name}  x  {prog.name}   [{model.name} model]")
    print(f"  instructions   {len(prog)}   cycles {len(res.cycles)}")
    print(f"  total_cost     {res.total_cost:,.0f}")
    print(f"  total_steps    {res.total_steps:,}")
    if model.models_time:
        t2 = t2_metrics(arch, res, model)
        print(f"  runtime        {res.total_us / 1000:,.2f} ms")
        print(f"  quanta/ion     {t2.quanta_per_data_ion_total:,.1f}  "
              f"peak {res.peak_quanta:,.1f}")
        if t2.cooling_us:
            print(f"  cooling        {t2.cooling_us / 1000:,.2f} ms "
                  f"({100 * t2.cooling_us / res.total_us:.1f}%)")
    print(f"  contacts       {res.n_gate_pairs}")
    if t1.contact_batch_limit:
        print(f"  batch util     {t1.contact_batch_utilization:.2f} / "
              f"{t1.contact_batch_limit}")
    print(f"  templates      {t1.n_movement_templates}  {t1.movement_templates}")
    print(f"  rules passed   {' '.join(rules['passed']) or '(none)'}")
    print(f"  rules failed   {' '.join(rules['failed']) or '(none)'}")
    if rules["failed"]:
        for v in report.rules.violations[:3]:
            print(f"    {v}")

    if args.html:
        # a programme file on its own: no certificate names the circuit behind it
        path = render_html(arch, prog, res, model, args.html, source=None,
                           max_frames=args.max_frames,
                           stage3d=getattr(args, "stage3d", "auto"))
        print(f"  wrote          {path}")
    if args.json:
        Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json).write_text(
            json.dumps(report.summary(), indent=2, default=str), encoding="utf-8")
        print(f"  wrote          {args.json}")
    return 0 if report.ok() else 1


def cmd_listing(args) -> int:
    """Disassemble the hardware program: one line per instruction, folded by round."""
    arch = load_machine(args.device)
    prog = program_for(arch, args.program, args.k or "")
    model = model_of(args)
    if args.cool and model.models_heating:
        prog = insert_cooling(prog, arch, model, policy=CoolingPolicy()).program

    res = quanta = None
    if not args.claims:
        res = verify(prog, arch, model, check_metrics=False).result
        if model.models_heating:
            quanta = quanta_trace(prog, arch, model)

    ctl = None
    if args.control:
        trace = control_trace(prog, arch, model)
        ctl = trace.by_id()
        print(f"control: {len(trace.records)} instructions -> "
              f"{len(trace.table)} distinct control states"
              + (f"; hops varied on {len(trace.varies)}" if trace.varies else ""))
        for r in trace.table:
            print(f"  {r.type:8s} {str(r.cls or '-'):12s} {r.driver:11s} "
                  f"{r.action:14s} {r.channels_engaged:4d}/{r.channels_total:<5d} ch  "
                  f"{r.sites_acting:4d}/{r.sites_total:<4d} moving  "
                  f"{r.sites_held:4d} held  "
                  f"{100 * r.duty:5.1f}% duty  "
                  f"{'drivable' if r.feasible else ('NOT DRIVABLE' if r.feasible is False else 'not judged')}")
        print()

    listing = disassemble(prog, arch, res=res, model=model, quanta=quanta,
                          fold=args.fold, with_control=args.control, control=ctl)
    if args.json:
        Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json).write_text(json.dumps(listing.to_json(), indent=1,
                                              default=str), encoding="utf-8")
        print(f"wrote {args.json}")
        return 0
    print(render(listing, depth=args.depth, cursor_id=args.at,
                 limit=args.limit, header=not args.no_header))
    return 0


def cmd_open(args) -> int:
    """`qccd open` -- THE RETURN LEG.

    A design leaves for the browser as `<name>.arch.json` (+ `<name>.tsir.json`); this
    brings it back, runs the FULL 23-rule verifier over it, and prints the verdicts the
    page said it could not compute.  Without it `qccd studio` is a one-way door and the
    Report pane's grey "not checked here" register never clears.
    """
    src = Path(args.file)
    doc = json.loads(src.read_text(encoding="utf-8"))
    prog_path = args.tsir
    studio_calls = None
    if str(doc.get("kind", "")) == "qccd.studio":
        # a studio artifact: the architecture and the programme travel together, and the
        # programme travels as RECORDS rather than as compiled TSIR -- so re-running it
        # here goes through `Program.apply_calls`, the whitelist dispatcher, and exercises
        # the same authoring verbs the browser used rather than a second reader.
        arch = Architecture.from_json(doc["arch"])
        studio_calls = (doc.get("program") or {}).get("calls") or None
    else:
        arch = Architecture.from_json(doc)
    model = model_of(args)
    if prog_path:
        prog = TSIR.load(prog_path)
    elif studio_calls:
        m = Machine(arch)
        # `apply_calls` refuses a statement the toolchain cannot run BEFORE any replay
        # (an unknown node, a method outside the whitelist): one diagnosis line, not a
        # traceback -- this is the return leg of a design tool
        try:
            prog = m.program(src.stem, provenance="off").apply_calls(studio_calls).build()
        except (ReplayError, ValueError) as exc:
            print(f"{arch.name}: the programme was refused")
            print(f"  {exc}")
            return 1
    elif not arch.device.nodes:
        # a snapshot of an empty canvas: there is nothing to replay and nothing to build a
        # programme on, and saying so beats the StopIteration `walk` raises on no nodes
        print(f"{arch.name}: an empty machine -- nothing to replay")
        print("  nodes 0  segments 0  loops 0")
        return 0
    else:
        prog = program_for(arch, args.program, args.k or "")
    # A programme a HUMAN wrote can be unexecutable, not merely illegal -- an ion declared
    # at a site it is not on stops the replay dead.  Print it as the refusal it is; a
    # traceback is not a diagnosis, and this is the return leg of a design tool.
    try:
        report = verify(prog, arch, model)
    except ReplayError as exc:
        print(f"{arch.name}  x  {prog.name}: the replay stopped")
        print(f"  {exc}")
        return 1
    rules = report.rules.summary()
    print(f"{arch.name}  x  {prog.name}   [{model.name} model]")
    print(f"  nodes {len(arch.device.nodes)}  segments {len(arch.device.segments)}  "
          f"loops {len(arch.device.loops)}")
    print(f"  instructions   {len(prog)}   cycles {len(report.result.cycles)}")
    print(f"  total_cost     {report.result.total_cost:,.0f}")
    print(f"  total_steps    {report.result.total_steps:,}")
    print(f"  runtime        {report.result.total_us / 1000:,.2f} ms")
    print(f"  rules passed   {' '.join(rules['passed']) or '(none)'}")
    print(f"  rules failed   {' '.join(rules['failed']) or '(none)'}")
    print(f"  rules skipped  {' '.join(sorted(rules['skipped'])) or '(none)'}")
    for v in report.rules.violations[:10]:
        print(f"    {v}")
    if args.html:
        # a programme file on its own: no certificate names the circuit behind it
        path = render_html(arch, prog, report.result, model, args.html, source=None,
                           max_frames=args.max_frames)
        print(f"  wrote          {path}")
    return 0 if report.ok() else 1


def add(sub) -> None:
    """Declare this module's commands."""
    p_run = sub.add_parser("run", help="replay a program on a machine and report")
    p_run.add_argument("device")
    p_run.add_argument("--tsir", default=None, metavar="PATH",
                       help="a .tsir.json (e.g. one the browser exported) to run "
                            "instead of a built-in program")
    p_run.add_argument("--program", default="rotate",
                       choices=["deck", "rotate", "oddeven", "walk"])
    p_run.add_argument("--k", default="", help="shift amount for rotate/oddeven")
    p_run.add_argument("--model", default="corrected", choices=["deck", "corrected"])
    p_run.add_argument("--table", default="qccdsim_jones",
                       help="primitive table (PLAN 3.2)")
    p_run.add_argument("--cool", action="store_true", help="insert cooling for R7/R7c")
    p_run.add_argument("--html", default=None, help="write a self-contained page here")
    p_run.add_argument("--stage3d", default="auto", choices=["auto", "always", "never"],
                       help="whether the page carries the 3D stage (0.6 MB): auto gives "
                            "it to a machine built in layers only (docs/PLAN-3d.md)")
    p_run.add_argument("--json", default=None, help="write the report here")
    p_run.add_argument("--max-frames", type=int, default=20000)
    p_run.set_defaults(run=cmd_run)

    p_list = sub.add_parser("listing", aliases=["disasm"],
                            help="disassemble a program: one line per instruction")
    p_list.add_argument("device")
    p_list.add_argument("--program", default="rotate",
                        choices=["deck", "rotate", "oddeven", "walk"])
    p_list.add_argument("--k", default="")
    p_list.add_argument("--model", default="corrected", choices=["deck", "corrected"])
    p_list.add_argument("--table", default="qccdsim_jones")
    p_list.add_argument("--cool", action="store_true")
    p_list.add_argument("--fold", default=None,
                        choices=["round", "group", "batch", "phase", "check", "flat"],
                        help="which meta key to fold on (default: the coarsest present)")
    p_list.add_argument("--depth", type=int, default=1,
                        help="0 = section summaries only, 1 = lines, 2 = sub-folds")
    p_list.add_argument("--at", type=int, default=None,
                        help="mark this instruction id with a cursor")
    p_list.add_argument("--limit", type=int, default=None,
                        help="stop after N sections")
    p_list.add_argument("--claims", action="store_true",
                        help="show the program's own cost claims, not the replay's")
    p_list.add_argument("--control", action="store_true",
                        help="what the control plane is doing on every machine cycle")
    p_list.add_argument("--no-header", action="store_true")
    p_list.add_argument("--json", default=None, help="write the structured listing here")
    p_list.set_defaults(run=cmd_listing)

    p_open = sub.add_parser("open", help="verify a design the browser produced")
    p_open.add_argument("file", help="a .arch.json or a .qccd.json studio artifact")
    p_open.add_argument("--tsir", default=None, help="the programme to run on it")
    p_open.add_argument("--program", default="rotate")
    p_open.add_argument("--k", default="")
    p_open.add_argument("--model", default="corrected", choices=["deck", "corrected"])
    p_open.add_argument("--table", default="qccdsim_jones")
    p_open.add_argument("--html", default=None)
    p_open.add_argument("--max-frames", type=int, default=20000)
    p_open.set_defaults(run=cmd_open)
