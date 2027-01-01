"""Programs compiled down every layer: Hamiltonian or circuit, distributed circuit, unit programs,
moving ions.  The cases on the Distributed Computation page that show how the compiler works.

    python -m qccd.site.distributed_programs            compile the cases again (needs QCCDCert and Lean)
"""
from __future__ import annotations

import html
import json
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import NamedTuple

from ..distributed.ir import archive
from ..distributed.ir.case import compile_case
from ..distributed.whole_machine import CHECKER, render_bundle
from .. import project

INPUTS = Path(__file__).resolve().parents[2] / "examples" / "distributed"
CASES_DIR = Path(__file__).parent / "compiled" / "distributed"


class Shown(NamedTuple):
    slug: str
    title: str
    program: str
    machine: str
    seed: int
    watch: str
    homes: tuple = ()                                # the unit each qubit is given; without it the compiler chooses


CASES = (
    # many units and many pairs at the same time
    Shown("ising-square-64-h-trees", "Ising model, 64 spins on 16 H-trees", "ising-square-64.ham", "grid-16-h-trees", 2,
          "An 8 × 8 lattice in 16 patches of four spins. Every unit makes pairs with all its neighbours at once."),
    Shown("ising-square-64-pentagons", "Ising model, 64 spins on 16 pentagons", "ising-square-64.ham", "grid-16-pentagons", 2,
          "The same 48 bonds cross between patches, on units with a dock for each side."),
    Shown("ising-chain-64-racetracks", "Ising chain, 64 spins on 32 racetracks", "ising-chain-64.ham", "line-32-racetracks", 2,
          "31 links work at the same time, so a longer chain takes hardly longer."),
    Shown("ising-chain-64-figure-eights", "Ising chain, 64 spins on 16 figure-eights", "ising-chain-64.ham",
          "line-16-figure-eights", 2, "Four spins in each unit: half as many Bell pairs as with two."),
    Shown("heisenberg-chain-32-racetracks", "Heisenberg chain, 32 spins on 16 racetracks", "heisenberg-chain-32.ham",
          "line-16-racetracks", 2, "Each bond between two units has three couplings, X, Y and Z, and takes a pair for each."),
    Shown("heisenberg-chain-32-combs", "Heisenberg chain, 32 spins on 16 combs", "heisenberg-chain-32.ham",
          "line-16-combs", 2, "Each bond between two units has three couplings, X, Y and Z, and takes a pair for each."),
    Shown("cluster-square-64-h-trees", "Square cluster state, 64 qubits on 16 H-trees", "cluster-square-64.qasm",
          "grid-16-h-trees", 2, "Gates that share no qubit need not wait for each other: the units work in all directions."),
    Shown("cluster-square-64-pentagons", "Square cluster state, 64 qubits on 16 pentagons", "cluster-square-64.qasm",
          "grid-16-pentagons", 2, "The same patches as on the H-trees, on another floorplan."),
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
    # a second architecture for each circuit of the page (`distributed_boards`)
    Shown("ising-4-racetracks", "Ising model, four spins on two racetracks", "ising-4.ham", "two-racetracks", 2,
          "One spin lives apart from the others: one copy of it serves all three of its couplings."),
    Shown("heisenberg-ring-racetracks", "Heisenberg ring, six spins on two racetracks", "heisenberg-ring-6.ham", "two-racetracks", 2,
          "Only two bonds of the ring cross the link."),
    Shown("grover-racetracks", "Grover search on two racetracks", "grover-4.qasm", "two-racetracks", 2,
          "A copy stays open while several CNOTs read it, so 12 Bell pairs are enough. One pair for each remote CNOT makes 24."),
    Shown("grover-mixed", "Grover search on a tree, a racetrack and a grid", "grover-4.qasm", "triangle-tree-racetrack-grid", 2,
          "Three units, with a link between every two."),
    Shown("grover-2-tree-racetrack", "Grover search over four strings, H-tree and racetrack", "grover-2.qasm", "tree-racetrack", 2,
          "The oracle is the first CZ and the reflection the second. Each uses one Bell pair.", (0, 1)),
    Shown("grover-2-comb-eight", "Grover search over four strings, comb and figure-eight", "grover-2.qasm", "comb-figure-eight", 2,
          "The oracle is the first CZ and the reflection the second. Each uses one Bell pair.", (0, 1)),
    Shown("toffoli-tree-racetrack", "Toffoli, H-tree and racetrack", "relay-toffoli.qasm", "tree-racetrack", 2,
          "One Bell pair for the whole gate: a copy of q[0] stays open through four CNOTs."),
    Shown("fourier-tree-racetrack", "Fourier transform, H-tree and racetrack", "two-qubit-fourier.qasm", "tree-racetrack", 2,
          "Five CNOTs and four Bell pairs: two CNOTs in a row read the same copy.", (0, 1)),
    Shown("ghz-7-racetracks", "GHZ state of seven qubits on three racetracks", "branching-tree.qasm", "three-racetracks", 2,
          "Six CNOTs and two Bell pairs: most of the state grows inside the units."),
    Shown("ghz-32-racetracks", "GHZ state of 32 qubits on eleven racetracks", "ghz-32.qasm", "eleven-racetracks", 2,
          "31 CNOTs and 16 Bell pairs: three qubits live in each unit."),
    Shown("phase-ghz-mixed", "GHZ state with a phase, tree, racetrack and grid", "phase-ghz3.qasm", "triangle-tree-racetrack-grid", 2,
          "The racetrack takes the state over from the tree, turns its phase and hands it on to the grid.", (0, 1, 2)),
    Shown("triangle-graph-mixed", "Triangle graph state on a tree, a racetrack and a grid", "triangle-graph.qasm",
          "triangle-tree-racetrack-grid", 2, "Every edge of the graph is a link of the machine, and uses one Bell pair.", (0, 1, 2)),
    Shown("wheel-graph-racetracks", "Wheel graph state on two racetracks", "wheel-graph.qasm", "two-racetracks", 2,
          "Eight CZ gates and two Bell pairs: one copy serves several edges."),
    Shown("parity-5-racetracks", "Parity of five qubits on two racetracks", "parity-accumulator.qasm", "two-racetracks", 2,
          "Three of the five bits cross the link, each with a pair of its own."),
    Shown("parity-phase-comb-eight", "Parity phase, 16 rounds on a comb and a figure-eight", "triangle-parity-phase.qasm", "comb-figure-eight", 2,
          "One copy serves both CNOTs of a round: 16 Bell pairs for 32 remote CNOTs.", (0, 0, 1)),
    Shown("phase-pair-comb-eight", "Two entangled pairs, comb and figure-eight", "relay-and-independent-cnot.qasm", "comb-figure-eight", 2,
          "Two CNOTs that share no qubit share the only link.", (0, 1, 0, 1)),
    Shown("bell-beside-idle-tree-racetrack", "Bell state beside idle ions, H-tree and racetrack", "bell-beside-idle.qasm", "tree-racetrack", 2,
          "One remote CNOT, while two more data ions wait in their traps.", (0, 1, 0, 1)),
    Shown("hub-four-tree-racetrack", "Four CNOTs from one qubit, H-tree and racetrack", "returning-fanout.qasm", "tree-racetrack", 2,
          "One copy of q[0] serves both qubits of the other unit."),
    Shown("uneven-pairs-comb-eight", "Five CNOTs, comb and figure-eight", "weighted-interactions.qasm", "comb-figure-eight", 2,
          "q[1] and q[2] meet three times, so the compiler puts them in one unit."),
    Shown("two-targets-tree-racetrack", "One control, two targets, H-tree and racetrack", "source-request-routes.qasm", "tree-racetrack", 2,
          "The control lives with one of its targets, so one Bell pair is enough."),
    Shown("three-cnots-mixed", "Three CNOTs on a tree, a racetrack and a grid", "three-remote-cnots.qasm", "triangle-tree-racetrack-grid", 2,
          "Two of the three CNOTs stay inside a unit."),
    Shown("relay-beside-mixed", "Relayed CNOT beside a direct one, tree, racetrack and grid", "relayed-beside-direct.qasm",
          "triangle-tree-racetrack-grid", 2, "One copy of q[0] serves both of its CNOTs, and the third CNOT needs no pair."),
    Shown("shared-control-comb-eight", "One control, three targets, comb and figure-eight", "shared-control.qasm", "comb-figure-eight", 2,
          "One copy serves two CNOTs. The ZZ rotation between the units needs a second pair.", (0, 0, 1, 1)),
    Shown("relay-phase-mixed", "Relayed CNOT with a phase, tree, racetrack and grid", "relayed-phase-beside-direct.qasm",
          "triangle-tree-racetrack-grid", 2, "q[0] carries a phase, and one copy of it still serves both of its CNOTs."),
    Shown("relay-cnot-tree-racetrack", "Relayed CNOT, H-tree and racetrack", "relayed-cnot.qasm", "tree-racetrack", 2,
          "The copy of q[0] stays open between its two CNOTs."),
    Shown("cnot-past-line", "CNOT past the middle unit of a line", "cnot-past-a-qubit.qasm", "line-racetrack-grid-eight", 2,
          "The outer units have no link: the middle one copies the copy on, and its own qubit keeps its phase.", (0, 1, 2)),
    Shown("two-targets-phase-mixed", "One control, two targets with T, tree, racetrack and grid", "overlap-triangle.qasm",
          "triangle-tree-racetrack-grid", 2, "Each target is in a unit of its own: two Bell pairs, on two links.", (0, 1, 2)),
    Shown("order-three-mixed", "Three CNOTs in a row and apart, tree, racetrack and grid", "paired-cnot-order.qasm",
          "triangle-tree-racetrack-grid", 2, "One CNOT crosses a link, and the other two stay inside a unit."),
    Shown("two-chains-comb-eight", "Two chains of two CNOTs, comb and figure-eight", "two-cnot-chains.qasm", "comb-figure-eight", 2,
          "Each qubit is a control and then a target, so every CNOT needs a pair of its own.", (0, 1, 0, 1)),
    Shown("six-cnots-racetracks", "Six CNOTs on two racetracks", "critical-bell-chain.qasm", "two-racetracks", 2,
          "One copy of q[2] serves both CNOTs that cross the link."),
    Shown("fanout-2-comb-eight", "Two fan-out rounds, comb and figure-eight", "fanout-repeat.qasm", "comb-figure-eight", 2,
          "One Bell pair a round: both targets read the same copy.", (0, 1, 1)),
    Shown("fanout-32-tree-racetrack", "32 fan-out rounds, H-tree and racetrack", "fanout-32.qasm", "tree-racetrack", 2,
          "32 Bell pairs for 64 remote CNOTs: both targets of a round read the same copy.", (0, 1, 1)),
    Shown("ghz-rounds-comb-eight", "Two GHZ rounds, comb and figure-eight", "repeat-joint-shuttles.qasm", "comb-figure-eight", 2,
          "One CNOT of each round crosses the link.", (0, 0, 1)),
    Shown("bell-rounds-3-tree-racetrack", "Two Bell circuits, 3 rounds over one link", "independent-source.qasm", "tree-racetrack", 2,
          "Two circuits that share no qubit share the only link.", (0, 1, 0, 1)),
    Shown("bell-rounds-12-tree-racetrack", "Two Bell circuits, 12 rounds over one link", "parallel-rounds.qasm", "tree-racetrack", 2,
          "Two circuits that share no qubit share the only link.", (0, 1, 0, 1)),
    Shown("bell-rounds-128-tree-racetrack", "Two Bell circuits, 128 rounds over one link", "bell-rounds-128.qasm", "tree-racetrack", 2,
          "One link delivers all 256 Bell pairs.", (0, 1, 0, 1)),
)


def given(x: Shown) -> tuple[str, dict]:
    """What the case is compiled from: its program and its machine, as they are in its download."""
    machine = json.loads((INPUTS / f"{x.machine}.machine.json").read_bytes())
    return (INPUTS / x.program).read_text(encoding="utf-8"), machine | ({"homes": list(x.homes)} if x.homes else {})


def build(x: Shown) -> str:
    """Compile a case and keep it; its hardware rules in one line."""
    program, machine = given(x)
    bundle = compile_case(x.slug, program, machine, seed=x.seed)
    got = archive.examine(bundle)
    if not got["ok"]:
        raise ValueError(f"{x.slug} fails a check:\n{archive.report(got)}")
    bundle["verdict"] = got["said"]
    return f'{archive.save(CASES_DIR / f"{x.slug}.zip", bundle, machine).name} {got["checks"]["hw"][0]["how"]}'


def refresh(only=()) -> None:
    from ..distributed.ir.proof import compiled

    compiled()                                   # the Lean checker, once, before the cases need it
    todo = [x for x in CASES if not only or x.slug in only]
    failed = []
    with ProcessPoolExecutor(5) as pool:
        for made in as_completed([pool.submit(build, x) for x in todo]):
            try:
                print(made.result(), flush=True)
            except Exception as e:  # noqa: BLE001 -- the other cases are still worth compiling
                failed.append(str(e))
                print("FAILED", e, flush=True)
    if failed:
        raise SystemExit(f"{len(failed)} of {len(todo)} cases failed")


LAYERS = (
    ("Hamiltonian", "model.ham", "the spins, their couplings and how long to evolve them",
     "The circuit's rotations are the product formula's, for any number of spins. How far the formula is from the exact evolution is given."),
    ("Circuit", "circuit.qasm", "gates on qubits, no machine", ""),
    ("Distributed circuit", "machine.dqc", "which unit does each gate, and where a Bell pair lets it read a qubit of another "
     "unit (<code>share</code>, <code>close</code>)",
     "Every gate has its operands in its unit, every half of a pair a free port, and the gates are the circuit's."),
    ("Unit programs", "units.net", "one program for each unit and each factory link: <code>try</code>, "
     "<code>receive</code>, <code>measure</code>, <code>send</code>, <code>await</code>",
     "Lean proves for all their runs, however fast each unit is: they finish, no port ever holds two ions, and the data ends in the circuit's state."),
    ("Hardware", "", "ion moves, laser pulses, factory attempts",
     "The pulses are read back from the finished program, and Lean checks that they are one of the runs of the unit programs."),
)


def commands(bundle: dict, seed: int, name: str) -> list[str]:
    """How a reader compiles and checks a design again, with nothing but its download."""
    first = archive.TEXTS["ham" if "ham" in bundle["ir"] else "source"]
    return [f"Compile it again from the files in its download: python -m qccd.distributed compile {first} machine.json "
            f"--seed {seed} --out again.zip",
            f"Check the download: python -m qccd.distributed verify {name}"]


def at_once(bundle: dict) -> int:
    """The most pairs that exist at one moment: from their herald until the copy they carry is read."""
    run, = bundle["segments"]
    read = {name: t for t, _, _, _, name in run["messages"]}
    turns = [x for p in run["pairs"] for x in ((p["end"], 1), (read[f"e{p['job']}.b"], -1))]
    return max((sum(n for t, n in turns if t <= now) for now, _ in turns), default=0)


def design(folder: Path, put, slug: str) -> str:
    """The design page of a case, and its row in the guide's table."""
    from ..distributed.ir.check import read_qasm

    x = next(x for x in CASES if x.slug == slug)
    file = CASES_DIR / f"{x.slug}.zip"
    bundle = archive.load(file)
    (folder / file.name).write_bytes(file.read_bytes())
    rel = f"distributed/designs/{x.slug}/index.html"
    units = [m["arch"]["name"] for m in bundle["modules"]]
    shares = len(bundle["segments"][0]["pairs"])
    tries = sum(len(p["attempts"]) for p in bundle["segments"][0]["pairs"])
    homes = {q: u for u, m in enumerate(bundle["modules"]) for q in m["homes"]}
    remote = sum(len({homes[q] for q in g.args}) > 1 for g in read_qasm(bundle["ir"]["source"])[1])
    many = lambda n, thing: f"{n} {thing}{'' if n == 1 else 's'}"
    facts = [x.watch, f"{many(shares, 'Bell pair')} for {many(remote, 'gate')} between units, up to {at_once(bundle)} at the same "
             f"moment; the factories made {many(tries, 'attempt')}",
             *commands(bundle, x.seed, file.name)]
    page = render_bundle(bundle, folder.parent / rel, title=x.title, lede=x.watch, facts=facts, index="../../",
                         reproduce={"href": f"../../{file.name}", "name": file.name}, check=CHECKER)
    put(rel, page.read_text(encoding="utf-8"), 3, "distributed")
    return (f'<tr><th scope="row"><a href="designs/{x.slug}/">{html.escape(x.title)}</a></th>'
            f'<td>{html.escape(", ".join(map(str, (f"{n} × {u}" if n > 1 else u for u, n in Counter(units).items()))))}</td>'
            f'<td>{shares} for {remote}</td><td>{at_once(bundle)}</td><td>{tries}</td>'
            f'<td>{bundle["ir"]["ends"] / 1e6:.2f}</td><td>{x.watch}</td></tr>')


def catalog(folder: Path, put) -> str:
    """The section of the guide, and a design page for each case."""
    rows = [design(folder, put, x.slug) for x in CASES]
    layers = "".join(f'<tr><th scope="row">{t}</th><td>{f"<code>{f}</code>" if f else ""}</td><td>{says}</td><td>{held}</td></tr>'
                     for t, f, says, held in LAYERS)
    return ('<h2 id="programs">From a Hamiltonian to moving ions</h2>'
            '<p>The units, their links and their Bell-pair factories are given. The compiler decides where each qubit lives and '
            'which qubits are shared, and writes every step down as a program you can read. A Design shows these programs in '
            'columns beside the ions. Press Play and the line being performed lights up in all of them; click a line to go to '
            'the moment it happens; press Edit to change a program and check it in the page.</p>'
            '<div class="tw"><table><thead><tr><th>Design</th><th>Units</th><th>Bell pairs for gates between units</th><th>Pairs at the same moment</th>'
            '<th>Factory attempts</th><th>Time, ms</th><th>What to watch</th></tr></thead><tbody>' + "".join(rows) + '</tbody></table></div>'
            '<details><summary>What each program says, and what it is checked against</summary><div class="tw"><table><thead><tr>'
            '<th>Program</th><th>File</th><th>What it says</th><th>What is checked</th></tr></thead><tbody>' + layers +
            f'</tbody></table></div><p><a href="{project.source("docs/distributed-languages.md")}">The languages in full, and what is proved, '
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
