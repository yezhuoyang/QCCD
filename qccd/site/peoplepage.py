"""Who takes part, from `people.py`."""

from __future__ import annotations

import html

from .. import project
from .md import Renderer, slug
from .people import GROUPS as PEOPLE_GROUPS, INSTITUTIONS, JOIN, PEOPLE
from .shell import PAGE, STYLE


def people_page() -> str:
    """One card per person, grouped; then the three institutions with their marks."""
    ids = [g for g, _, _ in PEOPLE_GROUPS]
    group_of = lambda p: p.get("group") if p.get("group") in ids else ids[-1]
    body = ["<h1>People</h1>"]
    for gid, gtitle, gblurb in PEOPLE_GROUPS:
        mine = [p for p in PEOPLE if group_of(p) == gid]
        if not mine:
            continue
        body.append(f'<h2 id="{gid}">{html.escape(gtitle)}</h2><p class="sub">{html.escape(gblurb)}</p><div class="folk">')
        for p in mine:
            links = "".join(f'<a href="{html.escape(u)}">{html.escape(k)}</a>' for k, u in (p.get("links") or {}).items())
            # every card has a face: the person's photo, or the blank template until there is one
            photo = (f'<img class="ph" src="../static/people/{html.escape(p["photo"])}" alt="{html.escape(p["name"])}" '
                     f'width="72" height="72" loading="lazy">' if p.get("photo") else
                     '<img class="ph" src="../static/people/blank.svg" alt="" width="72" height="72">')
            # an empty field leaves no empty box behind
            body.append(f'<div class="person" id="{slug(p["name"])}"><div class="phead">{photo}<div>'
                        f'<b>{html.escape(p["name"])}</b>'
                        + (f'<div class="role">{html.escape(p["role"])}</div>' if p.get("role") else "")
                        + (f'<div class="aff">{html.escape(p["affiliation"])}</div>' if p.get("affiliation") else "")
                        + "</div></div>"
                        + (f'<p>{html.escape(p["about"])}</p>' if p.get("about") else "")
                        + (f'<div class="links">{links}</div>' if links else "") + "</div>")
        body.append("</div>")
    body.append('<h2 id="institutions">Institutions</h2><div class="inst">')
    for i in INSTITUTIONS:
        # a logo and a link are both optional: a place with no mark on file is a text card,
        # and a funder with no page to point at is a card that is not a link
        mark = (f'<img src="../static/{i["logo"]}" alt="{html.escape(i["short"])}">'
                if i.get("logo") else "")
        inner = (f'{mark}<div><b>{html.escape(i["name"])}</b>'
                 f'<span>{html.escape(i["what"])}</span></div>')
        body.append(f'<a href="{html.escape(i["url"])}">{inner}</a>' if i.get("url")
                    else f'<div class="card">{inner}</div>')
    body.append("</div>")
    body.append(f'<p class="note">{Renderer({}, lambda t: t).inline(JOIN, hint=False)} '
                f'<a href="{project.REPOSITORY}/graphs/contributors">Contributors on GitHub &rarr;</a></p>')
    # the photo beside the name: this page's own rules, so no other page changes
    photo_css = (".person .phead{display:flex;gap:14px;align-items:center;margin:0 0 10px}"
                 ".person .ph{width:72px;height:72px;border-radius:50%;object-fit:cover;flex:none;"
                 "border:1px solid var(--line);background:#e9e7e1}"
                 ".person .phead .aff{margin-bottom:0}")
    return PAGE.format(title="People - QCCD studio", style=STYLE, extra_css=photo_css, body="\n".join(body))
