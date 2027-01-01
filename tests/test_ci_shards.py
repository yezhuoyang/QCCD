"""Every test file runs in exactly one shard (tools/ci), and the workflows run every shard."""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "ci"))

import shard  # noqa: E402


def test_every_test_file_is_in_exactly_one_shard():
    for n in (1, 7, 20):
        dealt = [f for s in shard.deal(n) for f in s]
        assert sorted(dealt) == shard.files()


def test_the_quick_files_are_a_part_of_all():
    assert 50 < len(shard.quick()) < len(shard.files()) and set(shard.quick()) <= set(shard.files())


def test_a_change_to_the_compiler_builds_it():
    import changed
    assert changed.areas(["Compiler/ocaml/lib/route.ml"]) == {"toolchain": True}
    assert changed.areas(["docs/debug.md", "qccd/api.py"]) == {"toolchain": False}


def test_the_workflow_runs_every_shard():
    text = (ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
    ks = [int(k) for k in re.search(r"shard: \[([\d, ]+)\]", text).group(1).split(",")]
    n = int(re.search(r"matrix\.shard \}\}/(\d+)", text).group(1))
    assert ks == list(range(1, n + 1))
