"""The papers the site is built on, from `publications.py`."""

from __future__ import annotations

import html

from .publications import GROUPS as PUB_GROUPS, PUBS, SOFTWARE
from .shell import PAGE, STYLE


def _pub_links(p: dict) -> str:
    out = []
    if p.get("arxiv"):
        out.append(f'<a href="https://arxiv.org/abs/{p["arxiv"]}">arXiv:{p["arxiv"]}</a>')
    if p.get("doi"):
        out.append(f'<a href="https://doi.org/{p["doi"]}">doi:{p["doi"]}</a>')
    if p.get("url"):
        out.append(f'<a href="{html.escape(p["url"])}">{html.escape(p.get("url_label", "link"))}</a>')
    return "".join(out)


def _authors(a: list[str]) -> str:
    if not a:
        return ""
    return html.escape(a[0] if len(a) == 1 else ", ".join(a[:-1]) + " and " + a[-1])


def publications_page() -> str:
    """The papers by group, each with where it enters the site; then how to cite the tool."""
    body = ["<h1>Publications</h1>",
            '<p class="sub">The publications of the project, grouped by what each one contributes, and how to '
            'cite the website itself.</p>',
            '<ul class="toc2">' + "".join(f'<li><a href="#{gid}">{html.escape(t)}</a></li>' for gid, t, _ in PUB_GROUPS
                                          if any(p.get("group") == gid for p in PUBS))
            + '<li><a href="#cite">Citing this website</a></li></ul>']
    for gid, gtitle, gblurb in PUB_GROUPS:
        mine = [p for p in PUBS if p.get("group") == gid]
        if not mine:
            continue
        body.append(f'<h2 id="{gid}">{html.escape(gtitle)}</h2><p class="sub">{html.escape(gblurb)}</p><ul class="pubs">')
        for p in mine:
            year = f' ({p["year"]})' if p.get("year") else ""
            used = f'<p class="use"><b>used for</b>{html.escape(p["used"])}</p>' if p.get("used") else ""
            body.append(f'<li class="pub" id="{p["key"]}"><p class="ti">{html.escape(p["title"])}</p>'
                        f'<p class="au">{_authors(p.get("authors", []))}</p>'
                        f'<p class="ve">{html.escape(p.get("venue", ""))}{year}{_pub_links(p)}</p>{used}</li>')
        body.append("</ul>")
    body.append('<h2 id="cite">Citing this website</h2>'
                f'<p class="sub">{html.escape(SOFTWARE["note"])}</p>'
                f'<div class="cite"><pre><code>{html.escape(SOFTWARE["bibtex"])}</code></pre></div>')
    return PAGE.format(title="Publications - QCCD studio", style=STYLE, extra_css="", body="\n".join(body))
