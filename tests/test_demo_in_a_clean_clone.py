"""`python -m qccd demo` works from the repository alone: what needs a file that is not in it is
skipped with the reason, and the other pages are still written."""

import argparse

from qccd.cli import common, demo


def test_the_demo_skips_what_needs_the_third_party_file(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(common, "HTML", tmp_path / "not_here.html")
    monkeypatch.setattr(demo, "OUT", tmp_path / "out")
    rows = [r for r in demo.DEMO if r[1] == "deck" or r[0] == "stationary_chain"]
    assert {r[1] for r in rows} == {"deck", "walk"}
    monkeypatch.setattr(demo, "DEMO", rows)
    assert demo.cmd_demo(argparse.Namespace(max_frames=50)) == 0
    said = capsys.readouterr().out
    assert "skip ring144_24v/deck: not_here.html is not here" in said
    assert sorted(p.name for p in (tmp_path / "out").glob("*.html")) == [
        "index.html", "stationary_chain__walk__corrected.html"]
