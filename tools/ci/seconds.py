"""Records how long each test file took on GitHub, for `shard.py` to deal by.

    gh run download <run id> --dir junit        # the artifacts of a run of tests.yml
    python tools/ci/seconds.py junit

Writes `seconds.json` beside this file: whole seconds per file, one at the least.
"""

from __future__ import annotations

import json
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

OUT = Path(__file__).with_name("seconds.json")


def read(folder: Path) -> dict[str, int]:
    took: Counter = Counter()
    for report in folder.rglob("*.xml"):
        for case in ET.parse(report).iter("testcase"):
            # "tests.test_x" or "tests.test_x.TestClass" -> tests/test_x.py
            name = next((p for p in case.get("classname", "").split(".") if p.startswith("test_")), None)
            if name:
                took[f"tests/{name}.py"] += float(case.get("time") or 0)
    return {f: max(1, round(s)) for f, s in sorted(took.items())}


if __name__ == "__main__":
    found = read(Path(sys.argv[1]))
    if not found:
        raise SystemExit(f"no junit reports under {sys.argv[1]}")
    OUT.write_text(json.dumps(found, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(found)} files, {sum(found.values()) / 60:.0f} minutes")
