"""The Python surface: set up a machine and program it, in Python.

This is the front door. Python *is* the hardware description and the hardware program
language -- there is no separate syntax to learn, and everything below is the same objects
the compiler and verifier use, so a hand-written program and a compiled one are
indistinguishable to the rest of the stack.

Set up a machine::

    from qccd import Machine

    m = Machine.ring(width=72, height=2, verticals=24, name="my_ring")
    m = Machine.grid(9, 9)
    m = Machine.ladder(72, rungs=6, highways=2)
    m = Machine.load("arch/ring144_24v.arch.json")

    m.set_zone("data", capacity=4)                       # retune the machine
    m.set_curve("shuttle_segment", [(5, 0.10), (12, 1.0)])
    m.declare_class("rotate_cw", type="shift", orbit="L0", delta=1)
    m.save("arch/my_ring.arch.json")

Program it::

    p = m.program("demo")
    p.init({"d0": "S0", "d1": "S1", "a0": "A0"})
    p.rotate(+13)                                        # one template, every ion
    with p.cycle("dock") as c:                           # one class, many participants
        c.move("d0", "S0", "A0", via=["V0"])
    p.gate("CX", [("d0", "a0")], sites=["A0"])
    p.cool()

Run it::

    r = m.run(p)                       # replay + every rule + the objective
    r.cost, r.steps, r.runtime_ms, r.quanta_per_ion, r.rules_failed
    m.render(p, "out/demo.html")       # one self-contained page

**Space and time are explicit.** Space is the node and segment ids of the machine; time is
the sequence of cycles, and a `cycle` is one machine step in which everything happens
together. `p.cycle(cls)` takes exactly one SIMD class because the machine takes exactly one
per step (R4) -- so a program that the hardware could not run is one the API will not build,
rather than one the verifier has to reject afterwards.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .arch import DeviceBuilder
from .arch.template import DEFAULT_TEMPLATE
from .author.machine import Machine as _Machine
from .author.program import PROGRAM_METHODS, Cycle, Program as _Program
from .cost.combinatorial import t1_metrics
from .cost.models import CostModel, corrected_model, deck_model
from .cost.physical import t2_metrics
from .ir.tsir import TSIR
from .verify import VerificationReport, verify

__all__ = ["Machine", "Program", "Cycle", "RunResult", "DeviceBuilder",
           "DEFAULT_TEMPLATE", "PROGRAM_METHODS"]


class Program(_Program):
    """A program that can also run and draw itself (`qccd.author.program` has the statements)."""

    def run(self, **kw) -> "RunResult":
        return self._m.run(self, **kw)

    def render(self, path, **kw) -> Path:
        return self._m.render(self, path, **kw)


@dataclass
class RunResult:
    """What a run produced.  The verifier's own numbers, not a summary of them."""

    report: VerificationReport
    machine: "Machine"
    program: TSIR
    model: CostModel

    @property
    def cost(self) -> float:
        return self.report.result.total_cost

    @property
    def steps(self) -> int:
        return self.report.result.total_steps

    @property
    def runtime_ms(self) -> float:
        return self.report.result.total_us / 1000.0

    @property
    def peak_quanta(self) -> float:
        return self.report.result.peak_quanta

    @property
    def rules_passed(self) -> list[str]:
        return self.report.rules.passed()

    @property
    def rules_failed(self) -> list[str]:
        return sorted(self.report.rules.failed())

    @property
    def violations(self) -> list:
        return self.report.rules.violations

    @property
    def ok(self) -> bool:
        return self.report.ok()

    def quanta_per_ion(self, prefix: str = "d") -> dict[str, float]:
        return t2_metrics(self.machine.arch, self.report.result,
                          self.model, data_ion_prefix=prefix).quanta_per_data_ion

    def t1(self):
        return t1_metrics(self.program, self.machine.arch, self.report.result)

    def t2(self):
        return t2_metrics(self.machine.arch, self.report.result, self.model)

    def summary(self) -> dict:
        return self.report.summary()

    def __repr__(self) -> str:
        bad = f" FAILED {self.rules_failed}" if self.rules_failed else " all rules pass"
        t = f", {self.runtime_ms:.2f} ms" if self.model.models_time else ""
        return (f"<RunResult cost={self.cost:,.0f} steps={self.steps:,}{t};{bad}>")


class Machine(_Machine):
    """A machine you can retune, program, run and draw (`qccd.author.machine` has the rest)."""

    _program = Program

    def run(self, program: "Program | TSIR", *, model: "str | CostModel" = "corrected",
            table: str = "qccdsim_jones", cool: bool = False,
            check_metrics: bool = True) -> RunResult:
        """Replay, rule-check and score.  This is the verifier, not a shortcut past it."""
        prog = program.build() if isinstance(program, Program) else program
        m = _resolve_model(model, table)
        if cool:
            from .compile import CoolingPolicy, insert_cooling

            if not m.models_heating:
                raise ValueError(
                    f"the {m.name} model does not model heating, so there is nothing "
                    f"for a cooling pass to schedule")
            prog = insert_cooling(prog, self.arch, m, policy=CoolingPolicy()).program
        return RunResult(verify(prog, self.arch, m, check_metrics=check_metrics),
                         self, prog, m)

    def render(self, program: "Program | TSIR", path, *,
               model: "str | CostModel" = "corrected", table: str = "qccdsim_jones",
               source: dict | None = None, **kw) -> Path:
        from .viz import render_html

        prog = program.build() if isinstance(program, Program) else program
        m = _resolve_model(model, table)
        res = self.run(prog, model=m, check_metrics=False).report.result
        return render_html(self.arch, prog, res, m, path, source=source, **kw)

    def compile(self, code, *, policy=None, model: "str | CostModel" = "corrected"):
        """Run the PLAN §7 pipeline: a code in, a verified program out."""
        from .compile.pipeline import compile_code

        return compile_code(self.arch, code, policy=policy)


def _resolve_model(model, table: str) -> CostModel:
    if isinstance(model, CostModel):
        return model
    if model == "deck":
        return deck_model()
    if model == "corrected":
        return corrected_model(table)
    raise ValueError(f"unknown model {model!r}; use 'deck', 'corrected', or a CostModel")
