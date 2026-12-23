"""Programs compiled down every layer: Hamiltonian or circuit, distributed circuit, unit programs,
moving ions.  The cases on the Distributed Computation page that show how the compiler works.

    python -m qccd.site.distributed_programs            compile the cases again (needs QCCDCert and Lean)
"""
from __future__ import annotations

import html
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple

from ..distributed.ir import archive
from ..distributed.ir.case import compile_case
from ..distributed.whole_machine import CHECKER, render_bundle
from .agentic import GITHUB

INPUTS = Path(__file__).resolve().parents[2] / "examples" / "distributed"
CASES_DIR = Path(__file__).parent / "compiled" / "distributed"


class Shown(NamedTuple):
    slug: str
    title: str
    program: str
    machine: str
    seed: int
    watch: str


CASES = (
    Shown("shared-control", "One qubit read in two units", "shared-control.qasm", "racetrack-grid", 3,
          "One Bell pair serves two CNOTs: the copy of q[0] stays open between them."),
    Shown("ising-4", "Ising model, four spins", "ising-4.ham", "racetrack-grid", 2,
          "Failed attempts of the factories, two copies open at once, and both erased."),
    Shown("ising-6", "Ising model, six spins", "ising-6.ham", "two-racetracks", 2,
          "Every spin interacts with every other one, and a pair serves three gates."),
    Shown("ising-6-line", "Ising model, six spins on a line of units", "ising-6.ham", "line-racetrack-grid-eight", 2,
          "The outer units have no link: a copy is copied on by the unit in the middle."),
    Shown("heisenberg-ring", "Heisenberg ring, six spins", "heisenberg-ring-6.ham", "triangle-tree-racetrack-grid", 2,
          "Three units and three links work at the same time."),
)


def build(x: Shown) -> tuple[Path, dict]:
    machine = json.loads((INPUTS / f"{x.machine}.machine.json").read_bytes())
    bundle = compile_case(x.slug, (INPUTS / x.program).read_text(encoding="utf-8"), machine, seed=x.seed)
    got = archive.examine(bundle)
    if not got["ok"]:
        raise ValueError(f"{x.slug} fails a check:\n{archive.report(got)}")
    bundle["verdict"] = got["said"]
    return archive.save(CASES_DIR / f"{x.slug}.zip", bundle, machine), got


def refresh(only=()) -> None:
    from ..distributed.ir.proof import compiled

    compiled()                                   # the Lean checker, once, before the cases need it
    todo = [x for x in CASES if not only or x.slug in only]
    with ThreadPoolExecutor(2) as pool:
        for path, got in pool.map(build, todo):
            print(path.name, got["checks"]["hw"][0]["how"])


LAYERS = (
    ("Hamiltonian", "model.ham", "the spins, their couplings and how long to evolve them",
     "The circuit's matrix is the product formula's. Its distance to the exact evolution is given."),
    ("Circuit", "circuit.qasm", "gates on qubits, no machine", ""),
    ("Distributed circuit", "machine.dqc", "which unit does each gate, and where a Bell pair lets it read a qubit of another "
     "unit (<code>share</code>, <code>close</code>)",
     "Every gate has its operands in its unit, every half of a pair a free port, and the gates are the circuit's."),
    ("Unit programs", "units.net", "one program for each unit and each factory link: <code>try</code>, "
     "<code>receive</code>, <code>measure</code>, <code>send</code>, <code>await</code>",
     "Played against each other they never wait for ever, and together they do the distributed circuit."),
    ("Hardware", "", "ion moves, laser pulses, factory attempts",
     "The pulses are read back from the finished program and compared by Lean: whatever the detectors and the readouts "
     "say, and however often a factory fails, the data ends in the circuit's state."),
)


def commands(bundle: dict, seed: int, name: str) -> list[str]:
    """How a reader compiles and checks a design again, with nothing but its download."""
    first = archive.TEXTS["ham" if "ham" in bundle["ir"] else "source"]
    return [f"Compile it again from the files in its download: python -m qccd.distributed compile {first} machine.json "
            f"--seed {seed} --out again.zip",
            f"Check the download: python -m qccd.distributed verify {name}"]


def catalog(folder: Path, put) -> str:
    """The section of the page, and a design page for each case."""
    rows = []
    for x in CASES:
        file = CASES_DIR / f"{x.slug}.zip"
        bundle = archive.load(file)
        (folder / file.name).write_bytes(file.read_bytes())
        rel = f"distributed/designs/{x.slug}/index.html"
        units = [m["arch"]["name"] for m in bundle["modules"]]
        shares = len(bundle["segments"][0]["pairs"])
        tries = sum(len(p["attempts"]) for p in bundle["segments"][0]["pairs"])
        homes = {q: u for u, m in enumerate(bundle["modules"]) for q in m["homes"]}
        from ..distributed.ir.check import read_qasm

        remote = sum(len({homes[q] for q in g.args}) > 1 for g in read_qasm(bundle["ir"]["source"])[1])
        facts = [x.watch, f"{shares} Bell pairs serve {remote} gates between units; the factories made {tries} attempts",
                 *commands(bundle, x.seed, file.name)]
        page = render_bundle(bundle, folder.parent / rel, title=x.title, lede=x.watch, facts=facts, index="../../",
                             reproduce={"href": f"../../{file.name}", "name": file.name}, check=CHECKER)
        put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
        rows.append(f'<tr><th scope="row"><a href="designs/{x.slug}/">{html.escape(x.title)}</a></th>'
                    f'<td>{html.escape(", ".join(units))}</td><td>{shares} for {remote}</td><td>{tries}</td>'
                    f'<td>{bundle["ir"]["ends"] / 1e6:.2f}</td><td>{x.watch}</td></tr>')
    layers = "".join(f'<tr><th scope="row">{t}</th><td>{f"<code>{f}</code>" if f else ""}</td><td>{says}</td><td>{held}</td></tr>'
                     for t, f, says, held in LAYERS)
    return ('<h2 id="programs">From a Hamiltonian to moving ions</h2>'
            '<p>The units, their links and their Bell-pair factories are given. The compiler decides where each qubit lives and '
            'which qubits are shared, and writes every step down as a program you can read. A Design shows these programs in '
            'columns beside the ions. Press Play and the line being performed lights up in all of them; click a line to go to '
            'the moment it happens; press Edit to change a program and check it in the page.</p>'
            '<div class="tw"><table><thead><tr><th>Design</th><th>Units</th><th>Bell pairs for gates between units</th>'
            '<th>Factory attempts</th><th>Time, ms</th><th>What to watch</th></tr></thead><tbody>' + "".join(rows) + '</tbody></table></div>'
            '<details><summary>What each program says, and what it is checked against</summary><div class="tw"><table><thead><tr>'
            '<th>Program</th><th>File</th><th>What it says</th><th>What is checked</th></tr></thead><tbody>' + layers +
            f'</tbody></table></div><p><a href="{GITHUB}/docs/distributed-languages.md">The languages in full, and what is proved, '
            'checked and assumed</a></p></details>'
            '<details id="recorded-swaps"><summary>The designs below, and the swaps inside their traps</summary>'
            '<p>The designs below were compiled before these programs existed, each for the detector outcomes of its own '
            'run. Their pages show the same columns: the two middle programs are read back from the run and held to the '
            'same checks.</p><p>Their compiler kept no order inside a trap, so in some runs an ion left its trap past '
            'another one. A real trap needs a physical swap for that. The swaps are now instructions of their own, 18 µs '
            'each, and those runs were timed again with them. Such a download '
            'holds the certified program without swaps, and the programs and clock with them in '
            '<code>with-swaps.json</code>.</p><p>A program linked from several blocks gets its swaps when its page is '
            'made, and the page says how far they move its finish. The tables give the times Lean proved, for the '
            'certified blocks without swaps.</p></details>')


if __name__ == "__main__":
    refresh(sys.argv[1:])
