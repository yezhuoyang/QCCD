"""The reference documents (`docs/adl.md`, `tsir.md`, `rules.md`, `phys.md`) as pages of the site."""

from __future__ import annotations

import html
import re
from pathlib import Path

from .. import project
from ..repo_paths import REPO
from . import prose
from .md import Renderer, hints
from .shell import PAGE, STYLE

DOCS = REPO / "docs"
DOC_NAMES = ("adl", "tsir", "rules", "phys")
DOC_TAGS = {"adl": "machine language", "tsir": "control IR", "rules": "the rules", "phys": "physics and metal"}

DOC_BLURBS = {"adl": "One document describes a machine: its trap graph, zones, wiring and the curves of its primitives.",
              "tsir": "The eleven verbs a programme is written in, and what each one costs.",
              "rules": "All 27 rules, what each one checks, and what the verifier can honestly say about it.",
              "phys": "From the graph to electrodes: the metal a machine implies, and its design rules."}


def _doc_link(target: str) -> str:
    if re.match(r"^(https?:|#|mailto:)", target):
        return target
    path, _, frag = target.partition("#")
    frag = f"#{frag}" if frag else ""
    stem = Path(path).name[:-3] if path.endswith(".md") else None
    if stem in DOC_NAMES:
        return f"../{stem}/{frag}"
    rel = Path(path[3:]).as_posix() if path.startswith("../") else (Path("docs") / path).as_posix()
    return project.source(rel) + frag


def render_docs() -> dict[str, dict]:
    table = hints()
    out = {}
    for name in DOC_NAMES:
        r = Renderer(table, _doc_link)
        # the reference pages are the project's own engineering documents; `prose.strip`
        # takes the repository out of them, since a reader here has no such files
        from .access import without_unpublished
        body = r.render(prose.strip(without_unpublished((DOCS / f"{name}.md").read_text(encoding="utf-8")), name))
        title = re.sub(r"<[^>]+>", "", r.headings[0][2]) if r.headings else name
        toc = "".join(f'<li><a href="#{sid}">{text}</a></li>' for lvl, sid, text in r.headings if lvl == 2)
        out[name] = {"title": html.unescape(title), "body": body, "toc": toc, "headings": r.headings}
    return out


def doc_page(name: str, d: dict) -> str:
    body = (f'<p class="sub"><a href="../../learn/">Tutorial</a> &rsaquo; reference</p>'
            f'<ul class="toc">{d["toc"]}</ul>{d["body"]}')
    return PAGE.format(title=f'{html.escape(d["title"])} - QCCD studio', style=STYLE, extra_css="", body=body)
