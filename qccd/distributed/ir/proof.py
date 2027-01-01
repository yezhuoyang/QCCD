"""Hand a case to the Lean checker.

A case is the source circuit, the distributed circuit, the unit programs, where everything is, and
one run: what the hardware did, with its times.  `lean/Main.lean` answers `accept` or says which
condition fails.  `accept_sound` (`lean/Check.lean`) says what `accept` means, for every run.  The
checker needs Lean and nothing else; its files are compiled once per version of their text, into a
folder outside the source.
"""
from __future__ import annotations

import hashlib
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from functools import cache
from pathlib import Path
from tempfile import TemporaryDirectory, gettempdir
from typing import TYPE_CHECKING

from .check import _event
from .program import Close, Gate, Op, Relay, Share, ref, split

if TYPE_CHECKING:
    from .case import Case
    from .readback import Done

LEAN = Path(__file__).with_name("lean")
MODULES = ("Trace", "Lower", "Correct", "Commute", "Tla", "Machine", "Runs", "Always", "Check", "Read")


@cache
def fingerprint() -> str:
    h = hashlib.sha256()
    # in the order Windows lists them, whatever the system: paths alone sort by case on Linux only
    for f in sorted([*LEAN.glob("*.lean"), LEAN / "lean-toolchain"], key=lambda f: f.name.lower()):
        h.update(f.name.encode() + b"\0" + f.read_text(encoding="utf-8").replace("\r\n", "\n").encode() + b"\0")
    return h.hexdigest()


class LeanMissing(FileNotFoundError):
    """The Lean release that checks these proofs is not installed."""


def _lean() -> str:
    version = (LEAN / "lean-toolchain").read_text().split(":")[1].strip()
    exe = Path.home() / ".elan" / "toolchains" / f"leanprover--lean4---{version}" / "bin" / "lean"
    for p in (exe, exe.with_suffix(".exe")):
        if p.is_file():
            return str(p)
    raise LeanMissing(f"Lean {version} is not installed: elan toolchain install leanprover/lean4:{version}")


def _run(args, folder, timeout=600):
    env = dict(os.environ, LEAN_PATH=str(folder))
    return subprocess.run([_lean(), *args], cwd=LEAN, env=env, capture_output=True, text=True,
                          encoding="utf-8", timeout=timeout)


@cache
def compiled() -> Path:
    """The folder of the compiled checker, whose theorems Lean has then checked."""
    folder = Path(gettempdir()) / f"qccd-distributed-ir-{fingerprint()[:16]}"
    if not (folder / "done").is_file():
        folder.mkdir(exist_ok=True)
        for m in MODULES:
            got = _run(["-o", str(folder / f"{m}.olean"), f"{m}.lean"], folder)
            if got.returncode or "sorry" in got.stdout:
                raise RuntimeError(f"{m}.lean: {got.stdout}{got.stderr}")
        (folder / "done").write_text("")
    return folder


def tickets(done: list[Done]) -> dict[int, int]:
    """The place of every pair in the queues for ports and lines: the order in which their factories began."""
    began = {}
    for d in done:
        if d.op.kind == "try":
            began.setdefault(d.op.pair, (d.start, d.op.pair))
    return {e: k for k, e in enumerate(sorted(began, key=began.get))}


def case_text(c: Case, done: list[Done]) -> str:
    """The case as `lean/Main.lean` reads it (`lean/Read.lean`).  A unit is the process of its number;
    the links follow.  Ports, optical channels and factory lanes are numbered through."""
    p, shares, lanes = c.p, c.p.shares, c.machine["lanes"]
    links = {k: len(p.units) + i for i, k in enumerate(c.net.links)}
    process = lambda proc: proc[1] if proc[0] == "unit" else links[proc[1:]]  # noqa: E731
    first = [sum(map(len, lanes[:u])) for u in range(len(lanes))]
    port = lambda e, u: first[u] + c.hw.ports[e][0 if u == shares[e].src else 1]  # noqa: E731
    channel = {frozenset((a, b)): ("channel", x) for a, b, x in p.links}
    line = {x: i for i, x in enumerate(sorted({*channel.values(), *(("lane", u, x) for u, r in enumerate(lanes) for x in r)}, key=str))}
    ticket = tickets(done)

    def act(o: Op, u) -> str:
        e = o.pair
        if o.kind == "try":
            s = shares[e]
            uses = [channel[frozenset((s.src, s.dst))]] + [("lane", v, lanes[v][c.hw.ports[e][i]]) for i, v in enumerate((s.src, s.dst))]
            return (f"make {e} {s.src} {s.dst} {ticket[e]} {port(e, s.src)},{port(e, s.dst)} "
                    + ",".join(str(line[x]) for x in uses))
        if o.kind == "receive":
            return f"receive {e}"
        if o.kind == "reset":
            return f"reset {e} {port(e, u)}"
        if o.kind in ("send", "await"):
            return f"{o.kind} {o.bit[0]} {o.bit[1]}" + (f" {o.peer}" if o.kind == "send" else "")
        return "ion " + _event(o, u, shares).lean()

    lines = [f"flight {c.hw.flight}"]
    lines += [f"home {q} {u}" for q, u in enumerate(p.homes)]
    lines += [f"ends {s.pair} {s.src} {s.dst} {links[min(s.src, s.dst), max(s.src, s.dst)]}" for s in shares.values()]
    relays = [s for s in p.body if isinstance(s, Relay)]
    for g in c.source:
        via = next((r for r in relays if g.name == "cx" and g.args == (r.a, r.c)), None)
        if via:
            relays.remove(via)
        zs, t = split(g.name, g.args)
        label = g.name + (f"({g.params})" if g.params else "")
        lines.append(" ".join(["source", label, str(via.b) if via else "-", "-" if t is None else str(t), *map(str, zs)]))
    for s in p.body:
        if isinstance(s, Gate):
            zs, t = split(s.name, s.args)
            lines.append(" ".join(["circuit gate", str(s.unit), s.label, "-" if t is None else str(t.qubit), *map(ref, zs)]))
        elif isinstance(s, Share):
            lines.append(f"circuit share {ref(s.of)} {s.pair} {s.src} {s.dst}")
        elif isinstance(s, Close):
            sh = shares[s.pair]
            lines.append(f"circuit close {sh.qubit} {s.pair} {p.homes[sh.qubit]} {sh.dst}")
    for proc, ops in [*((("unit", u), c.net.units.get(u, [])) for u in range(len(p.units))),
                      *((("link", *k), v) for k, v in c.net.links.items())]:
        lines.append(f"prog {process(proc)}")
        lines += [f"prog {process(proc)} {act(o, proc[1])}" for o in ops if o.kind != "deliver"]
    lines += [f"ran {'did' if d.ok else 'failed'} {process(d.proc)} {d.start} {d.stop} {act(d.op, d.proc[1])}" for d in done]
    return "\n".join(lines) + "\n"


def judge(cases: list[str], at_once: int = 4) -> list[dict]:
    """Lean's verdict on each case: {accept, why, case (sha256 of its text), checker}."""
    folder = compiled()
    with TemporaryDirectory() as tmp:
        files = []
        for i, text in enumerate(cases):
            files.append(Path(tmp) / f"{i}.txt")
            files[-1].write_text(text, encoding="utf-8", newline="\n")
        parts = [files[k::at_once] for k in range(at_once) if files[k::at_once]]
        with ThreadPoolExecutor(at_once) as pool:
            runs = list(pool.map(lambda fs: _run(["--run", "Main.lean", *map(str, fs)], folder), parts))
    said = {}
    for run in runs:
        for line in run.stdout.splitlines():
            name, verdict, why = (line.split("\t") + ["", ""])[:3]
            said[Path(name).name] = (verdict, why)
    out = []
    for i, text in enumerate(cases):
        if f"{i}.txt" not in said:
            raise RuntimeError("the Lean checker gave no answer: " + " ".join(r.stderr[-800:] for r in runs))
        verdict, why = said[f"{i}.txt"]
        out.append(dict(accept=verdict == "accept", why=why, case=hashlib.sha256(text.encode()).hexdigest(),
                        checker=fingerprint()))
    return out
