"""A command given a wrong name or value says so in one line, and does not print a traceback."""

from __future__ import annotations

import pytest

from qccd.cli import main

WRONG = {
    "reach nowhere": "no such machine 'nowhere'; have: chain,",
    "phys nowhere": "no such machine 'nowhere'",
    "gds nowhere": "no such machine 'nowhere'",
    "sweep budget nowhere scale.junction 1,2": "no such machine 'nowhere'",
    "phys chain --tech nope": "eth_junction_2201.12579",
    "sweep nope grid9x9 scale.junction 1,2": "unknown analysis 'nope'; known: budget,",
    "sweep budget grid9x9 nope 1,2": "'nope' is not a setup key of BudgetAnalysis; known: device,",
    "sweep budget grid9x9 scale.junction 0:1:0": "'0:1:0' is not a range: write lo:hi:step",
    "sweep budget grid9x9 scale.junction 1:0:0.5": "'1:0:0.5' is not a range",
    "sweep budget grid9x9 scale.junction 0:1": "'0:1' is not a range",
}


@pytest.mark.parametrize("line", WRONG)
def test_a_wrong_name_or_value_is_one_line(line):
    with pytest.raises(SystemExit) as e:
        main(line.split())
    said = str(e.value.code)
    assert WRONG[line] in said and "\n" not in said


def test_a_range_may_run_down(capsys):
    assert main("sweep budget grid9x9 scale.junction 2:1:-0.5".split()) == 0
    assert "over 3 settings" in capsys.readouterr().out


def test_a_machine_may_be_named_by_its_file(tmp_path, capsys):
    from qccd.cli.common import ARCH_DIR

    mine = tmp_path / "mine.arch.json"
    mine.write_bytes((ARCH_DIR / "chain.arch.json").read_bytes())
    assert main(["reach", str(mine)]) == 0
    assert main(["phys", str(mine)]) == 0
