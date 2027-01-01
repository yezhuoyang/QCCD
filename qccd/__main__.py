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
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from qccd.api import DeviceBuilder, Machine  # noqa: E402
from qccd.arch import Architecture, load  # noqa: E402
from qccd.compile import CoolingPolicy, build, insert_cooling  # noqa: E402
from qccd.cost import corrected_model, deck_model, t1_metrics, t2_metrics  # noqa: E402
from qccd.cost.hardware import hardware_report  # noqa: E402
from qccd.ir import TSIR  # noqa: E402
from qccd.arch.listing import architecture_listing, round_trip_check  # noqa: E402
from qccd.ir.import_deck import DeckMissing  # noqa: E402
from qccd.ir.listing import disassemble, quanta_trace, render  # noqa: E402
from qccd.verify.control import control_trace  # noqa: E402
from qccd.verify import replay, verify  # noqa: E402
from qccd.verify.replay import ReplayError  # noqa: E402
from qccd.viz import render_html  # noqa: E402
from qccd.viz.render import build_view_model  # noqa: E402

ARCH_DIR = ROOT / "arch"
OUT = ROOT / "out"
HTML = ROOT / "visualizer_24_ancillas_24_junctions_standalone.html"


# --------------------------------------------------------------------------- programs
#
# All program construction lives in `qccd.compile.programs` so the CLI, the examples,
# the tests and the compiler build movement the same way. Two implementations of "rotate
# the loop" is how a platform starts reporting two numbers for the same thing.


def program_for(arch: Architecture, kind: str, spec: str = "") -> TSIR:
    """Build a program by name.  See `qccd.compile.programs` for what each one is."""
    if kind == "deck":
        try:
            return build(arch, "deck", html_path=HTML)
        except DeckMissing as exc:
            raise SystemExit(str(exc)) from None
    k = int(spec) if spec else None
    if kind == "walk":
        return build(arch, "walk", k or 4)
    return build(arch, kind, k)


# --------------------------------------------------------------------------- commands


def cmd_devices(args) -> int:
    print(f"{'device':22s} {'generator':11s} {'nodes':>6s} {'traps':>6s} {'junc':>5s} "
          f"{'corner':>6s} {'ions':>6s} {'DACs':>6s} {'electrodes':>10s}  wiring")
    print("-" * 104)
    for p in sorted(ARCH_DIR.glob("*.arch.json")):
        arch = load(p)
        s = arch.device.summary()
        hw = hardware_report(arch)
        print(f"{arch.name:22s} {s['generator']:11s} {s['n_nodes']:6d} {hw.n_traps:6d} "
              f"{s['n_junction_nodes']:5d} {s['n_corners']:6d} {hw.total_capacity:6d} "
              f"{hw.dacs:6d} {hw.electrodes:10d}  {hw.scheme}")
    print()
    print("DAC count is the headline: a broadcast scheme keeps it flat in array size,")
    print("a direct scheme pays one per electrode.  `show <machine>` for the breakdown.")
    return 0


def cmd_show(args) -> int:
    arch = _load(args.device)
    dev = arch.device
    s = dev.summary()
    hw = hardware_report(arch)
    print(f"{arch.name}")
    if arch.description:
        print(f"  {arch.description}")
    print()
    print(f"  generator        {s['generator']}{dict(s['params'])}")
    print(f"  nodes            {s['n_nodes']}  ({s['n_sites']} sites)")
    print(f"  segments         {s['n_segments']}")
    print(f"  loops            {s['n_loops']}  {list(dev.loops)}")
    print(f"  degree histogram {s['degree_histogram']}")
    print(f"  junctions (>=3)  {s['n_junction_nodes']}")
    print(f"  corners / bends  {s['n_corners']} / {s['n_bends']}")
    print(f"  ion capacity     {hw.total_capacity}")
    print()
    print("  hardware")
    for k in ("scheme", "electrodes", "switches", "dacs", "dacs_broadcast",
              "dacs_compensation"):
        print(f"    {k:20s} {getattr(hw, k)}")
    print(f"    {'dacs per trap':20s} {hw.dacs_per_trap:.4f}")
    for n in hw.notes:
        print(f"    - {n}")
    if hw.over_budget:
        print("    OVER BUDGET:", "; ".join(hw.over_budget))
    print()
    print("  primitive tables ", list(arch.primitives.tables()))
    print("  simd classes     ", list(arch.simd_classes))
    return 0


def cmd_arch(args) -> int:
    """Print the architecture as the Python program that rebuilds it."""
    arch = _load(args.device)
    model = deck_model() if args.model == "deck" else corrected_model(args.table)
    listing = architecture_listing(
        arch, mode=args.mode, policy=None if args.no_policy
        else getattr(model, "policy", None), verify=args.verify,
        max_channel_lines=args.max_channels)
    if args.json:
        Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json).write_text(json.dumps(listing.to_json(), indent=1, default=str),
                                   encoding="utf-8")
        print(f"wrote {args.json}")
        return 0
    if args.source:
        print(listing.source(), end="")
    else:
        print(listing.text(notes=not args.no_notes, numbers=args.numbers,
                           width=args.width))
    if args.verify:
        ok = listing.round_trip
        print(f"// round-trip {'verified' if ok else 'FAILED'}"
              + ("" if ok else ": " + "; ".join(listing.round_trip_diff[:4])))
        return 0 if ok else 1
    if args.at:
        rows = listing.lines_for(args.at)
        print(f"# {args.at} is declared or referenced at record(s) "
              + (", ".join(str(r) for r in rows) if rows else "(none)"))
    return 0


def cmd_run(args) -> int:
    arch = _load(args.device)
    # A `.tsir.json` written by the browser, or one of the built-in builders.  Without
    # this the escape hatch the design tool prints -- "download both and run this" -- is a
    # promise the CLI cannot keep: `run` had no way to load a program from a file at all.
    prog = (TSIR.load(args.tsir) if getattr(args, "tsir", None)
            else program_for(arch, args.program, args.k or ""))
    model = deck_model() if args.model == "deck" else corrected_model(args.table)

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
    arch = _load(args.device)
    prog = program_for(arch, args.program, args.k or "")
    model = deck_model() if args.model == "deck" else corrected_model(args.table)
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


DEMO = [
    ("ring144_24v", "deck", "corrected", True,
     "the shipped 24-ancilla schedule under the corrected physics, with cooling"),
    ("ring144_24v", "deck", "deck", False,
     "the same schedule under the deck's own model -- reproduces 397184 / 8808"),
    ("cyclone_base", "rotate", "corrected", False,
     "base Cyclone: rigid rotation, no junction on the loop"),
    ("cyclone_base", "oddeven", "corrected", False,
     "the same realignment by odd-even sort, for contrast"),
    ("h2_racetrack", "rotate", "corrected", False,
     "Quantinuum H2: a linear trap with periodic boundary conditions"),
    ("ladder_2x72", "walk", "corrected", False,
     "the deck's rails-and-highways ladder (p.5): rungs are the computing region"),
    ("cyclone_dual_loop", "rotate", "corrected", False,
     "deck p.12: data loop still, ancilla loop rotating"),
    ("grid9x9", "walk", "corrected", False,
     "baseline grid QCCD: traps on the wires, X-junctions at the lattice points"),
    ("deck_unit_cell", "walk", "corrected", False,
     "the deck's own unit-cell array -- same geometry as grid9x9, broadcast wiring"),
    ("stationary_chain", "walk", "corrected", False,
     "one trap, no transport: the breakeven baseline"),
]


def cmd_verify(args) -> int:
    """The hand-checkable examples: small enough to confirm by counting on screen."""
    sys.path.insert(0, str(ROOT / "examples"))
    import verifiable_examples

    return verifiable_examples.main()


def cmd_studio(args) -> int:
    """`qccd studio` -- the design tool, as ONE self-contained page.

    `--tsir`/`--qasm` open it on a COMPILED program with its circuit beside it, which is
    the shape debugging a compiler actually takes: the animation says where the ions are,
    the Program pane says which instruction is executing, and the Circuit pane says which
    statement of the user's QASM that instruction is discharging -- or, while the machine
    is only shuttling, which statement it is travelling towards. Clicking a statement
    jumps to the instruction that discharges it.

    The join is checked before it is drawn: every gate witness in the certificate must
    agree with the stamp on the instruction it names, or `qccd.ir.source_map` raises. A
    page that showed an unverified correspondence would be worse than one that showed
    none, because it would be believed.

    Not a second page kind.  `render_html` is already a renderer over `(arch, prog)`, and
    `(empty arch, empty prog)` became a legal pair the moment `Architecture.from_json`
    started testing for the PRESENCE of `nodes` rather than its truthiness.  What the
    studio changes is two PARAMETERS: it starts from an empty explicit machine, and it
    carries every `arch/*.arch.json` as a template so the start gallery has nine physics
    packages to offer rather than a pair.
    """
    model = deck_model() if args.model == "deck" else corrected_model(args.table)
    # THE SCALE.  Node positions are lattice units and carry no length; the nanometres
    # live in the technology sidecar, exactly as `qccd phys` reads them.  The studio
    # loaded none at all, so nothing on its page could be measured -- a design tool for
    # hardware in which no distance and no angle had a value.  Default rather than
    # optional: `surface_default` is the reference process built from the collaborator's
    # own rule defaults, and it is isotropic, so a page that says nothing about its
    # process still says something true about its proportions.
    from .phys.tech import load_technology
    from .viz.scale import DEFAULT_TECH
    # `getattr`, because `cmd_tutorial` builds this Namespace by hand out of the arguments
    # IT takes and cannot know about every flag the studio parser grows.  The default is
    # the renderer's own, so the tutorial page measures in the same process the studio
    # does rather than in whatever this line happened to name.
    tech = load_technology(getattr(args, "tech", None) or DEFAULT_TECH)
    source = None
    if args.tsir:
        prog = TSIR.load(args.tsir)
        # `arch_spec` is whatever the producer wrote: the compiler records the path it
        # was given, the Python builders record a bare device name.  Both are common,
        # so both resolve -- and neither is invented when it does not exist.
        arch = _load(args.seed) if args.seed else _load(str(_arch_of(prog)))
        if args.qasm:
            source = _compiled_source(args, prog)
    elif args.seed:
        arch = _load(args.seed)
        prog = program_for(arch, args.program, args.k or "") if args.program else \
            TSIR(name="empty", arch_spec=str(args.seed))
    else:
        # A REAL control block, not an empty one.  `Machine.blank_device` declares
        # `primitives: {}` and `control: {}`, and a device with no `shuttle_segment` curve
        # cannot be priced at all -- the first `run()` dies with
        # `KeyError: architecture declares no 'shuttle_segment' curve`.  The empty canvas
        # therefore seeds from a TEMPLATE, so capability 4 is reachable from capability 1.
        m = Machine.from_device(DeviceBuilder("explicit").build(),
                                name=args.name, template=args.template)
        arch = m.arch
        prog = TSIR(name="empty", arch_spec=args.name)
    report = verify(prog, arch, model)
    path = render_html(arch, prog, report.result, model, args.out,
                       tech=tech,
                       stage3d=getattr(args, "stage3d", "auto"),
                       kicker="QCCD STUDIO",
                       open_pane=getattr(args, "open_pane", None),
                       headline=(f"{arch.name} - {prog.name}" if args.tsir
                                 else f"{arch.name} - design"),
                       lede=(f"a compiled program, step by step: {len(prog)} hardware "
                             f"instructions against "
                             f"{len(source['ops'])} circuit statements"
                             if source else
                             # a seeded page describes its device (the renderer falls
                             # back to `arch.description`); only the blank canvas
                             # carries the onboarding sentence
                             None if args.seed else
                             "an empty canvas: build a machine, write a test programme, "
                             "and see what can and cannot be checked here"),
                       template_stems="*" if args.all_templates else None,
                       max_frames=args.max_frames,
                       source=source)
    print(f"  scale         {tech.name}: {tech.nm_per_unit_x.nm / 1000:g} x "
          f"{tech.nm_per_unit_y.nm / 1000:g} um per lattice unit, "
          f"{tech.n_dc_pairs} DC pairs per site")
    print(f"wrote {path}  ({path.stat().st_size:,} bytes, "
          f"{len(arch.device.nodes)} nodes, {len(prog)} instructions)")
    if source:
        print(f"  circuit       {source['name']}: {len(source['ops'])} statements, "
              f"{len(source['realises'])} instructions discharge one, "
              f"{len(source['toward'])} shuttle towards one, "
              f"{len(source['after'])} clear up after one")
    return 0


def cmd_tutorial(args) -> int:
    '''`qccd tutorial` -- the studio page with its course, plus the compiled companion
    page Part D steps through, in one directory with relative links between them.

    The browser cannot run the compiler, so the course's compiled lesson lives on a page
    built from a shipped artifact (`micro.qasm` on `grid9x9`, with its certificate); the
    studio page links to it by file name.  Both pages carry the whole course.
    '''
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    common = dict(seed=None, name="studio", template=None, program=None, tsir=None,
                  qasm=None, cert=None, k="", model=args.model, table=args.table,
                  all_templates=True, max_frames=args.max_frames, open_pane="L")
    cmd_studio(argparse.Namespace(out=str(out / "studio.html"), **common))
    # the compiled programme ships with the repository (`Compiler/examples/micro/`); a newer
    # one from the compiler's own build directory wins when there is one
    from qccd.viz.course import MICRO_QASM, matrix_file
    tsir, qasm = matrix_file("micro_grid9x9.cooled.tsir.json"), MICRO_QASM
    if tsir.exists() and qasm.exists():
        cmd_studio(argparse.Namespace(**{**common, "out": str(out / "micro_grid9x9.html"),
                                         "tsir": str(tsir), "qasm": str(qasm)}))
    else:
        missing = (tsir if not tsir.exists() else qasm).relative_to(ROOT).as_posix()
        print(f"  companion page skipped: {missing} is missing from this copy of the "
              f"repository; the same page is at https://qccd.academy/micro_grid9x9.html")
    return 0


def _arch_of(prog) -> Path:
    """The machine a compiled program names, as a path that exists.

    `arch_spec` is a free-text field and its producers disagree: the compiler records the
    path it was handed (`arch/grid9x9.arch.json`), the Python builders record a bare name
    (`grid9x9`). Rather than pick a winner, resolve both -- and refuse rather than fall
    back to some default, because opening a compiled program against the WRONG machine
    would replay, would draw, and would be nonsense.
    """
    spec = str(prog.arch_spec or "")
    for cand in (Path(spec), ROOT / spec,
                 ARCH_DIR / f"{Path(spec).name.split('.')[0]}.arch.json"):
        if cand.suffix and cand.is_file():
            return cand
    raise SystemExit(
        f"the program names machine {spec!r}, which is not a file and is not in "
        f"{ARCH_DIR}; pass --seed <arch.json>")


def _compiled_source(args, prog):
    """The circuit pane's payload, or a refusal that says which file is missing.

    The certificate is looked for beside the program rather than demanded, because the
    compiler always writes the two together -- but it is never GUESSED at loosely: an
    unexpected filename asks for `--cert` instead of picking a certificate that might
    belong to a different compilation.
    """
    from .ir.source_map import build as build_source

    cert_path = Path(args.cert) if args.cert else None
    if cert_path is None:
        stem = Path(args.tsir).name
        for suffix in (".cooled.tsir.json", ".tsir.json"):
            if stem.endswith(suffix):
                cert_path = Path(args.tsir).with_name(
                    stem[: -len(suffix)] + ".qcert.json")
                break
    if cert_path is None or not cert_path.exists():
        raise SystemExit(
            f"--qasm needs the compiler certificate; "
            f"{'no --cert given and none found beside ' + str(args.tsir) if cert_path is None else str(cert_path) + ' does not exist'}")
    return build_source(prog, json.loads(cert_path.read_text(encoding="utf-8")),
                        args.qasm)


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
    model = deck_model() if args.model == "deck" else corrected_model(args.table)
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


def cmd_reach(args) -> int:
    """What the machine can do, before anyone writes a programme for it."""
    from .analysis import reach_report

    arch = load(ARCH_DIR / f"{args.device}.arch.json")
    model = deck_model() if args.model == "deck" else corrected_model()
    r = reach_report(arch, model, metric=args.metric)
    print(f"{arch.name}  [{r.model} model, distances in {r.metric}]")
    print(f"  {r.n_sites} traps   R7 gate budget {r.budget:g} quanta")
    if r.diameter_pair:
        print(f"  widest separation between gate-capable traps: {r.diameter:.3f} "
              f"({r.diameter_pair[0]} to {r.diameter_pair[1]})")
    worst = sorted(((v["cool"][0], k, v["cool"][1]) for k, v in r.nearest.items()),
                   reverse=True)[:6]
    print("  furthest from a cooler:")
    for d, site, via in worst:
        d_s = "unreachable" if d == float("inf") else f"{d:.3f}"
        print(f"    {site:<12} {d_s:>12}   nearest {via or '-'}")
    if r.stranded:
        print(f"  STRANDED ({len(r.stranded)}): {', '.join(r.stranded[:12])}"
              + (" ..." if len(r.stranded) > 12 else ""))
    for n in r.notes:
        print(f"  {n}")
    if args.json:
        import json as _json
        Path(args.json).write_text(_json.dumps(r.as_dict(), indent=1), encoding="utf-8")
        print(f"  wrote {args.json}")
    return 0


def cmd_phys(args) -> int:
    """The electrodes a machine implies, and whether they can be fabricated.

    Everything printed here is derived: no architecture file declares a polygon, and the
    only authored input is the technology sidecar, whose every dimension carries a source.
    """
    from .phys.build import build_layout
    from .phys.drc import check as drc_check
    from .phys.tech import load_technology

    arch = load(ARCH_DIR / f"{args.device}.arch.json")
    tech = load_technology(args.tech)
    layout = build_layout(arch, tech)
    summary = layout.summary()

    box = summary["bbox_nm"]
    print(f"{arch.name}  [{tech.name}]")
    print(f"  {summary['n_polys']} polygons from {summary['n_cells']} cells placed "
          f"{summary['n_insts']} times")
    if box:
        print(f"  die {(box[2] - box[0]) / 1e6:.3f} x {(box[3] - box[1]) / 1e6:.3f} mm")
    for role, n in summary["polys_by_role"].items():
        print(f"    {role:<16} {n}")
    for note in summary["notes"]:
        print(f"  - {note}")
    for r in layout.refused:
        print(f"  REFUSED {r.kind} {r.owner}: {r.reason}")

    report = drc_check(layout, arch)
    print()
    print(report.text(limit=args.limit))

    if args.svg:
        from .phys.svg import write_svg
        write_svg(layout, args.svg)
        print(f"\n  wrote {args.svg}")
    if args.html:
        # The studio page with the metal under it.  A device still needs a programme to
        # render at all, and an empty one is a legal programme.
        from .phys.svg import metal_view_model
        prog = TSIR(name="empty", arch_spec=arch.name)
        model = corrected_model()
        rep = verify(prog, arch, model)
        view = build_view_model(arch, prog, rep.result, model)
        metal = metal_view_model(layout, width=view["layout"]["W"],
                                 height=view["layout"]["H"])
        out = render_html(arch, prog, rep.result, model, args.html, source=None,
                          tech=tech,
                          kicker="ELECTRODES",
                          headline=f"{arch.name} - {tech.name}",
                          lede=f"{summary['n_polys']} derived electrodes, true to scale, "
                               f"under the schematic they came from",
                          metal=metal)
        print(f"  wrote {out}")
    if args.json:
        import json as _json
        Path(args.json).write_text(
            _json.dumps({"layout": summary, "drc": report.as_dict()}, indent=1),
            encoding="utf-8")
        print(f"  wrote {args.json}")
    return 0


def cmd_gds(args) -> int:
    """Write the derived electrodes as GDSII, which a fab tool can open."""
    from .phys.build import build_layout
    from .phys.gds import read_gds, write_gds
    from .phys.tech import load_technology

    arch = load(ARCH_DIR / f"{args.device}.arch.json")
    tech = load_technology(args.tech)
    layout = build_layout(arch, tech)
    out = Path(args.out or f"{args.device}.gds")
    write_gds(layout, out, name=args.name)

    # read it back before claiming it was written: the reader shares no code with the
    # writer, so a file that does not parse is caught here rather than at the fab
    lib = read_gds(out)
    n = len(lib.boundaries)
    if n != layout.n_polys():
        raise SystemExit(f"wrote {layout.n_polys()} polygons but read back {n}")
    print(f"{arch.name} -> {out}  ({out.stat().st_size} bytes, {n} polygons, "
          f"database unit {lib.db_unit_m:g} m)")
    return 0


def cmd_analyses(args) -> int:
    """What the tool can run, and what each one's knobs are."""
    from .analysis import ANALYSES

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
        lo, hi, step = (float(x) for x in raw.split(":"))
        n = int(round((hi - lo) / step))
        # ROUND TO THE STEP'S OWN PRECISION. `0 + 3*0.2` is 0.6000000000000001, which is
        # the correct float and a terrible axis label; the sweep key is printed verbatim.
        places = max(len(x.split(".")[1]) if "." in x else 0 for x in raw.split(":"))
        return [round(lo + i * step, places + 2) for i in range(n + 1)]
    return [num(x) for x in raw.split(",")]


def cmd_sweep(args) -> int:
    """Vary one knob and print the curve -- the question an architect actually asks."""
    from .analysis import get_analysis

    cls = get_analysis(args.analysis)
    setup = {"device": str(ARCH_DIR / f"{args.device}.arch.json")}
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
    r = a.sweep(args.key, values)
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


def cmd_regen(args) -> int:
    """Every emitted page, in one command.

    There are three page-producing entry points -- `demo`, `verify` and `studio` -- and a
    change to the shared template or to `editor.js` invalidates all of them at once. Every
    time I regenerated two of the three, a test that reads the third failed and looked
    like a defect: three separate false alarms in one afternoon, each costing more than
    this command did. `test_the_page_inlines_this_exact_engine` compares the shipped
    bytes precisely so that staleness cannot hide, which makes it exactly the test that
    goes red when you forget one.
    """
    rc = cmd_demo(args)
    if rc:
        return rc
    rc = cmd_verify(args)
    if rc:
        return rc
    # THE STUDIO'S OWN DEFAULTS, FROM THE STUDIO'S OWN PARSER. This used to restate them
    # in a literal list, and two were wrong: `all_templates` became None where the parser
    # says True, and `table` became None where the parser says 'qccdsim_jones'. So the
    # command whose entire job is "no page is left stale or divergent" was itself emitting
    # a studio 49 KB smaller than `qccd studio` -- a different start gallery and a
    # different cost model -- and the page it wrote is the one the tests read.
    ns = build_parser().parse_args(
        ["studio", "-o", str(OUT / "studio.html"),
         "--max-frames", str(getattr(args, "max_frames", 20000))])
    return cmd_studio(ns)


def cmd_demo(args) -> int:
    OUT.mkdir(exist_ok=True)
    # Filenames are content-derived, so renaming a device or a model orphans its page
    # next to the new one and the index would link one and not the other -- hence the
    # sweep. But it must only sweep WHAT THIS COMMAND OWNS: an unconditional glob also
    # deleted `out/studio.html`, so `qccd demo` silently threw away the design tool and
    # every later `studio` run looked like it was needed for some other reason.
    mine = {f"{d}__{k}__{m}.html" for d, k, m, _, _ in DEMO} | {"index.html"}
    for stale in OUT.glob("*.html"):
        if stale.name in mine or "__" in stale.name:
            stale.unlink()
    rows = []
    for device, kind, model_name, cool, blurb in DEMO:
        path = ARCH_DIR / f"{device}.arch.json"
        if not path.exists():
            print(f"  skip {device}: no {path.name}")
            continue
        arch = load(path)
        try:
            prog = program_for(arch, kind, "")
        except SystemExit as exc:
            print(f"  skip {device}/{kind}: {exc}")
            continue
        model = deck_model() if model_name == "deck" else corrected_model()
        note = ""
        if cool and model.models_heating:
            r = insert_cooling(prog, arch, model, policy=CoolingPolicy())
            prog, note = r.program, f"{r.n_cools} cools, {r.cooling_us / 1000:.0f} ms"
        # verify() rather than replay(): replay leaves Ledger.checked empty, so
        # summary()['passed'] came back [] and every page printed an empty Rules panel
        res = verify(prog, arch, model, check_metrics=False).result
        out = OUT / f"{device}__{kind}__{model_name}.html"
        # the shipped hand-written programmes (`program_for`): no circuit behind them
        render_html(arch, prog, res, model, out, source=None, max_frames=args.max_frames)
        rules = res.rules.summary()
        rows.append({
            "device": device, "program": prog.name, "model": model_name,
            "blurb": blurb, "file": out.name, "note": note,
            "nodes": arch.device.summary()["n_nodes"],
            "junctions": arch.device.summary()["n_junction_nodes"],
            "dacs": hardware_report(arch).dacs,
            "cost": res.total_cost, "steps": res.total_steps,
            "ms": res.total_us / 1000.0,
            "failed": rules["failed"],
        })
        print(f"  {device:20s} {kind:8s} {model_name:10s} -> {out.name}"
              + (f"   ({note})" if note else "")
              + (f"   RULES FAILED: {rules['failed']}" if rules["failed"] else ""))
    _write_index(rows)
    print()
    print(f"open {OUT / 'index.html'}")
    return 0


def _write_index(rows: list[dict]) -> None:
    cells = "".join(
        f"<a class='card' href='{r['file']}'><h3>{r['device']}</h3>"
        f"<p>{r['blurb']}</p>"
        f"<table>"
        f"<tr><td>program</td><td><code>{r['program']}</code></td></tr>"
        f"<tr><td>model</td><td>{r['model']}</td></tr>"
        f"<tr><td>nodes / junctions</td><td>{r['nodes']} / {r['junctions']}</td></tr>"
        f"<tr><td>DACs</td><td>{r['dacs']}</td></tr>"
        f"<tr><td>cost / steps</td><td>{r['cost']:,.0f} / {r['steps']:,}</td></tr>"
        f"<tr><td>runtime</td><td>{r['ms']:,.2f} ms</td></tr>"
        + (f"<tr><td>cooling</td><td>{r['note']}</td></tr>" if r["note"] else "")
        + (f"<tr><td>rules</td><td class='bad'>{' '.join(r['failed'])} failed</td></tr>"
           if r["failed"] else "<tr><td>rules</td><td class='ok'>all pass</td></tr>")
        + "</table></a>"
        for r in rows
    )
    (OUT / "index.html").write_text(
        f"""<!doctype html><html><head><meta charset="utf-8">
<title>QCCD design tool - demo</title><style>
body{{margin:0;background:#0f1420;color:#e6ecf7;
font:14px/1.55 ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif}}
main{{max-width:1180px;margin:0 auto;padding:28px}}
h1{{margin:0 0 4px;font-size:24px}} .sub{{color:#8b9ab5;margin-bottom:22px;max-width:70ch}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:14px}}
.card{{display:block;background:#161d2c;border:1px solid #2a3550;border-radius:10px;
padding:14px;text-decoration:none;color:inherit}}
.card:hover{{border-color:#5b7cfa}}
.card h3{{margin:0 0 4px;font-size:15px;color:#5b7cfa}}
.card p{{margin:0 0 10px;color:#8b9ab5;font-size:12.5px;min-height:34px}}
table{{width:100%;border-collapse:collapse;font-size:12px}}
td{{padding:2px 0;border-bottom:1px solid #1e2739}}
td:last-child{{text-align:right;color:#8b9ab5;font-variant-numeric:tabular-nums}}
code{{background:#0b0f18;padding:1px 5px;border-radius:4px}}
.ok{{color:#3fb950!important}} .bad{{color:#ff6b6e!important}}
</style></head><body><main>
<h1>QCCD design tool</h1>
<div class="sub">One declarative machine description, one control IR, one verifier, one
renderer. Each card below is the same toolchain pointed at a different architecture &mdash;
nothing about the geometry is special-cased. Click one to step through its program with
per-ion heating, or run <code>python -m qccd machines</code> for the resource table.</div>
<div class="grid">{cells}</div></main></body></html>""",
        encoding="utf-8",
    )


def _load(name: str) -> Architecture:
    p = Path(name)
    if not p.exists():
        p = ARCH_DIR / (name if name.endswith(".arch.json") else f"{name}.arch.json")
    if not p.exists():
        avail = ", ".join(sorted(x.stem.replace(".arch", "")
                                 for x in ARCH_DIR.glob("*.arch.json")))
        raise SystemExit(f"no such machine {name!r}; have: {avail}")
    return load(p)


def cmd_site(args) -> int:
    """`qccd site` -- the website as static files; see `qccd/site/sections/`."""
    from .site.sections import main
    return main(Path(args.out), args.only, args.list)


def cmd_cert(args) -> int:
    """`qccd cert` -- QCCDCert, the verified compiler (qccd/cert/).

    `qccd cert compile circuit.qasm --arch machine.arch.json -o out/` translates the machine
    into a QCCDCert hardware program, compiles with QCCDCert (Theorem verified_compilation
    covers the result), adds this project's cooling extension, and writes every stage, the
    target code in the paper's syntax, the TSIR programme and, with --html, the studio page
    with the circuit beside it.  `qccd cert examples` rebuilds the Compilation page's data."""
    import json as _json
    if args.action == "examples":
        from .cert import examples, studio_examples
        examples.build()
        studio_examples.build()
        return 0
    from .arch import Architecture
    from .cert.driver import SPREAD, compile_for_machine
    from .cert.machine import Untranslatable
    from .cert.toolchain import ToolchainMissing, ToolFailed
    from .compile import insert_cooling
    from .cost import corrected_model
    from .ir.source_map import build as build_source
    from .ir.tsir import TSIR
    from .verify import verify
    if not args.qasm or not args.arch:
        raise SystemExit("qccd cert compile needs a circuit and --arch")
    arch = Architecture.from_json(_json.loads(Path(args.arch).read_text(encoding="utf-8")))
    model = corrected_model()
    out = Path(args.out)
    try:
        r = compile_for_machine(arch, model, args.qasm, out, extra_rules=[SPREAD] if args.spread else [])
    except (Untranslatable, ToolchainMissing) as exc:
        print(f"qccd cert: {exc}", file=sys.stderr)
        return 2
    except ToolFailed as exc:
        print(f"QCCDCert refused the compilation (no target code exists):\n{exc.output[-2000:]}", file=sys.stderr)
        return 1
    c = r.compilation
    print("\n".join(c.lines["timed"]))
    print(f"\nQCCDCert: {len(c.execution['instructions'])} events, {c.finish} us in sequence, "
          f"{c.parallel.get('finish')} us parallel -- Meaning, Legality, Time hold (verified_compilation)")
    from .cert.extensions import heat
    cooled, _ = heat(r.tsir, arch, model)
    (out / "prog.cooled.tsir.json").write_text(_json.dumps(cooled.to_json(), indent=1) + "\n", encoding="utf-8")
    rep = verify(cooled, arch, model, check_metrics=False)
    failed = rep.summary()["rules"]["failed"]
    print(f"extension (cooling, studio replay): {rep.summary()['metrics']['runtime_us']:g} us, "
          f"studio rules failed: {failed or 'none'}")
    if args.html:
        from .viz.render import render_html
        render_html(arch, cooled, rep.result, model, args.html, kicker="COMPILED BY QCCDCERT",
                    headline=f"{Path(args.qasm).name} on {arch.name}",
                    source=build_source(cooled, r.certificate, out / "main.qasm"), open_pane="Q")
        print(f"page: {args.html}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    """The parser, as a value.

    `cmd_regen` needs a studio invocation identical to the one `qccd studio` builds, and
    the only way to be sure of that is to ASK THE PARSER rather than to restate its
    defaults by hand -- which is what it used to do, and it got two of them wrong.
    """
    ap = argparse.ArgumentParser(prog="qccd", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("devices", help="list architectures with their resource cost")

    p_show = sub.add_parser("show", help="one machine in detail")
    p_show.add_argument("device")

    p_arch = sub.add_parser("arch", aliases=["source"],
                            help="the architecture as the program that rebuilds it")
    p_arch.add_argument("device")
    p_arch.add_argument("--mode", default="full",
                        choices=["auto", "full", "generator", "patch", "explicit"],
                        help="'full' is self-contained; 'auto' emits against a template")
    p_arch.add_argument("--source", action="store_true",
                        help="only the declarations, no annotations (Machine.read reads it back)")
    p_arch.add_argument("--no-notes", action="store_true")
    p_arch.add_argument("--numbers", action="store_true", help="number physical lines")
    p_arch.add_argument("--width", type=int, default=100,
                        help="column the derived annotations start at")
    p_arch.add_argument("--model", default="corrected", choices=["deck", "corrected"])
    p_arch.add_argument("--table", default="qccdsim_jones")
    p_arch.add_argument("--no-policy", action="store_true",
                        help="do not resolve each curve to the point the model picks")
    p_arch.add_argument("--max-channels", type=int, default=24,
                        help="summarize a role with more distinct memberships than this")
    p_arch.add_argument("--verify", action="store_true",
                        help="exec the emitted Python and diff it against the original")
    p_arch.add_argument("--at", default=None, metavar="ID",
                        help="report which records declare or mention this object id")
    p_arch.add_argument("--json", default=None)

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

    sub.add_parser("verify", help="render the hand-checkable examples to out/verify/")

    p_demo = sub.add_parser("demo", help="render every machine to out/index.html")
    p_demo.add_argument("--max-frames", type=int, default=20000)

    # one command for all three, because a template change invalidates all three
    p_regen = sub.add_parser("regen", help="regenerate every page: demo, verify, studio")
    p_regen.add_argument("--max-frames", type=int, default=20000)

    p_reach = sub.add_parser("reach", help="what the machine can do, with no programme")
    p_reach.add_argument("device")
    p_reach.add_argument("--model", choices=["deck", "corrected"], default="corrected")
    p_reach.add_argument("--metric", choices=["quanta", "us", "cost"], default="quanta")
    p_reach.add_argument("--json", default=None)

    p_phys = sub.add_parser("phys", help="the electrodes a machine implies, and their DRC")
    p_phys.add_argument("device")
    p_phys.add_argument("--tech", default="eth_junction_2201.12579",
                        help="a shipped preset name, or a path to a .tech.json")
    p_phys.add_argument("--limit", type=int, default=8,
                        help="how many design-rule violations to print")
    p_phys.add_argument("--svg", default=None, help="also render the metal to this file")
    p_phys.add_argument("--html", default=None,
                        help="render the studio page with the metal under it")
    p_phys.add_argument("--json", default=None)

    p_gds = sub.add_parser("gds", help="write the derived electrodes as GDSII")
    p_gds.add_argument("device")
    p_gds.add_argument("--tech", default="eth_junction_2201.12579")
    p_gds.add_argument("-o", "--out", default=None)
    p_gds.add_argument("--name", default="QCCD", help="the GDSII library and cell name")

    sub.add_parser("analyses", help="what analyses exist, and their knobs")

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

    p_studio = sub.add_parser("studio", help="the browser design tool, as one page")
    p_studio.add_argument("-o", "--out", default=str(OUT / "studio.html"))
    p_studio.add_argument("--seed", default=None,
                          help="start from this machine instead of an empty canvas")
    p_studio.add_argument("--name", default="studio")
    p_studio.add_argument("--template", default=None,
                          help="the physics package an empty canvas borrows "
                               "(default: the built-in default template)")
    p_studio.add_argument("--program", default=None,
                          help="with --seed, a built-in program to open on")
    p_studio.add_argument("--tsir", default=None,
                          help="open on a COMPILED program (a .tsir.json); the machine is "
                               "taken from arch/ unless --seed says otherwise")
    p_studio.add_argument("--qasm", default=None,
                          help="with --tsir, the circuit it was compiled from -- adds the "
                               "Circuit pane, which steps the source in lockstep with the "
                               "hardware")
    p_studio.add_argument("--cert", default=None,
                          help="with --qasm, the compiler certificate "
                               "(default: alongside --tsir)")
    p_studio.add_argument("--stage3d", default="auto", choices=["auto", "always", "never"],
                          help="whether the page carries the 3D stage (0.6 MB): auto gives "
                               "it to a machine built in layers only")
    p_studio.add_argument("--k", default="")
    p_studio.add_argument("--model", default="corrected", choices=["deck", "corrected"])
    p_studio.add_argument("--table", default="qccdsim_jones")
    p_studio.add_argument("--all-templates", dest="all_templates",
                          action="store_true", default=True,
                          help="ship every arch/*.arch.json as a start template "
                               "(default; about +46 KB)")
    p_studio.add_argument("--no-all-templates", dest="all_templates",
                          action="store_false")
    p_studio.add_argument("--max-frames", type=int, default=20000)
    p_studio.add_argument("--tech", default="surface_default",
                          help="the technology sidecar the page measures in: a shipped "
                               "preset name or a path to a .tech.json. Lattice units are "
                               "not lengths -- this is what turns them into micrometres")

    p_tut = sub.add_parser("tutorial", help="the studio page with its course and the "
                                            "compiled companion page, in one directory")
    p_tut.add_argument("-o", "--out", default=str(OUT / "tutorial"))
    p_tut.add_argument("--model", default="corrected", choices=["deck", "corrected"])
    p_tut.add_argument("--table", default="qccdsim_jones")
    p_tut.add_argument("--max-frames", type=int, default=20000)

    p_open = sub.add_parser("open", help="verify a design the browser produced")
    p_open.add_argument("file", help="a .arch.json or a .qccd.json studio artifact")
    p_open.add_argument("--tsir", default=None, help="the programme to run on it")
    p_open.add_argument("--program", default="rotate")
    p_open.add_argument("--k", default="")
    p_open.add_argument("--model", default="corrected", choices=["deck", "corrected"])
    p_open.add_argument("--table", default="qccdsim_jones")
    p_open.add_argument("--html", default=None)
    p_open.add_argument("--max-frames", type=int, default=20000)

    p_site = sub.add_parser("site", help="the website, as static files (docs/WEBSITE_PLAN.md)")
    p_site.add_argument("-o", "--out", default=str(ROOT / "site"))
    p_site.add_argument("--only", metavar="NAME,...", help="build these sections into the site that is there")
    p_site.add_argument("--list", action="store_true", help="name the sections")

    p_cert = sub.add_parser("cert", help="QCCDCert, the verified compiler: compile a circuit for a machine")
    p_cert.add_argument("action", choices=["compile", "examples"])
    p_cert.add_argument("qasm", nargs="?", help="the OpenQASM 2 circuit (compile)")
    p_cert.add_argument("--arch", help="the machine, an .arch.json (compile)")
    p_cert.add_argument("-o", "--out", default=str(ROOT / "out" / "cert"), help="where every stage is written")
    p_cert.add_argument("--html", help="also write the studio page with the circuit beside it")
    p_cert.add_argument("--spread", action="store_true",
                        help="add the rule that starts at most one ion per site")

    return ap


def main(argv=None) -> int:
    ap = build_parser()
    args = ap.parse_args(argv)
    return {"devices": cmd_devices, "show": cmd_show, "run": cmd_run,
            "demo": cmd_demo, "verify": cmd_verify, "regen": cmd_regen,
            "reach": cmd_reach, "sweep": cmd_sweep,
            "phys": cmd_phys, "gds": cmd_gds,
            "analyses": cmd_analyses,
            "arch": cmd_arch,
            "source": cmd_arch, "studio": cmd_studio, "open": cmd_open,
            "tutorial": cmd_tutorial, "site": cmd_site, "cert": cmd_cert,
            "listing": cmd_listing, "disasm": cmd_listing}[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
