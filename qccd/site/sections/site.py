"""One build of the website: the folder it writes, what several sections need, and `put`."""

from __future__ import annotations

import shutil
from functools import cached_property
from pathlib import Path

from ...gadget import page as viewer
from ...viz import linked
from ...viz.render import stage3d_files
from .. import boardrows, debugpage, docspage, gadgets, physicspage, shell, tutorialpage

MARKER = ".qccd-site"
#: the pictures, fonts and scripts the site serves as they are
STATIC = Path(__file__).resolve().parents[1] / "static"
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
        """The search index, made from the sources: a section can be built without the others."""
        from .search import entries
        return entries(self)

    def put(self, rel: str, page: str, depth: int | None, active: str | None, app: bool = False,
            extra: str = "") -> None:
        """Write a page with the site's bar, comment layer and footer.  `depth` is how many folders
        below the root it lies, `active` its part in the bar, `app` a Studio page, and `extra` what
        goes before `</body>`.  A design page loads the Studio from where the site serves it, once
        for all of them (`STUDIO`): a change to the Studio is a change to those files alone."""
        if app and linked.DATA_OPEN in page:
            page = linked.link(page, "__SITEROOT__" + STUDIO)
        page = shell.with_nav(page, depth, active, app=app, extra=extra)
        if app:
            page = debugpage.with_loader(page)      # its Debug button opens the debugger beside the program
        page = page.replace("__FOOTER__", shell.FOOTER).replace("__SITEROOT__", shell.site_root(depth))
        self.write(rel, page)
        self.pages += 1

    def shared(self) -> None:
        """What the pages link: the frame, the Studio, the gadget viewer, the pictures and fonts.  Every build writes
        them, one section alone too, so a page is never newer than the files it loads."""
        self.write("favicon.ico", shell.favicon())
        shutil.copytree(STATIC, self.out / "static", dirs_exist_ok=True)
        for name, text in shell.files(self.index).items():
            self.write(shell.FRAME + name, text)
        self.write(shell.FRAME + "debug.js", debugpage.loader())
        for name, text in linked.files().items():
            self.write(STUDIO + name, text)
        for name, text in viewer.files().items():
            self.write(gadgets.VIEWER + name, text)
        # the 3-D stage has a folder of its own: it is for members (`../deploy/nginx-access.conf`)
        for name, text in stage3d_files().items():
            self.write("static/3d/" + name, text)

    def write(self, rel: str | Path, data: str | bytes) -> None:
        """Write any other file of the site, as it is."""
        p = self.out / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, str):
            data = data.encode("utf-8")
        p.write_bytes(data)
