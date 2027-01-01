"""The study's reproduced experiments (the user, 2026-12-25: "everyone should see the reproduction result").

* a campaign of kind `reproduction` says what each experiment is and what its paper measured, as a rate per
  round and per logical qubit, with the conversion where the paper's own number is another metric;
* the default list of campaigns leaves it out, so the board, the Tasks page and `qccd task` keep the
  leaderboard's campaign;
* the study's page holds the group empty, and so not on the page at all, until such a campaign is open: no
  heading, no chart, no line in the contents; the group's heading is the user's, held in one place;
* the page reads every open campaign: the board's, a campaign that adds cases to it under the same model,
  and the reproductions;
* break-even is drawn per code from that code's own noise model.  The eight codes stand under one model;
  only a reproduced experiment may name its own, case by case;
* every name of the reproductions is the user's, in one table (goals/goal3/repro.py) that writes nothing;
* the chain's noise model is a model like the study's: its text, its line among the models, and a description
  that says in plain words what is fitted and what it misses.

The fixture's measured values are the papers' as the coordinator quoted them; no release holds them.  The
chain's own campaign, built from its recorded rows, is tests/test_goal3_chain40.py's.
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

REPRO = json.loads((ROOT / "tests" / "fixtures" / "goal3_repro_campaign.json").read_text(encoding="utf-8"))
BOARD = json.loads((ROOT / "tests" / "fixtures" / "goal3_campaign.json").read_text(encoding="utf-8"))


def _bad(m, said):
    from qccd.official.campaigns import ManifestError, check_manifest
    with pytest.raises(ManifestError, match=said):
        check_manifest(m)


def test_a_reproduction_campaign_says_what_each_paper_measured():
    from qccd.official.campaigns import KINDS, REPRODUCTION, check_manifest
    assert REPRODUCTION in KINDS and REPRO["kind"] == REPRODUCTION
    check_manifest(copy.deepcopy(REPRO))
    # the experiments are described: every code of the cases, and no other
    m = copy.deepcopy(REPRO)
    del m["codes"]
    _bad(m, "says what it reproduces in `codes`")
    m = copy.deepcopy(REPRO)
    del m["codes"]["helios_color5_repro"]
    _bad(m, "exactly the codes of the cases")
    m = copy.deepcopy(REPRO)
    m["codes"]["helios_color3_repro"]["logical_qubits"] = 0
    _bad(m, "logical_qubits must be a positive integer")
    # the measured value: a rate, its paper, what was measured; an interval comes whole and holds the value
    for change, said in ((lambda p: p.pop("value"), "published.value must be a rate"),
                         (lambda p: p.update(value=1.2), "published.value must be a rate"),
                         (lambda p: p.update(source="the Helios paper"), "published.source must name the paper"),
                         (lambda p: p.pop("what"), "published.what must say what the paper measured"),
                         (lambda p: p.update(lo=1e-4), "published.lo and published.hi come together"),
                         (lambda p: p.update(lo=6e-4, hi=7e-4), r"published.value must lie in \[lo, hi\]"),
                         # another metric is stated with how it became this one, never one without the other
                         (lambda p: p.update(reported="0.2% per cycle"), "reported and published.conversion come together")):
        m = copy.deepcopy(REPRO)
        change(m["codes"]["helios_color3_repro"]["published"])
        _bad(m, said)
    m = copy.deepcopy(REPRO)
    m["codes"]["helios_color3_repro"]["published"] = None
    _bad(m, "published must be")
    # several measured values of one experiment (a rate in each memory basis): each named, each case beside one
    m = copy.deepcopy(REPRO)
    m["cases"][2]["label"] = "Y memory"
    _bad(m, "label must be one of")
    m = copy.deepcopy(REPRO)
    m["codes"]["chain_bb18_repro"]["published"][1]["label"] = "X memory"
    _bad(m, "share a label")
    m = copy.deepcopy(REPRO)
    m["cases"][0]["label"] = "X memory"                      # its experiment has one value, without a label
    _bad(m, "label must be its experiment's published.label")
    # a case's own noise model: a reproduction's only.  Any other campaign is under one model
    assert {c.get("noise") for c in REPRO["cases"]} == {None, "ionq-chain-noise@1"}
    b = copy.deepcopy(BOARD)
    check_manifest(copy.deepcopy(b))
    b["cases"][0]["noise"] = b["model"]["noise"]
    check_manifest(copy.deepcopy(b))
    b["cases"][0]["noise"] = "ionq-chain-noise@1"
    _bad(b, "only a reproduction's case names its own")
    b = copy.deepcopy(BOARD)
    b["kind"] = "reproduced"
    _bad(b, "kind must be one of")


def test_the_default_list_of_campaigns_leaves_the_reproductions_out(tmp_path):
    """The board, the Tasks page, `qccd task` and every page cached before today take the newest open campaign
    of the default list: a reproduction published after the board's campaign must not become it."""
    pytest.importorskip("fastapi")
    from qccd.official.service import OfficialService
    from qccd.workspace.tasks import RELEASES_DIR
    svc = OfficialService(f"sqlite:///{tmp_path / 'o.db'}", RELEASES_DIR, tmp_path / "artifacts", kits_dir=tmp_path / "kits")
    svc.add_campaign(copy.deepcopy(BOARD))
    svc.add_campaign(copy.deepcopy(REPRO))
    assert [c["id"] for c in svc.campaigns("goal3")["campaigns"]] == [BOARD["id"]]
    every = {c["id"]: c["kind"] for c in svc.campaigns("all")["campaigns"]}
    assert every == {BOARD["id"]: "goal3", REPRO["id"]: "reproduction"}
    assert [c["id"] for c in svc.campaigns("reproduction")["campaigns"]] == [REPRO["id"]]
    # the manifest is served whole: the page has the experiments and the measured values from it
    got = svc.campaign(REPRO["id"])
    assert got["manifest"]["codes"] == REPRO["codes"] and got["manifest"]["kind"] == "reproduction"
    assert [c["id"] for c in got["cases"]] == [c["id"] for c in REPRO["cases"]]


def test_the_reproductions_names_are_the_users_and_the_chain_s_model_says_what_it_is():
    """The names the user gave on 2026-12-25, in one table.  The chain's noise model is the reproduction's run
    A1 (the user, 2026-12-25): its text carries the description word for word and the settings as numbers."""
    import families
    import repro
    from qccd.official.campaigns import REPRODUCTION
    from qccd.qec.noise import MODELS
    from qccd.site import goal3, goal3_tasks
    assert goal3_tasks.EXPERIMENTS[REPRODUCTION]["name"] == "Reproduced experiments"
    assert (repro.CAMPAIGN, repro.KIND, repro.CHAIN_NOISE) == ("goal3-repro@1", REPRODUCTION, "ionq-chain-noise@1")
    # Helios's tasks come later, in a campaign beside the chain's (the user, 2026-12-25)
    assert repro.HELIOS_CAMPAIGN == "goal3-repro-helios@1"
    assert list(repro.HELIOS.values()) == ["helios_color3_repro", "helios_color5_repro", "helios_color7_repro"]
    assert list(repro.CHAIN) == ["chain_bb18_repro", "chain_bb24_repro", "chain_bb30_repro", "chain_gb16_repro",
                                 "chain_gb26_repro", "chain_tor18_repro", "chain_tor16_repro", "chain_con16_repro"]
    assert [c["code"] for c in repro.CHAIN.values()] == [
        "BB[[18,4,3]]", "BB[[24,4,4]]", "BB[[30,4,5]]", "GB[[16,2,4]]", "GB[[26,2,5]]", "Tor[[18,2,3]]", "Tor[[16,2,4]]",
        "Con[[16,4,4]]"]
    t = repro.tasks()
    assert len(t) == 11 and {x["family"] for x in t.values()} == {"Helios", repro.CHAIN_FAMILY}
    # each chain task under both models: the chain's own and the study's graded one, unchanged
    assert all(x["noise"] == ((repro.CHAIN_NOISE, None) if x["family"] == "Chain" else (None,)) for x in t.values())
    # the family stands only among the reproductions: no column of the eight codes, a colour of its own
    assert families.REPRODUCED == (repro.CHAIN_FAMILY,) == ("Chain",)
    assert not set(families.REPRODUCED) & (set(families.FAMILIES) | set(families.RULES) | set(families.COLOURS))
    assert len(goal3.SERIES) == len(set(goal3.SERIES)) == len(families.FAMILIES) + len(families.REPRODUCED)
    # the chain's model: one fitted number, said so; what is off, said so
    st = repro.CHAIN_NOISE_SETTINGS
    assert [k for k, v in st.items() if v.get("fitted")] == ["r_2q"]
    assert st["r_2q"]["value"] * 1.25 == pytest.approx(7.83e-3) and "fitted" in st["r_2q"]["source"]
    assert repro.chain_r_2q("chain_bb30_repro") == pytest.approx(st["r_2q"]["value"] * 73.1 / 42.6)
    assert repro.chain_r_2q("chain_tor18_repro") == repro.chain_r_2q("chain_bb18_repro") == st["r_2q"]["value"]
    for word in ("One number is fitted", "7.83e-3", "BB[[18,4,3]] in the Z basis", "misses the X basis", "0.38 to 0.89",
                 "Reset error, the gates' leakage and the heating of the gate error are off",
                 "rejects fewer shots than the experiment did (14% against 44%"):
        assert word in repro.CHAIN_NOISE_ABOUT, word
    # it is a model like the study's: a text, a line among the models, the description in the text word for word
    from qccd.evalset import load
    from qccd.qec import noise
    assert repro.CHAIN_NOISE in MODELS and (ROOT / "qccd" / "evalset" / "library" / f"{repro.CHAIN_NOISE}.eval").is_file()
    assert load(repro.CHAIN_NOISE).about == repro.CHAIN_NOISE_ABOUT
    got = noise.describe(repro.CHAIN_NOISE)["settings"]
    assert {k: got[k] for k in st} == {k: v["value"] for k, v in st.items()}
    # no exponential dephasing time, no heat term and no repump: the paper reports none
    assert not {"t_lin", "slope", "repump_0"} & set(got)
    # its break-even line is its fitted gate: the average infidelity, no leakage
    assert goal3._break_even(repro.CHAIN_NOISE)["p"] == st["r_2q"]["value"] == repro.chain_r_2q("chain_bb18_repro")


def test_the_study_page_has_no_such_group_until_a_reproduction_is_open():
    pytest.importorskip("qccd.site.boards", reason="the site package is not in this tree")
    pytest.importorskip("stim")
    import families
    from qccd.official.campaigns import REPRODUCTION
    from qccd.qec.noise import MODELS
    from qccd.site import build, goal3, goal3_tasks
    d = goal3.data()
    E = goal3_tasks.EXPERIMENTS[REPRODUCTION]
    assert d["repro"] == {"kind": REPRODUCTION, "heading": E["name"], "what": E["what"], "id": "reproduced", "pages": {}}
    assert E["href"] == "../#" + d["repro"]["id"]
    page = goal3.page(build.PAGE, build.STYLE)
    # the group's place: after the eight codes' tables, before the next section, and empty
    at = [page.index(x) for x in ('<div id="g3-table"></div>', '<div class="g3-repro" id="g3-repro" hidden></div>',
                                  '<h2 id="gap" data-n="3">')]
    assert at == sorted(at)
    # its heading is in the page's data alone: nothing a reader or the contents rail sees says it
    seen = re.sub(r"<script.*?</script>|<style.*?</style>", "", page, flags=re.S)
    assert E["name"] not in seen and 'id="reproduced"' not in page
    assert E["name"] not in goal3.SCRIPT and "h.id = RP.id" in goal3.SCRIPT and "H('h3', null, RP.heading)" in goal3.SCRIPT
    assert "host.hidden = !rows.length; repRail(rows.length > 0);" in goal3.SCRIPT
    # no task, campaign or family of the reproductions is written into the page's code
    for name in ("goal3-repro", "_repro", "helios_color", "chain_", "ionq", *families.REPRODUCED):
        assert name not in goal3.SCRIPT, name
    # every open campaign of the board's kinds (its own, and the cases compiled again: tests/test_goal3_revision.py)
    # and of the reproductions is read, again every minute
    assert "var OPEN_KINDS = ['goal3'].concat(RV.kind ? [RV.kind] : [], RP.kind ? [RP.kind] : []);" in goal3.SCRIPT
    assert goal3.SCRIPT.count("C.loadOpen(API, OPEN_KINDS).then(take") == 2 and "C.load(API, null)" not in goal3.SCRIPT
    assert "function loadOpen(api, kinds)" in goal3_tasks.SHARED_JS and "'/campaigns?kind=all'" in goal3_tasks.SHARED_JS
    # its one link is declared for a person's agent, and every mark opens something
    assert "a.setAttribute('data-hint', 'goal3:reprotask')" in goal3.SCRIPT and "goal3:reprotask" in goal3.HINTS
    group = goal3.SCRIPT[goal3.SCRIPT.index("  var REP = [], RP = D.repro || {};"):goal3.SCRIPT.index("  function secondDecoder(")]
    assert "window.open(to, '_blank', 'noopener')" in group and "'; open its page'" in group and "'; open the paper'" in group
    assert "device" not in group.lower()
    # a line for every model this build can describe, each from the model's own settings
    assert set(d["breakeven"]) == {n for n in MODELS if goal3._break_even(n)} and d["noise_id"] in d["breakeven"]
    # the eight codes stand under one model: the archive's rows of every code name the same one
    assert {c["noise"] for c in d["codes"]} == {d["archive_noise"]}
    # the family of the reproductions has a colour after the six, and is no family of the page
    assert list(d["series"]) == d["families"] + list(families.REPRODUCED) and d["families"] == list(families.FAMILIES)
    assert d["series"]["Chain"] == goal3.SERIES[6]


JS = r"""
var D = __D__, ARCH = false, CAMP = null, RP = D.repro;
function camp(){ return !!CAMP && !ARCH; }
__SRC__
var out = {};
var board = __BOARD__, more = JSON.parse(JSON.stringify(board)), other = JSON.parse(JSON.stringify(board));
// a campaign that adds one case to the board's, and repeats one of its own
more.id = 'board-more@1'; more.cases = [more.cases[0], {id: 'surface5/grid9x9', code: 'surface5', point: 'grid9x9'}];
// one under another noise model: nothing of it is drawn
other.id = 'board-other@1'; other.model = {noise: 'qccd-noise@8', physics: board.model.physics};
other.cases = [{id: 'surface5/grid7x7', code: 'surface5', point: 'grid7x7'}];
CAMP = merge([board, more, other]);
out.merged = {id: CAMP.id, also: CAMP.also, s3: CAMP.by.surface3.length,
              s5: CAMP.by.surface5.map(function(k){ return [k.id, k._m ? k._m.id : null]; })};
// the eight codes: the campaign's model, for every code and every point of it
out.camp = [noiseOf(D.codes[0]), noiseOf(D.codes[7]), beM(D.codes[0]).noise, beAll().noise];
// the archive: each code's own rows' model
ARCH = true;
out.arch = [noiseOf(D.codes[0]), beAll() && beAll().noise];
D.codes[3].noise = 'qccd-noise@8';
out.split = [beM(D.codes[3]).noise, beM(D.codes[0]).noise, beAll()];       // the eight no longer under one model: no summary line
ARCH = false;
// a reproduced experiment: its case's own model, else its experiment's; a model nobody can describe has no line;
// a row that names its own gate's error (a model in which each code has its own) is held to that
var rc = {rep: true, code: 'x', k: 4, noise: 'qccd-noise@9'};
out.rep = [noiseOf(rc), noiseOf(rc, {nz: 'ionq-chain-noise@1'}), beM(rc, {nz: 'ionq-chain-noise@1'}).p, beM(rc, {nz: 'nobody@1'}),
           beM(rc, {nz: 'qccd-noise@8'}).noise, beM(rc).noise, noiseOf({rep: true, code: 'y'}),
           beM(rc, {nz: 'ionq-chain-noise@1', be2: 0.005})];
console.log(JSON.stringify(out));
"""


def test_the_page_merges_open_campaigns_and_draws_break_even_per_code(tmp_path):
    pytest.importorskip("qccd.site.boards", reason="the site package is not in this tree")
    pytest.importorskip("stim")
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    from qccd.site import goal3
    d = goal3.data()
    lite = {"codes": [{"code": c["code"], "k": c["k"], "noise": c["noise"]} for c in d["codes"]], "noise_id": d["noise_id"],
            "archive_noise": d["archive_noise"], "breakeven": d["breakeven"], "repro": d["repro"]}
    src = (re.search(r"  function noiseOf\(.*?(?=  // a block's rate per round)", goal3.SCRIPT, re.S).group(0)
           + re.search(r"  function index\(m\)\{.*?(?=  // `all`: every open campaign)", goal3.SCRIPT, re.S).group(0))
    board = {**BOARD, "model": {"noise": "qccd-noise@9", "physics": "qccd-physics@8"}}
    js = tmp_path / "merge.js"
    js.write_text(JS.replace("__D__", json.dumps(lite)).replace("__SRC__", src).replace("__BOARD__", json.dumps(board)),
                  encoding="utf-8")
    r = subprocess.run([node, str(js)], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout)
    # the newest is the board's; the other open campaign under the same model adds the case it alone has,
    # which keeps its own campaign; the one under another model adds nothing
    assert got["merged"] == {"id": BOARD["id"], "also": ["board-more@1"], "s3": 3,
                             "s5": [["surface5/grid6x6", None], ["surface5/grid9x9", "board-more@1"]]}
    assert got["camp"] == ["qccd-noise@9"] * 4
    assert got["arch"] == [d["archive_noise"], d["archive_noise"]]
    assert got["split"] == ["qccd-noise@8", d["archive_noise"], None]
    assert got["rep"] == ["qccd-noise@9", "ionq-chain-noise@1", d["breakeven"]["ionq-chain-noise@1"]["p"], None, "qccd-noise@8",
                          "qccd-noise@9", None, {"noise": "ionq-chain-noise@1", "p": 0.005, "own": True}]
    assert d["breakeven"]["ionq-chain-noise@1"]["p"] == pytest.approx(0.00783 / 1.25)
