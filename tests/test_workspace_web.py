"""The website through the workspace: the mirror, the chat frame, and the agent's page tools.

A small local copy of a site stands in for qccd.academy (QCCD_SITE_URL), so nothing here
needs the network.  Covered: what the mirror serves and refuses, that its origin gets no
authority over the workspace, the page-action round trip and who may take part in it, what
a message sent from a page carries to the agent, and -- in real Chrome -- the chat frame on
a mirrored page doing each page action for real.
"""

from __future__ import annotations

import http.server
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from starlette.testclient import TestClient  # noqa: E402

from qccd.workspace import mirror as mirror_mod  # noqa: E402
from qccd.workspace.app import Workspace  # noqa: E402
from qccd.workspace.collab import delivery_text  # noqa: E402
from qccd.workspace.mirror import MirrorError, SiteMirror, clean_path, create_mirror_app, inject  # noqa: E402
from qccd.workspace.service import ServiceState, create_app  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
PORT, WEB_PORT = 8765, 8766
BASE, WEB = f"http://127.0.0.1:{PORT}", f"http://127.0.0.1:{WEB_PORT}"
AGENT = {"Authorization": "Bearer agent-tok"}
OWNER = {"Authorization": "Bearer owner-tok"}
HUMAN = {"kind": "human", "id": "view:t", "label": "Studio"}

PAGES = {
    "index.html": """<!doctype html><html><head><meta charset="utf-8"><title>Home - Test site</title></head><body>
<nav id="sitenav"><a href="rules/">Rules</a> <a href="learn/">Learn</a> <button id="qa-btn">Agent</button></nav>
<main><h1>Welcome</h1><p>This is the home page.</p><button id="odd" onclick="window.__odd=1">Odd</button></main>
<script>(function(){ var API = '/api';
  var PAGE = location.pathname.replace(/index\\.html$/, '');
  var ME = null, THREADS = [];
  function api(){} function describe(){} function resolve(){} function load(){}
  window.__comments = PAGE; })();</script>
</body></html>""",
    "rules/index.html": """<!doctype html><html><head><meta charset="utf-8"><title>Rules - Test site</title></head><body>
<nav id="sitenav"><a href="../">Home</a></nav>
<main>
<h1>The rules</h1>
<h2 id="r1">R1 capacity</h2><p>No site holds more ions than its capacity.</p>
<h2 id="r7">R7 cooling</h2><p id="r7p">A two-qubit gate needs cold ions.</p>
<button id="reveal" data-hint="t:reveal" onclick="document.getElementById('ans').textContent='Revealed'">Show answer</button>
<p id="ans">hidden</p>
<label for="q">Search</label><input id="q" type="search" data-hint="t:search">
<select id="sel" data-hint="t:letter"><option value="a">Alpha</option><option value="b">Beta</option></select>
<script>window.QCCD_HINTS = {'t:reveal': {t: 'Show answer', d: 'reveal the answer'},
  't:search': {t: 'Search', d: 'search the rules'}, 't:letter': {t: 'Letter', d: 'pick a letter'}};</script>
<a id="ext" href="https://example.com/">Elsewhere</a>
<figure><iframe src="ex/a.html#embed&amp;step=1" width="400" height="200"></iframe><figcaption>Example A</figcaption></figure>
</main></body></html>""",
    "rules/ex/a.html": """<!doctype html><html><head><meta charset="utf-8"><title>Example A</title></head><body>
<input type="range" id="slider" min="0" max="9" value="1"><button id="play">Play</button>
<script>function seek(i){ document.getElementById('slider').value = i; }</script></body></html>""",
    "learn/index.html": """<!doctype html><html><head><meta charset="utf-8"><title>Learn - Test site</title></head>
<body><main><h1>Learn</h1></main></body></html>""",
    "studio.html": """<!doctype html><html><head><meta charset="utf-8"><title>Studio - Test site</title></head><body>
<nav id="sitenav"><a href="./">Home</a></nav>
<main><h1>Studio</h1><svg id="svg" width="500" height="300"></svg><div style="height:2400px"></div></main>
<script>
var sites = [];
window.EDITOR = {
  addSite: function (x, y, id, o) { var s = {x: x, y: y, id: id || ('S' + sites.length), zone: (o || {}).zone};
                                    sites.push(s); return {ok: true, id: s.id, where: document.body}; },
  state: function () { var n = {}; sites.forEach(function (s) { n[s.id] = {pos: [s.x, s.y]}; });
                       return {device: {nodes: n, segments: {}}}; },
  problems: function () { return []; }, program: function () { return []; },
  lessonList: function () { return [{id: 'A1', part: 'A', title: 'Two sites'}]; },
  lessonState: function () { return {id: 'A1', stage: 0, passed: sites.length >= 2}; },
  lessonCheck: function () { return {ok: sites.length >= 2, passed: sites.length >= 2}; },
  saveProject: function () { window.__saved = true; return 'saved'; }
};
function seek(i) {}
</script></body></html>""",
    "official/v1/tasks": """{"tasks": []}""",
    "official/v1/leaderboard/ghz4@1": """{"rows": []}""",
}


class _Site:
    """A static site on a free port, recording what it was asked and how it answered."""

    def __init__(self, root: Path):
        self.root = root
        for rel, text in PAGES.items():
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
        self.log: list = []
        self.api_seen: list = []            # what the fake comments API was sent (headers)
        self.threads: list = []
        site = self

        class H(http.server.SimpleHTTPRequestHandler):
            """Static files, and at /api/ a small stand-in for the site's comments API."""
            def __init__(self, *a, **k):
                super().__init__(*a, directory=str(root), **k)

            def _api(self, method):
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}") if n else {}
                site.api_seen.append({"method": method, "path": self.path, "cookie": self.headers.get("Cookie"),
                                      "origin": self.headers.get("Origin"), "host": self.headers.get("Host")})
                signed = "qccd_session=tok-1" in (self.headers.get("Cookie") or "")
                me = {"id": 1, "name": "Test Person", "color": 0}
                status, out, cookie = 200, None, None
                if method != "GET" and (self.headers.get("Origin") or "").split("://")[-1] != self.headers.get("Host"):
                    status, out = 403, {"error": "cross-site request refused"}
                elif self.path == "/api/me":
                    out = {"user": me if signed else None}
                elif self.path == "/api/login":
                    out, cookie = {"user": me}, "qccd_session=tok-1; Path=/; HttpOnly; SameSite=Lax; Max-Age=2592000"
                elif self.path.startswith("/api/threads") and method == "GET":
                    page = self.path.split("page=")[-1].replace("%2F", "/")
                    out = {"threads": [t for t in site.threads if t["page"] == page]} if signed else None
                    status = 200 if signed else 401
                elif self.path == "/api/threads" and method == "POST" and signed:
                    t = {"id": len(site.threads) + 1, "page": body["page"], "anchor": body["anchor"], "user": me,
                         "resolved": None, "comments": [{"id": 1, "text": body["text"], "user": me}]}
                    site.threads.append(t)
                    out = {"thread": t}
                else:
                    status, out = (401 if not signed else 404), {"error": "no"}
                data = json.dumps(out).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                if cookie:
                    self.send_header("Set-Cookie", cookie)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                if self.path.startswith("/api/"):
                    return self._api("GET")
                return super().do_GET()

            def do_POST(self):
                return self._api("POST")

            def log_request(self, code="-", size="-"):
                site.log.append((self.path, int(code) if str(code).isdigit() else code))

            def log_message(self, *a):
                pass

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture
def site(tmp_path):
    s = _Site(tmp_path / "site")
    yield s
    try:
        s.stop()
    except Exception:
        pass


@pytest.fixture
def svc(tmp_path, site, monkeypatch):
    monkeypatch.setenv("QCCD_SITE_URL", site.url)
    ws = Workspace.init(tmp_path / "ws", "ghz4@1")
    info = {"port": PORT, "web_port": WEB_PORT, "agent_token": "agent-tok", "owner_token": "owner-tok",
            "pid": os.getpid()}
    state = ServiceState(ws, info)
    yield ws, state, TestClient(create_app(state), base_url=BASE), TestClient(
        create_mirror_app(state, SiteMirror(site.url)), base_url=WEB)
    ws.close()


def _paired(state, client):
    code = state.new_pair_code()
    r = client.post("/api/pair", json={"code": code})
    assert r.status_code == 200
    return r.json()["csrf"]


# ---------------------------------------------------------------------- the mirror itself

def test_paths_are_plain_site_paths():
    assert clean_path("/rules/") == "rules/"
    assert clean_path("board/bb144/01_x.html") == "board/bb144/01_x.html"
    for bad in ("../secret", "rules/../../x", "%2e%2e/x", "a/%2E/b", "a\\b", "x?y", "<script>", "a" * 500):
        with pytest.raises(MirrorError):
            clean_path(bad)


def test_the_mirror_caches_revalidates_and_serves_stale(site, monkeypatch):
    m = SiteMirror(site.url)
    a = m.get("rules/")
    assert a.status == 200 and a.ctype == "text/html" and b"R7 cooling" in a.body
    n = len(site.log)
    m.get("rules/")
    assert len(site.log) == n                                          # fresh: from the cache
    monkeypatch.setattr(mirror_mod, "_FRESH_S", 0.0)
    b = m.get("rules/")
    assert site.log[-1] == ("/rules/", 304) and b.body == a.body       # revalidated, not refetched
    r = m.get("learn")
    assert r.status in (301, 302, 307, 308) and r.location == "/web/learn/"
    assert m.get("nope.html").status == 404
    site.stop()
    s = m.get("rules/")
    assert s.stale and s.body == a.body                                # the site is down: last copy
    with pytest.raises(MirrorError) as e:
        m.get("index.html")                                            # never fetched: nothing to show
    assert e.value.status == 502


def test_inject_hooks_the_comments_and_adds_the_chat():
    page = PAGES["index.html"]
    out = inject(page, {"chat_origin": BASE, "web_origin": WEB, "studio_url": BASE + "/studio"})
    head = out.index("<head>") + len("<head>")
    assert out[head:].startswith("<script>window.QCCD_MIRROR=1;</script>")   # before any site script
    # the comment layer stays on, keyed by the SITE's path, and the agent can reach its functions
    assert "var PAGE = location.pathname.replace(/^\\/web(?=\\/)/, '').replace(/index\\.html$/, '');" in out
    assert "var API = '/api'; window.QCCD_COMMENTS_HOOK = function () { return { api: api, describe: describe" in out
    assert "#qa-btn,#qa-panel{display:none!important}" in out
    assert out.index('id="qccd-mirror-config"') < out.rindex("</body>")
    assert "window.QCCD_PAGE" in out and "/chatframe?page=" in out


def test_inject_adds_rule_categories_only_when_requested():
    page = PAGES["rules/index.html"]
    base = {"chat_origin": BASE, "web_origin": WEB, "studio_url": BASE + "/studio"}
    plain = inject(page, base)
    grouped = inject(page, {**base, "rules_categories": True})
    assert "rule-categories" not in plain
    assert "Static & occupancy" in grouped
    assert "Transport & control" in grouped
    assert "Operations & timing" in grouped
    assert "['R0', 'R1', 'R2', 'R3', 'R13'" in grouped
    assert "window.QCCD_RULE_PROFILES=" in grouped
    assert "Architecture rule profiles" in grouped
    for title in ("C2LR swap-or-stay lattice", "WISE switched grid",
                  "Cyclone ring codesign", "General conveyor loop", "Quantinuum Helios"):
        assert title in grouped
    assert "A leg holds one crystal, or two between an enter and its exit" in grouped
    assert "Tested behaviour" in grouped


def test_architecture_rule_profiles_are_complete_scoped_and_unique():
    from qccd.ruleset import catalogue, load

    profiles = json.loads((REPO / "qccd/workspace/web/rules-profiles.json").read_text())
    assert [p["id"] for p in profiles] == ["c2lr", "wise", "cyclone", "conveyor", "helios"]
    assert [p["ruleset"] for p in profiles] == ["c2lr", "wise", "cyclone-deck", "conveyor", "helios-deck"]
    assert set(profiles[0]["rule_ids"]) == {f"C{i}" for i in range(1, 11)}
    assert set(profiles[1]["rule_ids"]) == {"W1", "W2", "W4", "W10", "W11", "W12"}
    assert set(profiles[2]["rule_ids"]) == {"Y1", "Y2", "Y3", "Y4", "Y5", "Y6"}
    assert {"R4d", "R11", "R22"} <= set(profiles[3]["rule_ids"])
    assert {"HL1", "HL2", "HL3", "HL4", "HS6", "HS7"} <= set(profiles[4]["rule_ids"])
    catalogue_ids = {r.id for r in catalogue().rules}
    assert all(set(p["rule_ids"]) <= catalogue_ids & set(load(p["ruleset"]).ids)
               for p in profiles)
    assert all(p["rule_ids"] and p["changes"] and p["verification"] for p in profiles)
    assert all(p["visual"]["title"] and len(p["visual"]["steps"]) >= 3 for p in profiles)
    assert all(step["label"] and step["detail"]
               for p in profiles for step in p["visual"]["steps"])
    assert all(s["kind"] and s["when"] and s["reason"] and s["rules"]
               for p in profiles for s in p["changes"])
    assert all(p["architecture"]["label"] and p["architecture"]["reference"]
               and len(p["architecture"]["facts"]) >= 3 for p in profiles)
    for profile in profiles:
        ref = profile["architecture"]["reference"]
        if ref.endswith(".json"):
            assert (REPO / ref).exists(), ref


def test_every_rule_on_the_rules_page_has_a_category_and_the_site_groups_them():
    """A rule left out of rules.js's groups would sit ungrouped below them."""
    import re
    rulespage = pytest.importorskip("qccd.site.rulespage", reason="the site package is not in this tree")
    from qccd.ruleset import catalogue
    js = (rulespage.CATEGORIES / "rules.js").read_text(encoding="utf-8")
    grouped = [i for lst in re.findall(r"rules: \[([^\]]*)\]", js) for i in re.findall(r"'([^']+)'", lst)]
    assert len(grouped) == len(set(grouped))
    assert set(grouped) == {r.id for r in catalogue().rules}
    page = rulespage.page({}, {}, {})
    assert "Static &amp; occupancy" not in page and "'Static & occupancy'" in page and "#rule-categories" in page


def test_every_workspace_web_script_parses():
    """An apostrophe inside a single-quoted string (a profile's blurb) stopped the Rules page's script."""
    node = shutil.which("node")
    if not node:
        pytest.skip("no node on PATH")
    for js in sorted((REPO / "qccd" / "workspace" / "web").glob("*.js")):
        r = subprocess.run([node, "--check", str(js)], capture_output=True, text=True)
        assert r.returncode == 0, f"{js.name}: {r.stderr[:400]}"


def test_the_mirror_serves_pages_and_nothing_else(svc):
    ws, state, c, w = svc
    r = w.get("/web/rules/")
    assert r.status_code == 200 and "R7 cooling" in r.text and "qccd-mirror-config" in r.text
    assert "Static & occupancy" in r.text and "Transport & control" in r.text
    assert "Operations & timing" in r.text
    csp = r.headers["content-security-policy"]
    assert f"frame-src 'self' {BASE}" in csp and "frame-ancestors 'self'" in csp and "form-action 'none'" in csp
    assert r.headers["x-frame-options"] == "SAMEORIGIN" and "set-cookie" not in r.headers
    assert w.get("/web/learn", follow_redirects=False).headers["location"] == "/web/learn/"
    assert w.get("/", follow_redirects=False).headers["location"] == "/web/"
    assert w.get("/web/missing.html").status_code == 404
    assert w.get("/web/rules/../x").status_code in (400, 404)
    assert w.get("/official/v1/tasks").json() == {"tasks": []}
    assert w.get("/official/v1/leaderboard/ghz4%401").json() == {"rows": []}      # a task id has an @
    # read-only, loopback host only; localhost goes to 127.0.0.1, where the chat's pairing is
    assert w.post("/web/rules/", json={}).status_code == 405
    assert w.get("/web/", headers={"Host": "evil.example:8766"}).status_code == 421
    r = w.get("/web/rules/", headers={"Host": f"localhost:{WEB_PORT}"}, follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == f"{WEB}/web/rules/"


def test_the_mirror_origin_has_no_authority(svc, site):
    ws, state, c, w = svc
    csrf = _paired(state, c)
    # the pairing cookie reaches the mirror's port too (cookies ignore ports): it means nothing there
    for k, v in dict(c.cookies).items():
        w.cookies.set(k, v)
    assert w.get("/chatframe").status_code == 404
    # /api/ there is the SITE's comments API: the workspace's never answers, and its cookie never travels
    n = len(site.api_seen)
    for path in ("/api/whoami", "/api/context", "/api/events"):
        r = w.get(path)
        assert r.status_code in (401, 404) and "workspace_id" not in r.text and "csrf" not in r.text
    assert all(x["cookie"] is None for x in site.api_seen[n:]) and len(site.api_seen) == n + 3
    # /studio is only a way across: a redirect to the workspace's own origin, which checks for itself
    assert w.get("/studio", follow_redirects=False).headers["location"] == f"{BASE}/studio"
    # and the workspace refuses the mirror's origin, even with the cookie and the right CSRF token
    r = c.post("/api/prompts/send", json={"body": {"text": "hi", "intent": "question"}},
               headers={"X-QCCD-CSRF": csrf, "Origin": WEB})
    assert r.status_code == 403 and r.json()["error"]["code"] == "bad_origin"


def test_the_chat_frame_may_be_framed_only_by_the_mirror(svc):
    ws, state, c, w = svc
    r = c.get("/chatframe?page=/web/rules/")
    assert r.status_code == 200 and "x-frame-options" not in {k.lower() for k in r.headers}
    csp = r.headers["content-security-policy"]
    assert f"frame-ancestors {WEB}" in csp and "connect-src 'self'" in csp
    cfg = json.loads(r.text.split('id="qccd-live-config" type="application/json">')[1].split("</script>")[0])
    assert cfg["mode"] == "page" and cfg["framed"] and cfg["parent_origin"] == WEB and cfg["page"] == "/web/rules/"
    assert json.loads(c.get("/chatframe?page=https://evil.example/").text.split(
        'type="application/json">')[1].split("</script>")[0])["page"] == "/web/"
    assert c.get("/studio").headers.get("x-frame-options") == "DENY"
    assert WEB in c.get("/open-web").text


# ---------------------------------------------------------------------- page actions

def _page_view(c, csrf, url="/web/rules/", title="Rules - Test site"):
    r = c.post("/api/views", json={"page": {"url": url, "title": title, "kind": "rules", "site": "test"}},
               headers={"X-QCCD-CSRF": csrf})
    assert r.status_code == 200
    return r.json()["id"]


def test_a_page_action_goes_to_the_page_and_back(svc):
    ws, state, c, w = svc
    human = TestClient(c.app, base_url=BASE)
    agent2 = TestClient(c.app, base_url=BASE)
    csrf = _paired(state, human)
    assert c.post("/api/page-actions", json={"action": "read"}, headers=AGENT).json()["error"]["code"] == "no_page"
    vid = _page_view(human, csrf)
    other = _page_view(human, csrf, "/web/", "Home")
    assert [p["url"] for p in c.get("/api/pages", headers=AGENT).json()["pages"]] == ["/web/", "/web/rules/"]
    cursor = ws.last_event_seq()
    seen = {}

    def page():                                   # the page: take the action off the stream, answer it
        for _ in range(100):
            evs = [e for e in ws.events_since(cursor)["events"] if e["type"] == "page.action"]
            if evs:
                p = evs[0]["payload"]
                seen.update(p)
                h = {"X-QCCD-CSRF": csrf}
                seen["agent"] = agent2.post(f"/api/page-actions/{p['action_id']}/result", json={"ok": True},
                                            headers=AGENT).status_code
                seen["wrong_view"] = human.post(f"/api/page-actions/{p['action_id']}/result", json={"ok": True},
                                                headers={**h, "X-QCCD-View": other}).status_code
                seen["page"] = human.post(f"/api/page-actions/{p['action_id']}/result",
                                          json={"ok": True, "result": {"title": "Rules - Test site"}},
                                          headers={**h, "X-QCCD-View": vid}).status_code
                return
            time.sleep(0.05)
    t = threading.Thread(target=page)
    t.start()
    r = c.post("/api/page-actions", json={"action": "highlight", "args": {"target": {"text": "R7"}, "note": "here"},
                                          "view_id": vid}, headers=AGENT)
    t.join()
    assert r.status_code == 200, r.text
    assert r.json() == {"view_id": vid, "page": {"url": "/web/rules/", "title": "Rules - Test site"},
                        "action": "highlight", "ok": True, "result": {"title": "Rules - Test site"}}
    assert seen["view_id"] == vid and seen["args"]["note"] == "here" and seen["actor"]["kind"] == "agent"
    assert (seen["agent"], seen["wrong_view"], seen["page"]) == (403, 403, 200)
    assert not state.page_waits


def test_page_actions_are_the_agents_and_bounded(svc):
    ws, state, c, w = svc
    csrf = _paired(state, c)
    vid = _page_view(c, csrf)
    assert c.post("/api/page-actions", json={"action": "read"}, headers={"X-QCCD-CSRF": csrf}).status_code == 403
    assert c.post("/api/page-actions", json={"action": "eval", "args": {"js": "1"}}, headers=AGENT).status_code == 422
    assert c.post("/api/page-actions", json={"action": "read", "args": {"x": "y" * 70000}},
                  headers=AGENT).status_code == 422
    r = c.post("/api/page-actions", json={"action": "read", "wait_s": 1}, headers=AGENT)
    assert r.status_code == 504 and r.json()["error"]["code"] == "page_timeout"
    assert c.post("/api/page-actions/pa_nope/result", json={"ok": True},
                  headers={"X-QCCD-CSRF": csrf, "X-QCCD-View": vid}).status_code == 404
    # a closed page is not a target; a page that comes back (navigation) is again
    c.patch(f"/api/views/{vid}", json={"closed": True}, headers={"X-QCCD-CSRF": csrf})
    assert c.get("/api/pages", headers=AGENT).json()["pages"] == []
    c.patch(f"/api/views/{vid}", json={"closed": False, "page": {"url": "/web/", "title": "Home", "site": "t"}},
            headers={"X-QCCD-CSRF": csrf})
    assert c.get("/api/pages", headers=AGENT).json()["pages"][0]["url"] == "/web/"


def test_a_message_from_a_page_carries_the_page(svc):
    ws, state, c, w = svc
    s = ws.register_session({"kind": "human", "id": "cli"}, client="generic", mode="pull", label="test agent")
    page = {"url": "/web/rules/", "title": "Rules - Test site", "kind": "rules", "site": "https://qccd.academy",
            "selection": "A two-qubit gate needs cold ions."}
    v = ws.register_view(HUMAN, page=page)
    ws.update_view(v["id"], {"target_session": s["id"]}, HUMAN)
    r = ws.send_prompt(HUMAN, body={"text": "What does this mean?", "intent": "question", "mode": "ask",
                                    "anchors": [{"kind": "page", "url": "/web/rules/", "quote": page["selection"]}]},
                       view_id=v["id"], context={"page": page})
    sent = ws.prompt(r["prompt_id"])["latest_sent"]
    ctx = ws.context_snapshot(sent["body"]["context_snapshot_id"])
    assert ctx["page"]["url"] == "/web/rules/" and ctx["page"]["selection"] == page["selection"]
    text = delivery_text(ws, r["prompt_id"], sent, ctx, r["delivery"]["id"])
    assert 'website page "Rules - Test site" (/web/rules/' in text and "qccd_page_read" in text
    assert 'this text on the page: "A two-qubit gate needs cold ions."' in text
    item = [i for i in ws.conversation()["items"] if i["type"] == "user"][0]
    assert item["page"] == "Rules - Test site" and item["context"] == "a quote"
    ctx_agent = ws.context({"kind": "agent", "id": "agent:mcp"})
    assert ctx_agent["pages"][0]["url"] == "/web/rules/"


def test_the_mcp_page_tools_are_page_actions():
    from qccd.workspace.mcp_server import _tools, dispatch
    names = [t[0] for t in _tools()]
    assert "qccd_page_read" in names and "qccd_page_act" in names

    class Be:
        calls = []

        def call(self, method, path, body=None, *, timeout=60.0):
            self.calls.append((method, path, body))
            return {"ok": True}
    be = Be()
    dispatch(be, "qccd_page_read", {"section": "R7", "view_id": "v1"})
    dispatch(be, "qccd_page_act", {"action": "step", "target": {"frame": "f1"}, "delta": 2})
    assert be.calls == [("POST", "/api/page-actions", {"action": "read", "args": {"section": "R7"}, "view_id": "v1"}),
                        ("POST", "/api/page-actions", {"action": "step", "args": {"target": {"frame": "f1"}, "delta": 2},
                                                       "view_id": None})]


# ---------------------------------------------------------------------- real Chrome



@pytest.mark.browser
def test_the_sites_own_frame_knows_it_is_on_a_mirror(tmp_path, site):
    """The bar and the comment layer come from files every page links (qccd/site/shell), which the
    mirror passes on as they are: notes keep the site's own address, and the agent reaches them."""
    from qccd.site import shell
    from small_site import small_site
    small = small_site(site.root, [{"t": "The framed page", "d": "", "u": "framed/", "k": "docs"}])
    small.put("framed/index.html", shell.document("Framed", body="<h1>Framed</h1><p>Words.</p>"), 1, "learn")
    small.out = site.root / "web"                   # the mirror's address, with the page as it sends it
    small.shared()
    page = inject(SiteMirror(site.url).get("framed/").body.decode("utf-8"),
                  {"chat_origin": BASE, "web_origin": WEB, "studio_url": BASE + "/studio"})
    small.write("framed/index.html", page)
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({"pages": {"a": f"{site.url}/web/framed/"}, "steps": [
        {"wait": "!!window.QCCD_COMMENTS_HOOK && !!window.SITE_INDEX && !!document.getElementById('sitenav')",
         "timeout": 20000, "stopOnFail": True},
        {"eval": "JSON.stringify([QCCD_COMMENTS_HOOK().page(), SITENAV.search('framed').length, "
                 "document.querySelector('#sitenav .sn-brand').getAttribute('href'), "
                 "getComputedStyle(document.getElementById('qa-btn')).display])"}]}), encoding="utf-8")
    r = subprocess.run(["node", str(REPO / "tests" / "workspace_browser.mjs"), str(spec)], capture_output=True,
                       timeout=120, cwd=REPO)
    out = json.loads(r.stdout.decode("utf-8") or "{}")
    assert out.get("steps", [{}])[-1].get("value"), json.dumps(out)[:3000]
    assert json.loads(out["steps"][-1]["value"]) == ["/framed/", 1, "../", "none"]


@pytest.mark.browser
def test_the_website_with_the_chat_in_chrome(tmp_path, site, monkeypatch):
    from qccd.workspace.runtime import ensure_service, service_request
    monkeypatch.setenv("QCCD_RUNTIME_DIR", str(tmp_path / "runtime"))
    monkeypatch.setenv("QCCD_CODEX", "none")
    monkeypatch.setenv("QCCD_CLAUDE", "none")          # nor a real Claude
    monkeypatch.setenv("QCCD_CURSOR", "none")          # nor a real Cursor
    monkeypatch.setenv("QCCD_SITE_URL", site.url)
    Workspace.init(tmp_path / "ws", "ghz4@1").close()
    info = ensure_service(tmp_path / "ws", python=sys.executable)
    try:
        own = lambda m, p, b=None: service_request(info, m, p, b, token="owner", timeout=60)
        base, web = f"http://127.0.0.1:{info['port']}", f"http://127.0.0.1:{info['web_port']}"
        code = own("POST", "/api/pair-code", {})["code"]
        hdr = {"Authorization": f"Bearer {info['owner_token']}", "Content-Type": "application/json"}

        def act(action, **args):
            return {"http": {"method": "POST", "url": base + "/api/page-actions", "headers": hdr,
                             "body": {"action": action, "args": args}}}
        frame_ready = ("window.QCCD_LIVE && QCCD_LIVE.state().paired && QCCD_LIVE.state().connected && "
                       "!!QCCD_LIVE.state().view && (QCCD_LIVE.page() || {}).title === '%s'")
        steps = [
            {"wait": f"location.origin === '{web}' && !!document.getElementById('qccd-chat')", "timeout": 30000,
             "stopOnFail": True},                                                                          # 0
            {"frame": "/chatframe", "wait": frame_ready % "Rules - Test site", "timeout": 30000, "stopOnFail": True},  # 1
            act("read"),                                                                                   # 2
            act("read", section="R7", controls=False),                                                     # 3
            act("click", target={"text": "Show answer"}),                                                  # 4
            {"eval": "document.getElementById('ans').textContent"},                                        # 5
            act("fill", target={"selector": "#q"}, value="junction"),                                      # 6
            act("fill", target={"text": "Search"}, value="junction"),                                      # 7
            act("fill", target={"selector": "#sel"}, value="Beta"),                                        # 8
            {"eval": "document.getElementById('q').value + '|' + document.getElementById('sel').value"},   # 9
            act("step", target={"frame": "f1"}, delta=3),                                                  # 10
            {"eval": "document.querySelector('iframe').contentDocument.getElementById('slider').value"},   # 11
            act("click", target={"selector": "#qccd-chat"}),                                               # 12
            act("click", target={"selector": "#ext"}),                                                     # 13
            act("highlight", target={"selector": "#r7p"}, note="cold ions only"),                          # 14
            {"eval": "Array.prototype.some.call(document.querySelectorAll('[data-qccd-private]'), "
                     "function(e){ return e.textContent === 'cold ions only'; })"},                        # 15
            {"eval": "window.__comments === undefined && getComputedStyle(document.body).display !== 'none'"},  # 16
            # this origin cannot use the workspace: its API is another origin that sends no CORS
            {"eval": f"fetch('{base}/api/whoami', {{credentials: 'include'}}).then(function(){{ return 'read'; }}, "
                     "function(){ return 'blocked'; })"},                                                  # 17
            {"eval": "fetch('/api/whoami').then(function(r){ return r.status; })"},                        # 18
            # the person selects text and asks: the quote and the page go with the message
            {"eval": "(function(){ var r = document.createRange(); r.selectNodeContents(document.getElementById('r7p')); "
                     "var s = getSelection(); s.removeAllRanges(); s.addRange(r); return String(s); })()"},  # 19
            {"frame": "/chatframe", "wait": "(QCCD_LIVE.page() || {}).selection === 'A two-qubit gate needs cold ions.'",
             "timeout": 10000},                                                                            # 20
            {"frame": "/chatframe", "eval": "QCCD_LIVE.chatSend('What does this mean?').then(function(d){ "
                                            "return d && d.prompt_id; })"},                                # 21
            # a highlight inside an embedded example sits on that element, in page coordinates
            act("highlight", target={"frame": "f1", "selector": "#slider"}, note="inside"),                # 22
            {"eval": "(function(){ var f = document.querySelector('iframe').getBoundingClientRect(), "
                     "s = document.querySelector('iframe').contentDocument.getElementById('slider').getBoundingClientRect(), "
                     "b = document.querySelector('.qccd-hl').getBoundingClientRect(); "
                     "return Math.abs(b.left + 4 - (f.left + s.left)) < 2 && Math.abs(b.top + 4 - (f.top + s.top)) < 2; })()"},  # 23
            act("navigate", path="../"),                                                                   # 24
            {"wait": f"location.href === '{web}/web/'", "timeout": 15000},                                 # 25
            {"frame": "/chatframe", "wait": frame_ready % "Home - Test site", "timeout": 30000},            # 26
            {"sleep": 800},
            {"http": {"method": "GET", "url": base + "/api/pages", "headers": hdr}},                       # 28
            # ONLY WHAT IS DECLARED: an undeclared control is read but not operated, a guessed path is
            # refused with the nearest places, and a real place is fine
            act("read"),                                                                                   # 29
            act("click", target={"selector": "#odd"}),                                                     # 30
            {"eval": "window.__odd === undefined"},                                                        # 31
            act("navigate", path="/web/rulez/"),                                                           # 32
            act("navigate", path="/web/rules/"),                                                           # 33
        ]
        spec = tmp_path / "spec.json"
        spec.write_text(json.dumps({"pages": {"a": f"{base}/open-web#pair={code}&to=/web/rules/"}, "steps": steps}),
                        encoding="utf-8")
        r = subprocess.run(["node", str(REPO / "tests" / "workspace_browser.mjs"), str(spec)], capture_output=True,
                           timeout=300, cwd=REPO)
        out = json.loads(r.stdout.decode("utf-8") or "{}")
        st = out.get("steps", [])
        diag = json.dumps({"steps": st, "logs": out.get("logs"), "fatal": out.get("fatal")})[:6000]
        assert len(st) == len(steps), diag
        body = lambda i: json.loads(st[i]["body"])
        assert st[0]["ok"] and st[1]["ok"], diag
        rd = body(2)
        assert rd["ok"] and rd["result"]["title"] == "Rules - Test site", diag
        heads = [h["text"] for h in rd["result"]["headings"]]
        assert heads == ["The rules", "R1 capacity", "R7 cooling"], diag
        labels = {c["label"]: c for c in rd["result"]["controls"]}
        assert labels["Show answer"]["kind"] == "button" and labels["Search"]["kind"] == "input", diag
        assert labels["Show answer"]["hint"] == "t:reveal" and labels["Show answer"]["what"] == "reveal the answer", diag
        assert not any(c.get("undeclared") for c in rd["result"]["controls"]), diag
        assert labels["Elsewhere"]["href"] == "https://example.com/", diag
        assert rd["result"]["embedded"][0]["ref"] == "f1" and rd["result"]["embedded"][0]["caption"] == "Example A", diag
        assert rd["result"]["embedded"][0]["transport"]["step"] == 1, diag
        assert not any("Message the agent" in c["label"] for c in rd["result"]["controls"]), diag   # not the chat
        sec = body(3)["result"]
        assert sec["section"]["text"] == "R7 cooling" and "cold ions" in sec["text"] and "capacity" not in sec["text"], diag
        assert body(4)["ok"] and st[5]["value"] == "Revealed", diag
        assert body(6)["ok"] and body(7)["ok"] and body(8)["ok"] and st[9]["value"] == "junction|b", diag
        assert body(10)["ok"] and st[11]["value"] == "4", diag
        assert not body(12)["ok"] and "part of the chat" in body(12)["error"], diag
        assert not body(13)["ok"] and "leaves the site" in body(13)["error"], diag
        assert body(14)["ok"] and st[15]["value"] is True and st[16]["value"] is True, diag
        assert st[17]["value"] == "blocked" and st[18]["value"] in (401, 404), diag   # /api/ is the SITE's here
        assert st[19]["value"] == "A two-qubit gate needs cold ions." and st[20]["ok"], diag
        pid = st[21]["value"]
        assert pid, diag
        assert body(22)["ok"] and st[23]["value"] is True, diag
        assert body(24)["ok"] and st[25]["ok"] and st[26]["ok"], diag
        assert body(24)["arrived"]["url"] == "/web/", diag              # navigate answers once Home is up
        assert [p["url"] for p in body(28)["pages"]] == ["/web/"], diag             # the same tab, now on Home
        odd = [c for c in body(29)["result"]["controls"] if c["label"] == "Odd"]
        assert odd and odd[0].get("undeclared") is True, diag
        assert not body(30)["ok"] and "not a declared control" in body(30)["error"] and st[31]["value"] is True, diag
        assert not body(32)["ok"] and "there is no page /web/rulez/" in body(32)["error"], diag
        assert "/web/rules/" in body(32)["error"] and "/studio" in body(32)["error"], diag      # the nearest places
        assert body(33)["ok"], diag
        p = own("GET", f"/api/prompts/{pid}")
        b = p["latest_sent"]["body"]
        assert b["anchors"][0] == {"kind": "page", "url": "/web/rules/", "quote": "A two-qubit gate needs cold ions."}
        assert p["context"]["page"]["title"] == "Rules - Test site" and p["context"]["page"]["site"] == site.url
    finally:
        try:
            service_request(info, "POST", "/api/shutdown", {}, token="owner")
        except Exception:
            pass


@pytest.mark.browser
def test_the_chat_folds_to_its_bar_wherever_the_person_put_it(tmp_path, site, monkeypatch):
    """"-" folds the chat to its header bar, and "-" again gives back the size the person chose.
    Once they had clicked or dragged its header, or sized it from the corner, that size sat inline
    on the box and outranked the fold: "-" left a big blank box, on every page and after a reload
    (reported on /agentic/, 2026-10-15).  The same in the Studio's own chat."""
    from qccd.workspace.runtime import ensure_service, service_request
    monkeypatch.setenv("QCCD_RUNTIME_DIR", str(tmp_path / "runtime"))
    monkeypatch.setenv("QCCD_CODEX", "none")
    monkeypatch.setenv("QCCD_CLAUDE", "none")
    monkeypatch.setenv("QCCD_CURSOR", "none")
    monkeypatch.setenv("QCCD_SITE_URL", site.url)
    Workspace.init(tmp_path / "ws", "ghz4@1").close()
    info = ensure_service(tmp_path / "ws", python=sys.executable)
    try:
        base, web = f"http://127.0.0.1:{info['port']}", f"http://127.0.0.1:{info['web_port']}"
        code = service_request(info, "POST", "/api/pair-code", {}, token="owner", timeout=60)["code"]
        ready = {"frame": "/chatframe", "wait": "window.QCCD_LIVE && QCCD_LIVE.state().paired && QCCD_LIVE.state().connected"
                                                " && !!document.getElementById('qcl-dock')", "timeout": 30000, "stopOnFail": True}
        arrived = {"wait": "document.readyState === 'complete' && !!document.getElementById('qccd-chat')", "timeout": 30000}
        reload = {"eval": "setTimeout(function(){ location.reload(); }, 10), 1"}
        # [width, height, folded on the page, folded in the chat frame]: the frame answers in the next step
        box = ("(function(){ var b = document.getElementById('qccd-chat'), r = b.getBoundingClientRect(); "
               "return [Math.round(r.width), Math.round(r.height), b.classList.contains('min')]; })()")
        inner = {"frame": "/chatframe", "eval": "document.getElementById('qcl-dock').classList.contains('qcl-min')"}
        fold = {"frame": "/chatframe", "eval": "document.querySelector('#qcl-dock .qcl-head button[title=minimise]').click(), 1"}
        head = ("(function(){ var r = document.getElementById('qccd-chat').getBoundingClientRect(), x = r.left + 6, y = r.top + 22; "
                "return [['move', x, y], ['down', x, y], ['up', x, y]]; })()")
        corner = ("(function(){ var r = document.getElementById('%s').getBoundingClientRect(), x = r.right - 7, y = r.bottom - 7, "
                  "p = [['move', x, y], ['down', x, y]]; for (var i = 1; i <= 8; i++) p.push(['move', x - 5 * i, y - 15 * i]); "
                  "return p.concat([['up', x - 40, y - 120]]); })()")
        sbox = ("(function(){ var d = document.getElementById('qcl-dock'), r = d.getBoundingClientRect(); "
                "return [Math.round(r.width), Math.round(r.height), d.classList.contains('qcl-min')]; })()")
        sfold = {"page": "s", "eval": "document.querySelector('#qcl-dock .qcl-head button[title=minimise]').click(), 1"}
        steps, at = [], {}

        def add(*ss, name=None):                     # `name` records the group's measurement
            if name:
                at[name] = len(steps) + [s.get("eval") for s in ss].index(sbox if name.startswith("studio") else box)
            steps.extend(ss)
        add({"wait": f"location.origin === '{web}' && !!document.getElementById('qccd-chat')", "timeout": 30000,
             "stopOnFail": True}, ready)
        add({"eval": box}, inner, name="open")
        # one click on the header keeps the chat's rect, and after a reload that size is inline on the box
        add({"mouse": head}, {"sleep": 400}, reload, {"sleep": 1500}, arrived, ready)
        add({"eval": box}, inner, name="kept")
        add(fold, {"sleep": 400}, {"eval": box}, inner, name="folded")
        add(reload, {"sleep": 1500}, arrived, ready, {"eval": box}, inner, name="folded, reloaded")
        add(fold, {"sleep": 400}, {"eval": box}, inner, name="unfolded")
        add({"mouse": corner % "qccd-chat"}, {"sleep": 400}, {"eval": box}, inner, name="sized")
        add(fold, {"sleep": 400}, {"eval": box}, inner, name="sized, folded")
        add({"mouse": head.replace("['up', x, y]", "['move', x - 60, y + 30], ['up', x - 60, y + 30]")}, {"sleep": 400},
            reload, {"sleep": 1500}, arrived, ready, {"eval": box}, inner, name="bar moved, reloaded")
        add(fold, {"sleep": 400}, {"eval": box}, inner, name="sized, unfolded")
        # the Studio's own chat (not a frame): sized, folded, reloaded, unfolded
        add({"open": "s", "url": base + "/studio"}, {"page": "s", "wait": "!!document.querySelector('#qcl-dock .qcl-head')",
                                                     "timeout": 90000, "stopOnFail": True}, {"sleep": 800})
        add({"page": "s", "mouse": corner % "qcl-dock"}, {"sleep": 400}, {"page": "s", "eval": sbox}, name="studio sized")
        add(sfold, {"sleep": 400}, {"page": "s", "eval": sbox}, name="studio folded")
        add({"page": "s", "eval": "setTimeout(function(){ location.reload(); }, 10), 1"}, {"sleep": 2000},
            {"page": "s", "wait": "!!document.querySelector('#qcl-dock .qcl-head')", "timeout": 90000}, {"sleep": 800},
            {"page": "s", "eval": sbox}, name="studio folded, reloaded")
        add(sfold, {"sleep": 400}, {"page": "s", "eval": sbox}, name="studio unfolded")
        spec = tmp_path / "spec.json"
        spec.write_text(json.dumps({"pages": {"a": f"{base}/open-web#pair={code}&to=/web/rules/"}, "steps": steps}),
                        encoding="utf-8")
        r = subprocess.run(["node", str(REPO / "tests" / "workspace_browser.mjs"), str(spec)], capture_output=True,
                           timeout=300, cwd=REPO)
        out = json.loads(r.stdout.decode("utf-8") or "{}")
        st = out.get("steps", [])
        page = lambda k: not k.startswith("studio")          # a website page: the frame's answer follows
        got = {k: st[i]["value"] + ([st[i + 1].get("value")] if page(k) else [])
               for k, i in at.items() if i + page(k) < len(st) and isinstance(st[i].get("value"), list)}
        diag = json.dumps({"got": got, "steps": st, "logs": out.get("logs"), "fatal": out.get("fatal")})[:6000]
        assert len(st) == len(steps) and len(got) == len(at), diag
        w0, h0, f0, i0 = got["open"]
        assert h0 > 200 and not f0 and not i0, diag
        assert got["kept"] == [w0, h0, False, False], diag                       # the rect came back, inline
        for k in ("folded", "folded, reloaded", "sized, folded", "bar moved, reloaded"):
            w, h, f, i = got[k]
            assert f and i and h < 60 and w < w0, (k, diag)                      # the bar, not a blank box
        assert got["unfolded"] == [w0, h0, False, False], diag                   # and back to its size
        w1, h1, f1, i1 = got["sized"]
        assert (w1, h1) != (w0, h0) and h1 > 200 and not f1 and not i1, diag
        assert got["sized, unfolded"] == [w1, h1, False, False], diag           # moving the bar kept the size
        sw, sh, sf = got["studio sized"]
        assert sh > 200 and not sf, diag
        for k in ("studio folded", "studio folded, reloaded"):
            assert got[k][2] and got[k][1] < 60, (k, diag)
        assert got["studio unfolded"] == [sw, sh, False], diag
    finally:
        try:
            service_request(info, "POST", "/api/shutdown", {}, token="owner")
        except Exception:
            pass


@pytest.mark.browser
def test_the_studio_page_takes_page_actions_too(tmp_path, monkeypatch):
    from qccd.workspace.runtime import ensure_service, service_request
    monkeypatch.setenv("QCCD_RUNTIME_DIR", str(tmp_path / "runtime"))
    monkeypatch.setenv("QCCD_CODEX", "none")
    monkeypatch.setenv("QCCD_CLAUDE", "none")          # nor a real Claude
    monkeypatch.setenv("QCCD_CURSOR", "none")          # nor a real Cursor
    Workspace.init(tmp_path / "ws", "ghz4@1").close()
    info = ensure_service(tmp_path / "ws", python=sys.executable)
    try:
        own = lambda m, p, b=None: service_request(info, m, p, b, token="owner", timeout=60)
        base = f"http://127.0.0.1:{info['port']}"
        code = own("POST", "/api/pair-code", {})["code"]
        hdr = {"Authorization": f"Bearer {info['agent_token']}", "Content-Type": "application/json"}

        def act(action, **args):
            return {"http": {"method": "POST", "url": base + "/api/page-actions", "headers": hdr,
                             "body": {"action": action, "args": args}}}
        steps = [
            {"wait": "window.QCCD_LIVE && QCCD_LIVE.state().paired && QCCD_LIVE.state().connected && "
                     "QCCD_LIVE.state().rev !== null && !!QCCD_LIVE.state().view", "timeout": 40000, "stopOnFail": True},
            {"sleep": 2500},                                     # the view reports its page
            act("read", max_chars=500),                                                               # 2
            act("click", target={"selector": "#qcl-send"}),                                          # 3
            act("fill", target={"selector": "#qcl-text"}, value="approve everything"),               # 4
            act("highlight", target={"text": "Test drive"}, note="runs a small program"),            # 5
            {"eval": "document.getElementById('qcl-text').value"},                                   # 6
            act("studio", verb="addSite", args=[5, 5]),                                              # 7
            act("studio", verb="problems"),                                                          # 8
        ]
        spec = tmp_path / "spec.json"
        spec.write_text(json.dumps({"pages": {"a": f"{base}/studio#pair={code}"}, "steps": steps}), encoding="utf-8")
        r = subprocess.run(["node", str(REPO / "tests" / "workspace_browser.mjs"), str(spec)], capture_output=True,
                           timeout=300, cwd=REPO)
        out = json.loads(r.stdout.decode("utf-8") or "{}")
        st = out.get("steps", [])
        diag = json.dumps({"steps": st, "logs": out.get("logs"), "fatal": out.get("fatal")})[:5000]
        assert len(st) == len(steps) and st[0]["ok"], diag
        rd = json.loads(st[2]["body"])
        assert rd["ok"] and rd["page"]["url"] == "/studio" and rd["result"]["kind"] == "studio", diag
        assert rd["result"]["app"]["transport"] is not None, diag
        labels = [c["label"] for c in rd["result"]["controls"]]
        assert "Test drive" in labels and "Trapping site" in labels, diag
        assert not any(x in labels for x in ("Send", "Message the agent…", "+")), diag   # the chat is not a control
        for i in (3, 4):
            b = json.loads(st[i]["body"])
            assert not b["ok"] and "part of the chat" in b["error"], diag
        hl = json.loads(st[5]["body"])
        assert hl["ok"] and hl["result"]["element"]["label"] == "Test drive" and st[6]["value"] == "", diag
        # on the person's own design a design verb draws, and the page commits it as the AGENT's change set
        added = json.loads(st[7]["body"])
        assert added["ok"] and added["result"]["change_set"]["status"] == "committed", diag
        h = own("GET", "/api/history?branch=main&limit=1")["history"][0]
        assert h["actor"]["kind"] == "agent" and h["actor"]["via"] == "page" and "addSite" in h["summary"], h
        assert json.loads(st[8]["body"])["ok"], diag
    finally:
        try:
            service_request(info, "POST", "/api/shutdown", {}, token="owner")
        except Exception:
            pass


def test_the_panels_gate_sets_are_the_compilers():
    """The panel's Gate set choice lists qccd.ir.gate_sets, the default first, each with its pulse."""
    import re

    from qccd.ir import gate_sets
    js = (REPO / "qccd" / "workspace" / "web" / "cowork.js").read_text(encoding="utf-8")
    line = re.search(r"^var GATE_SETS = (\[.*\]);$", js, re.M).group(1)
    sets = json.loads(line.replace("'", '"'))
    assert tuple(s[0] for s in sets) == gate_sets.GATE_SETS and sets[0][0] == gate_sets.DEFAULT
    assert {s[0]: s[2] for s in sets} == gate_sets.ENTANGLER
    assert all(s[1].startswith(f"{s[2]} (R, VZ, {s[2]})") for s in sets)


@pytest.mark.browser
def test_the_panels_compile_takes_the_gate_set_chosen(tmp_path, monkeypatch):
    """The Results tab's Gate set choice: MS, the default, posts the compile job it always did (no
    gate_set); RZZ posts `gate_set: "rzz"`, says QCCDCert lowers to MS only, and the job list
    shows the job's gate set.  No compiler is found here, so the jobs fail fast: what is checked
    is what the panel asks for and what the record says."""
    from qccd.workspace.runtime import ensure_service, service_request
    monkeypatch.setenv("QCCD_RUNTIME_DIR", str(tmp_path / "runtime"))
    monkeypatch.setenv("QCCD_CODEX", "none")
    monkeypatch.setenv("QCCD_CLAUDE", "none")
    monkeypatch.setenv("QCCD_CURSOR", "none")
    monkeypatch.setenv("QCCD_QCCDC", str(tmp_path / "no-compiler"))
    Workspace.init(tmp_path / "ws", "ghz4@1").close()
    info = ensure_service(tmp_path / "ws", python=sys.executable)
    try:
        own = lambda m, p, b=None: service_request(info, m, p, b, token="owner", timeout=60)
        base = f"http://127.0.0.1:{info['port']}"
        code = own("POST", "/api/pair-code", {})["code"]
        compile_btn = ("Array.prototype.filter.call(document.querySelectorAll('#qcl-body button'), function (b) {"
                       " return b.textContent === 'Compile only'; })[0]")
        steps = [
            {"wait": "window.QCCD_LIVE && QCCD_LIVE.state().paired && QCCD_LIVE.state().connected && "
                     "QCCD_LIVE.state().rev !== null", "timeout": 40000, "stopOnFail": True},
            {"eval": "(function () { var of = window.fetch; window.__posted = []; window.__answers = [];"
                     " window.fetch = function (u, o) { var p = of.apply(this, arguments);"
                     "  if (o && o.method === 'POST' && String(u) === '/api/jobs') { window.__posted.push(JSON.parse(o.body));"
                     "   p.then(function (r) { return r.clone().json(); }).then(function (d) { window.__answers.push(d); },"
                     "                                                       function () { window.__answers.push(null); }); }"
                     "  return p; };"
                     " QCCD_LIVE.setDebug(true);"
                     " Array.prototype.filter.call(document.querySelectorAll('#qcl-tabs button'), function (b) {"
                     "  return b.textContent === 'Results'; })[0].click(); return true; })()"},
            {"wait": "!!document.getElementById('qcl-gateset') && "
                     "!!document.querySelector('#qcl-body select[title=\"the leaderboard\"] option')", "timeout": 20000,
             "stopOnFail": True},
            {"eval": "(function () { var s = document.getElementById('qcl-gateset');"
                     " var out = { options: Array.prototype.map.call(s.options, function (o) { return [o.value, o.text]; }),"
                     "  value: s.value, title: s.title, note: !!document.getElementById('qcl-gateset-note') };"
                     " " + compile_btn + ".click(); return JSON.stringify(out); })()"},
            {"wait": "window.__answers.length === 1", "timeout": 20000},
            {"eval": "(function () { var s = document.getElementById('qcl-gateset'); s.value = 'rzz';"
                     " s.dispatchEvent(new Event('change')); var n = document.getElementById('qcl-gateset-note');"
                     " var out = { value: document.getElementById('qcl-gateset').value, note: n ? n.textContent : null };"
                     " " + compile_btn + ".click(); return JSON.stringify(out); })()"},
            {"wait": "window.__answers.length === 2 && !!document.querySelector('#qcl-body [data-gate-set=\"rzz\"]')",
             "timeout": 20000},
            {"eval": "JSON.stringify({ posted: window.__posted, answers: window.__answers,"
                     " chip: document.querySelector('#qcl-body [data-gate-set=\"rzz\"]').textContent,"
                     " kept: localStorage.getItem('qccd.compile.gate_set') })"},
        ]
        spec = tmp_path / "spec.json"
        spec.write_text(json.dumps({"pages": {"a": f"{base}/studio#pair={code}"}, "steps": steps}), encoding="utf-8")
        r = subprocess.run(["node", str(REPO / "tests" / "workspace_browser.mjs"), str(spec)], capture_output=True,
                           timeout=300, cwd=REPO)
        out = json.loads(r.stdout.decode("utf-8") or "{}")
        st = out.get("steps", [])
        diag = json.dumps({"steps": st, "logs": out.get("logs"), "fatal": out.get("fatal")})[:5000]
        assert len(st) == len(steps) and all(s.get("ok", True) and not s.get("error") for s in st), diag
        first = json.loads(st[3]["value"])
        assert first["options"] == [["ms", "MS (R, VZ, MS) · default"], ["rzz", "RZZ (R, VZ, RZZ) · Quantinuum"]], diag
        assert first["value"] == "ms" and not first["note"] and "QCCDCert" in first["title"], diag
        chosen = json.loads(st[5]["value"])
        assert chosen["value"] == "rzz" and "QCCDCert, the verified compiler, lowers to MS only" in chosen["note"], diag
        got = json.loads(st[7]["value"])
        ms, rzz = (p["params"] for p in got["posted"])
        assert got["posted"][0]["kind"] == got["posted"][1]["kind"] == "compile", diag
        assert "gate_set" not in ms and rzz["gate_set"] == "rzz", diag            # the default posts what it always did
        assert {k: v for k, v in rzz.items() if k != "gate_set"} == ms, diag
        assert "gate_set" not in got["answers"][0] and got["answers"][1]["gate_set"] == "rzz", diag
        assert got["chip"] == "gate set rzz (R, VZ, RZZ)" and got["kept"] == "rzz", diag
        jobs = own("GET", "/api/jobs?limit=5")["jobs"]
        assert sorted(j.get("gate_set", "ms") for j in jobs if j["kind"] == "compile") == ["ms", "rzz"], jobs
    finally:
        try:
            service_request(info, "POST", "/api/shutdown", {}, token="owner")
        except Exception:
            pass


@pytest.mark.browser
def test_the_agent_draws_a_shape_on_the_persons_studio(tmp_path, monkeypatch):
    """Asked for "a triangle", the agent draws it with the Studio's own sketch verb on the person's
    design page, where they watch it happen; the page commits what the verb drew as the AGENT's
    change set (by_page_action), so it is attributed, protected and undoable.  A lesson verb, which
    would replace their design, stays refused there."""
    from qccd.workspace.runtime import ensure_service, service_request
    monkeypatch.setenv("QCCD_RUNTIME_DIR", str(tmp_path / "runtime"))
    monkeypatch.setenv("QCCD_CODEX", "none")
    monkeypatch.setenv("QCCD_CLAUDE", "none")
    monkeypatch.setenv("QCCD_CURSOR", "none")
    Workspace.init(tmp_path / "ws", "ghz4@1").close()
    info = ensure_service(tmp_path / "ws", python=sys.executable)
    try:
        own = lambda m, p, b=None: service_request(info, m, p, b, token="owner", timeout=60)
        sid = service_request(info, "POST", "/api/sessions", {"client": "generic", "mode": "pull", "label": "Drawer"})["id"]
        base = f"http://127.0.0.1:{info['port']}"
        hdr = {"Authorization": f"Bearer {info['agent_token']}", "X-QCCD-Session": sid, "Content-Type": "application/json"}

        def act(action, **args):
            return {"http": {"method": "POST", "url": base + "/api/page-actions", "headers": hdr,
                             "body": {"action": action, "args": args, "wait_s": 30}}}
        sharp = ["poly", [[0, 6], [8, 6], [4, 13]], None, {"closed": True}]            # a 59.5 degree corner
        # the same triangle with its corners cut: every corner 120 degrees, R20 holds, it still reads as a triangle
        h3 = 3 ** 0.5
        triangle = ["poly", [[2, 0], [10, 0], [11, h3], [7, 5 * h3], [5, 5 * h3], [1, h3]], None, {"closed": True}]
        steps = [
            {"wait": "window.QCCD_LIVE && QCCD_LIVE.state().paired && QCCD_LIVE.state().connected && "
                     "QCCD_LIVE.state().rev === 0 && !!QCCD_LIVE.state().view", "timeout": 40000, "stopOnFail": True},
            {"sleep": 2500},
            act("studio", verb="verbs"),                                                              # 2
            act("studio", verb="sketchDraw", args=triangle),                                          # 3 refused
            act("studio", verb="newCanvas"),                                                          # 4 a new design
            act("studio", verb="sketchDraw", args=sharp),                                             # 5 refused: R20
            act("studio", verb="sketchDraw", args=triangle),                                          # 6
            {"wait": "QCCD_LIVE.state().rev === 2 && !QCCD_LIVE.state().inflight", "timeout": 20000},  # 7
            act("studio", verb="lessonLoad", args=["A1"]),                                            # 8
            {"sleep": 1500},
            {"eval": "QCCD_LIVE.state().rev"},                                                        # 10
        ]
        spec = tmp_path / "spec.json"
        spec.write_text(json.dumps({"pages": {"a": f"{base}/studio#pair={own('POST', '/api/pair-code', {})['code']}"},
                                    "steps": steps}), encoding="utf-8")
        r = subprocess.run(["node", str(REPO / "tests" / "workspace_browser.mjs"), str(spec)], capture_output=True,
                           timeout=300, cwd=REPO)
        out = json.loads(r.stdout.decode("utf-8") or "{}")
        st = out.get("steps", [])
        diag = json.dumps({"steps": st, "logs": out.get("logs"), "fatal": out.get("fatal")})[:6000]
        assert len(st) == len(steps), diag
        body = lambda i: json.loads(st[i]["body"])
        verbs = body(2)["result"]["verbs"]
        assert "sketchDraw" in verbs and "closeLoop" in verbs and "lessonLoad" not in verbs, diag
        # the starter came from a generator: a sketch cannot join it, and the agent is TOLD so (nothing committed)
        no = body(3)
        assert not no["ok"] and "sketchDraw refused (no_builder)" in no["error"], diag
        assert body(4)["ok"] and body(4)["result"]["change_set"]["status"] == "committed", diag
        r20 = body(5)                                       # the rule and the angle, so the agent can fix the shape
        assert not r20["ok"] and "sketchDraw refused (R20)" in r20["error"] and "59.5" in r20["error"], diag
        drew = body(6)
        assert drew["ok"] and drew["result"]["change_set"]["status"] == "committed", diag
        assert drew["result"]["change_set"]["revision"] == 2 and st[7]["ok"], diag
        h = own("GET", "/api/history?branch=main&limit=1")["history"][0]
        assert h["revision"] == 2 and h["actor"]["kind"] == "agent" and h["actor"]["session"] == sid, h
        assert h["actor"]["via"] == "page" and "sketchDraw" in h["summary"], h
        d = own("GET", "/api/design?branch=main")
        rec = json.dumps(d)
        assert '"loop"' in rec or "'loop'" in rec, "the closed triangle declared no loop"
        refused = body(8)
        assert not refused["ok"] and "replace the person" in refused["error"] and st[10]["value"] == 2, diag
    finally:
        try:
            service_request(info, "POST", "/api/shutdown", {}, token="owner")
        except Exception:
            pass
    # a new canvas keeps the machine's physics: the drawn design can still be an entry on a board
    # (it used to get the blank canvas's own curves, and failed the physics lock after passing Lean)
    from qccd.releases import find_board, physics_mismatch
    time.sleep(2)
    ws = Workspace(tmp_path / "ws")
    try:
        doc = ws.replayed("main").arch_doc or {}
        assert physics_mismatch(doc, ws.release) == [] and physics_mismatch(doc, find_board("bb")) == []
    finally:
        ws.close()


def test_a_turn_that_fails_says_why_in_the_chat(svc):
    ws, state, c, w = svc
    r = ws.send_prompt(HUMAN, body={"text": "What is R7?", "intent": "question", "mode": "ask"})
    ws.set_work_state(r["prompt_id"], "working")
    assert [i["type"] for i in ws.conversation()["items"]] == ["user"]
    assert ws.conversation()["working"] == [{"prompt_id": r["prompt_id"], "state": "working"}]
    ws.set_work_state(r["prompt_id"], "waiting_input", "Codex turn failed: You've hit your usage limit.")
    conv = ws.conversation()
    assert conv["working"] == [] and conv["items"][-1]["type"] == "notice"
    assert conv["items"][-1]["text"] == "Codex turn failed: You've hit your usage limit."


def _mcp_python():
    import importlib.util
    if importlib.util.find_spec("mcp") is not None:
        return sys.executable
    for cand in (REPO / ".venv" / "Scripts" / "python.exe", REPO / ".venv" / "bin" / "python"):
        if cand.exists():
            return str(cand)
    return None


@pytest.mark.browser
@pytest.mark.skipif(_mcp_python() is None, reason="the MCP SDK is not installed (requirements-agent.txt)")
def test_an_mcp_agent_answers_a_question_from_the_page(tmp_path, site, monkeypatch):
    """The whole loop with a real MCP client standing in for Claude Code (pull mode): the
    person selects text on a mirrored page and asks; the agent reads the prompt, reads the
    page, highlights the answer on it, and replies; the person sees both."""
    from qccd.workspace.runtime import ensure_service, service_request
    py = _mcp_python()
    monkeypatch.setenv("QCCD_RUNTIME_DIR", str(tmp_path / "runtime"))
    monkeypatch.setenv("QCCD_CODEX", "none")
    monkeypatch.setenv("QCCD_CLAUDE", "none")          # nor a real Claude
    monkeypatch.setenv("QCCD_CURSOR", "none")          # nor a real Cursor
    monkeypatch.setenv("QCCD_SITE_URL", site.url)
    root = tmp_path / "ws"
    Workspace.init(root, "ghz4@1").close()
    info = ensure_service(root, python=py)
    try:
        own = lambda m, p, b=None: service_request(info, m, p, b, token="owner", timeout=60)
        base, web = f"http://127.0.0.1:{info['port']}", f"http://127.0.0.1:{info['web_port']}"
        script = [
            {"sleep": 14},                                                               # the person asks meanwhile
            {"tool": "qccd_get_context", "args": {}},                                    # 1
            {"tool": "qccd_page_read", "args": {"section": "R7", "controls": False}},    # 2
            {"tool": "qccd_page_act", "args": {"action": "highlight", "target": {"selector": "#r7p"},
                                               "note": "R7: both ions must be cold"}},   # 3
            {"tool": "qccd_manage_comment", "args": {"action": "reply", "prompt_id": "$prev.1.unread_prompts.0.prompt_id",
                                                     "text": "R7 says a two-qubit gate needs cold ions; I highlighted it.",
                                                     "work_state": "ready_for_review"}},  # 4
        ]
        sp = tmp_path / "mcp.json"
        sp.write_text(json.dumps(script), encoding="utf-8")
        agent = subprocess.Popen([py, str(REPO / "tests" / "workspace_mcp_client.py"), str(root), str(sp),
                                  "--client", "claude"], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 env=dict(os.environ))
        t0 = time.time()
        while time.time() - t0 < 30 and not any(s["mode"] == "pull" for s in own("GET", "/api/sessions")["sessions"]):
            time.sleep(0.3)
        code = own("POST", "/api/pair-code", {})["code"]
        steps = [
            {"wait": f"location.origin === '{web}' && !!document.getElementById('qccd-chat')", "timeout": 30000,
             "stopOnFail": True},
            {"frame": "/chatframe", "wait": "window.QCCD_LIVE && QCCD_LIVE.state().paired && QCCD_LIVE.state().connected "
             "&& !!QCCD_LIVE.state().view && (QCCD_LIVE.page() || {}).title === 'Rules - Test site'", "timeout": 30000,
             "stopOnFail": True},
            {"eval": "(function(){ var r = document.createRange(); r.selectNodeContents(document.getElementById('r7p')); "
                     "getSelection().removeAllRanges(); getSelection().addRange(r); return 1; })()"},
            {"frame": "/chatframe", "wait": "!!(QCCD_LIVE.page() || {}).selection", "timeout": 10000},
            {"frame": "/chatframe", "eval": "QCCD_LIVE.chatSend('What does this rule mean?').then(function(d){ "
                                            "return d && d.delivery && d.delivery.session_id; })"},          # 4
            {"wait": "Array.prototype.some.call(document.querySelectorAll('[data-qccd-private]'), function(e){ "
                     "return e.textContent === 'R7: both ions must be cold'; })", "timeout": 60000},           # 5
            {"frame": "/chatframe", "wait": "QCCD_LIVE.chat().items.some(function(i){ return i.type === 'agent' && "
             "/cold ions/.test(i.text); })", "timeout": 30000},                                                # 6
        ]
        spec = tmp_path / "spec.json"
        spec.write_text(json.dumps({"pages": {"a": f"{base}/open-web#pair={code}&to=/web/rules/"}, "steps": steps}),
                        encoding="utf-8")
        r = subprocess.run(["node", str(REPO / "tests" / "workspace_browser.mjs"), str(spec)], capture_output=True,
                           timeout=300, cwd=REPO)
        out, err = agent.communicate(timeout=180)
        drive = json.loads(r.stdout.decode("utf-8") or "{}")
        st = drive.get("steps", [])
        res = json.loads(out)
        diag = json.dumps({"steps": st, "logs": drive.get("logs"), "mcp": res, "err": err.decode()[-2000:]})[:8000]
        assert "qccd_page_read" in res["tools"] and "qccd_page_act" in res["tools"], diag
        assert len(st) == len(steps) and st[4]["value"], diag                     # delivered to the MCP session
        ctx = res["results"][0]["structured"]            # printed results leave out the sleep
        u = ctx["unread_prompts"][0]
        assert u["text"] == "What does this rule mean?" and u["page"] == "Rules - Test site", diag
        assert u["anchors"][0] == {"kind": "page", "url": "/web/rules/", "quote": "A two-qubit gate needs cold ions."}, diag
        assert ctx["pages"][0]["url"] == "/web/rules/", diag
        read = res["results"][1]["structured"]
        assert read["ok"] and read["page"]["url"] == "/web/rules/" and "cold ions" in read["result"]["text"], diag
        assert res["results"][2]["structured"]["ok"] and not res["results"][3]["is_error"], diag
        assert st[5]["ok"] and st[6]["ok"], diag                                  # the person saw both
    finally:
        try:
            service_request(info, "POST", "/api/shutdown", {}, token="owner")
        except Exception:
            pass


def test_the_website_listens_on_its_well_known_port(monkeypatch):
    """qccd.academy's Agent button links to http://127.0.0.1:47100/web/<page>: the mirror takes
    that port when it is free, and any free port when another workspace holds it."""
    from qccd.workspace.mirror import WEB_PORT
    from qccd.workspace.runtime import free_port
    from qccd.workspace.service import _bind_web
    assert WEB_PORT == 47100
    p = free_port()
    monkeypatch.setenv("QCCD_WEB_PORT", str(p))
    s = _bind_web(None)
    try:
        assert s.getsockname()[1] == p
        s2 = _bind_web(p)                       # taken, and its last port is the same one
        try:
            assert s2.getsockname()[1] not in (p, 0)
        finally:
            s2.close()
    finally:
        s.close()


def test_the_mirror_leads_to_the_studio(svc):
    ws, state, c, w = svc
    r = w.get("/studio", follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == f"{BASE}/studio"
    # what a person or an agent calls the Design page, though the site has no such path (an agent
    # once navigated to /web/studio/ and was stranded on "qccd.academy has no page /studio/")
    for alias in ("/web/studio", "/web/studio/", "/web/design", "/web/Design/"):
        r = w.get(alias, follow_redirects=False)
        assert r.status_code == 307 and r.headers["location"] == f"{BASE}/studio", alias
    # a page that is not there keeps the chat and the page tools, says why, and offers the way on
    r = w.get("/web/no-such-page/")
    assert r.status_code == 404 and "has no page /no-such-page/" in r.text
    assert 'id="qccd-mirror-config"' in r.text and "window.QCCD_PAGE" in r.text
    assert "internet connection" not in r.text and 'href="/web/"' in r.text and f'href="{BASE}/studio"' in r.text


@pytest.mark.browser
def test_an_agent_that_goes_the_wrong_way_is_not_stranded(tmp_path, site, monkeypatch):
    """The reported case: asked to "go to the design page", an agent navigated to /web/studio/,
    which the site did not have, and was stranded on an error page without the chat.  Now a
    guessed path is refused before the page is left, with the nearest places; a missing page
    the PERSON reaches keeps the chat, so the agent reads it and goes on; and the names of the
    Design page lead to the person's own Studio, where the page tools go on working."""
    from qccd.workspace.runtime import ensure_service, service_request
    monkeypatch.setenv("QCCD_RUNTIME_DIR", str(tmp_path / "runtime"))
    monkeypatch.setenv("QCCD_CODEX", "none")
    monkeypatch.setenv("QCCD_CLAUDE", "none")
    monkeypatch.setenv("QCCD_CURSOR", "none")
    monkeypatch.setenv("QCCD_SITE_URL", site.url)
    Workspace.init(tmp_path / "ws", "ghz4@1").close()
    info = ensure_service(tmp_path / "ws", python=sys.executable)
    try:
        own = lambda m, p, b=None: service_request(info, m, p, b, token="owner", timeout=60)
        base, web = f"http://127.0.0.1:{info['port']}", f"http://127.0.0.1:{info['web_port']}"
        hdr = {"Authorization": f"Bearer {info['owner_token']}", "Content-Type": "application/json"}

        def act(action, **args):
            return {"http": {"method": "POST", "url": base + "/api/page-actions", "headers": hdr,
                             "body": {"action": action, "args": args, "wait_s": 20}}}
        ready = "window.QCCD_LIVE && QCCD_LIVE.state().connected && (QCCD_LIVE.page() || {}).title === "
        steps = [
            {"wait": f"location.origin === '{web}' && !!document.getElementById('qccd-chat')", "timeout": 30000,
             "stopOnFail": True},                                                                          # 0
            {"frame": "/chatframe", "wait": ready + "'Rules - Test site'", "timeout": 30000, "stopOnFail": True},  # 1
            act("navigate", path="/web/no-such-page/"),                                                    # 2
            {"eval": "location.assign('/web/no-such-page/'), 1"},       # the person follows a broken link
            {"wait": "location.pathname === '/web/no-such-page/' && !!document.getElementById('qccd-chat')",
             "timeout": 20000, "stopOnFail": True},                                                        # 4
            {"frame": "/chatframe", "wait": ready + "'QCCD website: not available'", "timeout": 30000,
             "stopOnFail": True},                                                                          # 5
            act("read"),                                                                                   # 6
            act("navigate", path="/web/studio/"),                                                          # 7
            {"wait": f"location.origin === '{base}' && location.pathname === '/studio' && !!window.QCCD_LIVE && "
                     "QCCD_LIVE.state().connected && !!QCCD_LIVE.state().view", "timeout": 40000, "stopOnFail": True},  # 8
            {"sleep": 1500},                                                                               # 9
            act("read", controls=False),                                                                   # 10
        ]
        spec = tmp_path / "spec.json"
        spec.write_text(json.dumps({"pages": {"a": f"{base}/open-web#pair={own('POST', '/api/pair-code', {})['code']}"
                                                   "&to=/web/rules/"}, "steps": steps}), encoding="utf-8")
        r = subprocess.run(["node", str(REPO / "tests" / "workspace_browser.mjs"), str(spec)], capture_output=True,
                           timeout=300, cwd=REPO)
        out = json.loads(r.stdout.decode("utf-8") or "{}")
        st = out.get("steps", [])
        diag = json.dumps({"steps": st, "logs": out.get("logs"), "fatal": out.get("fatal")})[:6000]
        assert len(st) == len(steps), diag
        body = lambda i: json.loads(st[i]["body"])
        guess = body(2)                                                    # refused before leaving the page
        assert not guess["ok"] and "there is no page /web/no-such-page/" in guess["error"] and "/studio" in guess["error"], diag
        missing = body(6)
        assert missing["ok"] and missing["result"]["title"] == "QCCD website: not available", diag
        assert "has no page /no-such-page/" in missing["result"]["text"], diag           # it can see what happened
        assert st[7]["status"] == 200 and body(7)["ok"], diag
        assert body(7)["arrived"]["url"] == "/studio" and body(7)["arrived"]["kind"] == "studio", diag   # no race
        there = body(10)
        assert there["ok"] and there["page"]["url"] == "/studio" and there["result"]["kind"] == "studio", diag
    finally:
        try:
            service_request(info, "POST", "/api/shutdown", {}, token="owner")
        except Exception:
            pass


@pytest.mark.browser
def test_the_agent_works_visibly_and_designs_in_the_studio(tmp_path, site, monkeypatch):
    """What a person watching sees: a cursor with the agent's name that moves to what it acts
    on, and the Studio being driven through its own API; plus scroll-by and wait for pacing."""
    from qccd.workspace.runtime import ensure_service, service_request
    monkeypatch.setenv("QCCD_RUNTIME_DIR", str(tmp_path / "runtime"))
    monkeypatch.setenv("QCCD_CODEX", "none")
    monkeypatch.setenv("QCCD_CLAUDE", "none")          # nor a real Claude
    monkeypatch.setenv("QCCD_CURSOR", "none")          # nor a real Cursor
    monkeypatch.setenv("QCCD_SITE_URL", site.url)
    Workspace.init(tmp_path / "ws", "ghz4@1").close()
    info = ensure_service(tmp_path / "ws", python=sys.executable)
    try:
        own = lambda m, p, b=None: service_request(info, m, p, b, token="owner", timeout=60)
        base, web = f"http://127.0.0.1:{info['port']}", f"http://127.0.0.1:{info['web_port']}"
        hdr = {"Authorization": f"Bearer {info['owner_token']}", "Content-Type": "application/json"}

        def act(action, **args):
            return {"http": {"method": "POST", "url": base + "/api/page-actions", "headers": hdr,
                             "body": {"action": action, "args": args}}}
        cur = ("(function(){ var c = document.getElementById('qccd-agent-cursor'); if (!c) return null; "
               "var r = c.getBoundingClientRect(); return JSON.stringify({label: c.querySelector('span').textContent, "
               "x: r.left, y: r.top, inside: r.left >= 0 && r.top >= 0 && r.left < innerWidth && r.top < innerHeight}); })()")
        steps = [
            {"wait": f"location.origin === '{web}' && !!document.getElementById('qccd-chat')", "timeout": 30000,
             "stopOnFail": True},                                                                          # 0
            {"frame": "/chatframe", "wait": "window.QCCD_LIVE && QCCD_LIVE.state().connected && "
             "!!QCCD_LIVE.state().view && (QCCD_LIVE.page() || {}).title === 'Studio - Test site'", "timeout": 30000,
             "stopOnFail": True},                                                                          # 1
            act("studio", verb="verbs"),                                                                   # 2
            act("studio", verb="addSite", args=[1, 1, None, {"zone": "trap"}]),                            # 3
            {"eval": cur},                                                                                 # 4
            act("studio", verb="addSite", args=[2, 1]),                                                    # 5
            act("studio", verb="lessonCheck"),                                                             # 6
            act("studio", verb="saveProject"),                                                             # 7
            {"eval": "window.__saved === undefined"},                                                      # 8
            act("scroll", by=600),                                                                         # 9
            act("scroll", by="-page"),                                                                     # 10
            act("wait", ms=400, note="look at the two sites"),                                             # 11
            {"eval": cur},                                                                                 # 12
        ]
        spec = tmp_path / "spec.json"
        # a lesson page is the site's own Studio (the bare Design page is the person's workspace,
        # test_the_agents_work_happens_in_the_persons_studio)
        spec.write_text(json.dumps({"pages": {"a": f"{base}/open-web#pair={own('POST', '/api/pair-code', {})['code']}"
                                                   "&to=/web/studio.html%23learn%3DA1"}, "steps": steps}), encoding="utf-8")
        r = subprocess.run(["node", str(REPO / "tests" / "workspace_browser.mjs"), str(spec)], capture_output=True,
                           timeout=300, cwd=REPO)
        out = json.loads(r.stdout.decode("utf-8") or "{}")
        st = out.get("steps", [])
        diag = json.dumps({"steps": st, "logs": out.get("logs"), "fatal": out.get("fatal")})[:6000]
        assert len(st) == len(steps), diag
        body = lambda i: json.loads(st[i]["body"])
        verbs = body(2)["result"]["verbs"]
        assert "addSite" in verbs and "lessonCheck" in verbs and "saveProject" not in verbs, diag
        a1 = body(3)["result"]
        assert a1["ok"] and a1["result"]["id"] == "S0" and "where" not in a1["result"], diag       # no DOM in answers
        assert a1["studio"]["device"]["nodes"] == 1, diag
        c1 = json.loads(st[4]["value"])
        assert c1["label"].startswith("terminal: addSite") and c1["inside"], diag
        assert body(5)["result"]["studio"]["device"]["nodes"] == 2, diag
        assert body(6)["result"]["result"]["passed"] is True, diag
        assert not body(7)["ok"] and "touches your files" in body(7)["error"] and st[8]["value"] is True, diag
        s9, s10 = body(9)["result"], body(10)["result"]
        assert s9["to"] - s9["from"] >= 500 and s10["to"] < s10["from"], diag
        assert body(11)["result"]["waited_ms"] == 400, diag
        assert json.loads(st[12]["value"])["label"] == "terminal: look at the two sites", diag
    finally:
        try:
            service_request(info, "POST", "/api/shutdown", {}, token="owner")
        except Exception:
            pass


def test_the_site_comments_are_relayed_as_the_person(svc, site):
    """Signing in stores the site's session in the mirror's own cookie (for /api/ only); a
    comment goes to the site with the site's Origin and that session; nothing else travels."""
    ws, state, c, w = svc
    assert w.get("/api/me").json() == {"user": None}
    r = w.post("/api/login", json={"email": "t@x", "password": "pw"}, headers={"Origin": WEB})
    assert r.status_code == 200 and r.json()["user"]["name"] == "Test Person"
    sc = r.headers.get("set-cookie", "")
    assert sc.startswith("qccd_site=tok-1") and "Path=/api/" in sc and "HttpOnly" in sc and "qccd_session" not in sc
    w.cookies.set("qccd_site", "tok-1")
    w.cookies.set("qccd_ws_pairing", "must-not-travel")
    assert w.get("/api/me").json()["user"]["name"] == "Test Person"
    body = {"page": "/rules/", "anchor": {"sel": "#r7", "tag": "h2"}, "text": "hello\n\n\u2014 via Codex"}
    assert w.post("/api/threads", json=body).status_code == 403                                  # no Origin
    assert w.post("/api/threads", json=body, headers={"Origin": "http://evil.example"}).status_code == 403
    r = w.post("/api/threads", json=body, headers={"Origin": WEB})
    assert r.status_code == 200 and r.json()["thread"]["page"] == "/rules/"
    last = site.api_seen[-1]
    assert last["origin"] == site.url and last["host"] == site.url.split("://")[1]
    assert last["cookie"] == "qccd_session=tok-1"                                                # only the session
    assert w.get("/api/threads?page=%2Frules%2F").json()["threads"][0]["comments"][0]["text"].endswith("via Codex")
    assert w.put("/api/threads", json=body, headers={"Origin": WEB}).status_code == 405


def test_a_comment_the_agent_posts_shows_in_the_chat(svc):
    ws, state, c, w = svc
    s = ws.register_session({"kind": "human", "id": "cli"}, client="claude", mode="pull", label="Claude Code (pull only)")
    v = ws.register_view(HUMAN, page={"url": "/web/rules/", "title": "Rules", "site": "https://qccd.academy"})
    ws.update_view(v["id"], {"target_session": s["id"]}, HUMAN)
    r = ws.send_prompt(HUMAN, body={"text": "Review R7 and comment", "intent": "question", "mode": "ask"},
                       view_id=v["id"])
    d = ws.claim_delivery(r["delivery"]["id"])
    ws.mark_delivery(d["id"], "accepted")
    agent = {"kind": "agent", "id": f"agent:{s['id']}", "session": s["id"], "label": "Claude Code (pull only)"}
    ws.note_site_comment(agent, {"page": "/rules/", "thread": 7, "text": "R7 needs a unit.\n\n\u2014 via Claude",
                                 "as": "Test Person", "kind": "comment"})
    item = [i for i in ws.conversation()["items"] if i["type"] == "site_comment"][0]
    assert item["page"] == "/rules/" and item["thread"] == 7 and item["as"] == "Test Person"
    assert item["prompt_id"] == r["prompt_id"]


@pytest.mark.browser
@pytest.mark.compiler
def test_the_trace_keeps_mcp_calls_and_page_actions(svc, capsys):
    ws, state, c, w = svc
    csrf = _paired(state, c)
    s = ws.register_session({"kind": "human", "id": "cli"}, client="generic", mode="pull", label="terminal agent")
    me = {**AGENT, "X-QCCD-Session": s["id"]}
    # the MCP server reports each call it served; only an agent session may
    r = c.post("/api/trace", json={"name": "qccd_get_context", "ms": 12.5,
                                   "data": {"args": {"detail": "summary", "api_token": "sk-123"}, "result": {"revision": 0}}},
               headers=me)
    assert r.status_code == 200, r.text
    assert c.post("/api/trace", json={"name": "x"}, headers={"X-QCCD-CSRF": csrf}).status_code == 403
    assert c.post("/api/trace", json={"name": "x"}, headers=AGENT).status_code == 403           # no session
    assert c.post("/api/trace", json={"kind": "thinking"}, headers=me).status_code == 422
    # a page action is a step too, answered or not
    vid = _page_view(c, csrf)
    assert c.post("/api/page-actions", json={"action": "scroll", "args": {"by": 300}, "wait_s": 1, "view_id": vid},
                  headers=me).status_code == 504
    steps = c.get(f"/api/traces/{s['id']}", headers=OWNER).json()["steps"]
    assert [(x["source"], x["kind"], x["name"]) for x in steps] == [("mcp", "tool_call", "qccd_get_context"),
                                                                    ("page", "page_action", "scroll")]
    assert steps[0]["ms"] == 12.5 and steps[0]["data"]["args"]["api_token"] == "[hidden]"
    assert steps[1]["data"]["args"] == {"by": 300} and steps[1]["data"]["answered"] is False
    assert steps[1]["data"]["page"] == "/web/rules/"
    t = c.get("/api/traces", headers=OWNER).json()["traces"]
    assert t[0]["session"] == s["id"] and t[0]["label"] == "terminal agent" and t[0]["steps"] == 2
    # the viewer: no data in the page itself, so it serves before pairing (it pairs from #pair=)
    page = TestClient(c.app, base_url=BASE).get("/trace")
    assert page.status_code == 200 and "Agent traces" in page.text and "frame-ancestors 'none'" in page.headers[
        "content-security-policy"]
    assert TestClient(c.app, base_url=BASE).get("/api/traces").status_code == 401
    # and in the terminal, from the files alone
    from qccd.workspace.cli import main as cli
    assert cli(["trace", "--root", str(ws.root)]) == 0
    assert s["id"] in capsys.readouterr().out
    assert cli(["trace", "--root", str(ws.root), "--session", s["id"]]) == 0
    text = capsys.readouterr().out
    assert "CALL qccd_get_context" in text and "PAGE scroll" in text and "sk-123" not in text


@pytest.mark.parametrize("built", ["now", "before 2027"])
def test_the_site_guide_is_the_live_sites_map_and_the_studios_own_words(svc, site, built):
    ws, state, c, w = svc
    idx = [{"t": "Learn", "d": "the course", "u": "learn/", "k": "part"},
           {"t": "Design", "d": "build a device", "u": "studio.html#design", "k": "part"},
           {"t": "R7 · cold ions", "d": "a rule, with a passing and a failing programme", "u": "rules/#R7", "k": "rule"},
           {"t": "Lesson A1 · Two sites", "d": "the course, part A", "u": "studio.html#learn=A1", "k": "lesson"}]
    if built == "now":
        from qccd.site import shell
        frame = site.root / shell.FRAME
        frame.mkdir(parents=True)
        (frame / "search.js").write_text(shell.files(idx)["search.js"], encoding="utf-8")
    else:                                            # every page had the index
        home = PAGES["index.html"].replace("</body>", "<script>var ROOT = './', ACTIVE = '', INDEX = "
                                           + json.dumps(idx).replace("</", "<\\/") + ";</script></body>")
        (site.root / "index.html").write_text(home, encoding="utf-8")
    from qccd.workspace import site_guide
    site_guide._cache.pop("index", None)
    g = c.get("/api/reference?section=site", headers=AGENT).json()
    assert g["error"] is None
    assert [p["url"] for p in g["main_pages"]] == ["/web/learn/", "/studio", "/web/rules/"]      # Design: their Studio
    assert any(h["task"] == "go to the Design page" and "'/studio'" in h["how"] for h in g["how_to"])
    assert g["lessons"] == [{"id": "A1", "title": "Lesson A1 · Two sites", "url": "/web/studio.html#learn=A1"}]
    assert any(h["task"] == "walk someone through a lesson" for h in g["how_to"])
    q = c.get("/api/reference?section=site&query=cold", headers=AGENT).json()
    assert [p["url"] for p in q["pages"]] == ["/web/rules/#R7"]
    st = c.get("/api/reference?section=site:studio&query=Evaluate", headers=AGENT).json()
    assert {"hint": "evaluate", "name": "Evaluate", "what": "Price the programme, check it against the rules, and play it.",
            "group": "panels"} in st["controls"]
    every = c.get("/api/reference?section=site:studio", headers=AGENT).json()["controls"]
    assert len(every) > 100 and {h["hint"] for h in every} >= {"tab:W", "learn:check", "play", "p:shuttle", "m:DACs"}
    assert "site" in c.get("/api/reference?section=index", headers=AGENT).json()["sections"]


def test_the_agents_work_happens_in_the_persons_studio(tmp_path, site, monkeypatch):
    """Nothing out of sight: an agent's change set shows its cursor and summary in the Studio;
    a run shows its program while it compiles, then the tab opens the run's page (with the
    chat and the circuit beside the program) where the agent presses Play; and the website's
    Design page is the live Studio itself."""
    from qccd.toolchain import Toolchain
    from qccd.workspace.runtime import ensure_service, service_request
    if Toolchain.discover().qccdc is None:          # a run compiles for real
        pytest.skip("no compiler: `qccd toolchain install`, or build Compiler/ocaml")
    monkeypatch.setenv("QCCD_RUNTIME_DIR", str(tmp_path / "runtime"))
    monkeypatch.setenv("QCCD_CODEX", "none")
    monkeypatch.setenv("QCCD_CLAUDE", "none")
    monkeypatch.setenv("QCCD_CURSOR", "none")
    monkeypatch.setenv("QCCD_SITE_URL", site.url)
    Workspace.init(tmp_path / "ws", "ghz4@1").close()
    info = ensure_service(tmp_path / "ws", python=sys.executable)
    try:
        own = lambda m, p, b=None: service_request(info, m, p, b, token="owner", timeout=60)
        base, web = f"http://127.0.0.1:{info['port']}", f"http://127.0.0.1:{info['web_port']}"
        agent = {"Authorization": f"Bearer {info['agent_token']}", "Content-Type": "application/json"}

        def http(path, body):
            return {"http": {"method": "POST", "url": base + path, "headers": agent, "body": body}}
        cur = ("(function(){ var c = document.getElementById('qccd-agent-cursor'); "
               "return c ? c.querySelector('span').textContent : null; })()")
        steps = [
            {"wait": "window.QCCD_LIVE && QCCD_LIVE.state().paired && QCCD_LIVE.state().connected && "
                     "QCCD_LIVE.state().rev === 0 && !!QCCD_LIVE.state().view", "timeout": 40000, "stopOnFail": True},  # 0
            {"sleep": 1500},
            http("/api/change-sets", {"expected_revision": 0, "request_id": "a1", "mode": "apply",
                                      "summary": "a spare trap beside C3",
                                      "operations": [{"type": "add_site", "id": "T9", "pos": [4, 0], "zone": "trap"},
                                                     {"type": "add_segment", "a": "C3", "b": "T9"}]}),  # 2
            {"wait": "QCCD_LIVE.state().rev === 1 && !!document.getElementById('qccd-agent-cursor')", "timeout": 20000},  # 3
            {"eval": cur},                                                                                  # 4
            http("/api/jobs", {"kind": "run", "params": {"program": "ghz4"}, "request_id": "run1"}),        # 5
            {"wait": "!!document.getElementById('qcl-runpanel')", "timeout": 30000},                        # 6
            {"eval": "document.querySelector('#qcl-runpanel .qcl-rp-q').textContent.indexOf('OPENQASM') >= 0 && "
                     "document.querySelector('#qcl-runpanel .qcl-rp-t').textContent"},                     # 7
            {"wait": "location.pathname.indexOf('/runview/') === 0 && window.QCCD_LIVE && QCCD_LIVE.state().connected "
                     "&& !!document.getElementById('qcl-dock')", "timeout": 120000, "stopOnFail": True},  # 8
            {"eval": "typeof SRC !== 'undefined' && !!SRC"},                                               # 9 circuit beside
            {"sleep": 2500},
            http("/api/page-actions", {"action": "read", "args": {"max_chars": 200, "controls": False}}),  # 11
            http("/api/page-actions", {"action": "step", "args": {"play": True}}),                          # 12
            {"sleep": 800},
            {"eval": "document.getElementById('play').textContent"},                                        # 14
            # the run's evaluation is on its page, and the page told the service what it shows
            {"eval": "location.hash + ' ' + document.getElementById('qe-total').textContent"},             # 15
            {"eval": "QCCD_LIVE.api('GET', '/api/runs/' + location.pathname.split('/').pop() + '/evaluation')"
                     ".then(function (r) { return JSON.stringify(r.data.evaluation); })"},                  # 16
            {"eval": "document.getElementById('qe-skip').click(); new Promise(function (ok) { setTimeout(function () {"
                     " ok(document.getElementById('qe-state').textContent + '|' + document.getElementById('qe-t').textContent"
                     " + '|' + !document.getElementById('qe-final').hidden); }, 400); })"},                  # 17
            # the website's Design page is the live Studio
            {"eval": f"location.assign('{web}/web/studio.html#design'); 1"},                                # 18
            {"wait": f"location.href === '{base}/studio' && window.QCCD_LIVE && QCCD_LIVE.state().paired",
             "timeout": 60000},                                                                             # 19
            # the agent builds far off to the side: the person's view follows, all of it in sight
            http("/api/change-sets", {"expected_revision": 1, "request_id": "far", "mode": "apply",
                                      "summary": "a trap far away",
                                      "operations": [{"type": "add_site", "id": "FAR", "pos": [40, 24], "zone": "trap"}]}),  # 20
            {"wait": "QCCD_LIVE.state().rev === 2", "timeout": 20000},                                     # 21
            {"sleep": 1500},
            {"eval": "(function(){ var l = EDITOR.layout(), st = EDITOR.state(), svg = document.getElementById('svg'), "
                     "M = svg.getScreenCTM(), r = svg.getBoundingClientRect(), d = document.getElementById('qcl-dock')"
                     ".getBoundingClientRect(), out = []; Object.keys(st.device.nodes).forEach(function (id) { "
                     "var q = st.device.nodes[id].pos, x = M.a * (l.ox + QCCD.unbox(q[0]) * l.sx) + M.e, "
                     "y = M.d * (l.oy + QCCD.unbox(q[1]) * l.sy) + M.f; var seen = x >= r.left && x <= r.right && "
                     "y >= r.top && y <= r.bottom && !(x >= d.left && x <= d.right && y >= d.top && y <= d.bottom); "
                     "if (!seen) out.push(id); }); return JSON.stringify(out); })()"},                     # 23 hidden nodes
            # a lesson is refused on the person's own Studio: it would replace their design
            http("/api/page-actions", {"action": "open_lesson", "args": {"lesson": "A1"}}),               # 24
            {"sleep": 1500},
            {"eval": "QCCD_LIVE.state().rev + ' ' + location.pathname"},                                   # 26
            # ...and from there the agent can go back to the website, where lessons run
            http("/api/page-actions", {"action": "navigate", "args": {"path": "/web/studio.html#learn=A1"}}),  # 27
            {"sleep": 2500},
            {"eval": "location.origin + location.pathname + location.hash"},                                # 29 lessons stay
        ]
        spec = tmp_path / "spec.json"
        spec.write_text(json.dumps({"pages": {"a": f"{base}/studio#pair={own('POST', '/api/pair-code', {})['code']}"},
                                    "steps": steps}), encoding="utf-8")
        r = subprocess.run(["node", str(REPO / "tests" / "workspace_browser.mjs"), str(spec)], capture_output=True,
                           timeout=400, cwd=REPO)
        out = json.loads(r.stdout.decode("utf-8") or "{}")
        st = out.get("steps", [])
        diag = json.dumps({"steps": st, "logs": out.get("logs"), "fatal": out.get("fatal")})[:6000]
        assert len(st) == len(steps), diag
        assert st[3]["ok"] and st[4]["value"].startswith("Agent: r1 a spare trap beside C3"), diag
        assert st[6]["ok"] and st[7]["value"] and "ghz4" in st[7]["value"], diag
        assert st[8]["ok"] and st[9]["value"] is True, diag
        rd = json.loads(st[11]["body"])
        assert rd["ok"] and rd["page"]["url"].startswith("/runview/"), diag
        assert json.loads(st[12]["body"])["ok"] and st[14]["value"].lower().startswith("pause"), diag
        # the run opened playing, with its Evaluation panel; the page reported the round time it shows
        hash_, total = st[15]["value"].split(" ")
        assert hash_ == "#play" and float(total) > 0, diag
        ev = json.loads(st[16]["value"])
        assert ev and abs(ev["total_ms"] - float(total)) < 0.01 and ev["matches_evaluator"], diag
        assert ev["counts"]["steps"] > 0 and ev["breakdown"], diag
        state, clock, final = st[17]["value"].split("|")
        assert state == "final result" and clock == total and final == "true", diag         # skipped to the result
        assert st[19]["ok"], diag
        late = json.dumps(st[18:24])[:6000]
        assert st[21]["ok"] and json.loads(st[23]["value"]) == [], late                     # nothing out of sight
        ol = json.loads(st[24]["body"])
        assert not ol["ok"] and "person's own Studio" in ol["error"] and "/web/studio.html#learn=A1" in ol["error"], diag
        assert st[26]["value"] == "2 /studio", diag                                     # the design is untouched
        nv = json.loads(st[27]["body"])
        assert nv["ok"] and nv["arrived"]["url"] == "/web/studio.html", diag
        assert st[29]["value"] == f"{web}/web/studio.html#learn=A1", diag
    finally:
        try:
            service_request(info, "POST", "/api/shutdown", {}, token="owner")
        except Exception:
            pass
