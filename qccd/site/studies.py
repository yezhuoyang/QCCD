"""Studies that run QCCDCert, which not every computer has.

QCCDCert, the verified compiler, is private until its paper is out (`qccd.cert.toolchain`).  The
Distributed Computation guide has studies that run it again while the site is built.  Where it is
not installed, such a study is left out and the rest of the site is built; the build says which
studies are missing, and so does the guide.  With QCCDCert nothing is left out.
"""
from __future__ import annotations

from ..cert.toolchain import ToolchainMissing


class Studies:
    """Shows studies, and remembers those left out because QCCDCert is not installed."""

    def __init__(self):
        self.left_out: list[str] = []

    def show(self, study, *args, without=""):
        """What `study(*args)` returns, or `without` if it needs QCCDCert and there is none."""
        try:
            return study(*args)
        except ToolchainMissing:
            name = study.__module__.rsplit(".", 1)[-1].removeprefix("distributed_")
            self.left_out.append(name if study.__name__ == "catalog" else f"{name}.{study.__name__}")
            return without

    def note(self) -> str:
        """The line in the guide of a build that is not complete."""
        if not self.left_out:
            return ""
        n = len(self.left_out)
        return (f"<p><b>This build leaves out {n} {'study' if n == 1 else 'studies'}</b> that run QCCDCert, the verified "
                "compiler, which is not installed on the computer that built it.</p>")
