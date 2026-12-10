"""L5: a co-design's code on a QCCD machine, compiled, judged, and drawn as a Studio page.

Every entry of the Fault-tolerant Hamiltonian Simulation section names a machine point of one of
Goal 3's architecture families (goals/goal3/families.py).  What runs on it is one of two things
(the entry's `runs`):

* `step`: ONE WHOLE TROTTER STEP of the design -- every instruction of its logical circuit, its
  own gates and the round of error correction that ends it, one attempt of each rotation -- on
  one Cyclone ring that holds every code block, the resource block and their ancillas
  (`qccd.hamsim.step` says which ions stand still and which turn, and where; `compile_step`);
* `round`: the round of error correction alone, on one code block: the code's syndrome
  extraction (`qccd.hamsim.syndrome`) as a memory experiment (`compile_point`), for a design
  whose step no machine holds yet.

Either is compiled as a Goal 3 point is (goals/goal3/sweep.py: the family's device on the
Helios-class physics, the family's router, cooling), judged by the family's own rule set,
replayed for its time, and drawn by `render_html` with the circuit's source map, so the page
shows the programme against the circuit.

    python -m qccd.hamsim step ENTRY          # a step: design the ring, compile, judge, write the record

A round is compiled when its page is first built (`site.studio_pages`, seconds); a step's page is
built from the work folder the command left, or compiles the record's own plan again.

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


def step_point(x: int, capacity: int) -> dict:
    """The Cyclone ring of `x` traps of `capacity` ions, as a Goal 3 point."""
    return {"family": "Cyclone", "name": f"cyclone{x}_n{capacity}", "generator": "cyclone",
            "params": {"x": x, "n": capacity}, "deck": {"x": x, "n": capacity},
            "about": f"Cyclone: a ring of {x} traps of up to {capacity} ions, its corners L-shaped junctions"}


def step_circuit(st, registers: list[str] | None = None):
    """One step of the stack `st` as the circuit a ring is given (`lang.compile.step_circuit`),
    its registers in the order `registers` (default: `step.order`, the still ones first)."""
    from . import step as stp
    from .lang import compile as comp
    low = st.lowered()
    return comp.step_circuit(low, st.qec, registers or stp.order(comp.step_wires(low, st.qec)),
                             title=f"one Trotter step of {st.lq_file}")


def step_rounds(st, sc) -> int:
    """The rounds of error correction in a step's circuit: one for every block in every call of an
    extraction protocol (a two-block instruction ends with a round of each)."""
    ext = [(p.line, p.end) for p in st.qec.protocols.values() if p.kind == "extraction"]
    reg = [r for r, size in sc.registers for _ in range(size)]
    return len({(k, ls[:-1], sc.wires[reg[q]]["of"]) for (k, ls), (_, qs, _) in zip(sc.owner, sc.ops)
                if any(a <= ls[-1] <= b for a, b in ext) for q in qs if not sc.wires[reg[q]]["data"]})


def circuit_digest(text: str) -> str:
    import hashlib
    return hashlib.sha256(text.replace("\r\n", "\n").encode("utf-8")).hexdigest()


def compile_step(st, x: int, work: Path | None = None, *, private: bool = False, plan: dict | None = None,
                 iters: int = 4000, polish: int = 300, log=None) -> dict:
    """Compile one whole Trotter step of the stack `st` on a Cyclone ring of `x` traps, judge it,
    write result.json and the point's record; returns it.  `plan` is a design to compile again
    (a record's `plan`): without one the ring is designed here (`step.design`, minutes)."""
    from . import step as stp
    from ..compile import cyclone_router
    sweep, _ = _goal3()
    if plan is None:
        sc, ring = stp.design(st, x, iters=iters, polish=polish, log=log)
    else:
        ring = stp.RingPlan.from_json(plan)
        sc = step_circuit(st)
    pt = step_point(ring.x, ring.capacity)
    work = work or work_dir(pt["name"], private)
    work.mkdir(parents=True, exist_ok=True)
    arch_p = work / "device.arch.json"
    arch_p.write_text(json.dumps(sweep.device_doc(pt, None), indent=1), encoding="utf-8")
    router_plan, n_still = ring.router_plan(sc)
    t0 = time.time()
    cyclone_router.compile_with_router(sc.qasm, arch_p, work, n_data=n_still, table=TABLE, plan=router_plan)
    seconds = round(time.time() - t0, 1)
    rounds = step_rounds(st, sc)
    res = {**measure(work, "Cyclone"), **against_circuit(work), "family": "Cyclone", "point": pt["name"], "about": pt["about"],
           "what": "step", "ions": sum(size for _, size in sc.registers), "ions_still": n_still,
           "registers": [list(r) for r in sc.registers], "circuit_ops": len(sc.ops),
           "circuit_sha256": circuit_digest(sc.qasm), "ring_steps": stp.steps(sc, ring), "rounds": rounds,
           "plan": ring.to_json(), "compile_seconds": seconds}
    (work / "result.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    save_record(res, private)
    return res


def _loaded(work: Path, family: str):
    """A compiled point as its pages read it: machine, programme (with its decodes), certificate,
    cost model and the family's rule set."""
    from qccd.arch import load
    from qccd.compile.decode import insert_decodes
    from qccd.cost.models import corrected_model
    from qccd.ir.tsir import TSIR
    from qccd.ruleset import load as load_rules
    _, families = _goal3()
    arch = load(str(work / "device.arch.json"))
    prog = insert_decodes(TSIR.load(str(work / "prog.cooled.tsir.json")))
    cert = json.loads((work / "prog.qcert.json").read_text(encoding="utf-8"))
    return arch, prog, cert, corrected_model(TABLE), load_rules(families.RULES[family])


def _judged(work: Path, family: str):
    from qccd.ir.tsir import TSIR
    from qccd.ruleset import check, legacy_config
    from qccd.ruleset.compile import circuit_of_certificate
    from qccd.ruleset.programme import programme_execution
    from qccd.verify import verify
    arch, prog, cert, model, rs = _loaded(work, family)
    plain = TSIR.load(str(work / "prog.cooled.tsir.json"))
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


def against_circuit(work: Path) -> dict:
    """The compiled programme against the circuit its certificate holds, by the certificate
    checks that need no Clifford circuit (Compiler/bridge/check_cert.py): every circuit operation
    has its instruction in the programme, of its kind and on its own ions (`check_witnesses`), and
    every qubit's operations run in the circuit's order, even where two commute
    (`check_program_order`).  The numbers of problems, and the first when there is one."""
    import importlib.util
    import re
    from qccd.ir.tsir import TSIR
    spec = importlib.util.spec_from_file_location("hamsim_check_cert", ROOT / "Compiler" / "bridge" / "check_cert.py")
    cc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cc)
    cert = json.loads((work / "prog.qcert.json").read_text(encoding="utf-8"))
    prog = TSIR.load(str(work / "prog.cooled.tsir.json"))
    out: dict = {}
    for key, probs in (("witness_problems", cc.check_witnesses(cert, prog)),
                       ("order_violations", cc.check_program_order(cert, prog))):
        out[key] = next((int(m.group(1)) for p in probs for m in [re.match(r"\.\.\. (\d+) ops in all", p)] if m), len(probs))
        if probs:
            out.setdefault("against_circuit_first", probs[0][:240])
    return out


#: the most instructions one page of a whole step animates.  A page keeps where every ion is at every
#: instruction it animates, so a step of some hundred and forty thousand instructions on 252 ions is
#: shown whole in parts that follow one another, each a page of its own
STEP_PART = 10000


def step_parts(prog, size: int = STEP_PART) -> list[tuple[int, int]]:
    """Where a whole step is cut into parts: [first, end) positions in the programme, each part at
    most `size` instructions.  Every cut is at a cooling of every ion (a `cool` that names none):
    there each ion stands in a trap and is cold, so the part that starts there starts from a state
    an `init` can state exactly, and replays as the step does from there on."""
    from bisect import bisect_right
    ins = prog.instructions
    cools = [n for n, i in enumerate(ins) if i.type == "cool" and i.broadcast and not i.ions]
    out, first = [], 0
    while len(ins) - first > size:
        k = bisect_right(cools, first + size) - 1
        if k < 0 or cools[k] <= first:
            raise ValueError(f"no cooling of every ion within {size} instructions of instruction {first}")
        out.append((first, cools[k]))
        first = cools[k]
    out.append((first, len(ins)))
    return out


def part_programmes(prog, arch, parts: list[tuple[int, int]]) -> list:
    """The programme of each part: its instructions, after an `init` that puts every ion where the
    step has it at that instruction, each trap's chain in its order (`qccd.verify.chains`, the
    order the replay keeps).  The first part starts with the step's own `init`."""
    import dataclasses
    from qccd.ir.tsir import TSIR
    from qccd.verify.chains import Chains
    ins = prog.instructions
    starts = {a: None for a, _ in parts if a}
    chains = Chains(arch.device)
    for n, i in enumerate(ins):
        if n in starts:
            starts[n] = {ion: site for site, chain in chains.order.items() for ion in chain}
        chains.step(i)
    out = []
    for a, b in parts:
        sub = TSIR(name=prog.name, arch_spec=prog.arch_spec)
        sub.meta = dict(prog.meta)
        sub.id_seq = prog.id_seq
        if a:
            sub.add(dataclasses.replace(ins[0], placement=starts[a]))
        for i in ins[a:b]:
            sub.add(i)
        out.append(sub)
    return out


def part_page(page: Path, k: int) -> Path:
    """The file of part `k` (from 0) of a step whose first part is `page`."""
    if not k:
        return page
    stem, _, rest = page.name.partition(".")
    return page.with_name(f"{stem}.p{k + 1:02d}.{rest}")


def whole_judged(work: Path, res: dict) -> dict:
    """Every rule's verdict on the whole step, and its replayed time: judged once (some twenty
    minutes) and kept beside the compile, for the pages of its parts."""
    f = work / "judged.json"
    of = {"circuit_sha256": res.get("circuit_sha256"), "instructions": res.get("instructions")}
    if f.exists():
        kept = json.loads(f.read_text(encoding="utf-8"))
        if kept.get("of") == of:
            return kept
    _, _, _, _, rs, judged, report = _judged(work, res["family"])
    kept = {"of": of, "T_ms": report.result.total_us / 1000.0, "rule_set": rs.name, "title": rs.title,
            "rules": judged.to_json()["rules"]}
    f.write_text(json.dumps(kept, indent=1), encoding="utf-8")
    return kept


COMPILED_STEP = (
    "compiled by the Cyclone family's router, the Lean step skipped (R10 is not claimed here). One ring "
    "holds both code blocks, the resource block and their ancillas, a still ion and a turning ion in every "
    "trap: the shifted block and the resource block turn with the ring, the other block stands still, and "
    "each block's ancillas are the other kind. A small rotation of STAR goes through a helper, one of the "
    "resource block's ancillas: a CNOT from each qubit of the product, the rotation on the helper, and the "
    "helper read in the X basis (reading 1 is a Z on each of those qubits, kept in the Pauli frame). STAR's "
    "post-selection and retry are classical decisions: the programme is one attempt of each rotation")


def render(work: Path, page: Path, *, title: str, index_href: str, max_frames: int | None = None, stack=None,
           check: str | None = None, part: int = STEP_PART) -> dict:
    """The point's Studio page: the programme on its machine against the circuit, with the family's
    rules and the replayed time; `index_href` is the leaderboard the co-design is listed on,
    relative to `page`.  `stack` is the co-design's program texts (`lang.stack.load`): the page
    then shows them as the layers above the circuit, each circuit operation linked to the protocol
    line it comes from.  `check` is the address of the page checker's worker (`lang.web`), relative
    to `page`: with it the reader can edit the texts and check them again in the page.

    A whole Trotter step with its texts is shown whole, as parts of at most `part` instructions
    that follow one another (`render_step`): `page` is the first, the others stand beside it
    (`part_page`), and "pages" in the answer lists them all."""
    from qccd.viz.render import render_html
    _goal3()                     # puts Codesign/scripts on the path
    import bb_studio as B
    res = json.loads((work / "result.json").read_text(encoding="utf-8"))
    if res.get("what") == "step" and stack is not None:
        return render_step(work, page, res, title=title, index_href=index_href, stack=stack, check=check, size=part)
    arch, prog, cert, model, rs, judged, report = _judged(work, res["family"])
    source = B.build_source(prog, cert, work / "circuit.qasm")
    whole = res.get("what") == "step"
    t_ms = report.result.total_us / 1000.0
    if abs(t_ms - res["T_ms"]) > 1e-6 * max(1.0, res["T_ms"]):
        raise ValueError(f"{work}: replays to {t_ms} ms, result.json says {res['T_ms']} ms")
    failed = res["rules_failed"]
    if whole:
        claim = (f"{res['family']} {res['point']}: one whole Trotter step ({res['ions']} ions, every instruction "
                 f"with the round that ends it) in {t_ms / 1000.0:.2f} s on the {TABLE} table")
    else:
        claim = (f"{res['family']} {res['point']}: one syndrome round of the code ({res['ions']} ions) in "
                 f"{t_ms:.2f} ms on the {TABLE} table")
    lede = (f"{claim}  |  {len(prog)} instructions against {len(source['ops'])} circuit statements; rules "
            f"{'all pass' if not failed else 'FAILED ' + ' '.join(failed)}")
    page.parent.mkdir(parents=True, exist_ok=True)
    numbers = {"compiled": "compiled as a Goal 3 point is, by the family's baseline router; the Lean step is "
                           "skipped, so R10 is not claimed here",
               "schedule": "the eight-layer syndrome extraction of Ismail et al. 2026 (App. B.2)"}
    if whole:
        numbers["compiled"] = COMPILED_STEP
        if "order_violations" in res:
            numbers["order_violations"] = res["order_violations"] + res.get("witness_problems", 0)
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
                lede=lede, source=source, template_stems="*", max_frames=max_frames or 20000,
                ruleset={"ruleset": rs.name, "title": rs.title, "results": judged.to_json()["rules"],
                         "note": "The machine's family is judged by its own rule set, as on Goal 3."},
                notes=B.study_notes({"key": res["point"], "claim": claim}, [], numbers, index_href),
                layers=layers)
    return {"page": str(page), "pages": [str(page)], "bytes": page.stat().st_size, "instructions": len(prog),
            "rules_failed": failed}


def render_step(work: Path, page: Path, res: dict, *, title: str, index_href: str, stack, check: str | None = None,
                size: int = STEP_PART) -> dict:
    """A whole Trotter step as its design pages: the step cut into parts (`step_parts`), each part
    a programme of its own (`part_programmes`) replayed and drawn by `render_html`, under the
    step's texts.  A reader is never asked to change page: every page knows where each line of
    the logical circuit and of the QEC program starts in the step, and the pages of the other
    parts, so the Layers view shows the step as one bar and loads the part a move needs by itself
    (Play runs on from one into the next).  The rules are the whole step's verdicts
    (`whole_judged`); the parts' replayed times must add up to the step's."""
    from bisect import bisect_right
    from qccd.ruleset import legacy_config
    from qccd.verify import verify
    from qccd.viz.render import render_html
    from .lang import stack as lstack
    _goal3()
    import bb_studio as B
    kept = whole_judged(work, res)
    if abs(kept["T_ms"] - res["T_ms"]) > 1e-6 * max(1.0, res["T_ms"]):
        raise ValueError(f"{work}: replays to {kept['T_ms']} ms, result.json says {res['T_ms']} ms")
    arch, prog, cert, model, rs = _loaded(work, res["family"])
    source = B.build_source(prog, cert, work / "circuit.qasm")
    ops = source["ops"]
    layers = lstack.payload(
        stack, [(o["name"], tuple(o["q"]), o.get("p") or []) for o in ops], op_ids=[o["i"] for o in ops],
        compiled="step", machine=f"{res['family']} {res['point']}", step={"registers": res["registers"]})
    if not layers["step"]["on"]:
        raise ValueError(f"{work}: its circuit is not one step of the texts ({layers['step']['why']})")
    if check:
        layers["check"] = check
    parts = step_parts(prog, size)
    firsts = [a for a, _ in parts]
    # where each line of the logical circuit, and of the QEC program, starts in the step: the
    # part, the instruction and its place in the step
    at = {o["i"]: k for k, o in enumerate(ops)}
    lq = layers["step"]["lq"]
    low = layers["step"].get("low")
    starts_at: dict[int, list] = {}
    low_at: dict[int, list] = {}
    for n, ins in enumerate(prog.instructions):
        for o in source["realises"].get(str(ins.id), ()):
            if o in at:
                k = bisect_right(firsts, n) - 1
                starts_at.setdefault(lq[at[o]], [k, ins.id, n])
                if low:
                    low_at.setdefault(low[at[o]], [k, ins.id, n])
    failed = res["rules_failed"]
    t_s = res["T_ms"] / 1000.0
    claim = (f"{res['family']} {res['point']}: one whole Trotter step ({res['ions']} ions, every instruction "
             f"with the round that ends it) in {t_s:.2f} s on the {TABLE} table")
    numbers = {"compiled": COMPILED_STEP}
    if "order_violations" in res:
        numbers["order_violations"] = res["order_violations"] + res.get("witness_problems", 0)
    pages = [part_page(page, k) for k in range(len(parts))]
    page.parent.mkdir(parents=True, exist_ok=True)
    total_us = 0.0
    for k, sub in enumerate(part_programmes(prog, arch, parts)):
        a, b = parts[k]
        report = verify(sub, arch, model, check_metrics=False, rule_config=legacy_config(rs) or None)
        total_us += report.result.total_us
        here = dict(layers)
        here["step"] = dict(layers["step"], part={
            "k": k, "n": len(parts), "pages": [p.name for p in pages], "first": firsts, "total": len(prog),
            "T_ms": res["T_ms"],
            "lq": {str(line): v for line, v in starts_at.items()},
            "low": {str(line): v for line, v in low_at.items()}})
        if len(parts) == 1:
            span = "The animation is all of it."
        else:
            span = (f"Play runs all {len(prog):,} machine instructions; the bar below is the whole step, and a "
                    f"click on it goes anywhere in it. The page loads the step a stretch at a time, and the next "
                    f"by itself: the counts at the top of the page are those of the stretch that is loaded "
                    f"(instructions {a + 1:,} to {b:,}, {report.result.total_us / 1e6:.2f} s of the step's "
                    f"{t_s:.2f} s); the rules are judged on the whole step.")
        here["note"] = (
            "The machine's programme is one whole Trotter step on one ring: every instruction of the logical "
            "circuit, its own gates and the round of error correction that ends it, one attempt of each rotation. "
            + span)
        lede = (f"{claim}  |  " + (f"loaded: instructions {a + 1:,} to {b:,} of " if len(parts) > 1 else "")
                + f"{len(prog):,} instructions against {len(ops):,} circuit statements; rules "
                f"{'all pass' if not failed else 'FAILED ' + ' '.join(failed)}")
        render_html(B._publishable(arch), sub, report.result, model, pages[k],
                    kicker="FAULT-TOLERANT HAMILTONIAN SIMULATION", headline=f"{title} on {res['point']}",
                    lede=lede, source=source, template_stems="*", max_frames=len(sub) + 1,
                    ruleset={"ruleset": kept["rule_set"], "title": kept["title"], "results": kept["rules"],
                             "note": "The machine's family is judged by its own rule set, as on Goal 3: these are "
                                     "the verdicts on the whole step."},
                    notes=B.study_notes({"key": res["point"], "claim": claim}, [], numbers, index_href),
                    layers=here)
    if abs(total_us / 1000.0 - res["T_ms"]) > 1e-6 * max(1.0, res["T_ms"]):
        raise ValueError(f"{work}: its {len(parts)} parts replay to {total_us / 1000.0} ms together, the step to {res['T_ms']} ms")
    return {"page": str(page), "pages": [str(p) for p in pages], "bytes": sum(p.stat().st_size for p in pages),
            "instructions": len(prog), "rules_failed": failed, "parts": parts}
