"""The two sections that play the others' pages: the debugger and Side by side."""

from __future__ import annotations

from .. import battlepage, debugpage
from ..build import PAGE, STYLE


def build(site) -> None:
    """The debugger lists every Studio page that is in the folder, whoever built it."""
    n = debugpage.write(site.out, site.put, PAGE, STYLE, debugpage.studio_pages(site.out), site.index)
    print(f"  debug        {n} programs to open, the rule language and its Python runtime")
    battlepage.write(site.out, site.put, PAGE, STYLE)
    print("  battle       side by side: two Studio pages on one clock, and the picker the boards include")
