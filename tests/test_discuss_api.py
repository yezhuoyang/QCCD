"""DISCUSSIONS (`qccd/site/comments_api.py`, the Discuss page's service), driven over HTTP.

Every test starts the real server on a free port with a fresh database and speaks to it the way
the page does.  What is asserted is who may do what:

  * anybody reads every discussion, signed in or not;
  * who may WRITE is the server's `--discuss`: with `members` a visitor is refused, with `anyone`
    a visitor writes under a name they give, and gets a key for what they wrote;
  * a post is changed or deleted by its author -- the account, or the browser holding the
    visitor's key -- or by an admin, and by nobody else; pinning is an admin's;
  * a closed discussion takes no reply;
  * a figure is what its bytes say it is (an SVG, or text dressed as a PNG, is refused), a
    design is a `qccd.studio` snapshot, and a file comes back with the type of its bytes, never
    sniffed and under a policy that runs nothing;
  * writing is rate-limited, a visitor's far more tightly, and the store of files is capped;
  * what a writer types is stored as typed: the service renders nothing.
"""

from __future__ import annotations

import http.client
import json
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from qccd.site import comments_api as capi

ADMIN = "admin@example.org"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
DESIGN = json.dumps({"kind": "qccd.studio", "version": 1, "arch": None, "program": {"calls": []},
                     "geom": [], "seed": None, "post": [], "edits": []}).encode()


class Client:
    """One browser: keeps its cookie, sends an Origin like a fetch would."""

    def __init__(self, host: str, port: int):
        self.host, self.port = host, port
        self.origin = f"http://{host}:{port}"
        self.cookie = None

    def call(self, method: str, path: str, body=None, raw: bytes | None = None, ctype="application/json"):
        c = http.client.HTTPConnection(self.host, self.port, timeout=10)
        headers = {"Origin": self.origin}
        if self.cookie:
            headers["Cookie"] = f"{capi.COOKIE}={self.cookie}"
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        if data is not None:
            headers["Content-Type"] = ctype
        c.request(method, path, body=data, headers=headers)
        r = c.getresponse()
        blob = r.read()
        self.headers = {k.lower(): v for k, v in r.getheaders()}
        for k, v in r.getheaders():
            if k.lower() == "set-cookie" and v.startswith(capi.COOKIE + "="):
                self.cookie = v.split(";", 1)[0].split("=", 1)[1] or None
        c.close()
        try:
            return r.status, json.loads(blob.decode("utf-8"))
        except ValueError:
            return r.status, blob

    def get(self, path):
        return self.call("GET", path)

    def post(self, path, body=None):
        return self.call("POST", path, body if body is not None else {})

    def delete(self, path, body=None):
        return self.call("DELETE", path, body)


def _serve(tmp_path: Path, **kw):
    store = capi.Store(str(tmp_path / "c.db"), {ADMIN})
    store.set_password(ADMIN, "admin-password", "Ada Admin")
    store.set_password("mia@example.org", "mia-password", "Mia Member")
    store.set_password("max@example.org", "max-password", "Max Member")
    capi.Handler.app = capi.App(store, secure=False, proxied=False, **kw)
    s = ThreadingHTTPServer(("127.0.0.1", 0), capi.Handler)
    s.daemon_threads = True
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s


@pytest.fixture
def members(tmp_path: Path):
    s = _serve(tmp_path)
    yield ("127.0.0.1", s.server_address[1])
    s.shutdown()
    s.server_close()


@pytest.fixture
def anyone(tmp_path: Path):
    s = _serve(tmp_path, discuss="anyone")
    yield ("127.0.0.1", s.server_address[1])
    s.shutdown()
    s.server_close()


def _signed_in(at, email, pw) -> Client:
    c = Client(*at)
    st, _ = c.post("/api/login", {"email": email, "password": pw})
    assert st == 200
    return c


POST = {"category": "architecture", "title": "Two memories or three?", "body": "A **floorplan** with $x^2$.\n\n<script>alert(1)</script>"}


def test_anybody_reads_and_by_default_only_a_member_writes(members):
    visitor, mia = Client(*members), _signed_in(members, "mia@example.org", "mia-password")
    st, d = visitor.get("/api/discuss")
    assert st == 200 and d["discussions"] == [] and d["policy"] == {**d["policy"], "post": "members", "may_post": False}
    assert [c["key"] for c in d["categories"]] == list(capi.DISCUSS_CATEGORIES)
    # a visitor may not write, with a name or without
    assert visitor.post("/api/discuss", {**POST, "name": "Vera Visitor"})[0] == 401
    st, made = mia.post("/api/discuss", POST)
    assert st == 200 and "key" not in made
    did = made["discussion"]["id"]
    assert made["discussion"]["author"] == {"id": made["discussion"]["author"]["id"], "name": "Mia Member",
                                            "color": made["discussion"]["author"]["color"], "guest": False, "admin": False}
    # the body is stored as typed: nothing is rendered or escaped here
    st, got = visitor.get(f"/api/discuss/{did}")
    assert st == 200 and got["discussion"]["body"] == POST["body"] and got["discussion"]["replies"] == []
    st, lst = visitor.get("/api/discuss")
    row, = lst["discussions"]
    assert row["title"] == POST["title"] and "body" not in row and row["excerpt"].startswith("A **floorplan**")
    assert [c["n"] for c in lst["categories"] if c["key"] == "architecture"] == [1]
    assert visitor.post(f"/api/discuss/{did}/replies", {"body": "me too", "name": "Vera Visitor"})[0] == 401
    assert visitor.call("POST", "/api/discuss/upload?kind=image", raw=PNG, ctype="image/png")[0] == 401
    assert mia.get("/api/discuss/999")[0] == 404


def test_with_anyone_a_visitor_writes_under_a_name_and_holds_the_key(anyone):
    vera, other = Client(*anyone), Client(*anyone)
    st, d = vera.get("/api/discuss")
    assert d["policy"]["post"] == "anyone" and d["policy"]["may_post"] is True
    # a visitor says who they are; a form filled in by a script is refused
    assert vera.post("/api/discuss", POST)[0] == 400
    assert vera.post("/api/discuss", {**POST, "name": "V"})[0] == 400
    assert vera.post("/api/discuss", {**POST, "name": "Vera Visitor", "website": "http://spam.example"})[0] == 400
    st, made = vera.post("/api/discuss", {**POST, "name": "  Vera   Visitor "})
    assert st == 200 and made["discussion"]["author"]["name"] == "Vera Visitor" and made["discussion"]["author"]["guest"] is True
    did, key = made["discussion"]["id"], made["key"]
    assert len(key) >= 24
    # the key is kept only as a hash, and no answer carries it again
    assert key not in json.dumps(vera.get(f"/api/discuss/{did}")[1])
    # without the key nobody changes it; with it, the browser that wrote it does
    assert other.post(f"/api/discuss/{did}/edit", {"title": "Mine now"})[0] == 403
    assert other.post(f"/api/discuss/{did}/edit", {"title": "Mine now", "key": "x" * 32})[0] == 403
    assert other.delete(f"/api/discuss/{did}")[0] == 403
    st, e = vera.post(f"/api/discuss/{did}/edit", {"title": "Two memories, or three?", "key": key})
    assert st == 200 and e["discussion"]["title"] == "Two memories, or three?" and e["discussion"]["edited"]
    # a member cannot change a visitor's post either: only its author or an admin
    mia = _signed_in(anyone, "mia@example.org", "mia-password")
    assert mia.post(f"/api/discuss/{did}/edit", {"body": "rewritten"})[0] == 403
    st, r = other.post(f"/api/discuss/{did}/replies", {"body": "Three.", "name": "Otto Other"})
    assert st == 200 and r["reply"]["author"]["guest"] and r["key"] != key
    rid = r["reply"]["id"]
    assert vera.delete(f"/api/discuss/replies/{rid}", {"key": key})[0] == 403          # her key is for her post
    assert other.post(f"/api/discuss/replies/{rid}/edit", {"body": "Three, I think.", "key": r["key"]})[0] == 200
    st, got = vera.get(f"/api/discuss/{did}")
    assert [x["body"] for x in got["discussion"]["replies"]] == ["Three, I think."] and got["discussion"]["n_replies"] == 1
    assert other.delete(f"/api/discuss/replies/{rid}", {"key": r["key"]})[0] == 200
    assert vera.delete(f"/api/discuss/{did}", {"key": key})[0] == 200
    assert vera.get(f"/api/discuss/{did}")[0] == 404


def test_an_author_changes_their_own_and_an_admin_changes_any(members):
    mia, mx = _signed_in(members, "mia@example.org", "mia-password"), _signed_in(members, "max@example.org", "max-password")
    ada = _signed_in(members, ADMIN, "admin-password")
    did = mia.post("/api/discuss", POST)[1]["discussion"]["id"]
    rid = mx.post(f"/api/discuss/{did}/replies", {"body": "Three."})[1]["reply"]["id"]
    assert mx.post(f"/api/discuss/{did}/edit", {"title": "Max was here"})[0] == 403
    assert mia.post(f"/api/discuss/replies/{rid}/edit", {"body": "no"})[0] == 403
    assert mia.delete(f"/api/discuss/replies/{rid}")[0] == 403
    assert mia.post(f"/api/discuss/{did}/edit", {"category": "nonsense"})[0] == 400
    st, e = mia.post(f"/api/discuss/{did}/edit", {"category": "questions"})
    assert st == 200 and e["discussion"]["category"] == "questions" and e["discussion"]["body"] == POST["body"]
    # pinning is an admin's; closing is the author's or an admin's, and a closed discussion takes no reply
    assert mia.post(f"/api/discuss/{did}/state", {"pinned": True})[0] == 403
    assert mx.post(f"/api/discuss/{did}/state", {"closed": True})[0] == 403
    assert mia.post(f"/api/discuss/{did}/state", {})[0] == 400
    assert ada.post(f"/api/discuss/{did}/state", {"pinned": True})[1]["discussion"]["pinned"] is True
    assert mia.post(f"/api/discuss/{did}/state", {"closed": True})[1]["discussion"]["closed"]
    assert mx.post(f"/api/discuss/{did}/replies", {"body": "late"})[0] == 403
    assert ada.post(f"/api/discuss/{did}/replies", {"body": "Closing note."})[0] == 200
    assert mia.post(f"/api/discuss/{did}/state", {"closed": False})[1]["discussion"]["closed"] is None
    # a pinned discussion leads the list whatever is newer
    newer = mx.post("/api/discuss", {**POST, "title": "A newer one"})[1]["discussion"]["id"]
    assert [d["id"] for d in mia.get("/api/discuss")[1]["discussions"]] == [did, newer]
    assert ada.delete(f"/api/discuss/replies/{rid}")[0] == 200
    assert ada.delete(f"/api/discuss/{did}")[0] == 200
    assert mia.get(f"/api/discuss/{did}")[0] == 404


def test_the_list_filters_by_category_and_by_words(members):
    mia = _signed_in(members, "mia@example.org", "mia-password")
    for cat, title, body in (("rules", "Reword R4", "the waveform rule"), ("bugs", "Heat is 100% wrong", "n_bar drifts"),
                             ("bugs", "Junction pass", "the WAVEFORM repeats")):
        assert mia.post("/api/discuss", {"category": cat, "title": title, "body": body})[0] == 200
    got = lambda q: [d["title"] for d in mia.get("/api/discuss?" + q)[1]["discussions"]]
    assert got("category=bugs") == ["Junction pass", "Heat is 100% wrong"]
    assert sorted(got("q=waveform")) == ["Junction pass", "Reword R4"]
    assert got("q=waveform&category=bugs") == ["Junction pass"]
    # a sign of the search language is a character, not a wildcard
    assert got("q=100%25") == ["Heat is 100% wrong"] and got("q=n_bar") == ["Heat is 100% wrong"] and got("q=nXbar") == []
    assert mia.get("/api/discuss?category=nope")[0] == 400 and mia.get("/api/discuss?offset=x")[0] == 400
    assert mia.get("/api/discuss?offset=2")[1]["discussions"][0]["title"] == "Reword R4"


def test_what_is_posted_is_checked(members):
    mia = _signed_in(members, "mia@example.org", "mia-password")
    bad = lambda **over: mia.post("/api/discuss", {**POST, **over})[0]
    assert bad(title="abc") == 400 and bad(title="x" * (capi.MAX_TITLE + 1)) == 400 and bad(title=7) == 400
    assert bad(body="   ") == 400 and bad(body="x" * (capi.MAX_POST + 1)) == 400 and bad(body="a\x00b") == 400
    assert bad(category="shor") == 400
    assert mia.call("POST", "/api/discuss", raw=b"x" * (capi.MAX_POST_BODY + 1))[0] == 413
    st, made = mia.post("/api/discuss", {**POST, "title": "  spaced \n out  ", "body": "line\r\nline"})
    assert st == 200 and made["discussion"]["title"] == "spaced out" and made["discussion"]["body"] == "line\nline"
    # a cross-site page cannot write with the reader's cookie
    c = http.client.HTTPConnection(*members, timeout=10)
    c.request("POST", "/api/discuss", body=json.dumps(POST).encode(),
              headers={"Content-Type": "application/json", "Origin": "https://evil.example", "Cookie": f"{capi.COOKIE}={mia.cookie}"})
    assert c.getresponse().status == 403


def test_a_figure_is_what_its_bytes_are_and_a_design_is_a_studio_snapshot(members):
    mia, visitor = _signed_in(members, "mia@example.org", "mia-password"), Client(*members)
    up = lambda q, raw, ctype="application/octet-stream": mia.call("POST", "/api/discuss/upload?" + q, raw=raw, ctype=ctype)
    st, made = up("kind=image&name=../../etc/pass%20wd<b>.png", PNG, "image/png")
    assert st == 200
    f = made["file"]
    assert f["mime"] == "image/png" and f["kind"] == "image" and f["name"] == "etcpass wdb.png" and f["url"] == f"/api/discuss/file/{f['id']}"
    # the type comes from the bytes, whatever the request says they are
    assert up("kind=image", b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>", "image/png")[0] == 415
    assert up("kind=image", b"<html><script>alert(1)</script>", "image/png")[0] == 415
    assert up("kind=image", b"")[0] == 400 and up("kind=movie", PNG)[0] == 400
    assert up("kind=image", b"\xff\xd8\xff\xe0" + b"\x00" * 32, "text/html")[1]["file"]["mime"] == "image/jpeg"
    assert up("kind=image", b"RIFF\x00\x00\x00\x00WEBPVP8 ", "x/y")[1]["file"]["mime"] == "image/webp"
    assert up("kind=image", b"GIF89a" + b"\x00" * 16)[1]["file"]["mime"] == "image/gif"
    assert up("kind=image", b"\x89PNG" + b"\x00" * (capi.MAX_IMAGE + 1))[0] == 413
    # anybody fetches it, as that type, never sniffed, under a policy that runs nothing, kept for good
    st, blob = visitor.get(f["url"])
    h = visitor.headers
    assert st == 200 and blob == PNG and h["content-type"] == "image/png" and h["x-content-type-options"] == "nosniff"
    assert h["content-security-policy"] == "default-src 'none'; sandbox" and "immutable" in h["cache-control"]
    assert h["content-disposition"].startswith("inline")
    assert visitor.get("/api/discuss/file/" + "0" * 20)[0] == 404 and visitor.get("/api/discuss/file/../x")[0] == 404
    # a design is the Studio's own snapshot, and is handed back as a file to keep, not a page to open
    st, made = up("kind=design&name=mine.json", DESIGN)
    assert st == 200 and made["file"]["mime"] == "application/json" and made["file"]["name"] == "mine.json"
    st, back = visitor.get(made["file"]["url"])
    assert back["kind"] == "qccd.studio" and visitor.headers["content-disposition"].startswith("attachment")
    assert up("kind=design", b'{"kind": "something else"}')[0] == 415 and up("kind=design", b"not json")[0] == 415
    assert up("kind=design", b"[1, 2]")[0] == 415
    assert up("kind=design", b'{"kind":"qccd.studio","pad":"' + b"x" * capi.MAX_DESIGN + b'"}')[0] == 413


def test_the_store_of_files_is_capped(tmp_path):
    s = _serve(tmp_path, store_mb=0)
    try:
        mia = _signed_in(("127.0.0.1", s.server_address[1]), "mia@example.org", "mia-password")
        st, e = mia.call("POST", "/api/discuss/upload?kind=image", raw=PNG, ctype="image/png")
        assert st == 507 and "full" in e["error"]
    finally:
        s.shutdown()
        s.server_close()


def test_a_file_no_post_names_goes_once_it_is_old(tmp_path):
    """What a deleted post held, and what was uploaded and never posted, does not fill the store."""
    s = _serve(tmp_path)
    try:
        store = capi.Handler.app.store
        mia = _signed_in(("127.0.0.1", s.server_address[1]), "mia@example.org", "mia-password")
        up = lambda: mia.call("POST", "/api/discuss/upload?kind=image", raw=PNG, ctype="image/png")[1]["file"]
        kept, dropped, in_reply = up(), up(), up()
        st, d = mia.post("/api/discuss", {**POST, "body": f"![a figure]({kept['url']})"})
        did = d["discussion"]["id"]
        assert mia.post(f"/api/discuss/{did}/replies", {"body": "{{design: %s | mine}}" % in_reply["id"]})[0] == 200
        # young files are left alone: the post around them may still be being written
        assert store.sweep_files() == 0 and mia.get(dropped["url"])[0] == 200
        # once old, the one no post names goes and the two that are named stay
        assert store.sweep_files(grace=0) == 1
        assert mia.get(dropped["url"])[0] == 404 and mia.get(kept["url"])[0] == 200 and mia.get(in_reply["url"])[0] == 200
        # a deleted discussion takes its files with it at the next sweep, its replies' too
        assert mia.delete(f"/api/discuss/{did}", {})[0] == 200
        assert store.sweep_files(grace=0) == 2 and store.stored_bytes() == 0
    finally:
        s.shutdown()
        s.server_close()


def test_a_full_store_makes_room_from_what_nobody_names(tmp_path, monkeypatch):
    s = _serve(tmp_path, store_mb=1)
    try:
        monkeypatch.setattr(capi, "FILE_GRACE", 0)
        store = capi.Handler.app.store
        big = b"\x89PNG\r\n\x1a\n" + b"\x00" * (700 * 1024)
        mia = _signed_in(("127.0.0.1", s.server_address[1]), "mia@example.org", "mia-password")
        assert mia.call("POST", "/api/discuss/upload?kind=image", raw=big, ctype="image/png")[0] == 200
        # the first was never posted: the second takes its place instead of being refused
        st, made = mia.call("POST", "/api/discuss/upload?kind=image", raw=big, ctype="image/png")
        assert st == 200 and store.stored_bytes() == len(big)
        assert mia.post("/api/discuss", {**POST, "body": f"![fig]({made['file']['url']})"})[0] == 200
        st, e = mia.call("POST", "/api/discuss/upload?kind=image", raw=big, ctype="image/png")
        assert st == 507 and "full" in e["error"]
    finally:
        s.shutdown()
        s.server_close()


def test_a_visitor_is_slowed_far_sooner_than_a_member(anyone):
    vera, mia = Client(*anyone), _signed_in(anyone, "mia@example.org", "mia-password")
    n = capi.POST_RATE["guest"]
    for i in range(n):
        assert vera.post("/api/discuss", {**POST, "title": f"Visitor post {i}", "name": "Vera Visitor"})[0] == 200
    st, e = vera.post("/api/discuss", {**POST, "name": "Vera Visitor"})
    assert st == 429 and "wait" in e["error"]
    did = mia.post("/api/discuss", POST)[1]["discussion"]["id"]
    # the same address, signed in, is counted as the account, and a member writes on
    for i in range(n + 3):
        assert mia.post(f"/api/discuss/{did}/replies", {"body": f"reply {i}"})[0] == 200
    assert vera.post(f"/api/discuss/{did}/replies", {"body": "and me", "name": "Vera Visitor"})[0] == 429
    assert vera.get("/api/discuss")[0] == 200                       # reading is never limited


def test_the_admins_are_told_of_a_new_discussion_only_when_asked(tmp_path):
    sent = []

    class Relay(capi.Mailer):
        def ready(self):
            return True

        def send(self, to, subject, body, reply_to=""):
            sent.append((to, subject, body))

    for notify, want in ((False, 0), (True, 1)):
        sent.clear()
        store = capi.Store(str(tmp_path / f"n{int(notify)}.db"), {ADMIN})
        app = capi.App(store, secure=False, proxied=False, mailer=Relay(), discuss="anyone", discuss_notify=notify,
                       site="https://example.org")
        d, _ = store.create_discussion(None, "Vera Visitor", "127.0.0.1", "bugs", "It broke", "see below")
        app._notify(d)
        for t in threading.enumerate():
            if t is not threading.current_thread() and t.daemon and t.name.startswith("Thread"):
                t.join(2)
        assert len(sent) == want
        if want:
            to, subject, body = sent[0]
            assert to == ADMIN and "It broke" in subject and f"https://example.org/discuss/?d={d['id']}" in body and "a visitor" in body


def test_the_command_line_lists_and_deletes(tmp_path, capsys):
    db = str(tmp_path / "c.db")
    store = capi.Store(db, set())
    d, _ = store.create_discussion(None, "Vera Visitor", "", "features", "A dark mode", "please")
    store.create_reply(None, "Otto Other", "", d["id"], "yes")
    assert capi.main(["discussions", "--db", db]) == 0
    out = capsys.readouterr().out
    assert "A dark mode" in out and "Vera Visitor (visitor)" in out and "1 replies" in out
    assert capi.main(["discussions", "--db", db, "--delete", str(d["id"])]) == 0
    assert capi.main(["discussions", "--db", db, "--delete", str(d["id"])]) == 1
    with store.connect() as c:
        assert c.execute("SELECT COUNT(*) FROM replies").fetchone()[0] == 0     # its replies went with it
    with pytest.raises(ValueError):
        capi.App(store, secure=False, proxied=False, discuss="everybody")
