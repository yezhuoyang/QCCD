"""The evaluator: `grade(trusted_task_release, bundle, profile) -> report`.

One contract, independent of transport: the local service, the CLI and the official
worker all call `grade`.  It reuses the toolchain rather than restating it -- the loader
(`Architecture.from_json`), the replay and the 27 rules (`qccd.verify.verify`), the
trusted checker input builder (`Compiler/bridge/mk_qcheck_input.py`), the proved Lean
checker (`qcheck`) and the semantic checker (`Compiler/bridge/check_cert.py`, whose
`check_binding` is also the certificate binding).

WHAT A PASSING REFERENCE REPORT ESTABLISHES, stage by stage (and nothing more):

  bundle               every file hashes to its manifest digest; the manifest names THIS task
                       release (id and digest); no stray or unknown members.
  machine               the machine loads under the architecture schema and structure checks.
  physics_lock         the machine is scored with the release's physics.json: its own number is
                       used only where the release has none (`tasks.scored_device`), and every
                       such number is listed (`added`), as is every number of its own that was
                       not used (`ignored`); the budget is the release's.
  program              the final program is a well-formed TSIR within the release limits, in ONE
                       native gate set (`qccd.ir.gate_sets`): the one the bundle declares
                       (`manifest.gate_set`; ms by naming none), which its pulses, its meta and
                       the certificate's claims agree with and the board takes.  The report names
                       a set that is not the default (`gate_set`); an ms report is unchanged.
  rules                replaying the final program on the machine under the task model, every
                       rule of the entry's rule set passes: the board's, or the set the bundle
                       declares (`rules.json`, checked in the rule language,
                       `qccd.ruleset.declared`).  The board's set is `standard`, checked by
                       `qccd.verify`, unless the release declares one (`rules`: the C2LR boards'
                       `c2lr`), which is checked in the rule language as well, the replay taking
                       its parameters.  The board's rules are checked either way, so the report
                       says which of them the entry keeps.  Rules the replay cannot check are
                       listed as skipped with the reason, and only the release's
                       `allowed_skips` may be skipped.
  correspondence       the final program is the certified program with only the release's
                       allowed transformations applied (inserted `cool` instructions),
                       instruction by instruction, ids included.
  certificate_binding  the certificate's circuit is the trusted task circuit, op for op
                       (`check_cert.check_binding`: a 1- or 2-qubit op as itself, a
                       composite as a run of ops whose product is its defining unitary),
                       with the task's qubit count and a one-to-one qubit map; its gate
                       witnesses name instructions of the certified program that carry the
                       same operation stamps (`qccd.ir.source_map`).
  lean_certificate     the proved Lean checker accepts the certificate against facts it
                       re-derives from the SUBMITTED machine (`check_sound`).
  semantics            O1 (transport replay of the certificate) and O2 (the stabilizer
                       tableau composed from the certified program's emitted pulses equals
                       the tableau of the TRUSTED circuit) both hold, and no op is
                       unrealised.  Outside the Clifford fragment O2 is `partial`.
  ler                  (memory boards only: a release with a `qec` block) the final program,
                       read through the certificate's qubit->ion map as the release's memory
                       experiment, has detectors and observables that are deterministic with
                       the circuit's parity; its logical error rate under the release's noise
                       model and sampling budget is measured (qccd.qec.evaluate_memory).  The
                       LER is a Monte Carlo estimate with a fixed seed: the same machine gives
                       the same number, another machine may differ within its interval.
  metrics              the leaderboard numbers, from `metrics.compute_metrics` (and, on a memory
                       board, `ler` and `ler_per_round` from the stage above).

It does NOT establish physical realisability beyond the task's model: the rules and the
physics tables are the model.  The certificate's transport is compared with the final
program's: check_cert.py replays both and requires each ion's moves (and every rotation)
to be the same, in order (`o1_transport`, which feeds O1); co-location of the program's
own gates is R6b of the replay, and the semantic link is O2 through the certificate's
qubit->ion map.

Eligibility is decided by the release's policy: every required check `passed`, under the
`reference` profile.  A skipped, unsupported, partial, timed-out or cancelled required
check is never eligible -- absence of a failure is not a pass.

`conformance` says how an eligible entry stands to the BOARD: whether it keeps every rule of
the board's set with the board's physics (`board`), and if not, which rules it breaks, what its
declared set drops, replaces and adds, and which physics numbers are its own.  A leaderboard
ranks the entries that conform unless a reader asks for every entry (the user's decision of
2026-10-29: the board's rules first, the others a filter away).
"""

from __future__ import annotations

import hashlib
import importlib
import json
import os
import platform
import shutil
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping

from . import EVALUATOR_NAME, EVALUATOR_VERSION, evaluator_identity
from .bundle import Bundle, BundleError, read_bundle
from ..jsonsafe import canonical_text, digest, normalize_numbers
from ..procs import run_limited
from ..releases import FIXED_BLOCKS, TaskRelease, scored_device
from ..ir.gate_sets import DEFAULT as DEFAULT_GATE_SET, label as gate_set_label

__all__ = ["grade", "Toolchain", "PROFILES", "REPORT_KIND", "comparable", "STAGE_STATUSES"]

REPORT_KIND = "qccd.evaluation_report"
PROFILES = ("draft", "reference")
STAGE_STATUSES = ("passed", "failed", "partial", "skipped", "unsupported", "timeout",
                  "cancelled", "internal_error")
REPO = Path(__file__).resolve().parents[2]
BRIDGE = REPO / "Compiler" / "bridge"

#: rules the replay reports as skipped for reasons that are properties of the checker,
#: not of the entry: R7b is uncheckable by design, R9 checks claims an entry need not
#: make, R10 is decided by the certificate/semantics stages below.
ALLOWED_SKIPS = {"R7b", "R9", "R10"}
#: rules the replay only partially checks by construction: R15's additive heat is an upper
#: bound; C8 (a C2LR shift holds the COM frequency) is the primitive's property, recorded from
#: it and not decided -- judged on C2LR devices only, so no other entry's verdict moves
ALLOWED_PARTIAL = {"R15", "C8"}

_EXE_CACHE: dict = {}


@dataclass
class Toolchain:
    qccdc: Path | None
    qcheck: Path | None
    python: str
    bridge: Path

    @classmethod
    def discover(cls) -> "Toolchain":
        def pick(env, *cands):
            v = os.environ.get(env)
            if v:
                p = Path(v)
                return p if p.is_file() else None
            for c in cands:
                if c.is_file():
                    return c
            return None
        ob = REPO / "Compiler" / "ocaml" / "_build" / "default" / "bin"
        lb = REPO / "Compiler" / "lean" / ".lake" / "build" / "bin"
        cb = REPO / "Compiler" / "lean" / "checker" / ".lake" / "build" / "bin"   # without Mathlib
        qccdc = pick("QCCD_QCCDC", ob / "qccdc_cli.exe", ob / "qccdc_cli")
        if qccdc is None and not os.environ.get("QCCD_QCCDC"):
            # a fresh clone has no build: the prebuilt one `qccd toolchain install` fetched
            from .toolchain import installed
            qccdc = installed()
        qcheck = pick("QCCD_QCHECK", cb / "qcheck.exe", cb / "qcheck", lb / "qcheck.exe", lb / "qcheck")
        if qcheck is None and not os.environ.get("QCCD_QCHECK"):
            from .toolchain import installed_qcheck
            qcheck = installed_qcheck()
        return cls(qccdc=qccdc, qcheck=qcheck, python=sys.executable, bridge=BRIDGE)

    def identity(self) -> dict:
        return {"qccdc": _exe_digest(self.qccdc), "qcheck": _exe_digest(self.qcheck),
                "python": platform.python_version(),
                "bridge": _dir_digest(self.bridge, ("check_cert.py", "mk_qcheck_input.py",
                                                    "export_arch.py", "unitary.py", "insert_cooling.py"))}


def _exe_digest(p: Path | None) -> str | None:
    if p is None or not p.is_file():
        return None
    st = p.stat()
    key = (str(p), st.st_size, st.st_mtime)
    if key not in _EXE_CACHE:
        h = hashlib.sha256()
        with open(p, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        _EXE_CACHE[key] = "sha256:" + h.hexdigest()
    return _EXE_CACHE[key]


def _dir_digest(root: Path, names) -> str:
    h = hashlib.sha256()
    for n in names:
        p = root / n
        if p.is_file():
            h.update(n.encode())
            h.update(p.read_bytes().replace(b"\r\n", b"\n"))
    return "sha256:" + h.hexdigest()


class _Stage:
    def __init__(self, sid: str, required: bool, clock: dict | None = None):
        self.id = sid
        self.required = required
        self.status = "skipped"
        self.coverage = ""
        self.detail: dict = {}
        self.diagnostics: list = []
        # every stage is made when grading starts; the stages run one after another, so a
        # stage's time runs from when the previous one finished (`clock`, shared)
        self.clock = clock if clock is not None else {"last": time.time()}
        self.seconds = 0.0

    def done(self, status: str, coverage: str = "", **detail) -> "_Stage":
        assert status in STAGE_STATUSES
        self.status = status
        self.coverage = coverage or self.coverage
        self.detail.update(detail)
        now = time.time()
        self.seconds = round(now - self.clock["last"], 3)
        self.clock["last"] = now
        return self

    def diag(self, rid: str, message: str, *, severity: str = "error", **where) -> None:
        d = {"id": rid, "severity": severity, "stage": self.id, "message": message[:2000]}
        for k in ("entities", "instructions", "pointer", "rule", "reference"):
            if k in where and where[k] is not None:
                d[k] = where[k]
        self.diagnostics.append(d)

    def to_json(self) -> dict:
        return {"id": self.id, "required": self.required, "status": self.status,
                "coverage": self.coverage, "detail": self.detail,
                "diagnostics": self.diagnostics[:200]}


def grade(release: TaskRelease, bundle_dir: Path, profile: str = "reference", *,
          workdir: Path, toolchain: Toolchain | None = None,
          cancel: threading.Event | None = None,
          progress: Callable[[str, str], None] | None = None,
          run: Mapping | None = None) -> dict:
    """Grade one immutable bundle against one trusted release.  Never raises for a bad
    submission -- a bad submission is a report; only a broken evaluator raises."""
    if profile not in PROFILES:
        raise ValueError(f"profile must be one of {PROFILES}")
    tc = toolchain or Toolchain.discover()
    work = Path(workdir)
    work.mkdir(parents=True, exist_ok=True)
    started = time.time()
    required = set(release.required_checks) if profile == "reference" else set()
    stages: dict = {}
    order = ["bundle", "device", "physics_lock", "program", "rules", "correspondence",
             "certificate_binding", "lean_certificate", "semantics"] + \
        (["ler"] if release.manifest.get("qec") else []) + ["metrics"]
    clock = {"last": started}
    for sid in order:
        stages[sid] = _Stage(sid, sid in required, clock)
    limits = release.manifest.get("limits") or {}
    say = progress or (lambda s, m: None)
    ctx: dict = {}

    def cancelled() -> bool:
        return cancel is not None and cancel.is_set()

    def finish() -> dict:
        return _report(release, profile, stages, order, ctx, tc, started, run)

    # ---- bundle
    st = stages["bundle"]
    say("bundle", "reading the bundle")
    try:
        b = read_bundle(Path(bundle_dir))
    except BundleError as exc:
        st.diag(f"BUNDLE.{exc.code.upper()}", str(exc))
        st.done("failed", "manifest and file digests")
        return finish()
    ctx["bundle"] = b
    if b.manifest["task"]["id"] != release.id or b.manifest["task"]["digest"] != release.digest:
        st.diag("BUNDLE.WRONG_TASK", f"the bundle is for {b.manifest['task']['id']} "
                f"({b.manifest['task']['digest'][:19]}...), not {release.id} ({release.digest[:19]}...)")
        st.done("failed", "task binding")
        return finish()
    st.done("passed", "manifest schema, member set, sha256 of every file, task id and digest")

    # ---- device
    st = stages["device"]
    from ..arch.device import Architecture
    try:
        arch = Architecture.from_json(b.docs["device"])
        n_nodes = len(arch.device.nodes)
        if n_nodes > int(limits.get("max_nodes", 10 ** 6)):
            st.diag("DEVICE.TOO_LARGE", f"{n_nodes} nodes exceeds the release limit {limits.get('max_nodes')}")
            st.done("failed", "size limit")
            return finish()
        ctx["arch"] = arch
        # THE BUDGET IS PART OF THE TASK (#15).  `hardware_report` always computed
        # `over_budget`, and nothing here read it: a direct-wired device at 1,600 DACs was
        # eligible against a budget of 128.  It is judged against the RELEASE's budget, with
        # every number the device declares about its own wiring counted at no less than the
        # physics (WIRING_FLOORS), so that declaring one electrode per trap buys nothing.
        # Grading continues: an over-budget device is a disqualified entry with numbers,
        # which the boards list apart, not an unreadable one.
        # The budget is the evaluation text's: requirements B1 and B2 of
        # qccd/evalset/library/board.eval, with the release's numbers.  The hardware report
        # only says, in words, which declared numbers the physics' floors replaced.
        from ..cost.hardware import WIRING_FLOORS, hardware_report
        from ..evalset import load as load_evaluation
        from ..ir.tsir import TSIR
        budget = dict(release.physics().get("budget") or {})
        board = load_evaluation("board").with_params(
            {"max_dacs": budget.get("max_dacs"), "max_junctions": budget.get("max_junctions")})
        empty = TSIR(name="device", arch_spec=arch.name, instructions=[])
        brun = board.run(empty, arch)
        bvals = board.metrics(brun, only=["dacs", "n_junctions"])
        over = [r for r in board.requirements_check(brun) if r["verdict"] != "holds"]
        hw = hardware_report(arch, floors=WIRING_FLOORS, budget=budget)
        ctx["hardware"] = hw
        for r in over:
            what = {"B1": f"dacs {bvals['dacs']} > max_dacs {budget.get('max_dacs')}",
                    "B2": f"junctions {bvals['n_junctions']} > max_junctions {budget.get('max_junctions')}"}
            st.diag("DEVICE.OVER_BUDGET", f"the machine needs {what.get(r['id'], r['title'])}; the task's "
                    f"budget is fixed ({r['id']}: {r['text']})", pointer="/device/budget")
        st.done("failed" if over else "passed",
                "architecture schema, structure, declared zones, hardware budget", nodes=n_nodes,
                segments=len(arch.device.segments), loops=len(arch.device.loops), dacs=bvals["dacs"],
                junctions=bvals["n_junctions"], budget={k: budget[k] for k in ("max_dacs", "max_junctions")
                                                        if k in budget},
                wiring_notes=[n for n in hw.notes if "counted at" in n or "count as" in n])
    except (ValueError, KeyError, TypeError) as exc:
        st.diag("DEVICE.INVALID", f"the machine does not load: {exc}", pointer="/device")
        st.done("failed", "architecture schema and structure")
        return finish()

    # ---- physics lock: the device is scored with the TASK's physics.  A number the task has is
    # the task's; one it lacks (a junction degree it never prices) may come from the device, and
    # is listed, so the leaderboard can tell such an entry from one under the task's physics alone
    st = stages["physics_lock"]
    scored, own = scored_device(b.docs["device"], release)
    ctx["physics"] = own
    for path in own["added"]:
        st.diag("TASK.PHYSICS_ADDED", f"the task's physics has no {path}; the machine's own is used, and the "
                "entry is listed as bringing physics of its own", severity="warning",
                pointer="/device/" + path.replace(".", "/"))
    for path in own["ignored"]:
        why = ("the budget is the task's" if path.startswith("budget.") else "the task's number is used")
        st.diag("TASK.PHYSICS_IGNORED", f"the machine's own {path} was not used: {why}", severity="warning",
                pointer="/device/" + path.replace(".", "/"))
    try:
        sarch = Architecture.from_json(scored)
    except (ValueError, KeyError, TypeError) as exc:
        st.diag("TASK.PHYSICS_INVALID", f"the machine with the task's physics does not load: {exc}", pointer="/device")
        st.done("failed", "fixed blocks " + ", ".join(FIXED_BLOCKS))
        return finish()
    st.done("passed", "fixed blocks " + ", ".join(FIXED_BLOCKS) + " are the release's"
            + (f", with {len(own['added'])} number(s) of the machine's own where the release has none"
               if own["added"] else ""), added=own["added"], ignored=own["ignored"])

    # ---- program
    st = stages["program"]
    from ..ir.tsir import TSIR, validate_program
    try:
        prog = TSIR.from_json(b.docs["program"])
        errs = validate_program(prog)
        if errs:
            for e in list(errs)[:50]:
                st.diag("PROGRAM.INVALID", str(e), pointer="/program")
            st.done("failed", "TSIR shape")
            return finish()
        if len(prog) > int(limits.get("max_instructions", 10 ** 9)):
            st.diag("PROGRAM.TOO_LARGE", f"{len(prog)} instructions exceeds {limits.get('max_instructions')}")
            st.done("failed", "size limit")
            return finish()
        ctx["prog"] = prog
        gs = _gate_set(st, release, b, prog)
        if gs is None:
            st.done("failed", "TSIR shape; the native gate set")
            return finish()
        ctx["gate_set"] = gs
        if gs == DEFAULT_GATE_SET:      # the default set: the report it always was
            st.done("passed", "TSIR shape and instruction types", instructions=len(prog))
        else:
            st.done("passed", f"TSIR shape and instruction types; native gate set {gate_set_label(gs)}",
                    instructions=len(prog), gate_set=gs)
    except (ValueError, KeyError, TypeError) as exc:
        st.diag("PROGRAM.INVALID", f"the program does not parse: {exc}", pointer="/program")
        st.done("failed", "TSIR shape")
        return finish()

    if cancelled():
        return _cancel_rest(stages, order, finish)

    # ---- rules
    st = stages["rules"]
    say("rules", "replaying the program and checking the rules")
    try:
        _rules_stage(st, release, sarch, prog, declared=b.docs.get("rules"), cert=b.docs.get("certificate"),
                     ctx=ctx)
    except Exception as exc:  # the checker failing is an evaluator problem, not a verdict
        st.diag("EVALUATOR.INTERNAL", f"{type(exc).__name__}: {exc}")
        st.done("internal_error", "replay + rules")

    # ---- correspondence
    st = stages["correspondence"]
    certified = None
    if "certified_program" in b.docs:
        try:
            certified = TSIR.from_json(b.docs["certified_program"])
            ctx["certified"] = certified
            _correspondence_stage(st, release, prog, certified)
        except (ValueError, KeyError, TypeError) as exc:
            st.diag("CERT.CERTIFIED_PROGRAM_INVALID", f"the certified program does not parse: {exc}")
            st.done("failed", "certified program shape")
    else:
        st.diag("BUNDLE.NO_CERTIFIED_PROGRAM", "no certified program: the final program cannot be tied "
                "to a certificate", severity="warning")
        st.done("skipped", "needs certified.tsir.json")

    if profile == "draft":
        for sid in ("certificate_binding", "lean_certificate", "semantics"):
            stages[sid].done("skipped", "not run under the draft profile")
    else:
        # ---- the certificate chain, in a scratch directory the tools write into
        cert = b.docs.get("certificate")
        cw = work / "check"
        if cw.exists():
            shutil.rmtree(cw, ignore_errors=True)
        cw.mkdir(parents=True)
        ready = cert is not None and certified is not None
        if ready:
            (cw / "device.arch.json").write_text(json.dumps(b.docs["device"]), encoding="utf-8")
            (cw / "prog.tsir.json").write_text(json.dumps(b.docs["certified_program"]), encoding="utf-8")
            (cw / "prog.qcert.json").write_text(json.dumps(cert), encoding="utf-8")
            (cw / "circuit.qasm").write_bytes(release.circuit_path.read_bytes())
        # binding
        st = stages["certificate_binding"]
        say("certificate_binding", "binding the certificate to the task circuit and the program")
        if not ready:
            st.diag("CERT.MISSING", "the bundle has no certificate or no certified program")
            st.done("failed", "requires certificate + certified program")
        else:
            _binding_stage(st, release, tc, cw, cert, certified, limits, cancel)
        if cancelled():
            return _cancel_rest(stages, order, finish)
        # lean
        st = stages["lean_certificate"]
        say("lean_certificate", "running the proved Lean checker")
        if not ready:
            st.done("skipped", "no certificate")
        elif stages["certificate_binding"].status != "passed":
            st.done("skipped", "the certificate is not bound to this task; checking it proves nothing here")
        else:
            _lean_stage(st, tc, cw, limits, cancel)
        if cancelled():
            return _cancel_rest(stages, order, finish)
        # semantics
        st = stages["semantics"]
        say("semantics", "checking the program implements the circuit")
        if not ready:
            st.done("skipped", "no certificate")
        else:
            _semantics_stage(st, tc, cw, limits, cancel)

    # ---- ler (memory boards)
    if "ler" in stages:
        st = stages["ler"]
        say("ler", "measuring the logical error rate of the memory experiment")
        try:
            _ler_stage(st, release, b, sarch, prog, ctx)
        except Exception as exc:  # the estimator failing is an evaluator problem, not a verdict
            st.diag("EVALUATOR.INTERNAL", f"{type(exc).__name__}: {exc}")
            st.done("internal_error", "extract + noiseless check + sampling")

    # ---- metrics
    st = stages["metrics"]
    say("metrics", "computing the leaderboard metrics")
    try:
        # always under the TASK's physics (the physics lock's scored device), whatever the
        # device's own blocks say
        from .metrics import METRIC_UNITS, compute_metrics
        values, breakdown = compute_metrics(sarch, prog, release.manifest["physics"])
        spec = {m["name"]: m for m in release.manifest.get("metrics") or []}
        values.update(ctx.get("ler_metrics") or {})
        ctx["metrics"] = {k: {"value": v, "unit": (spec.get(k) or {}).get("unit", METRIC_UNITS.get(k, "")),
                              "better": (spec.get(k) or {}).get("better"),
                              "ranked": k == release.manifest.get("rank_by")}
                          for k, v in values.items()}
        ctx["breakdown"] = breakdown
        st.done("passed", "replay under each task table; hardware report; broadcast use"
                + (" (with the machine's own numbers where the task has none)" if ctx["physics"]["added"] else ""))
    except Exception as exc:
        st.diag("METRICS.FAILED", f"{type(exc).__name__}: {exc}")
        st.done("failed" if isinstance(exc, (ValueError, KeyError)) else "internal_error", "metrics")
    return finish()


# ---------------------------------------------------------------------- stages

#: the rule set an entry is judged by when its bundle declares none
BOARD_RULES = "standard"


def _gate_set(st: _Stage, release: TaskRelease, b: Bundle, prog) -> str | None:
    """The native gate set the entry's programs are in (`qccd.ir.gate_sets`), or None, with the
    diagnostics, when it cannot be graded in one.  The bundle declares it (`manifest.gate_set`; the
    default set by naming none); a bundle written before the declaration existed is read by what
    its program and certificate say (`gate_sets.derive`).  The final program's entangling pulses,
    the programs' `meta` and the certificate's `claims` must all be in that set -- a programme is
    in one set, and the leaderboard lists it under the one it declares -- and the board must take
    it (`TaskRelease.gate_sets`).  Every later stage reads a pulse by its name, in either set."""
    from ..ir import gate_sets as G
    cert = b.docs.get("certificate")
    declared = b.manifest.get("gate_set")
    used = G.entanglers_used(prog)
    said = G.named(b.docs.get("program"), cert) + G.named(b.docs.get("certified_program"))
    bad = False
    if len(used) > 1:
        st.diag("PROGRAM.GATE_SET_MIXED", f"the program holds {' and '.join(sorted(used))} pulses: a program is in "
                f"one native gate set ({'; '.join(G.label(s) for s in G.GATE_SETS)})", pointer="/program")
        return None
    in_pulses = next((s for s in G.GATE_SETS if G.ENTANGLER[s] in used), None)
    if declared is None:
        gs = in_pulses or next(iter(said), None) or G.DEFAULT
        if gs != G.DEFAULT:
            st.diag("BUNDLE.GATE_SET_UNDECLARED", f"the bundle declares no gate set; its program is in {G.label(gs)}, "
                    "so it is graded and listed as that set (a bundle written today declares it: manifest.gate_set)",
                    severity="warning", pointer="/manifest/gate_set")
    else:
        gs = declared
    if in_pulses is not None and in_pulses != gs:
        st.diag("PROGRAM.GATE_SET", f"the program's entangling pulses are {G.ENTANGLER[in_pulses]}, of the gate set "
                f"{in_pulses}, but the bundle declares {G.label(gs)}"
                + ("" if declared else " by naming none"), pointer="/manifest/gate_set")
        bad = True
    for s in sorted(set(said)):
        if s != gs:
            st.diag("PROGRAM.GATE_SET", f"a program's meta or the certificate's claims name the gate set {s!r}, but the "
                    f"entry is in {G.label(gs)}", pointer="/program/meta/gate_set")
            bad = True
    if gs not in release.gate_sets:
        st.diag("PROGRAM.GATE_SET_NOT_ALLOWED", f"this board takes programs in the gate set "
                f"{' or '.join(G.label(s) for s in release.gate_sets)} only, and this one is in {G.label(gs)}",
                pointer="/manifest/gate_set", reference={"release": release.id})
        bad = True
    return None if bad else gs


def _rules_stage(st: _Stage, release: TaskRelease, arch, prog, *, declared: Mapping | None = None,
                 cert: Mapping | None = None, ctx: dict | None = None) -> None:
    """The board's rules -- `qccd.verify`, as always, and the board's rule set in the rule language
    with the certificate's circuit -- and the entry's own set when it declares one (`qccd.ruleset`).
    The stage's verdict is the entry's set's; `ctx["rules"]` keeps how the entry stands to the
    board's, for `conformance`."""
    from ..cost.models import corrected_model
    from ..verify import verify
    table = release.manifest["physics"].get("rank_table", "qccdsim_jones")
    # Every board's rule set is judged in the rule language too, with the circuit the certificate
    # names, as an entry's own set is: so R0, R24 and R25, which the legacy verifier does not have,
    # are judged on every board (the user's call, 2026-11-07).  A release that declares its set (the
    # C2LR boards: `c2lr`) also gives the legacy verifier that set's parameters (C6's forms); one that
    # declares none keeps the verifier exactly as it always ran.
    board_set, rs, config = board_rules(release)
    rep = verify(prog, arch, corrected_model(table), check_metrics=False,
                 **({"rule_config": config} if config is not None else {}))
    s = rep.rules.summary()
    failed = sorted(s.get("failed") or [])
    own = None
    if declared is not None:
        own = _declared_rules(st, release, arch, prog, declared, cert, corrected_model(table), board_set)
    # a board rule the entry's own set leaves out or writes otherwise: noted, not held against it
    waived = set((own or {}).get("changes", {}).get("drops", [])) | set((own or {}).get("changes", {}).get("replaces", []))
    from ..ruleset import check as check_rules
    from ..ruleset.programme import programme_execution
    lang = check_rules(rs, programme_execution(prog, arch, corrected_model(table), rule_config=config,
                                               check_metrics=False, circuit=_circuit_of(cert)))
    ls = lang.summary()
    for r in lang.results:
        if r.id in ls["fails"] and r.id not in failed:
            st.diag(f"RULE.{r.id}", f"the board's rule set {rs.name!r}: {r.id} fails "
                    f"({r.count} case(s))" + (": " + "; ".join(r.examples[:2]) if r.examples else ""),
                    rule=r.id, **({"severity": "warning"} if r.id in waived else {}),
                    reference={"ruleset": rs.name, "release": release.id})
    failed = sorted(set(failed) | set(ls["fails"]))
    # R10 and the other rules the certificate stages decide may not be checked here, as below
    unchecked = sorted(set(ls["could_not_check"]) - ALLOWED_SKIPS)
    language = {"ruleset": rs.name, "ruleset_holds": ls["holds"], "ruleset_fails": sorted(ls["fails"]),
                "ruleset_could_not_check": unchecked}
    if ls.get("assumed"):
        language["assumed"] = ls["assumed"]
    skipped = dict(s.get("skipped") or {})
    partial = dict(s.get("partial") or {})
    passed = sorted(set(s.get("passed") or []) - set(partial))
    bad_skips = sorted(set(skipped) - ALLOWED_SKIPS)
    bad_partial = sorted(set(partial) - ALLOWED_PARTIAL)
    for r in bad_skips:
        st.diag(f"RULE.{r}.SKIPPED", f"{r} was not checked: {skipped[r]}", severity="warning", rule=r)
    if language.get("ruleset_could_not_check"):
        bad_skips = sorted(set(bad_skips) | {f"{rs.name}:{r}" for r in language["ruleset_could_not_check"]})
    # the board's rules the entry does not keep: broken, or not checked where they must be
    breaks = sorted(set(failed) | set(bad_skips) | set(bad_partial))
    for v in rep.rules.violations[:500]:
        sev = "warning" if v.rule in waived else (getattr(v, "severity", "error") or "error")
        st.diag(f"RULE.{v.rule}", v.message, rule=v.rule,
                instructions=[v.instr_id] if getattr(v, "instr_id", None) is not None else None,
                severity=sev, reference={"doc": f"docs/rules.md#{v.rule.lower()}", "release": release.id})
    cov = f"{len(passed)} rules passed, {len(failed)} failed, {len(skipped)} skipped, {len(partial)} partial"
    detail = {"passed": passed, "failed": failed, "skipped": skipped, "partial": partial,
              "model": f"corrected/{table}", "total_us": rep.result.total_us,
              "total_cost": rep.result.total_cost, "total_steps": rep.result.total_steps,
              "board_rules": {"set": board_set, "kept": not breaks, "breaks": breaks}}
    if language:
        detail.update(language)
        cov += f"; rule set {rs.name!r}: {len(language['ruleset_holds'])} hold, " \
               f"{len(language['ruleset_fails'])} fail"
    if ctx is not None:
        ctx["rules"] = {"set": board_set, "breaks": breaks,
                        "declared": {k: v for k, v in own.items() if k != "rs"} if own is not None else None}
    if own is not None:
        detail["declared"] = {k: v for k, v in own.items() if k != "rs"}
        st.done(own["status"], f"the entry's own rules ({own['name']}): {own['coverage']}; "
                f"the board's ({board_set}): {cov}", **detail)
        return
    if failed:
        st.done("failed", cov, **detail)
    elif bad_skips or bad_partial:
        st.done("partial", cov + "; required rules were not all checked", **detail)
    else:
        st.done("passed", cov, **detail)


def board_rules(release: TaskRelease):
    """The board's rule set: its name, the set, and the parameters it gives the legacy verifier --
    None for a release that declares no set, whose verifier runs exactly as it always ran."""
    from ..ruleset import legacy_config
    from ..ruleset import load as load_rules
    board_set = release.manifest.get("rules") or BOARD_RULES
    rs = load_rules(str(board_set))
    return board_set, rs, (legacy_config(rs) if release.manifest.get("rules") else None)


def _declared_set(declared: Mapping | None):
    """The rule set a bundle's rules.json declares; DeclaredRulesError when it cannot be read."""
    from ..ruleset.declared import RULES_KIND, DeclaredRulesError, load_declared
    doc = declared if isinstance(declared, Mapping) else {}
    text = doc.get("text")
    if doc.get("kind") != RULES_KIND or doc.get("version") != 1 or not isinstance(text, str):
        raise DeclaredRulesError("rules.json is not a qccd.rules v1 document with the rule set's text")
    return load_declared(text)


def entry_rules(release: TaskRelease, arch, prog, model, *, declared: Mapping | None = None,
                cert: Mapping | None = None) -> dict:
    """What an entry's page shows of its rules, judged as `_rules_stage` judges them: the set its
    grade is the verdict of (the entry's own when the bundle declares one that reads, else the
    board's), every rule of it in the rule language with the certificate's circuit -- so the rules
    the legacy verifier does not have (R0, R24, R25, R34, R42, R44) are on the page as they are in
    the grade -- and the parameters the board's set gives the legacy verifier (`config`)."""
    from ..ruleset import check, legacy_config
    from ..ruleset.declared import DeclaredRulesError
    from ..ruleset.programme import programme_execution
    _, rs, config = board_rules(release)
    whose, rule_config = "the board's rule set", config
    if declared is not None:
        try:
            rs = _declared_set(declared)
            whose, rule_config = "the entry's own rule set", legacy_config(rs) or None
        except DeclaredRulesError:
            pass                       # its grade failed on that; the board's set is still judged
    exe = programme_execution(prog, arch, model, circuit=_circuit_of(cert), check_metrics=False,
                              rule_config=rule_config)
    rep = check(rs, exe)
    return {"config": config,
            "view": {"ruleset": rs.name, "title": rs.title,
                     "results": [r.to_json() for r in rep.results],
                     "note": (f"This is {whose}, which the grade is judged by, checked when this page "
                              "was drawn. The rules below are the ones this page checks again in "
                              "your browser as it plays.")}}


def _circuit_of(cert: Mapping | None):
    """The circuit a certificate names, for the rules about the circuit (R24, R25); None without one,
    or for one that cannot be read (the certificate stages say why)."""
    if not cert:
        return None
    from ..ruleset.compile import circuit_of_certificate
    try:
        return circuit_of_certificate(cert)
    except (KeyError, TypeError, ValueError):
        return None


def _declared_rules(st: _Stage, release: TaskRelease, arch, prog, declared: Mapping, cert: Mapping | None,
                    model, board_set: str) -> dict:
    """Judge the program by the rule set its bundle declares.  Every rule must hold or not apply;
    one that could not be checked counts only where the board's own rules may be skipped (R10 is
    the certificate stages' to decide)."""
    from ..ruleset import FAILS, NOT_APPLICABLE, UNCHECKED, check, legacy_config, load
    from ..ruleset.compile import circuit_of_certificate
    from ..ruleset.declared import DeclaredRulesError, changes
    from ..ruleset.programme import programme_execution
    doc = declared if isinstance(declared, Mapping) else {}
    out: dict = {"name": str(doc.get("name") or "?")[:80], "title": str(doc.get("title") or "")[:200]}
    try:
        rs = _declared_set(doc)
    except DeclaredRulesError as exc:
        st.diag("RULESET.INVALID", f"the entry's rule set cannot be read: {exc}", pointer="/rules/text")
        return {**out, "status": "failed", "coverage": "the rule set cannot be read", "rs": None}
    out.update(name=rs.name, title=rs.title, digest="sha256:" + hashlib.sha256(rs.text().encode()).hexdigest(),
               rules=rs.ids, changes=changes(load(board_set), rs))
    # the set's own parameters (an entry that includes `c2lr` takes C6's forms), as the board's set does
    exe = programme_execution(prog, arch, model, circuit=circuit_of_certificate(cert) if cert else None,
                              rule_config=legacy_config(rs) or None, check_metrics=False)
    rep = check(rs, exe)
    verdicts = {r.id: r.verdict for r in rep.results}
    failed = [r for r in rep.results if r.verdict == FAILS]
    unchecked = {r.id: r.reason for r in rep.results if r.verdict == UNCHECKED}
    for r in failed:
        st.diag(f"RULESET.{r.id}", f"{r.id} ({r.title}) fails {r.count} time(s): " + "; ".join(r.examples[:3]),
                rule=r.id)
    bad = sorted(set(unchecked) - ALLOWED_SKIPS)
    for rid in bad:
        st.diag(f"RULESET.{rid}.UNCHECKED", f"{rid} could not be checked: {unchecked[rid]}", rule=rid)
    n_hold = sum(1 for v in verdicts.values() if v not in (FAILS, UNCHECKED, NOT_APPLICABLE))
    n_na = sum(1 for v in verdicts.values() if v == NOT_APPLICABLE)
    cov = f"{n_hold} rules hold, {len(failed)} fail, {n_na} do not apply, {len(unchecked)} could not be checked"
    status = "failed" if failed else ("partial" if bad else "passed")
    return {**out, "status": status, "coverage": cov, "verdicts": verdicts,
            "failed": [r.id for r in failed], "unchecked": unchecked, "rs": rs}


def _correspondence_stage(st: _Stage, release: TaskRelease, final, certified) -> None:
    """final = certified + allowed insertions, by instruction identity.

    An instruction the final program shares with the certified one (same id) must be the
    same instruction -- same type, operands, template, claims -- in the same order.  The
    one field allowed to differ is the provenance index `meta.call`
    (`qccd.ir.provenance.CALL_KEY`), which passes stamp onto untagged instructions and
    which points into the program's own provenance table rather than describing the
    operation.  Every instruction the final program ADDS must be of an allowed type
    (`insert:cool`) and must carry a fresh id.
    """
    from ..ir.provenance import CALL_KEY
    allowed = {t.split(":", 1)[1] for t in release.manifest.get("allowed_transformations") or []
               if t.startswith("insert:")}
    cids = [i.id for i in certified.instructions]
    cset = set(cids)
    if len(cset) != len(cids):
        st.diag("CORR.DUPLICATE_IDS", "the certified program repeats instruction ids")
        st.done("failed", "instruction identity")
        return
    inserted = [i for i in final.instructions if i.id not in cset]
    bad = [i for i in inserted if i.type not in allowed]
    if bad:
        st.diag("CORR.FOREIGN_INSTRUCTION", f"the final program adds {len(bad)} instruction(s) of types "
                f"{sorted({i.type for i in bad})} that are not allowed transformations {sorted(allowed)}",
                instructions=[i.id for i in bad[:20]])
    kept = [i for i in final.instructions if i.id in cset]
    if [i.id for i in kept] != cids:
        missing = sorted(cset - {i.id for i in kept})
        st.diag("CORR.ORDER", f"the final program does not keep every certified instruction in order "
                f"(missing {missing[:10]})", instructions=missing[:10] or None)
    by_id = {i.id: i for i in certified.instructions}

    def norm(ins):
        j = normalize_numbers(ins.to_json())
        meta = dict(j.get("meta") or {})
        meta.pop(CALL_KEY, None)
        j["meta"] = meta
        return canonical_text(j)
    changed = [i.id for i in kept if norm(i) != norm(by_id[i.id])]
    if changed:
        st.diag("CORR.CHANGED", f"{len(changed)} certified instruction(s) were altered in the final program",
                instructions=changed[:20])
    if bad or changed or [i.id for i in kept] != cids:
        st.done("failed", "identity, order and content of every certified instruction; types of insertions")
        return
    st.done("passed", f"every certified instruction kept, in order, unchanged (ignoring the provenance index "
            f"{CALL_KEY!r}); {len(inserted)} inserted {sorted(allowed)} instruction(s) with fresh ids",
            inserted=len(inserted), certified_instructions=len(cids))


_CHECK_CERT: dict = {}


def _check_cert(tc: Toolchain):
    """`Compiler/bridge/check_cert.py`, loaded by path: the ONE definition of what binds a
    certificate to a circuit (`check_binding`), shared with the semantics stage, which runs
    the same file as a script."""
    path = Path(tc.bridge) / "check_cert.py"
    if path not in _CHECK_CERT:
        import importlib.util
        spec = importlib.util.spec_from_file_location("qccd_evaluator_check_cert", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _CHECK_CERT[path] = mod
    return _CHECK_CERT[path]


#: one idle thread that lasts as long as the process
_STAYS = ThreadPoolExecutor(1, thread_name_prefix="qiskit")


def _read_circuit(cc, qasm: Path):
    """The task circuit, read by Qiskit (`check_cert.load_source`).

    Qiskit is imported on a thread that never ends.  Its compiled part (seen with 2.6.3, not with
    2.3.1) brings the whole process down when it is used after the thread that imported it has
    ended, and the thread of a job ends with its workspace."""
    _STAYS.submit(importlib.import_module, "qiskit.qasm2").result()
    return cc.load_source(qasm)


def _binding_stage(st: _Stage, release: TaskRelease, tc: Toolchain, cw: Path, cert: Mapping,
                   certified, limits: Mapping, cancel) -> None:
    # `circuit_ops` is the LOWERED circuit -- a `ccx` is fifteen 1- and 2-qubit ops -- so
    # an exact comparison with the parsed task circuit refused every honest certificate
    # for a circuit with a composite.  `check_binding` compares op by op, a composite with
    # the run of ops whose product is its defining unitary, plus the qubit count and map.
    try:
        cc = _check_cert(tc)
        qc = _read_circuit(cc, cw / "circuit.qasm")
        src = cc.source_ops(qc)
    except ImportError as exc:
        st.diag("TOOLCHAIN.QISKIT_MISSING", f"the circuit reader is not installed ({exc.name}): "
                "pip install -e \".[agent]\"")
        st.done("unsupported", "needs qiskit to read the task circuit")
        return
    except Exception as exc:  # the trusted circuit not loading is an evaluator problem
        st.diag("TOOLCHAIN.PARSE_FAILED", f"reading the trusted circuit failed: {type(exc).__name__}: {exc}")
        st.done("internal_error", "check_cert.load_source")
        return
    problems = [f"the certificate does not describe the task circuit: {p}"
                for p in cc.check_binding(dict(cert), qc, src)]
    if cert.get("unrealised"):
        problems.append(f"{len(cert['unrealised'])} circuit ops are unrealised: a partial program")
    # the gate witnesses must name certified-program instructions with matching stamps
    try:
        from ..ir import source_map
        source_map.build(certified, dict(cert), cw / "circuit.qasm", check=True)
    except Exception as exc:
        problems.append(f"gate witnesses do not match the certified program: {type(exc).__name__}: {exc}")
    for p in problems:
        st.diag("CERT.BINDING", p)
    if problems:
        st.done("failed", "circuit ops (check_cert.check_binding), qubit count and map, coverage, witness stamps")
    else:
        st.done("passed", "circuit ops are the release circuit op by op, composites as their lowering "
                "(check_cert.check_binding); every gate witness names a certified instruction with the "
                "same op stamp", ops=len(src))


def _lean_stage(st: _Stage, tc: Toolchain, cw: Path, limits: Mapping, cancel) -> None:
    if tc.qcheck is None:
        st.diag("TOOLCHAIN.QCHECK_MISSING", "the proved Lean checker (qcheck) is not installed; the "
                "certificate cannot be decided", severity="error")
        st.done("unsupported", "needs qcheck")
        return
    exp = run_limited([tc.python, tc.bridge / "export_arch.py", cw / "device.arch.json",
                       "-o", cw / "device.expanded.json"], cwd=cw, timeout=300, mem_mb=4096, cancel=cancel)
    if not exp.ok:
        st.diag("TOOLCHAIN.EXPORT_FAILED", (exp.stderr or exp.stdout)[-800:])
        st.done("cancelled" if exp.status == "cancelled" else "internal_error", "export_arch")
        return
    mk = run_limited([tc.python, tc.bridge / "mk_qcheck_input.py", cw / "prog", "--arch",
                      cw / "device.expanded.json", "-o", cw / "prog.qcheck.json"],
                     cwd=cw, timeout=300, mem_mb=4096, cancel=cancel)
    if not mk.ok:
        st.diag("TOOLCHAIN.QCHECK_INPUT_FAILED", (mk.stderr or mk.stdout)[-800:])
        st.done("cancelled" if mk.status == "cancelled" else "internal_error", "mk_qcheck_input")
        return
    r = run_limited([tc.qcheck, cw / "prog.qcheck.json"], cwd=cw,
                    timeout=float(limits.get("lean_timeout_s", 1800)), mem_mb=int(limits.get("lean_mem_mb", 12288)),
                    cancel=cancel)
    if r.status in ("timeout", "cancelled"):
        st.diag(f"CERT.LEAN_{r.status.upper()}", f"the Lean checker did not finish ({r.status} after {r.seconds:.0f} s)")
        st.done(r.status, "qcheck")
        return
    out = r.stdout
    if "ACCEPTED" in out:
        st.done("passed", "QCCDC.Cert.check (proved sound: check_sound) accepted the certificate against "
                "hop/gate-site facts re-derived from the submitted machine")
        return
    why = [ln.strip()[2:] for ln in out.splitlines() if ln.strip().startswith("- ")]
    if "REJECTED" in out:
        for w in why[:20] or ["(no reason printed)"]:
            st.diag("CERT.LEAN_REJECTED", w)
        st.done("failed", "qcheck")
        return
    # neither verdict: a crash (qcheck OOMs on large certificates and prints nothing useful)
    st.diag("CERT.LEAN_NO_VERDICT", f"qcheck exited {r.returncode} without a verdict: "
            f"{(r.stderr or out)[-400:]}")
    st.done("internal_error", "qcheck produced no verdict")


def _semantics_stage(st: _Stage, tc: Toolchain, cw: Path, limits: Mapping, cancel) -> None:
    r = run_limited([tc.python, tc.bridge / "check_cert.py", cw / "prog", "--qasm", cw / "circuit.qasm",
                     "--arch", cw / "device.arch.json", "--json"], cwd=cw,
                    timeout=float(limits.get("lean_timeout_s", 1800)), mem_mb=8192, cancel=cancel)
    if r.status in ("timeout", "cancelled"):
        st.done(r.status, "check_cert O1/O2")
        return
    try:
        verdict = json.loads(r.stdout[r.stdout.index("{"):])
    except (ValueError, IndexError):
        st.diag("TOOLCHAIN.CHECK_CERT_FAILED", (r.stderr or r.stdout)[-800:])
        st.done("internal_error", "check_cert produced no verdict")
        return
    o1 = verdict.get("o1_transport")
    o2 = str(verdict.get("o2_semantics", ""))
    unreal = verdict.get("unrealised_ops", 0)
    # each qubit's operations in the circuit's order, even where they commute: a verdict
    # without the field comes from a check_cert older than the rule and cannot vouch for it
    order = verdict.get("order", "not checked")
    detail = {"o1_transport": o1, "o2_semantics": o2, "method": verdict.get("method"),
              "unrealised_ops": unreal, "order": order,
              "circuit_sha256": verdict.get("circuit_sha256")}
    if o1 != "ok":
        for p in (o1 if isinstance(o1, list) else [str(o1)]):
            st.diag("SEM.O1", f"transport/co-location: {p}")
    if unreal:
        st.diag("SEM.UNREALISED", f"{unreal} circuit ops are not realised by the program")
    if "MISMATCH" in o2:
        st.diag("SEM.O2_MISMATCH", f"the program does not implement the task circuit: {o2}")
    if order != "ok":
        for p in (order if isinstance(order, list) else [str(order)]):
            st.diag("SEM.ORDER", f"a qubit's operations run out of the circuit's order: {p}")
    if o1 != "ok" or unreal or "MISMATCH" in o2 or order != "ok":
        st.done("failed", "O1 transport replay; O2 pulses vs trusted circuit", **detail)
    elif o2.startswith("ok"):
        st.done("passed", "O1 transport replay of the certificate; O2 " + str(verdict.get("method")), **detail)
    else:
        st.diag("SEM.O2_NOT_ESTABLISHED", f"semantics not established: {o2}", severity="warning")
        st.done("partial", "O1 only: the circuit is outside the checked fragment", **detail)


def _ler_stage(st: _Stage, release: TaskRelease, b, arch, prog, ctx: dict) -> None:
    """The memory experiment's logical error rate (docs/PLAN-boards.md, Phase 2)."""
    q = release.manifest["qec"]
    try:
        from ..qec import MemoryExperiment, evaluate_memory
        import stim  # noqa: F401  (the estimator's dependencies, checked before anything runs)
        import pymatching  # noqa: F401
    except ImportError as exc:
        st.diag("TOOLCHAIN.QEC_MISSING", f"the logical-error-rate tools are not installed ({exc.name}): "
                "pip install -e \".[agent]\"")
        st.done("unsupported", "needs stim and pymatching")
        return
    exp = MemoryExperiment.from_spec(release.detectors(), release.circuit_text())
    cert = b.docs.get("certificate")
    # the noise model prices transport from the task's table only; a number the device brought
    # where the task has none (listed by the physics lock) is priced from the device's own points
    from ..qec import get_noise
    nm = get_noise(q["noise"])
    added = tuple((ctx.get("physics") or {}).get("added") or ())
    if added and "own" in getattr(nm, "__dataclass_fields__", {}):
        import dataclasses
        nm = dataclasses.replace(nm, own=added)
    rep = evaluate_memory(prog, arch, exp, noise_id=q["noise"], noise=nm, cert=cert,
                          ler_budget={k: v for k, v in (q.get("ler") or {}).items() if k != "seed"},
                          seed=(q.get("ler") or {}).get("seed"))
    chk = rep.get("check") or {}
    detail = {"experiment": rep.get("experiment"), "noise": rep.get("noise"), "check": chk,
              "ler": rep.get("ler"), "budget": rep.get("budget"), "stats": rep.get("stats"), "tools": rep.get("tools")}
    if not chk.get("ok"):
        st.diag("QEC.CHECK_FAILED", f"the program does not run the memory experiment: {chk.get('reason') or chk}")
        st.done("failed", "detectors deterministic with the circuit's parity", **detail)
        return
    est = rep["ler"]
    # Goal 1 ranks every code under 200 ions together, by the rate per round PER LOGICAL QUBIT
    ctx["ler_metrics"] = {"ler": est["ler"], "ler_per_round": est["per_round"],
                          "ler_per_round_per_logical": est["per_round"] / exp.logical_qubits}
    st.done("passed", f"{est['errors']} logical errors in {est['shots']} shots ({est['decoder']}), "
            f"noise {q['noise']}", **detail)


def _cancel_rest(stages: dict, order: list, finish: Callable) -> dict:
    for sid in order:
        if stages[sid].status == "skipped" and not stages[sid].coverage:
            stages[sid].done("cancelled", "the job was cancelled before this stage ran")
    return finish()


# ---------------------------------------------------------------------- report

def _report(release: TaskRelease, profile: str, stages: dict, order: list, ctx: dict,
            tc: Toolchain, started: float, run: Mapping | None) -> dict:
    b: Bundle | None = ctx.get("bundle")
    reasons = []
    ran_out = next((sid for sid in order if stages[sid].status in ("failed", "internal_error", "cancelled",
                                                                       "timeout")), None)
    for sid in order:
        s = stages[sid]
        if s.status == "skipped" and not s.coverage:
            s.coverage = f"not run: stage {ran_out!r} ended the grading" if ran_out else "not run"
        if s.required and s.status != "passed":
            reasons.append(f"{sid}: {s.status}")
    eligible = profile == "reference" and not reasons and all(
        stages[s].status == "passed" for s in release.required_checks)
    if profile != "reference":
        reasons.insert(0, f"profile {profile!r} is not the reference profile")
    diags = [d for sid in order for d in stages[sid].diagnostics]
    ident = evaluator_identity()
    ident["toolchain"] = tc.identity()
    rep = {
        "kind": REPORT_KIND, "version": 1,
        "task": {"id": release.id, "digest": release.digest},
        "bundle": {"digest": b.digest if b else None, "files": b.file_digests() if b else {}},
        "input": (b.manifest.get("provenance") if b else None) or {},
        # the native gate set the entry is graded in, when it is not the default (an ms report is
        # the report it always was)
        **({"gate_set": ctx["gate_set"]} if ctx.get("gate_set") not in (None, DEFAULT_GATE_SET) else {}),
        "evaluator": ident,
        "profile": profile,
        "stages": [stages[s].to_json() for s in order],
        "eligibility": {"eligible": bool(eligible), "policy": "every required check passed under the "
                        "reference profile", "required": release.required_checks if profile == "reference" else [],
                        "reasons": reasons},
        "conformance": _conformance(ctx),
        "metrics": ctx.get("metrics") or {},
        "rank_by": release.manifest.get("rank_by"),
        "cost_breakdown": ctx.get("breakdown") or {},
        "diagnostics": diags[:1000],
        "numerical_policy": release.manifest.get("numerical_policy"),
        "run": dict(run or {}),
        "timing": {"started_at": started, "finished_at": time.time(),
                   "wall_seconds": round(time.time() - started, 3),
                   "stage_seconds": {s: stages[s].seconds for s in order}},
    }
    return rep


def _conformance(ctx: dict) -> dict | None:
    """How the entry stands to the board: `board` when it keeps every rule of the board's set and
    is scored with the board's physics alone; else what differs.  None when the grading stopped
    before the rules were checked."""
    r, p = ctx.get("rules"), ctx.get("physics")
    if r is None or p is None:
        return None
    d = r.get("declared") or {}
    ch = d.get("changes") or {}
    rules = {"set": d.get("name") or r["set"], "declared": bool(d), "board_set": r["set"],
             "breaks": r["breaks"], "drops": ch.get("drops", []), "replaces": ch.get("replaces", []),
             "adds": ch.get("adds", []), "params": ch.get("params", {})}
    if d:
        rules.update(title=d.get("title", ""), digest=d.get("digest"))
    physics = {"board": not p["added"], "added": list(p["added"]), "ignored": list(p["ignored"])}
    return {"board": not r["breaks"] and physics["board"], "rules": rules, "physics": physics}


#: metrics estimated by sampling (the memory boards' logical error rate)
STOCHASTIC_METRICS = ("ler", "ler_per_round", "ler_per_round_per_logical")

#: fields that legitimately differ between two gradings of the same inputs
NONDETERMINISTIC = ("timing", "run")


def comparable(report: Mapping) -> dict:
    """The part of a report two graders must agree on (local vs official parity)."""
    out = {k: v for k, v in report.items() if k not in NONDETERMINISTIC}
    ev = dict(out.get("evaluator") or {})
    out["evaluator"] = {k: ev.get(k) for k in ("name", "version")}
    return out


def metrics_agree(a: Mapping, b: Mapping, policy: Mapping | None) -> list:
    """Metric names whose values differ beyond the numerical policy."""
    pol = dict(policy or {})
    rel, abs_ = float(pol.get("float_rel_tol", 0.0)), float(pol.get("float_abs_tol", 0.0))
    bad = []
    for k in sorted(set(a) | set(b)):
        if k in STOCHASTIC_METRICS:
            # a Monte Carlo estimate: stim's sampling is reproducible on one machine, not across
            # machines, so two graders agree when the numbers are within a factor of the other
            va, vb = (a.get(k) or {}).get("value"), (b.get(k) or {}).get("value")
            if (va is None) != (vb is None) or (va and vb and max(va, vb) > 3 * min(va, vb) + 1e-6):
                bad.append(k)
            continue
        va, vb = (a.get(k) or {}).get("value"), (b.get(k) or {}).get("value")
        if isinstance(va, (int, float)) and isinstance(vb, (int, float)):
            if abs(va - vb) > max(abs_, rel * max(abs(va), abs(vb))):
                bad.append(k)
        elif va != vb:
            bad.append(k)
    return bad
