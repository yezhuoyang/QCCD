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

A round is compiled when its page is first built (`site.studio_pages`, seconds).  A step takes
twenty minutes or more, so the command keeps the programme beside its record (`keep`) and the
pages are built from that; a step without one compiles its record's own plan again.

A work folder holds device.arch.json, circuit.qasm, prog.cooled.tsir.json, prog.qcert.json,
compile.json and result.json (the numbers the catalogue reads).  Like Goal 3's, the compile skips
the Lean step: R10 is not claimed.
"""
from __future__ import annotations

import io
import json
import sys
import tarfile
import time
from pathlib import Path

from ..repo_paths import PACKAGE, REPO as ROOT

GOAL3 = ROOT / "goals" / "goal3"
TABLE = "helios"
ROUNDS = 1
BASIS = "Z"
#: the record of each published point, committed: what the catalogue ranks by, and what a page must
#: replay to.  An unpublished entry's records and work stay in the private folder.
RECORDS = PACKAGE / "hamsim" / "points"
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


#: what a page is drawn from, besides the record
PROGRAMME = ("circuit.qasm", "device.arch.json", "prog.qcert.json", "prog.cooled.tsir.json")


def kept(name: str, private: bool) -> Path:
    return (PRIVATE / "points" if private else RECORDS) / f"{name}.tar.xz"


def keep(work: Path, name: str, private: bool) -> Path:
    """Pack the point's programme beside its record, without the folder it was compiled in: the same
    bytes for the same programme."""
    from ..ir.provenance import blank_root_file
    target = kept(name, private)
    with tarfile.open(target, "w:xz", format=tarfile.USTAR_FORMAT) as tar:
        for file in PROGRAMME:
            if file.endswith(".json"):
                blank_root_file(work / file)
            data = (work / file).read_bytes().replace(b"\r\n", b"\n")
            info = tarfile.TarInfo(file)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return target


def restore(name: str, private: bool, work: Path) -> bool:
    """Unpack the kept programme and its record into `work`; False if none is kept."""
    if not kept(name, private).exists():
        return False
    work.mkdir(parents=True, exist_ok=True)
    with tarfile.open(kept(name, private)) as tar:
        for file in PROGRAMME:
            (work / file).write_bytes(tar.extractfile(file).read())
    (work / "result.json").write_text(json.dumps(record(name, private), indent=1), encoding="utf-8")
    return True


#: the physics document every entry's machine is priced by: the one the section's records were compiled on
#: (a readout 150 us, a reset 20 us).  Goal 3 moved to qccd-physics@7 on 2026-12-15 (120 us and 10 us); the
#: section follows when its entries are compiled again, and until then a page built today times a programme
#: as its record does
PHYSICS_ID = "qccd-physics@6"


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
                  rounds: int = ROUNDS, basis: str = BASIS, save: bool = True) -> dict:
    """Compile the code's memory round on the point, judge it, write result.json and, with `save`, the
    point's record; returns it."""
    work = work or work_dir(name, private)
    from . import syndrome
    sweep, _ = _goal3()
    pt = point(code, family, name)
    exp = syndrome.memory_experiment(code, rounds=rounds, basis=basis)
    work.mkdir(parents=True, exist_ok=True)
    (work / "circuit.qasm").write_text(exp.qasm, encoding="utf-8")
    arch_p = work / "device.arch.json"
    arch_p.write_text(json.dumps(sweep.device_doc(pt, exp, sweep.physics(PHYSICS_ID)), indent=1), encoding="utf-8")
    t0 = time.time()
    sweep.compile_point(pt, exp, arch_p, work)
    seconds = round(time.time() - t0, 1)
    res = {**measure(work, family), "family": family, "point": name, "about": pt.get("about", ""),
           "rounds": rounds, "basis": basis, "ions": exp.n_data + exp.n_ancilla, "compile_seconds": seconds,
           "schedule": "SCHEDULE_B2"}
    (work / "result.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    if save:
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
                 iters: int = 4000, polish: int = 300, log=None, save: bool = True) -> dict:
    """Compile one whole Trotter step of the stack `st` on a Cyclone ring of `x` traps, judge it,
    write result.json and, with `save`, the point's record; returns it.  `plan` is a design to compile again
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
    arch_p.write_text(json.dumps(sweep.device_doc(pt, None, sweep.physics(PHYSICS_ID)), indent=1), encoding="utf-8")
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
    if save:
        save_record(res, private)
        keep(work, pt["name"], private)
    return res


def _loaded(work: Path):
    """What a work folder holds of a compiled point: its machine, programme, certificate and prices."""
    from qccd.arch import load
    from qccd.cost.models import corrected_model
    from qccd.ir.tsir import TSIR
    return (load(str(work / "device.arch.json")), TSIR.load(str(work / "prog.cooled.tsir.json")),
            json.loads((work / "prog.qcert.json").read_text(encoding="utf-8")), corrected_model(TABLE))


def _rule_set(family: str, rules: str | None = None):
    """The family's own rule set, or the one the design declares where it is another (a conveyor whose
    traps between two loops are mirrored docks declares `conveyor-mirror-deck`)."""
    from qccd.ruleset import load
    return load(rules or _goal3()[1].RULES[family])


def _verdict(work: Path, family: str, rules: str | None = None):
    """The point's programme judged by its rule set."""
    from qccd.ruleset import check, legacy_config
    from qccd.ruleset.model import circuit_of_certificate
    from qccd.ruleset.programme import programme_execution
    arch, prog, cert, model = _loaded(work)
    rs = _rule_set(family, rules)
    return check(rs, programme_execution(prog, arch, model, circuit=circuit_of_certificate(cert),
                                         rule_config=legacy_config(rs) or None, check_metrics=False))


def _judged(work: Path, family: str, rules: str | None = None):
    """The programme judged, and replayed with its decodes for its time and its heat: (machine,
    programme, certificate, prices, rule set, verdict, replay)."""
    from qccd.compile.decode import insert_decodes
    from qccd.ruleset import legacy_config
    from qccd.verify import verify
    arch, prog, cert, model = _loaded(work)
    prog = insert_decodes(prog)
    rs = _rule_set(family, rules)
    report = verify(prog, arch, model, check_metrics=False, rule_config=legacy_config(rs) or None)
    return arch, prog, cert, model, rs, _verdict(work, family, rules), report


def rules_note(rs) -> str:
    """What a page says of the rule set that judged it: the family's own, or the one the design
    declares and what it reads differently."""
    _, families = _goal3()
    if rs.name in families.RULES.values():
        return "The machine's family is judged by its own rule set, as on Goal 3."
    return (f"The design declares the rule set {rs.name}, which is not its family's own on Goal 3: "
            + rs.about)


def measure(work: Path, family: str, rules: str | None = None) -> dict:
    """The numbers of a compiled point, by replay: time, instructions, and every rule's verdict
    (`rules`: the rule set the design declares, the family's own by default)."""
    from qccd.ruleset import FAILS
    _, prog, _, _, rs, judged, report = _judged(work, family, rules)
    failed = sorted(x.id for x in judged.results if x.verdict == FAILS)
    return {"T_ms": report.result.total_us / 1000.0, "instructions": len(prog), "rule_set": rs.name,
            "rules": len(judged.results), "rules_failed": failed, "table": TABLE}


def against_circuit(work: Path) -> dict:
    """The compiled programme against the circuit its certificate holds, by the certificate
    checks that need no Clifford circuit (qccd/verify/check_cert.py): every circuit operation
    has its instruction in the programme, of its kind and on its own ions (`check_witnesses`), and
    every qubit's operations run in the circuit's order, even where two commute
    (`check_program_order`).  The numbers of problems, and the first when there is one."""
    import re
    from qccd.ir.tsir import TSIR
    from qccd.verify.check_cert import check_program_order, check_witnesses
    cert = json.loads((work / "prog.qcert.json").read_text(encoding="utf-8"))
    prog = TSIR.load(str(work / "prog.cooled.tsir.json"))
    out: dict = {}
    for key, probs in (("witness_problems", check_witnesses(cert, prog)),
                       ("order_violations", check_program_order(cert, prog))):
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


COMPILED_STEP = (
    "compiled by the Cyclone family's router, the Lean step skipped (R10 is not claimed here). One ring "
    "holds both code blocks, the resource block and their ancillas, a still ion and a turning ion in every "
    "trap: the shifted block and the resource block turn with the ring, the other block stands still, and "
    "each block's ancillas are the other kind. A small rotation of STAR goes through a helper, one of the "
    "resource block's ancillas: a CNOT from each qubit of the product, the rotation on the helper, and the "
    "helper read in the X basis (reading 1 is a Z on each of those qubits, kept in the Pauli frame). STAR's "
    "post-selection and retry are classical decisions: the programme is one attempt of each rotation")


def render(work: Path, page: Path, *, title: str, index_href: str, stack=None, check: str | None = None) -> dict:
    """The point's Studio pages: the programme on its machine against the circuit, with the rules
    it was judged by and the replayed time; `index_href` is the leaderboard the co-design is listed
    on, relative to `page`.  `stack` is the co-design's program texts (`lang.stack.load`): the page
    then shows them as the layers above the circuit, each circuit operation linked to the protocol
    line it comes from.  `check` is the address of the page checker's worker (`lang.web`), relative
    to `page`: with it the reader can edit the texts and check them again in the page.

    A round is one page.  A whole Trotter step is shown whole, a part a page (`render_step`):
    `page` is the first, the others stand beside it (`part_page`).  "pages" in the answer lists
    them all."""
    res = json.loads((work / "result.json").read_text(encoding="utf-8"))
    page.parent.mkdir(parents=True, exist_ok=True)
    draw = render_step if res.get("what") == "step" else render_round
    return {**draw(work, page, res, title=title, index_href=index_href, stack=stack, check=check),
            "page": str(page), "rules_failed": res["rules_failed"]}


def _replay_agrees(work: Path, ms: float, res: dict, what: str = "it") -> None:
    if abs(ms - res["T_ms"]) > 1e-6 * max(1.0, res["T_ms"]):
        raise ValueError(f"{work}: {what} replays to {ms} ms, result.json says {res['T_ms']} ms")


def _passed(res: dict) -> str:
    return "rules " + ("FAILED " + " ".join(res["rules_failed"]) if res["rules_failed"] else "all pass")


def _design_page(path: Path, arch, prog, model, report, *, title: str, index_href: str, res: dict, claim: str,
                 lede: str, source: dict, rules: dict, numbers: dict, layers: dict | None, evaluation: dict | None = None) -> None:
    """One page of a compiled point, by the one template."""
    from qccd.viz.notes import publishable, study_notes
    from qccd.viz.render import render_html
    render_html(publishable(arch), prog, report.result, model, path,
                kicker="FAULT-TOLERANT HAMILTONIAN SIMULATION", headline=f"{title} on {res['point']}", lede=lede,
                source=source, template_stems="*", max_frames=max(20000, len(prog) + 1), ruleset=rules,
                notes=study_notes({"key": res["point"], "claim": claim}, [], numbers, index_href), layers=layers,
                evaluation=evaluation)


def render_round(work: Path, page: Path, res: dict, *, title: str, index_href: str, stack=None,
                 check: str | None = None) -> dict:
    """The page of one round of error correction of the co-design's code."""
    from qccd.ir.source_map import build as build_source
    # by the rule set the record names: the family's own unless the design declared another
    arch, prog, cert, model, rs, judged, report = _judged(work, res["family"], res.get("rule_set"))
    t_ms = report.result.total_us / 1000.0
    _replay_agrees(work, t_ms, res)
    source = build_source(prog, cert, work / "circuit.qasm")
    claim = (f"{res['family']} {res['point']}: one syndrome round of the code ({res['ions']} ions) in "
             f"{t_ms:.2f} ms on the {TABLE} table")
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
    _design_page(page, arch, prog, model, report, title=title, index_href=index_href, res=res, claim=claim,
                 lede=f"{claim}  |  {len(prog)} instructions against {len(source['ops'])} circuit statements; {_passed(res)}",
                 source=source, layers=layers,
                 rules={"ruleset": rs.name, "title": rs.title, "results": judged.to_json()["rules"], "note": rules_note(rs)},
                 numbers={"compiled": "compiled as a Goal 3 point is, by the family's baseline router; the Lean step is "
                                      "skipped, so R10 is not claimed here",
                          "schedule": "the eight-layer syndrome extraction of Ismail et al. 2026 (App. B.2)"})
    return {"pages": [str(page)], "instructions": len(prog)}


def _first_instructions(prog, source: dict, lines: list[int], parts: list[tuple[int, int]]) -> dict[str, list]:
    """Where each line of a text starts in the step, {line: [part, instruction, its place]}:
    `lines` is the line of each circuit operation, `parts` where the step is cut (`step_parts`)."""
    from bisect import bisect_right
    firsts = [a for a, _ in parts]
    at = {o["i"]: line for o, line in zip(source["ops"], lines)}
    out: dict[str, list] = {}
    for n, ins in enumerate(prog.instructions):
        for op in source["realises"].get(str(ins.id), ()):
            if op in at:
                out.setdefault(str(at[op]), [bisect_right(firsts, n) - 1, ins.id, n])
    return out


#: how many parts of a step are replayed and drawn at once
WORKERS = 4

STEP_NOTE = ("The machine's programme is one whole Trotter step on one ring: every instruction of the logical "
             "circuit, its own gates and the round of error correction that ends it, one attempt of each rotation.")


def _evaluated(arch, prog, model) -> dict:
    """What a page's Evaluation panel shows of its programme.  A worker's job."""
    from qccd.viz.notes import publishable
    from qccd.viz.render import evaluation_view
    return evaluation_view(publishable(arch), prog, model)


def _draw_part(path: Path, arch, prog, model, named: tuple, page: dict) -> float:
    """Replay one part of a step and draw its page; its time in microseconds.  A worker's job."""
    from qccd.ruleset import legacy_config
    from qccd.verify import verify
    report = verify(prog, arch, model, check_metrics=False, rule_config=legacy_config(_rule_set(*named)) or None)
    _design_page(path, arch, prog, model, report, **page)
    return report.result.total_us


def render_step(work: Path, page: Path, res: dict, *, title: str, index_href: str, stack, check: str | None = None,
                size: int = STEP_PART) -> dict:
    """A whole Trotter step as its design pages: the step cut into parts (`step_parts`), each a
    programme of its own (`part_programmes`) replayed and drawn under the step's texts.  The reader
    never picks one: every page knows where each line of the logical circuit and of the QEC program
    starts in the step, and the other pages, so the Layers view shows the step as one bar and loads
    the part a move needs by itself.  The rules are judged on the whole step; the parts' replayed
    times must add up to the step's."""
    from concurrent.futures import ProcessPoolExecutor
    from qccd.compile.decode import insert_decodes
    from qccd.ir.source_map import build as build_source
    from .lang import stack as lstack
    if stack is None:
        raise ValueError(f"{work}: a step is drawn under its programs, and the entry has none")
    named = (res["family"], res.get("rule_set"))
    with ProcessPoolExecutor(WORKERS) as pool:
        judging = pool.submit(_verdict, work, *named)
        arch, prog, cert, model = _loaded(work)
        prog = insert_decodes(prog)
        source = build_source(prog, cert, work / "circuit.qasm")
        ops = source["ops"]
        layers = lstack.payload(
            stack, [(o["name"], tuple(o["q"]), o.get("p") or []) for o in ops], op_ids=[o["i"] for o in ops],
            compiled="step", machine=f"{res['family']} {res['point']}", step={"registers": res["registers"]})
        step = layers["step"]
        if not step["on"]:
            raise ValueError(f"{work}: its circuit is not one step of the texts ({step['why']})")
        if check:
            layers["check"] = check
        parts = step_parts(prog, size)
        programmes = part_programmes(prog, arch, parts)
        evaluating = [pool.submit(_evaluated, arch, p, model) for p in programmes]         # while the rules are judged
        pages = [part_page(page, k) for k in range(len(parts))]
        where = {"n": len(parts), "pages": [p.name for p in pages], "first": [a for a, _ in parts], "total": len(prog),
                 "T_ms": res["T_ms"], "lq": _first_instructions(prog, source, step["lq"], parts),
                 "low": _first_instructions(prog, source, step["low"], parts)}
        claim = (f"{res['family']} {res['point']}: one whole Trotter step ({res['ions']} ions, every instruction "
                 f"with the round that ends it) in {res['T_ms'] / 1000.0:.2f} s on the {TABLE} table")
        numbers = {"compiled": COMPILED_STEP}
        if "order_violations" in res:
            numbers["order_violations"] = res["order_violations"] + res.get("witness_problems", 0)
        rs, judged = _rule_set(*named), judging.result()
        rules = {"ruleset": rs.name, "title": rs.title, "results": judged.to_json()["rules"],
                 "note": rules_note(rs) + " These are the verdicts on the whole step."}
        drawing = []
        for k, (a, b) in enumerate(parts):
            here = f"instructions {a + 1:,} to {b:,}"
            drawing.append(pool.submit(_draw_part, pages[k], arch, programmes[k], model, named, {
                "title": title, "index_href": index_href, "res": res, "claim": claim, "source": source,
                "rules": rules, "numbers": numbers, "evaluation": evaluating[k].result(),
                "lede": f"{claim}  |  " + (f"loaded: {here} of " if len(parts) > 1 else "")
                        + f"{len(prog):,} instructions against {len(ops):,} circuit statements; {_passed(res)}",
                "layers": {**layers, "step": {**step, "part": {"k": k, **where}}, "note": STEP_NOTE + (
                    f" The counts at the top are those of the stretch that is loaded, {here}." if len(parts) > 1 else "")}}))
        _replay_agrees(work, sum(d.result() for d in drawing) / 1000.0, res, f"the step, in {len(parts)} parts,")
    return {"pages": [str(p) for p in pages], "instructions": len(prog)}
