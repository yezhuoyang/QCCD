"""Hand a case to the Lean checker.

A case is the source circuit, the distributed circuit, where everything is, and the events the
hardware ran.  `lean/Main.lean` answers `accept` or says which condition fails, and
`accept_sound` (`lean/Check.lean`) says what `accept` means.  The checker needs Lean and nothing
else; its files are compiled once per version of their text, into a folder outside the source.
"""
from __future__ import annotations

import hashlib
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from functools import cache
from pathlib import Path
from tempfile import TemporaryDirectory, gettempdir

from .check import Source
from .program import Close, Dqc, Event, Gate, Relay, Share, ref, split

LEAN = Path(__file__).with_name("lean")
MODULES = ("Trace", "Lower", "Correct", "Check")


@cache
def fingerprint() -> str:
    h = hashlib.sha256()
    for f in sorted([*LEAN.glob("*.lean"), LEAN / "lean-toolchain"]):
        h.update(f.name.encode() + b"\0" + f.read_text(encoding="utf-8").replace("\r\n", "\n").encode() + b"\0")
    return h.hexdigest()


def _lean() -> str:
    version = (LEAN / "lean-toolchain").read_text().split(":")[1].strip()
    exe = Path.home() / ".elan" / "toolchains" / f"leanprover--lean4---{version}" / "bin" / "lean"
    for p in (exe, exe.with_suffix(".exe")):
        if p.is_file():
            return str(p)
    raise FileNotFoundError(f"Lean {version} is not installed: elan toolchain install leanprover/lean4:{version}")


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


def case_text(p: Dqc, source: list[Source], ran: list[Event]) -> str:
    """The case as `lean/Main.lean` reads it."""
    lines = [f"home {q} {u}" for q, u in enumerate(p.homes)]
    lines += [f"ends {s.pair} {s.src} {s.dst}" for s in p.shares.values()]
    relays = [s for s in p.body if isinstance(s, Relay)]
    for g in source:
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
            sh = p.shares[s.pair]
            lines.append(f"circuit close {sh.qubit} {s.pair} {p.homes[sh.qubit]} {sh.dst}")
    lines += [f"ran {e.lean()}" for e in ran]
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
