"""Write Goal 3's boards (task releases): one per fixed code -- a maintainer tool.

    python goals/goal3/boards.py                 # writes any release that is missing; never rewrites one

A Goal 3 release is one code's memory as ONE experiment: the code's Z memory for d rounds, read
out in the program, every ion reset, then its X memory for d rounds, read out by the grader
(`qccd.qec.stim_import.memory_seq` over `codes/<code>_{z,x}`).  A submission is then one design,
and the grader's two numbers are the ones the Goal 3 figure plots:

* `ler_per_round` = 1 - (1 - p_Z)(1 - p_X): a shot fails when either memory does, and a round is
  one memory's (the experiment's `rounds` is d);
* time per round = `T_quantinuum` / 2d, both memories' rounds.

Releases 1 (bb72: 1 and 2) took Goal 1's physics, noise model and metrics (qccd-physics@2,
qccd-noise@2, the `quantinuum` table).  Releases 2 (bb72: 3, 2026-12-01) took qccd-physics@5 and
qccd-noise@5.  Releases 3 (bb72: 4, 2026-12-01) are the paper's error model exactly
(Table II, Eqs. 1-2, App. B; the user: "100% consistent with the paper"): qccd-physics@6 and
qccd-noise@6 on the `helios` table, and `"pricing": "paper"`, so the grader prices a design as the
final run's sweep does -- each rail measured from the design's geometry and carried at 4 m/s, each
family's steps composed from the table's rows and nothing else (`qccd.arch.paper`).
The current releases (4; bb72: 5, 2026-12-14) are releases 3 with the paper's new measurement
crosstalk, qccd-noise@7: after a measurement step an unmeasured ion is disturbed once, at the
nearest-ion rate (2.1e-4) if a measured ion shares its trapping site and at the global rate (4.3e-5)
otherwise (Ke Sun, 2026-12-14).  The physics is the same document: a measurement takes 150 us and a
reset 20 us (adopted values; `primitives.measure.us` and `primitives.reset.us` of qccd-physics@6).
Releases 4 (bb72: 5) ran on that.  Releases 5 (bb72: 6, 2026-12-15) are releases 4 on
qccd-physics@7, the same table with the paper's two new durations: a measurement takes 120 us and a
reset 10 us (Ke Sun, 2026-12-15); the noise model was still qccd-noise@7.  Releases 6 (bb72: 7,
2026-12-16) are releases 5 under qccd-noise@8 (Yuewen Hou and John Ye, 2026-12-16): leakage
is sampled, not folded.  A leaked ion skips its gates and its noise, the partner of a gate it skips
takes X, Y and Z each with 4 p2Q / 15, it reads out at random, and the cooling before its next gate
repumps it (to |0> 0.78, |1> 0.10, leaked 0.12).  Clifft samples it (`qccd.qec.leakage`); the
decoder's prior is the circuit with every leak folded into depolarization, as qccd-noise@7 wrote it.
The current releases (7; bb72: 8, 2026-12-17) are the paper's error model as Ke Sun's draft writes it
(Table I and App. B, 2026-12-17): qccd-noise@9 charges a two-ion gate for the MEAN of its two ions'
n-bar and has no standalone-reset crosstalk; qccd-physics@8 charges no background heating on top of a
split, merge, in-chain swap or junction crossing (its own heat is the whole), adds a crossing's 1 us to
its rails' time, and heats a staying C2LR crystal as a swapping one.
The circuit, detectors and LER budget are release 1's, byte for byte.
The LER budget is the sweep's (sweep.py BUDGET) without its time limit: every colour point of the
sweep stopped on its error count, and a time limit would make the estimate depend on the
machine.  Each manifest says `"goal": "goal3"`, which keeps these boards off Goal 1's ranking.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
for p in (ROOT, ROOT / "tools"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from make_releases import LER_METRICS, METRICS_2, PER_LOGICAL, PHYSICS_2  # noqa: E402

from qccd.qec.experiments import MemoryExperiment  # noqa: E402
from qccd.qec.stim_import import memory_seq  # noqa: E402
from qccd.workspace.tasks import RELEASES_DIR, build_release, find_release  # noqa: E402

SEED = 20261029
_MATCH = {"decoder": "pymatching", "max_shots": 2_000_000, "max_errors": 200, "seed": SEED}
_BPOSD = {"decoder": "bposd", "max_shots": 2_000_000, "max_errors": 200, "batch": 10_000, "seed": SEED,
          "bp_max_iter": 30}
_LONG = {"compile_timeout_s": 3600, "lean_timeout_s": 3600}
_ROUNDS = {3: "Three", 5: "Five", 6: "Six", 7: "Seven", 10: "Ten", 12: "Twelve"}
#: the noise model the current releases pin (sweep.py NOISE; a test holds the two and the manifests equal)
NOISE = "qccd-noise@9"
_NOISE = ("Goal 3 fixes this code and compares architectures by the time per round and the logical error "
          "rate per round (a round fails when either memory does) under the paper's error model "
          f"({NOISE}, qccd-physics@8): every rail measured from the machine's geometry and carried at "
          "4 m/s, every family's own steps built from the table's rows, every operation its table time "
          "(a measurement 120 us, a reset 10 us, a junction crossing 1 us on top of its rails). Every ion "
          "heats at 29 quanta/s except over a split, merge, swap or junction crossing, whose own heat is "
          "the whole; a two-ion gate pays 9.5e-4 a quantum of the mean of its two ions' heat. After a "
          "measurement step every unmeasured ion is "
          "disturbed once: at the nearest-ion rate 2.1e-4 if a measured ion shares its trap, at the "
          "global rate 4.3e-5 otherwise. An ion can leak (1.2e-4 per ion after a two-ion gate, 1.12e-5 after "
          "a pulse, 4.0e-4 per 55 ms idle): a leaked ion skips its gates and noise, the partner of a gate it "
          "skips is disturbed instead, it reads out at random, and the cooling before its next gate "
          "repumps it. The leaks are sampled with Clifft; the decoder's prior folds them into depolarization.")
#: the time a round is ranked by: the replay on the paper's `helios` table
METRICS_G3 = [{"name": "T_helios", "unit": "ms", "better": "low",
               "about": "replayed time under corrected_model('helios'), the paper's table"}] + METRICS_2[1:]
#: the physics document the current releases carry (sweep.py PHYSICS_ID; a test holds them equal)
PHYSICS = ROOT / "qccd" / "workspace" / "physics" / "qccd-physics@8.json"
_SCHEDULE = {
    "surface": "the hook-safe N-Z schedule (circuit distance {d})",
    "color": "the off-the-hook schedule with one auxiliary per plaquette (circuit distance {cd}, "
             "arXiv:2603.28852)",
    "bb": "Bravyi et al.'s depth-8 schedule (arXiv:2308.07915; circuit distance {cd})",
    "hgp": "the coloration schedule of Tremblay, Delfosse and Beverland (arXiv:2109.14609, Algorithm 1: X "
           "checks, then Z checks, seven layers each; circuit distance {cd}); the code is the product of "
           "the [7,4,3] Hamming code with itself",
}

#: the starter of a code no grid compiles: the lowest-LER design the reference compiler does
#: compile (C2LR aside: on a Goal 3 release its own physics makes it exploratory).  Release 2
#: (2026-11-02) is release 1 with its starter's junction-corner twin, as every ring on the site
#: since 2026-11-01 (families.py): the same 192 slots and 96 docks.  Release 1, with the
#: corner-trap conveyor96_96d, is kept; a goal shows a task's newest release.
_BB72_START = {"generator": "ring", "name": "conveyor96_96d_j",
               "params": {"width": 98, "height": 2, "verticals": 96, "corners": "junction"}}

#: code, release, order on the Leaderboard, starter (the sweep's lowest-LER grid as (a, b), or a
#: device), limits
RELEASES = [
    ("surface3", "7", 20, (5, 5), None),
    ("surface5", "7", 21, (9, 8), None),
    ("surface7", "7", 22, (10, 9), _LONG),
    ("color3", "7", 23, (4, 3), None),
    ("color5", "7", 24, (6, 5), None),
    ("color7", "7", 25, (9, 8), _LONG),
    ("bb72", "8", 26, _BB72_START, _LONG),
    ("hgp58", "7", 27, (12, 12), _LONG),
]


def task_id(code: str) -> str:
    return f"goal3_{code}_mem"


def release_id(code: str) -> str:
    """The code's current release, `<task>@<release>`."""
    return next(f"{task_id(c)}@{r}" for c, r, *_ in RELEASES if c == code)


def experiment(code: str) -> MemoryExperiment:
    """The release's experiment: the code's Z memory, then its X memory, on the same ions."""
    one = {}
    for b in ("z", "x"):
        d = HERE / "codes" / f"{code}_{b}"
        one[b] = MemoryExperiment.from_spec(json.loads((d / "detectors.json").read_text(encoding="utf-8")),
                                            (d / "circuit.qasm").read_text(encoding="utf-8"))
    meta = json.loads((HERE / "codes" / f"{code}_z" / "meta.json").read_text(encoding="utf-8"))
    return memory_seq(one["z"], one["x"], name=f"{code}seq_r{meta['rounds']}", code=f"{meta['builder']}_seq")


def describe(code: str, exp: MemoryExperiment) -> tuple[str, str]:
    meta = json.loads((HERE / "codes" / f"{code}_z" / "meta.json").read_text(encoding="utf-8"))
    n, k, d = meta["nkd"]
    name = {"surface": "rotated surface code", "color": "6.6.6 colour code",
            "bb": "bivariate bicycle code", "hgp": "hypergraph product code"}[meta["builder"]]
    title = f"Goal 3: {name}, distance {d}"
    words = _ROUNDS[exp.rounds]
    sched = _SCHEDULE[meta["builder"]].format(d=d, cd=meta["circuit_distance_upper_bound"])
    ions = exp.n_data + exp.n_ancilla
    text = (f"{words} rounds of the [[{n},{k},{d}]] {name} as a Z memory, read out in the program; every ion "
            f"reset; then {words.lower()} rounds as an X memory, read out by the grader ({ions} ions: "
            f"{exp.n_data} data, {exp.n_ancilla} ancillas, reset and reused every round). The circuit is "
            f"{sched}. " + _NOISE)
    return title, text


def main() -> int:
    physics = json.loads(PHYSICS.read_text(encoding="utf-8"))
    for code, release, order, start, limits in RELEASES:
        task = task_id(code)
        if (RELEASES_DIR / f"{task}@{release}").exists():
            print(f"{task}@{release} exists; left alone")
            continue
        exp = experiment(code)
        title, text = describe(code, exp)
        budget = _MATCH if exp.matchable else _BPOSD
        d = build_release(task, release, exp.qasm, physics, title=title, description=text, out_dir=RELEASES_DIR,
                          metrics=METRICS_G3 + LER_METRICS + [PER_LOGICAL], rank_by="ler_per_round",
                          starter=start if isinstance(start, dict) else
                          {"generator": "grid", "name": f"grid{start[0]}x{start[1]}", "params": {"a": start[0], "b": start[1]}},
                          order=order, rank_table="helios", tables=["helios"], limits=limits, pricing="paper",
                          qec={"experiment": exp.name, "detectors": exp.spec(), "noise": NOISE,
                               "ler": budget, "logical_qubits": exp.logical_qubits,
                               "n_ions": exp.n_data + exp.n_ancilla},
                          goal="goal3")
        rel = find_release(f"{task}@{release}")
        print(f"{rel.id}: {rel.title} -> {d} ({rel.digest[:23]}...)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
