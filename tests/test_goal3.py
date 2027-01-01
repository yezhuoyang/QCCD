"""Goal 3 (goals/goal3/README.md): one code at a time, every architecture.

* its releases are the codes' Z-then-X memories, exactly what goals/goal3/boards.py builds,
  and they stay off Goal 1's ranking, which keeps every release that names no goal;
* the HGP builder (ours, goals/goal3/hgp_code.py) still builds the committed HGP circuits;
* every family's device is read back as that family (the official board sorts entries by it);
* the official board gives each entry its family, its time per round over both memories' rounds
  and its logical error rate per round;
* the site's Leaderboard keeps the Goal 3 boards off its Goal 1 table and memory-board cards, and
  board/goal3/ carries every code;
* board/goal3/'s table of rules judges each submission by its own rule set: every compiled point by
  its family's (goals/goal3/rules.json), and each column exactly that set's rules;
* a lattice compile that runs out of time tries compile's last rung alone (`mode="pieces"`), and
  nothing else does.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GOAL = ROOT / "goals" / "goal3"
for p in (ROOT, GOAL):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
pytest.importorskip("stim")

from qccd.official.service import OfficialService  # noqa: E402
from qccd.workspace.tasks import RELEASES_DIR, find_release, list_boards  # noqa: E402

CODES = ("surface3", "surface5", "surface7", "color3", "color5", "color7", "bb72", "hgp58")


@pytest.fixture
def svc(tmp_path):
    return OfficialService(f"sqlite:///{tmp_path / 'o.db'}", RELEASES_DIR, tmp_path / "artifacts")


def test_goal_3_releases_are_the_codes_z_then_x_memories():
    import boards
    for code in CODES:
        rel = find_release(boards.release_id(code))
        exp = boards.experiment(code)
        assert rel.manifest["goal"] == "goal3" and rel.manifest["qec"]["noise"] == boards.NOISE == "qccd-noise@9"
        assert rel.manifest["physics"]["pricing"] == "paper" and rel.manifest["physics"]["rank_table"] == "helios"
        assert rel.circuit_text() == exp.qasm, f"{code}: the release is not what boards.py builds"
        spec = rel.detectors()
        assert (spec["basis"], spec["rounds"], spec["code"]) == ("XZ", exp.rounds, exp.code)
        assert rel.manifest["qec"]["n_ions"] == exp.n_data + exp.n_ancilla
        assert "time_limit_s" not in rel.manifest["qec"]["ler"]     # a time limit is machine-dependent


def test_releases_7_are_releases_6_under_noise_9_and_physics_8_and_nothing_else():
    """Ke Sun's comparison of the paper with qccd-noise@8 (2026-12-17): no background heat over a split,
    merge, swap or junction crossing, whose own heat is the whole; a junction crossing adds its 1 us to
    the rails'; a C2LR stay costs what a swap does; a two-ion gate pays for the mean of its two ions' heat;
    a standalone reset disturbs nobody.  The circuit, the detectors, the LER budget and every limit are
    releases 6's; the physics changes only its composition flags, the junction's labels and the words."""
    import boards
    import sweep
    assert sweep.NOISE == boards.NOISE == "qccd-noise@9" and sweep.PHYSICS_ID == "qccd-physics@8"

    def flat(d, path=""):
        if isinstance(d, dict):
            return {k2: v for k, x in d.items() for k2, v in flat(x, f"{path}/{k}").items()}
        return {path: d}
    for code in CODES:
        new = find_release(boards.release_id(code))
        old = find_release(f"{boards.task_id(code)}@{int(new.manifest['release']) - 1}")
        assert (old.manifest["qec"]["noise"], new.manifest["qec"]["noise"]) == ("qccd-noise@8", "qccd-noise@9")
        assert new.circuit_text() == old.circuit_text() and new.detectors() == old.detectors()
        assert new.physics() == sweep.physics()
        a, b = flat(old.physics()), flat(new.physics())
        assert {k for k in set(a) | set(b) if a.get(k) != b.get(k)} == {
            "/about", "/composition/c2lr_stay_as_swap", "/composition/note",
            "/composition/transport_heat_net_of_background", "/heating/note",
            "/primitives/junction_cross/curve_by_degree/3", "/primitives/junction_cross/curve_by_degree/4",
            "/primitives/shuttle_speed/junction_adds_time", "/primitives/shuttle_speed/note"}, code
        assert b["/composition/c2lr_stay_as_swap"] and b["/composition/transport_heat_net_of_background"]
        assert b["/primitives/shuttle_speed/junction_adds_time"]
        # the junction's numbers are the table's: only its labels say more
        strip = lambda pts: [{k: v for k, v in p.items() if k != "label"} for p in pts]  # noqa: E731
        for deg in ("3", "4"):
            assert strip(a[f"/primitives/junction_cross/curve_by_degree/{deg}"]) == \
                strip(b[f"/primitives/junction_cross/curve_by_degree/{deg}"])
        m, n = json.loads(json.dumps(old.manifest)), json.loads(json.dumps(new.manifest))
        for x in (m, n):
            x.pop("release"), x.pop("description"), x["qec"].pop("noise"), x["physics"].pop("digest")
        assert m == n, code
        d = new.manifest["description"]
        assert "qccd-noise@9" in d and "qccd-physics@8" in d and "mean of its two ions" in d
        assert "a junction crossing 1 us on top of its rails" in d and "except over a split" in d


def test_releases_6_are_releases_5_under_qccd_noise_8_and_nothing_else():
    """qccd-noise@8 (Yuewen Hou and John Ye, 2026-12-16) samples the leakage qccd-noise@7 folded: the
    circuit, the detectors, the physics (qccd-physics@7), the LER budget and every limit are the release
    before's; only the noise model, the number and the words differ."""
    import boards
    import sweep
    for code in CODES:
        cur = int(find_release(boards.release_id(code)).manifest["release"])
        new = find_release(f"{boards.task_id(code)}@{cur - 1}")
        old = find_release(f"{boards.task_id(code)}@{cur - 2}")
        assert (old.manifest["qec"]["noise"], new.manifest["qec"]["noise"]) == ("qccd-noise@7", "qccd-noise@8")
        assert new.circuit_text() == old.circuit_text() and new.detectors() == old.detectors()
        assert new.physics() == old.physics() and sweep.physics_id(new) == "qccd-physics@7"
        a, b = json.loads(json.dumps(old.manifest)), json.loads(json.dumps(new.manifest))
        for m in (a, b):
            m.pop("release"), m.pop("description"), m["qec"].pop("noise")
        assert a == b, code
        d = new.manifest["description"]
        assert "qccd-noise@8" in d and "leak" in d and "Clifft" in d and "qccd-physics@7" in d


def test_releases_5_are_releases_4_with_the_two_new_durations_and_nothing_else():
    """qccd-physics@7 (Ke Sun, 2026-12-15) changes two numbers of the paper's table: a measurement takes
    120 us for 150 and a reset 10 us for 20.  The circuit, the detectors, the noise model, the LER
    budget, every limit and every other number of the physics are the release before's."""
    import boards
    import sweep
    assert json.loads(boards.PHYSICS.read_text(encoding="utf-8")) == sweep.physics()
    assert boards.PHYSICS.name == f"{sweep.PHYSICS_ID}.json"

    def flat(d, path=""):
        if isinstance(d, dict):
            return {k2: v for k, x in d.items() for k2, v in flat(x, f"{path}/{k}").items()}
        return {path: d}
    for code in CODES:
        cur = int(find_release(boards.release_id(code)).manifest["release"])
        new = find_release(f"{boards.task_id(code)}@{cur - 2}")
        old = find_release(f"{boards.task_id(code)}@{cur - 3}")
        assert old.manifest["qec"]["noise"] == new.manifest["qec"]["noise"] == "qccd-noise@7"
        assert new.circuit_text() == old.circuit_text() and new.detectors() == old.detectors()
        assert new.physics() == find_release(f"{boards.task_id(code)}@{cur - 1}").physics()
        a, b = flat(old.physics()), flat(new.physics())
        assert {k for k in set(a) | set(b) if a.get(k) != b.get(k)} == {
            "/about", "/primitives/measure/us", "/primitives/measure/note", "/primitives/reset/us",
            "/primitives/reset/note"}, code
        assert (a["/primitives/measure/us"], a["/primitives/reset/us"]) == (150, 20)
        assert (b["/primitives/measure/us"], b["/primitives/reset/us"]) == (120, 10)
        m, n = json.loads(json.dumps(old.manifest)), json.loads(json.dumps(new.manifest))
        for x in (m, n):
            x.pop("release"), x.pop("description"), x["physics"].pop("digest")
        assert m == n, code
        assert "a measurement 120 us, a reset 10 us" in new.manifest["description"]
        assert "qccd-physics@7" in new.manifest["description"]


def test_releases_4_are_releases_3_with_the_new_crosstalk_and_nothing_else():
    """qccd-noise@7 changes one channel of the error model: the circuit, the detectors, the physics
    (a measurement 150 us, a reset 20 us), the LER budget and every limit are the release before's."""
    import boards
    import sweep
    assert sweep.NOISE == boards.NOISE
    for code in CODES:
        cur = int(find_release(boards.release_id(code)).manifest["release"])
        new = find_release(f"{boards.task_id(code)}@{cur - 3}")
        n = int(new.manifest["release"])
        old = find_release(f"{boards.task_id(code)}@{n - 1}")
        assert (old.manifest["qec"]["noise"], new.manifest["qec"]["noise"]) == ("qccd-noise@6", "qccd-noise@7")
        assert new.circuit_text() == old.circuit_text() and new.detectors() == old.detectors()
        assert new.physics() == old.physics()
        prim = new.physics()["primitives"]
        assert (prim["measure"]["us"], prim["reset"]["us"]) == (150, 20)
        a, b = json.loads(json.dumps(old.manifest)), json.loads(json.dumps(new.manifest))
        for m in (a, b):
            m.pop("release"), m.pop("description"), m["qec"].pop("noise")
        assert a == b, code
        assert "qccd-noise@7" in new.manifest["description"] and "2.1e-4" in new.manifest["description"]


def test_the_hgp_builder_still_builds_the_committed_circuits():
    pytest.importorskip("qldpc")
    from qldpc.objects import Pauli

    import hgp_code
    for b, P in (("z", Pauli.Z), ("x", Pauli.X)):
        meta = json.loads((GOAL / "codes" / f"hgp58_{b}" / "meta.json").read_text(encoding="utf-8"))
        src = (GOAL / "codes" / f"hgp58_{b}" / "source.stim").read_text(encoding="utf-8")
        assert str(hgp_code.build_circuit(3, meta["rounds"], P)) + "\n" == src.replace("\r\n", "\n")


def test_goal_3_releases_stay_off_goal_1(svc):
    import boards
    g1 = {r.id for r in svc.goal_releases("goal1")}
    g3 = {r.id for r in svc.goal_releases("goal3")}
    # each code's newest release; an older one keeps its board but is not on the goal
    assert g3 == {boards.release_id(c) for c in CODES} and not g1 & g3
    assert "goal3_bb72_mem@1" in svc.releases and "goal3_bb72_mem@1" not in g3
    # releases 7 (bb72: 8) are the paper's model as Ke Sun's comparison of 2026-12-17 reads it (noise@9 on
    # physics@8); older releases keep their boards, off the goal
    assert "goal3_surface3_mem@1" in svc.releases and "goal3_surface3_mem@1" not in g3
    assert "goal3_surface3_mem@3" in svc.releases and "goal3_surface3_mem@3" not in g3
    assert {svc.releases[i].manifest["qec"]["noise"] for i in g3} == {"qccd-noise@9"} == {svc.GOALS["goal3"]["noise"]}
    # Goal 1 is every noise@2 memory that names no goal, as before Goal 3 existed
    assert g1 == {r.id for r in svc.releases.values() if not svc.is_suite(r.id)
                  and (r.manifest.get("qec") or {}).get("noise") == "qccd-noise@2" and "goal" not in r.manifest}
    assert "surface5xz_mem@1" in g1


def test_every_family_s_device_is_read_back_as_that_family():
    import boards
    import families
    import sweep
    exp = boards.experiment("surface3")
    meta = json.loads((GOAL / "codes" / "surface3_z" / "meta.json").read_text(encoding="utf-8"))
    for fam in families.FAMILIES:
        for p in families.points_for(fam, meta)[:2]:
            assert OfficialService.architecture_family(sweep.device_doc(p, exp)) == fam, p["name"]
    assert OfficialService.architecture_family({"geometry": {"generator": "chain"}}) == "Other"
    assert OfficialService.architecture_family({"nodes": []}) == "Other"


def test_cyclone_s_rings_have_junction_corners():
    """Cyclone's rings are built as the site's rings are since 2026-11-01, and as the deck's HW2 says:
    four L-shaped junctions at the corners and x traps on the sides."""
    import families
    from qccd.arch import Architecture, cyclone
    for code in CODES:
        meta = json.loads((GOAL / "codes" / f"{code}_z" / "meta.json").read_text(encoding="utf-8"))
        for p in families.points_for("Cyclone", meta):
            dev = Architecture.from_json(cyclone.device_doc(p["params"]["x"], p["params"]["n"])).device
            assert len(dev.loop_slots("L0")) == p["params"]["x"], p["name"]
            bends = [n for n in dev.nodes if dev.nodes[n].kind == "junction"]
            assert len(bends) == 4 and all(dev.degree(n) == 2 for n in bends), p["name"]


def test_bb72_release_2_is_release_1_with_the_junction_starter():
    """A release is never rewritten: BB72's release 2 changes only the starter (its twin with
    junction corners) and the release number."""
    one, two = find_release("goal3_bb72_mem@1").manifest, find_release("goal3_bb72_mem@2").manifest
    same = {k for k in one if k not in ("release", "starter")}
    assert {k: one[k] for k in same} == {k: two[k] for k in same} and set(one) == set(two)
    assert one["starter"]["params"].get("corners") is None
    assert two["starter"]["params"]["corners"] == "junction"
    assert two["starter"]["params"]["width"] == one["starter"]["params"]["width"] + 2


def test_the_goal_3_board_gives_family_time_per_round_and_ler(svc, monkeypatch):
    def rows(task):
        return ([{"id": f"os_{task[:14]}", "display_name": "d", "by": "Ada", "created_at": 0, "rank_value": 2e-4,
                  "metrics": {"T_helios": 120.0, "ler_per_round": 2e-4},
                  "ler": {"per_round": 2e-4, "per_round_lo": 1e-4, "per_round_hi": 3e-4}}], {})
    monkeypatch.setattr(svc, "_ranked_rows", rows)
    monkeypatch.setattr(svc, "_entry_family", lambda sid: ("Cyclone", "cyclone24_n2"))
    g = svc.goal_board("goal3")
    assert g["goal"] == "goal3" and g["families"] == ["Grid", "C2LR", "WISE", "Cyclone", "Helios", "Conveyor", "Other"]
    import boards
    assert [r["id"] for r in g["releases"]] == [boards.release_id(c) for c in CODES]
    s5 = next(r for r in g["releases"] if r["id"] == boards.release_id("surface5"))
    assert s5["rounds"] == 10 and s5["ions"] == 49          # five rounds of Z, then five of X
    e = s5["entries"][0]
    assert e["family"] == "Cyclone" and e["device"] == "cyclone24_n2" and e["by"] == "Ada"
    assert e["T_round_ms"] == pytest.approx(12.0) and e["ler_per_round"] == 2e-4


def test_the_site_keeps_goal_3_boards_together():
    lb = pytest.importorskip("qccd.site.boards", reason="the site package is not in this tree")
    from qccd.site import goal3, leaderboard
    mine = [b for b in list_boards() if b.manifest.get("goal") == "goal3"]
    assert len(mine) == len(CODES)
    assert not any(lb._goal1(b) for b in mine) and all(lb._goal3(b) for b in mine)
    g1 = leaderboard.goal_info("goal1")
    assert g1 is not None and not any(t.startswith("goal3_") for t, _, _ in g1["boards"])
    assert any(k == "Goal 3" and href == "goal3/" for k, _, _, href, _ in lb.GOALS)
    d = goal3.data()
    assert [c["task"] for c in d["codes"]] == [f"goal3_{c}_mem" for c in CODES]
    from qccd.site import build
    page = goal3.page(build.PAGE, build.STYLE)
    # the study's title is its paper's, and the page is in the paper's order, a section an id
    from qccd.site import paper
    assert f"<h1>{paper.TITLE}</h1>" in page and "/official/v1" in page
    # the page's own words speak of the study, not of "Goal 3" (the user, 2026-12-12): its head, its link to
    # the joint-contribution tasks and its cost tables.  A rule set's name is the rule set's.
    assert "(Goal 3)" not in page and "help finish Goal 3" not in page and "Goal 3 charges" not in page
    assert "<b>Goal 3:</b>" not in page and '&middot; Goal 3</p>' not in page
    assert '<a href="tasks/">Joint-contribution tasks &rarr;</a>' in page and "This study charges" in page
    assert any(k == "Goal 3" and title == paper.TITLE for k, title, _, _, _ in lb.GOALS)
    at = [page.index(f'<h2 id="{sid}" data-n="{n}">') for n, sid in enumerate(paper.REF, 1)]
    assert at == sorted(at)
    for sid in ("noise", "charts", "best", "gap-size", "gap-origin", "gap-code", "architectures", "precision", "every-point"):
        assert f'<h3 id="{sid}">' in page, sid
    # every place the paper's map sends a reader to on this page is there
    import re
    for _ref, _what, links in paper.MAP:
        for _t, u in links:
            if u.startswith(paper.G3 + "#"):
                assert re.search(rf'id="{re.escape(u.split("#")[1])}"', page), u
    # the noise model is one choice: the full model (the default), uniform noise (the user, 2026-12-13: "Please
    # also add 1. Uniform noise"; its probabilities are chips inside its card), the full model with exactly one
    # factor switched off or with all of shuttling off, or the case compiled again.  Nothing is accumulated and
    # nothing has an order (the user, 2026-12-12), no box can be ticked on its own, and every choice is a run
    # every case has; there is no second row of kinds to find a model under
    from qccd.qec import noise_ladder as L
    assert 'id="g3-noise"' not in page and 'type="checkbox" data-f="' not in page and 'name="g3-nz-step"' not in page
    assert 'name="g3-nz-p" value="full" data-hint="goal3:full" checked' in page
    for f in L.FACTORS[2:]:
        assert f'name="g3-nz-p" value="-{f.key}" data-f="{f.key}"' in page, f.key
    assert 'name="g3-nz-p" value="-transport"' in page
    assert 'name="g3-nz-p" value="uniform" data-hint="goal3:uniform"><span><b>Uniform noise</b>' in page
    uniform = [s.key for s in L.steps() if s.track != "program"]
    assert re.findall(r'name="g3-nz-u" value="([^"]+)" data-hint="goal3:uniform-p"', page) == uniform and len(uniform) == 4
    for s in L.recompiles():
        assert f'name="g3-nz-p" value="{s.key}" data-hint="goal3:recompile"' in page, s.key
    # and each case compiled again at another shuttling speed (the speed section draws every speed at once)
    for s in L.speeds():
        assert f'name="g3-nz-p" value="{s.key}" data-hint="goal3:speed"><span>{s.speed_m_s:g} m/s</span>' in page, s.key
    assert page.count('name="g3-nz-p"') == 2 + (len(L.FACTORS) - 2) + 1 + len(L.recompiles()) + len(L.speeds())
    assert page.count(" checked>") == 2
    assert "Noise model: the full model, uniform noise, and one factor at a time" in page and "Not sampled" not in page
    # the main progress bar stands above the research questions, empty until the server answers
    assert page.index('id="g3-progress" hidden') < page.index('class="g3-rq"') and "C.overall(" in page
    for gone in ("g3-nz-more", "g3-nz-less", "Walk the ladder", "one factor more", "data-model=", "g3-nz-kind", "goal3:noisekind",
                 "g3-nz-opts", 'name="g3-nz-r"'):
        assert gone not in page, gone
    for c in CODES:
        assert f'data-task="goal3_{c}_mem"' in page


def test_the_study_page_draws_break_even_from_the_noise_models_own_settings(tmp_path):
    """Break-even on the study's page (the user, 2026-12-25: "Please also put the break-even result on the same
    page"): a design is beyond it when its rate per round and per logical qubit is below the physical two-qubit
    gate's error with its whole 95% interval.  The line is the noise model's own r_2q + leak_2q, never a number
    written into the page's code, so a later model moves it."""
    pytest.importorskip("qccd.site.boards", reason="the site package is not in this tree")
    import re
    import shutil
    import subprocess

    from qccd.qec.noise import describe
    from qccd.site import build, goal3, paper
    d = goal3.data()
    st = describe(d["noise_id"])["settings"]
    be = d["breakeven"][d["noise_id"]]
    assert be == {"noise": d["noise_id"], "p": st["r_2q"] + st["leak_2q"], "r_2q": st["r_2q"], "leak_2q": st["leak_2q"]}
    assert 0 < be["p"] < 1e-2
    # the archive's rates are under their own model, which has its own line; a model nobody can describe has none
    assert d["archive_noise"] is None or d["archive_noise"] in d["breakeven"]
    assert goal3._break_even("no-such-model@0") is None
    # a rate is compared per logical qubit: each code's k is its release's
    assert {c["code"]: c["k"] for c in d["codes"]} == {**{c: 1 for c in CODES}, "bb72": 12, "hgp58": 16}
    for c in d["codes"]:
        assert c["k"] == find_release(c["id"]).manifest["qec"]["logical_qubits"]

    page = goal3.page(build.PAGE, build.STYLE)
    # 1. the summary: the page's first section, in its contents, with the definition, the counts' place, the
    #    chart's, its legend, and under a fold each code's best margin on each family and how it is computed
    assert next(iter(paper.REF)) == "breakeven" and '<li><a href="#breakeven">Break-even</a></li>' in page
    at = [page.index(x) for x in ('<h2 id="breakeven" data-n="1">Break-even</h2>', "A design is beyond break-even when",
                                  'id="g3-be-sum"', 'id="g3-be-chart"', 'id="g3-be-key" hidden',
                                  '<details id="breakeven-pairs" hidden>', 'id="g3-be-pairs"',
                                  "<details><summary>How break-even is computed</summary>",
                                  '<h2 id="results" data-n="2">')]
    assert at == sorted(at)
    lead = page[at[1]:at[2]]
    assert f'<span id="g3-be-p">{goal3._sci(be["p"])}</span>' in lead and f'<span id="g3-be-noise">{d["noise_id"]}</span>' in lead
    assert f'<span id="g3-be-r">{goal3._sci(be["r_2q"])}</span>' in lead and "whole 95% interval" in lead
    assert goal3._sci(7.79e-4) == "7.8&nbsp;&times;&nbsp;10<sup>&minus;4</sup>"
    assert "beSummary();" in page and "function beSummary(" in page
    # every mark of it opens its design's page, and says so to a keyboard and a screen reader
    chart = page[page.index("function beSummary("):page.index("function secondDecoder(")]
    assert "window.open(to, '_blank', 'noopener')" in chart and "'; open its page'" in chart and "show(ev, p, c, true)" in chart
    # 2. the line on each code's chart of the logical error rate, the region above it shaded, and its key
    panel = page[page.index("function panel("):page.index("function show(")]
    assert "key === 'l' && NSEL === 'full' ? beM(c) : null" in panel and "'class': 'be-sh'" in panel and "'class': 'be-ln'" in panel
    assert "'physical two-qubit gate error ' + sci(BE.p)" in panel
    assert '<span id="g3-key-be" hidden>' in page and ".g3-panel .be-ln{" in page and ".g3-panel .be-sh{" in page
    # 3. the margin in the tables: a column of each family's best, and under each rate of every point
    assert "concat(be ? ['break-even'] : [])" in page and "if (be) tr.appendChild(beCell(fl, c));" in page
    assert "rateCell(p, c)" in page and "'LER / round (95%), break-even'" in page
    # the verdict is a glyph and a word, never a colour alone
    assert "BES = {beyond: 'beyond', not: 'not beyond', open: 'open'}" in page
    # no number of the line is written into the page's code: it has them from the data alone
    for hard in ("7.79", "7.8e", "0.000779", "5.39", "0.000539", "2.4e-4", "0.00024"):
        assert hard not in goal3.SCRIPT and hard not in goal3.CSS, hard
    # the rule itself, run as the page runs it: per logical qubit, by the interval
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    src = re.search(r"  function per1\(.*?(?=  var BEW = )", goal3.SCRIPT, re.S).group(0)
    js = tmp_path / "be.js"
    js.write_text(src + """
      var M = {p: 7.79e-4}, out = [];
      [[{l: 2e-4, lo: 1.8e-4, hi: 2.2e-4}, 1], [{l: 7.6e-4, lo: 7.0e-4, hi: 8.3e-4}, 1], [{l: 9e-4, lo: 8e-4, hi: 1e-3}, 1],
       [{l: 9.25e-4, lo: 8.52e-4, hi: 1.01e-3}, 12], [{l: 2e-2, lo: 1.9e-2, hi: 2.1e-2}, 12], [{l: 0}, 1], [{l: 2e-4}, 1]]
        .forEach(function(x){ var b = beOf(x[0], {k: x[1]}, M); out.push(b && [b.s, mx(b.m), b.v]); });
      out.push(beAt({k: 12}, M), beAt({k: 1}, M), mx(313.4), mx(0.098), mx(9.96));
      console.log(JSON.stringify(out));
    """, encoding="utf-8")
    r = subprocess.run([node, str(js)], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout)
    assert [g and g[0] for g in got[:7]] == ["beyond", "open", "not", "beyond", "not", None, "open"]
    assert got[0][1] == "3.9×" and got[0][2] == pytest.approx(2e-4)
    # BB's block of twelve at 9.25e-4 a round is 7.7e-5 a logical qubit: ten times under the gate
    assert got[3][1] == "10×" and got[3][2] == pytest.approx(1 - (1 - 9.25e-4) ** (1 / 12))
    assert got[7] == pytest.approx(1 - (1 - 7.79e-4) ** 12) and got[8] == 7.79e-4
    assert got[9:] == ["313×", "0.10×", "10×"]


@pytest.mark.xfail(strict=True, reason="issue #60: the Helios points were judged before helios-deck had HS5")
def test_the_recorded_rule_sets_are_today_s():
    from families import RULES
    from qccd.ruleset import load
    judged = json.loads((GOAL / "rules.json").read_text(encoding="utf-8"))
    assert {n: s["ids"] for n, s in judged["sets"].items()} == {n: load(n).ids for n in set(RULES.values())}


def test_board_goal3_judges_each_submission_by_its_own_rule_set():
    pytest.importorskip("qccd.site.boards", reason="the site package is not in this tree")
    import os

    import rules as judged_rules
    from families import RULES
    from qccd.ruleset import load
    from qccd.site import goal3
    judged = json.loads((GOAL / "rules.json").read_text(encoding="utf-8"))
    # every compiled point of every code, judged by its family's own set, and no other
    for code in sorted(p.stem for p in (GOAL / "results").glob("*.jsonl")):
        got = judged["codes"][code]
        want: dict = {}
        for r in judged_rules.compiled(code):
            want.setdefault(r["family"], set()).add(r["point"])
        assert {f: set(d["points"]) for f, d in got.items()} == want, code
        assert all(d["set"] == RULES[f] for f, d in got.items()), code
    assert set(judged["sets"]) == set(RULES.values())
    # a point's work folder lives outside the repository; where one is at hand, judge it again
    roots = [Path(p) for p in os.environ.get("QCCD_GOAL3_WORK", "").split(os.pathsep) if p]
    rows = {(r["family"], r["point"]): r for r in judged_rules.compiled("surface3")}
    for fam in RULES:
        name = min(p for (f, p) in rows if f == fam)
        if any((r / "surface3" / name / "prog.cooled.tsir.json").is_file() for r in roots):
            v = judged_rules.judge("surface3", rows[(fam, name)], roots)
            mine = judged["codes"]["surface3"][fam]["points"][name]
            assert v["fails"] == mine.get("fails", {}) and sorted(v["other"]) == mine.get("skip", []), (fam, name)
    # the page: each family's column holds exactly its own set's rules, a ✗ exactly the sizes
    # rules.json says fail, and a rule no program can be judged by is marked so, not passed
    d = goal3.data()
    for c in d["codes"]:
        R, code = c["rules"], c["task"].removeprefix("goal3_").removesuffix("_mem")
        assert R["board"] == "standard"
        for fam, F in R["fams"].items():
            own, pts = judged["sets"][RULES[fam]]["ids"], judged["codes"][code][fam]["points"]
            assert F["set"] == RULES[fam] and sorted(F["cells"]) == sorted(own), (code, fam)
            assert set(own) <= set(R["ids"])
            for rid in own:
                bad = sorted(p for p, v in pts.items() if rid in v.get("fails", {}))
                cell = F["cells"][rid]
                assert (sorted(cell[1]) if cell[0] == "bad" else []) == bad, (code, fam, rid)
            for rid in ("R7b", "R9", "R10", "R29"):
                if rid in own:
                    assert F["cells"][rid][0] == "skip", (code, fam, rid)
            assert ({i for i in own if i.startswith("C")} != set()) == (fam == "C2LR")
    assert set(d["rules"]["never"]) <= {"R7b", "R9", "R29"}
    # the compilers keep each qubit's gates in the circuit's order, and the transport stamped with a
    # gate (the race-track split after a layer) does not carry it out: no order rule fails anywhere
    assert not [(code, fam, p) for code, c in judged["codes"].items() for fam, d in c.items()
                for p, v in d["points"].items() if {"R25", "R26"} & set(v.get("fails", {}))]


@pytest.mark.parametrize("first, then, ends", [
    ("timeout", "refused", "Refused"),              # out of time: the pieces rung alone, which refuses here
    ("timeout", "pieces_unsupported", "timeout"),   # a binary without the rung: the timeout stands
    ("refused", None, "Refused"),                   # a refusal already came after that rung: no second call
    ("crash", None, "crash"),
])
def test_a_lattice_compile_out_of_time_tries_the_pieces_rung_alone(first, then, ends, monkeypatch, tmp_path):
    """BB72's lattice points spent the sweep's hour on the rungs before the pieces rung
    (2026-12-03): out of time, the sweep runs that rung alone (`compile --pieces`), with an hour
    of its own -- the call compile itself makes there."""
    import types

    import qccd.qec as qec
    import sweep
    from qccd.compile.c2lr_router import Refused

    modes = []

    def fake(qasm, arch, work, **kw):
        modes.append(kw.get("mode", "auto"))
        raise qec.CompileFailed(first if len(modes) == 1 else then, "said")

    monkeypatch.setattr(qec, "compile_with_qccdc", fake)
    with pytest.raises(Exception) as got:
        sweep.conveyor_compile(types.SimpleNamespace(qasm="OPENQASM 2.0;"), tmp_path / "d.json", tmp_path)
    assert modes == (["auto", "pieces"] if first == "timeout" else ["auto"])
    if ends == "Refused":
        assert isinstance(got.value, Refused)
    else:
        assert isinstance(got.value, qec.CompileFailed) and got.value.kind == ends
