"""The QEC page and the QEC Memory page: every board, every study, each with what it compares."""

from __future__ import annotations

import html

from .boardrows import FAMHEX, GREY, entry_ok, fam_color, proved, round_ms, short_name
from .shell import PAGE, STYLE


def board_index(ts: list[dict]) -> str:
    """One row per task: the ranked designs as bars coloured by family, the fastest verified
    one in green, refused and rule-failing ones called out, and the numbers that matter.

    Each row also carries its QEC clock cycle -- the round it ranks with the classical
    feedback loop composed onto it -- and the boards are compared that way in one section
    at the end (`qec_cycle`).

    The page is the QEC section's index (the user, 2026-12-14): its head, its two research lines, one
    co-design layer by layer and every code with its drawing (`qecpage`), then the two open
    benchmarks.  The studies and the memory boards are the QEC Memory page (`memory_index`)."""
    from . import boards, cowork, leaderboard, qec_cycle, qecpage
    rows_html, cycles = [], []
    _ids = leaderboard.board_ids()          # each board's release: the gate sets it takes
    # a memory board ranks by the logical error rate, not by the round's time: it is shown
    # in the memory section (boards.memory_section), with its own ranking, not as a time row
    for t in (t for t in ts if t.get("rank_by") != "ler_per_round"):
        rows = t["rows"]
        ok = [r for r in rows if r.get("status") == "ok" and round_ms(r) is not None]
        ok.sort(key=round_ms)
        sound = [r for r in ok if entry_ok(r) and proved(r)]
        best = sound[0] if sound else None
        refused = [r for r in rows if r not in ok]
        # the board shows the three fastest verified designs of each task; the task page has them all
        shown = (sound or ok)[:3]
        tmax = max((round_ms(r) for r in shown), default=1.0)
        fmt = (lambda v: f"{v:.2f} ms") if tmax < 100 else (lambda v: f"{v:.0f} ms")
        bars = []
        for i, r in enumerate(shown, 1):
            cls = "bar" + (" best" if r is best else "") + ("" if entry_ok(r) else " bad")
            name = html.escape(short_name(r))
            title = html.escape(r.get("title", ""))
            note = "" if entry_ok(r) else " &middot; rules failed"
            bars.append(f'<a class="{cls}" href="{t["id"]}/{r["page"]}" title="{title}">'
                        f'<span class="lbl"><span class="rank r{i}">{i}</span>{name}{note}</span>'
                        f'<span class="tr"><span class="fl" style="width:{100 * round_ms(r) / tmax:.1f}%;background:{fam_color(r.get("family", ""))}"></span></span>'
                        f'<span class="v">{fmt(round_ms(r))}</span></a>')
        rest = len(ok) - len(shown)
        ref = (f'<div class="refused">top {len(shown)} of {len(sound)} verified designs &middot; '
               f'<a href="{t["id"]}/">{rest} more on the task page &rarr;</a></div>' if rest > 0 else "")
        n_lean = sum(1 for r in ok if proved(r))
        n_bad = len(t.get("disqualified") or [])
        stats = (
            f'<div class="stat good"><span>fastest verified</span><b>{fmt(round_ms(best)) if best else "&ndash;"}</b>'
            f'<small>{html.escape(short_name(best)) if best else "none yet"}</small></div>'
            f'<div class="stat lean"><span>R10 passed</span><b>{n_lean}</b><small>of {len(ok)} that run it</small></div>'
            f'<div class="stat"><span>designs</span><b>{len(rows)}</b><small>{len(ok)} run the round</small></div>'
            f'<div class="stat{" warn" if (refused or n_bad) else ""}"><span>refused &middot; disqualified</span>'
            f'<b>{len(refused)} &middot; {n_bad}</b><small>{"by the compiler &middot; by the rules, not ranked" if (refused or n_bad) else "none"}</small></div>')
        # the QEC clock cycle of this board: the round it ranks, plus the classical loop
        # around it (qccd/site/qec_cycle.py, from qccd.analysis.feedback)
        cycles.append({"id": t["id"], "title": t["title"],
                       "round_us": ((round_ms(best) if best else None) or 0.0) * 1000.0, "n_data": t.get("n_data")})
        rows_html.append(
            f'<section class="task" id="{t["id"]}"><div><h2><a href="{t["id"]}/">{html.escape(t["title"])}</a></h2>'
            f'<p class="desc">{html.escape(t.get("description", ""))}</p>'
            # the native gate sets the board takes (every entry's own is a column of its list)
            + (f'<p class="desc">{html.escape(leaderboard.takes_words(_ids[t["id"]]["gate_sets"]))}</p>'
               if t["id"] in _ids else "")
            + f'<p class="more"><a href="{t["id"]}/">Open the ranking plot &rarr;</a></p></div>'
            f'<div><div class="bars">{"".join(bars)}</div>{ref}<div class="stats">{stats}</div>'
            f'{qec_cycle.board_block(round_ms(best) * 1000.0 if best else None)}'
            # take part: "Try your own design", and the people's submissions with who made them (leaderboard.py)
            f'{leaderboard.board_block(t["id"], t["title"])}</div></section>')
    legend = ('<div class="legend">' +
              "".join(f'<span><i style="background:{c}"></i>{f}</span>' for f, c in FAMHEX.items()) +
              f'<span><i style="background:{GREY}"></i>a loop without docks, a line, rails, or two loops</span>'
              '<span><i style="background:#0b7a4b"></i>fastest verified</span></div>')
    n_rounds = sum(1 for t in ts if t.get("rank_by") != "ler_per_round")
    n_designs = sum(len(t["rows"]) for t in ts if t.get("rank_by") != "ler_per_round")
    n_memory = len(_memory_cards(boards))
    codes = _study_codes()
    chips = ([f"<span><b>{len(codes)}</b> codes in the study</span>"] if codes else []) + [
        f"<span><b>{len(boards.GOALS)}</b> studies</span>",
        f"<span><b>{n_rounds}</b> syndrome-round boards, <b>{n_designs}</b> designs</span>",
        '<a href="#codes">The codes</a>', f'<a href="{boards.MEMORY_DIR}">{boards.MEMORY_TITLE}</a>',
        '<a href="#architecture">Architectures</a>', '<a href="#compiler">Compilers</a>',
        '<a href="noise/">The noise model</a>']
    c2lr = bool(boards.c2lr_section(ts))
    body = ('<div class="qe">' + qecpage.head(chips) + qecpage.lines(len(boards.GOALS), n_memory, _logic_count())
            + qecpage.strip() + qecpage.codes_section(ts) + "</div>" +
            f'<section class="lb-sec" id="architecture">{boards.benchmark_head("architecture")}'
            "<p class=\"sub\">Machines, compiled by the reference compiler and judged by every "
            "<a href=\"../rules/#set-standard\">rule</a>. The three fastest verified designs per board; "
            f"the <a href=\"{boards.MEMORY_DIR}#memory\">memory boards</a> rank by logical error rate"
            + (f", and the <a href=\"{boards.MEMORY_DIR}#c2lr\">C2LR boards</a> rank swap-or-stay lattices apart"
               if c2lr else "") + f", on the <a href=\"{boards.MEMORY_DIR}\">{boards.MEMORY_TITLE}</a> page.</p>"
            + legend + "".join(rows_html) +
            qec_cycle.board_section(cycles) +
            # the official leaderboard, read live from /official (qccd/site/cowork.py)
            cowork.board_section() + "</section>" +
            boards.compiler_section() + cowork.board_script()
            + leaderboard.script(t["id"] for t in ts if t["all_rows"])
            + qecpage.moved_script(ts))
    return PAGE.replace("<main>", '<main class="wide">', 1).format(
        title=f"{boards.INDEX_TITLE} - QCCD studio", style=STYLE,
        extra_css=qec_cycle.CSS + boards.CSS + boards.GOALS_CSS + leaderboard.CSS + qecpage.CSS, body=body)


def _memory_cards(boards) -> list:
    """The memory boards that are cards of the QEC Memory page: not a study's own (Goal 1's are one
    table, Goal 3's one page)."""
    return [b for b in boards.memory_boards() if not boards._goal1(b) and not boards._goal3(b)]


def _study_codes() -> list[str]:
    try:
        from . import goal3
        return goal3.codes()
    except Exception:                       # the study's releases are optional for a site build
        return []


def _logic_count() -> int:
    """The logical algorithms written on verified gadgets (the QEC index's second research line)."""
    try:
        from .gadgets import index_entries
        return sum(1 for r in index_entries()               # an algorithm's row, not the row of their index page
                   if str(r.get("u", "")).startswith("gadgets/algorithms/") and r.get("k") == "gadgets")
    except Exception:
        return 0


def memory_index(ts: list[dict]) -> str:
    """QEC Memory (board/memory/): the studies of quantum memories, each a card under its research
    title, and the open memory boards, ranked by logical error rate.  A page of the QEC section, one
    folder below its index: every link of the shared sections is written from there (`base`)."""
    from . import boards, leaderboard, paper, qecpage
    base = "../"
    codes = _study_codes()
    chips = [f"<span><b>{len(boards.GOALS)}</b> studies</span>"] + (
        [f"<span><b>{len(codes)}</b> codes in the study</span>"] if codes else []) + [
        f"<span><b>{len(_memory_cards(boards))}</b> memory boards</span>",
        '<a href="#studies">The studies</a>', '<a href="#memory">The memory boards</a>',
        f'<a href="{base}#codes">The codes</a>', f'<a href="{base}noise/">The noise model</a>']
    body = ('<div class="qe">' + qecpage.memory_head(chips) + "</div>"
            + boards.goals_section(leaderboard.goal_table(base), base, qecpage.code_links(base))
            + '<section class="lb-sec" id="boards" aria-label="The memory boards">'
            + boards.memory_section(ts, base) + boards.c2lr_section(ts, base) + "</section>"
            + leaderboard.script(t["id"] for t in ts if t["all_rows"]))
    return PAGE.replace("<main>", '<main class="wide">', 1).format(
        title=f"{boards.MEMORY_TITLE} - QCCD studio", style=STYLE,
        extra_css=boards.CSS + boards.GOALS_CSS + paper.CSS + leaderboard.CSS + qecpage.CSS, body=body)
