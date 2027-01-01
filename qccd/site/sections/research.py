"""The research sections.  Each makes its own pages; here each is handed the site."""

from __future__ import annotations

import shutil

from .. import distributed as distributed_pages
from .. import reproduce as papers
from .. import research as research_page
from ..build import PAGE, STYLE, reproduce_enabled


def reproduce(site) -> None:
    """Each paper's schedule opens in the Studio, like a leaderboard entry, with a card that says
    whose schedule it is and which clock and rules the Studio shows."""
    if not reproduce_enabled():
        return
    site.put("reproduce/index.html", papers.page(PAGE, STYLE), 1, "reproduce")
    # one page per paper, and the method, beside the index's single table
    for rel, page, depth in papers.document_pages(PAGE, STYLE):
        site.put(rel, page, depth, "reproduce")
    tmp, runs = site.out / ".reproduce_tmp", 0
    for rel, page, card in papers.studio_pages(tmp):
        site.put(rel, page, 2, "reproduce", app=True, extra=card)
        runs += 1
    shutil.rmtree(tmp, ignore_errors=True)
    # the files a paper's page links to: its timed schedules, theirs and ours
    for rel, blob in papers.downloads():
        site.write(rel, blob)
    print(f"  reproduce    {runs} runs of published papers")


def distributed(site) -> None:
    distributed_pages.build_pages(site.out, site.put)


def gadgets(site) -> None:
    from ...gadget.site import build_section
    build_section(site.out, site.put)


def hamsim(site) -> None:
    """Two index forms, the member one with unpublished co-designs, chosen by the web server."""
    from ...hamsim.site import build_section
    made = build_section(site.out, site.put)
    print(f"  hamsim       {made['entries']} co-designs ({made['public']} published)"
          + (f", refused: {', '.join(made['refused'])}" if made["refused"] else ""))


def crypto(site) -> None:
    from ...crypto.site import build_section
    made = build_section(site.out, site.put)
    print(f"  crypto       {made['keys']} keys: {made['compiled']} attacks compiled, {made['projected']} projected, "
          f"{made['published']} published estimates")


def index(site) -> None:
    """The research sections on one page, in two forms: a visitor's names no page that is for members."""
    research_page.build_section(site.out, site.put)
