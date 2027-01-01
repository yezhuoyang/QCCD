"""A website build without QCCDCert leaves out the studies that need it, and nothing else."""
import pytest

from qccd.cert.toolchain import ToolchainMissing
from qccd.site import distributed_boards as boards
from qccd.site.studies import Studies


def catalog(folder):
    raise ToolchainMissing("no QCCDCert here")


catalog.__module__ = "qccd.site.distributed_comb_eight"


def test_a_study_without_qccdcert_is_left_out_and_named():
    studies = Studies()
    assert studies.show(lambda folder: f"<p>{folder}</p>", "x") == "<p>x</p>"
    assert studies.note() == ""
    assert studies.show(catalog, "x") == ""
    assert studies.show(catalog, "x", without=("", "")) == ("", "")
    assert studies.left_out == ["comb_eight", "comb_eight"]
    assert "leaves out 2 studies" in studies.note()


def test_any_other_fault_still_stops_the_build():
    def study():
        raise ValueError("the proof differs from the published run")
    with pytest.raises(ValueError, match="differs"):
        Studies().show(study)


def design(slug, circuit, units):
    return boards.Design(**{f: None for f in boards.Design._fields}
                         | {"slug": slug, "circuit": circuit, "units": units, "values": {"ms": 1.0}})


def test_the_boards_take_a_partial_set_only_when_studies_were_left_out():
    first = boards.FIELDS[0].boards[0]
    named = [d if isinstance(d, str) else d[0] for d in first.designs]
    some = {named[0]: design(named[0], ("circuit", 0), ("chain4",))}
    with pytest.raises(ValueError, match="not built|one architecture"):
        boards.assign(some)
    taken = boards.assign(some, complete=False)
    assert list(taken) == [first.id] and [d.slug for d, _ in taken[first.id]] == [named[0]]
