"""Goal 3 as tasks, on the website (docs/goal3-tasks.md): board/goal3/tasks/ and Goal 3 reading a campaign.

Against a stand-in for the official server and the site's account routes (a loopback server
answering the contract's endpoints from tests/fixtures/goal3_campaign.json: three cases of
surface3, finished, unfinished and disputed, each with its record, and one of surface5 that nobody
has sampled), in real headless Chrome:

* the Tasks page lists the campaign's cases with a status chip that is a word, not a colour, their
  progress, contributors and pooled rate, and a case's Record lists every result with its verdict
  and why;
* Take the next task gets a grant of purpose "tasks" from the site and claims with it, then shows the
  exact command and the kit; Submit result checks a result.json before sending, posts
  {grant, result}, and shows the stored record; a file that is not a result is never sent;
* signed out, the buttons say "Sign in to take tasks"; with the server down, the page says so;
* every control on both pages is declared for agents (data-hint + window.QCCD_HINTS);
* Goal 3 draws the campaign's pooled rates (solid finished, hollow unfinished, a ring when disputed),
  its tables gain status and contributors, the archive is a toggle, and the Tasks link appears.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

import pytest

REPO = Path(__file__).resolve().parents[1]
FIX = json.loads((REPO / "tests" / "fixtures" / "goal3_campaign.json").read_text(encoding="utf-8"))
CID = FIX["campaign"]["id"]

from chrome_path import CHROME  # noqa: E402
needs_chrome = pytest.mark.skipif(not (shutil.which("node") and CHROME and Path(CHROME).exists()),
                                  reason="needs node and Chrome")


def _site_page(page: str, depth: int) -> str:
    """What the site build's put() makes of a page: the bar, the comment layer, the footer."""
    from qccd.site import build
    page = build.with_nav(page, depth, "board", "[]")
    return page.replace("__FOOTER__", build.FOOTER).replace("__SITEROOT__", "../" * depth)


@pytest.fixture(scope="module")
def pages():
    from qccd.site import build, goal3, goal3_tasks
    g3 = goal3.page(build.PAGE, build.STYLE)
    assert g3, "this tree builds no Goal 3 page"
    return {"/board/goal3/": _site_page(g3, 2),
            "/board/goal3/tasks/": _site_page(goal3_tasks.page(build.PAGE, build.STYLE), 3)}


def test_the_tasks_page_builds_and_declares_every_control():
    from qccd.site import build, goal3, goal3_tasks
    p = goal3_tasks.page(build.PAGE, build.STYLE, codes=[{"code": "surface3", "short": "Surface d=3", "title": "t"}])
    assert "<h1>Goal 3: tasks</h1>" in p and "/official/v1" in p and "/api/leaderboard/grant" in p
    assert "purpose: 'tasks'" in p and "python run.py --seed" in p and "qccd task next --repeat" in p
    # every hint key the script writes has its description, and every description a control
    used = set(re.findall(r"'(goal3tasks:[\w-]+)'", goal3_tasks.SCRIPT))
    assert used == set(goal3_tasks.HINTS), (used ^ set(goal3_tasks.HINTS))
    assert all(v["t"] and v["d"] for v in goal3_tasks.HINTS.values())
    assert {"goal3:code", "goal3:archive"} <= set(goal3.HINTS)
    # the labels the contract and the project lead name
    for label in ("Take the next task", "Claim a shard", "Download kit", "Record", "Submit result", "Sign in to take tasks"):
        assert label in p, label
    # the site build puts it beside Goal 3
    src = (REPO / "qccd" / "site" / "build.py").read_text(encoding="utf-8")
    assert '"board/goal3/tasks/index.html", goal3_tasks.page(PAGE, STYLE), 3' in src


# ------------------------------------------------------------------ a stand-in for both servers

class World:
    def __init__(self, pages):
        self.pages, self.signed, self.api_up, self.has_campaign = pages, True, True, True
        self.posts: list = []
        self.claims = 0


def _handler(world: World):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, status, body, ctype="application/json"):
            data = body.encode("utf-8") if isinstance(body, str) else json.dumps(body).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", ctype + "; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(n) or b"{}") if n else {}

        def do_GET(self):
            path = urlparse(self.path).path
            if path in world.pages:
                return self._send(200, world.pages[path], "text/html")
            if path == "/api/me":
                return self._send(200, {"user": {"name": "Ada Lovelace", "id": 3}}) if world.signed else \
                    self._send(401, {"error": "not signed in"})
            if path.startswith("/official/"):
                if not world.api_up:
                    return self._send(502, "<html>Bad Gateway</html>", "text/html")
                rest = unquote(path[len("/official/v1"):])
                if rest == "/campaigns":
                    if not world.has_campaign:
                        return self._send(200, {"campaigns": []})
                    return self._send(200, {"campaigns": [
                        {"id": "goal3-trial@0", "title": "an older trial", "created": "2026-11-20"},
                        {"id": CID, "title": FIX["campaign"]["title"], "created": FIX["campaign"]["created"],
                         "counts": {"finished": 1, "unfinished": 2, "disputed": 1}}]})
                if rest == f"/campaigns/{CID}":
                    return self._send(200, FIX["campaign"])
                if rest.startswith(f"/campaigns/{CID}/cases/"):
                    rec = FIX["records"].get(rest.split("/cases/", 1)[1])
                    return self._send(200, rec) if rec else self._send(404, {"error": "no such case"})
                return self._send(404, {"error": "not found"})
            return self._send(404, {"error": "not found"})

        def do_POST(self):
            path, body = unquote(urlparse(self.path).path), self._body()
            world.posts.append([path, body])
            if path == "/__mock":
                for k, v in body.items():
                    setattr(world, k, v)
                return self._send(200, {"ok": True})
            if path == "/api/leaderboard/grant":
                if not world.signed:
                    return self._send(401, {"error": "not signed in"})
                return self._send(200, {"grant": f"grant-{len(world.posts)}", "user": {"name": "Ada Lovelace"}})
            if not str(body.get("grant", "")).startswith("grant-"):
                return self._send(401, {"error": "a grant or a key is needed"})
            if path == f"/official/v1/campaigns/{CID}/claim":
                world.claims += 1
                cid = body.get("case") or "surface5/grid6x6"
                k = next(c for c in FIX["campaign"]["cases"] if c["id"] == cid)
                return self._send(200, {"case": cid, "seed": 20261201000000 + 10 + world.claims,
                                        "shots": k["target"]["shard_shots"], "kit": k["kit"],
                                        "expires": int(time.time()) + 86400})
            if path == f"/official/v1/campaigns/{CID}/results":
                r = body["result"]
                k = next((c for c in FIX["campaign"]["cases"] if c["id"] == r.get("case")), None)
                ok = k is not None and r.get("stim_sha256") == k["stim_sha256"]
                rec = {"id": "gr_new", "by": "Ada Lovelace", "created_at": int(time.time()), "case": r.get("case"),
                       "seed": r.get("seed"), "shots": r.get("shots"), "errors": r.get("errors"),
                       "state": "accepted" if ok else "rejected"}
                if not ok:
                    rec["reason"] = "its stim_sha256 is not the case's"
                return self._send(200, {"record": rec})
            return self._send(404, {"error": "not found"})
    return H


@pytest.fixture
def world(pages):
    w = World(pages)
    s = ThreadingHTTPServer(("127.0.0.1", 0), _handler(w))
    threading.Thread(target=s.serve_forever, daemon=True).start()
    w.base = f"http://127.0.0.1:{s.server_address[1]}"
    yield w
    s.shutdown()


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
    st = out["steps"][i]
    assert "error" not in st and st.get("ok", True), json.dumps(out)[:4000]
    return json.loads(st["value"]) if isinstance(st.get("value"), str) and st["value"][:1] in "[{" else st.get("value")


ROWS = ("JSON.stringify([].map.call(document.querySelectorAll('#g3t-table tr[data-case]'), function(tr){"
        " return [tr.getAttribute('data-case')].concat([].map.call(tr.children, function(td){ return td.innerText.replace(/\\s+/g, ' ').trim(); })); }))")
#: every control inside the page's own part: declared, with a description an agent can read
DECLARED = ("JSON.stringify([].filter.call(document.querySelectorAll('#g3t button, #g3t input, #g3t select, #g3t textarea, "
            "#g3 button, #g3 input, #g3 select'), function(e){ var k = e.getAttribute('data-hint');"
            " return !k || !(window.QCCD_HINTS || {})[k]; }).map(function(e){ return e.outerHTML.slice(0, 120); }))")


@needs_chrome
def test_the_tasks_page_lists_claims_and_submits(world, tmp_path):
    shots = _shots(tmp_path)
    result = {"schema": "qccd.goal3_result.v1", "campaign": CID, "case": "surface5/grid6x6",
              "stim_sha256": next(c for c in FIX["campaign"]["cases"] if c["id"] == "surface5/grid6x6")["stim_sha256"],
              "seed": 20261201000011, "shots": 100000, "errors": 3,
              "decoder": {"name": "pymatching", "config": {}},
              "versions": {"python": "3.14.0", "stim": "1.15.0"}, "seconds": 41.3, "platform": "test"}
    give = ("(function(text, name){ var inp = document.getElementById('g3t-file'), dt = new DataTransfer();"
            " dt.items.add(new File([text], name, {type: 'application/json'})); inp.files = dt.files;"
            " inp.dispatchEvent(new Event('change')); return 'given'; })")
    steps = [
        {"wait": "document.querySelectorAll('#g3t-table tr[data-case]').length === 3 && !!document.getElementById('g3t-next')",
         "timeout": 30000, "stopOnFail": True},                                                                   # 0
        {"eval": "JSON.stringify({sum: document.getElementById('g3t-sum').innerText, model: document.getElementById('g3t-model').innerText,"
                 " tabs: [].map.call(document.querySelectorAll('#g3t-tabs button'), function(b){ return [b.textContent, b.getAttribute('aria-selected')]; }),"
                 " bar: document.getElementById('g3t-bar').innerText})"},                                        # 1
        {"eval": ROWS},                                                                                           # 2
        # the disputed case's record: every result, with its verdict and why
        {"eval": "document.querySelector('tr[data-case=\"surface3/cyclone2_n9\"] button[data-hint=\"goal3tasks:record\"]').click(); 1"},
        {"wait": "document.querySelectorAll('tr[data-record=\"surface3/cyclone2_n9\"] table tr').length === 4", "timeout": 10000},  # 4
        {"eval": "JSON.stringify([].map.call(document.querySelectorAll('tr[data-record=\"surface3/cyclone2_n9\"] table tr'), function(tr){"
                 " return tr.innerText.replace(/\\s+/g, ' ').trim(); }))"},                                     # 5
        {"eval": "document.querySelector('tr[data-case=\"surface3/c2lr4x4\"] button[data-hint=\"goal3tasks:record\"]').click(); 1"},
        {"wait": "document.querySelectorAll('tr[data-record=\"surface3/c2lr4x4\"] table tr').length === 3", "timeout": 10000},      # 7
        {"eval": "document.querySelector('tr[data-record=\"surface3/c2lr4x4\"]').innerText.replace(/\\s+/g, ' ')"},  # 8
        {"eval": DECLARED},                                                                                       # 9
        # take the next task: a grant, then the claim, then the box with the command and the kit
        {"eval": "document.getElementById('g3t-next').click(); 1"},                                               # 10
        {"wait": "!!document.querySelector('#g3t-claims .g3t-box')", "timeout": 10000, "stopOnFail": True},     # 11
        {"eval": "JSON.stringify({text: document.querySelector('#g3t-claims .g3t-box').innerText,"
                 " kit: document.querySelector('#g3t-claims .g3t-box a[download]').getAttribute('href'),"
                 " tab: document.querySelector('#g3t-tabs button[aria-selected=true]').textContent})"},         # 12
        # back to surface3, its two records still open, for the picture
        {"eval": "document.querySelector('#g3t-tabs button').click(); 1"},                                         # 13
        {"shot": str(shots / "tasks_page.png"), "full": True},                                                    # 14
        # a file that is not a result is never offered for sending
        {"eval": give + "('{\"schema\": \"something else\", \"shots\": 5}', 'bad.json')"},                    # 14
        {"wait": "!document.getElementById('g3t-sub').hidden", "timeout": 5000},                                # 15
        {"eval": "JSON.stringify({text: document.getElementById('g3t-sub').innerText, send: !!document.getElementById('g3t-send')})"},  # 16
        # a real one: checked and shown, then sent with a fresh grant, then its stored record
        {"eval": give + "(" + json.dumps(json.dumps(result)) + ", 'result.json')"},                               # 17
        {"wait": "!!document.getElementById('g3t-send')", "timeout": 5000, "stopOnFail": True},                 # 18
        {"eval": "document.getElementById('g3t-sub').innerText"},                                               # 19
        {"eval": "document.getElementById('g3t-send').click(); 1"},                                              # 20
        {"wait": "/Stored, and accepted/.test(document.getElementById('g3t-sub').innerText)", "timeout": 10000},  # 21
        {"eval": "JSON.stringify({sub: document.getElementById('g3t-sub').innerText,"
                 " claims: document.querySelectorAll('#g3t-claims .g3t-box').length,"
                 " open: !!document.querySelector('tr[data-record=\"surface5/grid6x6\"]')})"},                  # 22
    ]
    out = _drive(tmp_path, {"a": world.base + "/board/goal3/tasks/#surface3"}, steps)
    head = _val(out, 1)
    assert "4 cases, 1 finished, 2 unfinished, 1 disputed; 3 people contributing" in head["sum"], head
    assert head["sum"].startswith("Goal 3, final run: every family at 4 m/s"), head
    assert "goal3-4ms@1" in head["model"] and "4 m/s" in head["model"]
    assert head["tabs"] == [["Surface d=3  1/3", "true"], ["Surface d=5  0/1", "false"]], head
    assert "Take the next task" in head["bar"] and "Submit result" in head["bar"] and "Ada Lovelace" in head["bar"]
    rows = {r[0]: r[1:] for r in _val(out, 2)}
    assert set(rows) == {"surface3/grid4x4", "surface3/c2lr4x4", "surface3/cyclone2_n9"}
    g, c, y = rows["surface3/grid4x4"], rows["surface3/c2lr4x4"], rows["surface3/cyclone2_n9"]
    # the status is a word (and a glyph), not a colour
    assert (g[1], c[1], y[1]) == ("✓ Finished", "◔ Unfinished", "! Disputed"), (g[1], c[1], y[1])
    assert "212 of 200 errors" in g[2] and "500,000 of 2,000,000 shots" in g[2]
    assert g[3].startswith("Ada Lovelace, Alan Turing, Grace Hopper") and "3 people; a case needs 2" in g[3]
    assert "41 of 200 errors" in c[2] and c[3].startswith("Ada Lovelace") and "1 person; a case needs 2" in c[3]
    E = "[⁰¹²³⁴⁵⁶⁷⁸⁹]+"
    assert re.fullmatch(rf"\d\.\d\d×10⁻{E} \(\d\.\d\d×10⁻{E} to \d\.\d\d×10⁻{E}\)", g[4]), g[4]
    # a finished case takes no more shards; the others do
    assert "Download kit" in g[5] and "Claim a shard" not in g[5] and "Record" in g[5]
    assert "Download kit" in c[5] and "Claim a shard" in c[5]
    rec = _val(out, 5)
    assert rec[0].lower().startswith("who when seed shots errors rate per round (95%) verdict why")
    assert sum("Accepted, disagrees" in r for r in rec) == 1 and any("Alan Turing" in r and "disagrees" in r for r in rec)
    assert all("20261201" in r for r in rec[1:])
    rec2 = _val(out, 8)
    assert "Rejected" in rec2 and "stim_sha256 is not the case's" in rec2 and "2 results, 1 accepted" in rec2
    assert _val(out, 9) == [], "controls on the Tasks page that agents cannot recognise"
    claim = _val(out, 12)
    assert "python run.py --seed 20261201000011 --shots 100000 --result result.json" in claim["text"], claim
    assert "Claimed: surface5/grid6x6" in claim["text"] and "24 hours" in claim["text"]
    assert claim["kit"] == "../kits/surface5/grid6x6.zip"       # relative to Goal 3's page, from tasks/
    bad = _val(out, 17)
    assert "not a Goal 3 result" in bad["text"] and not bad["send"], bad
    pre = _val(out, 20)
    for want in (CID, "surface5/grid6x6", "20261201000011", "100,000", "pymatching"):
        assert want in pre, (want, pre)
    done = _val(out, 23)
    assert "Stored, and accepted" in done["sub"] and "Ada Lovelace" in done["sub"] and done["open"], done
    assert done["claims"] == 0                                       # the claim it answered is put away
    # what went over the wire: a grant of purpose "tasks" before every write, sent as {"grant": g, ...}
    posts = [p for p in world.posts if p[0] != "/__mock"]
    assert [p[0] for p in posts] == ["/api/leaderboard/grant", f"/official/v1/campaigns/{CID}/claim",
                                     "/api/leaderboard/grant", f"/official/v1/campaigns/{CID}/results"], posts
    assert posts[0][1] == {"purpose": "tasks"} and posts[2][1] == {"purpose": "tasks"}
    assert set(posts[1][1]) == {"grant"} and posts[1][1]["grant"].startswith("grant-")     # no case: the next task
    assert set(posts[3][1]) == {"grant", "result"} and posts[3][1]["result"] == result


@needs_chrome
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
        {"page": "c", "wait": "/No Goal 3 campaign is open yet/.test(document.getElementById('g3t-note').innerText)", "timeout": 20000},
    ]
    out = _drive(tmp_path, {"a": world.base + "/board/goal3/tasks/"}, steps)
    s = _val(out, 1)
    assert "Sign in to take tasks" in s["bar"] and not s["next"] and not s["file"], s
    # every write button asks for a sign-in; Record stays open to every reader
    assert s["rows"].count("Sign in to take tasks") == 2 and s["rows"].count("Record") == 3, s
    assert _val(out, 2) == []
    down = _val(out, 6)
    assert "The official server did not answer" in down["note"] and down["main"], down
    assert out["steps"][9]["ok"], out["steps"][9]
    # nothing was written while signed out
    assert not [p for p in world.posts if p[0].startswith("/official/")]


@needs_chrome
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
             " camp: document.getElementById('g3-camp').hidden ? null : document.getElementById('g3-camp').innerText, tasks: !document.getElementById('g3-tasks').hidden,"
             " key: !document.getElementById('g3-key-camp').hidden}; })())")
    tip = ("(function(){ var g = [].filter.call(document.querySelectorAll('#g3-panels svg')[0].querySelectorAll('g.pt'), function(g){"
           " return /c2lr4x4/.test(g.getAttribute('aria-label') || ''); })[0]; g.dispatchEvent(new MouseEvent('mouseenter', {clientX: 300, clientY: 300}));"
           " return document.querySelector('.g3-tip').innerText; })()")
    steps = [
        {"wait": "!document.getElementById('g3-tasks').hidden && document.querySelectorAll('#g3-panels svg').length === 2",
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
    ]
    out = _drive(tmp_path, {"a": world.base + "/board/goal3/#goal3_surface3_mem"}, steps)
    m = _val(out, 1)
    # the LER chart: one solid (finished grid4x4), two hollow (c2lr4x4, cyclone2_n9), one ring (cyclone2_n9)
    assert (m["solid"], m["hollow"], m["rings"]) == (1, 2, 1), m
    assert any("grid4x4, Grid, Finished: open its record" == x for x in m["links"]), m["links"]
    assert m["tasks"] and m["key"] and "goal3-4ms@1" not in m["camp"] and "3 cases of this code" in m["camp"]
    assert "Show the archive (one computer, 2026-11)" in m["camp"]
    assert m["heads"][-2:] == ["status", "contributors"] and "status" in m["zheads"] and "contributors" in m["zheads"]
    assert any("grid4x4" in r and "Finished" in r and "Ada Lovelace" in r for r in m["rows"]), m["rows"]
    t = _val(out, 2)
    assert "Unfinished" in t and "Progress: 41 of 200 errors, 100,000 of 2,000,000 shots" in t, t
    assert "Contributors: Ada Lovelace (1 of 2 needed)" in t and "record on the Tasks page" in t, t
    assert _val(out, 3) == []
    a = _val(out, 7)
    # the archive: the reference sweep as it was, every point solid, no campaign columns
    assert a["hollow"] == 0 and a["rings"] == 0 and a["solid"] > 10 and "status" not in a["heads"], a
    assert "Showing the archive" in a["camp"] and not a["key"]
    n = _val(out, 12)
    # no campaign: today's page
    assert not n["tasks"] and not n["key"] and n["camp"] is None and n["hollow"] == 0 and "status" not in n["heads"], n
    assert n["solid"] == a["solid"]
