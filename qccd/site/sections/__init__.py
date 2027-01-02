"""The website, section by section.

    python -m qccd site                        the whole site, into an empty folder
    python -m qccd site --only reproduce       one section (or several: `gadgets,crypto`), into
                                               the site that is there
    python -m qccd site --list                 the sections

A section is a function that gets the `Site` and writes its pages with `site.put`.  A section reads
nothing another one wrote, so they can be built in any order, or side by side on different machines
as `.github/workflows/site.yml` does.  The one exception is `debug`, which lists every Studio page
in the folder and so comes last.

To add a section: write its builder and give it a line in `SECTIONS`.
"""

from __future__ import annotations

import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

from .. import book
from . import board, home, learn, play, research
from .site import MARKER, Site

__all__ = ["SECTIONS", "Section", "Site", "build", "main"]


@dataclass(frozen=True)
class Section:
    name: str
    about: str
    build: Callable[[Site], None]


SECTIONS = (
    Section("home", "the Studio, the landing page, Learn, the docs, Discuss, People and the other single pages",
            home.build),
    Section("physics", "the physics background and its examples", learn.physics),
    Section("machine", "the machine as a text", learn.machine),
    Section("layers", "machines built in layers", learn.layers),
    Section("language", "the language and the rules, with a played example of each", learn.language),
    Section("lessons", "the tutorial's Lean lessons, with the design pages their figures show", book.build),
    Section("compilation", "QCCDCert and its compiled examples", learn.compilation),
    Section("evaluation", "the metrics and the noise model, recomputed", learn.evaluation),
    Section("reproduce", "published papers, rerun", research.reproduce),
    Section("distributed", "computation across linked machines", research.distributed),
    Section("gadgets", "logical gadgets and the city they make", research.gadgets),
    Section("hamsim", "fault-tolerant Hamiltonian simulation", research.hamsim),
    Section("crypto", "breaking public-key cryptography", research.crypto),
    Section("research", "the page the research sections are listed on", research.index),
    Section("board", "the boards, Goal 1 and Goal 3", board.build),
    Section("debug", "the debugger and Side by side; lists every Studio page, so it comes last", play.build),
)


def chosen(only: Sequence[str] | None) -> tuple[Section, ...]:
    """The sections named, in the site's own order; all of them for `None`."""
    if only is None:
        return SECTIONS
    unknown = sorted(set(only) - {s.name for s in SECTIONS})
    if unknown or not only:
        raise SystemExit(f"no such section: {', '.join(unknown) or '(none named)'}; "
                         f"have: {', '.join(s.name for s in SECTIONS)}")
    return tuple(s for s in SECTIONS if s.name in only)


def build(out: Path, only: Sequence[str] | None = None) -> int:
    """Write the site, or the sections `only` names, into `out`.  The whole site starts from an
    empty folder; one section is written over what is there."""
    out, todo = Path(out), chosen(only)
    if out.exists() and not (out / MARKER).exists() and any(out.iterdir()):
        raise SystemExit(f"{out} exists and was not written by `qccd site`; refusing to overwrite it")
    if only is None and out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=True)
    (out / MARKER).write_text("written by `python -m qccd site`\n", encoding="utf-8")
    site = Site(out)
    site.shared()
    for section in todo:
        start = time.perf_counter()
        section.build(site)
        print(f"[{section.name}] {time.perf_counter() - start:.0f} s", flush=True)
    files = [p for p in out.rglob("*") if p.is_file()]
    print(f"wrote {out}  ({site.pages} pages now, {len(files)} files in all, {len(site.index)} search entries, "
          f"{sum(p.stat().st_size for p in files) / 1e6:.0f} MB)")
    return 0


def main(out: Path, only: str | None = None, listing: bool = False) -> int:
    """`qccd site`."""
    if listing:
        for s in SECTIONS:
            print(f"{s.name:12s} {s.about}")
        return 0
    return build(out, None if only is None else [n.strip() for n in only.split(",") if n.strip()])
