"""The rules of a machine of gadgets: its floorplan (F1-F9) and a program scheduled on it (G1-G14, H1-H2).

They are text in the rule language (`floorplan.rules`, `machine.rules`), judged as every other rule
is (`qccd.ruleset`).  Importing this package gives the language the words they use: places, roads,
doors, bundles, decoder windows (`words.py`).
"""

from __future__ import annotations

from pathlib import Path

from ...ruleset import RuleSet, load
from .words import CLASSICAL_FAMILIES, machine_execution

__all__ = ["CLASSICAL_FAMILIES", "machine_execution", "rule_set"]


def rule_set(name: str) -> RuleSet:
    """`floorplan`, the rules a floorplan keeps before any program runs, or `machine`, a schedule's."""
    return load(Path(__file__).with_name(f"{name}.rules"))
