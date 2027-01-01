"""The evaluator reads the task circuit on whichever thread a job runs on, and lives.

Qiskit's compiled part crashes the process once the thread that imported it has ended (2.6.3; 2.3.1
does not).  A job's thread ends with its workspace, so a service could die at the second grade.  On
GitHub it took down one full test run in three.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

READ_ON_MANY_THREADS = """
import sys, threading
from pathlib import Path
from types import SimpleNamespace
from qccd.workspace import evaluator
qasm, seen = Path(sys.argv[2]), []
cc = evaluator._check_cert(SimpleNamespace(bridge=sys.argv[1]))
assert "qiskit" not in sys.modules
for _ in range(150):
    jobs = [threading.Thread(target=lambda: seen.append(len(evaluator._read_circuit(cc, qasm).data))) for _ in range(2)]
    [j.start() for j in jobs]
    [j.join() for j in jobs]
print(len(seen), *set(seen))
"""


@pytest.mark.extras
def test_a_circuit_is_read_on_many_short_lived_threads(tmp_path):
    qasm = tmp_path / "c.qasm"
    qasm.write_text('OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[9];\ncreg c[9];\n'
                    + "h q[0];\ncx q[0],q[1];\nccx q[0],q[1],q[2];\n" * 400 + "measure q -> c;\n", encoding="utf-8")
    r = subprocess.run([sys.executable, "-X", "faulthandler", "-c", READ_ON_MANY_THREADS, str(ROOT / "Compiler" / "bridge"), str(qasm)],
                       cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=300)
    assert r.returncode == 0, r.stderr[-2000:]
    assert r.stdout.split() == ["300", "1209"]
