"""Helios, compiled other ways: recorded rows beside the campaign's Helios rows on the Goal 3 page.

The user, 2026-12-27: "We don't replace, instead we show every results on website, with animation (Must be
debuggable) and necessary explanation."  So the campaign's rows stay, and the same circuits on the same machine
stand beside them compiled by the campaign's router with leg storage and background cooling, by a dedicated
scheduler, and by that scheduler as validated against Helios's experiments, which is in the repository and is
judged by helios-shift (goals/goal3/helios_routers.py writes goals/goal3/helios_routers.json; qccd/site/goal3.py
draws it).

These tests hold the file and the page to what the page says of the rows: every row's programme holds its rule
set, every row opens a page the Debug page lists, a rate is the campaign's kind of rate, the campaign's own
numbers are not touched, and no row is counted among the campaign's points.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GOAL = ROOT / "goals" / "goal3"
sys.path.insert(0, str(GOAL))

DOC = json.loads((GOAL / "helios_routers.json").read_text(encoding="utf-8"))


def test_every_row_is_a_clean_programme_of_the_campaign_s_point_with_its_own_page():
    import helios_routers as H
    from families import RULES, SCHEDULER_RULES
    pages = json.loads((GOAL / "pages.json").read_text(encoding="utf-8"))
    assert DOC["point"] == H.POINT == "helios98" and set(DOC["ways"]) == set(H.WAYS)
    seen = set()
    for r in DOC["rows"]:
        assert r["way"] in H.WAYS and r["code"] in H.CODES and (r["code"], r["way"]) not in seen
        seen.add((r["code"], r["way"]))
        # the scheduler in the repository is judged by its own set (the deck's rules and the re-cool's)
        mine = SCHEDULER_RULES["Helios"] if "scheduler" in H.ASKS.get(r["way"], {}) else RULES["Helios"]
        assert r["rules_failed"] == [] and r["rule_set"] == mine
        # the same physics and noise model as the campaign's row of the code
        final = [json.loads(ln) for ln in (GOAL / "results" / "final" / f"{r['code']}.jsonl").read_text(
            encoding="utf-8").splitlines() if ln.strip()]
        base = next(x for x in final if x["family"] == "Helios" and x.get("gate_set", "ms") == "ms")
        assert (r["noise"], r["physics"], r["release"]) == (base["noise"], base["physics"], base["release"])
        # another programme, not the campaign's
        assert r["stim_sha256"] != base["stim"]["sha256"] and r["T_round_ms"] < base["T_round_ms"]
        # its page: its own file beside the campaign's, registered where the site and the Debug page read
        stem = H.WAYS[r["way"]]["stem"]
        assert r["page"] == f"{r['code']}/{stem}.html" and stem != H.POINT
        m = pages[r["code"]][stem]
        assert m["page"] == r["page"] and m["rules_failed"] == [] and m["status"] == "prepared"
        # a page judged by another set than Helios's own names it, for the Debug page
        assert m.get("rule_set") == (mine if mine != RULES["Helios"] else None)
        assert pages[r["code"]][H.POINT]["page"] == f"{r['code']}/{H.POINT}.html"       # the campaign's, untouched
    assert seen, "no row"


def test_a_rate_is_the_campaign_s_kind_of_rate():
    from qccd.qec.decode import per_round, wilson
    from qccd.qec.precision import COMPARE_ERRORS
    for r in DOC["rows"]:
        ler = r.get("ler")
        if not ler:
            continue
        lo, hi = wilson(ler["errors"], ler["shots"])
        assert ler["per_round"] == pytest.approx(per_round(ler["errors"] / ler["shots"], ler["rounds"]), rel=1e-12)
        assert ler["per_round_lo"] == pytest.approx(per_round(lo, ler["rounds"]), rel=1e-12)
        assert ler["per_round_hi"] == pytest.approx(per_round(hi, ler["rounds"]), rel=1e-12)
        assert ler["rounds"] == int(re.search(r"\d+", r["code"]).group())
        # sampled to the precision standard, as a campaign case is
        assert ler["errors"] >= COMPARE_ERRORS, (r["code"], r["way"])


def test_the_campaign_s_own_numbers_are_copied_not_changed():
    for code, c in DOC["campaign_rows"].items():
        final = [json.loads(ln) for ln in (GOAL / "results" / "final" / f"{code}.jsonl").read_text(
            encoding="utf-8").splitlines() if ln.strip()]
        base = next(x for x in final if x["family"] == "Helios" and x.get("gate_set", "ms") == "ms")
        assert c["T_round_ms"] == pytest.approx(base["T_round_ms"], rel=1e-9)
        assert set(DOC["others"][code]) == {"Grid", "C2LR", "WISE", "Cyclone", "Conveyor"}


def test_the_page_draws_the_group_and_counts_the_rows_nowhere():
    from qccd.site import goal3, shell
    d = goal3.data()
    hr = d["routers"]
    assert hr["id"] == "helios-routers" and hr["rules"] == "helios-deck" and hr["campaign"]
    assert hr["n"] == len(DOC["ways"]) == 3 and hr["heading"] == "Helios, compiled three other ways"
    assert hr["other_rules"] == ["helios-shift"]
    by = {c["code"]: c for c in d["codes"]}
    rows = 0
    for c in hr["codes"]:
        assert c["code"] in by and c["base"]["t"] > 0
        for r in c["rows"]:
            if "t" not in r:
                continue                                    # not run: the page says so
            rows += 1
            assert r["u"].startswith(f"p/{c['code']}/helios98_"), "every row opens its page"
            assert r["t"] < c["base"]["t"]
            # only the validated scheduler's rows are judged by another set, and they say so
            assert r.get("rs") == ("helios-shift" if r["w"] == "validated" else None)
        # the code's own points, counts and charts know nothing of these rows
        assert not any(p["n"] != "helios98" and p["n"].startswith("helios98") for p in by[c["code"]]["points"])
        assert by[c["code"]]["counts"]["Helios"]["tried"] == 1
    assert rows == len(DOC["rows"])
    page = goal3.page(shell.PAGE, shell.STYLE)
    i = page.index('<div class="g3-hrs">')
    part = page[i:page.index("</details></div>", i)]
    assert f'<h3 id="{hr["id"]}">{hr["heading"]}</h3>' in part and 'id="g3-routers"' in part
    assert "compiled three other ways" in part and 'href="../../rules/#set-helios-shift"' in part
    # a row's Debug link opens it under the row's own rule set
    assert "encodeURIComponent(r.rs || HR.rules)" in goal3.SCRIPT
    # the site's words: a machine, never a device; no em dash; nothing about rank typed in (the script computes it)
    assert "device" not in part.lower() and "\u2014" not in part and "sixth" not in part
    for key in ("goal3:hrpage", "goal3:hrdebug", "goal3:hrkit"):
        assert key in goal3.HINTS and f"'{key}'" in goal3.SCRIPT
    # the script draws the table once the page opens and again when the campaign is read
    assert goal3.SCRIPT.count("routers();") == 2


def test_the_debug_page_offers_every_row():
    from qccd.site import debugpage
    listed = {r["u"]: r for r in debugpage.goal3_pages()}
    for r in DOC["rows"]:
        e = listed[f"board/goal3/p/{r['page']}"]
        assert e["s"] == r["rule_set"] and e["f"] == "Helios"
    assert {r["rule_set"] for r in DOC["rows"]} == {"helios-deck", "helios-shift"}


def test_the_sweep_compiles_helios_the_other_way_only_when_a_point_asks(monkeypatch, tmp_path):
    import sweep
    from qccd.compile import helios_router
    seen = []
    monkeypatch.setattr(helios_router, "compile_with_router", lambda *a, **k: seen.append(k) or (None, None))

    class Exp:
        qasm = ""
    sweep.compile_point({"generator": "helios", "gate_set": "ms"}, Exp, tmp_path / "a.json", tmp_path)
    sweep.compile_point({"generator": "helios", "gate_set": "ms", "background_cool": True}, Exp, tmp_path / "a.json", tmp_path)
    assert "background_cool" not in seen[0] and seen[1]["background_cool"] is True


def test_a_way_compiled_here_asks_the_sweep_for_it():
    """`compile CODE WAY`: the campaign's point with the way's flag, and nothing else changed."""
    import helios_routers as H
    import sweep
    assert set(H.ASKS) == {"legs", "validated"} and set(H.ASKS) < set(H.WAYS)
    legs, val = H.point("surface3", "legs"), H.point("surface3", "validated")
    assert legs["background_cool"] is True and "scheduler" not in legs
    assert val["scheduler"] is True and "background_cool" not in val
    for p in (legs, val):
        assert p["name"] == H.POINT and p["gate_set"] == "ms" and p["speed_m_s"] == sweep.FINAL_SPEED
    assert {k: v for k, v in legs.items() if k != "background_cool"} == {k: v for k, v in val.items() if k != "scheduler"}
