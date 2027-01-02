"""What several commands share: where machines are, and the machine, program and prices a person named."""

from __future__ import annotations

from pathlib import Path

from ..arch import Architecture, load
from ..compile import build
from ..cost import corrected_model, deck_model
from ..ir import TSIR
from ..ir.import_deck import DeckMissing
from ..repo_paths import REPO

ARCH_DIR = REPO / "arch"
OUT = REPO / "out"
HTML = REPO / "visualizer_24_ancillas_24_junctions_standalone.html"


def machine_file(name: str) -> Path:
    """A machine's file, by its path or by its name in `arch/`."""
    p = Path(name)
    if not p.exists():
        p = ARCH_DIR / (name if name.endswith(".arch.json") else f"{name}.arch.json")
    if not p.exists():
        avail = ", ".join(sorted(x.stem.replace(".arch", "")
                                 for x in ARCH_DIR.glob("*.arch.json")))
        raise SystemExit(f"no such machine {name!r}; have: {avail}")
    return p


def load_machine(name: str) -> Architecture:
    """A machine by its file, or by its name in `arch/`."""
    return load(machine_file(name))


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


def model_of(args):
    """The cost model `--model` and `--table` name."""
    return deck_model() if args.model == "deck" else corrected_model(args.table)
