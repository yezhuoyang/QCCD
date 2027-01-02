"""The commands the trusted tools are run with."""

from __future__ import annotations

import subprocess

from qccd.procs import python_module


def test_a_file_in_the_working_folder_never_replaces_a_module(tmp_path):
    """A grade runs its checks in the folder that holds what was submitted."""
    (tmp_path / "qccd").mkdir()
    for name in ("qccd/__init__.py", "json.py", "numpy.py"):
        (tmp_path / name).write_text("raise SystemExit('the submitted folder was imported')\n", encoding="utf-8")
    cmd = python_module("qccd.verify.check_cert", "--help")
    done = subprocess.run(cmd, cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr[-800:]
    assert "--qasm" in done.stdout


def test_a_module_gets_its_arguments_and_its_exit_status(tmp_path):
    done = subprocess.run(python_module("qccd.verify.check_cert", tmp_path / "missing", "--qasm", "c.qasm",
                                        "--arch", "a.json"),
                          cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert done.returncode != 0
    assert "missing" in done.stderr
