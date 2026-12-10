"""L5: a co-design's code on a QCCD machine, compiled, judged, and drawn as a Studio page.

Every entry of the Fault-tolerant Hamiltonian Simulation section names a machine point of one of
Goal 3's architecture families (goals/goal3/families.py).  What runs on it is the error-correction
round that ends every logical instruction of the design, on one code block: the code's syndrome
extraction (`qccd.hamsim.syndrome`), as a memory experiment.  It is compiled exactly as a Goal 3
point is (goals/goal3/sweep.py: the family's device on the Helios-class physics, the family's
router, cooling), judged by the family's own rule set, replayed for its time, and drawn by
`render_html` with the circuit's source map, so the page shows the programme against the circuit.

    python -m qccd.hamsim compile [--entry ID ...]     # minutes a point; writes <work>/<point>/
    python -m qccd.hamsim pages --out DIR               # the Studio pages, from what compile left

A work folder holds device.arch.json, circuit.qasm, prog.cooled.tsir.json, prog.qcert.json,
compile.json and result.json (the numbers the catalogue reads).  Like Goal 3's, the compile skips
the Lean step: R10 is not claimed.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GOAL3 = ROOT / "goals" / "goal3"
TABLE = "helios"
ROUNDS = 1
BASIS = "Z"
#: the record of each published point, committed: what the catalogue ranks by, and what a page must
#: replay to.  An unpublished entry's records and work stay in the private folder.
RECORDS = ROOT / "qccd" / "hamsim" / "points"
PRIVATE = ROOT / "hamsim-private"


def work_dir(name: str, private: bool) -> Path:
    return (PRIVATE / "work" if private else ROOT / "out" / "hamsim" / "work") / name


def record(name: str, private: bool) -> dict | None:
    """A compiled point's record (result.json as compile_point wrote it), or None."""
    f = (PRIVATE / "points" if private else RECORDS) / f"{name}.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None


def save_record(res: dict, private: bool) -> Path:
    d = PRIVATE / "points" if private else RECORDS
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"{res['point']}.json"
    f.write_text(json.dumps(res, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    return f


def _goal3():
    """Goal 3's sweep and family tables, the one definition of a family's machine and compiler."""
    for p in (ROOT, ROOT / "Codesign" / "scripts", GOAL3):
        if str(p) not in sys.path:
            sys.path.insert(0, str(p))
    import families
    import sweep
    return sweep, families


def point(code, family: str, name: str) -> dict:
    """The named design point of a Goal 3 family, sized for `code`'s memory experiment."""
    _, families = _goal3()
    meta = {"ions": 2 * code.n, "n_ancilla": code.n}          # one ancilla per check, X and Z
    for p in families.points_for(family, meta):
        if p["name"] == name:
            return p
    raise KeyError(f"{family} has no point {name} for {code.n} data qubits")


def compile_point(code, family: str, name: str, work: Path | None = None, *, private: bool = False,
                  rounds: int = ROUNDS, basis: str = BASIS) -> dict:
    """Compile the code's memory round on the point, judge it, write result.json and the point's
    record; returns it."""
    work = work or work_dir(name, private)
    from . import syndrome
    sweep, _ = _goal3()
    pt = point(code, family, name)
    exp = syndrome.memory_experiment(code, rounds=rounds, basis=basis)
    work.mkdir(parents=True, exist_ok=True)
    (work / "circuit.qasm").write_text(exp.qasm, encoding="utf-8")
    arch_p = work / "device.arch.json"
    arch_p.write_text(json.dumps(sweep.device_doc(pt, exp), indent=1), encoding="utf-8")
    t0 = time.time()
    sweep.compile_point(pt, exp, arch_p, work)
    seconds = round(time.time() - t0, 1)
    res = {**measure(work, family), "family": family, "point": name, "about": pt.get("about", ""),
           "rounds": rounds, "basis": basis, "ions": exp.n_data + exp.n_ancilla, "compile_seconds": seconds,
           "schedule": "SCHEDULE_B2"}
    (work / "result.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    save_record(res, private)
    return res


def _judged(work: Path, family: str):
    from qccd.arch import load
    from qccd.compile.decode import insert_decodes
    from qccd.cost.models import corrected_model
    from qccd.ir.tsir import TSIR
    from qccd.ruleset import check, legacy_config
    from qccd.ruleset import load as load_rules
    from qccd.ruleset.compile import circuit_of_certificate
    from qccd.ruleset.programme import programme_execution
    from qccd.verify import verify
    _, families = _goal3()
    arch = load(str(work / "device.arch.json"))
    plain = TSIR.load(str(work / "prog.cooled.tsir.json"))
    prog = insert_decodes(TSIR.load(str(work / "prog.cooled.tsir.json")))
    cert = json.loads((work / "prog.qcert.json").read_text(encoding="utf-8"))
    model = corrected_model(TABLE)
    rs = load_rules(families.RULES[family])
    judged = check(rs, programme_execution(plain, arch, model, circuit=circuit_of_certificate(cert),
                                           rule_config=legacy_config(rs) or None, check_metrics=False))
    report = verify(prog, arch, model, check_metrics=False, rule_config=legacy_config(rs) or None)
    return arch, prog, cert, model, rs, judged, report


def measure(work: Path, family: str) -> dict:
    """The numbers of a compiled point, by replay: time, instructions, and every rule's verdict."""
    from qccd.ruleset import FAILS
    _, prog, _, _, rs, judged, report = _judged(work, family)
    failed = sorted(x.id for x in judged.results if x.verdict == FAILS)
    return {"T_ms": report.result.total_us / 1000.0, "instructions": len(prog), "rule_set": rs.name,
            "rules": len(judged.results), "rules_failed": failed, "table": TABLE}


def render(work: Path, page: Path, *, title: str, index_href: str, max_frames: int = 20000, stack=None,
           check: str | None = None) -> dict:
    """The point's Studio page: the programme on its machine against the circuit, with the family's
    rules and the replayed time; `index_href` is the leaderboard the co-design is listed on,
    relative to `page`.  `stack` is the co-design's program texts (`lang.stack.load`): the page
    then shows them as the layers above the circuit, each circuit operation linked to the protocol
    line it comes from.  `check` is the address of the page checker's worker (`lang.web`), relative
    to `page`: with it the reader can edit the texts and check them again in the page."""
    from qccd.viz.render import render_html
    _goal3()                     # puts Codesign/scripts on the path
    import bb_studio as B
    res = json.loads((work / "result.json").read_text(encoding="utf-8"))
    arch, prog, cert, model, rs, judged, report = _judged(work, res["family"])
    source = B.build_source(prog, cert, work / "circuit.qasm")
    t_ms = report.result.total_us / 1000.0
    if abs(t_ms - res["T_ms"]) > 1e-6 * max(1.0, res["T_ms"]):
        raise ValueError(f"{work}: replays to {t_ms} ms, result.json says {res['T_ms']} ms")
    failed = res["rules_failed"]
    claim = (f"{res['family']} {res['point']}: one syndrome round of the code ({res['ions']} ions) in "
             f"{t_ms:.2f} ms on the {TABLE} table")
    lede = (f"{claim}  |  {len(prog)} instructions against {len(source['ops'])} circuit statements; rules "
            f"{'all pass' if not failed else 'FAILED ' + ' '.join(failed)}")
    page.parent.mkdir(parents=True, exist_ok=True)
    numbers = {"compiled": "compiled as a Goal 3 point is, by the family's baseline router; the Lean step is "
                           "skipped, so R10 is not claimed here",
               "schedule": "the eight-layer syndrome extraction of Ismail et al. 2026 (App. B.2)"}
    layers = None
    if stack is not None:
        from .lang import stack as lstack
        ops = source["ops"]
        layers = lstack.payload(
            stack, [(o["name"], tuple(o["q"])) for o in ops], op_ids=[o["i"] for o in ops], compiled="syndrome",
            machine=f"{res['family']} {res['point']}",
            note=("The animation is one round of error correction of one code block: the protocol "
                  "<b>syndrome</b>, tagged <i>on the machine</i>, which ends every instruction of the logical "
                  "circuit. An instruction's own gates are lowered by its protocol and checked; their machine "
                  "programme is not compiled yet."))
        if check:
            layers["check"] = check
    render_html(B._publishable(arch), prog, report.result, model, page,
                kicker="FAULT-TOLERANT HAMILTONIAN SIMULATION", headline=f"{title} on {res['point']}",
                lede=lede, source=source, template_stems="*", max_frames=max_frames,
                ruleset={"ruleset": rs.name, "title": rs.title, "results": judged.to_json()["rules"],
                         "note": "The machine's family is judged by its own rule set, as on Goal 3."},
                notes=B.study_notes({"key": res["point"], "claim": claim}, [], numbers, index_href),
                layers=layers)
    return {"page": str(page), "bytes": page.stat().st_size, "instructions": len(prog), "rules_failed": failed}
