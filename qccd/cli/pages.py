"""Commands that write pages: the Studio, the course, the hand-checkable examples, the website."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from ..repo_paths import REPO
from ..viz import studio
from .common import OUT, load_machine, model_of, program_for
from .demo import cmd_demo


def cmd_studio(args) -> int:
    """`qccd studio` -- the design tool, as one self-contained page (`qccd.viz.studio`): an empty
    canvas, a machine (`--seed`), or a compiled program with its circuit (`--tsir`, `--qasm`)."""
    from ..phys.tech import load_technology
    prog = source = None
    arch = load_machine(args.seed) if args.seed else None
    if args.tsir:
        try:
            arch, prog, source = studio.compiled(args.tsir, args.qasm, args.cert, arch)
        except FileNotFoundError as exc:
            raise SystemExit(f"{exc}; --seed names the machine, --cert the certificate") from None
    elif arch and args.program:
        prog = program_for(arch, args.program, args.k or "")
    arch = arch or studio.blank(args.name, args.template)
    tech = load_technology(args.tech)
    path = studio.write(args.out, arch, prog, source, model=model_of(args), templates=args.all_templates,
                        max_frames=args.max_frames, tech=tech, stage3d=args.stage3d)
    print(f"  scale         {tech.name}: {tech.nm_per_unit_x.nm / 1000:g} x "
          f"{tech.nm_per_unit_y.nm / 1000:g} um per lattice unit, "
          f"{tech.n_dc_pairs} DC pairs per site")
    print(f"wrote {path}  ({path.stat().st_size:,} bytes, "
          f"{len(arch.device.nodes)} nodes, {len(prog) if prog else 0} instructions)")
    if source:
        print(f"  circuit       {source['name']}: {len(source['ops'])} statements, "
              f"{len(source['realises'])} instructions discharge one, "
              f"{len(source['toward'])} shuttle towards one, "
              f"{len(source['after'])} clear up after one")
    return 0


def cmd_tutorial(args) -> int:
    """`qccd tutorial` -- the studio page with its course, and the compiled companion page that the
    course's Part D steps through (the browser cannot run the compiler).  The studio page links to
    the companion by file name, so both go into one directory."""
    from ..repo_paths import MICRO_QASM
    from ..viz.course import matrix_file
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    page = dict(model=model_of(args), max_frames=args.max_frames, open_pane="L")
    print(f"wrote {studio.write(out / 'studio.html', **page)}")
    tsir = matrix_file("micro_grid9x9.cooled.tsir.json")
    missing = next((f for f in (tsir, MICRO_QASM) if not f.exists()), None)
    if missing is None:
        print(f"wrote {studio.write(out / 'micro_grid9x9.html', *studio.compiled(tsir, MICRO_QASM), **page)}")
    else:
        print(f"  companion page skipped: {missing.relative_to(REPO).as_posix()} is missing from this copy of the "
              f"repository; the same page is at https://qccd.academy/micro_grid9x9.html")
    return 0


def cmd_verify(args) -> int:
    """The hand-checkable examples: small enough to confirm by counting on screen."""
    sys.path.insert(0, str(REPO / "examples"))
    import verifiable_examples

    return verifiable_examples.main()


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
    parser = argparse.ArgumentParser()
    add(parser.add_subparsers())
    ns = parser.parse_args(
        ["studio", "-o", str(OUT / "studio.html"),
         "--max-frames", str(getattr(args, "max_frames", 20000))])
    return cmd_studio(ns)


def cmd_site(args) -> int:
    """`qccd site` -- the website as static files; see `qccd/site/sections/`."""
    from ..site.sections import main
    return main(Path(args.out), args.only, args.list)


def add(sub) -> None:
    """Declare this module's commands."""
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
    p_studio.set_defaults(run=cmd_studio)

    p_tut = sub.add_parser("tutorial", help="the studio page with its course and the "
                                            "compiled companion page, in one directory")
    p_tut.add_argument("-o", "--out", default=str(OUT / "tutorial"))
    p_tut.add_argument("--model", default="corrected", choices=["deck", "corrected"])
    p_tut.add_argument("--table", default="qccdsim_jones")
    p_tut.add_argument("--max-frames", type=int, default=20000)
    p_tut.set_defaults(run=cmd_tutorial)

    p_verify = sub.add_parser("verify", help="render the hand-checkable examples to out/verify/")
    p_verify.set_defaults(run=cmd_verify)

    p_regen = sub.add_parser("regen", help="regenerate every page: demo, verify, studio")
    p_regen.add_argument("--max-frames", type=int, default=20000)
    p_regen.set_defaults(run=cmd_regen)

    p_site = sub.add_parser("site", help="the website, as static files (docs/WEBSITE_PLAN.md)")
    p_site.add_argument("-o", "--out", default=str(REPO / "site"))
    p_site.add_argument("--only", metavar="NAME,...", help="build these sections into the site that is there")
    p_site.add_argument("--list", action="store_true", help="name the sections")
    p_site.set_defaults(run=cmd_site)
