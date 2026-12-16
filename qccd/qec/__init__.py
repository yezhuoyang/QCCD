"""The logical error rate of a compiled QEC program.  docs/PLAN-boards.md, Phase 1.

    experiments  memory experiments: QASM + detectors on classical bits (compiler-independent)
    noise        named, versioned noise models built from the device's own physics
    extract      TSIR + architecture + experiment -> noisy stim circuit + error budget, written
                 by the noise model's evaluation text (qccd.evalset)
    check        the noiseless determinism-and-parity check of an extracted circuit
    decode       adaptive sampling, pymatching / BP-OSD (or, asked for by name, IonQ's beam
                 search: docs/decoders.md), Wilson interval, LER per round; every estimate
                 records its decoder's configuration

`evaluate_memory` runs the whole chain and returns a `qccd.ler_report`; a program that
cannot be read, or reads as the wrong circuit, is a report with `check.ok = false` and no
LER, never an exception.  `compile_with_qccdc` is the reference compile (qccdc + cooling)
the tests and the benchmark suite measure against.

stim, pymatching and ldpc are imported inside the functions that use them, so importing
this package costs nothing and the rest of `qccd` stays standard-library only.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Mapping

from .check import CheckResult, noiseless_check
from .decode import BEAM_KEYS, LerEstimate, describe_decoder, estimate_ler, per_round, wilson
from .experiments import (EXPERIMENTS, MemoryExperiment, bb, css_memory, ideal_stim,
                          repetition, rotated_surface, steane, steane_code)
from .experiments import get as get_experiment
from .extract import Extraction, ExtractionError, extract, load_arch, load_program
from .noise import CHANNELS, MODELS, NoiseModel, describe as describe_noise
from .noise import get as get_noise

__all__ = [
    "REPORT_KIND",
    "evaluate_memory",
    "compile_with_qccdc",
    "CompileFailed",
    "tool_versions",
    # experiments
    "MemoryExperiment", "EXPERIMENTS", "get_experiment", "repetition", "rotated_surface",
    "steane", "steane_code", "css_memory", "bb", "ideal_stim",
    # noise
    "NoiseModel", "MODELS", "CHANNELS", "get_noise", "describe_noise",
    # extract / check / decode
    "extract", "Extraction", "ExtractionError", "load_program", "load_arch",
    "noiseless_check", "CheckResult",
    "estimate_ler", "LerEstimate", "wilson", "per_round", "describe_decoder",
]

REPORT_KIND = "qccd.ler_report"

_REPO = Path(__file__).resolve().parents[2]
_LER_BUDGET_KEYS = ("decoder", "max_shots", "max_errors", "batch", "time_limit_s", "bp_max_iter",
                    "threads", *BEAM_KEYS)


def tool_versions() -> dict[str, str | None]:
    """The versions an LER depends on; recorded in every report."""
    from importlib import metadata

    out: dict[str, str | None] = {}
    for dist in ("stim", "pymatching", "ldpc"):
        try:
            out[dist] = metadata.version(dist)
        except metadata.PackageNotFoundError:
            out[dist] = None
    return out


def evaluate_memory(prog, arch, exp: MemoryExperiment, *, noise_id: str = "qccd-noise@1",
                    qubit_map=None, cert: Mapping | None = None,
                    ler_budget: Mapping | None = None, seed: int | None = None,
                    noise: NoiseModel | None = None) -> dict[str, Any]:
    """Extract, check, and (if the check passes) estimate the LER.  JSON-safe report.

    `ler_budget` passes sampling limits through to `estimate_ler` (`decoder`,
    `max_shots`, `max_errors`, `batch`, `time_limit_s`, `bp_max_iter`, `threads` for Clifft's
    sampler when the noise model leaks, and the beam decoder's `beam_width` and other `beam_*`
    settings).  The report's `ler.decoder_config`
    says what decoded it.  `noise` evaluates under an
    unpublished model (a sweep); a report then names that model's id with its settings.
    """
    budget_kw = dict(ler_budget or {})
    unknown = sorted(set(budget_kw) - set(_LER_BUDGET_KEYS))
    if unknown:
        raise ValueError(f"unknown ler_budget key(s) {unknown}; known: {list(_LER_BUDGET_KEYS)}")
    nm = noise or get_noise(noise_id)
    report: dict[str, Any] = {
        "kind": REPORT_KIND,
        "version": 1,
        "experiment": exp.summary(),
        "noise": {"id": nm.id, "settings": nm.to_json(), "params": None},
        "check": None,
        "ler": None,
        "budget": {},
        "stats": {},
        "tools": tool_versions(),
    }
    try:
        arch_obj = load_arch(arch)
        report["noise"]["params"] = nm.resolve(arch_obj)
        ex = extract(prog, arch_obj, exp, noise=nm, qubit_map=qubit_map, cert=cert)
    except (ExtractionError, ValueError, KeyError, TypeError) as exc:
        report["check"] = {"ok": False, "stage": "extract",
                           "reason": f"{type(exc).__name__}: {exc}",
                           "nondeterministic": False, "wrong_detectors": [],
                           "wrong_observables": []}
        return report
    report["noise"]["params"] = ex.params
    # the text that wrote the circuit (qccd/evalset/library/<id>.eval), by name and digest
    report["noise"]["evaluation"] = dict(ex.evaluation)
    report["budget"] = {k: float(v) for k, v in ex.budget.items()}
    report["budget"]["total"] = float(sum(ex.budget.values()))
    report["stats"] = ex.stats
    if ex.leakage is not None:
        from .leakage import version as clifft_version
        report["tools"]["clifft"] = clifft_version()
    chk = noiseless_check(ex.circuit)
    report["check"] = {"stage": "noiseless", **chk.to_json()}
    if chk.ok:
        # "auto" judges only the circuit's error model; the experiment knows whether its
        # code is matchable at all (`MemoryExperiment.matchable`), so it decides first
        if budget_kw.get("decoder", "auto") == "auto" and not exp.matchable:
            budget_kw["decoder"] = "bposd"
        est = estimate_ler(ex.circuit, rounds=exp.rounds, seed=seed, leakage=ex.leakage, **budget_kw)
        report["ler"] = est.to_json()
    return report


# ------------------------------------------------------------------ the reference compile


class CompileFailed(RuntimeError):
    """qccdc (or the cooling pass) did not produce a program.

    `kind` is "refused" (the compiler declined: the device cannot hold or route the
    circuit), "timeout", "crash" (a non-zero exit that was not a refusal, or a missing
    output), "toolchain_missing", "gate_set_unsupported" (the binary found was built before
    the gate-set option and lowers to MS only: the message names the way out), or
    "pieces_unsupported" (`mode="pieces"` asked of a binary built before `compile --pieces`).
    `log` is the tail of what the tools printed.
    """

    def __init__(self, kind: str, message: str, log: str = ""):
        super().__init__(message)
        self.kind = kind
        self.log = log


def _toolchain() -> tuple[Path | None, Path, str]:
    """(qccdc, bridge dir, python): the workspace's discovery, else the repo's own build."""
    try:
        from ..workspace.evaluator import Toolchain

        tc = Toolchain.discover()
        return tc.qccdc, Path(tc.bridge), tc.python
    except Exception:  # noqa: BLE001 -- the workspace is optional; fall back to the build tree
        env = os.environ.get("QCCD_QCCDC")
        ob = _REPO / "Compiler" / "ocaml" / "_build" / "default" / "bin"
        cands = [Path(env)] if env else [ob / "qccdc_cli.exe", ob / "qccdc_cli"]
        qccdc = next((p for p in cands if p.is_file()), None)
        return qccdc, _REPO / "Compiler" / "bridge", sys.executable


_BINARY_PIECES: dict = {}


def binary_has_pieces(exe) -> bool:
    """Whether the `qccdc_cli` binary `exe` knows `compile --pieces`: its usage (printed when it
    is run with no arguments) names the flag.  Asked before `mode="pieces"`: a binary built
    before the flag ignores it and runs its whole fallback chain again."""
    p = Path(exe)
    try:
        st = p.stat()
        key = (str(p), st.st_size, st.st_mtime)
    except OSError:
        return False
    if key not in _BINARY_PIECES:
        try:
            cp = subprocess.run([str(p)], capture_output=True, text=True, timeout=60)
            _BINARY_PIECES[key] = "--pieces" in (cp.stdout or "") + (cp.stderr or "")
        except (OSError, subprocess.SubprocessError):
            _BINARY_PIECES[key] = False
    return _BINARY_PIECES[key]


def _reason(log: str) -> str:
    """qccdc's own words: the first line of each attempt, without the circuit path it
    prefixes, plus the verdict on the rotation fallback when it tried one."""
    said: list[str] = []
    for block in log.split("--- qccdc_cli ")[1:]:
        lines = [ln.strip() for ln in block.splitlines()[1:] if ln.strip()]
        if not lines:
            continue
        first = lines[0].split(".qasm: ", 1)[-1]
        last = lines[-1].split(".qasm: ", 1)[-1]
        for s in (first, last) if last != first else (first,):
            if s not in said:
                said.append(s)
    return (" / ".join(said) or "no output")[:400]


def compile_with_qccdc(qasm_text: str, arch, workdir, *, cool: bool = True,
                       timeout: float = 600.0, mode: str = "auto",
                       table: str = "qccdsim_jones", gate_set: str = "ms") -> tuple[Path, Path]:
    """Compile `qasm_text` for `arch` with qccdc, then insert cooling: (program, certificate).

    `gate_set` is the native gate set the gates are lowered to (`qccd.ir.gate_sets`): "ms" (R, VZ,
    MS; the default, and every output is what it was before the option existed) or "rzz" (R, VZ,
    RZZ: Quantinuum's native set), passed to qccdc as `--gate-set`.  A qccdc built before the
    option ignores the flag, so the binary is asked first (`qccdc_cli gate-sets`) and one that
    cannot is refused with `CompileFailed("gate_set_unsupported")` -- never run to compile MS --
    and the programme that comes back is checked to be in the set asked for.

    `arch` is a path to an `.arch.json`, its parsed document, or an `Architecture`.
    `mode` is qccdc's verb:
    "compile" (place, route; falls back to rigid rotation by itself), "rotate", or "auto",
    which is what the workspace's compile job does -- rotate first on a device with a
    closed loop, else compile.  "pieces" is `compile --pieces`: straight to the last rung of
    compile's own fallbacks, routing each layer no single plan carries in pieces, one after
    another -- the programme compile reaches there too, without the hour the earlier rungs
    can spend refusing first (a Goal 3 lattice carrying BB72, 2026-12-03).  The program
    returned is the cooled one when `cool`, cooled under the heating of the operating-point
    `table` (the board's rank table).
    A `compile.json` beside the outputs records the mode used, the timings and the log.

    qccdc keeps no order inside a chain, so its programme is then made to keep it and to say so
    (`qccd.compile.chain_order.explicit`): the physical swaps that bring each leaving ion to its
    chain's end (R42), one chain position a laser step (R34), and every position stated.  The
    programme and certificate files are rewritten in place; `compile.json` counts what was added.
    """
    work = Path(workdir)
    work.mkdir(parents=True, exist_ok=True)
    qccdc, bridge, python = _toolchain()
    if qccdc is None:
        raise CompileFailed("toolchain_missing", "the compiler (qccdc_cli) is not installed: "
                            "run `qccd toolchain install`, or build Compiler/ocaml")
    from ..ir import gate_sets

    gate_set = gate_sets.resolve(gate_set)
    set_args: list = []
    if gate_set != gate_sets.DEFAULT:
        why = gate_sets.binary_refusal(qccdc, gate_set)
        if why:
            raise CompileFailed("gate_set_unsupported", why)
        set_args = ["--gate-set", gate_set]
    if isinstance(arch, (str, Path)):
        arch_path = Path(arch).resolve()
        arch_doc = json.loads(arch_path.read_text(encoding="utf-8"))
    else:
        # an Architecture (e.g. `Machine.ring(8, 2, 8).arch`) goes in its expanded form,
        # which is what the workspace hands the same tools
        arch_doc = arch.to_json(expanded=True) if hasattr(arch, "to_json") else dict(arch)
        arch_path = work / "device.arch.json"
        arch_path.write_text(json.dumps(arch_doc), encoding="utf-8")
    qasm_path = work / "circuit.qasm"
    qasm_path.write_text(qasm_text, encoding="utf-8")
    expanded = work / "device.expanded.json"
    t0 = time.time()
    deadline = t0 + timeout

    def run(cmd: list, what: str) -> subprocess.CompletedProcess:
        left = deadline - time.time()
        if left <= 0:
            raise CompileFailed("timeout", f"{what}: out of time ({timeout:g} s)")
        try:
            return subprocess.run([str(x) for x in cmd], capture_output=True, text=True,
                                  timeout=left, cwd=work)
        except subprocess.TimeoutExpired as exc:
            out = (exc.stdout or b"")
            out = out.decode(errors="replace") if isinstance(out, bytes) else out
            raise CompileFailed("timeout", f"{what} did not finish in {timeout:g} s",
                                out[-4000:]) from None

    ex = run([python, bridge / "export_arch.py", arch_path, "-o", expanded], "export_arch")
    if ex.returncode or not expanded.exists():
        raise CompileFailed("crash", "export_arch failed", (ex.stdout + ex.stderr)[-4000:])

    if mode == "auto":
        from ..compile.programs import closed_loops

        modes = ["rotate", "compile"] if closed_loops(load_arch(arch_doc)) else ["compile"]
    elif mode in ("compile", "rotate", "pieces"):
        modes = [mode]
    else:
        raise ValueError(f"mode must be auto, compile, rotate or pieces, not {mode!r}")
    if mode == "pieces" and not binary_has_pieces(qccdc):
        raise CompileFailed("pieces_unsupported", f"the compiler at {qccdc} was built before `compile --pieces`: "
                            "build Compiler/ocaml from this source, or install a toolchain release whose "
                            "usage names --pieces")

    prefix = work / "prog"
    tsir, cert = Path(f"{prefix}.tsir.json"), Path(f"{prefix}.qcert.json")
    log, used = "", None
    for m in modes:
        for stale in (tsir, cert):
            stale.unlink(missing_ok=True)
        verb, flags = ("compile", ["--pieces"]) if m == "pieces" else (m, [])
        cp = run([qccdc, verb, qasm_path, "--arch", expanded, "-o", prefix, *set_args, *flags], f"qccdc {m}")
        log += f"--- qccdc_cli {m} (exit {cp.returncode})\n" + (cp.stdout + "\n" + cp.stderr)[-4000:]
        if cp.returncode == 0 and tsir.exists() and cert.exists():
            unrealised = json.loads(cert.read_text(encoding="utf-8")).get("unrealised")
            if not unrealised:
                used = m
                break
            log += f"\n{len(unrealised)} circuit op(s) left unrealised\n"
    t_compile = time.time() - t0
    if used is None:
        raise CompileFailed("refused", _reason(log), log[-6000:])
    if set_args:
        # the binary said it knows the set; hold what it wrote to that all the same
        from ..ir.tsir import TSIR

        wrote = TSIR.load(str(tsir))
        said = (wrote.meta or {}).get("gate_set")
        other = sorted({i.gate for i in wrote.instructions if i.type == "gate"
                        and i.gate in gate_sets.ENTANGLERS and i.gate != gate_sets.ENTANGLER[gate_set]})
        if said != gate_set or other:
            raise CompileFailed("crash", f"qccdc was asked for gate_set={gate_set!r} and wrote a programme that "
                                         f"says {said!r}" + (f" and holds {', '.join(other)} pulses" if other else ""),
                                log[-6000:])
    # the order inside every chain, made explicit (R34, R42): qccdc keeps none
    from ..compile.chain_order import explicit
    from ..cost.models import corrected_model
    from ..ir.tsir import TSIR

    ordered, cert_doc, chain_report = explicit(TSIR.load(str(tsir)), json.loads(cert.read_text(encoding="utf-8")),
                                               load_arch(arch_doc), model=corrected_model(table))
    ordered.save(str(tsir), indent=None)
    cert.write_text(json.dumps(cert_doc), encoding="utf-8")
    prog = tsir
    if cool:
        cooled = work / "prog.cooled.tsir.json"
        cooled.unlink(missing_ok=True)
        co = run([python, bridge / "insert_cooling.py", tsir, "--arch", arch_path, "-o", cooled,
                  "--table", table],
                 "insert_cooling")
        if co.returncode or not cooled.exists():
            raise CompileFailed("crash", "insert_cooling failed", (co.stdout + co.stderr)[-4000:])
        prog = cooled
    # the log names the files it wrote by absolute path: relative to the checkout here, so a
    # compile.json a board commits carries no user folder (tests/test_no_machine_paths.py)
    for root in {str(_REPO), str(_REPO).replace("\\", "/")}:
        log = log.replace(root + "\\", "").replace(root + "/", "")
    (work / "compile.json").write_text(json.dumps({
        "mode": used, "cool": cool, "compile_s": round(t_compile, 3),
        "total_s": round(time.time() - t0, 3), "log": log[-6000:], "chain_order": chain_report,
        **({"gate_set": gate_set} if set_args else {})}, indent=1), encoding="utf-8")
    return prog, cert
