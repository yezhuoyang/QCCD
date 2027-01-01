"""Every test file runs in exactly one shard of the nightly run (tools/ci/shard.py)."""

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


def test_the_workflow_runs_every_shard():
    text = (ROOT / ".github" / "workflows" / "full.yml").read_text(encoding="utf-8")
    ks = [int(k) for k in re.search(r"shard: \[([\d, ]+)\]", text).group(1).split(",")]
    n = int(re.search(r"matrix\.shard \}\}/(\d+)", text).group(1))
    assert ks == list(range(1, n + 1))
