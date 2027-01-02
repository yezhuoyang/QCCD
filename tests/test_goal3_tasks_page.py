"""Goal 3 as tasks, on the website (docs/goal3-tasks.md): board/goal3/tasks/ and Goal 3 reading a campaign.

Against the REAL official service (qccd/official/campaigns.py on a loopback port, the campaign of
tests/fixtures/goal3_campaign.json loaded with add_campaign and its results made with claim_task and
submit_result: surface3's grid4x4 finished, c2lr4x4 unfinished with one rejected upload,
cyclone2_n9 disputed, and surface5's grid6x6 that nobody has sampled), behind a stand-in for the
site (the pages, /api/me, and /api/leaderboard/grant signing real grants of purpose "tasks"), in
real headless Chrome:

* the Tasks page lists the campaign's cases with a status chip that is a word, not a colour, their
  progress, contributors and pooled rate; a case's Submit opens its submit box first (a file for another
  case is refused there, with why) and under it every submission with its verdict and why; the page
  says where to submit under its top buttons, in each claim's steps and in the command-line fold-out;
* Take the next task gets a grant of purpose "tasks" from the site and claims with it, then shows the
  exact command and the kit; Submit result checks a result.json before sending, posts
  {grant, result}, and shows the stored submission; a file that is not a result is never sent;
* signed out, the buttons say "Sign in to take tasks"; with the server down, the page says so;
* every control on both pages is declared for agents (data-hint + window.QCCD_HINTS);
* Goal 3 draws the campaign's pooled rates (solid finished, hollow unfinished, a ring when disputed),
  its tables gain a status column and fit the sheet, the archive is a toggle, and the Tasks link appears.
"""

from __future__ import annotations

import copy
import json
import os
import re
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, unquote, urlparse

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("uvicorn")

REPO = Path(__file__).resolve().parents[1]
MANIFEST = json.loads((REPO / "tests" / "fixtures" / "goal3_campaign.json").read_text(encoding="utf-8"))
CID = MANIFEST["id"]
SPEC = {c["id"]: c for c in MANIFEST["cases"]}
SECRET = "g" * 40
#: the site's accounts, as the official service names a grant's person ("site:" + its id)
PEOPLE = {"ada": {"id": "site:3", "name": "Ada Lovelace", "uploader": None},
          "grace": {"id": "site:4", "name": "Grace Hopper", "uploader": None},
          "alan": {"id": "site:5", "name": "Alan Turing", "uploader": None}}
#: the seed of a case's n-th shard
BASE = MANIFEST["seed_base"] * 1_000_000

from chrome_path import CHROME  # noqa: E402


def _site_page(page: str, depth: int) -> str:
    """What the site build's put() makes of a page: the bar, the comment layer, the footer."""
    from qccd.site import shell
    page = shell.with_nav(page, depth, "board")
    return page.replace("__FOOTER__", shell.FOOTER).replace("__SITEROOT__", "../" * depth)


@pytest.fixture(scope="module")
def pages():
    from qccd.site import goal3, goal3_tasks
    g3 = goal3.page()
    assert g3, "this tree builds no Goal 3 page"
    return {"/board/goal3/": _site_page(g3, 2),
            "/board/goal3/tasks/": _site_page(goal3_tasks.page(), 3)}


def test_the_tasks_page_builds_and_declares_every_control():
    from qccd.site import goal3, goal3_tasks
    p = goal3_tasks.page(codes=[{"code": "surface3", "short": "Surface d=3", "title": "t"}])
    assert "<h1>Joint-contribution tasks</h1>" in p and "/official/v1" in p and "/api/leaderboard/grant" in p
    # the page speaks of the study and its experiments, not of "Goal 3" (the user, 2026-12-12)
    from qccd.site import paper
    seen = re.sub(r"<script.*?</script>|<style.*?</style>", "", p, flags=re.S)
    assert "Goal 3" not in re.sub(r"<[^>]+>", " ", seen) and paper.TITLE in seen
    for said in re.findall(r"'((?:[^'\\]|\\.)*)'", goal3_tasks.SCRIPT):
        assert "Goal 3" not in said, said
    assert all("Goal 3" not in v["t"] + v["d"] for v in goal3_tasks.HINTS.values())
    assert "<title>Joint-contribution tasks - QCCD studio</title>" in p
    # the criterion is in sight above the cases, as three conditions, with the goal (the user, 2026-12-12)
    from qccd.qec import precision
    rule = p[p.index('<div class="g3t-rule" id="finished">'):p.index('<div id="g3t-levels" hidden>')]
    assert "all three of these hold for its pooled, accepted results" in rule and rule.count("<li>") == 3
    assert f"The goal is &plusmn;10%, which needs {precision.COMPARE_ERRORS} logical" in rule and precision.COMPARE_ERRORS == 400
    assert "<b>Enough data.</b>" in rule and "<b>Two people.</b>" in rule and "<b>Agreement.</b>" in rule
    assert p.index('id="finished"') < p.index('id="g3t-table"') and "<details" not in rule
    assert '"goal_errors":400' in p and "function rule()" in goal3_tasks.SCRIPT
    assert "purpose: 'tasks'" in p and "python run.py --seed" in p and "qccd task next --repeat" in p
    # every hint key the script writes has its description, and every description a control
    used = set(re.findall(r"'(goal3tasks:[\w-]+)'", goal3_tasks.SCRIPT))
    assert used == set(goal3_tasks.HINTS), (used ^ set(goal3_tasks.HINTS))
    assert all(v["t"] and v["d"] for v in goal3_tasks.HINTS.values())
    assert {"goal3:code", "goal3:archive"} <= set(goal3.HINTS)
    # the labels the contract and the project lead name
    for label in ("Take the next task", "Claim a shard", "Download kit", "'Submit'", "Submit result", "Choose result.json",
                  "Submit your result for ", "Submissions (", "Sign in to take tasks"):
        assert label in p, label


def test_the_site_build_puts_the_page_beside_goal_3(section_pages):
    from qccd.site.sections import board
    pages = section_pages(board.goal_3)
    assert pages["board/goal3/index.html"]["depth"] == 2 and pages["board/goal3/tasks/index.html"]["depth"] == 3


# ------------------------------------------------------------------ the real service, and a stand-in for the site

def _result(case: str, seed: int, shots: int, errors: int, **over) -> dict:
    r = {"schema": "qccd.goal3_result.v1", "campaign": CID, "case": case, "stim_sha256": SPEC[case]["stim_sha256"],
         "seed": seed, "shots": shots, "errors": errors, "gate_set": "ms",
         "decoder": {"name": SPEC[case]["decoder"]["name"], "version": SPEC[case]["decoder"]["version"], "config": {}},
         "versions": {"python": "3.14.0", "stim": "1.15.0"}, "seconds": 41.3, "platform": "test"}
    r.update(over)
    return r


def _seed(svc) -> None:
    """The campaign's history: grid4x4 finished by three people, c2lr4x4 with one accepted and one
    rejected upload, cyclone2_n9 disputed (Alan's shard is far from everyone else's: the case's one test of
    agreement, at a family-wise 0.1%, rejects)."""
    def run(who, case, errors, **over):
        c = svc.claim_task(CID, PEOPLE[who], case)
        rec = svc.submit_result(CID, PEOPLE[who], _result(case, c["seed"], c["shots"], errors, **over))
        assert rec["status"] == ("rejected" if over else "accepted"), rec
    for who, e in (("ada", 43), ("grace", 39), ("ada", 45), ("grace", 41), ("alan", 44)):
        run(who, "surface3/grid4x4", e)
    run("ada", "surface3/c2lr4x4", 41)
    run("grace", "surface3/c2lr4x4", 12, stim_sha256="f" * 64)
    for who, e in (("ada", 380), ("grace", 392), ("ada", 385), ("grace", 383), ("alan", 250)):
        run(who, "surface3/cyclone2_n9", e)
    got = {c["id"]: c["status"] for c in svc.campaign(CID)["cases"]}
    assert got == {"surface3/grid4x4": "finished", "surface3/c2lr4x4": "unfinished",
                   "surface3/cyclone2_n9": "disputed", "surface5/grid6x6": "unfinished"}, got


def _serve(app) -> tuple:
    import uvicorn
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)
    return server, f"http://127.0.0.1:{port}"


class World:
    def __init__(self, pages):
        self.pages, self.signed, self.api_up, self.has_campaign = pages, True, True, True
        self.posts: list = []


def _handler(world: World):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, status, body, ctype="application/json"):
            data = body if isinstance(body, bytes) else body.encode("utf-8") if isinstance(body, str) \
                else json.dumps(body).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", ctype + ("" if "charset" in ctype else "; charset=utf-8"))
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _raw(self):
            n = int(self.headers.get("Content-Length") or 0)
            return self.rfile.read(n) if n else b""

        def _official(self, method, raw=None):
            """nginx's /official/ -> the official service (the one with the campaign, or one without)"""
            if not world.api_up:
                return self._send(502, "<html>Bad Gateway</html>", "text/html")
            to = (world.official if world.has_campaign else world.empty) + self.path[len("/official"):]
            req = urllib.request.Request(to, data=raw if method == "POST" else None, method=method,
                                         headers={"Content-Type": "application/json", "Accept": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    return self._send(r.status, r.read(), r.headers.get("Content-Type", "application/json"))
            except urllib.error.HTTPError as e:
                return self._send(e.code, e.read(), e.headers.get("Content-Type", "application/json"))

        def do_GET(self):
            path = urlparse(self.path).path
            if path in world.pages:
                return self._send(200, world.pages[path], "text/html")
            if path.startswith("/static/site/"):
                from qccd.site import shell
                name = path.rsplit("/", 1)[1]
                return self._send(200, shell.files([])[name], "text/css" if name.endswith(".css") else "text/javascript")
            if path == "/api/me":
                return self._send(200, {"user": {"name": "Ada Lovelace", "id": 3}}) if world.signed else \
                    self._send(401, {"error": "not signed in"})
            if path.startswith("/official/"):
                return self._official("GET")
            return self._send(404, {"error": "not found"})

        def do_POST(self):
            path, raw = urlparse(self.path).path, self._raw()
            body = json.loads(raw or b"{}")
            world.posts.append([unquote(path), body])
            if path == "/__mock":
                for k, v in body.items():
                    setattr(world, k, v)
                return self._send(200, {"ok": True})
            if path == "/__submit":
                # someone else, elsewhere, claims a shard and submits its result to the real service
                who, case = PEOPLE[body["who"]], body["case"]
                c = world.svc.claim_task(CID, who, case)
                rec = world.svc.submit_result(CID, who, _result(case, c["seed"], c["shots"], body["errors"]))
                return self._send(200, {"status": rec["status"]})
            if path == "/api/leaderboard/grant":
                # the site's own grant (comments_api.leaderboard_grant): the signed-in person, five minutes
                if not world.signed:
                    return self._send(401, {"error": "not signed in"})
                from qccd.official.accounts import sign_grant
                now = time.time()
                g = sign_grant({"v": 1, "aud": "qccd-official", "sub": "3", "name": "Ada Lovelace",
                                "purpose": body.get("purpose"), "code": None, "iat": now, "exp": now + 300,
                                "jti": f"j{len(world.posts)}"}, SECRET.encode())
                return self._send(200, {"grant": g, "user": {"name": "Ada Lovelace"}})
            if path.startswith("/official/"):
                return self._official("POST", raw)
            return self._send(404, {"error": "not found"})
    return H


# ------------------------------------------------------------------ variants, made with the real service
# docs/goal3-tasks.md "Variants" and "Any decoder, reproducible by anyone": a gate set chosen when
# claiming, any decoder declared with the result (a custom one with its source), pooled per variant.

TN_SOURCE = "def make(dem):\n    raise NotImplementedError\n"
TN = {"name": "tensornet", "version": "0.3", "config": {"bond": 16},
      "description": "A tensor-network maximum-likelihood decoder for small codes.", "url": "https://example.org/tensornet",
      "source": {"kind": "file", "filename": "tensornet.py", "entry": "tensornet:make",
                 "sha256": __import__("hashlib").sha256(TN_SOURCE.encode()).hexdigest(), "text": TN_SOURCE}}
BPOSD = {"name": "bposd", "version": "0.2.1", "config": {"bp_method": "product_sum", "osd_method": "osd_cs", "osd_order": 7}}


def _seed_variants(svc) -> dict:
    """grid4x4 in RZZ with BP-OSD (one person), and in MS with a decoder of Alan's own, finished by two
    people; cyclone2_n9 in RZZ with PyMatching.  Returns each variant's vid."""
    def run(who, case, gate_set, decoder, errors):
        c = svc.claim_task(CID, PEOPLE[who], case, gate_set=gate_set)
        g = SPEC[case]["gate_sets"][gate_set]
        rec = svc.submit_result(CID, PEOPLE[who], _result(case, c["seed"], c["shots"], errors, gate_set=gate_set,
                                                          stim_sha256=g["stim_sha256"], decoder=decoder))
        assert rec["status"] == "accepted", rec
        return rec["variant"]
    vids = {"bposd": run("grace", "surface3/grid4x4", "rzz", BPOSD, 45),
            "tn": run("alan", "surface3/grid4x4", "ms", TN, 115)}
    assert run("grace", "surface3/grid4x4", "ms", TN, 120) == vids["tn"]
    vids["rzz_pm"] = run("ada", "surface3/cyclone2_n9", "rzz", {**SPEC["surface3/cyclone2_n9"]["decoder"], "config": {}}, 180)
    return vids


@pytest.fixture
def world(pages, tmp_path, monkeypatch):
    from qccd.official.service import OfficialService, create_app
    from qccd.releases import RELEASES_DIR
    monkeypatch.setenv("QCCD_ACCOUNT_SECRET", SECRET)
    svc = OfficialService(f"sqlite:///{tmp_path / 'o.db'}", RELEASES_DIR, tmp_path / "artifacts",
                          kits_dir=tmp_path / "kits")
    svc.add_campaign(copy.deepcopy(MANIFEST))
    _seed(svc)
    empty = OfficialService(f"sqlite:///{tmp_path / 'e.db'}", RELEASES_DIR, tmp_path / "artifacts-e",
                            kits_dir=tmp_path / "kits-e")
    w = World(pages)
    w.svc = svc
    s1, w.official = _serve(create_app(svc))
    s2, w.empty = _serve(create_app(empty))
    s = ThreadingHTTPServer(("127.0.0.1", 0), _handler(w))
    threading.Thread(target=s.serve_forever, daemon=True).start()
    w.base = f"http://127.0.0.1:{s.server_address[1]}"
    yield w
    s.shutdown()
    s1.should_exit = s2.should_exit = True


def _drive(tmp_path, pages, steps):
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({"chrome": CHROME, "pages": pages, "steps": steps}), encoding="utf-8")
    r = subprocess.run(["node", str(REPO / "tests" / "workspace_browser.mjs"), str(spec)], capture_output=True,
                       timeout=300, cwd=REPO)
    out = json.loads(r.stdout.decode("utf-8") or "{}")
    assert not out.get("fatal"), out
    return out


def _shots(tmp_path) -> Path:
    d = Path(os.environ.get("QCCD_SHOTS") or tmp_path)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _val(out, i):
    assert i < len(out["steps"]), ("the run stopped early", out["steps"][-1], out.get("logs"))
    st = out["steps"][i]
    assert "error" not in st and st.get("ok", True), json.dumps(out)[:4000]
    return json.loads(st["value"]) if isinstance(st.get("value"), str) and st["value"][:1] in "[{" else st.get("value")


#: each case row: its id, its cells' text, and (last) its controls' labels joined by '|'
ROWS = ("JSON.stringify([].map.call(document.querySelectorAll('#g3t-table tr[data-case]'), function(tr){"
        " var cells = [].slice.call(tr.children, 0, -1).map(function(td){ return td.innerText.replace(/\\s+/g, ' ').trim(); });"
        " var acts = [].map.call(tr.lastElementChild.querySelectorAll('a, button'), function(e){ return e.textContent; }).join('|');"
        " return [tr.getAttribute('data-case')].concat(cells, [acts]); }))")
#: every control inside the page's own part: declared, with a description an agent can read
DECLARED = ("JSON.stringify([].filter.call(document.querySelectorAll('#g3t button, #g3t input, #g3t select, #g3t textarea, "
            "#g3 button, #g3 input, #g3 select'), function(e){ var k = e.getAttribute('data-hint');"
            " return !k || !(window.QCCD_HINTS || {})[k]; }).map(function(e){ return e.outerHTML.slice(0, 120); }))")


@pytest.mark.browser
def test_the_tasks_page_lists_claims_and_submits(world, tmp_path):
    shots = _shots(tmp_path)
    # the next task for Ada is surface5/grid6x6 (nobody on it yet), its first shard: seed BASE + 0
    result = _result("surface5/grid6x6", BASE, 100000, 3)
    other = _result("surface3/grid4x4", BASE + 1, 100000, 3)
    give = ("(function(id, text, name){ var inp = document.getElementById(id), dt = new DataTransfer();"
            " dt.items.add(new File([text], name, {type: 'application/json'})); inp.files = dt.files;"
            " inp.dispatchEvent(new Event('change')); return 'given'; })")
    panel = "document.querySelector('tr[data-panel=\"%s\"]')"
    submit = "document.querySelector('tr[data-case=\"%s\"] button[data-hint=\"goal3tasks:submit\"]').click(); 1"
    steps = [
        {"wait": "document.querySelectorAll('#g3t-table tr[data-case]').length === 3 && !!document.getElementById('g3t-next')",
         "timeout": 30000, "stopOnFail": True},                                                                   # 0
        {"eval": "JSON.stringify({sum: document.getElementById('g3t-sum').innerText, model: document.getElementById('g3t-model').innerText,"
                 " tabs: [].map.call(document.querySelectorAll('#g3t-tabs button'), function(b){ return [b.textContent, b.getAttribute('aria-selected')]; }),"
                 " bar: document.getElementById('g3t-bar').innerText, remind: document.getElementById('g3t-remind').innerText,"
                 " how: [].map.call(document.querySelectorAll('details.g3t-how'), function(d){ return d.textContent; }).join(' '),"
                 " text: document.getElementById('g3t').innerText})"},                                           # 1
        {"eval": ROWS},                                                                                           # 2
        # Submit on the disputed case: its submit box first, its submissions under it
        {"eval": submit % "surface3/cyclone2_n9"},                                                               # 3
        {"wait": (panel % "surface3/cyclone2_n9") + " && " + (panel % "surface3/cyclone2_n9") + ".querySelectorAll('.g3t-list table tr').length === 6",
         "timeout": 10000},                                                                                       # 4
        {"eval": "JSON.stringify({box: " + (panel % "surface3/cyclone2_n9") + ".querySelector('[data-submit]').innerText,"
                 " first: " + (panel % "surface3/cyclone2_n9") + ".firstElementChild.firstElementChild.getAttribute('data-submit'),"
                 " head: " + (panel % "surface3/cyclone2_n9") + ".querySelector('h4.g3t-subh').innerText,"
                 " rows: [].map.call(" + (panel % "surface3/cyclone2_n9") + ".querySelectorAll('.g3t-list table tr'), function(tr){"
                 " return tr.innerText.replace(/\\s+/g, ' ').trim(); })})"},                                    # 5
        {"eval": submit % "surface3/c2lr4x4"},                                                                    # 6
        {"wait": (panel % "surface3/c2lr4x4") + " && " + (panel % "surface3/c2lr4x4") + ".querySelectorAll('.g3t-list table tr').length === 3",
         "timeout": 10000},                                                                                       # 7
        {"eval": (panel % "surface3/c2lr4x4") + ".innerText.replace(/\\s+/g, ' ')"},                            # 8
        {"eval": DECLARED},                                                                                       # 9
        # a result for another case, chosen in c2lr4x4's box: refused there, with why
        {"eval": give + "('g3t-file-surface3-c2lr4x4', " + json.dumps(json.dumps(other)) + ", 'result.json')"},   # 10
        {"wait": "/Not here/.test(document.querySelector('[data-submit=\"surface3/c2lr4x4\"]').innerText)", "timeout": 5000},  # 11
        {"eval": "JSON.stringify({text: document.querySelector('[data-submit=\"surface3/c2lr4x4\"]').innerText,"
                 " send: !!document.querySelector('[data-submit=\"surface3/c2lr4x4\"] button[data-hint=\"goal3tasks:send\"]')})"},  # 12
        {"eval": "document.querySelector('[data-submit=\"surface3/c2lr4x4\"] button[data-hint=\"goal3tasks:cancel\"]').click(); 1"},  # 13
        # take the next task: a grant, then the claim, then the box with the command, the kit and where to submit
        {"eval": "document.getElementById('g3t-next').click(); 1"},                                               # 14
        {"wait": "!!document.querySelector('#g3t-claims .g3t-box')", "timeout": 10000, "stopOnFail": True},     # 15
        {"eval": "JSON.stringify({text: document.querySelector('#g3t-claims .g3t-box').innerText,"
                 " kit: document.querySelector('#g3t-claims .g3t-box a[download]').getAttribute('href'),"
                 " step3: document.querySelector('#g3t-claims .g3t-step3').innerText,"
                 " button: !!document.querySelector('#g3t-claims .g3t-step3 button[data-hint=\"goal3tasks:submit\"]')})"},  # 16
        # back to surface3, its two cases open, for the picture
        {"eval": "document.querySelector('#g3t-tabs button').click(); window.scrollTo(0, 0); 1"},                  # 17
        {"shot": str(shots / "tasks_page.png"), "full": True},                                                    # 18
        # a file that is not a result, at the top: never offered for sending
        {"eval": give + "('g3t-file', '{\"schema\": \"something else\", \"shots\": 5}', 'bad.json')"},          # 19
        {"wait": "!document.getElementById('g3t-sub').hidden", "timeout": 5000},                                # 20
        {"eval": "JSON.stringify({text: document.getElementById('g3t-sub').innerText, send: !!document.getElementById('g3t-send')})"},  # 21
        # the claim's own Submit: the case's row opens on its tab, and its box takes the result
        {"eval": "document.querySelector('#g3t-claims .g3t-step3 button').click(); 1"},                           # 22
        {"wait": "!!document.getElementById('g3t-file-surface5-grid6x6')", "timeout": 5000, "stopOnFail": True},  # 23
        {"eval": give + "('g3t-file-surface5-grid6x6', " + json.dumps(json.dumps(result)) + ", 'result.json')"},  # 24
        {"wait": "!!document.querySelector('[data-submit=\"surface5/grid6x6\"] button[data-hint=\"goal3tasks:send\"]')",
         "timeout": 5000, "stopOnFail": True},                                                                    # 25
        {"eval": "document.querySelector('[data-submit=\"surface5/grid6x6\"]').innerText"},                      # 26
        {"eval": "document.querySelector('[data-submit=\"surface5/grid6x6\"] button[data-hint=\"goal3tasks:send\"]').click(); 1"},  # 27
        {"wait": "/Stored, and accepted/.test(document.querySelector('[data-submit=\"surface5/grid6x6\"]').innerText)"
                 " && /Submissions \\(1, 1 accepted\\)/.test(" + (panel % "surface5/grid6x6") + ".innerText)", "timeout": 10000},  # 28
        {"eval": "JSON.stringify({sub: document.querySelector('[data-submit=\"surface5/grid6x6\"]').innerText,"
                 " list: " + (panel % "surface5/grid6x6") + ".querySelector('.g3t-list').innerText,"
                 " claims: document.querySelectorAll('#g3t-claims .g3t-box').length,"
                 " tab: document.querySelector('#g3t-tabs button[aria-selected=true]').textContent})"},         # 29
    ]
    out = _drive(tmp_path, {"a": world.base + "/board/goal3/tasks/#surface3"}, steps)
    head = _val(out, 1)
    assert "4 cases, 1 finished, 2 unfinished, 1 disputed; 3 people contributing" in head["sum"], head
    # the page names the experiment itself; the campaign's own title is the operator's
    assert head["sum"].startswith("Experiment 1 · Every architecture under the full error model: "), head
    assert "goal3-4ms@1" in head["model"] and "4 m/s" in head["model"]
    assert head["tabs"] == [["Surface d=3  1/3", "true"], ["Surface d=5  0/1", "false"]], head
    assert "Take the next task" in head["bar"] and "Submit result" in head["bar"] and "Ada Lovelace" in head["bar"]
    # where to submit: under the top buttons, and in the command-line fold-out
    assert head["remind"] == ("Ran a task? Submit its result.json here: press Submit results above (one file, or every file of a "
                              "batch at once), or Submit on the case’s row.")
    assert ("qccd task next submits by itself; a result.json you ran by hand: qccd task submit result.json, "
            "or Submit on this page.") in head["how"]
    # the page's word is Submit; "record" names nothing on it
    assert not re.search(r"record", head["text"] + head["how"], re.I), "the word 'record' is still on the page"
    rows = {r[0]: r[1:] for r in _val(out, 2)}
    assert set(rows) == {"surface3/grid4x4", "surface3/c2lr4x4", "surface3/cyclone2_n9"}
    g, c, y = rows["surface3/grid4x4"], rows["surface3/c2lr4x4"], rows["surface3/cyclone2_n9"]
    # the status is a word (and a glyph), not a colour
    assert (g[1], c[1], y[1]) == ("✓ Finished", "◔ Unfinished", "! Disputed"), (g[1], c[1], y[1])
    assert "212 of 200 errors" in g[2] and "500,000 of 2,000,000 shots" in g[2]
    assert g[3].startswith("Ada Lovelace, Grace Hopper, Alan Turing") and "3 people; a case needs 2" in g[3]
    assert "41 of 200 errors" in c[2] and c[3].startswith("Ada Lovelace") and "1 person; a case needs 2" in c[3]
    E = "[⁰¹²³⁴⁵⁶⁷⁸⁹]+"
    assert re.fullmatch(rf"\d\.\d\d×10⁻{E} \d\.\d\d×10⁻{E} to \d\.\d\d×10⁻{E}", g[4]), g[4]
    # every case: its kit, a gate set to claim a shard in, and a submission
    assert g[5] == "Download kit|Claim a shard|Submit" and c[5] == g[5], (g[5], c[5])
    p = _val(out, 5)
    assert p["first"] == "surface3/cyclone2_n9", "the submit box is not the first thing in the case's row"
    assert p["box"].startswith("Submit your result for surface3/cyclone2_n9") and "Choose result.json" in p["box"], p["box"]
    assert p["head"] == "Submissions (5, 5 accepted)", p["head"]
    rec = p["rows"]
    assert rec[0].lower().startswith("who when gate set decoder seed shots errors rate per round (95%) verdict, and why")
    assert sum("Accepted, disagrees" in r for r in rec) == 1 and any("Alan Turing" in r and "disagrees" in r for r in rec)
    assert sum("agrees with the rest" in r for r in rec) == 4 and all(str(BASE)[:8] in r for r in rec[1:])
    p2 = _val(out, 8)
    assert "Rejected" in p2 and "its stim_sha256 is not the case's ms circuit: it sampled another circuit" in p2
    assert "Submissions (2, 1 accepted)" in p2 and "not judged yet" in p2
    assert _val(out, 9) == [], "controls on the Tasks page that agents cannot recognise"
    wrong = _val(out, 12)
    assert "it is a result for surface3/grid4x4, not for surface3/c2lr4x4" in wrong["text"] and not wrong["send"], wrong
    claim = _val(out, 16)
    assert f"python run.py --seed {BASE} --shots 100000 --result result.json" in claim["text"], claim
    assert "Claimed: surface5/grid6x6" in claim["text"] and "24 hours" in claim["text"]
    assert claim["kit"] == "../kits/surface5/grid6x6.zip"       # relative to Goal 3's page, from tasks/
    assert claim["step3"].startswith("Ran a task? Submit its result.json here: press Submit results above (one file, "
                                     "or every file of a batch at once), or Submit on the case’s row.") and claim["button"], claim
    bad = _val(out, 21)
    assert "not a result file of the study" in bad["text"] and not bad["send"], bad
    pre = _val(out, 26)
    for want in ("Submit your result for surface5/grid6x6", "1. Your result.json", "2. What you ran", CID, str(BASE), "100,000",
                 "Fixed by the task: the circuit, the machine, 4 m/s, qccd-noise@3. Yours to choose: the gate set and the decoder."):
        assert want in pre, (want, pre)
    done = _val(out, 29)
    assert "Stored, and accepted" in done["sub"] and "Ada Lovelace" in done["sub"], done
    assert "Ada Lovelace" in done["list"] and done["tab"] == "Surface d=5  0/1", done
    assert done["claims"] == 0                                       # the claim it answered is put away
    # what went over the wire: a grant of purpose "tasks" before every write, sent as {"grant": g, ...}
    posts = [p for p in world.posts if p[0] != "/__mock"]
    assert [p[0] for p in posts] == ["/api/leaderboard/grant", f"/official/v1/campaigns/{CID}/claim",
                                     "/api/leaderboard/grant", f"/official/v1/campaigns/{CID}/results"], posts
    assert posts[0][1] == {"purpose": "tasks"} and posts[2][1] == {"purpose": "tasks"}
    assert set(posts[1][1]) == {"grant", "gate_set"} and posts[1][1]["gate_set"] == "ms"   # no case: the next task
    assert set(posts[3][1]) == {"grant", "result"} and posts[3][1]["result"] == result
    # and the service holds it: accepted, credited to the grant's person
    rec = world.svc.case_record(CID, "surface5/grid6x6")
    assert [(r["status"], r["by"], r["seed"]) for r in rec["results"]] == [("accepted", "Ada Lovelace", BASE)]


@pytest.mark.browser
def test_signed_out_and_server_down(world, tmp_path):
    world.signed = False
    steps = [
        {"wait": "document.querySelectorAll('#g3t-table tr[data-case]').length === 3", "timeout": 30000, "stopOnFail": True},
        {"eval": "JSON.stringify({bar: document.getElementById('g3t-bar').innerText,"
                 " next: !!document.getElementById('g3t-next'), file: !!document.getElementById('g3t-file'),"
                 " rows: [].map.call(document.querySelectorAll('#g3t-table tr[data-case] td.acts button'), function(b){ return b.textContent; })})"},
        {"eval": DECLARED},
        {"http": {"method": "POST", "url": world.base + "/__mock", "body": {"api_up": False}}},
        {"open": "b", "url": world.base + "/board/goal3/tasks/"},
        {"page": "b", "wait": "/did not answer/.test(document.getElementById('g3t-note').innerText)", "timeout": 20000},
        {"page": "b", "eval": "JSON.stringify({note: document.getElementById('g3t-note').innerText,"
                              " main: document.getElementById('g3t-main').hidden})"},
        {"http": {"method": "POST", "url": world.base + "/__mock", "body": {"api_up": True, "has_campaign": False}}},
        {"open": "c", "url": world.base + "/board/goal3/tasks/"},
        {"page": "c", "wait": "/No campaign is open yet/.test(document.getElementById('g3t-note').innerText)", "timeout": 20000},
    ]
    out = _drive(tmp_path, {"a": world.base + "/board/goal3/tasks/"}, steps)
    s = _val(out, 1)
    assert "Sign in to take tasks" in s["bar"] and not s["next"] and not s["file"], s
    # every claim asks for a sign-in; Submit opens to every reader (its box then asks for a sign-in)
    assert s["rows"].count("Sign in to take tasks") == 3 and s["rows"].count("Submit") == 3, s
    assert _val(out, 2) == []
    down = _val(out, 6)
    assert "The official server did not answer" in down["note"] and down["main"], down
    assert out["steps"][9]["ok"], out["steps"][9]
    # nothing was written while signed out
    assert not [p for p in world.posts if p[0].startswith("/official/")]


#: the main progress bar drawn from a made-up campaign list: two open campaigns whose cases one person's
#: results took to the target (`reached`), one closed; and a list from a server that has no such count
ONE_PERSON = (
    "(function(){ var C = window.QCCD_G3C, h = document.createElement('div'); document.body.appendChild(h);"
    " C.overall(h, {campaigns: ["
    "  {id: 'goal3-x@1', kind: 'goal3', cases: 200, counts: {finished: 150, unfinished: 40, disputed: 10}, reached: 30},"
    "  {id: 'goal3-ladder@9', kind: 'noise_ladder', cases: 800, counts: {finished: 0, unfinished: 800, disputed: 0}, reached: 400},"
    "  {id: 'goal3-old@1', kind: 'goal3', closed: true, cases: 5, counts: {finished: 5}, reached: 5}]}, 'tasks/');"
    " var bars = [].map.call(h.querySelectorAll('[role=progressbar]'), function(b){ return [b.getAttribute('aria-valuenow'),"
    "  b.getAttribute('aria-valuemax'), [].map.call(b.children, function(i){ return (i.className ? i.className + ' ' : '') + i.style.width; }),"
    "  b.getAttribute('aria-valuetext')]; }), text = h.innerText.replace(/\\s+/g, ' ');"
    " C.overall(h, {campaigns: [{id: 'goal3-x@1', kind: 'goal3', cases: 4, counts: {finished: 1, unfinished: 3, disputed: 0}}]}, null);"
    " var b = h.querySelector('[role=progressbar]'), plain = [b.firstChild.style.width, b.children.length, b.getAttribute('aria-valuetext')];"
    " if (h.querySelector('.g3p-w')) plain.push('a second line');"
    " h.remove(); return JSON.stringify({text: text, bars: bars, plain: plain}); })()")


@pytest.mark.browser
def test_goal3_reads_the_campaign(world, tmp_path):
    shots = _shots(tmp_path)
    marks = ("JSON.stringify((function(){ var svg = document.querySelectorAll('#g3-panels svg')[1];"
             " var c = [].slice.call(svg.querySelectorAll('g.pt circle:not(.hit):not(.dsp)'));"
             " return {solid: c.filter(function(e){ return e.getAttribute('fill') !== '#fff'; }).length,"
             " hollow: c.filter(function(e){ return e.getAttribute('fill') === '#fff'; }).length,"
             " rings: svg.querySelectorAll('circle.dsp').length,"
             " links: [].map.call(svg.querySelectorAll('g.pt.go'), function(g){ return g.getAttribute('aria-label'); }),"
             " heads: [].map.call(document.querySelectorAll('#g3-table th'), function(t){ return t.textContent; }),"
             " zheads: [].map.call(document.querySelectorAll('#g3-zips th'), function(t){ return t.textContent; }),"
             " rows: [].map.call(document.querySelectorAll('#g3-zips tr'), function(t){ return t.innerText.replace(/\\s+/g, ' '); }),"
             # every table on the sheet fits it: no sideways scroll
             " wide: [].filter.call(document.querySelectorAll('#g3-table .tw, #g3-zips .tw'), function(w){"
             " return w.scrollWidth > w.clientWidth + 1; }).map(function(w){ return [w.parentNode.id, w.scrollWidth, w.clientWidth,"
             " [].map.call(w.querySelectorAll('tr:nth-child(2) > td'), function(td){ return td.offsetWidth; })]; }),"
             " camp: document.getElementById('g3-camp').hidden ? null : document.getElementById('g3-camp').innerText, tasks: !document.getElementById('g3-tasks').hidden,"
             " prog: document.getElementById('g3-progress').hidden ? null : document.getElementById('g3-progress').innerText.replace(/\\s+/g, ' '),"
             " bars: [].map.call(document.querySelectorAll('#g3-progress [role=progressbar]'), function(b){"
             " return [b.getAttribute('aria-valuenow'), b.getAttribute('aria-valuemax'), b.firstChild.style.width]; }),"
             " key: !document.getElementById('g3-key-camp').hidden}; })())")
    tip = ("(function(){ var g = [].filter.call(document.querySelectorAll('#g3-panels svg')[0].querySelectorAll('g.pt'), function(g){"
           " return /c2lr4x4/.test(g.getAttribute('aria-label') || ''); })[0]; g.dispatchEvent(new MouseEvent('mouseenter', {clientX: 300, clientY: 300}));"
           " return document.querySelector('.g3-tip').innerText; })()")
    steps = [
        {"wait": "!document.getElementById('g3-tasks').hidden && document.querySelectorAll('#g3-panels svg').length === 2"
                 " && !document.getElementById('g3-progress').hidden",
         "timeout": 30000, "stopOnFail": True},                                                                   # 0
        {"eval": marks},                                                                                          # 1
        {"eval": tip},                                                                                            # 2
        {"eval": DECLARED},                                                                                       # 3
        {"eval": "document.querySelector('.g3-tip').style.display = 'none'; window.scrollTo(0, 0); 1"},           # 4
        {"shot": str(shots / "goal3_campaign.png"), "full": 2400},                                               # 5
        {"eval": "var a = document.getElementById('g3-archive'); a.click(); 1"},                                  # 5
        {"eval": marks},                                                                                          # 6
        {"http": {"method": "POST", "url": world.base + "/__mock", "body": {"has_campaign": False}}},
        {"open": "b", "url": world.base + "/board/goal3/"},
        {"page": "b", "wait": "document.querySelectorAll('#g3-panels svg').length === 2", "timeout": 30000},
        {"page": "b", "sleep": 1500},
        {"page": "b", "eval": marks},                                                                             # 11
        {"page": "a", "eval": ONE_PERSON},                                                                        # 13
    ]
    out = _drive(tmp_path, {"a": world.base + "/board/goal3/#goal3_surface3_mem"}, steps)
    m = _val(out, 1)
    # the LER chart: one solid (finished grid4x4), two hollow (c2lr4x4, cyclone2_n9), one ring (cyclone2_n9)
    assert (m["solid"], m["hollow"], m["rings"]) == (1, 2, 1), m
    assert any("grid4x4, Grid, Finished: submit or see its submissions on the Tasks page" == x for x in m["links"]), m["links"]
    assert m["tasks"] and m["key"] and "goal3-4ms@1" not in m["camp"] and "3 cases of this code" in m["camp"]
    assert "Show the archive (one computer, 2026-11)" in m["camp"]
    assert m["heads"][-1] == "status, contributors" and "status, contributors" in m["zheads"], (m["heads"], m["zheads"])
    assert m["wide"] == [], ("a Goal 3 table scrolls sideways", m["wide"])
    # the main progress bar (the user, 2026-12-13: "A main progress bar at top: How many percentage data points
    # have been completed"): the open campaign's finished cases over all of them, with the way to the tasks
    assert m["prog"].startswith("25% of the study’s data points are finished: 1 of 4 Take a case →"), m["prog"]
    assert "1 is disputed." in m["prog"] and m["bars"] == [["1", "4", "25%"]], (m["prog"], m["bars"])
    assert any("grid4x4" in r and "Finished" in r and "Ada Lovelace" in r for r in m["rows"]), m["rows"]
    t = _val(out, 2)
    assert "Unfinished" in t and "Progress: 41 of 200 errors, 100,000 of 2,000,000 shots" in t, t
    assert "Contributors: Ada Lovelace (1 of 2 needed)" in t and "submit a result for it, see its submissions" in t, t
    assert _val(out, 3) == []
    a = _val(out, 7)
    # the archive: the reference sweep as it was, every point solid, no campaign columns
    assert a["hollow"] == 0 and a["rings"] == 0 and a["solid"] > 10 and "status, contributors" not in a["heads"], a
    assert "Showing the archive" in a["camp"] and not a["key"]
    # ... and it names the model it was sampled under, which is not the campaign's
    assert "on one computer in 2026-11 under qccd-noise@3, before the campaign" in a["camp"], a["camp"]
    assert "(which is under qccd-noise@9)." in a["camp"], a["camp"]
    n = _val(out, 12)
    # no campaign: today's page
    assert not n["tasks"] and not n["key"] and n["camp"] is None and n["hollow"] == 0 and "status, contributors" not in n["heads"], n
    assert n["prog"] is None, n["prog"]                   # and no bar: there is nothing to finish
    assert n["solid"] == a["solid"]
    # the cases one person's results took to the target show on the bar, lighter, with their own count (the
    # project lead, 2026-12-13: "you should also show the progress change if only one person make submission")
    o = _val(out, 13)
    assert o["text"].startswith("15% of the study’s data points are finished: 150 of 1,000 Take a case → "
                                "+43% have reached their target from one person and wait only for a second: 430 "), o
    assert "150 of 200 · 75% · 30 waiting for a second person" in o["text"], o
    assert "0 of 800 · 0% · 400 waiting for a second person" in o["text"], o
    assert "The lighter part of the bar is the cases that reached their target from one person" in o["text"], o
    assert "10 are disputed." in o["text"], o
    assert o["bars"] == [["150", "1000", ["15%", "w 43%"], "150 finished, 430 more waiting for a second person"],
                         ["150", "200", ["75%", "w 15%"], "150 finished, 30 more waiting for a second person"],
                         ["0", "800", ["0%", "w 50%"], "0 finished, 400 more waiting for a second person"]], o["bars"]
    # a server without the count (or nothing reached): one stretch, no second line
    assert o["plain"] == ["25%", 1, None], o["plain"]


@pytest.mark.browser
def test_the_noise_runs_stand_beside_the_campaign_they_take_apart(world, tmp_path, monkeypatch):
    """The board's campaign moved to a new noise model before the noise campaign did (2026-12-14, qccd-noise@7).
    The full model then draws the new campaign's cases, and a noise run draws the cases of the campaign it
    takes apart: where a run is a case's own circuit, that campaign's pooled rate, not the new campaign's."""
    from qccd.site import goal3, goal3_ladder
    svc, lad_id, new_id = world.svc, "goal3-ladder-t@1", "goal3-next@1"
    # the noise campaign of the first campaign: grid4x4 without crosstalk is a circuit of its own
    lc = copy.deepcopy(SPEC["surface3/grid4x4"])
    sha, kit = "ab" * 32, {"url": "kits/surface3/grid4x4+-crosstalk.zip", "sha256": "cd" * 32, "bytes": 1234}
    lc.update(id="surface3/grid4x4+-crosstalk", point="grid4x4+-crosstalk", stim_sha256=sha, kit=kit,
              gate_sets={"ms": {"stim_sha256": sha, "kit": kit}}, ladder={"steps": ["-crosstalk"]})
    lc.pop("gate_sets_refused", None)
    lad = {**{k: v for k, v in MANIFEST.items() if k != "cases"}, "id": lad_id, "kind": "noise_ladder", "of": CID,
           "title": "The noise campaign", "seed_base": MANIFEST["seed_base"] + 7, "cases": [lc]}
    svc.add_campaign(copy.deepcopy(lad))
    c = svc.claim_task(lad_id, PEOPLE["alan"], lc["id"])
    rec = svc.submit_result(lad_id, PEOPLE["alan"], {**_result("surface3/grid4x4", c["seed"], c["shots"], 17),
                                                     "campaign": lad_id, "case": lc["id"], "stim_sha256": sha})
    assert rec["status"] == "accepted", rec
    # the board's next campaign: the same cases, every circuit another (a new noise model), nothing sampled yet
    nxt = copy.deepcopy(MANIFEST)
    nxt.update(id=new_id, title="The next campaign", created="2026-12-14", seed_base=MANIFEST["seed_base"] + 9,
               model={**MANIFEST["model"], "noise": "qccd-noise@8"})
    for k in nxt["cases"]:
        for part in [k, *k.get("gate_sets", {}).values()]:
            if part.get("stim_sha256"):
                part["stim_sha256"] = part["stim_sha256"][:-2] + ("00" if part["stim_sha256"][-2:] != "00" else "11")
    time.sleep(1.1)                                   # the newer campaign, by the second it was loaded in
    svc.add_campaign(copy.deepcopy(nxt))
    assert svc.close_campaign(CID, "the board's campaign is now " + new_id)["closed"]
    index = {"campaign": lad_id, "of": CID,
             "codes": {"surface3": {"uniform": {}, "points": {"grid4x4": {"ms": {"-crosstalk": lc["id"]}},
                                                             "c2lr4x4": {"ms": {"-crosstalk": "base"}}}}}}
    f = tmp_path / "index.json"
    f.write_text(json.dumps(index), encoding="utf-8")
    monkeypatch.setattr(goal3_ladder, "CAMPAIGN_INDEX", f)
    g3 = goal3.page()
    assert f'"ladder_of":"{CID}"' in g3 and '"ladder_noise":"qccd-noise@6"' in g3 and '"noise_id":"qccd-noise@9"' in g3
    # an index that names its model (goal3-ladder@5 on) is taken at its word
    named = tmp_path / "named.json"
    named.write_text(json.dumps({**index, "noise": "qccd-noise@9", "physics": "qccd-physics@8"}), encoding="utf-8")
    monkeypatch.setattr(goal3_ladder, "CAMPAIGN_INDEX", named)
    assert (goal3_ladder.ladder_noise(), goal3_ladder.ladder_physics()) == ("qccd-noise@9", "qccd-physics@8")
    assert goal3_ladder.leakage_note().startswith("Leakage is sampled with Clifft")
    monkeypatch.setattr(goal3_ladder, "CAMPAIGN_INDEX", f)
    assert goal3_ladder.leakage_note().startswith("Leakage is folded into depolarizing noise (qccd-noise@6")
    world.pages = {**world.pages, "/board/goal3/": _site_page(g3, 2), "/board/goal3/ladder/campaign.json": json.dumps(index)}
    look = ("JSON.stringify({now: document.getElementById('g3-nz-now').innerText.replace(/\\s+/g, ' '),"
            " rows: [].map.call(document.querySelectorAll('#g3-table tr'), function(t){ return t.innerText.replace(/\\s+/g, ' '); }),"
            " links: [].map.call(document.querySelectorAll('#g3-table a'), function(a){ return a.getAttribute('href'); }),"
            " zips: [].map.call(document.querySelectorAll('#g3-zips a'), function(a){ return a.getAttribute('href'); })})")
    steps = [
        {"wait": "!document.getElementById('g3-tasks').hidden && document.querySelectorAll('#g3-panels svg').length === 2",
         "timeout": 30000, "stopOnFail": True},                                                                   # 0
        {"eval": look},                                                                                           # 1
        {"eval": "document.querySelector('input[name=g3-nz-p][value=\"-crosstalk\"]').click(); 1"},               # 2
        {"wait": "/Each rate is pooled/.test(document.getElementById('g3-nz-now').innerText)", "timeout": 30000,
         "stopOnFail": True},                                                                                     # 3
        {"eval": look},                                                                                           # 4
        {"shot": str(_shots(tmp_path) / "goal3_noise_runs_base.png"), "full": 2400},                              # 5
    ]
    out = _drive(tmp_path, {"a": world.base + "/board/goal3/#goal3_surface3_mem"}, steps)

    def row(m, point):
        got = [r for r in m["rows"] if r.startswith(point + " ") or (" " + point + " ") in (" " + r)]
        assert got, (point, m["rows"])
        return got[0]
    full = _val(out, 1)
    # the full model: the new campaign's cases, which nobody has sampled
    assert "The full model: every factor (qccd-noise@9, the graded model)" in full["now"], full["now"]
    assert all("Lovelace" not in r and "Turing" not in r for r in full["rows"]), full["rows"]
    assert "Unfinished" in row(full, "grid4x4") and "Unfinished" in row(full, "c2lr4x4")
    off = _val(out, 4)
    # an index that names no model is from before 2026-12-17: qccd-noise@6 on qccd-physics@6
    assert (f"These runs are under qccd-noise@6 on qccd-physics@6 (a readout 150 µs, a reset 20 µs), the model of "
            f"the campaign {CID}, and stand beside its cases; the campaign {new_id} (the full model above) is under "
            f"qccd-noise@9 on qccd-physics@8 (a readout 120 µs, a reset 10 µs).") in off["now"], off["now"]
    assert f"(where a run is the case’s own circuit, the campaign {CID}’s)" in off["now"], off["now"]
    # c2lr4x4 without crosstalk is its own circuit: the first campaign's pooled result (Ada's 41 errors), with
    # its task on that campaign; grid4x4's is the noise campaign's case, which only Alan sampled
    assert "Ada Lovelace" in row(off, "c2lr4x4") and "Ada Lovelace" not in row(off, "grid4x4"), off["rows"]
    assert "Alan Turing" in row(off, "grid4x4"), off["rows"]
    assert any(h and h.startswith("tasks/?campaign=" + quote(CID, safe="")) and h.endswith("#surface3/c2lr4x4")
               for h in off["links"]), off["links"]
    assert any(h and h.startswith("tasks/?campaign=" + quote(lad_id, safe="")) for h in off["links"]), off["links"]
    # its download is that campaign's (the zip of its pooled results), and the board's own kits are beside the page
    assert any(z.startswith(f"/official/v1/campaigns/{CID}/cases/surface3/c2lr4x4/variants/") for z in off["zips"]), off["zips"]
    assert "kits/surface3/c2lr4x4.zip" in full["zips"], full["zips"]


@pytest.mark.browser
def test_the_gap_section_draws_the_noise_campaign_s_pooled_rates(world, tmp_path, monkeypatch):
    """A code whose noise runs are compiled and not sampled on one computer (goal3-ladder@5, 2026-12-19): "What a
    uniform noise model misses" takes every rate from the campaigns.  The full model's is the board's campaign's, so
    the gap stands at once; a factor waits for POOL_MIN logical errors, and one short of them is not drawn.  A run
    added in a campaign of its own (the index's `extra`: goal3-ladder-helios@1, 2026-12-24) is drawn beside them."""
    from qccd.site import goal3, goal3_ladder, goal3_tasks
    svc, lad_id = world.svc, "goal3-ladder-p@1"
    runs = {"logical@uniform_0.001": ("uniform_0.001", 150), "logical@uniform_0.0001": ("uniform_0.0001", 30),
            "c2lr4x4@-crosstalk": ("-crosstalk", 150), "c2lr4x4@-gate_leakage": ("-gate_leakage", 17)}
    cases = []
    for i, (point, (step, _)) in enumerate(runs.items()):
        k = copy.deepcopy(SPEC["surface3/c2lr4x4"])
        sha, kit = f"{i + 1:02x}" * 32, {"url": f"kits/ladder/surface3/{point}/ms.zip", "sha256": "cd" * 32, "bytes": 1234}
        k.update(id="surface3/" + point, point=point, stim_sha256=sha, kit=kit,
                 gate_sets={"ms": {"stim_sha256": sha, "kit": kit}}, ladder={"steps": [step]})
        k.pop("gate_sets_refused", None)
        cases.append(k)
    svc.add_campaign({**{k: v for k, v in copy.deepcopy(MANIFEST).items() if k != "cases"}, "id": lad_id, "kind": "noise_ladder",
                      "of": CID, "title": "The noise campaign", "seed_base": MANIFEST["seed_base"] + 7, "cases": cases})
    for who in ("alan", "grace"):                    # with Ada's 41, the case's own circuit is past POOL_MIN
        c = svc.claim_task(CID, PEOPLE[who], "surface3/c2lr4x4")
        rec = svc.submit_result(CID, PEOPLE[who], _result("surface3/c2lr4x4", c["seed"], c["shots"], 40))
        assert rec["status"] == "accepted", rec
    for k in cases:
        c = svc.claim_task(lad_id, PEOPLE["alan"], k["id"])
        rec = svc.submit_result(lad_id, PEOPLE["alan"], {
            **_result("surface3/c2lr4x4", c["seed"], c["shots"], runs[k["point"]][1]), "campaign": lad_id, "case": k["id"],
            "stim_sha256": k["stim_sha256"]})
        assert rec["status"] == "accepted", rec
    more_id, more = "goal3-ladder-helios@1", copy.deepcopy(cases[2])
    kit = {**more["kit"], "url": "kits/ladder/surface3/c2lr4x4@no_heat/ms.zip"}
    more.update(id="surface3/c2lr4x4@no_heat", point="c2lr4x4@no_heat", stim_sha256="77" * 32, kit=kit,
                gate_sets={"ms": {"stim_sha256": "77" * 32, "kit": kit}}, ladder={"steps": ["no_heat"]})
    svc.add_campaign({**{k: v for k, v in copy.deepcopy(MANIFEST).items() if k != "cases"}, "id": more_id, "kind": "noise_ladder",
                      "of": CID, "title": "Added runs", "seed_base": MANIFEST["seed_base"] + 8, "cases": [more]})
    c = svc.claim_task(more_id, PEOPLE["alan"], more["id"])
    rec = svc.submit_result(more_id, PEOPLE["alan"], {**_result("surface3/c2lr4x4", c["seed"], c["shots"], 163),
                                                      "campaign": more_id, "case": more["id"], "stim_sha256": "77" * 32})
    assert rec["status"] == "accepted", rec
    index = {"extra": {more_id: [more["id"]]}, "campaign": lad_id, "of": CID, "noise": "qccd-noise@9", "physics": "qccd-physics@8", "codes": {"surface3": {
        "uniform": {s: "surface3/" + p for p, (s, _) in runs.items() if p.startswith("logical")},
        "points": {"c2lr4x4": {"ms": {"full": "base", "no_heat": more["id"],
                                       **{s: "surface3/" + p for p, (s, _) in runs.items() if s[0] == "-"}}}}}}}
    res = tmp_path / "ladder"
    res.mkdir()
    (res / "index.json").write_text(json.dumps(index), encoding="utf-8")
    from qccd.qec import noise_ladder as L
    (res / "surface3.jsonl").write_text("".join(json.dumps(
        {"code": "surface3", "point": "c2lr4x4", "family": "C2LR", "gate_set": "ms", "step": s.key, "status": "prepared",
         "rounds": 6, "T_round_ms_final": 20.0, **({"T_round_ms": 20.0, "n_cool": 24} if s.track == "program" else {})}) + "\n"
        for s in L.steps() + L.leave_one_out() + L.recompiles()), encoding="utf-8")
    monkeypatch.setattr(goal3_ladder, "RESULTS", res)
    monkeypatch.setattr(goal3_ladder, "CAMPAIGN_INDEX", res / "index.json")
    g3 = goal3.page()
    assert "__" not in "".join(re.findall(r"__[A-Z_]+__", g3.replace("__FOOTER__", "").replace("__SITEROOT__", "")))
    assert "Every run is a case of the noise campaign " + lad_id in g3 and "until 1000 shots fail" not in g3
    world.pages = {**world.pages, "/board/goal3/": _site_page(g3, 2), "/board/goal3/ladder/campaign.json": json.dumps(index),
                   "/board/goal3/ladder/surface3.json": json.dumps(goal3_ladder.case_file("surface3"))}
    text = "document.getElementById('%s').innerText.replace(/\\s+/g, ' ')"
    steps = [
        {"wait": "!document.getElementById('g3-tasks').hidden", "timeout": 30000, "stopOnFail": True},            # 0
        {"eval": "document.getElementById('g3-ladbox').scrollIntoView(); 1"},                                     # 1
        {"wait": "/cases finished/.test(document.getElementById('g3-lad-st').innerText)", "timeout": 30000,
         "stopOnFail": True},                                                                                     # 2
        {"eval": "JSON.stringify({st: " + text % "g3-lad-st" + ", sum: " + text % "g3-lad-sum" +
                 ", largest: document.querySelector('#g3-lad-sum table.g3l-sum tr:nth-child(2) td:last-child').innerText"
                 ", heat: " + text % "g3-lad-heat" + ", bars: document.querySelectorAll('#g3-lad-bars .g3-panel').length})"},  # 3
        {"eval": "[].filter.call(document.querySelectorAll('#g3-lad-codes button'), function(b){"
                 " return /d=3|3/.test(b.innerText) && /urface/.test(b.innerText); })[0].click(); 1"},            # 4
        {"eval": "JSON.stringify([].map.call(document.querySelectorAll('#g3-lad-table tr'), function(t){"
                 " return t.textContent.replace(/\\s+/g, ' '); }))"},                                             # 5
        {"shot": str(_shots(tmp_path) / "goal3_gap_pooled.png"), "full": 6000},                                   # 6
        {"eval": "JSON.stringify((function(){ var C = QCCD_G3C, k = 'noise_ladder', a = {id: '" + more_id + "', kind: k, created_at: 9},"
                 " b = {id: 'goal3-ladder@5', kind: k, created_at: 1}, c = {id: 'goal3-paper@11', created_at: 2};"
                 " return [a, b, c].sort(C.byExp).map(function(x){ return C.expOf(x).name; }); })())"},            # 7
    ]
    out = _drive(tmp_path, {"a": world.base + "/board/goal3/#goal3_surface3_mem"}, steps)
    got = _val(out, 3)
    assert "0 of 2 one-factor-off cases finished in the noise campaign " + lad_id in got["st"], got["st"]
    assert "(qccd-noise@9)" in got["st"] and "2 have results so far" in got["st"], got["st"]
    assert "Infinity" not in got["sum"] and "NaN" not in got["sum"] and "×" in got["sum"], got["sum"]
    # one factor in of thirteen: it is not "the largest single factor" until the others are in
    assert got["largest"] == "not enough results yet", got["largest"]
    assert got["bars"] == 2, got                    # the gap at both p; shuttling's waits for its runs
    rows = _val(out, 5)
    by = {name: next(r for r in rows if name.lower() in r.lower()) for name in ("crosstalk", "gate leakage")}
    assert "150/" in by["crosstalk"] and "not enough results yet" in by["gate leakage"], by
    # the added campaign's run, read beside the noise campaign's own, and its card after Experiment 2's
    assert "163/" in next(r for r in rows if r.startswith("No heat at all")), rows
    E = goal3_tasks.EXPERIMENTS
    assert _val(out, 7) == [E["goal3"]["name"], E["noise_ladder"]["name"], E["goal3-ladder-helios"]["name"]]


@pytest.mark.browser
def test_an_open_goal3_page_draws_a_result_submitted_elsewhere(world, tmp_path):
    """The maintainer, 2026-12-04: "make sure all users can see the updated LER leaderboard as soon as a
    user submits a result".  An open Goal 3 page reads the campaign again every minute while it is in view
    and at once when it comes back into view; it draws again only when a number changed, and waits while
    the reader holds a point (its card open)."""
    rows = ("JSON.stringify([].map.call(document.querySelectorAll('#g3-zips tr'), function(t){"
            " return t.innerText.replace(/\\s+/g, ' '); }).filter(function(r){ return /c2lr4x4/.test(r); }))")
    point = ("[].filter.call(document.querySelectorAll('#g3-panels svg')[0].querySelectorAll('g.pt'), function(g){"
             " return /grid4x4/.test(g.getAttribute('aria-label') || ''); })[0]")
    seen = "document.querySelector('#g3-panels svg[data-seen]') !== null"
    back = "document.dispatchEvent(new Event('visibilitychange')); 1"
    steps = [
        {"wait": "!document.getElementById('g3-tasks').hidden && document.querySelectorAll('#g3-panels svg').length === 2",
         "timeout": 30000, "stopOnFail": True},                                                                   # 0
        {"eval": rows},                                                                                           # 1
        {"eval": "document.querySelectorAll('#g3-panels svg')[1].setAttribute('data-seen', '1'); " + back},       # 2
        {"sleep": 1500},                                                                                          # 3
        {"eval": seen},                                                                                           # 4 nothing changed
        {"http": {"method": "POST", "url": world.base + "/__submit",
                  "body": {"who": "grace", "case": "surface3/c2lr4x4", "errors": 40}}},                          # 5
        {"eval": f"{point}.dispatchEvent(new MouseEvent('mouseenter', {{clientX: 300, clientY: 300}})); " + back},  # 6
        {"sleep": 1500},                                                                                          # 7
        {"eval": "JSON.stringify([" + seen + ", " + rows + "])"},                                                 # 8 held
        {"eval": f"{point}.dispatchEvent(new MouseEvent('mouseleave')); " + back},                                # 9
        {"wait": "!(" + seen + ")", "timeout": 10000},                                                            # 10
        {"eval": rows},                                                                                           # 11
    ]
    out = _drive(tmp_path, {"a": world.base + "/board/goal3/#goal3_surface3_mem"}, steps)
    before = _val(out, 1)
    assert len(before) == 1 and "Ada Lovelace" in before[0] and "Grace Hopper" not in before[0], before
    assert _val(out, 4) is True                                  # the same numbers: the page was not drawn again
    held, rows_held = _val(out, 8)
    assert held is True and "Grace Hopper" not in rows_held[0]   # a card open: the new result waits
    after = _val(out, 11)
    assert "Ada Lovelace" in after[0] and "Grace Hopper" in after[0], after
    # and the page reads again by itself every minute
    page = world.pages["/board/goal3/"]
    assert "REFRESH_MS = 60000" in page and "setInterval(reread, REFRESH_MS)" in page


# ------------------------------------------------------------------ many at once
# 2026-12-05: "there are 231 cases for each gate set; it would be easier to submit all results at once"

#: the package whose version a shipped decoder's result names (run.py's versions)
PKG = {"pymatching": "pymatching", "bposd": "ldpc", "beam": "beam"}
#: every file given to a multi-file picker at once: [[name, text], ...]
GIVE_MANY = ("(function(id, files){ var inp = document.getElementById(id), dt = new DataTransfer();"
             " files.forEach(function(f){ dt.items.add(new File([f[1]], f[0], {type: 'application/json'})); });"
             " inp.files = dt.files; inp.dispatchEvent(new Event('change')); return 'given'; })")


@pytest.mark.browser
def test_claim_every_case_then_submit_the_batch_at_once(world, tmp_path):
    """Claim every case asks first, then claims one shard of each case in the gate set in one request; the
    batch stays on the page with its claims file and run_all.py.  Submit results takes every result file at
    once: each is checked here (a file that is not a result is refused before anything is sent, with why),
    what run.py may leave out is filled in, a decoder of your own is described once for all, the batch goes in
    one request with its decoder file carried once, and the page lists what the server said of each."""
    from qccd.site import goal3_tasks
    # Ada's next seed in each case (one sequence per case: _seed claimed 2, 5 and no shards); grid4x4 has
    # reached its target with Ada among the people it came from, so her batch passes over it (2026-12-17)
    want = {"surface3/c2lr4x4": BASE + 2, "surface3/cyclone2_n9": BASE + 5, "surface5/grid6x6": BASE}
    shots = {c: SPEC[c]["target"]["shard_shots"] for c in want}
    tn = {k: v for k, v in TN.items() if k not in ("description", "url")}      # run.py knows neither
    own = SPEC["surface5/grid6x6"]["decoder"]["name"]
    bare = _result("surface5/grid6x6", want["surface5/grid6x6"], shots["surface5/grid6x6"], 3, decoder={"name": own})
    del bare["gate_set"]                                 # an older run.py: no gate set, no decoder version
    bare["versions"][PKG[own]] = "9.9.9"
    files = [["c2lr4x4.json", _result("surface3/c2lr4x4", want["surface3/c2lr4x4"], shots["surface3/c2lr4x4"], 41, decoder=tn)],
             ["cyclone.json", _result("surface3/cyclone2_n9", want["surface3/cyclone2_n9"], shots["surface3/cyclone2_n9"], 380,
                                      stim_sha256="f" * 64)],
             ["grid6x6.json", bare],
             ["notes.json", {"todo": "not a result"}]]
    files = [[n, json.dumps(r)] for n, r in files]
    many = "document.getElementById('g3t-many')"
    shot = _shots(tmp_path)
    steps = [
        {"wait": "!!document.getElementById('g3t-all')", "timeout": 30000, "stopOnFail": True},                 # 0
        {"eval": "window.__blobs = []; var o = URL.createObjectURL.bind(URL);"
                 " URL.createObjectURL = function(b){ window.__blobs.push(b); return o(b); }; 1"},               # 1
        {"eval": "document.getElementById('g3t-all').click(); 1"},                                               # 2
        {"wait": "!!document.querySelector('#g3t-batch [data-ask]')", "timeout": 5000, "stopOnFail": True},     # 3
        {"eval": "document.querySelector('#g3t-batch [data-ask]').innerText"},                                   # 4
        {"eval": "document.getElementById('g3t-all-go').click(); 1"},                                            # 5
        {"wait": "!!document.querySelector('#g3t-batch [data-batch]')", "timeout": 10000, "stopOnFail": True},  # 6
        {"eval": "JSON.stringify({text: document.querySelector('#g3t-batch [data-batch]').innerText,"
                 " ask: !!document.querySelector('#g3t-batch [data-ask]')})"},                                   # 7
        {"eval": "document.querySelector('[data-hint=\"goal3tasks:batch-claims\"]').click(); 1"},              # 8
        {"eval": "window.__blobs[0].text()"},                                                                    # 9
        {"eval": "document.querySelector('[data-hint=\"goal3tasks:batch-script\"]').click(); 1"},              # 10
        {"eval": "window.__blobs[1].text()"},                                                                    # 11
        {"eval": GIVE_MANY + "('g3t-file', " + json.dumps(files) + ")"},                                          # 12
        {"wait": "!" + many + ".hidden", "timeout": 5000, "stopOnFail": True},                                   # 13
        {"eval": "JSON.stringify({text: " + many + ".innerText, send: document.getElementById('g3t-send-many').disabled,"
                 " rows: [].map.call(" + many + ".querySelectorAll('tr[data-file]'), function(tr){ return tr.innerText.replace(/\\s+/g, ' '); })})"},  # 14
        {"eval": _set("#g3t-many [data-hint=\"goal3tasks:m-desc\"]", "A tensor-network maximum-likelihood decoder.")},  # 15
        {"eval": _set("#g3t-many [data-hint=\"goal3tasks:m-url\"]", "https://example.org/tensornet")},           # 16
        {"eval": "document.getElementById('g3t-send-many').disabled"},                                           # 17
        {"eval": DECLARED},                                                                                       # 18
        {"eval": "document.getElementById('g3t-send-many').click(); 1"},                                         # 19
        {"wait": "/^Sent /.test(" + many + ".querySelector('h3').textContent)", "timeout": 15000, "stopOnFail": True},  # 20
        {"eval": "JSON.stringify({head: " + many + ".querySelector('h3').textContent,"
                 " rows: [].map.call(" + many + ".querySelectorAll('tr[data-file]'), function(tr){ return tr.innerText.replace(/\\s+/g, ' '); }),"
                 " batch: [].map.call(document.querySelectorAll('#g3t-batch [data-batch] h3'), function(h){ return h.textContent; })})"},  # 21
        {"eval": "document.getElementById('g3t-main').scrollIntoView(); 1"},                                     # 22
        {"shot": str(shot / "tasks_batch.png"), "full": 2000},                                                   # 23
    ]
    out = _drive(tmp_path, {"a": world.base + "/board/goal3/tasks/#surface3"}, steps)
    ask = _val(out, 4)
    assert "Claim one shard of every case in MS" in ask and "4 seeds, each yours for 24 hours" in ask, ask
    b = _val(out, 7)
    assert not b["ask"] and "Your batch: 3 shards in MS" in b["text"], b
    assert "Download claims-ms-" in b["text"] and "python run_all.py claims-ms-" in b["text"] and "results/" in b["text"], b
    cf = _val(out, 9)
    assert cf["schema"] == "qccd.goal3_claims.v1" and cf["campaign"] == CID and cf["gate_set"] == "ms", cf
    assert cf["server"] == world.base + "/official", cf["server"]
    assert {c["case"]: c["seed"] for c in cf["claims"]} == want, cf
    assert [(s["case"], s["code"]) for s in cf["skipped"]] == [("surface3/grid4x4", "reached_from_you")], cf
    for c in cf["claims"]:
        code, point = c["case"].split("/")
        assert c["kit"]["download_url"] == f"{world.base}/official/v1/campaigns/{CID}/kits/{code}/{point}.zip?gate_set=ms", c
        assert c["shots"] == shots[c["case"]] and len(c["kit"]["sha256"]) == 64
    assert _val(out, 11) == goal3_tasks.run_all_script()
    pre = _val(out, 14)
    assert "Submit 4 results at once?" in pre["text"] and "3 ready to send; 1 refused here, and not sent" in pre["text"], pre
    assert "1 of them ran a decoder of your own (tensornet)" in pre["text"] and pre["send"] is True, pre
    rows = {r.split(" ")[0]: r for r in pre["rows"]}
    assert rows["notes.json"].endswith("not sent: its schema is undefined, not \"qccd.goal3_result.v1\"; it names no campaign; "
                                       "its case is not <code>/<point>; its stim_sha256 is not 64 hex digits; its seed is not a "
                                       "whole number; its shots are not a positive whole number; its errors are not a whole number "
                                       "from 0 to its shots"), rows["notes.json"]
    assert "MS" in rows["grid6x6.json"] and "9.9.9" in rows["grid6x6.json"] and rows["grid6x6.json"].endswith("ready"), rows
    assert _val(out, 17) is False                        # described: it can go
    assert _val(out, 18) == [], "controls on the Tasks page that agents cannot recognise"
    done = _val(out, 21)
    assert done["head"] == "Sent 3 of 3 results: 2 accepted, 1 rejected", done
    assert done["rows"][0].startswith("cyclone.json surface3/cyclone2_n9") and "Rejected" in done["rows"][0], done["rows"]
    assert "its stim_sha256 is not the case's ms circuit" in done["rows"][0]
    assert sum("Accepted" in r for r in done["rows"]) == 2, done["rows"]
    assert done["batch"] == ["Your batch: 1 shard in MS (R, VZ, MS)"], done      # the rejected one's claim is still to run
    # over the wire: a grant before each write; one claims request; one batch with the decoder file once
    posts = [p for p in world.posts if p[0] != "/__mock"]
    assert [p[0] for p in posts] == ["/api/leaderboard/grant", f"/official/v1/campaigns/{CID}/claims",
                                     "/api/leaderboard/grant", f"/official/v1/campaigns/{CID}/results/batch"], posts
    assert posts[1][1].keys() == {"grant", "gate_set"} and posts[1][1]["gate_set"] == "ms"
    sent = posts[3][1]
    assert sent.keys() == {"grant", "results", "sources"} and sent["sources"] == {TN["source"]["sha256"]: TN_SOURCE}
    assert [r["case"] for r in sent["results"]] == list(want)
    d0 = sent["results"][0]["decoder"]
    assert "text" not in d0["source"] and d0["description"] == "A tensor-network maximum-likelihood decoder."
    assert d0["url"] == "https://example.org/tensornet"
    g6 = sent["results"][2]
    assert g6["gate_set"] == "ms" and g6["decoder"] == {"name": own, "version": "9.9.9", "config": {}}, g6
    rec = world.svc.case_record(CID, "surface5/grid6x6")
    assert [(r["status"], r["by"], r["seed"]) for r in rec["results"]] == [("accepted", "Ada Lovelace", BASE)]


@pytest.mark.browser
def test_one_persons_results_wear_their_colour(world, tmp_path):
    """The user, 2026-12-05: "Yuewen is using RZZ gate set with Leakage error, please use different color to
    show his results" -- by person, whatever was submitted.  On Goal 3 a point whose results are all the
    person's is filled in their colour and one pooled with others' wears a ring of it; a dot of the colour
    stands beside the name wherever contributors are listed (charts' cards, tables, the Tasks page), and a key
    line says what it means.  The names stay in the text's colour."""
    from qccd.site.goal3_tasks import PEOPLE as MARKED
    colour = MARKED["Yuewen"]["colour"]
    yw = {"id": "site:9", "name": "Yuewen", "uploader": None}
    # MS on c2lr4x4, pooled with Ada's; RZZ on grid4x4, nobody else's
    c = world.svc.claim_task(CID, yw, "surface3/c2lr4x4")
    assert world.svc.submit_result(CID, yw, _result("surface3/c2lr4x4", c["seed"], c["shots"], 40))["status"] == "accepted"
    c = world.svc.claim_task(CID, yw, "surface3/grid4x4", gate_set="rzz")
    rzz = world.svc.submit_result(CID, yw, _result("surface3/grid4x4", c["seed"], c["shots"], 44, gate_set="rzz",
                                                   stim_sha256=SPEC["surface3/grid4x4"]["gate_sets"]["rzz"]["stim_sha256"]))
    assert rzz["status"] == "accepted", rzz
    marks = ("JSON.stringify((function(){ var svg = document.querySelectorAll('#g3-panels svg')[1];"
             " return {rings: [].map.call(svg.querySelectorAll('circle.pm'), function(e){ return e.getAttribute('stroke'); }),"
             " filled: [].filter.call(svg.querySelectorAll('g.pt circle:not(.hit):not(.dsp):not(.pm)'), function(e){"
             " return e.getAttribute('fill') === " + json.dumps(colour) + " || e.getAttribute('stroke') === " + json.dumps(colour) + "; }).length,"
             " labels: [].map.call(svg.querySelectorAll('g.pt.go'), function(g){ return g.getAttribute('aria-label'); }),"
             " key: document.getElementById('g3-key-people').hidden ? null : document.getElementById('g3-key-people').innerText,"
             " dots: [].map.call(document.querySelectorAll('#g3-zips .g3-pdot'), function(d){ return getComputedStyle(d).backgroundColor; })};"
             " })())")
    tip = ("(function(){ var g = [].filter.call(document.querySelectorAll('#g3-panels svg')[1].querySelectorAll('g.pt'), function(g){"
           " return /c2lr4x4/.test(g.getAttribute('aria-label') || ''); })[0]; g.dispatchEvent(new MouseEvent('mouseenter', {clientX: 300, clientY: 300}));"
           " var t = document.querySelector('.g3-tip'); return JSON.stringify({text: t.innerText, dot: !!t.querySelector('.g3-pdot')}); })()")
    rows = ("JSON.stringify({people: document.getElementById('g3t-people').hidden ? null : document.getElementById('g3t-people').innerText,"
            " cells: [].map.call(document.querySelectorAll('#g3t-table .g3-pdot'), function(d){"
            " return [d.closest('tr').getAttribute('data-case') || d.closest('tr').getAttribute('data-variant'), getComputedStyle(d).backgroundColor,"
            " d.parentNode.textContent]; })})")
    steps = [
        {"wait": "!document.getElementById('g3-tasks').hidden && document.querySelectorAll('#g3-panels svg').length === 2",
         "timeout": 30000, "stopOnFail": True},                                                                   # 0
        {"eval": marks},                                                                                          # 1
        {"eval": tip},                                                                                            # 2
        {"eval": "document.querySelector('.g3-tip').style.display = 'none'; 1"},                                  # 3
        {"eval": _set("#g3-variant", rzz["variant"], "change")},                                                  # 4
        {"eval": marks},                                                                                          # 5
        {"open": "b", "url": world.base + "/board/goal3/tasks/#surface3"},                                        # 6
        {"page": "b", "wait": "document.querySelectorAll('#g3t-table tr[data-case]').length === 3", "timeout": 30000},  # 7
        {"page": "b", "eval": rows},                                                                              # 8
        {"page": "a", "eval": _set("#g3-variant", "ref", "change")},                                              # 9
        {"page": "a", "shot": str(_shots(tmp_path) / "goal3_person_colour.png"), "full": 1700},                   # 10
        {"page": "b", "shot": str(_shots(tmp_path) / "tasks_person_colour.png"), "full": 1600},                   # 11
    ]
    out = _drive(tmp_path, {"a": world.base + "/board/goal3/#goal3_surface3_mem"}, steps)
    rgb = "rgb(%d, %d, %d)" % tuple(int(colour[i:i + 2], 16) for i in (1, 3, 5))
    ref = _val(out, 1)
    # the reference variant: c2lr4x4 pools Ada's and Yuewen's (a ring); no point is the person's alone
    assert ref["rings"] == [colour] and ref["filled"] == 0, ref
    assert any(x.startswith("c2lr4x4, C2LR, with results by Yuewen") for x in ref["labels"]), ref["labels"]
    assert ref["key"] and "Yuewen’s results only (RZZ gate set with leakage error)" in ref["key"], ref
    assert "Yuewen’s pooled with others’" in ref["key"] and ref["dots"] and set(ref["dots"]) == {rgb}, ref
    t = _val(out, 2)
    assert "Contributors: Ada Lovelace, Yuewen (2 of 2 needed)" in t["text"] and t["dot"], t
    assert "Yuewen: RZZ gate set with leakage error" in t["text"], t
    one = _val(out, 5)
    # RZZ · PyMatching: grid4x4 is Yuewen's alone, filled in the colour
    assert one["filled"] == 1 and one["rings"] == [], one
    assert any(x.startswith("grid4x4, Grid, results by Yuewen") for x in one["labels"]), one["labels"]
    tasks = _val(out, 8)
    assert tasks["people"] == "Yuewen: RZZ gate set with leakage error", tasks
    where = {c[0] for c in tasks["cells"]}
    assert "surface3/c2lr4x4" in where and rzz["variant"] in where, tasks["cells"]
    assert all(c[1] == rgb and "Yuewen" in c[2] for c in tasks["cells"]), tasks["cells"]


def _set(sel, value, event="input"):
    """A person typing into a field (or choosing in a select): the value, then the event the form listens to."""
    return (f"(function(){{ var e = document.querySelector({json.dumps(sel)}); e.value = {json.dumps(value)};"
            f" e.dispatchEvent(new Event({json.dumps(event)})); return 1; }})()")


@pytest.mark.browser
def test_variants_gate_sets_and_the_submit_form(world, tmp_path):
    """Variants on the real service: a case lists its gate sets and decoders, the reference marked, each
    with Download and reproduce; claiming asks the gate set (RZZ disabled, with why, where a case has
    none; a finished case still takes a claim); the Submit form takes a result run with RZZ and a decoder
    of one's own, asks what it is, a link and its source (a .py read and hashed in the browser), refuses a
    gate set that is not the file's, and sends the result with all of it written in -- and the service
    accepts it as its own variant."""
    import hashlib
    vids = _seed_variants(world.svc)
    shots = _shots(tmp_path)
    case = "surface3/grid4x4"
    rzz = SPEC[case]["gate_sets"]["rzz"]
    # the claim the page makes is the case's next shard
    seed = BASE + world.svc.case_record(CID, case)["shards_issued"]
    src = "import numpy as np\n\n\ndef make(dem):\n    return lambda dets: np.zeros((len(dets), 1), dtype=bool)\n"
    mine = _result(case, seed, 100000, 52, gate_set="rzz", stim_sha256=rzz["stim_sha256"],
                   decoder={"name": "mydec", "version": "0.1", "config": {"depth": 3}})
    give = ("(function(id, text, name){ var inp = document.getElementById(id), dt = new DataTransfer();"
            " dt.items.add(new File([text], name)); inp.files = dt.files; inp.dispatchEvent(new Event('change')); return 1; })")
    q = f"[data-submit=\\\"{case}\\\"]"            # the case's submit box, in a JS string
    box = f"[data-submit=\"{case}\"]"
    probs = ("JSON.stringify({probs: [].map.call(document.querySelectorAll('" + q + " ul.g3t-probs li'), function(l){ return l.textContent; }),"
             " send: !document.querySelector('" + q + " button[data-hint=\\\"goal3tasks:send\\\"]').disabled})")
    row = "tr[data-case=\\\"" + case + "\\\"]"
    steps = [
        {"wait": "document.querySelectorAll('#g3t-table tr[data-variants]').length === 3 && !!document.getElementById('g3t-next')",
         "timeout": 30000, "stopOnFail": True},                                                                   # 0
        {"eval": "JSON.stringify([].map.call(document.querySelectorAll('tr[data-variants=\"surface3/grid4x4\"] table tr'), function(tr){"
                 " var s = tr.querySelector('a[href*=\"decoder-sources\"]');"
                 " return {vid: tr.getAttribute('data-variant'), text: tr.innerText.replace(/\\s+/g, ' ').trim(),"
                 " zip: (tr.querySelector('a.g3-dl') || {}).href || null, ref: !!tr.querySelector('.g3t-ref'), source: s ? s.getAttribute('href') : null}; }))"},  # 1
        # claiming asks the gate set; a case with no RZZ compile says why
        {"eval": "JSON.stringify([].map.call(document.querySelectorAll('tr[data-case=\"surface3/c2lr4x4\"] select[data-hint=\"goal3tasks:gateset\"] option'),"
                 " function(o){ return [o.value, o.disabled, o.textContent]; }))"},                              # 2
        # a finished case takes a claim: the decoder is not known until the result is in
        {"eval": _set(f"tr[data-case=\"{case}\"] select[data-hint=\"goal3tasks:gateset\"]", "rzz", "change")},   # 3
        {"eval": "document.querySelector('" + row + " button[data-hint=\\\"goal3tasks:claim\\\"]').click(); 1"},   # 4
        {"wait": "!!document.querySelector('#g3t-claims .g3t-box')", "timeout": 10000, "stopOnFail": True},     # 5
        {"eval": "JSON.stringify({text: document.querySelector('#g3t-claims .g3t-box').innerText,"
                 " kit: document.querySelector('#g3t-claims .g3t-box a[download]').getAttribute('href')})"},     # 6
        # Submit: the form takes the file, run with RZZ and a decoder of one's own
        {"eval": "document.querySelector('" + row + " button[data-hint=\\\"goal3tasks:submit\\\"]').click(); 1"},  # 7
        {"wait": "!!document.getElementById('g3t-file-surface3-grid4x4')", "timeout": 5000, "stopOnFail": True},  # 8
        {"eval": give + "('g3t-file-surface3-grid4x4', " + json.dumps(json.dumps(mine)) + ", 'result.json')"},     # 9
        {"wait": "!!document.querySelector('" + q + " form.g3t-form')", "timeout": 5000, "stopOnFail": True},    # 10
        {"eval": "JSON.stringify({gs: document.querySelector('" + q + " select[data-hint=\\\"goal3tasks:f-gateset\\\"]').value,"
                 " dec: document.querySelector('" + q + " select[data-hint=\\\"goal3tasks:f-decoder\\\"]').value,"
                 " name: document.querySelector('" + q + " [data-hint=\\\"goal3tasks:f-name\\\"]').value,"
                 " ver: document.querySelector('" + q + " [data-hint=\\\"goal3tasks:f-version\\\"]').value,"
                 " fixed: document.querySelector('" + q + " .g3t-fixed').textContent})"},                      # 11
        {"eval": probs},                                                                                          # 12
        {"eval": _set(box + " [data-hint=\"goal3tasks:f-desc\"]", "A depth-limited search over the error model; ours.")},  # 13
        {"eval": _set(box + " [data-hint=\"goal3tasks:f-url\"]", "https://example.org/mydec")},                   # 14
        {"eval": "document.querySelector('" + q + " input[data-hint=\\\"goal3tasks:f-srckind\\\"][value=file]').click(); 1"},  # 15
        {"wait": "!!document.getElementById('g3t-src-surface3-grid4x4')", "timeout": 5000, "stopOnFail": True},  # 16
        {"eval": give + "('g3t-src-surface3-grid4x4', " + json.dumps(src) + ", 'mydec.py')"},                     # 17
        {"wait": "/SHA-256/.test(document.querySelector('" + q + "').innerText)", "timeout": 5000, "stopOnFail": True},  # 18
        {"eval": probs},                                                                                          # 19
        # a gate set that is not the file's is refused, with why
        {"eval": _set(box + " select[data-hint=\"goal3tasks:f-gateset\"]", "ms", "change")},                     # 20
        {"eval": probs},                                                                                          # 21
        {"eval": _set(box + " select[data-hint=\"goal3tasks:f-gateset\"]", "rzz", "change")},                    # 22
        {"eval": "JSON.stringify([JSON.parse(DECLARED_), [].filter.call(document.querySelectorAll('#g3t .tw'), function(w){"
                 " return w.scrollWidth > w.clientWidth + 1; }).map(function(w){ return [w.parentNode.className, w.scrollWidth, w.clientWidth]; })])"
                 .replace("DECLARED_", DECLARED)},                                                               # 23
        # the case's submissions: who, gate set, decoder (a custom one with its description, link and source)
        {"wait": "document.querySelectorAll('tr[data-panel=\"surface3/grid4x4\"] .g3t-list table tr').length === 9", "timeout": 10000},  # 24
        {"eval": "window.scrollTo(0, 0); 1"},                                                                    # 25
        {"sleep": 400},                                                                                           # 26
        {"shot": str(shots / "tasks_variants.png"), "full": True},                                                # 27
        {"eval": "JSON.stringify([].map.call(document.querySelectorAll('tr[data-panel=\"surface3/grid4x4\"] .g3t-list table tr'), function(tr){"
                 " var s = tr.querySelector('a[href*=\"decoder-sources\"]'); return {text: tr.innerText.replace(/\\s+/g, ' ').trim(),"
                 " source: s ? s.getAttribute('href') : null}; }))"},                                           # 28
        {"eval": "document.querySelector('" + q + " button[data-hint=\\\"goal3tasks:send\\\"]').click(); 1"},     # 29
        {"wait": "/Stored, and accepted/.test(document.querySelector('" + q + "').innerText)", "timeout": 10000},  # 30
        {"wait": "document.querySelectorAll('tr[data-variants=\"surface3/grid4x4\"] table tr').length === 5", "timeout": 10000},  # 31
    ]
    out = _drive(tmp_path, {"a": world.base + "/board/goal3/tasks/#surface3"}, steps)
    vs = _val(out, 1)
    assert len(vs) == 4, vs                                       # a head and three variants: the reference first
    ref, tn, bp = vs[1], next(v for v in vs if v["vid"] == vids["tn"]), next(v for v in vs if v["vid"] == vids["bposd"])
    assert ref["ref"] and ref["text"].startswith("MS · PyMatching 2.4.0reference") and "Finished" in ref["text"], ref
    assert bp["text"].startswith("RZZ · BP-OSD 0.2.1") and '"osd_order":7' in bp["text"] and "Grace Hopper" in bp["text"], bp
    assert tn["text"].startswith("MS · tensornet 0.3") and "tensor-network" in tn["text"] and "Finished" in tn["text"], tn
    assert "contains code written by Alan Turing, Grace Hopper; read it before running" in tn["text"], tn
    assert tn["source"] == f"/official/v1/decoder-sources/{TN['source']['sha256']}", tn
    assert bp["zip"].endswith(f"/official/v1/campaigns/{CID}/cases/surface3/grid4x4/variants/{vids['bposd']}.zip"), bp
    assert all("Download and reproduce" in v["text"] for v in vs[1:])
    opts = _val(out, 2)
    assert opts[0][:2] == ["ms", False] and opts[1][:2] == ["rzz", True], opts
    assert "not for this case: C2LR's swap-or-stay compiler has no RZZ form yet" in opts[1][2], opts
    claim = _val(out, 6)
    assert f"Claimed: {case}, gate set RZZ (R, VZ, RZZ)" in claim["text"] and claim["kit"] == "../kits/rzz/surface3/grid4x4.zip", claim
    assert f"--seed {seed} --shots 100000" in claim["text"], claim
    for d in ("--decoder pymatching", "--decoder bposd", "--decoder beam", "--decoder-module FILE.py:FACTORY"):
        assert d in claim["text"], (d, claim["text"])
    f = _val(out, 11)
    assert (f["gs"], f["dec"], f["name"], f["ver"]) == ("rzz", "other", "mydec", "0.1"), f
    assert f["fixed"] == "Fixed by the task: the circuit, the machine, 4 m/s, qccd-noise@3. Yours to choose: the gate set and the decoder."
    p1 = _val(out, 12)
    assert not p1["send"] and "say what your decoder is, in a sentence or two" in p1["probs"] \
        and "give its source: a published package, or a file" in p1["probs"], p1
    assert _val(out, 19) == {"probs": [], "send": True}
    p3 = _val(out, 21)
    assert not p3["send"] and "the file says gate set RZZ, the form MS" in p3["probs"], p3
    undeclared, wide = _val(out, 23)
    assert undeclared == [], "controls on the Tasks page that agents cannot recognise"
    assert wide == [], ("a table on the Tasks page scrolls sideways", wide)
    subs = _val(out, 28)
    mine_tn = [r for r in subs if "tensornet" in r["text"]]
    assert len(mine_tn) == 2 and "Alan Turing" in mine_tn[-1]["text"] and "link" in mine_tn[0]["text"], subs
    assert mine_tn[0]["source"] == f"/official/v1/decoder-sources/{TN['source']['sha256']}", mine_tn
    assert out["steps"][30]["ok"] and out["steps"][31]["ok"], out["steps"][30:]
    # what went over the wire: the claim named its gate set; the result carries what the form says it ran
    posts = [p for p in world.posts if p[0].startswith("/official/")]
    assert posts[0][1]["gate_set"] == "rzz" and posts[0][1]["case"] == case
    sent = posts[-1][1]["result"]
    assert sent["gate_set"] == "rzz" and sent["stim_sha256"] == rzz["stim_sha256"]
    assert sent["decoder"] == {"name": "mydec", "version": "0.1", "config": {"depth": 3},
                               "description": "A depth-limited search over the error model; ours.",
                               "url": "https://example.org/mydec",
                               "source": {"kind": "file", "filename": "mydec.py", "entry": "mydec:make",
                                          "sha256": hashlib.sha256(src.encode()).hexdigest(), "text": src}}, sent["decoder"]
    # and the service took it as a variant of its own: RZZ with mydec, credited to the person signed in
    v = [x for x in world.svc.case_record(CID, case)["variants"] if x["decoder"]["name"] == "mydec"]
    assert len(v) == 1 and v[0]["gate_set"] == "rzz" and v[0]["contributors"] == ["Ada Lovelace"], v


@pytest.mark.browser
def test_goal3_shows_one_variant_at_a_time(world, tmp_path):
    vids = _seed_variants(world.svc)
    marks = ("JSON.stringify((function(){ var svg = document.querySelectorAll('#g3-panels svg')[1];"
             " return {n: svg.querySelectorAll('g.pt').length,"
             " opts: [].map.call(document.querySelectorAll('#g3-variant option'), function(o){ return [o.value, o.textContent]; }),"
             " gs: [].map.call(document.querySelectorAll('#g3-zips tr'), function(tr){ return tr.innerText.replace(/\\s+/g, ' '); }),"
             " zips: [].map.call(document.querySelectorAll('#g3-zips a.g3-dl'), function(a){ return a.textContent + ' ' + a.getAttribute('href'); }),"
             " camp: document.getElementById('g3-camp-text').textContent,"
             " wide: [].filter.call(document.querySelectorAll('#g3-table .tw, #g3-zips .tw'), function(w){ return w.scrollWidth > w.clientWidth + 1; }).length};"
             " })())")
    tip = ("(function(){ var g = document.querySelectorAll('#g3-panels svg')[1].querySelector('g.pt');"
           " g.dispatchEvent(new MouseEvent('mouseenter', {clientX: 300, clientY: 300})); return document.querySelector('.g3-tip').innerText; })()")
    steps = [
        {"wait": "!document.getElementById('g3-variant-l').hidden && document.querySelectorAll('#g3-panels svg').length === 2",
         "timeout": 30000, "stopOnFail": True},                                                                   # 0
        {"eval": marks},                                                                                          # 1
        {"eval": _set("#g3-variant", vids["bposd"], "change")},                                                   # 2
        {"eval": marks},                                                                                          # 3
        {"eval": tip},                                                                                            # 4
        {"eval": DECLARED},                                                                                       # 5
    ]
    out = _drive(tmp_path, {"a": world.base + "/board/goal3/#goal3_surface3_mem"}, steps)
    ref = _val(out, 1)
    assert ref["n"] == 3 and ref["opts"][0] == ["ref", "MS · PyMatching (reference)"], ref
    assert {o[1] for o in ref["opts"][1:]} == {'RZZ · BP-OSD 0.2.1 {"bp_method":"product_sum","osd_method":"osd_cs","osd_order":7}',
                                               'MS · tensornet 0.3 {"bond":16}', "RZZ · PyMatching 2.4.0"}, ref["opts"]
    assert {o[0] for o in ref["opts"][1:]} == set(vids.values()), ref["opts"]
    assert "each case’s reference variant" in ref["camp"] and ref["wide"] == 0, ref
    assert any("grid4x4" in r and "MS (R, VZ, MS) · PyMatching 2.4.0" in r for r in ref["gs"]), ref["gs"]
    one = _val(out, 3)
    # one variant: only the case that ran it, named by its gate set and decoder, with its own zip
    assert one["n"] == 1 and "the variant RZZ · BP-OSD 0.2.1" in one["camp"] and one["wide"] == 0, one
    assert any("grid4x4" in r and "RZZ (R, VZ, RZZ) · BP-OSD 0.2.1" in r and "Grace Hopper" in r for r in one["gs"]), one["gs"]
    assert one["zips"] == [f"Download and reproduce /official/v1/campaigns/{CID}/cases/surface3/grid4x4/variants/{vids['bposd']}.zip"], one
    t = _val(out, 4)
    assert "Gate set RZZ (R, VZ, RZZ) · decoder BP-OSD 0.2.1" in t and "Contributors: Grace Hopper" in t, t
    assert _val(out, 5) == []


@pytest.mark.browser
def test_another_version_of_the_reference_decoder_is_folded_and_not_counted(world, tmp_path):
    """The server marks every version of a case's own decoder `reference` and pools the one with the most
    shots.  Only that one is labelled reference; another version (PyMatching 2.3.1 beside 2.4.0) is folded
    under a button that says it is not counted, and the study page does not offer it as a variant."""
    case = "surface3/grid4x4"
    c = world.svc.claim_task(CID, PEOPLE["ada"], case)
    old = {**SPEC[case]["decoder"], "version": "2.3.1", "config": {}}
    rec = world.svc.submit_result(CID, PEOPLE["ada"], _result(case, c["seed"], c["shots"], 42, decoder=old))
    assert rec["status"] == "accepted", rec
    flags = [(v["decoder"]["version"], v["reference"]) for v in world.svc.case_record(CID, case)["variants"]]
    assert ("2.3.1", True) in flags and ("2.4.0", True) in flags, flags    # what the server says: both
    rows = ("JSON.stringify({rows: [].map.call(document.querySelectorAll('tr[data-variants=\"surface3/grid4x4\"] table tr[data-variant]'), function(tr){"
            " return {text: tr.innerText.replace(/\\s+/g, ' ').trim(), hidden: tr.hidden, ref: !!tr.querySelector('.g3t-ref')}; }),"
            " btn: (document.querySelector('tr[data-variants=\"surface3/grid4x4\"] button.g3t-oldtg') || {}).textContent || null})")
    steps = [
        {"wait": "!!document.querySelector('tr[data-variants=\"surface3/grid4x4\"] button.g3t-oldtg')", "timeout": 30000, "stopOnFail": True},  # 0
        {"eval": rows},                                                                                           # 1
        {"eval": "document.querySelector('tr[data-variants=\"surface3/grid4x4\"] button.g3t-oldtg').click(); 1"},   # 2
        {"eval": rows},                                                                                           # 3
        {"eval": DECLARED},                                                                                       # 4
    ]
    out = _drive(tmp_path, {"a": world.base + "/board/goal3/tasks/#surface3"}, steps)
    shut = _val(out, 1)
    assert [r["ref"] for r in shut["rows"]] == [True, False], shut
    assert shut["rows"][0]["text"].startswith("MS · PyMatching 2.4.0reference") and not shut["rows"][0]["hidden"], shut
    assert shut["rows"][1]["hidden"] and shut["btn"] == "Show 1 other version of PyMatching, not counted", shut
    opened = _val(out, 3)
    assert not opened["rows"][1]["hidden"] and opened["btn"] == "Hide 1 other version of PyMatching, not counted", opened
    assert opened["rows"][1]["text"].startswith("MS · PyMatching 2.3.1 an older version of the reference decoder: not counted"), opened
    assert _val(out, 4) == []
    # the study page: the Show selector offers the reference, not the other version
    opts = ("JSON.stringify({hidden: document.getElementById('g3-variant-l').hidden,"
            " opts: [].map.call(document.querySelectorAll('#g3-variant option'), function(o){ return o.textContent; })})")
    out = _drive(tmp_path, {"a": world.base + "/board/goal3/#goal3_surface3_mem"}, [
        {"wait": "document.querySelectorAll('#g3-panels svg').length === 2", "timeout": 30000, "stopOnFail": True},
        {"eval": opts}])
    got = _val(out, 1)
    # only the reference is left to show, so there is no selector (with 2.3.1 counted as a variant there was one)
    assert got["hidden"] and not any("2.3.1" in o for o in got["opts"]), got


@pytest.mark.browser
def test_a_closed_campaign_reads_but_takes_no_claims(world, tmp_path):
    """The operator closed the campaign (close-campaign, 2026-12-01): the Tasks page still lists its cases
    and says it is closed and why, with no Take button and no claim on any row; the Goal 3 page then shows
    today's page, not the closed campaign's columns."""
    world.svc.close_campaign(MANIFEST["id"], "replaced by the paper's table")
    steps = [
        {"wait": "document.querySelectorAll('#g3t-table tr[data-case]').length === 3", "timeout": 30000, "stopOnFail": True},
        {"eval": "JSON.stringify({bar: document.getElementById('g3t-bar').innerText,"
                 " next: !!document.getElementById('g3t-next'), page: document.getElementById('g3t').innerText})"},
        {"eval": ROWS},
        {"open": "b", "url": world.base + "/board/goal3/"},
        {"page": "b", "wait": "document.querySelectorAll('#g3-panels svg').length === 2", "timeout": 30000},
        {"page": "b", "sleep": 1500},
        {"page": "b", "eval": "JSON.stringify({tasks: !document.getElementById('g3-tasks').hidden,"
                              " camp: document.getElementById('g3-camp').hidden})"},
    ]
    out = _drive(tmp_path, {"a": world.base + "/board/goal3/tasks/"}, steps)
    s = _val(out, 1)
    assert "closed to new claims: replaced by the paper's table" in s["bar"] and not s["next"], s
    assert "closed: replaced by the paper's table" in s["page"], s["page"][:600]
    rows = _val(out, 2)
    assert len(rows) == 3 and not any("Take" in r[-1] or "Sign in" in r[-1] for r in rows), rows
    g = _val(out, 6)
    assert not g["tasks"] and g["camp"], g
    assert not [p for p in world.posts if p[0].endswith("/claim")]


def test_the_tasks_page_lists_every_experiment_and_the_closed_runs():
    # every kind the server keeps is listed (the default listing is Experiment 1's alone): the open campaigns
    # as the experiments' cards, the closed ones in a list; a choice reloads the page on that campaign; a
    # noise case's row says the noise it samples
    from qccd.site import goal3_tasks, paper
    page = goal3_tasks.page()
    assert 'id="g3t-exps"' in page and 'id="g3t-camp-sel" ' in page and 'data-hint="goal3tasks:campaign"' in page
    assert "'/campaigns?kind=all'" in goal3_tasks.SCRIPT and "'?campaign=' + encodeURIComponent(sel.value)" in goal3_tasks.SCRIPT
    assert "'?campaign=' + encodeURIComponent(c.id)" in goal3_tasks.SCRIPT and "k.ladder.labels" in goal3_tasks.SCRIPT
    # one experiment for each kind of campaign the official service keeps, each answering a question of the paper
    from qccd.official import campaigns
    kinds = {k: x for k, x in goal3_tasks.EXPERIMENTS.items() if k in campaigns.KINDS}
    assert set(kinds) == set(campaigns.KINDS)
    # the reproduced experiments answer no question of the paper and carry no number: the pages print their name alone
    plain = {k for k, x in kinds.items() if x.get("plain")}
    assert plain == {campaigns.REPRODUCTION} and kinds[campaigns.REPRODUCTION]["rq"] == ""
    assert "x.plain ? x.name : 'Experiment ' + x.n + ' · ' + x.name" in goal3_tasks.SHARED_JS
    assert "if (!x.plain) b.appendChild(H('span', 'k', 'Experiment ' + x.n + ' · ' + x.rq));" in goal3_tasks.SCRIPT
    kinds = {k: x for k, x in kinds.items() if k not in plain and not x.get("add")}
    assert sorted(x["n"] for x in kinds.values()) == [1, 2]
    assert {x["rq"] for x in kinds.values()} == {q for q, _, _ in paper.QUESTIONS}
    # runs added to a published campaign are a campaign of their own, part of one of the two: named by its id,
    # or of the kind whose cases are a campaign's compiled again (tests/test_goal3_revision.py)
    added = {k: x for k, x in goal3_tasks.EXPERIMENTS.items() if x.get("add")}
    # a campaign named by its whole id has words of its own even where its name is another's (a revision's noise runs)
    assert set(added) == {"goal3-ladder-helios", "goal3-ladder-helios@2", campaigns.REVISION}
    assert "return EXPS[id] || EXPS[id.split('@')[0]] || EXPS[(c && c.kind) || 'goal3'] || EXPS.goal3;" in goal3_tasks.SHARED_JS
    assert added["goal3-ladder-helios@2"]["name"] != added["goal3-ladder-helios"]["name"]
    assert all((x["n"], x["rq"]) in {(y["n"], y["rq"]) for y in kinds.values()} for x in added.values())
    assert "noise model" in goal3_tasks.EXPERIMENTS["noise_ladder"]["name"]


def test_the_noise_experiment_has_four_levels_and_every_step_is_on_one():
    """The user, 2026-12-12: the "Hierarchical analysis of what each part of noise model affect each
    architecture" is part of the joint-contribution task.  The levels go coarse to fine and every step of the
    ladder is on exactly one.  Level 2 is one factor at a time (the user, the same day: "we only allow one
    feature at a time, instead of accumulating features"): the full model with one factor off, and with all
    of shuttling off.  No step switches the factors on in an order.  Level 4 is the shuttling speed (the
    project lead, 2026-12-13: the speed sweep "should also be part of joint contribution and progress bar")."""
    from qccd.qec import noise_ladder as L
    from qccd.site import goal3_ladder, goal3_tasks
    lv = goal3_ladder.levels()
    assert [x["n"] for x in lv] == [1, 2, 3, 4] and all(x["title"] and x["about"] and x["steps"] for x in lv)
    every = ([s.key for s in L.steps() if s.kind != "full"] + [s.key for s in L.leave_one_out()] + [s.key for s in L.recompiles()]
             + [s.key for s in L.speeds()])
    on = [s for x in lv for s in x["steps"]]
    assert sorted(on) == sorted(every) and len(set(on)) == len(on)
    assert lv[0]["steps"] == [s.key for s in L.steps() if s.track != "program"]
    assert lv[1]["steps"] == [s.key for s in L.leave_one_out()] and lv[1]["steps"][-1] == "-transport"
    assert lv[1]["title"] == "One factor at a time" and all(k.startswith("-") for k in lv[1]["steps"])
    assert lv[2]["steps"] == ["cold_transport", "no_heat"]
    assert lv[3]["title"] == "The shuttling speed" and lv[3]["steps"] == ["speed_1", "speed_2", "speed_8", "speed_16"]
    # the full model is no case of the noise experiment (Experiment 1 samples it), so it is on no level
    assert "full" not in on and not any(k.startswith("+") or k == "program" for k in on)
    assert goal3_tasks._levels() == lv
    # the page: a level filters the cases, and the next task and a level's batch are chosen in it
    s = goal3_tasks.SCRIPT
    for said in ("function levelOf(k)", "function needy(gs, lv)", "function workLevel(gs)", "claimNext(nx)",
                 "{gate_set: gs, cases: ids}", "'goal3tasks:level'", "'goal3tasks:experiment'"):
        assert said in s, said
    # a campaign built before a level (goal3-ladder@3 has no speed case) is not offered that level
    assert "if (L.n && !mine.length) return;" in s


def _ladder_manifest() -> dict:
    """A noise experiment on the fixture's cases: two uniform baselines (Level 1), three cases of the full
    model less one factor, one of them the circuit two such runs come to (Level 2), and a recompile (Level 3)."""
    def case(i, code, point, steps):
        c = copy.deepcopy(SPEC["surface3/grid4x4" if code == "surface3" else "surface5/grid6x6"])
        sha, kit = f"{i:064x}", {"url": f"kits/ladder/{code}/{point}/ms.zip", "sha256": f"{i + 100:064x}", "bytes": 1000}
        for k in ("gate_sets_refused",):
            c.pop(k, None)
        c.update(id=f"{code}/{point}", point=point, stim_sha256=sha, kit=kit, gate_sets={"ms": {"stim_sha256": sha, "kit": kit}},
                 ladder={"kind": "ladder", "steps": steps, "labels": [s + " label" for s in steps]})
        return c
    m = {k: v for k, v in copy.deepcopy(MANIFEST).items() if k != "cases"}
    m.update(id="goal3-ladder-test@1", kind="noise_ladder", of=CID, title="The operator's own title", seed_base=20261213,
             cases=[case(1, "surface3", "grid4x4@no_heat", ["no_heat"]),
                    case(2, "surface3", "grid4x4@-cool_time", ["-cool_time"]),
                    case(3, "surface3", "grid4x4@-junction_heat", ["-junction_heat", "-split_merge_heat"]),
                    case(4, "surface3", "grid4x4@-swap_time", ["-swap_time"]),
                    case(5, "surface3", "logical@uniform_0.001", ["uniform_0.001"]),
                    case(6, "surface5", "logical@uniform_0.001", ["uniform_0.001"])])
    return m


@pytest.mark.browser
def test_the_noise_experiment_is_taken_level_by_level(world, tmp_path):
    """Both experiments are cards at the top of the page.  On the noise experiment the cases are listed by
    level; Take the next task takes the lowest level that still needs a shard, one code after another, and
    Claim a level names the level's unfinished cases to the server (the real one, here)."""
    lad = _ladder_manifest()
    world.svc.add_campaign(lad)
    claimed = "[].map.call(document.querySelectorAll('#g3t-claims .g3t-box'), function(b){ return b.getAttribute('data-claim').split('#')[0]; })"
    take = lambda n: [{"eval": "document.getElementById('g3t-next').click(); 1"},
                      {"wait": f"document.querySelectorAll('#g3t-claims .g3t-box').length === {n} && !document.getElementById('g3t-next').disabled",
                       "timeout": 15000, "stopOnFail": True}]
    steps = [
        {"wait": "!!document.querySelector('#g3t-levels button[data-level=\"2\"]') && document.querySelectorAll('#g3t-exps button').length === 2",
         "timeout": 30000, "stopOnFail": True},                                                                   # 0
        {"eval": "JSON.stringify({sum: document.getElementById('g3t-sum').innerText,"
                 " exps: [].map.call(document.querySelectorAll('#g3t-exps button'), function(b){ return [b.getAttribute('data-campaign'),"
                 "   b.getAttribute('aria-pressed'), b.innerText.replace(/\\s+/g, ' ')]; }),"
                 " levels: [].map.call(document.querySelectorAll('#g3t-levels button'), function(b){ return [b.getAttribute('data-level'),"
                 "   b.getAttribute('aria-pressed'), b.innerText.replace(/\\s+/g, ' ')]; }),"
                 " bar: document.getElementById('g3t-bar').innerText, page: document.getElementById('g3t').innerText,"
                 " prog: document.getElementById('g3-progress').innerText.replace(/\\s+/g, ' '),"
                 " rows: document.querySelectorAll('#g3-progress .g3p-row').length,"
                 " tabs: [].map.call(document.querySelectorAll('#g3t-tabs button'), function(b){ return b.textContent; })})"},   # 1
        {"eval": ROWS},                                                                                           # 2
        *take(1), *take(2), *take(3),                                                                             # 3..8
        {"eval": "JSON.stringify(" + claimed + ")"},                                                             # 9
        {"eval": "document.querySelector('#g3t-levels button[data-level=\"3\"]').click(); 1"},                # 10
        {"eval": ROWS},                                                                                           # 11
        {"eval": "document.querySelector('#g3t-levels button[data-level=\"2\"]').click(); 1"},                # 12
        {"eval": "JSON.stringify({rows: [].map.call(document.querySelectorAll('#g3t-table tr[data-case]'), function(tr){ return tr.getAttribute('data-case'); }),"
                 " tabs: [].map.call(document.querySelectorAll('#g3t-tabs button'), function(b){ return b.textContent; }),"
                 " all: document.getElementById('g3t-all').textContent})"},                                      # 13
        {"eval": "document.getElementById('g3t-all').click(); 1"},                                               # 14
        {"wait": "!!document.getElementById('g3t-all-go')", "timeout": 5000, "stopOnFail": True},               # 15
        {"eval": "document.querySelector('#g3t-batch .g3t-box').innerText"},                                     # 16
        {"eval": "document.getElementById('g3t-all-go').click(); 1"},                                            # 17
        {"wait": "!!document.querySelector('#g3t-batch .g3t-box[data-batch]')", "timeout": 15000, "stopOnFail": True},  # 18
        {"eval": "document.querySelector('#g3t-batch .g3t-box[data-batch] h3').innerText"},                      # 19
        {"eval": DECLARED},                                                                                       # 20
        {"shot": str(_shots(tmp_path) / "tasks_levels.png")},                                                    # 21
    ]
    out = _drive(tmp_path, {"a": world.base + "/board/goal3/tasks/?campaign=" + lad["id"].replace("@", "%40")}, steps)
    head = _val(out, 1)
    assert head["sum"].startswith("Experiment 2 · What each part of the noise model does to each architecture: 6 cases"), head
    assert "The operator's own title" not in head["page"] and "Goal 3" not in head["page"], head["page"][:800]
    assert [e[:2] for e in head["exps"]] == [[CID, "false"], [lad["id"], "true"]], head["exps"]
    assert "EXPERIMENT 1 · RQ1" in head["exps"][0][2].upper() and "1 of 4 cases finished, 1 disputed" in head["exps"][0][2]
    assert "0 of 6 cases finished" in head["exps"][1][2], head["exps"]
    # above them the main progress bar: both experiments' data points together (the cards are its breakdown here)
    assert head["prog"].startswith("10% of the study’s data points are finished: 1 of 10 A data point is one case"), head["prog"]
    assert head["rows"] == 0, head
    assert [x[:2] for x in head["levels"]] == [["0", "true"], ["1", "false"], ["2", "false"], ["3", "false"]]
    assert [re.search(r"of (\d+) cases", x[2]).group(1) for x in head["levels"]] == ["6", "2", "3", "1"], head["levels"]
    assert "Level 2 · One factor at a time" in head["levels"][2][2] and "Level 3 · Compiled again" in head["levels"][3][2]
    assert "Take the next task" in head["bar"] and "Claim a level" in head["bar"] and "Claim every case" not in head["bar"]
    assert head["tabs"] == ["Surface d=3  0/5", "Surface d=5  0/1"], head["tabs"]
    rows = _val(out, 2)                      # every level: each row says its level
    lv = {r[0]: re.search(r"Level (\d)", r[1]).group(1) for r in rows}
    assert lv == {"surface3/grid4x4@no_heat": "3", "surface3/grid4x4@-cool_time": "2", "surface3/grid4x4@-junction_heat": "2",
                  "surface3/grid4x4@-swap_time": "2", "surface3/logical@uniform_0.001": "1"}, rows
    # Level 1 first, one code after another; with both baselines held, the lowest level left: Level 2
    took = [p[1]["case"] for p in world.posts if p[0].endswith("/claim")]
    assert took == ["surface3/logical@uniform_0.001", "surface5/logical@uniform_0.001", "surface3/grid4x4@-cool_time"], took
    assert sorted(_val(out, 9)) == sorted(took)
    assert [r[0] for r in _val(out, 11)] == ["surface3/grid4x4@no_heat"]
    two = _val(out, 13)
    assert two["rows"] == ["surface3/grid4x4@-cool_time", "surface3/grid4x4@-junction_heat", "surface3/grid4x4@-swap_time"], two
    assert two["all"] == "Claim a level" and two["tabs"] == ["Surface d=3  0/3", "Surface d=5  0/0"], two
    ask = _val(out, 16)
    assert "every unfinished case of Level 2 (One factor at a time)" in ask and "Claim 2 shards" in ask, ask
    many = [p[1] for p in world.posts if p[0].endswith("/claims")]
    left = ["surface3/grid4x4@-junction_heat", "surface3/grid4x4@-swap_time"]
    assert len(many) == 1 and many[0]["cases"] == left and many[0]["gate_set"] == "ms", many
    assert _val(out, 19).startswith("Your batch: 2 shards in MS"), _val(out, 19)
    assert _val(out, 20) == [], _val(out, 20)
    # the service kept each claim under the noise campaign
    held = world.svc.db.all("SELECT case_id FROM task_claims WHERE campaign=?", (lad["id"],))
    assert sorted(r["case_id"] for r in held) == sorted(took + left)


# ------------------------------------------------------------------ the reproduced experiments
# 2026-12-25: "everyone should see the reproduction result": a campaign of kind `reproduction` beside the board's

REPRO = json.loads((REPO / "tests" / "fixtures" / "goal3_repro_campaign.json").read_text(encoding="utf-8"))


#: what the group shows: its heading, its contents link, the chart's marks and lines, the key, the table
_REP_STATE = ("JSON.stringify((function(){ var g = document.getElementById('g3-repro'), h = document.getElementById('reproduced'),"
              " t = document.getElementById('g3-repro-toc'), svg = g.querySelector('svg');"
              " return {hidden: g.hidden, kids: g.children.length, h: h ? [h.tagName, h.textContent, g.contains(h)] : null,"
              " toc: t ? [t.textContent, t.getAttribute('href'), t.previousElementSibling && t.previousElementSibling.getAttribute('href')] : null,"
              " rail: !!document.getElementById('sitetoc'),"
              " panels: document.querySelectorAll('#g3-panels svg').length, camp: document.getElementById('g3-camp').innerText,"
              " diamonds: svg ? svg.querySelectorAll('g.pt path').length : 0,"
              " circles: svg ? svg.querySelectorAll('g.pt circle:not(.hit)').length : 0,"
              " squares: svg ? svg.querySelectorAll('g.pt rect').length : 0,"
              " hollow: svg ? svg.querySelectorAll('g.pt circle[fill=\"#fff\"]:not(.hit), g.pt rect[fill=\"#fff\"]').length : 0,"
              " lines: svg ? [].map.call(svg.querySelectorAll('line.be-ln'), function(l){ return l.getAttribute('class'); }) : [],"
              " shade: svg ? svg.querySelectorAll('rect.be-sh').length : 0,"
              " labels: svg ? [].map.call(svg.querySelectorAll('g.pt.go'), function(x){ return x.getAttribute('aria-label'); }) : [],"
              " rowlab: svg ? [].map.call(svg.querySelectorAll('text.fam, text.lbl'), function(x){ return x.textContent; }) : [],"
              " key: g.querySelector('.g3-key') ? g.querySelector('.g3-key').innerText.replace(/\\s+/g, ' ') : null,"
              " heads: [].map.call(g.querySelectorAll('table.g3-rep th'), function(x){ return x.textContent; }),"
              " rows: [].map.call(g.querySelectorAll('table.g3-rep tr'), function(x){ return x.innerText.replace(/\\s+/g, ' ').trim(); }).slice(1),"
              " links: [].map.call(g.querySelectorAll('table.g3-rep a, p a'), function(a){ return [a.textContent, a.getAttribute('href')]; }),"
              " notes: [].map.call(g.querySelectorAll('details li'), function(x){ return x.textContent; }),"
              " lead: g.querySelector('p') ? g.querySelector('p').innerText : null,"
              " wide: [].filter.call(g.querySelectorAll('.tw'), function(w){ return w.scrollWidth > w.clientWidth + 1; })"
              "   .map(function(w){ return w.scrollWidth + ' px in ' + w.clientWidth + ', columns ' + [].map.call(w.querySelectorAll('th'), function(h){ return h.offsetWidth; }); }),"
              " prog: document.getElementById('g3-progress').innerText.replace(/\\s+/g, ' ')}; })())")
_REP_TIP = ("(function(){ var g = [].filter.call(document.querySelectorAll('#g3-repro svg g.pt'), function(g){"
            " return /__WHAT__/.test(g.getAttribute('aria-label') || ''); })[0];"
            " g.scrollIntoView({block: 'center', behavior: 'instant'});"
            " g.dispatchEvent(new MouseEvent('mouseenter', {clientX: 300, clientY: 300}));"
            " var s = document.querySelector('.g3-tip').innerText; g.dispatchEvent(new MouseEvent('mouseleave')); return s; })()")
_REP_SHOT = ("(function(){ var e = document.getElementById('g3-repro');"
             " window.scrollTo({top: e.getBoundingClientRect().top + scrollY - 150, behavior: 'instant'}); return 1; })()")


def _seed_repro(svc) -> None:
    """Two people on four of the reproduction's six cases; the chain's Z memory under the study's model is left
    unsampled, and Helios's distance 5 has one person's shard."""
    spec = {c["id"]: c for c in REPRO["cases"]}

    def run(who, case, errors):
        c = svc.claim_task(REPRO["id"], PEOPLE[who], case)
        dec = spec[case]["decoder"]
        rec = svc.submit_result(REPRO["id"], PEOPLE[who], {
            "schema": "qccd.goal3_result.v1", "campaign": REPRO["id"], "case": case, "stim_sha256": spec[case]["stim_sha256"],
            "seed": c["seed"], "shots": c["shots"], "errors": errors, "gate_set": "ms",
            "decoder": {"name": dec["name"], "version": dec["version"], "config": {}},
            "versions": {"python": "3.14.0", "stim": "1.15.0"}, "seconds": 41.3, "platform": "test"})
        assert rec["status"] == "accepted", rec
    for case, a, g in (("helios_color3_repro/helios98", 160, 170), ("chain_bb18_repro/chain40_x", 22500, 22700),
                       ("chain_bb18_repro/chain40_x_study", 560, 580), ("chain_bb18_repro/chain40_z", 22300, 22450)):
        run("ada", case, a)
        run("grace", case, g)
    run("ada", "helios_color5_repro/helios98", 20)


@pytest.mark.browser
def test_goal3_draws_the_reproduced_experiments_only_while_their_campaign_is_open(world, tmp_path):
    """The group is a separate one after the eight codes.  With no campaign of that kind open the page has no
    such heading, chart or contents link; once one is open each measured value is a row: the paper's value as
    its own mark, the rates sampled here beside it under each case's own noise model, the break-even line and
    margin of that model, and a table with the conversion where the paper's metric is another.  Every mark and
    row opens its page or its task.  The reproduction's cases are no data points of the study."""
    from qccd.official.service import OfficialService, create_app
    from qccd.site import goal3_tasks
    from qccd.releases import RELEASES_DIR
    both = OfficialService(f"sqlite:///{tmp_path / 'r.db'}", RELEASES_DIR, tmp_path / "artifacts-r", kits_dir=tmp_path / "kits-r")
    both.add_campaign(copy.deepcopy(MANIFEST))
    _seed(both)
    # the reproductions are under the study's model, here the fixture board's; the chain's own cases name theirs
    rep = copy.deepcopy(REPRO)
    rep["model"] = dict(MANIFEST["model"])
    sn = rep["model"]["noise"]
    both.add_campaign(rep)
    _seed_repro(both)
    server, url = _serve(create_app(both))
    name = goal3_tasks.EXPERIMENTS["reproduction"]["name"]
    steps = [
        {"wait": "!document.getElementById('g3-tasks').hidden && document.querySelectorAll('#g3-panels svg').length === 2",
         "timeout": 60000, "stopOnFail": True},                                                                   # 0
        {"eval": _REP_STATE},                                                                                          # 1 no reproduction open
        {"http": {"method": "POST", "url": world.base + "/__mock", "body": {"official": url}}},                  # 2 one opens
        {"eval": "document.dispatchEvent(new Event('visibilitychange')); 1"},                                     # 3
        {"wait": "!document.getElementById('g3-repro').hidden", "timeout": 30000, "stopOnFail": True},           # 4
        {"eval": _REP_STATE},                                                                                          # 5
        {"eval": _REP_TIP.replace("__WHAT__", "^chain40_x, Chain")},                                                   # 6
        {"eval": _REP_TIP.replace("__WHAT__", "^Measured, BB \\[\\[18,4,3\\]\\], X memory")},                  # 7
        {"eval": DECLARED},                                                                                       # 8
        {"eval": _REP_SHOT},                                                                                           # 9
        {"shot": str(_shots(tmp_path) / "goal3-repro.png")},                                                      # 10
        {"http": {"method": "POST", "url": world.base + "/__mock", "body": {"official": world.official}}},       # 11 it closes
        {"eval": "document.dispatchEvent(new Event('visibilitychange')); 1"},                                     # 12
        {"wait": "document.getElementById('g3-repro').hidden", "timeout": 30000},                                 # 13
        {"eval": _REP_STATE},                                                                                          # 14
    ]
    try:
        out = _drive(tmp_path, {"a": world.base + "/board/goal3/#goal3_surface3_mem"}, steps)
    finally:
        server.should_exit = True
    none = _val(out, 1)
    assert none["hidden"] is True and none["kids"] == 0 and none["h"] is None and none["toc"] is None, none
    assert none["panels"] == 2 and "of the study’s data points are finished: 1 of 4" in none["prog"], none["prog"]
    got = _val(out, 5)
    # the heading is the user's, in the group and in the contents rail, after the eight codes' headings
    assert got["hidden"] is False and got["h"] == ["H3", name, True], got
    assert not got["rail"] or got["toc"] == [name, "#reproduced", "#best"], got["toc"]
    # the eight codes are drawn as before, from the board's campaign
    assert got["panels"] == 2 and got["camp"] == none["camp"]
    # one row a measured value: Helios's two, and the chain's two bases
    assert got["rowlab"] == ["Colour d=3", "Colour d=5", "BB [[18,4,3]]", "X memory", "Z memory"], got["rowlab"]
    assert got["diamonds"] == 4
    # sampled here: three under the study's model (circles), two under the chain's own (squares); the unsampled case draws no mark
    assert (got["circles"], got["squares"]) == (3, 2), got
    # the study's model on every row: one line down the chart; the chain's own model is another line, a tick in
    # each of its two rows.  Two lines: nothing is shaded
    assert got["lines"] == ["be-ln", "be-ln be-l2", "be-ln be-l2"] and got["shade"] == 0, got["lines"]
    assert f"sampled here under {sn}" in got["key"] and "sampled here under another noise model" in got["key"]
    assert "the value the paper measured" in got["key"] and f"two-qubit gate’s error under {sn}: 7.79×10⁻⁴" in got["key"]
    assert "two-qubit gate’s error under ionq-chain-noise@1: 6.26×10⁻³" in got["key"] and "hollow" not in got["key"], got["key"]
    assert "Helios" in got["key"] and "Chain" in got["key"] and "Grid" not in got["key"]
    assert got["heads"] == ["experiment", "measured", "machine, noise model", "ms / round", "LER here (95%), break-even",
                            "here ÷ measured", "status"], got["heads"]
    rows = got["rows"]
    assert len(rows) == 6, rows
    assert got["wide"] == []                                     # the table fits the sheet
    # Helios, distance 3: 330 errors in 200,000 shots of three rounds is 5.50e-4 a round, the measured value
    assert rows[0].startswith("Colour code, distance 3, on Helios 5.50×10⁻⁴ arXiv:2610.24077 Helios · helios98 "), rows[0]
    assert f"under {sn} 61.5 5.50×10⁻⁴" in rows[0] and "1.4× ✓ beyond 1.0× ✓ Finished Ada Lovelace, Grace Hopper" in rows[0], rows[0]
    assert rows[1].startswith("Colour code, distance 5, on Helios 3.80×10⁻⁵ arXiv:2610.24077 Helios · helios98 "), rows[1]
    assert "preliminary" in rows[1] and "Unfinished" in rows[1], rows[1]
    # the chain, X memory: the measured value with its interval and the paper's own number, then the rate under
    # the study's model and under the chain's own (above that model's gate error: not beyond)
    assert rows[2].startswith("BB [[18,4,3]] on a 40-ion chain X memory 1.85×10⁻² 1.50×10⁻² to 2.20×10⁻² arXiv:2606.06455, "
                              "from p_L = 1.95e-2 per cycle and logical qubit (± 0.39e-2) Chain · chain40_x_study "), rows[2]
    assert f"under {sn} 42.2 2.38×10⁻⁴" in rows[2] and "3.3× ✓ beyond 0.01× the intervals are apart ✓ Finished" in rows[2], rows[2]
    assert rows[3].startswith("Chain · chain40_x ") and "under ionq-chain-noise@1 42.2 1.06×10⁻²" in rows[3], rows[3]
    assert "0.59× ✗ not beyond" in rows[3] and "0.57× the intervals are apart ✓ Finished" in rows[3], rows[3]
    assert rows[4].startswith("Z memory 1.07×10⁻² 9.27×10⁻³ to 1.21×10⁻² arXiv:2606.06455, from p_L = 1.10e-2"), rows[4]
    assert "Chain · chain40_z_study " in rows[4] and f"under {sn} 42.2 not sampled yet" in rows[4] and "Unfinished" in rows[4], rows[4]
    assert rows[5].startswith("Chain · chain40_z ") and "0.98× the intervals overlap" in rows[5], rows[5]
    # every point opens its task in its own campaign (its page, where one is built), every paper its arXiv page
    links = dict(got["links"])
    rid, to = REPRO["id"], "tasks/?campaign=" + REPRO["id"].replace("@", "%40")
    assert ["helios98", f"{to}#helios_color3_repro/helios98"] in got["links"]
    assert ["chain40_z_study", f"{to}#chain_bb18_repro/chain40_z_study"] in got["links"]
    assert links["arXiv:2606.06455"] == "https://arxiv.org/abs/2606.06455" and links["What counts as beyond"] == "#breakeven"
    assert links[f"Take a case of {rid} →"] == to
    assert sum(1 for x in got["labels"] if x.endswith("; open its page")) == 5 and sum(1 for x in got["labels"] if x.endswith("; open the paper")) == 4
    # the conversion is stated where the paper's metric is another
    assert len(got["notes"]) == 4 and got["notes"][0].startswith("Colour d=3: logical error per round") and "The paper reports" not in got["notes"][0]
    assert "The paper reports p_L = 1.95e-2 per cycle and logical qubit" in got["notes"][2] and "Eq. (1) of the paper at six cycles" in got["notes"][2]
    assert got["lead"].startswith(goal3_tasks.EXPERIMENTS["reproduction"]["what"])
    # the study's data points stay the study's: the reproduction has a line of its own under the bar, without a number
    assert "of the study’s data points are finished: 1 of 4" in got["prog"] and "of 10" not in got["prog"], got["prog"]
    assert name in got["prog"] and "of 6" in got["prog"] and "Experiment 3" not in got["prog"], got["prog"]
    mine = _val(out, 6)
    assert mine.startswith("chain40_x, BB [[18,4,3]]") and "X memory · noise model ionq-chain-noise@1" in mine and "Break-even" in mine, mine
    assert f"campaign {rid}" in mine and "Ada Lovelace, Grace Hopper" in mine, mine
    theirs = _val(out, 7)
    assert theirs.startswith("Measured: BB [[18,4,3]], X memory") and "1.85×10⁻² per round and logical qubit" in theirs, theirs
    assert "The paper reports p_L = 1.95e-2" in theirs and "arXiv:2606.06455 · click to open the paper" in theirs, theirs
    assert _val(out, 8) == [], _val(out, 8)
    # the campaign is no longer open: the group, its heading and its contents link are gone again
    gone = _val(out, 14)
    assert gone["hidden"] is True and gone["kids"] == 0 and gone["h"] is None and gone["toc"] is None and gone["panels"] == 2, gone


#: the Tasks page on a campaign of recorded rows: the blocks, one block's rows and files, and what is left of the claim UI
_REC_STATE = ("JSON.stringify((function(){ var r = document.getElementById('g3t-rec'), b = document.getElementById('rec-__CODE__');"
              " function on(e){ return !!e && e.offsetParent !== null; }"
              " return {h: r.querySelector('h3').textContent, lead: r.querySelector('p').textContent,"
              " boxes: [].map.call(r.querySelectorAll('.g3t-recbox'), function(x){ return x.id; }),"
              " notes: [].map.call(r.querySelectorAll('p.g3t-recnote'), function(x){ return x.textContent; }),"
              " title: b.querySelector('h4').textContent,"
              " heads: [].map.call(b.querySelectorAll('th'), function(x){ return x.textContent; }),"
              " rows: [].map.call(b.querySelectorAll('tr'), function(x){ return x.innerText.replace(/\\s+/g, ' ').trim(); }).slice(1),"
              " what: [].map.call(b.querySelectorAll('ul.g3t-recw li'), function(x){ return x.textContent; }),"
              " dl: [].map.call(b.querySelectorAll('a.g3-dl'), function(a){ return [a.textContent, a.getAttribute('href'), a.hasAttribute('download'), a.title]; }),"
              " shown: ['finished', 'g3t-levels', 'g3t-bar', 'g3t-remind', 'g3t-batch', 'g3t-claims', 'g3t-tabs', 'g3t-table']"
              "   .filter(function(id){ return on(document.getElementById(id)); }),"
              " buttons: [].filter.call(document.querySelectorAll('#g3t-main button'), on).map(function(x){ return x.textContent; }),"
              " sum: document.getElementById('g3t-sum').innerText, model: document.getElementById('g3t-model').innerText,"
              " exps: document.getElementById('g3t-exps').innerText.replace(/\\s+/g, ' '),"
              " wide: [].filter.call(r.querySelectorAll('.tw'), function(w){ return w.scrollWidth > w.clientWidth + 1; }).length,"
              " at: Math.round(b.getBoundingClientRect().top)}; })())")


@pytest.mark.browser
def test_goal3_draws_the_chain_s_recorded_rows_and_a_second_reproduction_joins_them(world, tmp_path):
    """The 40-ion chain's reproduction (the user, 2026-12-25: "rows now, machine page later"): a campaign of
    recorded rows alone.  The group draws a row a measured value, X and Z apart, each with the rate under the
    study's model and under the chain's own as hollow marks; a row says "hand-built schedule" and "recorded",
    has its download, and opens its task's block on the Tasks page, where nothing can be claimed.  Its rows are
    no data points of the study.  A second reproduction campaign that opens later joins the same group."""
    import hashlib
    import sys
    sys.path.insert(0, str(REPO / "goals" / "goal3"))
    import repro
    from chain40 import build
    from qccd.official.service import OfficialService, create_app
    from qccd.site import goal3, goal3_tasks
    from qccd.releases import RELEASES_DIR
    files = {t: {"url": f"repro/{repro.CAMPAIGN}/{t}.zip", "sha256": hashlib.sha256(t.encode()).hexdigest(), "bytes": 69000}
             for t in repro.CHAIN}
    chain = build.manifest(files, "2026-12-25", 20)
    sn, own = chain["model"]["noise"], repro.CHAIN_NOISE
    # the board under the study's present model, as on the site
    board = copy.deepcopy(MANIFEST)
    board["model"] = dict(board["model"], **chain["model"])
    # the campaign that joins later: Helios's two cases, under its own id
    later = copy.deepcopy(REPRO)
    later["id"] = repro.HELIOS_CAMPAIGN
    later["cases"] = [c for c in later["cases"] if c["id"].startswith("helios_")]
    later["codes"] = {k: v for k, v in later["codes"].items() if k.startswith("helios_")}

    def service(tag, *more):
        svc = OfficialService(f"sqlite:///{tmp_path / (tag + '.db')}", RELEASES_DIR, tmp_path / ("artifacts-" + tag), kits_dir=tmp_path / ("kits-" + tag))
        svc.add_campaign(copy.deepcopy(board))
        _seed(svc)
        for m in more:
            svc.add_campaign(copy.deepcopy(m))
        return svc
    one, two = service("one", chain), service("two", chain, later)
    spec = {c["id"]: c for c in later["cases"]}
    for who, errors in (("ada", 160), ("grace", 170)):
        c = two.claim_task(later["id"], PEOPLE[who], "helios_color3_repro/helios98")
        k = spec[c["case"]]
        rec = two.submit_result(later["id"], PEOPLE[who], {
            "schema": "qccd.goal3_result.v1", "campaign": later["id"], "case": c["case"], "stim_sha256": k["stim_sha256"],
            "seed": c["seed"], "shots": c["shots"], "errors": errors, "gate_set": "ms",
            "decoder": {"name": k["decoder"]["name"], "version": k["decoder"]["version"], "config": {}},
            "versions": {"python": "3.14.0", "stim": "1.15.0"}, "seconds": 41.3, "platform": "test"})
        assert rec["status"] == "accepted", rec
    s1, u1 = _serve(create_app(one))
    s2, u2 = _serve(create_app(two))
    name = goal3_tasks.EXPERIMENTS["reproduction"]["name"]
    to = "tasks/?campaign=" + repro.CAMPAIGN.replace("@", "%40")
    shots = _shots(tmp_path)
    steps = [
        {"wait": "!document.getElementById('g3-tasks').hidden && document.querySelectorAll('#g3-panels svg').length === 2",
         "timeout": 60000, "stopOnFail": True},                                                                   # 0
        {"http": {"method": "POST", "url": world.base + "/__mock", "body": {"official": u1}}},                    # 1 the chain's campaign opens
        {"eval": "document.dispatchEvent(new Event('visibilitychange')); 1"},                                     # 2
        {"wait": "!document.getElementById('g3-repro').hidden", "timeout": 30000, "stopOnFail": True},           # 3
        {"eval": _REP_STATE},                                                                                     # 4
        {"eval": _REP_TIP.replace("__WHAT__", "^chain40, Chain, BB\\[\\[18,4,3\\]\\], X memory under " + own)},  # 5
        {"eval": _REP_TIP.replace("__WHAT__", "^chain40, Chain, Con\\[\\[16,4,4\\]\\], Z memory under " + sn)},  # 6
        {"eval": DECLARED},                                                                                       # 7
        {"viewport": [1500, 2900]},                                                                               # 8
        {"eval": _REP_SHOT},                                                                                      # 9
        {"shot": str(shots / "goal3-repro-chain.png")},                                                           # 10
        {"viewport": [1500, 950]},                                                                                # 11
        {"http": {"method": "POST", "url": world.base + "/__mock", "body": {"official": u2}}},                    # 12 a second one joins
        {"eval": "document.dispatchEvent(new Event('visibilitychange')); 1"},                                     # 13
        {"wait": "document.querySelectorAll('#g3-repro table.g3-rep tr').length === 35", "timeout": 30000},       # 14
        {"eval": _REP_STATE},                                                                                     # 15
        {"eval": _REP_SHOT},                                                                                      # 16
        {"shot": str(shots / "goal3-repro-two.png")},                                                             # 17
        {"open": "b", "url": world.base + "/board/goal3/" + to + "#rec-chain_gb16_repro"},                       # 18 a row's link
        {"page": "b", "wait": "!!document.getElementById('rec-chain_gb16_repro') && document.getElementById('g3t-exps').children.length > 0",
         "timeout": 60000, "stopOnFail": True},                                                                   # 19
        {"sleep": 2000},                                                                                          # 20 the page settles on the block
        {"page": "b", "eval": _REC_STATE.replace("__CODE__", "chain_gb16_repro")},                               # 21
        {"page": "b", "eval": DECLARED},                                                                          # 22
        {"page": "b", "shot": str(shots / "goal3-repro-chain-task.png")},                                         # 23
        {"page": "b", "eval": "(function(){ var b = document.getElementById('rec-chain_tor18_repro');"
                              " b.scrollIntoView({block: 'start', behavior: 'instant'}); return b.innerText.replace(/\\s+/g, ' '); })()"},   # 24
        {"page": "b", "shot": str(shots / "goal3-repro-chain-task-tor18.png")},                                   # 25
    ]
    try:
        out = _drive(tmp_path, {"a": world.base + "/board/goal3/#goal3_surface3_mem"}, steps)
    finally:
        s1.should_exit = s2.should_exit = True
    # beside the screenshots: what the page showed, to read
    (shots / "goal3-repro-chain.json").write_text(json.dumps([st.get("value") for st in out["steps"]], indent=1), encoding="utf-8")
    got = _val(out, 4)
    assert got["hidden"] is False and got["h"] == ["H3", name, True] and got["panels"] == 2, got
    codes = [c["code"] for c in repro.CHAIN.values()]
    # a row a measured value: the eight codes, each its X and its Z memory
    assert got["rowlab"] == [x for c in codes for x in (c, "X memory", "Z memory")], got["rowlab"]
    assert got["diamonds"] == 16
    # each with the rate under the study's model (a circle) and under the chain's own (a square): recorded rows, hollow
    assert (got["circles"], got["squares"], got["hollow"]) == (16, 16, 32), got
    # the study's model has one line down the chart; under the chain's model each code's gate is its own, a tick a row
    assert got["lines"] == ["be-ln"] + ["be-ln be-l2"] * 16 and got["shade"] == 0, got["lines"]
    key = got["key"]
    assert f"sampled here under {sn}" in key and "sampled here under another noise model" in key and "Chain" in key, key
    assert "hollow: a recorded row, sampled once on one computer" in key and "filled" not in key, key
    assert f"two-qubit gate’s error under {sn}: 7.79×10⁻⁴" in key, key
    lo, hi = (min(repro.chain_r_2q(t) for t in repro.CHAIN), max(repro.chain_r_2q(t) for t in repro.CHAIN))
    assert f"two-qubit gate’s error under {own}: 5.87×10⁻³ to 1.07×10⁻², each code its own" in key, key
    assert (round(lo, 5), round(hi, 4)) == (0.00587, 0.0107) and lo < goal3._break_even(own)["p"] < hi
    assert got["heads"][-1] == "status" and got["wide"] == [], got["wide"]
    rows = got["rows"]
    assert len(rows) == 32, rows
    # BB[[18,4,3]], X memory: the measured value, then the study's model unchanged and the chain's own
    assert rows[0].startswith("BB[[18,4,3]] on the 40-ion stationary chain X memory 1.95×10⁻² 1.56×10⁻² to 2.34×10⁻² arXiv:2606.06455 "
                              "Chain · chain40 "), rows[0]
    assert f"hand-built schedule under {sn} 42.2 " in rows[0] and "✓ beyond" in rows[0] and "the intervals are apart" in rows[0], rows[0]
    assert rows[0].endswith("▫ recorded one computer, 600,000 shots a circuit"), rows[0]
    assert rows[1].startswith("Chain · chain40 ") and f"hand-built schedule under {own} 42.2 1.10×10⁻²" in rows[1], rows[1]
    # under its own model the row's line is its own gate's 6.26e-3: the rate is above it, so not beyond break-even
    assert "0.57× ✗ not beyond" in rows[1] and "0.56× the intervals are apart ▫ recorded one computer, 16,000 shots a circuit" in rows[1], rows[1]
    assert rows[2].startswith("Z memory 1.10×10⁻² ") and rows[3].startswith("Chain · chain40 ") and "0.99× the intervals overlap" in rows[3], rows[3]
    assert "Finished" not in " ".join(rows) and "Unfinished" not in " ".join(rows)
    # a ratio far below one keeps a figure: BB[[30,4,5]] under the study's model against its measured X memory
    assert rows[8].startswith("BB[[30,4,5]] on the 40-ion stationary chain X memory ") and "0.002× the intervals are apart" in rows[8], rows[8]
    # every row opens its task's block and has its zip; the campaign's link opens its files, not a case to take
    assert ["chain40", f"{to}#rec-chain_bb18_repro"] in got["links"] and ["chain40", f"{to}#rec-chain_con16_repro"] in got["links"]
    assert sum(1 for t, h in got["links"] if h == f"repro/{repro.CAMPAIGN}/chain_tor16_repro.zip") == 4, got["links"]
    links = dict(got["links"])
    assert links[f"The circuits and scripts of {repro.CAMPAIGN} →"] == to and not any(t.startswith("Take a case of") for t in links)
    assert sum(1 for x in got["labels"] if x.endswith("; recorded, hand-built schedule; open its task")) == 32
    assert sum(1 for x in got["labels"] if x.endswith("; open the paper")) == 16
    # what a reader must know: each measured value, then the campaign's own notes
    assert len(got["notes"]) == 16 + len(chain["notes"]) and got["notes"][16:] == chain["notes"], got["notes"][16:]
    # the study's data points are the study's: the reproduction's rows are none of them
    assert "of the study’s data points are finished: 1 of 4" in got["prog"] and name not in got["prog"], got["prog"]
    mine = _val(out, 5)
    assert mine.startswith("chain40, BB[[18,4,3]]") and "Chain · hand-built schedule · recorded, not a pooled campaign result" in mine, mine
    assert "Break-even: 0.57× under the two-qubit gate’s 6.26×10⁻³, this code’s own (not beyond break-even)" in mine, mine
    assert "16,000 shots a circuit, 6 circuits, one computer, 2026-12-25" in mine and "14% of the shots rejected (measured: 44%)" in mine, mine
    assert "Click to open its task" in mine
    con = _val(out, 6)
    # the one code that is not beyond break-even even under the study's model
    assert "under the two-qubit gate’s 7.79×10⁻⁴ (not beyond break-even)" in con and "this code’s own" not in con, con
    assert _val(out, 7) == [], _val(out, 7)
    # ---- the Tasks page, opened from a row: the task's block, its files, and nothing to claim
    t = _val(out, 21)
    assert t["h"] == "Recorded results" and t["lead"].startswith("These rows are not open to take."), t
    assert t["boxes"] == ["rec-" + x for x in repro.CHAIN] and t["notes"] == chain["notes"], t["boxes"]
    assert t["title"] == "GB[[16,2,4]] on the 40-ion stationary chain · chain_gb16_repro"
    assert t["heads"] == ["row", "noise model", "rate here (95%)", "measured", "shots", "shots rejected", "how it was made"]
    assert len(t["rows"]) == 4 and t["wide"] == 0, t["rows"]
    assert t["rows"][0].startswith(f"chain40, X memory Chain, 30 ions, 35.3 ms a round {own} two-qubit gate error 5.87×10⁻³ "), t["rows"][0]
    assert "arXiv:2606.06455 16,000 a circuit, 6 circuits one computer, 2026-12-25" in t["rows"][0] and "hand-built schedule" in t["rows"][0], t["rows"][0]
    assert t["rows"][3].startswith(f"chain40, Z memory Chain, 30 ions, 35.3 ms a round {sn} ") and "600,000 a circuit" in t["rows"][3], t["rows"][3]
    assert [w.split(":")[0] for w in t["what"]] == ["Schedule", "Rate", "Decoder"] and "not compiled" in t["what"][0], t["what"]
    assert len(t["dl"]) == 1 and t["dl"][0][0] == "Download chain_gb16_repro.zip" and t["dl"][0][2] is True, t["dl"]
    assert t["dl"][0][1].endswith(f"repro/{repro.CAMPAIGN}/chain_gb16_repro.zip") and "script" in t["dl"][0][3], t["dl"]
    assert t["shown"] == [] and t["buttons"] == [], (t["shown"], t["buttons"])
    assert t["sum"] == f"{name}: 32 recorded rows, which nobody takes." and repro.CAMPAIGN in t["model"], t["sum"]
    assert "32 recorded rows" in t["exps"] and later["id"] in t["exps"], t["exps"]
    assert 0 <= t["at"] < 200, t["at"]                               # the link's block is at the top of the window
    assert _val(out, 22) == [], _val(out, 22)
    # a code the paper's Fig. 12 has no histogram of says that its gate is the fitted number unchanged
    tor = _val(out, 24)
    assert "fitted to BB[[18,4,3]]'s Z memory and used unchanged for this code: the paper's Fig. 12 has no histogram for it." in tor, tor[:600]
    assert "scaled to this code by the paper's Fig. 12 (x 0.937)" in " ".join(t["rows"]), t["rows"]
    # ---- a second reproduction campaign opens: its rows join the group, and the chain's stay as they were
    two_ = _val(out, 15)
    assert len(two_["rows"]) == 34 and sorted(two_["rows"]) == sorted(rows + [r for r in two_["rows"] if "helios98" in r]), two_["rows"][:3]
    assert {"Colour d=3", "Colour d=5"} <= set(two_["rowlab"]) and set(got["rowlab"]) <= set(two_["rowlab"])
    assert (two_["diamonds"], two_["hollow"]) == (18, 32) and two_["circles"] == 17, two_
    assert "hollow: a recorded row, sampled once on one computer; filled: a pooled campaign result" in two_["key"], two_["key"]
    assert "Helios" in two_["key"] and "Chain" in two_["key"]
    l2 = dict(two_["links"])
    assert l2[f"Take a case of {later['id']} →"] == "tasks/?campaign=" + later["id"].replace("@", "%40") and f"The circuits and scripts of {repro.CAMPAIGN} →" in l2
    # its cases have a line of their own under the study's bar, and are still no part of the study's count
    assert "of the study’s data points are finished: 1 of 4" in two_["prog"] and name in two_["prog"] and "of 6" not in two_["prog"], two_["prog"]
