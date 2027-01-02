"""The Studio as one self-contained page.

    write("studio.html")                                an empty canvas
    write("ring.html", load("ring.arch.json"))          a machine, to design on
    write("bell.html", *compiled("bell.cooled.tsir.json", "bell.qasm"))
                                                        a compiled program beside its circuit

The Studio is no second kind of page: `render_html` draws a machine and a program, and both may be
empty.  What these functions add is the empty canvas, which borrows a template's physics, and the
machine, the circuit and the certificate that belong to a compiled program.
"""
from __future__ import annotations

import json
from pathlib import Path

from ..arch import Architecture, DeviceBuilder, load
from ..author.machine import Machine
from ..cost import CostModel, corrected_model
from ..ir import TSIR
from ..ir.source_map import build as build_source
from ..repo_paths import REPO
from ..verify import verify
from .render import render_html

__all__ = ["blank", "compiled", "write"]

#: what the page says under its title when there is no machine on it yet
CANVAS = "an empty canvas: build a machine, write a test programme, and see what can and cannot be checked here"


def blank(name: str = "studio", template: str | None = None) -> Architecture:
    """A machine with no places in it, and with the physics and control of `template` (default: the
    built-in one): a program on a machine that prices no shuttle could not run at all."""
    return Machine.from_device(DeviceBuilder("explicit").build(), name=name, template=template).arch


def compiled(tsir: str | Path, qasm: str | Path | None = None, cert: str | Path | None = None,
             machine: Architecture | None = None) -> tuple[Architecture, TSIR, dict | None]:
    """A compiled program as `write` takes it: its machine, the program, and its circuit.

    The machine is the one the program names, unless one is given.  The circuit needs the compiler's
    certificate, looked for beside the program, where the compiler writes it.  Every gate witness of
    the certificate must agree with the instruction it names, or this raises: a page that showed a
    wrong correspondence would be believed.
    """
    prog = TSIR.load(str(tsir))
    arch = machine or load(_machine_file(prog))
    return arch, prog, _circuit(prog, Path(tsir), qasm, cert) if qasm else None


def write(out: str | Path, arch: Architecture | None = None, prog: TSIR | None = None, source: dict | None = None,
          *, model: CostModel | None = None, templates: bool = True, headline: str | None = None,
          max_frames: int = 20000, **page) -> Path:
    """Write the page to `out`: an empty canvas without `arch`, a machine alone without `prog`.

    `source` is the circuit the program was compiled from (`compiled`).  `templates` puts every
    machine of `arch/` in the gallery a new design starts from.  `page` is anything else
    `render_html` takes (`open_pane`, `tech`, `stage3d`, ...).
    """
    arch = arch or blank()
    lede = None if arch.device.nodes else CANVAS
    if source:
        lede = (f"a compiled program, step by step: {len(prog)} hardware instructions against "
                f"{len(source['ops'])} circuit statements")
    headline = headline or f"{arch.name} - {prog.name if prog else 'design'}"
    prog = prog or TSIR(name="empty", arch_spec=arch.name)
    model = model or corrected_model()
    return render_html(arch, prog, verify(prog, arch, model).result, model, out, source=source, kicker="QCCD STUDIO",
                       headline=headline, lede=lede, template_stems="*" if templates else None,
                       max_frames=max_frames, **page)


def _machine_file(prog: TSIR) -> Path:
    """The file of the machine a program names: the compiler records the path it was given, the
    Python builders a bare name.  Never a default: on another machine the program would still be
    drawn, and would be nonsense."""
    spec = str(prog.arch_spec or "")
    shipped = REPO / "arch"
    for file in (Path(spec), REPO / spec, shipped / f"{Path(spec).name.split('.')[0]}.arch.json"):
        if file.suffix and file.is_file():
            return file
    raise FileNotFoundError(f"the program names machine {spec!r}, which is not a file and is not in {shipped}")


def _circuit(prog: TSIR, tsir: Path, qasm: str | Path, cert: str | Path | None) -> dict:
    """The circuit's side of the page (`qccd.ir.source_map`), from the program's certificate."""
    if cert is None:
        stem = next((tsir.name[:-len(end)] for end in (".cooled.tsir.json", ".tsir.json") if tsir.name.endswith(end)),
                    tsir.stem)
        cert = tsir.with_name(f"{stem}.qcert.json")
    if not Path(cert).is_file():
        raise FileNotFoundError(f"the circuit beside a program needs the compiler's certificate; {cert} does not exist")
    return build_source(prog, json.loads(Path(cert).read_text(encoding="utf-8")), qasm)
