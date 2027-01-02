"""`qccd`, or `python -m qccd`: the command line.

It has two kinds of command.  Those about your designs run in a workspace, the folder that `qccd init`
makes: the Studio paired with an agent, compiling, grading, the leaderboards (`qccd/workspace/cli.py`).
Those about a machine or a program run anywhere and are the modules of this package.

A programmable design tool for trapped-ion QCCD: describe a machine declaratively, load or
generate a program for it, replay and rule-check it, get a resource report, and render the
whole thing to one self-contained HTML page.

    qccd devices                         what architectures exist, and their cost
    qccd show ring144_24v                one machine in detail
    qccd arch ring144_24v                the ARCHITECTURE as a program you can read
    qccd listing ring144_24v --program deck --depth 0
                                         the HARDWARE PROGRAM, disassembled
    qccd run ring144_24v --html out/ring.html
    qccd demo                            every machine, every program, one index page
    qccd phys ring144_24v                the ELECTRODES it implies, and their DRC
    qccd gds ring144_24v -o ring.gds     the same metal, for a fab tool

The machine / program / verify / report / view split is deliberate: a machine description is
independent of the program, a program is independent of the cost model, and the verifier
judges both. Swapping any one of the three is a flag, not a code change.
"""

from __future__ import annotations

import argparse
import sys

from .. import console


def build_parser() -> argparse.ArgumentParser:
    """The commands about machines and programs, each declared by the module that runs it."""
    from . import cert, demo, machines, metal, pages, programs, sweeps
    ap = argparse.ArgumentParser(prog="qccd")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for module in (machines, metal, programs, sweeps, pages, demo, cert):
        module.add(sub)
    return ap


def main(argv=None) -> int:
    from ..workspace import cli as workspace
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print(_help(workspace.build_parser()))
        return 0 if argv else 2
    if argv[0] in workspace.COMMANDS and not _writes_a_page(argv, workspace.build_parser()):
        return workspace.main(argv)
    console.plain()
    tools = build_parser()
    if argv[0] not in commands(tools):
        print(f"qccd: there is no command {argv[0]!r}; `qccd --help` lists them", file=sys.stderr)
        return 2
    args = tools.parse_args(argv)
    return args.run(args)


def commands(parser: argparse.ArgumentParser) -> dict:
    """A parser's commands by name, the short other names of a few included."""
    return next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction)).choices


def _writes_a_page(argv: list[str], workspace: argparse.ArgumentParser) -> bool:
    """`qccd studio` opens the workspace's Studio.  With an option that says what to draw or where to
    write, such as `-o page.html`, it writes the Studio as one page, in any folder."""
    options = [a for a in argv if a not in ("-h", "--help")]        # argparse would stop at these
    return argv[0] == "studio" and bool(workspace.parse_known_args(options)[1])


def _help(workspace: argparse.ArgumentParser) -> str:
    """Every command in a line of its own."""
    out = ["usage: qccd COMMAND [options]      (qccd COMMAND --help: its options)"]
    for title, parser in (("your designs, in a workspace folder", workspace), ("machines and programs, anywhere", build_parser())):
        listed = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))._choices_actions
        out += ["", f"{title}:", *(f"  {c.dest:<18}{c.help or ''}".rstrip() for c in listed)]
    return "\n".join(out)
