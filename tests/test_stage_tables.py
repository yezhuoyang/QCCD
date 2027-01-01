"""The stage tables are made on reading, and must read as the frame-by-frame copies they replaced.

A design page used to keep three copies of the whole stage for every frame (`states`,
`before`, `SLOTS`): 540 MB of a 2,016-ion page, and past what a browser gives a page at 11,000
ions.  `deriveStage` now keeps the stage every `STAGE_KEY` frames and what each frame changed,
and an entry is made when it is read.  `tests/stage_tables.mjs` walks the frames the old way
inside the page and compares every entry of every table, key order included, read in order,
shuffled and backwards.

The programmes are long enough to cross several snapshots, and between them they hold every
kind of transport frame: a rotation of a loop (`shift`) and routed moves that pass ions
through occupied traps.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from qccd import Machine  # noqa: E402
from qccd.compile.programs import build as build_program  # noqa: E402
from qccd.cost import corrected_model  # noqa: E402

HARNESS = Path(__file__).parent / "stage_tables.mjs"
NODE = shutil.which("node")
ARCH = ROOT / "arch"

pytestmark = pytest.mark.skipif(
    NODE is None, reason="node is not on PATH; the emitted page cannot be executed"
)

#: `ring144_24v` turns its loop 150 times, now one way and now the other; `cyclone_base`'s
#: odd-even sort passes trap-mates round each other hundreds of times
DEVICES = ["ring144_24v", "cyclone_base"]


def _page(tmp_path: Path, name: str) -> Path:
    m = Machine.load(ARCH / f"{name}.arch.json")
    if name == "ring144_24v":
        prog = m.program("t").fill()
        for k in range(150):
            prog = prog.rotate(+1 if k % 7 else -1)
    else:
        prog = build_program(m.arch, "oddeven")
    dest = tmp_path / f"{name}.html"
    m.render(prog, dest, model=corrected_model())
    return dest


@pytest.fixture(scope="module", params=DEVICES)
def tables(request, tmp_path_factory) -> dict:
    tmp = tmp_path_factory.mktemp("stage_tables")
    out = subprocess.run([NODE, str(HARNESS), str(_page(tmp, request.param))],
                         capture_output=True, text=True, timeout=900)
    assert out.returncode == 0, f"harness failed:\n{out.stdout}\n{out.stderr}"
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_the_programme_crosses_several_snapshots(tables):
    assert tables["frames"] > 2 * tables["key"], (
        f"{tables['page']}: {tables['frames']} frames do not cross two snapshots "
        f"(one every {tables['key']}); the test would not see a wrong one")
    assert tables["lengths"] == [tables["frames"]] * 4, tables["lengths"]
    assert tables["beyond"], "an index past the last frame must read as undefined"


def test_every_entry_is_the_frame_by_frame_copy(tables):
    for how in ("in_order", "shuffled", "backwards", "derived_again"):
        assert tables[how] == [], (
            f"{tables['page']}: read {how}, frames {tables[how]} differ from the walk")
    assert tables["final"], "the final stage differs from the walk"
    assert tables["same_object"], "one frame read twice must be one object (transit.js keys on it)"


def test_the_most_ions_a_site_holds_is_counted_in_the_same_walk(tables):
    assert tables["most"], "stageMaxOcc() differs from the count over the frames"
