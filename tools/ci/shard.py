"""Which test files belong to shard K of N: `python tools/ci/shard.py 3/6`; or `quick`, those that
take no more than three seconds each.

The files are dealt by how long they took on GitHub (`seconds.json`, written by `seconds.py`),
longest first, each to the shard with the least work so far, so the shards finish together.  A
file with no time yet counts as 20 seconds.  Every file under tests/ is in exactly one shard;
`tests/test_ci_shards.py` checks.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SECONDS = Path(__file__).with_name("seconds.json")
UNKNOWN = 20.0
QUICK = 3.0


def files() -> list[str]:
    return sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / "tests").glob("test_*.py"))


def seconds() -> dict[str, float]:
    return json.loads(SECONDS.read_text(encoding="utf-8")) if SECONDS.exists() else {}


def quick() -> list[str]:
    took = seconds()
    return [f for f in files() if took.get(f, UNKNOWN) <= QUICK]


def deal(n: int) -> list[list[str]]:
    took = seconds()
    shards: list[list[str]] = [[] for _ in range(n)]
    load = [0.0] * n
    for f in sorted(files(), key=lambda f: (-took.get(f, UNKNOWN), f)):
        k = load.index(min(load))
        shards[k].append(f)
        load[k] += took.get(f, UNKNOWN)
    return shards


def main(argv: list[str]) -> int:
    if argv == ["quick"]:
        print("\n".join(quick()))
        return 0
    k, n = (int(x) for x in argv[0].split("/"))
    if not 1 <= k <= n:
        raise SystemExit(f"shard {k} of {n} does not exist")
    print("\n".join(sorted(deal(n)[k - 1])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
