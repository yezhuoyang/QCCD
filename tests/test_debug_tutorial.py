"""The Debug page's tutorial (qccd/debug/panel/lessons.py) and the broken copies it teaches with
(qccd/debug/faults.py).

A lesson says what the checker will answer: "this rule fails on the good program", "the broken copy
breaks W2 and your rule". Every such sentence is played here against Goal 3 programs compiled the way
the sweep compiles them, through the same calls the page makes (break_program, Session.check), so a
lesson cannot promise a verdict the checker does not give.  And each fault must break the one rule it
is for, at the step it says, on a copy that still replays.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GOAL = ROOT / "goals" / "goal3"
for p in (ROOT, GOAL):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from qccd.debug import assertion_rules, open_documents  # noqa: E402
from qccd.debug.faults import FAULTS, break_program, faults_for  # noqa: E402
from qccd.ruleset import names, parse  # noqa: E402
from qccd.debug.panel import LESSONS, config  # noqa: E402
from qccd.site import debugpage as dp  # noqa: E402

DO_KEYS = {"open", "fault", "check", "write", "tab", "rview", "q", "go", "open_rule", "set"}
EXPECT_KEYS = {"open", "checked", "fails", "holds", "na", "at_failure", "step", "tab", "rview", "opened", "wrote"}
TABS = {"rules", "step", "learn", "watch", "breaks", "report"}
RVIEWS = {"check", "find", "learn", "words"}


# ------------------------------------------------------------------ the lessons, as data

def test_every_lesson_is_well_formed():
    """Ids unique; every step's action and expectation in the page's vocabulary; every rule a
    lesson writes parses; every broken copy is one the lesson's family can have; every lesson's
    Goal 3 program exists; a count it quotes ({n:ID}, {at:ID}) is of a rule some step makes fail."""
    ids = [l["id"] for l in LESSONS]
    assert len(ids) == len(set(ids)) >= 9
    sets = set(names())
    pages = dp.goal3_pages()
    g3 = {(r["c"], r["f"]) for r in pages}
    points = {(r["c"], r["p"]) for r in pages}
    families = set()
    for l in LESSONS:
        families.add(l["family"])
        assert l["set"] in sets, l["id"]
        assert (l["code"], l["family"]) in g3, f"{l['id']}: no Goal 3 {l['family']} program on {l['code']}"
        assert not l.get("point") or (l["code"], l["point"]) in points, f"{l['id']}: {l['point']} is not in the latest compile"
        failing = set()
        for n, st in enumerate(l["steps"], 1):
            where = f"{l['id']} step {n}"
            assert st.get("say"), where
            d, e = st.get("do") or {}, st.get("expect") or {}
            assert set(d) <= DO_KEYS and set(e) <= EXPECT_KEYS, where
            if d.get("open") == "broken":
                assert d["fault"] in faults_for(l["family"]), where
            if "tab" in d:
                assert d["tab"] in TABS, where
            if "rview" in d:
                assert d["rview"] in RVIEWS, where
            if d.get("write") == "rule":
                assert st.get("rule"), where
            if st.get("rule"):
                parsed = parse(assertion_rules(st["rule"]))
                assert parsed.rules, where
            failing |= set(e.get("fails") or ())
            for k, rid in re.findall(r"\{(n|at):(\w+)\}", st["say"]):
                assert rid in failing, f"{where}: quotes {rid}'s count before any step makes it fail"
    # every Goal 3 architecture is taught; broadcasting, odd-even and in-chain swaps among them
    assert {"C2LR", "WISE", "Cyclone", "Grid", "Conveyor"} <= families
    text = json.dumps(LESSONS)
    for word in ("broadcast", "odd-even", "in-chain swap", "Load", "Save"):
        assert word in text, word
    tags = {st.get("tag") for l in LESSONS for st in l["steps"]}
    assert {"a good rule", "a bad rule", "a bad program"} <= tags, "good and bad examples, of rules and of programs"


def test_the_page_carries_the_lessons_and_the_faults():
    public, guarded = dp.split_guarded(dp.catalogue([]))
    cfg = config(public, dp.PYTHON)
    assert [l["id"] for l in cfg["lessons"]] == [l["id"] for l in LESSONS]
    assert set(cfg["faults"]) == set(FAULTS)
    # the lessons' programs are for members: in their file, not in the page every visitor fetches
    assert not [r for r in cfg["catalogue"] if r["g"] == "Goal 3"]
    g3 = [r for r in guarded[dp.GUARDED["member"]] if r["g"] == "Goal 3"]
    assert g3 and all(r.get("c") and r.get("f") and r.get("p") for r in g3)
    assert all(r.get("s") in set(names()) for r in g3 if r.get("s"))


# ------------------------------------------------------------------ played on compiled programs

def _compile(family: str, tmp: Path):
    """A surface d=3 point of the family, compiled as Goal 3's sweep compiles it."""
    pytest.importorskip("stim")
    import boards
    import sweep
    from families import points_for
    exp = boards.experiment("surface3")
    lesson = next(l for l in LESSONS if l["family"] == family)
    meta = json.loads((GOAL / "codes" / "surface3_z" / "meta.json").read_text(encoding="utf-8"))
    pts = points_for(family, meta)
    # the lesson's point, else the family's first, as the page picks its program
    point = next((p for p in pts if p["name"] == lesson["point"]), pts[0] if pts else None)
    if point is None:
        pytest.skip(f"the sweep has no {family} point")
    work = tmp / family
    work.mkdir()
    arch_p = work / "device.arch.json"
    arch_p.write_text(json.dumps(sweep.device_doc(point, exp)), encoding="utf-8")
    try:
        cooled, _cert = sweep.compile_point(point, exp, arch_p, work)
    except Exception as exc:                    # Grid needs the released compiler
        pytest.skip(f"{family} does not compile here: {exc}")
    return arch_p.read_text(encoding="utf-8"), Path(cooled).read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def programs(tmp_path_factory):
    cache: dict = {}

    def get(family):
        if family not in cache:
            cache[family] = _compile(family, tmp_path_factory.mktemp(family.lower()))
        return cache[family]
    return get


def _play(lesson, arch, good) -> list[str]:
    """The lesson's steps as the page plays them: open, broken copy, Your rules, check, go."""
    s, which, mine, res, cur = None, None, "", None, None
    problems = []
    for n, st in enumerate(lesson["steps"], 1):
        d, e = st.get("do") or {}, st.get("expect") or {}
        if d.get("open") == "good":
            s, which, res = open_documents(arch, good, None), "good", None
        elif d.get("open") == "broken":
            b = break_program(arch, good, d["fault"], lesson["set"])
            s, which, res = open_documents(arch, b["program"], None), "broken", None
        if "write" in d:
            mine = st["rule"] if d["write"] == "rule" else d["write"]
        if d.get("check") == "mine":
            res = s.check(None, mine)
        elif d.get("check") == "all":
            res = s.check(lesson["set"], mine or None)
        v = {r["id"]: r["verdict"] for r in (res or {}).get("rules", [])}
        if d.get("go") == "failure":
            starts = sorted({f["step"] for r in res["rules"] for f in r.get("failures") or () if f.get("step")})
            cur = starts[0] if starts else None
        if "open" in e and e["open"] != which:
            problems.append(f"step {n}: {which} is open, the lesson expects {e['open']}")
        for k, want in (("fails", "fails"), ("holds", "holds"), ("na", "does not apply")):
            for rid in e.get(k) or ():
                if v.get(rid) != want:
                    problems.append(f"step {n}: {rid} {v.get(rid)}, the lesson says {want}")
        if e.get("at_failure") and not cur:
            problems.append(f"step {n}: there is no failure to go to")
        if "wrote" in e and e["wrote"] not in mine:
            problems.append(f"step {n}: Your rules lack {e['wrote']}")
    return problems


@pytest.mark.parametrize("lesson_id", [l["id"] for l in LESSONS])
def test_every_lesson_says_what_the_checker_answers(lesson_id, programs):
    lesson = next(l for l in LESSONS if l["id"] == lesson_id)
    arch, good = programs(lesson["family"])
    assert _play(lesson, arch, good) == []


@pytest.mark.parametrize("family", ["C2LR", "WISE", "Cyclone", "Conveyor"])
def test_every_fault_breaks_its_rule_where_it_says_and_the_good_program_keeps_it(family, programs):
    arch, good = programs(family)
    lesson = next(l for l in LESSONS if l["family"] == family)
    for fid in faults_for(family):
        f = FAULTS[fid]
        b = break_program(arch, good, fid, lesson["set"])
        assert b["rule"] == f.rule and b["fault"] == fid
        assert len(json.loads(b["program"])["instructions"]) <= len(json.loads(good)["instructions"])
        broken, kept = open_documents(arch, b["program"], None), open_documents(arch, good, None)
        own = None if b["judged_by"] == lesson["set"] else next(
            f'assert {r.id} "x"' + (f"\n  when {r.when_text}" if r.when_text else "") + ":\n" + r.text.rstrip().rstrip(";") + ";"
            for r in __import__("qccd.ruleset", fromlist=["catalogue"]).catalogue().rules if r.id == f.rule)
        args = (lesson["set"], None) if own is None else (None, own)
        hit = next(x for x in broken.check(*args)["rules"] if x["id"] == f.rule)
        assert hit["verdict"] == "fails", fid
        assert b["step"] in {x["step"] for x in hit["failures"]}, f"{fid}: the rule fails at the step the copy names"
        assert next(x for x in kept.check(*args)["rules"] if x["id"] == f.rule)["verdict"] == "holds", fid


def test_r42_sees_an_ancilla_leave_from_inside_its_chain(programs):
    """R42 (core since 2026-12-03, Cyclone's Y7 from 2026-12-01): an ion leaves its chain from its end.
    Cyclone's in-chain swap is a physical swap, an instruction of its own; R14 ranges over splits, and a
    Cyclone rotation is none.  `from_inside` reads the chain order the replay keeps."""
    arch, good = programs("Cyclone")
    r42 = 'assert R42x "y":\nforall o:transport. not from_inside(o);'
    r14 = 'assert R14x "r":\nforall m:splits. at_chain_end(m) or swap_paid(m);'
    s = open_documents(arch, good, None)
    assert s.check(None, r42)["failing"] == [] and s.check(None, "count(splits) = 0;")["failing"] == []
    assert any(i.get("type") == "swap" for i in json.loads(good)["instructions"]), "the router writes its swaps"
    b = break_program(arch, good, "unpaid", "cyclone-deck")
    t = open_documents(arch, b["program"], None)
    assert t.check(None, r42)["failing"] == ["R42x"]
    assert t.check(None, r14)["failing"] == [], "R14 cannot see it: that is why R42 judges every transport"
    # every rule set carries R42: the set itself fails the copy
    assert "R42" in t.check("cyclone-deck", None)["failing"]
    assert s.check("cyclone-deck", None)["failing"] == []
