"""Goal 3, the study "Co-Designing Fault-Tolerant QCCD Quantum Memories under Realistic Noise and
Shuttling" of QEC Memory: one code at a time, every architecture (board/goal3/).

THE PAGE'S ORDER is the paper's results first, each section named for the part of the paper it holds
(`qccd/site/paper.py` REF, the same table the QEC Memory page prints): 1 the two charts and
each family's best, under the noise model picked in a panel (the full model, or the full model with one
factor switched off); 2 what a uniform noise model misses, and what each factor costs (goal3_ladder.py); 3 the error model; 4 the architectures, codes and rules; 5 reproducing
a point; 6 taking part.  Every section and sub-section has an id, so the site's "On this page" rail
lists them, and a list of the same sections stands under the title on a narrow screen.

A RATE IS COMPARED only once it rests on `COMPARE_ERRORS` logical errors (`qccd.qec.precision`):
a point short of that is preliminary, drawn with a dashed interval, and is not named its family's
best while another point of the family meets the standard.

For each fixed code (goals/goal3/README.md) two charts: time per round and logical error rate
per round, one column per architecture family.  Each family's best point by that measure is in
colour and named; every other size is grey.  The points are the reference sweep's
(goals/goal3/results: every family at every size the transport deck allows, compiled by the
family's own compiler and judged by its own rule set, minus the Lean step) and the official entries on the code's release,
fetched live from /official/v1/goals/goal3 and drawn as diamonds that open their entry page.
Under them, a table of every rule any point was judged by, family by family and entry by entry
(goals/goal3/rules.json: what each point's rules stage checked), as the Reproduce pages have.

HELIOS, COMPILED OTHER WAYS (`_routers`, the script's `routers`): after the reproduced experiments, a group
of recorded rows (goals/goal3/helios_routers.json): the campaign's Helios point of each code again, by the
campaign's router with leg storage and background cooling, by a dedicated scheduler, and by that scheduler as
validated against Helios's experiments (in this repository, judged by `helios-shift`), each beside the
campaign's own row and opening its own design page, its Debug page and its kit.  They are in no campaign: the
charts, the counts and the family bests never read them.

The page is made of the site's own parts: the "Try your own design" button for the selected code
(leaderboard.board_block), and the user's rule for these pages: one line per section, details in
fold-outs.
"""

from __future__ import annotations

import html
import json
import re
import sys
from pathlib import Path

from ..qec.precision import COMPARE_ERRORS

ROOT = Path(__file__).resolve().parents[2]
GOAL = ROOT / "goals" / "goal3"

_e = html.escape


def _families():
    """goals/goal3/families.py: the family order and each family's caveat."""
    sys.path.insert(0, str(GOAL))
    try:
        import families
        return list(families.FAMILIES), dict(families.CAVEATS)
    finally:
        sys.path.remove(str(GOAL))


def _reproduced() -> list[str]:
    """goals/goal3/families.py: the machines that stand only among the reproduced experiments."""
    sys.path.insert(0, str(GOAL))
    try:
        import families
        return list(getattr(families, "REPRODUCED", ()))
    finally:
        sys.path.remove(str(GOAL))


def _size(r: dict) -> float:
    """How large a point's machine is, in its family's own terms: cells, gate zones or traps."""
    p = r.get("params") or {}
    gen = r.get("generator")
    if gen == "grid":
        return p["a"] * p["b"]
    if gen == "wise":
        return p["h"] * p["cx"] * p["cy"]
    if gen == "cyclone":
        return p["x"]
    if gen == "ring":
        # a loop's slots (a junction-corner loop has none in its four corners) and its docks
        return 2 * p.get("width", 0) - (4 if p.get("corners") == "junction" else 0) + p.get("verticals", 0)
    if gen == "helios":
        return 8                           # the fixed floorplan's eight operation zones
    if gen == "lattice":
        return p["a"] * p["b"]
    if gen == "conveyor":
        return p["traps"] * (1 + p["loops"])       # its data traps and its loops' slots
    return 0


#: one colour a family in the noise charts (goal3_ladder.py), in the families' fixed order: a
#: categorical palette checked for colour-vision separation on this page's surface (the charts above use
#: one accent and grey; there six families must be told apart).  The seventh is the first machine that stands
#: only among the reproduced experiments (`families.REPRODUCED`): it is told from each of the six as a pair,
#: on its own, since a chart may set it beside any of them (validate_palette.js, --pairs all: worst pair
#: colour-vision separation 13.0, against the blue)
SERIES = ("#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#4a3aa7")


def codes() -> list[str]:
    """The codes of Goal 3's releases, in the page's order."""
    try:
        from ..workspace.tasks import list_boards
    except Exception:                       # the workspace package is optional for a site build
        return []
    rels = sorted((b for b in list_boards() if b.manifest.get("goal") == "goal3"), key=lambda b: b.manifest.get("order", 0))
    return [b.manifest["task"].removeprefix("goal3_").removesuffix("_mem") for b in rels]


def data() -> dict | None:
    """Every Goal 3 release with its reference points, or None when this build has none."""
    try:
        from ..workspace.tasks import list_boards
    except Exception:                       # the workspace package is optional for a site build
        return None
    rels = sorted((b for b in list_boards() if b.manifest.get("goal") == "goal3"),
                  key=lambda b: b.manifest.get("order", 0))
    if not rels:
        return None
    fams, caveats = _families()
    # every point's own studio page (goals/goal3/pages.py), served under board/goal3/p/
    pf = GOAL / "pages.json"
    pages = json.loads(pf.read_text(encoding="utf-8")) if pf.exists() else {}
    # every point's "Download and reproduce" zip (goals/goal3/bundles.py), served under board/goal3/z/
    zf = GOAL / "bundles.json"
    zips = json.loads(zf.read_text(encoding="utf-8")) if zf.exists() else {}
    from ..qec.reproduce import decoder_label
    from . import goal3_costs, goal3_ladder
    judged = _judged()
    # the same shots decoded a second way (goals/goal3/results/decoders.json), where it was tried
    tf = GOAL / "results" / "decoders.json"
    tried = json.loads(tf.read_text(encoding="utf-8")) if tf.exists() else {}
    codes = []
    sampled_under: set = set()
    for b in rels:
        task = b.manifest["task"]
        code = task.removeprefix("goal3_").removesuffix("_mem")
        spec = b.detectors() or {}
        rows: dict = {}
        f = GOAL / "results" / f"{code}.jsonl"
        for ln in f.read_text(encoding="utf-8").splitlines() if f.exists() else []:
            if ln.strip():
                r = json.loads(ln)
                rows[(r["family"], r["point"])] = r        # the last line of a point wins
        own_noise = {r["noise"] for r in rows.values() if isinstance(r.get("noise"), str)}
        sampled_under |= own_noise
        counts = {fam: {"tried": 0, "failed": 0} for fam in fams}
        pts, failed = [], []
        mine = pages.get(code, {})
        for (fam, name), r in sorted(rows.items(), key=lambda kv: _size(kv[1])):
            c = counts.setdefault(fam, {"tried": 0, "failed": 0})
            c["tried"] += 1
            u = {"u": "p/" + mine[name]["page"]} if name in mine else {}
            zz = zips.get(code, {}).get(name)
            if zz:
                u = {**u, "z": "z/" + zz["zip"], "zn": zz["name"]}
            if r.get("status") != "ok":
                c["failed"] += 1
                why = ("breaks " + ", ".join(r["rules_failed"]) + ": " if r.get("rules_failed") else "") + (r.get("why") or "")
                failed.append({"f": fam, "n": name, "why": why[:240], **u, "gs": r.get("gate_set", "ms")})
                continue
            ler = r["ler"]
            pts.append({"f": fam, "n": name, "s": _size(r), "t": round(r["T_round_ms"], 4),
                        "l": ler["per_round"], "lo": ler["per_round_lo"], "hi": ler["per_round_hi"],
                        "e": ler["errors"], "sh": ler["shots"], **u,
                        # the native gate set: the default, MS, unless the row names another
                        "gs": r.get("gate_set", "ms")})
        name, short = b.title.removeprefix("Goal 3: "), _short(b.title)
        # a release is never rewritten, and its text names the board's model; the reference sweep's is the deck's
        about = b.manifest.get("description", "").replace(
            "under qccd-noise@2, with Helios-class physics in which every number is cited",
            "under the team's Helios nominal noise model (qccd-noise@3)")
        codes.append({"task": task, "id": b.id, "code": code, "title": name, "short": short, "about": about,
                      # every point's size, for a campaign's cases (which name their point, not its parameters)
                      "sizes": {n: _size(r) for (_, n), r in rows.items()},
                      # every compiled point's own page (pages.py), so a campaign's case opens its animation
                      "pages": {n: "p/" + m["page"] for n, m in sorted(mine.items()) if m.get("page")},
                      "ions": (b.manifest.get("qec") or {}).get("n_ions"), "rounds": spec.get("rounds"),
                      # the code's logical qubits: break-even compares a rate per logical qubit (`_break_even`)
                      "k": (b.manifest.get("qec") or {}).get("logical_qubits") or 1,
                      # the model this code's archive rows were sampled under, when they name one: its own line
                      "noise": next(iter(own_noise)) if len(own_noise) == 1 else None,
                      # the decoder of every rate of this code, with its parameters (the release's budget)
                      "decoder": decoder_label(None, (b.manifest.get("qec") or {}).get("ler")),
                      "counts": counts, "points": pts, "failed": failed,
                      # the gate sets the reference points are compiled to (MS unless a row says another)
                      "gate_sets": sorted({r.get("gate_set", "ms") for r in rows.values()}) or ["ms"],
                      # the noise runs: the uniform model, the full one, and the full one less a factor (goal3_ladder.py)
                      **({"ladder": lad} if (lad := goal3_ladder.data(code, fams)) else {}),
                      # the noise runs have been made (compiled at least); every case's runs sampled here are in
                      # board/goal3/ladder/<code>.json (the noise menu fetches it): none for a code compiled only
                      "ladrun": (goal3_ladder.RESULTS / f"{code}.jsonl").exists(),
                      "ladfile": goal3_ladder.sampled(code),
                      # that file is there: for a code compiled only it holds times and no rate (the campaign's fill it)
                      "ladcases": goal3_ladder.case_file(code) is not None,
                      # every case compiled again at each shuttling speed (goal3_ladder.speed_data): the speed section
                      **({"speed": sp} if (sp := goal3_ladder.speed_data(code, spec.get("rounds"))) else {}),
                      **({"tried": {**tried["codes"][code], "gs": (rows.get((tried["codes"][code].get("family"),
                                                                         tried["codes"][code].get("point"))) or {})
                                    .get("gate_set", "ms")}} if code in tried.get("codes", {}) else {}),
                      **({"rules": _code_rules(code, b.manifest.get("rules") or "standard", judged)}
                         if judged and code in judged["codes"] else {})})
    archive_noise = next(iter(sampled_under)) if len(sampled_under) == 1 else None
    out = {"families": fams, "caveats": caveats, "codes": codes, "tried_about": tried.get("about", ""),
           "series": {f: SERIES[i % len(SERIES)]
                      for i, f in enumerate(fams + [m for m in _reproduced() if m not in fams])},
           # the noise panel: the full model and the full model with one factor off, and the campaign
           # that samples them for everyone
           "noise": goal3_ladder.menu(), "ladder_campaign": goal3_ladder.campaign_id(),
           # the campaign the noise campaign takes apart and the model its runs are under; the model the
           # board's own campaign is under.  They part when the board moves to a new noise model first
           "ladder_of": goal3_ladder.campaign_of(), "ladder_noise": goal3_ladder.ladder_noise(),
           "noise_id": goal3_ladder.graded_noise(),
           # the physics each of the two is on, with its readout and reset times: they part as the models do
           "physics": goal3_costs.durations(goal3_costs.PHYSICS_ID),
           "ladder_physics": goal3_costs.durations(goal3_ladder.ladder_physics()),
           # the model the reference sweep (the archive) was sampled under, when its rows name one
           "archive_noise": archive_noise,
           # the shuttling speeds the speed section draws, and the ladder's step at each
           "speed": goal3_ladder.speed_axis(),
           # the logical errors a rate rests on before it is compared (qccd.qec.precision)
           "compare_errors": COMPARE_ERRORS}
    # break-even: the physical two-qubit gate's error under each model a rate here may be under, read from the
    # model's own settings.  Every model this build can describe: the campaign's and the archive's, and the
    # model a reproduced experiment's case names for itself
    from ..qec.noise import MODELS
    out["breakeven"] = {n: be for n in sorted({goal3_ladder.graded_noise(), archive_noise, *MODELS} - {None})
                        if (be := _break_even(n))}
    # the reproduced experiments (campaigns of kind `reproduction`): what marks one, the group's heading (the
    # user's words, held once in goal3_tasks.EXPERIMENTS) and lead, and every point's page where one is built
    from ..official.campaigns import REPRODUCTION
    from .goal3_tasks import EXPERIMENTS
    eight = {c["code"] for c in codes}
    out["repro"] = {"kind": REPRODUCTION, "heading": EXPERIMENTS[REPRODUCTION]["name"],
                    "what": EXPERIMENTS[REPRODUCTION]["what"],
                    "id": EXPERIMENTS[REPRODUCTION]["href"].rsplit("#", 1)[-1],
                    "pages": {code: {n: "p/" + m["page"] for n, m in sorted(mine.items()) if m.get("page")}
                              for code, mine in sorted(pages.items()) if code not in eight}}
    if judged:
        out["rules"] = _rules_key(judged, {c["rules"]["board"] for c in codes if c.get("rules")})
    if (hr := _routers(codes)):
        out["routers"] = hr
    # cases of the board's campaign compiled again (campaigns of kind `revision`): what marks one
    from ..official.campaigns import REVISION
    out["revision"] = {"kind": REVISION}
    return out


#: the group "Helios, compiled ... other ways": its id in the page; its heading counts the ways of
#: goals/goal3/helios_routers.json (2026-12-27; the words are the user's to change)
ROUTERS = {"id": "helios-routers"}
_WAYS_WORD = {1: "another way", 2: "two other ways", 3: "three other ways", 4: "four other ways"}


def _family_rule_set(fam: str) -> str | None:
    """goals/goal3/families.py: the rule set a family's campaign points are judged by."""
    sys.path.insert(0, str(GOAL))
    try:
        import families
        return families.RULES.get(fam)
    finally:
        sys.path.remove(str(GOAL))


def _routers(codes: list[dict]) -> dict | None:
    """Helios compiled other ways (goals/goal3/helios_routers.json, written by goals/goal3/helios_routers.py):
    the campaign's Helios point of each code again, each of the file's `ways` a row.  RECORDED ROWS, in no
    campaign: the page draws them in a group of their own, beside the campaign's own Helios row, and counts them
    nowhere.  A row judged by another rule set than Helios's own says which (`rs`: its Debug link opens it under
    that set).  Each code carries the file's
    copy of the campaign's Helios row (`base`) and of every other family's fastest round and lowest rate
    (`others`), which the page uses until it has read the campaign itself."""
    f = GOAL / "helios_routers.json"
    if not f.exists():
        return None
    doc = json.loads(f.read_text(encoding="utf-8"))
    own = _family_rule_set("Helios")
    out = []
    for c in codes:
        code = c["code"]
        mine = {r["way"]: r for r in doc["rows"] if r["code"] == code}
        base = (doc.get("campaign_rows") or {}).get(code)
        if not (mine or base):
            continue
        rows = []
        for way in doc["ways"]:
            r = mine.get(way)
            if r is None:
                rows.append({"w": way})         # not run
                continue
            ler = r.get("ler") or {}
            rows.append({"w": way, "t": round(r["T_round_ms"], 4), "nz": r["noise"], "z": r["zip"],
                         # the row's circuit: a revision's case with this circuit is this programme (its page)
                         **({"h": r["stim_sha256"]} if r.get("stim_sha256") else {}),
                         **({"rs": r["rule_set"]} if r["rule_set"] != own else {}),
                         **({"l": ler["per_round"], "lo": ler["per_round_lo"], "hi": ler["per_round_hi"],
                             "e": ler["errors"], "sh": ler["shots"]} if ler else {}),
                         **({"u": "p/" + r["page"]} if r.get("page") else {}),
                         **({"bg": [r["background_coolings"], r["background_with_nothing_under"]]}
                            if r.get("background_coolings") is not None else {})})
        b = base or {}
        out.append({"code": code,
                    "base": {"t": round(b["T_round_ms"], 4), "l": b.get("per_round"), "lo": b.get("per_round_lo"),
                             "hi": b.get("per_round_hi"), "e": b.get("errors"), "sh": b.get("shots")} if b else {},
                    "others": {fam: {"t": (o.get("t") or {}).get("T_round_ms"), "l": (o.get("l") or {}).get("per_round")}
                               for fam, o in sorted(((doc.get("others") or {}).get(code) or {}).items())},
                    "rows": rows})
    if not out:
        return None
    n = len(doc["ways"])
    # the ways whose shards another sampler than the kit's default drew, with that sampler
    drew = {r["way"]: ((r.get("ler") or {}).get("sampler") or {}).get("name") for r in doc["rows"]}
    return {**ROUTERS, "heading": "Helios, compiled " + _WAYS_WORD.get(n, "other ways"), "n": n,
            "scalerqec": sorted(w for w, s in drew.items() if s == "scalerqec"),
            "point": doc["point"], "campaign": doc.get("campaign"), "read": doc.get("campaign_read"),
            # the campaign's own rule set for Helios, and every other set a row here is judged by
            "rules": own, "other_rules": sorted({r["rule_set"] for r in doc["rows"]} - {own}),
            # the page's own apostrophe
            "ways": {w: {"name": d["name"].replace("'", "\u2019"), "compiler": d["compiler"]}
                     for w, d in doc["ways"].items()},
            "codes": out}


def _routers_html(hr: dict | None, short: dict) -> str:
    """The group's fixed part: its heading (so the contents rail lists it), one paragraph, the table's host and
    the fold with what changed and how the rows were made.  The table is the script's (`routers`)."""
    if not hr:
        return ""
    under = []
    for c in hr["codes"]:
        for r in c["rows"]:
            if r.get("w") == "legs" and r.get("bg"):
                under.append(f"{_e(short[c['code']])}: {r['bg'][1]} of {r['bg'][0]}")
    return (
        f'<div class="g3-hrs"><h3 id="{hr["id"]}">{_e(hr["heading"])}</h3>'
        '<p class="g3-dlnote">The campaign compiles Helios with a baseline router that sends every ion back to the '
        "storage ring after each batch. Here the same circuits run on the same machine, under the same noise model, "
        f"compiled {_WAYS_WORD.get(hr['n'], 'other ways')}. These rows were recorded once, on one computer: they are "
        "in no campaign, and the counts, charts and family bests above do not include them.</p>"
        '<div id="g3-routers"></div>'
        "<details><summary>What changed, and how these rows were made</summary><ul>"
        "<li><b>Leg storage.</b> The campaign&rsquo;s router returns a finished batch to the ring through the cache "
        "before it fetches the next one. With leg storage the finished batch moves on into its leg&rsquo;s storage "
        "sites and the next batch follows it into the zones; the ions go back to the ring only when a qubit the next "
        "batch needs stands in a leg, or the legs are full.</li>"
        "<li><b>Background cooling.</b> Helios&rsquo;s operation zones may cool a batch while other ions move (rule "
        "HS5), so the next batch is brought from the ring into the cache during that cooling. Only Helios declares "
        "this: on the other five families a transport step moves every crystal together, so nothing can be sorted "
        "while a region cools.</li>"
        + ("<li><b>Where each one counts.</b> A background cooling with nothing sorted under it saves no time. "
           "Such coolings, of all background coolings: " + "; ".join(under) + ". At distance 3 nearly every ion is "
           "in every batch, so the gain is leg storage; at distance 5 it is both.</li>" if under else "") +
        "<li><b>The dedicated scheduler</b> is another compiler, written for the reproduction of Helios&rsquo;s "
        "colour-code experiment (arXiv:2610.24077) and kept with that reproduction&rsquo;s files, not in this "
        "repository. Its programmes are judged by the same rule set, and each is in its row&rsquo;s kit.</li>"
        + ("<li><b>The validated scheduler</b> is that scheduler in its later form, the one with which Helios&rsquo;s "
           "published experiments were reproduced. It is in this repository "
           "(<code>qccd/compile/helios_scheduler.py</code>). It cools sixteen ions at a time, shifts a pair one zone "
           "and gives it a short re-cool, and sends ions through the junction as a train. Its machine is the same "
           "one with the re-cool and the train step declared. The re-cool has a rule of its own (HS8), so these "
           "programmes are judged by "
           + ", ".join(f'<a href="../../rules/#set-{_e(x)}">{_e(x)}</a>' for x in hr.get("other_rules") or [])
           + ": Helios&rsquo;s rule set with that rule.</li>" if "validated" in hr["ways"] else "") +
        "<li><b>How the rows were made.</b> Every programme here holds every rule of "
        + ("its rule set" if hr.get("other_rules") else "Helios&rsquo;s rule set")
        + (f' (<a href="../../rules/#set-{_e(hr["rules"])}">{_e(hr["rules"])}</a>'
           + ("".join(f', or <a href="../../rules/#set-{_e(x)}">{_e(x)}</a>' for x in hr.get("other_rules") or []))
           + ")" if hr.get("rules") else "") +
        ", with the background cooling judged (HS5, R0); <i>Debug</i> opens it one instruction at a time. Each rate was sampled "
        "once, on one computer, with the campaign&rsquo;s own kit: the same sampler, decoder and precision "
        "standard. "
        + ("The validated scheduler&rsquo;s rows were drawn with the kit&rsquo;s other sampler, ScaLERQEC "
           "(<code>run.py --sampler scalerqec</code>), which is fast enough to count many more logical errors; "
           "Clifft on the same kits agrees with it. " if hr.get("scalerqec") else "") +
        "A campaign case is published only when two people&rsquo;s results agree; these rows have had no "
        "second person.</li>"
        "<li><b>The campaign is unchanged.</b> Its five Helios rows, the break-even counts and each family&rsquo;s "
        "best are as they were. To make these rows again: <code>python goals/goal3/helios_routers.py</code>.</li>"
        "</ul></details></div>")


#: what the page says for a rule that does not apply to a program, where the rule language's
#: own reason is written for the rule's author
_WHY = {"R7b": "no machine declares a per-zone duty-cycle budget yet, so there is nothing to check",
        "R9": "a program's own figures are not checked; every number shown is the replay's",
        "R10": "the reference sweep skips the certificate and Lean step; an entry's grade runs it",
        "R29": "a paper's clock is checked on the paper's own timed schedules; a program's durations are "
               "the replay's own"}


def _judged() -> dict | None:
    """goals/goal3/rules.json (goals/goal3/rules.py): each point judged by its family's own set."""
    f = GOAL / "rules.json"
    d = json.loads(f.read_text(encoding="utf-8")) if f.exists() else None
    return d if d and "sets" in d else None


def _why(judged: dict, rid: str) -> str:
    return _WHY.get(rid) or judged["reasons"].get(rid, "not checked").split(": ", 1)[-1]


def _code_rules(code: str, board: str, judged: dict) -> dict:
    """One code's table of rules: each family, a submission of the reference sweep, with its own
    rule set, and what its sizes made of each rule of that set.  A cell is "ok", ["bad", sizes],
    ["part", why] or ["skip", why]; a rule missing from a family is not one of its rules."""
    from ..ruleset import rule_order
    fams, ids = {}, set()
    for fam, d in judged["codes"][code].items():
        own = judged["sets"][d["set"]]["ids"]
        pts = d["points"]
        ids |= set(own)
        cells: dict = {}
        for rid in own:
            bad = sorted((p for p, v in pts.items() if rid in v.get("fails", {})),
                         key=lambda p: [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", p)])
            skip = sum(1 for v in pts.values() if rid in v.get("skip", ()))
            if bad:
                cells[rid] = ["bad", bad]
            elif skip == len(pts):
                cells[rid] = ["skip", _why(judged, rid)]
            elif skip:
                cells[rid] = ["part", f"checked on {len(pts) - skip} of {len(pts)} sizes; on the others "
                                      + _why(judged, rid)]
            else:
                cells[rid] = "ok"
        fams[fam] = {"set": d["set"], "n": len(pts), "cells": cells}
    # a set's order changes from run to run; the page must not
    return {"board": board, "ids": sorted(ids, key=rule_order), "fams": fams}


def _rules_key(judged: dict, boards: set) -> dict:
    """What the page needs to place a submitted entry's rules beside the families': every rule's
    title and order, each set's title and rules (the board's too: an entry that declares no set is
    judged by it), and the rules no program can be judged by, with why."""
    from ..ruleset import catalogue, load, rule_order
    cat = sorted(catalogue().rules, key=lambda r: rule_order(r.id))
    sets = {n: {"title": s["title"], "ids": s["ids"]} for n, s in judged["sets"].items()}
    for n in sorted(boards - set(sets)):
        rs = load(n)
        sets[n] = {"title": rs.title, "ids": rs.ids}
    # a rule that applies to none of the reference sweep's programs applies to no entry's either,
    # except R10, which an entry's certificate and Lean stages decide
    seen = [(sets[d["set"]]["ids"], v) for c in judged["codes"].values() for d in c.values()
            for v in d["points"].values()]
    never = sorted({r for _, v in seen for r in v.get("skip", ())
                    if all(r in w.get("skip", ()) for own, w in seen if r in own)} - {"R10"}, key=rule_order)
    return {"titles": {r.id: r.title for r in cat}, "order": [r.id for r in cat],
            "sets": dict(sorted(sets.items())), "never": {r: _why(judged, r) for r in never}}


def _break_even(noise_id: str) -> dict | None:
    """The line a design must be under to be beyond break-even, for one noise model: the error of the
    model's own physical two-qubit gate, its depolarizing error (`r_2q`, an average infidelity) plus its
    leakage (`leak_2q`).  Both are read from the model's settings, so another model moves the line with
    it; None for a model that states no two-qubit error."""
    try:
        from ..qec.noise import describe
        st = describe(noise_id)["settings"]
    except Exception:                       # a model this build cannot describe draws no line
        return None
    r, leak = st.get("r_2q"), st.get("leak_2q") or 0.0
    if not isinstance(r, (int, float)) or r <= 0:
        return None
    return {"noise": noise_id, "p": r + leak, "r_2q": r, "leak_2q": leak}


def _sci(v: float) -> str:
    """7.79e-4 as the page's prose writes a rate: 7.8 x 10^-4, in HTML."""
    m, e = f"{v:.1e}".split("e")
    return f"{m}&nbsp;&times;&nbsp;10<sup>{'&minus;' if int(e) < 0 else ''}{abs(int(e))}</sup>"


def _short(title: str) -> str:
    t = title.removeprefix("Goal 3: ")
    d = t.rsplit("distance ", 1)[-1]
    kind = {"surface": "Surface", "colour": "Colour", "bicycle": "BB", "hypergraph": "HGP"}
    return next((v for k, v in kind.items() if k in t), t.split(",")[0]) + f" d={d}"


CSS = """
.g3-tabs{display:flex;flex-wrap:wrap;gap:6px;margin:14px 0 10px;padding:0;list-style:none}
.g3-tabs button{font:600 13.5px/1 var(--sans);padding:8px 12px;border:1px solid var(--line);border-radius:999px;
 background:var(--paper);color:var(--ink2);cursor:pointer}
.g3-tabs button[aria-selected=true]{background:var(--accent);border-color:var(--accent);color:#fff}
.g3-tabs button:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.g3-code{margin:0 0 6px;color:var(--ink2);font:14px/1.5 var(--sans)}
.g3-panels{display:grid;grid-template-columns:1fr;gap:14px}
.g3-panel{background:var(--paper);border:1px solid var(--line);border-radius:10px;padding:10px 10px 4px;position:relative}
.g3-panel h3{font:600 13.5px/1.3 var(--sans);color:var(--head);margin:2px 4px 4px}
.g3-panel svg{display:block;width:100%;height:auto;overflow:visible}
.g3-panel .ax{stroke:#c3c2b7;stroke-width:1}
.g3-panel .gr{stroke:var(--grid);stroke-width:1}
.g3-panel text{font:11px var(--sans);fill:var(--ink2)}
.g3-panel text.lab{fill:var(--ink);font-size:11px;paint-order:stroke;stroke:#fff;stroke-width:3px;stroke-linejoin:round}
.g3-panel text.fam{fill:var(--ink);font-weight:600;font-size:11.5px}
.g3-panel .pt{cursor:default}
.g3-panel .pt.go{cursor:pointer}
.g3-panel .pt.go:focus{outline:none}
.g3-panel .pt.go:focus .hit{stroke:var(--accent);stroke-width:2}
.g3-panel .hit{fill:transparent}
.g3-key{display:flex;flex-wrap:wrap;gap:6px 18px;margin:8px 2px 0;font:12.5px/1.4 var(--sans);color:var(--ink2)}
.g3-panel .be-sh{fill:#15141a;opacity:.05}
.g3-panel .be-ln{stroke:#15141a;stroke-width:1.5}
.g3-panel text.be-lb{fill:var(--ink);font-weight:600;paint-order:stroke;stroke:#fff;stroke-width:3px;stroke-linejoin:round}
.g3 table.g3-bem th,.g3 table.g3-bem td{text-align:center;white-space:nowrap}
.g3 table.g3-bem th:first-child,.g3 table.g3-bem td:first-child{text-align:left}
.g3 table.g3-bem td{font-variant-numeric:tabular-nums}
.g3 table.g3-bem a{text-decoration:none;font-weight:600}
.g3 details[hidden]{display:none}
.g3-key[hidden]{display:none}
.g3 td small.iv.be{white-space:nowrap}
.g3-key .be-sh{fill:#15141a;opacity:.09}
.g3-key .be-ln{stroke:#15141a;stroke-width:1.5}
.g3-panel .be-l2,.g3-key .be-l2{stroke-dasharray:5 3}
.g3-repro{margin-top:26px}
.g3-repro[hidden]{display:none}
.g3-repro .g3-panel text.lbl{fill:var(--ink)}
.g3 table.g3-rep td{vertical-align:top}
.g3 table.g3-rep th,.g3 table.g3-rep td{padding-left:6px;padding-right:6px}
.g3 table.g3-rep td small.src{display:block;color:var(--ink2);font-size:12px;margin-top:3px;white-space:normal;max-width:170px}
.g3 table.g3-rep td:first-child{max-width:150px}
.g3 table.g3-rep td small.hb{color:var(--ink);font-weight:600}
.g3 .g3-st.recorded{background:#fff;color:#55544e;border-color:#b9b7ae;border-style:dashed}
.g3-repro details{margin:6px 0}
.g3-hrs{margin-top:26px}
.g3-hrs details{margin:6px 0}
.g3 table.g3-hr td{vertical-align:top}
.g3 table.g3-hr tr.first td{border-top:1px solid var(--line)}
.g3 table.g3-hr td small.iv{display:block}
.g3 table.g3-hr td.none{color:var(--ink2)}
.g3 table.g3-hr td.acts a{margin-right:10px;white-space:nowrap}
.g3-besum{margin:0 0 10px;color:var(--ink2);font:14px/1.5 var(--sans)}
.g3-besum b{color:var(--ink)}
.g3-key svg{vertical-align:-2px;margin-right:5px}
.g3-panel .ln{fill:none;stroke-width:2;stroke-linejoin:round;stroke-linecap:round}
.g3-panel .mk{stroke:var(--paper);stroke-width:2}
.g3-panel .xh{stroke:#8f8e88;stroke-width:1;display:none}
.g3-tip .row{display:flex;align-items:center;gap:6px;white-space:nowrap}
.g3-tip .row i{display:inline-block;width:10px;height:10px;border-radius:50%;flex:none}
.g3-tip .row b{display:inline;font-size:12.5px;margin-left:auto;padding-left:10px}
.g3-tip{position:fixed;z-index:50;pointer-events:none;background:var(--paper);border:1px solid var(--line);
 border-radius:8px;box-shadow:0 6px 18px rgba(20,20,30,.12);padding:8px 10px;font:12.5px/1.45 var(--sans);
 color:var(--ink);max-width:300px;display:none}
.g3-tip b{display:block;font-size:13px}
.g3-tip .m{color:var(--ink2)}
.g3 details{margin:12px 0 0;font:14px/1.55 var(--sans);color:var(--ink2)}
.g3 details summary{cursor:pointer;color:var(--accent);font-weight:600}
.g3 table{width:100%;border-collapse:collapse;margin:8px 0;font:13px/1.4 var(--sans)}
.g3 th{text-align:left;font-size:11px;letter-spacing:.06em;text-transform:uppercase;color:var(--ink2);padding:4px 8px;
 border-bottom:1px solid var(--line)}
.g3 td{padding:5px 8px;border-bottom:1px solid var(--grid);color:var(--ink)}
.g3 td.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.g3 .tw{overflow-x:auto}
.g3 .lbx{margin-top:14px}
.g3 table.g3r th.c,.g3 table.g3r td.c{text-align:center;white-space:nowrap}
.g3 table.g3r th.c{text-transform:none;letter-spacing:0;font-size:12.5px;color:var(--ink)}
.g3 table.g3r th small{display:block;text-transform:none;letter-spacing:0;font-weight:400}
.g3 table.g3r th.c small{white-space:normal;min-width:64px;max-width:110px;margin:0 auto}
.g3 table.g3r td:first-child{min-width:190px}
.g3 table.g3r td small{display:block;color:var(--ink2)}
.g3 table.g3r td a{text-decoration:none}
.g3 table.g3r span[title]{cursor:help}
.g3 table.g3-costs td{vertical-align:top}
.g3 table.g3-costs td:first-child{white-space:nowrap;font-weight:600}
.g3 table.g3-costs td b{font-weight:600}
.g3r-ok{color:#1b7f3b;font-weight:600}.g3r-bad{color:#b42318;font-weight:600}.g3r-part{color:#8a5300;font-weight:600}
.g3r-skip,.g3r-no{color:#8a8985}.g3r-skip{font-size:20px;font-weight:700;line-height:1}
.g3 p.g3r-why{margin:4px 0;font-size:13px}
.g3 a.g3-dl{display:inline-flex;align-items:center;gap:6px;font:600 12.5px/1 var(--sans);padding:7px 11px;
 border-radius:999px;background:var(--accent);color:#fff;text-decoration:none;white-space:nowrap}
.g3 a.g3-dl:hover{filter:brightness(1.1)}
.g3 a.g3-dl:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.g3 a.g3-dl svg{flex:none}
.g3 td.dl{white-space:nowrap}
.g3 td{vertical-align:top}
.g3 .g3-dlnote{margin:2px 0 8px;font:13px/1.5 var(--sans);color:var(--ink2)}
.g3-tasks{font:15px/1.5 var(--sans);color:var(--ink2);margin:0 0 14px}
.g3-tasks a{font-weight:600}
.g3 .g3-camp{margin:0 0 8px;font:13.5px/1.5 var(--sans);color:var(--ink)}
.g3-kick{font:700 11px/1 var(--sans);letter-spacing:.1em;text-transform:uppercase;color:#a8611a;margin:0 0 10px}
.g3-kick a{color:inherit;text-decoration:none}.g3-kick a:hover{text-decoration:underline}
.g3-rq{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin:4px 0 14px}
.g3-rq a{display:block;border:1px solid var(--line);border-left:3px solid var(--accent);border-radius:10px;background:var(--card,#fbfaf7);
 padding:11px 14px;text-decoration:none;color:var(--ink);font:14.5px/1.5 var(--sans)}
.g3-rq a:hover{border-color:var(--accent)}
.g3-rq b{display:block;font:700 10.5px/1 var(--sans);letter-spacing:.09em;text-transform:uppercase;color:var(--accent);margin-bottom:5px}
.g3-rq span{display:block;margin-top:6px;font-weight:600;font-size:13px;color:var(--accent)}
.g3-chips{display:flex;gap:8px;flex-wrap:wrap;margin:0 0 14px;font:13px/1.3 var(--sans)}
.g3-chips span{border:1px solid var(--line);border-radius:12px;padding:3px 10px;color:var(--ink2);background:#fff}
.g3-chips b{color:var(--ink)}
main>ol.g3-toc{display:block;columns:2;column-gap:28px;margin:0 0 16px;padding:10px 14px 10px 34px;list-style:decimal;
 border:1px solid var(--line);border-radius:10px;background:var(--card,#fbfaf7);font:14px/1.7 var(--sans);max-width:none}
main>ol.g3-toc small{color:var(--ink3,#8a8892);margin-left:6px;white-space:nowrap}
@media (min-width:1160px){main>ol.g3-toc{display:none}}
.g3 h2{font-size:24px;margin:40px 0 6px;padding-top:18px;border-top:1px solid var(--line);line-height:1.25}
.g3 h2[data-n]::before{content:attr(data-n);display:inline-block;min-width:26px;height:26px;text-align:center;border-radius:50%;
 background:var(--accent);color:#fff;font:700 13.5px/26px var(--sans);margin-right:10px;vertical-align:3px}
.g3 p.g3-ref{font:600 11.5px/1.4 var(--sans);letter-spacing:.04em;color:#a8611a;margin:0 0 8px 36px}
.g3 h3[id]{font-size:17.5px;margin:24px 0 6px}
.g3 h2[id],.g3 h3[id],.g3 details[id]{scroll-margin-top:122px}
.g3 p.g3-lead{font:15px/1.55 var(--sans);color:var(--ink2);margin:0 0 10px;max-width:80ch}
.g3 section[hidden]{display:none}
@media (min-width:900px){.g3-tabs{position:sticky;top:40px;z-index:30;background:var(--paper);padding:8px 0;margin:8px 0 6px;
 border-bottom:1px solid var(--line)}}
.g3p{border:1px solid var(--line);border-radius:10px;background:var(--card,#fbfaf7);padding:12px 14px;margin:12px 0 16px;
 font:13.5px/1.45 var(--sans);color:var(--ink)}
.g3p[hidden]{display:none}
.g3p-h{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 10px;margin:0 0 8px}
.g3p-h b{font:700 26px/1 var(--sans);color:var(--head);font-variant-numeric:tabular-nums}
.g3p-h a{margin-left:auto;font-weight:600;white-space:nowrap}
.g3p-bar{display:flex;height:12px;border-radius:6px;background:var(--line);overflow:hidden}
.g3p-bar i{display:block;flex:none;height:100%;min-width:4px;border-radius:6px;background:var(--accent)}
.g3p-bar i:not(:last-child){border-top-right-radius:0;border-bottom-right-radius:0}
.g3p-bar i.w{min-width:0;border-radius:0 6px 6px 0;opacity:.38}
.g3p-w{margin-top:-2px}
.g3p-w b{font-size:19px;color:var(--accent);opacity:.75}
.g3p-row{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:3px 12px;align-items:baseline;margin:10px 0 0;font-size:13px}
.g3p-row .n{font-variant-numeric:tabular-nums;white-space:nowrap;color:var(--ink2)}
.g3p-row .g3p-bar{grid-column:1/-1;height:6px}
.g3p-note{margin:10px 0 0;color:var(--ink2);font-size:12.5px}
.g3-nz{border:1px solid var(--line);border-radius:10px;background:var(--card,#fbfaf7);padding:12px 14px 10px;margin:0 0 12px;
 font:13.5px/1.45 var(--sans);color:var(--ink)}
.g3-nz[hidden]{display:none}
.g3-nz-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px}
.g3-nz fieldset{border:1px solid var(--line);border-radius:8px;background:#fff;margin:0;padding:6px 10px 8px;min-width:0}
.g3-nz legend{font:700 10.5px/1 var(--sans);letter-spacing:.08em;text-transform:uppercase;color:var(--ink2);padding:0 4px}
.g3-nz fieldset.tr{background:#faf7ef}
.g3-nz fieldset label{display:flex;gap:7px;align-items:flex-start;padding:3px 4px;margin:0 -4px;border-radius:6px;cursor:pointer}
.g3-nz fieldset label:hover{background:var(--soft,#eaf0fa)}
.g3-nz fieldset input{margin:2px 0 0;flex:none;width:15px;height:15px;accent-color:var(--accent)}
.g3-nz fieldset label:has(input:checked),.g3-nz .g3-nz-one:has(input[name=g3-nz-p]:checked){background:var(--soft,#eaf0fa)}
.g3-nz fieldset label:has(input:checked){font-weight:600}
.g3-nz .g3-nz-one{border:1px solid var(--line);border-radius:8px;background:#fff;padding:8px 10px}
.g3-nz label.g3-nz-one,.g3-nz .g3-nz-one>label{display:flex;gap:8px;align-items:flex-start;cursor:pointer}
.g3-nz .g3-nz-one:has(input[name=g3-nz-p]:checked){border-color:var(--accent)}
.g3-nz .g3-nz-one input[name=g3-nz-p]{margin:2px 0 0;flex:none;width:15px;height:15px;accent-color:var(--accent)}
.g3-nz .g3-nz-one b{font-weight:600}
.g3-nz .g3-nz-one small{display:block;color:var(--ink2);font-weight:400;font-size:12.5px}
.g3-nz label.g3-nz-one.tr{background:#faf7ef;margin-top:10px}
.g3-nz-two{display:grid;grid-template-columns:1fr 1fr;gap:10px;align-items:start}
.g3-nz-chips{display:flex;flex-wrap:wrap;gap:5px;margin:7px 0 0 23px}
.g3-nz-chips label{border:1px solid var(--line);border-radius:999px;padding:3px 10px 3px 7px;background:#fff;cursor:pointer;
 font-size:12.5px;color:var(--ink2)}
.g3-nz-chips input{margin:0 5px 0 0;vertical-align:-1.5px;accent-color:var(--accent)}
.g3-nz-one:has(input[name=g3-nz-p]:checked) .g3-nz-chips label:has(input:checked){border-color:var(--accent);color:var(--ink);font-weight:600}
.g3-nz fieldset.re{margin-top:10px}
.g3-nz-sub{margin:11px 0 6px;font-weight:600}
.g3-nz-say{margin:0 0 9px;color:var(--ink2)}
.g3-nz input:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.g3-nz-now{margin:10px 0 0;padding:8px 10px;border-radius:8px;background:var(--soft,#eaf0fa);color:var(--ink)}
.g3-nz-now b{font-weight:600}
.g3-nz-now small{display:block;color:var(--ink2);margin-top:3px;font-size:12.5px}
.g3 p.g3-std{margin:10px 2px 0;font:13.5px/1.5 var(--sans);color:var(--ink)}
.g3 p.g3-std b{font-weight:600}
.g3 td small.g3-pre{display:block;color:#8a5300;font-size:12px;white-space:normal}
.g3 table.g3-fac td:first-child{white-space:nowrap;font-weight:600}
.g3 table.g3-fac td.g{color:var(--ink2);white-space:nowrap}
@media (max-width:900px){.g3-nz-grid{grid-template-columns:1fr 1fr}.g3-nz-two{grid-template-columns:1fr}.g3-rq{grid-template-columns:1fr}main>ol.g3-toc{columns:1}}
@media (max-width:520px){.g3-nz-grid{grid-template-columns:1fr}}
.g3 .g3-camp label{white-space:nowrap;color:var(--ink2);cursor:pointer;margin-left:6px}
.g3 .g3-camp label[hidden]{display:none}
.g3 .g3-camp select{font:13px var(--sans);padding:3px 6px;border:1px solid var(--line);border-radius:8px;max-width:300px}
.g3 .g3-st{display:inline-block;font:600 12px/1 var(--sans);padding:4px 8px;border-radius:999px;white-space:nowrap;border:1px solid}
.g3 .g3-st.finished{background:#e9f6ee;color:#17693a;border-color:#bfe0cb}
.g3 .g3-st.unfinished{background:#eef1f6;color:#3a465c;border-color:#d3dae6}
.g3 .g3-st.disputed{background:#fff3e0;color:#8a4b00;border-color:#f0cf9c}
.g3 td.st small{display:block;color:var(--ink2);font-size:12px;margin-top:4px}
.g3 td small.iv{display:block;color:var(--ink2);font-size:12px;white-space:normal}
.g3 a.g3-dl.g3-dl2{white-space:normal;max-width:128px;line-height:1.25}
.g3 td small.g3-warn{display:block;color:#8a5300;font-size:11.5px;margin-top:4px;white-space:normal;max-width:180px}
.g3-key>span[hidden]{display:none}
.g3-key>span>span{margin-right:14px}
.g3-pdot{display:inline-block;width:9px;height:9px;border-radius:50%;margin:0 0 1px 4px;vertical-align:middle}
.g3-plegend{display:flex;flex-wrap:wrap;gap:4px 16px;margin:2px 0 8px;font:13px/1.5 var(--sans);color:var(--ink2)}
.g3-plegend[hidden]{display:none}
.g3-plegend .g3-pdot{margin:0 6px 1px 0}
"""

SCRIPT = r"""
(function(){
  var D = __DATA__, API = '/official/v1';
  var ACC = '#1f5bb5', GREY = '#8f8e88';
  var root = document.getElementById('g3'), tabs = document.getElementById('g3-tabs');
  var tip = document.createElement('div'); tip.className = 'g3-tip'; document.body.appendChild(tip);
  var live = {}, cur = 0;
  // the newest Goal 3 campaign (docs/goal3-tasks.md), when the server has one: its pooled rates
  // replace the reference sweep's, which stays as the archive (ARCH)
  var C = window.QCCD_G3C, CAMP = null, ARCH = false, RED = '#b42318';
  var WORD = {finished: 'Finished', unfinished: 'Unfinished', disputed: 'Disputed'};
  function camp(){ return !!CAMP && !ARCH; }
  // which variant the charts draw (docs/goal3-tasks.md, Variants): 'ref', each case's reference
  // (MS with the case's own decoder), or one variant's vid (the same on every case)
  var VSEL = 'ref';
  // the noise menu (goal3_ladder.py): the realism every rate and ranking is under.  'full' is the graded model;
  // any other is one of the noise runs, from every case's file (board/goal3/ladder/<code>.json, sampled on
  // one computer) or, beside a campaign, from the noise campaign everyone samples (its index maps a case's run
  // to the case that samples it; 'base' where the run IS the case's own circuit, whose rate is the campaign's)
  var NSEL = 'full', LADF = {}, LADX = null, LADR = null, LADC = D.ladder_campaign;
  // the campaign the noise campaign takes apart (D.ladder_of, its index's `of`).  It is the board's own until
  // the board's campaign moves to another noise model: then it is the earlier one, closed, and the noise runs
  // and the speed runs stand beside ITS cases (their own model's full run), not beside the board's.
  // LADB: null not asked for yet, false asked for, else that campaign as take() keeps one
  var LADOF = D.ladder_of || null, LADB = null;
  // the campaign that samples a noise run's case: the noise campaign, or the one that added it
  function ladCid(id){ var x = (LADX && LADX.extra) || {}, k = Object.keys(x).filter(function(c){ return x[c].indexOf(id) >= 0; }); return k[0] || LADC; }
  function ladApart(){ return !!(LADOF && CAMP && LADOF !== CAMP.id); }
  function ladBase(){ return ladApart() ? (LADB || null) : CAMP; }
  // A revision compiles cases of the board's campaign again (`revise`), and those programs have noise runs of
  // their own: the cases of the revision's noise campaign, which the index names (`revised`: the revision ->
  // {campaign, codes}; ladder_campaign.py build --revises).  LADV: that noise campaign -> its pooled rates.
  // ladRev: a revised case's own runs in a gate set (MS unless said), once that index and those rates are read:
  // its part of the index (`ix`) and the rates (`R`).  Until then, and in a gate set the revision's noise campaign
  // was not made in, a revised case's noise runs are those of the case it revises (`ladKase`), so a run with a
  // factor off always stands beside the full run of the same program.
  var LADV = {}, LADOWN = {};
  function ladRev(code, n, gs){
    if (!CAMP || ladApart() || !LADX || !LADX.revised) return null;
    var k = (CAMP.by[code] || []).filter(function(x){ return x.point === n; })[0];
    var V = k && k._was ? LADX.revised[k._m.id] : null;
    var P = V && ((V.codes || {})[code] || {}).points, R = V && LADV[V.campaign];
    return P && P[n] && P[n][gs || 'ms'] && R ? {id: k._m.id, camp: V.campaign, ix: P[n], R: R.rates || {}} : null;
  }
  // the case the noise runs at a point take apart, in a gate set: the base campaign's, a revised one as ladRev says
  function ladKase(code, n, gs){
    var M = ladBase(), k = M && (M.by[code] || []).filter(function(x){ return x.point === n; })[0];
    return k && k._was && !ladRev(code, n, gs) ? k._was : k || null;
  }
  // a noise run's kit: beside this page (the noise campaign's own), or the official server's (a revision's)
  function ladKit(V, id, g){
    if (!id) return null;
    if (!V) return 'kits/ladder/' + id + '/' + g + '.zip';
    var p = String(id).split('/');
    return API + '/campaigns/' + encodeURIComponent(V.camp) + '/kits/' + encodeURIComponent(p[0]) + '/' +
      encodeURIComponent(p.slice(1).join('/')) + '.zip?gate_set=' + encodeURIComponent(g);
  }
  // the times and the heat of a revised case's runs (goal3_ladder.data, case_file and speed_data: `rev`) stand in
  // the place of the campaign's own wherever ladRev answers, and the campaign's own come back where it does not:
  // the panels' case of a family, every case's file, and the speeds
  function ladRevise(){
    function swap(tag, o, key, v){ var id = tag + '|' + key; if (!(id in LADOWN)) LADOWN[id] = o[key]; o[key] = v || LADOWN[id]; }
    // `at(key, the campaign's own entry)`: the entry's [point, gate set]
    function each(code, tag, rev, o, at){
      var keys = {};
      Object.keys(rev || {}).forEach(function(rid){ Object.keys(rev[rid]).forEach(function(k){ keys[k] = 1; }); });
      Object.keys(keys).forEach(function(k){ if (!o[k]) return;
        var w = at(k, LADOWN[tag + '|' + k] || o[k]), V = ladRev(code, w[0], w[1]);
        swap(tag, o, k, V && rev[V.id] ? rev[V.id][k] : null); });
    }
    D.codes.forEach(function(c){
      var F = LADF[c.code];
      if (c.ladder && c.ladder.rev) each(c.code, c.code + '|fams', c.ladder.rev, c.ladder.fams, function(k, x){ return [x.n, x.gs]; });
      if (c.speed && c.speed.rev) each(c.code, c.code + '|speed', c.speed.rev, c.speed.pts, function(k){ return [k, 'ms']; });
      if (F && F.rev) each(c.code, c.code + '|file', F.rev, F.cases, function(k){ return k.split('|'); });
    });
  }
  // the noise panel (goal3_ladder.menu), one choice NP: the full model ('full'); uniform noise ('uniform', NU
  // says which probability); the full model with one factor off ('-<factor>'; '-transport': all of shuttling),
  // in no order; or the case compiled again without heat (the run's key).  The panel offers these and nothing
  // else, so every choice has runs.
  var NZ = D.noise || {off: [], factors: [], uniform: [], recompile: [], speed: [], groups: []};
  var NP = 'full', NU = (NZ.uniform[0] || [''])[0];
  function nLabel(k){ var out = k;
    [NZ.full, NZ.shuttling].concat(NZ.off || []).forEach(function(m){ if (m && m.k === k) out = m.lab; });
    NZ.uniform.concat(NZ.recompile).forEach(function(x){ if (x[0] === k) out = x[1]; });
    (NZ.speed || []).forEach(function(x){ if (x[0] === k) out = 'The full model, the rails at ' + x[1] + ' (compiled again)'; });
    return out; }
  function nSync(){ NSEL = NP === 'uniform' ? NU : NP; }
  // the logical errors a rate rests on before it is compared with another (qccd.qec.precision)
  var STD = D.compare_errors || 400;
  function firm(p){ return p.e != null && p.e >= STD; }
  function prec(p){ return p.e > 0 ? 1.96 / Math.sqrt(p.e) : null; }
  function precTxt(p){ var v = prec(p); return v == null ? '' : '±' + Math.round(100 * v) + '% of the rate, ' + Number(p.e).toLocaleString() + ' logical errors'; }
  function nLogical(k){ return /^uniform_|^circuit_helios$/.test(k); }
  // a rate per round over `from` rounds as one over `to` (the ladder's rows count both memories' rounds, 2d; the
  // page and every campaign count d): the same shots' failure rate, compounded over the other count
  function reRound(r, from, to){
    if (!r || !from || !to || from === to) return r;
    var f = function(v){ return v == null ? v : 1 - Math.pow(1 - (1 - Math.pow(1 - v, from)), 1 / to); };
    var q = r.slice(); q[0] = f(r[0]); q[1] = f(r[1]); q[2] = f(r[2]); return q; }
  function ladJSON(u){ return fetch(u, {headers: {'Accept': 'application/json'}}).then(function(r){ if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); }); }
  // what the menu needs for this code, each fetched once; the page is drawn again when it comes
  function ladLoad(c){
    var need = [];
    if (c.ladfile && LADF[c.code] === undefined) { LADF[c.code] = null;
      need.push(ladJSON('ladder/' + c.code + '.json').then(function(j){ LADF[c.code] = j; }, function(){ LADF[c.code] = false; })); }
    // the noise campaign's index and rates: for a noise run picked here, or for the speed section once it is in view
    if ((NSEL !== 'full' || SPWANT) && LADC && CAMP && LADX === null) { LADX = false;
      var rates = function(cid){ return C.getJSON(API + '/campaigns/' + encodeURIComponent(cid) + '/rates').then(null, function(){ return null; }); };
      // runs added after the noise campaign was published are cases of campaigns of their own (the index's `extra`):
      // their rates stand beside its own, so the page reads one study
      need.push(Promise.all([rates(LADC), ladJSON('ladder/campaign.json').then(function(j){ LADX = j;
        // a revision's noise campaign: its rates stand apart (LADV), its cases having the ids of the runs they stand in for
        var rv = Object.keys(j.revised || {}).map(function(rid){ var cid = j.revised[rid].campaign;
          return rates(cid).then(function(x){ if (x && x.rates) LADV[cid] = x; }); });
        return Promise.all([Promise.all(Object.keys(j.extra || {}).map(rates)), Promise.all(rv)]).then(function(g){ return g[0]; });
      }, function(){ return []; })]).then(function(got){
          if (!got[0]) return;
          got[1].forEach(function(x){ Object.keys((x && x.rates) || {}).forEach(function(id){ got[0].rates[id] = x.rates[id]; }); });
          LADR = got[0]; })); }
    if ((NSEL !== 'full' || SPWANT) && LADC && ladApart() && LADB === null) { LADB = false;
      need.push(C.load(API, LADOF).then(function(m){ if (!m || !(m.cases || []).length) return;
        m.by = {}; m.cases.forEach(function(k){ var code = k.code || String(k.id).split('/')[0]; (m.by[code] = m.by[code] || []).push(k); });
        LADB = m; }, function(){})); }
    if (need.length) Promise.all(need).then(function(){ draw(cur); });
  }
  // the points under a noise run: the campaign's cases with the noise campaign's pooled rates, or (the
  // archive) every case's run as one computer sampled it, MS as the reference sweep is
  function noisePts(c){
    var F = LADF[c.code];
    if (camp()) {
      var X = LADX && LADX.codes && LADX.codes[c.code], R = LADR && LADR.rates;
      // a speed's run: its own compile, so its own time per round (the speed section's data), MS only
      ladRevise();
      var sj = spdJ(NSEL), sp = sj >= 0 && c.speed ? c.speed.pts : null;
      var B = ladBase(); if (!B) return [];                     // the base campaign is still being read
      return campPts(c, B, false, true).map(function(p){
        // a revised case drawn here has its own runs (campPts draws it only where ladRev answers)
        var gs = p.gs || 'ms', V = p.rv && !nLogical(NSEL) ? ladRev(c.code, p.n, gs) : null, Rp = V ? V.R : R;
        var id = !X ? null : nLogical(NSEL) ? X.uniform[NSEL] : (((V ? V.ix : (X.points || {})[p.n]) || {})[gs] || {})[NSEL];
        if (id === 'base') return p;
        var q = {}; for (var k in p) q[k] = p[k];
        if (sj >= 0) q.t = sp && gs === 'ms' && sp[p.n] ? sp[p.n].T[sj] : null;
        var r = id && Rp && Rp[id] && Rp[id][nLogical(NSEL) ? 'ms' : gs];
        // nobody has sampled this run in the noise campaign yet: the same circuit's rate as one computer
        // sampled it (the archive's file, or the speed section's), marked as that
        var a = (!r || !r[0]) && F && !F.pooled && F.cases[p.n + '|' + gs] ? reRound(F.cases[p.n + '|' + gs].r[NSEL], F.rounds, c.rounds) : null;
        if (!a && (!r || !r[0]) && sp && gs === 'ms' && sp[p.n]) a = sp[p.n].r[sj];
        if (a) { q.l = a[3] > 0 ? a[0] : null; q.lo = a[1]; q.hi = a[2]; q.e = a[3]; q.sh = a[4]; q.cs = null; q.one = true;
          q.tk = null; q.z = ladKit(V, id, nLogical(NSEL) ? 'ms' : gs); return q; }
        q.l = r && r[0] ? r[2] : null; q.lo = r ? r[3] : null; q.hi = r ? r[4] : null;
        q.e = r && r[0] ? r[1] : null; q.sh = r ? r[0] : null;
        q.cs = {state: r ? r[6] : 'unfinished', who: r ? r[5] : [], shots: r ? r[0] : 0, errors: r ? r[1] : 0, target: p.cs.target};
        q.cid = V ? V.camp : ladCid(id); q.tk = 'tasks/?campaign=' + encodeURIComponent(q.cid) + '#' + (id || '');
        q.z = ladKit(V, id, nLogical(NSEL) ? 'ms' : gs);
        q.dec = p.dec; q.vref = p.vref;
        return q;
      });
    }
    var out = [], sj = spdJ(NSEL);
    if (sj >= 0) {                        // a speed's run, as one computer sampled it, in the speed section's data
      Object.keys((c.speed || {}).pts || {}).forEach(function(n){
        var P = c.speed.pts[n], r = P.r[sj], sz = (c.sizes || {})[n];
        out.push({f: P.f, n: n, s: sz != null ? sz : 0, t: P.T[sj], l: r && r[3] > 0 ? r[0] : null, lo: r ? r[1] : null,
                  hi: r ? r[2] : null, e: r ? r[3] : null, sh: r ? r[4] : null, u: (c.pages || {})[n] || null, ref: true, gs: 'ms',
                  lad: true, why: (P.x || {})[String(sj)]});
      });
      return out;
    }
    if (!F || F.pooled) return [];
    Object.keys(F.cases).forEach(function(key){
      var k = key.split('|'), x = F.cases[key], r = reRound(x.r[NSEL], F.rounds, c.rounds);
      if (k[1] !== 'ms') return;
      var sz = (c.sizes || {})[k[0]];
      out.push({f: x.f, n: k[0], s: sz != null ? sz : 0, t: x.T, l: r && r[3] > 0 ? r[0] : null, lo: r ? r[1] : null,
                hi: r ? r[2] : null, e: r ? r[3] : null, sh: r ? r[4] : null, u: (c.pages || {})[k[0]] || null, ref: true, gs: 'ms',
                lad: true, why: x.x[NSEL]});
    });
    return out;
  }
  function gsOf(k, g){ if (k.gate_sets) return k.gate_sets[g] || null; return g === 'ms' ? {stim_sha256: k.stim_sha256, kit: k.kit} : null; }
  function variantOf(k){ var vs = C.variants(k);
    return VSEL === 'ref' ? vs[0] : vs.filter(function(v){ return v.key === VSEL; })[0] || null; }
  // `ref`: each case's reference variant, whatever the Show selector says (the reproduced experiments).
  // `old`: the cases the noise runs take apart: a revised case as the campaign has it, until its revision's own
  // noise runs are read (ladRev)
  function campPts(c, M, ref, old){
    var out = [], B = M || CAMP;
    (B.by[c.code] || []).forEach(function(k){
      if (old && k._was && !ladRev(c.code, k.point, ((ref ? C.variants(k)[0] : variantOf(k)) || {}).gate_set)) k = k._was;
      var v = ref ? C.variants(k)[0] : variantOf(k);
      // a revised case (`revise`) nobody ran in this variant: the case it revises is drawn
      if (!v && k._was) { k = k._was; v = variantOf(k); }
      if (!v) return;                                                  // a case nobody ran in this variant
      // a case another open campaign adds to the board's (`merge`) or revises (`revise`) keeps that campaign:
      // its task link and its kit
      var M = k._m || B, own = M === CAMP, tasks = own ? 'tasks/#' : 'tasks/?campaign=' + encodeURIComponent(M.id) + '#';
      var s = v.st, sz = (c.sizes || {})[k.point], g = gsOf(k, v.gate_set) || gsOf(k, 'ms');
      // a revised case's own page: the recorded row with its circuit (`hrRowOf`); the board's page is the old programme's
      var rr = k._was ? hrRowOf(c.code, k) : null, pg = k._was ? (rr && rr.u) || null : (c.pages || {})[k.point] || null;
      out.push({f: k.family || 'Other', n: k.point || k.id, s: sz != null ? sz : (k.ions || 0), t: k.T_round_ms,
                // a click opens the point's animation (the user, 2026-12-02); the case's task is its Submit link
                l: s.pr, lo: s.lo, hi: s.hi, e: s.shots ? s.errors : null, sh: s.shots,
                u: pg || tasks + k.id, tk: tasks + k.id, cid: own ? null : M.id,
                // compiled again: the revision it is of, in its own words, and the case it stands in for
                rv: k._was ? {id: M.id, what: M.what || '', of: M.of, way: rr ? rr.w : null} : null,
                // the board's own kits are beside this page; another campaign's are the official server's
                z: v.zip ? C.served(API, v.zip) : own ? g.kit.url : API + '/campaigns/' + encodeURIComponent(M.id) + '/kits/' +
                  encodeURIComponent(k.code || String(k.id).split('/')[0]) + '/' + encodeURIComponent(k.point) + '.zip?gate_set=' + encodeURIComponent(v.gate_set || 'ms'),
                zn: '', ref: true, cs: s, gs: v.gate_set, dec: C.decLabel(v.decoder, false), custom: !C.shipped(v.decoder.name),
                decset: v.decoder.config && Object.keys(v.decoder.config).length ? C.canon(v.decoder.config) : '',
                // the noise model the case's circuit is under: its own where it names one (a reproduction's
                // may), its experiment's, else its campaign's; and which published value it stands beside
                nz: k.noise || ((M.codes || {})[c.code] || {}).noise || (M.model || {}).noise || null, lb: k.label || '',
                vref: v.reference});
    });
    return out;
  }
  // a point's gate set, and for a campaign's point its decoder: what the number is of
  function gsDec(p){ return gsLabel(p.gs) + (p.dec ? ' · ' + p.dec : ''); }
  // the variants present on this code, for the Show selector
  function variantChoices(c){
    var seen = {}, out = [], refs = {};
    (CAMP.by[c.code] || []).forEach(function(k){
      C.variants(k).forEach(function(v){
        if (v.reference) { refs[C.decName(v.decoder)] = 1; return; }
        if (v.old) return;                                         // another version of the reference decoder: not counted
        if (!seen[v.key]) { seen[v.key] = 1; out.push([v.key, GATE_SETS[v.gate_set] ? GATE_SETS[v.gate_set].name + ' · ' + C.decLabel(v.decoder) : v.key]); }
      });
    });
    var rn = Object.keys(refs);
    return [['ref', 'MS · ' + (rn.length === 1 ? rn[0] : 'each case’s own decoder') + ' (reference)']].concat(out);
  }
  // every point's native gate set, in qccd.ir.gate_sets.labels()' words: "MS (R, VZ, MS)"
  var GATE_SETS = __GATE_SETS__;
  function gsLabel(g){ var x = GATE_SETS[g || 'ms']; return x ? x.label : String(g); }
  function gsSet(sets){ return (sets || ['ms']).map(function(g){ var x = GATE_SETS[g] || {name: g, pulses: ''};
    return 'the ' + x.name + ' gate set (' + x.pulses + ')'; }).join(' and '); }
  function E(tag, attrs, text){ var e = document.createElementNS('http://www.w3.org/2000/svg', tag);
    for (var k in attrs) e.setAttribute(k, attrs[k]); if (text != null) e.textContent = text; return e; }
  function H(tag, cls, text){ var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  function sci(v){ if (!(v > 0)) return '0'; var e = Math.floor(Math.log10(v)), m = v / Math.pow(10, e);
    return m.toFixed(2) + '×10' + sup(e); }
  function sup(n){ var s = '⁰¹²³⁴⁵⁶⁷⁸⁹'; return String(n).replace('-', '⁻').replace(/\d/g, function(d){ return s[+d]; }); }
  function ms(v){ return v >= 100 ? v.toFixed(0) : v >= 10 ? v.toFixed(1) : v.toFixed(2); }
  // the designs under the full model: the campaign's cases, or the archive's points
  function fullPts(c){
    return camp() ? campPts(c) : c.points.map(function(p){ return {f: p.f, n: p.n, s: p.s, t: p.t, l: p.l, lo: p.lo, hi: p.hi,
      e: p.e, sh: p.sh, u: p.u, z: p.z, zn: p.zn, ref: true}; }); }
  function pts(c){
    if (NSEL !== 'full') return noisePts(c);
    return fullPts(c).concat(live[c.id] || []); }
  // Break-even (D.breakeven, goal3._break_even): the error of the physical two-qubit gate under the model a
  // rate is under.  A design is beyond break-even when its rate per round and per logical qubit is below
  // that line with its whole 95% interval; its margin is the gate's error over its rate.
  // The model is each code's own: the model of the campaign that holds its cases (a case's own where it names
  // one, as a reproduced experiment's may), or the model the archive's rows of this code were sampled under.
  function noiseOf(c, p){
    if (p && p.nz) return p.nz;
    if (c.rep) return c.noise || null;
    if (!camp()) return c.noise || D.archive_noise;
    return (CAMP.model && CAMP.model.noise) || D.noise_id; }
  function beM(c, p){
    // a recorded row whose code has a gate error of its own under its model (`two_qubit_error`): that is its line
    if (p && p.be2) return {noise: p.nz, p: p.be2, own: true};
    var id = noiseOf(c, p); return (id && D.breakeven && D.breakeven[id]) || null; }
  // the study's eight codes stand under one model: its line, or none where they do not.  The reproduced
  // experiments are no part of this: each may be under a model of its own.
  function beAll(){ var ids = {}; D.codes.forEach(function(c){ ids[noiseOf(c) || ''] = 1; });
    return Object.keys(ids).length === 1 ? beM(D.codes[0]) : null; }
  // a block's rate per round as one logical qubit's (the code has k)
  function per1(v, k){ return v > 0 && k > 1 ? 1 - Math.pow(1 - v, 1 / k) : v; }
  // the block's rate at which a code of k logical qubits meets the line
  function beAt(c, M){ var k = c.k || 1; return k > 1 ? 1 - Math.pow(1 - M.p, k) : M.p; }
  function beOf(p, c, M){
    M = M || beM(c, p); if (!M || !(p.l > 0)) return null;
    // `p.q1`: the rate is one logical qubit's already (a recorded row's)
    var k = p.q1 ? 1 : c.k || 1, v = per1(p.l, k), hi = p.hi > 0 ? per1(p.hi, k) : null, lo = p.lo > 0 ? per1(p.lo, k) : 0;
    return {v: v, lo: lo, hi: hi, m: M.p / v, s: hi != null && hi < M.p ? 'beyond' : lo > M.p ? 'not' : 'open'}; }
  // a ratio: two or three figures, and one figure below a hundredth (0.002×, never 0.00×)
  function mx(m){ return (m >= 9.95 ? m.toFixed(0) : m >= 0.995 ? m.toFixed(1) : m >= 0.00995 || !(m > 0) ? m.toFixed(2) : m.toPrecision(1)) + '×'; }
  var BEW = {beyond: 'beyond break-even', not: 'not beyond break-even', open: 'open: its 95% interval crosses the line'};
  var BES = {beyond: 'beyond', not: 'not beyond', open: 'open'};
  var BEG = {beyond: ['g3r-ok', '✓'], not: ['g3r-bad', '✗'], open: ['g3r-part', '◐']};
  // a margin with its verdict as a glyph and a word, never by colour alone
  function beMark(b){ var sm = H('small', 'iv be'); sm.appendChild(H('span', BEG[b.s][0], BEG[b.s][1] + ' '));
    sm.appendChild(document.createTextNode(BES[b.s])); return sm; }
  function beCell(p, c){ var td = H('td', 'n'), b = p && NSEL === 'full' ? beOf(p, c) : null;
    if (!b) return td;
    td.appendChild(document.createTextNode(mx(b.m))); td.appendChild(beMark(b));
    td.title = BEW[b.s] + ': ' + sci(b.v) + ' per round and logical qubit, against the two-qubit gate’s ' + sci(beM(c, p).p);
    return td; }
  // a point's own page: a reference size's studio page here, an entry's on the official server
  function href(p){ return p.sid ? API + '/submissions/' + encodeURIComponent(p.sid) + '/page' : (p.u || null); }
  function famsOf(c, ps){ var have = {}; ps.forEach(function(p){ have[p.f] = 1; });
    // a campaign's columns are its own families; the archive's, every family the sweep tried
    return D.families.filter(function(f){ return (!camp() && c.counts[f] && c.counts[f].tried) || have[f]; })
      .concat(Object.keys(have).filter(function(f){ return D.families.indexOf(f) < 0; })); }
  // a campaign point's status, not by colour alone: a word, and its mark's shape
  function statusChip(p){ var s = H('span', 'g3-st ' + p.cs.state, (p.cs.state === 'finished' ? '✓ ' : p.cs.state === 'disputed' ? '! ' : '◔ ') + WORD[p.cs.state]);
    return s; }
  // one cell: the status, and under it the people whose results it pools
  function statusCell(p){ var td = H('td', 'st');
    if (p && p.cs) { td.appendChild(statusChip(p)); td.appendChild(C.whoEl(p.cs.who, null, 'small')); }
    // a recorded row: no claim, no pool, no status; what it is, and what it rests on
    else if (p && p.rec) { var r = p.rec; td.appendChild(H('span', 'g3-st recorded', '▫ recorded'));
      td.appendChild(H('small', null, (r.computers === 1 ? 'one computer' : r.computers + ' computers') + ', ' + Number(r.shots).toLocaleString() + ' shots a circuit'));
      td.title = 'Not a pooled campaign result: sampled once, ' + r.when + '. ' + r.estimator + ' Decoder: ' + r.decoder; }
    else if (p && p.by) td.appendChild(H('small', null, 'submitted by ' + p.by));
    return td; }

  function panel(host, c, key, title){
    var ps = pts(c), fams = famsOf(c, ps), W = 560, Hh = 330, L = 58, R = 12, T = 12, B = 64;
    var vals = [];
    ps.forEach(function(p){ vals.push(p[key]); if (key === 'l') { vals.push(p.lo > 0 ? p.lo : p.l); vals.push(p.hi); } });
    vals = vals.filter(function(v){ return v > 0; });
    // the physical two-qubit gate's error, at the rate of the whole block: the chart keeps it in view
    var BE = key === 'l' && NSEL === 'full' ? beM(c) : null, bel = BE ? beAt(c, BE) : null;
    if (BE && vals.length) vals.push(bel);
    var box = H('div', 'g3-panel'); box.appendChild(H('h3', null, title)); host.appendChild(box);
    var svg = E('svg', {viewBox: '0 0 ' + W + ' ' + Hh, role: 'img', 'aria-label': title + ', ' + c.title});
    box.appendChild(svg);
    if (!vals.length) { svg.appendChild(E('text', {x: W / 2, y: Hh / 2, 'text-anchor': 'middle'}, 'No design ran yet.')); return; }
    var lo = Math.log10(Math.min.apply(null, vals)), hi = Math.log10(Math.max.apply(null, vals));
    var pad = Math.max(0.08, (hi - lo) * 0.08); lo -= pad; hi += pad;
    function y(v){ return T + (Hh - T - B) * (1 - (Math.log10(v) - lo) / (hi - lo)); }
    var colW = (W - L - R) / fams.length, labels = [], boxes = [];
    function xc(i){ return L + colW * (i + 0.5); }
    // above the line a design is not beyond break-even: that region is shaded, under the grid and the marks
    if (BE) svg.appendChild(E('rect', {x: L, y: T, width: W - L - R, height: Math.max(0, y(bel) - T), 'class': 'be-sh'}));
    // grid + y ticks: decades, and 2 and 5 between them for time or a range under two decades
    var subs = (key === 't' || hi - lo < 2) ? [1, 2, 5] : [1];
    for (var d = Math.floor(lo); d <= Math.ceil(hi); d++) {
      subs.forEach(function(m){
        var v = m * Math.pow(10, d), lv = Math.log10(v); if (lv < lo || lv > hi) return;
        svg.appendChild(E('line', {x1: L, x2: W - R, y1: y(v), y2: y(v), 'class': 'gr'}));
        svg.appendChild(E('text', {x: L - 6, y: y(v) + 3.5, 'text-anchor': 'end'},
          key === 't' ? String(+v.toPrecision(3)) : (m === 1 ? '' : m + '×') + '10' + sup(d)));
      });
    }
    svg.appendChild(E('line', {x1: L, x2: L, y1: T, y2: Hh - B, 'class': 'ax'}));
    svg.appendChild(E('line', {x1: L, x2: W - R, y1: Hh - B, y2: Hh - B, 'class': 'ax'}));
    svg.appendChild(E('text', {x: 14, y: T + (Hh - T - B) / 2, transform: 'rotate(-90 14 ' + (T + (Hh - T - B) / 2) + ')',
      'text-anchor': 'middle'}, key === 't' ? 'ms per round' : 'logical error rate per round'));
    if (BE) { var byl = y(bel), kk = c.k || 1,
          btx = kk > 1 ? 'two-qubit gate error ' + sci(BE.p) + ' per logical qubit (' + sci(bel) + ' for all ' + kk + ')'
                         : 'physical two-qubit gate error ' + sci(BE.p),
          bwd = 5.6 * btx.length, marks = [], spots = [], spot = null;
      svg.appendChild(E('line', {x1: L, x2: W - R, y1: byl, y2: byl, 'class': 'be-ln'}));
      // its words stand along the line where the fewest points are (above it and at its right end, when
      // nothing is there), and a point's name keeps clear of them
      fams.forEach(function(f, i){
        var mine = ps.filter(function(p){ return p.f === f; }).sort(function(a, b){ return (a.s || 0) - (b.s || 0); })
              .filter(function(p){ return p[key] > 0; }), n = mine.length, span = Math.min(colW * 0.62, 18 * n);
        mine.forEach(function(p, j){ marks.push([xc(i) + (n > 1 ? -span / 2 + span * j / (n - 1) : 0), y(p[key])]); }); });
      [byl - T > 18 ? byl - 5 : null, Hh - B - byl > 18 ? byl + 13 : null].forEach(function(ty){
        if (ty == null) return;
        [W - R - 4 - bwd, L + 6, (L + W - R - bwd) / 2].forEach(function(x0){
          spots.push({x: x0, y: ty, hits: marks.filter(function(m){ return m[0] > x0 - 9 && m[0] < x0 + bwd + 9 && m[1] > ty - 18 && m[1] < ty + 9; }).length}); }); });
      spots.forEach(function(q){ if (!spot || q.hits < spot.hits) spot = q; });
      if (spot) { boxes.push([spot.x, spot.y, bwd]);
        labels.push(E('text', {x: spot.x, y: spot.y, 'class': 'be-lb'}, btx)); } }
    fams.forEach(function(f, i){
      var all = ps.filter(function(p){ return p.f === f; }).sort(function(a, b){ return (a.s || 0) - (b.s || 0); });
      // a campaign case not sampled yet has a time and no rate
      var mine = all.filter(function(p){ return p[key] > 0; });
      var cnt = c.counts[f] || {tried: 0, failed: 0}, ok = cnt.tried - cnt.failed, sub = all.filter(function(p){ return !p.ref; }).length;
      svg.appendChild(E('text', {x: xc(i), y: Hh - B + 17, 'text-anchor': 'middle', 'class': 'fam'}, f + (D.caveats[f] ? '*' : '')));
      if (camp()) {
        var cps = all.filter(function(p){ return p.cs; }), st = function(w){ return cps.filter(function(p){ return p.cs.state === w; }).length; },
            wait = cps.filter(function(p){ return !(p[key] > 0); }).length;
        svg.appendChild(E('text', {x: xc(i), y: Hh - B + 31, 'text-anchor': 'middle'}, cps.length ? st('finished') + ' of ' + cps.length + ' finished' : ''));
        svg.appendChild(E('text', {x: xc(i), y: Hh - B + 45, 'text-anchor': 'middle'},
          [st('disputed') ? st('disputed') + ' disputed' : '', wait ? wait + ' not sampled' : '', sub ? sub + ' submitted' : '']
            .filter(function(x){ return x; }).join(', ')));
      } else {
        svg.appendChild(E('text', {x: xc(i), y: Hh - B + 31, 'text-anchor': 'middle'}, cnt.tried ? ok + ' of ' + cnt.tried + ' sizes' : ''));
        svg.appendChild(E('text', {x: xc(i), y: Hh - B + 45, 'text-anchor': 'middle'},
          (cnt.failed ? cnt.failed + ' failed' : '') + (sub ? (cnt.failed ? ', ' : '') + sub + ' submitted' : '')));
      }
      if (!mine.length) return;
      // a family's lowest rate is taken among the points that meet the precision standard, where one does
      var pool = key === 'l' && mine.some(firm) ? mine.filter(firm) : mine;
      var best = pool.reduce(function(a, b){ return b[key] < a[key] ? b : a; });
      var n = mine.length, span = Math.min(colW * 0.62, 18 * n);
      mine.forEach(function(p, j){
        // a point whose results are all a marked person's (PEOPLE) takes their colour; one pooled with others', a ring of it
        var pm = p.cs ? C.markOf(p.cs.who) : null;
        var x = xc(i) + (n > 1 ? -span / 2 + span * j / (n - 1) : 0), yy = y(p[key]), on = p === best,
            col = pm && pm.all ? pm.colour : on ? ACC : GREY;
        var to = href(p), g = E('g', {'class': 'pt' + (to ? ' go' : ''), tabindex: to ? 0 : -1});
        if (to) { g.setAttribute('role', 'link'); g.setAttribute('aria-label', p.n + ', ' + p.f + (pm ? (pm.all ? ', results by ' : ', with results by ') + pm.who : '') +
          (p.cs ? ', ' + WORD[p.cs.state] + ': submit or see its submissions on the Tasks page' : ': open its page')); }
        // a preliminary rate (under the standard's logical errors): its interval dashed
        if (key === 'l' && p.hi > 0) { var bar = E('line', {x1: x, x2: x, y1: y(p.lo > 0 ? p.lo : p.l), y2: y(p.hi),
          stroke: col, 'stroke-width': on ? 2 : 1.5, 'stroke-linecap': firm(p) ? 'round' : 'butt', opacity: on ? 1 : .7});
          if (!firm(p)) { bar.setAttribute('stroke-dasharray', '3 2.5'); bar.setAttribute('class', 'pre'); }
          g.appendChild(bar); }
        var r = on ? 6 : 4.5, open_ = p.cs && p.cs.state !== 'finished';
        // a campaign case: solid when finished, hollow while it is not, a dashed ring when disputed
        if (open_) r -= 0.75;
        g.appendChild(p.ref ? E('circle', {cx: x, cy: yy, r: r, fill: open_ ? '#fff' : col, stroke: open_ ? col : '#fff', 'stroke-width': open_ ? 2.25 : 2})
          : E('path', {d: 'M' + x + ' ' + (yy - r - 1.5) + 'l' + (r + 1.5) + ' ' + (r + 1.5) + 'l' + (-r - 1.5) + ' ' + (r + 1.5) + 'l' + (-r - 1.5) + ' ' + (-r - 1.5) + 'z',
                       fill: col, stroke: '#fff', 'stroke-width': 2}));
        if (pm && !pm.all) g.appendChild(E('circle', {cx: x, cy: yy, r: r + 3, fill: 'none', stroke: pm.colour, 'stroke-width': 1.75, 'class': 'pm'}));
        if (p.cs && p.cs.state === 'disputed') g.appendChild(E('circle', {cx: x, cy: yy, r: r + (pm && !pm.all ? 6 : 4), fill: 'none', stroke: RED,
          'stroke-width': 1.5, 'stroke-dasharray': '2.5 2', 'class': 'dsp'}));
        g.appendChild(E('circle', {cx: x, cy: yy, r: 11, 'class': 'hit'}));
        g.addEventListener('mouseenter', function(ev){ show(ev, p, c); });
        g.addEventListener('mousemove', move);
        g.addEventListener('mouseleave', hide);
        g.addEventListener('focus', function(){ var b = g.getBoundingClientRect(); show({clientX: b.right, clientY: b.top}, p, c); });
        g.addEventListener('blur', hide);
        if (to) {
          var open = function(){ window.open(to, '_blank', 'noopener'); };
          g.addEventListener('click', open);
          g.addEventListener('keydown', function(ev){ if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); open(); } });
        }
        svg.appendChild(g);
        // the best point's name, to its right unless that runs off the panel
        if (on) { var room = x + 9 + 6.2 * p.n.length <= W - 2, wd = 6.2 * p.n.length,
              bx = room ? x + 9 : x - 9 - wd, by = yy + 3.5;
          // a name that would print over one already placed moves up a line (or down, at the top)
          var hits = function(v){ return boxes.some(function(b){ return bx < b[0] + b[2] + 4 && b[0] < bx + wd + 4 && Math.abs(b[1] - v) < 12; }); };
          if (hits(by)) { var free = [13, -13, 26, -26].filter(function(o){ return by + o > T + 8 && by + o < Hh - B - 2 && !hits(by + o); });
            if (free.length) by += free[0]; }
          boxes.push([bx, by, wd]);
          labels.push(E('text', {x: room ? x + 9 : x - 9, y: by, 'class': 'lab', 'text-anchor': room ? 'start' : 'end'}, p.n)); }
      });
    });
    labels.forEach(function(t){ svg.appendChild(t); });
  }
  // `full`: the point is one of the full model's, whatever the noise panel shows (the break-even chart)
  function show(ev, p, c, full){
    tip.textContent = '';
    tip.appendChild(H('b', null, p.n + (full ? ', ' + c.short : '')));
    if (NSEL !== 'full' && !full) tip.appendChild(H('div', 'm', 'Noise: ' + nLabel(NSEL)));
    if (c.rep) tip.appendChild(H('div', 'm', (p.lb ? p.lb + ' · ' : '') + 'noise model ' + (p.nz || 'not named')));
    if (p.rec) { showRec(ev, p, c); return; }
    tip.appendChild(H('div', 'm', p.f + (p.cs ? ' · ' + WORD[p.cs.state] + ', campaign ' + (p.cid || CAMP.id)
      : p.one ? ' · this noise model, sampled on one computer' : p.ref ? ' · reference compile' : ' · submitted' + (p.by ? ' by ' + p.by : ''))));
    if (p.rv) tip.appendChild(H('div', 'm', 'Compiled again (' + p.rv.id + '): ' + p.rv.what + ' It stands in for ' + p.rv.of +
      '’s point, which is kept under “' + (HR ? HR.heading : 'compiled other ways') + '”.'));
    tip.appendChild(H('div', null, ms(p.t) + ' ms per round'));
    tip.appendChild(H('div', null, p.l > 0 ? sci(p.l) + ' per round' + (p.hi ? '  (' + sci(p.lo) + ' to ' + sci(p.hi) + ')' : '') : 'No result yet'));
    var be = NSEL === 'full' || full ? beOf(p, c) : null;
    if (be) tip.appendChild(H('div', 'm', 'Break-even: ' + ((c.k || 1) > 1 ? sci(be.v) + ' per logical qubit, ' : '') + mx(be.m) +
      ' under the two-qubit gate’s ' + sci(beM(c, p).p) + ' (' + BEW[be.s] + ')'));
    if (p.e != null) tip.appendChild(H('div', 'm', p.e + ' logical errors in ' + Number(p.sh).toLocaleString() + ' shots' + (p.cs ? ', everyone’s accepted results pooled' : '')));
    if (p.e != null && p.l > 0) tip.appendChild(H('div', 'm', firm(p) ? 'Comparable: its 95% interval is within ' + Math.round(100 * prec(p)) + '% of the rate'
      : 'Preliminary: ' + p.e + ' of the ' + STD + ' logical errors a comparison needs (its interval is ±' + Math.round(100 * prec(p)) + '% of the rate)'));
    if (p.cs) {
      var T = p.cs.target;
      tip.appendChild(H('div', 'm', 'Progress: ' + p.cs.errors + (T.errors ? ' of ' + T.errors : '') + ' errors, ' + Number(p.cs.shots).toLocaleString() +
        (T.max_shots ? ' of ' + Number(T.max_shots).toLocaleString() : '') + ' shots'));
      var cl = H('div', 'm', 'Contributors: '); cl.appendChild(C.whoEl(p.cs.who));
      cl.appendChild(document.createTextNode(' (' + p.cs.who.length + ' of ' + T.min_contributors + ' needed)')); tip.appendChild(cl);
      var pm = C.markOf(p.cs.who); if (pm) tip.appendChild(H('div', 'm', pm.who + ': ' + C.person(pm.who).note));
      if (p.cs.state === 'disputed') tip.appendChild(H('div', 'm', 'Disputed: a result disagrees with the rest; the operator looks, nothing is deleted.'));
    }
    if (p.e != null && c.decoder) tip.appendChild(H('div', 'm', 'Decoded by ' + c.decoder));
    tip.appendChild(H('div', 'm', 'Gate set ' + gsLabel(p.gs) + (p.dec ? ' · decoder ' + p.dec + (p.vref ? ' (the reference)' : '') : '')));
    if (p.decset) tip.appendChild(H('div', 'm', 'Decoder settings ' + p.decset));
    if (p.cs) tip.appendChild(H('div', 'm', 'Click to open it on the Tasks page: submit a result for it, see its submissions, or claim a shard.'));
    else if (href(p)) tip.appendChild(H('div', 'm', 'Click to open its page: the ions moving, the program against the circuit, the rules and the noise.' +
      (p.z ? ' Its page, and the table below the charts, have its Download and reproduce button.' : '')));
    tip.style.display = 'block'; move(ev);
  }
  // a recorded row's card: what it is before its number, then what the number rests on
  function showRec(ev, p, c){
    var r = p.rec, be = beOf(p, c);
    tip.appendChild(H('div', 'm', p.f + ' · ' + r.schedule + ' · recorded, not a pooled campaign result'));
    if (p.t != null) tip.appendChild(H('div', null, ms(p.t) + ' ms per round'));
    tip.appendChild(H('div', null, sci(p.l) + ' per round and logical qubit  (' + sci(p.lo) + ' to ' + sci(p.hi) + ')'));
    if (be) tip.appendChild(H('div', 'm', 'Break-even: ' + mx(be.m) + ' under the two-qubit gate’s ' + sci(beM(c, p).p) +
      (p.be2 ? ', this code’s own' : '') + ' (' + BEW[be.s] + ')'));
    tip.appendChild(H('div', 'm', Number(r.shots).toLocaleString() + ' shots a circuit, ' + r.circuits + (r.circuits === 1 ? ' circuit, ' : ' circuits, ') +
      (r.computers === 1 ? 'one computer' : r.computers + ' computers') + ', ' + r.when));
    if (r.rejected != null) tip.appendChild(H('div', 'm', Math.round(100 * r.rejected) + '% of the shots rejected' +
      (r.rejected_measured != null ? ' (measured: ' + Math.round(100 * r.rejected_measured) + '%)' : '')));
    (r.notes || []).forEach(function(x){ tip.appendChild(H('div', 'm', x)); });
    tip.appendChild(H('div', 'm', 'Click to open its task: its circuits and the script that samples them.'));
    tip.style.display = 'block'; move(ev);
  }
  function move(ev){ var w = tip.offsetWidth, h = tip.offsetHeight, x = ev.clientX + 14, yy = ev.clientY + 14;
    if (x + w > innerWidth - 8) x = ev.clientX - w - 14; if (yy + h > innerHeight - 8) yy = ev.clientY - h - 14;
    tip.style.left = x + 'px'; tip.style.top = yy + 'px'; }
  function hide(){ tip.style.display = 'none'; }

  function table(host, c){
    var ps = pts(c), fams = famsOf(c, ps), tw = H('div', 'tw'), t = H('table');
    var hd = H('tr'), cm = camp();
    // the margin column stands only where the rates are under one model with a line (the full model)
    var be = NSEL === 'full' && !!beM(c);
    ['family', 'gate set', 'fastest', 'ms / round', 'lowest LER', 'LER / round (95%)'].concat(be ? ['break-even'] : [])
      .concat(cm ? ['status, contributors'] : [])
      .forEach(function(s){ hd.appendChild(H('th', null, s)); });
    t.appendChild(hd);
    fams.forEach(function(f){
      var mine = ps.filter(function(p){ return p.f === f; }), rated = mine.filter(function(p){ return p.l > 0; }), tr = H('tr');
      tr.appendChild(H('td', null, f));
      if (!mine.length) { ['', 'none ran', '', '', ''].concat(be ? [''] : []).concat(cm ? [''] : []).forEach(function(s){ tr.appendChild(H('td', null, s)); }); t.appendChild(tr); return; }
      var ft = mine.reduce(function(a, b){ return b.t < a.t ? b : a; }),
          pool = rated.some(firm) ? rated.filter(firm) : rated,
          fl = pool.length ? pool.reduce(function(a, b){ return b.l < a.l ? b : a; }) : null;
      tr.appendChild(H('td', null, ft.dec ? gsDec(fl || ft) : gsLabel(ft.gs) + (fl && fl.gs !== ft.gs ? ' · ' + gsLabel(fl.gs) : '')));
      tr.appendChild(namedDl(ft)); tr.appendChild(H('td', 'n', ms(ft.t)));
      if (fl) { tr.appendChild(namedDl(fl)); tr.appendChild(rateCell(fl)); }
      else { tr.appendChild(H('td', null, 'not sampled yet')); tr.appendChild(H('td')); }
      if (be) tr.appendChild(beCell(fl, c));
      // the status and the people behind the lowest rate (the fastest, where nothing is sampled yet)
      if (cm) tr.appendChild(statusCell(fl || ft));
      t.appendChild(tr);
    });
    tw.appendChild(t); host.appendChild(tw);
    if (c.decoder) host.appendChild(H('p', 'g3r-why', 'Every rate of this code is decoded by ' + c.decoder + '.'));
    if (be) { var bp = H('p', 'g3r-why', 'Break-even margin: the physical two-qubit gate’s error (' + sci(beM(c).p) + ') over the lowest rate' +
        ((c.k || 1) > 1 ? ' per logical qubit (this code has ' + c.k + ')' : '') + '. '), ba = H('a', null, 'What counts as beyond');
      ba.href = '#breakeven'; bp.appendChild(ba); bp.appendChild(document.createTextNode('.')); host.appendChild(bp); }
  }
  // every point with its numbers and its "Download and reproduce" zip: the circuit, the machine, the
  // hardware program, the noisy stim circuit and the scripts that sample and decode it again
  function zipLink(p){
    var a = H('a', 'g3-dl'); a.href = p.z; a.setAttribute('download', p.zn || '');
    a.title = p.rec ? ((p.rec.files || [])[0] || {}).what || ''
      : (p.cs ? 'The campaign’s kit of ' : 'A zip of ') + p.n + ': the circuit (QASM), the machine, the hardware program, the noisy stim circuit and the Python scripts that run it';
    var ic = E('svg', {width: 12, height: 12, viewBox: '0 0 12 12', 'aria-hidden': 'true'});
    ic.appendChild(E('path', {d: 'M6 1v7M2.5 5L6 8.5 9.5 5M1.5 11h9', fill: 'none', stroke: '#fff', 'stroke-width': 1.6,
      'stroke-linecap': 'round', 'stroke-linejoin': 'round'}));
    // a campaign variant's own zip (its kit, its decoder, every contributor's seeds) reproduces it; a
    // reference with no variant zip yet has its gate set's kit
    var vz = p.cs && /\/variants\//.test(p.z);
    // a campaign's tables carry one more column: its button may take two lines
    if (p.cs) a.className = 'g3-dl g3-dl2';
    if (vz) a.title = 'This variant of ' + p.n + ' (' + gsDec(p) + '): its kit, ' + (p.custom ? 'its decoder’s source, ' : '') +
      'and REPRODUCE.md with every contributor’s seeds and the command for each';
    a.appendChild(ic); a.appendChild(document.createTextNode(p.cs && !vz ? 'Download kit' : 'Download and reproduce')); return a; }
  // a rate and its interval: on one line for the archive, on two for a campaign (whose tables carry
  // one more column and must still fit the sheet)
  // under it the precision: how wide the interval is, and whether the rate may be compared yet
  // `one`: the rate of one logical qubit of the code's k, as the reproduced experiments are compared
  function rateCell(p, c, one){ var td = H('td', 'n'), k = one && !p.q1 ? (c.k || 1) : 1, l = per1(p.l, k), lo = per1(p.lo, k), hi = per1(p.hi, k);
    if (!p.cs && !p.rec) td.textContent = sci(l) + '  (' + sci(lo) + ' to ' + sci(hi) + ')';
    else { td.appendChild(document.createTextNode(sci(l))); td.appendChild(H('small', 'iv', sci(lo) + ' to ' + sci(hi))); }
    if (p.e > 0) td.appendChild(H('small', firm(p) ? 'iv' : 'g3-pre', firm(p) ? '±' + Math.round(100 * prec(p)) + '%'
      : 'preliminary: ±' + Math.round(100 * prec(p)) + '%, ' + p.e + ' of ' + STD + ' errors'));
    // in the table of every point: its break-even margin, under its rate
    var b = c && (c.rep || NSEL === 'full') ? beOf(p, c) : null;
    if (b) { var sm = beMark(b); sm.insertBefore(document.createTextNode(mx(b.m) + ' '), sm.firstChild);
      sm.title = 'Break-even margin: ' + BEW[b.s] + ', ' + sci(b.v) + ' per round and logical qubit against the two-qubit gate’s ' + sci(beM(c, p).p); td.appendChild(sm); }
    return td; }
  // the precision standard, and how many of this code's sampled points meet it
  function stdLine(c){
    var el = document.getElementById('g3-std'), ps = pts(c).filter(function(p){ return p.l > 0; }), ok = ps.filter(firm).length;
    el.textContent = '';
    el.appendChild(H('b', null, 'Precision standard: '));
    el.appendChild(document.createTextNode('a rate is compared only once it rests on at least ' + STD + ' logical errors, where its 95% interval is within '
      + Math.round(196 / Math.sqrt(STD)) + '% of the rate. ' + (ps.length ? ok + ' of ' + ps.length + ' sampled points of this code meet it' : 'No point of this code is sampled here')
      + (ps.length > ok ? '; the others are preliminary (dashed interval) and are not named a family’s best while another of its points meets the standard. ' : '. ')));
    var a = H('a', null, 'How to reach it'); a.href = '#precision'; el.appendChild(a);
    el.appendChild(document.createTextNode('.'));
  }
  // a point's name with its button under it
  function namedDl(p){ var td = named(p); if (p.z) { td.appendChild(H('br')); var a = zipLink(p); a.style.marginTop = '5px'; td.appendChild(a); } return td; }
  function zips(host, c){
    var ps = pts(c).filter(function(p){ return p.ref; }), fams = famsOf(c, ps), tw = H('div', 'tw'), t = H('table'), hd = H('tr'), cm = camp();
    ['family', 'size', 'gate set', 'ms / round', NSEL === 'full' && beM(c) ? 'LER / round (95%), break-even' : 'LER / round (95%)', 'sample'].concat(cm ? ['status, contributors'] : []).concat([''])
      .forEach(function(s){ hd.appendChild(H('th', null, s)); });
    t.appendChild(hd);
    var have = 0, all = 0;
    function line(f, p, bad){
      var tr = H('tr'), td = H('td'); all++;
      tr.appendChild(H('td', null, f)); tr.appendChild(named(p)); tr.appendChild(H('td', null, gsDec(p)));
      tr.appendChild(H('td', 'n', bad ? '' : ms(p.t)));
      tr.appendChild(bad ? H('td', 'n', 'broke a rule') : p.l > 0 ? rateCell(p, c) : H('td', 'n', 'not sampled yet'));
      var smp = H('td', 'n', bad || p.e == null ? '' : (p.cs ? p.e + ' errors' : p.e + ' in ' + Number(p.sh).toLocaleString()));
      if (p.cs && p.e != null) smp.appendChild(H('small', 'iv', 'in ' + Number(p.sh).toLocaleString() + ' shots'));
      tr.appendChild(smp);
      if (cm) tr.appendChild(statusCell(p));
      if (p.z) { td.appendChild(zipLink(p)); have++;
        if (p.custom) td.appendChild(H('small', 'g3-warn', 'contains code written by ' + (p.cs.who.join(', ') || 'its submitter') + '; read it before running')); }
      else td.textContent = 'not built yet';
      td.className = 'dl'; tr.appendChild(td); t.appendChild(tr);
    }
    fams.forEach(function(f){
      ps.filter(function(p){ return p.f === f; }).sort(function(a, b){ return (a.s || 0) - (b.s || 0); }).forEach(function(p){ line(f, p, false); });
      // the archive's sizes that broke a rule; a campaign holds only programs that keep every rule
      if (!cm) (c.failed || []).filter(function(p){ return p.f === f && p.u; }).forEach(function(p){ line(f, p, true); });
    });
    tw.appendChild(t); host.appendChild(tw);
    host.appendChild(H('p', 'g3r-why', have + ' of ' + all + ' points of this code have their files here.'));
  }
  function named(p){ var td = H('td'), to = href(p);
    if (!to) { td.textContent = p.n; return td; }
    var a = H('a', null, p.n); a.href = to; a.target = '_blank'; a.rel = 'noopener'; td.appendChild(a);
    // the row can be played side by side with another (battle/pick.js puts a "compare" control after the link)
    a.setAttribute('data-compare-page', to); a.setAttribute('data-compare-name', (p.f ? p.f + ' ' : '') + p.n);
    if (D.codes[cur]) a.setAttribute('data-compare-group', D.codes[cur].task);
    // a campaign's case: its animation above, and beside it the way to submit a result for it
    if (p.tk && p.tk !== to) { var sb = H('a', 'g3-submit', 'Submit'); sb.href = p.tk;
      sb.title = 'run this case and submit your result (the task page)'; td.appendChild(document.createTextNode(' · ')); td.appendChild(sb); }
    return td; }
  // the sizes that failed, each with its reason; one whose program broke a rule opens its page
  function failures(host, c){
    var fs = c.failed || [];
    host.parentNode.hidden = !fs.length;
    if (!fs.length) return;
    var tw = H('div', 'tw'), t = H('table'), hd = H('tr');
    ['family', 'size', 'gate set', 'why'].forEach(function(s){ hd.appendChild(H('th', null, s)); }); t.appendChild(hd);
    fs.forEach(function(p){ var tr = H('tr'); tr.appendChild(H('td', null, p.f)); tr.appendChild(named(p));
      tr.appendChild(H('td', null, gsLabel(p.gs)));
      tr.appendChild(H('td', null, p.why)); t.appendChild(tr); });
    tw.appendChild(t); host.appendChild(tw);
  }
  // each submission with its own rule set, every rule of any of them a row: one column per family
  // (a submission of the reference sweep, its sizes together, judged by the family's set) and one
  // per submitted entry, judged by the set it declared, or by the board's when it declared none
  var GLYPH = {ok: '✓', bad: '✗', part: '◐', skip: '·'};
  function entryCells(R, p){
    var K = D.rules, rr = (p.cf || {}).rules || {}, cells = {};
    function has(a, id){ return (a || []).indexOf(id) >= 0; }
    var own = ((K.sets[R.board] || {}).ids || []).filter(function(id){ return !has(rr.drops, id); });
    (rr.adds || []).forEach(function(id){ if (own.indexOf(id) < 0) own.push(id); });
    own.forEach(function(id){
      if (has(rr.replaces, id)) cells[id] = ['ok', 'its own version of this rule; it holds'];
      else if (has(rr.breaks, id)) cells[id] = ['bad', 'breaks it'];
      else if (id === 'R10') cells[id] = ['ok', 'decided by the certificate and Lean stages'];
      else if (K.never[id]) cells[id] = ['skip', K.never[id]];
      else cells[id] = ['ok', has(rr.adds, id) ? 'a rule of its own; it holds' : 'holds'];
    });
    return cells;
  }
  function setLink(n){
    var s = D.rules.sets[n], el;
    if (!s) return H('small', null, n);
    el = H('small'); var a = H('a', null, s.title); a.href = '../../rules/#set-' + n; el.appendChild(a); return el;
  }
  function rules(host, c){
    var R = c.rules;
    host.parentNode.hidden = !R;
    if (!R) return;
    var cols = D.families.concat(Object.keys(R.fams).filter(function(f){ return D.families.indexOf(f) < 0; }))
      .filter(function(f){ return R.fams[f]; }).map(function(f){
        var F = R.fams[f], gs = {};
        c.points.concat(c.failed || []).forEach(function(p){ if (p.f === f) gs[p.gs || 'ms'] = 1; });
        var gl = Object.keys(gs).length ? Object.keys(gs) : ['ms'];
        return {head: f, set: F.set, sub: F.n + (F.n === 1 ? ' size' : ' sizes') + ', gate set ' + gl.map(gsLabel).join(' · '),
                n: F.n, cells: F.cells}; });
    (live[c.id] || []).forEach(function(p){
      var rr = (p.cf || {}).rules || {};
      cols.push({head: p.n, set: rr.set || R.board, sub: 'submitted' + (p.by ? ' by ' + p.by : '')
                 + ', gate set ' + gsLabel(p.gs), to: href(p),
                 cells: entryCells(R, p)}); });
    var order = D.rules.order, ids = [], why = {}, bad = [], drawn = {};
    c.points.forEach(function(p){ drawn[p.f + '|' + p.n] = 1; });
    function at(id){ var i = order.indexOf(id); return i < 0 ? order.length : i; }
    cols.forEach(function(col){ Object.keys(col.cells).forEach(function(id){ if (ids.indexOf(id) < 0) ids.push(id); }); });
    ids.sort(function(a, b){ return at(a) - at(b) || (a < b ? -1 : 1); });
    var tw = H('div', 'tw'), t = H('table', 'g3r'), hd = H('tr');
    hd.appendChild(H('th', null, 'rule'));
    cols.forEach(function(col){
      var th = H('th', 'c');
      if (col.to) { var a = H('a', null, col.head); a.href = col.to; a.target = '_blank'; a.rel = 'noopener'; th.appendChild(a); }
      else th.appendChild(document.createTextNode(col.head));
      th.appendChild(setLink(col.set)); th.appendChild(H('small', null, col.sub)); hd.appendChild(th);
    });
    t.appendChild(hd);
    ids.forEach(function(id){
      var tr = H('tr'), td = H('td'), title = D.rules.titles[id];
      if (title) { var a = H('a'); a.href = '../../rules/#' + id; a.appendChild(H('b', null, id)); td.appendChild(a); td.appendChild(H('small', null, title)); }
      else { td.appendChild(H('b', null, id)); td.appendChild(H('small', null, 'a rule of an entry’s own')); }
      tr.appendChild(td);
      cols.forEach(function(col){
        var v = col.cells[id], cell = H('td', 'c'), s;
        if (!v) { s = H('span', 'g3r-no', '–'); s.title = 'not one of its rules'; }
        else if (v === 'ok') { s = H('span', 'g3r-ok', '✓'); s.title = 'holds on ' + (col.n === 1 ? 'its one size' : 'all ' + col.n + ' sizes'); }
        else if (v[0] === 'bad' && typeof v[1] !== 'string') {
          s = H('span', 'g3r-bad', '✗ ' + v[1].length); s.title = 'fails on ' + v[1].length + ' of ' + col.n + ' sizes: ' + v[1].join(', ');
          bad.push([id, col.head, v[1].length === col.n ? (col.n === 1 ? 'its one size' : 'all ' + col.n + ' sizes')
                                                       : v[1].length + ' of ' + col.n + ' sizes (' + v[1].join(', ') + ')',
                    v[1].filter(function(n){ return drawn[col.head + '|' + n]; }), v[1].length]); }
        else {
          s = H('span', 'g3r-' + v[0], GLYPH[v[0]]); s.title = (v[0] === 'skip' ? 'not checked: ' : '') + v[1];
          if (v[0] === 'skip' || v[0] === 'part') { var w = (v[0] === 'skip' ? 'not checked: ' : 'checked in part: ') + v[1];
            if (!why[w]) why[w] = [];
            if (why[w].indexOf(id) < 0) why[w].push(id); }
        }
        cell.appendChild(s); tr.appendChild(cell);
      });
      t.appendChild(tr);
    });
    tw.appendChild(t); host.appendChild(tw);
    bad.forEach(function(b){
      var p = H('p', 'g3r-why'), d = b[3];
      p.appendChild(H('b', null, b[0]));
      p.appendChild(document.createTextNode(' fails for ' + b[1] + ' on ' + b[2] + ', a rule of its own set.'
        + (d.length ? ' The figures above still draw ' + (d.length === b[4] ? (d.length === 1 ? 'it' : 'them') : d.join(', '))
          + ': what is drawn was decided by the sweep’s grade, which did not catch this.' : '')));
      host.appendChild(p);
    });
    Object.keys(why).forEach(function(w){
      var p = H('p', 'g3r-why'); p.appendChild(H('b', null, why[w].join(', '))); p.appendChild(document.createTextNode(' ' + w + '.'));
      host.appendChild(p);
    });
  }

__LADDER_JS__
  // Break-even, the whole study at once: every design of every code against the line, a column a code and
  // within it a place a family; the counts; and under a fold, each code's best margin on each family.
  function beSummary(){
    var sum = document.getElementById('g3-be-sum'), host = document.getElementById('g3-be-chart'),
        mat = document.getElementById('g3-be-pairs'), keyEl = document.getElementById('g3-be-key'), M = beAll();
    if (!sum) return;
    sum.textContent = ''; host.textContent = ''; mat.textContent = ''; keyEl.hidden = !M;
    document.getElementById('breakeven-pairs').hidden = !M;
    if (!M) { sum.textContent = 'The rates drawn here are not under one noise model that states its two-qubit gate’s error, so no line is drawn.'; return; }
    // the lead's numbers are the model's the rates drawn are under
    [['g3-be-p', sci(M.p)], ['g3-be-noise', M.noise], ['g3-be-r', sci(M.r_2q)], ['g3-be-leak', sci(M.leak_2q)]].forEach(function(x){
      var el = document.getElementById(x[0]); if (el) el.textContent = x[1]; });
    keyEl.textContent = '';
    D.families.forEach(function(f){ var s = H('span'), sw = E('svg', {width: 12, height: 12});
      sw.appendChild(E('circle', {cx: 6, cy: 6, r: 5, fill: (D.series || {})[f] || GREY}));
      s.appendChild(sw); s.appendChild(document.createTextNode(f)); keyEl.appendChild(s); });
    [[function(sw){ sw.appendChild(E('circle', {cx: 6, cy: 6, r: 5, fill: '#55544e'})); }, 'a family’s lowest rate'],
     [function(sw){ sw.appendChild(E('circle', {cx: 6, cy: 6, r: 3.6, fill: '#fff', stroke: '#55544e', 'stroke-width': 1.6})); }, 'its other sizes'],
     [function(sw){ sw.setAttribute('width', 18); sw.appendChild(E('rect', {x: 0, y: 0, width: 18, height: 7, 'class': 'be-sh'}));
        sw.appendChild(E('line', {x1: 0, x2: 18, y1: 7, y2: 7, 'class': 'be-ln'})); }, 'the gate’s error; shaded above it: not beyond break-even']
    ].forEach(function(x){ var s = H('span'), sw = E('svg', {width: 12, height: 12}); x[0](sw);
      s.appendChild(sw); s.appendChild(document.createTextNode(x[1])); keyEl.appendChild(s); });
    var F = D.families, rows = [], nd = 0, nb = 0, no = 0, wait = 0, pairs = {}, pb = {}, vals = [M.p];
    D.codes.forEach(function(c){
      var ps = fullPts(c), rated = ps.filter(function(p){ return p.l > 0; }), by = {};
      wait += ps.length - rated.length;
      rated.forEach(function(p){ var b = beOf(p, c, M); (by[p.f] = by[p.f] || []).push([p, b]); vals.push(b.v);
        nd++; pairs[c.code + '|' + p.f] = 1;
        if (b.s === 'beyond') { nb++; pb[c.code + '|' + p.f] = 1; } else if (b.s === 'open') no++; });
      // a family's best: its lowest rate among the points that meet the precision standard, where one does
      var best = {};
      Object.keys(by).forEach(function(f){ var pool = by[f].some(function(x){ return firm(x[0]); }) ? by[f].filter(function(x){ return firm(x[0]); }) : by[f];
        best[f] = pool.reduce(function(a, b){ return b[1].v < a[1].v ? b : a; }); });
      rows.push({c: c, by: by, best: best, n: rated.length, nb: rated.filter(function(p){ return beOf(p, c, M).s === 'beyond'; }).length});
    });
    function B(n){ return H('b', null, String(n)); }
    sum.appendChild(B(nb)); sum.appendChild(document.createTextNode(' of ')); sum.appendChild(B(nd));
    sum.appendChild(document.createTextNode(' sampled designs are beyond break-even, in '));
    sum.appendChild(B(Object.keys(pb).length)); sum.appendChild(document.createTextNode(' of ')); sum.appendChild(B(Object.keys(pairs).length));
    sum.appendChild(document.createTextNode(' pairs of a code and an architecture family' + (no ? '; ' + no + ' more are open, their interval crossing the line' : '') +
      (wait ? '; ' + wait + (wait === 1 ? ' case is' : ' cases are') + ' not sampled yet' : '') + '. Under ' + M.noise + ', ' +
      (camp() ? 'from the campaign ' + CAMP.id + ', everyone’s results pooled.' : 'from the archive, each point sampled once on one computer.')));
    if (!nd) return;
    // the chart
    var W = 740, Hh = 400, L = 56, R = 110, T = 12, Bm = 62, box = H('div', 'g3-panel'),
        svg = E('svg', {viewBox: '0 0 ' + W + ' ' + Hh, role: 'img',
          'aria-label': 'Every design of every code: its logical error rate per round and per logical qubit, against the physical two-qubit gate error'});
    box.appendChild(H('h3', null, 'Every design, against the physical two-qubit gate’s error')); box.appendChild(svg); host.appendChild(box);
    var lo = Math.log10(Math.min.apply(null, vals)), hi = Math.log10(Math.max.apply(null, vals)), pad = Math.max(0.12, (hi - lo) * 0.06);
    lo -= pad; hi += pad;
    function y(v){ return T + (Hh - T - Bm) * (1 - (Math.log10(v) - lo) / (hi - lo)); }
    var colW = (W - L - R) / rows.length, step = colW * 0.8 / F.length, yb = y(M.p);
    svg.appendChild(E('rect', {x: L, y: T, width: W - L - R, height: Math.max(0, yb - T), 'class': 'be-sh'}));
    for (var d = Math.floor(lo); d <= Math.ceil(hi); d++) { var v = Math.pow(10, d); if (d < lo || d > hi) continue;
      svg.appendChild(E('line', {x1: L, x2: W - R, y1: y(v), y2: y(v), 'class': 'gr'}));
      svg.appendChild(E('text', {x: L - 6, y: y(v) + 3.5, 'text-anchor': 'end'}, '10' + sup(d))); }
    svg.appendChild(E('line', {x1: L, x2: L, y1: T, y2: Hh - Bm, 'class': 'ax'}));
    svg.appendChild(E('line', {x1: L, x2: W - R, y1: Hh - Bm, y2: Hh - Bm, 'class': 'ax'}));
    svg.appendChild(E('text', {x: 14, y: T + (Hh - T - Bm) / 2, transform: 'rotate(-90 14 ' + (T + (Hh - T - Bm) / 2) + ')',
      'text-anchor': 'middle'}, 'logical error rate per round, per logical qubit'));
    svg.appendChild(E('line', {x1: L, x2: W - R, y1: yb, y2: yb, 'class': 'be-ln'}));
    // the line's words stand beside its right end, outside the plot
    svg.appendChild(E('text', {x: W - R + 7, y: yb - 19, 'class': 'be-lb'}, 'two-qubit gate'));
    svg.appendChild(E('text', {x: W - R + 7, y: yb - 6, 'class': 'be-lb'}, 'error ' + sci(M.p)));
    svg.appendChild(E('text', {x: W - R + 7, y: yb + 15}, '↓ beyond'));
    svg.appendChild(E('text', {x: W - R + 7, y: yb + 28}, 'break-even'));
    // under the axis, two rows a code: its designs beyond the line, and its best margin
    svg.appendChild(E('text', {x: L - 6, y: Hh - Bm + 33, 'text-anchor': 'end'}, 'beyond'));
    svg.appendChild(E('text', {x: L - 6, y: Hh - Bm + 48, 'text-anchor': 'end'}, 'best'));
    rows.forEach(function(x, i){
      var c = x.c, cx = L + colW * (i + 0.5);
      if (i) svg.appendChild(E('line', {x1: L + colW * i, x2: L + colW * i, y1: T, y2: Hh - Bm, 'class': 'gr'}));
      svg.appendChild(E('text', {x: cx, y: Hh - Bm + 17, 'text-anchor': 'middle', 'class': 'fam'}, c.short));
      svg.appendChild(E('text', {x: cx, y: Hh - Bm + 33, 'text-anchor': 'middle'}, x.n ? x.nb + ' of ' + x.n : 'not sampled'));
      var top = null; Object.keys(x.best).forEach(function(f){ if (!top || x.best[f][1].v < top[1].v) top = x.best[f]; });
      if (top) { var bt = E('text', {x: cx, y: Hh - Bm + 48, 'text-anchor': 'middle'}, mx(top[1].m));
        bt.appendChild(E('title', null, top[0].n + ', ' + top[0].f)); svg.appendChild(bt); }
      F.concat(Object.keys(x.by).filter(function(f){ return F.indexOf(f) < 0; })).forEach(function(f, j){
        var mine = x.by[f]; if (!mine) return;
        var px = cx + (Math.min(j, F.length - 1) - (F.length - 1) / 2) * step, col = (D.series || {})[f] || GREY;
        // the family's best last, so it stands over its other sizes
        mine.slice().sort(function(a, b){ return (a === x.best[f]) - (b === x.best[f]); }).forEach(function(pb_){
          var p = pb_[0], b = pb_[1], on = pb_ === x.best[f], to = href(p), yy = y(b.v),
              g = E('g', {'class': 'pt' + (to ? ' go' : ''), tabindex: on && to ? 0 : -1});
          if (to) { g.setAttribute('role', 'link'); g.setAttribute('aria-label', p.n + ', ' + f + ', ' + c.short + ': ' + mx(b.m) + ', ' + BEW[b.s] + '; open its page'); }
          g.appendChild(on ? E('circle', {cx: px, cy: yy, r: 5, fill: col, stroke: '#fff', 'stroke-width': 2})
                           : E('circle', {cx: px, cy: yy, r: 3.6, fill: '#fff', stroke: col, 'stroke-width': 1.6}));
          g.appendChild(E('circle', {cx: px, cy: yy, r: 7, 'class': 'hit'}));
          g.addEventListener('mouseenter', function(ev){ show(ev, p, c, true); });
          g.addEventListener('mousemove', move); g.addEventListener('mouseleave', hide);
          g.addEventListener('focus', function(){ var r = g.getBoundingClientRect(); show({clientX: r.right, clientY: r.top}, p, c, true); });
          g.addEventListener('blur', hide);
          if (to) { var open = function(){ window.open(to, '_blank', 'noopener'); };
            g.addEventListener('click', open);
            g.addEventListener('keydown', function(ev){ if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); open(); } }); }
          svg.appendChild(g);
        });
      });
    });
    // under the fold: each code's best margin on each family, every cell its design's page
    var tw = H('div', 'tw'), t = H('table', 'g3-bem'), hd = H('tr');
    hd.appendChild(H('th', null, 'code')); F.forEach(function(f){ hd.appendChild(H('th', null, f)); }); t.appendChild(hd);
    rows.forEach(function(x){
      var tr = H('tr'); tr.appendChild(H('td', null, x.c.short));
      F.forEach(function(f){
        var td = H('td'), bst = x.best[f], cases = fullPts(x.c).some(function(p){ return p.f === f; });
        if (!bst) { td.appendChild(H('span', 'g3r-no', cases ? 'not sampled' : '–')); if (!cases) td.title = 'no design of this family runs this code'; tr.appendChild(td); return; }
        var p = bst[0], b = bst[1], to = href(p), a = H(to ? 'a' : 'span', null, mx(b.m));
        if (to) { a.href = to; a.target = '_blank'; a.rel = 'noopener'; }
        td.appendChild(a); td.appendChild(document.createTextNode(' ')); td.appendChild(H('span', BEG[b.s][0], BEG[b.s][1]));
        td.title = p.n + ': ' + sci(b.v) + ' per round and logical qubit, ' + BEW[b.s];
        tr.appendChild(td);
      });
      t.appendChild(tr);
    });
    tw.appendChild(t); mat.appendChild(tw);
  }

  // ---------------------------------------------------------------- the reproduced experiments
  // Campaigns of kind D.repro.kind (qccd/official/campaigns.py, REPRODUCTIONS): published experiments run again
  // here, each beside the value its paper measured.  The group is drawn only while such a campaign is open and
  // has cases: with none the page has no such heading, chart or contents link at all.  Its rates are per round
  // and per logical qubit, each under its case's own noise model, whatever the noise menu and the Show
  // selector say.  A row is one measured value: an experiment, or one memory basis of it.
  var REP = [], RP = D.repro || {};
  // the model the study's own rates are under: a point under another is drawn as a square
  function studyNoise(){ return (CAMP && CAMP.model && CAMP.model.noise) || D.noise_id; }
  function q1(p, c){ var k = p.q1 ? 1 : c.k || 1; return p.l > 0 ? {v: per1(p.l, k), lo: p.lo > 0 ? per1(p.lo, k) : 0, hi: p.hi > 0 ? per1(p.hi, k) : null} : null; }
  // a paper by its identifier (the manifest's `source`: arXiv:..., doi:...)
  function srcUrl(s){ var a = /^arXiv:(.+)$/.exec(s || ''), d = /^doi:(.+)$/.exec(s || '');
    return a ? 'https://arxiv.org/abs/' + a[1] : d ? 'https://doi.org/' + d[1] : null; }
  function srcLink(s){ var u = srcUrl(s), a = H(u ? 'a' : 'span', null, s); if (u) { a.href = u; a.target = '_blank'; a.rel = 'noopener'; } return a; }
  // A reproduction's RECORDED ROWS (qccd/official/campaigns.py) as points: a rate one person sampled on one
  // computer, already per logical qubit, with no status and no page of its machine.  Its link is its task's
  // block on the Tasks page, where its files are; its break-even line is its own gate's where it names one.
  function recPts(c, M){
    return ((M.rec || {})[c.code] || []).map(function(r){
      var to = 'tasks/?campaign=' + encodeURIComponent(M.id) + '#rec-' + encodeURIComponent(r.code), f = (r.files || [])[0];
      return {f: r.family || 'Other', n: r.point, s: r.ions || 0, t: r.T_round_ms, l: r.value, lo: r.lo, hi: r.hi, e: null, sh: r.shots,
              u: to, tk: to, cid: M.id, z: f ? f.url : null, zn: '', ref: true, nz: r.noise, lb: r.label || '', q1: true, rec: r,
              be2: r.two_qubit_error || null}; }); }
  function repRows(){
    var rows = [], sn = studyNoise();
    function order(a, b){ return (a.nz === sn ? 0 : 1) - (b.nz === sn ? 0 : 1) || String(a.nz).localeCompare(String(b.nz)) ||
      String(a.f).localeCompare(String(b.f)) || String(a.n).localeCompare(String(b.n)); }
    REP.forEach(function(M){
      // the experiments in the order of the campaign's cases and recorded rows (the server keeps a list's
      // order, not an object's)
      M.order.forEach(function(code){
        var d = (M.codes || {})[code] || {};
        var pubs = Array.isArray(d.published) ? d.published : [d.published || null];
        var c = {rep: true, code: code, short: d.short || code, title: d.title || code, k: d.logical_qubits || 1,
                 noise: d.noise || (M.model || {}).noise || null, pages: (RP.pages || {})[code] || {}, sizes: {}, M: M};
        var all = campPts(c, M, true).concat(recPts(c, M));
        pubs.forEach(function(P, j){
          rows.push({c: c, pub: P, label: (P && P.label) || '', first: j === 0, of: pubs.length,
                     pts: all.filter(function(p){ return pubs.length < 2 || p.lb === ((P && P.label) || ''); }).sort(order)}); }); }); });
    return rows; }
  function rowName(r){ return r.c.short + (r.label ? ', ' + r.label : ''); }
  // the contents rail (built once, from the headings the page opened with) gets the group's link while it is drawn
  function repRail(on){
    var nav = document.getElementById('sitetoc'), a = document.getElementById('g3-repro-toc'), host = document.getElementById('g3-repro');
    if (!nav) return;
    if (!on) { if (a) a.parentNode.removeChild(a); return; }
    if (a) return;
    a = H('a', 'tc-3', RP.heading); a.id = 'g3-repro-toc'; a.href = '#' + RP.id; a.title = RP.heading;
    var after = null;
    [].forEach.call(nav.querySelectorAll('a'), function(x){
      var t = document.getElementById((x.getAttribute('href') || '').slice(1));
      if (t && (t.compareDocumentPosition(host) & 4)) after = x; });      // 4: the group follows that heading
    nav.insertBefore(a, after ? after.nextSibling : null);
  }
  function showPub(ev, r){
    var P = r.pub; tip.textContent = '';
    tip.appendChild(H('b', null, 'Measured: ' + rowName(r)));
    tip.appendChild(H('div', null, sci(P.value) + ' per round and logical qubit' + (P.lo != null ? '  (' + sci(P.lo) + ' to ' + sci(P.hi) + ')' : '')));
    tip.appendChild(H('div', 'm', P.what));
    if (P.reported) tip.appendChild(H('div', 'm', 'The paper reports ' + P.reported + '. ' + P.conversion));
    tip.appendChild(H('div', 'm', P.source + (srcUrl(P.source) ? ' · click to open the paper' : '')));
    tip.style.display = 'block'; move(ev);
  }
  // one mark of the chart: its tooltip, its keyboard focus, and what a click opens
  function repMark(svg, shape, cx, cy, to, label, tipFn){
    var g = E('g', {'class': 'pt' + (to ? ' go' : ''), tabindex: to ? 0 : -1});
    if (to) { g.setAttribute('role', 'link'); g.setAttribute('aria-label', label); }
    g.appendChild(shape); g.appendChild(E('circle', {cx: cx, cy: cy, r: 8, 'class': 'hit'}));
    g.addEventListener('mouseenter', tipFn); g.addEventListener('mousemove', move); g.addEventListener('mouseleave', hide);
    g.addEventListener('focus', function(){ var b = g.getBoundingClientRect(); tipFn({clientX: b.right, clientY: b.top}); });
    g.addEventListener('blur', hide);
    if (to) { var open = function(){ window.open(to, '_blank', 'noopener'); };
      g.addEventListener('click', open);
      g.addEventListener('keydown', function(ev){ if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); open(); } }); }
    svg.appendChild(g);
  }
  // The chart: a row a measured value, the rate along it on a log scale.  The paper's value is a hollow diamond
  // with its interval; a rate sampled here is a mark in its machine family's colour, a circle under the
  // study's noise model and a square under another.  Each row's break-even line is its own points' models':
  // one line down the chart where every row has the same, a tick in its row otherwise.
  function repChart(host, rows){
    var INK = '#55544e', sn = studyNoise(), vals = [], keys = {}, fams = {}, other = false, study = false, rec = false, pooled = false;
    rows.forEach(function(r){
      r.lines = []; var seen = {};
      if (r.pub) vals.push(r.pub.value);
      r.pts.forEach(function(p){
        var q = q1(p, r.c), M = beM(r.c, p); if (q) { vals.push(q.v); fams[p.f] = 1; if (p.nz !== sn) other = true; else study = true;
          if (p.rec) rec = true; else pooled = true; }
        if (!M) return;
        var k = M.noise + '|' + M.p;
        if (!seen[k]) { seen[k] = 1; r.lines.push(M); (keys[k] = keys[k] || {M: M, n: 0}).n++; vals.push(M.p); } }); });
    if (!vals.length) return {fams: [], other: false, lines: []};
    // the measured intervals stay in view where they are positive
    rows.forEach(function(r){ if (r.pub && r.pub.lo > 0) { vals.push(r.pub.lo); vals.push(r.pub.hi); } });
    var RH = 34, W = 740, L = 196, R = 22, T = 26, Bm = 40, Hh = T + rows.length * RH + Bm, box = H('div', 'g3-panel'),
        svg = E('svg', {viewBox: '0 0 ' + W + ' ' + Hh, role: 'img',
          'aria-label': RP.heading + ': the logical error rate per round and per logical qubit sampled here, beside the value each paper measured'});
    box.appendChild(svg); host.appendChild(box);
    var lo = Math.log10(Math.min.apply(null, vals)), hi = Math.log10(Math.max.apply(null, vals)), pad = Math.max(0.15, (hi - lo) * 0.07);
    lo -= pad; hi += pad;
    function x(v){ return L + (W - L - R) * (Math.log10(v) - lo) / (hi - lo); }
    function cl(v){ return Math.max(L, Math.min(W - R, x(v))); }
    var ks = Object.keys(keys), all = ks.filter(function(k){ return keys[k].n === rows.length; });
    // above the gate's error a design is not beyond break-even: shaded where the whole chart has one line
    if (ks.length === 1 && all.length === 1)
      svg.appendChild(E('rect', {x: x(keys[ks[0]].M.p), y: T, width: Math.max(0, W - R - x(keys[ks[0]].M.p)), height: rows.length * RH, 'class': 'be-sh'}));
    for (var d = Math.floor(lo); d <= Math.ceil(hi); d++) { if (d < lo || d > hi) continue; var gx = x(Math.pow(10, d));
      svg.appendChild(E('line', {x1: gx, x2: gx, y1: T, y2: Hh - Bm, 'class': 'gr'}));
      svg.appendChild(E('text', {x: gx, y: Hh - Bm + 15, 'text-anchor': 'middle'}, '10' + sup(d))); }
    svg.appendChild(E('line', {x1: L, x2: L, y1: T, y2: Hh - Bm, 'class': 'ax'}));
    svg.appendChild(E('line', {x1: L, x2: W - R, y1: Hh - Bm, y2: Hh - Bm, 'class': 'ax'}));
    svg.appendChild(E('text', {x: L + (W - L - R) / 2, y: Hh - 6, 'text-anchor': 'middle'}, 'logical error rate per round, per logical qubit'));
    all.forEach(function(k, j){ var M = keys[k].M, lx = x(M.p);
      svg.appendChild(E('line', {x1: lx, x2: lx, y1: T, y2: Hh - Bm, 'class': 'be-ln' + (M.noise === sn ? '' : ' be-l2')}));
      if (!j) svg.appendChild(E('text', {x: Math.min(lx, W - R - 70), y: T - 9, 'text-anchor': 'middle', 'class': 'be-lb'}, 'two-qubit gate error ' + sci(M.p))); });
    rows.forEach(function(r, i){
      var top = T + i * RH, c = r.c, rated = r.pts.filter(function(p){ return p.l > 0; });
      if (i && r.first) svg.appendChild(E('line', {x1: 0, x2: W - R, y1: top, y2: top, 'class': 'gr'}));
      if (r.first) svg.appendChild(E('text', {x: 4, y: top + RH / 2 + 4, 'class': 'fam'}, c.short));
      if (r.label) svg.appendChild(E('text', {x: L - 8, y: top + RH / 2 + 4, 'text-anchor': 'end', 'class': 'lbl'}, r.label));
      r.lines.forEach(function(M){ if (all.indexOf(M.noise + '|' + M.p) >= 0) return;
        var t = E('line', {x1: x(M.p), x2: x(M.p), y1: top + 3, y2: top + RH - 3, 'class': 'be-ln' + (M.noise === sn ? '' : ' be-l2')});
        t.appendChild(E('title', null, 'two-qubit gate error under ' + M.noise + ': ' + sci(M.p))); svg.appendChild(t); });
      // the measured value on the row's upper lane, the rates sampled here under it
      if (r.pub) { var P = r.pub, px = x(P.value), py = top + 10, to = srcUrl(P.source);
        if (P.lo != null && P.hi > 0) svg.appendChild(E('line', {x1: P.lo > 0 ? cl(P.lo) : L, x2: cl(P.hi), y1: py, y2: py, stroke: INK, 'stroke-width': 1.4}));
        repMark(svg, E('path', {d: 'M' + px + ' ' + (py - 6) + 'L' + (px + 5) + ' ' + py + 'L' + px + ' ' + (py + 6) + 'L' + (px - 5) + ' ' + py + 'Z',
          fill: '#fff', stroke: INK, 'stroke-width': 1.8}), px, py, to, 'Measured, ' + rowName(r) + ': ' + sci(P.value) + '; open the paper', function(ev){ showPub(ev, r); }); }
      rated.forEach(function(p, j){
        var q = q1(p, c), col = (D.series || {})[p.f] || GREY, px = x(q.v), py = top + (rated.length > 1 ? 19 + j * 11 / (rated.length - 1) : 24),
            to = href(p), b = beOf(p, c);
        if (q.hi) svg.appendChild(E('line', {x1: q.lo > 0 ? cl(q.lo) : L, x2: cl(q.hi), y1: py, y2: py, stroke: col, 'stroke-width': 1.4}));
        // a pooled campaign result is a filled mark, a recorded row a hollow one in the same colour
        var look = p.rec ? {fill: '#fff', stroke: col, 'stroke-width': 2.2} : {fill: col, stroke: '#fff', 'stroke-width': 1.5}, sh;
        if (p.nz === sn) { sh = E('circle', {cx: px, cy: py, r: p.rec ? 4 : 4.6}); }
        else { var hw = p.rec ? 3.6 : 4.2; sh = E('rect', {x: px - hw, y: py - hw, width: 2 * hw, height: 2 * hw}); }
        for (var lk in look) sh.setAttribute(lk, look[lk]);
        repMark(svg, sh, px, py, to, p.n + ', ' + p.f + ', ' + rowName(r) + ' under ' + (p.nz || 'its noise model') + ': ' + sci(q.v) +
            (b ? ', ' + mx(b.m) + ', ' + BEW[b.s] : '') + (p.rec ? '; recorded, ' + p.rec.schedule + '; open its task' : '; open its page'), function(ev){ show(ev, p, c, true); });
      });
    });
    return {fams: Object.keys(fams), other: other, study: study, rec: rec, pooled: pooled, lines: ks.map(function(k){ return keys[k].M; })};
  }
  function repKey(host, got){
    var key = H('div', 'g3-key'), sn = studyNoise();
    function item(draw, text){ var s = H('span'), sw = E('svg', {width: 14, height: 12}); draw(sw); s.appendChild(sw); s.appendChild(document.createTextNode(text)); key.appendChild(s); }
    D.families.concat(got.fams.filter(function(f){ return D.families.indexOf(f) < 0; })).forEach(function(f){ if (got.fams.indexOf(f) < 0) return;
      item(function(sw){ sw.appendChild(E('circle', {cx: 7, cy: 6, r: 5, fill: (D.series || {})[f] || GREY})); }, f); });
    if (got.study) item(function(sw){ sw.appendChild(E('circle', {cx: 7, cy: 6, r: 4.6, fill: '#55544e'})); }, 'sampled here under ' + sn);
    if (got.other) item(function(sw){ sw.appendChild(E('rect', {x: 2.8, y: 1.8, width: 8.4, height: 8.4, fill: '#55544e'})); }, 'sampled here under another noise model');
    // filled and hollow are told apart only where the group has both; hollow alone is still named
    if (got.rec) item(function(sw){ sw.appendChild(E('circle', {cx: 7, cy: 6, r: 4, fill: '#fff', stroke: '#55544e', 'stroke-width': 2.2})); },
      'hollow: a recorded row, sampled once on one computer' + (got.pooled ? '; filled: a pooled campaign result' : ''));
    item(function(sw){ sw.appendChild(E('path', {d: 'M7 0.5L12 6L7 11.5L2 6Z', fill: '#fff', stroke: '#55544e', 'stroke-width': 1.6})); }, 'the value the paper measured, with its interval');
    // one line a noise model in the key: a model whose codes each have a gate error of their own gives the range
    var byN = {}, ord = [];
    got.lines.forEach(function(M){ if (!byN[M.noise]) { byN[M.noise] = []; ord.push(M.noise); } byN[M.noise].push(M.p); });
    ord.forEach(function(nz){ var ps = byN[nz].slice().sort(function(a, b){ return a - b; });
      item(function(sw){ sw.appendChild(E('line', {x1: 7, x2: 7, y1: 0, y2: 12, 'class': 'be-ln' + (nz === sn ? '' : ' be-l2')})); },
        'the two-qubit gate’s error under ' + nz + ': ' + (ps.length > 1 ? sci(ps[0]) + ' to ' + sci(ps[ps.length - 1]) + ', each code its own' : sci(ps[0]))); });
    host.appendChild(key);
  }
  function repTable(host, rows){
    var tw = H('div', 'tw'), t = H('table', 'g3-rep'), hd = H('tr');
    ['experiment', 'measured', 'machine, noise model', 'ms / round', 'LER here (95%), break-even', 'here ÷ measured', 'status']
      .forEach(function(s){ hd.appendChild(H('th', null, s)); });
    t.appendChild(hd);
    rows.forEach(function(r, i){
      var c = r.c, n = Math.max(1, r.pts.length), P = r.pub;
      for (var j = 0; j < n; j++) {
        var p = r.pts[j] || null, tr = H('tr'), q = p ? q1(p, c) : null;
        if (!j && r.first) { var te = H('td', null, c.title), span = 0;
          for (var m = i; m < rows.length && rows[m].c === c; m++) span += Math.max(1, rows[m].pts.length);
          te.rowSpan = span; tr.appendChild(te); }
        // the measured value, once for the rows that stand beside it: which value it is, its interval, its paper
        if (!j) { var tp = H('td', 'n'); tp.rowSpan = n;
          if (P) { if (r.label) tp.appendChild(H('small', 'src', r.label));
            tp.appendChild(document.createTextNode(sci(P.value)));
            if (P.lo != null) tp.appendChild(H('small', 'iv', sci(P.lo) + ' to ' + sci(P.hi)));
            var sm = H('small', 'src'); sm.appendChild(srcLink(P.source));
            if (P.reported) sm.appendChild(document.createTextNode(', from ' + P.reported));
            tp.appendChild(sm); tp.title = P.what + (P.conversion ? ' ' + P.conversion : ''); }
          tr.appendChild(tp); }
        if (!p) { var none = H('td', null, 'no case'); none.colSpan = 3; tr.appendChild(none); }
        else {
          var tm = namedDl(p); tm.insertBefore(document.createTextNode(p.f + ' · '), tm.firstChild);
          if (p.rec) { var hb = H('small', 'src hb', p.rec.schedule); if (p.rec.schedule_about) hb.title = p.rec.schedule_about; tm.appendChild(hb); }
          tm.appendChild(H('small', 'src', 'under ' + (p.nz || 'no named noise model'))); tr.appendChild(tm);
          tr.appendChild(H('td', 'n', p.t != null ? ms(p.t) : ''));
          if (q) tr.appendChild(rateCell(p, c, true)); else tr.appendChild(H('td', null, 'not sampled yet'));
        }
        var tx = H('td', 'n');
        if (q && P) { tx.appendChild(document.createTextNode(mx(q.v / P.value)));
          if (q.hi && P.lo != null) tx.appendChild(H('small', 'iv', q.lo <= P.hi && P.lo <= q.hi ? 'the intervals overlap' : 'the intervals are apart'));
          tx.title = 'the rate sampled here over the measured value'; }
        tr.appendChild(tx);
        tr.appendChild(p ? statusCell(p) : H('td'));
        t.appendChild(tr);
      }
    });
    tw.appendChild(t); host.appendChild(tw);
  }
  function repro(){
    var host = document.getElementById('g3-repro'); if (!host) return;
    var rows = RP.kind ? repRows() : [];
    host.textContent = ''; host.hidden = !rows.length; repRail(rows.length > 0);
    if (!rows.length) return;
    var h = H('h3', null, RP.heading); h.id = RP.id; host.appendChild(h);
    var lead = H('p', 'g3-dlnote', RP.what + ' ');
    REP.forEach(function(M, i){ if (i) lead.appendChild(document.createTextNode(' · '));
      // a campaign of recorded rows alone has no case to take: its link opens its files
      var a = H('a', null, (M.cases.length ? 'Take a case of ' : 'The circuits and scripts of ') + M.id + ' →'); a.href = 'tasks/?campaign=' + encodeURIComponent(M.id);
      a.setAttribute('data-hint', 'goal3:reprotask'); lead.appendChild(a); });
    host.appendChild(lead);
    var pan = H('div', 'g3-panels'); host.appendChild(pan);
    var got = repChart(pan, rows);
    repKey(host, got);
    repTable(host, rows);
    var why = H('p', 'g3r-why', 'Every rate here is per round and per logical qubit, under the noise model its row names. Break-even margin: ' +
      'that model’s two-qubit gate error over the rate. '), wa = H('a', null, 'What counts as beyond');
    wa.href = '#breakeven'; why.appendChild(wa); why.appendChild(document.createTextNode('.')); host.appendChild(why);
    var det = H('details'), ul = H('ul'); det.appendChild(H('summary', null, 'What each paper measured, and how it is compared'));
    rows.forEach(function(r){ var P = r.pub; if (!P) return;
      var li = H('li'); li.appendChild(H('b', null, rowName(r) + ': ')); li.appendChild(document.createTextNode(P.what + ' ('));
      li.appendChild(srcLink(P.source)); li.appendChild(document.createTextNode(').' + (P.reported ? ' The paper reports ' + P.reported + '. ' + P.conversion : '')));
      ul.appendChild(li); });
    det.appendChild(ul);
    // what a reader must know of a whole reproduction (its manifest's `notes`): how its rows were made
    REP.forEach(function(M){ if (!(M.notes || []).length) return;
      det.appendChild(H('p', 'g3r-why', M.title + ' (' + M.id + '):'));
      var nl = H('ul'); M.notes.forEach(function(t){ nl.appendChild(H('li', null, t)); }); det.appendChild(nl); });
    host.appendChild(det);
  }

  // Helios compiled other ways (D.routers: goals/goal3/helios_routers.json, goal3._routers).  Recorded rows, in no
  // campaign, beside the campaign's own Helios row of each code.  The campaign's numbers (its Helios row and the
  // other families' bests) are the live ones once the campaign is read, and the file's copy until then.
  var HR = D.routers || null;
  function hrOrd(n){ return n + (n === 1 ? 'st' : n === 2 ? 'nd' : n === 3 ? 'rd' : 'th'); }
  function hrCode(code){ for (var i = 0; i < D.codes.length; i++) if (D.codes[i].code === code) return D.codes[i]; return null; }
  // the recorded row whose circuit is this case's: the same programme
  function hrRowOf(code, k){ var h = (gsOf(k, 'ms') || {}).stim_sha256, out = null;
    if (HR && h) HR.codes.forEach(function(X){ if (X.code === code) X.rows.forEach(function(r){ if (r.h === h) out = r; }); });
    return out; }
  // the board's Helios point of a code, and the campaign's own case where a revision stands in for it
  function hrCase(c){ var k = null;
    if (CAMP) (CAMP.by[c.code] || []).forEach(function(q){ if (q.point === HR.point) k = q; });
    return k; }
  function hrPt(c, k){ var s = C.variants(k)[0].st;
    return {t: k.T_round_ms, l: s.pr, lo: s.lo, hi: s.hi, e: s.shots ? s.errors : null, sh: s.shots,
            nz: k.noise || (((k._m || CAMP).model) || {}).noise || null}; }
  function hrBase(X, c){ var k = hrCase(c);
    return k ? hrPt(c, k._was || k) : (X.base || {}); }
  // a way a revision made the board's point: the revision's case, with the campaign's pooled numbers
  function hrLive(c, r){ var k = hrCase(c);
    return k && k._was && r.h && (gsOf(k, 'ms') || {}).stim_sha256 === r.h ? k : null; }
  // every other family's fastest round and lowest rate of this code (a rate counts once it meets the standard)
  function hrOthers(X, c){ var by = {};
    if (CAMP) campPts(c, CAMP, true).forEach(function(p){ if (p.f === 'Helios') return; var o = by[p.f] = by[p.f] || {t: null, l: null};
      if (p.t != null && (o.t == null || p.t < o.t)) o.t = p.t;
      if (p.l > 0 && firm(p) && (o.l == null || p.l < o.l)) o.l = p.l; });
    else by = X.others || {};
    return Object.keys(by).map(function(f){ return by[f]; }); }
  // where a value would stand among the other families' bests, and what it is of the last of them
  function hrPlace(v, vals){ var have = vals.filter(function(x){ return x != null; });
    if (v == null || !(v > 0) || !have.length) return null;
    return {rank: 1 + have.filter(function(x){ return x < v; }).length, of: have.length + 1, x: v / Math.max.apply(null, have)}; }
  function hrRate(p, c){ var td = H('td', 'n');
    if (!(p.l > 0)) { td.textContent = 'not sampled yet'; return td; }
    td.appendChild(document.createTextNode(sci(p.l))); td.appendChild(H('small', 'iv', sci(p.lo) + ' to ' + sci(p.hi)));
    var M = D.breakeven && D.breakeven[p.nz || studyNoise()], b = M ? beOf(p, c, M) : null;
    if (b) { var sm = beMark(b); sm.insertBefore(document.createTextNode(mx(b.m) + ' '), sm.firstChild);
      sm.title = 'Break-even margin: ' + BEW[b.s] + ', ' + sci(b.v) + ' per round against the two-qubit gate’s ' + sci(M.p); td.appendChild(sm); }
    return td; }
  function routers(){
    var host = document.getElementById('g3-routers'); if (!host || !HR) return;
    host.textContent = '';
    var tw = H('div', 'tw'), t = H('table', 'g3-hr'), hd = H('tr'), sixth = true, any = false;
    ['code', 'Helios, compiled by', 'ms / round', 'LER / round (95%), break-even', 'place of six: time, LER', 'of fifth place', '']
      .forEach(function(s){ hd.appendChild(H('th', null, s)); });
    t.appendChild(hd);
    HR.codes.forEach(function(X){
      var c = hrCode(X.code); if (!c) return;
      var oth = hrOthers(X, c), ts = oth.map(function(o){ return o.t; }), ls = oth.map(function(o){ return o.l; });
      var base = hrBase(X, c); base.u = (c.pages || {})[HR.point] || null;
      var rows = [base].concat(X.rows);
      rows.forEach(function(r, i){
        // a way a revision made the board's point: its numbers are the campaign's, pooled
        var lk = r.w ? hrLive(c, r) : null;
        if (lk) { var lp = hrPt(c, lk), r0 = r; r = {}; for (var kk in r0) r[kk] = r0[kk];
          if (lp.sh) { r.l = lp.l; r.lo = lp.lo; r.hi = lp.hi; r.e = lp.e; r.sh = lp.sh; } }
        var tr = H('tr', i ? null : 'first'), td, nm = r.w ? HR.ways[r.w].name : 'the campaign’s router';
        if (!i) { td = H('td', null, c.short); td.rowSpan = rows.length; tr.appendChild(td); }
        td = H('td');
        if (r.u) { var a = H('a', null, nm); a.href = r.u; a.target = '_blank'; a.rel = 'noopener'; a.setAttribute('data-hint', 'goal3:hrpage');
          // the row can be played side by side with another of its code (battle/pick.js)
          a.setAttribute('data-compare-page', r.u); a.setAttribute('data-compare-name', 'Helios ' + HR.point + ', ' + nm);
          a.setAttribute('data-compare-group', c.task); td.appendChild(a); }
        else td.textContent = nm;
        if (r.w) td.title = HR.ways[r.w].compiler; else td.appendChild(H('small', 'iv', 'the campaign’s own row'));
        if (lk) td.appendChild(H('small', 'iv', 'the board’s Helios point (' + lk._m.id + ')'));
        tr.appendChild(td);
        if (r.t == null) { td = H('td', 'none', 'not run'); td.colSpan = 5; tr.appendChild(td); t.appendChild(tr); return; }
        tr.appendChild(H('td', 'n', ms(r.t))); tr.appendChild(hrRate(r, c));
        var pt = hrPlace(r.t, ts), pl = hrPlace(r.l, ls);
        tr.appendChild(H('td', 'n', pt ? hrOrd(pt.rank) + (pl ? ', ' + hrOrd(pl.rank) : '') : ''));
        tr.appendChild(H('td', 'n', pt ? mx(pt.x) + ' the time' + (pl ? ', ' + mx(pl.x) + ' the rate' : '') : ''));
        if (r.w) { any = true; if ((pt && pt.rank < pt.of) || (pl && pl.rank < pl.of)) sixth = false; }
        td = H('td', 'acts');
        if (r.u) { var dbg = H('a', null, 'Debug'); dbg.href = '../../debug/?src=' + encodeURIComponent('board/goal3/' + r.u) +
            ((r.rs || HR.rules) ? '&rules=' + encodeURIComponent(r.rs || HR.rules) : ''); dbg.target = '_blank'; dbg.rel = 'noopener';
          dbg.setAttribute('data-hint', 'goal3:hrdebug'); td.appendChild(dbg); }
        if (r.w && r.z) { var k = H('a', null, 'Kit'); k.href = r.z; k.setAttribute('download', ''); k.setAttribute('data-hint', 'goal3:hrkit'); td.appendChild(k); }
        tr.appendChild(td); t.appendChild(tr);
      });
    });
    tw.appendChild(t); host.appendChild(tw);
    host.appendChild(H('p', 'g3r-why', 'Place of six: where the row would stand among the six families’ bests of its code, by round time ' +
      'and by rate. Of fifth place: its time and its rate over the slowest and the least accurate of the other five families’ bests. ' +
      (any && sixth ? 'In every row here Helios stays sixth of six on both. ' : '') +
      (CAMP ? 'The campaign’s numbers are read from ' + CAMP.id + ' as it stands now.'
            : HR.campaign ? 'The campaign’s numbers are ' + HR.campaign + '’s' + (HR.read ? ' as read on ' + HR.read : '') + '.' : '')));
  }

  // the same shots of one point, decoded a second way: the ranking decoder's row first
  function secondDecoder(c){
    var boxEl = document.getElementById('g3-decbox'), host = document.getElementById('g3-dec'), X = c.tried;
    boxEl.hidden = !X; host.textContent = '';
    if (!X) return;
    host.appendChild(H('p', null, X.says));
    var tw = H('div', 'tw'), t = H('table'), hd = H('tr');
    ['decoder', 'logical errors / shots', 'LER / round (95%)', 'decode, ms a shot'].forEach(function(h){ hd.appendChild(H('th', null, h)); });
    t.appendChild(hd);
    X.rows.forEach(function(r){
      var tr = H('tr');
      tr.appendChild(H('td', null, r.label + (r.ranks ? ' (the charts rank by this)' : '')));
      tr.appendChild(H('td', 'n', r.errors + ' / ' + Number(r.shots).toLocaleString()));
      tr.appendChild(H('td', 'n', sci(r.per_round) + '  (' + sci(r.lo) + ' to ' + sci(r.hi) + ')'));
      tr.appendChild(H('td', 'n', String(r.ms)));
      t.appendChild(tr);
    });
    tw.appendChild(t); host.appendChild(tw);
    host.appendChild(H('p', 'g3r-why', X.family + ', ' + X.point + ', gate set ' + gsLabel(X.gs) + '. ' + D.tried_about));
  }

  // the key's mark for a marked person: their colour filled, or a ring of it round a point of anyone's
  function swatch(col, filled){ var s = E('svg', {width: 16, height: 16});
    if (filled) s.appendChild(E('circle', {cx: 8, cy: 8, r: 4.5, fill: col}));
    else { s.appendChild(E('circle', {cx: 8, cy: 8, r: 3.5, fill: GREY}));
      s.appendChild(E('circle', {cx: 8, cy: 8, r: 6.5, fill: 'none', stroke: col, 'stroke-width': 1.75})); }
    return s; }
  // what the charts show: the campaign's pooled rates, or the archive; and the key's campaign marks
  function campLine(c){
    var el = document.getElementById('g3-camp'), txt = document.getElementById('g3-camp-text');
    document.getElementById('g3-key-camp').hidden = !camp();
    el.hidden = !CAMP; if (!CAMP) return;
    var ch = variantChoices(c), sel = document.getElementById('g3-variant');
    if (!ch.some(function(x){ return x[0] === VSEL; })) VSEL = 'ref';
    sel.textContent = ''; ch.forEach(function(x){ var o = H('option', null, x[1]); o.value = x[0]; sel.appendChild(o); });
    sel.value = VSEL; sel.disabled = ARCH;
    document.getElementById('g3-variant-l').hidden = ch.length < 2;
    var mine = campPts(c), k = {finished: 0, unfinished: 0, disputed: 0}, who = {};
    mine.forEach(function(x){ var s = x.cs; k[s.state]++; s.who.forEach(function(w){ who[w] = 1; }); });
    var np = Object.keys(who).length;
    // the people drawn in a colour of their own, when they contribute to this code's points
    var kp = document.getElementById('g3-key-people'), marked = Object.keys(who).filter(C.person);
    kp.textContent = ''; kp.hidden = ARCH || !marked.length;
    marked.forEach(function(nm){ var col = C.person(nm).colour, a = H('span'), b = H('span');
      a.appendChild(swatch(col, true)); a.appendChild(document.createTextNode(nm + '’s results only (' + C.person(nm).note + ')'));
      b.appendChild(swatch(col, false)); b.appendChild(document.createTextNode(nm + '’s pooled with others’'));
      kp.appendChild(a); kp.appendChild(document.createTextNode(' ')); kp.appendChild(b); });
    txt.textContent = ARCH
      ? 'Showing the archive: the reference sweep, every point sampled once on one computer in 2026-11' +
        (D.archive_noise && D.archive_noise !== D.noise_id ? ' under ' + D.archive_noise : '') + ', before the campaign ' + CAMP.id +
        (D.archive_noise && D.archive_noise !== D.noise_id ? ' (which is under ' + D.noise_id + ')' : '') + '.'
      : 'Every rate is pooled from everyone’s results in the joint-contribution campaign, ' +
        (VSEL === 'ref' ? 'each case’s reference variant' : 'the variant ' + sel.options[sel.selectedIndex].text) + ': ' + mine.length + ' cases of this code, ' +
        k.finished + ' finished, ' + k.unfinished + ' unfinished, ' + k.disputed + ' disputed; ' + np + (np === 1 ? ' person' : ' people') + ' contributing.' +
        revLine(mine);
  }
  // the points here that a revision compiled again (`revise`): which families', in which campaign (a point's
  // card says how, in the revision's words)
  function revLine(mine){
    var by = {}, order = [];
    mine.forEach(function(x){ if (!x.rv) return; if (!by[x.rv.id]) { by[x.rv.id] = []; order.push(x.rv.id); }
      if (by[x.rv.id].indexOf(x.f) < 0) by[x.rv.id].push(x.f); });
    return order.map(function(id){ return ' ' + by[id].join(', ') + ': compiled again in ' + id + '.'; }).join(''); }
  // the noise panel: the model the reader chose, and what the charts are under
  function noisePanel(c){
    var box = document.getElementById('g3-noise-l');
    box.hidden = !((NZ.off || []).length && D.codes.some(function(x){ return x.ladrun; }));
    [].forEach.call(box.querySelectorAll('input[name=g3-nz-u]'), function(r){ r.checked = r.value === NU; });
    [].forEach.call(box.querySelectorAll('input[name=g3-nz-p]'), function(r){ r.checked = r.value === NP; });
    var now = document.getElementById('g3-nz-now'); now.textContent = '';
    now.appendChild(H('b', null, 'Showing: '));
    now.appendChild(document.createTextNode(nLabel(NSEL) + '.'));
    var note = H('small'); now.appendChild(note);
    if (NSEL === 'full') { note.textContent = 'The model every case is graded by. Pick uniform noise to see what a resource estimate would say, or switch one factor off to see what it costs each architecture.'; return; }
    var F = LADF[c.code];
    // the noise runs' own model, when the board's campaign has moved on to another
    // ... and its readout and reset times, when the two campaigns' physics differ
    var onPhys = function(p){ return D.physics && D.ladder_physics && D.physics.id !== D.ladder_physics.id
      ? ' on ' + p.id + ' (a readout ' + p.us_measure + ' µs, a reset ' + p.us_reset + ' µs)' : ''; };
    var apart = camp() && LADC && ladApart() ? 'These runs are under ' + D.ladder_noise + onPhys(D.ladder_physics) +
      ', the model of the campaign ' + LADOF + ', and stand beside its cases; the campaign ' + CAMP.id +
      ' (the full model above) is under ' + D.noise_id + onPhys(D.physics) + '. ' : '';
    if (apart && !LADB) { note.textContent = 'Reading the campaign ' + LADOF + ', whose cases these runs stand beside…'; return; }
    if (spdJ(NSEL) >= 0) {
      if (!c.speed) { note.textContent = 'This code has not been compiled at the other speeds yet.'; return; }
      note.textContent = apart + (camp() && LADC
        ? 'Each rate is pooled from everyone’s results in the noise campaign ' + LADC + '; a case nobody has sampled there yet shows the rate one computer sampled, where there is one. '
        : 'Each rate is the one one computer sampled, where there is one. ')
        + 'Each case is compiled again at this speed, so its time per round is that compile’s. MS only. The section “The shuttling speed” draws every speed at once.';
      return;
    }
    if (!c.ladrun) { note.textContent = 'The noise runs have not been made for this code yet.'; return; }
    var cm = camp() && LADC;
    if (!cm && !c.ladfile) { note.textContent = 'This code’s noise runs are compiled but were not sampled on one computer (its decoder is too slow there)' +
      (LADC ? ': the noise campaign ' + LADC + ' samples them, and their rates show here with “Show the archive” unticked.' : '.'); return; }
    if (cm ? LADX === null : (F === null || F === undefined)) { note.textContent = 'Loading every case’s noise runs…'; return; }
    note.textContent = apart + (camp() && LADC
      ? 'Each rate is pooled from everyone’s results in the noise campaign ' + LADC + ' (where a run is the case’s own circuit, the campaign ' + ((ladBase() || CAMP).id) + '’s); '
        + (c.ladfile ? 'a case nobody has sampled there yet shows the same circuit’s rate as one computer sampled it. '
                     : 'a case nobody has sampled there yet has no rate. ')
      : 'Each rate is this model on the campaign’s compile, sampled on one computer (the archive): MS only. ')
      + (nLogical(NSEL) ? 'This model sees only the logical circuit, so every architecture gets the same rate: it cannot rank them. ' : '')
      + 'Times per round stay the real ones: the panel changes the noise, not the machine.';
  }
  function draw(i){
    cur = i; var c = D.codes[i];
    ladLoad(c); noisePanel(c);
    [].forEach.call(tabs.querySelectorAll('button'), function(b, j){ b.setAttribute('aria-selected', j === i ? 'true' : 'false'); });
    [].forEach.call(document.querySelectorAll('.g3-try'), function(el){ el.hidden = el.getAttribute('data-task') !== c.task; });
    document.getElementById('g3-code').textContent = c.ions + ' ions: ' + c.rounds + ' rounds of a Z memory, then ' +
      c.rounds + ' of an X memory on the same ions. Compiled to ' + gsSet(c.gate_sets) +
      (c.decoder ? '; decoded by ' + c.decoder : '') + '.';
    document.getElementById('g3-about').textContent = c.about;
    campLine(c);
    beSummary();
    document.getElementById('g3-key-be').hidden = !(NSEL === 'full' && beM(c));
    var pan = document.getElementById('g3-panels'); pan.textContent = '';
    panel(pan, c, 't', 'Time per syndrome round');
    panel(pan, c, 'l', 'Logical error rate per round (Z and X memories)');
    stdLine(c);
    ladder(c);
    speed();
    secondDecoder(c);
    var tb = document.getElementById('g3-table'); tb.textContent = ''; table(tb, c);
    var zl = document.getElementById('g3-zips'); zl.textContent = ''; zips(zl, c);
    var fl = document.getElementById('g3-failed'); fl.textContent = ''; failures(fl, c);
    var rl = document.getElementById('g3-rules'); rl.textContent = ''; rules(rl, c);
    // the address names the code, unless it names a section of the page a link brought the reader to
    if (!SEC && location.hash !== '#' + c.task) history.replaceState(null, '', '#' + c.task);
    // what loads later (the campaign, the noise runs) is drawn above the section: keep it in view until the reader moves
    if (SEC && SECGO) setTimeout(function(){ var el = document.getElementById(SEC.slice(1)); if (el && SECGO) el.scrollIntoView(); }, 0);
  }
  // a link to a section (#gap, #best: the paper's map on the QEC Memory page) keeps its hash until a code is picked
  var SEC = /^#[a-z][\w-]*$/.test(location.hash) && !D.codes.some(function(c){ return '#' + c.task === location.hash; })
    && document.getElementById(location.hash.slice(1)) ? location.hash : null, SECGO = !!SEC;
  ['wheel', 'touchstart', 'keydown', 'pointerdown'].forEach(function(ev){
    window.addEventListener(ev, function(){ SECGO = false; }, {passive: true, once: true}); });
  D.codes.forEach(function(c, i){
    var b = H('button', null, c.short); b.type = 'button'; b.setAttribute('role', 'tab');
    b.setAttribute('data-hint', 'goal3:code'); b.onclick = function(){ SEC = null; draw(i); }; tabs.appendChild(b);
  });
  var start = Math.max(0, D.codes.findIndex(function(c){ return '#' + c.task === location.hash; }));
  draw(start);
  routers();
  if (SEC) { var secEl = document.getElementById(SEC.slice(1));
    if (secEl.tagName === 'DETAILS') secEl.open = true; }
  // the official entries on each code's release, as diamonds; the page stands without them
  if (typeof fetch === 'function') fetch(API + '/goals/goal3', {headers: {'Accept': 'application/json'}}).then(function(r){
    if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); }).then(function(g){
    (g.releases || []).forEach(function(rel){
      live[rel.id] = (rel.entries || []).filter(function(e){ return e.T_round_ms > 0 && e.ler_per_round > 0; }).map(function(e){
        var l = e.ler || {};
        return {f: e.family, n: e.device || e.display_name || e.id, by: e.by, s: 0, t: e.T_round_ms, l: e.ler_per_round,
                lo: l.per_round_lo || e.ler_per_round, hi: l.per_round_hi || e.ler_per_round, e: l.errors, sh: l.shots, sid: e.id,
                cf: e.conformance, gs: e.gate_set || 'ms'};
      });
    });
    draw(cur);
  }, function(){});
  // the newest campaign, when there is one; with none (or no answer) the page stays the archive's
  var arch = document.getElementById('g3-archive');
  arch.onchange = function(){ ARCH = arch.checked; draw(cur); };
  var vsel = document.getElementById('g3-variant');
  vsel.onchange = function(){ VSEL = vsel.value; draw(cur); };
  // the noise panel's controls: the one choice, and uniform noise's probability (picking one picks uniform noise)
  // the speed section reads the noise campaign once a reader comes near it
  (function(){ var els = ['g3-ladbox', 'g3-speed'].map(function(i){ return document.getElementById(i); }).filter(Boolean); if (!els.length) return;
    var go = function(){ if (SPWANT) return; SPWANT = true; draw(cur); };
    if (!('IntersectionObserver' in window)) { go(); return; }
    var ob = new IntersectionObserver(function(es){ if (es.some(function(e){ return e.isIntersecting; })) { ob.disconnect(); go(); } },
                                      {rootMargin: '600px'}); els.forEach(function(el){ ob.observe(el); }); })();
  var nbox = document.getElementById('g3-noise-l');
  nbox.addEventListener('change', function(ev){
    var t = ev.target;
    if (t.name === 'g3-nz-u') { NU = t.value; NP = 'uniform'; }
    else if (t.name === 'g3-nz-p') NP = t.value;
    else return;
    nSync(); draw(cur);
  });
  // A result anyone submits shows on every open page: the campaign is read again every minute while the
  // page is in view, and at once when it comes back into view.  The page is drawn again only when a
  // number changed, and not while a reader holds a point (its card open, or keyboard focus on it).
  var SIG = null, REFRESH_MS = 60000;
  // the campaigns this page draws, by kind: the board's, and the reproduced experiments
  var RV = D.revision || {};
  var OPEN_KINDS = ['goal3'].concat(RV.kind ? [RV.kind] : [], RP.kind ? [RP.kind] : []);
  function index(m){ m.by = {}; m.rec = {}; m.order = [];
    function at(code){ if (!m.by[code] && !m.rec[code]) m.order.push(code); }
    m.cases.forEach(function(k){ var code = k.code || String(k.id).split('/')[0]; at(code); (m.by[code] = m.by[code] || []).push(k); });
    // a reproduction's recorded rows: results that are no cases
    (m.recorded || []).forEach(function(r){ at(r.code); (m.rec[r.code] = m.rec[r.code] || []).push(r); });
    return m; }
  // The board's campaign is the newest open one.  A published campaign takes no new case, so cases added to
  // the board later are a campaign of their own (as the noise campaign's `extra` are): every other open
  // campaign under the same noise model and physics adds the cases the newest does not have, and each such
  // case keeps its own campaign for its task link and its kit (`campPts`).  A campaign under another model
  // adds nothing: the eight codes stand under one model.
  function merge(main){
    var m = index(main[0]), have = {}, a = m.model || {};
    m.cases.forEach(function(k){ have[k.id] = 1; });
    m.also = [];
    main.slice(1).forEach(function(o){
      var b = o.model || {}, n = 0;
      if (a.noise !== b.noise || a.physics !== b.physics) return;
      o.cases.forEach(function(k){ if (have[k.id]) return; have[k.id] = 1; k._m = o; n++;
        var code = k.code || String(k.id).split('/')[0]; (m.by[code] = m.by[code] || []).push(k); });
      if (n) m.also.push(o.id); });
    return m; }
  // A revision (qccd/official/campaigns.py, REVISIONS) compiles cases of the board's campaign again.  Its case
  // stands in the place of the case it revises once it has shots, and keeps its own campaign for its task link
  // and its kit (`campPts`); the case it revises stays (`_was`: the group "Helios, compiled ... ways" draws it,
  // and so does a variant nobody ran of the revised one).  The oldest revision is read first, so a later one
  // of the same case stands.
  function revise(m, revs){
    var ids = [m.id].concat(m.also), a = m.model || {};
    m.revised = [];
    revs.slice().reverse().forEach(function(o){
      var b = o.model || {}, n = 0;
      if (ids.indexOf(o.of) < 0 || a.noise !== b.noise || a.physics !== b.physics) return;
      o.cases.forEach(function(k){
        var code = k.code || String(k.id).split('/')[0], list = m.by[code] || [], i = 0;
        while (i < list.length && list[i].id !== k.id) i++;
        if (i === list.length || !(C.variants(k)[0].st.shots > 0)) return;     // no such case; or not sampled yet
        k._m = o; k._was = list[i]._was || list[i]; list[i] = k; n++; });
      if (n) m.revised.push({id: o.id, what: o.what || '', n: n}); });
    return m; }
  // `all`: every open campaign of OPEN_KINDS, the newest first (C.loadOpen)
  function take(all){
    var ms = ((all && all.open) || []).filter(function(m){ return m && ((m.cases || []).length || (m.recorded || []).length) && !m.closed; }),
        main = ms.filter(function(m){ return (m.kind || 'goal3') === 'goal3' && (m.cases || []).length; }),
        rep = ms.filter(function(m){ return !!RP.kind && m.kind === RP.kind; }),
        rev = ms.filter(function(m){ return !!RV.kind && m.kind === RV.kind && (m.cases || []).length; });
    // a closed campaign's numbers are not drawn: the page keeps the archive until one is open
    if (!main.length && !rep.length && !REP.length) return;
    var sig = main.concat(rev, rep).map(function(m){ return m.id + '|' + (m.recorded || []).length + '|' + JSON.stringify(m.cases.map(function(k){ return [k.id, k.pool]; })); }).join('\n');
    if (sig === SIG) return;
    var held = tip.style.display === 'block' || document.getElementById('g3-panels').contains(document.activeElement) ||
               document.getElementById('g3-repro').contains(document.activeElement) ||
               !!(document.getElementById('g3-routers') && document.getElementById('g3-routers').contains(document.activeElement));
    if ((CAMP || REP.length) && held) return;      // the next read draws it
    SIG = sig;
    if (all.list) C.overall(document.getElementById('g3-progress'), all.list, 'tasks/'); else progress();
    if (main.length) { CAMP = revise(merge(main), rev); document.getElementById('g3-tasks').hidden = false; }
    REP = rep.map(index);
    draw(cur); repro(); routers();
  }
  // the main progress bar, read when the page opens and again whenever a campaign's numbers changed
  function progress(){ C.getJSON(API + '/campaigns?kind=all').then(function(d){
    C.overall(document.getElementById('g3-progress'), d, 'tasks/'); }, function(){}); }
  function reread(){ if (!document.hidden) C.loadOpen(API, OPEN_KINDS).then(take, function(){}); }
  if (typeof fetch === 'function' && C) {
    C.loadOpen(API, OPEN_KINDS).then(take, function(){});
    setInterval(reread, REFRESH_MS);
    document.addEventListener('visibilitychange', reread);
  }
})();
"""


def _gs_words(d: dict) -> str:
    """The gate sets the reference points are compiled to, in qccd.ir.gate_sets' words."""
    from ..ir import gate_sets
    sets = sorted({g for c in d["codes"] for g in c.get("gate_sets") or ["ms"]})
    return " and ".join(f"{gate_sets.ENTANGLER[g]} gate set ({', '.join(gate_sets.NATIVE[g])})" for g in sets)


def _decoders(d: dict) -> str:
    """Which decoder decodes which codes, in one sentence: "the surface codes by PyMatching 2 (...)"."""
    by: dict = {}
    for c in d["codes"]:
        by.setdefault(c.get("decoder") or "", []).append(c["short"])
    return "; ".join(f"{_e(', '.join(codes))} by {_e(label)}" for label, codes in by.items() if label)


def page(PAGE: str, STYLE: str) -> str | None:
    """board/goal3/index.html, or None when this build has no Goal 3 release."""
    d = data()
    if d is None:
        return None
    from . import goal3_costs, goal3_ladder, leaderboard
    cav = "".join(f"<li><b>{_e(f)}*</b> {_e(t)}.</li>" for f, t in d["caveats"].items())
    # each family's own set, as the table's heads name them (a family keeps one set on every code)
    sets_of: dict = {}
    for c in d["codes"]:
        for f, F in ((c.get("rules") or {}).get("fams") or {}).items():
            sets_of.setdefault(f, F["set"])
    known = (d.get("rules") or {}).get("sets", {})

    def set_link(n: str) -> str:
        return f'<a href="../../rules/#set-{_e(n)}">{_e(known[n]["title"] if n in known else n)}</a>'
    own = "; ".join(f"{_e(f)} by {set_link(sets_of[f])}" for f in d["families"] if f in sets_of)
    boards = sorted({c["rules"]["board"] for c in d["codes"] if c.get("rules")})
    tries = "".join(f'<div class="g3-try" data-task="{_e(c["task"])}" hidden>'
                    + leaderboard.board_block(c["task"], c["title"], live=False, root="../../").replace(
                        "Coloured dots are submitted designs", "Diamonds are submitted designs") + "</div>"
                    for c in d["codes"])
    fams = ("<tr><td>Grid</td><td>the default QCCD machine: a &times; b X-junctions with a trap on every rail "
            "between them, every ion shuttled by itself through the junctions, under this website&rsquo;s standard "
            "rules</td><td>a, b</td></tr>"
            "<tr><td>C2LR</td><td>Cx &times; Cy cells, an X-junction and two legs each, one crystal per leg; "
            "crystals move only by swap-or-stay steps, one direction bit a leg (Yb-Ba, the demonstrated diagonals)</td>"
            "<td>Cx, Cy</td></tr>"
            "<tr><td>WISE</td><td>Cx &times; Cy cells, a junction zone and h gate zones each; parallel switched swaps, "
            "each pair exchanging its two ions in one step, in the space between its two zones, one parity and one "
            "kind of operation across the chip in a "
            "step, and every layer pays for its shims</td><td>h, Cx, Cy</td></tr>"
            "<tr><td>Cyclone</td><td>one ring of x traps of up to n ions, L-shaped junctions at its corners; the data "
            "stands still and the ancillas rotate in lockstep, an ancilla swapping its way to its trap&rsquo;s edge "
            "before it leaves; every trap holds the same number of ions, spare ions filling a trap that would be "
            "short</td><td>x, n &le; 30</td></tr>"
            "<tr><td>Helios</td><td>Quantinuum Helios&rsquo;s published floorplan: an 82-site storage ring that "
            "turns, one X junction, two caches and eight two-ion operation zones</td><td>fixed</td></tr>"
            "<tr><td>Conveyor</td><td>data traps that stand still beside one or two conveyor loops that carry the "
            "ancillas; a loop turns as one, every ion on it carried the same way, and the ancillas hop into the traps "
            "they face to gate</td><td>data traps, loops</td></tr>")
    from . import paper
    from ..qec import precision

    def h2(sid: str, n: int, title: str) -> str:
        ref = paper.REF.get(sid) or ""
        # the number and the paper's reference stand outside the heading's text, which the contents rail prints
        return (f'<h2 id="{sid}" data-n="{n}">{title}</h2>' + (f'<p class="g3-ref">{_e(ref)}</p>' if ref else ""))

    N = d["noise"]
    sections = (("breakeven", "Break-even"),
                ("results", "Time per round and logical error rate"), ("gap", "What a uniform noise model misses"),
                ("speed", "The shuttling speed"), ("model", "The error model"), ("methods", "Architectures, codes and rules"),
                ("reproduce", "Reproduce a point"), ("contribute", "Take part"))
    toc = "".join(f'<li><a href="#{sid}">{_e(t)}</a>'
                  + (f'<small>{_e(paper.REF[sid].removeprefix("Paper "))}</small>' if paper.REF.get(sid) else "") + "</li>"
                  for sid, t in sections)
    rq = "".join(f'<a href="#{sid}"><b>{_e(k)}</b>{_e(q)}<span>{_e(dict(sections)[sid])} &rarr;</span></a>'
                 for k, q, sid in paper.QUESTIONS)
    chips = (f'<span><b>{len(d["codes"])}</b> QEC codes</span><span><b>{len(d["families"])}</b> architecture families</span>'
             f'<span>noise <b>{_e(goal3_costs.NOISE_ID)}</b></span><span>rails at <b>{goal3_costs.SPEED_M_S:g} m/s</b></span>'
             f'<span>compared from <b>{COMPARE_ERRORS}</b> logical errors</span>')
    # the noise panel: the full model, then the full model with one factor off, a choice a factor, grouped
    def one(m: dict) -> str:
        return (f'<label title="{_e(m["about"])}"><input type="radio" name="g3-nz-p" value="{_e(m["k"])}" '
                f'data-f="{_e(m["f"])}" data-hint="goal3:factor"><span>{_e(m["name"])}</span></label>')
    groups = "".join(
        ('<fieldset class="tr">' if g in ("time", "heat") else "<fieldset>") + f'<legend>{_e(title)}</legend>'
        + "".join(one(m) for m in N["off"] if m["g"] == g) + "</fieldset>" for g, title in N["groups"])
    sh = N["shuttling"]

    # uniform noise's probabilities, as chips inside its card: the first is the one a click on the card shows
    uni = "".join(f'<label><input type="radio" name="g3-nz-u" value="{_e(k)}" data-hint="goal3:uniform-p"'
                  f'{" checked" if i == 0 else ""}>{_e(lab.removeprefix("Uniform ").removesuffix(", on the logical circuit"))}</label>'
                  for i, (k, lab) in enumerate(N["uniform"]))
    again = "".join(f'<label><input type="radio" name="g3-nz-p" value="{_e(k)}" data-hint="goal3:recompile">'
                    f"<span>{_e(lab)}</span></label>" for k, lab in N["recompile"])
    fast = "".join(f'<label><input type="radio" name="g3-nz-p" value="{_e(k)}" data-hint="goal3:speed">'
                   f"<span>{_e(lab)}</span></label>" for k, lab in N["speed"])
    noise_panel = (
        '<div class="g3-nz" id="g3-noise-l" hidden>'
        '<p class="g3-nz-say">The full model charges every factor; uniform noise is what a resource estimate '
        "takes in its place. To see what one factor costs, switch that one off: each choice is its own circuit, "
        "sampled on its own, and the factors have no order. A factor cannot be shown alone: shuttling&rsquo;s "
        "time and heat cost nothing until idling and the gates are charged.</p>"
        '<div class="g3-nz-two">'
        '<label class="g3-nz-one"><input type="radio" name="g3-nz-p" value="full" data-hint="goal3:full" checked>'
        "<span><b>Full model</b><small>Every factor on: the model every case is graded by.</small></span></label>"
        '<div class="g3-nz-one"><label><input type="radio" name="g3-nz-p" value="uniform" data-hint="goal3:uniform">'
        "<span><b>Uniform noise</b><small>One error probability on every operation of the code&rsquo;s logical "
        "circuit, and no shuttling: the model a resource estimate takes.</small></span></label>"
        f'<div class="g3-nz-chips" role="radiogroup" aria-label="Uniform noise: the probability">{uni}</div></div>'
        "</div>"
        '<p class="g3-nz-sub">Or the full model with one factor switched off:</p>'
        f'<div class="g3-nz-grid">{groups}</div>'
        f'<label class="g3-nz-one tr" title="{_e(sh["about"])}"><input type="radio" name="g3-nz-p" '
        f'value="{_e(sh["k"])}" data-hint="goal3:shuttling"><span><b>{_e(sh["name"])}</b>'
        "<small>Its seven factors off together: transport takes no time and leaves no heat.</small></span></label>"
        f'<fieldset class="re"><legend>Or compiled again without heat</legend>{again}</fieldset>'
        f'<fieldset class="re"><legend>Or compiled again with the rails at another speed (the study: '
        f'{goal3_costs.SPEED_M_S:g} m/s)</legend>{fast}</fieldset>'
        '<p class="g3-nz-now" id="g3-nz-now" aria-live="polite"></p></div>')
    gname = dict(N["groups"])
    # break-even's two sentences, with the graded model's own numbers where this build can describe it
    be = (d.get("breakeven") or {}).get(d.get("noise_id"))
    be_lead = (
        '<p class="g3-lead">A design is beyond break-even when its logical error rate per round and per logical qubit '
        "is below the error of the physical two-qubit gate it is built from"
        + (f': <span id="g3-be-p">{_sci(be["p"])}</span> under <span id="g3-be-noise">{_e(be["noise"])}</span> '
           f'(<span id="g3-be-r">{_sci(be["r_2q"])}</span> of depolarizing error and '
           f'<span id="g3-be-leak">{_sci(be["leak_2q"])}</span> of leakage)' if be else "") +
        ". It counts as beyond only when the whole 95% interval of its rate is below that line, and its margin is "
        "the gate&rsquo;s error over its rate.</p>")
    factor_rows = "".join(f'<tr><td>{_e(f["lab"])}</td><td class="g">{_e(gname[f["g"]])}</td><td>{_e(f["about"])}</td></tr>'
                          for f in N["factors"])
    body = (
        '<p class="g3-kick"><a href="../">QEC</a> &rsaquo; <a href="../memory/#studies">QEC Memory</a> &middot; Study</p>'
        f"<h1>{_e(paper.TITLE)}</h1>"
        '<p class="sub">Each fixed QEC code on every QCCD architecture family, at every size its rules allow: '
        "compiled, checked, timed and sampled under one hardware error model.</p>"
        # the main progress bar: of every data point the open campaigns ask for, the share that is finished
        '<div class="g3p" id="g3-progress" hidden></div>'
        f'<div class="g3-rq">{rq}</div><div class="g3-chips">{chips}</div>'
        f'<ol class="toc g3-toc">{toc}</ol>'
        '<div class="g3" id="g3">'
        # ---------------------------------------------------------------- 1 break-even
        + h2("breakeven", 1, "Break-even") + be_lead +
        '<p class="g3-besum" id="g3-be-sum" aria-live="polite"></p>'
        '<div class="g3-panels" id="g3-be-chart"></div>'
        '<div class="g3-key" id="g3-be-key" hidden></div>'
        '<details id="breakeven-pairs" hidden><summary>Each code on each family: its best margin</summary>'
        '<p class="g3-dlnote">The margin of the family&rsquo;s lowest-rate design of the code, and whether it is '
        'beyond break-even (<span class="g3r-ok">&#10003;</span>), not beyond (<span class="g3r-bad">&#10007;</span>) or '
        'open (<span class="g3r-part">&#9680;</span>). A margin opens its design&rsquo;s page.</p>'
        '<div id="g3-be-pairs"></div></details>'
        "<details><summary>How break-even is computed</summary>"
        "<p>A round of a memory experiment fails when either of its two memories does (the Z basis or the X), so a "
        "code&rsquo;s rate per round is p<sub>L</sub> = 1 &minus; (1 &minus; p<sub>Z</sub>)(1 &minus; p<sub>X</sub>). "
        "A code with k logical qubits is compared by one of them: p<sub>1</sub> = 1 &minus; (1 &minus; "
        "p<sub>L</sub>)<sup>1/k</sup>, with k = 1 for the surface and colour codes, 12 for BB [[72,12,6]] and 16 for "
        "HGP [[58,16,3]].</p>"
        "<p>The line is the error of one physical two-qubit gate, read from the noise model&rsquo;s own settings: its "
        "depolarizing error and its leakage, for a gate on cold ions. A design whose logical qubit fails less often in "
        "a whole round of error correction than one such gate does is beyond break-even. The verdict is by the "
        "interval: beyond when the upper end of the rate&rsquo;s 95% interval is below the line, not beyond when its "
        "lower end is above, and open in between. The margin is the gate&rsquo;s error over p<sub>1</sub>, so 10&times; "
        "is a logical qubit ten times better than the gate.</p>"
        "<p>On each code&rsquo;s own chart of the logical error rate, below, the same line is drawn at the rate of the "
        "whole block, 1 &minus; (1 &minus; p)<sup>k</sup>, and it is drawn only under the full model: a ladder rung "
        "with a factor switched off is not the machine&rsquo;s gate.</p></details>"
        # ---------------------------------------------------------------- 2 results
        + h2("results", 2, "Time per round and logical error rate") +
        '<p class="g3-lead">Pick a code. Each family&rsquo;s best point is in colour and named, every other size '
        "is grey, and a click on any point opens its page: the ions moving, the program, the rules and the noise.</p>"
        '<div class="g3-tabs" id="g3-tabs" role="tablist" aria-label="Code"></div>'
        '<p class="g3-code" id="g3-code"></p>'
        '<p class="g3-camp" id="g3-camp" hidden><span id="g3-camp-text"></span> '
        '<label id="g3-variant-l" hidden>Show: <select id="g3-variant" data-hint="goal3:variant"></select></label> '
        '<label><input type="checkbox" id="g3-archive" data-hint="goal3:archive"> '
        "Show the archive (one computer, 2026-11)</label></p>"
        '<details><summary>About this code</summary><p id="g3-about"></p></details>'
        '<h3 id="noise">Noise model: the full model, uniform noise, and one factor at a time</h3>'
        + noise_panel +
        '<h3 id="charts">The two charts</h3>'
        '<div class="g3-panels" id="g3-panels"></div>'
        '<div class="g3-key">'
        '<span><svg width="12" height="12"><circle cx="6" cy="6" r="5" fill="#1f5bb5"/></svg>best in its family</span>'
        '<span><svg width="12" height="12"><circle cx="6" cy="6" r="4" fill="#8f8e88"/></svg>every other size</span>'
        '<span><svg width="12" height="12"><path d="M6 0.5l5.5 5.5-5.5 5.5-5.5-5.5z" fill="#8f8e88"/></svg>'
        "submitted entry</span>"
        '<span id="g3-key-camp" hidden>'
        '<span><svg width="12" height="12"><circle cx="6" cy="6" r="4.5" fill="#1f5bb5"/></svg>finished</span> '
        '<span><svg width="12" height="12"><circle cx="6" cy="6" r="4" fill="#fff" stroke="#1f5bb5" stroke-width="2"/></svg>'
        "unfinished: hover for its progress</span> "
        '<span><svg width="16" height="16"><circle cx="8" cy="8" r="3.5" fill="#fff" stroke="#8f8e88" stroke-width="2"/>'
        '<circle cx="8" cy="8" r="7" fill="none" stroke="#b42318" stroke-width="1.5" stroke-dasharray="2.5 2"/></svg>'
        "disputed</span></span>"
        '<span id="g3-key-people" hidden></span>'
        '<span><svg width="12" height="14"><line x1="6" y1="1" x2="6" y2="13" stroke="#8f8e88" stroke-width="2"/></svg>'
        "95% interval</span>"
        '<span><svg width="12" height="14"><line x1="6" y1="1" x2="6" y2="13" stroke="#8f8e88" stroke-width="2" '
        f'stroke-dasharray="3 2.5"/></svg>preliminary: under {COMPARE_ERRORS} logical errors</span>'
        '<span id="g3-key-be" hidden><svg width="18" height="12"><rect x="0" y="0" width="18" height="7" class="be-sh"/>'
        '<line x1="0" x2="18" y1="7" y2="7" class="be-ln"/></svg>the physical two-qubit gate&rsquo;s error; shaded above '
        'it: not beyond <a href="#breakeven">break-even</a></span></div>'
        '<p class="g3-std" id="g3-std"></p>'
        '<h3 id="best">Each family&rsquo;s best</h3>'
        '<p class="g3-dlnote">The fastest and the lowest-rate point of each family. Each button downloads the '
        "point&rsquo;s kit: its circuit, machine, hardware program, noisy stim circuit and the script that samples "
        'it again. Every other size is under <a href="#every-point">Every point</a>.</p>'
        '<div id="g3-table"></div>'
        '<details id="g3-decbox" hidden><summary>A second decoder, tried on the same shots: beam search</summary>'
        '<div id="g3-dec"></div></details>'
        # the reproduced experiments, a group of their own after the eight codes: empty, and so not on the
        # page at all, until a campaign of that kind is open (the script's `repro`)
        '<div class="g3-repro" id="g3-repro" hidden></div>'
        # Helios compiled other ways: recorded rows beside the campaign's (`_routers`), a group of their own
        + _routers_html(d.get("routers"), {c["code"]: c["short"] for c in d["codes"]})
        # ---------------------------------------------------------------- 2 the gap a uniform model leaves
        + goal3_ladder.SECTION.replace("__GAP_REF__", _e(paper.REF["gap"])).replace("__LEAKAGE__",
                                                                                       goal3_ladder.leakage_note())
        .replace("__SAMPLING__", goal3_ladder.sampling_note())
        # ---------------------------------------------------------------- 3 the shuttling speed
        + h2("speed", 4, "The shuttling speed") + goal3_ladder.SPEED_SECTION
        # ---------------------------------------------------------------- 4 the error model
        + h2("model", 5, "The error model") +
        f'<p class="g3-lead">Every point runs under the Helios-based model {_e(goal3_costs.NOISE_ID)} on '
        f'{_e(goal3_costs.PHYSICS_ID)}, rails at {goal3_costs.SPEED_M_S:g} m/s. The <a href="#noise">noise panel</a> '
        "shows it whole, and with one of these factors switched off at a time (gate errors and preparation, "
        "reset and readout stay on).</p>"
        f'<div class="tw"><table class="g3-fac"><tr><th>factor</th><th>group</th><th>what is charged</th></tr>{factor_rows}'
        "</table></div>"
        + goal3_costs.section() +
        "<details><summary>What is held the same for every family</summary>"
        "<p>Where the model has no number for an architecture, the architecture&rsquo;s own time and heat come from "
        "the team&rsquo;s transport deck and its feedback. Every family heats, and cools by the same rule and time. "
        "A laser step reaches one chain position, in every family. A memory is the code&rsquo;s Z memory and then "
        "its X memory on the same ions, d rounds each, so a round fails when either memory does.</p></details>"
        # ---------------------------------------------------------------- 4 architectures, codes, rules
        + h2("methods", 6, "Architectures, codes and rules") +
        '<h3 id="architectures">The six architecture families</h3>'
        f'<div class="tw"><table><tr><th>family</th><th>the machine</th><th>swept</th></tr>{fams}</table></div>'
        f'<details><summary>What the starred families cannot show yet</summary><ul>{cav}</ul></details>'
        '<h3 id="compile">Codes, compilation and decoding</h3>'
        '<p class="g3-lead">The circles are the reference sweep: each family at every size the deck allows, '
        "compiled by its own baseline compiler, which keeps the circuit&rsquo;s gate order. The diamonds are entries "
        "submitted to the official server.</p>"
        f"<p>Every reference point is compiled to the {_e(_gs_words(d))}, unless its row names another set, "
        f"and every entry names its own. Decoders: {_decoders(d)}.</p>"
        '<h3 id="rules">Rules, and the sizes that failed</h3>'
        '<p class="g3-lead">Each family is judged by the rule set of its machine&rsquo;s paper, without the Lean '
        "certificate step; a submitted entry by the set it declares. A size counts as failed when its compiler "
        "refused it or its program broke a rule.</p>"
        '<details id="failed"><summary>The sizes that failed, and why</summary><div id="g3-failed"></div></details>'
        "<details hidden><summary>The rules each submission is judged by</summary>"
        "<p>Every submission is judged by its own rule set, as each paper is on the "
        '<a href="../../reproduce/">Reproduce</a> page. Each family of the reference sweep is one submission, '
        "its sizes together, and its machine&rsquo;s paper gives its set: "
        f"{own}. A submitted entry is "
        "judged by the set it declares, or by the board&rsquo;s ("
        + ", ".join(set_link(n) for n in boards)
        + ") when it declares none. Every rule of any of these sets is a row.</p>"
        '<div id="g3-rules"></div>'
        "<p><small>✓ the rule holds on every size; ✗ it fails, on that many sizes; ◐ it holds on some sizes "
        "and does not apply to the others; · one of its rules that does not apply to a program (why is "
        "below the table); – not one of its rules. Each rule and each set is written out on the "
        '<a href="../../rules/">Rules</a> page.</small></p></details>'
        # ---------------------------------------------------------------- 5 reproduce
        + h2("reproduce", 7, "Reproduce a point") +
        '<p class="g3-lead">Every point has a kit: one zip with its circuit, machine, hardware program, the noisy '
        "stim circuit its rate was sampled from, and two Python scripts. Under a noise model that leaks "
        "(<code>qccd-noise@8</code> and later) the kit also holds <code>circuit.clifft</code>, the circuit Clifft samples, and "
        "the stim circuit is the decoder&rsquo;s prior, every leak folded into depolarization.</p>"
        '<div class="tw"><table class="g3-fac"><tr><th>command</th><th></th><th>what it does</th></tr>'
        "<tr><td><code>python run.py</code></td><td class=\"g\">sinter, every core (Clifft when the model "
        "leaks)</td><td>samples and decodes the "
        "stim circuit again with the point&rsquo;s budget and decoder: a fresh sample, compared with the published "
        "rate by its 95% interval</td></tr>"
        f"<tr><td><code>python run.py --errors {COMPARE_ERRORS}</code></td><td class=\"g\">sinter</td><td>goes on "
        f"until {COMPARE_ERRORS} logical errors, the precision standard (add <code>--shots N</code> for the room)</td></tr>"
        "<tr><td><code>python run.py --serial</code></td><td class=\"g\">one process, seeded</td><td>draws the "
        "published seed: the same errors in the same shots, with the same versions on the same kind of computer</td></tr>"
        "<tr><td><code>python regenerate.py</code></td><td class=\"g\">needs qccd</td><td>replays the program and "
        "rebuilds the stim circuit (and <code>circuit.clifft</code>); the time and the circuits come out "
        "exactly</td></tr></table></div>"
        '<p class="g3-std" id="g3-kit-age"><b>Kits built before 2026-12-12</b> (the campaigns up to '
        "<code>goal3-paper@6</code> and the archive&rsquo;s zips) carry the earlier <code>run.py</code>: it draws "
        "the published seed in one process, which is what <code>--serial</code> does now, stops at the kit&rsquo;s "
        "own count of logical errors, and takes neither <code>--errors</code> nor <code>--serial</code>.</p>"
        '<h3 id="precision">The precision standard</h3>'
        f'<p class="g3-lead">{_e(precision.words())}. A rate&rsquo;s interval is set by its logical errors, not its '
        "shots, so a point is sampled until it has them.</p>"
        '<div class="tw"><table class="g3-fac"><tr><th>logical errors</th><th>95% interval</th><th>used for</th></tr>'
        + "".join(f"<tr><td>{n:,}</td><td class=\"g\">&plusmn;{round(100 * precision.half_width(n))}% of the rate</td>"
                  f"<td>{_e(w)}</td></tr>"
                  for n, w in ((30, "a first look"), (100, "a quick run"),
                               (precision.SHARD_ERRORS, "one shard of a campaign sized by the case\u2019s rate; the target of "
                                                        "the campaigns up to goal3-paper@6"),
                               (COMPARE_ERRORS, "the standard: a rate may be ranked; a new campaign\u2019s target"),
                               (1000, "the noise runs sampled on one computer")))
        + "</table></div>"
        '<p>A campaign enforces it: a case is finished only when everyone&rsquo;s pooled results hold the '
        "campaign&rsquo;s target of logical errors from at least two people, and a campaign built to this standard "
        f'sizes each shard to count about {precision.SHARD_ERRORS} at the case&rsquo;s own rate. '
        '<a href="tasks/">The cases to sample are on the Tasks page &rarr;</a></p>'
        '<h3 id="every-point">Every point, with its numbers and files</h3>'
        '<details id="g3-reproduce" open><summary>Every point of this code</summary>'
        '<div id="g3-zips"></div></details>'
        # ---------------------------------------------------------------- 6 take part
        + h2("contribute", 8, "Take part") +
        # shown once the official server lists a campaign (docs/goal3-tasks.md)
        '<p class="g3-tasks" id="g3-tasks" hidden><a href="tasks/">Joint-contribution tasks &rarr;</a> '
        "Take a case of either experiment (every architecture under the full error model, or the noise model "
        "taken apart level by level), sample it on your own computer, and submit what it found. A case is finished "
        f"once it rests on enough logical errors (the goal is &plusmn;{round(100 * precision.half_width(precision.COMPARE_ERRORS))}%: "
        f"{precision.COMPARE_ERRORS}), from at least two people, with no result that disagrees: "
        '<a href="tasks/#finished">the three conditions</a>.</p>'
        f"{tries}</div>"
    )
    from ..ir import gate_sets
    from .goal3_tasks import SHARED_JS
    js = SHARED_JS + SCRIPT.replace("__LADDER_JS__", goal3_ladder.JS).replace("__POOL_MIN__", str(goal3_ladder.POOL_MIN)).replace("__GATE_SETS__", json.dumps(gate_sets.labels())).replace("__DATA__", json.dumps(d, separators=(",", ":")).replace("</", "<\\/"))
    hints = "<script>window.QCCD_HINTS = Object.assign(window.QCCD_HINTS || {}, " + json.dumps(HINTS) + ");</script>"
    out = PAGE.format(title=f"{paper.TITLE} - QCCD studio", style=STYLE,
                      extra_css=CSS + goal3_ladder.CSS + leaderboard.CSS, body=body)
    from . import battlepage
    # the page is board/goal3/index.html: two folders below the site's root
    return out.replace("</body>", hints + f"<script>{js}</script>" + leaderboard.script() + battlepage.picker(2)
                       + "</body>", 1)


#: what each control on the page does, for the hover card and the agent (data-hint)
HINTS = {"goal3:hrpage": {"t": "Open this row's page",
                         "d": "Open the design page of Helios compiled this way: the machine, the programme "
                              "against the circuit, its rules and its noise, one instruction at a time. The compare control "
                              "beside it plays it side by side with another row of the same code."},
         "goal3:hrdebug": {"t": "Debug", "d": "Open this row's programme in the Debug page with Helios's rule set: "
                                              "step through it, watch ions and places, and see every rule judged."},
         "goal3:hrkit": {"t": "Kit", "d": "Download this row's kit: its circuit, machine, hardware programme, noisy "
                                          "circuit and the script that samples it again."},
         "goal3:code": {"t": "Code", "d": "Show the two charts of this fixed QEC code: every architecture family at "
                                          "every size it was run at, and the submitted entries."},
         "goal3:variant": {"t": "Show", "d": "Draw one variant of the campaign's cases: each case's reference (the MS gate "
                                            "set with its own decoder), or one gate set and decoder that people ran; a case "
                                            "nobody ran in it is left out."},
         "goal3:full": {"t": "Full model", "d": "Every factor of the paper's error model on: the model every case is "
                                               "graded by, and the one the other choices are compared with."},
         "goal3:factor": {"t": "One factor off",
                          "d": "The full model with this one factor switched off and every other factor on. The charts "
                               "and tables then show every case under it, from that model's own runs: against the full "
                               "model, what this factor costs each architecture."},
         "goal3:shuttling": {"t": "All of shuttling off",
                             "d": "The full model with every shuttling factor off at once: transport takes no time and "
                                  "leaves no heat. Against the full model, what shuttling costs each architecture."},
         "goal3:uniform": {"t": "Uniform noise",
                           "d": "The model a resource estimate takes: one error probability on every operation of the "
                                "code's logical circuit, and no shuttling. It sees no machine, so every architecture "
                                "gets the same rate: against the full model, what such an estimate misses."},
         "goal3:uniform-p": {"t": "Uniform noise: the probability",
                             "d": "Which uniform model the charts show: one probability everywhere (0.001, 0.0001, or "
                                  "the Helios two-qubit gate's), or each operation's own table probability. Picking "
                                  "one shows uniform noise."},
         "goal3:recompile": {"t": "Compiled again without heat",
                             "d": "The case compiled again for a machine whose transport leaves no heat, or that has no "
                                  "heat at all, so it cools less: what a fixed program cannot show. Cooling also brings "
                                  "a leaked ion back, so with fewer coolings leaks last longer."},
         "goal3:speed": {"t": "Another shuttling speed",
                         "d": "Every case compiled again with its rails run at this speed instead of the study's, under the "
                              "full model: the charts then show each case's own time per round and rate at that speed (MS)."},
         "goal3:ladcode": {"t": "Code", "d": "The noise model one factor at a time: every code side by side, or one "
                                             "code at full size with its cases and its table."},
         "goal3:spdcode": {"t": "Code", "d": "The shuttling speed: every code side by side, a line a family, or one code "
                                             "with every case it was compiled for and every case at every speed as a table."},
         "goal3:spdplot": {"t": "Plot", "d": "What every code's panel shows against the shuttling speed: the logical error "
                                             "rate per round, or the time per syndrome round."},
         "goal3:spdopen": {"t": "Every case", "d": "Open this code's shuttling speed with every case, not only each "
                                                   "family's best."},
         "goal3:spdtask": {"t": "Sample a speed case", "d": "The joint-contribution tasks page, open on the noise campaign: "
                                                           "its level 4 is the shuttling speed."},
         "goal3:ladopen": {"t": "Full size", "d": "Open this code at full size, with its cases and its table."},
         "goal3:ladcase": {"t": "Case", "d": "Take apart one case of this code, in either gate set: what each factor "
                                             "multiplies its rate by, and every run as a table. The default draws each "
                                             "family's fastest MS case together."},
         "goal3:reprotask": {"t": "The reproduction's tasks",
                             "d": "The joint-contribution tasks page, open on a campaign of the reproduced "
                                  "experiments: claim a case, sample it and submit the result. Where the campaign's "
                                  "rows are recorded ones, nobody takes them: the page has their circuits and the "
                                  "script that samples them, to download."},
         "goal3:archive": {"t": "Show the archive (one computer, 2026-11)",
                           "d": "Draw the reference sweep's rates, each point sampled once on one computer, instead of "
                                "the campaign's rates pooled from everyone's results."}}
