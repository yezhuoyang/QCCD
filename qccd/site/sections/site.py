"""One build of the website: the folder it writes, what several sections need, and `put`."""

from __future__ import annotations

import json
from functools import cached_property
from pathlib import Path

from ...viz import linked
from .. import boardrows, debugpage, docspage, physicspage, shell, tutorialpage

MARKER = ".qccd-site"
#: where the site serves the Studio of its design pages (`viz.linked.files`)
STUDIO = "static/studio/"


class Site:
    """What a section gets.  The content several sections show is read once, when one asks for it."""

    def __init__(self, out: Path):
        self.out = Path(out)
        self.pages = 0

    @cached_property
    def tasks(self) -> list[dict]:
        return boardrows.tasks()

    @cached_property
    def lessons(self) -> tuple[list[dict], list[dict]]:
        return tutorialpage.lessons()

    @cached_property
    def docs(self) -> dict[str, dict]:
        return docspage.render_docs()

    @cached_property
    def physics(self) -> dict:
        return physicspage.render_physics()

    @cached_property
    def index(self) -> list[dict]:
        """The search index.  Every page carries it, so it is made from the sources, before any page."""
        from .search import entries
        return entries(self)

    @cached_property
    def index_json(self) -> str:
        return json.dumps(self.index, separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/")

    def put(self, rel: str, page: str, depth: int | None, active: str | None, app: bool = False,
            extra: str = "") -> None:
        """Write a page with the site's bar, comment layer and footer.  `depth` is how many folders
        below the root it lies, `active` its part in the bar, `app` a Studio page, and `extra` what
        goes before `</body>`.  A design page loads the Studio from where the site serves it, once
        for all of them (`STUDIO`): a change to the Studio is a change to those files alone."""
        if app and linked.DATA_OPEN in page:
            page = linked.link(page, "__SITEROOT__" + STUDIO)
        page = shell.with_nav(page, depth, active, self.index_json, app=app, extra=extra)
        if app:
            page = debugpage.with_loader(page)      # its Debug button opens the debugger beside the program
        page = page.replace("__FOOTER__", shell.FOOTER).replace("__SITEROOT__", shell.site_root(depth))
        self.write(rel, page)
        self.pages += 1

    def write(self, rel: str | Path, data: str | bytes) -> None:
        """Write any other file of the site, as it is."""
        p = self.out / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, str):
            data = data.encode("utf-8")
        p.write_bytes(data)
