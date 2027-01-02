"""The Studio as one page (`qccd/viz/studio.py`): what `qccd studio`, the website and the tutorial call."""
from __future__ import annotations

import shutil

import pytest

from qccd.ir import TSIR
from qccd.viz import studio
from qccd.repo_paths import MICRO_QASM
from qccd.viz.course import SHIPPED

MICRO = SHIPPED / "micro_grid9x9.cooled.tsir.json"


def test_an_empty_canvas_can_price_a_shuttle():
    """A machine without one could not run any program drawn on it."""
    arch = studio.blank("mine")
    assert arch.name == "mine" and not arch.device.nodes
    assert arch.to_json()["primitives"].get("shuttle_segment")


def test_the_empty_canvas_says_what_it_is_for(tmp_path):
    page = studio.write(tmp_path / "studio.html").read_text(encoding="utf-8")
    assert studio.CANVAS in page and "studio - design" in page


def test_a_compiled_program_brings_its_machine_and_its_circuit():
    arch, prog, source = studio.compiled(MICRO, MICRO_QASM)
    assert arch.name == "grid9x9" and len(prog)
    assert len(source["ops"]) == 7 and source["realises"]


def test_a_program_without_its_certificate_is_refused(tmp_path):
    alone = shutil.copy(MICRO, tmp_path / MICRO.name)
    with pytest.raises(FileNotFoundError, match="micro_grid9x9.qcert.json does not exist"):
        studio.compiled(alone, MICRO_QASM)
    assert studio.compiled(alone)[2] is None                    # without a circuit it needs none


def test_a_program_on_an_unknown_machine_is_refused(tmp_path):
    prog = TSIR.load(MICRO)
    prog.arch_spec = "no_such_machine"
    prog.save(tmp_path / "x.tsir.json")
    with pytest.raises(FileNotFoundError, match="names machine 'no_such_machine'"):
        studio.compiled(tmp_path / "x.tsir.json")
