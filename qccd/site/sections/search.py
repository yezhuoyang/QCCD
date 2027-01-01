"""The search index every page carries: one entry for each page, lesson, rule, keyword, paper, board ..."""

from __future__ import annotations

import html
import re

from .. import (access, agentic, battlepage, boards, certpage, debugpage, discuss, distributed_boards,
                evaluation, machinepage, progress, reproduce, videos)
from ..build import DOC_NAMES, PARTS, reproduce_enabled
from ..examples import RULES, VERBS, cards_phrase, rule_meta
from ..md import slug
from ..people import PEOPLE
from ..publications import PUBS
from ...crypto import site as crypto
from ...gadget import site as gadgets
from ...hamsim import site as hamsim
from ...ir.target_text import KEYWORD_OF


def entries(site) -> list[dict]:
    """`{t: title, d: what it is, u: address, k: kind}`, in the order the search box lists them."""
    ts, docs, phys = site.tasks, site.docs, site.physics
    _, less = site.lessons
    index: list[dict] = [{"t": label, "d": blurb, "u": u, "k": "part"} for key, label, u, blurb in PARTS]
    index += [{"t": f"Lesson {L['id']} · {L['title']}", "d": f"the tutorial, part {L['part']}",
               "u": f"studio.html#learn={L['id']}", "k": "lesson"} for L in less]
    # the tutorial's Lean parts: each live chapter is a lesson too
    index += [{"t": f"Lesson {L['id']} · {L['title']}", "d": f"the tutorial, part {p['part']}, in Lean",
               "u": L["href"].replace("../", "", 1), "k": "lesson"}
              for p in progress.lean_parts() for L in p["lessons"] if L.get("live", True)]
    for name in DOC_NAMES:
        for lvl, sid, text in docs[name]["headings"]:
            index.append({"t": html.unescape(re.sub(r"<[^>]+>", "", text)),
                          "d": f"{docs[name]['title']} · docs", "u": f"docs/{name}/#{sid}", "k": "doc"})
    index += [{"t": KEYWORD_OF[v["verb"]] + (" (one move)" if v["verb"] == "move" else ""), "d": v["what"][:90],
               "u": f"language/#{v['verb']}", "k": "syntax"} for v in VERBS]
    index += [{"t": f"{R['id']} · {rule_meta(R['id'])['statement'][:70]}", "d": cards_phrase(R),
               "u": f"rules/#{R['id']}", "k": "rule"} for R in RULES]
    index += [{"t": f"compile {r['statement']}", "d": f"{r['what']}: compiled by QCCDCert on {r['device']}",
               "u": "compilation/#gates", "k": "compiled"} for r in certpage.studio_rows()]
    index += [{"t": text, "d": "Compilation · QCCDCert", "u": f"compilation/#{hid}", "k": "page"}
              for hid, text in certpage.HEADINGS]
    index.append({"t": "Compilation", "d": "QCCDCert: from OpenQASM to verified target code; Meaning, Legality, Time",
                  "u": "compilation/", "k": "page"})
    index += distributed_boards.index_entries() + evaluation.index_entries()
    index.append({"t": "Physics background", "d": "from trapping one ion to the noise model, and how the website simulates it",
                  "u": "physics/", "k": "page"})
    index += [{"t": html.unescape(re.sub(r"<[^>]+>", "", text)), "d": "Physics background",
               "u": f"physics/#{sid}", "k": "physics"} for lvl, sid, text in phys["headings"] if lvl == 2]
    index += machinepage.index_entries()
    index.append({"t": "People", "d": "who takes part in the project", "u": "people/", "k": "page"})
    index += [{"t": p["name"], "d": " \u00b7 ".join(x for x in (p.get("role"), p.get("affiliation")) if x),
               "u": f"people/#{slug(p['name'])}", "k": "person"} for p in PEOPLE]
    index += agentic.index_entries()
    if reproduce_enabled():
        index += reproduce.index_entries()
    index += videos.index_entries()
    index.append({"t": "Publications", "d": "the papers this website is built on, and how to cite it", "u": "publications/", "k": "page"})
    index += [{"t": p["title"], "d": (p.get("venue", "") + (" \u00b7 " if p.get("venue") else "") + (p.get("used") or ""))[:110],
               "u": f"publications/#{p['key']}", "k": "paper"} for p in PUBS]
    for t in ts:
        index.append({"t": t["title"], "d": f"architecture board · {len(t['rows'])} designs", "u": f"board/{t['id']}/", "k": "task"})
        for r in t["rows"]:
            if r.get("status") == "ok" and r.get("page"):
                index.append({"t": r.get("short") or r["key"], "d": f"{t['title']} · {r.get('family', '')}",
                              "u": f"board/{t['id']}/{r['page']}", "k": "entry"})
    # the sections that name their own pages; Research's own row is one of PARTS
    for section in (boards, gadgets, hamsim, crypto, discuss, debugpage, battlepage):
        index += section.index_entries()
    # the search box is on every page, a visitor's too: it does not list what a visitor may not open
    return [e for e in index if access.guard_of(str(e.get("u", ""))) is None]
