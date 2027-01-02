"""The website: `python -m qccd site` writes it as static files, section by section (`sections/`).

A section gets a `Site` and writes its pages with `site.put`, which stands each page in the site's
frame (`shell/`).  A module named for a page writes that page.  The one process behind the site is
the comment layer's API (`comments_api.py`: accounts, sessions, threads and discussions in SQLite,
standard library only), which the web server answers at `/api/`.  No page loads a script of another
site: the equations of a discussion are drawn by a copy of KaTeX the site serves itself.


    site/                  the landing: one sentence, a tile for each part
    site/studio.html       the design tool; #learn opens the course, #learn=B2 a lesson,
                           #design the blank canvas
    site/learn/            the learning path: the course, the docs, then a real design
    site/design/           -> studio.html#design
    site/board/            the five tasks; board/<task>/ is the ranking page, and the
                           entry pages sit beside it exactly as bb_studio.py wrote them
    site/discuss/          the discussions: anybody starts one, in Markdown with equations,
                           figures, pages cited and designs that play (qccd/site/discuss.py)
    site/docs/<name>/      adl, tsir, rules, phys, rendered from docs/*.md
    site/physics/          the physics background, rendered from qccd/site/physics.md
    site/people/           who takes part, from qccd/site/people.py
    site/publications/     the papers the site is built on, from qccd/site/publications.py
    site/videos/           the project's videos, from qccd/site/videos.py

A task is `tasks/<id>/task.json`; its `seed` names the directory whose `manifest.json`
holds the board's rows (`BBResults/studio`, `SmallCode/<code>`).
"""
