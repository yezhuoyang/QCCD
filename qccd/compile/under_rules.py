"""Compiling under a rule set: the rule set goes in, and every rule of it is checked on what
comes out.

    from qccd.compile.under_rules import compile_under
    out = compile_under("bell.qasm", "arch/chain.arch.json", "standard", "out/bell")
    out["report"].summary()

or, in a terminal, `python -m qccd.compile bell.qasm --arch arch/chain.arch.json -o out/bell`.

The compiler is given the rule set itself (`qccdc ... --rules`), resolved into one file, and
plans with what it knows how to satisfy (`Compiler/ocaml/lib/rules.ml`).  The programme is
then cooled, replayed and judged by every rule of the same file -- the ones the compiler
planned for, and any it has never heard of.  A rule that fails is reported with the
instructions that break it; the compiler is not trusted to have obeyed.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from .cooling import CoolingPolicy, insert_cooling
from ..arch import load as load_arch
from ..cost.models import corrected_model
from ..ir.tsir import TSIR
from ..ruleset import RuleSet, check, load
from ..ruleset.model import circuit_of_certificate
from ..ruleset.programme import programme_execution
from ..toolchain import BRIDGE, Toolchain

__all__ = ["compile_under"]


def compile_under(qasm: str | Path, arch_path: str | Path, ruleset: RuleSet | str | Path,
                  out_dir: str | Path, *, qccdc: str | Path | None = None,
                  command: str = "compile", semantics: bool = True,
                  timeout: float = 1800) -> dict[str, Any]:
    """Compile `qasm` onto the machine under `ruleset`; cool; judge by every rule of it.

    The compiler is `qccdc`, else the one every command uses (`Toolchain.discover`).  One released
    before rule sets ignores `--rules`; the check afterwards is what reports the difference."""
    exe_path = qccdc or Toolchain.discover().qccdc
    if exe_path is None:
        raise RuntimeError("the compiler (qccdc_cli) is not installed: run `qccd toolchain install`, "
                           "or build Compiler/ocaml")
    rs = ruleset if isinstance(ruleset, RuleSet) else load(ruleset)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    rules_file = out / "ruleset.rules"
    rules_file.write_text(rs.text(), encoding="utf-8", newline="\n")
    arch_path = Path(arch_path)
    expanded = out / "device.expanded.json"
    r = subprocess.run([sys.executable, str(BRIDGE / "export_arch.py"), str(arch_path), "-o",
                        str(expanded)], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"the machine could not be exported: {r.stderr[-400:]}")
    prefix = out / "prog"
    r = subprocess.run([str(exe_path), command, str(qasm), "--arch", str(expanded), "-o",
                        str(prefix), "--rules", str(rules_file)],
                       capture_output=True, text=True, timeout=timeout)
    log = (r.stdout or "") + (r.stderr or "")
    (out / "compile.log").write_text(log, encoding="utf-8")
    tsir = out / "prog.tsir.json"
    if not tsir.exists():
        return {"ok": False, "compiled": False, "log": log, "ruleset": rs.name}
    arch = load_arch(arch_path)
    model = corrected_model()
    cooled = insert_cooling(TSIR.load(tsir), arch, model, policy=CoolingPolicy()).program
    cooled_path = out / "prog.cooled.tsir.json"
    cooled_path.write_text(json.dumps(cooled.to_json(), indent=1), encoding="utf-8")
    cert = json.loads((out / "prog.qcert.json").read_text(encoding="utf-8")) \
        if (out / "prog.qcert.json").exists() else {}
    computes, why = None, "what the programme computes was not checked"
    verdict: dict = {}
    if semantics and cert:
        # the proved checker decides the half it can (where every gate happens, with whom);
        # the pulses are composed back into the circuit by the other half
        qin = out / "prog.qcheck.json"
        q = subprocess.run([sys.executable, str(BRIDGE / "mk_qcheck_input.py"), str(prefix),
                            "--arch", str(expanded), "-o", str(qin)], capture_output=True, text=True)
        args = [sys.executable, str(BRIDGE / "check_cert.py"), str(prefix), "--qasm", str(qasm),
                "--arch", str(arch_path), "--json"]
        if q.returncode == 0 and qin.exists():
            args += ["--qcheck", str(qin)]
        v = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        try:
            verdict = json.loads(v.stdout[v.stdout.index("{"):])
        except ValueError:
            verdict = {"error": (v.stderr or v.stdout)[-400:]}
        r10 = verdict.get("R10")
        if r10 == "passed":
            computes, why = True, ""
        elif r10 == "FAILED":
            computes, why = False, verdict.get("R10_reason", "")
        else:
            why = verdict.get("R10_reason") or verdict.get("error") or f"the check said {r10}"
    exe = programme_execution(cooled, arch, model,
                              circuit=circuit_of_certificate(cert) if cert else None,
                              computes_circuit=computes, check_metrics=False)
    exe.facts["computes_reason"] = why
    report = check(rs, exe)
    (out / "rules.json").write_text(json.dumps(report.to_json(), indent=1, default=str),
                                    encoding="utf-8")
    return {"ok": report.ok and r.returncode == 0, "compiled": True, "exit": r.returncode,
            "log": log, "ruleset": rs.name, "report": report, "semantics": verdict,
            "programme": str(cooled_path)}
