"""A small website for the browser tests: a few pages, written the way the whole site is
(`qccd.site.sections.site.Site`), beside the files that every page links."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path


def small_site(out: Path, index: Sequence[dict] = ()):
    """An empty site in `out`; `.put(...)` adds a page.  `index` is what its search box finds."""
    from qccd.site.sections.site import Site
    site = Site(out)
    vars(site)["index"] = list(index)        # the real one is read from every page's sources
    site.shared()
    return site
