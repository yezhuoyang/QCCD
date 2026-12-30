"""Cases of a published campaign compiled again: campaigns of kind `revision`.

The user, 2026-12-29, on Helios's five points of the study: "only change Helios's compiler" and "we shall still put
updated Helios result on the same plot as other architecture".  A published campaign never changes, so the cases
compiled again are a campaign of their own (qccd/official/campaigns.py, REVISIONS).  What must hold:

* a revision names the campaign it revises and says how, and the server loads it only over that campaign: the same
  model, and cases that campaign has (the same family, memory and machine);
* it is a kind of its own, so the board, the Tasks page and `qccd task` keep taking the leaderboard's campaign;
* the Goal 3 page draws a revision's case in the place of the case it revises once it has shots and never before
  (a case nobody sampled yet would take its family off the charts); the revised case stays on the page; a variant
  nobody ran of the revision is still the campaign's; the noise ladder keeps taking the campaign's own case apart;
* the revised case opens its own design page: the recorded row with its circuit.
"""

from __future__ import annotations

import copy
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GOAL = ROOT / "goals" / "goal3"
for p in (ROOT, GOAL):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

BOARD = json.loads((ROOT / "tests" / "fixtures" / "goal3_campaign.json").read_text(encoding="utf-8"))
HASH = "ab" * 32


def revision(**over) -> dict:
    """A revision of the board's campaign: its first case compiled again (another circuit, another kit)."""
    c = copy.deepcopy(BOARD["cases"][0])
    for v in (c.get("gate_sets") or {}).values():
        v["stim_sha256"] = HASH
    if c.get("stim_sha256"):
        c["stim_sha256"] = HASH
    c["T_round_ms"] = 20.5
    m = {**copy.deepcopy(BOARD), "id": "board-again@1", "kind": "revision", "of": BOARD["id"],
         "what": "The Grid points compiled by another scheduler.", "seed_base": BOARD["seed_base"] + 1, "cases": [c]}
    m.update(over)
    return m


def _bad(m, said):
    from qccd.official.campaigns import ManifestError, check_manifest
    with pytest.raises(ManifestError, match=said):
        check_manifest(m)


def test_a_revision_names_its_campaign_and_says_how():
    from qccd.official.campaigns import KINDS, REVISION, check_manifest
    assert REVISION in KINDS and KINDS[0] == "goal3"
    assert check_manifest(revision())["of"] == BOARD["id"]
    m = revision()
    del m["of"]
    _bad(m, "names in `of` the campaign whose cases it compiles again")
    _bad(revision(of="board-again@1"), "names in `of`")                       # not of itself
    m = revision()
    del m["what"]
    _bad(m, "says in `what` how its cases were compiled again")
    _bad(revision(what="x" * 601), "says in `what`")


def test_a_revision_is_loaded_only_over_its_campaign(tmp_path):
    pytest.importorskip("fastapi")
    from qccd.official.errors import OfficialError
    from qccd.official.service import OfficialService
    from qccd.workspace.tasks import RELEASES_DIR
    svc = OfficialService(f"sqlite:///{tmp_path / 'o.db'}", RELEASES_DIR, tmp_path / "artifacts", kits_dir=tmp_path / "kits")

    def refused(m, said):
        with pytest.raises(OfficialError, match=said):
            svc.add_campaign(m)
        assert [c["id"] for c in svc.campaigns("all")["campaigns"] if c["id"] == m["id"]] == []

    refused(revision(), "must be a loaded campaign")                           # its campaign is not there yet
    svc.add_campaign(copy.deepcopy(BOARD))
    refused(revision(model={**BOARD["model"], "noise": "qccd-noise@9"}), "under its campaign's model")
    m = revision()
    m["cases"][0].update(id="surface3/grid5x5", point="grid5x5")
    refused(m, "is no case of")
    m = revision()
    m["cases"][0]["rounds"] = 3
    refused(m, "changes how a case is compiled, not what it is")
    assert svc.add_campaign(revision())["added"] is True
    # a revision of a revision is refused: it compiles a board's campaign again
    refused(revision(id="board-again@2", of="board-again@1", seed_base=BOARD["seed_base"] + 2), "compiles a board's campaign again")
    # the default list, which every client takes the board's campaign from, leaves it out
    assert [c["id"] for c in svc.campaigns("goal3")["campaigns"]] == [BOARD["id"]]
    every = {c["id"]: (c["kind"], c.get("of")) for c in svc.campaigns("all")["campaigns"]}
    assert every == {BOARD["id"]: ("goal3", None), "board-again@1": ("revision", BOARD["id"])}
    got = svc.campaign("board-again@1")["manifest"]
    assert (got["kind"], got["of"], got["what"]) == ("revision", BOARD["id"], revision()["what"])


def test_the_builder_writes_a_revision_when_told_whose_cases_these_are():
    src = (GOAL / "campaign.py").read_text(encoding="utf-8")
    assert '"kind": "revision", "of": a.of, "what": a.what' in src
    assert 'b.add_argument("--of"' in src and 'b.add_argument("--what"' in src
    assert "--of needs --what" in src


JS = r"""
global.window = {}; global.location = {search: '', pathname: '/'};
__SHARED__
var C = window.QCCD_G3C, API = '/official/v1', VSEL = 'ref', CAMP = null;
var D = {revision: {kind: 'revision'}}, RP = {}, RV = D.revision;
var HR = {heading: 'Grid, compiled another way', point: 'grid4x4',
          codes: [{code: 'surface3', rows: [{w: 'other', h: '__HASH__', u: 'p/surface3/grid4x4_other.html'}, {w: 'third', h: 'ff'}]}]};
__SRC__
function pool(shots, errors){ return {status: 'unfinished', shots: shots, errors: errors, rate: {per_round: 1e-3, per_round_lo: 5e-4, per_round_hi: 2e-3}}; }
function fresh(m, pools){ var o = JSON.parse(JSON.stringify(m)); o.cases.forEach(function(k){ k.pool = pools[k.id] || {}; }); return o; }
var board = __BOARD__, again = __AGAIN__, c = {code: 'surface3', pages: {grid4x4: 'p/surface3/grid4x4.html'}, sizes: {}};
var out = {};
function helios(m){ return m.by.surface3.map(function(k){ return [k.id, k._m ? k._m.id : null, !!k._was, k.T_round_ms]; }); }
// not sampled yet: the board keeps its own case
CAMP = revise(merge([fresh(board, {'surface3/grid4x4': pool(1000, 4)})]), [fresh(again, {})]);
out.before = {cases: helios(CAMP), revised: CAMP.revised};
// sampled: it stands in, and keeps its own campaign and the case it revises
CAMP = revise(merge([fresh(board, {'surface3/grid4x4': pool(1000, 4)})]), [fresh(again, {'surface3/grid4x4': pool(500, 3)})]);
out.after = {cases: helios(CAMP), revised: CAMP.revised, n: CAMP.by.surface3.length};
var p = campPts(c).filter(function(q){ return q.n === 'grid4x4'; })[0];
out.point = {t: p.t, sh: p.sh, u: p.u, cid: p.cid, tk: p.tk, rv: p.rv, z: p.z};
// the noise ladder takes the campaign's own case apart
var q = campPts(c, CAMP, false, true).filter(function(q){ return q.n === 'grid4x4'; })[0];
out.old = {t: q.t, sh: q.sh, u: q.u, cid: q.cid, rv: q.rv};
// the group's rows: the campaign's own row is the case as it was; the way with the revision's circuit is the board's point
out.base = hrBase({base: {t: 1}}, c);
out.live = [!!hrLive(c, HR.codes[0].rows[0]), !!hrLive(c, HR.codes[0].rows[1])];
// a revision of another campaign, or under another model, revises nothing
var other = fresh(again, {'surface3/grid4x4': pool(500, 3)}); other.of = 'elsewhere@1';
var model = fresh(again, {'surface3/grid4x4': pool(500, 3)}); model.model = {noise: 'qccd-noise@0', physics: board.model.physics};
CAMP = revise(merge([fresh(board, {})]), [other, model]);
out.none = {cases: helios(CAMP), revised: CAMP.revised};
// two revisions of one case: the newest (listed first) stands, over the campaign's own case
var newer = fresh(again, {'surface3/grid4x4': pool(700, 2)}); newer.id = 'board-again@2'; newer.cases[0].T_round_ms = 19;
CAMP = revise(merge([fresh(board, {})]), [newer, fresh(again, {'surface3/grid4x4': pool(500, 3)})]);
out.two = {cases: helios(CAMP), was: CAMP.by.surface3[0]._was.T_round_ms, revised: CAMP.revised.map(function(x){ return x.id; })};
console.log(JSON.stringify(out));
"""


def test_the_page_draws_a_revised_case_in_its_place_once_it_has_shots(tmp_path):
    pytest.importorskip("qccd.site.boards", reason="the site package is not in this tree")
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    from qccd.site import goal3, goal3_tasks
    S = goal3.SCRIPT
    src = (re.search(r"  function gsOf\(.*?(?=  // a point's gate set, and for a campaign's point its decoder)", S, re.S).group(0)
           + re.search(r"  // the recorded row whose circuit is this case's.*?(?=  // every other family's fastest round)", S, re.S).group(0)
           + re.search(r"  function index\(m\)\{.*?(?=  // `all`: every open campaign)", S, re.S).group(0))
    again = revision()
    js = tmp_path / "revise.js"
    js.write_text(JS.replace("__SHARED__", goal3_tasks.SHARED_JS).replace("__SRC__", src).replace("__HASH__", HASH)
                  .replace("__BOARD__", json.dumps(BOARD)).replace("__AGAIN__", json.dumps(again)), encoding="utf-8")
    r = subprocess.run([node, str(js)], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout)
    t0, cid = BOARD["cases"][0]["T_round_ms"], again["id"]
    assert got["before"] == {"cases": [["surface3/grid4x4", None, False, t0], *got["before"]["cases"][1:]], "revised": []}
    assert got["after"]["cases"][0] == ["surface3/grid4x4", cid, True, 20.5] and got["after"]["n"] == 3
    assert got["after"]["revised"] == [{"id": cid, "what": again["what"], "n": 1}]
    # the point: the revision's time and shots, its own page (the recorded row with its circuit), task and kit
    p = got["point"]
    assert (p["t"], p["sh"], p["cid"]) == (20.5, 500, cid)
    assert p["u"] == "p/surface3/grid4x4_other.html" and p["tk"] == "tasks/?campaign=board-again%401#surface3/grid4x4"
    assert p["rv"] == {"id": cid, "what": again["what"], "of": BOARD["id"], "way": "other"}
    assert p["z"].startswith("/official/v1/campaigns/board-again%401/kits/surface3/grid4x4.zip")
    # the ladder's: the campaign's own case, with the campaign's page
    assert got["old"] == {"t": t0, "sh": 1000, "u": "p/surface3/grid4x4.html", "cid": None, "rv": None}
    assert got["base"]["t"] == t0 and got["base"]["sh"] == 1000 and got["live"] == [True, False]
    assert got["none"]["revised"] == [] and got["none"]["cases"][0][1:3] == [None, False]
    assert got["two"]["cases"][0] == ["surface3/grid4x4", "board-again@2", True, 19] and got["two"]["was"] == t0
    assert got["two"]["revised"] == [cid, "board-again@2"]


def test_the_page_reads_revisions_and_says_what_a_revised_point_is():
    pytest.importorskip("qccd.site.boards", reason="the site package is not in this tree")
    from qccd.site import goal3
    S = goal3.SCRIPT
    # every open revision is read with the board's campaign and the reproductions, and a change of one redraws
    assert "var OPEN_KINDS = ['goal3'].concat(RV.kind ? [RV.kind] : [], RP.kind ? [RP.kind] : []);" in S
    assert "CAMP = revise(merge(main), rev);" in S and "main.concat(rev, rep).map(" in S
    # the card and the campaign line say so in the revision's own words; nothing of Helios is written into them
    assert "'Compiled again (' + p.rv.id + '): ' + p.rv.what" in S and "': compiled again in ' + id + '.'" in S
    part = S[S.index("  function revise(m, revs){"):S.index("  // `all`: every open campaign")]
    assert "elios" not in part and "device" not in part.lower()
    # the noise ladder takes the campaign's own cases apart
    assert "return campPts(c, B, false, true).map(function(p){" in S
    d = goal3.data()
    if d is not None:
        assert d["revision"] == {"kind": "revision"}
        rows = [r for X in (d.get("routers") or {}).get("codes", []) for r in X["rows"] if r.get("t") is not None]
        assert rows == [] or all(re.fullmatch(r"[0-9a-f]{64}", r.get("h", "")) for r in rows)
