"""The Studio, the landing page, and the site's single pages: Learn, the docs, Discuss, People ..."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from ... import project
from ...repo_paths import MICRO_QASM
from ...viz import studio as studio_page
from ...viz.course import matrix_file
from ...viz.linked import files as studio_files
from ...viz.render import stage3d_files
from .. import access, agentic, cowork, discuss, leaderboard, qec_cycle, videos
from .. import history as update_history
from ..creditpage import credit_page
from ..docspage import DOC_NAMES, doc_page
from ..homepage import landing
from ..peoplepage import people_page
from ..publicationspage import publications_page
from ..tutorialpage import learn_page
from ..shell import PAGE, STYLE, favicon
from .site import STUDIO

#: the pictures, fonts and scripts the site serves as they are
STATIC = Path(__file__).resolve().parents[1] / "static"


def build(site) -> None:
    shared_files(site)
    studio(site)
    single_pages(site)
    history(site)


def shared_files(site) -> None:
    """What every page of the site links."""
    site.write("favicon.ico", favicon())
    shutil.copytree(STATIC, site.out / "static", dirs_exist_ok=True)
    for name, text in studio_files().items():
        site.write(STUDIO + name, text)
    # the 3-D stage has a folder of its own: it is for members (`../deploy/nginx-access.conf`)
    for name, text in stage3d_files().items():
        site.write("static/3d/" + name, text)


def single_pages(site) -> None:
    site.put("index.html", landing(site.tasks), 0, None)
    parts, less = site.lessons
    site.put("learn/index.html", learn_page(parts, less, site.docs, site.tasks), 1, "learn")
    site.put("design/index.html",
             PAGE.format(title="Design - QCCD studio", style=STYLE,
                         extra_css="", body='<p class="sub">Opening the studio&hellip; '
                                            '<a href="../studio.html#design">continue</a></p>')
             .replace("<title>", '<meta http-equiv="refresh" content="0; url=../studio.html#design"><title>'),
             1, "design")
    for name in DOC_NAMES:
        site.put(f"docs/{name}/index.html", doc_page(name, site.docs[name]), 2, "learn")
    # Discuss: the page, the two scripts it runs, and the copy of KaTeX that draws its equations
    site.put("discuss/index.html", discuss.page(PAGE, STYLE), 1, "discuss")
    for rel, blob in discuss.files():
        site.write(rel, blob)
    site.put("credit/index.html", credit_page(), 1, None)
    # where a person lets their own workspace submit to the leaderboard in their name
    site.put("connect/index.html", leaderboard.connect_page(PAGE, STYLE), 1, None)
    site.put("people/index.html", people_page(), 1, "people")
    # what the web server answers instead of a page that is not for this reader
    # (served at the guarded address itself, any depth deep: its links start at `/`)
    site.put("restricted/index.html", access.sign_in_page(PAGE, STYLE), None, None)
    site.put("restricted/no/index.html", access.not_shared_page(PAGE, STYLE), None, None)
    site.put("agentic/index.html", agentic.page(PAGE, STYLE), 1, "agentic")
    site.put("publications/index.html", publications_page(), 1, "publications")
    site.put("videos/index.html", PAGE.format(title="Videos - QCCD studio", style=STYLE, extra_css=videos.PAGE_CSS,
                                              body=videos.body()), 1, "videos")


def studio(site) -> None:
    """The one page Learn and Design both are, and the compiled page Part D of the course runs on."""
    path = studio_page.write(site.out / "studio.html")
    # the QEC-cycle panel rides in with the hash router: the studio itself is untouched, and the
    # panel reads the page's own priced round (qccd/site/qec_cycle.py); the Agent button is the way
    # from this page to a local co-design workspace (qccd/site/cowork.py)
    site.put("studio.html", path.read_text(encoding="utf-8"), 0, None, app=True,
             extra=qec_cycle.studio_block() + cowork.studio_block() + discuss.studio_block())
    # A lesson with `page:` set runs on a COMPILED page, and says so; it links to this one by bare
    # file name.  Built here from the shipped artifact because the browser cannot compile.
    # `Compiler/build/` is not in the repository; the copy under Compiler/examples/micro/ is the
    # same program with its provenance root blanked (course.matrix_file).
    tsir = matrix_file("micro_grid9x9.cooled.tsir.json")
    if not (tsir.exists() and MICRO_QASM.exists()):
        print(f"  companion    SKIPPED, {MICRO_QASM if tsir.exists() else tsir} is missing -- Part D will 404")
        return
    path = studio_page.write(site.out / "micro_grid9x9.html", *studio_page.compiled(tsir, MICRO_QASM))
    site.put("micro_grid9x9.html", path.read_text(encoding="utf-8"), 0, None, app=True)
    print("  companion    micro_grid9x9.html, the page Part D runs on")


def history(site) -> None:
    """Every commit's update log, newest first (qccd/history)."""
    try:
        updates = update_history.hlog.history()
    except (OSError, subprocess.CalledProcessError) as e:     # no git, or no repository: say so, build the rest
        print(f"  history      skipped: no git history here ({e})")
        return
    site.put("history/index.html", update_history.page(PAGE, STYLE, project.REPOSITORY, updates), 1, "history")
    site.write("history/updates.json", update_history.data(updates))
    print(f"  history      {len(updates)} updates, {sum(e['source'] == 'log' for e in updates)} logged in their commit")
