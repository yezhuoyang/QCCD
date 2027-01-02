"""What the newest commit changed, as `name=true|false` lines for a workflow's outputs.

On a pull request GitHub checks out its merge into `main`, so the commit before is `main` and the
difference is the whole pull request.  A build that only some files can affect is listed here.
"""

from __future__ import annotations

import subprocess

#: output -> the paths that set it
AREAS = {
    # the last line: what only that job can test, with the compiler and the checker built from source
    "toolchain": ("Compiler/ocaml/", "Compiler/lean/", "qccd/toolchain", ".github/workflows/toolchain.yml",
                  "book/", "tests/test_book.py", "tests/test_gate_set.py", "tests/test_workspace_toolchain.py"),
}


def areas(files: list[str]) -> dict[str, bool]:
    return {name: any(f.startswith(paths) for f in files) for name, paths in AREAS.items()}


if __name__ == "__main__":
    out = subprocess.run(["git", "diff", "--name-only", "HEAD^1", "HEAD"], capture_output=True, text=True, check=True)
    for name, yes in areas(out.stdout.splitlines()).items():
        print(f"{name}={str(yes).lower()}")
