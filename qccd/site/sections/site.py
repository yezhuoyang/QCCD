"""One build of the website: the folder it writes, what several sections need, and `put`."""

from __future__ import annotations

import json
from functools import cached_property
from pathlib import Path

from .. import build as pages
from .. import debugpage

MARKER = ".qccd-site"


class Site:
    """What a section gets.  The content several sections show is read once, when one asks for it."""

    def __init__(self, out: Path):
        self.out = Path(out)
        self.pages = 0

    @cached_property
    def tasks(self) -> list[dict]:
        return pages.tasks()

    @cached_property
    def lessons(self) -> tuple[list[dict], list[dict]]:
        return pages.lessons()

    @cached_property
    def docs(self) -> dict[str, dict]:
        return pages.render_docs()

    @cached_property
    def physics(self) -> dict:
        return pages.render_physics()

    @cached_property
    def index(self) -> list[dict]:
        """The search index.  Every page carries it, so it is made from the sources, before any page."""
        from .search import entries
        return entries(self)

    @cached_property
    def index_json(self) -> str:
        return json.dumps(self.index, separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/")

    @cached_property
    def stage3d(self) -> str:
        """Where the two files of the 3-D stage are served, once for the whole site: every Studio
        page links them (`link_stage3d`), so any machine can be turned and no page grows by 570 KB."""
        from ...viz.render import stage3d_stamp
        return f"static/3d/{stage3d_stamp()}/"

    def put(self, rel: str, page: str, depth: int | None, active: str | None, app: bool = False,
            extra: str = "") -> None:
        """Write a page with the site's bar, comment layer and footer.  `depth` is how many folders
        below the root it lies, `active` its part in the bar, `app` a Studio page, and `extra` what
        goes before `</body>`."""
        page = pages.with_nav(page, depth, active, self.index_json, app=app, extra=extra)
        if app:
            from ...viz.render import link_stage3d
            page = link_stage3d(page, "__SITEROOT__" + self.stage3d)
            page = debugpage.with_loader(page)      # its Debug button opens the debugger beside the program
        page = page.replace("__FOOTER__", pages.FOOTER).replace("__SITEROOT__", pages.site_root(depth))
        self.write(rel, page)
        self.pages += 1

    def write(self, rel: str | Path, data: str | bytes) -> None:
        """Write any other file of the site, as it is."""
        p = self.out / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, str):
            data = data.encode("utf-8")
        p.write_bytes(data)
